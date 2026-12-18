import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tcw-cron.sh"


class CronWrapperTests(unittest.TestCase):
    def test_requires_private_directory(self):
        result = subprocess.run([str(SCRIPT)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("usage: tcw-cron.sh PRIVATE_DIR", result.stderr)

    def test_builds_both_pages_from_the_example_offline(self):
        with tempfile.TemporaryDirectory() as work:
            private = Path(work) / "tcw-private"
            private.mkdir(mode=0o700)
            settings = private / "settings.json"
            settings.write_text((ROOT / "settings.example.json").read_text(encoding="utf-8"), encoding="utf-8")
            settings.chmod(0o600)
            result = subprocess.run([str(SCRIPT), str(private), "--offline"], capture_output=True, text=True,
                                    env=dict(os.environ, XDG_CACHE_HOME=work + "/cache"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.startswith("TCW refresh "))
            output = private / json.loads(settings.read_text())["output_dir"] / "index.html"
            self.assertTrue(output.resolve().is_file())
            self.assertTrue((private / "personal.html").is_file())


if __name__ == "__main__":
    unittest.main()
