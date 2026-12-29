import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "stale-session-guard.py"


def run(ctx: int, prompt: str = "next step", handoff_line: bool = False) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        usage = {"input_tokens": ctx, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        rows = []
        if handoff_line:
            rows.append({"type": "assistant", "timestamp": now, "message": {"content": [
                {"type": "tool_use", "input": {"file_path": "~/.ashborn/state/handoffs/repo/h.md"}}]}})
        rows.append({"type": "assistant", "timestamp": now, "message": {"usage": usage}})
        transcript = Path(tmp) / "t.jsonl"
        transcript.write_text("\n".join(json.dumps(r) for r in rows))
        markers = Path(tmp, ".ashborn/state/markers")
        markers.mkdir(parents=True)
        (markers / "stale-session-s1-over-limit").touch()  # the once-per-session 350k stop already fired
        event = {"prompt": prompt, "transcript_path": str(transcript), "session_id": "s1"}
        out = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, text=True,
                             env={**os.environ, "HOME": tmp})
        return out.stdout


class HardLimitTest(unittest.TestCase):
    def test_over_400k_without_handoff_lets_the_prompt_through_with_a_handoff_instruction(self):
        out = json.loads(run(420_000))
        self.assertNotIn("decision", out)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        note = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("420k", note)
        self.assertIn("ce-handoff", note)
        self.assertIn("word for word", note)

    def test_over_400k_after_a_handoff_was_written_passes(self):
        self.assertEqual(run(420_000, handoff_line=True), "")

    def test_prompt_asking_for_a_handoff_passes(self):
        self.assertEqual(run(420_000, prompt="write a handoff"), "")

    def test_under_400k_after_the_once_stop_passes(self):
        self.assertEqual(run(380_000), "")


if __name__ == "__main__":
    unittest.main()
