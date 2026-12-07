# DATA SUFFICIENCY (shared contract — is there enough to grow from?)

**Not a stage.** The single source of truth for **"how much growth-signal has accumulated,"** consumed **three ways** so the growth commands work organically together:
- **evolve → GATE** — blocks / downgrades to dry-run when signal is thin (evolve *mutates* the org/rules/knowledge → shallow data would inject wrong growth).
- **audit → BANNER** — reports the state at the top of its report; **never blocks** (audit is read-only diagnosis — the very tool that tells you you're thin).
- **review → NUDGE** — suggests `/gld evolve` **only when signal is `sufficient`** (using the same deduped count as evolve, so the advisory nudge closely tracks when evolve would actually proceed).

> **Why one atom.** The same accumulation truth drives the gate, the banner, and the nudge, computed the same way, so they stay consistent. The review nudge is **advisory** — evolve's own Phase 1.5 gate is the authority that actually blocks/permits apply; the shared count just keeps the nudge from pointing at an evolve that would clearly refuse.

> **Bash**: simple calls only (`_bash_rules.md`). All reads here are cheap and read-only.

---

## Section A — Two axes (the measure)

Growth readiness has **two independent axes** — conflating them is the mistake:

### Axis 1 — 성장 신호량 (growth signal volume): *is there enough to grow from?*
Count of **distinct anchored** growth-signals available. Sources (all already collected — **no new instrumentation**):
- **Captured ground-truth log** — lines in `.claude/guild/memory/ground-truth.jsonl`. Counted kinds: **correction · verify-gap · stagnation**. Two kinds are deliberately *not* counted here: `revert` is never a captured kind at all (see Section D — it's a durable signal, counted below instead), and **`accepted-risk` is a valid kind in `capture_signal.py` that nothing in the spine calls** — the source of record for an accepted risk is the human-edited `gates/dismissed.md` (`_signals.md` Section C), so counting the reserved kind would only double-count it the day someone wires an auto-capture path. Section D's breakdown lists exactly these three, and the two lists must stay identical.
- **Durable signals** — reverts / PR-rejects / recurring CI-failure patterns, from git + `gh` (the same signals `_signals.md` Section E readers surface).
- **Engine signals** — the `counts` of `scan_engine.py` (`_signals.md` Section G): `correction` · `escalation` · `loopback` · `friction` from the engine's runs of this repo, which never reach the captured log. Merged with the captured log by (issue, stage, kind) — an event both saw counts once. `tiering` and `excluded` (runs that met an engine incident) are never counted.
- **evolve takes the captured and engine terms from `engine.py evolve signals`** (its Phase 1 step 1), open signals only — a processed one (`consumed.jsonl`, `consolidated.jsonl`) has been grown from: `a`/`b`/`c` = its `ground-truth` source's `correction` / `verify-gap` / `stagnation`; `f` = its `digest` source's kinds above plus the person-made engine signals (`pr-review-rerun`, `comment-rerun`, `review-fix`, `review-item`), merged with the captured log the same way. A `gate-firing` (a check doing its job) and a `stop` (its class says whose) are never counted.

Count = **distinct anchored themes**, deduped by evidence identity (`_signals.md` Section B anchor rule; **exclude AI self-reviews**). Tiers (conservative defaults):

| Tier (machine token) | Count | Meaning |
|---|---|---|
| **`none`** | 0 | nothing to grow from |
| **`shallow`** | 1–4 | thin — advisory only |
| **`sufficient`** | ≥5 | enough to rank above noise |

### Axis 2 — 추세 깊이 (trend depth): *can we tell whether evolution helps (thrashing guard)?*
Source: **prior completed evolve runs** — the `runs=` value of `python3 <<SKILL_DIR>>/commands/atoms/ledger.py status` (one Bash call; it counts the ledger and its archive — never Read the ledger to count headers). evolve already printed `ledger.py context` at Phase 0 and reads `runs=` from that line instead of calling again. A trend needs **≥2 data points = this run + ≥1 prior run** (evolve writes its own ledger entry only in Phase 7, *after* the Phase 1.5 gate, so at gate time the ledger holds only the prior runs).

| Tier (machine token) | Prior runs (in ledger at gate time) | Meaning |
|---|---|---|
| **`no-trend`** | 0 | first run — no earlier point to compare against |
| **`trend`** | ≥1 | this run + ≥1 prior = a 2-point trend |

*(So the trend-dependent outputs first unlock on the **2nd** run — its 1 prior run + itself = 2 points. This is the "unlock at run 2" the bootstrap narrative in Section C refers to.)*

> **The two axes are orthogonal.** A first-ever run can have Axis 1 = `sufficient` (10 anchored signals) but Axis 2 = `no-trend` (0 prior runs). They gate *different* things (Section C) — do not collapse them into one `shallow`.

> **The five tier values are MACHINE TOKENS** — `none` / `shallow` / `sufficient` and `no-trend` / `trend`, ASCII, never localized, exactly like the `RESULT` keywords and `guild:*` labels in `_handoff.md` Section K. Every consumer (`evolve.md` Phase 1.5, `audit.md` Phase 0, `review.md` Step 5) branches on these strings verbatim, so they must read the same on an `en`, `ko`, or `ja` repo. **Separate from what the human reads**: the Section D banner, evolve's refusal message, audit's finding and review's nudge are human-readable output and are written in `config.language` (Section K) — the tier token is the value the logic tests; the banner is the rendered sentence built from it.

## Section B — How each consumer computes it (cost-appropriate)

- **evolve** — compute **Axis 1 after Phase 1 scans** (the accurate full count, incl. durable git/CI signals — a repo rich in reverts but empty of captured log is **not** `none`). Axis 2 from the ledger (Phase 0). This is the **authoritative** measure.
- **audit** — cheap proxy: `ground-truth.jsonl` line count + ledger runs at Phase 0; **refined only once dimension F actually runs** (a full audit, or `$1=codebase`) by folding in the reverts it surfaces. ⚠ **Not** CI-gaps — neither dimension E (evolution-log/ground-truth friction) nor F (`scan_git` — hotspots/co-change/churn) reads CI data; CI signal is `scan_failures`'s job, which `audit.md` never invokes. A scoped run to `harness`/`team`/`knowledge`/`standards`/`evolution` never reaches F, so its proxy stays at the Phase-0 value the whole run. Label it a proxy.
- **review** — cheapest: `ground-truth.jsonl` **deduped** by area/evidence (collapse repeat lines of one theme — same rule as evolve's Axis 1, since it already reads the lines) + the engine signals (one `scan_engine.py` call — local, no network; non-zero exit → 0) + ledger runs. ⚠ A **raw** line count would *over*-count vs evolve's deduped Axis 1 (recurring same-area corrections = many lines, one theme), so the nudge could fire when evolve would still refuse — dedup avoids that. Even so the review nudge is **advisory, not a proceed-guarantee**: evolve's own Phase 1.5 gate is the authority (it re-counts, incl. durable signals, and blocks apply on thin data). review may still under-count durable git/CI signals — that only makes it nudge *less*, which is safe.

**Budget**: one line-count read of the jsonl + one `ledger.py status` call. **Never spawn new scans just to compute the banner** — reuse what the caller already has, or the cheap log+ledger proxy.

Count the captured log cheaply (its own Bash call; absent file → 0):
```bash
cat .claude/guild/memory/ground-truth.jsonl
```
(Read the lines and tally by `kind`; a missing file means 0 captured signals — normal early.)

## Section C — What each consumer does with the tiers

### evolve (GATE — the only consumer that blocks, because it mutates)
- **Axis 1 `none`** → **HARD BLOCK.** Emit the banner, refuse, and point the human to accumulate traces first (in `config.language`, e.g. on a `ko` repo: *"성장시킬 ground-truth가 없습니다 — 먼저 `/gld dev`(또는 `batch`)로 실제 작업 흔적을 쌓으세요."*). Stop (no proposals).
- **Axis 1 `shallow`** → **DRY-RUN ONLY.** `--apply` / the approval gate is **refused** → downgrade to dry-run with the reason; every proposal is stamped **`미검증 후보 — 적용 보류`** (that stamp is human-facing prose — render it in `config.language`). The human sees what is accumulating without acting on thin evidence.
- **Axis 1 `sufficient`** → apply permitted (still per-item HITL — INV1).
- **Axis 2 `no-trend`** (independent of Axis 1) → **skip the trend-dependent outputs**: HR proposals (hire/retire/replace/promote), 360 scorecard *verdicts*, and the 감독자 회고 (B) — these need a time-series. **Low-risk applies still proceed** if Axis 1 `sufficient` (adding a ⑥ fact, a small habit refinement — anchored + reversible). ⭐ *This is what breaks the bootstrap deadlock: a first run can apply low-risk anchored changes → the ledger accrues runs → HR/scorecard unlock at run 2. Gating **all** apply on run≥2 would make run 2 unreachable.*
- **Axis 2 `trend`** → all outputs permitted.

### audit (BANNER — read-only, never blocks)
- Print the banner at the **top** of the report. When an axis is low, surface it as a **finding** (*"evolve는 아직 이릅니다 — 신호 N개·run M회"*) but **continue the full diagnosis** — audit is exactly how the human discovers they are thin and what to do about it. Blocking audit would be self-defeating.

### review (NUDGE — advisory, opt-in)
- **Axis 1 `sufficient`** → at Step 5 (recap), nudge (in `config.language`, e.g. on a `ko` repo): *"이번 PR까지 신호가 충분히 쌓였습니다 (교정 N·run M) — `/gld evolve`로 조직을 성장시킬 적기입니다."*
- **Axis 1 `none`/`shallow`** → **SILENT** (no evolve nudge). Nagging "아직 부족" every review is noise; the audit banner already covers the accumulation question.
- **Cooldown (nudge once per evolve cycle)** → the `sufficient` state persists across many reviews, so even at `sufficient` **suppress** the nudge if it already fired this cycle with no new material since. Gate on a **single repo-global** entry in `.claude/guild/memory/review-nudge-state.json` — `{"count": <deduped count at last nudge>, "runs": <ledger run count at last nudge>}` (gitignored working tier). ⚠ **Do not key this by PR number.** An earlier version of this doc did, reasoning that two `/gld review` runs on **different** PRs could race on the same file — that race is real, but PR-keying was the wrong fix for it: "once per evolve cycle" is a repo-global concept (only one evolve cycle is ever in flight at a time), while the common workflow is **one PR per issue** — so nearly every `/gld review` targets a brand-new PR number that, by definition, has no prior state under its own key. The cooldown's "first time" condition then fires on almost every review regardless of whether a genuinely new cycle occurred, which reproduces the exact naggy behavior this cooldown exists to prevent (observed in practice: a nudge on every single issue). The concurrent-write race a global key reintroduces is **accepted, not solved** (best-effort, no file lock — same low-stakes tradeoff this doc set already makes elsewhere: worst case is one missed or double-fired advisory nudge, which self-heals on the next review). Re-fire only when an evolve ran (`runs` advanced → new cycle) or the deduped count grew past the last nudge. Mechanics + Bash: `review.md` Step 5. (audit's banner has no cooldown — it *always* prints its read-only state; only review's actionable nudge needs the throttle.)

## Section D — Banner format (config.language, top of output, ≤3 lines)

The banner is the **rendered** view of the tiers, not the tiers themselves: its **labels and prose are written in `config.language`** (the skeleton below is the `ko` rendering), while the **tier token it prints** (`none|shallow|sufficient`, `no-trend|trend`) and the counts stay ASCII, so a reader — human or tooling — can recover the branch value from the banner regardless of repo language.
```
📊 데이터 충분도: <none|shallow|sufficient> · 추세: <no-trend|trend>
   · 신호 <N> (captured 교정<a>·verify-gap<b>·stagnation<c> + durable<e> + engine<f>) · run 이력 <M>회
   · 영향: <gated actions — e.g. "--apply 거부(dry-run) · HR·성적표·감독자회고 skip">
```
Machine tokens (tier tokens, counts, flags) stay ASCII; prose in `config.language`. **Breakdown = what actually feeds the count**: `교정`/`verify-gap`/`stagnation` are the captured `ground-truth.jsonl` kinds (`_stagnation.md` Section C); `durable<e>` is the git/CI signals folded into evolve's N (reverts, CI-failure patterns — Section B). `engine<f>` is the engine signals (Section A — after the merge with the captured log). `N = a + b + c + e + f`. **Not shown as auto-buckets**: `revert` (a durable signal, counted under `durable`, never a captured jsonl kind) and `수용위험`/accepted-risk (its home is the human-edited `gates/dismissed.md` registry — `_signals.md` Section D — not the auto-captured log; the `--kind accepted-risk` capture path is unwired at the spine, so it never actually contributes to N today). review's cheap proxy shows only `captured` and `engine` (no `durable` term — it doesn't scan git or CI).

## Hard rules
- **Count only ANCHORED signals** (`_signals.md` Section B) — exclude AI self-reviews (back-patting guard).
- **Only evolve blocks** (it mutates). audit never blocks (read-only diagnosis); review only nudges (advisory).
- **The two axes gate different things** — Axis 1 gates *whether to grow at all*; Axis 2 gates only the *trend-dependent* outputs. Never gate all apply on run history (deadlock).
- **Never trigger new scans** just for the banner — reuse the caller's data or the cheap log+ledger proxy.
- **The tier values are machine tokens** — always `none`/`shallow`/`sufficient` and `no-trend`/`trend`, ASCII, in every repo language (`_handoff.md` Section K). Never branch on a translated label; translate only the banner/message that carries the token.
- **Sufficiency relaxes the gate; it does not remove the guarantees** — even at `sufficient`, apply is still per-item human-approved (INV1) and reversible (INV3).
- Thresholds are **conservative defaults**; a `/gld config` knob may tune them later (not now).
