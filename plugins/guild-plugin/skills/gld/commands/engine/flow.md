# FLOW — the engine's flow (the CLI behind `/gld flow`)

**Stage 4, 1.4.0 F1: a flow is fixed engine code.** One endless queue of Ready Issues per repository, one Issue at a
time — the sprint supervisor's member run (`engine.py dev --foreground --mode unattended`), its lock (one supervisor
per repository: a sprint and a flow never run together), its window and quota waits. What is Ready is decided by code
(no LLM): an open Issue labelled `guild:ready`, with `features.triage` on also `guild:next-sprint`. The human side is
`commands/flow.md` (`commands/flow/run.md`, `commands/flow/retro.md`).

> **Bash**: one command per Bash call. **Never** read `supervisor.log`, `engine.log` or any file under
> `~/.gld/records/` into the conversation. `flow run` starts **outside the sandbox** like `dev`
> (`commands/engine/dev.md` step 1.3); `flow queue` only reads.
> **Output language**: everything you say to the human is in `config.language` (`.claude/guild/harness.json`
> `language`); machine tokens (commands, flags, reason codes, labels, paths) stay as they are.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py flow queue --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py flow queue --repo OWNER/REPO --json
python3 -I <<SKILL_DIR>>/engine/engine.py flow run --repo OWNER/REPO --tracker T --checkout REPO_ROOT
python3 -I <<SKILL_DIR>>/engine/engine.py flow run --repo OWNER/REPO --tracker T --checkout REPO_ROOT --window W --unattended
python3 -I <<SKILL_DIR>>/engine/engine.py flow run --repo OWNER/REPO --tracker T --checkout REPO_ROOT --max-open-prs 3 --max-human-waits 3 --max-usd USD --max-issues N --every 5 --idle-exit 60 --retro --take-over
python3 -I <<SKILL_DIR>>/engine/engine.py flow status --repo OWNER/REPO --wait 540
python3 -I <<SKILL_DIR>>/engine/engine.py flow status --repo OWNER/REPO --json
python3 -I <<SKILL_DIR>>/engine/engine.py flow stop --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py flow report --repo OWNER/REPO --json
python3 -I <<SKILL_DIR>>/engine/engine.py flow report --repo OWNER/REPO --json --segment K
python3 -I <<SKILL_DIR>>/engine/engine.py flow facts --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py flow facts --repo OWNER/REPO --json --segment K
python3 -I <<SKILL_DIR>>/engine/engine.py flow answer --repo OWNER/REPO --issue N --answer ANSWER --step STEP --note TEXT
python3 -I <<SKILL_DIR>>/engine/engine.py flow answer --repo OWNER/REPO --issue N --answer close-as-decided --close-reason completed --note TEXT
python3 -I <<SKILL_DIR>>/engine/engine.py flow tune --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py flow tune --repo OWNER/REPO --dry-run --json
python3 -I <<SKILL_DIR>>/engine/engine.py flow tune revert --repo OWNER/REPO --id t:4:max_open_prs
python3 -I <<SKILL_DIR>>/engine/engine.py flow tune freeze --repo OWNER/REPO --knob max_open_prs
python3 -I <<SKILL_DIR>>/engine/engine.py flow tune unfreeze --repo OWNER/REPO --knob max_open_prs
python3 -I <<SKILL_DIR>>/engine/engine.py flow tune reset --repo OWNER/REPO
```

| Command | What | Exit |
|---|---|---|
| `flow run` | **`features.flow` on the default branch's settings** (off: refused, exit 4, before anything starts). `--tracker` the flow tracking Issue (open, `guild:flow`, one per repository); `--checkout` the main checkout; `--window` `HH:MM-HH:MM` or `none`; the caps `--max-open-prs` (default 3: open engine pull requests `gld/<N>` / `gld/evolve-<n>`, drafts and a person's `dev` too), `--max-human-waits` (default 3: this flow's stops waiting for a person), `--max-usd` (default 100: never started over it — spent + the next item's absolute cap $36.88), `--max-issues` (default none), `--every` (default 5: done items per checkpoint), `--idle-exit` MINUTES (default 60: an empty queue this long ends it); `--unattended` (nobody answers in a conversation), `--retro` (the attended conversation runs `/gld flow retro` at a checkpoint), `--take-over` (a person's word: another machine's flow is gone). A cap not given is the earlier run's, else the default. Detaches (supervisor.log / supervisor.rc under the flow's records; `caffeinate -i` with a window) | 0 started · 3 a supervisor of this repository runs (a sprint's too) · 4 refused · 2 usage |
| `flow status` | `--json`, `--wait` SECONDS (until the supervisor ended): state (and halt / finish), the caps against their counts, the checkpoint segment, the caps the checkpoints changed (1.5.0: `tune` {active, frozen, last}, null when none ever was), the last items, the last queue | 0 running / finished · 3 · 4 halted or died |
| `flow stop` | asks the flow to end after the running item (a waiting one ends within a minute) | 0 · 4 none running |
| `flow report` | F1-7, `--json` (required), `--segment` K (only that checkpoint segment's items): each item row (run, action, rank, outcome, block, stop reason / detail, `stop_cause` engine / issue / label, PR, cost, the leader's decisions, its record paths), counts, cost, stop causes, the segments written, flow.json without its items, 1.5.0 `tune` and the last ten `adjustments` {id, knob, from, to, state, at} — the flow retro's and a watcher's input. Read only, no switch | 0 · 4 not run here |
| `flow facts` | F1-7, `--json`, `--segment` K: per item (its last row) cycle (start → merge), review wait (sprint facts' definition), human wait (a stop → the next start of the same Issue; 1.5.8: a `prerequisite-wait` stop asks nobody and opens none — 1.5.13: nor an epic's `epic-waiting` — the `--max-human-waits` count's rule; 1.5.10: nor a member that ended `needs_leader` — member-end `data.stop_status`, a line of before without it is read by its stop reason alone), the waits by reason; GitHub reads capped (150 — an item past it has no PR facts and is named); 1.5.6: `aftercare` — the numbers of the work after the pull requests below (the local ledger, null without one). Read only, no switch | 0 |
| `flow answer` | F1-5: a person's answer to a stop of **the flow's own item** (its last row in flow.json is `stopped`) — `--answer` (the stop's `answers:`), `--step`, `--note` (the note text), `--close-reason` (close-as-decided). `resume`'s own checks run first; then the answer waits in the flow's inbox (`flow/inbox/<N>.json`) and the supervisor runs `resume --answer` with it at its next item boundary, before every other new item (queue rank `answered`). Starts nothing itself. `/gld resume N --answer …` of such a stop while the flow runs goes to the same inbox (`resume` says so) — one Issue at a time | 0 in the inbox · 4 not the flow's stopped item / the answer refused |
| `flow tune` | 1.5.0: the caps the checkpoints changed by themselves (below, "Small adjustments"). `list` (the default): the caps, each adjustment `t:<segment>:<knob>` with its state, what is frozen; `--json`. `--dry-run`: the closed segments replayed with the rules — what `features.retro-tune` would have changed and the measures it looked at; writes nothing, needs no switch (a segment file of before 1.5.0 gets its review waits from GitHub, read only). A person's word, one line of the local ledger each: `revert` (`--id`, default the last one in force), `reset` (every adjusted cap back to its default), `freeze` / `unfreeze` `--knob` `max_open_prs` \| `max_human_waits` \| `every` | 0 · 4 not run here / nothing in force / the ledger does not read · 2 usage |
| `flow queue` | `--json`: the queue as the flow would take it now — Ready Issues in order (`continue` this flow's own interrupted item, `answered` a stop answered through the flow, `triage-p1`…`triage-p3`, `ready`; then by number) with the action (`dev`, `continue`, `answer`; 1.5.0 item 2, `features.maintenance`: `security` after `answered`), the skipped ones with their reason, the open engine pull requests (`gld/<N>`, `gld/evolve-<n>`, drafts too), the switches it read and the GitHub reads it made (at most 40). Read only, no switch | 0 · 4 GitHub did not answer · 4 before stage 4 |

**Skip reasons** (the Issue stays in the queue, not started): `excluded-kind` (`type:docs`, `type:chore`, a tracker
`guild:sprint` / `guild:flow`, a goal proposal `guild:proposal`, a lone `guild:child`) · `in-sprint` (a member of an
open sprint tracker) · `taken` (an open pull request closes it, `gld/<N>` on the remote without engine records here,
`guild:done`, or its run here already has a pull request) · `needs-human` (stopped here waiting for a person, or
`guild:needs-human`) · `attended-run` (a person's own `/gld dev`) · `engine-busy` (another engine of this repository
runs — one Issue at a time) · `dep-unmerged` (a `Depends on:` / `선행:` Issue is not closed as completed and no open pull request closes it — no
stacking; one that could not be read counts as not merged) · `dep-pr-open` (1.5.7 D: every such Issue has an open pull
request that closes it — its merge may come) · `prerequisite-wait` (1.5.7 P5, `features.prerequisite-wait`: its run
here is parked at the plan gate on prerequisites that were all open — one GitHub read each per queue; once none is
open, or at once when one was closed without a merge or is gone, the flow continues it like an interrupted item,
`resume` without an answer: all merged → analyze again, one closed without a merge → the plan gate for a person; it
does not count against `--max-human-waits`) · `unsupported-epic` (`guild:children` with `features.epics`
off) · `retry-after` (a quota stop before its reset, a waiting epic; `until` says when) · `share-full` (1.5.0 item 2,
`features.maintenance`: a dependency maintenance Issue while 2 of the last 10 new starts were one — the next boundary
looks again) · `maintenance-off` (1.5.0 M2b-D1: a maintenance Issue the collector made — `guild:maintenance` and the
engine's first line, filed by a person's `maintenance file --once` — while `features.maintenance` is off: the flow does
not start it, a person's `/gld dev` runs it). `engine-busy`, `retry-after` and `dep-pr-open` pass on their own (the other engine ends, the time comes, the open pull request is merged — or the wait cap ends it): the flow waits
for them; every other reason — `share-full` too, which only another new start frees — takes a person's act or another
run's, and a queue of those alone is drained (1.4.3).

**One item boundary** (in this order — the flow's state while it waits): a stop asked → `halted:signal` · the engine's
files changed → `halted:engine-error` · outside the window → `waiting-for-window` · the quota resets within 24 h
(1.5.13: the reset time the engine read off the usage-limit event, never a guess) → `waiting-for-quota` until then
(`flow status` shows the time), then it goes on (unknown or later: `halted:quota`, run it again after the reset — another account is a person's
`flow stop` and `flow run` in that account's environment) · the base of a new default-branch sha is red →
`waiting-for-base` (a day: `halted:base-red`) · open engine pull requests ≥ `--max-open-prs` → `waiting-for-merge` (a
day: `halted:backpressure`) · stops waiting for a person ≥ `--max-human-waits` → `waiting-for-human` (a day:
`halted:human-queue`) · spent + $36.88 > `--max-usd` → `halted:budget` · `--max-issues` items → `finished:max-issues`
· the queue is empty → `idle` (`--idle-exit`: `finished:drained`); empty but an Issue is skipped `engine-busy` /
`retry-after` / `dep-pr-open` → `idle` without draining (a day: `halted:idle-wait`) · else the head of the queue starts (`running`).

**After an item**: `done` / `closed` reset the failure count; an engine-caused stop (`codes.stop_cause` engine) or a
`failed` item adds one — two in a row: `halted:failure-streak`; a stop the Issue demands (a person's question) and a
`refused` / `blocked` item add none (the flow goes on with the next item). A canary / self-check stop:
`halted:boundary`. 1.5.7 (`features.transient-infra-stop`, on by default): GitHub still failing after the engine's
retries, srt not starting a command on a loaded machine (the base check's problem `srt-not-started` too) or a git remote that
does not answer, which the flow itself did not catch → `halted:infra-stop` with what failed (not `engine-error`, no
engine incident) — run it again once it answers; an item's own such stop is `infra-stop` (engine-caused: it counts in
the failure streak as `engine-error` did). A flow and a sprint hold the same repository lock — never both at once.

**Checkpoints** (F1-6): every `--every` done / closed items (default 5) close a segment — nobody is asked and the flow
goes on: `flow/segments/<k>.json` (the segment's items as `sprint report`'s members, its waits by reason, the most open
engine pull requests counted, cost; 1.5.0 `facts`: the median review wait and the median wait for a person's answer of
its items, with how many ended and how many pull requests were not read — at most 40 GitHub reads), one comment on the flow tracker (`<!-- guild:flow:checkpoint -->`: numbers and
codes only, this repository's engine incidents as a list, `engine.py records stale` named — nothing removed), and
`evolve_due` in flow.json: true when `engine.py evolve signals` has at least 5 unprocessed signals and no
`gld/evolve-<n>` pull request is open. With `features.flow-evolve` off (the default) the flow only shows it (status,
the comment, the feed); `/gld evolve` stays a person's (or the attended conversation's with `--retro`).

**Small adjustments** (1.5.0, `features.retro-tune` — it requires `features.flow`, read from the base's settings; off by
default): a closing checkpoint changes **at most one** cap by one step, by fixed rules over the segment's own numbers
(no model) — `max_open_prs` (1–5), `max_human_waits` (1–5), `every` (3–10), `maintenance_share` (0–3, only with
`features.maintenance` on — below), the first of them whose rule holds: up when
the flow waited much for merges (or answers) and they came quickly, down when reviews (or answers) took days; `every` up
after two checkpoints without enough evolve signals, down when an evolve ran and they still pile up;
`maintenance_share` up after two checkpoints in a row that held a dependency Issue back `share-full`, down when a
whole window of 10 new starts left the share unused and held nothing back (it has no flag of `flow run`; `flow tune
revert` / `reset` / `freeze` reach it). The next checkpoint
compares the number the change was for: better → `kept`, worse by more than 20 % or a halt of the flow since that a
cap or the flow's own run brings about (`backpressure`, `human-queue`, `failure-streak` — no other halt: not a person's
stop, the quota, the budget, another machine, `idle-wait`, `engine-error` such as a plugin update under the flow, `infra-stop`,
`base-red`, `boundary`, `marker-unwritable`; `data/tune/rules.json` `halts_exempt`) → taken back at once, else it stays (`inconclusive`). Taken back
twice → `frozen` until a person's `flow tune unfreeze`. A cap is left alone for two checkpoints after a change; a value
farther than two from its default is only said (`suggested`). **A flag of `flow run` always wins** — that cap is not
touched in that run, and the flag replaces an earlier adjustment for the next runs too. Money (`--max-usd`),
`--idle-exit`, the failure and wait limits and the queue's order are never changed. It writes this machine's flow
records only: `flow/tune.jsonl` (one line each, never edited — a cap's value is its last line) and flow.json's `limits`
with `limits.source` (`flag`, `default`, `earlier`, `tune:<id>`); the checkpoint comment gets one `- tune:` line, the
segment file and the `checkpoint` log line a `tune` list. The flow reads the ledger at every item boundary, so a
person's `flow tune revert` counts while it runs. Switching it off stops new changes; the caps stay as they are until
`flow tune reset` or a flag.

**The flow's evolve** (F1-11, `features.flow-evolve` — it requires `features.flow`, both read from the base's settings;
off by default, a repository turns it on): with `evolve_due` and no `--retro` conversation to run it, the next item
boundary that passes the caps (after the human-wait cap) runs `/gld evolve` itself — `claude -p "/guild-plugin:gld
evolve" --output-format json --permission-mode default --max-budget-usd 20.0` in the checkout with `GLD_UNATTENDED=1`
and the run's own environment (account). Nothing is bypassed: the permission mode is pinned, no tool is added, a tool
the repository's settings do not allow is denied. Spent + $20 > `--max-usd` → `halted:budget` first (never over). Its
output is `flow/segments/<k>.evolve.log` (never read into a conversation) and its exit code `<k>.evolve.rc`; its cost
(the JSON result's `total_cost_usd`, else the whole $20) is the run's spend; one `evolve` log line {segment, rc,
cost_usd, counted_usd}; `evolve_due` is cleared whatever came of it, and the checkpoint comment says the flow runs it.
It is not an Issue item: no row, no failure count. Its result is a `gld/evolve-<n>` pull request that counts against
`--max-open-prs` like every engine PR — the merge stays a person's (INV1).

**The checkpoint's code health** (1.4.0 merge 2, `features.health-facts` — and `health-propose` — read from the base's
settings; both off by default): at every checkpoint, before the flow's evolve, `engine.py health scan --git <checkout>`
(the default line's commit, kept in the engine home — `commands/engine/health.md`), then with `health-propose`
`engine.py health propose --github` (the `guild:health` Issues the caps allow, made through `evolve issues`' device),
without it `engine.py health candidates --github` (read only). The open engine pull requests are counted again there:
at `--max-open-prs` or more the call carries `--backpressure` and nothing is made. Child processes (the flow imports no
health module); the flow does not wait on them beyond a 10-minute timeout each and goes on whatever they answer. The
result is the segment's `health` {scan, action, allowed, blocked_by, made, error, backpressure}, the `checkpoint` log
line's `data.health` and one `- health:` line of the checkpoint comment. Off: nothing is called, and the segment, the
log line and the comment are as before. A health Issue enters the queue like any other: when it is Ready.

**The maintenance slot** (1.5.0 item 2, `features.maintenance` — it requires `features.flow`, both read from the base's
settings; off by default): before the run's first item and at every checkpoint (after the code health), `engine.py
maintenance file --repo R --checkout <checkout> --json` as a child process (`commands/engine/maintenance.md`; at most
30 minutes, the flow goes on whatever it answers; never `--once` / `--only` / `--max-create` — those are a person's
call, the flow files the whole plan and only with the switch on): the security Issues (a high / critical alert with a fixed version —
`guild:maintenance`, `type:bug`, `guild:ready`), the rolling dependency Issue (patch / minor of the open Dependabot pull
requests and `commands.outdated` — `type:feature`, `guild:ready`) and the person's list (majors, ecosystems the sandbox
cannot reach, alerts without a fix — no `guild:ready`). One `maintenance` log line {at: start | checkpoint, made,
updated, security_open, deps_issue, human_issue, counts, error}, the segment's `maintenance` and one `- maintenance:`
line of the checkpoint comment. In the queue (`flow queue` too): a security maintenance Issue gets the rank `security`
(after `continue` / `answered`, before every other start — outside the share); a dependency one (the bundle, the
person's list a person made Ready, a `guild:maintenance` Issue without the engine's first line) that would be a new
start while 2 of the last 10 new starts (flow.json, action `dev`) were one is skipped `share-full` (the 2 is
flow.json's `limits.maintenance_share`: set to 2 by the first run with the switch on, inherited by the next runs, moved
only by `features.retro-tune` above). At a checkpoint the segment's `maintenance` gets `share` {used, max, starts,
skipped — the Issues held back `share-full` at the segment's queue reads in this run} and the comment line says it;
flow.json's `maintenance` {share_used, share_max, security_open, deps_issue} keeps the last numbers (the feed's
`flows[].maintenance`). Nothing is reserved:
without maintenance Issues the queue is as before. Open Dependabot pull requests never count against `--max-open-prs`
(they are a person's, and the flow would wait on Dependabot's cycle); the maintenance Issue's own pull request is an
engine one (`gld/<N>`) and counts. Off: nothing is called, no rank and no share — and a new start of a maintenance
Issue the collector made (`file --once`) is skipped `maintenance-off`; without such an Issue the queue is as before.

**After the pull requests** (1.5.6, `features.flow-aftercare` — it requires `features.flow`, read from the base's
settings; off by default, a person turns it on with a settings pull request; the sprint has nothing of it): while the
flow runs, at the item boundaries and in every wait (the window, the quota, merge, human, idle — never while an item
runs), at most every 10 minutes, the flow looks at the pull requests of its items (the ones not settled; at most 10
and 40 GitHub reads a time, the longest unseen first; an item that ended more than 30 days ago and was never looked at is not taken up) and writes exactly three kinds of things on GitHub:
- **The Issue of a merged pull request** is closed as completed, with one comment saying why, only when the pull
  request is the Issue's Guild PR (head `gld/<N>` of this repository), five minutes have passed since the merge
  (GitHub's own closing line may still come), the Issue is open now, it was not reopened by a person
  (`state_reason: reopened` — left alone, labels too) and the flow never closed it before (closed and reopened stays
  open). GitHub closes it itself in the usual case; this is for a pull request whose base is not the default branch
  or whose `Closes` line was removed.
- **Its labels**: once the Issue is closed (by GitHub, a person or the flow), `guild:ready`, `guild:needs-human` and
  the step labels of its run (`guild:<step>` of its state.json — `guild:analyze`, `guild:pr` …) are taken off; every
  other label (`guild:maintenance`, `guild:irreversible`, `guild:done`, `type:*`, a person's) stays.
- **Notifications**: a merge (with what was done to the Issue), a review asking for changes, new review / inline /
  conversation comments of collaborators (an engine-marked comment and an empty approval are none), a failed check
  run or commit status of the head (once per head sha), one of the flow's stops waiting for a person (local records
  only), one of its items parked `prerequisite-wait` for 7 days or more (1.5.13, `long-prerequisite-wait`: the days
  and the Issue — nothing expires the wait and the flow lifts nothing; a person answers its plan gate or waits on),
  and a close or label write given up after three ticks (`write-failed`) — each once (the ledger keeps the
  keys and the review watermarks), all of a tick in **one comment on the flow tracker**
  (`<!-- guild:flow-aftercare -->`, numbers, codes and the next command — `/gld resume N --pr-review`,
  `/gld resume N`; never a review's text) and **one macOS notification** (`osascript`, local, never on another
  system or with `GLD_NO_DESKTOP_NOTIFY` set; its failure changes nothing). A comment that did not land is posted
  with the next tick's (three tries).
- **The Issue worktree** (1.5.9, `features.worktree-cleanup`, on by default — no requires; local only, nothing on
  GitHub): a pull request seen merged or closed without a merge has its Issue's worktree `.gld-<repo>-<N>` removed —
  `git worktree remove` without `--force`, then `git worktree prune`, under the shared git lock and the Issue lock — at
  most 5 a tick, only when every safeguard of worktrees.py passes: no uncommitted change and no untracked file (an
  ignored file is fine), no live engine on the Issue, the exact path `paths.issue_worktree` of the records' main
  checkout, registered, on `gld/<N>`, not `git worktree lock`ed, and no commit GitHub does not have (HEAD is the pull
  request's head or an ancestor of it, the engine's last push, or reached by a remote-tracking ref). A merged pull
  request that is not the Issue's Guild PR, or one the records do not name as the Issue's, is left alone. Kept for an
  engine on the Issue or a git failure it is looked at again at the next ticks (a git failure three times); a worktree
  kept for commits GitHub does not have is said once (`worktree-kept`, numbers and codes — never a local path). The
  branch `gld/<N>` (local and remote) always stays; the Issue's next resume (a reopened pull request's review round)
  re-makes the folder from it before anything else, and `git worktree add ../.gld-<repo>-<N> gld/<N>` brings it back
  by hand. The pull request's ledger record keeps `worktree` {action removed / gone / kept, why, at, tries, detail}; the
  `aftercare` log line `worktrees` {removed, kept}; `flow facts` the count. The worktrees of PRs the flow never saw
  (older ones, a person's dev) are `engine.py records worktrees`' — `/gld status` lists them for a person's pick.
Never: a push, a merge, a pull request retargeted or made ready, a branch deleted, a pull request comment. Nothing of
it stops the flow or counts in its failure streak: a refused read (a rate limit, 403) ends that tick, a refused write
is tried again at the next ticks, anything else is a `warning` line. Records: flow/aftercare.json (schema
`flow-aftercare`: each pull request's state, what was done, the tries, the watermarks; the notification keys, the
pending ones, counts, the last errors as codes), one `aftercare` log line for a tick that did something, `flow facts`'
`aftercare` block, the feed's `flows[].aftercare` and the dashboard's flow page. A ledger that does not read turns it
off for the run (never overwritten — a person looks at it).

**The board's cards** (1.5.7, `features.board-cards` — on by default, read from the base's settings; no `requires`):
with a sprint board set up (`sprint.board` of the checkout's `.claude/guild/harness.json`, `/gld sprint board
--setup`), the flow moves its items' cards exactly as `sprint run` moves its members' (`commands/engine/sprint.md`):
`In progress` at an item's start, `Blocked` with the `Needs human` token at a stop for a person, a failure or a refusal
after it started, `In review` when it is done, `Done` when it is closed or its pull request merged (read at the item
boundaries at most every 10 minutes, at most 10 a time, and at the run's end). Only the board's column field and
`Needs human` are written; a card the board lacks is added, never twice. A failed write is recorded and tried again at
the next boundary (three times); a board that does not match its settings turns the cards off for the run with one
warning — never a halt, never a failure streak. Records: flow/board.json (schema `board-cards`), `flow facts`' `board`
block (`- board #<n>: …`). The flow tracker's run marker has no board key.

**Automatic triage meetings** (1.5.7, `features.triage-auto` — off by default; it requires `features.triage`, read
from the base's settings like the others): when an item made new follow-up Issues (its state.json's create-followups
rows that made an Issue, after minus before the item), the flow holds the triage meeting itself at the next boundary,
before the next item starts — trigger `flow-item`, the sprint's R1 rule (`commands/engine/sprint.md`): inside the
window, not while the account waits for its quota; at the flow's end (finished or halted — not after `flow stop` or
another machine's run) for what the last items made. No new follow-up, no meeting: nothing is read and no session
runs. Each meeting is paid sessions, at most the settings' `triage_meeting_max_usd` (default $3; over it the meeting
is not held and the queue waits), and does not count in the flow's `--max-usd`. A meeting that ran no session (another
meeting holds the lock, a GitHub read failed) is asked again at the next boundary — at most one more meeting than
items started in the run. A meeting that cannot be held never stops the flow, never counts in its failure streak and
never changes an item. `this-sprint` is never offered (a flow has no sprint). It writes only decision comments and
guild labels: a `close` / `duplicate` decision is commented but the Issue stays open for a person to close, and no
pull request body is edited (`withheld` in the meeting record). Records: one `triage` flow log line per meeting that
opened (trigger, meeting number, held, failure, cost); the meeting itself in `engine.py records digest --kind
triage`. A `/gld dev` / `resume` a person runs while the flow runs holds none (R3 sees the supervisor) — its follow-ups
wait for the next meeting.
