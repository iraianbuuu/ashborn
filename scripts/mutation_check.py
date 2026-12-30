#!/usr/bin/env python3
"""Mutation check scoped to a diff: mutmut on the changed functions, survivors reported on changed lines.

Usage: mutation_check.py --repo <checkout> --base <ref> [--tests <test files>] [--python <py>]
Exit 0: no survivor on a changed line (or nothing to check); 1: survivors; 2: setup failure.
Runs in a scratch copy of the working tree, so the checkout is never written to.
"""

import argparse
import ast
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from py_quality import DIFF_ARGS, diff_path, is_source, python_files  # noqa: E402
from trust import how_to_trust, is_trusted  # noqa: E402

CACHE = Path.home() / ".cache" / "mutation-check"
SEP = chr(0x1C1)
KILLED = {"killed", "caught by type check"}
GIT_TIMEOUT = 120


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
    parts = parts[1:] if len(parts) > 1 and parts[0] == "src" else parts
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
            spans["x_" + node.name] = (node.lineno, node.end_lineno)
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, funcs):
                    spans[f"x{SEP}{node.name}{SEP}{sub.name}"] = (sub.lineno, sub.end_lineno)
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
        out["killed" if status in KILLED else status if status in ("survived", "timeout", "no tests") else "other"] += 1
    return out


class SetupError(Exception):
    pass


def run(cmd, cwd=None, env=None, timeout=None, check=True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True
        )
    except FileNotFoundError as error:
        raise SetupError(f"{error}") from error
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    if check and proc.returncode != 0:
        raise SetupError(f"{' '.join(map(str, cmd[:5]))} failed ({proc.returncode}):\n{out[-1500:]}")
    return subprocess.CompletedProcess(cmd, proc.returncode, out)


def git(repo: Path, *args: str) -> str:
    return run(["git", "-C", str(repo), *args], timeout=GIT_TIMEOUT).stdout


def find_python(repo: Path, override: Optional[str]) -> str:
    if override:
        return override
    roots = [repo]
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    configured = run(["git", "-C", str(common), "config", "core.worktree"], check=False).stdout.strip()
    roots.append((common / configured).resolve() if configured else common.parent)
    for root in roots:
        for venv in ("venv", ".venv"):
            py = root / venv / "bin" / "python"
            if py.exists():
                return str(py)
    raise SetupError("no venv in the checkout or its main checkout; pass --python")


