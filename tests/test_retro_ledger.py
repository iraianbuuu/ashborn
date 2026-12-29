import contextlib
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import retro_ledger as rl

ROW = "| {d} | repo#1 | finding | {lvl} | fixed | {why} | {gate} |\n"
HEAD = "| Date | PR | Finding | Level | Action | Why we missed it | Gate |\n|---|---|---|---|---|---|---|\n"


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.json"
        self.led = rl.Ledger(self.path)
        # ctx450 holds, reports3k fails, bigoutput has nothing to measure
        results = {"ctx450": True, "reports3k": False, "bigoutput": None}
        patcher = mock.patch.object(rl, "stat", results.get)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.dir.cleanup()

    def test_see_creates_then_appends(self):
        self.led.see("ctx", "2030-12-03", title="context")
        self.led.see("ctx", "2030-12-04")
        e = self.led.entries["ctx"]
        self.assertEqual(e["seen"], ["2030-12-03", "2030-12-04"])
        self.assertEqual(e["first_seen"], "2030-12-03")
        self.assertEqual(e["status"], "open")

    def test_see_same_date_not_double_counted(self):
        self.led.see("ctx", "2030-12-03", title="t")
        self.led.see("ctx", "2030-12-03")
        self.assertEqual(len(self.led.entries["ctx"]["seen"]), 1)

    def test_close_refused_seen_twice_prose(self):
        self.led.see("a", "d1", title="t")
        self.led.see("a", "d2")
        self.led.fix("a", "prose", "memory line", "stat ctx450")
        self.assertIn("prose", self.led.close("a"))
        self.assertEqual(self.led.entries["a"]["status"], "open")

    def test_close_refused_without_metric_or_failing_metric(self):
        self.led.see("a", "d1", title="t")
        self.led.fix("a", "hook", "h")
        self.assertIn("metric", self.led.close("a"))
        self.led.fix("a", "hook", "h", "stat reports3k")
        self.assertIn("metric", self.led.close("a"))

    def test_close_ok_then_failed_metric_reopens(self):
        self.led.see("a", "d1", title="t")
        self.led.fix("a", "hook", "h", "stat ctx450")
        self.assertIsNone(self.led.close("a"))
        self.assertEqual(self.led.entries["a"]["status"], "closed")
        self.led.entries["a"]["metric"] = "stat reports3k"
        self.led.check()
        self.assertEqual(self.led.entries["a"]["status"], "open")
        self.assertEqual(self.led.entries["a"]["last_result"], "fail")

    def test_todo_metric_is_skipped_by_check_and_blocks_close(self):
        self.led.see("a", "d1", title="t")
        self.led.fix("a", "hook", "h", "TODO: nothing computes it")
        self.led.check()
        self.assertEqual(self.led.entries["a"]["last_result"], "todo")
        self.assertIn("metric", self.led.close("a"))

    def test_unmeasured_metric_is_neither_pass_nor_fail(self):
        self.led.see("a", "d1", title="t")
        self.led.fix("a", "hook", "h", "stat ctx450")
        self.assertIsNone(self.led.close("a"))
        self.led.entries["a"]["metric"] = "stat bigoutput"
        self.led.check()
        self.assertEqual(self.led.entries["a"]["last_result"], "unmeasured")
        self.assertEqual(self.led.entries["a"]["status"], "closed")
        self.assertIn("measured", self.led.close("a"))

    def test_save_and_reload(self):
        self.led.see("a", "d1", title="t")
        self.led.save()
        self.assertIn("a", rl.Ledger(self.path).entries)

    def test_a_stored_command_is_printed_never_run(self):
        marker = Path(self.dir.name) / "ran"
        self.led.see("a", "d1", title="t")
        self.led.fix("a", "hook", "h", f"touch {marker}")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.led.check()
        self.assertIn(f"touch {marker}", out.getvalue())
        self.assertEqual(self.led.entries["a"]["last_result"], "manual")
        self.assertIn(f"touch {marker}", self.led.close("a"))
        self.assertIsNone(self.led.close("a", passed=True))
        self.assertFalse(marker.exists())

    def test_full_stat_command_is_a_built_in(self):
        self.assertEqual(rl.run_metric("python3 ~/.ashborn/scripts/retro_ledger.py stat ctx450"), "pass")
        self.assertEqual(rl.run_metric("retro_ledger.py stat ctx450; touch x"), "manual")

    def test_ladder(self):
        self.assertIn("memory", rl.ladder(1))
        self.assertIn("script/hook/test", rl.ladder(2))
        self.assertIn("block", rl.ladder(3))


