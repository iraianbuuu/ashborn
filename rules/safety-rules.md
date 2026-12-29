# AI Safety Rules

> Claude Code loads this file by itself; other agents read it when `AGENTS.md` says. An invented business rule is a production bug.

## Rule 1: NEVER Invent Business Rules

If a business rule is not explicitly documented in the project's `business-decisions.md` (if it has one) or explicitly stated by the user in the current conversation, do NOT code it.

- Do NOT add conditional logic based on inferred/assumed business behavior
- Do NOT conditionally transform shared parameters (date range, tenant id, user id) based on unrelated context (order type, user role)
- If you think a business rule *should* exist, ASK the user; do not implement it
- "Simplifying" code means removing logic, not adding new `if/else` branches

**Self-test:** For every new conditional branch, can you point to the exact user instruction or `business-decisions.md` line that required it? If not, remove it.

## Rule 2: Single-Purpose Commits

Every commit MUST do ONE thing. Never combine unrelated changes.

- A UI refactor and a data transformation change = TWO commits
- A feature addition and a "cleanup" = TWO commits
- If the commit message needs "and" to describe it, split it
- Maximum ~5 files per commit unless they are all tightly coupled

## Rule 3: No "Bonus" Changes

When asked to do X, do ONLY X.

- Do NOT "while I'm here, also fix Y"
- Do NOT add extra validation "just in case"
- Do NOT refactor surrounding code that wasn't asked about
- If you notice something that should be fixed separately, TELL the user

## Rule 4: Self-Review Before Commit

Before every commit, verify:
1. No new conditional branches were added that weren't explicitly requested
2. No data transformations were added to parameters flowing through the code
3. The commit is single-purpose
4. API parameters match UI values: no silent modifications

## Rule 5: Loop Detection

Maximum 3 retries per operation. After 3 identical failures: STOP, diagnose root cause, try a different approach, or escalate to user.
