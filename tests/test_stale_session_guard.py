import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HOOK = str(Path(__file__).resolve().parents[1] / "hooks" / "stale-session-guard.py")


def run(tmp_path, *events, minutes=90, prompt='go on'):
    path = tmp_path / 't.jsonl'
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat().replace('+00:00', 'Z')
    path.write_text(''.join(json.dumps(dict(e, timestamp=ts)) + '\n' for e in events))
    out = subprocess.run([sys.executable, HOOK], input=json.dumps({'transcript_path': str(path), 'session_id': 's', 'prompt': prompt}),
                         capture_output=True, text=True, env={**os.environ, 'HOME': str(tmp_path)}, check=True).stdout
    return 'block' in out


def reply(tokens):
    return {'type': 'assistant', 'message': {'usage': {'input_tokens': tokens}}}


COMPACTED = {'type': 'system', 'subtype': 'compact_boundary'}


def test_blocks_a_big_context_after_the_cache_expired(tmp_path):
    assert run(tmp_path, reply(320_000))


def test_compacted_session_is_not_blocked(tmp_path):
    assert not run(tmp_path, reply(320_000), COMPACTED, {'type': 'user', 'message': {'content': 'summary'}})


def test_session_that_grew_again_after_compaction_is_blocked(tmp_path):
    assert run(tmp_path, reply(320_000), COMPACTED, reply(200_000))


def test_zero_usage_script_calls_do_not_hide_the_context(tmp_path):
    assert run(tmp_path, reply(320_000), reply(0))


def test_active_session_over_the_limit_is_blocked_once(tmp_path):
    assert run(tmp_path, reply(360_000), minutes=1)
    assert not run(tmp_path, reply(370_000), minutes=1)


def test_active_session_under_the_limit_passes(tmp_path):
    assert not run(tmp_path, reply(340_000), minutes=1)


def test_agent_reports_and_handoff_requests_pass(tmp_path):
    assert not run(tmp_path, reply(360_000), minutes=1, prompt='<task-notification> <task-id>a1</task-id>')
    assert not run(tmp_path, reply(360_000), prompt='Give me a handoff file')


@pytest.mark.parametrize("session_id", ["a/b", "../../x"])
def test_a_session_id_with_slashes_stays_in_the_markers_folder(tmp_path, session_id):
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps({"type": "assistant", "timestamp": "2020-01-01T00:00:00Z",
                                "message": {"usage": {"input_tokens": 360_000}}}) + "\n")
    event = json.dumps({"transcript_path": str(path), "prompt": "go on", "session_id": session_id})
    env = {**os.environ, "HOME": str(tmp_path)}
    out = subprocess.run([sys.executable, HOOK], input=event, capture_output=True, text=True, env=env, check=True)
    assert "block" in out.stdout
    markers = tmp_path / ".ashborn/state/markers"
    assert [p.is_file() for p in markers.iterdir()] == [True]
