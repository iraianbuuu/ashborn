#!/usr/bin/env python3
"""Recurrence ledger for retro findings, plus the pr-review-misses lint.

usage: retro_ledger.py see <id> <date-or-ref> [--title T]
       retro_ledger.py fix <id> --type prose|script|hook|test --desc TEXT [--metric CMD]
       retro_ledger.py check | report | close <id>
       retro_ledger.py misses [file] | weekly [file]
       retro_ledger.py stat ctx450|reports3k|misses-target|namedcost|reviewshare|bigoutput   (last working day's sessions; exit 0 when the target holds)
       retro_ledger.py day   (the last working day, YYYY-MM-DD)
State: ~/.ashborn/state/retros/ledger.json. A metric is "stat <name>": it holds, fails, or there was nothing to measure.
Any other stored command is never run here: it is printed for you to run, and `close <id> --passed` records that it passed.
"""

import argparse
import collections
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

LEDGER = Path.home() / ".ashborn/state/retros/ledger.json"
MISSES = Path.home() / ".ashborn/state/retros/pr-review-misses.md"
MISSES_TARGET = 0.5  # cross-service must-fix per PR
SESSION_STATS = Path(__file__).resolve().parents[1] / "skills/daily-retro/session_stats.py"
WORKING_DAY_USD = 5  # a day under this has too few sessions to judge a fix
LOOKBACK_DAYS = 14
UNMEASURED = 2
ESCALATE_TO_BLOCK, ESCALATE_TO_SCRIPT = 3, 2  # sightings of one finding
MISS_COLUMNS = 7
CTX_LIMIT_K = 450
NAMED_AGENT_USD = 20
REVIEW_COST_SHARE = 0.2
BIG_OUTPUTS_LIMIT = 300
LONG_REPORTS_LIMIT = 10
STATS = ("ctx450", "reports3k", "misses-target", "namedcost", "reviewshare", "bigoutput")
FIX_TYPES = ("prose", "script", "hook", "test")
PATHLIKE = re.compile(r"/|`[^`]+`|\w\.(py|sh|md|ts|js|json|ya?ml|php|txt)\b")


def ladder(seen: int) -> str:
    if seen >= ESCALATE_TO_BLOCK:
        return "seen 3+: the warn hook should become a block"
    if seen == ESCALATE_TO_SCRIPT:
        return "seen 2: needs a script/hook/test, not a memory line"
    return "seen 1: a memory line is ok"


def has_metric(entry: dict) -> bool:
    metric = entry.get("metric", "")
    return bool(metric) and not metric.upper().startswith("TODO")


