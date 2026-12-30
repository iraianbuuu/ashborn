#!/usr/bin/env python3
"""Lint the UI lines a diff adds, so old code is never flagged.

usage: ui_lint.py [--repo <dir>] [--base <ref>]   (base defaults to HEAD: uncommitted and untracked work)
Rules are taken from Hallmark's gates (MIT) where they match the review checklist: theme tokens instead of
literal colours and fonts, visible keyboard focus, labelled controls, phone width, one icon library.
A line is waived with "ui-lint-ignore: <reason>" on it. Exit 1 when anything is found.
"""

import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from py_quality import DIFF_ARGS, GIT_TIMEOUT, diff_path

# The one list of script extensions; ts_quality.py, pr_quality_check.py and the commit hook read it from here.
JS_EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs")
SCRIPT_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", *JS_EXTENSIONS)
STYLE_EXTENSIONS = (".css", ".scss")
EXTENSIONS = SCRIPT_EXTENSIONS + STYLE_EXTENSIONS
# A .jsx, .tsx or style file is UI code; any other script is only when it imports React, so Node backend files pass.
REACT_IMPORT = re.compile(r"""(\bfrom\s+|\brequire\(\s*|^\s*import\s+)["']react(-dom|-native)?["'/]""", re.M)
BUILT_JS = re.compile(
    r"(^|/)(dist|build|vendor|node_modules|coverage|__generated__)/|[.-]min\.[cm]?jsx?$|\.(gen|generated|bundle)\.[cm]?jsx?$"
)
MINIFIED_LINE = 1000
WAIVER = re.compile(r"ui-lint-ignore:\s*\S.{3,}")
EMOJI = "[" + chr(0x1F300) + "-" + chr(0x1FAFF) + chr(0x2600) + "-" + chr(0x27BF) + "]"
RULES = {
    "hard-colour": re.compile(
        r"\[#[0-9a-fA-F]{3,8}\]|[\"'`]#[0-9a-fA-F]{3,8}[\"'`]|(?<![\w-])#[0-9a-fA-F]{3,8}\b(?=[^{]*;)"
    ),
    "font-literal": re.compile(r"fontFamily\s*:|font-family\s*:(?!\s*var\()|\bfont-\[['\"]"),
    "transition-all": re.compile(r"\btransition-all\b|transition\s*:\s*all\b"),
    "focus-removed": re.compile(r"(?<![\w:-])outline-none\b|outline\s*:\s*(none|0)\b"),
    "svg-unlabelled": re.compile(r"<svg\b(?![^>]*\b(aria-hidden|aria-label|aria-labelledby|role)=)"),
    "emoji-icon": re.compile(EMOJI),
    "viewport-width": re.compile(r"100vw|(?<![\w-])(min-)?w-screen\b"),
    "icon-library": re.compile(
        r"from\s+[\"'](react-icons|@heroicons|@radix-ui/react-icons|@fortawesome|@mui/icons-material|@tabler/icons)"
    ),
}
FOCUS_KEPT = re.compile(r"focus-visible:|focus:ring|:focus-visible")
CUSTOM_PROPERTY = re.compile(r"^\s*--[\w-]+\s*:|\{\s*--[\w-]+\s*:")


@dataclass
class Finding:
    path: str
    line: int
    rule: str
    text: str


def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-C", str(repo), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=GIT_TIMEOUT).stdout


def added_lines(repo: Path, base: str) -> Iterator[tuple[str, int, str]]:
    path, number = None, 0
    for line in git(repo, *DIFF_ARGS, base, "--", *[f"*{e}" for e in EXTENSIONS]).splitlines():
        if line.startswith("+++ "):
            path = diff_path(line)
        elif line.startswith("@@"):
            hunk = re.search(r"\+(\d+)", line)
            number = int(hunk.group(1)) if hunk else 0
        elif line.startswith("+") and path:
            yield path, number, line[1:]
            number += 1
    for path in git(repo, "ls-files", "-z", "--others", "--exclude-standard").split("\0"):
        if path.endswith(EXTENSIONS):
            for number, text in enumerate((repo / path).read_text(errors="replace").splitlines(), 1):
                yield path, number, text


def is_built(repo: Path, path: str) -> bool:
    """JavaScript that was minified, generated, built or copied in, so nobody edits it by hand."""
    if not path.endswith(JS_EXTENSIONS):
        return False
    if BUILT_JS.search(path):
        return True
    lines = (repo / path).read_text(errors="replace").splitlines() if (repo / path).is_file() else []
    return any("@generated" in line for line in lines[:5]) or any(len(line) > MINIFIED_LINE for line in lines)


def package_of(repo: Path, path: str) -> Path | None:
    """The nearest folder at or above the file, inside the repo, that has a package.json."""
    for folder in (repo / path).parents:
        if (folder / "package.json").exists():
            return folder
        if folder == repo:
            break
    return None


def is_ui_file(repo: Path, path: str) -> bool:
    if path.endswith((".jsx", ".tsx", *STYLE_EXTENSIONS)):
        return True
    return (repo / path).is_file() and bool(REACT_IMPORT.search((repo / path).read_text(errors="replace")))


def check_line(path: str, text: str) -> list[str]:
    if WAIVER.search(text) or Path(path).name.startswith("tailwind.config"):
        return []
    hits = [rule for rule, pattern in RULES.items() if pattern.search(text)]
    if "focus-removed" in hits and FOCUS_KEPT.search(text):
        hits.remove("focus-removed")
    if "hard-colour" in hits and CUSTOM_PROPERTY.search(text):
        hits.remove("hard-colour")
    if path.endswith((".css", ".scss")):
        hits = [h for h in hits if h not in ("svg-unlabelled", "emoji-icon", "icon-library")]
    return hits


def lint_repo(repo: Path, base: str = "HEAD") -> list[Finding]:
    lines = list(added_lines(repo, base))
    ui = {p for p in {path for path, _, _ in lines} if is_ui_file(repo, p) and not is_built(repo, p)}
    return [
        Finding(path, number, rule, text.strip()[:120])
        for path, number, text in lines
        if path in ui
        for rule in check_line(path, text)
    ]


def main(argv: list[str]) -> int:
    repo = Path(argv[argv.index("--repo") + 1]) if "--repo" in argv else Path.cwd()
    base = argv[argv.index("--base") + 1] if "--base" in argv else "HEAD"
    findings = lint_repo(repo, base)
    for finding in findings:
        print(f"{finding.path}:{finding.line} {finding.rule}: {finding.text}")
    print(
        "ui-lint: ok"
        if not findings
        else f"ui-lint: {len(findings)} found (waive a line with 'ui-lint-ignore: <reason>')"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
