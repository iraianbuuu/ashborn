"""The findings and formatting that come from ruff and mypy, run through uvx."""

import json
import subprocess
from pathlib import Path

from py_files import has_main_block


RUFF_RULES = "F,E9,B,BLE,C90,PLR0911,PLR0912,PLR0913,PLR0915,PLR2004,N8,SIM,ARG,S608,RET,ERA001,T20,PLC0415"

RUFF_TIMEOUT, MYPY_TIMEOUT = 120, 120

MAX_COMPLEXITY = 10
PRINT_RULE = "T201"


class ToolFailedError(Exception):
    pass


def ruff_findings(repo: Path, files: list) -> list:
    cmd = [
        "uvx",
        "ruff",
        "check",
        "--isolated",
        "--output-format",
        "json",
        "--select",
        RUFF_RULES,
        "--config",
        f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
        *files,
    ]
    run = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=RUFF_TIMEOUT)
    if run.returncode not in (0, 1):
        raise ToolFailedError(f"ruff: {run.stderr.strip()}")
    out = run.stdout or "[]"
    return [
        (
            Path(item["filename"]).resolve().relative_to(repo.resolve()).as_posix(),
            item["location"]["row"],
            f"{item['code']} {item['message']}",
        )
        for item in json.loads(out)
        # A command-line script reports by printing; print stays a finding in every other file.
        if item["code"] != PRINT_RULE or not has_main_block(Path(item["filename"]).read_text(errors="replace"))
    ]


def format_ranges(repo: Path, path: str, lines: set) -> None:
    """ruff format applied only to the line ranges the diff adds, quotes left as the file has them.
    Ranges run bottom-up so a reformat cannot shift the ranges still to come."""
    for start, end in reversed(ranges(sorted(lines))):
        subprocess.run(
            [
                "uvx",
                "ruff",
                "format",
                "--isolated",
                "--line-length",
                "120",
                "--config",
                "format.quote-style='preserve'",
                "--range",
                f"{start}-{end}",
                path,
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=RUFF_TIMEOUT,
        )


def ranges(numbers: list) -> list:
    spans: list = []
    for number in numbers:
        if spans and number == spans[-1][1] + 1:
            spans[-1][1] = number
        else:
            spans.append([number, number])
    return spans
