import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "quality-check.py"


def load_hook():
    spec = importlib.util.spec_from_file_location("quality_check", HOOK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(f"{name}\n")
    git(repo, "add", name)
    git(repo, "commit", "-qm", name)
    return git(repo, "rev-parse", "HEAD")


class BaseOfTest(unittest.TestCase):
    def test_base_is_where_the_branch_forked_not_where_main_is_now(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q", "-b", "main")
            fork = commit(repo, "base.txt")
            git(repo, "checkout", "-qb", "feature")
            commit(repo, "mine.txt")
            git(repo, "checkout", "-q", "main")
            later = commit(repo, "theirs.txt")
            git(repo, "update-ref", "refs/remotes/origin/main", later)
            git(repo, "checkout", "-q", "feature")
            self.assertEqual(load_hook().base_of(repo), fork)

    def test_no_remote_branch_means_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q", "-b", "main")
            commit(repo, "base.txt")
            self.assertEqual(load_hook().base_of(repo), "HEAD")


class CodeStagedTest(unittest.TestCase):
    def staged(self, *names: str) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q", "-b", "main")
            commit(repo, "base.txt")
            for name in names:
                (repo / name).write_text("x\n")
                git(repo, "add", name)
            return load_hook().code_staged(repo)

    def test_docs_only_commit_is_not_code(self):
        self.assertFalse(self.staged("notes.md", "plan.txt"))

    def test_python_or_typescript_staged_is_code(self):
        self.assertTrue(self.staged("notes.md", "app.py"))
        self.assertTrue(self.staged("view.tsx"))

    def test_nothing_staged_still_checks(self):
        self.assertTrue(self.staged())


class GateTimeoutTest(unittest.TestCase):
    def test_the_hook_waits_longer_than_every_tool_of_the_gate_together(self):
        hook = load_hook()
        gate = hook.py_quality
        tools = gate.GIT_TIMEOUT + 2 * gate.RUFF_TIMEOUT + gate.MYPY_TIMEOUT
        with mock.patch.object(hook, "findings_of", return_value="") as run:
            hook.run_gate(Path(__file__).resolve().parents[1])
        self.assertGreaterEqual(run.call_args.args[2], tools)


if __name__ == "__main__":
    unittest.main()
