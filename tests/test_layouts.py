"""Each Python check on four layouts: app/, src/pkg/, a flat pkg/ and a single top-level module."""

import argparse
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import mutation_check as mc
import py_quality as pq
import pytest
from conftest import coverage_installable, trust

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
MUTATION_PYTHON = os.environ.get("MUTATION_PYTHON")
# layout -> (changed file, module the tests import)
LAYOUTS = {
    "app": ("app/totals.py", "app.totals"),
    "src": ("src/pkg/totals.py", "pkg.totals"),
    "flat": ("pkg/totals.py", "pkg.totals"),
    "module": ("totals.py", "totals"),
}
BASE = "def total(rows: list[int]) -> int:\n    return sum(rows)\n"
MORE = BASE + "\n\ndef largest(rows: list[int]) -> int:\n    return max(rows) if rows else 0\n"


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True
    )


def put(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture(params=LAYOUTS)
def layout(request, tmp_path):
    source, module = LAYOUTS[request.param]
    put(tmp_path, source, BASE)
    if "/" in source:
        put(tmp_path, str(Path(source).parent / "__init__.py"), "")
    if request.param == "src":
        put(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\npythonpath = ["src"]\n')
    elif request.param != "app":
        put(tmp_path, "conftest.py", "")
    tests = "test_totals.py" if request.param == "module" else "tests/test_totals.py"
    put(tmp_path, tests, f"from {module} import total\n\n\ndef test_total() -> None:\n    assert total([1, 2]) == 3\n")
    trust(tmp_path)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path, source, module


def test_what_is_a_source_file():
    for path in ("app/a.py", "src/pkg/a.py", "pkg/a.py", "a.py", "pkg/build/a.py"):
        assert pq.is_source(path), path
    for path in (
        "tests/test_a.py",
        "test_a.py",
        "a_test.py",
        "conftest.py",
        "setup.py",
        "app/migrations/1.py",
        "docs/conf.py",
        "examples/e.py",
        ".venv/lib/x.py",
        "venv/x.py",
        "node_modules/p/x.py",
        "build/lib/a.py",
        "dist/a.py",
        "a.txt",
    ):
        assert not pq.is_source(path), path


def test_size_magic_status_and_constants(layout):
    repo, source, _ = layout
    other = str(Path(source).parent / "limits.py")
    put(repo, other, "MAX_ROWS = 10\n")
    put(repo, source, "MAX_ROWS = 10\nif state == 'PAID':\n    abort(404)\n" + "x = 1\n" * 420)
    lines = set(range(1, 424))
    assert any("file is" in m for _, _, m in pq.size_findings(repo, source, lines))
    patterns = " ".join(m for _, _, m in pq.pattern_findings(repo, source, lines))
    assert "magic string" in patterns and "HTTPStatus" in patterns
    assert any(
        f"already defined in {Path(other).as_posix()}" in m
        for _, _, m in pq.duplicate_constant_findings(repo, source, lines)
    )


@pytest.mark.parametrize("prefix", ["app/", "src/pkg/", "pkg/", "", "web/admin/"])
def test_layer_rules_match_folders_at_any_depth(prefix, tmp_path):
    def found(rel, text):
        put(tmp_path, rel, text)
        return " ".join(m for _, _, m in pq.pattern_findings(tmp_path, rel, {1}))

    for folder in ("routes", "views", "controllers"):
        assert "route imports the data layer" in found(f"{prefix}{folder}/r.py", "from pkg.repositories import rows\n")
        assert "route imports the data layer" in found(f"{prefix}{folder}/s.py", "import sqlite3\n")
        assert "HTTPStatus" in found(f"{prefix}{folder}/t.py", "    return body, 404\n")
    assert "route imports" not in found(f"{prefix}views/d.py", "from django.db import transaction\n")
    assert "HTTP request" in found(f"{prefix}services/a.py", "from flask import request\n")


@pytest.mark.parametrize("prefix", ["app/", "src/pkg/", "pkg/", ""])
def test_sql_is_reported_only_where_there_is_a_repository_layer(prefix, tmp_path):
    rel, sql = f"{prefix}jobs.py", 'rows = run("SELECT id FROM orders")\n'
    put(tmp_path, rel, sql)
    assert not pq.pattern_findings(tmp_path, rel, {1})
    put(tmp_path, f"{prefix}repository.py", sql)
    assert any("outside a repository" in m for _, _, m in pq.pattern_findings(tmp_path, rel, {1}))
    assert not pq.pattern_findings(tmp_path, f"{prefix}repository.py", {1})


@pytest.mark.skipif(not __import__("shutil").which("uvx"), reason="needs uvx (mypy)")
def test_mypy_reads_the_changed_source_file(layout):
    repo, source, _ = layout
    put(repo, source, BASE + "\n\ndef name() -> str:\n    return 1\n")
    out = subprocess.run(
        [sys.executable, str(SCRIPTS / "py_quality.py"), "--repo", str(repo), "--base", "HEAD"],
        capture_output=True,
        text=True,
    )
    assert f"{source}:6: type:" in out.stdout, out.stdout + out.stderr


@pytest.mark.skipif(
    not (importlib.util.find_spec("pytest") and coverage_installable()), reason="needs pytest and coverage"
)
def test_coverage_of_the_changed_lines(layout):
    repo, source, _ = layout
    put(repo, source, MORE)
    cmd = [
        sys.executable,
        str(SCRIPTS / "changed_coverage.py"),
        "--repo",
        str(repo),
        "--base",
        "HEAD",
        "--python",
        sys.executable,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert out.stdout.strip() == f"{source}:6 not run by any test", out.stdout + out.stderr


def test_mutation_names_the_module(layout):
    repo, source, module = layout
    put(repo, source, MORE)
    put(repo, "tests/test_extra.py", "def test_nothing() -> None:\n    pass\n")
    assert set(mc.changed_in(repo, "HEAD")) == {source}
    assert mc.module_name(source) == module
    assert any(path.endswith("test_totals.py") for path in mc.select_tests(mc.test_texts(repo), [module]))


@pytest.mark.skipif(not MUTATION_PYTHON, reason="set MUTATION_PYTHON")
def test_mutation_run(layout):
    repo, source, _ = layout
    put(repo, source, MORE)
    cmd = [
        sys.executable,
        str(SCRIPTS / "mutation_check.py"),
        "--repo",
        str(repo),
        "--base",
        "HEAD",
        "--python",
        MUTATION_PYTHON,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    assert out.returncode == 1, out.stdout + out.stderr
    assert f"{source}:6" in out.stdout


@pytest.fixture
def nested(tmp_path):
    put(tmp_path, "backend/app/__init__.py", "")
    put(tmp_path, "backend/app/m.py", BASE)
    put(
        tmp_path,
        "backend/tests/test_m.py",
        "from app.m import total\n\n\ndef test_total() -> None:\n    assert total([1, 2]) == 3\n",
    )
    trust(tmp_path)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    put(tmp_path, "backend/app/m.py", MORE)
    return tmp_path


def test_the_import_root_is_where_the_tests_import_from(nested):
    assert mc.import_root("backend/app/m.py", mc.test_texts(nested)) == "backend"


@pytest.mark.skipif(
    not (importlib.util.find_spec("pytest") and coverage_installable()), reason="needs pytest and coverage"
)
def test_coverage_in_a_nested_project(nested):
    cmd = [sys.executable, str(SCRIPTS / "changed_coverage.py"), "--repo", str(nested), "--base", "HEAD"]
    out = subprocess.run([*cmd, "--python", sys.executable], capture_output=True, text=True, timeout=300)
    assert out.stdout.strip() == "backend/app/m.py:6 not run by any test", out.stdout + out.stderr


@pytest.mark.skipif(not MUTATION_PYTHON, reason="set MUTATION_PYTHON")
def test_mutation_in_a_nested_project(nested):
    cmd = [sys.executable, str(SCRIPTS / "mutation_check.py"), "--repo", str(nested), "--base", "HEAD"]
    out = subprocess.run([*cmd, "--python", MUTATION_PYTHON], capture_output=True, text=True, timeout=600)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "backend/app/m.py:6" in out.stdout


def test_code_whose_tests_sit_elsewhere_does_not_stop_the_mutation_of_the_rest(tmp_path, capsys):
    files = {
        "app/__init__.py": "",
        "app/m.py": "def one():\n    return 1\n",
        "scripts/tool.py": "def two():\n    return 2\n",
        "tests/test_m.py": "from app.m import one\n\n\ndef test_one():\n    assert one() == 1\n",
        "tests/test_tool.py": "import tool\n\n\ndef test_two():\n    assert tool.two() == 2\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    args = argparse.Namespace(tests=None)
    changed = {"app/m.py": {2}, "scripts/tool.py": {2}}
    assert [p.changed for p in mc.projects(args, tmp_path, changed)] == [{"app/m.py": {2}}]
    assert "not mutated: scripts/tool.py" in capsys.readouterr().out
    with pytest.raises(mc.SetupError):
        mc.projects(args, tmp_path, {"scripts/tool.py": {2}})
