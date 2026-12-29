import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conftest import trust

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mutation_check.py"
NODE_MODULES = Path(os.environ.get("TEST_NODE_MODULES") or Path(__file__).resolve().parents[1] / "node_modules")

CALC_BASE = """export function isAdult(age: number): boolean {
  return age >= 18;
}
"""

CALC_HEAD = """export function isAdult(age: number): boolean {
  return age >= 18 && age < 200;
}

export function fee(n: number): number {
  return n > 10 ? n * 2 : n;
}
"""

CALC_TEST = """import { expect, test } from 'vitest';
import { isAdult } from '../src/calc';

test('adult boundary', () => {
  expect(isAdult(18)).toBe(true);
  expect(isAdult(17)).toBe(false);
});
"""

VITEST_CONFIG = """import { defineConfig } from 'vitest/config';
export default defineConfig({ test: { include: ['tests/**/*.test.ts'], environment: 'node' } });
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(
    all(
        (NODE_MODULES / name).is_dir()
        for name in (
            "typescript",
            "vitest",
        )
    ),
    "needs typescript and vitest: set TEST_NODE_MODULES",
)
class TsMutationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        (self.repo / "node_modules").symlink_to(NODE_MODULES)
        (self.repo / ".gitignore").write_text("node_modules\n")
        (self.repo / "package.json").write_text('{"name": "fixture", "type": "module"}\n')
        (self.repo / "vitest.config.ts").write_text(VITEST_CONFIG)
        (self.repo / "src/calc.ts").write_text(CALC_BASE)
        (self.repo / "tests/calc.test.ts").write_text(CALC_TEST)
        trust(self.repo)
        git(self.repo, "init", "-q")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self):
        cmd = [sys.executable, str(SCRIPT), "--lang", "ts", "--repo", str(self.repo), "--base", self.base]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=600)

    def test_kills_tested_mutant_and_reports_untested_changed_line(self):
        (self.repo / "src/calc.ts").write_text(CALC_HEAD)
        out = self.run_check()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertRegex(out.stdout, r"killed: [1-9]")
        self.assertIn("SURVIVED src/calc.ts:6", out.stdout)
        self.assertNotIn("SURVIVED src/calc.ts:2 >= -> >", out.stdout)

    def test_no_changed_ts_lines_prints_nothing_to_mutate(self):
        (self.repo / "README.md").write_text("docs only\n")
        out = self.run_check()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("nothing to mutate", out.stdout)

    def test_changed_file_without_related_test_is_no_test_never_killed(self):
        (self.repo / "src/other.ts").write_text("export const limit = (n: number) => n > 5;\n")
        out = self.run_check()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("NO TEST src/other.ts:1", out.stdout)
        self.assertRegex(out.stdout, r"killed: 0")

    def test_a_symlinked_node_modules_the_gitignore_misses_is_not_read(self):
        (self.repo / ".gitignore").write_text("node_modules/\n")
        (self.repo / "src/calc.ts").write_text(CALC_HEAD)
        out = self.run_check()
        self.assertNotIn("EISDIR", out.stderr)
        self.assertIn("SURVIVED src/calc.ts", out.stdout)


if __name__ == "__main__":
    unittest.main()
