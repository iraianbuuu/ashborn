import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import session_stats


def entry(uuid, kind, text='', msg_id=None, out_tokens=0):
    msg = {'role': kind, 'content': [{'type': 'text', 'text': text}]}
    if kind == 'assistant':
        msg.update(id=msg_id, model='claude-opus-5-5', usage={'input_tokens': 0, 'output_tokens': out_tokens})
    return json.dumps(
        {'type': kind, 'uuid': uuid, 'timestamp': '2026-12-14T05:00:00Z', 'message': msg}, separators=(',', ':')
    )


def write(path, lines):
    path.write_text('\n'.join(lines) + '\n')
    return str(path)


def test_fork_does_not_count_copied_history_twice(tmp_path):
    base = [entry('u1', 'user', 'start'), entry('a1', 'assistant', 'done', 'm1', 1_000_000)]
    parent = write(tmp_path / 'parent.jsonl', base)
    fork = write(tmp_path / 'fork.jsonl', base + [entry('a2', 'assistant', 'more', 'm2', 1_000_000)])
    since = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
    until = since + dt.timedelta(days=1)
    seen = set()
    p, f = session_stats.scan(parent, since, until, seen), session_stats.scan(fork, since, until, seen)
    assert (p['calls'], f['calls']) == (1, 1)
    assert round(sum(f['cost'].values()), 2) == 20.0


def test_scan_marks_named_agents_and_large_outputs(tmp_path):
    def line(uuid, role, block, **extra):
        return json.dumps(
            dict(
                extra,
                type=role,
                uuid=uuid,
                timestamp='2026-12-14T05:00:00Z',
                message={'role': role, 'content': [block]},
            )
        )

    lines = []
    for n, size in (('1', 10001), ('2', 9000)):
        lines += [
            line('a' + n, 'assistant', {'type': 'tool_use', 'id': n, 'name': 'Poll', 'input': {}}, agentName='rev-x'),
            line(
                'u' + n,
                'user',
                {'type': 'tool_result', 'tool_use_id': n, 'content': [{'type': 'text', 'text': 'x' * size}]},
            ),
        ]
    since = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
    out = session_stats.scan(write(tmp_path / 's.jsonl', lines), since, since + dt.timedelta(days=1), set())
    assert (out['agent_name'], out['big_outputs']) == ('rev-x', 1)


