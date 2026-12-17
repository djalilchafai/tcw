import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import tcw


def upstream_fixtures():
    library = {
        "last_full_day": "2026-12-15",
        "commit": "abc123",
        "dates": ["2026-12-14", "2026-12-15", "2026-12-16"],
        "theorems": [5, 6, 9], "definitions": [6, 7, 9], "instances": [7, 8, 9],
    }
    completion = {
        "schema_version": 1,
        "last_full_day": "2026-12-14",
        "library_commit": "def123",
        "roadmap_commit": "fed321",
        "history": [
            {"date": "2026-12-14", "roadmaps": 20, "completed_roadmaps": 2, "layers": 30,
             "completed_layers": 10, "unassessed_layers": 4, "stale_assessments": 1},
        ],
        "completion_events": [
            {"date": "2026-12-13", "basis": "layers", "units": 1, "id": "Completed/Topic/Layer 3"},
            {"date": "2026-12-14", "basis": "layers", "units": -1, "id": "TauCetiRoadmap/Topic/Layer 1"},
            {"date": "2026-12-14", "basis": "layers", "units": 1, "id": "TauCetiRoadmap/Topic/Layer 2"},
            {"date": "2026-12-14", "basis": "spec_lines", "units": 19, "id": "Completed/Topic"},
            {"date": "2026-12-15", "basis": "layers", "units": 1, "id": "Completed/Topic/Layer 3"},
        ],
    }
    return library, completion


