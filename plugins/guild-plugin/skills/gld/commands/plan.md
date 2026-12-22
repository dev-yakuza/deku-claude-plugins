# PLAN (intake — decompose a design doc / epic issue into a dev-unit backlog)

**Upstream of the spine.** Guild's spine (`analyze → design → execute → test → qa`) develops **one existing Issue**. `plan` is the step *before* that: it reads a **project/epic-level source** and decomposes it into a **dependency-ordered set of dev-unit GitHub Issues** that the spine then develops. It is the only Guild command that ingests a **file** (or an epic Issue) and *creates many* Issues — the intake that fills the backlog.

`$1` = **a design-doc file path** *or* **an Issue number/URL** (auto-detected). `$2` = `--create` (default = **dry-run**: propose only, create nothing).

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md`. Handoff / owner-repo / labels / parent-child: `<<SKILL_DIR>>/commands/atoms/_handoff.md` (Sections A, F, I). Roles: product-owner + tech-lead personas.
> **Output language**: all human-readable output (proposal, discuss, report) in `config.language` (`_handoff.md` Section K). Machine tokens / `file:line` / `#N` stay ASCII.

> **This is a MULTI-TURN, attended flow** (Phase 2 discuss). It runs in the **main session** — decomposing a backlog is a high-judgment decision the human refines before anything is created.

> **`plan` vs design's multi-PR split** — both produce parent/child Issues, but differ in intent/timing: `plan` (issue mode) is the *deliberate, upfront* decomposition of an epic into its backlog (before dev); design's split is the *emergent* one discovered while designing one Issue. Both used to converge on `dev` Phase 2b orchestration; that is not in this edition — epics are not supported yet, so the children are developed one by one (`/gld dev <child>`) and `dev` refuses the parent (`unsupported-epic`). `plan` decomposes only to **dev-unit grain**, so its children are leaves design won't re-split.

---

## Phase 0 — Preflight & mode detection

1. **Guild initialized?** `ls .claude/guild/harness.json` — absent → `FAIL: Guild not initialized (run /gld init first)`. `plan` needs the config, the product-owner/tech-lead role defs, and `docs/standards/charter.md` (value-alignment).
2. **Resolve owner/repo** once (`_handoff.md` Section F).
3. **Detect mode** (its own Bash call — inspect `$1`): a bare integer or a URL containing `/issues/` → **issue mode**; otherwise → **file mode**.
4. **Load the source + context**:
   - **file mode**: Read the file at `$1` (the design doc). Absent/unreadable → `FAIL: design doc not found at $1`. Also read `CLAUDE.md` + `docs/standards/` (charter/architecture/conventions) for the decomposition's grounding.
   - **issue mode**: `gh issue view $1 --json state,url,labels,body` — validate it is an Issue, not a PR (`/pull/` in URL → `FAIL`). Its body is the source. **Leaf guard**: if the Issue's labels include `guild:child`, refuse — a child cannot be planned/re-split → `NEEDS_HUMAN: #$1 is a child issue — re-scope its parent instead`. **Stage-label guard**: if `$1` already carries a spine stage label (`guild:analyze`/`design`/`execute`/`test`/`qa`/`done`) — e.g. someone ran `/gld dev #$1` directly on what turns out to be an epic-sized Issue — surface this to the human before proceeding (*"이 이슈는 이미 `guild:<stage>` 단계입니다 — 지금 분해하면 Phase 3에서 `guild:children`이 함께 붙어 두 라벨이 공존하게 됩니다(`_handoff.md`: parent는 절대 스테이지 라벨과 `guild:children`을 동시에 가지면 안 됨). 계속할까요?"*), and if they confirm, **remove that stage label** (and `guild:needs-human` too, if present — same rule as every stage transition, `_handoff.md` Section A) before Phase 3 adds `guild:children` (do not leave either behind). Read `CLAUDE.md` + `docs/standards/` too.