def test_codex_usage_counts_each_call_once_inside_the_window(tmp_path):
    def use(n):
        return {'input_tokens': n, 'cached_input_tokens': n // 2, 'output_tokens': 1, 'total_tokens': n + 1}

    def call(total, last, ts='2026-12-14T05:00:00Z'):
        return json.dumps(
            {
                'timestamp': ts,
                'type': 'event_msg',
                'payload': {
                    'type': 'token_count',
                    'info': {'total_token_usage': use(total), 'last_token_usage': use(last)},
                },
            }
        )

    meta = json.dumps({'timestamp': '2026-12-14T05:00:00Z', 'type': 'session_meta', 'payload': {'cwd': '/work'}})
    path = write(
        tmp_path / 'c.jsonl',
        [meta, call(50, 50, '2026-12-13T05:00:00Z'), call(150, 100), call(150, 100), call(350, 200)],
    )
    since = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
    out = session_stats.codex_usage([path], since, since + dt.timedelta(days=1))
    assert (out['sessions'], out['calls'], out['input'], out['cached'], out['output']) == (1, 2, 300, 150, 2)


def stamp(minute, day=15):
    return f'2026-12-{day:02d}T12:{minute:02d}:00Z'


def transcript(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = '\n'.join(row if isinstance(row, str) else json.dumps(row, separators=(',', ':')) for row in rows)
    path.write_text(text + '\n')
    moment = dt.datetime(2026, 12, 15, 13, tzinfo=dt.timezone.utc).timestamp()
    os.utime(path, (moment, moment))


def reply(minute, msg_id, model='claude-sonnet-5', content=(), agent=None, **usage):
    message = {'role': 'assistant', 'id': msg_id, 'model': model, 'content': list(content), 'usage': usage}
    return {'uuid': f'{msg_id}-{minute}', 'timestamp': stamp(minute), 'message': message, 'agentName': agent}


def result(minute, tool_id, content):
    block = {'type': 'tool_result', 'tool_use_id': tool_id, 'content': content}
    return {'uuid': f'r-{tool_id}', 'timestamp': stamp(minute), 'message': {'role': 'user', 'content': [block]}}


def tool_use(tool_id, tool, **inputs):
    return {'type': 'tool_use', 'id': tool_id, 'name': tool, 'input': inputs}


def pinned_projects(root):
    project = root / 'projects' / '-work-app'
    cache = {'ephemeral_1h_input_tokens': 1000, 'ephemeral_5m_input_tokens': 2000}
    transcript(
        project / 'aaaaaaaa-1.jsonl',
        [
            'not json',
            '[1]',
            {'timestamp': stamp(0, day=10)},
            {'timestamp': stamp(0), 'message': 'text only'},
            reply(
                1,
                'm1',
                content=[
                    tool_use('p1', 'Poll'),
                    tool_use('p2', 'Poll'),
                    tool_use('g1', 'Agent', name='rev', subagent_type='diff-reviewer', model='opus', prompt='x' * 40),
                    tool_use('g2', 'Task', prompt='y' * 10),
                ],
                input_tokens=1000,
                output_tokens=200000,
                cache_read_input_tokens=30000,
                cache_creation=cache,
            ),
            reply(1, 'm1', input_tokens=9_000_000),
            result(2, 'p1', 'z' * 10001),
            result(3, 'p2', [{'type': 'text', 'text': 'z' * 9000}, 'loose']),
            reply(
                20,
                'm2',
                content=[{'type': 'text', 'text': 'done'}],
                input_tokens=10,
                cache_creation_input_tokens=500000,
            ),
            reply(21, 'm3', model='unknown-model', input_tokens=5),
        ],
    )
    subagents = project / 'aaaaaaaa-1' / 'subagents'
    transcript(
        subagents / 'one.jsonl',
        [
            reply(
                4,
                's1',
                model='claude-opus-5',
                content=[tool_use('h1', 'SubagentHandback', text='w' * 4000)],
                output_tokens=1_000_000,
            )
        ],
    )
    (subagents / 'one.meta.json').write_text(json.dumps({'agentType': 'diff-reviewer'}))
    transcript(
        subagents / 'two.jsonl',
        [
            reply(
                5, 's2', model='claude-haiku-4', content=[{'type': 'text', 'text': 'short'}], output_tokens=1_000_000
            ),
            reply(9, 's3', model='claude-haiku-4', input_tokens=100),
        ],
    )
    transcript(subagents / 'idle.jsonl', [{'timestamp': stamp(1, day=1)}])
    transcript(project / 'bbbbbbbb-2.jsonl', [reply(30, 'm9', agent='rev', output_tokens=100000)])
    transcript(project / 'cccccccc-3.jsonl', [{'timestamp': stamp(1)}])
    transcript(root / 'projects' / '-skip-me' / 'dddddddd-4.jsonl', [reply(1, 'n1', output_tokens=5)])
    transcript(
        root / 'codex' / 'a' / 'c.jsonl',
        [
            {
                'timestamp': stamp(1),
                'type': 'event_msg',
                'payload': {
                    'type': 'token_count',
                    'info': {
                        'total_token_usage': {'input_tokens': 2_000_000},
                        'last_token_usage': {
                            'input_tokens': 2_000_000,
                            'cached_input_tokens': 500000,
                            'output_tokens': 30000,
                        },
                    },
                },
            }
        ],
    )


def run_main(tmp_path, monkeypatch, capsys, *flags):
    pinned_projects(tmp_path)
    monkeypatch.setattr(session_stats, 'ROOT', str(tmp_path / 'projects'))
    monkeypatch.setattr(session_stats, 'CODEX_ROOT', str(tmp_path / 'codex'))
    monkeypatch.setattr(session_stats, 'EXCLUDE', ('-skip',))
    monkeypatch.setattr(session_stats.signal, 'signal', lambda *_: None)
    monkeypatch.setattr(sys, 'argv', ['session_stats.py', '--since', '2026-12-14', '--until', '2026-12-17', *flags])
    session_stats.main()
    return capsys.readouterr().out


EXPECTED_JSON = {
    'since': '2026-12-14',
    'until': '2026-12-17',
    'total_usd': 24.76,
    'codex': {'sessions': 1, 'calls': 1, 'input': 2000000, 'cached': 500000, 'output': 30000},
    'sessions': [
        {
            'project': '-work-app',
            'session': 'aaaaaaaa',
            'main_cost': 3.26,
            'sub_cost': 20.5,
            'agent_name': None,
            'review_cost': 20.0,
            'big_outputs': 1,
            'cost_by_model': {'opus': 20.0, 'sonnet': 3.26, 'haiku': 0.5},
            'turns': 2,
            'ctx_avg_k': 267,
            'ctx_max_k': 500,
            'cache_read_share': 0.041,
            'wall_h': 0.3,
            'active_h': 0.1,
            'subagents': 2,
            'subagent_h': 0.1,
            'agent_types': {'diff-reviewer': 1, 'general-purpose': 1},
            'agent_models': {'opus': 1, '(default)': 1},
            'brief_chars_median': 25,
            'report_chars_median': 2008,
            'reports_over_3k': 1,
        },
        {
            'project': '-work-app',
            'session': 'bbbbbbbb',
            'main_cost': 1.0,
            'sub_cost': 0,
            'agent_name': 'rev',
            'review_cost': 1.0,
            'big_outputs': 0,
            'cost_by_model': {'sonnet': 1.0},
            'turns': 1,
            'ctx_avg_k': 0,
            'ctx_max_k': 0,
            'cache_read_share': 0.0,
            'wall_h': 0.0,
            'active_h': 0.0,
            'subagents': 0,
            'subagent_h': 0.0,
            'agent_types': {},
            'agent_models': {},
            'brief_chars_median': 0,
            'report_chars_median': 0,
            'reports_over_3k': 0,
        },
    ],
}
EXPECTED_TEXT = "Window 2026-12-14 to 2026-12-17: 2 sessions, $24.76 at API list prices\nCodex: 1 sessions, 1 calls, 2.0M input tokens (25% cached), 0.03M output, not in the dollar total\n- -work-app aaaaaaaa: $23.76 (main $3.26, subagents $20.5 x2), 2 turns, ctx avg 267k max 500k, cache reads 4%, wall 0.3 h, active 0.1 h, agent models {'opus': 1, '(default)': 1}, agent types {'diff-reviewer': 1, 'general-purpose': 1}, report median 2008 chars (1 over 3k)\n- -work-app bbbbbbbb: $1.00 (main $1.0, subagents $0 x0), 1 turns, ctx avg 0k max 0k, cache reads 0%, wall 0.0 h, active 0.0 h, agent models {}, agent types {}, report median 0 chars (0 over 3k)\n"


def test_main_json_output_is_pinned(tmp_path, monkeypatch, capsys):
    assert json.loads(run_main(tmp_path, monkeypatch, capsys, '--json')) == EXPECTED_JSON


def test_main_text_output_is_pinned(tmp_path, monkeypatch, capsys):
    assert run_main(tmp_path, monkeypatch, capsys) == EXPECTED_TEXT


def test_main_out_writes_the_same_json(tmp_path, monkeypatch, capsys):
    target = tmp_path / 'new' / 'out.json'
    assert run_main(tmp_path, monkeypatch, capsys, '--out', str(target)) == ''
    assert json.loads(target.read_text()) == EXPECTED_JSON
