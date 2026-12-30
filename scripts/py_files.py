"""Which Python files a repo holds, what each one is, and the lines a diff adds to them."""

import ast
import os
import re
import subprocess
from pathlib import Path


# Fixed prefixes and unquoted names, whatever the user's diff.noprefix, diff.mnemonicPrefix or core.quotePath say.
DIFF_ARGS = (
    "-c",
    "core.quotePath=false",
    "diff",
    "-U0",
    "--no-color",
    "--no-ext-diff",
    "--src-prefix=a/",
    "--dst-prefix=b/",
)

GIT_TIMEOUT = 60
TEST_DIRS = ("tests", "test")
UNWALKED_DIRS = ("node_modules", "venv", "site-packages")

# Folders whose Python is not this repo's own code, at any depth; build output only at the top.
NOT_SOURCE_DIRS = {
    "tests",
    "migrations",
    "docs",
    "examples",
    "test",
    "vendor",
    "third_party",
    ".venv",
    "venv",
    "node_modules",
    "site-packages",
    "__pycache__",
}

BUILD_DIRS = {"build", "dist"}


def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-C", str(repo), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=GIT_TIMEOUT).stdout


def diff_path(line: str) -> str | None:
    """The file named by a "+++ " line of a DIFF_ARGS diff; None for a deleted file."""
    name = line[4:].rstrip("\t")
    if name.startswith('"'):
        # git quotes a name holding a quote, backslash or control character, C style, with the other bytes as they are
        name = name[1:-1].encode().decode("unicode_escape").encode("latin-1").decode(errors="replace")
    return name[2:] if name.startswith("b/") else None


def has_main_block(source: str) -> bool:
    """True for a command-line script: a top-level `if __name__ == "__main__":`. False when the file does not parse."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    guard = {"__name__", "'__main__'"}
    return any(
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.ops[0], ast.Eq)
        and {ast.unparse(node.test.left), ast.unparse(node.test.comparators[0])} == guard
        for node in tree.body
    )


def added_lines(repo: Path, base: str) -> dict:
    """{path: set(line numbers added or changed)} for .py files, working tree against base."""
    changed: dict = {}
    current = None
    for line in git(repo, *DIFF_ARGS, base, "--", "*.py").splitlines():
        if line.startswith("+++ "):
            current = diff_path(line)
            if current:
                changed.setdefault(current, set())
        elif line.startswith("@@") and current:
            hunk = re.search(r"\+(\d+)(,(\d+))?", line)
            if hunk:
                start, count = int(hunk.group(1)), int(hunk.group(3) or 1)
                changed[current].update(range(start, start + count))
    for path in filter(None, git(repo, "ls-files", "-z", "--others", "--exclude-standard", "--", "*.py").split("\0")):
        size = len((repo / path).read_text(errors="replace").splitlines())
        changed[path] = set(range(1, size + 1))
    return {path: lines for path, lines in changed.items() if lines and (repo / path).exists()}


def is_test(path: str) -> bool:
    name = Path(path).name
    in_test_folder = any(folder in TEST_DIRS for folder in Path(path).parts[:-1])
    return in_test_folder or name == "tests.py" or name.startswith("test_") or name.endswith("_test.py")


def is_source(path: str) -> bool:
    """A .py file that is this repo's own code: what size, naming, type, coverage and mutation checks judge."""
    parts = Path(path).parts
    return (
        path.endswith(".py")
        and not is_test(path)
        and parts[-1] not in ("conftest.py", "setup.py")
        and not parts[-1].endswith(("_pb2.py", "_pb2_grpc.py"))
        and not NOT_SOURCE_DIRS.intersection(parts[:-1])
        and not (len(parts) > 1 and parts[0] in BUILD_DIRS)
    )


def python_files(repo: Path) -> list:
    """Repo-relative paths of every .py file, hidden folders and virtualenvs left out."""
    found = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = [
            folder
            for folder in dirs
            if not folder.startswith(".")
            and folder not in UNWALKED_DIRS
            and not (Path(root) / folder / "pyvenv.cfg").exists()
        ]
        found += [(Path(root) / name).relative_to(repo).as_posix() for name in names if name.endswith(".py")]
    return sorted(found)
