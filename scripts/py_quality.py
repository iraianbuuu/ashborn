#!/usr/bin/env python3
"""Quality gate for Python changes: ruff findings, oversized functions and files,
and a few unsafe SQL shapes, reported only on lines the diff adds.

Usage: python3 ~/.ashborn/scripts/py_quality.py --repo <checkout> [--base origin/main]
Exit 1 when anything is found.
"""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trust import how_to_trust, is_trusted  # noqa: E402

RUFF_RULES = "F,E9,B,BLE,C90,PLR0911,PLR0912,PLR0913,PLR0915,PLR2004,N8,SIM,ARG,S608,RET,ERA001,T20,PLC0415"
# A command-line script reports by printing; print stays a finding in every other file.
MAIN_BLOCK = re.compile(r"^if __name__ == ['\"]__main__['\"]:", re.M)
# Fixed prefixes and unquoted names, whatever the user's diff.noprefix, diff.mnemonicPrefix or core.quotePath say.
DIFF_ARGS = (
    "-c",
    "core.quotePath=false",
    "diff",
    "-U0",
    "--no-color",
    "--no-ext-diff",
    "--src-prefix=a/",
    "--dst-prefix=b/",
)
GIT_TIMEOUT, RUFF_TIMEOUT, MYPY_TIMEOUT = 60, 120, 120
MAX_COMPLEXITY = 10
MAX_FUNCTION_LINES = 40
MAX_FILE_LINES = 400
# Touching an old long function or file is fine; growing one by this many lines is not.
GROWTH_THRESHOLD = 10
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
# Folders whose Python is not this repo's own code, at any depth; build output only at the top.
NOT_SOURCE_DIRS = {
    "tests",
    "migrations",
    "docs",
    "examples",
    "test",
    "vendor",
    "third_party",
    ".venv",
    "venv",
    "node_modules",
    "site-packages",
    "__pycache__",
}
BUILD_DIRS = {"build", "dist"}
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


def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-C", str(repo), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=GIT_TIMEOUT).stdout


def diff_path(line: str) -> str | None:
    """The file named by a "+++ " line of a DIFF_ARGS diff; None for a deleted file."""
    name = line[4:].rstrip("\t")
    return name[2:] if name.startswith("b/") else None


class ToolFailedError(Exception):
    pass


def added_lines(repo: Path, base: str) -> dict:
    """{path: set(line numbers added or changed)} for .py files, working tree against base."""
    changed: dict = {}
    current = None
    for line in git(repo, *DIFF_ARGS, base, "--", "*.py").splitlines():
        if line.startswith("+++ "):
            current = diff_path(line)
            if current:
                changed.setdefault(current, set())
        elif line.startswith("@@") and current:
            start, _, count = re.search(r"\+(\d+)(,(\d+))?", line).groups()
            added = int(count) if count is not None else 1
            changed[current].update(range(int(start), int(start) + added))
    for path in filter(None, git(repo, "ls-files", "-z", "--others", "--exclude-standard", "--", "*.py").split("\0")):
        size = len((repo / path).read_text(errors="replace").splitlines())
        changed[path] = set(range(1, size + 1))
    return {path: lines for path, lines in changed.items() if lines and (repo / path).exists()}


def ruff_findings(repo: Path, files: list) -> list:
    cmd = [
        "uvx",
        "ruff",
        "check",
        "--isolated",
        "--output-format",
        "json",
        "--select",
        RUFF_RULES,
        "--config",
        f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
        *files,
    ]
    run = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=RUFF_TIMEOUT)
    if run.returncode not in (0, 1):
        raise ToolFailedError(f"ruff: {run.stderr.strip()}")
    out = run.stdout or "[]"
    return [
        (
            Path(item["filename"]).resolve().relative_to(repo.resolve()).as_posix(),
            item["location"]["row"],
            f"{item['code']} {item['message']}",
        )
        for item in json.loads(out)
        if item["code"] != "T201" or not MAIN_BLOCK.search(Path(item["filename"]).read_text(errors="replace"))
    ]


