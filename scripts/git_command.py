"""Reads a shell command the way the commit hooks need it: which git subcommands it runs, where, and on what files."""

import os
import re
import shlex
import subprocess

HEREDOC = re.compile(r"(<<-?[ \t]*(['\"]?)(\w+)\2[^\n]*)\n.*?^[ \t]*\3[ \t]*$", re.S | re.M)
OPERATOR = re.compile(r"[();&|\n]+")
QUOTED_OR_PAREN = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|[()]""")
BACKTICKS = re.compile(r"`((?:\\.|[^`\\])*)`")
PLACEHOLDER = re.compile("\x01(\\d+)\x01")
SKIPPED_WORDS = {
    "exec",
    "env",
    "time",
    "command",
    "nohup",
    "sudo",
    "nice",
    "timeout",
    "rtk",
    "then",
    "do",
    "else",
    "if",
    "while",
    "!",
    "{",
}
# options of those wrappers that take the next word
WRAPPER_VALUE_OPTIONS = {
    "sudo": {
        "-u",
        "-g",
        "-h",
        "-p",
        "-C",
        "-D",
        "-R",
        "-T",
        "-U",
        "-r",
        "-t",
        "--user",
        "--group",
        "--host",
        "--prompt",
        "--close-from",
        "--chdir",
        "--chroot",
        "--command-timeout",
        "--other-user",
        "--role",
        "--type",
    },
    "env": {"-u", "-C"},
    "exec": {"-a"},
    "nice": {"-n"},
    "timeout": {"-k", "-s", "--kill-after", "--signal"},
}
COMMIT_VALUE_FLAGS = "mFCct"
COMMIT_VALUE_OPTIONS = {
    "--message",
    "--file",
    "--author",
    "--date",
    "--reuse-message",
    "--reedit-message",
    "--template",
    "--trailer",
    "--fixup",
    "--squash",
    "--cleanup",
    "--pathspec-from-file",
}
SHELLS = {"bash", "sh", "zsh"}
CHANGE_FOLDER = ("cd", "pushd")
GIT = "git"
STAGE = "add"
TIMEOUT_WRAPPER = "timeout"
GIT_OPTIONS_WITH_VALUE = {"-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
TEST = re.compile(
    r"(pytest|unittest|tox|nox|node --test|npm t|(npm|pnpm|yarn|bun)( run)? (test|lint|build)|"
    r"npx (jest|vitest|tsc|playwright test)|(pnpm( exec| dlx)?|yarn|bunx|bun x) (jest|vitest)|"
    r"jest|vitest|next (lint|build)|php\d* -l|make (test|check)|go test|cargo test|(mvn|gradlew?)( -\S+| clean)* test|"
    r"dotnet test|rspec|phpunit|deno test)(?![\w.-])"
)
# commands that run another command, so the test runner may come later in the words
RUNNERS = re.compile(r"python[\d.]*|uv|poetry|pipenv|bundle|docker|xvfb-run")


def closing_paren(text: str, start: int) -> int:
    """Where the ( opened before start closes, or -1. Parentheses inside quotes do not count."""
    depth = 1
    for match in QUOTED_OR_PAREN.finditer(text, start):
        depth += {"(": 1, ")": -1}.get(match[0], 0)
        if not depth:
            return match.start()
    return -1


def scan(text: str, lifted: list[str] | None = None) -> str:
    """The command without its comments. With lifted, each $( ) and backtick substitution the shell would run is
    moved into that list and leaves \\x01<its position>\\x01 behind."""
    out, index, in_double = [], 0, False
    while index < len(text):
        char, end, inner = text[index], index + 1, None
        if char == "\\":
            end = index + 2
        elif char == "'" and not in_double:
            end = text.find("'", end) + 1 or len(text)
        elif char == '"':
            in_double = not in_double
        elif char == "#" and not in_double and (not index or text[index - 1] in " \t\n;&|()<>"):
            index = text.find("\n", index) % (len(text) + 1)
            continue
        elif text.startswith("$(", index) and (close := closing_paren(text, index + 2)) >= 0:
            end, inner = close + 1, text[index + 2 : close]
        elif char == "`" and (match := BACKTICKS.match(text, index)):
            end, inner = match.end(), match[1]
        if inner is None or lifted is None:
            out.append(text[index:end])
        else:
            out.append(f"\x01{len(lifted)}\x01")
            lifted.append(inner)
        index = end
    return "".join(out)


def segments(command: str, substitutions: bool = True) -> list[tuple[list[str], str]]:
    """(words, operator that follows) per simple command. Quoted text stays inside one word. The commands of a
    substitution come before the command that holds it, unless substitutions is off."""
    lifted: list[str] = []
    text = scan(HEREDOC.sub(r"\1", command).replace("\\\n", " "), lifted)
    lex = shlex.shlex(text, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    try:
        tokens = list(lex)
    except ValueError:
        tokens = re.findall(r"[();<>|&\n]+|[^\s();<>|&]+", text)
    found: list[tuple[list[str], str]] = []
    words: list[str] = []
    for token in tokens:
        if OPERATOR.fullmatch(token):
            if words:
                found.append((words, token.strip("\n") or ";"))
                words = []
        else:
            if substitutions:
                for number in PLACEHOLDER.findall(token):
                    found += [(inner, ";") for inner, _ in segments(lifted[int(number)])]
            words.append(token)
    return found + ([(words, "")] if words else [])


def program(words: list[str]) -> list[str]:
    """The words from the program name on, without assignments and wrappers; the name loses its folder."""
    wrapper, index = "", 0
    while index < len(words):
        word, name = words[index], os.path.basename(words[index])
        if name in SKIPPED_WORDS:
            wrapper = name
        elif index and word.startswith("-"):
            index += word in WRAPPER_VALUE_OPTIONS.get(wrapper, ())
        elif not (re.match(r"\w+=", word) or wrapper == TIMEOUT_WRAPPER and re.fullmatch(r"[\d.]+[smhd]?", word)):
            return [name, *words[index + 1 :]]
        index += 1
    return []


def shell_script(words: list[str]) -> str | None:
    """The command string of bash, sh or zsh -c (also -lc), from the words of program()."""
    if words and words[0] in SHELLS:
        for index in range(1, len(words) - 1):
            if re.fullmatch(r"-[a-z]*c", words[index]):
                return words[index + 1]
    return None


def is_test(words: list[str]) -> bool:
    words = program(words)
    if not words:
        return False
    if (script := shell_script(words)) is not None:
        return passes_only_if_tests_pass(script)
    plain = " ".join("_" if re.search(r"\s", word) else word for word in words)
    if TEST.match(plain):
        return True
    parts = plain.split(" ")
    return bool(RUNNERS.fullmatch(words[0])) and any(
        TEST.match(" ".join([os.path.basename(parts[i]), *parts[i + 1 :]])) for i in range(1, len(parts))
    )


def runs_tests(command: str) -> bool:
    for words, _ in segments(command):
        script = shell_script(program(words))
        if runs_tests(script) if script is not None else is_test(words):
            return True
    return False


def passes_only_if_tests_pass(command: str) -> bool:
    """True when the command runs tests and nothing around them (||, ;, a pipe) can hide a failure or skip them."""
    found = segments(command, substitutions=False)
    if found and found[-1][1].strip("()") == "&":
        return False
    for index, (words, _) in enumerate(found):
        if is_test(words):
            skipped = index > 0 and found[index - 1][1].strip("()") == "||"
            return not skipped and all(operator.strip("()") == "&&" for _, operator in found[index:-1])
    return False


def git_calls(command: str, cwd: str) -> list[tuple[str, list[str], str, int]]:
    """(subcommand, its arguments, folder it runs in, segment number) for every git call in the command."""
    calls = []
    for number, (words, _) in enumerate(segments(command)):
        words = program(words)
        if not words:
            continue
        if words[0] in CHANGE_FOLDER and len(words) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(words[1]))
        elif (inner := shell_script(words)) is not None:
            calls += [(*call[:3], number) for call in git_calls(inner, cwd)]
        elif words[0] == GIT:
            folder, rest = cwd, words[1:]
            while rest and rest[0].startswith("-"):
                if rest[0] == "-C" and len(rest) > 1:
                    folder = os.path.join(folder, os.path.expanduser(rest[1]))
                    rest = rest[2:]
                else:
                    rest = rest[2:] if rest[0] in GIT_OPTIONS_WITH_VALUE else rest[1:]
            if rest:
                calls.append((rest[0], rest[1:], folder, number))
    return calls


def names(repo: str, *args: str) -> list[str]:
    # -z keeps a non-ASCII name as it is instead of quoting it
    out = subprocess.run(["git", "-C", repo, args[0], "-z", *args[1:]], capture_output=True, text=True)
    return [name for name in out.stdout.split("\0") if name]


def commit_paths(args: list[str]) -> list[str]:
    """The file arguments of git commit, without options, their values and redirects."""
    paths: list[str] = []
    rest = iter(args)
    for arg in rest:
        if arg == "--":
            paths += rest
        elif "<" in arg or ">" in arg or arg in COMMIT_VALUE_OPTIONS:
            next(rest, None)
        elif re.match(r"-[^-]", arg):
            # in -am the value follows as the next word; in -mtext it is attached
            if next((i for i, flag in enumerate(arg) if flag in COMMIT_VALUE_FLAGS), None) == len(arg) - 1:
                next(rest, None)
        elif not arg.startswith("-"):
            paths.append(arg)
    return paths


def commit_files(repo: str, command_calls: list, args: list[str], folder: str | None = None) -> list[str]:
    """Staged files, plus what `commit -a`, named files (relative to folder) or an earlier `git add` will add."""
    files = names(repo, "diff", "--cached", "--name-only")
    added = any(call[0] == STAGE for call in command_calls)
    if added or any(arg == "--all" or re.match(r"-[a-zA-Z]*a", arg) for arg in args):
        files += names(repo, "diff", "--name-only")
    if added:
        files += names(repo, "ls-files", "--others", "--exclude-standard", "--full-name")
    if paths := commit_paths(args):
        files += names(folder or repo, "diff", "--name-only", "--", *paths)
    return files
