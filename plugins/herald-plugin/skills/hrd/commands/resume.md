# RESUME — continue a stopped article (`/hrd resume <topic-id> [--attended] [--ship]`)

Continues from `state.json.stage` on the topic's local herald branch. Works for interrupted
runs and for preserved holds (`needs-human`, `stagnation`, `budget`).

1. `printenv HRD_UNATTENDED`; `printenv HRD_RESUME_LIMITED`; `HRD lock acquire --cmd resume` — with
   `--attended`: `--attended --topic <id>` (0.24.1, `atoms/_images.md` §2b); with
   `--ship`: `--ship --topic <id>` (plus `--attended` when given; only when the human wrote `--ship`,
   as `write.md` says) — keep the token; `HRD lock release --cmd resume --token <t>` on every exit path.
2. `HRD status` → find the topic. Derived state must be `in-progress` (local branch) or a
   stored `held:needs-human|stagnation|budget|screenshots` with a preserved branch. Anything else: explain
   (`pr-pending` → `/hrd ship`; `queued` → `/hrd write`; cleaned holds → `/hrd status
   --requeue`) and stop.
3. A `screenshots` hold: no question here — after step 4, `atoms/_screenshots.md` §5.
   Other preserved holds: show the human why it stopped (last `critique.md`/`verify.md`, the hold
   note, and whether the one reader-pass send-back is used — `state.json` `reader_revise`, with the last
   `reader.json`) and ask how to proceed — for an `open` BLOCKER (any round), dismiss or fix as in
   `atoms/_stages.md` § critique 3, a fix always under `HRD loopback --human` (a screenshot to take
   again: `HRD loopback --human --retake <ids> --retake-kind privacy|mismatch --reason …` —
   `atoms/_screenshots.md` §3); record the
   decision in `critique.json` only after step 4's switch and version check — if step 4 stops,
   nothing is recorded and the next resume asks again (asked in every mode but unattended — a pre-flow question: a hold is resumed by a human's
   decision; after it, the rest runs without questions unless `--attended`). Unattended resume of a held topic is not allowed —
   only the batch runner's one retry of an incomplete child uses `resume`. Exception: with
   `HRD_UNATTENDED=1` and `HRD_RESUME_LIMITED` equal to the `(run <id>)` in the hold's note (a
   `tooling: rate limited …` hold the same batch run recorded when a usage limit cut the topic off),
   continue without questions — there is no human decision to make.
4. A `tr-` id: continue with `translate.md` § C (its steps skip what is done; with this token —
   its acquire nests and keeps the mark). Otherwise
   `git switch herald/<topic-id>--<slug>`; read `.claude/herald/work/<topic-id>/state.json`.
   Then the version check in `atoms/_stages.md` § Existing branches. A trim still `open`
   (interrupted; `state.json` `trims`, or an older state's `trim`) → `HRD trim --topic <id> --abort`
   first (puts back the article critique passed; the trim stays counted). A `done` trim whose
   re-verify has not run (`verify.json` does not evaluate the current article) → run that verify
   first; one whose current re-verify judges a narrowed text `contradicted` → `HRD trim --topic <id>
   --revert` first (`atoms/_stages.md` § verify). A `verify.json` without `verdicts` (made before 0.24.0) → verify runs again (`stage pass`
   refuses it). `stage` `research` with `research_fixes[-1]` `open` (a research
   fix that was held or interrupted) → run the research fix (`atoms/_stages.md` § research). `stage`
   `draft` with `alt_fixes[-1]` `open` and its snapshot `.claude/herald/memory/alt-fix/<id>/` present
   (0.24.1, interrupted) → spawn only the illustrator with the listed ids (`atoms/_stages.md` § verify
   "Alt-only gap"), never the writer.
5. With screenshots recorded, first `HRD shot status --topic <id>`: `resume_at_import` true →
   `atoms/_screenshots.md` §5 (no writer or illustrator: `HRD shot capture`, then `HRD shot
   import`; screens `captured` wait for a human's confirm or demote; a `capture` refusal for a
   template that broke since plan → as `atoms/_screenshots.md` §2 step 3), then on through publish as below.
   Likewise `HRD image status --topic <id>` when `<w>images.json` exists: `resume_at_collect` true →
   no writer or illustrator, continue at `atoms/_images.md` §2 step 3 (render, fetch, scene
   generation — `HRD image generate` takes over the run a hold left going, or receives what it
   finished —, the scene review, OG, then the screenshot steps; external images and scenes under
   `pending.confirm` wait for a human's confirm or reject — in a `--ship` run the agent review of
   `atoms/_images.md` §2a stands in, except for a capture a review already flagged
   (`review:<kind>` in the note): only a human passes that one). A `tooling: limner …` hold resumes
   here too, once the machine is free or can generate — and every such entry first runs `HRD
   image generate --topic <id> --reset-wait` (the wait limit counts from this resume).
   Budget baseline as in `write.md` §0 step 7 (a fresh baseline: resuming is the human's choice
   to spend more). Then: if `stage` is `brief` and `slug` is null, run brief as in `write.md`. Otherwise run from
   `stage` onward through publish exactly as `write.md` §1–§3 (unattended if `HRD_UNATTENDED=1`; else in-session auto by
   default, attended with `--attended`; `--auto` is accepted and means the default; `--ship` as in `write.md` §3) (entry checks catch stale
   artifacts: rerun the stage they name).
6. Unattended: skip this step — the batch runner releases the hold (a child never writes base).
   Otherwise: if the stored state is still the hold this resume lifted (`needs-human`, `stagnation`,
   `budget` or `screenshots` — skip if a `--session-auto` ship published it or set its own
   `verify-after-human-edit` hold, or if it stopped on a version mismatch), clear it once the PR
   exists (an open PR then derives
   `pr-pending`): `git switch <base>`, `HRD state --topic <id> --state queued --note "resumed
   to PR"`, `HRD commit --cmd hold --kind hold -m "chore(herald): resume <id>"
   .claude/herald/topics.json`, `git push origin <base>`.
