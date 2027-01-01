# DEV — stage-1 engine (`/gld dev <N>`)

**Stage 1 of the redesign: the gld engine runs the Issue, not this conversation.** The
engine (`<<SKILL_DIR>>/engine/engine.py`) reads a fixed procedure (start procedure +
feature template), starts every role as its own `claude -p` session, runs the named
checks under `srt`, judges by facts it collects itself, and opens the PR. This
conversation only **starts the engine, waits, and relays stops to the human**. There is
no leader in stage 1: every place a leader would decide stops as `needs_human`, and the
human answers through the resume flow below.

`$1` = Issue number. `$2 $3` = `--base <PR>` (1.5.11, optional): a person's own stack — the Issue starts on the head
branch of the open pull request `<PR>` of this repository and the engine's pull request targets that branch (§5).
Anything else after `$1` → `FAIL: unknown argument — valid: --base <PR>`; a `<PR>` that is not a number (`123` or
`#123`; a branch name is not taken — open a pull request for it first) → the same FAIL.

> **Output language**: everything you say to the human — narration, the stop you relay, the question you ask, the
> summary — is in `config.language` (`.claude/guild/harness.json` `language`, `_handoff.md` Section K), even though this
> file and the engine's own output are English: translate what the engine prints when you relay it. Machine tokens
> (commands, flags, answers, reason codes, labels, paths) stay as they are.

> **Bash**: one command per Bash call, no `&&`, no `$(...)` (`<<SKILL_DIR>>/commands/atoms/_bash_rules.md`).
> **Never** read `engine.log` or any file under `~/.gld/records/` into the conversation — the
> status command prints the short summary that is needed (§7.3: engine logs do not flow
> into the conversation).

---

## 1. Start the engine

1. Resolve `owner/repo` (its own Bash call) and hold the literal value:
   ```bash
   gh repo view --json nameWithOwner -q .nameWithOwner
   ```
   It fails (gh not logged in, an expired login, an account that cannot see the repository) → do not guess and do
   not look at the credential: run step 2's preflight without `--repo` — it takes the repository from the checkout's
   `origin` — relay its failed check and `fix:` line, and stop:
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py preflight --checkout .
   ```
2. Resolve the repository root (the main checkout) the same way and hold it:
   ```bash
   git rev-parse --show-toplevel
   ```
   Then, before anything starts, whether this machine's gh can read the repository (1.5.14 N10) and what this
   checkout's Guild setup lacks (1.5.14 N11) — its own Bash call; inside the sandbox is fine, it only reads:
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py preflight --repo OWNER/REPO --checkout REPO_ROOT
   ```
   Exit 0 → go on; each `warn` line is told in one line with its `fix:` (it blocks nothing): `hook` — the commit
   gate's git hook is not in place (a fresh clone: `.git/hooks/` is not tracked) → `/gld update` reinstalls it, or a
   hook manager's own install (`lefthook install`, …) when the line names one; `harness-version` — the harness is
   older than the plugin → `/gld update`, or newer → a newer plugin exists, update it (`/plugin` → marketplace
   update). Never run the fix yourself — installing is the human's. Exit 4 → tell the human the failed check and its
   `fix:` line in one line (which account to log in with, one with write access, a `GH_TOKEN` to renew, the network)
   and stop — the engine would fail at its first GitHub read or write. Any other exit → relay its last line and stop.
   ⚠ Never look at the credential yourself: no flag on `gh auth status` and no other command that reads or prints a
   token (`_bash_rules.md`).
