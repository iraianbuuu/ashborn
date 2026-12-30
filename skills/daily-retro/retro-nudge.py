#!/usr/bin/env python3
"""SessionStart hook: when the last retro in ~/.ashborn/state/retros is older than the last weekday, remind the
user to run /daily-retro. Silent otherwise."""

import contextlib
import datetime as dt
import glob
import json
import os

SATURDAY = 5


def main() -> None:
    files = glob.glob(os.path.expanduser('~/.ashborn/state/retros/*.md'))
    dates = []
    for path in files:
        try:
            dates.append(dt.date.fromisoformat(os.path.basename(path)[:10]))
        except ValueError:
            continue
    last_workday = dt.date.today() - dt.timedelta(days=1)
    while last_workday.weekday() >= SATURDAY:
        last_workday -= dt.timedelta(days=1)
    if dates and max(dates) >= last_workday:
        return
    last = max(dates).isoformat() if dates else 'never'
    print(
        json.dumps(
            {
                "systemMessage": f"No retro since {last}. Run /daily-retro to review yesterday's cost and time.",
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": f"The last daily retro was {last}. In your first reply, remind the user "
                    "once to run /daily-retro for yesterday; do not run it yourself.",
                },
            }
        )
    )


if __name__ == '__main__':
    with contextlib.suppress(Exception):
        main()
