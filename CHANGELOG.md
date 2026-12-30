# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/).

- Major: an update needs a change on your side, such as a renamed file, hook or setting.
- Minor: a new skill, hook, agent or option.
- Patch: a fix that changes no name or setting.

Before 1.0.0, a minor version can also need a change on your side.

## [Unreleased]

## [0.1.1]

### Added

- Example rules that stop Claude's file tools from opening or changing `.env` files, except `.env.example`. A script the agent runs can still read them.

### Changed

- The README says up front that you sign off the rules first, that a separate agent reviews the work, and that you can start with one part.

## [0.1.0]

First version.

### Added

- Shared instructions in `AGENTS.md`, with rules for design, comments, commits, review, safety and tests.
- Seven agents, six skills and three Claude Code mods.
- Hooks for quality checks, commits, handoffs and session size, with four wired for Codex.
- Quality checks for Python (any layout), TypeScript and JavaScript, and mutation checks for Python and for Vitest projects.
- A linter for skill and agent files, and example blocked commands for Claude Code.
- An installer for Claude Code, Codex and other tools that read `AGENTS.md`.
- Tests, secret scanning, workflow and Python security checks, and a skill security scan in CI.

### Known limits

- The Codex hooks were tested with Codex-shaped input, not inside Codex.
- Cursor and Gemini CLI were not tested.
- Function-level JavaScript checks need `typescript` in the repo, and the JavaScript mutation check does not run Jest or `node --test`. See [languages](docs/agents.md#languages).
