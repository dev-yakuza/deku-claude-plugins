# FLOW (router)

**The flow (1.4.0): one Ready Issue after the other, unattended, one at a time — no member table, no capacity.**
A sprint is a container with a goal; the flow is an endless queue. Both stay (a repository runs one of them at a
time: they share the supervisor lock). The engine decides what is Ready by code — an open Issue labelled
`guild:ready` (with `features.triage` on, also `guild:next-sprint`) — and starts the head of the queue with the same
engine run as `/gld dev`. The human reviews and merges every PR (INV1). This file only routes; each subcommand is its
own file or one engine call.

`$1` = subcommand · `$2…` = that subcommand's own arguments.

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md`. The engine side: `<<SKILL_DIR>>/commands/engine/flow.md`.
> **Output language**: all human-readable output in `config.language` (`_handoff.md` Section K). Machine tokens
> (`guild:*` labels, states, skip reasons, answers) stay ASCII.
> **Switch**: `flow run` needs `features.flow` in the engine settings (`.claude/guild/config.json`) of the default branch (off by default —
> the engine refuses and says so). `queue`, `status`, `stop`, `answer`, `retro`, `tune` read or answer only.

---

## Routing

| `$1` | Action |
|---|---|
| `run` | `commands/flow/run.md` — confirm once, start the flow supervisor; attended, stay and relay the stops it meets |
| `status` | one call, read only: `python3 -I <<SKILL_DIR>>/engine/engine.py flow status --repo OWNER/REPO` — relay its lines (state, the caps against their counts, the running item, the last items, the queue) |
| `queue` | one call, read only: `python3 -I <<SKILL_DIR>>/engine/engine.py flow queue --repo OWNER/REPO` — what the flow would take now and why the rest waits |
| `stop` | one call: `python3 -I <<SKILL_DIR>>/engine/engine.py flow stop --repo OWNER/REPO` — the running item ends first |
| `answer` | `$2` = the Issue: read its stop with `python3 -I <<SKILL_DIR>>/engine/engine.py status --repo OWNER/REPO --issue N`, ask the human exactly as `commands/engine/dev.md` section 3 describes, then pass the answer with `python3 -I <<SKILL_DIR>>/engine/engine.py flow answer --repo OWNER/REPO --issue N --answer ANSWER --note TEXT` — the flow runs it at its next item boundary (`/gld resume N` of such a stop does the same) |
| `retro` | `commands/flow/retro.md` — a checkpoint's metrics and, when evolve is due, `/gld evolve` |
| `tune` | the caps the checkpoints changed by themselves (1.5.0, `features.retro-tune`) — one call. `$2` empty: `python3 -I <<SKILL_DIR>>/engine/engine.py flow tune --repo OWNER/REPO` (read only; what the rules would have done so far: the same with `--dry-run`). `$2` = `revert` (`$3` = the adjustment `t:<segment>:<cap>`, default the last), `reset`, `freeze` or `unfreeze` (`$3` = the cap): the human's own word — run it as given (`commands/engine/flow.md`: `--id`, `--knob`), never suggest or add it |
| *(empty)* | route to **`status`** — read only. A bare invocation never starts anything |
| anything else | report the unknown subcommand and print the valid list above |

Resolve `OWNER/REPO` once with `gh repo view --json nameWithOwner -q .nameWithOwner` (its own Bash call).

## What the flow is not

- It does not pick work by judgment: nothing enters the queue without `guild:ready` (or a triage meeting's
  `guild:next-sprint`). Labelling an Issue `guild:ready` is the human's (or a later goal proposal's, G1) way in.
- It does not take `guild:ready` off: an Issue whose engine run opened its pull request keeps the label until the
  merge closes it, and the queue skips it as `taken` — its run on this machine has the pull request, an open pull
  request closes it (another machine's too), or `gld/<N>` is on the remote with no records here — so it is never
  started twice. Nobody has to take the label off; starting it again after a pull request was closed unmerged is a
  person's `/gld rollback <N>` (the engine's rollback, section E).
- It does not stack: an Issue whose `Depends on:` Issue is not merged waits (`dep-unmerged`; `dep-pr-open` while that
  Issue's pull request is open — the flow then stays idle for it instead of ending drained).
- It asks no new questions: a stop is the same stop `/gld dev` has; the flow goes on with the next item and the stop
  waits for a person (`needs-human`) — at most three at a time (`--max-human-waits`), then the flow waits too.
- It does not merge, and it waits when three engine PRs are open (`--max-open-prs`) — the reviewer's load is one.
- After the PR it only tidies and tells (1.5.6, `features.flow-aftercare`, off by default): a merged PR's Issue that
  GitHub left open is closed (never one a person reopened), its `guild:ready` / `guild:needs-human` / step labels come
  off, and a merge, a review asking for changes, new review comments, a failed CI run and a stop waiting for you are
  said in one flow tracker comment and a macOS notification. It never pushes, merges, retargets or deletes a branch.
- With it, the Issue worktree of a PR seen merged or closed is removed (1.5.9, `features.worktree-cleanup`, on by
  default — local only): never one with an uncommitted change or untracked file, one an engine runs on, a worktree that
  is not the engine's own `.gld-<repo>-<N>` on `gld/<N>`, or one with commits GitHub does not have (kept, and said);
  the branch `gld/<N>` always stays.
