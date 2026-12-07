# SCAN: corrections (evolve P1 — the strongest signal reader)

**Read-only human-correction reader for `/gld evolve` Phase 1.** One of evolve's sub-agent scans (`_signals.md` Section E). Corrections — things a **human** overturned — are the **strongest** evolve signal ("사람이 되돌린 것 = 가장 강한 신호"). This atom reads the two durable sources the engine does not — closed-unmerged PRs and reverts — and **anchors every one to real ground truth** (Section B). The ground-truth log's entries are **not** read here any more: `engine.py evolve signals` (evolve Phase 1 step 1) gives each with its id and evidence links, without a model. Independently spawnable; returns a compact `>>> RESULT <<<` JSON.

> **Bash**: simple calls only (`_bash_rules.md`). Codebase/log reads via Grep/Glob/Read/git. **Read-only**: no Edit/Write, no git mutations.
> Model: **Sonnet** (anchor judgment — a rejection with no reason ≠ a real correction).

---

## Goal — two correction sources (plus two slim lists for the model-tier scorecard)

| Source | Durability | What |
|---|---|---|
| **PR reject / close** (`gh pr list --state closed`) | durable | PRs closed **unmerged** = rejected work; human review corrections |
| **git revert** (`git log --grep=revert`) | durable | a Guild-authored commit that was reverted (overlaps `scan_git` — P2 dedups by SHA) |

**Auxiliary, not correction sources**: `execute_rejections[]` (step 1 — the only thing this scan still reads from the ground-truth log) and `merged_prs[]` (step 3) feed only evolve's model-tier scorecard (`_model_tiering.md` Section C); the `window-start` input comes from the evolve prompt.

Maps to: ③ habit + ⑥ fact (a correction usually teaches both a habit *and* a fact), **+ gate** when the same correction recurs (fail-to-rule).

---

## ⚠ Ground-truth anchor (hard rule — `_signals.md` Section B)

Every correction MUST be anchored to a **real human action or objective outcome**, never to an agent's opinion:

1. **AI self-review is NOT ground truth.** Kill-gate finding C7: word_app PRs #869–874 "reviews" were all AI self-authored (`viewerDidAuthor=true`, `<!-- sdd:review -->` markers). **When reading PR reviews/comments, exclude self-authored ones** (review/comment author == the acting agent identity, or `viewerDidAuthor==true`). A correction must come from a **human** overturning the work.
2. **"귀찮아서 기각" ≠ "틀려서 기각".** A rejection/close is a strong signal only with a **stated reason**, or a **subsequent real defect** in that area. Record the reason when known; absent a reason, mark `anchored: false` and weight it low (do not drop — surface it as a weak candidate).

---

## Procedure (each step its own read-only Bash call / Read)

