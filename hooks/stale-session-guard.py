#!/usr/bin/env python3
"""UserPromptSubmit: refuse the first prompt after a >60 min idle gap on a big context, once per session over 350k,
and add a write-the-handoff-first instruction to every prompt over 400k until this session has written one.

After the gap the prompt cache has expired, so the next turn rewrites the whole context.
A session compacted since its last reply is small again and already saved as a handoff, so it passes.
Re-sending the prompt goes through (one refusal per gap). Agent reports and handoff requests always pass.
"""

import json, os, re, sys
from datetime import datetime, timezone

GAP_S, CTX_MIN, CTX_MAX, CTX_HARD = 3600, 150_000, 350_000, 400_000


def read_tail(path: str) -> list[str]:
    with open(path, "rb") as transcript:
        transcript.seek(max(0, os.path.getsize(path) - 2_000_000))
        return transcript.read().decode("utf-8", "ignore").splitlines()


def last_reply(lines: list[str]) -> tuple[str | None, int]:
    """Time of the newest entry and context size of the newest reply since the last compaction."""
    last_ts, ctx = None, 0
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if last_ts is None and entry.get("timestamp"):
            last_ts = entry["timestamp"]
        if entry.get("subtype") == "compact_boundary":
            break
        message = entry.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if entry.get("type") == "assistant" and usage:
            ctx = (
                usage.get("input_tokens", 0)
                + usage.get("cache_read_input_tokens", 0)
                + usage.get("cache_creation_input_tokens", 0)
            )
            if ctx:  # calls made inside a script are logged as replies with zero usage
                break
    return last_ts, ctx


def handoff_first(ctx: int) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": f"Context is {ctx // 1000}k, over the {CTX_HARD // 1000}k hard limit. Do not start the work this prompt asks for. "
                    "First write a handoff with the ce-handoff skill, under ~/.ashborn/state/handoffs/, and record this prompt in it word for "
                    "word with the question it answers. Then give the user the file path and tell them to run /ce-handoff resume "
                    "<path> in a fresh session, where this request continues.",
                }
            }
        )
    )


def refuse_once(session_id: str | None, ctx: int, last_ts: str) -> None:
    """Block the prompt after an idle gap or over the limit, unless this one was already blocked."""
    gap = (datetime.now(timezone.utc) - datetime.fromisoformat(last_ts.replace("Z", "+00:00"))).total_seconds()
    stale = gap >= GAP_S
    if not stale and ctx < CTX_MAX:
        return
    markers = os.path.expanduser("~/.ashborn/state/markers")
    os.makedirs(markers, exist_ok=True)
    marker = os.path.join(
        markers,
        "stale-session-"
        + re.sub(r"[^\w-]", "", str(session_id))
        + "-"
        + (last_ts.replace(":", "") if stale else "over-limit"),
    )
    if os.path.exists(marker):
        return
    with open(marker, "w"):
        pass
    why = (
        f"Idle {int(gap // 60)} min with {ctx // 1000}k context: the cache has expired and this turn would rewrite it all. "
        if stale
        else f"Context is {ctx // 1000}k, over the {CTX_MAX // 1000}k limit: every turn re-reads all of it. "
    )
    print(
        json.dumps(
            {
                "decision": "block",
                "reason": why
                + "Resume from its latest handoff in a fresh session (/ce-handoff resume), or ask for a handoff here first if it has none. "
                "Re-send the prompt to continue here anyway.",
            }
        )
    )


def main() -> None:
    data = json.load(sys.stdin)
    prompt = data.get("prompt") or ""
    if prompt.startswith("<task-notification>") or "handoff" in prompt.lower():
        return
    path = data.get("transcript_path") or ""
    if not os.path.exists(path):
        return
    lines = read_tail(path)
    last_ts, ctx = last_reply(lines)
    if not last_ts or ctx < CTX_MIN:
        return
    handoff_written = any(".ashborn/state/handoffs/" in line and '"assistant"' in line for line in lines)
    if ctx >= CTX_HARD and not handoff_written:
        handoff_first(ctx)
        return
    refuse_once(data.get("session_id"), ctx, last_ts)


if __name__ == "__main__":
    main()
