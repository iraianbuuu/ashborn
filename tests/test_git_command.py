import json
import subprocess
import sys

import pytest

from conftest import ROOT
from git_command import commit_files, git_calls, passes_only_if_tests_pass

GATE = ROOT / "hooks/commit-gate.py"


def gate(command, cwd=None, transcript=None):
    event = {"tool_input": {"command": command}, "cwd": str(cwd or ""), "transcript_path": str(transcript or "")}
    out = subprocess.run(
        [sys.executable, str(GATE)], input=json.dumps(event), capture_output=True, text=True, check=True
    )
    return "deny" in out.stdout


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True
    )


def session(tmp_path, *test_commands):
    """A transcript with a code edit, the given passing Bash calls and a review."""
    calls = [
        ("Edit", {"file_path": "app.py", "old_string": "a = 1", "new_string": "a = 2"}),
        *[("Bash", {"command": c}) for c in test_commands],
        ("Agent", {"description": "review"}),
    ]
    lines = []
    for number, (name, tool_input) in enumerate(calls):
        lines.append(
            {"message": {"content": [{"type": "tool_use", "id": str(number), "name": name, "input": tool_input}]}}
        )
        lines.append({"message": {"content": [{"type": "tool_result", "tool_use_id": str(number), "is_error": False}]}})
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(map(json.dumps, lines)))
    return path


@pytest.mark.parametrize(
    "command",
    [
        "pytest -q && git commit -m x",
        "go test ./... && git commit -m x",
        "cargo test; git push",
        "git commit -m x && yarn test",
        "cd api && ./venv/bin/pytest && git commit -m x",
        "bash -c 'pytest -q && git commit -m x'",
    ],
)
def test_a_test_chained_to_a_commit_is_refused(command):
    assert gate(command)


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'run pytest and npm test'",
        "git commit -m \"$(cat <<'EOF'\nfix: it's done\npytest\nEOF\n)\"",
        "git stash push -m pytest",
        "git log --grep commit",
        "git push --dry-run && pytest",
        "echo git commit && pytest",
    ],
)
def test_quoted_words_and_other_subcommands_are_not_a_chained_commit(command):
    assert not gate(command)


def test_dry_run_inside_a_message_is_not_an_argument():
    assert gate("pytest && git commit -m 'no --dry-run here'")


@pytest.mark.parametrize(
    "command",
    [
        "pytest -q",
        "go test ./...",
        "cargo test",
        "pnpm test",
        "yarn test",
        "bun test",
        "mvn -q test",
        "./gradlew test",
        "dotnet test",
        "bundle exec rspec",
        "vendor/bin/phpunit",
        "deno test",
        "cd api && uv run --no-project pytest 2>&1",
    ],
)
def test_a_plain_passing_test_run_counts(tmp_path, command):
    assert not gate("git commit -m x", tmp_path, session(tmp_path, command))


@pytest.mark.parametrize(
    "command",
    ["pytest || true", "pytest; echo done", "pytest | tail -5", "pytest\necho done", "echo 'pytest'", "cat pytest.ini"],
)
def test_a_test_whose_failure_is_hidden_is_no_pass(tmp_path, command):
    assert gate("git commit -m x", tmp_path, session(tmp_path, command))


def test_unstaged_code_counts_for_commit_a_and_a_chained_add(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "app.py").write_text("a = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    (repo / "app.py").write_text("a = 2\n")
    (repo / "notes.md").write_text("x\n")
    git(repo, "add", "notes.md")
    untested = session(tmp_path)
    assert not gate("git commit -m x", repo, untested)
    assert gate("git commit -am x", repo, untested)
    assert gate("git add app.py && git commit -m x", repo, untested)
    assert gate(f"cd {repo} && git commit -am x", tmp_path, untested)


def two_files(tmp_path):
    """A repo with a changed app.py and a staged notes.md."""
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / "sub/app.py").write_text("a = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    (repo / "sub/app.py").write_text("a = 2\n")
    (repo / "notes.md").write_text("x\n")
    git(repo, "add", "notes.md")
    return repo


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m x sub/app.py",
        "git commit --only sub/app.py -m x",
        "git commit -m x --include sub/app.py",
        "git commit -m x -- sub/app.py",
        "cd sub && git commit -m x app.py",
        "git commit -m docs && git commit -am code",
        "bash -c 'git add sub && git commit -m x'",
        "bash -lc 'git commit -am x'",
        "sh -c 'git commit -am x'",
        "zsh -lc 'git commit -am x'",
        "timeout 60 git commit -am x",
        "sudo -u me git commit -am x",
        "env -u A B=1 git commit -am x",
        "nice -n 5 git commit -am x",
        "command git commit -am x",
        "git push",
        "git commit -m docs && git push",
    ],
)
def test_code_reaching_a_commit_or_push_is_gated(tmp_path, command):
    assert gate(command, two_files(tmp_path), session(tmp_path))


