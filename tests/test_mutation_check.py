import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import mutation_check as mc
from conftest import trust

MUTATION_PYTHON = os.environ.get("MUTATION_PYTHON", "")

DIFF = """diff --git a/app/a.py b/app/a.py
--- a/app/a.py
+++ b/app/a.py
@@ -3,0 +4,2 @@ def f():
+x
+y
@@ -10 +12 @@
-old
+new
@@ -20,2 +22,0 @@
-gone
-gone
diff --git a/app/b.py b/app/b.py
--- a/app/b.py
+++ b/app/b.py
@@ -1 +1 @@
+a
"""

SOURCE = """X = 1


def top(a):
    return a + 1


class K:
    def meth(self, b):
        return b * 2

    def other(self):
        return 0
"""

METH = "xǁKǁmeth"
OTHER = "xǁKǁother"


class ParseTest(unittest.TestCase):
    def test_changed_lines_from_hunks(self):
        got = mc.parse_changed_lines(DIFF)
        self.assertEqual(got["app/a.py"], {4, 5, 12})
        self.assertEqual(got["app/b.py"], {1})

    def test_only_app_python_files(self):
        diff = DIFF + "diff --git a/tests/t.py b/tests/t.py\n+++ b/tests/t.py\n@@ -1 +1 @@\n+x\n"
        diff += "diff --git a/app/c.txt b/app/c.txt\n+++ b/app/c.txt\n@@ -1 +1 @@\n+x\n"
        self.assertEqual(set(mc.parse_changed_lines(diff)), {"app/a.py", "app/b.py"})

    def test_module_name(self):
        self.assertEqual(mc.module_name("app/services/x.py"), "app.services.x")
        self.assertEqual(mc.module_name("app/services/__init__.py"), "app.services")

    def test_function_spans_name_functions_and_methods_like_mutmut(self):
        spans = mc.function_spans(SOURCE)
        self.assertEqual(set(spans), {"x_top", METH, OTHER})
        self.assertEqual(spans["x_top"], (4, 5))

    def test_changed_functions_only_those_holding_a_changed_line(self):
        self.assertEqual(mc.changed_functions(SOURCE, {5, 10}), {"x_top", METH})
        self.assertEqual(mc.changed_functions(SOURCE, {1}), set())

    def test_parse_results(self):
        text = (
            "    app.a.x_f__mutmut_1: killed\n"
            "    app.a.x_f__mutmut_2: survived\n"
            "    app.a.x_f__mutmut_3: not checked\n"
            "    app.a.x_f__mutmut_4: no tests\n"
            "sys:1: DeprecationWarning: noise\n"
        )
        self.assertEqual(
            mc.parse_results(text),
            {
                "app.a.x_f__mutmut_1": "killed",
                "app.a.x_f__mutmut_2": "survived",
                "app.a.x_f__mutmut_3": "not checked",
                "app.a.x_f__mutmut_4": "no tests",
            },
        )

    def test_select_mutants_keeps_changed_functions_and_caps(self):
        names = [f"app.a.x_top__mutmut_{i}" for i in range(1, 6)] + ["app.a.x_other__mutmut_1", "app.b.x_top__mutmut_1"]
        picked, capped = mc.select_mutants(names, {"app.a": {"x_top"}}, 3)
        self.assertEqual(picked, names[:3])
        self.assertTrue(capped)
        picked, capped = mc.select_mutants(names, {"app.a": {"x_top"}}, 300)
        self.assertEqual(picked, names[:5])
        self.assertFalse(capped)

    def test_survivor_line_maps_function_relative_hunk_to_file_line(self):
        show = (
            "# app.a.x_top__mutmut_1: survived\n--- app/a.py\n+++ app/a.py\n@@ -1,2 +1,2 @@\n"
            " def top(a):\n-    return a + 1\n+    return a - 1\n"
        )
        self.assertEqual(mc.survivor_line(show, SOURCE.splitlines(), 4), 5)

    def test_survivor_line_none_when_source_line_does_not_match(self):
        show = "--- a\n+++ a\n@@ -1,2 +1,2 @@\n def top(a):\n-    return zzz\n+    return a - 1\n"
        self.assertIsNone(mc.survivor_line(show, SOURCE.splitlines(), 4))

    def test_select_tests_by_import(self):
        texts = {
            "tests/test_a.py": "from app.services.x import f\n",
            "tests/test_b.py": "from app.services import x\n",
            "tests/test_c.py": "import app.services.x as m\n",
            "tests/test_d.py": "from app.services.xy import f\n",
            "tests/test_e.py": "from app.other import x\n",
            "tests/test_f.py": "patch('app.services.x.helper')\n",
        }
        self.assertEqual(
            mc.select_tests(texts, ["app.services.x"]),
            ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_f.py"],
        )

    def test_count(self):
        res = {"a": "killed", "b": "survived", "c": "timeout", "d": "not checked", "e": "caught by type check"}
        self.assertEqual(
            mc.count(res, ["a", "b", "c", "d", "e"]),
            {"killed": 2, "survived": 1, "timeout": 1, "no tests": 0, "other": 1},
        )


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True
    )