1. **Execute rejections** (the model-tier scorecard's slim list — `_model_tiering.md` Section C). The ground-truth log's themes, weights and `surprise` flags are `evolve signals`' now (evolve weighs them in Phase 2); here Read `.claude/guild/memory/ground-truth.jsonl` (Read tool) only for this list:
   - **Also emit `execute_rejections[]`** — one item `{ts, issue, role, kind}` per log line with `stage: execute` and `kind` `correction` or `verify-gap`, nothing else (no summary — this list is joined, not read). ⚠ **Read `.claude/guild/memory/consolidated.jsonl` too, with the same filter** (absent → fine). evolve's consolidation bridge moves an applied item's evidence out of `ground-truth.jsonl` into that file, so the active log alone would hide exactly the loop-backs behind an applied model-tier raise — and Section C's follow-up, which compares the share before and after the raise, would see the "before" deflated and could never call for a revert.
   - **Missing or empty → this is normal, not a failure** (the log is gitignored and only fills once a live run captures something): `execute_rejections: []`, `gt_log_status: "missing"` / `"empty"`, and continue. **Do not block or warn loudly.**

2. **PR rejections** — closed-unmerged PRs (durable human correction):
   ```bash
   gh pr list --state closed --limit 40 --json number,title,mergedAt,closedAt,author,baseRefName
   ```
   A PR with `mergedAt == null` but a `closedAt` = **closed without merging** = rejected/abandoned work. For each, try to recover the **reason** (from the PR's closing comment or title). Anchor per the rule above. *(kill-gate: PR #892 closed for wrong base branch — a human correction of the #893=#891 duplicate.)*
   - ⚠ **Exclude bot-authored closes** (`author.is_bot == true`, e.g. `dependabot`, `renovate`): a bot routinely closes-unmerged its own superseded dependency PRs — that is **automated housekeeping, not a human correction** (observed on real data: ~10 dependabot closed-unmerged PRs would otherwise masquerade as rejections = kill-gate Tier C noise). Drop them or mark `anchored: false`.
   - To exclude AI self-review noise on the *reasons*, if you inspect review threads, drop self-authored reviews (see anchor rule). `gh` unavailable → skip, `pr_rejections: []`, note in `degraded`.

3. **Merged PRs in the window** (for evolve's model-tier scorecard — `_model_tiering.md` Section C). The evolve prompt passes `window-start` (the previous evolve run's commit time, ISO-8601). **None passed** (first run) → skip, `merged_prs: null`. Otherwise (substitute the literal timestamp; the `..*` range form avoids a `>` in the argument):
   ```bash
   gh pr list --state merged --search "merged:<window-start>..*" --limit 200 --json number,mergedAt,headRefName,closingIssuesReferences --jq '[.[] | {pr: .number, mergedAt, branch: (.headRefName // ""), issues: [.closingIssuesReferences[]?.number]}]'
   ```
   Emit `merged_prs[]` as returned. If it returns exactly 200 items, set `merged_prs_truncated: true` — the scorecard must then be skipped, not computed from a partial list. `gh` unavailable → `merged_prs: null` and note it in `degraded`; the scorecard is then skipped, never reported as 0%.

4. **Reverts** — Guild/authored commits that were undone:
   ```bash
   git log --grep=revert -i --oneline -80
   ```
   Report short SHA + subject. Overlaps `scan_git.reverts` — that is expected; **P2 dedups by SHA**. A revert is an anchored correction (count=1 is admissible — impact overrides frequency).

---

## Output

Exactly one `>>> RESULT <<<` line + compact JSON.

```
>>> RESULT <<<
```
```json
{ "scan": "corrections", "findings": {
  "execute_rejections": [ { "ts": "2026-09-30T13:10:25Z", "issue": 893, "role": "tech-lead", "kind": "correction" } ],
  "merged_prs": [ { "pr": 894, "mergedAt": "2026-10-01T09:49:44Z", "branch": "fix/893-token-scope", "issues": [893] } ],
  "merged_prs_truncated": false,
  "pr_rejections": [ { "pr": 892, "reason": "wrong base branch", "anchored": true } ],
  "reverts": [ { "commit": "abc1234", "summary": "Revert \"feat: X\"", "anchored": true } ],
  "gt_log_status": "present",
  "excluded_self_reviews": 6,
  "degraded": false,
  "notes": "PR #892 는 사람이 잘못된 base 로 닫음 — 확신한 작업이 뒤집힘." } }
```
- `gt_log_status`: `present` | `empty` | `missing` — whether the log behind `execute_rejections` exists.
- `excluded_self_reviews`: how many self-authored reviews were dropped (anchor transparency; kill-gate C7).
- `degraded`: true if a durable source (gh) was unreadable.

## Hard rules
- **Anchor everything** to a real human action or objective outcome. **AI self-review ≠ ground truth** — exclude self-authored reviews.
- **A missing ground-truth log is normal** — `execute_rejections: []`; never block.
- **Read-only.** No Edit/Write, no git mutations. Never paste bulk log/diff into RESULT — name the evidence artifact.
- Return exactly one `>>> RESULT <<<` line + JSON.
