import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "hooks"


def test_no_grep_self_test():
    out = subprocess.run([sys.executable, str(HOOKS / "search-tool-guard.py"), "--self-test"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


@pytest.mark.parametrize("command,denied", [("pytest -q && git commit -m x", True), ("git status", False)])
def test_commit_gate_refuses_a_chained_commit(command, denied):
    event = json.dumps({"tool_input": {"command": command}})
    out = subprocess.run([sys.executable, str(HOOKS / "commit-gate.py")], input=event, capture_output=True, text=True, check=True)
    assert ("deny" in out.stdout) is denied
