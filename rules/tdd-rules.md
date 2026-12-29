# TDD Rules

> Claude Code loads this file by itself; other agents read it when `AGENTS.md` says. TDD is the DEFAULT for feature and bugfix work.

## Default: test-first

For new features and bug fixes in service and UI code, write the test BEFORE the implementation:

1. **Red**: write a failing test that captures the required behavior. Run it, confirm it fails for the right reason.
2. **Green**: write the minimum code to make it pass. Run it, confirm green.
3. **Refactor**: clean up with the test as the safety net. Re-run.

Invoke `superpowers:test-driven-development` when starting such work. State "writing the failing test first" before touching implementation.

## For a bugfix

Reproduce the bug as a failing test FIRST; that test is the proof the fix works and guards against regression. No fix lands without it.

## Scope exceptions (test-first NOT required)

TDD-first does not apply to the following (the quality gate below still does):

- Prisma migrations, schema DDL, and data-migration scripts
- Config, env, Docker, CI, and `.claude/` harness changes
- Docs, comments, and pure formatting
- Refactors already covered by an existing conformance/regression suite (the suite IS the test: keep it green, don't invent new unit tests)
- Throwaway spikes (delete or convert to real tests before merge)

When skipping test-first under an exception, say which exception applies.

## Quality gate (always, even under exceptions)

- **Before changing code:** find and run the existing tests for the files you will change, not the whole suite.
- **After changing code:** run only the tests that cover the changed files (`pytest <test files>`, `npx jest --findRelatedTests <files>`, `npx vitest related <files>`). Run the full suite once before a push or PR, or when the change touches a shared helper with many callers. Never claim "done"/"passing" without showing the run output (per `superpowers:verification-before-completion`).
- Never commit failing tests.

## Precedence

If the user explicitly says "skip tests" or "no TDD for this," follow that; this rule sets the default, it does not override a direct instruction.
