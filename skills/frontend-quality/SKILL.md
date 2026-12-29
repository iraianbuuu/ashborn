---
name: frontend-quality
license: MIT
description: "Use when building, fixing or reviewing React UI code in TypeScript or JavaScript: hold the 9/10 bar, run the UI gates, prove happy and sad flows in a browser, and score a diff on eleven dimensions before commit."
---

# Frontend quality: the 9/10 bar

Same bar as `backend-quality`: code, comments, layout and naming at production grade, lightweight enough to last. The user is asked only about business rules and contracts; everything else is found and fixed first. The UI shows what the backend returns and never restates a business rule.

## Gates (automatic)

- In Claude Code, after each TypeScript or JavaScript edit the hook `~/.ashborn/hooks/quality-check.py` runs `ui_lint.py` on the added lines and, in repos listed in `~/.ashborn/state/trusted-repos`, the repo's eslint with --fix on the file, and sends findings back.
- Before a commit it runs `ui_lint.py` and `ts_quality.py` and refuses the commit on a failure. Run the repo's `npm run check` and `npm run build` yourself, with the env vars the repo's env.example lists.
- Without the hook, run `python3 ~/.ashborn/scripts/ui_lint.py --repo <checkout> --base <ref>` and `python3 ~/.ashborn/scripts/ts_quality.py --repo <checkout> --base <ref>` yourself.
- Repo rules first: the repo's `AGENTS.md`, when it has one.

## Proof before a PR

A browser run with the `ui-tester` agent, desktop and 390 px wide, screenshots looked at: the happy path and every sad path the change creates (wrong input, refusal, expired session, server down, empty list, slow response). Each state named in the Definition of Done has a screenshot.

## Scorecard (each 1-10 with file:line evidence; under 9 is a finding)

| Dimension | 9-10 means |
|---|---|
| Correctness and states | Loading, empty, error, stuck and success all handled; no crash on a missing optional field. |
| Component design | A component renders; calculations sit in plain functions beside it; server calls and multi-step state in a hook. |
| Data | Server state through TanStack Query with stable keys; a mutation invalidates what it changes; no fetch inside useEffect. |
| Types | No any, no cast that silences an error, API fields the backend may omit are optional. |
| Accessibility | Labelled controls, visible focus, keyboard reachable, alerts announced with role=alert. |
| Styling | Design tokens only, no hard-coded colours, works at 390 px, one icon library. |
| Naming | Names say what a value is; handlers named for the event; no single-letter names outside short lambdas. |
| Error UX | Messages say what went wrong and what to do; no raw server text. |
| Duplication | One helper per job (one fetch wrapper, one envelope parser); constants defined once. |
| Size | The diff is as small as the problem; no new file, prop or option the change does not need. |
| Simplicity | Each component and hook passes the one-sentence test in `~/.ashborn/rules/code-design-rules.md`: takes only the props it uses, no wrapper that only forwards props. |
