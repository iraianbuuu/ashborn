#!/usr/bin/env python3
"""PreToolUse(Agent): adds the report limit to a brief that lacks it. No permissionDecision, so the usual checks still judge the call."""

import json, sys

REQUIRED = "report in at most 15 lines"
LINE = "Report in at most 15 lines: result, files changed, failures. No narration."


def main() -> None:
    tool_input = json.load(sys.stdin).get("tool_input") or {}
    prompt = tool_input.get("prompt") or ""
    if REQUIRED not in prompt.lower():
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "updatedInput": {**tool_input, "prompt": f"{prompt.rstrip()}\n\n{LINE}"},
                    }
                }
            )
        )


if __name__ == "__main__":
    main()
