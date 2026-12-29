import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conftest import coverage_installable, trust

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "changed_coverage.py"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True)


@unittest.skipUnless(importlib.util.find_spec("pytest") and coverage_installable(), "needs pytest, and uv able to install coverage")
class ChangedCoverageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / "app").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "app/__init__.py").write_text("")
        (self.repo / "app/totals.py").write_text("def total(rows):\n    return sum(rows)\n")
        (self.repo / "tests/test_totals.py").write_text("from app.totals import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n")
        trust(self.repo)
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def gate(self):
        cmd = [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--base", "HEAD", "--python", sys.executable]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    def test_added_line_no_test_runs_is_reported(self):
        (self.repo / "app/totals.py").write_text("def total(rows):\n    return sum(rows)\n\n\ndef average(rows):\n    return total(rows) / len(rows)\n")
        out = self.gate()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("app/totals.py:6 not run by any test", out.stdout)
        self.assertNotIn("app/totals.py:2", out.stdout)

    def test_covered_change_passes(self):
        (self.repo / "app/totals.py").write_text("def total(rows):\n    return sum(rows) + 0\n")
        out = self.gate()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_module_with_no_test_is_reported(self):
        (self.repo / "app/first.py").write_text("def first(rows):\n    return rows[0]\n")
        out = self.gate()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("app/first.py: no test imports app.first", out.stdout)

    def test_failing_test_is_reported(self):
        (self.repo / "app/totals.py").write_text("def total(rows):\n    return sum(rows) + 1\n")
        out = self.gate()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("tests fail", out.stdout)


if __name__ == "__main__":
    unittest.main()
