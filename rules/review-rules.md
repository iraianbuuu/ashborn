# Pre-Commit Review Rules

> Claude Code loads this file by itself; other agents read it when `AGENTS.md` says. Applies to every commit, and to every change handed to the user to commit.

## Review in a separate context

Before committing, review the diff in a fresh context, never in the session that wrote it.

Size the review by changed lines: added plus removed, from `git diff --numstat` on the diff being committed, leaving out lockfiles, generated files and test fixtures. A diff under 150 lines still gets the extensive review when it has wide regression impact: a shared helper with many callers, an API contract another service or UI consumes, a data write, or auth.

| Changed lines | Review |
|---|---|
| Under 150, narrow impact | Minimal: a fresh `diff-reviewer` subagent on `sonnet` runs the built-in `code-review` skill at `medium` on the diff, report only |
| 150 or more, or wide regression impact | Extensive: a fresh `diff-reviewer` subagent with `model: opus` runs `ce-code-review depth:full`, report only. It covers correctness, project standards, maintainability, testing and adversarial, plus security, API contract, data migration and reliability when the diff touches those areas. At most five of these run as helper agents; the reviewer covers the rest itself |

- An Opus review brief states `Changed lines: N` or `Wide impact: <reason>`; a hook refuses it otherwise.
- A behaviour-preserving clean-up built in slices gets a Sonnet review per slice and one Opus review of the merged branch; that brief says `behaviour-preserving` and carries `Merged result: <branch>`.
- Give the subagent the diff scope and what the user asked for. Never give it your conclusions or your reasons the code is right.
- The subagent reports; it does not edit. Fixes happen in this session after triage.
- No code goes to an external model unless the user asks for it in the conversation.

## What the review checks

- Correctness: logic, edge cases, null and empty inputs, error paths, state and ordering.
- Business logic and data: every new branch traces to the project's `business-decisions.md` or the user's words; parameters reach the API and DB unchanged.
- Contracts: response shapes, status codes and fields that another service or UI consumes.
- Structure: one job per function and module, logic in the layer the repo puts it, no new abstraction with a single use, existing helpers reused instead of copied.
- Extendability: adding the next case (a type, a provider) is one config or data change, not a new branch copied into several files; a rule such as "which statuses count as paid" lives in one place.
- Copied rules: when new code restates a rule another path already applies, the review names that path and checks both agree on every input. A test's expected result comes from the consumer path, never from the new code.
- Replay baseline: a replay or test for a rule change compares the new result with what the consumer path computes on the same rows, never with the code being replaced. A claim that a retry or resend is safe names every object the callee writes through, read on the deployed branch, and goes in the brief as a question to check, not a premise.
- Maintainability and readability: names say what a thing is, functions short enough to read at once, no dead code, no duplicated logic, comments only where `comment-rules.md` requires them.
- Tests: the change is covered where `tdd-rules.md` requires it, and the tests assert behaviour, not implementation details.
- Removed guards: when the diff removes a check, stop or validation, the brief names what it read and how it scoped it, and the review shows the new code covers every input the guard covered. An UNVERIFIED item about it is closed by tracing every reader of the same data in code, never by counting today's rows.
- New writes: when the diff writes to a table, the brief states the requirement as an outcome, not as the implementation, and names every reader of that table across repos. The review checks each reader against the rows the diff now writes, including special values (0, NULL, negative) against what readers take them to mean.
- Edge shapes: for code that places, orders or classifies rows, the brief lists the shapes to check: empty, all of one type, none of a type, NULL fields. The review runs each one.
- Shared code: the reviewer rebuilds the list of dependents from "Changing shared code" in `code-design-rules.md` and compares it with the brief. A dependent missing from the brief, or listed without proof, is a must-fix finding.
- Same SQL shape elsewhere: when a fix changes a SQL statement's shape (an index hint, a lock, a WHERE clause), search every writer of the same table with the same WHERE shape, and list each in the brief as fixed or left out and why.
- Formatting and lint-level style are the linter's job, not the review's.

## Backend checks

- Methods and status: GET changes nothing; status codes are named constants; 400 bad input, 401 no or bad token, 403 wrong role, 404 missing, 409 state conflict, 500 only for unexpected failures. Never a 200 with an error inside.
- Contract: no field renamed, removed or retyped that a consumer reads. New fields are additive and optional.
- Input validated for type, range and presence at the route. The acting user comes from the token, never the request body. A new route sits behind auth.
- Lists are bounded. Filters on large tables use indexed columns; `EXPLAIN` new queries on large tables.
- Layers: routes parse and shape, services decide, repositories query and return typed records.
- Errors: named exceptions, no bare `except`, no swallowed errors, no credentials or tokens in logs or responses.
- Transactions commit or roll back on every path; a retried request does not write twice; a schema change on a large table has a plan for its lock.
- Tests drive public entry points with fakes at the database or HTTP boundary and never write to a shared database.

## UI checks

- A component renders data and sends the user's intent. Rules that decide what is allowed, totals and state transitions live in the backend.
- Search for an existing component, hook or constant before adding one.
- No `any`, no cast that silences an error, optional chaining on API fields the backend may omit.
- No server-only env values or secrets in client code.
- Complete effect dependencies, no state derived from props, stable list keys, loading, error and empty states handled.
- Labelled controls, keyboard reachable, theme tokens instead of hard-coded colours, works at phone width.

## Triage every finding

| Finding | Action |
|---|---|
| Business logic added, changed or broken; a rule not in `business-decisions.md` or the user's words (safety Rule 1) | Stop and ask the user |
| Data written or transformed differently; a parameter changed on its way through | Stop and ask the user |
| API response or contract a consumer depends on | Stop and ask the user |
| Migration risk, data loss, security, anything that affects production now | Stop and ask the user, flagged urgent |
| A bug inside the task's scope with one clear fix; missing error handling; dead code; duplication; a comment that breaks `comment-rules.md` | Fix it, re-run the tests, then commit |
| Style preference, a speculative abstraction, a test for a case that cannot happen | Drop it |
| A real problem outside the task's scope | Tell the user; do not fix it (safety Rule 3) |

An escalation names the file and line, what breaks, who is affected, and a recommendation. Wait for the user's decision before committing.

- Dropping a finding the reviewer filed as a bug or data issue needs your own evidence: a command and its output, or a quoted line, that shows it is wrong. When more than half of a review's findings are dropped, reread the drops before committing.
- A review that failed to start, stopped early or returned no VERDICT line is no review. Run it again; never commit on it and never write the review yourself in its place.

## Limits

- Every UNVERIFIED item a review reports is closed before the push: by a code trace, by a test, or by telling the user. None is dropped as rare.
- Before the push, the message to the user lists each UNVERIFIED item with how it was closed: trace, test, or "told the user".
- A finding that a write leaves rows other code will read is answered by tracing every reader of that table, never by the one reader already known. A shape the code skips on purpose (an empty list, none of one type) gets a test or a line in the PR description.
- The PR description names the tests that ran locally and the shapes each covered.
- One review per commit. A re-review after fixes covers only the fix delta (`git diff` since the first review), on `sonnet`, whatever the first tier was.
- At most two review rounds. If the second round still finds a must-fix problem, escalate instead of looping.
- Review fixes stay in the same single-purpose commit only when they belong to the change. Otherwise they are a separate commit.
- After committing, report in one line what the review found and fixed. Escalations get their own message.
