import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_notes", ROOT / ".github/release_notes.py")
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

LOG = "## [Unreleased]\n\n- later\n\n## [1.2.0]\n\n- new\n\n## [1.1.0]\n\n- old\n"


def test_only_the_tagged_section_is_published():
    assert release_notes.notes_for("v1.2.0", "1.2.0", LOG) == "- new"
    assert release_notes.notes_for("v1.1.0", "1.1.0", LOG) == "- old"


@pytest.mark.parametrize("tag, version", [("v1.2.1", "1.2.0"), ("1.2.0", "1.2.0"), ("v9.0.0", "9.0.0")])
def test_a_mismatch_or_missing_section_stops_the_release(tag, version):
    with pytest.raises(ValueError):
        release_notes.notes_for(tag, version, LOG)


def test_this_repo_can_release_its_current_version():
    version = (ROOT / "VERSION").read_text().strip()
    assert release_notes.notes_for(f"v{version}", version, (ROOT / "CHANGELOG.md").read_text())
