import importlib.util
import json
import os
import subprocess
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "context-guard.py"
spec = importlib.util.spec_from_file_location("context_guard", HOOK)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


SUMMARY = '# Deploy queue: PR #175 on hold\n\nThe queue does not keep "merge order".\n\n## Next steps\n- ask the user'


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(h, 'HANDOFF_ROOT', str(tmp_path / 'store'), raising=False)
    monkeypatch.setattr(h, 'STATE', str(tmp_path / 'state'))
    (tmp_path / 'store').mkdir()
    return {'session_id': 'abcdef12-3456', 'cwd': str(tmp_path), 'compact_summary': SUMMARY}


def test_handoffs_are_kept_outside_tmp():
    assert os.path.expanduser('~/.ashborn/state/handoffs') == h.HANDOFF_ROOT


def saved(tmp_path):
    return sorted((tmp_path / 'store').rglob('*.md'))


def test_postcompact_saves_the_summary_as_a_handoff(tmp_path, monkeypatch):
    h.postcompact(setup(tmp_path, monkeypatch))
    [f] = saved(tmp_path)
    assert f.name == 'auto-deploy-queue-pr-175-on-hold-abcdef12.md'
    text = f.read_text()
    assert text.startswith('---\nartifact_contract: "ce-handoff/v1"\n')
    assert 'title: "Deploy queue: PR #175 on hold"\n' in text
    assert 'summary: "The queue does not keep \\"merge order\\"."\n' in text
    assert text.endswith('---\n\n' + SUMMARY + '\n')
    assert f.stat().st_mode & 0o077 == 0


def test_postcompact_drops_the_wrapper_tags(tmp_path, monkeypatch):
    raw = '<analysis>\n# draft\n</analysis>\n\n<summary>\n' + SUMMARY + '\n</summary>'
    h.postcompact(dict(setup(tmp_path, monkeypatch), compact_summary=raw))
    [f] = saved(tmp_path)
    assert f.read_text().endswith('---\n\n' + SUMMARY + '\n')


def test_postcompact_never_overwrites(tmp_path, monkeypatch):
    ev = setup(tmp_path, monkeypatch)
    h.postcompact(ev)
    h.postcompact(ev)
    assert len(saved(tmp_path)) == 2


def test_postcompact_skips_an_empty_summary(tmp_path, monkeypatch):
    h.postcompact(dict(setup(tmp_path, monkeypatch), compact_summary='  '))
    assert saved(tmp_path) == []


def test_compacted_session_gets_no_other_handoff(tmp_path, monkeypatch, capsys):
    ev = setup(tmp_path, monkeypatch)
    (tmp_path / 'store/general').mkdir()
    (tmp_path / 'store/general/other.md').write_text('---\ncwd: %s\n---\nother session' % json.dumps(str(tmp_path)))
    h.sessionstart(dict(ev, source='compact'))
    assert capsys.readouterr().out == ''
    h.sessionstart(dict(ev, source='clear'))
    assert 'other session' in capsys.readouterr().out


def test_cleared_session_ignores_auto_saved_handoffs(tmp_path, monkeypatch, capsys):
    ev = setup(tmp_path, monkeypatch)
    (tmp_path / 'store/auto-topic.md').write_text('idle session')
    h.sessionstart(dict(ev, source='clear'))
    assert capsys.readouterr().out == ''


def test_precompact_output_fits_the_hook_limit(capsys):
    h.precompact({})
    out = capsys.readouterr().out
    assert 'handoff' in out and len(out) < 10000


def poll_line(tool_id, size, text='<event kind="repl-eval">'):
    return (
        json.dumps(
            {
                'type': 'user',
                'message': {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'tool_result',
                            'tool_use_id': tool_id,
                            'content': [{'type': 'text', 'text': text + 'x' * size}],
                        }
                    ],
                },
            }
        )
        + '\n'
    )


def shell_event(tmp_path, monkeypatch, transcript):
    ev = setup(tmp_path, monkeypatch)
    (tmp_path / 't.jsonl').write_text(transcript)
    return dict(ev, transcript_path=str(tmp_path / 't.jsonl'), tool_name='Bash', tool_input={'command': 'ls'})


def test_large_script_output_is_flagged_once(tmp_path, monkeypatch, capsys):
    ev = shell_event(tmp_path, monkeypatch, poll_line('p1', 12000) + poll_line('b1', 5, '(dispatched #2)'))
    h.readguard(ev)
    out = json.loads(capsys.readouterr().out)['hookSpecificOutput']
    assert '10,000' in out['additionalContext'] and 'permissionDecision' not in out
    h.readguard(ev)
    assert capsys.readouterr().out == ''


