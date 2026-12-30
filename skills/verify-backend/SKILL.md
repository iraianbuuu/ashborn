---
name: verify-backend
license: MIT
description: "Prove a backend change by running the tests that cover the changed files, the app's replay or smoke check, and reporting pass/fail counts. Use before commit or push on any backend change, and after a deploy for the GET-only smoke call."
---

# verify-backend

Per-app commands, traps and status live in `apps/<app>/README.md`; read it before running anything. Profiles marked "draft: not yet proven" have never been run: run them once, fix the profile as you go. An app with no profile gets one from the template in `apps/README.md`.

Evidence root: `~/.ashborn/state/verify/<app>/runs/<YYYY-MM-DD>/`. Nothing is written inside any repo. Never edit tracked files or add dependencies.

## Steps

1. **Changed files.** `git -C <repo> diff --name-only <base>` plus untracked files.
2. **Covering tests.** Map each changed source file to tests: `rg -l <module name> tests/*` (Python) or the app's related-test command (vitest related). A changed file with no covering test is reported as uncovered, not passed.
3. **Run covering tests** with the app's command, output tee'd to `runs/<date>/covering.log`. Record the pass, fail, skip counts and the duration.
4. **Full suite once** before a push or when a shared helper changed: `runs/<date>/full.log`.
5. **Real-data check**, required when the change writes to a database: read [real-data.md](real-data.md) and do every step. If it cannot run, report "not run: <reason>"; the change is then not proven.
6. **Replay / golden / smoke** where the profile has one. If its prerequisites (base URL, read-only DB login) are missing, say "not run: <reason>"; never substitute a weaker check silently.
7. **Read the output**, not the exit code: look for collection errors, skips that hide a module, and warnings that name your files.
8. **Report**: per app, covering counts, full-suite counts, real-data verdict, replay verdict, duration, evidence path, and what was not covered.

## Proof standards

- Run the real tests; mocks only where the suite already mocks. Never claim pass without the counts from this run.
- Database writes go to dev only: the suite and the real-data check. Never staging or production for tests.
- Post-deploy smoke is GET only, against the named endpoint, with the status code and body recorded.

## Cleanup

Stop only processes you started (by PID). Delete scratch files, except a snapshot or key list whose restore is not confirmed; keep `runs/`.

## Apps

See `apps/README.md`. Add one folder per app you work on.
