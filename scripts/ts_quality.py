#!/usr/bin/env python3
"""Gate the TypeScript and JavaScript lines a diff adds, for Node and React repos, so old code is never flagged.

usage: ts_quality.py [--repo <dir>] [--base <ref>]   (base defaults to HEAD: uncommitted and untracked work)
Rules: explicit any (TypeScript only), console.log outside tests, commented-out code, comment rules shared with py_quality, an empty or log-only
catch, a function crossing 40 lines, 5 parameters or complexity 10, a file crossing 400, and tsc errors on added lines
(JavaScript only when tsconfig.json or jsconfig.json sets checkJs). Minified, generated, built and vendored JavaScript
is skipped. Function, file and catch limits need typescript in the repo's node_modules.
A line is waived with "ts-quality-ignore: <reason>" on it or on the line above. Exit 1 when anything is found.
"""

import difflib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from py_quality import COMMENT_RULES
from trust import how_to_trust, is_trusted
from ui_lint import JS_EXTENSIONS, SCRIPT_EXTENSIONS, added_lines, git, is_built, package_of

TEST_FILE = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$|(^|/)(tests?|__tests__|e2e)/")
# Tool config files compare option strings and numbers by design.
JS_CONFIG = re.compile(r"(\.config|(^|/)\.\w+rc)\.[cm]?js$")
WAIVER = re.compile(r"ts-quality-ignore:\s*\S.{3,}")
ANY = re.compile(r":\s*any\b|\bas\s+any\b|<any>|\bany\[\]|[<,]\s*any\s*[>,\]]")
CONSOLE_LOG = re.compile(r"\bconsole\.log\(")
HTTP_STATUS = re.compile(
    r"\.(status|sendStatus|code)\(\s*[1-5]\d\d\s*\)|\b(status|statusCode)\s*(===|!==|==|!=|:|=)\s*[1-5]\d\d\b"
)
COMMENT = re.compile(r"//(.*)|/\*(.*)|^\s*\*(.*)")
MAGIC_STRING = re.compile(r"(===|!==|==|!=)\s*['\"][A-Za-z][\w-]*['\"]|['\"][A-Za-z][\w-]*['\"]\s*(===|!==|==|!=)")
CONSTANT_DEF = re.compile(r"^\s*(export\s+)?const\s+([A-Z][A-Z0-9_]{2,})\s*[:=]")
COMMENTED_CODE = re.compile(
    r"^\s*((const|let|var|return|import|export|await|throw)\b|(if|for|while|switch)\s*\(|\}|[\w.$]+\s*\(.*\)\s*;?\s*$|[\w.$\[\]'\"]+\s*[-+*/]?=[^=].*;\s*$)"
)
TSC_LINE = re.compile(r"^(.+?)\((\d+),\d+\): error (TS\d+: .*)$")
FUNCTION_LIMIT, FILE_LIMIT, PARAMETER_LIMIT, COMPLEXITY_LIMIT = 40, 400, 5, 10
SPANS = Path(__file__).with_name("ts_spans.mjs")
NO_TYPESCRIPT_EXIT = 3
TOOL_TIMEOUT = 240


class NoTypescriptError(Exception):
    pass


def changed(repo: Path, base: str) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for path, number, _ in added_lines(repo, base):
        if path.endswith(SCRIPT_EXTENSIONS) and not path.endswith((".d.ts", ".gen.ts")) and not is_built(repo, path):
            out.setdefault(path, set()).add(number)
    return out