5. **Idempotency check**:
   - **file mode**: look for an existing manifest `docs/specs/PLAN-<doc-slug>.md`. Present → this doc was already planned; re-derive the created set and offer to add **only new** issues (do not duplicate).
   - **issue mode**: whether or not `#$1` already has the `guild:children` label, first re-derive the actual child set from the Section I discovery query (`gh issue list --label guild:child ... --jq '... test("Parent Issue: #<parent>...")'`, `_handoff.md` Section I) rather than trusting the `<!-- guild:children:output -->` comment alone — the comment is posted last (Phase 3), so it may be stale or absent if a prior run was interrupted after creating some children but before posting it or relabeling the parent. Non-empty result → already planned (fully or partially); offer to add only children still missing from that query's result, then apply whichever of the label/roster is still missing (Phase 3). Empty result (regardless of the label) → nothing created yet; proceed to Phase 1 normally. A `<!-- guild:plan:no-split -->` comment on `#$1` (Phase 3 "나누지 않음") → this Issue was already judged one dev unit: show its reason and ask whether to keep that decision (stop, `OK: not split — already decided`) or plan it again (Phase 1, and the new decision is posted as a new comment).

## Phase 1 — Decompose (product-owner ∥ tech-lead, parallel)

As the leader, spawn BOTH role sub-agents in one message (independent, concurrent):

**If Phase 0's idempotency check found existing items** (a file-mode manifest, or issue-mode children from the discovery query), append the same note to **both** prompts below: <the existing set — for file mode, the manifest's issue list (`#<n>` · title · scope); for issue mode, the discovered children's number/title/body>. These are ALREADY COMMITTED (real GitHub Issues) — do NOT redecide/reorder/resize/rename them. Treat them as fixed and decompose/order ONLY the remaining work needed to complete the same backlog, consistent with what already exists. If the existing items don't make sense on reflection, that's a real conflict — return `BLOCKED: existing backlog items conflict with — <reason>` instead of silently redeciding differently. (Same fix pattern as `design.md` Step 1's tech-lead prompt for a resumed multi-PR split — this file had the identical gap: Phase 1 used to always redecompose from scratch even when Phase 0 had already found a partial prior run, risking duplicate/inconsistent re-creation in Phase 3.)

**Product Owner** (value slicing):
- `subagent_type`: `general-purpose`, `model`: the role file's `model:` frontmatter (`_model_tiering.md` Section 0 — `sonnet` when absent), `description`: `product-owner plan`
- `prompt`:
  > Adopt the persona in `.claude/agents/product-owner.md`. Decompose the following source into a backlog of **vertically-sliced, independently-deliverable dev-unit issues**, each aligned to user value against `docs/standards/charter.md`. SOURCE: <the doc contents (file mode) OR the Issue #$1 body (issue mode)>. For each proposed issue produce: a concise **title**, **scope** (what + why, not how), **acceptance criteria** (verifiable), a **priority**, and **non-goals**. Right-size each to a **single dev unit** (one analyze→…→qa pass) — split a too-large feature, merge trivial ones. Group issues under **epics/areas**. **When the whole source already is one dev unit, do not split it**: write a single issue whose scope is the source and, first in the file, a line `NO-SPLIT: <why — one user value, its AC fit one pass, nothing to deliver separately>`; splitting a small Issue only adds hand-offs and an epic to close. Write the result as a FILE to `docs/specs/plan-<slug>/po.md` (do not paste it back).
  > <!-- guild:bodies-contract -->
  > **Issue bodies stay in tool output.** Never save bodies — or anything cut from them — to a file you name (your own artifact, written as the prompt says, is not such a file): no `>`/`>>`/`tee` on a read, no `/tmp/…`, nothing under the repo (a fixed name in a shared directory can be read or replaced by any process). Run a read command you are given **exactly as given** — add no `--jq` slice, `.[0:N]`, `head`, `cut` or filter; when the tool moves a long output to a file, that file is the tool's: Read it to the end with `offset`/`limit`. Edit your own artifact with the Edit or Write tool, never `sed -i` (macOS `sed -i` takes the next word as a backup suffix — measured: an edit that silently did nothing).
  > <!-- /guild:bodies-contract -->
  > <!-- guild:result-contract -->
  > Return EXACTLY one status line, preceded by a `>>> RESULT <<<` sentinel on its own line. Anything before the sentinel is ignored. Status is one of `DONE` / `DONE_WITH_CONCERNS: <one-line>` / `BLOCKED: <one-line>` / `NEEDS_CONTEXT: <one-line>` / `FAIL: <reason>`. **Artifacts are passed as files, not pasted** — write to the working tree or `docs/specs/<issue>/` and name the path in the RESULT line; never inline an artifact body into it.
  > <!-- /guild:result-contract -->