def mutmut_path(python: str) -> Optional[Path]:
    """The folder to add for mutmut; None when the interpreter already has it."""
    if run([python, "-c", "import mutmut"], check=False).returncode == 0:
        return None
    ver = run([python, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"]).stdout.strip()
    target = CACHE / f"lib-{ver}"
    if not (target / "mutmut").exists():
        target.mkdir(parents=True, exist_ok=True)
        run([python, "-m", "pip", "install", "-q", "--target", str(target), "mutmut"], timeout=600)
    return target


def changed_in(repo: Path, base: str) -> Dict[str, Set[int]]:
    try:
        mb = git(repo, "merge-base", base, "HEAD").strip()
    except SetupError:
        mb = base
    changed = parse_changed_lines(git(repo, *DIFF_ARGS, mb, "--", "*.py"))
    for path in git(repo, "ls-files", "-z", "--others", "--exclude-standard", "--", "*.py").split("\0"):
        if path and is_source(path):
            changed[path] = set(range(1, len((repo / path).read_text().splitlines()) + 1))
    return {p: lines for p, lines in changed.items() if (repo / p).exists()}


def copy_tree(repo: Path, dest: Path) -> None:
    files = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    for rel in filter(None, files):
        src = repo / rel
        if src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel, follow_symlinks=False)


def write_config(work: Path, files: List[str], tests: List[str]) -> None:
    roots = sorted({Path(f).parts[0] for f in files})
    keep = sorted(e for e in os.listdir(work) if e not in (*roots, ".git", "mutants", "setup.cfg"))
    lines = ["[mutmut]", "source_paths=", *[f"  {r}" for r in roots], "only_mutate=", *[f"  {f}" for f in files]]
    lines += [
        "pytest_add_cli_args_test_selection=",
        *[f"  {t}" for t in tests],
        "also_copy=",
        *[f"  {e}" for e in keep],
    ]
    (work / "setup.cfg").write_text("\n".join(lines) + "\n")


@dataclass
class Project:
    """The changed files tests import from one folder; paths are relative to it."""

    repo: Path
    root: str
    changed: Dict[str, Set[int]]
    tests: List[str]


@dataclass
class Mutmut:
    python: str
    work: Path
    env: Dict[str, str]

    def run(self, *args: str, timeout: Optional[float] = None) -> str:
        cmd = [self.python, "-m", "mutmut", *args]
        return run(cmd, cwd=self.work, env=self.env, timeout=timeout, check=False).stdout

    def results(self) -> Dict[str, str]:
        return parse_results(self.run("results", "--all", "true"))


@dataclass
class Outcome:
    results: Dict[str, str]
    picked: List[str]
    capped: bool
    timed_out: bool = False


def targets(project: Project) -> Tuple[Dict[str, Set[str]], Dict[str, Tuple[str, int]]]:
    """(changed functions per module, {module.function: (path, first line)})."""
    funcs: Dict[str, Set[str]] = {}
    starts: Dict[str, Tuple[str, int]] = {}
    for path, lines in project.changed.items():
        source = (project.repo / project.root / path).read_text()
        spans = function_spans(source)
        module = module_name(path)
        funcs[module] = changed_functions(source, lines)
        for name in funcs[module]:
            starts[f"{module}.{name}"] = (path, spans[name][0])
    return funcs, starts


def tests_for(args: argparse.Namespace, texts: Dict[str, str], root: str, modules: List[str]) -> List[str]:
    """The test files to run, relative to the import root; mutmut only sees what is inside it."""
    found = [str(t) for t in args.tests] if args.tests else select_tests(texts, modules)
    if not found:
        raise SetupError("no test file imports a changed module; pass --tests")
    if not root:
        return found
    kept = [t[len(root) + 1 :] for t in found if t.startswith(f"{root}/")]
    if not kept:
        raise SetupError(f"the tests for code under {root}/ must be inside {root}/")
    return kept


def run_mutants(args: argparse.Namespace, mutmut: Mutmut, funcs: Dict[str, Set[str]]) -> Optional[Outcome]:
    """None when the changed functions hold no mutant."""
    deadline = time.monotonic() + args.timeout * 60
    mutmut.run("run", "__generate_only__", timeout=args.timeout * 60)
    listing = mutmut.results()
    if not listing:
        raise SetupError("mutmut produced no mutants (the covering tests may fail in the scratch copy)")
    picked, capped = select_mutants(list(listing), funcs, args.max_mutants)
    if not picked:
        return None
    timed_out = False
    try:
        mutmut.run("run", *picked, timeout=max(1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        timed_out = True
    return Outcome(mutmut.results(), picked, capped, timed_out)


def mutate(args: argparse.Namespace, project: Project, python: str, lib: Optional[Path]) -> int:
    funcs, starts = targets(project)
    CACHE.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="work-", dir=CACHE))
    try:
        copy_tree(project.repo, work)
        write_config(work / project.root, sorted(project.changed), project.tests)
        env = dict(os.environ)
        if lib:
            env["PYTHONPATH"] = f"{lib}{os.pathsep}{env.get('PYTHONPATH', '')}"
        mutmut = Mutmut(python, work / project.root, env)
        outcome = run_mutants(args, mutmut, funcs)
        if not outcome:
            print("no mutants in the changed functions")
            return 0
        return report(args, mutmut, project, outcome, starts)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def projects(args: argparse.Namespace, repo: Path, changed: Dict[str, Set[int]]) -> List[Project]:
    """The changed files that hold a changed function, grouped by the folder their tests import from."""
    texts = test_texts(repo)
    grouped: Dict[str, Dict[str, Set[int]]] = {}
    for path, lines in changed.items():
        if changed_functions((repo / path).read_text(), lines):
            root = import_root(path, texts)
            grouped.setdefault(root, {})[inside(path, root)] = lines
    found, skipped = [], []
    for root, files in grouped.items():
        try:
            tests = tests_for(args, texts, root, [module_name(p) for p in files])
        except SetupError as error:
            skipped.append((root, files, error))
        else:
            found.append(Project(repo, root, files, tests))
    if skipped and not found:
        raise skipped[0][2]
    for root, files, error in skipped:
        print(f"not mutated: {', '.join(Path(root, p).as_posix() for p in sorted(files))} ({error})")
    return found


def check(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        raise SetupError(f"{repo} is not a directory")
    changed = changed_in(repo, args.base)
    if not changed:
        print("no changed Python source files; nothing to mutate")
        return 0
    if not any(changed_functions((repo / path).read_text(), lines) for path, lines in changed.items()):
        print("changed lines are outside any function; nothing to mutate")
        return 0
    if not is_trusted(repo, from_parent=True):
        raise SetupError(how_to_trust(repo))
    python = find_python(repo, args.python)
    lib = mutmut_path(python)
    return max([mutate(args, project, python, lib) for project in projects(args, repo, changed)])


def print_summary(args: argparse.Namespace, project: Project, outcome: Outcome) -> None:
    results, picked = outcome.results, outcome.picked
    totals = count(results, picked)
    not_run = sum(1 for name in picked if results.get(name, "not checked") == "not checked")
    files = [Path(project.root, path).as_posix() for path in sorted(project.changed)]
    tests = [Path(project.root, path).as_posix() for path in project.tests]
    print(f"files: {', '.join(files)}\ntests: {', '.join(tests)}")
    print(
        f"mutants: {len(picked)}  killed: {totals['killed']}  survived: {totals['survived']}"
        f"  timeout: {totals['timeout']}  no tests: {totals['no tests']}  not run: {not_run}"
        f"  other: {totals['other'] - not_run}"
    )
    if outcome.capped:
        print(f"CAPPED at --max-mutants {args.max_mutants}: the changed functions have more mutants")
    if outcome.timed_out:
        print(f"CAPPED by the {args.timeout:g} minute wall-clock limit")


def survivors(mutmut: Mutmut, project: Project, outcome: Outcome, starts: dict) -> Tuple[list, int]:
    """(survivors on changed lines, how many sit elsewhere in the changed functions)."""
    on_changed, elsewhere = [], 0
    for name in [n for n in outcome.picked if outcome.results.get(n) in ("survived", "no tests")]:
        module, _, mangled = name.rpartition(".")
        path, start = starts[f"{module}.{mangled.rsplit('__mutmut_', 1)[0]}"]
        show = mutmut.run("show", name)
        line = survivor_line(show, (project.repo / project.root / path).read_text().splitlines(), start)
        if line is None or line in project.changed[path]:
            on_changed.append((Path(project.root, path).as_posix(), line, name, show))
        else:
            elsewhere += 1
    return on_changed, elsewhere


def report(args: argparse.Namespace, mutmut: Mutmut, project: Project, outcome: Outcome, starts: dict) -> int:
    print_summary(args, project, outcome)
    on_changed, elsewhere = survivors(mutmut, project, outcome, starts)
    print(
        f"survivors (incl. no tests) on changed lines: {len(on_changed)}  "
        f"(elsewhere in the changed functions, not listed: {elsewhere})"
    )
    for path, line, name, show in on_changed:
        where = f"{path}:{line}" if line else f"{path} (line unknown, inside a changed function)"
        print(f"\n{where}  {name}\n{show.split(chr(10), 1)[1] if chr(10) in show else show}")
    return 1 if on_changed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--tests", nargs="+")
    ap.add_argument("--python")
    ap.add_argument("--max-mutants", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=20, help="wall-clock minutes")
    ap.add_argument("--lang", choices=["py", "ts"], default="py", help="ts covers TypeScript and JavaScript")
    args = ap.parse_args(argv)
    if args.lang == "ts":
        if not is_trusted(args.repo, from_parent=True):
            print(f"setup failure: {how_to_trust(args.repo)}", file=sys.stderr)
            return 2
        cmd = ["node", str(Path(__file__).with_name("ts_mutate.mjs")), "--repo", args.repo, "--base", args.base]
        cmd += [f"--tests={t}" for t in args.tests or []]
        return subprocess.call(cmd + ["--max-mutants", str(args.max_mutants), "--timeout", str(args.timeout)])
    try:
        return check(args)
    except SetupError as error:
        print(f"setup failure: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
