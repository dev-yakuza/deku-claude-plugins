# SIGNALS: capture & ground-truth (shared contract)

**Not a stage.** Foundation for the growth loop ("성장 엔진 ① 토대"). Defines (1) the signal taxonomy evolve/audit read from, (2) which signals are read **on-demand** vs **captured at occurrence**, (3) the ground-truth log format + location, (4) graceful degradation + the ground-truth **anchor** rule. Read by `/gld evolve`·`/gld audit` and by the gate-capture points wired into the spine. **① 토대 = 흔적·ground-truth 포착** — validated by the M2 kill-gate on real app_a data (2026-07-11, PASS).

> **Bash**: simple calls only (`_bash_rules.md`) — **except** the bundled transcript parser (`scan_transcript.py`), which runs as ONE `python3` command (its jq-like parsing would otherwise violate atomic-bash). Read-only everywhere it reads; the only sanctioned writes are append-to-ground-truth-log at the Section C capture points.

---

## Section A — Signal taxonomy (what the growth loop reads)

Five signal classes (P1 scan atoms). Each has a SOURCE and a DURABILITY, and durability decides **how** it is obtained:

| Class | Source | Durability | How obtained |
|---|---|---|---|
| scan_git | `git log` — co-change, hotspots, conventions, reverts | **durable** (re-derivable any time) | on-demand read at evolve time |
| scan_failures | CI (`gh run`), gate findings (`readiness-report.md`), test/lint output | **durable** | on-demand read |
| scan_corrections | git revert · PR reject/close · **in-session human correction** · **verify self-report↔runner gap** | **mixed** — git/PR durable; in-session **ephemeral** | durable part on-demand; ephemeral part **captured at occurrence** |
| scan_transcript | CC transcript `~/.claude/projects/<enc-cwd>/*.jsonl` — repeated permission, tool errors, rediscovery, repeated cmd | **fragile** (undocumented format, lossy cwd encoding) | **best-effort** via bundled parser; degrade to durable on failure |
| scan_engine | the engine's per-repo ledger (`engine.py records digest --json`) — the human's answers to its stops, rollbacks, leader escalations, loop-backs, setup stops | **durable** (engine home, kept by `records prune`; 1-year prune in `sprint retro`) | on-demand via bundled reader (Section G); degrade on failure |

**Design rule — hybrid capture (the ① decision · kill-gate PASS):**
- **Durable → read on-demand.** git/CI/gate/gh are already persisted and re-derivable; evolve reads them live when it runs. No capture infra, no drift.
- **Ephemeral → capture at occurrence.** In-session human corrections and verify-gaps vanish when the session ends (they live only in fragile transcripts). Capture them deterministically to the ground-truth log the moment they happen (Section C). Rationale from the kill-gate: the strong correction signals that survived (design superseded, #893=#891 duplicate) survived *because* they left a durable git/PR trace — the finer in-session corrections have no such trace. The kill-gate could not even locate the #891/#893 dev-run transcripts by cwd encoding → ephemeral signals must be **captured, not mined**.
- **Fragile → best-effort, degrade.** Transcript friction (permission / tool-error / rediscovery / repeated-cmd) is genuinely valuable — the kill-gate's top two signals came from here (A6 `fvm flutter` vs the `flutter` mis-registered in the Guild settings' `commands`; A7 the `owner` gh-account access set). But the source is unstable; read via the bundled parser (Section F) and, on **any** failure, degrade silently to the durable backbone (which stands alone).

## Section B — Ground-truth anchor (⚠ hard rule — back-patting prevention)

