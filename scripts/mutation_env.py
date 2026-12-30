"""The processes, interpreter and scratch copy a mutation run needs."""

import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set

from mutation_select import parse_changed_lines
from py_files import DIFF_ARGS, is_source


CACHE = Path.home() / ".cache" / "mutation-check"

MUTATION_GIT_TIMEOUT = 120
VENV_NAMES = ("venv", ".venv")


class SetupError(Exception):
    pass


def run(
    cmd: List[str],
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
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
    return run(["git", "-C", str(repo), *args], timeout=MUTATION_GIT_TIMEOUT).stdout


def find_python(repo: Path, override: Optional[str]) -> str:
    if override:
        return override
    roots = [repo]
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    configured = run(["git", "-C", str(common), "config", "core.worktree"], check=False).stdout.strip()
    roots.append((common / configured).resolve() if configured else common.parent)
    for root in roots:
        for venv in VENV_NAMES:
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