def line_findings(path: str, text: str) -> list[tuple[str, str]]:
    match = COMMENT.search(text)
    code = text[: match.start()] if match else text
    comment = next((g for g in match.groups() if g), "") if match else ""
    found = [("any", "explicit any; name the type")] if not path.endswith(JS_EXTENSIONS) and ANY.search(code) else []
    if match and match.group(1) is not None and COMMENTED_CODE.search(match.group(1)):
        found.append(("commented-out-code", "commented-out code; delete it, git keeps the history"))
    if not TEST_FILE.search(path):
        if CONSOLE_LOG.search(code):
            found.append(("console-log", "console.log left in source; use the logger or remove it"))
        config = JS_CONFIG.search(path)
        if not config and MAGIC_STRING.search(code) and not re.search(r"\btypeof\b|NODE_ENV", code):
            found.append(("magic-string", "magic string compared; use an enum or a named constant"))
        if not config and HTTP_STATUS.search(code):
            found.append(("http-status-number", "HTTP status as a bare number; use the repo's HttpStatus enum"))
    found += [("comment", message) for pattern, message in COMMENT_RULES if comment and pattern.search(comment)]
    return found


def spans(repo: Path, files: list[Path]) -> dict:
    if not files:
        return {}
    try:
        cmd = ["node", str(SPANS), str(repo), *map(str, files)]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=TOOL_TIMEOUT)
    except FileNotFoundError:
        raise NoTypescriptError from None
    if out.returncode == NO_TYPESCRIPT_EXIT:
        raise NoTypescriptError
    out.check_returncode()
    return json.loads(out.stdout)


def base_copies(repo: Path, base: str, paths: list[str], tmp: Path) -> dict[str, Path]:
    copies = {}
    for i, path in enumerate(paths):
        cmd = ["git", "-C", str(repo), "show", f"{base}:{path}"]
        shown = subprocess.run(cmd, capture_output=True, text=True, timeout=TOOL_TIMEOUT)
        if shown.returncode == 0:
            copies[path] = tmp / f"{i}{Path(path).suffix}"
            copies[path].write_text(shown.stdout)
    return copies


def function_findings(path: str, function: dict, before: dict | None) -> list[tuple[str, int, str, str]]:
    """A limit counts only when this change crosses it; a function already over it is left to review."""
    before = before or {}
    size = function["end"] - function["start"] + 1
    old_size = before["end"] - before["start"] + 1 if before else 0
    params, complexity = function["params"], function["complexity"]
    checks = [
        ("function-length", size, old_size, FUNCTION_LIMIT, f"is {size} lines"),
        ("parameters", params, before.get("params", 0), PARAMETER_LIMIT, f"has {params} parameters"),
        ("complexity", complexity, before.get("complexity", 0), COMPLEXITY_LIMIT, f"has complexity {complexity}"),
    ]
    return [
        (path, function["start"], rule, f"{function['name']} {said} (limit {limit})")
        for rule, value, old, limit, said in checks
        if value > limit >= old
    ]


def base_lines(old: str, new: str) -> dict[int, int]:
    """New line number to the base line it came from, for unchanged and rewritten lines."""
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    return {
        new_start + offset + 1: old_start + offset + 1
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes()
        if tag in ("equal", "replace")
        for offset in range(min(old_end - old_start, new_end - new_start))
    }


def earlier_function(function: dict, now: list[dict], before: list[dict], lines: dict[int, int]) -> dict | None:
    """The base version: same name on the line this one came from, else the only function of that name."""
    same = [old for old in before if old["name"] == function["name"]]
    for old in same:
        if old["start"] == lines.get(function["start"]):
            return old
    unique = len(same) == 1 and sum(other["name"] == function["name"] for other in now) == 1
    return same[0] if unique else None


def spans_by_package(repo: Path, files: dict[str, Path]) -> tuple[dict[str, dict], bool]:
    """({path: spans}, a package had no typescript); each file is parsed by its own package's typescript."""
    groups: dict[Path, dict[str, Path]] = {}
    for path, file in files.items():
        groups.setdefault(package_of(repo, path) or repo, {})[path] = file
    found, missing = {}, False
    for package, group in groups.items():
        try:
            parsed = spans(package, list(group.values()))
        except NoTypescriptError:
            missing = True
            continue
        found.update({path: parsed[str(file)] for path, file in group.items()})
    return found, missing


