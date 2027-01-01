# FLOW RUN (start the flow supervisor — the engine runs one Ready Issue after the other)

**This file asks the human once and starts the engine.** The supervisor is fixed engine code
(`<<SKILL_DIR>>/engine/engine.py flow run`, `commands/engine/flow.md`): every item is the same engine run as
`/gld dev`, unattended; no LLM picks an item, no permission is bypassed, nothing merges (INV1).

**Flags** (anything else is refused with this list): `--window <HH:MM-HH:MM|none>` · `--unattended` (the
conversation does not stay) · `--retro` (attended: run `/gld flow retro` at each checkpoint) · `--max-open-prs <n>` ·
`--max-human-waits <n>` · `--max-usd <usd>` · `--max-issues <n>` · `--every <n>` · `--take-over`. A cap not given
is the previous run's, else the engine's default (3 · 3 · $100 · none · 5). `--take-over` is the human's own word for
THIS run — never suggest or add it.

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md` — one command per Bash call. **Never** read
> `supervisor.log`, `engine.log` or `~/.gld/records/` into the conversation. **Output language**: `config.language`.

---

## Phase 0 — Preflight

1. `printenv GLD_UNATTENDED` → `1` → stop with `OK: unattended — starting a flow requires a human` (a flow is only
   ever started by a person).
2. Resolve `OWNER/REPO`: `gh repo view --json nameWithOwner -q .nameWithOwner`.
   Then, its own call, whether gh can read it and what the checkout's setup lacks (1.5.14 N10 · N11, read only):
   `python3 -I <<SKILL_DIR>>/engine/engine.py preflight --repo OWNER/REPO --checkout .` — exit 4 → tell the human
   the failed check and its `fix:` line in one line and stop (every item would stop at its first GitHub read); each
   `warn` line (`hook`, `harness-version`, …) goes into the confirmation below in one line with its `fix:` — never
   run the fix yourself (`commands/engine/dev.md` step 1.2). When the `gh repo view` above failed, run it without
   `--repo` (`… preflight --checkout .` — the repository from the checkout's `origin`), relay its `fix:` line and stop.
3. The switch, read only: `python3 -I <<SKILL_DIR>>/engine/engine.py taken --repo OWNER/REPO --json` —
   `features.known.flow.enabled` false (or `features` null) → stop: the repository turns it on with a settings PR
   (`"features": {"flow": true}` in the engine settings `.claude/guild/config.json`, merged — a person's decision, `/gld config`).
4. The flow tracker: `gh issue list --repo OWNER/REPO --label guild:flow --state open --json number,title` —
   exactly one → its number is `T`. None → in the confirmation below, offer to create it: the label once
   (`gh label create guild:flow --repo OWNER/REPO --description "Guild flow tracker" --force`) and the Issue
   (`gh issue create --repo OWNER/REPO --label guild:flow --title "Guild flow" --body-file BODY_FILE`, a short body
   written to a temp file first — what the flow is, `/gld flow status`). Two or more → ask which one.
5. What it would take now: `python3 -I <<SKILL_DIR>>/engine/engine.py flow queue --repo OWNER/REPO`.

## Phase 1 — One confirmation

Show, in one message: the queue's first items and the skip reasons, the caps (open engine PRs, stops waiting for a
person, `--max-usd` — it never starts an item that could pass it), the window, attended or unattended, `--retro`,
how to stop it (`/gld flow stop`, or `/gld flow status` to look), and that every PR waits for the human's review and
merge. When `features.known["flow-evolve"].enabled` (the preflight's `taken` output) is true and `--retro` was not
given, say also that at a checkpoint where evolve is due the engine runs `/gld evolve` itself up to its PR (at most
$20, counted in `--max-usd`). When `features.known.maintenance.enabled` is true, say also that at the start and at
every checkpoint the engine files the maintenance Issues itself (`engine.py maintenance file` — security alerts at the
head of the queue, one dependency Issue within 2 of 10 starts, a list of majors for the human; it writes nothing on
Dependabot's pull requests — `commands/engine/maintenance.md`); to see what it would file first, read only:
`python3 -I <<SKILL_DIR>>/engine/engine.py maintenance scan --repo OWNER/REPO`. When `features.known["retro-tune"].enabled` is true, say also that a checkpoint may move one
of the caps not given as a flag by one step (`/gld flow tune` shows and takes back). Ask **"시작할까요?"** (in `config.language`). Anything but a yes → stop. This is not a decision question of the
engine: an unattended run only starts on a person's word.

## Phase 2 — Start

Outside the sandbox (`dangerouslyDisableSandbox: true` unless the engine pattern is in `sandbox.excludedCommands` —
`commands/engine/dev.md` step 1.3), with only the flags the human gave:
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py flow run --repo OWNER/REPO --tracker T --checkout REPO_ROOT
```
Exit 0 → started (say the log path it printed is the engine's, not for reading). Exit 3 → a supervisor of this
repository runs already (a sprint's or a flow's): say which and stop. Exit 4 → relay the `refused:` line and stop.

## Phase 3 — Attended: stay with it (`--unattended`: skip — report and end)

Loop, one Bash call each:
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py flow status --repo OWNER/REPO --wait 540
```
- A new item in the status that is `stopped` waiting for a person → read it with `python3 -I
  <<SKILL_DIR>>/engine/engine.py status --repo OWNER/REPO --issue N`, ask the human exactly as
  `commands/engine/dev.md` section 3 describes (the leader's recommendation first, the allowed answers), then
  `python3 -I <<SKILL_DIR>>/engine/engine.py flow answer --repo OWNER/REPO --issue N --answer ANSWER --note TEXT`.
  Never answer for the human; one question at a time.
- `--retro` and the status shows a new checkpoint segment → `commands/flow/retro.md` for the segment that closed.
- `waiting-for-merge` / `waiting-for-human` → say what waits on the human (`/gld review <PR>`, the stops) — nothing
  else to do.
- `finished` / `halted` → relay the last line (`halted:<why>` — `commands/engine/flow.md` "One item boundary" says
  what each means and how to go on) and end.
