#!/usr/bin/env python3
"""PreToolUse hook for read-only agents: refuses Bash commands that send non-GET HTTP requests.

A reminder, not a security barrier: a script file, a variable or another client gets past it.
A command opts out only by starting with ALLOW_HTTP_WRITE=1, which the brief must authorise.
"""

import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from git_command import scan  # noqa: E402

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CLIENT_WORD = re.compile(r"(?<![\w.-])(curl|wget|https?|xh|gh)(?![\w:./-])|\brequests\.|\bhttpx\.|\bfetch\(")
IN_CODE = re.compile(
    r"\b(requests|httpx)\.(post|put|patch|delete)\b"
    r"|\b(requests|httpx)\.(request|stream)\(\s*['\"](?i:post|put|patch|delete)"
    r"|\bfetch\(.{0,300}?method['\"]?\s*:\s*['\"`](?i:post|put|patch|delete)",
    re.S,
)
# curl short options that take a value, so the letters after one are that value
CURL_VALUE_FLAGS = "AbcCdDeEFhHKmoPQrtTuUwxXyYz"
HTTPIE_VALUE_FLAGS = {"-a", "--auth", "-o", "--output", "-p", "--print", "--session", "--timeout", "--verify"}
# the separator of an HTTPie request item: a=b and a:=1 and a@file send data, a:b is a header, a==b a query
ITEM = re.compile(r"[\w.\[\]-]*(==|:=|=@|=|:|@)")
SEPARATORS = ";&|\n()`"
REFUSAL = (
    "Blocked: non-GET HTTP request. Read-only unless the brief allows writes; "
    "then prefix the command with ALLOW_HTTP_WRITE=1."
)


def option(args: list[str], index: int, *names: str) -> str | None:
    """The value of the option at index when it is one of names: --name=value, -Xvalue or the next word."""
    word = args[index]
    for name in names:
        if word == name:
            return args[index + 1] if index + 1 < len(args) else ""
        if word.startswith(name + "=" if name.startswith("--") else name):
            return word[len(name) + name.startswith("--") :]
    return None


def is_write_method(value: str | None) -> bool:
    return (value or "").upper() in WRITE_METHODS


def curl_writes(args: list[str]) -> bool:
    method, body, get = None, False, "--get" in args
    for index, word in enumerate(args):
        if word.startswith("--"):
            method = option(args, index, "--request") or method
            body = body or word.startswith(("--data", "--json", "--form", "--upload-file"))
        elif word.startswith("-"):
            for position, flag in enumerate(word[1:], 1):
                body = body or flag in "dFT"
                get = get or flag == "G"
                if flag == "X":
                    method = word[position + 1 :] or (args[index + 1] if index + 1 < len(args) else "")
                if flag in CURL_VALUE_FLAGS:
                    break
    if method is not None:
        return is_write_method(method)
    return body and not get


def wget_writes(args: list[str]) -> bool:
    return any(
        word.startswith("--post-") or is_write_method(option(args, i, "--method")) for i, word in enumerate(args)
    )


def httpie_writes(args: list[str]) -> bool:
    if any(is_write_method(word) for word in args):
        return True
    positional, rest = [], iter(args)
    for word in rest:
        if word in HTTPIE_VALUE_FLAGS:
            next(rest, None)
        elif not word.startswith("-"):
            positional.append(word)
    if positional and positional[0].upper() in ("GET", "HEAD", "OPTIONS"):
        return False
    # the first positional word is the URL
    return any((item := ITEM.match(word)) and item[1] in (":=", "=@", "=", "@") for word in positional[1:])


def gh_writes(args: list[str]) -> bool:
    if "api" not in args:
        return False
    methods = [value for i in range(len(args)) if (value := option(args, i, "--method", "-X")) is not None]
    if methods:
        return is_write_method(methods[-1])
    return any(word.startswith(("-f", "-F", "--field", "--raw-field", "--input")) for word in args)


CLIENTS = {
    "curl": curl_writes,
    "wget": wget_writes,
    "http": httpie_writes,
    "https": httpie_writes,
    "xh": httpie_writes,
    "gh": gh_writes,
}


def writes(command: str) -> bool:
    if IN_CODE.search(command):
        return True
    lex = shlex.shlex(scan(command.replace("\\\n", " ")), posix=True, punctuation_chars=SEPARATORS)
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    try:
        words = list(lex)
    except ValueError:
        return bool(CLIENT_WORD.search(command))
    args: list[str] = []
    for word in [*words, ";"]:
        if word and not word.strip(SEPARATORS):
            for index, name in enumerate(args):
                check = None if "://" in name else CLIENTS.get(os.path.basename(name))
                if check and check(args[index + 1 :]):
                    return True
            args = []
            continue
        args.append(word)
        # a quoted command, as in bash -c "..." or ssh host "..."
        if " " in word and word != command and CLIENT_WORD.search(word) and writes(word):
            return True
    return False


def main() -> int:
    raw = sys.stdin.read()
    try:
        command = json.loads(raw)["tool_input"].get("command") or ""
        blocked = not command.startswith("ALLOW_HTTP_WRITE=1") and writes(command)
    except (ValueError, KeyError, TypeError, AttributeError):
        blocked = bool(CLIENT_WORD.search(raw))
    if blocked:
        print(REFUSAL, file=sys.stderr)
    return 2 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
