#!/usr/bin/env python3
"""Cost, time and agent-usage figures for Claude Code sessions active in a date window.

  python3 session_stats.py [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--json [--out FILE]]

Reads ~/.claude/projects/*/<session>.jsonl and each session's subagents/*.jsonl.
Codex sessions (~/.codex/sessions) are reported in tokens only, outside the dollar total.
Prices are Claude API list prices per million tokens; cache writes cost 1.25x input
(5 min) or 2x input (1 h)."""

import argparse
import collections
import datetime as dt
import glob
import itertools
import json
import os
import signal
import statistics
from collections.abc import Iterator
from typing import TypedDict

PRICE = {
    'opus': (4.0, 20.0, 0.20),
    'sonnet': (2.0, 10.0, 0.10),
    'haiku': (0.10, 0.50, 0.01),
    'fable': (8.0, 40.0, 0.20),
    'mythos': (8.0, 40.0, 0.20),
}
ROOT = os.path.expanduser('~/.claude/projects')
CODEX_ROOT = os.path.expanduser('~/.codex/sessions')
# Comma-separated project folder prefixes (as named in ROOT) to leave out.
EXCLUDE = tuple(filter(None, os.environ.get('RETRO_EXCLUDE', '').split(',')))
BIG_OUTPUT_CHARS = 10000
LONG_REPORT_CHARS = 3000


class Usage(TypedDict):
    cost: collections.defaultdict[str, float]
    tokens: collections.Counter[str]
    ctx: list[int]
    times: list[dt.datetime]
    agents: list[tuple[str, str, int]]
    reports: list[int]
    calls: int
    last_text: int
    agent_name: str | None
    named: dict[str, str | None]
    big_outputs: int


def family(model: str | None) -> str | None:
    name = (model or '').lower()
    return next((k for k in PRICE if k in name), None)


def when(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts.replace('Z', '+00:00'))


def window_entries(
    path: str, since: dt.datetime, until: dt.datetime, seen_entries: set[str]
) -> Iterator[tuple[dt.datetime, dict]]:
    """(time, entry) of each transcript entry inside the window whose uuid is not in seen_entries yet."""
    with open(path, errors='ignore') as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            ts = entry.get('timestamp') if isinstance(entry, dict) else None
            if not ts or not (since <= when(ts) < until):
                continue
            uid = entry.get('uuid')
            if uid:
                if uid in seen_entries:
                    continue
                seen_entries.add(uid)
            yield when(ts), entry


def count_agent_call(out: Usage, inputs: dict) -> None:
    if inputs.get('name'):
        out['named'][inputs['name']] = inputs.get('subagent_type')
    out['agents'].append(
        (
            inputs.get('subagent_type', 'general-purpose'),
            inputs.get('model', '(default)'),
            len(inputs.get('prompt', '')),
        )
    )


def result_chars(block: dict) -> int:
    content = block.get('content') or ''
    if isinstance(content, str):
        return len(content)
    return sum(len(part.get('text', '')) for part in content if isinstance(part, dict))


def count_block(out: Usage, role: str | None, block: dict, polls: set[str | None]) -> None:
    kind, tool = block.get('type'), block.get('name')
    if kind == 'tool_use' and tool == 'Poll':
        polls.add(block.get('id'))
    elif kind == 'tool_use' and tool in ('Agent', 'Task'):
        count_agent_call(out, block.get('input') or {})
    elif kind == 'tool_use' and tool == 'SubagentHandback':
        out['reports'].append(len(json.dumps(block.get('input') or {})))
    elif kind == 'tool_result' and block.get('tool_use_id') in polls:
        out['big_outputs'] += result_chars(block) > BIG_OUTPUT_CHARS
    elif role == 'assistant' and kind == 'text' and block.get('text'):
        out['last_text'] = len(block['text'])


def count_usage(out: Usage, fam: str, usage: dict) -> None:
    """Add one reply's tokens and their price to out."""
    created = usage.get('cache_creation') or {}
    w1h, w5m = created.get('ephemeral_1h_input_tokens'), created.get('ephemeral_5m_input_tokens')
    if w1h is None and w5m is None:
        w1h, w5m = 0, usage.get('cache_creation_input_tokens', 0) or 0
    price_in, price_out, price_read = PRICE[fam]
    inp, outp = usage.get('input_tokens', 0) or 0, usage.get('output_tokens', 0) or 0
    read = usage.get('cache_read_input_tokens', 0) or 0
    out['cost'][fam] += (
        inp * price_in + outp * price_out + read * price_read + (w5m or 0) * price_in * 1.25 + (w1h or 0) * price_in * 2
    ) / 1e6
    for k, v in (('input', inp), ('output', outp), ('cache_read', read), ('cache_write', (w5m or 0) + (w1h or 0))):
        out['tokens'][k] += v
    out['ctx'].append(inp + read + (w5m or 0) + (w1h or 0))
    out['calls'] += 1


