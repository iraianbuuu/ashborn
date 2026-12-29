"""Refuse files and commits that hold private terms, internal addresses, home paths or secrets.

Private terms are one regex per line in .private-terms, which git ignores.
With --history, commits not yet pushed are checked too, author emails included.
With --generic, .private-terms is not needed: only the built-in patterns run (CI).
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TERMS = ROOT / ".private-terms"
GENERIC = (
    r"/Users/\w",
    r"/home/\w",
    r"\b(?:10\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b",
    r"(?<![\w.+-])(?!(?:git|noreply)@)[\w.+-]+@(?!example\.|users\.noreply\.)(?:[\w-]+\.)+[a-z]{2,}\b",
    r"\b[\w-]+\.internal\b",
    r"\w+://[^\s:/@]+:[^\s@/]+@",
    r"\bgithub_pat_\w{20,}",
    r"\bxox[abpr]-[\w-]{10,}",
    r"\bAIza[\w-]{30,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bgh[pousr]_\w{20,}",
    r"\bsk-[\w-]{20,}",
    r"BEGIN [A-Z ]*PRIVATE KEY",
)


def find_leaks(text: str, patterns: list[re.Pattern[str]]) -> list[tuple[int, str]]:
    return [
        (number, match.group())
        for number, line in enumerate(text.splitlines(), 1)
        for pattern in patterns
        if (match := pattern.search(line))
    ]


def scan_files(patterns: list[re.Pattern[str]]) -> tuple[int, bool]:
    """Print every leak in the tracked and new files; return how many files there are and whether one leaked."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    names = [name for name in listed.split("\0") if name and (ROOT / name).is_file()]
    failed = False
    for name in names:
        data = (ROOT / name).read_bytes()
        binary = b"\0" in data[:8000]
        if binary:
            print(f"{name}: binary, look at it yourself")
        text = "" if binary else data.decode(errors="replace")
        for number, found in find_leaks(name, patterns) + find_leaks(text, patterns):
            failed = True
            print(f"{name}:{number}: {found}")
    return len(names), failed


def scan_history(patterns: list[re.Pattern[str]]) -> bool:
    """Print every leak in the commits not yet pushed."""
    history = subprocess.run(
        [
            "git",
            "log",
            "--branches",
            "--tags",
            "--not",
            "--remotes",
            "-p",
            "--format=%h %ae %ce%n%B",
            # a diff sign before an @ would read as the start of an email address
            "--output-indicator-new= ",
            "--output-indicator-old= ",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout
    leaks = find_leaks(history, patterns)
    for number, found in leaks:
        print(f"history:{number}: {found}")
    return bool(leaks)


def main() -> int:
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", TERMS.name], cwd=ROOT, capture_output=True)
    if tracked.returncode == 0:
        print(f"{TERMS.name} is tracked by git; run: git rm --cached {TERMS.name}")
        return 2
    terms = [line for line in TERMS.read_text().splitlines() if line.strip()] if TERMS.exists() else []
    if not terms and "--generic" not in sys.argv:
        print(f"{TERMS.name} is missing or empty: add one private regex per line")
        return 2
    patterns = [re.compile(p, re.I) for p in (*GENERIC, *terms)]
    count, failed = scan_files(patterns)
    if "--history" in sys.argv:
        failed = scan_history(patterns) or failed
    print(f"{count} files checked, {'leaks found' if failed else 'no leaks'}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
