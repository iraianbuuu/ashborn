import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# No test reads or writes the real home; the uv cache is kept so tools are not downloaded again.
os.environ.setdefault("UV_CACHE_DIR", str(Path.home() / ".cache/uv"))
os.environ["HOME"] = tempfile.mkdtemp(prefix="ashborn-test-home-")
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "hooks")]


def trust(repo: Path, home: Path | None = None) -> None:
    """Adds the repo to the trusted list under the (temporary) home."""
    path = (home or Path.home()) / ".ashborn/state/trusted-repos"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as out:
        out.write(f"{repo.resolve()}\n")


def coverage_installable() -> bool:
    cached = Path.home() / ".cache/changed-coverage" / f"{sys.version_info[0]}.{sys.version_info[1]}" / "coverage"
    if cached.is_dir():
        return True
    if not shutil.which("uv"):
        return False
    with tempfile.TemporaryDirectory() as target:
        cmd = ["uv", "pip", "install", "--quiet", "--python", sys.executable, "--target", target, "coverage"]
        return subprocess.run(cmd, capture_output=True, timeout=120).returncode == 0
