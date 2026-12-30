"""What a diff asks to be mutated: changed lines and functions, the tests that import them, and mutmut's answers."""

import ast
import re
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from py_files import diff_path, is_source, python_files


SEP = chr(0x1C1)

KILLED = {"killed", "caught by type check"}
COUNTED_AS_NAMED = ("survived", "timeout", "no tests")
SRC_LAYOUT = "src"


def parse_changed_lines(diff: str) -> Dict[str, Set[int]]:
    """New-side line numbers per source .py file from a git diff -U0."""
    out: Dict[str, Set[int]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = diff_path(line) or ""
            path = name if is_source(name) else None
            if path:
                out.setdefault(path, set())
        elif path and line.startswith("@@"):
            hunk = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
            if hunk:
                start, size = int(hunk.group(1)), int(hunk.group(2) if hunk.group(2) is not None else 1)
                out[path].update(range(start, start + size))
    return out


def module_name(path: str) -> str:
    """The name tests import: a src/ layout's modules are imported without the src prefix."""
    parts = Path(path).with_suffix("").parts
    parts = parts[1:] if len(parts) > 1 and parts[0] == SRC_LAYOUT else parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def inside(path: str, root: str) -> str:
    return Path(path).relative_to(root or ".").as_posix()


def import_root(path: str, texts: Dict[str, str]) -> str:
    """The folder the tests import this file from ("backend" for backend/app/m.py imported as app.m); "" for the top."""
    parts = Path(path).parts
    for index in range(len(parts)):
        name = module_name("/".join(parts[index:]))
        if name and select_tests(texts, [name]):
            return "/".join(parts[:index])
    return ""


def function_spans(source: str) -> Dict[str, Tuple[int, int]]:
    """Mutmut's mangled name -> (first line, last line) for top-level functions and class methods."""
    spans: Dict[str, Tuple[int, int]] = {}
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.parse(source).body:
        if isinstance(node, funcs):
            spans["x_" + node.name] = (node.lineno, node.end_lineno or node.lineno)
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, funcs):
                    spans[f"x{SEP}{node.name}{SEP}{sub.name}"] = (sub.lineno, sub.end_lineno or sub.lineno)
    return spans


def changed_functions(source: str, lines: Set[int]) -> Set[str]:
    spans = function_spans(source).items()
    return {name for name, (first, last) in spans if any(first <= line <= last for line in lines)}


def parse_results(text: str) -> Dict[str, str]:
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^\s+(\S+__mutmut_\d+): (.+)$", text, re.M)}


def select_mutants(names: List[str], funcs_by_module: Dict[str, Set[str]], cap: int) -> Tuple[List[str], bool]:
    """Mutants of the changed functions, at most cap; second value says the cap cut some."""
    wanted = []
    for name in names:
        module, _, mangled = name.rpartition(".")
        if mangled.rsplit("__mutmut_", 1)[0] in funcs_by_module.get(module, ()):
            wanted.append(name)
    return wanted[:cap], len(wanted) > cap


def survivor_line(show: str, source_lines: List[str], func_start: int) -> Optional[int]:
    """File line of the first mutated line in a mutmut show diff (function-relative), checked against the real source."""
    rel = None
    for line in show.splitlines():
        hunk = re.match(r"@@ -(\d+)", line)
        if hunk:
            rel = int(hunk.group(1))
        elif rel is None or line.startswith("+"):
            if rel is not None:
                return None
        elif line.startswith("-"):
            real = func_start + rel - 1
            ok = 0 < real <= len(source_lines) and source_lines[real - 1].strip() == line[1:].strip()
            return real if ok else None
        else:
            rel += 1
    return None


def select_tests(texts: Dict[str, str], modules: List[str]) -> List[str]:
    picked = []
    for path, text in sorted(texts.items()):
        for mod in modules:
            parent, _, leaf = mod.rpartition(".")
            # a one-word module name is too common a word to count unless a line imports it
            before = r"(?<!\w)" if parent else r"(?m)^\s*(?:from\s+|import\s+(?:[\w.]+\s*,\s*)*)"
            direct = re.search(before + re.escape(mod) + r"(?!\w)", text)
            from_parent = parent and re.search(
                r"from\s+" + re.escape(parent) + r"\s+import\s+(?:\([^)]*\b" + leaf + r"\b|[^\n]*\b" + leaf + r"\b)",
                text,
            )
            if direct or from_parent:
                picked.append(path)
                break
    return picked


def test_texts(repo: Path) -> Dict[str, str]:
    """{path: text} of the test files, wherever the layout keeps them."""
    return {
        path: (repo / path).read_text(errors="ignore")
        for path in python_files(repo)
        if Path(path).name.startswith("test_") or Path(path).name == "tests.py" or path.endswith("_test.py")
    }


def count(results: Dict[str, str], names: List[str]) -> Dict[str, int]:
    out = {"killed": 0, "survived": 0, "timeout": 0, "no tests": 0, "other": 0}
    for name in names:
        status = results.get(name, "")
        out["killed" if status in KILLED else status if status in COUNTED_AS_NAMED else "other"] += 1
    return out