def scan(path: str, since: dt.datetime, until: dt.datetime, seen_entries: set[str]) -> Usage:
    """Usage, timestamps and agent calls of one transcript, limited to the window.

    seen_entries is shared across transcripts: a fork or resume copies its parent's entries, uuids included."""
    seen: set[str | None] = set()
    polls: set[str | None] = set()
    out: Usage = {
        'cost': collections.defaultdict(float),
        'tokens': collections.Counter(),
        'ctx': [],
        'times': [],
        'agents': [],
        'reports': [],
        'calls': 0,
        'last_text': 0,
        'agent_name': None,
        'named': {},
        'big_outputs': 0,
    }
    for time, entry in window_entries(path, since, until, seen_entries):
        out['times'].append(time)
        out['agent_name'] = out['agent_name'] or entry.get('agentName')
        msg = entry.get('message')
        if not isinstance(msg, dict):
            continue
        content = msg.get('content')
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict):
                count_block(out, msg.get('role'), block, polls)
        if msg.get('role') != 'assistant' or not msg.get('usage'):
            continue
        key = msg.get('id') or entry.get('uuid')
        if key in seen:
            continue
        seen.add(key)
        fam = family(msg.get('model'))
        if fam:
            count_usage(out, fam, msg['usage'])
    return out


def codex_usage(paths: list[str], since: dt.datetime, until: dt.datetime) -> dict[str, int]:
    """Token totals of Codex sessions in the window; a repeated token_count event has an unchanged running total."""
    out = {'sessions': 0, 'calls': 0, 'input': 0, 'cached': 0, 'output': 0}
    for path in paths:
        calls = 0
        for usage in codex_calls(path, since, until):
            calls += 1
            out['input'] += usage['input_tokens']
            out['cached'] += usage['cached_input_tokens']
            out['output'] += usage['output_tokens']
        out['calls'] += calls
        out['sessions'] += calls > 0
    return out


def codex_calls(path: str, since: dt.datetime, until: dt.datetime) -> Iterator[dict]:
    """Each call's token usage in the window, none for a session from an excluded folder."""
    previous = None
    with open(path, errors='ignore') as lines:
        for line in lines:
            if '"session_meta"' not in line and '"token_count"' not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            payload = event.get('payload') or {}
            cwd = (payload.get('cwd') or '').replace('/', '-')
            if event.get('type') == 'session_meta' and cwd.startswith(EXCLUDE):
                break
            info = payload.get('info') if payload.get('type') == 'token_count' else None
            if not info or info['total_token_usage'] == previous:
                continue
            previous = info['total_token_usage']
            if since <= when(event['timestamp']) < until:
                yield info['last_token_usage']


def is_review(path: str) -> bool:
    """A diff-reviewer, or an agent started by another agent (review helpers)."""
    try:
        with open(path[: -len('.jsonl')] + '.meta.json') as source:
            meta = json.load(source)
    except (OSError, ValueError):
        return False
    return meta.get('agentType') == 'diff-reviewer' or (meta.get('spawnDepth') or 0) > 1


def active_hours(times: list[dt.datetime]) -> float:
    return sum(min((b - a).total_seconds(), 300) for a, b in itertools.pairwise(sorted(times))) / 3600


def total_cost(usage: Usage) -> float:
    return sum(usage['cost'].values())


def scan_subagents(
    main_path: str, since: dt.datetime, until: dt.datetime, seen_entries: set[str]
) -> tuple[list[Usage], float]:
    """The subagents that made a call, and what the reviewing ones cost."""
    files = glob.glob(os.path.join(main_path[: -len('.jsonl')] + '/subagents', '*.jsonl'))
    subs = [scan(f, since, until, seen_entries) for f in files]
    review_cost = sum(total_cost(sub) for f, sub in zip(files, subs, strict=True) if is_review(f))
    subs = [sub for sub in subs if sub['calls']]
    for sub in subs:
        sub['reports'] = sub['reports'] or ([sub['last_text']] if sub['last_text'] else [])
    return subs, review_cost


def cost_by_model(main: Usage, subs: list[Usage]) -> dict[str, float]:
    return {
        k: round(main['cost'][k] + sum(sub['cost'][k] for sub in subs), 2)
        for k in set(main['cost']) | {k for sub in subs for k in sub['cost']}
    }


def agent_figures(main: Usage, subs: list[Usage]) -> dict:
    agents, reports = main['agents'], [r for sub in subs for r in sub['reports']]
    return {
        'subagents': len(subs),
        'subagent_h': round(sum((max(sub['times']) - min(sub['times'])).total_seconds() for sub in subs) / 3600, 1),
        'agent_types': dict(collections.Counter(t for t, _, _ in agents)),
        'agent_models': dict(collections.Counter(md for _, md, _ in agents)),
        'brief_chars_median': int(statistics.median([n for _, _, n in agents])) if agents else 0,
        'report_chars_median': int(statistics.median(reports)) if reports else 0,
        'reports_over_3k': sum(r > LONG_REPORT_CHARS for r in reports),
    }


