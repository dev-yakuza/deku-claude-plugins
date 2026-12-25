# CONFIG

**Guild configuration.** View and adjust settings in `.claude/guild/harness.json`. `config` turns dials; `init` builds the house. Off-switch for automation lives here (user escape hatch).

Parse `$1` onward:
- No arguments → **show current config**.
- `--language=<code>` → set `language` (`en`/`ko`/`ja`).
- `--evolve-nudge=<on|off>` → set `automation.evolve_nudge` (default `on`). This dial gates the **review-stage evolve nudge** (`review.md` Step 5 — the advisory "신호가 충분히 쌓였습니다, `/gld evolve` 적기" reminder). `off` silences it entirely; the review nudge reads this flag before evaluating its 충분/cooldown gate. (evolve itself is run by a person — its one automatic start is a flow checkpoint's with `features.flow-evolve` on (1.4.0 F1-11, `commands/engine/flow.md`), which this dial does not touch; this switch only controls the reminder.)
- `--gates=<on|off>` → **refused in guild-plugin**: the commit gate is always on.
  - It reads `.claude/guild/config.json` (the engine settings, which have no `gates` key).
  - `harness.json` holds no `gates` and no `visual`: a switch written there would be read by nobody. Write nothing; say exactly that.
- `--max-stack-depth=<n>` → set `sprint.max_stack_depth` (default `3`). See the section below.
- `--refactor-slot=<on|off>` → set `sprint.refactor_slot` (default `on`). Whether `/gld sprint plan` reserves one member slot for a refactor. See the section below.
- `--window=<HH:MM-HH:MM|none>` → set `sprint.window` (default `null` = no window). The run window: `/gld sprint run` only starts a **new** member inside it. See the section below.
- `--features…` or a feature switch name (e.g. `--stage-select=off`) → **not a `config` key**: the feature switches are the engine's settings (`.claude/guild/config.json` `features`, committed — the engine reads the base commit's file), never `harness.json`. Write nothing; say where they live and how to change one — see "Feature switches" below.
- Other keys → report "unknown/unsupported config key" and list the supported ones.

> **Bash**: `_bash_rules.md`. Read/write JSON via the Read/Write tools (not `jq -i`).

---

## Show current config
1. Read `.claude/guild/harness.json`.
   - Absent → "Guild is not initialized (run `/gld init`)." Stop.
2. Display readably. ⚠ **Every value below comes from the file you just read — none of it is a literal to copy from this doc.** The shape is the example; the content never is. A doc-copied value here is worse than a missing one, because it reads as a real reading of the user's config:
   ```
   Guild config (.claude/guild/harness.json)
   ────────────────────────────────────────
   version:    <harness.json's "version">
   language:   <harness.json's "language">
   roles:      <count of harness.json's "roles"> — spine: <the spine roles present in that array>
               specialists: <the remaining roles in that array>
   commands:   test=<...> lint=<...> typecheck=<...> build=<...> e2e=<...>
               (e2e is auto-run by the qa stage when available/warranted; the test
               stage's own automated-correctness pass never runs it — test.md's scope)
               vrt=<...> (visual regression — run by the test stage when visual is runnable and the Issue has visual cases or changed a visual package)
   visual:     runnable=<on|off> env=<...|미설정> packages=<dirs|전체> baselines=<globs|없음>
               tests=<globs|없음> matchers=<names|없음> config_files=<paths|없음>
               create=<recipe|없음> run_file=<recipe|없음> (commit gate warns when a baseline or config file changes)
   automation: evolve_nudge=<on|off>
   gates:      on (always — guild-plugin has no switch)
   sprint:     capacity=<n|미설정> max_stack_depth=<n> history=<count> runs
               refactor_slot=<on|off> (키가 없으면 on)
               window=<HH:MM-HH:MM|미설정>
               board=<#n (<column_field>) · 마지막 시딩(plan) <last_projected>|미설정>
               ⚠ `last_projected` 는 `plan --create` 만 쓴다 — **"마지막 투영"이 아니다.**
               카드가 마지막으로 움직인 시각은 엔진의 `sprint status --json` → `board.last_write`
               (flow 는 `flow facts --json` → `board`; 1.5.7 `features.board-cards`)이고
               `sprint daily`·`sprint board` 가 그것을 렌더한다. run 마커의 `board_last_write` 는
               0.98.7 감독자의 것 — 엔진의 마커에는 board 키가 없다
   ```
   Render `roles` from the array in the file — **do not enumerate the roster from memory or from this document.** The installed roster is whatever `.claude/guild/harness.json` lists and `.claude/agents/` contains; a repo may have grown or pruned it via `evolve` HR, so a hardcoded 16-name list would silently misreport it. Spine roles always run; specialists are convened per task by the leader (participation model: `_handoff.md` Section G).

## Feature switches