@pytest.mark.parametrize("command", ["git commit -m sub/app.py", "git commit -F sub/app.py > out.log"])
def test_option_values_and_redirects_are_not_commit_paths(tmp_path, command):
    assert not gate(command, two_files(tmp_path), session(tmp_path))


@pytest.mark.parametrize(
    "command",
    [
        "tox",
        "nox",
        "node --test",
        "npm t",
        "npx vitest run",
        "pnpm vitest",
        "yarn jest",
        "bunx vitest",
        "make check",
        "timeout 60 pytest",
        "bash -lc pytest",
    ],
)
def test_more_runners_count_as_a_test_run(tmp_path, command):
    assert not gate("git commit -m x", tmp_path, session(tmp_path, command))


def test_quality_hook_reads_commit_paths_from_a_subfolder(tmp_path):
    repo = two_files(tmp_path)
    ((_, args, folder, _),) = git_calls("cd sub && git commit -m x app.py", str(repo))
    assert "sub/app.py" in commit_files(str(repo), [], args, folder)


@pytest.mark.parametrize(
    "command",
    [
        "git status # check\ngit push",
        "git status;# it's\ngit push",
        "exec git push",
        "sudo --user me git push",
        "exec -a name git push",
        'echo "$(git push)"',
        "echo `git push`",
        'echo "`git push`"',
        'x="$(echo "a) # b"; git push)"',
        'echo "$(echo "a # b")"; git push',
    ],
)
def test_hidden_git_calls_are_seen(command):
    assert "push" in [call[0] for call in git_calls(command, ".")]


@pytest.mark.parametrize(
    "command",
    [
        "git log # then git push",
        "echo '$(git push)'",
        "echo '`git push`'",
        'echo "\\$(git push)"',
    ],
)
def test_comments_and_literal_substitutions_run_nothing(command):
    assert "push" not in [call[0] for call in git_calls(command, ".")]


@pytest.mark.parametrize("command", ['git commit -m "fix #12"', "git commit -m fix#12", "git commit -m 'a # b'"])
def test_hash_inside_a_word_or_quotes_is_kept(command):
    ((_, args, _, _),) = git_calls(command, ".")
    assert "#" in args[-1]


def test_a_substitution_keeps_the_words_after_it(tmp_path):
    repo = two_files(tmp_path)
    calls = git_calls('git commit -m "$(date)" sub/app.py $(echo)', str(repo))
    _, args, folder, _ = calls[-1]
    assert "sub/app.py" in commit_files(str(repo), [], args, folder)


@pytest.mark.parametrize(
    "command",
    [
        "pytest -q # run\ntrue",
        "pytest &",
        "cd api && pytest && echo ok &",
        "echo $(pytest)",
        'echo "$(pytest)"',
        "echo `pytest`",
    ],
)
def test_a_commented_backgrounded_or_substituted_run_is_no_pass(command):
    assert not passes_only_if_tests_pass(command)


@pytest.mark.parametrize(
    "command", ["pytest -q # run", "pytest -q 2>&1", 'pytest && echo "$(date)"', "pytest $(cat files)"]
)
def test_comments_and_substitutions_beside_a_run_keep_the_pass(command):
    assert passes_only_if_tests_pass(command)


def test_a_non_ascii_file_name_is_listed_as_it_is(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "café.py").write_text("a = 1\n")
    git(tmp_path, "add", ".")
    assert commit_files(str(tmp_path), [], []) == ["café.py"]
