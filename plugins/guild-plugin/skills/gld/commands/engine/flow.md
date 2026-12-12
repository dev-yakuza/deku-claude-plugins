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
```

| Command | What | Exit |
|---|---|---|
| `flow run` | **`features.flow` on the default branch's settings** (off: refused, exit 4, before anything starts). `--tracker` the flow tracking Issue (open, `guild:flow`, one per repository); `--checkout` the main checkout; `--window` `HH:MM-HH:MM` or `none`; the caps `--max-open-prs` (default 3: open engine pull requests `gld/<N>` / `gld/evolve-<n>`, drafts and a person's `dev` too), `--max-human-waits` (default 3: this flow's stops waiting for a person), `--max-usd` (default 100: never started over it — spent + the next item's absolute cap $36.88), `--max-issues` (default none), `--every` (default 5: done items per checkpoint), `--idle-exit` MINUTES (default 60: an empty queue this long ends it); `--unattended` (nobody answers in a conversation), `--retro` (the attended conversation runs `/gld flow retro` at a checkpoint), `--take-over` (a person's word: another machine's flow is gone). A cap not given is the earlier run's, else the default. Detaches (supervisor.log / supervisor.rc under the flow's records; `caffeinate -i` with a window) | 0 started · 3 a supervisor of this repository runs (a sprint's too) · 4 refused · 2 usage |
| `flow status` | `--json`, `--wait` SECONDS (until the supervisor ended): state (and halt / finish), the caps against their counts, the checkpoint segment, the last items, the last queue | 0 running / finished · 3 · 4 halted or died |
| `flow stop` | asks the flow to end after the running item (a waiting one ends within a minute) | 0 · 4 none running |
| `flow report` | F1-7, `--json` (required), `--segment` K (only that checkpoint segment's items): each item row (run, action, rank, outcome, block, stop reason / detail, `stop_cause` engine / issue / label, PR, cost, the leader's decisions, its record paths), counts, cost, stop causes, the segments written, flow.json without its items — the flow retro's and a watcher's input. Read only, no switch | 0 · 4 not run here |
| `flow facts` | F1-7, `--json`, `--segment` K: per item (its last row) cycle (start → merge), review wait (sprint facts' definition), human wait (a stop → the next start of the same Issue), the waits by reason; GitHub reads capped (150 — an item past it has no PR facts and is named). Read only, no switch | 0 |
| `flow answer` | F1-5: a person's answer to a stop of **the flow's own item** (its last row in flow.json is `stopped`) — `--answer` (the stop's `answers:`), `--step`, `--note` (the note text), `--close-reason` (close-as-decided). `resume`'s own checks run first; then the answer waits in the flow's inbox (`flow/inbox/<N>.json`) and the supervisor runs `resume --answer` with it at its next item boundary, before every other new item (queue rank `answered`). Starts nothing itself. `/gld resume N --answer …` of such a stop while the flow runs goes to the same inbox (`resume` says so) — one Issue at a time | 0 in the inbox · 4 not the flow's stopped item / the answer refused |
| `flow queue` | `--json`: the queue as the flow would take it now — Ready Issues in order (`continue` this flow's own interrupted item, `answered` a stop answered through the flow, `triage-p1`…`triage-p3`, `ready`; then by number) with the action (`dev`, `continue`, `answer`), the skipped ones with their reason, the open engine pull requests (`gld/<N>`, `gld/evolve-<n>`, drafts too), the switches it read and the GitHub reads it made (at most 40). Read only, no switch | 0 · 4 GitHub did not answer · 4 before stage 4 |

**Skip reasons** (the Issue stays in the queue, not started): `excluded-kind` (`type:docs`, `type:chore`, a tracker
`guild:sprint` / `guild:flow`, a goal proposal `guild:proposal`, a lone `guild:child`) · `in-sprint` (a member of an
open sprint tracker) · `taken` (an open pull request closes it, `gld/<N>` on the remote without engine records here,
`guild:done`, or its run here already has a pull request) · `needs-human` (stopped here waiting for a person, or
`guild:needs-human`) · `attended-run` (a person's own `/gld dev`) · `engine-busy` (another engine of this repository
runs — one Issue at a time) · `dep-unmerged` (a `Depends on:` / `선행:` Issue is not closed as completed — no
stacking; one that could not be read counts as not merged) · `unsupported-epic` (`guild:children` with `features.epics`
off) · `retry-after` (a quota stop before its reset, a waiting epic; `until` says when). `engine-busy` and
`retry-after` pass on their own (the other engine ends, the time comes): the flow waits for them; every other reason
takes a person's act or another run's, and a queue of those alone is drained (1.4.3).

**One item boundary** (in this order — the flow's state while it waits): a stop asked → `halted:signal` · the engine's
files changed → `halted:engine-error` · outside the window → `waiting-for-window` · the quota resets within 4 h →
`waiting-for-quota` (later: `halted:quota`, run it again after the reset — another account is a person's
`flow stop` and `flow run` in that account's environment) · the base of a new default-branch sha is red →
`waiting-for-base` (a day: `halted:base-red`) · open engine pull requests ≥ `--max-open-prs` → `waiting-for-merge` (a
day: `halted:backpressure`) · stops waiting for a person ≥ `--max-human-waits` → `waiting-for-human` (a day:
`halted:human-queue`) · spent + $36.88 > `--max-usd` → `halted:budget` · `--max-issues` items → `finished:max-issues`
· the queue is empty → `idle` (`--idle-exit`: `finished:drained`); empty but an Issue is skipped `engine-busy` /
`retry-after` → `idle` without draining (a day: `halted:idle-wait`) · else the head of the queue starts (`running`).

**After an item**: `done` / `closed` reset the failure count; an engine-caused stop (`codes.stop_cause` engine) or a
`failed` item adds one — two in a row: `halted:failure-streak`; a stop the Issue demands (a person's question) and a
`refused` / `blocked` item add none (the flow goes on with the next item). A canary / self-check stop:
`halted:boundary`. A flow and a sprint hold the same repository lock — never both at once.

**Checkpoints** (F1-6): every `--every` done / closed items (default 5) close a segment — nobody is asked and the flow
goes on: `flow/segments/<k>.json` (the segment's items as `sprint report`'s members, its waits by reason, the most open
engine pull requests counted, cost), one comment on the flow tracker (`<!-- guild:flow:checkpoint -->`: numbers and
codes only, this repository's engine incidents as a list, `engine.py records stale` named — nothing removed), and
`evolve_due` in flow.json: true when `engine.py evolve signals` has at least 5 unprocessed signals and no
`gld/evolve-<n>` pull request is open. With `features.flow-evolve` off (the default) the flow only shows it (status,
the comment, the feed); `/gld evolve` stays a person's (or the attended conversation's with `--retro`).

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
