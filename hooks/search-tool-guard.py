#!/usr/bin/env python3
"""PreToolUse hook for Bash: refuse grep, egrep, fgrep, sed and awk; the user's rule is rg for search."""
import json
import re
import sys

BANNED = re.compile(r"(?:^|[|;&(`]|\$\()\s*(?:sudo\s+)?(grep|egrep|fgrep|sed|awk|gawk)\b")


def refusal(command: str) -> str | None:
    match = BANNED.search(command)
    if not match:
        return None
    return (f"'{match.group(1)}' is not used here: search with rg (rg -n, rg -c, rg -o), read lines with the Read tool "
            "or python, and use LSP (findReferences, goToDefinition) for symbols.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        assert refusal("grep -rn foo src")
        assert refusal("cat a | sed -n 1,5p")
        assert refusal("git log | awk '{print $1}'")
        assert refusal("x=$(grep foo f)")
        assert not refusal("rg -n grep src")
        assert not refusal("git grep -n foo")
        assert not refusal("python3 scripts/sed_helper.py")
        print("ok")
        sys.exit(0)
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    reason = refusal(command)
    if reason:
        print(reason, file=sys.stderr)
        sys.exit(2)
