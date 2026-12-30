import json
import subprocess
import sys

import pytest

from conftest import ROOT

HOOK = ROOT / "hooks/block-http-writes.py"
URL = "http://localhost/orders"


def code(command=None, raw=None):
    payload = raw if raw is not None else json.dumps({"tool_input": {"command": command}})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, text=True).returncode


@pytest.mark.parametrize(
    "command",
    [
        f"curl -X POST {URL}",
        f"curl -XDELETE {URL}",
        f"curl -X 'PUT' {URL}",
        f'curl -X"PATCH" {URL}',
        f"curl --request=POST {URL}",
        f"curl --request POST {URL}",
        f'curl "{URL}" -X POST',
        f"curl -sX post {URL}",
        f"curl -d a=1 {URL}",
        f"curl -da=1 {URL}",
        f"curl -sd@body {URL}",
        f"curl --data-raw=x {URL}",
        f"curl --json '{{}}' {URL}",
        f"curl -F f=@a {URL}",
        f"curl -Ff=@a {URL}",
        f"curl --form-string a=b {URL}",
        f"curl -T file {URL}",
        f"curl --upload-file=file {URL}",
        f"wget --method=DELETE {URL}",
        f"wget --post-data a=1 {URL}",
        f"http POST {URL} a=1",
        f"https put {URL}",
        f"xh --form DELETE {URL}",
        f"/usr/bin/curl -X POST {URL}",
        "gh api -X POST repos/o/r/issues",
        "gh api --method=DELETE repos/o/r",
        "gh api repos/o/r -f a=b",
        "gh api repos/o/r -F a=b",
        "gh api repos/o/r --input body.json",
        f"python3 -c 'import requests; requests.post(\"{URL}\")'",
        f"python3 -c 'httpx.delete(\"{URL}\")'",
        f"python3 -c 'requests.request(\"PATCH\", \"{URL}\")'",
        f"node -e 'fetch(\"{URL}\", {{method: \"POST\"}})'",
        f"bash -c 'curl -X POST {URL}'",
        f"echo ok; curl -X POST {URL}",
        f"curl -X POST {URL} -H 'unterminated",
    ],
)
def test_writes_are_blocked(command):
    assert code(command) == 2, command


@pytest.mark.parametrize(
    "command",
    [
        f"curl {URL}",
        f"curl -sS -o /tmp/d {URL}",
        f"curl -H 'X-Data: -d' {URL}",
        f"curl -G -d a=1 {URL}",
        f"curl -X GET {URL}",
        f"curl -D headers.txt {URL}",
        f"wget -q {URL}",
        f"http GET {URL}",
        f"xh {URL}",
        "gh api repos/o/r",
        "gh api -X GET repos/o/r -f a=b",
        "gh pr view 1",
        "rg -d 2 post src",
        "echo 'unterminated",
        f"ALLOW_HTTP_WRITE=1 curl -X POST {URL}",
    ],
)
def test_reads_are_allowed(command):
    assert code(command) == 0, command


def test_unparseable_hook_input():
    assert code(raw="{broken curl") == 2
    assert code(raw="{broken") == 0


@pytest.mark.parametrize(
    "command",
    [
        f"curl \\\n  -X POST {URL}",
        f"curl {URL} \\\n -d a=1",
        f"echo $(curl -X POST {URL})",
        f"(curl -X POST {URL})",
        f"x=`curl -X POST {URL}`",
        f'echo "$(curl -d a=1 {URL})"',
        f"http {URL} a=b",
        f"xh {URL} a:=1",
        f"http {URL} a@file",
        f"https -a user:pass {URL} name='John Smith'",
    ],
)
def test_hidden_and_implicit_writes_are_blocked(command):
    assert code(command) == 2, command


@pytest.mark.parametrize(
    "command",
    [
        f"curl -sG --data-urlencode q=a {URL}",
        f"curl -Gd a=1 {URL}",
        f"echo $(curl {URL})",
        f"(curl {URL})",
        f"http {URL} Accept:application/json q==a",
        f"xh '{URL}?a=1'",
        f"http GET {URL} a=b",
        f"curl \\\n {URL}",
    ],
)
def test_more_reads_are_allowed(command):
    assert code(command) == 0, command


@pytest.mark.parametrize(
    "command",
    [
        f"true # check\ncurl -X POST {URL}",
        f"echo a#b; curl -X POST {URL}",
        f"curl {URL}#top -X POST",
    ],
)
def test_a_hash_does_not_hide_a_write(command):
    assert code(command) == 2, command


@pytest.mark.parametrize("command", [f"curl {URL} # -X POST", f"echo ok # curl -X POST {URL}"])
def test_a_comment_writes_nothing(command):
    assert code(command) == 0, command
