---
name: backend-quality
license: MIT
description: "Use when building, fixing or reviewing Python backend code: sketch the structure before coding, hold the 9/10 quality bar, run the py_quality gate, and score a diff on eleven dimensions before commit."
---

# Backend quality: the 9/10 bar

The user's bar: code, comments, layout and naming all at production grade, lightweight enough to hold for the long run. The user is asked only about business rules, data writes and contracts; every other issue is found and fixed before they see the change.

Test count is not quality. A diff ships when each dimension below scores 9 or more, or the gap is named in the PR. Most work is API routes and the functions behind them: do not add microservices, queues or event buses unless the problem needs them. Production grade here means a correct, small, typed change in the right layer, not new infrastructure. The contract and size lines weigh as much as the rest.

## Before code: structure sketch (in the plan, beside the Definition of Done)

1. Package: the one folder the feature owns, and its files (routes, service, repository, queries, types, errors).
2. Types: the dataclasses or enums passed between layers. No dict that several steps mutate.
3. Extension point: where the next case plugs in (a registry entry, a config row). Name the next case and show it is one entry.
4. Errors: the exceptions the service raises and the one table that maps them to status and message.
5. Data: every query, its row ceiling, the index it uses, and every other writer of the same table.

## While building

- Follow "Backend checks" in `~/.ashborn/rules/review-rules.md`.
- Run `python3 ~/.ashborn/scripts/py_quality.py --repo <checkout> --base origin/main` after each slice. With the hook `~/.ashborn/hooks/quality-check.py`, a commit is refused while it fails, and in Claude Code the implementer agent also gets its findings after every edit. The repo's mypy config and venv are used only in repos listed in `~/.ashborn/state/trusted-repos`.
- Every new function has parameter and return type hints, and each import lands in the same edit as its first use; missing hints (`type`), unused imports (F401) and undefined names (F821) are the most frequent edit-hook findings.
- New SQL runs once against the dev database. A test that monkeypatches a private method proves nothing about the code it replaces.

## No regression

- The full suite passes before every commit.
- An existing test changes only when the user changed the behaviour it guards; never edit an assertion to make it pass.
- A change in shared code (the token gate, a shared service, a query used by several routes) names every caller in the review brief, and the reviewer confirms each caller's response is byte-identical unless the change is meant to alter it.
- A consumer-facing change (route, field, status, table write) lists its consumers (LSP `findReferences`, text search across repos that call it), and each is checked.

## Scorecard (the reviewer fills it; each 1-10 with file:line evidence)

| Dimension | 9-10 means |
|---|---|
| Correctness | Every input shape in the brief handled: empty, one, many, NULL, special values, concurrent repeat. No rule without a source. |
| Modularity | Routes parse and shape; services decide; repositories query. Each function one job, under 40 lines. |
| Extendability | The next case is one entry in a table or registry; no copied branches, no subclass that changes a signature. |
| Scalability | Bounded reads, filters in SQL, no N+1, no lock held across a loop, no module cache, inside the request time limit. |
| File structure | One package per feature, files under 400 lines, names of folders match what they hold. |
| Naming | A name says what the value is; a function named get_* never raises or writes; no single-letter names outside comprehensions. |
| Errors and contracts | Named exceptions, one response shape, no `except Exception` beyond one last-resort handler, no raw exception text to callers. |
| Duplication | Each rule and each domain value has one definition; a second parser of the same column is a finding. |
| API contract | Right method and status (400 input, 401, 403, 404, 409 state, 201 created); one error shape; inputs validated at the route; additive changes only for existing consumers; a retried request writes once. |
| Size | The diff is as small as the problem: a two-line fix in the shared place beats a hundred new lines. No new file, class or option the change does not need. |
| Simplicity | Each module passes the one-sentence test in `~/.ashborn/rules/code-design-rules.md`: small interface, I/O at the edges, testable with fakes at the database or HTTP boundary, no pass-through layers. |

Under 9 on any line: fix it in this change, or write the gap and its follow-up in the PR description.