1.2.0's new behaviour is switched per repository, in the engine settings — not in `harness.json`, and `config` neither
shows nor sets them. The README's "Feature switches" table lists every switch with its default and the switch it
requires; the README's "What changed in 1.2.0" says what each one changes.
- **Show** (read only, inside the sandbox is fine) — its own Bash call; the line `features (default branch settings): …`
  is every switch, on or off, and why (`default` / `repository`, `needs disclosure on — no effect`):
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py taken --repo OWNER/REPO
  ```
- **Change** — the human edits the engine settings `.claude/guild/config.json` `"features"`
  (e.g. `"features": {"delta-review": false}` — a switch it does not name takes its default) and merges it through a
  pull request; a run reads the file of its base commit, so it counts from the next run after the merge. Do not write the engine's settings file from this command.

## Set a value
1. Read `.claude/guild/harness.json` (parse as JSON in context).
2. Validate the key/value:
   - `language` ∈ {en, ko, ja}.
   - `evolve_nudge` ∈ {on→true, off→false} (sets `automation.evolve_nudge`).
   - `gates` — refused, whatever the value (see `--gates` above); write nothing.
   - `max_stack_depth` — an integer ≥ 1 (sets `sprint.max_stack_depth`). Reject `0` and
     non-integers: a cap of 0 would block every dependent Issue in every sprint. A value of 1
     is meaningful — it means "no stacking, every PR targets the default branch" (what `sprint
     plan` records as `merge-commit-forbidden` when the human declines `squash-sync`).
   - `refactor_slot` ∈ {on→true, off→false} (sets `sprint.refactor_slot`).
   - `window` — **`HH:MM-HH:MM (24h, zero-padded)`**, or `none` to clear it (writes `null`).
     Reject: a missing zero (`9:00`), `HH` outside 00-23, `MM` outside 00-59, and
     **start == end** (say *"omit the window instead"*). `~` is accepted as the separator and
     normalised to `-`. The end is **exclusive** — `22:00-10:00` is already outside at 10:00.
     ⚠ **The same rule exists in three places** — this list, `sprint/run.md`'s argument
     contract, and the engine's `sprintdag.parse_window` (the supervisor's own check). All three quote the literal
     `HH:MM-HH:MM (24h, zero-padded)` so that a drift is visible; this list is where the
     *validation* lives, and an empty one leaves the other two unchecked.
   - Invalid → report the allowed values; do not write.
3. Update the key in the in-context object, preserving all other keys.
4. Write the full JSON back via the Write tool (2-space indent).
5. Confirm what changed.

### `--max-stack-depth=<n>`

The sprint PR-stack cap (`sprint.max_stack_depth`, default 3).
`/gld sprint plan` warns and proposes cutting a chain that exceeds it. Raising it is legitimate
but each extra level means one more PR that a change request on the bottom of the stack forces
to catch up — and `retro` measures how often that happened before recommending a change.
`sprint.board` is **written by `/gld sprint board --setup`** (03-sprint-board.md §6) and is
`null` until then — a repo without a board is not in an error state (D2). Its `last_projected`
is refreshed by `sprint plan --create`. The engine's `sprint run` and `flow run` read it once per run
and move the cards (1.5.7 `features.board-cards`, on by default) — with `null` they write nothing.

### `--refactor-slot=<on|off>`

The sprint refactor slot (`sprint.refactor_slot`, default `true`). With it on, `/gld sprint plan`
reserves one member per sprint for a behavior-preserving refactor of the code that sprint is
about to touch — reserved, not forced: when nothing qualifies the slot stays empty and the
tracker records why (`sprint/plan.md` "Refactor slot"). The slot sits **inside** capacity.
⚠ **An absent key means `on`** — configs written before this key existed get the slot too.
`off` is for a repo whose refactors are planned elsewhere; the tracker then records
`skip (disabled)`.

### `--window=<HH:MM-HH:MM|none>`

The **run window** (`sprint.window`, default `null`). `/gld sprint run` starts a new member only
inside it and otherwise waits, the way it already waits out a rate limit whose reset is within 4h; a member that started
at 09:59 runs to the end. `--window none` clears the value.

Same `=` syntax as the five dials above. ⚠ **`sprint run`'s flag takes a space *or* an `=`**
(`--window 22:00-10:00`), and its `--duration` alias is a **`run` flag only** — it is not a
config key and there is no `--duration=` setter here.

This value is the default for every run of this repo; the per-run flag overrides it, and on a
resume the previous run's window overrides it too — the engine keeps that in its own sprint record
(that is where a run's own window survives a crash — it is never written to `harness.json`). The
engine does not read the tracking Issue marker's `window` key, so a sprint continued from Guild
0.98.7 needs `--window` (`sprint/run.md` Phase 1 step 3b).

`sprint.capacity` and `sprint.history` are **written by `/gld sprint retro`** after per-item
human approval, not set here — they are shown by "Show current config" and have no setter, the
same gap `commands` has (see Notes). ⚠ **`sprint.window` is not in that set** — it has a setter
(above), so do not add it to the "no setter" list.

## Notes
- M1 config schema is a **versioned subset**: `{ version, language, roles[], commands{}, automation{evolve_nudge}, sprint{capacity, max_stack_depth, refactor_slot, history[], board, window} }`. (guild-plugin keeps it in `.claude/guild/harness.json`, without `gates` and `visual`; `.claude/guild/config.json` is the engine's and refuses these keys.) It is forward-compatible — later milestones add gate/evolve dials without breaking this shape.
- `roles` is edited by init (and by evolve HR later), not by `config` in M1 — editing the active roster manually is possible but unsupported as a config command yet.
- `commands` (test/lint/typecheck/build/e2e/vrt), `sprint.capacity`/`sprint.history` and `sprint.board` have the **same gap** (⚠ `sprint.window` does **not** — it has a `--window=` setter): they are part of the real schema and shown in "Show current config" above, but `config`'s "Set a value" section has no setter for them (`sprint.max_stack_depth` and `sprint.refactor_slot` do have one) — an attempt to change it (e.g. after a build-tool migration changes the test command) falls into "Other keys → unknown/unsupported," same as any other unrecognized key. Edit `.claude/guild/harness.json` directly for now.
