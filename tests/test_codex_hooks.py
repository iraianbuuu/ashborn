"""The hooks in codex/hooks.json, fed input in the shape Codex sends."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "codex/hooks.json").read_text())["hooks"]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True)


def run(tmp_path, hook, *args, **event):
    rollout = tmp_path / "rollout.jsonl"
    rollout.write_text(json.dumps({"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch"}}) + "\n")
    event = {"session_id": "s1", "transcript_path": str(rollout), "cwd": str(tmp_path), **event}
    env = {**os.environ, "QUALITY_HOOK_LOG": str(tmp_path / "runs.jsonl"), "HOME": str(tmp_path),
           "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR") or str(Path.home() / ".cache/uv")}
    return subprocess.run([sys.executable, str(ROOT / "hooks" / hook), *args], input=json.dumps(event),
                          capture_output=True, text=True, env=env, timeout=300, check=False)


def bash(tmp_path, hook, command):
    return run(tmp_path, hook, hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": command})


def test_every_configured_hook_ships():
    commands = [hook["command"] for groups in CONFIG.values() for group in groups for hook in group["hooks"]]
    assert commands
    assert all((ROOT / command.split("~/.ashborn/")[1].split()[0]).is_file() for command in commands)


def test_search_tool_guard(tmp_path):
    refused = bash(tmp_path, "search-tool-guard.py", "grep -rn x .")
    assert refused.returncode == 2 and "rg" in refused.stderr
    assert bash(tmp_path, "search-tool-guard.py", "rg x").returncode == 0


def test_commit_gate_refuses_only_the_chain(tmp_path):
    assert "deny" in bash(tmp_path, "commit-gate.py", "pytest -q && git commit -m x").stdout
    # the test-and-review requirement reads Claude Code transcripts, so a Codex rollout passes
    assert bash(tmp_path, "commit-gate.py", "git commit -m x").stdout == ""


@pytest.mark.skipif(not shutil.which("uvx"), reason="needs uvx")
def test_quality_check_refuses_a_commit_with_findings(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-qm", "base", "--allow-empty")
    (repo / "bad.py").write_text("import os\n\n\ndef f(x):\n    return x\n")
    git(repo, "add", "bad.py")
    out = run(tmp_path, "quality-check.py", hook_event_name="PreToolUse", tool_name="Bash", cwd=str(repo),
              tool_input={"command": "git commit -m x"})
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_session_start_after_clear_loads_the_handoff(tmp_path):
    handoff = tmp_path / ".ashborn/state/handoffs/general/h.md"
    handoff.parent.mkdir(parents=True)
    handoff.write_text(f'---\ncwd: {json.dumps(str(tmp_path))}\n---\n# Handoff test')
    out = run(tmp_path, "context-guard.py", "sessionstart", hook_event_name="SessionStart", source="clear")
    assert out.returncode == 0 and "# Handoff test" in out.stdout
