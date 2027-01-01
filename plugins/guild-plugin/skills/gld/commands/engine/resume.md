# RESUME — stage-1 engine (`/gld resume <N>`)

**The one way to answer the engine.** A stopped Issue (`needs_human`) waits for a human
answer; an engine that died mid-step (killed, machine slept) is restarted from that step.
Resume works on the same machine only (the engine state lives in `~/.gld/`).

`$1` = Issue number.

> **Output language**: everything you say to the human — narration, the stop you relay, the question you ask, the
> summary — is in `config.language` (`.claude/guild/harness.json` `language`, `_handoff.md` Section K), even though this
> file and the engine's own output are English: translate what the engine prints when you relay it. Machine tokens
> (commands, flags, answers, reason codes, labels, paths) stay as they are.

> **Bash**: one command per Bash call (`<<SKILL_DIR>>/commands/atoms/_bash_rules.md`). Never read
> `engine.log` or `~/.gld/records/` into the conversation.

---

1. Resolve `owner/repo` (its own Bash call):
   ```bash
   gh repo view --json nameWithOwner -q .nameWithOwner
   ```
   Then, before the human is asked anything, the preflight of `commands/engine/dev.md` step 1.2 (1.5.14 N10 · N11,
   its own Bash call, the same handling: exit 4 → the failed check and its `fix:` line, stop; `warn` lines — `hook`,
   `harness-version` — told, blocking nothing) — a stop answered days later meets an expired login at the engine's
   first GitHub read otherwise, and the answer would be asked again:
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py preflight --repo OWNER/REPO --checkout .
   ```
   When the `gh repo view` above failed, run it without `--repo` (`… preflight --checkout .` — the repository from
   the checkout's `origin`), relay its `fix:` line and stop.
2. Read what waits (read-only, inside the sandbox is fine):
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py status --repo OWNER/REPO --issue N
   ```
   - `no engine state` → nothing to resume; suggest `/gld dev N`. Stop.
   - `Epic …` (1.1.0: the Issue is an epic parent) → `commands/engine/dev.md` section 4: without an answer the
     engine looks at the children again; an answer only for the stop it shows (`--answer` with one of its answers).
   - `engine running` → an engine is already on it; follow `commands/engine/dev.md` section 2. Stop.
   - `the engine died while … was running` → resume WITHOUT an answer (step 3 without
     `--answer`/`--note-file`).
   - `waiting for #… to be merged` (1.5.7 P5, reason `prerequisite-wait`) → resume WITHOUT an answer (step 3 without
     `--answer`/`--note-file`): the engine reads the prerequisites again (`commands/engine/dev.md` section 3) — ask
     nothing unless the human said themselves that they want to decide the plan gate now.
   - `stopped: needs_human …` with `answers: …` → ask the human exactly as
     `commands/engine/dev.md` section 3 describes (reason, step, the leader recommendation when
     shown, allowed answers, optional note).
   - `stopped: needs_leader …` (stage 2, `waiting for the leader`) → do not ask: resume WITHOUT
     an answer — the engine calls the leader again (an `--answer` is refused).
3. Answer and restart the engine **outside the sandbox** (`dangerouslyDisableSandbox: true`
   unless the engine pattern is in `sandbox.excludedCommands` — `commands/engine/dev.md` step 1.3):
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --answer ANSWER --note-file NOTE_FILE
   ```
   `close-as-decided` also needs `--close-reason completed|not-planned` (the note file is the
   closing comment). `--step` also names the step of a `skip` answer, `--template` another template
   for `plan` (stage 3 — `commands/engine/dev.md` section 3), `--add STEP` (repeatable, `plan` only) a catalog
   step that plan adds — e.g. the step the leader's recommendation names. A `not-reproduced` stop and a `plan-gate` stop
   whose note starts `bug-without-repro-red:` are answered as `commands/engine/dev.md` section 3 ("A bug Issue
   keeps its red reproduction") says — the engine never concludes "already fixed"; the human does. Exit 4 → the answer was refused (nothing changed): show the line and ask
   again. Exit 3 → locked. Exit 0 → continue with `commands/engine/dev.md` section 2 (wait) — except
   1.4.0 F1-5: when N is a stopped item of this repository's **running flow** (`features.flow`), the engine prints
   `… the answer went to the flow's inbox …` and starts nothing: the flow runs the answer at its next item boundary
   (one Issue at a time). Say so and follow it with `python3 -I <<SKILL_DIR>>/engine/engine.py flow status --repo OWNER/REPO --wait 540`
   (`commands/engine/flow.md`), not section 2.