def run_tool(*args):
    return subprocess.run(["python3", mc.__file__, *args], capture_output=True, text=True)


@unittest.skipUnless(MUTATION_PYTHON, "set MUTATION_PYTHON to a python with pytest and mutmut available")
class EndToEndTest(unittest.TestCase):
    def make_repo(self, root: Path) -> Path:
        repo = root / "r"
        (repo / "app").mkdir(parents=True)
        (repo / "tests").mkdir()
        (repo / "app/__init__.py").write_text("")
        (repo / "app/m.py").write_text("def sign(n):\n    if n > 0:\n        return 1\n    return 0\n")
        (repo / "tests/test_m.py").write_text(
            "from app.m import sign, K\n\n\ndef test_sign():\n    assert sign(5) == 1\n\n\ndef test_twice():\n    assert K().twice(1) is not None\n"
        )
        trust(repo)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "base")
        (repo / "app/m.py").write_text(
            "def sign(n):\n    if n > 0:\n        return 1\n    return 0\n\n\nclass K:\n    def twice(self, n):\n        return n * 2\n"
        )
        return repo

    def status(self, repo):
        return subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout

    def test_survivor_on_changed_line_exits_1_and_leaves_repo_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(Path(tmp))
            before = self.status(repo)
            out = run_tool("--repo", str(repo), "--base", "HEAD", "--python", MUTATION_PYTHON)
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("app/m.py:9", out.stdout)
            self.assertEqual(self.status(repo), before)

    def test_no_changed_files_exits_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(Path(tmp))
            git(repo, "checkout", "-q", "--", ".")
            out = run_tool("--repo", str(repo), "--base", "HEAD")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("no changed", out.stdout)

    def test_bad_repo_exits_2(self):
        self.assertEqual(run_tool("--repo", "/nonexistent-xyz", "--base", "HEAD").returncode, 2)


class ChangedInTest(unittest.TestCase):
    def test_diff_prefix_settings_and_odd_names(self):
        for setting in ("diff.noprefix", "diff.mnemonicPrefix"):
            with self.subTest(setting), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                run = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t"]
                subprocess.run([*run, "init", "-q"], check=True)
                (repo / "my app.py").write_text("a = 1\n")
                subprocess.run([*run, "add", "."], check=True)
                subprocess.run([*run, "commit", "-qm", "base"], check=True)
                subprocess.run([*run, "config", setting, "true"], check=True)
                (repo / "my app.py").write_text("a = 2\n")
                (repo / "né.py").write_text("a = 1\n")
                self.assertEqual(mc.changed_in(repo, "HEAD"), {"my app.py": {1}, "né.py": {1}})


if __name__ == "__main__":
    unittest.main()
