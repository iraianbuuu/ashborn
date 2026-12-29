#!/usr/bin/env python3
"""Review receipts: a commit made by Claude Code may only hold code that a passing diff-reviewer run has seen.

snapshot  the reviewer records the content of every changed file and prints a RECEIPT line for its report
finish    diff-reviewer Stop hook: a report whose verdict is PASS makes its receipts valid
check     git pre-commit hook: refuses staged code whose exact content is in no valid receipt
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

STORE = Path(os.environ.get("RECEIPT_STORE") or Path.home() / ".ashborn/state/quality/receipts")
EXEMPT = re.compile(r"(\.md$|^\.claude/|/\.claude/)")
RECEIPT_LINE = re.compile(r"^\W*RECEIPT\W+(none|[0-9a-f]{12}-[0-9a-f]{8})\W*$", re.MULTILINE)
VERDICT_LINE = re.compile(r"^\W*VERDICT\W+(.*?)\W*$", re.MULTILINE)
LOOSE_PASS = re.compile(r"\bVERDICT\W+PASS")
SUBMODULE = "160000"


def git(repo: str, *args: str, index: str | None = None) -> str:
    env = {**os.environ, "GIT_INDEX_FILE": index} if index else None
    return subprocess.run(["git", "-C", repo, *args], env=env, capture_output=True, text=True, check=True).stdout


def ref_exists(repo: str, ref: str) -> bool:
    return subprocess.run(["git", "-C", repo, "rev-parse", "-q", "--verify", ref], capture_output=True, check=False).returncode == 0


def repo_key(repo: str) -> str:
    """The same for every worktree of one clone."""
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return hashlib.sha256(os.path.realpath(common).encode()).hexdigest()[:12]


def changed(repo: str, *diff_args: str, index: str | None = None) -> dict[str, str | None]:
    """Path to "mode blob" of the new side for each changed file; submodule pointers are left out."""
    fields = git(repo, "diff", "--raw", "--no-renames", "--no-abbrev", "-z", *diff_args, index=index).split("\0")
    rows = [(path, meta.split()) for meta, path in zip(fields[::2], fields[1::2], strict=False)]
    return {path: f"{meta[1]} {meta[3]}" for path, meta in rows if meta[1] != SUBMODULE}


def staged_content(repo: str, path: str, index: str | None) -> str:
    """"mode blob" of one file in the index; empty when the file is not there."""
    return " ".join(git(repo, "ls-files", "-s", "--", f":(top,literal){path}", index=index).split()[:2])


def merge_changes(repo: str, index: str | None) -> dict[str, str | None]:
    """Files where the merge result is not simply the version of the one side that changed them."""
    base = git(repo, "merge-base", "HEAD", "MERGE_HEAD").split()[0]
    ours, theirs = changed(repo, base, "HEAD"), changed(repo, base, "MERGE_HEAD")
    result = changed(repo, "--cached", base, index=index)
    return {path: staged_content(repo, path, index) for path in ours.keys() | theirs.keys() | result.keys()
            if (path in ours and path in theirs and ours[path] != theirs[path])
            or result.get(path) != ours.get(path, theirs.get(path))}


def commit_changes(repo: str, index: str | None = None) -> dict[str, str | None]:
    """What a commit of this index would change."""
    return merge_changes(repo, index) if ref_exists(repo, "MERGE_HEAD") else changed(repo, "--cached", index=index)


def worktree_changes(repo: str, base: str | None) -> dict[str, str | None]:
    """Stages everything into a throwaway copy of the index, so git applies its own filters, modes and links."""
    top = git(repo, "rev-parse", "--show-toplevel").strip()
    real = git(top, "rev-parse", "--path-format=absolute", "--git-path", "index").strip()
    with tempfile.TemporaryDirectory() as tmp:
        index = os.path.join(tmp, "index")
        if os.path.exists(real):
            shutil.copy2(real, index)
        git(top, "add", "-A", index=index)
        since_base = changed(top, "--cached", base, index=index) if base else {}
        return {**since_base, **commit_changes(top, index)}


def snapshot(args: argparse.Namespace) -> int:
    if args.head:
        files = changed(args.repo, f"{args.base}...{args.head}")
    else:
        files = commit_changes(args.repo) if args.staged else worktree_changes(args.repo, args.base)
    ident = f"{repo_key(args.repo)}-{uuid.uuid4().hex[:8]}"
    STORE.mkdir(parents=True, exist_ok=True)
    (STORE / f"{ident}.pending").write_text(json.dumps(files))
    print(f"RECEIPT: {ident}")
    return 0


def finish(_: argparse.Namespace) -> int:
    event = json.load(sys.stdin)
    report = event.get("last_assistant_message") or ""
    verdicts = VERDICT_LINE.findall(report)
    passed = bool(verdicts) and set(verdicts) == {"PASS"}
    idents = RECEIPT_LINE.findall(report)
    unclear = LOOSE_PASS.search(report) and all(verdict.startswith("PASS") for verdict in verdicts)
    if unclear and not (passed and idents) and not event.get("stop_hook_active"):
        print("The commit would be refused: a passing report needs the line 'VERDICT: PASS' and the RECEIPT line printed by "
              "review_receipt.py snapshot ('RECEIPT: none' when the diff is not going to be committed), each alone on its "
              "line. Send the whole report again.", file=sys.stderr)
        return 2
    for ident in idents:
        old, new = (".pending", ".json") if passed else (".json", ".pending")
        if (STORE / f"{ident}{old}").exists():
            (STORE / f"{ident}{old}").rename(STORE / f"{ident}{new}")
    return 0


def check(_: argparse.Namespace) -> int:
    if not os.environ.get("CLAUDECODE"):
        return 0
    staged = commit_changes(".")
    reviewed = {item for path in STORE.glob(f"{repo_key('.')}-*.json") for item in json.loads(path.read_text()).items()}
    missing = sorted(path for path, content in staged.items() if not EXEMPT.search(path) and (path, content) not in reviewed)
    if missing:
        print("Commit refused: no passing diff-reviewer run has seen this exact content:\n  " + "\n  ".join(missing) +
              "\nRun the diff-reviewer agent on it, then commit without editing these files.", file=sys.stderr)
    return 1 if missing else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    snap = commands.add_parser("snapshot")
    snap.add_argument("--repo", required=True)
    snap.add_argument("--base", help="default: what a commit would change now")
    snap.add_argument("--head", help="review a commit range instead of the working tree; needs --base")
    snap.add_argument("--staged", action="store_true")
    snap.set_defaults(run=snapshot)
    commands.add_parser("finish").set_defaults(run=finish)
    commands.add_parser("check").set_defaults(run=check)
    args = parser.parse_args()
    if getattr(args, "head", None) and not args.base:
        parser.error("--head needs --base")
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
