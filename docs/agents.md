# What works where

"Tested" means it was run on this repo. "Documented" means the tool's docs say so and it was not run.

| Part | Claude Code | Codex | Cursor | Gemini CLI | Other AGENTS.md tools |
|---|---|---|---|---|---|
| Instructions (`AGENTS.md`) | Through `@~/.ashborn/AGENTS.md` in `CLAUDE.md`. Documented | Tested: in the prompt Codex 0.180.0 builds | Documented, not tested | Documented (needs `context.fileName`), not tested | Documented, not tested |
| Rules (`rules/`) | Loaded from `~/.claude/rules/` | Read when `AGENTS.md` says | Same, not tested | Same, not tested | Same, not tested |
| Skills (`skills/`) | `~/.claude/skills/`. Documented | Tested: listed in the Codex prompt from `~/.agents/skills/` | `~/.agents/skills/`. Not tested | `~/.agents/skills/`. Not tested | Only if the tool loads SKILL.md. Not tested |
| Subagents (`agents/`) | Markdown in `~/.claude/agents/` | TOML in `~/.codex/agents/`: the files parse, loading in Codex not tested | Not installed | Not installed | Not installed |
| Hooks (`hooks/`) | All, see `settings.example.json` | Four, see below. Not run inside Codex | Not built | Not built | Not built |
| Scripts (`scripts/`) | Yes | Yes, from the shell | Yes, from the shell | Yes, from the shell | Yes, from the shell |
| Mods (`mods/`) | Yes | No | No | No | No |

The install tests check where files land. They do not start any of these tools.

## Languages

The instructions, rules, agents and workflow work with any language. The automatic checks do not:

| Language | Checked after an edit and at commit | Mutation check |
|---|---|---|
| Python | Yes, in any layout: `app/`, `src/`, a flat package or single modules | Yes |
| TypeScript (`.ts`, `.tsx`, `.mts`, `.cts`), including Node.js and React | Yes | Vitest projects |
| JavaScript (`.js`, `.jsx`, `.mjs`, `.cjs`) | Yes, without the type rules | Vitest projects |
| Others | No | No |

The commit gate also recognises test runs for Go, Rust, Java, .NET, Ruby, PHP and Deno, so those projects can use it.

Limits of the Python checks:

- A source file is any `.py` file that is not a test, `conftest.py`, `setup.py`, a migration, generated protobuf code (`*_pb2.py`), or inside `tests/`, `test/`, `docs/`, `examples/`, `vendor/`, `third_party/`, a virtualenv, `node_modules` or a top-level `build/` or `dist/`. Scripts in the repo count, so an added line in one needs a test too.
- Layer rules go by folder name: `routes/`, `views/`, `controllers/` and `services/`. A single `views.py` file is not a layer. SQL outside a repository is reported only in a repo that has a `repositories/` folder or a `repository.py`.
- Tests are found by name (`test_*.py`, `*_test.py`, `tests.py`), and only those that import the changed module run. A `src/` layout is imported without the `src.` prefix.
- In a project below the top, such as `backend/app/` imported as `app`, the mutation check runs inside `backend/`, so its tests must be there too.
- When mypy cannot read the files (two `main.py` without `__init__.py`, a hyphenated package), the other findings are still reported and mypy is reported as not run.

Limits of the JavaScript and TypeScript checks:

- Function, parameter, complexity, file length and catch limits need `typescript` in the `node_modules` of the file's package (the nearest folder with `package.json`), also for a JavaScript repo. Without it the line rules still run and the rest is reported as not run. Nothing is downloaded.
- `tsc` reads JavaScript only when `tsconfig.json` or `jsconfig.json` sets `checkJs`.
- Minified, generated and bundled files, and `dist/`, `build/`, `vendor/` and `coverage/`, are skipped for JavaScript.
- `scripts/ui_lint.py` reads `.jsx`, `.tsx`, style files and files that import React. A `.js` file with JSX and no React import is not linted.
- The mutation check runs Vitest only. Jest and `node --test` projects are not supported, and CommonJS `require` calls may not link a source file to its tests, which then shows as "no test".

## Codex subagents

The TOML carries only the name, description and instructions. Model, tool limits, turn limits and per-agent hooks from the Markdown files do not carry over. A "read-only" agent is read-only by instruction alone: set Codex's sandbox and approval mode to match what you allow. The files are copies, so after an update delete them and run the installer again.

## Codex hooks

`codex/hooks.json` holds the hooks that act on Codex input. Each was fed Codex-shaped JSON (`tests/test_codex_hooks.py`). Codex asks you to trust new hooks through `/hooks`.

| Hook | In Codex |
|---|---|
| `search-tool-guard.py` | Refuses `grep`, `sed` and `awk` |
| `quality-check.py` | Checks at `git commit` only. It does not check after `apply_patch`, which sends a patch and no file path |
| `commit-gate.py` | Refuses a commit chained onto a test command. It does not require a test run or a review, because it reads those from Claude Code transcripts |
| `context-guard.py sessionstart` | After `/clear`, prints the latest handoff |

Left out:

| Hook | Why |
|---|---|
| `context-guard.py` precompact, postcompact, readguard | Depend on Claude Code's compaction events, `Read` tool and transcript |
| `stale-session-guard.py`, `needless-question-guard.py` | Read Claude Code transcripts, so they would never act |
| `review-cost-gate.py`, `agent-brief-limit.py` | Act on Claude Code's `Agent` tool |
| `score-capture.py`, `scripts/review_receipt.py` | Run when a Claude Code reviewer subagent stops; the receipt check only runs for commits made by Claude Code |
| `block-http-writes.py` | Meant for read-only agents. As a global hook it would refuse every HTTP write |

## Trusted repos

Some quality checks run a repo's own code: eslint, tsc, mypy with the repo's config, the repo's venv Python and pytest. They run only for repos listed in `~/.ashborn/state/trusted-repos`, one real path per line. Add a repo after you have read what it runs:

```
mkdir -p ~/.ashborn/state
(cd /path/to/repo && pwd -P) >> ~/.ashborn/state/trusted-repos
```

## HTTP write reminder

`block-http-writes.py` is a reminder for agents meant to be read-only. It is not a barrier: a script can send a request that it does not see. Use read-only logins where a write would matter.

## Optional: require a review receipt at commit

The `diff-reviewer` agent records what it reviewed. To refuse a Claude Code commit of code that no passing review has seen, create `.git/hooks/pre-commit` in that repo with these lines:

```
#!/bin/sh
python3 ~/.ashborn/scripts/review_receipt.py check || exit 1
```

Then run `chmod +x .git/hooks/pre-commit`. If the repo already has a pre-commit hook, add only the `python3` line, above any `exit`. The check skips `.md` files and `.claude/`, and passes every commit made outside Claude Code.