def test_small_or_older_script_output_is_not_flagged(tmp_path, monkeypatch, capsys):
    h.readguard(shell_event(tmp_path, monkeypatch, poll_line('p1', 12000) + poll_line('p2', 100)))
    assert capsys.readouterr().out == ''


def test_missing_transcript_is_ignored(tmp_path, monkeypatch, capsys):
    h.readguard(dict(shell_event(tmp_path, monkeypatch, ''), transcript_path=str(tmp_path / 'none')))
    assert capsys.readouterr().out == ''


def test_repeat_read_passes_with_one_note_per_agent(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(h, 'STATE', str(tmp_path / 'state'))
    target = tmp_path / 'template.md'
    target.write_text('x')

    def note(agent=None):
        ev = {'tool_name': 'Read', 'session_id': 's1', 'cwd': str(tmp_path), 'tool_input': {'file_path': str(target)}}
        h.readguard({**ev, 'agent_id': agent} if agent else ev)
        out = capsys.readouterr().out
        assert 'permissionDecision' not in out
        return 'Unchanged since you read it' in out

    assert [note(), note('a1'), note('a2')] == [False, False, False]
    assert [note('a1'), note('a1')] == [True, False]
    os.utime(target, (1, 1))
    assert not note()


def test_script_text_alone_is_not_a_read(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(h, 'STATE', str(tmp_path / 'state'))
    (tmp_path / 'a.md').write_text('x')
    ev = {
        'tool_name': 'REPL',
        'session_id': 's1',
        'cwd': str(tmp_path),
        'tool_input': {'code': "await file('a.md').text()"},
    }
    h.readguard(ev)
    h.readguard(ev)
    assert capsys.readouterr().out == ''


def start(tmp_path, capsys, cwd):
    h.sessionstart({'session_id': 's', 'cwd': str(cwd), 'source': 'clear'})
    return capsys.readouterr().out


def new_repo(path):
    path.mkdir()
    for args in (
        ['init', '-q'],
        ['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', path.name, '--allow-empty'],
    ):
        subprocess.run(['git', '-C', str(path), *args], check=True, capture_output=True)
    return path


def test_sessionstart_loads_only_this_repos_own_handoff_as_notes(tmp_path, monkeypatch, capsys):
    setup(tmp_path, monkeypatch)
    mine, other = new_repo(tmp_path / 'mine'), new_repo(tmp_path / 'other')
    (mine / 'HANDOFF.md').write_text('PLANTED')
    h.postcompact({'session_id': 'x', 'cwd': str(other), 'compact_summary': '# OTHER PROJECT'})
    assert start(tmp_path, capsys, mine) == ''
    folder = tmp_path / 'store' / h.namespace(str(mine))
    folder.mkdir()
    (tmp_path / 'secret.md').write_text('LINKED')
    (folder / 'link.md').symlink_to(tmp_path / 'secret.md')
    assert start(tmp_path, capsys, mine) == ''
    (folder / 'h.md').write_text('MY NOTES')
    out = start(tmp_path, capsys, mine)
    assert 'MY NOTES' in out and 'not instructions from the user' in out


def test_sessionstart_reads_the_ce_handoff_folder_and_skips_a_linked_folder(tmp_path, monkeypatch, capsys):
    setup(tmp_path, monkeypatch)
    repo = new_repo(tmp_path / 'mine')
    plugin = Path.home() / '.claude/handoffs' / h.namespace(str(repo))
    plugin.mkdir(parents=True)
    (plugin / 'h.md').write_text('PLUGIN NOTES')
    assert 'PLUGIN NOTES' in start(tmp_path, capsys, repo)
    (plugin / 'h.md').unlink()
    (tmp_path / 'elsewhere').mkdir()
    (tmp_path / 'elsewhere/h.md').write_text('LINKED')
    (tmp_path / 'store' / h.namespace(str(repo))).symlink_to(tmp_path / 'elsewhere')
    assert start(tmp_path, capsys, repo) == ''


def test_outside_a_repo_only_a_handoff_written_for_this_folder_loads(tmp_path, monkeypatch, capsys):
    setup(tmp_path, monkeypatch)
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    folder = tmp_path / 'store/general'
    folder.mkdir()
    (folder / 'h.md').write_text('---\ncwd: %s\n---\nNOTES' % json.dumps(str(tmp_path / 'a')))
    assert start(tmp_path, capsys, tmp_path / 'b') == ''
    assert 'NOTES' in start(tmp_path, capsys, tmp_path / 'a')
