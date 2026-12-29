@AGENTS.md

# Claude Code only

When this file's content goes into `~/.claude/CLAUDE.md`, write the first line as `@~/.ashborn/AGENTS.md`.

- Models: small is Haiku, mid is Sonnet, large is Opus. Pass `model` on every Agent call.
- Subagents: the Agent tool with the agents in `~/.claude/agents/`.
- Rules: `~/.claude/rules/` loads by itself, so the rule files table needs no action here.
- Hooks: `~/.ashborn/settings.example.json` shows the wiring for `~/.claude/settings.json`.
- Compaction: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` sets the auto-compact size. Resume with `/ce-handoff resume` when the compound-engineering plugin is installed.
- Plugins: `~/.ashborn/docs/plugins.md` lists them, and `~/.ashborn/mods/` holds the local ones.
