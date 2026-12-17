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