**Tech Lead** (dependency order + sizing):
- `subagent_type`: `general-purpose`, `model`: the role file's `model:` frontmatter (`_model_tiering.md` Section 0 — `sonnet` when absent), `description`: `tech-lead plan`
- `prompt`:
  > Adopt the persona in `.claude/agents/tech-lead.md`. From the same SOURCE (below) and `docs/standards/architecture.md`, produce a **dependency ordering** of the work: **foundations first** (data model / schema / core state / shared modules) before the features that depend on them. Flag each **foundational** issue, note **cross-cutting** concerns, and **size** each candidate (single dev-unit ✅, or ⚠ likely to child-split at design). When the whole source is one dev unit (one change set, no foundation another part waits on), write first in the file a line `NO-SPLIT: <why>` instead of inventing an order. Do NOT read the product-owner's output (order independently from the source). Write to a FILE `docs/specs/plan-<slug>/sequence.md`.
  > <!-- guild:bodies-contract -->
  > **Issue bodies stay in tool output.** Never save bodies — or anything cut from them — to a file you name (your own artifact, written as the prompt says, is not such a file): no `>`/`>>`/`tee` on a read, no `/tmp/…`, nothing under the repo (a fixed name in a shared directory can be read or replaced by any process). Run a read command you are given **exactly as given** — add no `--jq` slice, `.[0:N]`, `head`, `cut` or filter; when the tool moves a long output to a file, that file is the tool's: Read it to the end with `offset`/`limit`. Edit your own artifact with the Edit or Write tool, never `sed -i` (macOS `sed -i` takes the next word as a backup suffix — measured: an edit that silently did nothing).
  > <!-- /guild:bodies-contract -->
  > <!-- guild:result-contract -->
  > Return EXACTLY one status line, preceded by a `>>> RESULT <<<` sentinel on its own line. Anything before the sentinel is ignored. Status is one of `DONE` / `DONE_WITH_CONCERNS: <one-line>` / `BLOCKED: <one-line>` / `NEEDS_CONTEXT: <one-line>` / `FAIL: <reason>`. **Artifacts are passed as files, not pasted** — write to the working tree or `docs/specs/<issue>/` and name the path in the RESULT line; never inline an artifact body into it.
  > <!-- /guild:result-contract -->
  > SOURCE: <same as above>.

Collect both RESULTs. As the leader, **arbitrate into one unified proposed issue set**: PO's value slices + AC, ordered/sized by the tech-lead's sequence, foundations first (on a resume, this unified set should already exclude the existing items per the prompts above). Note any disagreement (PO wants a slice the tech-lead says must wait on a foundation → order accordingly).

