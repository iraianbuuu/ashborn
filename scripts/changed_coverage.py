#!/usr/bin/env python3
"""Changed-line coverage: every added line of a Python source file must run under the tests that import its module.

usage: changed_coverage.py --repo <checkout> --base <ref> [--python <py>]
Exit 0: every added statement ran, or no source file changed. Exit 1: an added line never ran,
a changed module has no test, or a selected test fails. coverage.py comes from an overlay per
interpreter, so the repo's environment is never changed.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mutation_check import (  # noqa: E402
    changed_in,
    find_python,
    import_root,
    inside,
    module_name,
    select_tests,
    test_texts,
)
from trust import how_to_trust, is_trusted  # noqa: E402

OVERLAY = Path.home() / ".cache/changed-coverage"


def overlay_for(python: str) -> Path:
    version = subprocess.run(
        [python, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()
    target = OVERLAY / version
    if not (target / "coverage").exists():
        subprocess.run(
            ["uv", "pip", "install", "--quiet", "--python", python, "--target", str(target), "coverage"],
            capture_output=True,
            check=True,
        )
    return target


def coverage_env(repo: Path, python: str, roots: list[str]) -> dict[str, str]:
    """The overlay, src/ and every folder the tests import from, ahead of everything else."""
    folders = [str(repo / root) for root in roots if root]
    if (repo / "src").is_dir():
        folders.append(str(repo / "src"))
    return {**os.environ, "PYTHONPATH": os.pathsep.join([str(overlay_for(python)), *folders])}


def coverage_by_file(repo: Path, python: str, tests: list[str], changed: dict[str, str]) -> tuple[dict, str]:
    """Runs the tests under coverage on {path: import root}; returns ({path: {executed, statements}}, failure)."""
    env = coverage_env(repo, python, sorted(set(changed.values())))
    with tempfile.TemporaryDirectory() as tmp:
        data, out = Path(tmp) / "data", Path(tmp) / "cov.json"
        cmd = [python, "-m", "coverage", "run", f"--data-file={data}", f"--include={','.join(sorted(changed))}"]
        cmd += ["-m", "pytest", "-q", "-p", "no:cacheprovider", *tests]
        run = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=600)
        if run.returncode != 0:
            return {}, "\n".join((run.stdout + run.stderr).strip().splitlines()[-15:])
        subprocess.run(
            [python, "-m", "coverage", "json", f"--data-file={data}", "-o", str(out)],
            cwd=repo,
            env=env,
            capture_output=True,
            check=True,
            timeout=120,
        )
        files = json.loads(out.read_text())["files"]
    return {
        path: {
            "executed": set(info["executed_lines"]),
            "statements": set(info["executed_lines"]) | set(info["missing_lines"]),
        }
        for path, info in files.items()
    }, ""


def findings(repo: Path, base: str, python: str) -> list[str]:
    changed = changed_in(repo, base)
    if not changed:
        return []
    texts = test_texts(repo)
    roots = {path: import_root(path, texts) for path in changed}
    modules = {path: module_name(inside(path, root)) for path, root in roots.items()}
    tests = select_tests(texts, list(modules.values()))
    if not tests:
        return [f"{path}: no test imports {modules[path]}; add one" for path in sorted(changed)]
    covered, failure = coverage_by_file(repo, python, tests, roots)
    if failure:
        return [f"tests fail:\n{failure}"]
    found = []
    for path, lines in sorted(changed.items()):
        info = covered.get(path)
        if not info:
            found.append(f"{path}: no test reaches {modules[path]}; add one")
            continue
        missed = sorted(lines & info["statements"] - info["executed"])
        found += [f"{path}:{row} not run by any test" for row in missed]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--python")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    if not is_trusted(repo, from_parent=True):
        print(how_to_trust(repo), file=sys.stderr)
        return 2
    found = findings(repo, args.base, find_python(repo, args.python))
    print("\n".join(found) if found else "changed-coverage: ok")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