3. Start the engine **outside the conversation's sandbox** (F4 — inside it the engine's own
   srt self check fails with `listen EPERM … srt-mux`). If the user settings list the
   pattern `python3 -I <<SKILL_DIR>>/engine/engine.py:*` under `sandbox.excludedCommands`,
   run it normally; otherwise run this ONE Bash call with `dangerouslyDisableSandbox: true`
   (the human approves it once):
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py dev --repo OWNER/REPO --issue N --checkout REPO_ROOT
   ```
   With `--base <PR>` given (§5), add it as the last two words: `… --checkout REPO_ROOT --base PR`.
   The command detaches the engine and returns at once with exit 0, printing the engine
   log path. Exit 3 = another engine holds this Issue (a sprint member included) — other
   Issues of the repository may run at the same time; report the `locked:` line and stop. Exit 2 = a usage error in the line above.

## 2. Wait for the engine

Repeat this Bash call (each waits up to 9 minutes; read only its short output) until the
output no longer says `engine running`:
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py status --repo OWNER/REPO --issue N --wait 540
```
Its exit code is the engine's once it has finished. Stage 4, a new Issue: its own stage labels (`guild:analyze` … `guild:qa`) left by an earlier run without engine
records here are taken off and the work starts from analyze — the engine labels it again itself.
A `- notice:` line (stage 4: the Issue is a child of an
epic — `guild:child`; it runs as a single Issue) is relayed to the human once, as it is, with the parent's
number and state it names; it asks nothing and changes nothing. An epic (1.1.0, `features.epics` on): section 4.
1.5.7, `features.triage-auto` on (with `features.triage`): a run that made new follow-up Issues holds one triage meeting
after its Issue is released (outside a sprint or flow — their supervisor does it then, 1.5.7 a flow's item too, or nobody; paid sessions, at most
the settings' `triage_meeting_max_usd`, default $3; it writes only comments and guild labels — it closes nothing). Its result is final before that: the exit code and the PR or stop
are the run's, never the meeting's — relay them as below and say nothing about the meeting.

| exit | meaning | what to do |
|---|---|---|
| 0 (and `engine running`) | still running | call it again |
| 0 | finished — the PR line shows the pull request | report the PR and stop |
| 10 | stopped `needs_human` | run section 3 (1.5.7: an `infra-stop` whose note begins *GitHub did not answer*, *the sandbox (srt) did not start the command* or *the git remote did not answer* is an outside failure that may pass — say so and that `rerun` once it answers continues; it is no engine error) |
| 11 | stopped `needs_leader` (stage 2 only): the leader could not be reached — a quota stop past the wait limit, an infra failure of its session, or a judgment fact the engine could not collect | do **not** ask the human for an answer; tell them the leader will be called again and run `resume` without `--answer` (section 3, "Stage 2") once the cause is gone (quota reset, network) |
| 4 | the engine refused to start (self check, closed Issue, settings, a leftover worktree; stage 4 also a leftover `gld/N` branch or open PR on the remote without engine state here — removing it is the human's; and `unsupported-epic`: the Issue is an epic (`guild:children`) and the repository switch `features.epics` is off — say *"이 저장소는 에픽 기능이 꺼져 있음(`features.epics`) — 자식을 하나씩 `/gld dev <자식>`"* (or the epic has a single-Issue engine run of its own — the line says so); with the switch on a child whose sibling it depends on is not merged is refused without a code — relay the line (it names `/gld dev <parent>`, which stacks the children, or the sibling to merge first; 1.5.11: or `/gld dev <child> --base <the sibling's PR>`, a person's stack — §5); `open-closing-pr`: an open pull request on any branch already closes the Issue and this machine has no engine record of it — name the pull request(s) from the line and say the human reviews and merges or closes them first, the engine does not start a second one; `done-unconfirmed`: the Issue carries `guild:done`, is open, and no open pull request closes it — ask the human to close it when it is done or to remove `guild:done` to develop it again; 1.4.0 G1, any stage, without a code: the Issue carries `guild:proposal` — work the engine proposed that no person adopted yet: say *"엔진 제안 이슈입니다 — 채택하려면 `guild:proposal` 라벨을 떼고 다시 `/gld dev N`"*) | show the `refused:` reason from `status --json` (`last_events`) and stop. A self-check failure means the engine ran inside the sandbox: register the pattern from step 1.3 or approve the unsandboxed call, then run `/gld dev N` again |

## 3. A stop: the resume flow (same conversation)

The status output shows the stop reason, the step and the allowed answers. **Attended**
(default): put the reason, the step and the allowed answers to the human with
`AskUserQuestion`, plus an optional note. **Unattended** (`GLD_UNATTENDED=1`): do not ask —
report the stop and end; the Issue stays stopped until a human runs `/gld resume N`.

A `prerequisite-wait` stop (1.5.7, `features.prerequisite-wait` on, stage 4) is not a question: the plan gate found the
Issue's named prerequisites (`prerequisite: open — #N` of the analysis, else its `Depends on` line) all still open, so it
waits — no `guild:needs-human` label, status says `waiting for #N to be merged`. Do **not** ask the human; say
*"선행 #N 이 머지될 때까지 기다림 — 머지 뒤 `/gld resume N`(답 없이)"* and end. `resume` WITHOUT an answer looks again
(one GitHub read): all merged → it starts again from analyze on the merged base (exit 0 path, section 2); one closed
as not planned / a pull request closed without a merge → the usual plan-gate stop for a person (exit 10 again with
reason `plan-gate`); still open → it waits on, nothing else happens. A human who wants to decide anyway answers it
like a plan gate (`plan`, `rerun`, `close-as-decided`, `escalate`).

A `canary-failed` stop means the boundary canary of this CLI version and render template (I9)
did not pass. The engine runs a missing one itself (haiku, cents, `canary` lines of log.jsonl),
so the stop's note says which probe failed — and the
engine never repeats a failed one. It is never answered with a rerun of the step alone: show the
human the note, tell them that the PAID role canary has to run again by hand (outside the
sandbox, as in step 1.3; with the repository's `.claude/guild/config.json` as its config file
when that has sandbox exceptions; it writes `~/.gld/canary/`), and only with their go-ahead run
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py canary
```
Exit 0 = every canary passed → `resume … --answer rerun`. Exit 4 = a canary FAILED: a
security boundary did not hold — report the `FAIL` lines and stop (do not resume).
When the note names the code-mode option (the repository has `features.code-mode` on: a judge or writer session
queries the code with `gldq`), the canary that failed is the code-mode judge's — its own template and record, which
the plain command does not run. With the same go-ahead run it instead:
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py canary --role-class judge --code-mode
```
(The code-mode option is the judge class only; with the work class or the srt-only option it is refused, exit 2.)
A code-mode replay run needs the same record and names the same command when it is missing.

Answers in stage 1 (the human sits in the leader's seat, §6.3):
- `rerun` — run the stopped step again (or an EARLIER step given with `--step`); after a soft-budget
  stop it is allowed once per round. A human's `rerun` / `replan` is a new decision: every step's
  `on_fail` count starts again from there (1.1.6), so `rerun` after `on-fail-exceeded` is always there.
- `continue` — after a new collaborator comment: go on from the same step.
- `plan` — after the plan-rule stop: go on with the fixed feature template.
- `escalate` — leave the Issue stopped; the human takes over outside the engine. It is the
  only answer for `absolute-limit`, `rule-unfillable`, `format-mismatch` (and `stable-label` in a record of an
  engine before the single name). One exception (1.1.11): an `absolute-limit` the BUDGET reached at a step
  with no LLM session — a `run` step, `create-pr`, `create-followups` (an engine before 1.1.11 stopped there) —
  also takes `continue`, which runs that step; the budget no longer stops those steps, the attempts cap still does.

**Stage 2** (the engine runs with the leader — `status` shows `leader decisions`): the leader
answers every judgment itself (plan-gate, done-gate, blocked / failure stops, soft budget, new
collaborator comments) inside the engine. A human is asked only when the stop is
`needs_human`; then the status output also shows the **leader recommendation** (answer, step,
reason, note) and, when the leader could not answer, `the leader could not answer: <code>`.
Put the recommendation first in the `AskUserQuestion`, then the other allowed answers — the
human may pick any of them (they sit in the leader's seat; the engine's narrowing of the
leader's answers does not apply to them). Stage-2 answers on top of the stage-1 ones:
- `plan` — the plan-gate: go on with the feature template (the engine writes revision 2 of the
  procedure).
- `close-as-decided` — the plan-gate, and (stage 3) a `blocked` stop before any developer step has
  run: the work is already decided or done; needs `--close-reason
  completed|not-planned` and the rationale as `--note-file` (posted as the closing comment —
  the engine closes the Issue, skips the rest, makes no PR).
- `approve` — the done-gate: go on to the PR.
- `replan` — go back to the plan-gate (only after the plan step is done).
- `rerun` at the plan-gate re-runs `analyze`; at the done-gate any earlier role / run step
  (`--step`).
A `needs_leader` stop is never answered by a human: `resume` without `--answer` calls the
leader again (an answer is refused, exit 4).

**Stage 3** (issue types and risk handling): the same flow, with these stops on top. `status` also
lists the role requests and how they ended, irreversible changes, retry raises, included fixes,
follow-ups and (public repository) the security findings - relay those lines with the stop.
- `irreversible-change` - a human decides, the leader is never asked: show each change (category,
  code or path, step). `continue` approves exactly what is shown (the same change is not asked
  again, a new one is); `rerun` runs the step given with `--step` again without that change (put
  the instruction into the note).
- `step-add-limit` (after a leader escalate) - roles asked for more steps than the plugin allows:
  `continue` declines the surplus requests. The limit itself cannot be raised for one Issue.
- `step-removal-request` (after a leader escalate) - a role asked to drop a step: `continue`
  declines it.
- `skip` — step-removal-request only: skip the step given with `--step` (only a step the catalog
  added and that has not run; a mandatory gate or a template step cannot be skipped).
- `plan` at the plan-gate takes the template of the analysis type; `--template` names another
  (`feature`, `bug`, `refactor`, `refactor-net`, `safety-net`). `--add STEP` (one per step) adds a catalog
  step to it - when the leader recommends adding a step (a role's request waits for the plan), pass it, or the
  step does not run (the engine prints the requested steps left out). A stop note `templates unusable: …` says
  which ones this repository cannot run and why (usually a missing path rule or role file).
- 1.5.7, `features.bug-route` (on by default; needs `disclosure` and `risk-to-leader`): an analysis that says
  `type: bug` with a fix that changes no production code is offered another template in place of `bug`, and the
  leader plans it — `changes: tests-only` (only existing tests change: a test's own wait, isolation or order, an
  out-of-date expected value) the `refactor` template, `docs-only` / `config-only` (with `stage-select`) `feature`.
  The bug template's reproduction would be the file the fix changes, or nothing a fix could turn green, so `repro-red`
  could never pass (omc #706 ended in a person's `rerun analyze`). The developer declares `fix-without-repro` (and each
  changed test); the PR lists them. When no template of that row can run in the repository (or the Issue already
  runs `bug`), `bug` as before.
- 1.5.7, `features.additive-schema` (off by default; a repository opts in): an analysis whose only high risk of the
  human kinds is `additive-schema` (a new table or column only, a migration test, its `## Schema change` section)
  reaches the leader's plan gate instead of a `risk-high` stop for you; the plan must add `data-design` and
  `data-review`. The PR lists the schema change first. A later stop `irreversible change: hard-to-revert
  destructive-migration <file>` is the engine's check of that word — the branch's diff drops, renames or alters
  what exists (the note and the PR line quote the line): answer `continue` when the hit is wrong (a comment, a test
  setup), otherwise `rerun` with `--step` the step that wrote it and the instruction in the note. Off, `additive-schema` is a human's like
  `data-migration`.

**A bug Issue keeps its red reproduction** (readiness E4, both modes; the leader never answers these):
- `plan-gate` with a note starting `bug-without-repro-red:` — the Issue is a bug Issue (a bug label such as
  `type:bug`, or an analysis of it recorded `type: bug`) and the leader planned (or was offered only) a template
  without a `repro-red` step, e.g. `safety-net`. The leader's wish is shown as its recommendation. Show the note
  and ask: `plan --template bug` (keep the reproduction), `plan --template <other>` (the human accepts the switch),
  `rerun` (analyze again), `close-as-decided` (already done — with `--close-reason` and the rationale), `escalate`.
  A human's `rerun --step analyze` starts the analysis over: earlier `type: bug` analyses and a bug procedure
  planned before it stop counting (a bug label still counts — remove it if the Issue is no bug any more).
- `not-reproduced` at `repro-red` — the reproduction test was not red twice on the code before the fix after every
  reproduce retry. The engine does **not** decide why (already fixed / the test is wrong / not reproducible here).
  The note lists the reproduction test, the run results and the commits on the recorded base since the Issue was
  written that touched a related file (the full list is `not-reproduced.md` in the Issue's engine records). Relay
  the note as it is and ask: `close-as-decided --close-reason completed` (already fixed — the rationale names the
  commit; the engine closes the Issue, no PR), `rerun --step reproduce` (reproduce again — the note says what the
  reproduction missed), `rerun --step analyze`, or `escalate`. There is no `continue`: a fix without a red
  reproduction is not offered.
- `issue-closed` - someone closed the Issue on GitHub while the engine was running; it stopped before the next
  step (nothing more is pushed or opened). Ask whether the Issue should still be developed: when the human
  reopens it, `rerun` (no `--step`: the stopped step runs again); otherwise `escalate` (the engine stops for good
  — the branch and any pull request stay for the human).
- `base-pr-closed` (1.5.11, a person's own stack only — §5) - the pull request the human chose as the base was closed
  without a merge, or merged into a branch that is neither the default branch nor the one it targeted at the start;
  it stopped before the next step. The base is the human's choice, so it is never the leader's: closed → when the
  human reopens `<PR>` (and this Issue's pull request, if GitHub closed it with the deleted branch), `rerun` (no
  `--step`); merged elsewhere (a merged pull request does not reopen) or not reopened → `escalate` (then
  `/gld rollback N` and start again as a plain `/gld dev N` or on another pull request).

**Stage 4**: while an Issue waits for a human it carries the label `guild:needs-human` (the engine sets and
removes it). One more human-only answer, never the leader's and never yours to suggest:
- **A human allows a base test file to change** — at a `blocked`, `on-fail-exceeded` or (1.1.6) `done-gate`
  stop where a check refused it (`verification-frozen`, the safety-net checks, the commit gate — any template
  since 1.1.6): `rerun` of the work step with one
  `--allow-test-change` per file (no glob) and the human's reason as `--note-file` — the note names the
  files and why (the rerun's developer reads it as `leader-decision.md`; nothing else tells it). Only the content of
  exactly those files may change (an import line with them); deleting, renaming or a safety-net file stays refused, the
  test-change review still runs, and the PR lists the files as allowed by a human. Offer it only after
  the human said which file and why. When the human names the files earlier — answering a `plan-gate` with
  `plan`, or a `blocked` / `on-fail-exceeded` stop with `replan` — pass them there (no `--step`): a file
  written only in the note is not allowed, and the work step stops on it again.
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --answer rerun --step STEP --allow-test-change PATH --note-file NOTE_FILE
python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --answer plan --allow-test-change PATH --note-file NOTE_FILE
```

**The e2e browser** (1.4.2, `sandbox_exceptions.browser` of the repository settings, macOS): the engine starts a
Chromium beside every run of the `e2e` command — the `e2e` step, a reproduction inside `commands.e2e.collects`
(`features.e2e-evidence`), the base check — and the command, still in the sandbox, connects to it. Nothing to do in a
run. A `refused:` line at the start that says `Playwright X.Y.Z is not installed for the engine — run: …` is the human's
one-time install on this machine: show the command, and run it only with their go-ahead (it downloads a package and a
browser, outside the sandbox), then `/gld dev N` again. `browserType.connect … 428` in a red e2e log means the
repository's Playwright is another version than the one in the settings: the human changes
`sandbox_exceptions.browser` by a pull request. The engine's settings are the human's — never edit the exception
yourself, and never answer an e2e stop by running the tests outside the sandbox.

**A person's run outside the sandbox** (1.3.0, `features.human-evidence`, off by default — a human-only stop, the
leader is never asked): `human-evidence` at `repro-red` (expect red) or at `test` (expect green, after the fix) — the
reproduction is a browser test the sandbox cannot start, so a PERSON runs it with the engine's evidence helper. This is
a run request, not a question: do not offer an answer first. Relay the stop as it is (step, expect, request, the
command, "written by a role, runs OUTSIDE the sandbox") and the helper line `status` prints, and tell the human to run
that line **in their own terminal** — never run it yourself (it refuses without a terminal), and never write, edit or
read the envelope it leaves. The helper attaches the result itself; when the human says no there and later gives you
the path it printed, pass exactly that path, nothing else (`commands/engine/resume.md`, `--evidence`). The engine
checks the envelope and judges the logs — the human never says red or green. Only when the human does not want to run
it: `rerun --step <the author step>` with a note that says how the evidence is made instead (e.g. a test-runner
reproduction), `rerun` (no `--step`: the stopped step again — a new request when the branch moved), or `replan`.

**1.2.0 switches** (the repository's `features` — README "Feature switches"; `commands/engine/resume.md` "Answers"
lists every answer). They change which stops reach a human, never how one is answered:
- `risk-to-leader` (with `disclosure`): a risk-high analysis of no level-3 kind, a split proposal, an open prerequisite
  and a bug Issue planned without a red reproduction are the leader's to plan; a reproduction that was not red is an
  `on-fail-exceeded` stop for the leader instead of `not-reproduced`. A human gets them only after the leader
  escalated — with its recommendation, like any leader stop. The level-3 kinds and `irreversible-change` stay a human's.
- `leader-limits`: at a cap (the on-fail reruns, the catalog adds of a review round) the leader decides once more —
  `once-more` or `split` are ITS answers. When it escalates, the human gets the stop the cap came from
  (`on-fail-exceeded`, `step-add-limit`) with that stop's answers; never offer `once-more` or `split`.
- `stage-select`: the plan may leave `design`, `review-design` or `qa` out (the analysis, the leader's drop) — status
  shows them skipped; a change that needs one puts it back on its own. Nothing to answer.
- `disclosure` with `allow-test-change` / `allow-config-change` / `allow-foreign-file`: a declared change of that kind
  is no stop — the done-gate leader judges it and the PR lists it; an undeclared one goes back to the developer once.
  The human-only `--allow-test-change` above stays for the refusals the switches do not cover.
- `delete-orphan-goldens` (1.5.0, with `allow-test-change`): a golden only the deleted / changed tests of the Issue
  named goes with them as a declared `golden-orphaned` item — no stop, no `--allow-test-change` (an allowance still
  never covers a deleted file). A golden something else still names stops as before.
- `plan-decision-reuse` (1.5.7): after the human answered `plan` at a plan-gate, the next plan-gate of the same
  Issue (a rerun of `analyze`, a PR review, `/gld rollback` and a new `/gld dev`) whose analysis has the same type and
  the risk kinds and acceptance criteria decided then, or fewer, goes to the leader with that decision (its note, the
  template and the `--add` steps) instead of to the human again — the log says `human-decision-reused`. A changed or
  new criterion, a new risk kind or another type is a `plan-gate` for the human as before. So the note of a `plan`
  answer is the instruction a later plan-gate keeps: put in it what should hold the next time too.
- `plan-notes-to-done-gate` (1.5.7): the acceptance criteria a `plan` note names (`AC #2 goes to a follow-up`) are
  kept with their text; the done-gate leader sees the note and may approve with such a criterion left `unmet` when
  the note deferred it — only an AC the note named whose text did not change since. The engine opens one follow-up
  Issue for them and the PR's AC section says they are not in it. So write a deferral in the `plan` note with the AC
  ids; a criterion the note does not name is a rerun or a question at the done-gate as before.
- `test-change-reuse` (1.5.8): an `--allow-test-change` given while the switch is on keeps each file's content at
  the base. After `/gld rollback` and a new `/gld dev`, when the `verification-frozen` check would fail only on files
  allowed that way, with the same base content (the same files or fewer), the engine allows them again before the
  check runs — the log says `human-decision-reused` (kind `test-change`), the PR names the earlier decision. One file
  more, a deletion or rename, or a file the base changed since: nothing is carried, the stop of before.
- `done-approval-reuse` (1.5.8): a done-gate `approve` given while the switch is on keeps the analysis it was
  given on, the HEAD and the criteria the leader had left `unmet`. When `--pr-review` brings the Issue back to the done
  gate with the same analysis (type, risk, risk kinds, every criterion's text), no new plan and nothing irreversible
  detected, the done-gate leader gets that approval and what changed since and may approve on your grounds — `unmet`
  only for a criterion you approved over; the log says `human-decision-reused` (kind `done-gate-approve`). A change
  beyond the review is judged on its own: a rerun, or a question about that new thing only.

After the pull request (stage 3), only when the human asks for it:
- **PR reviews**: `--pr-review` (no answer) — the engine fast-forwards to commits people pushed on
  the PR branch, hands the collaborators' new reviews and comments to the leader and updates the
  SAME pull request when a step has to run again; nothing new → it ends at once. Branches that
  diverged stop as `remote-diverged` (a remote branch that is only ahead — "Update branch", a person's push — is
  fast-forwarded and verified again, also when the engine updates the pull request without `--pr-review`).
  A commit a person made in the Issue worktree itself while the engine was not running (from the head the last run
  left) is a person's the same way on any resume (1.5.7 Q2): no step is charged with it, the final verification
  sees it, and `--pr-review` counts it as a new commit.
- **A human overrules a review**: when a review's block stopped the Issue (`on-fail-exceeded` at
  that review step, `needs_human`), `--dismiss` with the review step id and `--reason-file` with
  the human's own reason (it is shown in the PR). It counts for that HEAD only; a red run, a
  mandatory check or a boundary stop can never be dismissed. Never suggest it yourself — offer it
  only after the human said they disagree with the review.
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --pr-review
```
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --dismiss STEP --reason-file REASON_FILE
```

Write the human's note (if any) to a new file in a temporary folder with the Write tool,
then answer (outside the sandbox, as in step 1.3):
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --answer ANSWER --note-file NOTE_FILE
```
Add `--step STEP` for a `rerun` from an earlier step, `--close-reason completed|not-planned`
for `close-as-decided`, and `--reason CODE` (a leader reason code: `real-defect`, `simplify`,
`upstream-gap`, `transient`, `env-problem`, `needs-human-decision`, `already-decided`,
`acceptance-met`, `fits-template`, `analysis-gap`, `assumption-corrected`,
`comment-no-effect`, `step-too-large`, `repeated-failure`, `other`) when the human gives one.
Exit 4 = the answer was refused (the line says why — nothing changed); ask again. Exit 0 = the
engine continues: go back to section 2.

## 4. An epic (1.1.0 — `features.epics` on)

`/gld dev <parent>` of an epic (`guild:children`) starts the **epic engine** the same way (section 1): it holds the
parent's lock and runs the children (`guild:child` with `Parent Issue: #<parent>`) one after the other, each as its own
unattended engine — in their dependency order (`Depends on:` / `선행:` lines), a child on its unmerged sibling's
branch when that is the one stack top (a draft in a squash-only repository), at most 3 pull requests in one stack.
`status` of the parent shows `Epic … ` with one line per child (its state, pull request, base) and what it waits for.
It never asks inside a run: a child that stops stays stopped, the siblings that do not depend on it go on.

- exit 0 — every child is in the default branch and the integration check (a tech-lead review of the parent's
  acceptance criteria and a leader verdict) passed: the engine put `guild:done` on the parent and closed it. Report it.
- exit 10 — the epic stopped; the status line names the stop. Relay the children's lines and:
  - `epic-waiting` - it waits for `merge` (a child's pull request — the human merges it; in a squash-only
    repository then `/gld sprint sync` with `--epic <parent>`), `answer` (a stopped child: run `/gld resume <child>`
    for that child first), `outside` (an Issue outside the epic, another epic's child too, to be closed), `quota`,
    `window` or `halt` (a stop signal, a changed engine). Once something moved, `/gld resume <parent>` WITHOUT an answer
    looks at the children again — a look where nothing moved starts nothing and costs nothing. (1.5.13) It asks
    nobody: the parent gets no `guild:needs-human` for it and it counts in no person's wait (a child waiting for an
    answer carries its own); a later `flow run` looks at it again by itself (not the run it stopped in), and an
    `escalate` puts the label back — then it waits for a person.
  - `epic-no-children` - no child names the parent: split it first (`/gld plan <parent> --create`); only `escalate`.
  - `epic-unreadable` - the children's dependencies have a cycle (the note names them) or the child list was not read:
    after the bodies are fixed, `/gld resume <parent>` without an answer.
  - `integration-gap` - the integration check found gaps after the engine had already made its supplement children
    once (or it came to no verdict). Show the note and the leader recommendation; the answers are `rerun` (check
    again after a human fixed it), `close-as-decided` (accept the gap: the engine closes the parent; the human's note
    as `--note-file` is posted), `escalate`.
  The answer goes to the parent the usual way (`--answer` with one of the answers the status shows; no `--step`):
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --answer ANSWER --note-file NOTE_FILE
  ```
- `/gld dev <child>` by hand starts that child alone only when its dependencies leave it on the default branch — or,
  1.5.11, with `--base <PR>` on the pull request the human names (§5: the epic's order is then not checked).
- What a run would do now, read only (no write, no session):
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py epic check --repo OWNER/REPO --issue N
  ```

## 5. A person's own stack (1.5.11 — `/gld dev N --base <PR>`)

The human names an open pull request `<PR>` of this repository; the engine checks it before anything is made or paid
and refuses (exit 4, the `refused:` line says why — relay it) when `<PR>` is no pull request here, is merged (its work
is in its base: start without `--base`) or closed, comes from a fork, has the default branch or `gld/N` as its head,
sits on a branch that is neither the default branch nor the head of an open pull request (a chain of pull requests is
followed down to the default branch), would make a stack of more than 3 pull requests with this Issue's own, or GitHub
does not say whether merge commits are allowed. Otherwise:
- the Issue worktree is cut from `<PR>`'s head branch as origin has it now; every comparison (the review diff, scope,
  the frozen tests) is against that commit, so the parent's work is never this Issue's change; the analysis reads
  that the Issue is built on `<PR>` and the Issues `<PR>` closes (a dependency on them is met);
- the engine's pull request targets that branch; in a repository that allows no merge commit it is a **draft** (as an
  epic's stacked child) and its body carries the stack block naming `<PR>`;
- an epic child's refusal "depends on #D …, which is not merged" does not apply: the human chose the base;
- `/gld status N` shows `- base: pull request #<PR> …`; a resume keeps the recorded base (`/gld dev N --base <other>`
  on a started Issue is refused — `/gld rollback N` first).

When `<PR>` moves (each step looks at it before it runs):
- **new commits on `<PR>`** - nothing stops; once the engine finished and opened its pull request, the human runs
  `/gld sprint sync --issue N` (before that it answers `skipped … not-done`; it merges `<PR>`'s head into `gld/N`
  with a merge commit, verified, never a rebase or a force push — a `<PR>` that was force-pushed, reset or amended
  is `diverged`, the human's), then `/gld resume N --pr-review`;
- **`<PR>` merged into the default branch, or into the branch it targeted at the start** (a chain merged top-down) -
  before this Issue's pull request opens, the engine targets that branch (a `WARNING` line says so; the PR body says
  `<PR>` merged); after it, `/gld sprint sync --issue N` retargets it to the default branch (squash-only: merges the
  default branch in and marks it ready, as an epic's stacked child — `<PR>`'s commits pushed after the last sync are
  merged in first); merged into another non-default branch, the sync says `ambiguous` — the human's;
- **`<PR>` closed without a merge** (or merged elsewhere) - stop `base-pr-closed` (section 3).

