"""Which repos may have their own code run by the hooks and gate scripts.

A repo's eslint, tsc, typescript, mypy config, venv python and tests are code the repo's authors wrote. They run only
when the repo's real path is a line in ~/.ashborn/state/trusted-repos. A gate script also runs it for the one path
its parent, pr_quality_check.py, names in PARENT_TRUST. Hooks do not read that variable.
"""
import os
from pathlib import Path


PARENT_TRUST = "ASHBORN_TRUSTED_WORKTREE"


def trusted_file() -> Path:
    return Path.home() / ".ashborn/state/trusted-repos"


def is_trusted(repo: str | os.PathLike[str], from_parent: bool = False) -> bool:
    real = os.path.realpath(repo)
    if from_parent and os.environ.get(PARENT_TRUST) == real:
        return True
    try:
        lines = trusted_file().read_text().splitlines()
    except OSError:
        return False
    return real in {os.path.realpath(os.path.expanduser(line.strip())) for line in lines if line.strip()}


def how_to_trust(repo: str | os.PathLike[str]) -> str:
    return (f"{os.path.realpath(repo)} is not trusted, so its own code was not run. If you trust it, add the line "
            f"{os.path.realpath(repo)} to {trusted_file()}")
