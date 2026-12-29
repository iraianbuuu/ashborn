import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review_receipt.py"


class ReviewReceiptTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        config = self.root / "gitconfig"
        config.write_text("[user]\nname = t\nemail = t@example.com\n[init]\ndefaultBranch = main\n"
                          f'[hook "review-receipt"]\nevent = pre-commit\ncommand = {sys.executable} {SCRIPT} check\n')
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(config), "RECEIPT_STORE": str(self.root / "store"), "CLAUDECODE": ""}
        self.git("init", "-q", str(self.repo), cwd=self.root)
        self.put("a.py", "x = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.env["CLAUDECODE"] = "1"

    def git(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)

    def put(self, name: str, text: str, repo: Path | None = None) -> None:
        (repo or self.repo).joinpath(name).write_text(text)

    def receipt(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env, input=stdin, capture_output=True, text=True)

    def finish(self, report: str, active: bool = False) -> int:
        return self.receipt("finish", stdin=json.dumps({"last_assistant_message": report, "stop_hook_active": active})).returncode

    def review(self, verdict: str = "PASS", *args: str) -> None:
        taken = self.receipt("snapshot", "--repo", str(self.repo), *args)
        self.assertEqual(taken.returncode, 0, taken.stderr)
        self.assertEqual(self.finish(f"VERDICT: {verdict}\n{taken.stdout.strip()}"), 0)

    def commit(self, cwd: Path | None = None) -> bool:
        self.git("add", "-A", cwd=cwd)
        return self.git("commit", "-qm", "change", cwd=cwd).returncode == 0

    def test_unreviewed_code_is_refused_and_named(self) -> None:
        self.put("a.py", "x = 2\n")
        self.git("add", "-A")
        done = self.git("commit", "-qm", "change")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("a.py", done.stderr)

    def test_reviewed_code_commits(self) -> None:
        self.put("a.py", "x = 2\n")
        self.put("new file.py", "y = 1\n")
        self.review()
        self.assertTrue(self.commit())

    def test_failed_review_does_not_count(self) -> None:
        self.put("a.py", "x = 2\n")
        self.review("FAIL")
        self.assertFalse(self.commit())

    def test_edit_after_the_review_is_refused(self) -> None:
        self.put("a.py", "x = 2\n")
        self.review()
        self.put("a.py", "x = 3\n")
        self.assertFalse(self.commit())

    def test_deletion_needs_a_review(self) -> None:
        (self.repo / "a.py").unlink()
        self.assertFalse(self.commit())
        self.review()
        self.assertTrue(self.commit())

    def test_docs_need_no_review(self) -> None:
        self.put("notes.md", "hello\n")
        self.assertTrue(self.commit())

    def test_commits_outside_claude_are_not_checked(self) -> None:
        self.env["CLAUDECODE"] = ""
        self.put("a.py", "x = 2\n")
        self.assertTrue(self.commit())

    def test_worktree_shares_receipts_but_another_repo_does_not(self) -> None:
        self.put("a.py", "x = 2\n")
        self.review()
        tree = self.root / "tree"
        self.git("worktree", "add", "-q", str(tree))
        self.put("a.py", "x = 2\n", tree)
        self.assertTrue(self.commit(tree))
        other = self.root / "other"
        self.git("init", "-q", str(other), cwd=self.root)
        self.put("a.py", "x = 2\n", other)
        self.assertFalse(self.commit(other))

    def test_staged_snapshot_covers_a_partly_staged_file(self) -> None:
        self.put("a.py", "x = 2\n")
        self.git("add", "a.py")
        self.put("a.py", "x = 3\n")
        self.review("PASS", "--staged")
        self.assertEqual(self.git("commit", "-qm", "change").returncode, 0)

    def test_husky_hooks_still_run(self) -> None:
        hooks = self.repo / ".husky/_"
        hooks.mkdir(parents=True)
        (hooks / "pre-commit").write_text("#!/bin/sh\ntouch ../husky-ran\n")
        (hooks / "pre-commit").chmod(0o755)
        self.git("config", "core.hooksPath", ".husky/_")
        self.put("notes.md", "hello\n")
        self.git("add", "notes.md")
        self.assertEqual(self.git("commit", "-qm", "docs").returncode, 0)
        self.assertTrue((self.root / "husky-ran").exists())

    def test_merge_only_checks_what_the_merge_changed(self) -> None:
        self.env["CLAUDECODE"] = ""
        self.git("checkout", "-qb", "side")
        self.put("a.py", "x = 5\n")
        self.put("b.py", "b = 1\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.put("a.py", "x = 6\n")
        self.commit()
        self.env["CLAUDECODE"] = "1"
        self.git("merge", "side")
        self.put("a.py", "x = 7\n")
        self.git("add", "-A")
        done = self.git("commit", "-qm", "merge")
        self.assertIn("a.py", done.stderr)
        self.assertNotIn("b.py", done.stderr)
        self.review()
        self.assertTrue(self.commit())

    def conflict(self) -> None:
        self.env["CLAUDECODE"] = ""
        self.git("checkout", "-qb", "side")
        self.put("a.py", "x = 5\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.put("a.py", "x = 6\n")
        self.commit()
        self.env["CLAUDECODE"] = "1"
        self.git("merge", "side")

    def test_conflict_resolved_to_one_side_needs_a_review(self) -> None:
        for side in ("--theirs", "--ours"):
            with self.subTest(side):
                self.conflict() if side == "--theirs" else self.git("merge", "side")
                self.git("checkout", side, "a.py")
                self.assertFalse(self.commit())
                if side == "--ours":
                    self.review()
                    self.assertTrue(self.commit())
                self.git("merge", "--abort")

    def test_only_a_report_with_no_fail_verdict_counts(self) -> None:
        self.put("a.py", "x = 2\n")
        line = self.receipt("snapshot", "--repo", str(self.repo)).stdout.strip()
        self.finish(f"VERDICT: PASS\n{line}\nVERDICT: FAIL")
        self.assertFalse(self.commit())
        self.finish(f"**VERDICT: PASS**\n**{line}**")
        self.finish(f"VERDICT: FAIL\n{line}")
        self.assertFalse(self.commit())
        self.finish(f"**VERDICT: PASS**\n**{line}**")
        self.assertTrue(self.commit())

    def test_requirements_and_mode_changes_need_a_review(self) -> None:
        self.put("requirements.txt", "flask\n")
        self.assertFalse(self.commit())
        self.review()
        (self.repo / "requirements.txt").chmod(0o755)
        self.assertFalse(self.commit())

    def test_symlinks_and_crlf_files_commit_after_a_review(self) -> None:
        self.git("config", "core.autocrlf", "true")
        (self.repo / "link").symlink_to("a.py")
        (self.repo / "dos.py").write_bytes(b"x = 1\r\n")
        self.review()
        self.assertTrue(self.commit())

    def test_first_commit_of_an_empty_repo(self) -> None:
        self.repo = self.root / "empty"
        self.git("init", "-q", str(self.repo), cwd=self.root)
        self.put("a.py", "x = 1\n")
        self.review()
        self.assertTrue(self.commit())

    def test_head_needs_a_base(self) -> None:
        self.assertNotEqual(self.receipt("snapshot", "--repo", str(self.repo), "--head", "HEAD").returncode, 0)

    def test_range_receipt_holds_only_the_branch_side(self) -> None:
        self.env["CLAUDECODE"] = ""
        self.git("checkout", "-qb", "behind")
        self.put("c.py", "c = 1\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.put("a.py", "x = 6\n")
        self.commit()
        self.review("PASS", "--base", "main", "--head", "behind")
        (receipt,) = (self.root / "store").glob("*.json")
        self.assertEqual(list(json.loads(receipt.read_text())), ["c.py"])

    def test_merge_receipt_records_real_content_when_resolved_to_the_base(self) -> None:
        self.conflict()
        self.put("a.py", "x = 1\n")
        self.git("add", "a.py")
        self.review("PASS", "--staged")
        content = [json.loads(path.read_text()) for path in (self.root / "store").glob("*.json")]
        blob = self.git("hash-object", "a.py").stdout.strip()
        self.assertEqual(content, [{"a.py": f"100644 {blob}"}])
        self.assertTrue(self.commit())

    def test_verdict_spellings(self) -> None:
        self.put("a.py", "x = 2\n")
        line = self.receipt("snapshot", "--repo", str(self.repo)).stdout.strip()
        self.finish(f"VERDICT: PASS\nVERDICT: FAILED\n{line}")
        self.assertFalse(self.commit())
        self.finish(f"**VERDICT**: PASS\n{line}")
        self.assertTrue(self.commit())

    def test_a_pass_not_on_its_own_line_is_sent_back(self) -> None:
        self.put("a.py", "x = 2\n")
        line = self.receipt("snapshot", "--repo", str(self.repo)).stdout.strip()
        for report in (f"REVIEW: done. VERDICT: PASS. {line}", f"VERDICT: PASS. {line}", f"VERDICT: PASS WITH BLOCKERS\n{line}",
                       f"VERDICT: PASS or FAIL\n{line}", f"VERDICT: PASS\nREVIEW: done. {line}"):
            with self.subTest(report):
                self.assertEqual(self.finish(report), 2)
                self.assertFalse(self.commit())

    def test_quoted_verdicts_and_receipts_do_not_count(self) -> None:
        self.put("a.py", "x = 2\n")
        line = self.receipt("snapshot", "--repo", str(self.repo)).stdout.strip()
        self.finish(f"VERDICT: PASS\nRECEIPT: none\nThe earlier run had {line}")
        self.finish(f"VERDICT: FAIL, although round one said VERDICT: PASS\n{line}")
        self.finish(f"The final VERDICT is FAIL; round one said VERDICT: PASS\n{line}")
        self.assertFalse(self.commit())
        self.assertEqual(self.finish(f"VERDICT: PASS\n{line}\nRound one said VERDICT: FAIL"), 0)
        self.assertTrue(self.commit())

    def test_base_receipt_covers_a_file_restored_to_base_content(self) -> None:
        self.put("a.py", "x = 2\n")
        self.review()
        self.commit()
        self.put("a.py", "x = 1\n")
        self.review("PASS", "--base", "HEAD~1")
        self.assertTrue(self.commit())

    def test_snapshot_leaves_the_index_alone(self) -> None:
        self.put("new.py", "x = 2\n")
        self.review()
        self.assertEqual(self.git("status", "--porcelain").stdout, "?? new.py\n")

    def test_pass_without_a_receipt_line_is_sent_back_once(self) -> None:
        self.assertEqual(self.finish("VERDICT: PASS"), 2)
        self.assertEqual(self.finish("VERDICT: PASS", active=True), 0)
        self.assertEqual(self.finish("VERDICT: PASS\nRECEIPT: none"), 0)
        self.assertEqual(self.finish("VERDICT: PASS\nRECEIPT: ../../x"), 2)


if __name__ == "__main__":
    unittest.main()