def session_record(main_path: str, main: Usage, subs: list[Usage], review_cost: float) -> dict:
    return {
        'project': os.path.basename(os.path.dirname(main_path)),
        'session': os.path.basename(main_path)[:8],
        'main_cost': round(total_cost(main), 2),
        'sub_cost': round(sum(total_cost(sub) for sub in subs), 2),
        'agent_name': main['agent_name'],
        'review_cost': round(review_cost, 2),
        'big_outputs': main['big_outputs'] + sum(sub['big_outputs'] for sub in subs),
        'cost_by_model': cost_by_model(main, subs),
        'turns': main['calls'],
        'ctx_avg_k': round(statistics.mean(main['ctx']) / 1000) if main['ctx'] else 0,
        'ctx_max_k': round(max(main['ctx']) / 1000) if main['ctx'] else 0,
        'cache_read_share': round(main['tokens']['cache_read'] / max(1, sum(main['tokens'].values())), 3),
        'wall_h': round((max(main['times']) - min(main['times'])).total_seconds() / 3600, 1),
        'active_h': round(active_hours(main['times']), 1),
        **agent_figures(main, subs),
    }


def created(path: str) -> float:
    stat = os.stat(path)
    return getattr(stat, "st_birthtime", stat.st_mtime)


def collect_sessions(since: dt.datetime, until: dt.datetime) -> list[dict]:
    """One record per session with a call in the window, costliest first."""
    sessions: list[dict] = []
    seen_entries: set[str] = set()
    named: dict[str, str | None] = {}
    for main_path in sorted(glob.glob(os.path.join(ROOT, '*', '*.jsonl')), key=created):
        if os.path.basename(os.path.dirname(main_path)).startswith(EXCLUDE):
            continue
        if dt.datetime.fromtimestamp(os.path.getmtime(main_path)).astimezone() < since:
            continue
        main_usage = scan(main_path, since, until, seen_entries)
        if not main_usage['calls']:
            continue
        subs, review_cost = scan_subagents(main_path, since, until, seen_entries)
        named.update(main_usage['named'])
        sessions.append(session_record(main_path, main_usage, subs, review_cost))
    for session in sessions:
        if named.get(session['agent_name']) == 'diff-reviewer':
            session['review_cost'] = round(session['main_cost'] + session['sub_cost'], 2)
    sessions.sort(key=lambda session: -(session['main_cost'] + session['sub_cost']))
    return sessions


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    today = dt.date.today()
    ap.add_argument('--since', default=str(today))
    ap.add_argument('--until', default=str(today + dt.timedelta(days=1)))
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--out', help='write the JSON to this file, readable only by you (implies --json)')
    return ap.parse_args()


def write_json(report: dict, path: str | None) -> None:
    text = json.dumps(report, indent=1)
    if not path:
        print(text)
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(text + '\n')


def print_report(report: dict) -> None:
    sessions, codex = report['sessions'], report['codex']
    print(
        f"Window {report['since']} to {report['until']}: {len(sessions)} sessions, "
        f"${report['total_usd']} at API list prices"
    )
    print(
        f"Codex: {codex['sessions']} sessions, {codex['calls']} calls, {codex['input'] / 1e6:.1f}M input tokens "
        f"({codex['cached'] / max(1, codex['input']):.0%} cached), {codex['output'] / 1e6:.2f}M output, not in the dollar total"
    )
    for session in sessions:
        print(
            f"- {session['project'][-40:]} {session['session']}: ${session['main_cost'] + session['sub_cost']:.2f} "
            f"(main ${session['main_cost']}, subagents ${session['sub_cost']} x{session['subagents']}), "
            f"{session['turns']} turns, ctx avg {session['ctx_avg_k']}k max {session['ctx_max_k']}k, "
            f"cache reads {session['cache_read_share']:.0%}, "
            f"wall {session['wall_h']} h, active {session['active_h']} h, agent models {session['agent_models']}, "
            f"agent types {session['agent_types']}, report median {session['report_chars_median']} chars "
            f"({session['reports_over_3k']} over 3k)"
        )


def main() -> None:
    args = parse_args()
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    since = dt.datetime.fromisoformat(args.since).astimezone()
    until = dt.datetime.fromisoformat(args.until).astimezone()
    sessions = collect_sessions(since, until)
    codex_files = [
        path
        for path in glob.glob(os.path.join(CODEX_ROOT, '**', '*.jsonl'), recursive=True)
        if os.path.getmtime(path) >= since.timestamp()
    ]
    report = {
        'since': args.since,
        'until': args.until,
        'total_usd': round(sum(s['main_cost'] + s['sub_cost'] for s in sessions), 2),
        'codex': codex_usage(codex_files, since, until),
        'sessions': sessions,
    }
    if args.json or args.out:
        write_json(report, args.out)
    else:
        print_report(report)


if __name__ == '__main__':
    main()
