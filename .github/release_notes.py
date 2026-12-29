"""Print the CHANGELOG.md section for a tag; fail when the tag, VERSION and changelog disagree."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def notes_for(tag: str, version: str, changelog: str) -> str:
    if tag != f"v{version}":
        raise ValueError(f"tag {tag} does not match VERSION {version}")
    section = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.M | re.S)
    if not section or not section.group(1).strip():
        raise ValueError(f"CHANGELOG.md has no notes for {version}")
    return section.group(1).strip()


if __name__ == "__main__":
    try:
        print(notes_for(sys.argv[1], (ROOT / "VERSION").read_text().strip(), (ROOT / "CHANGELOG.md").read_text()))
    except ValueError as error:
        sys.exit(f"release notes: {error}")
