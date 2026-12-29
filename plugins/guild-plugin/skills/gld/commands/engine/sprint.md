# SPRINT — the engine's supervisor (the CLI behind `/gld sprint run`)

**Stage 4: a sprint is fixed engine code.** `engine.py sprint run` reads the tracking Issue's member
table, checks that the base is green, and runs one member after the other as a child engine
(`engine.py dev --foreground --mode unattended`) — the same run as `/gld dev`, the same settings,
the same gates. It judges by exit code, `state.json`, named log codes and lock files; it reads no
label and no text. The human side (questions, warnings, reports) is `commands/sprint/run.md`.

> **Bash**: one command per Bash call. **Never** read `supervisor.log`, `engine.log` or any file under
> `~/.gld/records/` into the conversation. `sprint run` starts **outside the sandbox** like `dev`
> (`commands/engine/dev.md` step 1.3); the others only read.
> **Output language**: everything you say to the human — narration, the stop you relay, the question you ask, the
> summary — is in `config.language` (`.claude/guild/harness.json` `language`, `_handoff.md` Section K), even though this
> file and the engine's own output are English: translate what the engine prints when you relay it. Machine tokens
> (commands, flags, answers, reason codes, labels, paths) stay as they are.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py sprint run --repo OWNER/REPO --tracker T --checkout REPO_ROOT
python3 -I <<SKILL_DIR>>/engine/engine.py sprint run --repo OWNER/REPO --tracker T --checkout REPO_ROOT --window W
python3 -I <<SKILL_DIR>>/engine/engine.py sprint status --repo OWNER/REPO --tracker T --wait 540
python3 -I <<SKILL_DIR>>/engine/engine.py sprint status --repo OWNER/REPO --tracker T --json
python3 -I <<SKILL_DIR>>/engine/engine.py sprint report --repo OWNER/REPO --tracker T --json
python3 -I <<SKILL_DIR>>/engine/engine.py sprint check --repo OWNER/REPO --tracker T
python3 -I <<SKILL_DIR>>/engine/engine.py sprint stop --repo OWNER/REPO --tracker T
python3 -I <<SKILL_DIR>>/engine/engine.py sprint facts --repo OWNER/REPO --tracker T --json
```

| Command | What | Exit |
|---|---|---|
| `sprint run` | `--checkout` the main checkout; `--window` `HH:MM-HH:MM` or `none` (not given: the previous run's); `--allow-red-base` (a human's word: start although a named command is red on the base); `--take-over` (a human's word: another machine's run is gone). Detaches | 0 started · 3 a supervisor of this repository runs · 4 refused · 2 usage |
| `sprint status` | `--json`, `--wait` SECONDS (until the supervisor ended): run state, halt, one line per member | 0 running / finished · 3 · 4 halted or died |
| `sprint report` | `--json` (required): per member outcome, block, cause, stop (reason, detail, `cause` engine / issue / label), cost, leader decisions, the paths of its procedure, log and facts files, the kept worktree and its size; counts, total cost, stop causes | 0 · 4 not run here |
| `sprint check` | the member table, plan hash and order as the engine reads them, and the members `run` would not start (`blocked:` an epic, an open pull request that closes it, `gld/<N>` on the remote without records here, `guild:done` on the open Issue, 1.4.0 G1 `guild:proposal` without records here — `run` refuses it, warning `not started`; `note:` a child of an epic); writes nothing | 0 · 4 |
| `sprint stop` | asks the supervisor to end after the running member (a waiting one ends within a minute) | 0 · 4 none running |
| `sprint facts` | `--json`: read only (GitHub reads, capped) — members, children, PRs, merge order, human-wait causes, dependency blocks, cycle time, review wait, blocked time (1.2.0 M9 measurement; nothing calls it in a run) | 0 · 4 |

**Outcomes of a member in one run**: `done` (PR exists) · `closed` (closed as decided) · `stopped`
(waits for a human — `/gld resume N`) · `blocked` · `skipped-locked` (older runs only) ·
`refused` (the engine did not start it) · `failed`. **Blocks**: `dep-stopped` · `dep-failed` ·
`upstream` (the root member is named) · `dep-not-done` · `dep-pr-closed` · `dep-pr-ambiguous` ·
`dep-not-planned` · `dep-unmerged` (no stacking in this repository) · `base-unresolved` (a fact
could not be read, the branch and its PR differ, or the dependency's branch changes control
files) · `quota` · `repo-busy` (a human's engine held the member Issue for four hours — the supervisor waits for it, then judges
the member from what that run left) ·
`remote-branch-exists` (a leftover `gld/N` on the remote) · `unsupported-epic` · `attended-run` (a
human's `dev` started it — finish it with `/gld resume N`).
**Halts**: `base-red` · `boundary` · `marker-unwritable` · `plan-hash-mismatch` · `other-host` ·
`signal` · `engine-error` · `infra-stop` (1.5.7: GitHub, srt or the git remote did not answer — run it again once it
answers) (`commands/sprint/run.md` Phase 4 says what to do).

**Running it again** starts nothing that is `done` or `closed`, continues what crashed or was
blocked, leaves every stopped member to the human — except a quota stop whose reset time has passed,
which it reruns (logged as `sprint`), and (1.5.7 P5, `features.prerequisite-wait`) a member parked as
`prerequisite-wait`, which it resumes WITHOUT an answer: the engine reads the prerequisites again — all merged, analyze
again; one closed without a merge, the plan gate for a person (`stopped`); still open, `stopped` again at no session
cost. It decides from the Issues' states and GitHub, not from the earlier run's record; only the window is inherited.

**The board's cards** (1.5.7, `features.board-cards` — on by default, read from the base's settings; nothing happens
without a board: `sprint.board` of the checkout's `.claude/guild/harness.json`, which `/gld sprint board --setup`
writes). Read once a run, after the base check. A member that starts goes to `In progress`, one that stops for a person
to `Blocked` with `Needs human` = `needs-human`, one that fails or is refused after it started to `Blocked` with
`failed:<code>` / `refused:<code>`, one that cannot start for a person's reason (`attended-run`, `remote-branch-exists`,
`unsupported-epic`) to `Blocked` with that block, a `done` member to `In review` (`pr-unknown` without a PR), a
`closed` one to `Done`; an `In review` card whose pull request merged goes to `Done` (read at most every 10 minutes
before a member, and at the run's end). A dependency wait, the quota, `repo-busy`, `base-unresolved`, a member that stopped for the leader (1.5.10: `needs_leader` — the leader is called again; member-end `data.stop_status`; its card stays `In progress`): no write. Only
the board's column field and `Needs human` (when `owned` names it) are written; a card the board lacks is added, never
twice. A write that fails is recorded and tried again at the next chance (three times); a board that does not match
its settings turns the cards off for the run with one warning — **never a halt, never a member's outcome**.
`sprint status` shows the record (`- board #<n>: last write … · writes … · failed …`, `--json` → `board`); the run
marker has no board key (`commands/sprint/board.md` engine box).

