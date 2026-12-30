# port-parity recipes

## Readers (step 1)

- Old path: for each write, record file:line.
- Readers: search every repo for the table and column names; use LSP `findReferences` for shared functions.

## Recording (step 3)

- Copy real records to dev with made-up personal data, keep a list of the keys you created, and delete them by that list afterwards.
- Snapshot the rows before, run the old path, snapshot after, and save both with the response. Restore and verify the rows equal the first snapshot.
- A page: save the old API responses as fixtures.
- A path with no way to record it: capture its API responses and table rows by hand, and say so in the plan.

## Routes, concurrency, load (step 9)

- Each route (`api-tester`): wrong role, another user's id, bad input.
- Both systems on one record: old then new, new then old, both at once. Each table ends in an agreed state. List the lock or re-check for each write.
- Largest real input: time new against old, under the request time limit. `EXPLAIN` each new query.

## Release checklist (step 9)

- Flag and pilot users named. Which service deploys first; old callers still work.
- Writes run through one path only.
- Read paths: old and new compared on real production requests before switching.
- Rollback: flag off, with the new-path rows the old path cannot read listed. Run once on dev.
- Alert for failures, and a daily reconciliation query with its owner.
