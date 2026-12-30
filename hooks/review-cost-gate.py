#!/usr/bin/env python3
"""PreToolUse(Agent): one-shot agents take no name; an Opus diff-reviewer needs 'Changed lines: N' (N >= 150) or
'Wide impact: <reason>', and reviews a behaviour-preserving clean-up only as one merged result. An Opus diff-reviewer starts at most
HELPER_MAX reviewer helpers; the review skill's merge, report and validator agents are not counted."""

import json, os, re, sys

# A named agent runs as a full session: 1-hour cache prices, and it stays open after its report.
ONE_SHOT = {"diff-reviewer", "implementer", "Explore", "quick-check"}
HELPER_MAX = 5
OPUS_MIN_LINES = 150
FINISH = re.compile(r"\bmerge|\bvalidat|\breport leaf", re.I)
CLEAN_UP = re.compile(r"behaviou?r[- ]preserving|clean-?up slice", re.I)


def decide(tool_input: dict) -> str | None:
    kind = tool_input.get("subagent_type")
    if kind in ONE_SHOT and tool_input.get("name"):
        return f"Start {kind} without a name: a named agent runs as a full session and stays open after its report. Remove name and call again."
    if kind != "diff-reviewer" or tool_input.get("model") != "opus":
        return None
    prompt = tool_input.get("prompt", "")
    if CLEAN_UP.search(prompt) and not re.search(r"^\s*Merged result:\s*\S", prompt, re.I | re.M):
        return "A slice of a behaviour-preserving clean-up is reviewed on model sonnet. One Opus review covers the merged branch: add 'Merged result: <branch>' to that brief."
    stated = re.search(r"Changed lines:\s*(\d+)", prompt, re.I)
    large = stated and int(stated.group(1)) >= OPUS_MIN_LINES
    if large or re.search(r"^\s*Wide impact:\s*\S", prompt, re.I | re.M):
        return None
    if stated:
        return f"Diff is {stated.group(1)} changed lines (< 150): re-run this diff-reviewer with model sonnet, or add 'Wide impact: <reason>' if it touches a shared helper, API contract, data write or auth."
    return "Opus diff-reviewer brief needs 'Changed lines: N' (git diff --numstat, minus lockfiles, generated files and fixtures) or 'Wide impact: <reason>'. Under 150 lines with narrow impact, use model sonnet."


def runs_on_opus(event: dict) -> bool:
    path = os.path.join(
        (event.get("transcript_path") or "").removesuffix(".jsonl"), "subagents", f"agent-{event['agent_id']}.jsonl"
    )
    try:
        with open(path, errors="ignore") as f:
            entries = [json.loads(line) for line in f if '"assistant"' in line and line.endswith("}\n")]
    except (OSError, ValueError):
        return False
    # other entries name the session's model, so only the agent's own replies count
    return any("opus" in str((e.get("message") or {}).get("model")) for e in entries if e.get("type") == "assistant")


MARKERS = os.path.expanduser("~/.ashborn/state/markers")


def helper_cap(event: dict) -> str | None:
    tool_input = event.get("tool_input") or {}
    if (
        event.get("agent_type") != "diff-reviewer"
        or not event.get("agent_id")
        or FINISH.search(tool_input.get("description") or "")
    ):
        return None
    if not runs_on_opus(event):
        return None
    os.makedirs(MARKERS, exist_ok=True)
    agent_id = re.sub(r"[^\w-]", "", event["agent_id"])
    for slot in range(HELPER_MAX):
        try:  # exclusive create: helpers launched in one batch run this hook at the same time
            open(os.path.join(MARKERS, f"review-helper-{agent_id}-{slot}"), "x").close()
            return None
        except FileExistsError:
            continue
    return f"This review already started {HELPER_MAX} helpers, the limit. Cover the remaining lenses yourself and name them in the report."


def main() -> None:
    event = json.load(sys.stdin)
    reason = decide(event.get("tool_input") or {}) or helper_cap(event)
    if reason:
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


if __name__ == "__main__":
    main()
