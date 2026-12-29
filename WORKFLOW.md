# Workflow

How a change goes from request to merge. You own the rules and the merge; agents do the work between, and each step ends on a check.

![Workflow diagram. You make a request, sign off the rules and approve the merge. In between, agents trace what the change touches, write failing tests, build, prove it works and review it; findings go back to build. After the merge, a miss becomes a check.](docs/images/workflow.png)

You or your agent start each step. Hooks check commits and edits along the way, but nothing runs the whole flow by itself.

## Route by size first

![Three routes. A question is answered. A small fix gets a failing test, the fix and a review in a fresh context. A feature is traced, signed off, built and proven, then reviewed in a fresh context.](docs/images/route-by-size.png)

| Size | Route |
|---|---|
| A question or a small lookup | Skip the flow. Answer it, or send `Explore` or `quick-check`. |
| A single-purpose fix under about 50 lines | Failing test where required, fix, pre-commit review, verify. |
| A feature, or work across several files | All the steps below. |

## The flow

| Step | What happens | Who | Moves on when |
|---|---|---|---|
| 1. Trace | List every reader, writer and existing behaviour the change touches | `Explore` | The list is complete |
| 2. Sign-off | Write each business rule with the check that proves it | You | No rule lacks a check and no question is open |
| 3. Tickets | Split the work; each ticket has its files, rules, checks, risk and dependencies | Main session | Every rule is in a ticket |
| 4. Red tests | Turn each rule into a failing property or example | `test-writer` | The tests fail because the behaviour is missing |
| 5. Build | Make the tests pass; parallel tickets each get their own [worktree](docs/approach.md#worktrees-one-task-one-folder) | `implementer` | Tests, lint and types pass |
| 6. Prove | Send real requests or drive the screen | `api-tester`, `ui-tester`, `verify-backend` | Proof is saved; UI changes have screenshots |
| 7. Review | Review the diff in a fresh context | `diff-reviewer` | No must-fix finding |
| 8. PR | Open the PR and work the [PR loop](docs/approach.md#pr-loop-every-comment-gets-an-answer-and-a-lesson) | You and the main session | You approve the merge at the commit you saw |
| 9. Learn | Turn a repeated miss into a hook, rule or test | `daily-retro` | The miss has an automatic check |

A question found late goes on the sign-off list and pauses only the tickets it names. A ticket that fails two rounds comes back to you.

## Other kinds of change

| Kind | Differs by |
|---|---|
| Bug fix | No code change until the bug is reproduced. A regression test that passes before the fix stops the work. |
| Data or calculation change | Add a fresh reviewer who recalculates sample rows without the new code. |
| UI | Screenshots of every state at desktop and phone width. `ui-loop` repeats check and fix until clean. |
| Port from an old system | Use `port-parity`: record the old behaviour first, then compare. |

## Risk

Set the level from the files a ticket touches, before building. The level decides how much proof is needed.

| Level | Touches (examples) | Proof |
|---|---|---|
| Low | Label text, colour, spacing | Automatic checks, one screenshot review |
| Medium | A new form, a user list screen, a read-only route | One tester, error cases included |
| High | Invoice totals, payments, login, permissions, any data write | Property tests, API and UI testers where both apply, mutation run, replay on real-shaped rows |

## Model and effort

| Work | Agent | Model | Effort |
|---|---|---|---|
| Search | `Explore` | Haiku | low |
| Read a log, re-run a script | `quick-check` | Haiku | low |
| Red tests | `test-writer` | Sonnet | high |
| Build | `implementer` | Sonnet | medium |
| Test an API or a UI | `api-tester`, `ui-tester` | Sonnet | medium |
| Review, small and narrow | `diff-reviewer` | Sonnet | medium |
| Review, large or wide impact | `diff-reviewer` | Opus | medium |

Opus builds only after Sonnet has failed the ticket once.

## One job per store

| Store | Job | Written |
|---|---|---|
| `business-decisions.md` | The only source of business rules | After sign-off |
| Ticket files | Task status | By the main session |
| Memory files | Preferences and lasting lessons | In the learn step |
| Handoffs | Resuming one piece of work | At the end of a session |
| Retro notes | Evidence for improving the setup | After review and retro |
