# ATOM — Shared contract (roles, unattended mode, language, tiers, loops)

**Not a stage.** Ported from Guild `_handoff.md` (C, H, K), `_model_tiering.md`,
`_stagnation.md`, adapted to articles.

## A. Tooling

- `HRD` below means `python3 .claude/herald/scripts/hrd.py`. Run each call as its own Bash
  call; it prints JSON on success and exits non-zero with a reason on a failed precondition —
  **stop and report the reason, never work around it**.
- One shell command per Bash call. No `&&` chains around state changes. Long text for GitHub
  goes through a temp file and `--body-file`.
- Read files with the Read tool, not `cat`.
- Paths: config `.claude/herald/config.json` · editorial `docs/editorial/` · work
  `.claude/herald/work/<topic-id>/` · roles `.claude/agents/`.

## B. Role handoff (status enum + RESULT line)

A spawned role returns files plus exactly one status line after a sentinel.

<!-- herald:result-contract -->
Return EXACTLY one status line, preceded by a `>>> RESULT <<<` sentinel on its own line. Anything before the sentinel is ignored. Status is one of `DONE` / `DONE_WITH_CONCERNS: <one-line>` / `BLOCKED: <one-line>` / `NEEDS_CONTEXT: <one-line>` / `FAIL: <reason>`. Artifacts are passed as files, not pasted — write them where your task says and name the path in the RESULT line.
<!-- /herald:result-contract -->

The block above is canonical; every spawn prompt carries a byte-identical copy (checked by
`tests/structure_test.sh`). Malformed reply (no sentinel, two sentinels, or a non-enum status):
re-invoke once naming the violation; still malformed → attended: stop and tell the human;
unattended: hold `needs-human`. Never infer a verdict from prose.

| Status | Leader action |
|---|---|
| `DONE` | `HRD stage pass`, next stage |
| `DONE_WITH_CONCERNS` | record the concern in the stage artifact and the PR body; proceed |
| `BLOCKED` | brief/research: hold with that stage's reason (a research fix: `needs-human`, branch kept); the illustrator's `BLOCKED: NEEDS_HUMAN <e> <code> <image URL> <page URL>` in an attended run: `atoms/_images.md` §2b (ask the human, no stop); others: stop (attended) / `needs-human` (unattended) |
| `NEEDS_CONTEXT` | supply the missing file from the stage's read list and re-invoke once |
| `FAIL` | stop; report |

**Spawning a role**: Agent tool with `subagent_type` = the role's agent name (from
`.claude/agents/<role>.md`); if that agent type is unavailable, `general-purpose` with
"Adopt the persona in `.claude/agents/<role>.md`." The prompt contains: the task, the stage's
**read list** (paths only — nothing else; read lists are the whole input), the output
paths, the result-contract block, and the language line (§D). Default model = the role
file's `model:`; a genuine retry raises one tier (§E).
**Every** spawn Herald makes — roles, the external auditor, review and evolve reviewers — sets the
Agent `description` to `Herald: <role> — <task>` (e.g. `Herald: fact-checker — remap`, `Herald:
translator — ja`, `Herald: auditor — round 2`, `Herald: evolve-panel — degradation`). The
sub-agent never sees the description; `measure.py --detail` reads it to split costs by task. Never
put it in the prompt.

## C. Unattended mode (`HRD_UNATTENDED=1`, set by the batch runner)

Detect once per command: `printenv HRD_UNATTENDED` → `1` = unattended. The editor-in-chief
(main session) stands in for the human at in-flow gates; the human's authority is deferred to
`ship` (PR review), never removed.

| Gate | Attended | Unattended |
|---|---|---|
| brief approval | ask the human | approve if it meets the charter and category guide; record `kind: routine` |
| ambiguity (topic intent, angle) | ask | low/medium stakes: pick the charter-aligned reading, record `kind: assumption`; high/unsure: hold `needs-human` with cause `ambiguity:` |
| cannibalization conflict | ask | hold `cannibalization` (never guess) |
| auditor `MAJOR` | may dismiss with a recorded reason | may dismiss with a recorded reason (`kind: dismissal`) |
| auditor `MAJOR` on a recheck round (`_stages.md` § critique 3) | `new` → defer to the PR (`kind: deferral`); `unfixed`/`regression` → fix (last round: any `MAJOR` → defer) | same |
| auditor `BLOCKER` | dismiss only after the human confirms | **never dismiss** — fix or hold `needs-human` (`defect:`) |
| verify gap, nothing contradicted, 1–3 unsupported (`_stages.md` § verify) | ask: trim / loop back / hold | trim (delete, map or narrow; code-checked; up to 3 per article), then loop back |
| stagnation / loop cap / budget | stop and report (budget: warn only) | hold `stagnation` / `budget` |
| screenshots still to take (`atoms/_screenshots.md` §2), external images to confirm (`atoms/_images.md` §2) | show the capture guide / image list and wait | hold `screenshots` (in-session auto too — no question; a `--ship` run first lets a fresh agent review stand in, `atoms/_images.md` §2a) |