**나누지 않음 (no split — 1.1.7).** When the unified set is **one** dev unit — both files say `NO-SPLIT`, or the arbitration ends with a single issue — the decision is *not to split*, and it is a decision with a reason, not an empty result. Write the reason in one or two lines from both files (the size the tech-lead gave, the PO's one value, why nothing can be delivered on its own). Only one of the two says `NO-SPLIT` → that is a disagreement like any other: arbitrate it, and say which side you took and why. Issue mode then plans no children; file mode plans one issue.

## Phase 2 — Discuss & refine (attended) + STOP

Present the proposed backlog and **stop for the human**. **On a resume** (Phase 0 found existing items), lead with a one-line note of what already exists (`"#61, #62는 이미 생성됨 — 나머지 <N>개만 새로 만듭니다."`) before the list, so the human isn't confused about why the count looks smaller than expected:
```
<source>를 <K>개 dev-unit 이슈로 분해했습니다 (에픽·의존성 순서):

▎에픽: <area A>
  ① [type] <제목>  — <한 줄 범위>  · AC: <n>개 · <🏗 기초 | 크기⚠ design서 분할 예상>
  ② [type] <제목>  — …  (① 의존)
▎에픽: <area B>
  ③ …

권장 실행 순서: ① → ② → ③ …
이대로 만들까요? (이슈 드롭/병합/재범위/재정렬 요청 가능. `--create` 없이 실행하셨다면 지금은 제안만 — 확정 시 생성합니다.)
```
**나누지 않음** (Phase 1) is presented instead of the list, with its reason, and asks for the same approval:
```
<source>는 나누지 않습니다 — dev-unit 하나입니다.
이유: <한두 줄 — 크기 · AC 수 · 따로 낼 수 있는 부분이 없음>
(issue mode) #<n> 에 `guild:ready` 를 붙이고 이 판단을 댓글로 남길까요? 나눠야 한다면 어떻게 나눌지 말씀해 주세요.
(file mode) 이슈 1개로 만들까요?
```
A human who wants it split says how → back to Phase 1 with that note; the proposal above is then the normal list.

Handle the human's edits (drop / merge / re-scope / reorder / adjust AC) and re-present until they approve. **Do not create anything in dry-run** (no `--create` and no explicit approval). **Unattended** (`GLD_UNATTENDED=1`): creating a backlog is too high-stakes to auto-commit → post the proposal and return `OK PAUSE: needs-human — backlog proposed, awaiting approval` (no creation).

## Phase 3 — Create the backlog (only on `--create` or explicit approval)

**Check which labels actually exist first** (its own Bash call) — `init.md` only ever creates the `guild:*` labels of its P2 §7 block (never `type:*`/`area:*`), and `gh issue create --label <name>` **errors** on a label that doesn't exist in the repo yet (unlike `gh label create`, it does not auto-create one). A fresh `/gld init`'d repo has no `type:*`/`area:*` labels at all, so using them unconditionally below would make every `gh issue create` call in this phase fail outright:
```bash
gh label list --limit 200 --json name --jq '[.[].name]'
```
**`guild:ready` is the way in, not a stage label** (1.5.6 E24): a created Issue carries `guild:ready` — the flow takes an open `guild:ready` Issue (`commands/flow.md`), and `/gld sprint plan` never picks an Issue with a stage label (`guild:analyze`…`guild:qa`, the 0.98.7 spine's), so the `guild:analyze` this phase used to attach kept every planned Issue out of both. The human's approval at Phase 2 (or `--create`) is the decision that makes them ready. `init.md` P2 §7 creates `guild:ready` (1.5.6 G5), but a repository initialized before it may not have it until `/gld update`; when it is absent from the result above, create it first (its own Bash call): `gh label create "guild:ready" --color "5319e7" --description "Guild (gld) ready: the flow may start it" --force`. Never attach a stage label here.

Only attach `--label "type:<...>"` / `--label "area:<...>"` below when that exact label name is present in this result (same guard `init.md`'s own harness-remediation issue creation uses: *"`+ type:refactor/type:chore if those labels exist`"*). When a needed one is missing, either skip attaching it (the issue still gets created, just without that label) or offer to `gh label create` it first if the human wants the taxonomy — but never assume it exists.

Create issues in **dependency order** (temp-file body per `_bash_rules.md`; each `gh issue create` its own Bash call). Label by mode:

- **file mode** — top-level backlog issues:
  ```bash
  gh issue create --title "<title>" --body-file <temp> --label "guild:ready" --label "type:<feature|bug|refactor>" --label "area:<epic>"
  ```
  (Omit the `type:*`/`area:*` labels above per the existence check if they're not in the repo's label set.) Body = scope + acceptance criteria + a `Planned from: <doc path>` line + any `Depends on: #<n>` notes.
- **issue mode** — children under the epic `#$1` (reuses the parent/child model — `_handoff.md` Section I). **Create every child first**, THEN label the parent, THEN post the roster — in that order:
  ```bash
  gh issue create --title "<title>" --body-file <temp> --label "guild:child" --label "type:<...>"
  ```
  (Same `type:*` existence guard as file mode. No `guild:ready` on a child: a child never enters the flow or a sprint alone — its epic runs it.)
  Body = scope + AC + a `Parent Issue: #$1` line. Once every child exists, relabel the parent:
  ```bash
  gh issue edit $1 --add-label "guild:children" --add-label "guild:ready"
  ```
  (`guild:ready` puts the epic in the flow as one item — run while the switch `features.epics` is on, skipped `unsupported-epic` while it is off.)
  Ordering matters in both directions. Relabeling only after posting the roster (an earlier version of this doc did that) leaves a race window where a concurrent `/gld resume $1`/`/gld dev $1` still sees the epic's plain issue state and fails to route into child orchestration. But relabeling *before any child is created* is also wrong (a version of this fix briefly tried that): an interruption between the relabel and the first `gh issue create` leaves the parent labeled `guild:children` with **zero** children, and `dev.md` Phase 2b's discovery step treats that as an unrecoverable state-inconsistency `FAIL` rather than waiting — worse than the race being fixed. Relabeling **after every child exists but before the roster** gets the benefit without that risk — the label is never set while the child count is provably zero.

**나누지 않음** (Phase 1 decision, approved at Phase 2):
- **issue mode** — no child is created and `guild:children` is not added. `#$1` itself is the dev unit: `gh issue edit $1 --add-label "guild:ready"` (the label check above applies), then post the decision on it (temp file, its own call):
  ```
  <!-- guild:plan:no-split -->
  나누지 않음 — <이유, Phase 1 의 한두 줄>
  판단: product-owner · tech-lead (`docs/specs/plan-<slug>/po.md`, `sequence.md`) · 승인: <사람 | --create>
  <!-- /guild:plan:no-split -->
  ```
  The comment is what a later `/gld plan #$1` reads (Phase 0) and what a human reads when asking why a large-looking Issue went in as one. ⚠ Verify the label landed (`gh issue view $1 --json labels`) — a missing `guild:ready` leaves the Issue out of the flow with nothing saying so.
- **file mode** — the one issue is created as below (`guild:ready`), and the manifest's first line is `나누지 않음 — <이유>`.

**Record the manifest (idempotency + humans):**
- **file mode**: write `docs/specs/PLAN-<doc-slug>.md` — the created issues (`#<n>` · epic · title · one-line scope · order · depends-on). Committed with the work.
- **issue mode**: post the roster on the parent under `<!-- guild:children:output -->` … `<!-- /guild:children:output -->` (one row per child) — the label was already set above, right after the last child was created. With the repository switch `features.epics` on, `/gld dev $1` runs the children in their order and closes the parent after its integration check; off, develop the children one by one (`/gld dev <child>`) — `/gld dev $1` refuses the parent (`unsupported-epic`) and a human closes it when its children are done.

## Phase 4 — Return + next steps

- **dry-run** (no `--create`): present the proposed set + *"확정하려면 `--create`로 다시 실행하세요."* Return `OK: proposed N issues (dry-run)`.
- **나누지 않음**: report the decision and its reason, then — issue mode: *"#$1 을 나누지 않고 `guild:ready` 를 붙였습니다 (이유: …). flow 가 돌고 있으면 집고, 아니면 `/gld dev #$1`."*; file mode: as **created** below with its one issue. Return `OK: not split — <이유 한 줄>` (dry-run: `OK: not split (dry-run) — <이유 한 줄>`, nothing created or labelled).
- **created**: report the created issues (#s, titles, order) + the next command:
  - **file mode** → *"모두 `guild:ready` 입니다 — flow 가 돌고 있으면 의존성 순서대로 집습니다. 아니면 `/gld sprint run <이슈,이슈>`로 무인 개발하거나, 순서대로 `/gld dev <첫 이슈>`부터 시작하세요."*
  - **issue mode** → *"저장소 설정 `features.epics` 가 켜져 있으면 `/gld dev #$1` 이 자식을 의존성 순서대로 돌리고, 모두 머지되면 통합 점검 뒤 부모를 닫습니다. 꺼져 있으면 자식을 의존성 순서대로 하나씩 `/gld dev <자식>` 으로 개발하세요 (부모 `/gld dev #$1` 은 `unsupported-epic` 으로 거부됩니다)."*

Returns: `OK: created N issues` · `OK: proposed N issues (dry-run)` · `OK: not split — <reason>` · `NEEDS_HUMAN: <...>` · `FAIL: <reason>`.

## Hard rules
- **Default dry-run.** Issues are created **only** with `--create` or an explicit human approval at Phase 2 — creating GitHub Issues is an outward, hard-to-reverse action (INV1).
- **`plan` proposes/creates Issues only** — it does **not** design or implement. It stops at a filled backlog of `guild:ready` Issues; the engine (`/gld dev`, the flow, a sprint) takes over. It never attaches a stage label (Phase 3).
- **Decompose to dev-unit grain** — each issue is one bounded spine pass. A source that already is one unit is **not split** (Phase 1 나누지 않음) — the decision and its reason are recorded, never an empty result. Issue-mode children are **leaves** (design won't re-split them; the leaf guard holds).
- **Idempotent** — a re-run detects the manifest (file mode) or `guild:children` (issue mode) and adds only new issues, never duplicates.
- All Bash per `_bash_rules.md`; every issue body via a temp file + `--body-file` (never inline multi-line `--body`).
