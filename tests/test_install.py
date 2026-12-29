import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NAMES = sorted(p.stem for p in (ROOT / "agents").glob("*.md"))


@pytest.fixture
def home(tmp_path):
    shutil.copytree(ROOT, tmp_path / ".ashborn", ignore=shutil.ignore_patterns(".git", "__pycache__", "state", "node_modules"))
    return tmp_path


def install(home, *args, code=0):
    env = {k: v for k, v in os.environ.items() if k != "CODEX_HOME"} | {"HOME": str(home)}
    out = subprocess.run([sys.executable, str(home / ".ashborn/install.py"), *args], env=env, check=False, capture_output=True, text=True)
    assert out.returncode == code, out.stdout + out.stderr
    return out.stdout


def tree(home):
    return sorted(str(p.relative_to(home)) for p in home.rglob("*") if ".ashborn" not in p.parts and "__pycache__" not in p.parts)


@pytest.mark.parametrize("target,expected", [
    ("claude", [".claude/skills/ui-loop/SKILL.md", ".claude/agents/diff-reviewer.md", ".claude/rules/tdd-rules.md"]),
    ("codex", [".agents/skills/ui-loop/SKILL.md", ".codex/agents/diff-reviewer.toml", ".codex/AGENTS.md"]),
    ("agents", [".agents/skills/ui-loop/SKILL.md"]),
])
def test_fresh_install_then_second_run(home, target, expected):
    install(home, target)
    assert all((home / path).is_file() for path in expected)
    before = tree(home)
    assert not [line for line in install(home, target).splitlines() if line.startswith("skipped")]
    assert tree(home) == before


@pytest.mark.parametrize("target,path", [("claude", ".claude/rules/tdd-rules.md"), ("codex", ".codex/agents/Explore.toml")])
def test_an_existing_file_is_kept(home, target, path):
    (home / path).parent.mkdir(parents=True)
    (home / path).write_text("mine")
    assert f"skipped  {home / path}" in install(home, target, code=1)
    assert (home / path).read_text() == "mine"


@pytest.mark.parametrize("target", ["claude", "codex", "agents"])
def test_dry_run_writes_nothing(home, target):
    assert "would add" in install(home, target, "--dry-run")
    assert tree(home) == []


def test_agent_toml_parses(home):
    install(home, "codex")
    found = sorted((home / ".codex/agents").glob("*.toml"))
    assert [p.stem for p in found] == NAMES
    for path in found:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        assert data["name"] == path.stem and data["description"] and not data["description"].startswith('"')
        assert data["developer_instructions"].strip()


@pytest.mark.parametrize("skill", sorted((ROOT / "skills").glob("*/SKILL.md")), ids=lambda p: p.parent.name)
def test_skill_front_matter_loads_outside_claude(skill):
    head = skill.read_text(encoding="utf-8").split("---\n")[1]
    fields = dict(line.split(": ", 1) for line in head.splitlines())
    assert fields["name"] == skill.parent.name and fields["description"]
    # an unquoted ": " is invalid YAML, and strict loaders drop the skill
    assert all(value.startswith('"') or ": " not in value for value in fields.values())