class WorkingDayTest(unittest.TestCase):
    def test_skips_idle_days(self):
        costs = {"2030-12-30": 0.5, "2030-12-29": 0, "2030-12-28": 0, "2030-12-27": 0, "2030-12-26": 120.0}
        day = rl.last_working_day(dt.date(2030, 12, 31), lambda d: costs[str(d)])
        self.assertEqual(day, dt.date(2030, 12, 26))

    def test_yesterday_when_it_was_worked(self):
        self.assertEqual(rl.last_working_day(dt.date(2030, 12, 26), lambda d: 40.0), dt.date(2030, 12, 25))

    def test_no_work_in_the_lookback_is_an_error_not_a_pass(self):
        with self.assertRaises(SystemExit) as stop:
            rl.last_working_day(dt.date(2030, 12, 31), lambda d: 0)
        self.assertEqual(stop.exception.code, rl.UNMEASURED)


class MissesTest(unittest.TestCase):
    def lint(self, rows):
        return rl.lint_misses(HEAD + rows)

    def test_prose_gate_fails(self):
        bad = self.lint(ROW.format(d="2030-12-16", lvl="Must fix", why="local: w", gate="Review brief: edge shapes"))
        self.assertEqual(len(bad), 1)

    def test_path_backtick_and_none_pass(self):
        rows = (
            ROW.format(d="2030-12-16", lvl="Must fix", why="local: w", gate="tests/test_x.py")
            + ROW.format(d="2030-12-17", lvl="Must fix", why="cross-service: w", gate="hook `commit-gate`")
            + ROW.format(d="2030-12-17", lvl="Must fix", why="local: w", gate="none: one-off typo")
        )
        self.assertEqual(self.lint(rows), [])

    def test_bare_none_fails(self):
        self.assertEqual(len(self.lint(ROW.format(d="2030-12-16", lvl="Minor", why="w", gate="none"))), 1)
        self.assertEqual(len(self.lint(ROW.format(d="2030-12-16", lvl="Minor", why="w", gate="none:"))), 1)

    def test_weekly_counts_cross_service_must_fix(self):
        rows = (
            ROW.format(d="2030-12-09", lvl="Must fix", why="cross-service: readers not traced", gate="x")
            + ROW.format(d="2030-12-10", lvl="Must fix", why="cross-service: callers", gate="x")
            + ROW.format(d="2030-12-10", lvl="Worth a look", why="local: callers", gate="x")
            + ROW.format(d="2030-12-11", lvl="Must fix", why="local: edge shape", gate="x")
            + ROW.format(d="2030-12-16", lvl="Must fix", why="cross-service: deploy order", gate="x")
            + ROW.format(d="2030-12-16", lvl="Must fix", why="local: callers in the same file", gate="x")
        )
        self.assertEqual(rl.weekly(HEAD + rows), {"2030-W50": (2, 1), "2030-W51": (1, 1)})

    def test_must_fix_needs_scope_prefix(self):
        rows = (
            ROW.format(d="2030-12-16", lvl="Must fix", why="readers not traced", gate="none: x")
            + ROW.format(d="2030-12-16", lvl="Must fix", why="cross-service: readers", gate="none: x")
            + ROW.format(d="2030-12-16", lvl="Must fix", why="Local: edge shape", gate="none: x")
            + ROW.format(d="2030-12-16", lvl="Minor", why="w", gate="none: x")
        )
        bad = self.lint(rows)
        self.assertEqual(len(bad), 1)
        self.assertIn("cross-service:", bad[0])

    def test_misses_rate_checks_last_full_week_per_pr(self):
        def rows(cross):
            out = "".join(ROW.replace("repo#1", f"repo#{i}").format(d="2030-12-11", lvl="Minor", why="w", gate="x") for i in range(8))
            return out + cross * ROW.format(d="2030-12-12", lvl="Must fix", why="cross-service: callers", gate="x")
        monday_w51 = rl.dt.date(2030, 12, 16)
        self.assertTrue(rl.misses_rate_ok(HEAD + rows(4), monday_w51))   # 4 in 8 PRs = 0.5
        self.assertFalse(rl.misses_rate_ok(HEAD + rows(5), monday_w51))  # 5 in 8 PRs = 0.625
        self.assertIsNone(rl.misses_rate_ok(HEAD + rows(2), rl.dt.date(2030, 12, 30)))  # week with no rows


if __name__ == "__main__":
    unittest.main()
