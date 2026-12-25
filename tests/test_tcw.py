import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import tcw

OPEN_LIST = f"{tcw.PR_API}?state=open&sort=created&direction=asc&per_page=100&page=1"
HOSTILE = '<script>alert("x")</script>'


def open_pull(number, title):
    return {"number": number, "state": "open", "draft": False, "merged_at": None, "title": title,
            "created_at": f"2026-12-{number:02d}T10:00:00Z", "labels": [{"name": "awaiting-review"}],
            "head": {"sha": "a" * 40}, "html_url": f"https://github.com/x/{number}"}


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
    def setUp(self):
        # Keep the tests away from the real ~/.cache/tcw.
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.cache = Path(work.name)
        env = patch.dict(os.environ, XDG_CACHE_HOME=work.name)
        env.start()
        self.addCleanup(env.stop)

    def test_reads_each_feeds_last_full_day(self):
        library, completion = upstream_fixtures()
        self.assertEqual(tcw.public_data(library, completion), {
            "library_date": "2026-12-15", "library_commit": "abc123", "roadmap_date": "2026-12-14",
            "roadmap_commit": "fed321", "assessment_library_commit": "def123"})

    def test_matches_upstream_paths_across_archival(self):
        _, completion = upstream_fixtures()
        changes = tcw.last_layer_changes(completion, [{"upstream": "TauCetiRoadmap/Topic"}])
        self.assertEqual(changes, {"Topic": ("2026-12-14", 0)})

    def test_refreshes_pr_states_asking_only_for_those_not_open(self):
        entry = {"title": "Private roadmap", "submissions": [
            {"number": 123, "title": "Old title", "state": "open"},
            {"number": 124, "title": "Follow-up", "state": "open"},
            {"number": 125, "title": "Draft", "state": "open"},
        ]}
        responses = {
            f"{tcw.PR_API}/123": {"number": 123, "title": "New title", "state": "closed",
                                 "merged_at": "2026-12-01T10:00:00Z", "draft": False},
            f"{tcw.PR_API}/124": {"number": 124, "title": "Follow-up", "state": "closed",
                                 "merged_at": None, "draft": False},
        }
        with patch.object(tcw, "get_json", side_effect=responses.__getitem__) as fetch:
            tcw.refresh_submissions([entry], [dict(open_pull(125, "Draft"), draft=True)])
        self.assertEqual(entry["title"], "Private roadmap")
        self.assertEqual([pr["state"] for pr in entry["submissions"]], ["merged", "closed", "draft"])
        self.assertEqual(entry["submissions"][0]["title"], "New title")
        self.assertEqual({call.args[0] for call in fetch.call_args_list}, set(responses))
        # The refreshed states are the last known ones of the next run; an unknown PR keeps its typed state.
        later = [{"submissions": [{"number": 123, "title": "Old title", "state": "open"},
                                  {"number": 9, "title": "Never read", "state": "draft"}]}]
        tcw.last_known_states(later)
        self.assertEqual([pr["state"] for pr in later[0]["submissions"]], ["merged", "draft"])
        tcw.states_file().write_text("not json")
        tcw.last_known_states(later)
        self.assertEqual(later[0]["submissions"][1]["state"], "draft")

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

    def test_links_say_core_and_which_roadmaps_need_mine(self):
        import subprocess
        with tempfile.TemporaryDirectory() as work:
            origin = Path(work) / "origin"
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
            def run(*args):
                subprocess.run(["git", "-C", str(origin), *args], check=True, capture_output=True, env=env)
            def write(path, text):
                (origin / path).parent.mkdir(parents=True, exist_ok=True)
                (origin / path).write_text(text)
            origin.mkdir()
            run("init", "-q", "-b", "main")
            run("config", "uploadpack.allowFilter", "true")
            run("config", "uploadpack.allowAnySHA1InWant", "true")
            write("TauCetiRoadmap/Mine/README.md", "# Mine\n\n## Layer 1\n\n### 1.1 Base\n\nText é.\n")
            write("TauCetiRoadmap/Mine/metadata.toml", 'topic = "math.PR"\ncore = true\n')
            write("TauCetiRoadmap/Other/README.md", "# Other\n\nMine is close.\n")
            write("TauCetiRoadmap/Other/metadata.toml", 'topic = "math.PR"\n')
            write("TauCetiRoadmap/User/README.md",
                  "# User\n\n### 2.1 X\n\n*Needs:* §1.1; Mine §1.1; Mathlib `x`.\n\n**Checks.**\n")
            write("Completed/Done/README.md", "# Done\n\n### Dependencies\n\n§1 uses Mine Layer 1.\n\n## Layer 2\n")
            write("TauCetiRoadmap/Prose/README.md", "# Prose\n\nMine §1.1 is cited in prose only.\n")
            write("TauCetiRoadmap/Lone/README.md", "# Lone\n")
            write("TauCetiRoadmap/Lone/metadata.toml", 'topic = "math.PR"\n')
            run("add", "."); run("commit", "-q", "-m", "roadmaps")
            cache = Path(work) / "cache" / "TauCetiRoadmap.git"
            entries = [{"upstream": "TauCetiRoadmap/Mine"}, {"upstream": "TauCetiRoadmap/Lone"},
                       {"upstream": "TauCetiRoadmap/Absent"}, {"upstream": ""}]
            with patch.object(tcw, "ROADMAP_REPO", f"file://{origin}"):
                tcw.roadmap_first_dates(cache)
                tcw.roadmap_links(cache, entries)
                # The second run finds every blob in the clone.
                again = [{"upstream": "TauCetiRoadmap/Mine"}]
                tcw.roadmap_links(cache, again)
            self.assertEqual(entries[0], {"upstream": "TauCetiRoadmap/Mine", "core": True, "needed_by": ["Done", "User"]})
            self.assertEqual(entries[1], {"upstream": "TauCetiRoadmap/Lone", "core": False, "needed_by": []})
            self.assertNotIn("core", entries[2])
            self.assertEqual(again[0]["needed_by"], ["Done", "User"])
            from dashboard import links_note
            self.assertIn("core · needed by 2 roadmaps", links_note(entries[0]))
            self.assertIn("needed by Done, User", links_note(entries[0]))
            self.assertIn("not core · needed by 0 roadmaps", links_note(entries[1]))
            self.assertEqual(links_note(entries[2]), "")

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
                # A broken clone is reported with git's own message, deleted, and cloned again by the next run.
                (cache / "HEAD").write_text("broken")
                with self.assertRaises(subprocess.SubprocessError) as failure:
                    tcw.in_clone(tcw.roadmap_first_dates, cache)
                self.assertRegex(str(failure.exception), r"^git -C .* fetch .* failed: \S")
                self.assertFalse(cache.exists())
                self.assertEqual(tcw.in_clone(tcw.roadmap_first_dates, cache), {"Topic": "2026-12-10"})

    def test_area_links_point_to_filtered_board(self):
        areas = tcw.load_areas({"areas": {"math.PR": "Probability"}})
        self.assertEqual(areas, [("math.PR", "Probability")])
        with self.assertRaises(ValueError):
            tcw.load_areas({"areas": {"Probability": "math.PR"}})
        from dashboard import render
        library, completion = upstream_fixtures()
        page = render(tcw.public_data(library, completion), [], None, False, False, areas, None)
        self.assertIn('href="https://taucetiproject.org/structure.html?area=math.PR">Probability roadmaps ↗</a>', page)
        self.assertNotIn('?area=math.PR">Probability</a>', page)


