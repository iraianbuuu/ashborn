#!/usr/bin/env python3
"""Advisory quality check of a pull request: the added-line gates, changed-line coverage and the mutation check,
run on the PR head in a throwaway worktree against the merge base with the target branch.

usage: pr_quality_check.py --repo <checkout> --head <ref> --base <ref> [--out <dir>] [--skip-mutation]
This runs PR code (its tests, tsc and typescript) on this machine, only when --repo is listed in
~/.ashborn/state/trusted-repos. Check processes get PATH, HOME, LANG and TMPDIR and nothing else from the environment.
Writes <out>/<repo>-<head sha>.md and prints its path. Exit 0 whatever the findings (the check never blocks);
exit 2 when the refs cannot be resolved or the worktree cannot be made.
"""

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from trust import PARENT_TRUST, how_to_trust, is_trusted  # noqa: E402
from ui_lint import SCRIPT_EXTENSIONS  # noqa: E402

CHILD_ENV = ("PATH", "HOME", "LANG", "TMPDIR")
TAIL = 60


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    output: str


@dataclass(frozen=True)
class PullRequest:
    repo: Path
    head: str
    base: str
    merge_base: str


class WorktreeError(Exception):
    pass


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def resolve(repo: Path, ref: str) -> str:
    """The commit for ref, trying origin/<ref> after a best-effort fetch when ref is not local."""
    for candidate in (ref, f"origin/{ref}"):
        try:
            return git(repo, "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}")
        except subprocess.CalledProcessError:
            continue
    subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", ref], capture_output=True, timeout=120)
    return git(repo, "rev-parse", "--verify", "--quiet", "FETCH_HEAD^{commit}")


def link_node_modules(repo: Path, worktree: Path) -> None:
    """tsc in the worktree needs the main checkout's node_modules; a symlink leaves the checkout untouched."""
    source, target = repo / "node_modules", worktree / "node_modules"
    if source.is_dir() and not target.exists():
        target.symlink_to(source)


def run_check(name: str, cmd: list, cwd: Path, timeout_s: int, extra_env: dict | None = None) -> CheckResult:
    env = {key: os.environ[key] for key in CHILD_ENV if key in os.environ} | (extra_env or {})
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return CheckResult(name, "timed out", f"stopped after {timeout_s} s")
    text = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-TAIL:])
    status = {0: "ok", 1: "findings"}.get(proc.returncode, "setup failed")
    return CheckResult(name, status, text)


def checks_for(changed: list, worktree: Path, merge_base: str, args: argparse.Namespace) -> list:
    """(name, command, timeout) per check that applies to the changed file types; None marks a skipped check."""
    py = any(p.endswith(".py") for p in changed)
    ts = any(p.endswith(SCRIPT_EXTENSIONS) for p in changed)
    common = ["--repo", str(worktree), "--base", merge_base]
    mutation_langs = (["py"] if py else []) + (["ts"] if ts else [])
    found: list = [
        ("py-quality", [sys.executable, str(SCRIPTS / "py_quality.py"), *common], 600)
        if py
        else ("py-quality", None, 0),
        ("ts-quality", [sys.executable, str(SCRIPTS / "ts_quality.py"), *common], 600)
        if ts
        else ("ts-quality", None, 0),
        ("changed-coverage", [sys.executable, str(SCRIPTS / "changed_coverage.py"), *common], 900)
        if py
        else ("changed-coverage", None, 0),
    ]
    for lang in mutation_langs or ["py"]:
        cmd = [
            sys.executable,
            str(SCRIPTS / "mutation_check.py"),
            *common,
            "--lang",
            lang,
            "--timeout",
            str(args.mutation_minutes),
        ]
        skip = args.skip_mutation or not mutation_langs
        found.append(
            (
                "mutation" if lang == "py" else "mutation-ts",
                None if skip else cmd,
                int(args.mutation_minutes * 60) + 300,
            )
        )
    return found


def report(pull: PullRequest, changed: list, results: list) -> str:
    rows = "\n".join(f"| {r.name} | {r.status} |" for r in results)
    sections = "\n\n".join(
        f"## {r.name}: {r.status}\n\n```\n{r.output or '(no output)'}\n```" for r in results if r.status != "skipped"
    )
    return (
        f"# PR quality check: {pull.repo.name} {pull.head[:10]}\n\n"
        f"Advisory, nothing enforced. Base {pull.base} (merge base {pull.merge_base[:10]}), {len(changed)} changed files, "
        f"run {datetime.now():%Y-%m-%d %H:%M}. Gates judge added lines only.\n\n"
        f"| check | result |\n|---|---|\n{rows}\n\n{sections}\n"
    )


def check_pr(pull: PullRequest, args: argparse.Namespace) -> str:
    repo, merge_base = pull.repo, pull.merge_base
    worktree = Path(args.worktree_dir).expanduser() / f"prcheck-{repo.name}-{pull.head[:10]}"
    try:
        git(repo, "worktree", "add", "-q", "--detach", str(worktree), pull.head)
    except subprocess.CalledProcessError as error:
        raise WorktreeError(f"cannot make the worktree {worktree}: {error.stderr.strip()}") from error
    try:
        link_node_modules(repo, worktree)
        listed = git(worktree, "diff", "--name-only", "-z", "--diff-filter=AM", merge_base)
        changed = [name for name in listed.split("\0") if name]
        # the worktree is trusted only because its repo is listed, and only for these children
        trust = {PARENT_TRUST: os.path.realpath(worktree)} if is_trusted(repo) else {}
        results = [
            CheckResult(name, "skipped", "") if cmd is None else run_check(name, cmd, worktree, timeout, trust)
            for name, cmd, timeout in checks_for(changed, worktree, merge_base, args)
        ]
        return report(pull, changed, results)
    finally:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)], capture_output=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--head", required=True, help="PR source branch or commit")
    parser.add_argument("--base", required=True, help="PR target branch")
    parser.add_argument("--out", default=str(Path.home() / ".ashborn/state/quality/pr-reports"))
    parser.add_argument("--worktree-dir", default=str(Path.home() / ".ashborn/state/quality/worktrees"))
    parser.add_argument("--mutation-minutes", type=float, default=20)
    parser.add_argument("--skip-mutation", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    try:
        head, base_sha = resolve(repo, args.head), resolve(repo, args.base)
        merge_base = git(repo, "merge-base", base_sha, head)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        print(f"pr-quality-check: cannot resolve --head {args.head} or --base {args.base} in {repo}")
        return 2
    if not is_trusted(repo):
        print(how_to_trust(repo), file=sys.stderr)
    try:
        text = check_pr(PullRequest(repo, head, args.base, merge_base), args)
    except WorktreeError as error:
        print(f"pr-quality-check: {error}".replace("\n", " "))
        return 2
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{repo.name}-{head[:10]}.md"
    path.write_text(text)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
