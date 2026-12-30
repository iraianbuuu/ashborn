#!/usr/bin/env python3
"""Quality gate for Python changes: ruff findings, oversized functions and files,
and a few unsafe SQL shapes, reported only on lines the diff adds.

Usage: python3 ~/.ashborn/scripts/py_quality.py --repo <checkout> [--base origin/main]
Exit 1 when anything is found.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from py_files import (  # noqa: E402
    DIFF_ARGS,
    GIT_TIMEOUT,
    added_lines,
    diff_path,
    git,
    has_main_block,
    is_source,
    is_test,
    python_files,
)
from py_shape import size_findings, wrapper_findings  # noqa: E402
from py_tools import (  # noqa: E402
    MYPY_TIMEOUT,
    RUFF_TIMEOUT,
    ToolFailedError,
    format_ranges,
    ruff_findings,
)
from trust import how_to_trust, is_trusted  # noqa: E402

# The other scripts, the commit hook and the tests read these names from here.
__all__ = [
    "DIFF_ARGS",
    "GIT_TIMEOUT",
    "MYPY_TIMEOUT",
    "RUFF_TIMEOUT",
    "ToolFailedError",
    "added_lines",
    "diff_path",
    "format_ranges",
    "git",
    "has_main_block",
    "is_source",
    "is_test",
    "python_files",
    "ruff_findings",
    "size_findings",
    "type_findings",
    "wrapper_findings",
]

TEST_ONLY_NOISE = ("ARG", "N8", "PLR2004", "T20")
COMMENT_RULES = [
    (re.compile(r"\b[A-Z]{2,}-\d+\b|(?<![\w&])#\d{3,}\b"), "ticket or PR number in a comment"),
    (
        re.compile(
            r"\b(previously|used to|no longer|was changed|mirrors|legacy behaviou?r|temporary|for now|TODO|FIXME|XXX)\b",
            re.I,
        ),
        "comment narrates history or leaves a to-do; describe current behaviour only",
    ),
    (
        re.compile(r"\b(Claude|AI[- ]generated|generated (by|with) (AI|Claude|ChatGPT|Copilot|an? LLM))\b", re.I),
        "AI attribution in a comment",
    ),
]
SINGLE_LETTER_NAME = re.compile(r"^\s*(?:for\s+)?([a-hl-z])\s*(?:=(?!=)|,|\s+in\b)")
SECRET_NAMES = r"jwt_token|token|access_token|refresh_token|auth_header|authorization|secret\w*|password|api_key"
SQL_IN_CODE = re.compile(r"(^|[\"'])\s*(SELECT\s+[\w*`(]|INSERT\s+INTO\b|UPDATE\s+`?\w+`?\s+SET\b|DELETE\s+FROM\b)")
REPOSITORY_PATH = re.compile(r"(^|/)repositories/|(^|/)repository\.py$")
# shortcut: sees only annotated returns; an unannotated def returning a dict is left to mypy and review.
REPOSITORY_DICT = re.compile(r"->\s*[^:#]*\b(dict|Dict)\b")
MAGIC_STRING = re.compile(
    r"^(?!.*(request\.method|\.headers\b|__name__)).*?((==|!=)\s*['\"][A-Za-z][\w -]*['\"]"
    r"|['\"][A-Za-z][\w -]*['\"]\s*(==|!=)|\bin\s*[\[({]\s*['\"][A-Za-z][\w-]*['\"]\s*,)"
)
CONSTANT_DEF = re.compile(r"^([A-Z][A-Z0-9_]{2,})\s*(:[^=]+)?=(?!=)")
ADDED_LINE_PATTERNS = [
    (re.compile(r"SELECT\s+\*", re.I), "query reads every column; name the ones it needs"),
    (re.compile(r"\bstr\((e|exc|error|err)\)"), "raw exception text, likely sent to a caller"),
    (re.compile(r"^\s*[A-Z_]*CACHE[A-Z_]*\s*(:[^=]+)?=\s*\{\}"), "module-level cache (lives per process)"),
    (
        re.compile(
            r"\b(print|log\w*\.\w+)\((.*\{(?!len\()[^}]*\b(%s)\b[^}]*\}|(.*,)?\s*(%s)\s*[,)])" % ((SECRET_NAMES,) * 2)
        ),
        "secret or token written to stdout or a log",
    ),
]


# Imports a layer may not make: routes never reach the database, services never read the HTTP request.
# A layer is a folder of that name at any depth.
ROUTE_DIRS = {"routes", "views", "controllers"}
LAYER_RULES = [
    (
        ROUTE_DIRS,
        re.compile(
            r"^\s*(from|import)\s+((\.+|(?!django\.)\w+\.)?(db|queries|repositories)|sqlite3|psycopg2?|pymysql|sqlalchemy)\b"
        ),
        "route imports the data layer; go through a service",
    ),
    (
        {"services"},
        re.compile(r"^\s*from\s+flask\s+import\s+.*\brequest\b"),
        "service reads the HTTP request; take the values as arguments",
    ),
    (ROUTE_DIRS, re.compile(r"^\s*return\s.+,\s*[1-5]\d\d\s*$"), "HTTP status as a bare number; use http.HTTPStatus"),
]
SOURCE_RULES = [
    (
        re.compile(r"\b(status(_code)?\s*(==|!=|=)\s*|abort\(\s*)[1-5]\d\d\b"),
        "HTTP status as a bare number; use http.HTTPStatus",
    ),
    (MAGIC_STRING, "magic string compared; use an Enum or a named constant"),
]


def pattern_findings(repo: Path, path: str, lines: set) -> list:
    text = (repo / path).read_text(errors="replace").splitlines()
    folders = set(Path(path).parts[:-1])
    rules = ADDED_LINE_PATTERNS + [(pattern, message) for layer, pattern, message in LAYER_RULES if layer & folders]
    if is_source(path):
        # A command-line script compares the words it is given, as literals.
        script = has_main_block("\n".join(text))
        rules += [rule for rule in SOURCE_RULES if not (script and rule[0] is MAGIC_STRING)]
    sql_rule = (
        SQL_IN_CODE,
        "SQL outside a repository; put it in the shared entity repository or the module's repository.py",
    )
    outside = is_source(path) and not REPOSITORY_PATH.search(path) and any(SQL_IN_CODE.search(line) for line in text)
    if outside and has_repository_layer(repo):
        rules.append(sql_rule)
    if REPOSITORY_PATH.search(path) and not is_test(path):
        rules.append((REPOSITORY_DICT, "repository returns a dict; return a dataclass"))
    return [
        (path, row, message)
        for row in sorted(lines)
        if row <= len(text)
        for pattern, message in rules
        if pattern.search(text[row - 1])
    ]


def duplicate_constant_findings(repo: Path, path: str, lines: set) -> list:
    source = (repo / path).read_text(errors="replace")
    if has_main_block(source):
        return []
    text = source.splitlines()
    names = {
        match.group(1): row
        for row in sorted(lines)
        if row <= len(text) and (match := CONSTANT_DEF.match(text[row - 1]))
    }
    if not names:
        return []
    found = []
    others = [p for p in python_files(repo) if p != path and is_source(p)]
    for name, row in names.items():
        pattern = re.compile(rf"^{name}\s*(:[^=]+)?=(?!=)", re.M)
        texts = ((p, (repo / p).read_text(errors="replace")) for p in others)
        home = next((p for p, other in texts if pattern.search(other) and not has_main_block(other)), None)
        if home:
            found.append((path, row, f"constant {name} is already defined in {home}; import it"))
    return found


def comment_and_name_findings(repo: Path, path: str, lines: set) -> list:
    text = (repo / path).read_text(errors="replace").splitlines()
    found = []
    for row in sorted(lines):
        if row > len(text):
            continue
        line = text[row - 1]
        comment = line.split("#", 1)[1] if "#" in line and not re.search(r"[\"'].*#.*[\"']", line) else ""
        found += [(path, row, message) for pattern, message in COMMENT_RULES if comment and pattern.search(comment)]
        if SINGLE_LETTER_NAME.match(line):
            found.append((path, row, "single-letter name; say what the value is"))
    return found


def has_repository_layer(repo: Path) -> bool:
    return any(REPOSITORY_PATH.search(p) and is_source(p) for p in python_files(repo))




def type_findings(repo: Path, files: list) -> list:
    """mypy on the changed files only, its imports followed silently, so old untyped code adds no noise."""
    config = []
    if not is_trusted(repo, from_parent=True):
        # a repo's mypy config can name plugins, which mypy imports and runs
        config = ["--config-file=/dev/null"]
        print(how_to_trust(repo), file=sys.stderr)
    cmd = [
        "uvx",
        "mypy",
        *config,
        "--ignore-missing-imports",
        "--follow-imports=silent",
        "--check-untyped-defs",
        "--disallow-untyped-defs",
        "--no-error-summary",
        "--show-error-codes",
        *files,
    ]
    try:
        run = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=MYPY_TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise ToolFailedError(f"mypy: timed out after {MYPY_TIMEOUT} s") from error
    found = []
    for line in run.stdout.splitlines():
        match = re.match(r"(.+?):(\d+): error: (.*)", line)
        if match:
            found.append((match.group(1), int(match.group(2)), f"type: {match.group(3)}"))
    if run.returncode not in (0, 1) and not found:
        raise ToolFailedError(f"mypy: {(run.stderr or run.stdout).strip()}")
    return found


def typed_findings(repo: Path, changed: dict) -> tuple[list, str]:
    """mypy's findings on the changed lines, and why it could not run, so ruff's findings are kept either way."""
    source = sorted(path for path in changed if is_source(path))
    if not source:
        return [], ""
    try:
        found = type_findings(repo, source)
    except ToolFailedError as error:
        return [], f"{error}"
    return [finding for finding in found if finding[1] in changed.get(finding[0], ())], ""


def file_findings(repo: Path, path: str, lines: set) -> list:
    found = []
    if not is_test(path):
        found += size_findings(repo, path, lines)
        found += comment_and_name_findings(repo, path, lines)
        found += wrapper_findings(repo, path, lines)
        if is_source(path):
            found += duplicate_constant_findings(repo, path, lines)
    return found + pattern_findings(repo, path, lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--file", help="report only this repo-relative path")
    parser.add_argument("--fix-format", action="store_true", help="reformat the added line ranges first")
    args = parser.parse_args()
    changed = added_lines(args.repo, args.base)
    if args.file:
        changed = {path: lines for path, lines in changed.items() if path == args.file}
    if args.fix_format:
        for path, lines in changed.items():
            format_ranges(args.repo, path, lines)
        changed = {path: added_lines(args.repo, args.base).get(path, lines) for path, lines in changed.items()}
    if not changed:
        print("py_quality: no Python changes")
        return 0
    findings = [
        finding
        for finding in ruff_findings(args.repo, sorted(changed))
        if finding[1] in changed.get(finding[0], ())
        and not (is_test(finding[0]) and finding[2].startswith(TEST_ONLY_NOISE))
    ]
    types, failure = typed_findings(args.repo, changed)
    findings += types
    for path, lines in changed.items():
        if (args.repo / path).exists():
            findings += file_findings(args.repo, path, lines)
    for path, row, message in sorted(set(findings)):
        print(f"{path}:{row}: {message}")
    print(f"py_quality: {len(set(findings))} finding(s) in {len(changed)} changed file(s)")
    if failure:
        print(f"py_quality could not run: {failure}".replace("\n", " "), file=sys.stderr)
        return 1 if findings else 2
    return 1 if findings else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ToolFailedError, OSError, subprocess.TimeoutExpired) as error:
        print(f"py_quality could not run: {error}".replace("\n", " "), file=sys.stderr)
        sys.exit(2)
