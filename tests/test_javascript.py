"""The script gates on JavaScript: Node ESM, CommonJS, React, minified files and TypeScript unchanged."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import trust
from ui_lint import lint_repo

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
NODE_MODULES = Path(os.environ.get("TEST_NODE_MODULES") or ROOT / "node_modules")
needs_typescript = pytest.mark.skipif(
    not (NODE_MODULES / "typescript").is_dir(), reason="needs typescript: set TEST_NODE_MODULES"
)
SIX = "a, b, c, d, e, f"


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True
    )


def put(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    put(repo, "package.json", "{}\n")
    put(repo, ".gitignore", "node_modules\n")
    trust(repo)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    return repo


def typescript(repo):
    (repo / "node_modules").symlink_to(NODE_MODULES)


def gate(repo, script="ts_quality.py"):
    cmd = [sys.executable, str(SCRIPTS / script), "--repo", str(repo), "--base", "HEAD"]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


ESM = f"import fs from 'node:fs';\nexport function six({SIX}) {{ return [{SIX}, fs]; }}\ntry {{ six(); }} catch {{}}\nconsole.log('x');\nexport const m = {{ x: any }};\n"
CJS = f"const express = require('express');\nexports.six = ({SIX}) => [{SIX}, express];\n// const old = require('old');\nif (kind === 'PAID') exports.six();\n"


@needs_typescript
def test_esm_commonjs_and_react_files(repo):
    typescript(repo)
    put(repo, "server.mjs", ESM)
    put(repo, "lib/routes.cjs", CJS)
    put(repo, "ui/Card.jsx", f"export function Card({SIX}) {{\n  return <div>{{a}}</div>;\n}}\n")
    out = gate(repo).stdout
    for wanted in (
        "server.mjs:2 parameters: six",
        "server.mjs:3 empty-catch",
        "server.mjs:4 console-log",
        "lib/routes.cjs:2 parameters: exports.six",
        "lib/routes.cjs:3 commented-out-code",
        "lib/routes.cjs:4 magic-string",
        "ui/Card.jsx:1 parameters: Card",
    ):
        assert wanted in out, out
    assert " any:" not in out and "tsc" not in out, out


@needs_typescript
def test_minified_generated_built_and_vendor_files_are_skipped(repo):
    typescript(repo)
    for rel in ("public/a.min.js", "dist/a.js", "build/a.js", "static/vendor/a.js", "api.generated.js"):
        put(repo, rel, "console.log('x');\n")
    put(repo, "bundle.js", "console.log('x');" * 100 + "\n")
    put(repo, "jest.config.js", "module.exports = { preset: kind === 'node' ? 'a' : 'b' };\n")
    out = gate(repo)
    assert out.returncode == 0, out.stdout + out.stderr


@needs_typescript
def test_typescript_file_is_unchanged(repo):
    typescript(repo)
    put(repo, "src/a.ts", "export const a = (v: any) => v;\n")
    assert "src/a.ts:1 any: explicit any" in gate(repo).stdout


@needs_typescript
@pytest.mark.parametrize("config", ["tsconfig.json", "jsconfig.json"])
@pytest.mark.parametrize("check_js", [True, False])
def test_tsc_reads_javascript_only_with_check_js(repo, config, check_js):
    typescript(repo)
    options = {"strict": True, "noEmit": True, "allowJs": True, "checkJs": check_js}
    put(repo, config, json.dumps({"compilerOptions": options, "include": ["src"]}))
    put(repo, "src/a.js", "/** @type {number} */\nexport const two = 'two';\n")
    out = gate(repo).stdout
    assert ("src/a.js:2 tsc" in out) is check_js, out


def test_without_typescript_line_rules_run_and_the_rest_is_named_once(repo):
    put(repo, "a.js", "console.log('x');\n")
    put(repo, "b.js", "export const b = 2;\n")
    out = gate(repo)
    assert "a.js:1 console-log" in out.stdout, out.stdout + out.stderr
    assert (out.stdout + out.stderr).count("not run: needs typescript") == 1
    assert "Traceback" not in out.stderr


def test_ui_rules_read_react_files_not_node_backend_files(repo):
    put(repo, "server.js", "const icon = '#ff0000';\nres.send('<svg></svg>');\n")
    put(repo, "mail.ts", "export const colour = '#ff0000';\n")
    put(repo, "theme.js", "import React from 'react';\nexport const red = '#ff0000';\n")
    put(repo, "Card.jsx", '<div className="transition-all" />\n')
    put(repo, "site.css", "a { transition: all 1s; }\n")
    put(repo, "vendor/lib.jsx", '<div className="transition-all" />\n')
    assert sorted({f.path for f in lint_repo(repo)}) == ["Card.jsx", "site.css", "theme.js"]


def test_commit_gate_checks_a_javascript_change(repo):
    put(repo, "a.cjs", "console.log('x');\n")
    git(repo, "add", ".")
    event = {"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_input": {"command": "git commit -m add"}}
    env = {**os.environ, "QUALITY_HOOK_LOG": str(repo.parent / "runs.jsonl")}
    hook = ROOT / "hooks/quality-check.py"
    out = subprocess.run(
        [sys.executable, str(hook)], input=json.dumps(event), capture_output=True, text=True, timeout=300, env=env
    )
    assert "a.cjs:1 console-log" in out.stdout, out.stdout + out.stderr


@pytest.mark.skipif(not (NODE_MODULES / "vitest").is_dir(), reason="needs vitest: set TEST_NODE_MODULES")
def test_mutation_of_a_javascript_file(repo):
    typescript(repo)
    put(repo, "src/calc.js", "export const adult = (age) => age > 17;\n")
    put(
        repo,
        "tests/calc.test.js",
        "import { expect, test } from 'vitest';\nimport { adult } from '../src/calc';\ntest('a', () => expect(adult(30)).toBe(true));\n",
    )
    out = gate_mutation(repo)
    assert "SURVIVED src/calc.js:1 > -> >=" in out.stdout, out.stdout + out.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("has_typescript", [True, False])
def test_mutation_says_what_it_cannot_run(repo, tmp_path, has_typescript):
    if has_typescript:
        put(repo, "node_modules/typescript/index.js", "module.exports = {};\n")
    put(repo, "a.js", "export const a = 1 > 0;\n")
    out = gate_mutation(repo)
    wanted = "only vitest" if has_typescript else "needs typescript"
    assert out.returncode == 2 and wanted in out.stdout, out.stdout + out.stderr


def gate_mutation(repo):
    cmd = [sys.executable, str(SCRIPTS / "mutation_check.py"), "--lang", "ts", "--repo", str(repo), "--base", "HEAD"]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=600)