def file_structure(path: str, added: set[int], now: dict, copy: tuple) -> list[tuple[str, int, str, str]]:
    before, lines = copy
    old_functions = (before or {}).get("functions", [])
    found = []
    for function in now["functions"]:
        touched = any(function["start"] <= n <= function["end"] for n in added)
        if touched and not TEST_FILE.search(path):
            earlier = earlier_function(function, now["functions"], old_functions, lines)
            found += function_findings(path, function, earlier)
    if now["lines"] > FILE_LIMIT and (before is None or before["lines"] <= FILE_LIMIT):
        found.append((path, min(added), "file-length", f"file is {now['lines']} lines (limit {FILE_LIMIT})"))
    for catch in now["catches"]:
        if catch["line"] in added:
            message = "error is swallowed; rethrow, return a failure, or handle it"
            found.append((path, catch["line"], catch["kind"], message))
    return found


def structure_findings(
    repo: Path, base: str, lines: dict[str, set[int]]
) -> tuple[list[tuple[str, int, str, str]], bool]:
    """(findings, some file was left unchecked for want of typescript)."""
    with tempfile.TemporaryDirectory() as tmp:
        copies = base_copies(repo, base, sorted(lines), Path(tmp))
        head, missing = spans_by_package(repo, {path: repo / path for path in sorted(lines)})
        old, _ = spans_by_package(repo, copies)
        found = []
        for path, added in lines.items():
            if path not in head:
                continue
            moved = {}
            if path in copies:
                moved = base_lines(copies[path].read_text(), (repo / path).read_text(errors="replace"))
            found += file_structure(path, added, head[path], (old.get(path), moved))
    return found, missing


CONFIGS = ("tsconfig.json", "jsconfig.json")


def tool_output(cmd: list[str], folder: Path) -> str:
    return subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=TOOL_TIMEOUT).stdout


def shown_config(tsc: Path, folder: Path, config: str) -> dict:
    """The config as tsc resolves it, "extends" included."""
    try:
        return json.loads(tool_output([str(tsc), "--showConfig", "-p", config], folder))
    except ValueError:
        return {}


def with_references(tsc: Path, folder: Path, config: str) -> list[str]:
    """The config and the projects it references: a Vite-style top config checks nothing by itself."""
    found = [config]
    for reference in shown_config(tsc, folder, config).get("references", []):
        path = reference["path"]
        found.append(path if (folder / path).is_file() else f"{path}/tsconfig.json")
    return found


def package_type_errors(repo: Path, package: Path, paths: set[str]) -> list[tuple[str, int, str, str]]:
    """tsc on one package's files; paths and the returned findings are relative to the package."""
    folders = [package, *package.parents]
    candidates = [folder / "node_modules/.bin/tsc" for folder in folders if folder.is_relative_to(repo)]
    tsc = next((candidate for candidate in candidates if candidate.exists()), None)
    scripts = {p for p in paths if p.endswith(JS_EXTENSIONS)}
    typed = paths - scripts
    if typed and not (tsc and (package / "tsconfig.json").exists()):
        print("tsc: skipped (no tsconfig.json or node_modules/.bin/tsc)")
    config = next((c for c in CONFIGS if (package / c).exists()), None)
    if not (tsc and config):
        return []
    found = []
    for project in with_references(tsc, package, config):
        wanted = typed if config == "tsconfig.json" else set()
        if scripts and shown_config(tsc, package, project).get("compilerOptions", {}).get("checkJs"):
            wanted = wanted | scripts
        if not wanted:
            continue
        out = tool_output([str(tsc), "--noEmit", "--pretty", "false", "-p", project], package)
        hits = [TSC_LINE.match(line) for line in out.splitlines()]
        found += [(m[1], int(m[2]), "tsc", m[3]) for m in hits if m and m[1] in wanted]
    return found


def config_folder(repo: Path, path: str) -> Path:
    """The nearest folder with a config, from the file's package up to the repo; the package itself when none has one."""
    package = package_of(repo, path) or repo
    configs = CONFIGS if path.endswith(JS_EXTENSIONS) else CONFIGS[:1]
    folders = [folder for folder in (package, *package.parents) if folder.is_relative_to(repo)]
    return next((f for f in folders if any((f / c).exists() for c in configs)), package)


