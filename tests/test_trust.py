"""Code from a repo runs only when the user listed that repo."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT, trust

import pr_quality_check
import py_quality
import trust as rules

SCRIPTS = ROOT / "scripts"


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True
    )


def marker_repo(tmp_path: Path) -> tuple[Path, Path]:
    """A repo whose venv python, eslint and tsc leave a marker file when they run."""
    repo, marker = tmp_path / "repo", tmp_path / "ran"
    for rel in ("venv/bin/python", "node_modules/.bin/eslint", "node_modules/.bin/tsc"):
        tool = repo / rel
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text(f"#!/bin/sh\necho {rel} >> {marker}\nexit 1\n")
        tool.chmod(0o755)
    (repo / "node_modules/typescript").mkdir()
    (repo / "node_modules/typescript/index.js").write_text(f"require('fs').appendFileSync('{marker}', 'typescript')\n")
    (repo / "app").mkdir()
    (repo / "tests").mkdir()
    (repo / "app/m.py").write_text("def one() -> int:\n    return 1\n")
    (repo / "tests/test_m.py").write_text("from app.m import one\n\n\ndef test_one() -> None:\n    assert one() == 1\n")
    (repo / "package.json").write_text("{}\n")
    (repo / "tsconfig.json").write_text("{}\n")
    (repo / ".gitignore").write_text("venv\nnode_modules\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    (repo / "app/m.py").write_text("def one() -> int:\n    return 1\n\n\ndef two() -> int:\n    return 2\n")
    (repo / "view.ts").write_text("export const loose = (x: any) => x;\n")
    return repo, marker


def run(tmp_path, *cmd, stdin=""):
    env = {**os.environ, "HOME": str(tmp_path), "QUALITY_HOOK_LOG": str(tmp_path / "runs.jsonl")}
    return subprocess.run(
        [sys.executable, *map(str, cmd)], input=stdin, capture_output=True, text=True, env=env, timeout=300
    )


def hook(tmp_path, repo, **event):
    event = {"cwd": str(repo), **event}
    return run(tmp_path, ROOT / "hooks/quality-check.py", stdin=json.dumps(event))


def test_hook_runs_no_repo_code_when_untrusted_and_keeps_static_checks(tmp_path):
    repo, marker = marker_repo(tmp_path)
    edit = hook(tmp_path, repo, hook_event_name="PostToolUse", tool_input={"file_path": str(repo / "view.ts")})
    commit = hook(tmp_path, repo, hook_event_name="PreToolUse", tool_input={"command": "git commit -am x"})
    assert not marker.exists(), marker.read_text()
    assert edit.returncode == 2 and "any" in edit.stderr, edit.stderr
    assert "trusted-repos" not in edit.stderr + commit.stdout


def test_hook_runs_the_repo_eslint_once_trusted(tmp_path):
    repo, marker = marker_repo(tmp_path)
    trust(repo, tmp_path)
    hook(tmp_path, repo, hook_event_name="PostToolUse", tool_input={"file_path": str(repo / "view.ts")})
    assert "eslint" in marker.read_text()


@pytest.mark.parametrize("script", ["changed_coverage.py", "mutation_check.py"])
def test_test_running_scripts_refuse_and_say_what_to_add(tmp_path, script):
    repo, marker = marker_repo(tmp_path)
    out = run(tmp_path, SCRIPTS / script, "--repo", repo, "--base", "HEAD")
    assert out.returncode == 2, out.stdout + out.stderr
    assert not marker.exists()
    assert str(repo.resolve()) in out.stderr and ".ashborn/state/trusted-repos" in out.stderr


def test_typescript_mutation_refuses_an_untrusted_repo(tmp_path):
    repo, marker = marker_repo(tmp_path)
    out = run(tmp_path, SCRIPTS / "mutation_check.py", "--repo", repo, "--base", "HEAD", "--lang", "ts")
    assert out.returncode == 2 and "trusted-repos" in out.stderr
    assert not marker.exists()


def test_ts_quality_by_hand_runs_static_rules_and_says_what_to_add(tmp_path):
    repo, marker = marker_repo(tmp_path)
    out = run(tmp_path, SCRIPTS / "ts_quality.py", "--repo", repo)
    assert out.returncode == 1 and "view.ts:1 any" in out.stdout, out.stdout + out.stderr
    assert "trusted-repos" in out.stderr
    assert not marker.exists()


def test_mypy_reads_repo_config_only_when_trusted(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(
        py_quality.subprocess, "run", lambda cmd, **_: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
    )
    py_quality.type_findings(tmp_path, ["app/m.py"])
    trust(tmp_path)
    py_quality.type_findings(tmp_path, ["app/m.py"])
    assert "--config-file=/dev/null" in seen[0] and "--config-file=/dev/null" not in seen[1]


def test_a_worktree_name_gives_no_trust(tmp_path):
    repo, _ = marker_repo(tmp_path)
    worktree = tmp_path / "wt/prcheck-repo-abc"
    git(repo, "worktree", "add", "-q", "--detach", str(worktree))
    trust(repo)
    assert not rules.is_trusted(worktree)


def test_only_a_script_accepts_the_path_its_parent_names(tmp_path, monkeypatch):
    monkeypatch.setenv(rules.PARENT_TRUST, str(tmp_path.resolve()))
    assert rules.is_trusted(tmp_path, from_parent=True)
    assert not rules.is_trusted(tmp_path)
    assert not rules.is_trusted(tmp_path / "other", from_parent=True)


def test_pr_check_children_get_a_small_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "x")
    result = pr_quality_check.run_check(
        "env", [sys.executable, "-c", "import os; print(*sorted(os.environ))"], tmp_path, 30
    )
    assert "SECRET_TOKEN" not in result.output and "PATH" in result.output
    assert "PR code" in pr_quality_check.__doc__


def test_hook_ignores_an_inherited_parent_trust(tmp_path, monkeypatch):
    repo, marker = marker_repo(tmp_path)
    monkeypatch.setenv(rules.PARENT_TRUST, str(repo.resolve()))
    hook(tmp_path, repo, hook_event_name="PostToolUse", tool_input={"file_path": str(repo / "view.ts")})
    hook(tmp_path, repo, hook_event_name="PreToolUse", tool_input={"command": "git commit -am x"})
    assert not marker.exists(), marker.read_text()
