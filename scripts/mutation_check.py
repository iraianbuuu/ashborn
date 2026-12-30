#!/usr/bin/env python3
"""Mutation check scoped to a diff: mutmut on the changed functions, survivors reported on changed lines.

Usage: mutation_check.py --repo <checkout> --base <ref> [--tests <test files>] [--python <py>]
Exit 0: no survivor on a changed line (or nothing to check); 1: survivors; 2: setup failure.
Runs in a scratch copy of the working tree, so the checkout is never written to.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mutation_env import CACHE, SetupError, changed_in, copy_tree, find_python, mutmut_path, run, write_config  # noqa: E402
from mutation_select import (  # noqa: E402
    changed_functions,
    count,
    function_spans,
    import_root,
    inside,
    module_name,
    parse_changed_lines,
    parse_results,
    select_mutants,
    select_tests,
    survivor_line,
    test_texts,
)
from trust import how_to_trust, is_trusted  # noqa: E402


# changed_coverage.py and the tests read these names from here.
__all__ = [
    "SetupError",
    "changed_functions",
    "changed_in",
    "count",
    "find_python",
    "function_spans",
    "import_root",
    "inside",
    "module_name",
    "parse_changed_lines",
    "parse_results",
    "select_mutants",
    "select_tests",
    "survivor_line",
    "test_texts",
]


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
        except SetupError as problem:
            skipped.append((root, files, problem))
        else:
            found.append(Project(repo, root, files, tests))
    if skipped and not found:
        raise skipped[0][2]
    for root, files, reason in skipped:
        print(f"not mutated: {', '.join(Path(root, p).as_posix() for p in sorted(files))} ({reason})")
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


def main(argv: Optional[List[str]] = None) -> int:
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
