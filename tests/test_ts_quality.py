import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conftest import trust

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ts_quality.py"
NODE_MODULES = Path(os.environ.get("TEST_NODE_MODULES") or Path(__file__).resolve().parents[1] / "node_modules")
TSCONFIG = '{"compilerOptions": {"strict": true, "noEmit": true, "target": "es2022", "module": "esnext", "moduleResolution": "bundler"}, "include": ["src"]}\n'


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def long_function(name: str, body_lines: int) -> str:
    body = "".join(f"  total += {i};\n" for i in range(body_lines))
    return f"export function {name}(): number {{\n  let total = 0;\n{body}  return total;\n}}\n"


@unittest.skipUnless(
    all((NODE_MODULES / name).is_dir() for name in ("typescript",)), "needs typescript: set TEST_NODE_MODULES"
)
class TsQualityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "node_modules").symlink_to(NODE_MODULES)
        (self.repo / ".gitignore").write_text("node_modules\n")
        (self.repo / "tsconfig.json").write_text(TSCONFIG)
        (self.repo / "src/old.ts").write_text("export const loose = (x: any) => x;\n" + long_function("big", 45))
        (self.repo / "src/clean.ts").write_text("export const two: number = 2;\n")
        trust(self.repo)
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def run_gate(self):
        cmd = [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--base", "HEAD"]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    def write(self, rel: str, text: str):
        (self.repo / rel).write_text(text)

    def test_clean_change_passes(self):
        self.write("src/new.ts", "export const three: number = 3;\n")
        out = self.run_gate()
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("ts-quality: ok", out.stdout)

    def test_line_rules_flag_added_lines_only(self):
        self.write(
            "src/new.ts",
            "\n".join(
                [
                    "export const a = (v: any): number => v;",
                    "export const b = (v: unknown) => v as any;",
                    "export const c: Record<string, any> = {};",
                    "// TODO: send this later",
                    "export function d(): void { console.log('x'); }",
                    "",
                ]
            ),
        )
        out = self.run_gate().stdout
        self.assertIn("src/new.ts:1 any", out)
        self.assertIn("src/new.ts:2 any", out)
        self.assertIn("src/new.ts:3 any", out)
        self.assertIn("src/new.ts:4 comment", out)
        self.assertIn("src/new.ts:5 console-log", out)
        self.assertNotIn("src/old.ts:1", out)

    def test_waiver_on_line_or_line_above(self):
        self.write(
            "src/new.ts",
            "export const a = (v: any) => v; // ts-quality-ignore: third-party callback shape\n"
            "// ts-quality-ignore: logger not wired in this script\nconsole.log('ok');\n",
        )
        out = self.run_gate()
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_non_ts_and_test_files(self):
        self.write("notes.md", "const a: any = 1; console.log(a)\n")
        self.write("src/thing.test.ts", "console.log('debug in a test');\n")
        out = self.run_gate()
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_commented_out_code(self):
        self.write(
            "src/new.ts",
            "\n".join(
                [
                    "// const old = compute(rows);",
                    "// await save(order);",
                    "// fetch the rows the page lists",
                    "export const four: number = 4; // see total() for the sum",
                    "",
                ]
            ),
        )
        out = self.run_gate().stdout
        self.assertIn("src/new.ts:1 commented-out-code", out)
        self.assertIn("src/new.ts:2 commented-out-code", out)
        self.assertNotIn("src/new.ts:3", out)
        self.assertNotIn("src/new.ts:4", out)

    def test_parameter_count_and_complexity(self):
        branches = "".join(f"  if (v === {i}) return {i};\n" for i in range(10))
        self.write(
            "src/new.ts",
            "\n".join(
                [
                    "export function six(a: number, b: number, c: number, d: number, e: number, f: number): number { return a + b + c + d + e + f; }",
                    "export function five(a: number, b: number, c: number, d: number, e: number): number { return a + b + c + d + e; }",
                    f"export function branchy(v: number): number {{\n{branches}  return v && 1 ? -1 : 0;\n}}",
                    f"export function nested(v: number): number {{\n  const inner = (w: number): number => {{\n{branches}    return w;\n  }};\n  return inner(v);\n}}",
                    "",
                ]
            ),
        )
        out = self.run_gate().stdout
        self.assertIn("src/new.ts:1 parameters: six has 6 parameters (limit 5)", out)
        self.assertNotIn("src/new.ts:2", out)
        self.assertIn("src/new.ts:3 complexity: branchy has complexity 13 (limit 10)", out)
        self.assertNotIn("complexity: nested", out)

    def test_swallowed_catch(self):
        self.write(
            "src/c.ts",
            "\n".join(
                [
                    "export function e(f: () => void): void {",
                    "  try { f(); } catch {}",
                    "  try {",
                    "    f();",
                    "  } catch (err) {",
                    "    console.error(err);",
                    "  }",
                    "  try { f(); } catch (err) { throw new Error('wrapped', { cause: err }); }",
                    "}",
                    "",
                ]
            ),
        )
        out = self.run_gate().stdout
        self.assertIn("src/c.ts:2 empty-catch", out)
        self.assertIn("src/c.ts:5 log-only-catch", out)
        self.assertNotIn("src/c.ts:8", out)

    def test_function_crossing_forty_lines(self):
        self.write("src/f.ts", long_function("fresh", 45))
        self.write("src/old.ts", "export const loose = (x: any) => x;\n" + long_function("big", 46))
        out = self.run_gate().stdout
        self.assertIn("src/f.ts:1 function-length", out)
        self.assertNotIn("function-length: big", out)
        self.assertNotIn("src/old.ts:2 function-length", out)

    def test_http_status_numbers_flagged_in_source_not_tests(self):
        self.write(
            "src/route.ts",
            "\n".join(
                [
                    "type Res = { status(code: number): Res; statusCode: number };",
                    "export const send = (res: Res) => res.status(404);",
                    "export const ok = (res: Res) => res.statusCode === 200;",
                    "export const named = (res: Res, code: number) => res.status(code);",
                    "export const retries = 404 > 3;",
                    "",
                ]
            ),
        )
        self.write("src/route.test.ts", "export const expected = { status: 500 };\n")
        out = self.run_gate().stdout
        self.assertIn("src/route.ts:2 http-status-number", out)
        self.assertIn("src/route.ts:3 http-status-number", out)
        self.assertNotIn("src/route.ts:4 http-status", out)
        self.assertNotIn("src/route.ts:5 http-status", out)
        self.assertNotIn("route.test.ts", out)

    def test_generated_by_a_service_is_not_ai_attribution(self):
        self.write("src/g.ts", "// reports generated by the export route\nexport const g = 1;\n")
        out = self.run_gate().stdout
        self.assertNotIn("AI attribution", out)

    def test_long_describe_block_in_test_file_passes(self):
        self.write("src/h.test.ts", long_function("suite", 45))
        out = self.run_gate().stdout
        self.assertNotIn("function-length", out)

    def test_magic_strings_and_duplicate_constants(self):
        self.write("src/limits.ts", "export const MAX_RETRIES = 3;\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "limits")
        self.write(
            "src/m.ts",
            "\n".join(
                [
                    "export const isRetail = (t: string) => t === 'RETAIL';",
                    "export const isStr = (v: unknown) => typeof v === 'string';",
                    "export const MAX_RETRIES = 5;",
                    "",
                ]
            ),
        )
        out = self.run_gate().stdout
        self.assertIn("src/m.ts:1 magic-string", out)
        self.assertNotIn("src/m.ts:2 magic-string", out)
        self.assertIn("src/m.ts:3 duplicate-constant: MAX_RETRIES is already defined in src/limits.ts", out)

    def test_tsc_errors_only_in_changed_files(self):
        self.write("src/clean.ts", "export const two: number = 'two';\n")
        out = self.run_gate().stdout
        self.assertIn("src/clean.ts:1 tsc", out)
        self.assertNotIn("src/old.ts", out.replace("src/old.ts:1 any", ""))

    def test_old_tsc_error_on_untouched_line_is_not_reported(self):
        self.write("src/stale.ts", "export const bad: number = 'x';\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "old error")
        self.write("src/stale.ts", "export const bad: number = 'x';\nexport const fine: number = 1;\n")
        out = self.run_gate()
        self.assertNotIn("src/stale.ts:1 tsc", out.stdout)

    def test_one_touched_line_in_an_old_long_anonymous_callback_passes(self):
        def callback(lines: int) -> str:
            body = "".join(f"  total += {i};\n" for i in range(lines))
            return f"run(() => {{\n  let total = 0;\n{body}}});\n"

        text = "declare function run(f: () => void): void;\n" + callback(50) + callback(2)
        self.write("src/cb.ts", text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "callbacks")
        self.write("src/cb.ts", text.replace("total += 7;", "total += 70;"))
        self.assertNotIn("function-length", self.run_gate().stdout)

    def test_a_constant_in_a_test_file_is_not_the_home_to_import(self):
        self.write("src/a.test.ts", "export const LIMIT_ROWS = 3;\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "test constant")
        self.write("src/new.ts", "export const LIMIT_ROWS = 3;\n")
        self.assertNotIn("duplicate-constant", self.run_gate().stdout)

    def test_a_vite_style_tsconfig_with_references_is_type_checked(self):
        self.write("tsconfig.json", '{"files": [], "references": [{"path": "./tsconfig.app.json"}]}\n')
        self.write("tsconfig.app.json", TSCONFIG)
        self.write("src/new.ts", 'export const n: number = "text";\n')
        out = self.run_gate().stdout
        self.assertIn("src/new.ts:1 tsc: TS2322", out)

    def nested_package(self, config: str, config_text: str, source: str) -> str:
        (self.repo / "tsconfig.json").unlink()
        (self.repo / config).write_text(config_text)
        package = self.repo / "libs/err"
        (package / "src").mkdir(parents=True)
        (package / "package.json").write_text("{}\n")
        (package / source).write_text(
            "/** @type {number} */\nexport const n = 'text';\n"
            if source.endswith(".js")
            else 'export const n: number = "text";\n'
        )
        return self.run_gate().stdout

    def test_a_package_without_a_config_uses_the_nearest_one_above(self):
        config = '{"compilerOptions": {"strict": true, "noEmit": true, "target": "es2022"}, "include": ["libs"]}'
        self.assertIn("libs/err/src/a.ts:1 tsc: TS2322", self.nested_package("tsconfig.json", config, "src/a.ts"))

    def test_javascript_in_a_package_uses_the_nearest_jsconfig_above(self):
        config = '{"compilerOptions": {"checkJs": true, "noEmit": true, "target": "es2022"}, "include": ["libs"]}'
        self.assertIn("libs/err/src/a.js:2 tsc: TS2322", self.nested_package("jsconfig.json", config, "src/a.js"))

    def test_a_package_below_the_top_uses_its_own_typescript(self):
        (self.repo / "node_modules").unlink()
        (self.repo / "tsconfig.json").unlink()
        front = self.repo / "frontend"
        (front / "src").mkdir(parents=True)
        (front / "node_modules").symlink_to(NODE_MODULES)
        (front / "package.json").write_text("{}\n")
        (front / "tsconfig.json").write_text(TSCONFIG)
        args = "a, b, c, d, e, f"
        (front / "src/a.ts").write_text(f'export const n: number = "text";\nexport function six({args}: number) {{}}\n')
        out = self.run_gate().stdout
        self.assertIn("frontend/src/a.ts:1 tsc: TS2322", out)
        self.assertIn("frontend/src/a.ts:2 parameters: six", out)


if __name__ == "__main__":
    unittest.main()