def stat_name(cmd: str) -> str:
    """The built-in stat a metric names ("stat x", or retro_ledger.py stat x); "" for anything else."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        return ""
    if words and re.fullmatch(r"python[\d.]*", words[0]):
        words = words[1:]
    if words and Path(words[0]).name == "retro_ledger.py":
        words = words[1:]
    match words:
        case ["stat", name] if name in STATS:
            return name
    return ""


def run_metric(cmd: str) -> str:
    name = stat_name(cmd)
    if not name:
        return "manual"
    return {True: "pass", False: "fail", None: "unmeasured"}[stat(name)]


class Ledger:
    def __init__(self, path: Path = LEDGER) -> None:
        self.path = Path(path)
        self.entries = json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.entries, indent=1, ensure_ascii=False) + "\n")

    def see(self, id_: str, when: str, title: str = "") -> None:
        entry = self.entries.setdefault(
            id_,
            {
                "id": id_,
                "title": title or id_,
                "first_seen": when,
                "seen": [],
                "fix": "",
                "fix_type": "",
                "metric": "",
                "last_result": "",
                "status": "open",
            },
        )
        if when not in entry["seen"]:
            entry["seen"].append(when)

    def fix(self, id_: str, fix_type: str, desc: str, metric: str = "") -> None:
        entry = self.entries[id_]
        entry["fix_type"], entry["fix"] = fix_type, desc
        if metric:
            entry["metric"] = metric

    def check(self) -> None:
        for entry in self.entries.values():
            if not has_metric(entry):
                entry["last_result"] = "todo" if entry.get("metric") else "none"
                continue
            entry["last_result"] = run_metric(entry["metric"])
            if entry["last_result"] == "manual":
                print(f"{entry['id']}: run it yourself: {entry['metric']}")
            if entry["last_result"] == "fail" and entry["status"] == "closed":
                entry["status"] = "open"

    def close(self, id_: str, passed: bool = False) -> str | None:
        entry = self.entries[id_]
        if len(entry["seen"]) >= ESCALATE_TO_SCRIPT and entry["fix_type"] in ("prose", ""):
            return f"refused: seen {len(entry['seen'])} times and the fix is prose; add a script, hook or test"
        if not has_metric(entry):
            return "refused: no metric"
        result = run_metric(entry["metric"])
        if result == "manual" and passed:
            result = "pass"
        if result == "manual":
            return f"refused: not a built-in stat; run it yourself, then close with --passed: {entry['metric']}"
        if result != "pass":
            return "refused: metric fails" if result == "fail" else "refused: metric cannot be measured now"
        entry["status"], entry["last_result"] = "closed", "pass"
        return None

    def report(self) -> list[str]:
        opened = [entry for entry in self.entries.values() if entry["status"] == "open"]
        lines = [f"{len(opened)} open, {len(self.entries) - len(opened)} closed"]
        for entry in opened:
            seen = len(entry["seen"])
            lines.append(
                f"- {entry['id']} seen {seen}x [{entry['fix_type'] or 'no fix'}] "
                f"last={entry['last_result'] or 'never'}: {ladder(seen)}"
            )
        return lines


def miss_rows(text: str) -> Iterator[list[str]]:
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == MISS_COLUMNS and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[0]):
            yield cells


def gate_ok(gate: str) -> bool:
    if gate.lower().startswith("none:"):
        return bool(gate[5:].strip())
    return bool(PATHLIKE.search(gate))


SCOPES = ("cross-service", "local")


def scope(cells: list[str]) -> str:
    """The scope prefix of 'Why we missed it' ('cross-service:' or 'local:'), else ''."""
    head = cells[5].split(":", 1)[0].strip().lower()
    return head if ":" in cells[5] and head in SCOPES else ""


def lint_misses(text: str) -> list[str]:
    bad = []
    for cells in miss_rows(text):
        date, pull, severity, gate = cells[0], cells[1], cells[3], cells[6]
        if not gate_ok(gate):
            bad.append(f"{date} {pull}: Gate '{gate}' names no script, test or hook path and is not 'none: <reason>'")
        if severity == "Must fix" and not scope(cells):
            bad.append(
                f"{date} {pull}: Must fix row's 'Why we missed it' does not start with 'cross-service:' or 'local:'"
            )
    return bad


def weekly(text: str) -> dict[str, tuple[int, int]]:
    """{week: (cross-service must-fix rows, distinct PRs reviewed)}."""
    cross: collections.Counter = collections.Counter()
    prs: dict[str, set] = collections.defaultdict(set)
    for cells in miss_rows(text):
        year, number, _ = dt.date.fromisoformat(cells[0]).isocalendar()
        week = f"{year}-W{number:02d}"
        prs[week].add(cells[1])
        if cells[3] == "Must fix" and scope(cells) == "cross-service":
            cross[week] += 1
    return {week: (cross[week], len(prs[week])) for week in sorted(prs)}


def misses_rate_ok(text: str, today: dt.date, target: float = MISSES_TARGET) -> bool | None:
    """None when no PR was reviewed last week."""
    year, number, _ = (today - dt.timedelta(days=7)).isocalendar()
    missed, prs = weekly(text).get(f"{year}-W{number:02d}", (0, 0))
    return missed / prs <= target if prs else None


def day_stats(day: dt.date) -> dict:
    out = subprocess.run(
        [sys.executable, str(SESSION_STATS), "--since", str(day), "--until", str(day + dt.timedelta(days=1)), "--json"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def last_working_day(
    today: dt.date, cost: Callable[[dt.date], float] = lambda day: day_stats(day)["total_usd"]
) -> dt.date:
    for back in range(1, LOOKBACK_DAYS + 1):
        day = today - dt.timedelta(days=back)
        if cost(day) >= WORKING_DAY_USD:
            return day
    print(f"no working day in the last {LOOKBACK_DAYS} days", file=sys.stderr)
    sys.exit(UNMEASURED)


def working_day() -> dt.date:
    """RETRO_DAY when `check` has already found it, so each metric does not search again."""
    known = os.environ.get("RETRO_DAY")
    return dt.date.fromisoformat(known) if known else last_working_day(dt.date.today())


def total_cost(sessions: list[dict]) -> float:
    return sum(session["main_cost"] + session["sub_cost"] for session in sessions)


SESSION_CHECKS = {
    "ctx450": lambda sessions: not any(s["ctx_max_k"] > CTX_LIMIT_K for s in sessions),
    "namedcost": lambda sessions: total_cost([s for s in sessions if s["agent_name"]]) < NAMED_AGENT_USD,
    "reviewshare": lambda sessions: sum(s["review_cost"] for s in sessions) < REVIEW_COST_SHARE * total_cost(sessions),
    "bigoutput": lambda sessions: sum(s["big_outputs"] for s in sessions) < BIG_OUTPUTS_LIMIT,
    "reports3k": lambda sessions: sum(s["reports_over_3k"] for s in sessions) < LONG_REPORTS_LIMIT,
}


def stat(name: str) -> bool | None:
    if name == "misses-target":
        return misses_rate_ok(MISSES.read_text(), dt.date.today())
    return SESSION_CHECKS[name](day_stats(working_day())["sessions"])


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    see = sub.add_parser("see")
    see.add_argument("id")
    see.add_argument("when")
    see.add_argument("--title", default="")
    fix = sub.add_parser("fix")
    fix.add_argument("id")
    fix.add_argument("--type", required=True, choices=FIX_TYPES)
    fix.add_argument("--desc", required=True)
    fix.add_argument("--metric", default="")
    for name in ("check", "report", "day"):
        sub.add_parser(name)
    close = sub.add_parser("close")
    close.add_argument("id")
    close.add_argument("--passed", action="store_true")
    for name in ("misses", "weekly"):
        sub.add_parser(name).add_argument("file", nargs="?", default=str(MISSES))
    sub.add_parser("stat").add_argument("name", choices=STATS)
    return parser.parse_args(argv)


def run_misses(args: argparse.Namespace) -> int:
    bad = lint_misses(Path(args.file).read_text())
    summary = "ok" if not bad else f"{len(bad)} failed"
    print("\n".join(f"FAIL {line}" for line in bad) + ("\n" if bad else "") + f"misses lint: {summary}")
    return 1 if bad else 0


def run_weekly(args: argparse.Namespace) -> int:
    counts = weekly(Path(args.file).read_text())
    for week, (missed, prs) in counts.items():
        rate = f"{missed / prs:.2f} per PR, target {MISSES_TARGET}"
        print(f"{week}: {missed} cross-service must-fix in {prs} PRs ({rate})")
    print("weekly: none" if not counts else "")
    return 0


def run_stat(args: argparse.Namespace) -> int:
    held = stat(args.name)
    print(f"{args.name}: {'cannot be measured' if held is None else 'holds' if held else 'fails'}")
    if held is None:
        return UNMEASURED
    return 0 if held else 1


def run_day(_: argparse.Namespace) -> int:
    print(working_day())
    return 0


def run_ledger(args: argparse.Namespace) -> int:
    ledger = Ledger()
    if args.cmd in ("fix", "close") and args.id not in ledger.entries:
        print(f"unknown id {args.id}")
        return 2
    if args.cmd == "see":
        ledger.see(args.id, args.when, args.title)
    elif args.cmd == "fix":
        ledger.fix(args.id, args.type, args.desc, args.metric)
    elif args.cmd == "check":
        os.environ["RETRO_DAY"] = str(working_day())
        ledger.check()
    elif args.cmd == "close" and (refusal := ledger.close(args.id, args.passed)):
        print(refusal)
        ledger.save()
        return 1
    ledger.save()
    if args.cmd in ("check", "report"):
        print("\n".join(ledger.report()))
    return 0


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    commands = {"misses": run_misses, "weekly": run_weekly, "stat": run_stat, "day": run_day}
    return commands.get(args.cmd, run_ledger)(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
