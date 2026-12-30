import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conftest import trust

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pr_quality_check.py"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(shutil.which("uvx"), "needs uvx (ruff, mypy)")
class PrQualityCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        (self.repo / "app").mkdir(parents=True)
        trust(self.repo)
        git(self.tmp, "init", "-q", "-b", "main", str(self.repo))
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        (self.repo / "app" / "__init__.py").write_text("")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")
        git(self.repo, "checkout", "-qb", "feature")
        (self.repo / "app" / "repo.py").write_text("def rows(cur):\n    q = cur.fetchall()\n    return len(q)\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "head")
        git(self.repo, "checkout", "-q", "main")

    def run_check(self, *extra):
        out = self.tmp / "reports"
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--repo",
                str(self.repo),
                "--head",
                "feature",
                "--base",
                "main",
                "--out",
                str(out),
                "--worktree-dir",
                str(self.tmp / "wt"),
                "--skip-mutation",
                *extra,
            ],
            capture_output=True,
            text=True,
            timeout=600,
        )
        return proc, out

    def test_report_names_added_line_finding_and_worktree_is_removed(self):
        proc, out = self.run_check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reports = list(out.glob("*.md"))
        self.assertEqual(len(reports), 1)
        text = reports[0].read_text()
        self.assertIn("app/repo.py:2", text)
        self.assertIn("| py-quality | findings |", text)
        self.assertIn("| mutation | skipped |", text)
        self.assertNotIn("wt", git(self.repo, "worktree", "list"))

    def test_the_worktree_of_a_listed_repo_runs_its_tests(self):
        proc, out = self.run_check()
        self.assertNotIn("is not trusted", next(out.glob("*.md")).read_text(), proc.stderr)

    def test_unknown_head_is_a_setup_error(self):
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--repo",
                str(self.repo),
                "--head",
                "nope",
                "--base",
                "main",
                "--out",
                str(self.tmp / "r"),
                "--worktree-dir",
                str(self.tmp / "wt"),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("nope", proc.stdout + proc.stderr)

    def test_a_worktree_left_by_a_killed_run_is_a_setup_error(self):
        head = git(self.repo, "rev-parse", "feature")
        left = self.tmp / "wt" / f"prcheck-repo-{head[:10]}"
        git(self.repo, "worktree", "add", "-q", "--detach", str(left), head)
        proc, _ = self.run_check()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("cannot make the worktree", proc.stdout)


if __name__ == "__main__":
    unittest.main()
