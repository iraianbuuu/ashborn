import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check_private.py"


def check(tmp_path: Path, files: dict[str, bytes]) -> subprocess.CompletedProcess[str]:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    shutil.copy(SCRIPT, tmp_path)
    (tmp_path / ".gitignore").write_text(".private-terms\n")
    (tmp_path / ".private-terms").write_text("acme\n")
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    return subprocess.run([sys.executable, str(tmp_path / SCRIPT.name)], capture_output=True, text=True)


def test_a_private_word_in_text_is_refused(tmp_path):
    out = check(tmp_path, {"a.md": b"made at Acme"})
    assert out.returncode == 1
    assert "a.md:1: Acme" in out.stdout


def test_binary_content_is_named_for_a_human_and_not_matched(tmp_path):
    out = check(tmp_path, {"a.png": b"\x89PNG\0 acme"})
    assert out.returncode == 0
    assert "a.png: binary" in out.stdout


def test_a_private_word_in_a_binary_file_name_is_refused(tmp_path):
    assert check(tmp_path, {"acme.png": b"\0"}).returncode == 1


def check_history(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    check(tmp_path, {"a.md": text.encode()})
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com"]
    subprocess.run([*git, "add", "a.md"], check=True)
    subprocess.run([*git, "commit", "-qm", "add a file"], check=True)
    (tmp_path / "a.md").write_text("clean now\n")
    return subprocess.run([sys.executable, str(tmp_path / SCRIPT.name), "--history"], capture_output=True, text=True)


def test_an_import_line_in_the_history_is_not_an_email(tmp_path):
    assert check_history(tmp_path, "@AGENTS.md\n").returncode == 0


def test_an_email_in_the_history_is_refused(tmp_path):
    out = check_history(tmp_path, "someone@" + "corp.dev\n")
    assert out.returncode == 1
    assert "history:" in out.stdout
