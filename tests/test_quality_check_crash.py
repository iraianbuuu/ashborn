"""A gate that cannot run never blocks, and a repo with no commit is still checked."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT

HOOK = ROOT / "hooks/quality-check.py"
BAD = "import os\n\n\ndef f(x):\n    return x\n"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def unborn_repo(tmp_path, **files):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    for name, text in files.items():
        (repo / name.replace("_dot_", ".")).write_text(text)
    git(repo, "add", ".")
    return repo


def hook(tmp_path, repo, path=None, **event):
    env = {**os.environ, "QUALITY_HOOK_LOG": str(tmp_path / "runs.jsonl"), **({"PATH": path} if path else {})}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(repo), **event}),
                          capture_output=True, text=True, env=env, timeout=300)


def commit(tmp_path, repo, command="git commit -m x", **kwargs):
    return hook(tmp_path, repo, hook_event_name="PreToolUse", tool_input={"command": command}, **kwargs)


@pytest.mark.skipif(not shutil.which("uvx"), reason="needs uvx")
def test_first_commit_of_a_new_repo_is_checked(tmp_path):
    repo = unborn_repo(tmp_path, **{"bad_dot_py": BAD})
    out = commit(tmp_path, repo)
    assert out.returncode == 0 and "F401" in out.stdout, out.stdout + out.stderr


@pytest.mark.skipif(not shutil.which("uvx"), reason="needs uvx")
def test_clean_first_commit_passes(tmp_path):
    repo = unborn_repo(tmp_path, **{"ok_dot_py": "TOTAL = 1\n"})
    out = commit(tmp_path, repo)
    assert out.returncode == 0 and out.stdout == "" and "Traceback" not in out.stderr, out.stdout + out.stderr


def test_missing_uvx_lets_the_edit_and_the_commit_through_with_a_reason(tmp_path):
    repo = unborn_repo(tmp_path, **{"bad_dot_py": BAD})
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(shutil.which("git"))
    edited = hook(tmp_path, repo, path=str(bin_dir), hook_event_name="PostToolUse", tool_input={"file_path": str(repo / "bad.py")})
    committed = commit(tmp_path, repo, path=str(bin_dir))
    assert (edited.returncode, committed.returncode, committed.stdout) == (0, 0, ""), edited.stderr + committed.stdout
    assert "did not run" in edited.stderr and "uvx" in edited.stderr


@pytest.mark.skipif(not shutil.which("uvx"), reason="needs uvx")
def test_commit_in_another_repo_checks_that_repo(tmp_path):
    repo = unborn_repo(tmp_path, **{"bad_dot_py": BAD})
    out = commit(tmp_path, tmp_path, command=f"cd {repo} && git commit -m x")
    assert "F401" in out.stdout, out.stdout + out.stderr


@pytest.mark.skipif(not shutil.which("uvx"), reason="needs uvx")
def test_commit_a_checks_unstaged_code_beside_staged_docs(tmp_path):
    repo = unborn_repo(tmp_path, **{"m_dot_py": "TOTAL = 1\n"})
    git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    (repo / "m.py").write_text(BAD)
    (repo / "notes.md").write_text("x\n")
    git(repo, "add", "notes.md")
    assert "F401" in commit(tmp_path, repo, "git commit -am x").stdout
    assert "F401" in commit(tmp_path, repo, "git add m.py && git commit -m x").stdout
    assert commit(tmp_path, repo, "git commit -m x").stdout == ""