**Decision log**: every judgment between brief and critique goes into
`work/<id>/critique.json` → `decision_log: [{"kind", "note"}]` with `kind ∈ {routine,
dismissal, assumption, deferral, human, agent}` (`human`: a human's decision on a last-round BLOCKER,
with its `id` — `atoms/_stages.md` § critique 3; `agent`: a place a `--ship` run's agent review
left out, `image:<id>` — no exclusion reason, listed in the PR body and the ship report). verify and publish make no judgments — they
only hold — except the trims (§F), recorded in `state.json` `trims` and excluding the PR from
auto publish as `trimmed` (a narrowing also as `narrowed`), the alt fixes (0.24.1, `state.json`
`alt_fixes`: critique's verdict carried to a rewritten alt) as `alt-fixed`, and the fact-checker's framings (`verify.json` `framings`: sentences
treated as the article's own example), excluding it as `framed`. All are accepted by
`--consent`.
`dismissal`, `assumption` and `deferral` exclude a PR from auto publish. The PR body repeats the log under
`## Unattended decisions` (`human` entries under `## Human decisions`).

**In-session auto** (the default of `/hrd write <id>` and `/hrd resume <id>`; `--attended`
asks the human at every gate instead): a normal session that asks the human nothing during the
flow. Gates follow the Unattended column above; holds
are recorded the attended way (`atoms/_stages.md` § Holds: `HRD state`, commit, push — no
`HRD result`); stagnation / loop cap / budget hold instead of stopping (budget: the article's
spend since the preflight baseline, `write.md` §0 step 7, over `per_article_usd` at a stage end
→ hold `budget`; a BLOCKER open on the last audit round →
hold `needs-human`); there is no session approval. **Pre-flow questions — exactly these three — are still asked**,
because they come before any work and the run cannot proceed safely without them: foreign
unpushed commits on base (`write.md` §0 step 4), the base merge for an existing branch with
older scripts (`atoms/_stages.md` § Existing branches) and, on `resume`, the decision on a held
topic (for a `screenshots` hold, the question in `atoms/_screenshots.md` §5, asked after the
branch switch). After them the flow asks nothing, except to confirm a human-directed BLOCKER fix; every other
gate follows the Unattended column above. Any other step that would ask (a `newer` version, an unexpected error) stops and reports instead —
it never guesses. Publishing is
the PR, then `/hrd ship` — or `ship --session-auto` right away when `autonomy.publish` is
`auto`, or when the human asked for this article to be published (`write --ship`,
`resume --ship`, `/hrd next`). **`--ship`** (0.20.0) is that request and nothing less: the run
publishes with no human look — a fresh agent review confirms images and automatic screenshots
(`atoms/_images.md` §2a), the exclusions accept screenshots and external images, and the guard
lets the verified merge and the deploy through. The flag's only proof is the checkout lock's mark
(`HRD lock acquire --ship --topic <id>`), so it is added **only when the human wrote it** for this
command (or ran `/hrd next`) — never to get past a hold or a question. Defects still stop the
article at its PR (blocking exclusions, holds, the throttle).

Unattended children never write the base branch: they record their outcome with
`HRD result --topic <id> --status pr-open --pr <n>` or `--status held:<reason> --note "..."`
and stop cleanly (exit 0). The runner records holds.
A spawned role (or this session's own call) that fails on the **Claude API usage limit** — "usage
limit", `rate_limit_error`, a 429 from the Claude API — is not a writing problem: record
`HRD result --topic <id> --status held:needs-human --note "tooling: rate limited: <the error's first
line>"` and stop; the runner waits for the reset and resumes the topic. A 429 from a website
(WebFetch, a source) is not this — handle it as the stage says.

## D. Output language

Human-readable output (every message to the user — progress, questions, summaries, reports —
PR bodies, artifact prose, RESULT summaries) is in `config.language`, although these
instructions are English (SKILL.md "Language"). Machine tokens stay ASCII: status enums, `held:<reason>` values,
`decision_log.kind`, labels (`herald`, `herald:reverted`, ...), markers, paths, JSON keys, the
`--note` prefixes code reads (`tooling:`, `human:`, `ambiguity:`, `defect:`), any note starting
`tooling: herald version mismatch` (the whole note stays English), the CLI values (`--state`,
`--reason`, `--cause`, `--theme`) and the enum values in `critique.json`/`verify.json`
(`verdict`, `severity`, `tag`, `outcome`) — translate only the free text after a prefix. Commit
messages keep their English templates (free text in them in English too); a PR title is the
article title, in `config.language`.
**Article language** is separate: the article and the
writer's and researcher's artifacts about it are in the source language
(`translations.source`, else `config.language`); a translator writes its translation and
`claims-map.<lang>.json` in its target language. Their spawn prompts name that language in the
closing line instead of `config.language` for the article text.
Every spawn prompt ends with: "Write all human-readable output in `<language>`; keep machine
tokens, code, paths and markers in English." Unattended runs add, immediately before it:
"Unattended: write free narration (before the `>>> RESULT <<<` sentinel) in ASCII English."

## E. Model tiers (Guild `_model_tiering.md`)

- haiku: mechanical work (none of the roles by default). sonnet: every role and the auditor.
  opus: a genuine retry's rewriting role (loopback 2+), evolve's adversarial panel.
- Role default = `model:` in its file (repo-owned). The retry bump applies to that one
  re-invocation; `HRD loopback` returns `escalate_tier` and records the `escalation` signal
  itself (loopbacks 2 and 3, and the accuracy reserve; never for `--human`, never otherwise past the cap).
- The editor-in-chief is the main session: the user's model in interactive runs (attended or
  in-session auto),
  `config.models.batch_main` in batch children. Never proposed for change.

## F. Loops and stagnation

- critique, verify and research loopbacks share **3 per article** (`HRD loopback --topic <id> --cause …`
  returns `exhausted`). Human-requested revisions and `ship` delta research use `--human` / are not
  counted.
- **Accuracy reserve**: once the 3 are spent, one more counted loopback per article is kept for
  a fact the article got wrong — `--cause verify` while the current `verify.json` has a
  contradicted sentence, or `--cause research`; checked in code (`accuracy_reserve` in the
  output and in `state.json`). Readability and audit findings never reach it, so polishing
  never leaves a wrong fact without a fix.
- **Research fix** (`_stages.md` § verify): when the fact-checker finds that a claim in
  `research.md` itself is wrong (`verify.json` `research_suspects`), the loopback is `--cause
  research --claims C9,…` — the researcher rechecks those claims at their source and corrects
  them in place, then draft, critique and verify run again. Counted like any loopback (it
  records `research-error`); `--cause verify` and the trim refuse while suspects are listed,
  since rewriting from a wrong claim cannot fix it.
- **Alt fix** (0.24.1, `_stages.md` § verify): a verify gap that is only alts (`images.unsupported`
  entries `"alt": true`, nothing else) goes back with `HRD loopback --cause alt` — never counted,
  at most 2 per article, never twice for one verify result, not in translated topics; the
  illustrator alone rewrites those alts (or adds the claims that back them), code checks nothing
  else changed, critique's verdict carries over and verify judges the alts again. Past the cap or
  refused: `--cause verify`.
- External-auditor rounds are capped separately at **3 per article**, human-requested
  revisions included (`HRD audit-round` counts them; round 1 full, then recheck, then skip).
  A fresh auditor always finds something new, so later rounds block only on BLOCKERs, unfixed
  findings and regressions; the rest goes to the human at ship.
- **Trim** (`_stages.md` § verify): a verify gap of 1–3 unsupported texts with nothing
  contradicted is first repaired by deleting them (or mapping them to an existing claim, dropping
  only a parenthetical aside the fact-checker named, or narrowing a sentence — deleting whole words
  inside it) — up to 3 per article (an aborted or reverted one counts), never counted as a
  loopback, checked in code (`HRD trim`), before a loopback and after the 3 are spent alike;
  `trim --begin` decides eligibility. The agents settle it among themselves this way instead of
  holding; accepting an unsupported sentence as true is never theirs to decide. A full re-verify
  judges each narrowing before → after; one judged contradicted is reverted (`HRD trim --revert`).
- **Reader pass** (`_stages.md` § critique 2): readability problems alone send an article back
  in one round only — one of the 3 counted loopbacks (`HRD loopback --cause revise` reads the
  editor's `reader.json` and sets state `reader_revise`); after that, or once only the last
  loopback is left (kept for accuracy and audit findings), they are reader notes for the human, so readability never spends more than that one
  loopback and never holds an article (unless an editor ignores that and returns a REVISE on
  readability alone — its verdict stands and costs a loopback).
- **Stagnation guard**: if a loopback's reason repeats the previous one (same weakness or the
  same unsupported sentence), do not loop again — hold `stagnation` (attended: stop and show
  both rounds). For a verify gap this guard and the exhaustion hold apply only when no trim is
  eligible (`trim --begin` refuses) or this gap's trim was aborted or reverted.

## G. Signals

**Recorded by `HRD` itself** where the event happens — never call `HRD signal` for these:
- `gate-failure` — `stage pass` refuses on the gate, or the pre-editor `HRD gate --record` fails.
- `revise-weakness` / `audit-finding` / `verify-gap` / `research-error` — `HRD loopback --cause
  revise|audit|verify|research`; `verify-gap` also for `--cause translation` (data `cause:
  translation`, `langs`). `alt-fix` — `HRD loopback --cause alt` (0.24.1; data `ids`, `alt_fix`; a
  gate failure during that draft carries `alt_fix` too). A translation gate refusal records `gate-failure` with `stage:
  translation` and `lang`.
- `dismissal` — from `critique.json` `decision_log`, on `stage pass --stage critique` and on
  `loopback --cause audit`; a dismissal's `grounds` (research claims, 0.22.0) also counts it on the
  secondary axis `dismissal:grounded-unseen` — it stays a `dismissal`.
- `hold` — `HRD state --state held` (the batch runner records its own), except holds a human's
  change caused (`verify-after-human-edit`, `reverted`), `screenshots` (a wait for a human's
  files) and holds whose note starts with
  `tooling:` (environment) or `human:` (a human's choice): not writing problems.
- `ship-decline` — `HRD state --state declined`.
- `social-gate-failure` — `HRD social check --record` (a draft's last check, one per theme), `social-reject`
  — `HRD social close --reject-all`, `social-final` — `HRD social final` (only when the uploaded text
  differs; a change of ≤ 10% of the characters is baseline). `topic_id` `social:<sns>:<YYYYMMDD>`,
  `data.theme` from `tone|length|format|persona|hashtags|disclosure|fact|other`.
- `escalation` (loopbacks 2 and 3, and the accuracy reserve), `incomplete` (a batch child that ended without a result;
  the runner) and `out-of-scope-finding` (0.22.0: an out-of-scope MAJOR of a refresh, with the
  dismissals — it may be recorded before `stage pass` checked its quote) — context: listed for
  evolve, never counted by the nudge.

**Recorded with `HRD signal --kind <kind> --topic <id> --data '<json>'`** (they need a judgment
or a diff only the session has): `session-edit-request` (write approval edits), `human-edit`
(ship), `review-finding` (review) and `social-edit-request` (a human's change to a social draft:
`--topic <prepare's signal_topic>`, data `theme`, `request`, `run`, `draft`). With translations, `human-edit` is one signal per changed
file of the bundle, with `"lang"` in its data.

Signals are local (gitignored) and feed `evolve`. `HRD evolve-readiness` counts the unconsumed
ones deterministically: identical records once; malformed records and unreviewed human edits
excluded; baseline records (reviewed edits of ≤ 2 lines, clean reviews) listed for exemplars,
never counted; `tier` none | watching | sufficient — sufficient at ≥ 3 signals of one theme
(the kind, split by `theme` for REVISE and auditor findings and by reason for holds) from
≥ 2 topics, including one no completed evolve scan has seen. The same count drives evolve's
starting point, the `ship`
report nudge and the `status` line. Only a decided evolve proposal consumes signals
(`HRD evolve-mark --consume`), and only a human's decision in an evolve run retires them
(`HRD evolve-mark --retire`, 0.22.0 — `--unretire` puts them back).
