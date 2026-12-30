#!/usr/bin/env python3
"""Runs ~/.ashborn/scripts/py_quality.py where code is written and committed.

PostToolUse(Edit|Write|MultiEdit) on a .py file: the lines that file adds are reformatted with ruff, and
findings on them come back to the agent (exit 2), so it fixes them while building.
PreToolUse(Bash) on 'git commit': findings anywhere in the repo's Python diff, or added source lines that no
test runs, deny the commit.
Only real findings block: a gate that crashes or a missing tool is reported on stderr and lets the work through.
The repo's own eslint, tsc and tests run only for repos listed in ~/.ashborn/state/trusted-repos.
"""

import json, os, re, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from git_command import commit_files, git_calls  # noqa: E402
import py_quality  # noqa: E402
from py_quality import is_test, python_files  # noqa: E402
from trust import PARENT_TRUST, is_trusted  # noqa: E402
from ui_lint import SCRIPT_EXTENSIONS as UI_EXTENSIONS  # noqa: E402
from ui_lint import is_built, package_of  # noqa: E402

GATE = SCRIPTS / "py_quality.py"
# ruff runs twice: format, then check
GATE_TIMEOUT = py_quality.GIT_TIMEOUT + 2 * py_quality.RUFF_TIMEOUT + py_quality.MYPY_TIMEOUT
UI_LINT = SCRIPTS / "ui_lint.py"
RUN_LOG = Path(os.environ.get("QUALITY_HOOK_LOG") or Path.home() / ".ashborn/state/quality/hook-runs.jsonl")
FINDING_RULE = re.compile(r"^\S+:\d+:? ([A-Za-z0-9_-]+)", re.M)
TS_GATE = SCRIPTS / "ts_quality.py"
COVERAGE_GATE = SCRIPTS / "changed_coverage.py"
# lines a check prints when it left part of the work out, which it does with exit 0 as well
SKIP_NOTES = ("function, file and catch limits not run", "tsc: skipped")


def repo_of(path: Path) -> Path | None:
    out = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip()) if out.returncode == 0 else None


def head_of(repo: Path) -> str:
    """HEAD, or the empty tree while the repo has no commit."""
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", "HEAD"], capture_output=True)
    if head.returncode == 0:
        return "HEAD"
    return subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-t", "tree", "/dev/null"], capture_output=True, text=True
    ).stdout.strip()


def base_of(repo: Path) -> str:
    """Where this work forked from the remote branch HEAD is fewest commits ahead of, so commits
    that branch gained later never count as this work's lines."""
    ahead: dict[str, int] = {}
    for ref in ("origin/main", "origin/master", "origin/staging"):
        count = subprocess.run(
            ["git", "-C", str(repo), "rev-list", "--count", f"{ref}..HEAD"], capture_output=True, text=True
        )
        if count.returncode == 0:
            ahead[ref] = int(count.stdout)
    if not ahead:
        return head_of(repo)
    ref = min(ahead, key=lambda name: ahead[name])
    fork = subprocess.run(["git", "-C", str(repo), "merge-base", ref, "HEAD"], capture_output=True, text=True)
    return fork.stdout.strip() or ref


def code_staged(repo: Path, files: list[str] | None = None) -> bool:
    """False only when every file the commit takes is non-code (docs, plans): those commits skip the gates."""
    files = commit_files(str(repo), [], []) if files is None else files
    return not files or any(name.endswith((".py", *UI_EXTENSIONS)) for name in files)


def findings_of(name: str, cmd: list[str], timeout: int, cwd: Path | None = None) -> str:
    """What the check found: "" when it passes, and also when it cannot run, which is reported on stderr."""
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"{name} did not run: {error}", file=sys.stderr)
        return ""
    for note in out.stdout.splitlines():
        if note.startswith(SKIP_NOTES):
            print(note, file=sys.stderr)
    if out.returncode == 1 and out.stdout.strip():
        return out.stdout.strip()
    if out.returncode:
        reason = (out.stderr.strip().splitlines() or [f"exit {out.returncode}"])[-1]
        print(f"{name} did not run: {reason}", file=sys.stderr)
    return ""


def gate(script: Path, repo: Path, base: str, *extra: str, timeout: int = 120) -> str:
    return findings_of(script.name, [sys.executable, str(script), "--repo", str(repo), "--base", base, *extra], timeout)


def run_gate(repo: Path, only: str | None = None) -> str:
    # After an edit only uncommitted lines count, so earlier commits on the branch are never reformatted.
    extra = ["--file", only, "--fix-format"] if only else []
    return gate(GATE, repo, head_of(repo) if only else base_of(repo), *extra, timeout=GATE_TIMEOUT)