class SiteTests(unittest.TestCase):
    """Whole runs of `tcw.py site` in a temporary site, with canned answers instead of the network and git."""

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        env = patch.dict(os.environ, XDG_CACHE_HOME=work.name + "/cache")
        env.start()
        self.addCleanup(env.stop)
        self.private = Path(work.name) / "tcw-private"
        self.private.mkdir(mode=0o700)
        self.public = Path(work.name) / "htdocs" / "tcw" / "index.html"
        self.personal = self.private / "personal.html"
        self.roadmaps = [{"title": "Mine", "upstream": "TauCetiRoadmap/Topic", "submissions": [
            {"number": 4, "title": "Typed four", "state": "open"},
            {"number": 5, "title": "Typed five", "state": "draft"}]}]
        library, completion = upstream_fixtures()
        self.answers = {
            tcw.LIBRARY_FEED: library,
            tcw.ROADMAP_FEED: completion,
            tcw.PROGRESS_FEED: {"schema_version": 3, "rows": [
                {"id": "TauCetiRoadmap/Topic", "states": ["done"], "arxiv": "math.PR", "topic": "Probability"}]},
            OPEN_LIST: [open_pull(5, "Live five"), open_pull(6, "Another roadmap")],
            f"{tcw.PR_API}/4": {"number": 4, "state": "closed", "draft": False, "title": "Live four",
                                "merged_at": "2026-12-01T10:00:00Z"},
            f"{tcw.ISSUES_API}/5/comments?per_page=100&page=1": [],
        }
        self.first_dates = {"return_value": {"Topic": "2026-12-01"}}
        self.links = {"side_effect": lambda cache, entries: entries[0].update(core=True, needed_by=["Other"])}
        self.proposals = {"return_value": [{"number": 6, "title": "Another roadmap", "date": "2026-12-06",
                                            "url": "https://github.com/x/6", "slugs": ["X"], "topics": ["math.PR"]}]}

    def site(self, *options):
        """Run the command; return its exit status and what it wrote on stderr."""
        settings = self.private / "settings.json"
        settings.write_text(json.dumps({"output_dir": "../htdocs/tcw", "roadmaps": self.roadmaps}), encoding="utf-8")
        settings.chmod(0o600)

        def answer(url):
            if isinstance(self.answers[url], Exception):
                raise self.answers[url]
            return self.answers[url]

        with patch.object(tcw, "get_json", side_effect=answer), \
                patch.object(tcw, "roadmap_first_dates", **self.first_dates), \
                patch.object(tcw, "roadmap_proposals", **self.proposals), \
                patch.object(tcw, "roadmap_links", **self.links), \
                patch("sys.stdout", new=io.StringIO()), patch("sys.stderr", new=io.StringIO()) as errors:
            try:
                return tcw.main(["site", "--config", str(settings), *options]), errors.getvalue()
            except SystemExit as stop:
                return stop.code, errors.getvalue()

    def page(self):
        return self.public.read_text(encoding="utf-8")

    def test_offline_public_page_has_my_roadmaps_without_private_fields(self):
        self.roadmaps = [{"title": "<My & roadmap>", "status": "in_progress", "next": "Secret next step",
                          "notes": "Secret note", "milestones": [{"title": "Secret milestone", "done": False}]}]
        self.assertEqual(self.site("--offline"), (0, ""))
        self.assertIn("&lt;My &amp; roadmap&gt;", self.page())
        self.assertIn('id="personal"', self.page())
        for secret in ("Secret next step", "Secret note", "Secret milestone", "Private view"):
            self.assertNotIn(secret, self.page())
        self.assertIn("Secret note", self.personal.read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE(self.personal.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.public.stat().st_mode), 0o644)

    def test_sister_sites_are_linked_from_the_public_page_only_when_found(self):
        self.assertEqual(self.site("--offline"), (0, ""))
        self.assertNotIn('<div class="watch-sites"', self.page())
        sister = self.public.parent.parent / "aim" / "index.html"
        sister.parent.mkdir()
        sister.write_text("")
        self.assertEqual(self.site("--offline"), (0, ""))
        self.assertIn('<a href="../aim/" title="AI &amp; Maths Watch">AIM</a>', self.page())
        self.assertIn('<span aria-current="page" title="Tau Ceti Watch">TCW</span>', self.page())
        self.assertNotIn("../amw/", self.page())
        self.assertNotIn('<div class="watch-sites"', self.personal.read_text(encoding="utf-8"))

    def test_each_run_saves_the_edition_of_the_day_and_links_the_older_ones(self):
        archives = self.public.parent / "archives"
        archives.mkdir(parents=True)
        self.assertEqual(self.site("--offline"), (0, ""))
        today = tcw.date.today().isoformat()
        old = (archives / f"{today}.html").read_text(encoding="utf-8")
        self.assertIn('href="./" aria-label="All editions"', old)
        self.assertIn('title="Previous edition unavailable">◀', old)
        self.assertIn('placeholder="Roadmap, area or pull request…"', self.page())
        self.assertIn(f'href="{today}.html"', (archives / "index.html").read_text(encoding="utf-8"))
        self.assertNotIn("<span class=\"edition-pager\"", self.personal.read_text(encoding="utf-8"))
        # The same edition, saved again under an earlier date, gains a link to today.
        (archives / "2026-01-01.html").write_text(old, encoding="utf-8")
        self.assertEqual(self.site("--offline"), (0, ""))
        earlier = (archives / "2026-01-01.html").read_text(encoding="utf-8")
        self.assertIn(f'href="{today}.html" rel="next"', earlier)
        self.assertIn('href="2026-01-01.html" rel="prev"', (archives / f"{today}.html").read_text(encoding="utf-8"))
        self.assertIn('href="archives/2026-01-01.html" rel="prev"', self.page())

    def test_complete_live_run_returns_0(self):
        self.assertEqual(self.site(), (0, ""))
        page = self.page()
        self.assertIn("PR states from GitHub", page)
        self.assertIn("#4 Live four · Merged", page)
        self.assertIn("#5</a> waits for a review · no AI verdict", page)
        self.assertIn("Another roadmap", page)
        self.assertIn("<strong>100%</strong>", page)
        self.assertIn("core · needed by 1 roadmap</span>", page)

    def test_each_unavailable_part_returns_1_and_still_writes_the_pages(self):
        cases = {
            "formalization data": lambda: self.answers.update({tcw.PROGRESS_FEED: {"schema_version": 99, "rows": []}}),
            "layer changes": lambda: self.answers[tcw.ROADMAP_FEED].pop("completion_events"),
            "open pull requests": lambda: self.answers.update({OPEN_LIST: OSError("HTTP Error 403: rate limit")}),
            "PR states": lambda: self.answers.update({f"{tcw.PR_API}/4": OSError("HTTP Error 403: rate limit")}),
            "review queue": lambda: self.answers.update(
                {f"{tcw.ISSUES_API}/5/comments?per_page=100&page=1": OSError("HTTP Error 403: rate limit")}),
            "roadmap dates": lambda: self.first_dates.update(side_effect=subprocess.SubprocessError("git failed")),
            "open proposals": lambda: self.proposals.update(side_effect=subprocess.SubprocessError("git failed")),
            "roadmap links": lambda: self.links.update(side_effect=subprocess.SubprocessError("git failed")),
        }
        for part, damage in cases.items():
            with self.subTest(part):
                self.setUp()
                damage()
                status, errors = self.site()
                self.assertEqual(status, 1)
                self.assertIn(f"tcw: {part} unavailable: ", errors)
                self.assertEqual(errors.count("unavailable"), 1)
                self.assertIn("Mine", self.page())
                self.assertTrue(self.personal.is_file())

    def test_failed_verdict_fetch_is_not_shown_as_no_verdict(self):
        self.answers[f"{tcw.ISSUES_API}/5/comments?per_page=100&page=1"] = OSError("HTTP Error 403: rate limit")
        self.assertEqual(self.site()[0], 1)
        self.assertNotIn("no AI verdict", self.page())
        self.assertNotIn("#5</a> waits for", self.page())

    def test_github_failure_shows_the_last_known_pr_states(self):
        self.assertEqual(self.site()[0], 0)
        self.answers[OPEN_LIST] = OSError("HTTP Error 403: rate limit")
        self.assertEqual(self.site()[0], 1)
        self.assertIn("#4 Live four · Merged", self.page())
        self.assertIn("Last known PR states, not refreshed", self.page())
        self.assertNotIn("Typed four", self.page())
        self.assertIn("#4 Live four · Merged", self.personal.read_text(encoding="utf-8"))
        # Offline too, and the settings file is never rewritten.
        self.assertEqual(self.site("--offline")[0], 0)
        self.assertIn("#4 Live four · Merged", self.page())
        self.assertIn("Typed four", (self.private / "settings.json").read_text(encoding="utf-8"))

    def test_github_failure_without_known_states_shows_the_settings(self):
        self.answers[f"{tcw.PR_API}/4"] = OSError("HTTP Error 403: rate limit")
        self.assertEqual(self.site()[0], 1)
        self.assertIn("#4 Typed four · Open", self.page())
        self.assertIn("Last known PR states, not refreshed", self.page())

    def test_invalid_settings_or_feeds_leave_the_pages_untouched(self):
        def damaged_settings():
            self.roadmaps[0]["submissions"][0]["state"] = "unknown"
        def damaged_feed():
            self.answers[tcw.ROADMAP_FEED] = OSError("feed unavailable")
        for damage in (damaged_settings, damaged_feed):
            with self.subTest(damage.__name__):
                self.setUp()
                self.public.parent.mkdir(parents=True)
                for path in (self.public, self.personal):
                    path.write_text("last good build", encoding="utf-8")
                damage()
                status, errors = self.site()
                self.assertEqual(status, 1)
                self.assertTrue(errors.startswith("tcw: "))
                for path in (self.public, self.personal):
                    self.assertEqual(path.read_text(encoding="utf-8"), "last good build")

    def test_hostile_upstream_text_is_escaped_once(self):
        self.answers[OPEN_LIST] = [open_pull(5, HOSTILE), open_pull(6, HOSTILE)]
        self.answers[f"{tcw.PR_API}/4"]["title"] = HOSTILE
        self.answers[f"{tcw.ISSUES_API}/5/comments?per_page=100&page=1"] = [{
            "user": {"login": tcw.REVIEW_BOT},
            "body": 'Verdict: CHANGES NEEDED (roadmap `<i>A&B"`)\n\nReviewed head: aaaaaaa\n'}]
        self.answers[tcw.PROGRESS_FEED]["rows"][0]["activity"] = {"total": 3, "open": "<b>2</b>", "last": "2026-12-01"}
        self.answers[tcw.LIBRARY_FEED]["commit"] = '"><u>'
        self.proposals["return_value"][0]["title"] = HOSTILE
        self.assertEqual(self.site(), (0, ""))
        for path in (self.public, self.personal):
            from dashboard import SEARCH_SCRIPT
            page = path.read_text(encoding="utf-8").replace(f"<script>{SEARCH_SCRIPT}</script>", "")
            for raw in ("<script", "<i>", "<b>", "<u>", "&amp;lt;", "&amp;amp;", "&amp;quot;"):
                self.assertNotIn(raw, page)
            self.assertIn("#4 &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; · Merged", page)
            self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;</a>", page)
            self.assertIn('title="AI review: &lt;i&gt;A&amp;B&quot; need changes.', page)
            self.assertIn("asks for changes to &lt;i&gt;A&amp;B&quot;", page)
            self.assertIn("(&lt;b&gt;2&lt;/b&gt; open)", page)


if __name__ == "__main__":
    unittest.main()
