# Code Comment Rules

> Claude Code loads this file by itself; other agents read it when `AGENTS.md` says. Applies to every repo.

## Comment only when required

The default is no comment. Write one only when a reader who understands the language
still cannot work out **why** the code is the way it is.

Required:

- A choice that looks wrong until you know the constraint (an exception to the rule the
  surrounding code follows, a filter that contradicts a nearby one, a deliberate slower path).
- A ceiling a caller would otherwise hit blind (a cap, a lock, a known O(n²) scan).
- A footgun in a dependency or in legacy behaviour that the code is working around.

Not required: delete these:

- Anything restating what the line does. `# increment i` on `i += 1`.
- Section headers, banner comments, and `# --- helpers ---` dividers.
- Docstrings on self-evident one-liners.
- Commentary on code you did not change.

## Keep it short

Say the non-obvious thing and stop. Two or three lines is usually the ceiling; if the
explanation is longer than the code it explains, the comment is wrong or the code is.

Cut, in this order: the restatement of what the code does, the history of how it got there,
the alternatives considered. Keep only the constraint that makes the current shape correct.

## Rationale belongs in the PR, not the source

Why a design was chosen, what was measured, what alternatives lost: that is review context.
Put it in the PR description or an ADR. A comment carries only the constraint a future editor
must not break. Design history in source has no reviewer and no expiry, so it rots in place.

A comment is a claim that has to stay true. A comment that justifies a filter with a wrong reason makes the bug harder to see, because readers trust it. Fewer claims, fewer things to go stale.

Treat a line-number reference into another repo as rot: it breaks silently on the next edit
there. Name the function or the behaviour instead.

## Never include

- Ticket IDs, PR numbers, author names, dates.
- Migration or refactor narration: "was X before", "mirrors the old Y", "temporary until Z".
  Comments describe current behaviour only.
- AI attribution of any kind.

## The test

Before leaving a comment, ask: *would a competent reader derive this from the code alone?*
If yes, delete it. If no, write the shortest sentence that closes the gap.

Editing an existing comment follows the same rule: correct it if it is now wrong, shorten it
if it is padded, and leave it alone otherwise.
