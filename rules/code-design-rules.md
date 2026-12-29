# Code Design Rules: simple modules

> Claude Code loads this file by itself; other agents read it when `AGENTS.md` says. Applies while writing code in every repo.

The mantra: make a module simple, and keep it simple. A module is simple when a reader can say what it does in one sentence, use it without opening it, and change one behaviour by editing one place. Every rule below serves that test. Stack-specific rules (layers, status codes, SQL, Enums, exceptions) live in `review-rules.md`.

## Before the first line

1. Write the module's job as one sentence with no "and". A second sentence is a second module (single responsibility).
2. Write the call site first: the signature the caller wants, with only the parameters some caller passes. A small interface over a body that does the work is a deep module.
3. Find the existing home for this job (helper, repository, component, hook) and extend it. One concept, one home. Search by the data: rg the column, constant or status the rule reads, and call the code that already applies it.
4. Copy the shape of a module that follows these rules, even when the nearest file does not.
5. Restructuring code that has no tests: pin its current behaviour with a test first; `tdd-rules.md` says when that test stays.

## Changing shared code

Shared code is anything with a dependent outside the feature being changed: a helper, service function, query, route or response field with another caller, or a table column with another reader or writer.

Before the first edit:

1. List every dependent. Callers: LSP `findReferences`. Other repos: text search in every other repo that calls this one. Stored data: `git grep` the table and column in this repo as well, for writers and readers.
2. Mark each dependent: same result, different result, or needs its own change. When a fact is stored in two places and the change switches which copy is read, every writer of either copy must update both; a writer that does not is fixed in the same PR.
3. Show the user the marked list. Go on when every dependent keeps its result; a dependent whose result changes waits for the user's yes.

Before the review, each dependent has proof that it still works: its test, or a replay of old against new on real rows. The list with its proof goes in the review brief and the PR description.

## While writing

- Default to a plain function. Add a class only when several functions share state that must stay together; a subclass keeps its parent's signature and promises. Compose small pieces rather than inherit.
- A function orchestrates named steps or performs one. Extract a helper when its name saves the reader from decoding the lines it replaces.
- Keep I/O at the edges: a service function takes the values it needs (ids, rows, a timestamp) and calls its module's repository. Tests use fakes at the repository or HTTP boundary. Pass a repository or client as an argument only where a test needs to swap it.
- Move data between steps as a typed record (Python frozen dataclass, TypeScript interface or readonly type), never a dict or loose object that each step reshapes. Dates, ids and numbers keep their own types until the response or SQL edge.
- A function either answers a question or changes state. A reader (`get_*`, `fetch*`, `use*Query`) returns data and writes nothing.
- Three or more cases on one value, or the same branch in a second file, belong in a table or registry. Two branches stay an `if`. A special case for one client, tenant or id is an entry in the table the shared code reads.
- Match two lists by an explicit key (id, code, type), never by position or order.
- A function takes the fields it uses, not the whole row, request or props bag.
- A boolean parameter that switches behaviour becomes two functions whose names say which.
- Missing or unexpected input raises a named exception where the failure happens, naming the record it concerns; handling follows `review-rules.md`. A fallback value that changes output is a business rule and needs the user's words.
- Names use the domain's words (the module's `CONTEXT.md` when it has one, else the table and column names), one word per concept across the module. When a change gives a function a second job, split it or rename it so the name still says all it does.
- Remove what the change leaves dead: unused functions, imports, branches, commented-out code.

## Keeping it simple

- Watch for the three signs of complexity: one change edits many files, a caller must read the callee to use it, a reader cannot tell what else a change affects. When one shows in the lines the task changes, restructure first as its own commit, then add the feature; outside those lines, tell the user.
- A function or wrapper that only passes its arguments on adds a layer and no behaviour: call the target directly.
- Extract a shared helper when two places encode the same rule and change together; code that only looks alike and changes for different reasons stays separate.
- Restructure in named, behaviour-preserving steps (extract function, move function, replace conditional with a table), tests green after each.
- Limits the hooks check on added Python and TypeScript lines: a function up to 40 lines, a file up to 400, at most 5 parameters, branch complexity up to 10.