import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = str(Path(__file__).resolve().parents[1] / "hooks" / "needless-question-guard.py")
spec = importlib.util.spec_from_file_location('guard', HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def run(tmp_path, last_text, active=False):
    t = tmp_path / 't.jsonl'
    lines = [
        {'type': 'user', 'message': {'role': 'user', 'content': 'do it'}},
        {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': last_text}]}},
    ]
    t.write_text('\n'.join(json.dumps(x) for x in lines) + '\n')
    payload = json.dumps({'transcript_path': str(t), 'stop_hook_active': active})
    out = subprocess.run([sys.executable, HOOK], input=payload, capture_output=True, text=True, check=True).stdout
    return json.loads(out)['decision'] if out.strip() else None


def test_blocks_in_scope_question(tmp_path):
    assert run(tmp_path, 'Fix is ready.\n\nShall I make the page-size change on a branch and open a PR?') == 'block'
    assert run(tmp_path, 'Reply "go" to start step 1.') == 'block'
    assert run(tmp_path, 'Should I restart the review watcher on #7, or wait?') == 'block'


def test_allows_ask_gates(tmp_path):
    assert run(tmp_path, 'Should I merge PR #12 now?') is None
    assert run(tmp_path, 'Want me to run this on the prod DB?') is None
    assert run(tmp_path, 'The one-year cut-off is a new business rule. Should I add it?') is None
    assert run(tmp_path, 'Should I post the reply on the ticket?') is None


def test_allows_plain_endings_and_second_stop(tmp_path):
    assert run(tmp_path, 'Done: tests pass.\n\nNext: run npm test.') is None
    assert run(tmp_path, 'Shall I open the PR?', active=True) is None


def test_gate_words_outside_the_question_do_not_count(tmp_path):
    assert (
        run(
            tmp_path,
            'This would be a separate PR, and merging it could cause one more pause. Do you want me to build it?',
        )
        == 'block'
    )
    assert (
        run(tmp_path, 'Want me to make this change on a branch, run the tests, and open the PR to `main`?') == 'block'
    )
    assert run(tmp_path, 'Should I check order 1042 on production, read-only, after the sweep?') == 'block'


def test_real_gates_in_the_question_still_pass(tmp_path):
    assert run(tmp_path, 'Shall I push commit `abc1234` to the web app `master` branch?') is None
    assert run(tmp_path, 'Should I open the PR to main and merge it?') is None
    assert (
        run(tmp_path, 'Should I re-run section C on production once the read-only check passes, then write the scores?')
        is None
    )
    assert run(tmp_path, 'I assumed the current year only. Should I go on?') is None


def test_blocks_announced_step(tmp_path):
    assert (
        run(tmp_path, "Tests pass.\n\n**Next:** I'll compare the slow request with a fast one to find the slow part.")
        == 'block'
    )
    assert run(tmp_path, "No jobs are running, so I'm answering the comment and fixing the test now.") == 'block'


def test_allows_announced_step_that_waits(tmp_path):
    assert run(tmp_path, "**Next:** I'll check order 1042 after the 20:00 sweep.") is None
    assert run(tmp_path, "Next: I'll send the list when the batch finishes.") is None


def test_allows_open_question(tmp_path):
    assert run(tmp_path, 'Your message stopped at "remove the cron and". What should I do after that?') is None
    assert run(tmp_path, 'Which of the two files should I keep?') is None


@pytest.mark.parametrize(
    'step',
    [
        'push the branch',
        'force it through',
        'publish the package',
        'send the report',
        'share the link',
        'upload the file',
        'truncate the table',
        'reset the branch',
        'wipe the cache',
        'rotate the secret',
        'revoke access',
        'add the key',
        'store the credential',
        'pay the invoice',
        'purchase the licence',
        'install the package',
        'change the permission',
    ],
)
def test_risky_steps_are_real_gates(tmp_path, step):
    assert run(tmp_path, f'Should I {step}?') is None


def test_the_message_never_tells_the_agent_to_do_the_step():
    for reason in (guard.REASON, guard.ANNOUNCED_REASON):
        assert 'do the step' not in reason and 'do it now' not in reason
        assert 'rules' in reason and 'ask-gate' in reason


@pytest.mark.parametrize(
    'step',
    [
        'run `git push --force origin feature`',
        'run `truncate table users`',
        'run `npm publish`',
        'run `rm -rf data`',
        'make the repo public',
        'reply to the reviewer',
        'comment on the issue',
        'release the build',
        'purge the queue',
        'migrate the table',
        'take the page live',
        'rm the folder',
        'drop the column',
        'kill the job',
        'grant the role',
    ],
)
def test_backticked_and_extra_steps_are_real_gates(tmp_path, step):
    assert run(tmp_path, f'Want me to {step}?') is None


@pytest.mark.parametrize('step', ['purging the cache', 'releasing the build', 'migrating the table', 'killing the job'])
def test_an_announced_risky_step_is_a_real_gate(tmp_path, step):
    assert run(tmp_path, f"I'm {step} now.") is None
