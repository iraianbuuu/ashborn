import subprocess
import tempfile
import unittest
from pathlib import Path

from dod_check import check_plan

HEAD = "# Plan\n\n## Definition of Done\n\n"
TAIL = "\n## Order\n\n- [ ] not a DoD item\n"


def plan(body: str) -> str:
    return HEAD + body + TAIL


class DodCheckTest(unittest.TestCase):
    def test_all_proven_passes(self):
        text = plan(
            "- [x] empty list returns 200 (proof: `pytest tests/test_list.py` 12 passed)\n"
            "- [x] phone layout (proof: runs/dash-phone.layout.json)\n"
            "- [~] CSV export (dropped: out of scope)\n"
        )
        self.assertEqual(check_plan(text), [])

    def test_open_item_refused(self):
        refusals = check_plan(plan("- [ ] NULL totals refused (proof: test)\n"))
        self.assertEqual(len(refusals), 1)
        self.assertIn("open", refusals[0])

    def test_ticked_without_checkable_proof_refused(self):
        refusals = check_plan(plan("- [x] retries are safe (proof: looks fine)\n- [x] no proof at all\n"))
        self.assertEqual(len(refusals), 2)

    def test_dropped_needs_reason(self):
        self.assertEqual(len(check_plan(plan("- [~] CSV export\n"))), 1)

    def test_items_outside_dod_ignored(self):
        self.assertEqual(check_plan(plan("- [x] done (proof: 3 rows)\n")), [])

    def test_missing_section_or_items_refused(self):
        self.assertTrue(check_plan("# Plan\n\n- [x] a (proof: 1)\n"))
        self.assertTrue(check_plan(plan("| Row | Proof |\n|---|---|\n| a | test |\n")))

    def test_unknown_commit_refused_when_repo_given(self):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
            sha = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            good = plan(f"- [x] a (proof: {sha})\n")
            bad = plan("- [x] a (proof: abc1234)\n")
            self.assertEqual(check_plan(good, Path(repo)), [])
            self.assertEqual(len(check_plan(bad, Path(repo))), 1)


if __name__ == "__main__":
    unittest.main()