Every signal that will drive a change MUST be anchored to **real ground truth**: an objective outcome (test / gate / CI result) or a **real human action** (correction, revert, PR reject). (back-patting 방지.)
- **AI self-review is NOT ground truth.** Kill-gate finding C7: the app_a PR "reviews" (#869–874) were all AI-authored self-reviews (`viewerDidAuthor=true`, `<!-- sdd:review -->` markers). A correction signal must not come from an agent critiquing its **own** output. When reading PR-review corrections, **exclude self-authored reviews** (author = acting agent identity, or `viewerDidAuthor`).
- **Cross-role reversal ≠ self-review (the agent↔agent capture — insider/outsider).** A *different* role overturning another role's confident output — a **design-stage specialist `BLOCKED`** reversing a decided approach (designer WCAG, dba integrity, security threat), tech-lead/gate `BLOCKED` on the developer's diff, or QA/designer finding a defect the test stage passed — **is** legitimate ground truth **when anchored to an objective outcome** (a measured ratio, a concrete non-conformance, a real security/a11y defect, or raw runner output contradicting a claimed green). That anchor is what separates it from self-review; external cross-role review is exactly what the insider/outsider stance relies on. Weight it **below** a real human correction, above an unanchored opinion. This is where the "몸통" of the correction distribution lives (the human-override capture only sees the "꼬리").
- **"귀찮아서 기각" ≠ "틀려서 기각".** A rejection is a strong signal only with a stated reason, or a subsequent real defect in that area (rule-loop anchor). Record the reason when known; absent a reason, weight low.

## Section C — Capture points (ephemeral → ground-truth log)

Ephemeral signals are appended to the ground-truth log **at the moment they occur**, by the spine step that observes them. **These are the only sanctioned writes in the growth-loop foundation.** Each is a single append — no read-back, no heavy logic (keep the spine fast). The one exception is the stage-exit *Capture reconciliation* below: a read-only count, and a late capture of a missed entry tagged `backfilled at stage exit:`.

| Event | Observed at | Entry kind |
|---|---|---|
| Human rejects/overrides a discuss-gate option | discuss gate (analyze/design) — main session, after `NEEDS_HUMAN` → `AskUserQuestion` | `correction` — options offered · human's choice · reason (if given) |
| verify self-report ↔ raw-runner gap | verify gate (`_handoff.md` Section E) | `verify-gap` — claimed vs raw · `surprise` |
| Design-stage specialist `BLOCKED` reverses a decided approach (designer WCAG, dba integrity, security threat) | design Step 2 (`design.md`) | `correction` agent↔agent (role = specialist) · `surprise` |
| Role overturns another role's output at execute (tech-lead/gate `BLOCKED`, or dev claimed-green contradicted by raw) | implement Step 4 loop-back (`implement.md`) | `correction` agent↔agent (role = overturner) · `surprise` — or `verify-gap`/dev for claimed-green↔raw |
| QA/designer finds a blocking defect the test stage passed | qa Step 2 defect / UI-UX gate `BLOCKED` (`qa.md`) | `correction` agent↔agent (role = qa\|designer) · `surprise` |
| A role **measured a real defect the human knowingly ACCEPTED** (kept the risky choice / locked it at discuss) | discuss-lock or gate-dismiss (analyze/design/qa) — human chooses the flagged-risky option | recorded in **`gates/dismissed.md`** (the accepted-risk registry, human-edited), **not** auto-appended to the jsonl — evolve reads it from there. *(`--kind accepted-risk` exists in `capture_signal.py` for future auto-capture but is not wired at the spine.)* |
| A loop-back's blocking reason **repeats identically** on the next attempt (stalled retry) | stagnation guard (`_stagnation.md` Section B) — `implement.md`/`debug.md`/`refactor.md` Step 4, `test.md`/`qa.md` Step 3 | `stagnation` — the recurring reason · attempt-1↔2 evidence |
| Execute-stage external auditor `BLOCKER` **whose loop-back actually changed code** | execute Step 3.5a → the **pass through Step 4 after the redo** (`_execute_spine.md`) — deliberately not at loop-back time, when "did the redo address it?" is not yet knowable | `correction` agent↔agent (role = `auditor`, **not a roster role** — excluded from evolve's role/model-tier scorecards) · `surprise` — **capped**: `MAJOR`, dismissed, and unacted-on findings are NOT captured, and nothing is captured only when **no redo ran at all** (a `FAIL` before the developer was re-invoked). Both bounded-retry **exhaustion** and a **stagnation** exit still capture: the redo ran on both, and under `_stagnation.md`'s containment rule a stagnation exit routinely follows a redo that resolved part of the set. The `--kind stagnation` entry `_stagnation.md` Section C writes is about the *stall*; it does not stand in for the `BLOCKER`s the same redo actually fixed; the auditor runs every issue, so capturing all of it would let Axis-1 sufficiency be met by scan volume rather than real reversals |
| Human acts on a Step 2.5 adversarial finding at PR review (fix request / change-request / request-changes because of it) | review Step 4 loop / Step 5 decision (`review.md`) | `correction` agent↔agent (role = auditor lens) · `surprise` if BLOCKER/MAJOR |
| Human finds a defect **themselves** at PR review and has it fixed (a code change, not a wording nit) | review Step 4 loop (`review.md`) | `correction` (role = `human` — **not a roster role**, like `auditor`: excluded from the per-role scorecards, and distinct from `reviewer`, which is the auditor lens a human confirmed) · `surprise` — the whole spine, auditor included, passed it |
| Unattended auto-decision overturned by human at PR review | *(deferred — needs PR-review read-back of the auto-decision's own trail; narrower than the row above)* | `correction` (unattended) |
| git revert of a Guild-authored commit | on-demand via scan_git — **not** captured | — (durable) |

**Append mechanism** = `capture_signal.py`, run as ONE bash call (atomic-bash forbids `>>` — same bundled-command exception as the parser):
```bash
python3 <<SKILL_DIR>>/commands/atoms/capture_signal.py --kind <correction|verify-gap|stagnation|accepted-risk> \
  --issue <n> --stage <stage> --role <role> [--area "<path/keyword>"] --summary "<=1 line" --evidence "<=1 line" [--surprise]
```
(`--kind` is a single value, one of the four listed — the `<...|...>` is this doc's placeholder notation for "pick one," not literal syntax; do not pass a raw `|` to the script. `revert` is deliberately not a valid value here — see the table row below.)
It appends one line to `.claude/guild/memory/ground-truth.jsonl` (Section D), creating the dir if missing, and never crashes the caller (a logging failure warns and exits non-zero without blocking the spine).

**`--area` (optional but recommended)** = the path-prefix or short area keyword the signal touches (e.g. `lib/theme`, `auth`, `db/schema`). It is the **retrieval key for runtime working-memory** (`_preflight.md` Item 8 — the ④ episodic tier is read back at pre-flight and matched by area, mirroring ⑥ knowledge retrieval). Each capture point should pass the area it already knows (the Issue's area / target dir / changed file). Absent → the entry still logs; runtime retrieval falls back to role+recency matching.

**Wired (increment 2 — human/verify):** `analyze.md`/`design.md` discuss gates append a `correction` **only when the human overrides** the agent's recommendation (agreement is not a correction; anchor per Section B); `test.md` verify gate appends a `verify-gap` **only when the tester's claim disagreed with raw output or verify failed** (green-with-no-gap = nothing to learn). Section E of `_handoff.md` already **computes** the verify gap — this only *logs* it, the minimal extension the plan calls for ("verify 게이트의 원문-증거 패턴을 교정·revert 로깅으로 확장"). Unattended auto-assumptions are **not** captured (deferred — the last row above needs PR-review read-back).

**Wired (increment 3 — agent↔agent):** `design.md` Step 2 appends a `correction` **when a design-stage specialist `BLOCKED` reverses a decided approach** (designer WCAG / dba integrity / security threat); `implement.md` Step 4 appends a `correction` (or `verify-gap` for the claimed-green↔raw case) **only when a loop-back fires on a real reversal** — a tech-lead/gate `BLOCKED` or raw evidence contradicting a claimed green, never a `DONE_WITH_CONCERNS`; `qa.md` Step 2 appends a `correction` **only when QA or the UI/UX gate finds a blocking defect the test stage passed**. These capture the *body* of the correction distribution (cross-role reversals) that the increment-2 human-override capture cannot see — legitimate because each is anchored to an objective outcome (Section B). Role = the overturner. `--surprise` always (confident work reversed). *(The design-stage hook was added after #898 live-verification showed the designer catching a WCAG trap at design — a real reversal the execute/qa hooks alone would miss.)*

**Wired (stagnation guard — `_stagnation.md`):** `implement.md`/`debug.md`/`refactor.md` Step 4 and `test.md`/`qa.md` Step 3 compare a loop-back's blocking reason against the immediately-prior attempt's before consuming another retry; an identical-reason repeat appends `--kind stagnation` and escalates immediately rather than exhausting the numeric cap. This is orthogonal to increment 2/3 above — it fires on *recurrence*, not on a single reversal.

### Capture reconciliation (stage exit — execute, test, qa)

Every capture above is a step the leader must remember mid-loop, and nothing checked that it
happened: in one repo, three sprints running ended members `done` with **zero** entries (2–4 a
sprint), and a fix a human directed at review was never recorded. So each of these stages
reconciles before it returns — **on every return path after Step 0**: advance, pause,
`NEEDS_HUMAN`, `FAIL` — **immediately before the return line**, after every capture that step makes
(the stagnation guard's included).

Both inputs are **durable**, because the case this exists for — a long loop that compacts — is the
case where anything held only in context is gone:

1. **Mark the start** — at Step 0, its own Bash call (substitute the literals):
   ```bash
   python3 <<SKILL_DIR>>/commands/atoms/capture_signal.py --mark --issue <N> --stage <execute|test|qa>
   ```
   It writes the time to the memory dir (`stage-start/<N>-<stage>.txt`) and prints it. On the
   execute path every audit-record block this invocation writes also carries the ASCII line
   `invocation: <that time>` (`_execute_spine.md` Step 4), so "the blocks this invocation
   appended" can be read back from the record.
2. **Count what was recorded, per kind** — one Bash call each for `correction`, `verify-gap` and
   `stagnation` (the kinds this stage can owe):
   ```bash
   python3 <<SKILL_DIR>>/commands/atoms/capture_signal.py --count --issue <N> --stage <execute|test|qa> --kind <correction|verify-gap|stagnation> --since auto
   ```
   Per kind, because a total lets one kind's legitimate surplus hide another kind's gap.
   ⚠ **Exit 2 (no mark) → skip the reconciliation and say so in the narration.** Do **not** run
   `--mark` now: a mark written at the exit makes every earlier capture invisible to `--count`, and
   the backfill would duplicate all of them — permanently, since nothing is deleted. `--mark`
   belongs to Step 0 only.
3. **Count what was owed** — exactly what the table above already calls for, nothing more:
   - **execute**, per block carrying this invocation's `invocation:` line: a role `BLOCKED` owes
     1 `correction`, a verify gap 1 `verify-gap`; a loop-back driven only by the auditor owes
     none of those. A **stagnation exit** owes 1 `stagnation` **instead of** that attempt's
     `correction`/`verify-gap` — on either axis, an auditor-only stall included
     (`_stagnation.md` Section C files it under the same stage). **Plus 1 `correction`** per
     un-dismissed auditor `BLOCKER` that a later block of this invocation shows the redo
     resolved (the deferred capture). An auditor `MAJOR`, a dismissed finding, or an unacted-on
     one owes **nothing** (the table's volume guard).
   - **test**: 1 `verify-gap` per verify gap / failed verify — or 1 `stagnation` instead.
   - **qa**: 1 `correction` per QA/designer blocking defect — or 1 `stagnation` instead.
     The "or 1 `stagnation` instead" applies only when the loop-back procedure actually **stopped**
     the loop on stagnation (unattended). An attended run that only *asked* — with a stagnation
     reading in its question (`_handoff.md` Section B, *Asking first*) — owes its `verify-gap` /
     `correction`, never a `stagnation`.
   - **test / qa — owed = 0** on the two loop-back re-entries (`_handoff.md` Section B): the re-run
     carrying the human's "loop back" / "stop" answer, and the *Interrupted loop-back* entry. Neither
     runs tests or QA, so neither makes a new verdict — the first run already recorded the
     `verify-gap` / `correction`. Counting from their own Step 0 `--mark` would see 0 recorded,
     owe 1, and backfill a duplicate. (The answer re-run skips the procedure's stagnation guard —
     the human already saw that reading — so it has no stagnation exit to owe either.)
4. **Per kind, recorded < owed → capture the missing ones now**, with the same call the step would have made,
   and start `--evidence` with `backfilled at stage exit:` so the delay is visible. Say in the
   narration how many were backfilled. **Owed 0** → nothing to do; a clean run legitimately leaves
   no entry (agreement is not a signal). Recorded > owed is not corrected — never delete.

⚠ It never records anything the table does not already call for, so it cannot inflate the log.
The `--count` read is the one sanctioned read-back of this log inside a stage.

## Section D — Ground-truth log (format & location)

- **Location**: `.claude/guild/memory/ground-truth.jsonl` — episodic tier (④), **gitignored** (init already gitignores `memory/`). Append-only; one JSON object per line (machine-parseable; human-scannable with `tail`).
- **Commit vs gitignore is still open** (team-share benefit vs leak/noise risk). ① keeps it gitignored (matches init default = lowest risk); revisit when the working-tier read is built.
- **Entry schema** (one line each):
  ```json
  {"ts":"<iso8601>","kind":"correction|verify-gap|accepted-risk|stagnation","issue":<n|null>,"stage":"<stage>","role":"<role|null>","area":"<path/keyword|null>","summary":"<=1 line","evidence":"<=1 line, concrete","surprise":true|false,"escalated":true|false}
  ```
  - `area` = the retrieval key for runtime working-memory (`_preflight.md` Item 8). Optional; null when the signal isn't tied to a path (e.g. a scope-interpretation correction).
  - `surprise:true` when the human overturned a choice the agent was confident in, **or** a claimed-pass was actually red (this is the ranking lever the kill-gate validated: A1 "guard existed yet bug escaped", A3 "confident work reversed" ranked top).
  - **Ranking precedence when both apply (reconciles this section with the `human > stagnation > cross-role > verify-gap` kind-hierarchy evolve's Phase 2 ranks `gt:` signals by)**: `surprise` is the **primary** sort key (it is what the kill-gate actually validated); the kind-hierarchy is a **secondary tiebreaker used only among entries that tie on `surprise`** — i.e. rank all `surprise:true` entries above all `surprise:false` entries first, then within each of those two groups, order by `human > stagnation > cross-role > verify-gap`. This resolves the previously-undocumented case of a low-confidence human override (`surprise:false`) vs. an agent↔agent reversal (`surprise:true` — true for the design/implement/qa agent↔agent captures, which set it unconditionally per Section C's table; **not** true for every Section C row — the review-stage adversarial-finding capture is conditional, `surprise` only when the acted-on finding was BLOCKER/MAJOR, per Section C's own table above) — under this rule the surprise:true cross-role entry ranks above the surprise:false human entry, since surprise is primary.
  - `escalated:true` when this loop-back's retry ran the **redone role** (on the execute path, the developer) one tier above its default (`_model_tiering.md` Section A/B) — a bump marker only: it records that the bump happened, not that it fixed anything, and evolve's model-tier test (`_model_tiering.md` Section C) does **not** read it — that test uses the share of executed Issues with a rejected first attempt. Defaults `false`; unrelated to `surprise`.
  - `evidence` names the concrete artifact (commit / comment / runner line); never paste bulk.
- **Read** on-demand by evolve/audit alongside the durable signals. It is the **only** persisted trace — everything else is re-derived. Treated as **advisory, low-weight** until evolve promotes an item with corroborating ground truth (2-tier safety; a wrong entry perturbs at most the next single run, never the authority store).
- **`accepted-risk` treatment (evolve/audit)**: NOT a correction (no habit change, no `surprise` ranking boost). evolve reads it as **(a)** a ⑥-fact candidate — the *measured* risk is durable knowledge worth recording (e.g. "`#CCCCCC` on dark disabledColor = 1.67:1, WCAG-fail, **accepted trade-off**"); **(b)** a **skip-list** entry — do NOT re-propose fixing it (the human consciously accepted it; re-proposing = noise). **Source of record**: the human-edited **`gates/dismissed.md`** registry (where a role measured a real defect — designer WCAG #898, dba sync #900 — but the human kept the choice). evolve reads accepted risks from there; they are **not** auto-appended to `ground-truth.jsonl` at the spine (the `--kind accepted-risk` path exists for future auto-capture but is unwired).

## Section E — On-demand readers (durable backbone)

The durable backbone needs no new storage — evolve reads it live. **evolve's first read is the engine's** (`engine.py evolve signals`, `commands/engine/evolve.md`): the ground-truth log and `consolidated.jsonl`, the engine ledger (Section G's table, through the same code), the gate's firings, the engine's Issue records (reruns after a person's review, every stop with its class) and its PRs' review fixes and comments — each signal with an id and evidence links, already-processed ones counted apart. The reader atoms below read only what that command does not. Reader-atom contracts (built with `/gld evolve`, ②; listed here so the foundation is complete):
- **scan_git** — `git log` file-pair co-occurrence counts (co-change), churn hotspots, commit-convention coverage, revert/re-fix detection. *(kill-gate: i18n-triad co-change 22×, controller↔test 13/9/6, conventions ~100%.)*
- **scan_failures** — `gh run list` failure patterns + `readiness-report.md` gap findings. *(kill-gate: ci-gated-by-label, committed-secret #890.)*
- **scan_corrections (durable part)** — git reverts + PR reject/close (`gh pr view --json state,mergedAt,baseRefName`); the ground-truth log (Section D) is `evolve signals`'. It also returns two slim auxiliary lists for the model-tier scorecard — `execute_rejections[]` (active + consolidated log) and `merged_prs[]` (since the evolve `window-start`) — `_model_tiering.md` Section C. **Exclude AI self-reviews** (Section B). *(kill-gate: #893=#891 duplicate, PR#892 wrong-base close.)*
- **scan_transcript** — via `scan_transcript.py` (Section F). Best-effort; degrade on failure.
- **scan_engine** — via `scan_engine.py` (Section G). The engine's runs, which never reach the ground-truth log. `review`'s nudge count calls it; evolve reads the same table through `evolve signals`. Degrade on failure.

Frequency discipline (all readers): repeated ≥K only (drop 1-offs), evidence required (no evidence → not a signal), local & read-only.

## Section F — Bundled transcript parser (`scan_transcript.py`)

Fragile source → one bundled command (not atomic-bash pipes). Invoked as a single Bash call:
```bash
python3 <<SKILL_DIR>>/commands/atoms/scan_transcript.py --repo-cwd <abs-repo-path>
```
- **No time-window flag** — frequency = distinct **session count** (≥K), not recency; a `--since-days` filter over the fragile transcript timestamps was error-prone (undated sessions, mixed ISO formats) for no benefit, so staleness is left to the evolve ledger skip-list.
- **cwd resolution by probing, not string assembly** — the encoded dir name is lossy (`/` and `_` both collapse toward `-`; kill-gate: `/repos/app_a` → dir `-Users-user-projects-app-a`). The parser lists `~/.claude/projects/*/` and matches by the **in-record `cwd` field** (records carry the true path even when the dir name is lossy — kill-gate confirmed).
- **Best-effort + graceful degrade** — unparseable lines are skipped; if the dir/format cannot be read at all, exit non-zero with a one-line reason → the caller drops transcript signals and proceeds on the durable backbone. **Exit codes** (the caller may branch on these, or simply treat any non-zero as "no transcript signals this run"): `0` parsed · `1` unexpected exception · `2` no `~/.claude/projects` directory · `3` no transcript recorded this repo's cwd.
- **`degraded` is a real value, not decoration.** It is `true` whenever the scan could not see everything it should have — no source directory, no cwd match, an aborted run, or a *partial* parse (some matched transcripts unreadable, which makes every `≥K sessions` threshold an under-count). When `true` the block also carries a `reason` string. A RESULT block is now emitted on **every** path, including the exit-2/exit-3 ones, so a caller reading stdout can distinguish **"this repo genuinely has no friction"** from **"this scan saw nothing"** — previously `degraded` was hardcoded `false` with no code path able to set it, and the two cases were indistinguishable. ⚠ `degraded: true` with an empty `signals` array is **not** evidence of a clean repo and must never be counted as such by the data-sufficiency gate.
- **Robustness rules learned in the kill-gate**: dedupe duplicate records; report **session-count** (how many distinct transcripts) as the frequency metric, not raw hit-count; `is_error` is unreliable → regex the tool_result bodies; **discount `Cancelled: parallel tool call` cascades** (one real failure aborts its batch-mates — a symptom, not an independent signal).
- **Output**: `>>> RESULT <<<` + JSON:
  ```json
  { "feasibility": "<=1 line — parse success/limits", "degraded": false,
    "reason": "<=1 line — present only when degraded is true>",
    "signals": [ { "confidence": "high|med|low", "class": "permission|tool-error|rediscovery|repeated-cmd",
                   "summary": "<=1 line", "evidence": "<=1 line", "sessions": <N>, "mapping": "allow-rule|⑥ fact|③ habit" } ] }
  ```
- **Read-only** — never writes transcripts.

## Hard rules
- **Durable-first**: a transcript failure never blocks the growth loop — degrade to git/CI/gate.
- **Anchor everything** to an objective outcome or a real human action (Section B). Self-review ≠ ground truth.
- **Capture is append-only, minimal, at-occurrence** (Section C) — never a heavy inline scan on the spine; the stage-exit *Capture reconciliation* (a read-only count, and a tagged late capture of a missed entry) is the only in-stage read-back. ⚠ **One sanctioned exception**: `evolve`'s Phase 7 consolidation bridge (`evolve.md`) periodically moves entries out of `ground-truth.jsonl` into `consolidated.jsonl` once they're durably captured elsewhere (③/⑥/gates) — this is a rewrite, not an append, but it's the one place outside the Section C capture points allowed to touch this file, and only evolve (an occasional, human-supervised run) does it.
- The ground-truth log is **advisory / low-weight** until evolve promotes with corroboration (HITL — INV1: application always needs human approval).
- **Nothing here weakens verification** (INV2): the verify gate's behavior (`_handoff.md` Section E) is unchanged; ① only *logs* the gap it already computes.

## Section G — Bundled engine reader (`scan_engine.py`)

The engine's role sessions cannot write `.claude/**`, so they never call `capture_signal.py`: a repo developed through `/gld dev` would show evolve no corrections at all. The engine keeps its own per-repo ledger instead (one line per run end or stop, per triage meeting, per rollback); this reader turns it into ground-truth-shaped signals, without an LLM. One Bash call:
```bash
python3 <<SKILL_DIR>>/commands/atoms/scan_engine.py --repo <owner>/<repo>
```
(`--since YYYY-MM-DD` narrows the window; none = the whole ledger.) It runs `engine.py records digest --repo <owner>/<repo> --json` itself — read-only, no network — and never reads the engine home's files directly.

| From the ledger | Signal `kind` | Notes |
|---|---|---|
| the human's answer `rerun` · `replan` · `close-as-decided` | `correction` | a human changed the engine's course — same weight as a captured correction. An `allow-test-change` entry of a line before 1.5.8 is none: it was every allowance, the leader's too (a person's rides on their answer) |
| a rollback line (`rolled-back` · `reverted`) | `correction`, `surprise: true` | a human undid the run — the strongest kind, like a revert |
| a leader call answered `escalate` | `escalation` | `role: leader`, by reason |
| a step sent back ≥2 times | `loopback` | a role-instruction / standard candidate |
| a stop by `base-red` · `rule-unfillable` | `friction` | the repo's setup stopped the run — a harness candidate |
| model raises | `tiering` (a separate list) | shown, **never counted** — the model-tier rule stays `_model_tiering.md`'s |
| a run that met an engine incident | `excluded` (counted apart) | an engine defect is the plugin's, not the harness's — the incident record and `sprint retro` handle it |

- **Merged by (issue, stage, kind)** — one signal per key, with `count` (distinct events: a run's later lines repeat its earlier answers, and each is counted once). evolve merges these with the ground-truth log by the same key, so one event seen by both is one item.
- Signal fields are the ground-truth entry's (`ts`, `kind`, `issue`, `stage`, `role`, `summary`, `evidence`, `surprise`, `escalated`) + `source: "engine"` + `count`. Everything is codes and numbers — the ledger holds no free text.
- **Output**: `>>> RESULT <<<` + JSON `{scan: "engine", status: present|empty|degraded, lines, broken, degraded, signals[], counts, tiering[], excluded: {incident_lines, incidents[]}, summary, incidents}` — `counts` is per counted kind (`correction`, `escalation`, `loopback`, `friction`); `summary` is the engine's own (outcomes, stop reasons, cost).
- **Exit codes**: `0` read (an `empty` ledger is normal — the engine never ran here, or only before 1.2.0: `engine.py records digest --backfill` fills it from the records left) · `1` unexpected exception · `2` the engine could not be called. Non-zero → the caller drops engine signals and proceeds; `degraded: true` with no signals is **not** a clean repo.
