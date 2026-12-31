# SPRINT (router)

**Run a sprint: plan what to take, develop it unattended, watch it, close it with a retro.**
A sprint is an *iteration container* — an issue set with a goal, an execution order and a
capacity — not a mode of autonomy. This file only routes; each subcommand is its own file.

`$1` = subcommand · `$2…` = that subcommand's own arguments.

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md`. State/labels: `_handoff.md`.
> Membership · dependency graph · base decision: `<<SKILL_DIR>>/commands/atoms/_sprint_dag.md`.
> **Output language**: all human-readable output in `config.language` (`_handoff.md` Section K).
> Machine tokens (`guild:*` labels, marker names, `state:` values, failure classes) stay ASCII.

---

## Routing

Read `<<SKILL_DIR>>/commands/sprint/$1.md` and execute its instructions, passing `$2, $3, …`
as **that file's** `$1, $2, …` (shift by one).

| `$1` | Action |
|---|---|
| `plan` | `commands/sprint/plan.md` — choose this sprint's issues, order them, create the tracking Issue, and commit + push the PO/tech-lead verdicts (`docs/specs/sprint-<tracker>/`) with `harness.json` |
| `run` | `commands/sprint/run.md` — develop the members unattended to PRs (the engine's supervisor, `commands/engine/sprint.md`) |
| `daily` | `commands/sprint/daily.md` — read-only status; merge order; what is stuck |
| `sync` | `commands/sprint/sync.md` — after a merge: on a squash/rebase-only repo, bring the stacked PRs above it level with the default branch (`_sprint_dag.md` Section G); with a board, move the merged members' cards to `Done` (any merge strategy); 1.5.11 `sync --issue <n>`: one Issue a person stacked with `/gld dev <n> --base <PR>` |
| `retro` | `commands/sprint/retro.md` — metrics, capacity calibration, evolve, close the sprint, clean up its worktrees and branches |
| `board` | `commands/sprint/board.md` — set up / inspect / reset the GitHub Projects kanban. **Optional infrastructure**: every other subcommand works without it (03-sprint-board.md D2). Written by `plan`, `sync` and — 1.5.7 `features.board-cards` — the engine's `sprint run` / `flow run` |
| *(empty)* | route to **`daily`** — the most-used read-only action. A bare invocation must never start something destructive |
| a number or comma-list (e.g. `837,840`) | do **not** run. Report: *"`/gld sprint run 837,840`으로 실행하세요"* — this was the pre-sprint-subcommand form (`help.md`), and silently mapping it to `run` would start an unattended run the user did not ask for |
| `--readiness` | do **not** run. Report: *"`/gld sprint run --readiness`"* — the flag moved onto `run` |
| anything else | report the unknown subcommand and print the valid list above |

---

## Common definitions (all subcommands)

### The sprint container
- **One sprint = one GitHub Issue** labelled `guild:sprint` (the *tracking Issue*). Its body
  holds the goal, the capacity judgment and the **member table**; comments hold everything that
  changes. Full contract: `_sprint_dag.md` Section A.
- **Sprint state = that Issue's open/closed.** Open = active, closed = retro done. No new state
  vocabulary.
- **The tracking Issue never runs the spine.** `guild:sprint` is an identity marker like
  `guild:child`, not a stage — it is excluded from the canonical stage derivation
  (`_handoff.md` Section A), and `dev`/`resume`/`batch` refuse to develop it.
- At most one sprint is expected to be open. Two or more → ask the human which one; concurrent
  sprints are not supported (a member in two sprints has no defined base).

### A tracker planned by Guild 0.98.7
The engine **reads** it (the member table and plan hash are the same format) but does **not take over**
what 0.98.7 did: a member is finished only by this machine's engine record or by its Issue being closed as
completed — 0.98.7 labels, branches and PRs never count. The human merges or closes the 0.98.7 member PRs
first (an open one makes the engine refuse that member, `open-closing-pr` — it never opens a second PR);
`run.md` Phase 1 step 3b is the checklist. Once the engine ran a tracker, `daily` and `retro` do not read
its 0.98.7 `.sprint-logs/<tracker>/failures.jsonl` (readiness T3 P8).

### Markers on the tracking Issue
| Marker | Written by | How |
|---|---|---|
| `<!-- guild:sprint:plan -->` | `plan` | body, **immutable** after creation (guarded by `plan-hash`) |
| `<!-- guild:sprint:run -->` | the engine's supervisor (**code**) | comment, in-place replace — a copy of the run's state (codes and numbers); the original is engine-local (`engine.py sprint status`) |
| `<!-- guild:sprint:daily -->` | `daily` (**LLM**) | comment, in-place replace |
| `<!-- guild:sprint:retro -->` | `retro` (**LLM**) | comment, appended once per sprint |

⚠ **An LLM never writes the run marker.** An LLM writer of the other markers inherits the
read-then-splice pattern *and its truncation check* (`_execute_spine.md` Step 4): a preview-
truncated read must not be written back. The run marker is the engine's alone; it finds the
**oldest** collaborator comment that carries it and PATCHes that one.

### Two termination axes
- **run finished** — every member was looked at once: done, closed, stopped (a human's answer),
  blocked, skipped, refused or failed. **Not all of them have to be done.**
- **sprint finished** — run finished **and** no member PR is `OPEN`, and none is `CLOSED`
  unmerged. Only then is a retro meaningful; `daily` judges both.

### What the human does
Guild plans, develops and reports. **The human reviews and merges every PR** — nothing merges
unattended (INV1). During a run the human reviews concurrently in their own checkout; the
supervisor never touches it. The command for that is **`/gld review <PR>`**, and `daily` names it
on the merge-order line — reviewing is not a side activity here, it is the half of the loop
Guild does not do.

### Return (this router's own)
`plan`/`run`/`daily`/`sync`/`retro`/`board` each define their own return line; the router passes it
through unchanged. Its own returns are for the paths that never reach a subcommand:
`FAIL: unknown subcommand <$1> — valid: plan | run | daily | sync | retro | board` ·
`OK: use \`/gld sprint run <issues>\`` (the legacy number-list and `--readiness` forms).
⚠ None of these is a spine token: this file never returns `OK ADVANCE` or `OK PAUSE`
(`_handoff.md` Section D — those belong to stage commands).

### Capacity is judged, then calibrated
`plan` fills to `config.sprint.capacity` — goal picks first, then other ready work — and never
shrinks that number from history (the capacity number is not asked; attended, `plan` asks
one-answer decision questions that turn waiting candidates into ready ones), and `retro`
compares plan against outcome and recommends the next number, which is stored in
`harness.json` → `sprint.capacity` after per-item human approval.