def uncovered_lines(repo: Path) -> str:
    """Added source lines that no test runs; empty when the repo has no test files or is not trusted."""
    if not any(is_test(p) for p in python_files(repo)) or not is_trusted(repo):
        return ""
    return gate(COVERAGE_GATE, repo, base_of(repo), timeout=600)


def ts_gate(repo: Path, base: str) -> str:
    return gate(TS_GATE, repo, base, timeout=300)


def ui_findings(repo: Path, path: Path) -> str:
    """eslint (the repo's own config) on the edited file, ui_lint on the lines the diff adds, ts_quality on uncommitted lines."""
    rel = path.resolve().relative_to(repo.resolve()).as_posix()
    lint = ""
    if is_trusted(repo):
        package = package_of(repo, rel) or repo
        cmd = ["npx", "--no-install", "eslint", "--fix", path.resolve().relative_to(package.resolve()).as_posix()]
        lint = findings_of("eslint", cmd, 120, cwd=package)
    ui_lines = [line for line in gate(UI_LINT, repo, base_of(repo)).splitlines() if line.startswith(rel)]
    ts_lines = [line for line in ts_gate(repo, head_of(repo)).splitlines() if line.startswith(rel)]
    return "\n".join(filter(None, [lint, *ui_lines, *ts_lines]))


def log_run(event: dict, kind: str, repo: Path | None, report: str) -> None:
    """One row per checked edit or commit, clean or not, so catch and fix rates can be counted."""
    found = FINDING_RULE.findall(report or "")
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "session": (event.get("session_id") or "")[:8],
        "agent": event.get("agent_type") or "main",
        "repo": repo.name if repo else None,
        "findings": len(found),
        "rules": sorted(set(found)),
    }
    RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RUN_LOG.open("a") as out:
        out.write(json.dumps(row) + "\n")


def tell(report: str, heading: str) -> int:
    """Exit code after an edit: findings go back to the agent."""
    if not report:
        return 0
    print(f"{heading}; fix them now:\n{report}", file=sys.stderr)
    return 2


def after_ui_edit(event: dict, path: Path) -> int:
    repo = repo_of(path.parent)
    if not repo:
        return 0
    rel = path.resolve().relative_to(repo.resolve()).as_posix()
    if is_built(repo, rel):
        return 0
    report = ui_findings(repo, path) if package_of(repo, rel) else ""
    log_run(event, "edit", repo, report)
    return tell(report, "UI quality findings in the file you edited")


def after_python_edit(event: dict, path: Path) -> int:
    repo = repo_of(path.parent)
    if not repo:
        return 0
    report = run_gate(repo, path.resolve().relative_to(repo.resolve()).as_posix())
    log_run(event, "edit", repo, report)
    return tell(report, "py_quality findings on lines you added")


def after_edit(event: dict) -> int:
    path = Path((event.get("tool_input") or {}).get("file_path") or "")
    if not path.exists():
        return 0
    if path.suffix in UI_EXTENSIONS and "node_modules" not in path.parts:
        return after_ui_edit(event, path)
    return after_python_edit(event, path) if path.suffix == ".py" else 0


def commit_reason(repo: Path) -> str:
    """Why the commit must wait; empty when every check that could run passes."""
    report = run_gate(repo)
    if report:
        return f"py_quality must pass before this commit:\n{report}"
    base = base_of(repo)
    changed = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-only", base, "--", *[f"*{e}" for e in UI_EXTENSIONS]],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if changed:
        failed = gate(UI_LINT, repo, base) or ts_gate(repo, base)
        if failed:
            return f"UI checks must pass before this commit:\n{failed}"
    uncovered = uncovered_lines(repo)
    return f"Every added source line must run under a test before this commit:\n{uncovered}" if uncovered else ""


def before_commit(event: dict) -> int:
    command = (event.get("tool_input") or {}).get("command") or ""
    calls = git_calls(command, event.get("cwd") or ".")
    for index, (subcommand, args, folder, _) in enumerate(calls):
        repo = repo_of(Path(folder)) if subcommand == "commit" else None
        if not repo or not code_staged(repo, commit_files(str(repo), calls[:index], args, folder)):
            continue
        reason = commit_reason(repo)
        log_run(event, "commit", repo, reason)
        if reason:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": reason,
                        }
                    }
                )
            )
            break
    return 0


def main() -> int:
    # only pr_quality_check.py's own children may act on a parent's trust, so none of ours inherit it
    os.environ.pop(PARENT_TRUST, None)
    event = json.load(sys.stdin)
    if event.get("hook_event_name") == "PreToolUse":
        return before_commit(event)
    return after_edit(event)


if __name__ == "__main__":
    sys.exit(main())
