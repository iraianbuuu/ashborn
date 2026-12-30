import json
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "score-capture.py"
CARD = {"repo": "shop-api", "ref": "feat/x", "tier": "minimal",
        "dims": {"correctness": 9, "structure": 7},
        "findings": [{"dim": "structure", "file": "app/a.py", "line": 3, "severity": "quality", "gate_could_catch": True}]}


def run(event, store):
    proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), text=True,
                          capture_output=True, env={"QUALITY_STORE": str(store), "PATH": "/usr/bin:/bin"})
    return proc.returncode, proc.stderr


def stored(store):
    return [json.loads(line) for line in store.read_text().splitlines()] if store.exists() else []


def report(card=CARD):
    return "REVIEW: x\nVERDICT: PASS\nCONSUMERS: none\nKB: orders: writers and readers checked\nSCORECARD: " + json.dumps(card)


def test_a_scorecard_line_is_stored(tmp_path):
    store = tmp_path / "scores.jsonl"
    code, _ = run({"last_assistant_message": report()}, store)
    rows = stored(store)
    assert code == 0 and len(rows) == 1
    assert rows[0]["dims"] == CARD["dims"] and rows[0]["reviewer"] == "self" and rows[0]["date"]


def test_a_missing_scorecard_sends_the_reviewer_back(tmp_path):
    store = tmp_path / "scores.jsonl"
    code, err = run({"last_assistant_message": "VERDICT: PASS"}, store)
    assert code == 2 and "SCORECARD" in err and stored(store) == []


def test_a_second_stop_never_loops(tmp_path):
    store = tmp_path / "scores.jsonl"
    code, _ = run({"last_assistant_message": "VERDICT: PASS", "stop_hook_active": True}, store)
    assert code == 0 and stored(store) == []


def test_bad_json_and_out_of_range_scores_are_refused(tmp_path):
    store = tmp_path / "scores.jsonl"
    assert run({"last_assistant_message": "SCORECARD: {not json"}, store)[0] == 2
    assert run({"last_assistant_message": report({**CARD, "dims": {"x": 11}})}, store)[0] == 2
    assert stored(store) == []


def test_every_repo_is_stored(tmp_path):
    store = tmp_path / "scores.jsonl"
    code, _ = run({"last_assistant_message": report({**CARD, "repo": "web-app"})}, store)
    assert code == 0 and stored(store)[0]["repo"] == "web-app"


def test_the_message_is_read_from_the_transcript_when_not_in_the_event(tmp_path):
    store, transcript = tmp_path / "scores.jsonl", tmp_path / "t.jsonl"
    lines = [{"message": {"role": "user", "content": "review this"}},
             {"message": {"role": "assistant", "content": [{"type": "text", "text": report()}]}}]
    transcript.write_text("\n".join(json.dumps(x) for x in lines))
    code, _ = run({"agent_transcript_path": str(transcript)}, store)
    assert code == 0 and len(stored(store)) == 1


def test_a_report_without_kb_or_consumers_lines_is_sent_back(tmp_path):
    store = tmp_path / "scores.jsonl"
    no_kb = report().replace("KB: orders: writers and readers checked\n", "")
    code, err = run({"last_assistant_message": no_kb}, store)
    assert code == 2 and "KB:" in err and stored(store) == []
    no_consumers = report().replace("CONSUMERS: none\n", "")
    code, err = run({"last_assistant_message": no_consumers}, store)
    assert code == 2 and "CONSUMERS:" in err and stored(store) == []


def test_every_missing_line_is_named_in_one_send_back(tmp_path):
    store = tmp_path / "scores.jsonl"
    bare = "REVIEW: x\nVERDICT: PASS\nSCORECARD: " + json.dumps(CARD)
    code, err = run({"last_assistant_message": bare}, store)
    assert code == 2 and "CONSUMERS:" in err and "KB:" in err
