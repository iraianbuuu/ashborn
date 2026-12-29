# verify-backend app profiles

Copy the template below to `apps/<app>/README.md` and add a row here.

| App | Stack | Test command | Status |
|---|---|---|---|

## Template

```
# <app> (status: draft: not yet proven)

Repo: <path>. <language, framework, database>.

## Covering tests for changed files
<command, and how to find the test files for a source file>

## Full suite
<command, expected counts and duration>

## Replay / golden
<command and prerequisites, or "none">

## Post-deploy smoke (GET only)
<endpoint and expected response>

## Traps
<anything that makes a run lie or write to the wrong database>
```
