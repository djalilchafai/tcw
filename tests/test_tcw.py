import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from urllib.error import URLError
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

    def test_open_pull_requests_reads_every_page(self):
        pages = {1: [{"number": n} for n in range(100)], 2: [{"number": 200}]}
        def fake(url):
            return pages[int(url.rsplit("page=", 1)[1])]
        with patch.object(tcw, "get_json", side_effect=fake):
            self.assertEqual(len(tcw.open_pull_requests()), 101)

    def test_queue_ranks_pull_requests_waiting_for_the_same_thing(self):
        def pr(number, day, *labels, draft=False):
            return {"number": number, "created_at": f"2026-12-{day:02d}T10:00:00Z", "draft": draft,
                    "labels": [{"name": name} for name in labels]}
        pulls = [pr(3, 3, "awaiting-review"), pr(1, 1, "awaiting-review"), pr(2, 2, "awaiting-author"),
                 pr(4, 4, "awaiting-review", "administrative-hold"), pr(5, 5, draft=True), pr(6, 6)]
        queue = tcw.queue_positions(pulls)
        self.assertEqual(queue[3], {"waiting": "review", "older": 1, "total": 2})
        self.assertEqual(queue[2]["waiting"], "author")
        self.assertEqual(queue[4]["waiting"], "hold")
        self.assertEqual((queue[5]["waiting"], queue[6]["waiting"]), ("draft", "unlabelled"))

    def test_ai_verdicts_keep_the_latest_per_roadmap(self):
        def comment(verdict, roadmap, head, user="tauceti-roadmap-app[bot]"):
            return {"user": {"login": user},
                    "body": f"Verdict: {verdict} (roadmap `{roadmap}`)\n\nReviewed head: {head}\n"}
        comments = [comment("CHANGES NEEDED", "A", "aaa1111"), comment("APPROVE", "A", "bbb2222"),
                    comment("CHANGES NEEDED", "B", "aaa1111"), comment("APPROVE", "C", "bbb2222", user="someone")]
        pages = {1: [{"user": {"login": "someone"}, "body": ""}] * 100, 2: comments}
        with patch.object(tcw, "get_json", side_effect=lambda url: pages[int(url.rsplit("page=", 1)[1])]):
            verdicts = tcw.ai_verdicts(7, "bbb2222" + "0" * 33)
        self.assertEqual(verdicts, [{"roadmap": "A", "verdict": "approve", "current": True},
                                    {"roadmap": "B", "verdict": "changes needed", "current": False}])
        from dashboard import actual_wait, ai_text, queue_text
        self.assertEqual(ai_text(verdicts), "AI review: A accepted; B need changes. The latest commit is not reviewed yet.")
        self.assertEqual(ai_text([]), "No AI review verdict found.")
        self.assertEqual(queue_text({"waiting": "review", "older": 2, "total": 11}),
                         "by its label it waits for review, like 10 other pull requests, 2 of them older")
        review = {"waiting": "review", "older": 0, "total": 1}
        self.assertEqual(actual_wait(review, verdicts), "the AI review of its latest commit")
        current = [dict(item, current=True) for item in verdicts]
        self.assertEqual(actual_wait(review, current), "its author: the AI review asks for changes to B")
        self.assertIn("human review", actual_wait(review, current[:1]))
        self.assertEqual(actual_wait(dict(review, waiting="hold"), current), "the end of a maintainer hold")

    def test_proposals_are_pull_requests_adding_a_roadmap(self):
        import subprocess
        with tempfile.TemporaryDirectory() as work:
            origin = Path(work) / "origin"
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
            def run(*args):
                return subprocess.run(["git", "-C", str(origin), *args], check=True, capture_output=True,
                                      text=True, env=env).stdout.strip()
            def write(path, text):
                (origin / path).parent.mkdir(parents=True, exist_ok=True)
                (origin / path).write_text(text)
            origin.mkdir()
            run("init", "-q", "-b", "main")
            run("config", "uploadpack.allowFilter", "true")
            run("config", "uploadpack.allowAnySHA1InWant", "true")
            write("TauCetiRoadmap/Old/README.md", "# Old\n")
            run("add", "."); run("commit", "-q", "-m", "old")
            run("checkout", "-q", "-b", "new")
            write("TauCetiRoadmap/New/README.md", "# New\n")
            write("TauCetiRoadmap/New/metadata.toml", 'topic = "math.PR"\n')
            run("add", "."); run("commit", "-q", "-m", "new")
            run("update-ref", "refs/pull/1/head", "HEAD")
            run("checkout", "-q", "main"); run("checkout", "-q", "-b", "edit")
            write("TauCetiRoadmap/Old/README.md", "# Old, edited\n")
            run("add", "."); run("commit", "-q", "-m", "edit")
            run("update-ref", "refs/pull/2/head", "HEAD")
            run("checkout", "-q", "main"); run("checkout", "-q", "-b", "bare")
            write("TauCetiRoadmap/NoMeta/README.md", "# No metadata\n")
            run("add", "."); run("commit", "-q", "-m", "no metadata")
            run("update-ref", "refs/pull/4/head", "HEAD")
            run("checkout", "-q", "--orphan", "alone")
            write("TauCetiRoadmap/Alone/README.md", "# Alone\n")
            run("add", "."); run("commit", "-q", "-m", "unrelated")
            run("update-ref", "refs/pull/5/head", "HEAD")
            run("checkout", "-q", "-f", "main")
            pulls = [{"number": n, "title": f"PR {n} ", "created_at": "2026-12-16T10:00:00Z",
                      "html_url": f"https://github.com/x/{n}"} for n in (1, 2, 3, 4, 5)]
            cache = Path(work) / "cache" / "TauCetiRoadmap.git"
            with patch.object(tcw, "ROADMAP_REPO", f"file://{origin}"):
                first = tcw.roadmap_first_dates(cache)
                found = tcw.roadmap_proposals(cache, pulls, set(first))
            self.assertEqual([(item["number"], item["slugs"], item["topics"]) for item in found],
                             [(4, ["NoMeta"], []), (1, ["New"], ["math.PR"])])

    def test_recent_section_groups_by_category(self):
        from dashboard import recent_section
        item = {"id": "TauCetiRoadmap/New", "title": "new <topic>", "arxiv": "math.PR", "date": "2026-12-15",
                "layers": 2, "done": 1, "partial": 0, "unassessed": 0}
        html = recent_section({"categories": ["math.MG", "math.PR"], "merged": [item], "proposals": None})
        self.assertIn("1 merged<", html)
        self.assertIn("New &lt;topic&gt;", html)
        self.assertIn("structure.html?area=math.MG", html)
        self.assertIn("unavailable now", html)
        proposal = {"number": 7, "title": "Add roadmap", "date": "2026-12-16", "url": "https://github.com/x/7",
                    "slugs": ["X"], "topics": ["math.PR"]}
        other = dict(proposal, number=8, topics=["math.NT"])
        html = recent_section({"categories": ["math.PR"], "merged": [item], "proposals": [proposal, other]})
        self.assertIn("1 merged · 1 waiting", html)
        self.assertIn("#7", html)
        self.assertNotIn("#8", html)
        self.assertIn("2 roadmaps waiting in all areas", html)
        proposal["queue"] = {"waiting": "review", "older": 2, "total": 9}
        html = recent_section({"categories": ["math.PR"], "merged": [], "proposals": [proposal]})
        self.assertIn("review · 2 older", html)
        self.assertIn("1 roadmap waiting in all areas", html)
        from datetime import date, timedelta
        fresh = dict(proposal, date=(date.today() - timedelta(days=2)).isoformat())
        old = dict(proposal, number=9, date=(date.today() - timedelta(days=60)).isoformat())
        html = recent_section({"categories": ["math.PR"], "merged": [], "proposals": [fresh, old]})
        self.assertIn("1 opened more than 30 days ago", html)
        self.assertIn("2 waiting", html)

    def test_waiting_line_is_short_with_details_in_tooltip(self):
        from dashboard import waiting_panel
        entry = {"submissions": [{"number": 6, "state": "open", "title": "T",
                                  "queue": {"waiting": "review", "older": 4, "total": 9},
                                  "ai": [{"roadmap": "A", "verdict": "approve", "current": True},
                                         {"roadmap": "B", "verdict": "changes needed", "current": True}]}]}
        html = waiting_panel(entry)
        self.assertIn("waits for its author: the AI review asks for changes to B · AI: 1 of 2 roadmaps accepted"
                      " · 4 older waiting for review</p>", html)
        self.assertIn('title="AI review: A accepted; B need changes. By its label', html)

    def test_roadmap_news_survives_each_failure(self):
        from datetime import date
        entries = [{"upstream": "TauCetiRoadmap/Topic", "category": ("math.PR", "Probability"),
                    "submissions": [{"number": 5, "title": "T", "state": "open"}]}]
        progress = {"rows": []}
        with patch.object(tcw, "roadmap_first_dates", return_value={}), \
                patch.object(tcw, "open_pull_requests", side_effect=URLError("limit")), patch("sys.stderr"):
            recent = tcw.roadmap_news(entries, [], progress, date(2026, 12, 17))
        self.assertEqual((recent["categories"], recent["proposals"]), (["math.PR"], None))
        self.assertNotIn("queue", entries[0]["submissions"][0])
        with patch.object(tcw, "roadmap_first_dates", side_effect=OSError("no git")), \
                patch.object(tcw, "open_pull_requests", return_value=[]), patch("sys.stderr"):
            self.assertIsNone(tcw.roadmap_news(entries, [], progress, date(2026, 12, 17)))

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
            self.assertIn('id="personal"', page)
            self.assertNotIn('id="library"', page)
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
