# Ashborn

[![CI](https://github.com/iraianbuuu/ashborn/actions/workflows/ci.yml/badge.svg)](https://github.com/iraianbuuu/ashborn/actions/workflows/ci.yml)

A reusable workflow for AI coding agents: shared instructions, skills, review gates and hooks.

Built for Claude Code. The rules, skills and scripts also work with other agents; hook support there is limited. See [what works where](docs/agents.md).

You agree the rules and approve the merge. Agents build, test and review in between, and each miss becomes a check. See [the workflow](WORKFLOW.md).

- **No feature code until you sign off.** The agent writes down each rule and how it will be checked, asks about anything unclear, then waits for you. This is an instruction to the agent; no hook enforces it.
- **A separate agent reviews the work.** It starts with a fresh context, so the agent that wrote the code does not approve it.
- **Start small.** Try only the skills, or turn on one hook. You do not need the whole setup.

![Workflow diagram. You make a request, sign off the rules and approve the merge. In between, agents trace what the change touches, write failing tests, build, prove it works and review it; findings go back to build. After the merge, a miss becomes a check.](docs/images/workflow.png)

## Quick start

Paste this into your coding agent:

```
Install Ashborn on this machine by following https://github.com/iraianbuuu/ashborn/blob/main/docs/install.md. Ask me before you turn on any hook.
```

Your existing files are never replaced. To install by hand, or to add only the skills, see [the install guide](docs/install.md).

The workflow fits any language. The automatic checks cover Python, TypeScript and JavaScript; see [languages](docs/agents.md#languages).

Some hooks refuse actions, such as an untested commit. Read [what they do](docs/install.md#before-you-turn-on-hooks) before you turn them on.

## What is here

| Path | What it holds |
|---|---|
| `AGENTS.md`, `rules/` | How agents should work, when to ask and what "done" means |
| `agents/` | Builder, testers, reviewer and searchers |
| `skills/` | Quality checks, UI loop, port parity, backend proof and daily retro |
| `hooks/`, `scripts/` | Checks that run while the agent works |
| `mods/` | Claude Code plugins |

## Read more

- [Workflow](WORKFLOW.md): from request to merge
- [Approach](docs/approach.md): memory, handoffs, worktrees, the PR loop, retros and MCP servers
- [What works where](docs/agents.md): Claude Code, Codex, Cursor and Gemini CLI
- [Plugins and tools by other people](docs/plugins.md)

## Project

- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)

## Licence

MIT. Linked projects keep their own licences.
