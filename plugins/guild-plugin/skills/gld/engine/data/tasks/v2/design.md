**Goal.** Design how the change fits the code that is there, and write it as the **skeleton** to `docs/specs/<issue>/skeleton.md`: module boundaries, data flow, extension seams, file structure, and the technical direction. Read `analysis.md`, `test-cases.md` and the repository (`docs/standards/architecture.md` when present) first.

**Done when** the skeleton holds these sections, with these headings as written (the text under them in the Issue's language):
- `## Specification` — what the change does, acceptance criterion by acceptance criterion.
- `## Technical direction` — the approach, and the patterns of the code it follows.
- `## Decisions` — each design decision with its reason and the alternative you dropped.
- `## Files and boundaries` — the boundaries and seams as **checkable items** (which module may import which, which layer owns what, which file holds what), not as prose. It is read twice: by the developer, who implements from it, and by you later (a different session of the same role), who checks the finished diff against it — write it so that check is decidable.
- `## Structure fit` — where the change goes in today's structure, whether that place fits it, what does not fit, and one decision on a line of its own, `Decision: <value>`: (1) build it there as it is — `as-is`; (2) clean that part up first in this pull request, as its own commit that changes no behaviour, before the change — `tidy-first`; (3) a separate Issue for the clean-up — `separate-issue`; or (4) leave the debt, with the reason — `debt`, the reason after it on the same line.
{{design-sections}}
**Context**
- **Simple first.** Choose the simplest design that meets the acceptance criteria, in the patterns the code already uses — its names, layers, error handling. A new abstraction (a class, interface, layer or module, or a second way of doing what the code already does one way) needs its reason in the skeleton: what the existing form cannot do. One that only one place would use has no such reason. Do not take a workaround you find in the code as a pattern.
- **Tidy first, separately.** With `tidy-first` the developer makes the clean-up its own commit before the change — a commit that changes no behaviour — so say in `## Structure fit` what that commit moves or renames, and what it leaves alone.

**Never**
- Never squeeze a split into one skeleton. If the work needs more than one pull request (a split into child issues), the engine cannot do that in this version: return `status: blocked` with `blocked_by.kind: other` and a note starting `split:` that proposes the slices.
- Write only the skeleton file.
