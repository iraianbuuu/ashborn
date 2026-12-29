#!/usr/bin/env python3
"""Refuse to call a plan done while a Definition of Done item lacks proof.

usage: dod_check.py <plan.md> [--repo <git dir>]
Items live under a "Definition of Done" heading as checklist lines:
  - [ ] scenario (proof: how it will be proven)
  - [x] scenario (proof: commit, file, `command` or a number)
  - [~] scenario (dropped: reason)
Exit 0 when every item is proven or dropped with a reason, 1 otherwise.
"""
import re
import subprocess
import sys
from pathlib import Path

ITEM = re.compile(r"^\s*[-*]\s+\[([ xX~])\]\s+(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
PROOF = re.compile(r"\(proof:\s*(.+?)\)\s*$", re.I)
DROPPED = re.compile(r"\(dropped:\s*(\S.*?)\)\s*$", re.I)
SHA = re.compile(r"\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}\b")
CHECKABLE = re.compile(r"`[^`]+`|[\w./-]+\.\w+(:\d+)?|\d")


def dod_lines(text: str) -> list[str] | None:
    lines, level = [], None
    for line in text.splitlines():
        heading = HEADING.match(line)
        if level is None:
            if heading and re.search(r"definition of done", heading.group(2), re.I):
                level = len(heading.group(1))
            continue
        if heading and len(heading.group(1)) <= level:
            break
        lines.append(line)
    return lines if level is not None else None


def commit_exists(repo: Path, sha: str) -> bool:
    result = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True)
    return result.returncode == 0


def check_plan(text: str, repo: Path | None = None) -> list[str]:
    lines = dod_lines(text)
    if lines is None:
        return ["no 'Definition of Done' heading"]
    items = [m for m in map(ITEM.match, lines) if m]
    if not items:
        return ["the Definition of Done has no checklist items; write them as '- [ ] scenario (proof: how)'"]
    refusals = []
    for item in items:
        mark, body = item.group(1).lower(), item.group(2)
        if mark == " ":
            refusals.append(f"open: {body}")
        elif mark == "~":
            if not DROPPED.search(body):
                refusals.append(f"dropped without '(dropped: reason)': {body}")
        else:
            proof = PROOF.search(body)
            if not proof or not CHECKABLE.search(proof.group(1)):
                refusals.append(f"done without checkable proof (commit, file, `command` or number): {body}")
            elif repo:
                missing = [sha for sha in SHA.findall(proof.group(1)) if not commit_exists(repo, sha)]
                if missing:
                    refusals.append(f"proof names commits not in {repo}: {', '.join(missing)}: {body}")
    return refusals


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print((__doc__ or "").strip())
        return 2
    repo = Path(argv[argv.index("--repo") + 1]) if "--repo" in argv else None
    refusals = check_plan(Path(argv[0]).read_text(), repo)
    for refusal in refusals:
        print(f"REFUSED {refusal}")
    print("dod-check: ok" if not refusals else f"dod-check: {len(refusals)} refused")
    return 1 if refusals else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
