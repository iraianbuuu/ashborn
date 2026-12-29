import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conftest import coverage_installable, trust

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "quality-check.py"
NODE_MODULES = Path(os.environ.get("TEST_NODE_MODULES") or Path(__file__).resolve().parents[1] / "node_modules")
TSCONFIG = '{"compilerOptions": {"strict": true, "noEmit": true, "target": "es2022", "module": "esnext", "moduleResolution": "bundler"}, "include": ["src"]}\n'


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True
    )


@unittest.skipUnless(
    all((NODE_MODULES / name).is_dir() for name in ("typescript",)), "needs typescript: set TEST_NODE_MODULES"
)
class TsGateInHookTest(unittest.TestCase):
    def test_edit_to_a_ts_file_reports_ts_quality_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "src").mkdir()
            (repo / "node_modules").symlink_to(NODE_MODULES)
            (repo / ".gitignore").write_text("node_modules\n")
            (repo / "package.json").write_text("{}\n")
            (repo / "tsconfig.json").write_text(TSCONFIG)
            git(repo, "init", "-q")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "base")
            edited = repo / "src/new.ts"
            edited.write_text("// const old = compute(rows);\nexport const two: number = 2;\n")
            event = {"hook_event_name": "PostToolUse", "tool_input": {"file_path": str(edited)}}
            env = {**os.environ, "QUALITY_HOOK_LOG": str(repo / "runs.jsonl")}
            out = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps(event),
                capture_output=True,
                text=True,
                timeout=300,
                env=env,
            )
            self.assertEqual(out.returncode, 2, out.stderr)
            self.assertIn("src/new.ts:1 commented-out-code", out.stderr)


def rev(repo: Path, ref: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", ref], check=True, capture_output=True, text=True
    ).stdout.strip()


def load_hook():
    spec = importlib.util.spec_from_file_location("pqc", HOOK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BaseRefTest(unittest.TestCase):
    def test_base_is_the_closest_remote_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q")
            for n in range(3):
                (repo / "f.txt").write_text(str(n))
                git(repo, "add", ".")
                git(repo, "commit", "-qm", f"c{n}")
                if n == 0:
                    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
                if n == 1:
                    git(repo, "update-ref", "refs/remotes/origin/staging", "HEAD")
            self.assertEqual(load_hook().base_of(repo), rev(repo, "origin/staging"))
            git(repo, "update-ref", "refs/remotes/origin/main", "HEAD~1")
            self.assertEqual(load_hook().base_of(repo), rev(repo, "origin/main"))


@unittest.skipUnless(shutil.which("uvx"), "needs uvx (ruff, mypy)")
class RunLogTest(unittest.TestCase):
    def test_each_edit_appends_one_run_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, log = Path(tmp) / "repo", Path(tmp) / "runs.jsonl"
            (repo / "app").mkdir(parents=True)
            (repo / "app/s.py").write_text("total = 1\n")
            git(repo, "init", "-q")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "base")
            env = {**os.environ, "QUALITY_HOOK_LOG": str(log)}
            for text in ("total = 1\nprint(total)\n", "total = 2\n"):
                (repo / "app/s.py").write_text(text)
                event = {
                    "hook_event_name": "PostToolUse",
                    "session_id": "abcdef123",
                    "tool_input": {"file_path": str(repo / "app/s.py")},
                }
                subprocess.run(
                    [sys.executable, str(HOOK)],
                    input=json.dumps(event),
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env=env,
                )
            rows = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(
                [(r["kind"], r["findings"] > 0, r["session"]) for r in rows],
                [("edit", True, "abcdef12"), ("edit", False, "abcdef12")],
            )
            self.assertIn("T201", rows[0]["rules"])


@unittest.skipUnless(
    importlib.util.find_spec("pytest") and coverage_installable(), "needs pytest, and uv able to install coverage"
)
class CommitCoverageTest(unittest.TestCase):
    def test_commit_with_an_added_line_no_test_runs_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "app").mkdir()
            (repo / "tests").mkdir()
            (repo / "venv/bin").mkdir(parents=True)
            (repo / "venv/bin/python").write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
            (repo / "venv/bin/python").chmod(0o755)
            (repo / ".gitignore").write_text("venv\n")
            (repo / "app/__init__.py").write_text("")
            (repo / "app/totals.py").write_text("def total(values: list[int]) -> int:\n    return sum(values)\n")
            (repo / "tests/test_totals.py").write_text(
                "from app.totals import total\n\n\ndef test_total() -> None:\n    assert total([1, 2]) == 3\n"
            )
            git(repo, "init", "-q")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "base")
            git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            trust(repo)
            (repo / "app/totals.py").write_text(
                "def total(values: list[int]) -> int:\n    return sum(values)\n\n\n"
                "def largest(values: list[int]) -> int:\n    return max(values) if values else 0\n"
            )
            event = {"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_input": {"command": "git commit -m add"}}
            env = {**os.environ, "QUALITY_HOOK_LOG": str(repo / "runs.jsonl")}
            out = subprocess.run(
                [sys.executable, str(HOOK)],
                input=json.dumps(event),
                capture_output=True,
                text=True,
                timeout=300,
                env=env,
            )
            self.assertIn("app/totals.py:6 not run by any test", out.stdout, out.stderr)
            self.assertIn('"permissionDecision": "deny"', out.stdout)


class SubPackageTest(unittest.TestCase):
    def test_edit_below_a_nested_package_json_is_checked_and_skips_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "frontend/src").mkdir(parents=True)
            (repo / "frontend/package.json").write_text("{}\n")
            trust(repo)
            git(repo, "init", "-q")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "base")
            edited = repo / "frontend/src/a.ts"
            event = {"hook_event_name": "PostToolUse", "tool_input": {"file_path": str(edited)}}
            env = {**os.environ, "QUALITY_HOOK_LOG": str(repo / "runs.jsonl")}
            for text, code in (("console.log(1);\n", 2), ("export const two = 2;\n", 0)):
                edited.write_text(text)
                out = subprocess.run(
                    [sys.executable, str(HOOK)],
                    input=json.dumps(event),
                    capture_output=True,
                    text=True,
                    timeout=300,
                    env=env,
                )
                self.assertEqual(out.returncode, code, out.stderr)
                self.assertIn("limits not run", out.stderr)


if __name__ == "__main__":
    unittest.main()
