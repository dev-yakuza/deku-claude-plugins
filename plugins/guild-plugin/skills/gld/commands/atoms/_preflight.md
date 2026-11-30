# PRE-FLIGHT (shared procedure)

**Not a stage.** This file documents the pre-flight context discovery run at **Step 0** of every stage (analyze/design/implement/debug/refactor/test/qa) plus `onboard`. A stage reads the section for its tier when instructed. (Adapted from sdd-plugin's `_preflight.md`, trimmed for Guild M1 — no depth labels, no AI-review tiers.)

> **Bash Command Execution**: every snippet is its own simple Bash tool call — no `&&`, `|`, `;`, redirections, `$(...)`, or quoted `$VAR`. For codebase exploration use Grep/Glob/Read, never Bash `find` outside the repo root. See `_bash_rules.md`.

---

## Section 0 — Engine guard (every stage command, FIRST — before any tier item)

**The stage commands — `analyze` · `design` · `implement` · `debug` · `refactor` · `test` · `qa` · `rollback` — never
touch an Issue the engine works on.** The engine owns that Issue's labels, comments and branch: a stage label this
command removes or adds breaks the engine's state, one comment stops a running engine (`new-collaborator-comment`),
and an analyze can even close the Issue under it. So before Item 1, before reading a label, before anything that
writes, run the guard for the Issue number `<N>` (rollback: see its step 0 — there an engine Issue goes to the
engine's own rollback, `rollback.md` section E, instead of being refused):

1. Resolve `<owner>/<repo>` (`_handoff.md` Section F) — its own Bash call.
2. Ask the engine — read only, inside the sandbox is fine (its own Bash call):
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py owned --repo <owner>/<repo> --issue <N>
   ```
   It looks for the three marks of an engine Issue: engine records on this machine (`engine.py status --json`
   `exists`), the branch `gld/<N>` on the remote (or its pull request), and the engine's summary comment
   (`<!-- guild:summary -->`) on the Issue.
   - **exit 0** (`not an engine Issue`) → go on with the stage.
   - **exit 4** → **stop here.** Report the line it printed and this one, in `config.language`, then return
     `FAIL: engine Issue` — change no label, post no comment, switch no branch:
     `REFUSED: #<N> is run by the engine (<the marks the line names>) — continue it with /gld resume <N> (state: /gld status <N>).`
     (ko: `거부: #<N> 은 엔진이 맡은 Issue 입니다 (<표시>) — /gld resume <N> 으로 이어 가세요 (상태: /gld status <N>).`)
     The same exit 4 with `cannot tell whether the engine works on …` (GitHub did not answer) also stops — the
     guard could not judge, so it never passes.
   - **any other exit** → stop the same way: the guard did not answer.

**Unattended** (`GLD_UNATTENDED=1`): the same — the stage returns `FAIL: engine Issue` and touches nothing.

---

## Section A — Tiers

Each stage runs only the items matching its tier. Lower tiers are subsets of higher.

| Tier | Items | Applies to (default) |
|---|---|---|
| Light | 1 + 2 + 3 + 6 + 8 | analyze, onboard |
| Medium | 1 + 2 + 3 + 4 + 6 + 8 | design, test, qa |
| Heavy | 1 + 2 + 3 + 4 + 5 + 6 + 8 | execute (implement, debug, refactor) |

(Item 7 = the ③ just-in-time overseer reminder — attended/optional, not tier-gated. Item 8 = the ④ episodic working-memory read — the runtime half of the growth loop.)

All items are **best-effort**. No individual failure blocks the stage — log and proceed.
⚠ **One exception: Item 2's `^status:` Grep.** It is not a convenience — it is what replaces
the reads the budget removed. If it is skipped, the `confirmed`/`draft` split for the files
you did **not** open is simply unknown, and a `confirmed` standard silently stops being a hard
constraint. Before this budget existed all five were read, so this hole did not exist; the
budget only holds with the Grep. Skip it and you must Read all five.

---

## Section B — Items

### Item 1: Guild config + role definitions (always)
1. Read `.claude/guild/harness.json` — note `language`, active `roles`, and any `gates`/automation flags. **`language` governs all human-readable output** this stage emits — its comments, discuss questions, narration, RESULT summaries, and artifact prose — **and every sub-agent prompt the leader spawns must carry that output-language instruction** (`_handoff.md` Section K; machine tokens stay ASCII).
2. Read the role agent file(s) for the roles participating in this stage (`.claude/agents/<role>.md`). Read **both** local sections: the project-specialization section (`## 프로젝트 특화`, or its localized equivalent) carries stack/convention/hotspot facts, and the section below `<!-- guild:persona:habits -->` carries the habits `/gld evolve` has grown for that role. Habits used to sit mixed into the body; they now have their own place, and a stage that reads only the specialization section would silently stop seeing them.

**Failure**: config or agent files absent → this repo may not be initialized. Log "Guild not initialized (run /gld init)" and return that as a stage-level `FAIL` if the stage cannot proceed without them.

### Item 2: Project conventions (always)
1. Check for convention files: `ls CLAUDE.md AGENTS.md README.md`
2. Read each present file. Extract code style, naming, architecture rules, testing conventions.
3. Read `docs/standards/` if present (charter, architecture, conventions, quality-bar,
   verification) — **these are the authoritative standards Guild's init drafted.**
   ⚠ **Retrieve, do not whole-load** — measured, `docs/standards/` is **3.4% of billed input**, and
   `verification.md` alone is **1.4%** — the single largest standard. Read the file(s) bearing on
   what this stage does: architecture/conventions for design and execute, quality-bar/verification
   for test and qa, charter when the Issue's scope itself is in question.
   ⚠⚠ **But never at the cost of the confirmed/draft split.** That split is a *field*, not a body:
   **one Grep for `^status:` across `docs/standards/` — with `output_mode: "content"`, since the
   tool's default returns file names rather than lines** — gives you all five `status` values for
   the price of one call, so you know which standards are `confirmed` (hard constraints) even for
   the files you do not open. If it shows a `confirmed` standard this stage did not open, **open
   it**: the budget yields to a hard constraint, never the other way round.
   ⚠ **Zero matches is not the same as zero confirmed standards.** The directory may be absent
   (normal — this Item is `if present`), or hold hand-written standards with no frontmatter. `ls
   docs/standards/` separates them: no directory → skip and record that; files but no `status:`
   line → the split is **unknown**, so Read the ones bearing on this stage and write
   `status: unknown` in Section C's trace rather than reporting them as drafts.

**Budget**: ~5 Read calls max, and **≤3 of them under `docs/standards/`** — plus the
`^status:` Grep, which is not a Read and is not optional.

### Item 3: Commit message style (always)
1. `git log --oneline -20`
2. Observe prefix conventions (`feat:`, `fix:`, `refactor:`), version-bump format, capitalization.

**Failure**: `git log` fails (shallow clone, no history) → log "no commit history" and proceed.

### Item 4: Prior stage output for this Issue (design/execute/test)
1. Resolve owner/repo (per `_handoff.md` Section F).
2. Fetch prior stage comments for the Issue:
   ```bash
   gh api repos/<owner>/<repo>/issues/<N>/comments --paginate --jq '.[] | select(.body | contains("guild:analyze:output") or contains("guild:design:output")) | .body'
   ```
   (substitute literal owner/repo and `<N>`.)
   ⚠ **`--paginate` is not optional.** `gh api` returns **page 1 only** by default (30 comments),
   and `guild:analyze:output` is posted **first** — so on a heavily looped Issue it is the first
   thing to fall off, and the stage starts with no intent. A truncated read here produces no
   error: it looks exactly like an Issue that never had an analyze output. `retro.md` states the
   same requirement for the same reason. ⚠ Measured on this corpus the Issues carry 6–8 comments,
   so the failure has **not** been observed here — the guard costs nothing and the failure mode is
   silent, which is why it goes in anyway.
3. Also read `docs/specs/<N>/` if present (`skeleton.md`, `test-cases.md`, `ux.md` — passed as
   files between roles). ⚠ **Read the artifact(s) this
   stage acts on — not the directory.** Measured over 14 unattended Issues, `docs/specs/<issue>/`
   came to **16.9% of the whole run's billed input**, more than twice every Guild instruction file
   combined; a byte pulled in at Step 0 is re-billed on every later turn of the session.

   ⚠⚠ **`ls` first was removed — it cost more than it saved.** This Item used to open with
   *"Name them first (`ls docs/specs/<N>/`)"*. Measured after shipping it (stage-entry window,
   arm-A 85 entries vs arm-B 10, consistent at K=5/10/15):

   | per stage entry | before | after |
   |---|---|---|
   | bytes **per call** | 4,049 | **2,086 (−48%)** |
   | calls | 1.02 | **2.80 (+175%)** |
   | **total bytes** | 4,130 | **5,842 (+41%)** |

   Splitting the read into a name step plus targeted reads did halve each call — and then more
   than doubled the call count, so the product went **up**. It also adds a turn, and §1's own
   rule is that **an added turn re-bills the whole prefix**. The instruction was paying that
   toll to save bytes it then spent again.
   **Keep the selective part, drop the enumeration step**: the filenames are fixed
   (`skeleton.md`, `test-cases.md`, `ux.md`), so read the one your stage acts on directly.
   A missing file is a cheap, explicit miss; an `ls` to prevent it is not free.

   ⚠⚠ **Carve-out — five jobs compare the CHANGE against the WHOLE intent and are not bound by the
   budget below.** For them a narrowed read passes a clause nobody looked at, and the failure is
   invisible because an empty finding list is the expected answer for clean work:
   the tech-lead's **conformance check**, the tester's **verification**, the execute stage's
   **3.5a external auditor**, **qa's Step 2.6** deferred-follow-up scan (MANDATORY when design
   artifacts exist, and explicitly a judgment read rather than a grep), and the **test leader's
   Step 3** vacuous-test guard (it weighs *every* acceptance criterion against the covering tests).
   ⚠ **Three of those five are sub-agents that never read this file** — no `templates/agents/*.md`
   or spawn prompt references `_preflight.md`, only leaders run Step 0. Naming them here documents
   the intent; **their whole-read requirement has to live in their own spawn prompts**, and it
   does — all four spawn sites carry it: the tech-lead conformance prompt in `implement.md` and in
   `refactor.md` ("Read it whole"), the tester prompt in `test.md` ("Read that file whole, in one
   Read"), and 3.5a in `_execute_spine.md` ("read the intent whole, not a slice"). ⚠ **If you add a
   sixth exhaustive reader, its whole-read requirement goes in its own spawn prompt, not here** —
   a leader-only file cannot bind a sub-agent that never loads it.
   ⚠ **3.5b specialists are NOT on that list** — they review the diff from their own specialty on
   their own slice and return one free-text `>>> RESULT <<<` line, so neither the whole-intent
   comparison nor the empty-list argument reaches them.
   ⚠ **The `refactor` leader is not on it either.** Its Step 0 loads `skeleton.md` as *context*;
   the whole-vs-whole judgment belongs to the tech-lead prompt it inserts (`refactor.md`'s
   CONFORMANCE CHECKS), which is already row 1.

   ⚠ **Do not "page" to satisfy this.** Billed input is `Σ_turn prefix`, so splitting one Read into
   k calls adds k−1 turns and **each added turn re-bills the entire prefix** — the cost is `Σ_turn prefix`,
   so the added turns are charged the whole prefix each. The lever is **when**, not in how many
   pieces. ⚠ But the Read tool returns up to 2000 lines and **adds no truncation marker**, so for
   an exhaustive read compare the last line number you received against the file's length and page
   from there if they differ — say so explicitly if you still cannot get all of it.

**Budget**: ≤3 artifact Reads — **for stages that consume the intent selectively.** It
does not apply to the five exhaustive readers above; when your own step requires covering every
artifact, cover every artifact. What the budget forbids is the reflex of reading the whole
directory at Step 0 **because it is there**, before knowing which parts this stage acts on.


**Failure**: no prior output → the stage may be running out of order; return `NEEDS_CONTEXT` if the stage requires it.

### Item 5: Target directory survey (execute only)
1. Derive the target directory from the design output's structure section / `docs/specs/<N>/`.
2. `ls <target-dir>`; identify the 2 most recently modified files; Read both.
3. Extract import style, error handling, naming, test structure to match.

**Budget**: 2 Read calls max. **Failure**: target dir doesn't exist yet (greenfield) → proceed; the stage creates it.

### Item 6: ⑥ knowledge retrieval (always — relevant slices only)
Semantic memory — discovered codebase facts (`_knowledge.md`). **Retrieve, do not whole-load.**
1. Read `.claude/guild/knowledge/index.md` — the finite always-loaded map (absent/empty → this repo hasn't accumulated facts yet; that is normal, skip the rest).
2. Determine the paths/areas this stage touches (analyze: the Issue's area; design: the planned structure; execute: the target directory from Item 5).
3. Match those against the index keys (path prefix / area tag / symbol — plain string/glob) and **Read only the matched `facts/<area>.md` slice(s)**. No match → load nothing further (normal for a well-scoped task).
4. Treat each fact as **advisory** — verify against current code before relying on it (facts can go stale; `_knowledge.md` Section C).

**Budget**: index + ≤3 slice Reads. **Never** Read all of `facts/` (invariant 1 — no whole-load). **Failure**: any read fails → log and proceed on the durable context (Items 1–5).

### Item 7: ③ Just-in-time overseer reminder (E — attended, optional — `_learning.md`)
**Attended only — unattended, skip without a call.** Otherwise one Bash call, `python3 <<SKILL_DIR>>/commands/atoms/ledger.py tagged overseer`, prints the newest evolve run's `overseer:` lines (`none` → skip; never Read the ledger). If the **overseer scorecard** (evolve Phase 2.5) there records a **recurring blind spot** whose area matches what this stage touches, surface **that one lesson at this moment of relevance** — right before the human might repeat it. E.g. touching theming with a "WCAG 대비 위험 반복 수용" pattern on file → *"참고: 이 영역에서 대비 함정을 반복하셨습니다 — 모드 분기 확인."* **Rules (`_learning.md` Section B)**: ground-truth-anchored, one line, advisory/non-condescending, opt-in. **Skip** if no scorecard/blind-spot data (early — the common case), unattended, or no area match. Timing (just-in-time) is the point — do not dump the full periodic reflection here (that's evolve's 감독자 회고).

### Item 8: ④ episodic working-memory read (always — relevant slice only — runtime learning)
The **runtime half of the growth loop** ("2-tier 메모리"). ⑥ (Item 6) is *consolidated* semantic memory that evolve has already distilled; this is the **un-consolidated working tier** — the recent ground-truth *events* captured since the last evolve run, so the agent learns **between** evolve runs instead of staying static. **Low-trust, advisory, bounded, area-matched** — read, do not act blindly.
1. Read the recent tail of `.claude/guild/memory/ground-truth.jsonl` (the **local** (gitignored, per-clone) working tier — `_signals.md` Section D). **Bounded**: the last ~20 entries (evolve moves the entries it grew from, and residuals it closed, into `consolidated.jsonl`; the rest are still-open signals). Absent/empty → this repo hasn't captured events yet; skip (normal early).
2. **Match** each entry's `area` (and `role`/`stage`) against what this stage touches (same touched-area derivation as Item 6). No `area` on an entry → fall back to a role+recency match. Keep only matched entries (typically 0–3).
3. Surface matched entries as **explicitly low-trust advisory** — *"지난 흔적 (미검증·조언): 이 영역에서 <kind> — <summary>. 확인해 보세요."* Never as fact, never enforced.
4. **Weight below Item 6** (⑥ facts are evolve-verified; working-tier events are raw). A working-tier note **must not** override a `confirmed` standard or a verified ⑥ fact — on conflict, the consolidated source wins and the raw note is dropped.

**Budget**: one bounded tail read (never whole-load a large log — tail only). **Safety** (2-tier): the working tier is *always* low-weight; a wrong note perturbs at most **this one stage**, never the authority store (③/⑥) — promotion to authority happens **only** through evolve's HITL gate (the consolidation bridge, evolve Phase 7). **Failure**: read fails → log and proceed on Items 1–6.

---

## Section C — Self-review trace

After Step 0, record a short trace for the stage output's `<details>` block:

```markdown
<details>
<summary>Pre-flight context (Step 0)</summary>

- [x] harness.json + role defs loaded
- [x] CLAUDE.md read; docs/standards/: verification confirmed (hard) · charter/architecture/conventions/quality-bar draft (advisory)
- [x] git log -20 (prefix: `feat:`/`fix:`)
- [ ] prior design output: N/A (analyze stage)
- [x] ⑥ knowledge: index.md loaded; retrieved facts/ui.md (touches lib/screen/)
- [x] ④ working memory: 2 recent traces in lib/theme (low-trust advisory)

</details>
```

Skip the block entirely if Step 0 was skipped (e.g. retry within a stage).

---

## Hard rules
- Step 0 is **read-only** (no Edit/Write except the stage's own temp comment bodies).
- Step 0 must complete or fail gracefully before the stage proceeds to its work.
