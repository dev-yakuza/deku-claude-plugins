**Goal.** Diagnose the bug and write `docs/specs/<issue>/diagnosis.md`, before anyone writes a test or a fix. The fix is made against this document, and the review later checks the fix against it (`root-cause-addressed`): a fix that only hides the symptom is sent back.

**Done when** the document holds four sections, with these headings as written (the text under them in the Issue's language), each as checkable items, the reproduction first:
- `## Reproduction` — the smallest automated way to make the bug visible with the repository's own test runner: which test file (an existing one to extend, or a new one), which setup, which input, which assertion fails today and what it reports. The developer writes that test next and the engine checks that it fails on the unchanged code — twice — and that the base is otherwise green, so name a reproduction a unit or widget test can reach. If only a real device, a manual check or an image comparison can show the bug, say so plainly: the next step will then stop for a decision instead of pretending. A bug that is only slowness or resource use (its output right) is shown by a count the code makes deterministic — calls, queries, requests, renders, iterations — never by a measured time: name that count, or say plainly that only a measured time shows it (1.5.6 A2). When the failing test's own expected value, golden or snapshot is out of date and production is right, say so plainly too: that is a defect in the test code, not a bug a reproduction test can show (1.5.6 A1).
- `## Root cause` — the hypothesis: which code does what wrong, and why that produces the symptom — the reproduction above included. Separate the cause from the symptom; when there are several candidates, rank them and say what would tell them apart.
- `## Blast radius` — what else calls or depends on that code, which other behaviour a fix there could change, and which existing tests guard it.
- `## Structure fit` — whether the cause is the structure of that code. When the cause is the structure of that code — its design, nesting or duplication, so that a guard in one place leaves the next caller with the same bug — say so: the fix rewrites that part instead of patching over it. End the section with one decision on a line of its own, `Decision: <value>`: `as-is` (the cause is not the structure, or the fix fits it), `tidy-first` (rewrite that part first, as its own commit that changes no behaviour, then fix), `separate-issue` (the rewrite is too large for this fix: a separate Issue, and say what the fix does meanwhile) or `debt` with the reason after it on the same line.

**Context**
- Read `analysis.md`, `test-cases.md` (the regression cases are tagged `(regression)`) and the code the Issue touches. Follow the failing path through the code; do not guess from names.
- On a later attempt, check the earlier diagnosis against the code again — it was a hypothesis, not a fact.
- Write prose in the language of the Issue and follow the repository's document rules (its markdown lint).

**Never**
- You diagnose; never change code or tests. Write only that one file.
- Never use square brackets for a tag or a reference.