## Answers

Every answer a human may give. The stop's own `answers:` line (status, the stop comment) is the list for THAT stop —
offer only those; this table says what each one does (details: `commands/engine/dev.md` section 3). It is held equal
to the engine's human answers by `tests/test_docs_sync.py`.

| Answer | At | What it does |
|---|---|---|
| `rerun` | most stops — `blocked`, `on-fail-exceeded`, `done-gate`, `plan-gate` (analyze again), a mechanical stop once its cause is fixed (`engine-error`, `infra-stop`, `secret-detected`, …), `issue-closed` once the Issue is open again, `base-pr-closed` once the base pull request is open again | runs the stopped step again, or the earlier step `--step` names; a human's rerun is a new decision — the failure counts start again |
| `replan` | `blocked`, `on-fail-exceeded`, `soft-budget`, `session-limit`, `output-format-twice`, `new-collaborator-comment` | back to the plan gate (only once the plan step is done) |
| `plan` | `plan-gate` | goes on with the plan — the analysis type's template or `--template NAME`, `--add STEP` for a catalog step |
| `approve` | `done-gate` | goes on to the pull request |
| `continue` | `new-collaborator-comment`, `pr-review`, `irreversible-change` (approves exactly the changes shown), `step-add-limit` / `step-removal-request` (declines the waiting requests), `absolute-limit` of the budget at a step with no LLM session | goes on from the same step |
| `skip` | `step-removal-request`, only while a step may be skipped | skips the step `--step` names (a catalog step not yet run, never a mandatory gate or a template step) |
| `close-as-decided` | `plan-gate`, `blocked` before any developer step ran, `not-reproduced`, an epic's `integration-gap` | closes the Issue — `--close-reason completed\|not-planned`, the note is the closing comment; no pull request |
| `escalate` | every stop | leaves the Issue stopped; the human takes over outside the engine |

1.2.0: `once-more` and `split` are the leader's answers at a limit it reached (`features.leader-limits`); a human never
gets that stop — when the leader does not settle it, the human gets the stop it came from, with that stop's answers.

`--allow-test-change` (stage 4, with `--answer rerun --step STEP` — or with `--answer plan` / `--answer replan`
and no `--step` — and `--note-file`; one per file) is a
human's permission to change a base test file — `commands/engine/dev.md` section 3 says when. With
`--answer plan [--template NAME]` at a `plan-gate` stop it is given ahead — also the case where the analysis says
`changes: tests-only` and the leader escalated because no acceptance criterion requires the test change (1.1.5:
when one does, the leader plans it itself with `allow_test_changes`): the same per-file, content-only
permission, so the run does not block later at `verification-frozen`. **Write the
file names in the note** (with why each may change): the developer of the rerun learns them from the note's
`leader-decision.md` and the session's `GLD_ALLOWED_TEST_CHANGES` (since 1.1.3), its reviewers from their
allowances section (1.1.5); the list also goes to the engine's checks and the PR. A member
of a sprint that stopped is answered here like any other Issue; then `/gld sprint run` goes on.

`--pr-review` (after the PR) and `--dismiss` with `--reason-file` (overrule a review's block) are the
two resumes without an answer — `commands/engine/dev.md` section 3 says when they apply.

**Human evidence (1.3.0, `features.human-evidence`).** A `human-evidence` stop is a request for a PERSON to run a
reproduction outside the sandbox (a browser test the sandbox cannot start). The person runs the engine's helper in
their own terminal — never you, never from this conversation (it refuses without a terminal):

    python3 -I <<SKILL_DIR>>/engine/engine.py evidence run --repo OWNER/REPO --issue N

It shows the files and the command, runs them only after the person types the request id, and leaves an envelope in
the engine records; you never make, edit or read that envelope. The helper attaches it itself (`attach now? [Y/n]`);
when the person answers no and later gives you the path it printed, pass exactly that path:

    python3 -I <<SKILL_DIR>>/engine/engine.py resume --repo OWNER/REPO --issue N --evidence PATH

`--evidence` stands alone (no answer, step or note). The engine checks the envelope (refused → nothing changed: show
the line) and judges the logs itself. The stop's own answers stay: `rerun` (the stopped step again — a new request
when the branch moved; `--step` the author step needs a note that says how the evidence is made instead) or `replan`.

The note goes to the next attempts' `leader-decision.md`; `issue.md` is rebuilt from
GitHub at every resume. The engine applies §4.4-3 on its own: anything changed by hand
since a review or run step makes that step run again before the PR.