class TCWTests(unittest.TestCase):
    def test_reads_each_feeds_last_full_day(self):
        library, completion = upstream_fixtures()
        data = tcw.public_data(library, completion)
        self.assertEqual(data["theorems"], 6)
        self.assertEqual(data["theorem_history"][-1], ("2026-12-15", 6))
        self.assertEqual(data["roadmap_date"], "2026-12-14")
        self.assertEqual(data["assessment_library_commit"], "def123")

    def test_matches_upstream_paths_across_archival(self):
        _, completion = upstream_fixtures()
        changes = tcw.last_layer_changes(completion, [{"upstream": "TauCetiRoadmap/Topic"}])
        self.assertEqual(changes, {"Topic": ("2026-12-14", 0)})

    def test_refreshes_public_pr_state_without_altering_personal_fields(self):
        entry = {"title": "Private roadmap", "submissions": [
            {"number": 123, "title": "Old title", "state": "open"},
            {"number": 124, "title": "Follow-up", "state": "open"},
        ]}
        responses = {
            f"{tcw.PR_API}/123": {"number": 123, "title": "New title", "state": "closed",
                                 "merged": True, "draft": False},
            f"{tcw.PR_API}/124": {"number": 124, "title": "Follow-up", "state": "closed",
                                 "merged": False, "draft": False},
        }
        with patch.object(tcw, "get_json", side_effect=responses.__getitem__) as fetch:
            tcw.refresh_submissions([entry])
        self.assertEqual(entry["title"], "Private roadmap")
        self.assertEqual([pr["state"] for pr in entry["submissions"]], ["merged", "closed"])
        self.assertEqual({call.args[0] for call in fetch.call_args_list},
                         {f"{tcw.PR_API}/123", f"{tcw.PR_API}/124"})

    def test_private_cli_keeps_settings_and_output_out_of_public_page(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            settings = folder / "tcw" / "settings.json"
            settings.parent.mkdir()
            settings.write_text(
                '{"roadmaps":[{"title":"<Private & text>","status":"in_progress"}]}', encoding="utf-8"
            )
            settings.chmod(0o600)
            env = dict(os.environ, XDG_CONFIG_HOME=work, XDG_STATE_HOME=work + "/state")
            public = folder / "site" / "index.html"
            command = [sys.executable, str(tcw.ROOT / "tcw.py")]
            subprocess.run(command + ["public", "--offline", "--output", str(public)],
                           check=True, env=env, capture_output=True)
            result = subprocess.run(command + ["personal"], check=True, env=env,
                                    capture_output=True, text=True)
            personal = Path(result.stdout.strip())
            self.assertEqual(stat.S_IMODE(personal.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(personal.parent.stat().st_mode), 0o700)
            self.assertIn("&lt;Private &amp; text&gt;", personal.read_text(encoding="utf-8"))
            self.assertNotIn("Private", public.read_text(encoding="utf-8"))

    def test_formalization_counts_reported_layers(self):
        from dashboard import formalization_note
        progress = {"schema_version": 3, "rows": [
            {"id": "TauCetiRoadmap/Topic", "states": ["done", "partial", "untouched", "untouched"],
             "arxiv": "math.PR", "topic": "Probability"},
            {"id": "TauCetiRoadmap/Fresh", "states": ["unassessed", "unassessed"]},
        ]}
        entries = [{"upstream": "TauCetiRoadmap/Topic"}, {"upstream": "TauCetiRoadmap/Fresh"},
                   {"upstream": "TauCetiRoadmap/Missing"}, {"upstream": ""}]
        tcw.formalization(progress, entries)
        self.assertEqual(entries[0]["formalization"]["done"], 1)
        self.assertEqual(entries[0]["category"], ("math.PR", "Probability"))
        self.assertIsNone(entries[1]["category"])
        from dashboard import category_link
        self.assertIn('?area=math.PR"', category_link(entries[0]))
        self.assertEqual(category_link(entries[1]), "")
        note = formalization_note(entries[0])
        self.assertIn("<strong>25%</strong>", note)
        self.assertIn("1/4 done · 1 partial", note)
        self.assertIn("Not yet assessed · 2 layers", formalization_note(entries[1]))
        self.assertIn("Not on the roadmap board yet", formalization_note(entries[2]))
        self.assertIn("Not on the roadmap board yet", formalization_note(entries[3]))

    def test_github_failure_keeps_progress_and_saved_pr_states(self):
        _, completion = upstream_fixtures()
        entries = [{"upstream": "TauCetiRoadmap/Topic", "submissions": [{"number": 1, "title": "T", "state": "open"}]}]
        progress = {"schema_version": 3,
                    "rows": [{"id": "TauCetiRoadmap/Topic", "states": ["done"], "arxiv": "math.PR", "topic": "Probability"}]}
        def fake(url):
            if url == tcw.PROGRESS_FEED:
                return progress
            raise OSError("HTTP Error 403: rate limit exceeded")
        with patch.object(tcw, "get_json", side_effect=fake), patch("sys.stderr"):
            changes = tcw.prepare_entries(entries, completion)
        self.assertEqual(changes, {"Topic": ("2026-12-14", 0)})
        self.assertEqual(entries[0]["category"], ("math.PR", "Probability"))
        self.assertEqual(entries[0]["submissions"][0]["state"], "open")
        self.assertNotIn("prs_live", entries[0])

    def test_unknown_progress_feed_version_keeps_other_live_data(self):
        _, completion = upstream_fixtures()
        entries = [{"upstream": "TauCetiRoadmap/Topic", "submissions": []}]
        def fake(url):
            return {"schema_version": 99, "rows": []} if url == tcw.PROGRESS_FEED else {}
        with patch.object(tcw, "get_json", side_effect=fake), patch("sys.stderr") as err:
            changes = tcw.prepare_entries(entries, completion)
        self.assertEqual(changes, {"Topic": ("2026-12-14", 0)})
        self.assertNotIn("formalization", entries[0])
        self.assertIn("version 99", "".join(str(c.args[0]) for c in err.write.call_args_list))

    def test_recent_roadmaps_in_my_categories(self):
        from datetime import date
        progress = {"rows": [
            {"id": "TauCetiRoadmap/NewPR", "title": "new probability", "arxiv": "math.PR", "states": ["done", "partial"]},
            {"id": "TauCetiRoadmap/OldPR", "title": "old", "arxiv": "math.PR", "states": ["done"]},
            {"id": "TauCetiRoadmap/NewNT", "title": "number theory", "arxiv": "math.NT", "states": ["done"]},
            {"id": "TauCetiRoadmap/Mine", "title": "mine", "arxiv": "math.PR", "states": ["done"]},
            {"id": "TauCetiRoadmap/NewPR/Part", "title": "part", "arxiv": "math.PR", "parent": "NewPR", "states": []},
        ]}
        first = {"NewPR": "2026-12-15", "OldPR": "2026-11-01", "NewNT": "2026-12-16", "Mine": "2026-12-16"}
        recent = tcw.recent_roadmaps(progress, first, {"math.PR"}, {"Mine"}, date(2026, 12, 17))
        self.assertEqual([item["id"] for item in recent], ["TauCetiRoadmap/NewPR"])
        self.assertEqual((recent[0]["done"], recent[0]["partial"], recent[0]["layers"]), (1, 1, 2))

    def test_open_proposals_are_selected_by_title(self):
        def pr(number, title):
            return {"number": number, "title": title, "created_at": f"2026-12-{number:02d}T10:00:00Z",
                    "html_url": f"https://github.com/x/{number}"}
        items = [pr(10, "Add roadmap for hyperbolic groups"), pr(11, "progress: Topic report for 2026-12-11"),
                 pr(12, "Remove four roadmaps on lattice models"), pr(13, "MarkovProcesses: new roadmap"),
                 pr(14, "SelfAffineCarpets: roadmap for carpets"), pr(15, "CI: cache compiled roadmaps")]
        found = tcw.roadmap_proposals(items, exclude={13})
        self.assertEqual([item["number"] for item in found], [14, 10])
        self.assertEqual(found[0]["date"], "2026-12-14")

    def test_recent_section_groups_by_category(self):
        from dashboard import recent_section
        item = {"id": "TauCetiRoadmap/New", "title": "new <topic>", "arxiv": "math.PR", "date": "2026-12-15",
                "layers": 2, "done": 1, "partial": 0, "unassessed": 0}
        html = recent_section({"categories": ["math.MG", "math.PR"], "merged": [item], "proposals": None})
        self.assertIn("1 new", html)
        self.assertIn("New &lt;topic&gt;", html)
        self.assertIn("structure.html?area=math.MG", html)
        self.assertIn("unavailable now", html)
        html = recent_section({"categories": ["math.PR"], "merged": [], "proposals": [
            {"number": 7, "title": "Add roadmap", "date": "2026-12-16", "url": "https://github.com/x/7"}]})
        self.assertIn("1 open proposal<", html)

    def test_first_dates_come_from_readme_additions(self):
        import subprocess
        with tempfile.TemporaryDirectory() as work:
            origin = Path(work) / "origin"
            (origin / "TauCetiRoadmap" / "Topic").mkdir(parents=True)
            run = lambda *a, **k: subprocess.run(["git", "-C", str(origin), *a], check=True, capture_output=True, **k)
            run("init", "-q", "-b", "main")
            (origin / "TauCetiRoadmap" / "Topic" / "README.md").write_text("# Topic\n")
            run("add", ".")
            env = dict(os.environ, GIT_AUTHOR_DATE="2026-12-10T12:00:00", GIT_COMMITTER_DATE="2026-12-10T12:00:00",
                       GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
            run("commit", "-q", "-m", "add", env=env)
            cache = Path(work) / "cache" / "TauCetiRoadmap.git"
            with patch.object(tcw, "ROADMAP_REPO", str(origin)):
                self.assertEqual(tcw.roadmap_first_dates(cache), {"Topic": "2026-12-10"})
                self.assertEqual(tcw.roadmap_first_dates(cache), {"Topic": "2026-12-10"})

    def test_area_links_point_to_filtered_board(self):
        areas = tcw.load_areas({"areas": {"math.PR": "Probability"}})
        self.assertEqual(areas, [("math.PR", "Probability")])
        with self.assertRaises(ValueError):
            tcw.load_areas({"areas": {"Probability": "math.PR"}})
        from dashboard import render
        library, completion = upstream_fixtures()
        page = render(tcw.public_data(library, completion), [], None, False, False, areas)
        self.assertIn('href="https://taucetiproject.org/structure.html?area=math.PR">Probability roadmaps ↗</a>', page)
        self.assertNotIn('?area=math.PR">Probability</a>', page)

    def test_site_public_page_shows_local_roadmaps_first_without_private_fields(self):
        with tempfile.TemporaryDirectory() as work:
            private = Path(work) / "tcw-private"
            private.mkdir(mode=0o700)
            settings = private / "settings.json"
            settings.write_text(
                '{"output_dir":"../htdocs/tcw","roadmaps":[{"title":"My watched roadmap",'
                '"status":"in_progress","next":"Secret next step","notes":"Secret note",'
                '"milestones":[{"title":"Secret milestone","done":false}]}]}', encoding="utf-8")
            settings.chmod(0o600)
            self.assertEqual(tcw.main(["site", "--config", str(settings), "--offline"]), 0)
            page = (Path(work) / "htdocs" / "tcw" / "index.html").read_text(encoding="utf-8")
            self.assertIn("My watched roadmap", page)
            self.assertLess(page.index('id="personal"'), page.index('id="library"'))
            for secret in ("Secret next step", "Secret note", "Secret milestone", "Private view"):
                self.assertNotIn(secret, page)
            personal = (private / "personal.html").read_text(encoding="utf-8")
            self.assertIn("Secret note", personal)

    def test_failed_live_refresh_leaves_last_public_dashboard(self):
        with tempfile.TemporaryDirectory() as work:
            existing = Path(work) / "index.html"
            existing.write_text("last good build", encoding="utf-8")
            with patch.object(tcw, "get_json", side_effect=OSError("feed unavailable")):
                with self.assertRaises(SystemExit) as exc:
                    tcw.main(["public", "--output", str(existing)])
            self.assertEqual(exc.exception.code, 1)
            self.assertEqual(existing.read_text(encoding="utf-8"), "last good build")


if __name__ == "__main__":
    unittest.main()
