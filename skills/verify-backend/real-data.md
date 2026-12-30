# Real-data check

A feature that saves data is proven by the rows it leaves in a real database. A run against a fake database does not replace this.

Before its first write, the step 5 script checks that the configured environment is `dev` and that the host it connected to is the dev database host, printing no credentials, and stops otherwise. `block-http-writes.py` does not see writes made by a script.

| Step | Do | Done when |
|---|---|---|
| 1. Pick cases | From production, read only: normal, largest, empty and zero, non-Latin text. `EXPLAIN` each query first and keep reads short | Each case has an id, or "no such row" |
| 2. Copy to dev | Insert the records with the step 5 script and list their keys. Never copy names, emails, phones or password hashes from production; use made-up values of the same shape | The copies are on dev |
| 3. Write expected | A file listing every table, column and expected value, worked out from the requirement, never from the new code's output | Saved before the first run |
| 4. Snapshot | List the tables from the code, triggers and logs included. Save only the rows keyed to the copies or to ids this run can create, never a whole table, to a JSON file in the scratchpad, mode 600, never printed. Also note the next id (auto-increment or sequence) for the feature's other tables | The file is on disk |
| 5. Run | The real route through the framework's test client, with the dev environment loaded, from a script in the scratchpad (never under `tests/`). Before importing the app, set a random token signing key in that process, and sign the token with it. Stub mail, S3, queue and outbound HTTP calls and record what they were sent; if one cannot be stubbed, report not run | Response recorded |
| 6. Compare | Read the rows back. Every expected value is right, and nothing else changed in the listed tables. A moved id counter on another table hints at a missed insert; on a shared database it is only a hint | Each listed column is matched or wrong |
| 7. Refusal and repeat | Send a refused request, then repeat the good one | Neither writes anything extra |
| 8. Restore | Always, also after a failed or crashed run. On a new connection, delete only rows this run added under those keys, put changed and removed rows back, read back, then delete the copies by the listed keys and the file. If the rows differ, keep the file and key list, stop, and report the path | Rows equal the snapshot |

Values that a fake database hides, so include each one the columns allow: truncated text, non-Latin text and emoji, NULL against 0 and empty, decimals, dates, column defaults, triggers.

Non-transactional tables do not roll back: a failed run still leaves their rows, so snapshot and restore them too.

Write the snapshot and restore script for your table list. A restore deletes only rows this run added.

For a port, old against new on the same input is the `port-parity` skill; run it as well.

Report: tables and columns checked, matched, wrong, not run.
