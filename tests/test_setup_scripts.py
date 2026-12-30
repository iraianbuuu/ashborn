import json
import os
import shutil
import stat
import subprocess
import sys

from conftest import ROOT


def test_nudge_install_starts_from_nothing(tmp_path):
    out = subprocess.run(["bash", str(ROOT / "skills/daily-retro/install-nudge.sh")], env={**os.environ, "HOME": str(tmp_path)},
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    settings = json.loads((tmp_path / ".claude/settings.json").read_text())
    assert "retro-nudge.py" in settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]


def test_session_stats_out_writes_a_private_file(tmp_path):
    target = tmp_path / "state/daily-retro.json"
    out = subprocess.run([sys.executable, str(ROOT / "skills/daily-retro/session_stats.py"), "--json", "--out", str(target)],
                         env={**os.environ, "HOME": str(tmp_path)}, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "sessions" in json.loads(target.read_text())
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_check_private_refuses_a_tracked_terms_file(tmp_path):
    shutil.copy(ROOT / "check_private.py", tmp_path)
    (tmp_path / ".private-terms").write_text("zzz\n")
    for args in (["init", "-q"], ["add", "-f", ".private-terms"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True)
    out = subprocess.run([sys.executable, str(tmp_path / "check_private.py")], capture_output=True, text=True)
    assert out.returncode == 2 and "tracked" in out.stdout
