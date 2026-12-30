#!/usr/bin/env python3
"""Check skill and agent definitions, and the skill and agent names that instruction tables point at.

usage: skill_lint.py [--project <repo root>]
Checks ~/.claude and ~/.agents, plugin skills under ~/.claude/plugins/cache, and the project's skills and agents
(at its root and under .claude and .agents). In CLAUDE.md and AGENTS.md, only tables with a Use, Agent or Skill
column are read. Names in ~/.ashborn/state/skill_lint_ignore.txt (one per line) are built-in skills or other names
that are not files. Exit 1 on any error.
"""

import argparse
import re
import sys
from pathlib import Path

MAX_DESCRIPTION = 1024
BLOCK_MARK = re.compile(r"[>|][-+\d]*")
LINK = re.compile(r"\]\(([^)\s]+)\)")
NAME_TOKEN = re.compile(r"`/?((?:[a-z0-9]+-)*[a-z0-9]+:)?([a-z0-9]+(?:-[a-z0-9]+)+)`")


def frontmatter(text: str) -> dict[str, str] | None:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    fields: dict[str, str] = {}
    block = None  # the key whose value is the indented lines under a ">" or "|"
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if block and (not line.strip() or line.startswith((" ", "\t"))):
            fields[block] = f"{fields[block]} {line.strip()}".strip()
        elif sep and not line.startswith((" ", "\t")):
            key, value = key.strip(), value.strip()
            block = key if BLOCK_MARK.fullmatch(value) else None
            fields[key] = "" if block else unquoted(value)
    return fields


def unquoted(value: str) -> str:
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        inner = value[1:-1]
        return inner.replace("''", "'") if value[0] == "'" else inner
    return value


def broken_links(path: Path, text: str) -> list[str]:
    errors = []
    prose = re.sub(r"(?ms)^```.*?^```", "", text)  # template links inside code fences are examples, not links
    for target in LINK.findall(prose):
        if re.match(r"^(https?:|mailto:|#|/)", target) or "<" in target or not re.search(r"\.\w+(#.*)?$", target):
            continue
        if not (path.parent / target.split("#")[0]).exists():
            errors.append(f"{path}: link to missing {target}")
    return errors


def check_definition(path: Path, expected: str) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    meta = frontmatter(text)
    if meta is None:
        return [f"{path}: no frontmatter"]
    errors = []
    if meta.get("name") != expected:
        errors.append(f"{path}: name '{meta.get('name')}' does not match '{expected}'")
    if not meta.get("description"):
        errors.append(f"{path}: no description")
    elif len(meta["description"]) > MAX_DESCRIPTION:
        errors.append(f"{path}: description over 1024 characters")
    return errors + broken_links(path, text)


def unknown_names(doc: Path, known: set[str]) -> list[str]:
    errors, names_skills = [], None
    for number, line in enumerate(doc.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.startswith("|"):
            names_skills = None
        elif names_skills is None:
            names_skills = bool(re.search(r"\|\s*(Use|Agent|Skill)\s*\|", line))
        elif names_skills:
            errors += [
                f"{doc}:{number}: names '{prefix}{name}', which is no installed skill or agent"
                for prefix, name in NAME_TOKEN.findall(line)
                if f"{prefix}{name}" not in known and name not in known
            ]
    return errors


def lint(
    skill_roots: list[Path], agent_roots: list[Path], plugin_roots: list[Path], docs: list[Path], ignore: set[str]
) -> list[str]:
    definitions = [(path, path.parent.name) for root in skill_roots for path in sorted(root.glob("*/SKILL.md"))]
    definitions += [(path, path.stem) for root in agent_roots for path in sorted(root.glob("*.md"))]
    errors = [error for path, name in definitions for error in check_definition(path, name)]
    known = ignore | {name for _, name in definitions}
    for root in plugin_roots:
        for skill in root.glob("*/*/*/skills/*/SKILL.md"):
            known |= {skill.parent.name, f"{skill.parents[3].name}:{skill.parent.name}"}
    return errors + [error for doc in docs if doc.exists() for error in unknown_names(doc, known)]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    project, home = parser.parse_args(argv).project, Path.home()
    ignore_file = home / ".ashborn/state/skill_lint_ignore.txt"
    ignore = set(ignore_file.read_text(encoding="utf-8").split()) if ignore_file.exists() else set()
    roots = [home / ".claude", home / ".agents", project, project / ".claude", project / ".agents"]
    errors = lint(
        [root / "skills" for root in roots],
        [root / "agents" for root in roots],
        [home / ".claude/plugins/cache"],
        [home / ".claude/CLAUDE.md", project / "CLAUDE.md", project / "AGENTS.md"],
        ignore,
    )
    for error in errors:
        print(error)
    print(f"skill-lint: {len(errors)} errors" if errors else "skill-lint: ok")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