**Automatic triage meetings (1.5.7, `features.triage-auto` — off by default; it requires `features.triage`).** With
both on in the default branch's `.claude/guild/config.json` (`"features": {"triage": true, "triage-auto": true}`, committed
through a pull request; the supervisor reads the base it fetched), the supervisor holds the triage meeting itself when
members made new follow-up Issues: **R1** after a member, before the next one starts (inside the window, not after
`sprint stop`), **R2** before the run ends — finished, past its window or halted (not after `sprint stop` or another
machine's run) — for what no meeting took yet. No new follow-up, no meeting: nothing is read and no session runs.
Each meeting is paid sessions, at most the settings' `triage_meeting_max_usd` (default $3; over it the meeting is not
held and the queue waits). A meeting that cannot be held never changes a member or the run's exit code; a member
waits for the meeting before it starts (a few minutes). The sprint log has one `triage` line per meeting that opened
(trigger, meeting number, held, failure, cost); the meeting itself is in `engine.py records digest --kind triage`.
`this-sprint` is never decided yet (no member is added to a running sprint). An automatic meeting writes only its
decision comments and guild labels: a `close` / `duplicate` decision is commented but the Issue stays open for a person
to close, and no pull request body is edited — the meeting record lists each as `withheld`. The flow holds the same meeting after its items
(trigger `flow-item`, `commands/engine/flow.md`).

**Engine incidents and records (readiness R1).** A needs_human stop the engine probably caused — an engine-caused
stop code (`codes.stop_cause` = `engine`, not a quota wait), an uncaught supervisor exception, or a leader that
escalated with `env-problem` / could not answer — leaves an incident under `~/.gld/incidents/<slug>/` (signature,
engine version and commit, the stop's log lines, secret-free copies of that run's session transcripts). The same
signature again only counts up. `sprint status --json` carries the list as `incidents`; `/gld sprint daily` shows it
and nothing else does.

| Command | What | Who calls it |
|---|---|---|
| `incidents list [--json]` | every incident with `fix_status` (`unfixed` · `fixed` · `recurred`) against the fixed-defects list shipped with this engine | daily (through `sprint status --json`) |
| `incidents prune [--apply] [--json]` | removes the `fixed` ones (without `--apply`: says which) | retro Phase 7 |
| `records prune --repo O/R --tracker T [--issue N …] [--apply] [--json]` | removes `records/` and `tmp/` of members whose pull requests are all merged or closed (an incident's records stay); 1.5.9 W: with `features.worktree-cleanup` its Issue worktree first (the row's `worktree`) | retro Phase 7, rows the human approved |
| `records stale [--days 90] [--json]` · `records stale --apply --pick O/R#N …` | lists Issue records untouched for 90 days · removes the picked ones (checked again) | `/gld status` |
| `records worktrees --repo O/R --checkout DIR [--days 14] [--json]` · `… --apply --pick N|evolve-N … [--temp-trees] [--evidence-trees] [--replay-trees]` | 1.5.9 W: lists the engine's Issue worktrees `.gld-<repo>-<N>` with what would happen to each (removable: PR merged / closed, or no activity for 14 days, no open PR and not stopped waiting for an answer — and every safeguard of worktrees.py passes) and the temporary trees dead runs left; 1.5.9 E: and the evolve runs' worktrees `run-<n>/repo` (removable: the run's PR merged / closed, its folder quiet for an hour, the safeguards pass; a run with no PR is never offered), and the evidence-run trees `tmp/he-<hex>/tree-*` a killed helper left (its owner.json pid gone), and the replay worktrees `.gld-replay-<name>-<run-id>-<n>` · removes the picked ones (checked again; the branch stays) / the temporary trees / the evidence-run trees / the replay worktrees of a run not running, with no change | `/gld status` |

**Stacks.** A member on an unmerged dependency starts from the dependency's PR head and its PR
targets `gld/<dependency>` (a draft on a squash / rebase-only repository whose plan says
`squash-sync`): merge the lower one first. After each merge `/gld sprint sync` brings the upper ones level.
