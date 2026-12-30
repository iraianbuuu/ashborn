---
name: port-parity
license: MIT
description: "Prove a port matches the system it replaces: record the old path's real writes and responses as goldens, replay the same inputs through the new path, and diff. Use when moving a feature from an old system into a new one, when a requirement says 'match the old behaviour', and when planning the Definition of Done for such a port."
---

# port-parity

A port is proven when the new path writes the same rows as the old path on the same real inputs. Its own tests passing say little. Every step ends on a check a machine or the user can settle.

Work on dev only. Snapshot before every write and restore after. A production read is SELECT only, with `EXPLAIN` first.

The recording and release checklists are in [recipes.md](recipes.md). Read it at steps 1, 3 and 9.

## Steps

1. **Boundary.** First ask whether each feature is still used; an unused one is a `drop` row. Write `boundary.md` in the plan folder, reading the old system on the branch that is live: every table and column the old path writes (file:line, in order), every route or page it serves, every side effect (message word for word, S3 object, mail, cron trigger, activity row) and every reader of those tables across repos. A second agent that has not seen `boundary.md` reads the old path and lists writes and rules; reconcile the two lists. Count each branch's inputs in production. State whether data moves; if it does, plan a backfill proven by per-table counts and row hashes with zero mismatches before cutover. Done when each write has file:line, each table has its readers and every production-used branch has a count.

2. **Rules.** Write `rules.md` beside it: one row per business rule in the old path, with an id (R1, R2), the rule in plain words, file:line, a real example and a blank keep, change or drop column. Old behaviour that looks wrong (bad total, skipped row, global write) is a row marked `suspected bug`. The user fills the column; an unmarked rule blocks only the slices that need it. Done when every production-used branch maps to a rule id (unmatched = 0) and every rule is marked.

3. **Golden.** Record the old path on real inputs before writing new code: rows before and after, responses, and the side effects from step 1. Pick one input per edge shape (empty, all of one type, none of a type, NULL and 0 fields, the largest real record) and one per production-used branch. For every table with a trigger, cascade or shared helper on the old path, snapshot the record's and its owner's rows before and after; a changed row in a table `boundary.md` does not list fails the step. Done when every kept rule, edge shape and branch has a golden.

4. **Agreed rows.** For each rule marked change, show the user five to eight real rows where old and new part: today's result from the golden, and the new result worked out from the input and the new rule alone by an agent that did not write `rules.md`. Show any disagreement. Done when the user has approved the rows; they are the expected values.

5. **Masks.** Mask only what differs on every run, the same way on both sides. Replace ids by order of first appearance so links are still compared. Compare version counters as after minus before. Mask timestamps and tokens; compare the user column against the logged-in user. Done when two old-path runs on the same input diff empty.

6. **Mappings.** Write mechanical mappings (column maps, lookup ids, status enums, labels) as one table or script, apart from freehand code. Done when the user has read the table.

7. **Red tests, build, diff.** Port one module with its endpoints at a time. Business logic first: one red test per rule in the slice, named with the rule id, expecting the golden or the agreed row. Build, run the same inputs through the new path on a second clone, snapshot and diff against the golden per table. A difference is a bug to fix, or a deliberate change citing a `business-decisions.md` line or the user's words; with neither, ask. Done when the diff is empty or every line carries a citation.

8. **Test audit.** Read the ported tests as code: each assertion at least as strict as the old behaviour, fixtures from recorded responses, expected values never from the new code. Run the mutation check on the changed logic (command in `~/.ashborn/AGENTS.md`, `--lang ts` for the UI). Done when every survivor on a changed line has a test or a line in the PR description.

9. **End to end, safety, release.** Run the same browser journeys on both systems (`ui-tester` or Playwright) and compare the saved rows: main path, refusal, repeated submit, wrong role. Then run the route, concurrency and load checks and the release checklist in [recipes.md](recipes.md). Done when every journey gives the agreed result on both and every checklist line has proof. A check that could not run is reported as not run.

10. **Retirement.** Name the old path (file, page, route, flag) and a date to delete it in the plan's Definition of Done. Deleting it is an ask-gate.

## Definition of Done

Paste into the plan; add the proof to each line.

```
- [ ] step 1: boundary.md reconciled with a second reader; data-move statement
- [ ] step 2: every rule marked by the user; unmatched branches = 0
- [ ] step 3: golden per kept rule, edge shape and production-used branch
- [ ] step 4: agreed rows approved for each changed rule
- [ ] step 5: two old-path runs on the same input diff empty
- [ ] step 6: mapping tables read by the user
- [ ] step 7: rules with a passing test = kept and changed rules; diff empty or cited
- [ ] step 8: mutation survivors on changed lines handled
- [ ] step 9: journeys pass on both systems; release checklist done, rollback run once on dev
- [ ] step 10: old path and deletion date named
```

A flow the old system never had has no golden: its baseline is the closest old flow plus the user's decisions, written as expected rows before coding.
