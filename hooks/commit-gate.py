#!/usr/bin/env python3
"""PreToolUse gate on `git commit` and `git push`: after the last code edit in this session there must be
a passing test/lint/build run and a review subagent, and the commit must not be chained
onto the test command. Docs-only and .claude/ commits are exempt, and an Edit that only
changes comments or blank lines does not count as a code edit."""

import contextlib
import json
import os
import re
import sys
from pathlib import Path
from typing import NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from git_command import commit_files, git_calls, passes_only_if_tests_pass, runs_tests  # noqa: E402

EXEMPT = re.compile(r"(\.(md|txt)$|^\.claude/|/\.claude/)")
COMMENT_LINE = re.compile(r"^\s*(#|//|/\*|\*|\*/|$)")


def deny(reason: str) -> NoReturn:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    sys.exit(0)


def events(transcript: str) -> tuple[list[dict], dict[str | None, bool]]:
    results: dict[str | None, bool] = {}
    calls = []
    with open(transcript, errors="ignore") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            content = (entry.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    calls.append(block)
                elif block.get("type") == "tool_result":
                    results[block.get("tool_use_id")] = bool(block.get("is_error"))
    return calls, results


def comment_only(call: dict) -> bool:
    """An Edit whose added and removed lines are all comments or blank lines."""
    if call.get("name") != "Edit":
        return False
    inp = call.get("input") or {}
    old = (inp.get("old_string") or "").splitlines()
    new = (inp.get("new_string") or "").splitlines()
    changed = set(old) ^ set(new)
    return bool(changed) and all(COMMENT_LINE.match(line) for line in changed)


def code_edit(call: dict) -> bool:
    return (
        call.get("name") in ("Edit", "Write", "NotebookEdit")
        and not EXEMPT.search(str((call.get("input") or {}).get("file_path", "")))
        and not comment_only(call)
    )


def needs_gate(
    gated: list[tuple[int, tuple[str, list[str], str, int]]], calls_made: list[tuple[str, list[str], str, int]]
) -> str | None:
    """The first gated git action that is not exempt, or None."""
    for index, (action, args, repo, _) in gated:
        # a push is never exempt: what is staged says nothing about the commits it sends
        if action == "push":
            return action
        files = commit_files(repo, calls_made[:index], args)
        if not files or not all(EXEMPT.search(name) for name in files):
            return action
    return None


def passed_tests(call: dict, results: dict[str | None, bool]) -> bool:
    return (
        call.get("name") == "Bash"
        and passes_only_if_tests_pass((call.get("input") or {}).get("command", ""))
        and results.get(call.get("id")) is False
    )


def is_review(call: dict) -> bool:
    named = call.get("name") in ("Agent", "Task")
    return named and bool(re.search(r"review", json.dumps(call.get("input") or {}), re.I))


def missing_evidence(transcript: str) -> list[str]:
    """What the session still lacks since its last code edit; empty without a code edit."""
    calls, results = events(transcript)
    last_edit = max((i for i, call in enumerate(calls) if code_edit(call)), default=-1)
    if last_edit < 0:
        return []
    after = calls[last_edit + 1 :]
    missing = []
    if not any(passed_tests(call, results) for call in after):
        missing.append("a passing test/lint/build run")
    if not any(is_review(call) for call in after):
        missing.append("the pre-commit review subagent (~/.ashborn/rules/review-rules.md)")
    return missing


def main() -> None:
    data = json.load(sys.stdin)
    cmd = (data.get("tool_input") or {}).get("command") or ""
    calls_made = git_calls(cmd, data.get("cwd") or os.getcwd())
    gated = [
        (index, call)
        for index, call in enumerate(calls_made)
        if call[0] in ("commit", "push") and "--dry-run" not in call[1]
    ]
    if not gated:
        return
    if runs_tests(cmd):
        deny(f"Run the tests in their own call, read the result, then {gated[0][1][0]} in a separate call.")
    action = needs_gate(gated, calls_made)
    transcript = data.get("transcript_path")
    if not action or not transcript or not os.path.exists(transcript):
        return
    missing = missing_evidence(transcript)
    if missing:
        deny(
            f"{action.capitalize()} blocked: since the last code edit this session has no "
            + " and no ".join(missing)
            + f". Run it, read the result, then {action}. In a REPL session use a separate script: calls from the "
            f"running script reach the transcript only when it ends."
        )


if __name__ == "__main__":
    # a gate that breaks lets the command through; deny() leaves by SystemExit, which is not an Exception
    with contextlib.suppress(Exception):
        main()
