# WRITE — one article end to end (`/hrd write <topic-id> [--attended] [--ship]`)

brief → research → draft → critique → translation (topics with translation languages) → verify →
publish (PR). Publishing itself is `/hrd ship`;
`--ship` (also what `/hrd next` runs) ships the PR right away, with no human look at all (§3).
Rules: `atoms/_contract.md`, `atoms/_stages.md`.

`--ship` is the human's consent for this one article: add it **only** when the human wrote it in
this command (or ran `/hrd next`) — never on your own, never to get past a question or a hold.

## 0. Preflight (each its own call)

1. `printenv HRD_UNATTENDED` → mode: `1` = unattended; else `--attended` given = attended
   (asks at every gate, session approval before the PR); else **in-session auto**, the default
   (`atoms/_contract.md` §C — no questions until the PR; `--auto` is accepted and means the
   same).
2. `HRD lock acquire --cmd write` → keep the token (unattended: inherits `HRD_LOCK_TOKEN`); with
   `--attended`: `HRD lock acquire --cmd write --attended --topic <id>` (0.24.1 — the mark a human's
   image file needs, `atoms/_images.md` §2b); with `--ship`: `HRD lock acquire --cmd write --ship
   --topic <id>` (plus `--attended` when given) — the lock then carries the ship mark the image
   confirmations, the exclusions and the guard's merge and deploy pass read (refused unattended). Release with `HRD lock release --token <t>` on every
   exit path below (an inherited batch lock is left to the runner — release is then a no-op;
   releasing ends the mark).
3. `git status --porcelain --untracked-files=no` must be empty; `git switch <base>`;
   `HRD sync` (fetch + merge origin; a conflict stops; unattended: fast-forward only).
4. `HRD ahead` — any `needs_human` commit: attended or in-session auto (a pre-flow question) →
   show it and ask whether to continue;
   unattended → `HRD result --topic <id> --status held:needs-human --note "tooling: base has
   foreign unpushed commits"` and stop.
5. Unpushed commits touching `docs/editorial/` or `.claude/agents/` on base → push them first
   (roles read the harness from the herald branch = `origin/<base>`).
6. `HRD select --topic <id>` must list the topic (queued, no open/merged PR, no local
   branch). An existing local branch means `resume`, not `write`. A `tr-` id (a later
   translation) has no brief or draft: run `translate.md` § C for it instead (same flags, and
   this command's token — its acquire nests and keeps the mark).
7. Budget: `config.budget.per_article_usd` (0 = none). Run `python3
   .claude/herald/scripts/measure.py` now and keep its `total_usd` as the baseline and its
   `session` id (the session may already have spent on other work); at each stage end run
   `measure.py --session <that id>` — the article's cost is its `total_usd` minus the baseline.
   `found: false` (now or later) → tell the user the budget cannot be measured in this run and
   continue without it (never treat it as 0 spent silently). The baseline follows the transcript
   modified last: another Claude Code session working in this repo at the same moment can be
   picked instead — say so if the user mentions one. Attended runs **warn only**; in-session auto holds `budget`
   when it is exceeded (a `resume` takes a fresh baseline: resuming a budget hold is the human's
   choice to spend more); batch enforces it from its own stream.

## 1. Stages

Run brief, research, draft, critique, translation (when `state.json` `translation.langs` is
non-empty), verify in order per `atoms/_stages.md`. After each
`DONE`, tell the user one line (in `config.language`; not unattended).

## 2. Session approval (`--attended` only, before the PR)

Show: title, slug, 5-line summary, audit findings incl. MINOR, dismissals and deferrals, verify
counts, the framings (`verify.json` `framings`: sentences treated as the article's own example)
the reader notes (`reader.json` `notes`) and the research corrections (`state.json` `research_fixes`) if any, the screenshots (as in `ship.md` §4 — `atoms/_screenshots.md` §6), the external images (file, source page, credit, license or quotation, attribution — `atoms/_images.md` §6) and the scene images (file, prompt, AI label) if any, with translations each language's path, title and verify counts (`verify.json` `by_lang`) — the human may open them; no editor or auditor read them —, measured cost so far. Ask: approve / request changes / hold. Each re-run below counts
an audit round (`HRD audit-round`), so after the cap only the editor and verify run again.

- **Request changes**: record it right away — `HRD signal --kind session-edit-request --topic
  <id> --data '{"request": "<verbatim>"}'` (so a later hold or failure cannot lose it) and keep
  the `id` it prints; the writer applies the request (`HRD loopback --topic <id> --human` — not
  counted; a request to change a screenshot adds `--retake <ids> --retake-kind privacy|mismatch
  --reason …`, `atoms/_screenshots.md` §3); if the writer changed the body or `<w>screenshots.json`, or the loopback had `--retake`,
  `HRD shot plan` and, for pending or captured screenshots, `atoms/_screenshots.md` §2 (attended); if the illustrator changed `<w>images.json`, `HRD image plan` and `atoms/_images.md` §2 (attended); `HRD stage pass --stage draft` (runs the gate; on errors the writer fixes them under
  the same `--human` loopback — never `--cause gate` for a human-requested revision); then
  `HRD signal --kind
  session-edit-request --topic <id> --data '{"request_id": "<that id>", "diff_summary": "...",
  "lines_changed": n}'` (joined to its request by the id, counted once); then critique (editor →
  auditor) and verify run again. Loop until approve or hold.
- **Request changes to a translation only**: record the request as above, then `HRD loopback
  --topic <id> --human --lang <l>` (not counted) → the translation stage for that language with
  the request as direction → verify again (no critique: the source did not change).
- **Hold**: hold `needs-human` with `--note "human: <the human's reason>"` (branch preserved; a
  human's choice is not a growth signal).

## 3. Publish

`atoms/_stages.md` § publish (finalize → commit → scope → push → ledger push record → PR).
Report the PR URL (in-session auto: also the decisions it made, any deferred findings,
trimmed sentences and narrowings, framings, reader notes and research corrections) and remind: "publish with `/hrd ship`". If `--ship` was given or
`config.autonomy.publish` is `auto`, instead run `/hrd ship <that PR> --session-auto` (plus
`--consent` with `--ship`) right away, before releasing this command's lock (ship nests on it
with this token): the interactive auto path covers only the PR this session
just created — step 4 (per-PR question) is skipped, the auto-exclusion rules and the daily
throttle apply (ship checks `HRD auto-exclusion` — with `--ship`, `--consent`: asking for
this publish accepts the agents' logged decisions, trims (narrowings included), framings and Herald-made images, so only its
`blocking` list excludes; and since the lock carries the ship mark, also screenshots and external
images (`external-images`), which the agent review confirmed in draft (`atoms/_images.md` §2a) —
never a file in the PR nobody vouched for (`images-unconfirmed`); excluded → stay PR-pending and
say why). Without `--ship` (`autonomy.publish: auto` alone) the guard's merge/deploy confirmations
remain; with it, `ship` §6 writes the pass (`HRD lock ship-pass`) that lets the guard through for
the verified merge and the deploy — nothing is asked. A blocking exclusion, a hold (a screenshot a
human must take, a capture the review flagged) or the throttle still stops it at the PR.

## 4. Unattended specifics

No session approval. On any hold or stop, write `HRD result` and exit 0. Never write the base
branch, never merge, never deploy (the guard denies these).