def tsc_findings(repo: Path, paths: set[str]) -> list[tuple[str, int, str, str]]:
    packages: dict[Path, set[str]] = {}
    for path in paths:
        package = config_folder(repo, path)
        packages.setdefault(package, set()).add((repo / path).relative_to(package).as_posix())
    found: set[tuple[str, int, str, str]] = set()
    for package, files in packages.items():
        for path, number, rule, message in package_type_errors(repo, package, files):
            found.add(((package / path).relative_to(repo).as_posix(), number, rule, message))
    return sorted(found)


def duplicate_constants(repo: Path, lines: dict[str, set[int]]) -> list[tuple[str, int, str, str]]:
    patterns = [f"*{e}" for e in SCRIPT_EXTENSIONS]
    listed = git(repo, "ls-files", "-z", "--", *patterns).split("\0")
    tracked = [
        name
        for name in listed
        if name and not name.endswith(".d.ts") and not TEST_FILE.search(name) and not is_built(repo, name)
    ]
    found = []
    for path, added in lines.items():
        if TEST_FILE.search(path) or JS_CONFIG.search(path):
            continue
        text = (repo / path).read_text(errors="replace").splitlines()
        for row in sorted(added):
            match = CONSTANT_DEF.match(text[row - 1]) if row <= len(text) else None
            if not match:
                continue
            name = match.group(2)
            pattern = re.compile(rf"^\s*(export\s+)?const\s+{name}\s*[:=]", re.M)
            home = next(
                (
                    other
                    for other in tracked
                    if other != path
                    and (repo / other).exists()
                    and pattern.search((repo / other).read_text(errors="replace"))
                ),
                None,
            )
            if home:
                found.append((path, row, "duplicate-constant", f"{name} is already defined in {home}; import it"))
    return found


def waived(repo: Path, path: str, number: int) -> bool:
    text = (repo / path).read_text(errors="replace").splitlines()
    return any(WAIVER.search(text[row - 1]) for row in (number, number - 1) if 0 < row <= len(text))


def line_rule_findings(repo: Path, path: str, added: set[int]) -> list[tuple[str, int, str, str]]:
    text = (repo / path).read_text(errors="replace").splitlines()
    return [
        (path, row, rule, message)
        for row in sorted(added)
        if row <= len(text)
        for rule, message in line_findings(path, text[row - 1])
    ]


def project_findings(repo: Path, base: str, lines: dict[str, set[int]]) -> list[tuple[str, int, str, str]]:
    """Function shapes and type errors, both from the repo's own typescript."""
    found, missing = structure_findings(repo, base, lines)
    if missing:
        print("function, file and catch limits not run: needs typescript in the repo's node_modules (and node)")
    return found + [item for item in tsc_findings(repo, set(lines)) if item[1] in lines[item[0]]]


def gate(repo: Path, base: str = "HEAD") -> list[tuple[str, int, str, str]]:
    lines = changed(repo, base)
    found = []
    for path, added in lines.items():
        found += line_rule_findings(repo, path, added)
    found += duplicate_constants(repo, lines)
    if is_trusted(repo, from_parent=True):
        found += project_findings(repo, base, lines)
    elif lines:
        print(how_to_trust(repo), file=sys.stderr)
    return sorted(item for item in found if not waived(repo, item[0], item[1]))


def main(argv: list[str]) -> int:
    repo = Path(argv[argv.index("--repo") + 1]).resolve() if "--repo" in argv else Path.cwd()
    base = argv[argv.index("--base") + 1] if "--base" in argv else "HEAD"
    try:
        findings = gate(repo, base)
    except subprocess.TimeoutExpired as error:
        print(f"ts-quality could not run: {error}", file=sys.stderr)
        return 2
    for path, number, rule, message in findings:
        print(f"{path}:{number} {rule}: {message}")
    print(
        "ts-quality: ok"
        if not findings
        else f"ts-quality: {len(findings)} found (waive a line with 'ts-quality-ignore: <reason>')"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