def size_findings(repo: Path, path: str, lines: set) -> list:
    source = (repo / path).read_text(errors="replace")
    found = []
    total = len(source.splitlines())
    if total > MAX_FILE_LINES and is_source(path) and len(lines) >= GROWTH_THRESHOLD * 2:
        found.append((path, min(lines), f"file is {total} lines (max {MAX_FILE_LINES}): split it before adding more"))
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return found + [(path, error.lineno or 1, f"syntax error: {error.msg}")]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = node.end_lineno - node.lineno + 1
            added = len(lines & set(range(node.lineno, node.end_lineno + 1)))
            if span > MAX_FUNCTION_LINES and (added == span or added >= GROWTH_THRESHOLD):
                found.append((path, node.lineno, f"function {node.name} is {span} lines (max {MAX_FUNCTION_LINES})"))
    return found


def forwarded_call(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.Call | None:
    """The call a function's only statement makes, docstring aside; None when the body does anything else."""
    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], (ast.Return, ast.Expr)):
        return None
    return body[0].value if isinstance(body[0].value, ast.Call) else None


def only_forwards(node: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call) -> bool:
    params = [
        a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs if a.arg not in ("self", "cls")
    ]
    passed = [a.id for a in call.args if isinstance(a, ast.Name)]
    passed += [k.value.id for k in call.keywords if isinstance(k.value, ast.Name) and k.arg == k.value.id]
    return bool(params) and len(passed) == len(call.args) + len(call.keywords) and sorted(passed) == sorted(params)


def wrapper_findings(repo: Path, path: str, lines: set) -> list:
    try:
        tree = ast.parse((repo / path).read_text(errors="replace"))
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if (
            not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            or node.decorator_list
            or node.name.startswith("__")
        ):
            continue
        call = forwarded_call(node)
        if call and set(range(node.lineno, node.end_lineno + 1)) <= lines and only_forwards(node, call):
            found.append(
                (
                    path,
                    node.lineno,
                    f"function {node.name} only passes its arguments to {ast.unparse(call.func)}; call that directly",
                )
            )
    return found


def pattern_findings(repo: Path, path: str, lines: set) -> list:
    text = (repo / path).read_text(errors="replace").splitlines()
    folders = set(Path(path).parts[:-1])
    rules = ADDED_LINE_PATTERNS + [(pattern, message) for layer, pattern, message in LAYER_RULES if layer & folders]
    if is_source(path):
        rules += SOURCE_RULES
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
    text = (repo / path).read_text(errors="replace").splitlines()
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
        home = next((p for p in others if pattern.search((repo / p).read_text(errors="replace"))), None)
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


def format_ranges(repo: Path, path: str, lines: set) -> None:
    """ruff format applied only to the line ranges the diff adds, quotes left as the file has them.
    Ranges run bottom-up so a reformat cannot shift the ranges still to come."""
    for start, end in reversed(ranges(sorted(lines))):
        subprocess.run(
            [
                "uvx",
                "ruff",
                "format",
                "--isolated",
                "--line-length",
                "120",
                "--config",
                "format.quote-style='preserve'",
                "--range",
                f"{start}-{end}",
                path,
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=RUFF_TIMEOUT,
        )


def ranges(numbers: list) -> list:
    spans = []
    for number in numbers:
        if spans and number == spans[-1][1] + 1:
            spans[-1][1] = number
        else:
            spans.append([number, number])
    return spans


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


def is_test(path: str) -> bool:
    name = Path(path).name
    in_test_folder = any(folder in ("tests", "test") for folder in Path(path).parts[:-1])
    return in_test_folder or name == "tests.py" or name.startswith("test_") or name.endswith("_test.py")


def is_source(path: str) -> bool:
    """A .py file that is this repo's own code: what size, naming, type, coverage and mutation checks judge."""
    parts = Path(path).parts
    return (
        path.endswith(".py")
        and not is_test(path)
        and parts[-1] not in ("conftest.py", "setup.py")
        and not parts[-1].endswith(("_pb2.py", "_pb2_grpc.py"))
        and not NOT_SOURCE_DIRS.intersection(parts[:-1])
        and not (len(parts) > 1 and parts[0] in BUILD_DIRS)
    )


def python_files(repo: Path) -> list:
    """Repo-relative paths of every .py file, hidden folders and virtualenvs left out."""
    found = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = [
            folder
            for folder in dirs
            if not folder.startswith(".")
            and folder not in ("node_modules", "venv", "site-packages")
            and not (Path(root) / folder / "pyvenv.cfg").exists()
        ]
        found += [(Path(root) / name).relative_to(repo).as_posix() for name in names if name.endswith(".py")]
    return sorted(found)


def has_repository_layer(repo: Path) -> bool:
    return any(REPOSITORY_PATH.search(p) and is_source(p) for p in python_files(repo))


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
