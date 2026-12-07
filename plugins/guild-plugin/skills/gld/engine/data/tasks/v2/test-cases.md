**Goal.** Write the test cases for this Issue to `docs/specs/<issue>/test-cases.md`, from the acceptance criteria of `analysis.md` ONLY. The developer turns each case into a failing test, so describe **observable behaviour**, never internal structure — no more cases than the criteria need, and none that would make a useless test.

**Done when**
- Every AC of `analysis.md` is referenced by at least one case, and no case references an id it does not define.
- Normal, edge and failure paths are covered, each case one behaviour with its result stated precisely enough that a test written from it fails when that behaviour breaks.
- An AC tagged `(safety net)` pins behaviour the code already has: its case passes on today's code, keeps the tag, and states the observable result that precisely.
- If an AC changes how a screen looks and the repository has golden/screenshot tests (look at the existing test layout), a `## Visual cases` section has one row per image the change should produce — screen or component, state, theme, size — each tied to its AC. A visual case never replaces a behaviour case.
- Every case is in the reference form below.

**Context**
- **Too many is a defect too.** A case for something that cannot happen (a state no caller reaches, a value the type already rules out), a case per line or field of an output when the AC names one behaviour, or the same case again with a value that takes no other path — each becomes a test that proves nothing and breaks on a harmless change. One case per behaviour; values that take the same path belong in one case.
- **A property, when the AC is one.** When an AC holds for a whole range of inputs or for any sequence of actions (a round trip, an order that must not matter, a limit that holds at any length, a screen that stays valid after any series of taps), write the case as that property — "for any …, …" — and name the two or three concrete values the test must include (the boundaries first). The developer decides whether the repository's framework writes it as a property test or as those examples.

**The AC reference form is fixed** (a check script reads it; it fails closed):
- Every case is one list item or one table row, and ends with its AC tag in parentheses: `- C3: tapping the row opens the sheet. (AC #2)`, or `(AC #2, #5)` for several — each further id has its own `#`. In a table, give the tag its own last cell: `| C5 | one selection shows its name | (AC #3) |`.
- The tag holds nothing but the AC list and counts only at the end of the case's line (or of its table cell). Never put a tag in square brackets: the repository's markdown lint reads them as undefined link references and fails.
- Use the ids exactly as `analysis.md` defines them (`AC #n`, a plain integer). No ranges (`AC #1-3`), no other spellings (`AC1`, `AC-1`), no placeholder like `AC #n` outside backticks.
- A heading may carry the tag for its group: `### Persistence (AC #3, #4)`. Anywhere else an AC named inside a sentence is a prose mention and does not count as coverage — write such a mention without parentheses (`same limit as AC #4`) so it cannot be mistaken for a tag.

**Never**
- Never read any implementation, and never look for a design or skeleton document: the cases must not be shaped by how it will be built (bias-free test design).
- Write only that one file.
