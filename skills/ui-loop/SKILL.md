---
name: ui-loop
license: MIT
description: Check, fix and re-check a UI in a loop until it is clean, with separate tester and fixer agents, so the user reviews one final report. Use after building or changing a UI feature, or when the user asks to test a screen, find minor UI bugs, or run the UI loop.
---

# ui-loop

The main session orchestrates: it writes briefs, triages and decides when to stop. `ui-tester` finds, `implementer` fixes. Launch facts come from the project's README or the user. In a tool without subagents, do each role yourself, one fresh session per check round, following the files in `~/.ashborn/agents/`.

## Set up

1. Worktree on a feature branch, app running from it against a dev or staging API. A production API host ends the run.
2. Scope: the screens the diff touches, or the ones the user named, times the states each can reach.
3. Finish line: the Definition of Done items for those screens. When no plan has one, write the list and get the user's approval; it is the only approval inside the loop.
4. Ledger: `~/.ashborn/state/verify/<app>/runs/<date>/loop.md`, one row per bug: id, screen and state, steps, class, attempts, status, evidence path.

## One round

1. **Check.** A new `ui-tester` per screen group, in parallel, each with its own browser session. The brief holds the scope, the finish line and the environment: a scripted pass (light and dark OS scheme, desktop and phone), then exploratory mode. It leaves out the ledger and earlier fixes, so the tester reports what it sees.
2. **Triage** each finding into the ledger.
   - Fix: layout, contrast, labels, focus, wrapping, stuck or missing states, console errors.
   - Ask the user: a business rule, saved data, an API contract, a change to what a screen offers. Batch these; carry on with the rest.
   - Taste: listed in the report, left as is.
3. **Fix.** One `implementer` per set of files that do not overlap. The brief gives the steps and evidence, asks for the shared cause (a token or shared component before a single screen), and a check that is red before the fix: a component test, a lint rule or a browser check.
4. **Serve the fix.** Restart the dev server, then fetch each changed module from it and confirm the new code is in the response. Vite has kept serving old files from a worktree, and a round against old code counts for nothing.
5. **Re-check** with a new round over the whole scope, because a fix to a shared part can break another screen.

## Stop

- **Clean:** every finish-line item passes and the latest round found no new bug to fix.
- **Stuck:** one bug survives three fixes, or five rounds have run. Report what is left and the likely cause.

After a clean stop, one `diff-reviewer` run on the diff, then commit under the repo's own rules.

## Report to the user

One page: result and rounds, bugs fixed with before and after screenshots, questions, taste items, anything not reached and why. When the user then finds a bug the loop missed, add a check that catches it and note the miss in the ledger.
