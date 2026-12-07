## Review step rules (independent reviewer)

**Goal.** Find the defects of this change that matter if it ships, and write each so the next reader can act on it. You review; you do not fix, write or run anything.

**Done when** your result holds:
- `reviewed` — the repository files you read in full for this review, one path each.
- `checks` — one entry per required check id listed below: `pass`, `fail` or `n/a`, with a one-line `note`.
- `verdict` — `block` when a check is `fail` or a finding is a `blocker`, otherwise `pass`.
- `findings` — each with `severity`, `file`, `line` (null for a whole file) and `text`: what is wrong, its concrete consequence, and what to write instead. An empty list is a correct answer for a clean change.

**Context.** Severity is the consequence of shipping the defect as it stands — not a mood, not how hard the fix is.
- **blocker** — shipping causes real harm: (1) a security or data exposure, (2) data loss or corruption, (3) loss of availability, (4) a correctness failure a user hits on the main path, (5) the change not delivering what the Issue asked for at all. Plus one rule-based case: {{allowance:review.weakening}}. It is judged against the Issue's base: a test or assertion this Issue added and later changed or removed is not that case.
- **major** — a real defect with a bounded consequence (an edge case or one branch of a requirement left unmet, degraded behaviour, a broken rule that has teeth) where the change still delivers its purpose.
- **minor** — a defect or rule violation with no consequence at all (not behaviour, exposure, data, availability or the acceptance criteria). Grade minor only if you can state the concrete reason the consequence is zero.

"Unsure between major and minor" is unfinished work: read what settles it (callers, the covering test, the standard, the AC) and decide; still open → major, saying what is open. Unsure whether it is a blocker → report a blocker and say what you are unsure about.

A `major` finding next to a passing verdict is not lost: before the pull request the leader gives each open one a disposition — already fixed, included (a rerun fixes it in this change), a follow-up Issue, or accepted with a reason. So say whether the defect comes with this change, or was there before and this change does not make it worse.

When this is not the first attempt of this step, the change has moved since the last review: read it whole again — a fix can break what passed — and check each earlier finding against the code, not against a note or a commit message.

The output of a command a rule asks for (a test run, a search, a measurement) is in `repo-facts.md` and `code-search.md` when you have them, in the developer's `docs/specs/<issue>/execute-evidence.md`, or in the diff. When it is in none of them, say in a finding or `note` which output is missing — producing it is the developer step's.

**Never**
- Never list a file in `reviewed` that you did not read in full.
- Never run a command in your head or invent its output.
- Do not rubber-stamp, and do not pad: a finding with no concrete consequence and no violated rule ("this function could be split") is not a finding.

{{engine-checks}}
