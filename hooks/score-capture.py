#!/usr/bin/env python3
"""diff-reviewer Stop hook: store the report's SCORECARD line in ~/.ashborn/state/quality/scores.jsonl.

A report without a valid SCORECARD line, or without its CONSUMERS and KB lines, is sent back once (exit 2); the second stop
always passes, so a reviewer can never loop on this hook.
"""

import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import Optional, Tuple

STORE = Path(os.environ.get("QUALITY_STORE") or Path.home() / ".ashborn/state/quality/scores.jsonl")
SCORECARD = re.compile(r"^SCORECARD:\s*(\{.*\})\s*$", re.MULTILINE)
REQUIRED = ("repo", "ref", "dims")
MAX_SCORE = 10
REQUIRED_LINES = {
    "CONSUMERS": "Find the callers of what the diff changes and add a line "
    "'CONSUMERS: <each one: checked file:line or UNVERIFIED>', or 'CONSUMERS: none'",
    "KB": "Look up each table the diff reads or writes and add a line "
    "'KB: <table>: <writers, readers and special values checked>', or 'KB: none' when it touches no table",
}
SHAPE = (
    'SCORECARD: {"repo": "<repo>", "ref": "<branch or PR>", "tier": "minimal|extensive", '
    '"dims": {"<dimension>": 0-10}, "findings": [{"dim": "", "file": "", "line": 0, '
    '"severity": "", "gate_could_catch": true}]}'
)


def _text_of(content: object) -> str:
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"
        )
    return content if isinstance(content, str) else ""


def last_message(event: dict) -> str:
    if event.get("last_assistant_message"):
        return event["last_assistant_message"]
    path = event.get("agent_transcript_path") or event.get("transcript_path")
    if not path or not Path(path).is_file():
        return ""
    last = ""
    for raw in Path(path).read_text().splitlines():
        try:
            message = json.loads(raw).get("message") or {}
        except ValueError:
            continue
        text = _text_of(message.get("content")).strip() if message.get("role") == "assistant" else ""
        last = text or last
    return last


def parse(text: str) -> Tuple[Optional[dict], Optional[str]]:
    missing_lines = [
        f"The report has no {name}: line. {fix}."
        for name, fix in REQUIRED_LINES.items()
        if not re.search(rf"^{name}:\s*\S", text, re.MULTILINE)
    ]
    if missing_lines:
        return None, " ".join(missing_lines).rstrip(".")
    found = SCORECARD.findall(text)
    if not found:
        return None, "The report has no SCORECARD line"
    try:
        card = json.loads(found[-1])
    except ValueError as error:
        return None, f"The SCORECARD line is not JSON ({error})"
    missing = [key for key in REQUIRED if key not in card]
    if missing:
        return None, f"The SCORECARD line misses {missing}"
    scores = card["dims"].values() if isinstance(card["dims"], dict) else [None]
    if not all(isinstance(score, (int, float)) and 0 <= score <= MAX_SCORE for score in scores):
        return None, "SCORECARD dims must map each dimension to a score from 0 to 10"
    return card, None


def store(card: dict) -> None:
    card.setdefault("date", date.today().isoformat())
    card.setdefault("reviewer", "self")
    card.setdefault("findings", [])
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.open("a") as out:
        out.write(json.dumps(card) + "\n")


def main() -> int:
    event = json.load(sys.stdin)
    keys_log = (
        STORE.parent / "hook-event-keys.log"
    )  # shortcut: field names only, remove once the event shape is confirmed
    keys_log.parent.mkdir(parents=True, exist_ok=True)
    with keys_log.open("a") as out:
        out.write(",".join(sorted(event)) + "\n")
    if event.get("stop_hook_active"):
        return 0
    card, error = parse(last_message(event))
    if card is None:
        print(f"{error}. The report ends with one line:\n{SHAPE}", file=sys.stderr)
        return 2
    store(card)
    return 0


if __name__ == "__main__":
    sys.exit(main())
