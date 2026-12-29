import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "hooks"
spec = importlib.util.spec_from_file_location('gate', HOOKS / 'review-cost-gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

BIG = 'Changed lines: 900\n'


def opus(prompt):
    return gate.decide({'subagent_type': 'diff-reviewer', 'model': 'opus', 'prompt': prompt})


def test_opus_review_still_needs_a_size():
    assert 'Changed lines' in opus('Review the diff')
    assert '40 changed lines' in opus('Changed lines: 40')
    assert opus(BIG) is None
    assert opus('Wide impact: auth') is None


def test_one_shot_agents_take_no_name():
    for kind in ('diff-reviewer', 'implementer', 'Explore', 'quick-check'):
        assert 'without a name' in gate.decide({'subagent_type': kind, 'model': 'sonnet', 'name': 'x', 'prompt': 'p'})
        assert gate.decide({'subagent_type': kind, 'model': 'sonnet', 'prompt': 'p'}) is None
    assert gate.decide({'subagent_type': 'ui-tester', 'name': 'x', 'prompt': 'p'}) is None
    assert gate.decide({'name': 'x', 'prompt': 'p'}) is None


def test_clean_up_slice_goes_to_sonnet():
    for text in ('Review one slice of a behaviour-preserving clean-up, report only.', 'Review one clean-up slice before commit.'):
        assert 'sonnet' in opus(BIG + text)
        assert opus(BIG + text + '\nMerged result: feat/search') is None
        assert gate.decide({'subagent_type': 'diff-reviewer', 'model': 'sonnet', 'prompt': text}) is None


def test_other_clean_up_wording_passes():
    assert opus(BIG + 'Check unsubscribe and listener cleanup; 5xx behaviour unchanged.') is None


BRIEF = 'Review one lens. Report in at most 15 lines: result, files changed, failures.'


def helper_event(tmp_path, model='claude-opus-5-6', agent_type='diff-reviewer', description='correctness review', prompt=BRIEF):
    sub = tmp_path / 'sess' / 'subagents'
    sub.mkdir(parents=True, exist_ok=True)
    (sub / 'agent-a1.jsonl').write_text('{"type":"attachment","attachment":{"model":"claude-opus-5-6"}}\n'
                                        '{"type":"assistant","message":{"model":"%s"}}\n' % model)
    return {'agent_type': agent_type, 'agent_id': 'a1', 'transcript_path': str(tmp_path / 'sess.jsonl'),
            'tool_input': {'subagent_type': 'general-purpose', 'description': description, 'prompt': prompt}}


def refusals(tmp_path, monkeypatch, n, **kw):
    monkeypatch.setattr(gate, 'MARKERS', str(tmp_path))
    return [gate.helper_cap(helper_event(tmp_path, **kw)) for _ in range(n)]


def test_opus_review_starts_at_most_five_reviewer_helpers(tmp_path, monkeypatch):
    out = refusals(tmp_path, monkeypatch, 7)
    assert out[:5] == [None] * 5
    assert all('yourself' in r for r in out[5:])


def test_finish_agents_are_not_counted(tmp_path, monkeypatch):
    assert refusals(tmp_path, monkeypatch, 7, description='ce-code-review merge leaf') == [None] * 7
    assert refusals(tmp_path, monkeypatch, 7, description='validator batch') == [None] * 7
    assert refusals(tmp_path, monkeypatch, 5) == [None] * 5


def test_cap_covers_only_opus_diff_reviewers(tmp_path, monkeypatch):
    assert refusals(tmp_path, monkeypatch, 7, model='claude-sonnet-5-6') == [None] * 7
    assert refusals(tmp_path, monkeypatch, 7, agent_type='implementer') == [None] * 7
    monkeypatch.setattr(gate, 'MARKERS', str(tmp_path))
    assert gate.helper_cap({'tool_input': {'prompt': 'p'}}) is None


def test_a_brief_without_the_report_line_counts_too(tmp_path, monkeypatch):
    assert [r is None for r in refusals(tmp_path, monkeypatch, 6, prompt='no report limit')] == [True] * 5 + [False]


def brief_hook(tool_input):
    out = subprocess.run([sys.executable, str(HOOKS / 'agent-brief-limit.py')],
                         input=json.dumps({'tool_input': tool_input}), capture_output=True, text=True, check=True).stdout
    return json.loads(out)['hookSpecificOutput'] if out else None


def test_missing_report_line_is_added_and_other_fields_kept():
    out = brief_hook({'subagent_type': 'Explore', 'model': 'sonnet', 'prompt': 'Find X.'})
    assert out['updatedInput'] == {'subagent_type': 'Explore', 'model': 'sonnet',
                                   'prompt': 'Find X.\n\nReport in at most 15 lines: result, files changed, failures. No narration.'}
    assert 'permissionDecision' not in out


def test_brief_with_the_line_is_untouched():
    assert brief_hook({'prompt': BRIEF}) is None


@pytest.mark.parametrize('agent_id', ['a/b', '../../x'])
def test_an_agent_id_with_slashes_stays_in_the_markers_folder(tmp_path, monkeypatch, agent_id):
    markers = tmp_path / 'markers'
    monkeypatch.setattr(gate, 'MARKERS', str(markers))
    monkeypatch.setattr(gate, 'runs_on_opus', lambda event: True)
    event = {'agent_type': 'diff-reviewer', 'agent_id': agent_id, 'tool_input': {}}
    assert gate.helper_cap(event) is None
    assert [p.is_file() for p in markers.iterdir()] == [True]
