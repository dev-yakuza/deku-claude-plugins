"""Engine command line (design §7.3, U18) — U18.

    python3 -I <plugin>/skills/gld/engine/engine.py dev    --repo owner/name --issue N [--mode attended|unattended] [--checkout DIR] [--base PR] [--foreground]
    python3 -I <plugin>/skills/gld/engine/engine.py resume --repo owner/name --issue N [--answer <answer>] [--step S] [--reason R] [--note-file F] [--close-reason completed|not-planned] [--template NAME] [--add STEP ...] [--foreground]
    python3 -I <plugin>/skills/gld/engine/engine.py resume --repo owner/name --issue N --pr-review | --dismiss STEP --reason-file F [--foreground]
    python3 -I <plugin>/skills/gld/engine/engine.py resume --repo owner/name --issue N --evidence ENVELOPE [--foreground]   (1.3.0 E2)
    python3 -I <plugin>/skills/gld/engine/engine.py status --repo owner/name --issue N [--json] [--wait SECONDS]
    python3 -I <plugin>/skills/gld/engine/engine.py evidence run --repo owner/name --issue N   (1.3.0 E2: a person, in a terminal)
    python3 -I <plugin>/skills/gld/engine/engine.py owned  --repo owner/name --issue N [--json]     (readiness T1 P5)
    python3 -I <plugin>/skills/gld/engine/engine.py taken  --repo owner/name [--json]               (readiness T1 P7)
    python3 -I <plugin>/skills/gld/engine/engine.py preflight [--repo owner/name] [--checkout DIR [--local]] [--json]   (1.5.14 N10: can gh read it? N11: the checkout's setup)
    python3 -I <plugin>/skills/gld/engine/engine.py rollback --repo owner/name --issue N [--apply] [--keep-remote] [--delete-remote] [--close-followups] [--json]   (1.2.0 RB1)
    python3 -I <plugin>/skills/gld/engine/engine.py rollback --repo owner/name --issue N --mark-reverted PR [--json]
    python3 -I <plugin>/skills/gld/engine/engine.py canary [--role-class work|judge] [--code-mode] [--srt-only|--no-srt] [--config FILE] [--model M] [--effort E] [--max-usd X] [--budget-probe] [--json]

`dev`/`resume` detach (lifecycle.spawn_detached) unless --foreground, print the engine
log path and exit 0. `status` merges state.json, log.jsonl and the attempt folders
(§4.3). Exit codes: 0 ok / detached, 2 usage, 3 lock held, 4 refused (self check,
format mismatch, a guard), 10 stopped needs_human, 11 stopped needs_leader.

U18 choices (the P3-C report lists them):
  - `--checkout` (default: the current directory) names the main checkout; only `dev`
    on a new Issue uses it.
  - `dev --base PR` (1.5.11 S, gxengine/basepr.py): a NEW Issue starts on the head branch of the open pull request PR
    of this repository (`123` or `#123`; never a branch name) and its pull request targets that branch — a person's
    stack. A started Issue keeps its recorded base: `--base` of another pull request is refused, of the same one it
    continues. Not with a sprint's or an epic's start input.
  - `resume --answer` is required when the Issue is stopped and refused when it is not;
    a resume of an engine that died mid-step (state `running`, no live lock) needs no
    answer (S9). The answer is checked BEFORE detaching (exit 4 at once, nothing written);
    the detached engine applies it under the lock.
  - `--note-file` is read before detaching (UTF-8, at most 64 KiB) and passed on through a
    file in the engine records, never through argv.
  - `status --wait S` blocks until the detached engine has written engine.rc or S seconds
    passed, then prints the status — the conversation polls with it instead of tailing
    engine.log (no engine log flows into the conversation, §7.3). Its exit code is the
    engine's (0/10/11/…) once finished, 0 while still running.
  - `canary` (P4): the PAID role canary for both role classes (or `--role-class`) with the
    real `claude` (haiku / low by default, total stop at `--max-usd`, default
    defaults.CANARY_TOTAL_MAX_USD) plus the free srt canary (`--config` = a repository
    config whose sandbox exceptions shape the run template and the work-role template —
    P5 F2; none = the default templates).
    Records go to `<engine home>/canary/` (canaryrun). Exit 0 when every canary passed,
    4 when one failed. Needed by hand only after a failed one: a stage-3 engine runs a missing
    role canary itself (K8-1), but never again a failed one. `--repo` is accepted for symmetry and only echoed.
    1.2.0 DC3: `--code-mode` runs the judge class only, as the code-mode judge template (features.code-mode, R4b: the
    judge's tools + Bash for `gldq`, the query gate) — its own key and record, the one a code-mode judge session and a
    `replay run --variant code-mode` need (the driver runs a missing one itself; a replay, and a failed one, need this).
    With `--role-class work` or `--srt-only` it is refused (exit 2).

Stage 2 (scope §2.7, D17, D24, V9): `dev` / `resume` run with defaults.ENGINE_STAGE (2 since
the stage-2 merge, Q6; `main(stage=)` for tests). resume takes the stage-2 answers
(plan, rerun, close-as-decided, approve, replan, continue, escalate — no D4 narrowing for
the human); `--close-reason completed|not-planned` goes with close-as-decided only and that
answer needs it; a `needs_leader` stop takes NO answer (exit 4 on one) — resume without an
answer calls the leader again. `status` shows the leader recommendation / failure of the
stop, "waiting for the leader" (exit 11), a close-as-decided, and one line per leader call.

Stage 3 (scope §2.12, V15): resume takes `continue` / `rerun` at an irreversible-change stop
(a human decides, no leader), `continue` / `skip` (with `--step` = the step to skip) /
`escalate` at step-removal-request, `continue` / `escalate` at step-add-limit. `--template`
goes with `--answer plan` only: the template as it is (without it: the one of the analysis
type). 1.1.2: `--add STEP` (repeatable, `--answer plan` only) adds catalog steps to that template — the
leader's `adjust`, with its checks (a human's plan had no way to add the `ux-review` a role's request
deferred to the plan; `replan` takes no `--add`: it sends the Issue back to the plan gate, whose plan
answer adds them). `status` adds the role requests and how they ended, the irreversible changes, the
retry raises, the included fixes, the follow-ups and — public repository — the engine-local
security findings. `--pr-review` (a finished Issue with a PR: the collaborators' new reviews go
to the leader, the same PR is updated) and `--dismiss STEP --reason-file F` (a human overrules
the block of the review that stopped the Issue) take no `--answer`; both are refused before
detaching when the state does not fit.

Stage 4 (stage-4 scope; the commands below are refused, exit 4, by an earlier stage — H23):

    engine.py sprint run    --repo O/N --tracker T --checkout DIR [--window W] [--allow-red-base] [--take-over] [--foreground]
    engine.py sprint status --repo O/N --tracker T [--json] [--wait S]
    engine.py sprint report --repo O/N --tracker T --json
    engine.py sprint check  --repo O/N --tracker T
    engine.py sprint facts  --repo O/N --tracker T [--json]   1.2.0 M9: members, PRs, merge order, waits, times (read)
    engine.py sprint stop   --repo O/N --tracker T
    engine.py init doctor|propose|answer|check|write --repo O/N [--checkout DIR] …
    engine.py init roles --repo O/N [--checkout DIR] [--json]          (readiness T2 R4-3: which role files init writes)
    engine.py init profiles --repo O/N [--checkout DIR] [--apply] [--json]  (1.2.0 R3: the repository's role profiles)
    engine.py init migrate --repo O/N [--checkout DIR] [--apply] [--no-labels] [--json]   (readiness T2 P4: a 0.98.x install → the engine settings; 1.5.3 N1 --no-labels: no GitHub read)
    engine.py base-check --repo O/N [--checkout DIR] [--sha SHA] [--config FILE] [--force] [--json]
    engine.py resume … --answer rerun --step S --allow-test-change PATH … --note-file F     (E9-2, H21)
    engine.py resume … --answer plan|replan --allow-test-change PATH … --note-file F       (1.0.4: before the work step stops)

Readiness R1 (design/guild/24-redesign/readiness/incidents.md; any stage — they only read or remove engine records):

    engine.py incidents list [--json]                     every incident + its verdict against data/fixed-defects.json
    engine.py incidents prune [--apply] [--json]          retro: remove the `fixed` ones (without --apply: say which)
    engine.py records prune --repo O/N --tracker T [--issue N …] [--apply] [--json]   retro: finished members' records
    engine.py records stale [--days 90] [--json]          status: Issue records untouched for --days
    engine.py records stale --apply --pick O/N#M …        status: remove the ones a human picked (checked again)
    engine.py records digest --repo O/N [--since YYYY-MM-DD] [--issue N …] [--kind K] [--json]   1.2.0 EV3: the
                                                          summary ledger (text: the last 30 days unless --since;
                                                          --json: the lines + this repository's incidents)
    engine.py records digest --repo O/N --backfill [--json]   one line per finished / stopped state.json it lacks
    engine.py records digest --repo O/N --prune-older-than DAYS [--apply] [--json]   retro: drop lines older than DAYS

1.2.0 M1 (design/guild/24-redesign/v120/plan-1-2.md §5; read only, no network but M5's --github):

    engine.py metrics [--records DIR] [--repo O/N …] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--md OUT] [--json OUT]
                      [--github]                          the baseline metrics of the engine records (measure);
                                                          --github: the engine PRs' review metrics (gh, read only)
    engine.py metrics complexity --git DIR … [--ref REF] [--since D] [--until D] [--md OUT] [--json OUT]
                                                          1.2.0 M6: engine PRs vs PRs outside the engine (git only)
    engine.py metrics fitness [--repo O/N …] [--records DIR] [--since D] [--until D] [--github] [--replay FILE]
                              [--git DIR --repo O/N [--ref REF]] [--aftermath FILE …] [--health FILE …] [--md OUT]
                              [--json OUT]
                                                          1.2.0 M7: the fitness definition (the repository's
                                                          .claude/guild/fitness.json at --ref, else the plugin
                                                          default) — baseline · now · direction · target per row
    engine.py metrics aftermath --git DIR [--repo O/N] [--records DIR] [--since D] [--until D] [--window-days 60]
                                [--github] [--md OUT] [--json OUT]
                                                          1.3.0 V11: after the merge — reverts, follow-up fixes
                                                          (blame of the fix's lines), churn; engine PRs against the
                                                          PRs outside the engine (git; gh only with --github)

    engine.py metrics methods [--records DIR] [--repo O/N …] [--since D] [--until D] [--md OUT] [--json OUT]
                                                          1.4.0 H1-7: template x step statistics of the records —
                                                          drop / add candidates, engine level (read only)

1.2.0 L4 (v120/plan-4-5.md §3.2 L4; read only — commands/engine/stages.md):

    engine.py stages simulate [--records DIR] [--repo O/N …] [--since D] [--until D] [--md OUT] [--json OUT|-]
                                                          the step selection rules (policy.stages) applied to the
                                                          past Issues: steps dropped, cost saved, missed findings

1.4.0 H1 (v140/h1-method-health-design.md §2.3; read only for the repository — commands/engine/health.md):

    engine.py health scan --repo O/N --git DIR [--ref REF] [--signals FILE] [--force] [--json]
                                                          the default line's commit measured once (complexity per
                                                          file, change frequency, imports, test link, hotspot score)
                                                          → <engine home>/health/<o>/<r>/<sha>.json + index.jsonl
    engine.py health show --repo O/N [--sha SHA] [--top N] [--json]   one snapshot (default the newest)
    engine.py health trend --repo O/N [--json]            the newest against the median of 30–90 days before it
    engine.py health candidates --repo O/N [--github | --state FILE] [--paths P …] [--backpressure] [--records DIR]
                                [--json]                  H1-4: refactor / safety-net candidates under the caps

1.5.0 item 2 (v150/2-maintenance-slot-design.md §5 — commands/engine/maintenance.md):

    engine.py maintenance scan --repo O/N [--checkout DIR] [--json]
                                                          read only, no switch: Dependabot alerts / pull requests,
                                                          commands.audit / outdated → security · deps · the person's
                                                          rows and what `file` would do (last-scan.json)
    engine.py maintenance file --repo O/N [--checkout DIR] [--json]
                                                          features.maintenance: the guild:maintenance Issues it plans

1.2.0 M2 (plan-1-2.md §4; R0 replay — `run` is a dry run unless --yes, sessions are paid):

    engine.py replay plan [--repo O/N …] [--issue N …] [--step S …] [--kind judge|writer|leader …] [--since D]
                          [--limit 30] [--per-step 6] [--checkout O/N=PATH …] [--json OUT]
                                                          the stratified sample + expected cost (read only)
    engine.py replay run (--plan FILE | selection) [--variant none|model:<m>|effort:<e>] [--max-total-usd 40]
                         [--yes] [--run-id ID [--resume]] replay into <engine home>/replay/<run-id>/;
                                                          --resume: only the run's sessions not started yet
    engine.py replay compare RUN [--against CONTROL] [--md OUT] [--json OUT]   §4.3 agreement table

1.2.0 M10a (plan-1-2.md §3.1 M10; the evaluation set — the cases live outside every repository, default
<engine home>/evalset/cases; a cases folder inside a tree of this plugin is refused, M10b):

    engine.py evalset check [DIR]                         every case file of DIR valid (schema, snapshot, ids)
    engine.py evalset score [--cases DIR] RESULT … [--control VERSION] [--md OUT] [--json OUT]
                                                          runner results against the cases, a score per engine
                                                          version (writing roles: against the --control version)
    engine.py evalset propose --out DIR [--records DIR] [--repo O/N …] [--count 25] [--checkout O/N=PATH …]
                                                          drafts from the records (read only): finished Issues
                                                          stratified by repository × template × size
    engine.py evalset propose --from-merged --git DIR --repo O/N --out DIR [--cases DIR] [--since D] [--count 25]
                              [--records DIR] [--no-github]
                                                          1.3.0 V3: hidden tests from the merged PRs — `hidden`
                                                          drafts for the cases, drafts of persons' PRs that closed an
                                                          Issue (commands/engine/eval.md)
    engine.py evalset run [--cases DIR] [--case ID …] [--checkout O/N=PATH …] [--engine DIR] [--max-total-usd USD]
                          [--yes] [--run-id ID [--resume]] [--config-patch FILE] [--repeat K]
                          [--case-wall-min N] [--detach] [--seed-knowledge] [--seed-knowledge-from [O/N=]DIR …]
                          [--override [O/N=]FILE …]
                                                          1.2.0 M10b: each case end to end with an engine tree on a
                                                          local clone pinned at its base, against a fake GitHub
                                                          (evalgh) — dry run unless --yes and --max-total-usd;
                                                          results in <engine home>/evalset/runs/<run-id>/results/;
                                                          1.3.0 V7 --config-patch: a JSON object merged into each
                                                          base's settings as one commit in the clone
                                                          1.3.0 V8 --repeat K: every case K times
    engine.py evalset freeze --reason TEXT [--cases DIR]
                                                          1.3.0 V10: fix the set (cases, snapshots, hidden blobs and
                                                          commands, the deviation / scoring data) by sha256 — score and
                                                          compare then judge nothing when it differs (평가 바뀜)
    engine.py evalset compare CONTROL VARIANT [--cases DIR] [--exclude RUN:CASE[:N]]... [--md OUT] [--json OUT]
                                                          1.3.0 V8: a variant run against a control run — adopt /
                                                          adopt-cost / discard / inconclusive by the set's noise;
                                                          1.5.0: an arm of runs `A-r1,A-r2`, the 적합·결말 table
    engine.py evalset wait --run-id ID [--until case|done] [--timeout-min 100]
    engine.py evalset stop --run-id ID
                                                          1.5.0 oe7: an `evalset run … --detach` runner — wait
                                                          (exit 0 ended, 3 timed out, 4 gone unfinished), SIGTERM
    engine.py evalset hidden verify [--cases DIR] [--case ID …] [--checkout O/N=PATH …] [--runs 3] [--write]
                                                          1.3.0 V4: F2P — the hidden behavior tests fail on the base
                                                          and pass on the merged commit every run (srt; no session);
                                                          exit 0 all verified, 1 not

1.3.0 V9 (v130/v1-eval-evolve-design.md §3.5 — the engine's experiment ledger, <engine home>/evolve/engine/,
commands/engine/eval.md):

    engine.py experiment new --hypothesis TEXT --kind instruction|switch|model|threshold --patch FILE
                             [--evidence ID …] [--base COMMIT] [--json]
                                                          a new experiment (its change.patch kept); earlier discard /
                                                          inconclusive ones on the same paths shown first
    engine.py experiment record ID [--replay RUN] [--control RUN] [--variant RUN] [--compare FILE] [--verdict V]
                                   [--reason TEXT] [--approver NAME] [--account DIR] [--cost USD] [--commit SHA]
                                   [--followup TEXT] [--json]
                                                          what it got; never an email address
    engine.py experiment list [--json] · engine.py experiment show ID [--json]

1.4.0 F1 (v140/f1-flow-mode-design.md; commands/engine/flow.md; stage 4 like sprint):

    engine.py flow queue --repo O/N [--json]               the Ready queue (guild:ready, + guild:next-sprint with
                                                          features.triage), the skip reasons and the open engine PRs
                                                          (read only, no switch; GitHub reads bounded per boundary)
    engine.py flow run --repo O/N --tracker T --checkout DIR [--window W] [--max-open-prs N] [--max-human-waits N]
                       [--max-usd USD] [--max-issues N] [--every N] [--idle-exit MINUTES] [--unattended] [--retro]
                       [--take-over] [--foreground]
                                                          F1-4 (features.flow): the flow supervisor, detached like
                                                          sprint run; exit 0 started / finished, 3 a supervisor of
                                                          the repository (a sprint's too), 4 refused / halted
    engine.py flow status --repo O/N [--json] [--wait S] · engine.py flow stop --repo O/N
    engine.py flow report --repo O/N --json [--segment K] · engine.py flow facts --repo O/N [--json] [--segment K]
                                                          F1-7 (read only, no switch): the items with stops, costs and
                                                          leader decisions; cycle / review / human waits (gh capped)
    engine.py flow answer --repo O/N --issue N --answer A [--step S] [--note TEXT] [--close-reason R]
                                                          F1-5: a flow item's stop answered into the flow's inbox
                                                          (resume's checks first); `resume --answer` of such a stop
                                                          while the flow runs goes there too
    engine.py flow tune [list|revert|freeze|unfreeze|reset] --repo O/N [--id ID] [--knob KNOB] [--dry-run] [--json]
                                                          1.5.0: the caps the checkpoints changed by themselves
                                                          (features.retro-tune); a person takes one back or freezes it
                                                          (the local ledger only); --dry-run: what the rules would have
                                                          changed at the closed segments (read only, no switch)

1.2.0 E1 (v120/plan-e-3.md §1.2; read only — commands/engine/evolve.md):

    engine.py evolve signals --repo O/N --repo-dir DIR [--since YYYY-MM-DD] [--no-github] [--records DIR]
                             [--json OUT|-] [--md OUT]  every evolve signal with its id and evidence links; the
                                                          ones <engine home>/evolve/<o>/<r>/consumed.jsonl names
                                                          (or consolidated.jsonl holds) are counted as processed
    engine.py evolve rules --repo-dir DIR [--json OUT|-] [--md OUT]
                                                          (1.2.0 E2) every prose rule bullet at file:line — the
                                                          issues it cites, duplicates across files, already-
                                                          enforced clues; clues only, no judgment
    engine.py evolve check-proposal F [--signals FILE] [--rules FILE]
                                                          (1.2.0 E3) evolve proposals (schemas/evolve-proposal) checked:
                                                          the form, a run-step's script in the proposal, prose's reasons,
                                                          a delete's basis, nothing weakens a test, gate or check — a
                                                          table; exit 0, 1 one rejected, 4 refused

1.2.0 E5 (v120/plan-e-3.md §1.2 — evolve's changes reach the repository only as a PR; commands/engine/evolve.md):

    engine.py evolve worktree --repo O/N --repo-dir DIR --run N --base BRANCH [--json]
                                                          a fresh worktree on gld/evolve-<n> from origin/BRANCH under
                                                          <engine home>/evolve/<o>/<r>/run-<n>/ (the checkout untouched);
                                                          refused when run N is taken (ledger, branch, remote)
    engine.py evolve apply --repo O/N --run N [--ledger] [--dry-run] [--json]
                                                          1.2.0 E5c: proposals.json's file entries (check.files, edits)
                                                          and contribute lines written into the worktree exactly
                                                          (replace old found once); --ledger: ledger-entry.md appended
                                                          and `ledger.py where N`; exit 0, 1 not done
    engine.py evolve commit --repo O/N --run N [--dry-run] [--json]
                                                          the worktree's changes checked against proposals.json (stray
                                                          file, weakened check, large check code, ledger entry), then
                                                          one commit through the repository's hooks; exit 0, 1 not done
    engine.py evolve pr --repo O/N --run N [--dry-run] [--json]
                                                          a green base-check record when `commands` changed, push
                                                          through the hooks, the PR, consumed.jsonl; exit 0, 1 not done
    engine.py evolve issues --repo O/N --run N [--kind goal] [--dry-run] [--json]
                                                          (1.4.0 G1) the run's proposal issues (guild:proposal): marker,
                                                          duplicates, declines, caps, the ledger proposals.jsonl;
                                                          --dry-run makes no GitHub call
    engine.py evolve outcomes --repo O/N [--kind goal] [--github] [--json]
                                                          (1.4.0 G1 GP8) adoption, declines, days to adoption, the
                                                          proposals nobody answered for 30 days (the ledger)

1.4.0 G1 (v140/g1-goal-watch-design.md; read only — commands/engine/evolve.md):
    engine.py goals show --repo O/N --repo-dir DIR [--ref REF] [--json OUT|-] [--md OUT]
                                                          the goals, non-goals, values and success metrics of the
                                                          repository's default line, each with its id goal:<8 hex>
                                                          (goals.md, else the charter; fitness goals[]; sources ≤3)
    engine.py watch scan [--records DIR] [--json OUT|-]   (commands/engine/watch.md) the engine's repeated problems in
                                                          its records, no model: incidents, stops, attempts, cost,
                                                          reruns, switched evolve sources, the proposals box → the
                                                          ledger <engine home>/watch/findings.jsonl
    engine.py watch wait [--interval S] [--timeout-min M] [--records DIR]
                                                          scan when the records change; exit 0 on a new raised finding,
                                                          3 time up or another wait (<engine home>/watch/lock)
    engine.py watch list [--all] [--json] · engine.py watch show ID [--json]
    engine.py watch mark ID --as agree|disagree|missed [--kind K] [--note TEXT] · engine.py watch report [--json]
                                                          the coordinator's shadow judgment; precision / recall per kind
    engine.py watch next ID [--json]                      the allowed next step by the kind's level (L0 shadow · L1
                                                          proposal · L2 experiment draft) and the stops — runs nothing
    engine.py watch file-issue ID [--json]                a raised repo-env finding → one guild:watch issue in its
                                                          repository (features.watch-issues on its default line)

1.4.0 P3 (v140/p1-contract-override-design.md §2.2; read only — commands/engine/contracts.md):

    engine.py contracts check --repo-dir DIR [--rev REV] [--json]
                                                          the repository's .claude/guild/contracts/overrides.json at
                                                          REV (default origin/HEAD …) checked as the engine's start
                                                          checks it — current / stale / redundant / unknown-target /
                                                          invalid — and its procedure / role profile copies that
                                                          differ from the plugin; exit 0, 1 invalid, 4 refused
    engine.py contracts report --repo O/R [--records DIR] [--repo-dir DIR [--rev REV]] [--last N] [--json]
                                                          (1.4.0 P14) each entry's reach in the records: Issues,
                                                          sessions, the last N Issues, added checks that failed,
                                                          the ones that reached nothing; exit 0, 4 refused

1.4.2 hwrite (v142/harness-write-design.md — commands/engine/harness.md; a dry run unless --apply):
    engine.py harness version --repo-dir DIR [--apply] [--json]
                                                          the LLM settings' `version` → this plugin's, only when
                                                          install --mode update has nothing left (never downward)
    engine.py harness install --repo-dir DIR --mode init|update [--only PART …] [--overwrite-gate]
                              [--vrt CMD | --no-vrt] [--apply] [--json]
                                                          the central artifacts from this plugin's files: gate,
                                                          skeleton, gitignore, settings, hook, harness-keys, personas,
                                                          procedures, role-texts
    engine.py harness stage --repo-dir DIR [--json]       a fresh folder outside the repository for put
    engine.py harness put --repo-dir DIR --mode init|update --stage DIR [--apply] [--json]
                                                          the staged files → .claude/ (the closed list); one refused
                                                          file and nothing is written (exit 4)

`sprint run` detaches like dev (supervisor.log / supervisor.rc in the sprint's records; under `caffeinate -i`
with a window); `--foreground` is the supervisor itself. Exit: 0 finished / detached, 3 another supervisor of the
repository, 4 refused or halted. `sprint status --wait S` waits for supervisor.rc like `status`. A window is
validated here too, before detaching; without `--window` the previous run's is inherited, `--window none` is this
run without one. Hidden arguments of a sprint member (H6, D6): `dev --base-sha --base-branch [--draft] --sprint`
(unattended, foreground only) and `resume --foreground --answer rerun --sprint T` (the sprint seat). Every unknown
or left-over argument is refused.
"""

import argparse
import calendar
import json
import os
import shutil
import subprocess
import sys
import time

from . import (aftermath as aftermathmod, basecheck, basepr, canary, canaryrun, channel as channelmod, codes,
               defaults, digest as digestmod, driver,
               dashboard as dashboardmod, epic as epicmod, epicgraph, feed as feedmod, knowingest,
               features as featuresmod, flow as flowmod, fsafe, github, gitops, goals as goalsmod, healthscan, methodstats, watch as watchmod, watchrun,
               maintscan, localprovider,
               evalcompare as evalcomparemod, evalrun as evalrunmod, evalset as evalsetmod, experiments as experimentsmod, evidencehelper, evolveissues, evolvepr, humanevidence, evolverules, evolvesig, harnesswrite, incidents, overrides as overridesmod, stagesim, initconfig, initharness, lifecycle, llmwork, measure as measuremod,
               paths as pathsmod, preflight as preflightmod, repoconfig,
               replay as replaymod, retention,
               rollback as rollbackmod, sprint as sprintmod,
               sprintdag, sprintfacts as sprintfactsmod, sprinttracker, store, testchange, triage as triagemod,
               worktrees as worktreesmod)

EXIT_OK = driver.EXIT_OK
EXIT_USAGE = driver.EXIT_USAGE
EXIT_LOCKED = driver.EXIT_LOCKED
EXIT_REFUSED = driver.EXIT_REFUSED
EXIT_NEEDS_HUMAN = driver.EXIT_NEEDS_HUMAN
EXIT_NEEDS_LEADER = driver.EXIT_NEEDS_LEADER

NOTE_MAX_BYTES = 64 * 1024
NOTE_FILE = "resume-note.txt"
WAIT_POLL_S = 2.0


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: error: {message}\n")
        raise SystemExit(EXIT_USAGE)


def _issue_number(v):
    try:
        n = int(v, 10)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an Issue number: {v!r}") from None
    if n < 1 or str(n) != v:
        raise argparse.ArgumentTypeError(f"not an Issue number: {v!r}")
    return n


def _worktree_pick(v):
    """1.5.9 E: `records worktrees --pick` — an Issue number N, or `evolve-<n>` (an evolve run's worktree) →
    N or ("evolve", n)."""
    if v.startswith("evolve-"):
        try:
            return ("evolve", _issue_number(v[len("evolve-"):]))
        except argparse.ArgumentTypeError:
            raise argparse.ArgumentTypeError(f"not an evolve run: {v!r}") from None
    return _issue_number(v)


def _pr_number(v):
    """1.5.11 S: `dev --base` — a pull request number, `123` or `#123`."""
    try:
        return basepr.number(v)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _sha(v):
    if not gitops._is_sha(v):
        raise argparse.ArgumentTypeError(f"not a full commit sha: {v!r}")
    return v


def _repo(v):
    try:
        pathsmod.split_repo(v)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None
    return v


def build_parser():
    """argparse parser for the commands above."""
    p = _Parser(prog="engine.py", description="guild-plugin engine (/gld)")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def common(sp):
        sp.add_argument("--repo", required=True, type=_repo, help="owner/name")
        sp.add_argument("--issue", required=True, type=_issue_number)

    d = sub.add_parser("dev", help="start (or continue) an Issue")
    common(d)
    d.add_argument("--mode", choices=codes.RunMode.values(), default=codes.RunMode.ATTENDED.value)
    d.add_argument("--checkout", help="the main checkout (default: the current directory)")
    d.add_argument("--foreground", action="store_true", help="run here instead of detaching")
    d.add_argument("--base", type=_pr_number, metavar="PR",
                   help="1.5.11: stack a new Issue on the open pull request PR of this repository (its head branch is "
                        "the base and the target of the engine's pull request)")
    # stage 4 (H6): the start input of a sprint member — the supervisor's only
    d.add_argument("--base-sha", type=_sha, help=argparse.SUPPRESS)
    d.add_argument("--base-branch", help=argparse.SUPPRESS)
    d.add_argument("--draft", action="store_true", help=argparse.SUPPRESS)
    d.add_argument("--sprint", type=_issue_number, help=argparse.SUPPRESS)
    d.add_argument("--epic", type=_issue_number, help=argparse.SUPPRESS)          # 1.1.0 E4: the epic supervisor's child
    d.add_argument("--epic-run", type=_issue_number, help=argparse.SUPPRESS)      # 1.1.0 E6: a sprint runs this epic
    d.add_argument("--until", type=float, help=argparse.SUPPRESS)                 # 1.1.0 E6: no new child after it

    r = sub.add_parser("resume", help="answer a stop and continue")
    common(r)
    r.add_argument("--answer", choices=codes.LeaderAnswer.values())
    r.add_argument("--step", help="step id for rerun (stage 3: for skip, the step to skip)")
    r.add_argument("--reason", choices=codes.LeaderReason.values())
    r.add_argument("--note-file", help="a UTF-8 file whose text goes to leader-decision.md")
    r.add_argument("--close-reason", choices=codes.CloseReason.values(),
                   help="stage 2: close-as-decided only (the note file is the closing comment)")
    r.add_argument("--template", choices=codes.STAGE3_TEMPLATES,
                   help="stage 3: plan only - this template instead of the analysis type's")
    r.add_argument("--add", action="append", metavar="STEP",
                   help="stage 3: plan only - a catalog step to add to the template (one per --add; replan takes "
                        "none - it goes back to the plan gate, whose plan answer adds steps)")
    r.add_argument("--pr-review", action="store_true",
                   help="stage 3: after the PR - the leader looks at the new pull request reviews")
    r.add_argument("--dismiss", metavar="STEP", help="stage 3: overrule the block of this review step (needs --reason-file)")
    r.add_argument("--reason-file", help="a UTF-8 file with the reason of --dismiss (shown in the PR)")
    r.add_argument("--allow-test-change", action="append", metavar="PATH",
                   help="stage 4: a base verification file this Issue may modify (one path each; needs --note-file) - with "
                        "--answer rerun --step, or --answer plan / replan without --step")
    r.add_argument("--evidence", metavar="ENVELOPE",
                   help="1.3.0 E2: a human-evidence stop only - the envelope the evidence helper wrote (its own path in the "
                        "engine records); the engine checks it and judges the logs. Stands alone (no answer)")
    r.add_argument("--foreground", action="store_true")
    r.add_argument("--note-from-records", action="store_true", help=argparse.SUPPRESS)
    r.add_argument("--sprint", type=_issue_number, help=argparse.SUPPRESS)     # stage 4 (D6): the sprint seat
    r.add_argument("--epic", type=_issue_number, help=argparse.SUPPRESS)       # 1.1.0 E4: the epic supervisor's seat

    ev = sub.add_parser("evidence", help="1.3.0 E2: run the human evidence request of a human-evidence stop outside "
                                         "the sandbox — a person in a terminal only (refused without a TTY)")
    ev.add_argument("action", choices=("run",))
    common(ev)

    s = sub.add_parser("status", help="state + log + attempts of an Issue")
    common(s)
    s.add_argument("--json", action="store_true")
    s.add_argument("--wait", type=float, default=0.0, help="wait up to SECONDS for the engine to finish")

    tk = sub.add_parser("taken", help="readiness T1 P7: the Issues an open pull request closes (any branch) or whose "
                                      "gld/N is on the remote, and the default branch's feature switches (1.1.0 E1) "
                                      "— read only, for sprint plan")
    tk.add_argument("--repo", required=True, type=_repo, help="owner/name")
    tk.add_argument("--json", action="store_true")

    ep = sub.add_parser("epic", help="1.1.0: an epic's children — check (read only: order, dependencies, what starts now)")
    ep.add_argument("action", choices=("check",))
    common(ep)
    ep.add_argument("--json", action="store_true")

    tr = sub.add_parser("triage", allow_abbrev=False,
                        help="1.2.0: the triage meeting of the engine's waiting follow-up Issues (features.triage) — "
                             "--facts-only builds its input and holds no meeting (read only, no session)")
    tr.add_argument("--repo", required=True, type=_repo, help="owner/name")
    tr.add_argument("--facts-only", action="store_true", help="print the meeting input only (no session, no write)")
    tr.add_argument("--dry-run", action="store_true",
                    help="hold the meeting (PAID sessions) but write nothing to GitHub — the decisions are recorded")
    tr.add_argument("--json", action="store_true")

    pf = sub.add_parser("preflight", allow_abbrev=False,
                        help="1.5.14 N10: before a flow or a dev run — can this machine's gh read the repository? "
                             "(gh auth status by its exit code, gh repo view; read only, exit 4 when it cannot)")
    pf.add_argument("--repo", type=_repo, help="owner/name (default: the --checkout's origin on github.com)")
    pf.add_argument("--checkout", metavar="DIR",
                    help="1.5.14 N11: also this checkout's Guild setup — the commit gate's git hook and the harness settings' "
                         "version against this plugin's (notices only, nothing installed)")
    pf.add_argument("--local", action="store_true", help="only the --checkout notices: no gh call at all")
    pf.add_argument("--json", action="store_true")
    o = sub.add_parser("owned", help="readiness T1 P5: is the Issue the engine's? (records here, gld/N on the remote, "
                                     "an engine summary comment) — read only; exit 0 no, 4 yes or unknown")
    common(o)
    o.add_argument("--json", action="store_true")

    rb = sub.add_parser("rollback", help="1.2.0 RB1: undo an engine Issue that is not merged (dry run unless "
                                         "--apply); exit 0, 3 locked, 4 refused / stopped")
    common(rb)
    rb.add_argument("--apply", action="store_true", help="do it (without it: say what each step would do)")
    rb.add_argument("--keep-remote", action="store_true", help="leave gld/N on GitHub when a human pushed to it")
    rb.add_argument("--delete-remote", action="store_true",
                    help="delete gld/N on GitHub even when no pull request keeps its commits (kept by default)")
    rb.add_argument("--close-followups", action="store_true",
                    help="close (not planned) the follow-up Issues no human touched and no triage meeting decided")
    rb.add_argument("--mark-reverted", type=_issue_number, metavar="PR",
                    help="the merged engine PR was reverted by this PR: one digest line, nothing else")
    rb.add_argument("--json", action="store_true")

    c = sub.add_parser("canary", help="boundary canary (P4) — the role canary is a PAID call")
    c.add_argument("--repo", type=_repo)
    c.add_argument("--role-class", choices=codes.RoleClass.values())
    g = c.add_mutually_exclusive_group()
    g.add_argument("--srt-only", action="store_true", help="only the free srt canary")
    g.add_argument("--no-srt", action="store_true", help="skip the srt canary")
    c.add_argument("--config", help="a repository config (.claude/guild/config.json): its sandbox exceptions shape the srt canary and the work-role canary")
    c.add_argument("--code-mode", action="store_true",
                   help="1.2.0 DC3: the judge class only, as the code-mode judge template (features.code-mode)")
    c.add_argument("--model", default="haiku")
    c.add_argument("--effort", default="low")
    c.add_argument("--max-usd", type=float, default=None)
    c.add_argument("--budget-probe", action="store_true", help="also record the CLI's budget-end shape")
    c.add_argument("--keep-layout", action="store_true", help=argparse.SUPPRESS)
    c.add_argument("--json", action="store_true")
    _stage4_parsers(sub)
    _retention_parsers(sub)
    mt = sub.add_parser("metrics", allow_abbrev=False,
                        help="1.2.0 M1: the baseline metrics of the engine records (read only; network only with --github)")
    mt.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    mt.add_argument("--repo", action="append", type=_repo, help="owner/name (one each; default: every repository)")
    mt.add_argument("--since", metavar="YYYY-MM-DD", help="Issues started on or after this day (state.created_at)")
    mt.add_argument("--until", metavar="YYYY-MM-DD", help="Issues started on or before this day")
    mt.add_argument("--md", metavar="OUT", help="write the markdown report here")
    mt.add_argument("--json", metavar="OUT", help="write the JSON report here")
    mt.add_argument("--github", action="store_true",
                    help="1.2.0 M5: also read the engine PRs from GitHub (gh, read only, bounded) — PR review fix "
                         "ratio, human review items / threads, CHANGES_REQUESTED, time to merge")
    mt.add_argument("what", nargs="?", choices=("complexity", "fitness", "aftermath", "methods"),
                    help="1.2.0 M6: complexity — engine PRs against the PRs outside the engine, from git (--git); "
                         "1.2.0 M7: fitness — the fitness definition's baselines against the current values; "
                         "1.3.0 V11: aftermath — reverts, follow-up fixes and churn after the merge (--git); "
                         "1.4.0 H1-7: methods — template x step statistics of the records (retries, cost share, "
                         "findings -> change, escapes; drop / add candidates, engine level)")
    mt.add_argument("--followup", action="store_true",
                    help="1.4.0 merge 2 H1-11 methods: the method ledger's merged changes against their prediction "
                         "(the template's next Issues after the merge); with --github the PRs' states are read first")
    mt.add_argument("--window-days", type=int, default=None, metavar="DAYS",
                    help="aftermath: how long after a merge a fix or a rewrite counts (default 60)")
    mt.add_argument("--git", action="append", metavar="DIR",
                    help="complexity: a local repository (one each); fitness: the repository whose "
                         ".claude/guild/fitness.json is read at --ref (else the plugin default) and whose engine PRs "
                         "are judged by the complexity rule")
    mt.add_argument("--ref", help="complexity / fitness: the line to read (default: origin/HEAD, origin/main, main, HEAD)")
    mt.add_argument("--replay", metavar="FILE",
                    help="fitness: an `engine.py replay compare --json` file — the replay agreement now")
    mt.add_argument("--aftermath", action="append", metavar="FILE",
                    help="1.3.0 V12 fitness: an `engine.py metrics aftermath --json` file (one each) — the "
                         "post-merge-revert / post-merge-fix values now")
    mt.add_argument("--outcomes", action="append", metavar="FILE",
                    help="1.4.0 G1 fitness: an `engine.py evolve outcomes --json` file (one each) — the goal proposal "
                         "adoption now")
    mt.add_argument("--health", action="append", metavar="FILE",
                    help="1.4.0 H1-5 fitness: an `engine.py health show --json` file (one each) — the code health "
                         "totals now (long functions / 1000 lines, deep and duplicated lines / 100, untested hotspots, "
                         "import cycles)")
    replaymod.add_parsers(sub, _repo, _Parser)
    evalrunmod.add_parsers(evalsetmod.add_parsers(sub, _repo, _Parser))                 # 1.2.0 M10b: evalset run
    evolveissues.add_parsers(                                                           # 1.4.0 G1 GP5: issues
        evolvepr.add_parsers(evolverules.add_parsers(evolvesig.add_parsers(sub, _repo, _Parser)), _repo), _repo)  # E1·E2·E5
    stagesim.add_parsers(sub, _repo, _Parser)                                           # 1.2.0 L4: stages simulate
    feedmod.add_parsers(sub, _repo, _issue_number, _Parser)                             # 1.3.0 D1: feed (read only)
    dashboardmod.add_parsers(sub, _repo, _Parser)                                       # 1.3.0 D1: dashboard
    experimentsmod.add_parsers(sub, _Parser)                                            # 1.3.0 V9: experiment ledger
    llmwork.add_parsers(sub, _repo, _issue_number, _Parser)                             # 1.3.0 L3: the local model
    knowingest.add_parsers(sub, _repo, _issue_number, _Parser)                          # 1.3.0 K1: knowledge
    overridesmod.add_parsers(sub, _Parser)                                              # 1.4.0 P3: contracts check
    harnesswrite.add_parsers(sub, _Parser)                                              # 1.4.2: harness writes
    goalsmod.add_parsers(sub, _repo, _Parser)                                           # 1.4.0 G1: goals show
    watchrun.add_parsers(sub, _Parser)                                                  # 1.4.0 G1: watch
    flowmod.add_parsers(sub, _repo, _issue_number, _Parser)                             # 1.4.0 F1: flow
    healthscan.add_parsers(sub, _repo, _Parser)                                         # 1.4.0 H1: health
    maintscan.add_parsers(sub, _repo, _Parser)                                          # 1.5.0 item 2: maintenance
    return p


def _retention_parsers(sub):
    """Readiness R1: incidents (daily shows, retro prunes) · records (retro prunes members, status lists stale)."""
    inc = sub.add_parser("incidents", help="engine incidents: list / prune the fixed ones").add_subparsers(
        dest="action", required=True, parser_class=_Parser)
    x = inc.add_parser("list", allow_abbrev=False)
    x.add_argument("--json", action="store_true")
    x = inc.add_parser("prune", allow_abbrev=False, help="remove the incidents the fixed-defects list explains")
    x.add_argument("--apply", action="store_true", help="remove (without it: only say what would go)")
    x.add_argument("--json", action="store_true")
    rec = sub.add_parser("records", help="engine records: prune a sprint's finished members / list stale ones")\
        .add_subparsers(dest="action", required=True, parser_class=_Parser)
    x = rec.add_parser("prune", allow_abbrev=False, help="members whose pull requests are all merged or closed")
    x.add_argument("--repo", required=True, type=_repo, help="owner/name")
    x.add_argument("--tracker", required=True, type=_issue_number, help="the sprint tracking Issue")
    x.add_argument("--issue", action="append", type=_issue_number, help="only these members (one each)")
    x.add_argument("--apply", action="store_true")
    x.add_argument("--json", action="store_true")
    x = rec.add_parser("worktrees", allow_abbrev=False,
                       help="1.5.9 W: the engine's Issue worktrees of a checkout (1.5.9 E: and its evolve runs') — "
                            "what would happen to each (nothing removed without --apply)")
    x.add_argument("--repo", required=True, type=_repo, help="owner/name")
    x.add_argument("--checkout", required=True, help="a checkout of the repository (its main one is read)")
    x.add_argument("--days", type=int, default=worktreesmod.STALE_DAYS,
                   help="no activity for this many days and no open PR: removable (default 14)")
    x.add_argument("--apply", action="store_true", help="remove the --pick ones (checked again) / the --temp-trees")
    x.add_argument("--pick", action="append", type=_worktree_pick, metavar="N|evolve-N", default=[],
                   help="an Issue's worktree, or (1.5.9 E) evolve-N: evolve run N's")
    x.add_argument("--temp-trees", action="store_true", help="with --apply: the temporary trees dead runs left")
    x.add_argument("--evidence-trees", action="store_true",
                   help="with --apply (1.5.9 E): the evidence-run trees a killed helper left (its pid gone)")
    x.add_argument("--replay-trees", action="store_true",
                   help="with --apply (1.5.9 E): the replay worktrees a killed replay run left (its run not "
                        "running, no change in the tree)")
    x.add_argument("--json", action="store_true")
    x = rec.add_parser("stale", allow_abbrev=False, help="Issue records untouched for --days (default 90)")
    x.add_argument("--days", type=int, default=retention.STALE_DAYS)
    x.add_argument("--apply", action="store_true", help="remove the --pick ones (checked again first)")
    x.add_argument("--pick", action="append", metavar="OWNER/REPO#N", default=[])
    x.add_argument("--json", action="store_true")
    x = rec.add_parser("digest", allow_abbrev=False, help="1.2.0 EV3: the repository's summary ledger (read-only "
                                                          "unless --backfill / --prune-older-than --apply)")
    x.add_argument("--repo", required=True, type=_repo, help="owner/name")
    x.add_argument("--since", metavar="YYYY-MM-DD", help="lines from this day (text default: the last 30 days)")
    x.add_argument("--issue", action="append", type=_issue_number, help="only these Issues (one each)")
    x.add_argument("--kind", choices=digestmod.KINDS)
    x.add_argument("--backfill", action="store_true", help="add the line of every finished / stopped state.json the "
                                                           "ledger lacks (runs before 1.2.0)")
    x.add_argument("--prune-older-than", type=int, metavar="DAYS", help="drop lines older than DAYS (with --apply)")
    x.add_argument("--apply", action="store_true")
    x.add_argument("--json", action="store_true")


def _stage4_parsers(sub):
    """sprint · init · base-check (stage 4): parsers only — the modules behind them belong to the branches."""
    sp = sub.add_parser("sprint", help="stage 4: run / show a sprint").add_subparsers(
        dest="action", required=True, parser_class=_Parser)

    def one(name, **kw):
        x = sp.add_parser(name, allow_abbrev=False, **kw)
        x.add_argument("--repo", required=True, type=_repo, help="owner/name")
        x.add_argument("--tracker", required=True, type=_issue_number, help="the sprint tracking Issue")
        return x
    x = one("run", help="run the members one after the other, unattended")
    x.add_argument("--checkout", required=True)
    x.add_argument("--window", help="HH:MM-HH:MM or none")
    x.add_argument("--allow-red-base", action="store_true")
    x.add_argument("--take-over", action="store_true")
    x.add_argument("--foreground", action="store_true")
    x = one("status")
    x.add_argument("--json", action="store_true")
    x.add_argument("--wait", type=float, default=0.0)
    x = one("report")
    x.add_argument("--json", action="store_true", required=True)
    one("check", help="read the member table, hash and order; writes nothing")
    x = one("facts", help="1.2.0 M9: the sprint's facts and time metrics (read only, bounded gh reads)")
    x.add_argument("--json", action="store_true")
    one("stop", help="ask the supervisor to stop after the running member")

    it = sub.add_parser("init", help="stage 4: make the engine settings of a repository").add_subparsers(
        dest="action", required=True, parser_class=_Parser)
    for name in initconfig.ACTIONS:
        x = it.add_parser(name, allow_abbrev=False)
        x.add_argument("--repo", required=True, type=_repo, help="owner/name")
        x.add_argument("--checkout", help="the main checkout (default: the current directory)")
        x.add_argument("--json", action="store_true")
        if name == "propose":
            x.add_argument("--compare", action="store_true", help="only the differences to the committed settings")
        if name == "answer":
            x.add_argument("--question", required=True, choices=codes.InitQuestion.values())
            x.add_argument("--item", help="what the question is about")
            g = x.add_mutually_exclusive_group(required=True)
            g.add_argument("--answer", help="the human's answer")
            g.add_argument("--answer-file", help="a UTF-8 file with the human's answer")
            x.add_argument("--note", required=True, help="who answered and why")
    for name in initharness.ACTIONS:                      # readiness T2: the harness parts the engine decides
        x = it.add_parser(name, allow_abbrev=False)
        x.add_argument("--repo", required=True, type=_repo, help="owner/name")
        x.add_argument("--checkout", help="the main checkout (default: the current directory)")
        x.add_argument("--json", action="store_true")
        if name == "migrate":
            x.add_argument("--apply", action="store_true", help="make the migration (default: a dry run)")
            x.add_argument("--no-labels", action="store_true",
                           help="do not read the repository's labels from GitHub (1.5.3 N1: no gh call at all)")
        if name == "profiles":
            x.add_argument("--apply", action="store_true", help="write the profiles (default: a dry run)")

    b = sub.add_parser("base-check", allow_abbrev=False, help="stage 4: are the named commands green on a base commit?")
    b.add_argument("--repo", required=True, type=_repo, help="owner/name")
    b.add_argument("--checkout", help="the main checkout (default: the current directory)")
    b.add_argument("--sha", type=_sha, help="the base commit (default: the checkout's HEAD)")
    b.add_argument("--config", help="settings to check instead of the committed ones")
    b.add_argument("--force", action="store_true", help="run again although a green record exists")
    b.add_argument("--json", action="store_true")


def _plugin_root():
    # gxengine/ → engine/ → <skill>/ → skills/ → <plugin root>
    here = os.path.dirname(os.path.realpath(__file__))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(here))))


def _paths(args, environ):
    return pathsmod.EnginePaths(pathsmod.engine_home(environ), args.repo, args.issue)


# --- status ---------------------------------------------------------------------------------

def status_report(paths, stage=None):
    """{state, stop, question, running, rc, lock, steps, last_events, attempts} from the three records.

    Stage 2 also: `leader_calls` (state.leader_calls) and `closed` (close-as-decided). Stage 3:
    `requests`, `irreversible`, `raised` (log), `included_fixes`, `followups`, `security_findings`
    (the engine-local text, E21)."""
    stage = defaults.ENGINE_STAGE if stage is None else stage
    state = store.load_state(paths)
    log = list(store.read_log(paths))
    holder = lifecycle.lock_holder(paths)
    rc = lifecycle.read_rc(paths)
    out = {"repo": paths.repo, "issue": paths.issue, "records": paths.issue_dir,
           "engine_log": paths.engine_log, "running": holder is not None and holder.get("issue") == paths.issue,
           "lock": holder, "rc": rc, "state": None, "stop": None, "question": None, "steps": [],
           "totals": None, "pr": None, "last_events": log[-10:], "leader_calls": [], "closed": None,
           "requests": [], "irreversible": None, "raised": [], "included_fixes": [], "followups": [],
           "security_findings": None, "notices": _notices(log),
           "exists": state is not None,   # readiness T1 P5: this machine has engine records (a state.json) of the Issue
           "features": None, "epic": None, "base": None,
           # 1.5.7 P5: every Issue of the repository here that waits for a prerequisite (local records only)
           "prerequisite_waits": driver.prerequisite_waits(paths.engine_home, paths.repo)}
    try:
        out["epic"] = epicmod.status_object(paths.engine_home, paths.repo, paths.issue)     # 1.1.0 E8: a parent
    except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath) as e:
        out["epic"] = {"problem": f"{type(e).__name__}: {e}"[:300]}
    if out["epic"] is not None:
        out["exists"] = True
    if state is None:
        return out
    out["features"] = _base_features(state)
    soft = lifecycle.soft_budget_answered(paths, state)
    out["state"] = {"revision": state["revision"], "last_head": state["last_head"],
                    "branch": state.get("branch"), "worktree": (state.get("git") or {}).get("work_tree"),
                    "updated_at": state.get("updated_at")}
    out["base"] = base_report(state)
    out["stop"] = state.get("stop")
    if not out["running"]:
        out["question"] = lifecycle.pending_question(state, stage, soft_answered=soft,
                                                     procedure=driver.recorded_procedure(state, stage))
    out["totals"] = state.get("totals")
    local = localprovider.seat_summary(state["steps"])
    if local is not None:              # 1.5.11 R2: no key when never tried — `status --json` of before, byte for byte
        out["local"] = local
    out["leader_calls"] = state.get("leader_calls") or []
    out["closed"] = state.get("closed")
    for key in ("requests", "included_fixes", "followups"):
        out[key] = state.get(key) or []
    irr = state.get("irreversible")
    if irr:
        out["irreversible"] = dict(irr, waiting=lifecycle.unapproved_irreversible(state))
    out["raised"] = [{"step": l.get("step"), "attempt": l.get("attempt"), **(l.get("data") or {})}
                     for l in log if l["event"] == codes.LogEvent.MODEL_RAISED.value]
    out["security_findings"] = driver.read_security_findings(paths)
    g = state.get("github") or {}
    if g.get("pr_number"):
        out["pr"] = {"number": g["pr_number"], "url": g.get("pr_url")}
    for s in state["steps"]:
        n = s.get("latest_attempt")
        attempts = []
        if n:
            try:
                attempts = sorted(int(x) for x in os.listdir(paths.step_dir(s["id"])) if x.isdigit())
            except FileNotFoundError:
                attempts = []
        out["steps"].append({"id": s["id"], "status": s["status"], "latest_attempt": n,
                             "attempts": len(attempts), "on_fail_count": s.get("on_fail_count", 0),
                             "reason": s.get("reason")})
    return out


def base_report(state):
    """1.5.11 S: what the Issue is built on — {branch, draft, pr, sha, depth, merged_at} of a person's `--base` stack,
    {branch, draft, pr: None, …} of a sprint's or an epic's stacked member (gld/<D>), None on the default branch (no
    recorded base). `sprint sync --issue` reads `pr` / `branch` / `sha` from `status --json`."""
    bp = state.get("base_pr") if isinstance(state.get("base_pr"), dict) else None
    branch = state.get("base_branch")
    if bp is None and not branch:
        return None
    return {"branch": branch, "draft": bool(state.get("draft")), "pr": (bp or {}).get("number"),
            "pr_branch": (bp or {}).get("branch"), "sha": (bp or {}).get("sha") or state.get("base_sha"),
            "depth": (bp or {}).get("depth"), "merged_at": (bp or {}).get("merged_at"),
            "default": (bp or {}).get("default")}


def _base_line(base):
    """The status line of base_report (None → no line)."""
    if not base:
        return None
    if base.get("pr"):
        text = f"- base: pull request #{base['pr']} `{base['pr_branch']}`@{(base.get('sha') or '?')[:12]}"
        text += f" (a person's stack, pull request {base.get('depth') or '?'} of it"
        text += (", draft" if base.get("draft") else "") + ")"
        if base.get("merged_at"):
            text += (f" — #{base['pr']} merged {base['merged_at']}; the base is {base.get('branch') or '?'} now"
                     if base.get("branch") != base.get("pr_branch") else f" — #{base['pr']} merged {base['merged_at']}")
        return text
    return f"- base: {base['branch']}" + (" (stacked, draft)" if base.get("draft") else "")


def _base_features(state):
    """The feature switches (features.py) of the settings this run uses — config.json at its base commit — or None
    when that file cannot be read (a display only: the engine itself read and checked it at the start)."""
    git = state.get("git") or {}
    where, sha = git.get("common_dir") or git.get("main_checkout"), state.get("base_sha")
    if not where or not sha or not os.path.isdir(where):
        return None
    try:
        p = subprocess.run(["git", "--git-dir", where, "show", f"{sha}:{repoconfig.CONFIG_PATH}"]
                           if git.get("common_dir") else ["git", "-C", where, "show", f"{sha}:{repoconfig.CONFIG_PATH}"],
                           capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return featuresmod.from_text(p.stdout.decode("utf-8", "replace")) if p.returncode == 0 else None


def _notices(log):
    """Readiness T1: what the conversation relays once — the latest notice of each kind (an attended child of an
    epic, P3). [{kind, note}]"""
    latest = {}
    for line in log:
        kind = (line.get("data") or {}).get("kind")
        if line.get("event") == codes.LogEvent.WARNING.value and kind == driver.EPIC_CHILD_NOTICE:
            latest[kind] = {"kind": kind, "note": line.get("note")}
    return list(latest.values())


def _stage3_lines(rep):
    """The stage-3 part of the status text (§2.12): nothing when nothing happened."""
    lines = []
    if rep.get("requests"):
        lines.append("- step requests:")
        lines += [f"  {q['from_step']:<16} {q['op']} {q['step']} ({q['trigger']}): {q['outcome']}"
                  + (f" ({q['reason']})" if q.get("reason") else "") for q in rep["requests"]]
    irr = rep.get("irreversible") or {}
    if irr.get("detected"):
        lines.append("- irreversible changes:")
        for d in irr["detected"]:
            mark = "WAITING for a human" if d in irr["waiting"] else d["level"]
            lines.append(f"  {d['category']:<22} {d['code'] or d['path']} (step {d['step']}): {mark}"
                         + (f" - lowered by the settings from {d['default_level']}" if d["lowered"] else ""))
    if rep.get("raised"):
        lines.append("- raised sessions:")
        for r in rep["raised"]:
            up = [f"{k} {v[0]} -> {v[1]}" for k, v in (r.get("raised") or {}).items() if v]
            lines.append(f"  {r['step']:<16} attempt {r['attempt']}: {', '.join(up) or 'nothing left to raise'}"
                         + (" (top of the allow-list)" if r.get("capped") else ""))
    if rep.get("included_fixes"):
        lines.append("- included fixes (they block an acceptance criterion):")
        lines += [f"  {f['id']:<4} {f['kind']} at {f['where']} - handled by {f['handled_by']}, "
                  f"{f['verdict'] or 'not judged yet'}" for f in rep["included_fixes"]]
    if rep.get("followups"):
        lines.append("- follow-ups:")
        for f in rep["followups"]:
            what = "local record only" if f["private_path"] else "dry run" if f["dry_run"] else f"issue {f['number']}"
            lines.append(f"  {f['key']:<14} {f['kind']} {f['disposition']}: {what}")
    if rep.get("security_findings"):
        lines.append("- security findings (engine-local - they were never written to GitHub):")
        lines += ["  " + x for x in rep["security_findings"].rstrip("\n").split("\n")]
    return lines


def _format_status(rep):
    lines = [f"Issue {rep['repo']}#{rep['issue']}"]
    if rep["running"]:
        lines.append(f"- engine running (pid {rep['lock'].get('pid')})")
    elif rep["rc"] is not None:
        lines.append(f"- engine finished, exit {rep['rc']}")
    for n in rep.get("notices") or ():
        lines.append(f"- notice: {n['note']}")
    if rep.get("features") and not featuresmod.is_default(rep["features"]):
        lines.append(f"- features: {featuresmod.describe(rep['features'])}")
    ep = rep.get("epic")
    if ep is not None:                                   # 1.1.0 E8: an epic parent (epic.json)
        if ep.get("problem"):
            lines.append(f"- epic.json unreadable: {ep['problem']}")
        else:
            lines += ["- " + line if i == 0 else line for i, line in enumerate(epicmod.status_text(ep).rstrip("\n").split("\n"))]
    if rep["state"] is None and ep is not None:
        pass
    elif rep["state"] is None:
        lines.append("- no engine state (not started)")
        refused = [e for e in rep["last_events"] if (e.get("data") or {}).get("refused")]
        if refused:
            lines.append(f"- refused: {refused[-1].get('note') or refused[-1].get('code')}")
    else:
        if rep["stop"]:
            st = rep["stop"]
            lines.append(f"- stopped: {st['status']} — {st['reason']} at {st.get('step') or '—'}"
                         + (f" ({st['note']})" if st.get("note") else ""))
            rec = st.get("recommendation")
            if rec:
                lines.append(f"- leader recommendation: {rec['answer']}" + (f" {rec['step']}" if rec.get("step") else "")
                             + f" (reason {rec['reason']})" + (f" — {rec['note']}" if rec.get("note") else ""))
            failed = st.get("leader_failed")
            if failed:
                lines.append(f"- the leader could not answer: {failed['code']}"
                             + (f" / {failed['detail']}" if failed.get("detail") else ""))
            if st["reason"] == codes.StopReason.PREREQUISITE_WAIT.value:        # 1.5.7 P5
                lines.append(f"- waiting for {_numbers(st.get('prerequisites'))} to be merged since {st.get('at')}"
                             + (f" (looked {st['checked_at']})" if st.get("checked_at") else "")
                             + " — nobody has to answer: resume WITHOUT an answer looks again (merged → analyze again; "
                               "closed without merge → a person's plan gate)")
            req = (rep["state"] or {}).get("human_evidence")
            if st["reason"] == codes.StopReason.HUMAN_EVIDENCE.value and isinstance(req, dict):
                # 1.3.0 E2: the line a person runs in a terminal (the Issue comment names no engine path)
                lines += [f"- human evidence: request {req['request']}, expect {req['expect']} — a person runs this in a "
                          "terminal, not in the Claude conversation (it refuses without one):",
                          "  " + humanevidence.helper_line(os.path.join(_plugin_root(), "skills", "gld", "engine",
                                                                        "engine.py"), rep["repo"], rep["issue"])]
        q = rep["question"]
        if q and q.get("leader_turn"):
            lines.append("- waiting for the leader: resume WITHOUT an answer calls the leader again (exit 11)")
        elif q and q.get("allowed_answers"):
            lines.append(f"- answers: {', '.join(q['allowed_answers'])}")
        elif q and q.get("crashed"):
            lines.append(f"- the engine died while `{q['step']}` was running — resume reruns it")
        base = _base_line(rep.get("base"))
        if base:
            lines.append(base)
        if rep["pr"]:
            lines.append(f"- pull request {rep['pr']['number']} {rep['pr'].get('url') or ''}".rstrip())
        if rep.get("closed"):
            lines.append(f"- closed as decided ({rep['closed']['reason']}) — no pull request")
        if rep.get("leader_calls"):
            lines.append("- leader decisions:")
            for c in rep["leader_calls"]:
                what = c.get("answer") or f"no answer ({c.get('failed') or 'stopped'})"
                lines.append(f"  {c['situation']:<26} {what}" + (f" {c['step']}" if c.get("step") else "")
                             + (f" ({c['reason']})" if c.get("reason") else "")
                             + (f" ${c['cost_usd']:.2f}" if isinstance(c.get("cost_usd"), (int, float)) else ""))
        lines += _stage3_lines(rep)
        t = rep["totals"] or {}
        lines.append(f"- attempts {t.get('attempts', 0)}, cost ${t.get('cost_usd', 0.0):.2f}{github.cost_split_text(t)}, "
                     f"warnings {t.get('warnings', 0)}")
        for s in rep["steps"]:
            lines.append(f"  {s['id']:<16} {s['status']:<12} attempt {s['latest_attempt'] or '—'}"
                         + (f"  on_fail {s['on_fail_count']}" if s["on_fail_count"] else ""))
        if rep.get("local"):                             # 1.5.11 R2: features.local-test-cases
            lines.append(f"- local model ({', '.join(rep['local']['steps'])}): {localprovider.seat_text(rep['local'])}")
    waits = rep.get("prerequisite_waits") or []
    if waits:                                            # 1.5.7 P5: so that a long wait is not forgotten
        lines.append(f"- waiting for a prerequisite in {rep['repo']} on this machine ({len(waits)}):")
        for w in waits:
            days = _days_since(w.get("since"))
            lines.append(f"  #{w['issue']} waits for {_numbers(w.get('prerequisites'))} since {w.get('since') or '?'}"
                         + (f" ({days} days)" if days is not None else ""))
    lines.append(f"- records: {rep['records']}")
    return "\n".join(lines) + "\n"


def _numbers(nums):
    return ", ".join(f"#{n}" for n in nums or ()) or "—"


def _days_since(ts, now=None):
    """Whole days from a record time (UTC `…Z`) to now, or None when it does not read."""
    try:
        at = calendar.timegm(time.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None
    return max(0, int(((time.time() if now is None else now) - at) // 86400))


def _status(args, environ, out, stage=None):
    paths = _paths(args, environ)
    deadline = time.time() + max(0.0, args.wait)
    while args.wait > 0 and lifecycle.read_rc(paths) is None and time.time() < deadline:
        time.sleep(min(WAIT_POLL_S, max(0.0, deadline - time.time())))
    rep = status_report(paths, stage)
    if args.json:
        out.write(json.dumps(rep, ensure_ascii=False, indent=2, default=str) + "\n")
    else:
        out.write(_format_status(rep))
    rc = rep["rc"]
    if rep["running"] or rc is None:
        return EXIT_OK
    return rc if rc in (EXIT_OK, EXIT_LOCKED, EXIT_REFUSED, EXIT_NEEDS_HUMAN, EXIT_NEEDS_LEADER) else EXIT_NEEDS_HUMAN


# --- owned (readiness T1 P5) ---------------------------------------------------------------

def owned_report(paths, gh):
    """{owned, records, remote_branch, open_pr, summary_comment, problem}: the three marks of an Issue the engine
    works on — engine records on this machine (state.json), its branch gld/<N> on the remote (and that branch's open
    pull request), the engine's summary comment on the Issue. `owned` is True when one is there, False when none
    is, None when a GitHub fact could not be read (`problem` says which) — the stage commands refuse on True and
    on None (_preflight.md Section 0)."""
    try:                                                 # lexists first: a read never creates the engine home
        records = os.path.lexists(paths.state) and store.load_state(paths) is not None
    except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath):
        records = True                                   # a broken state.json is still the engine's
    records = records or epicmod.has_record(paths.engine_home, paths.repo, paths.issue)     # 1.1.0 E8: an epic
    rep = {"repo": paths.repo, "issue": paths.issue, "owned": None, "records": records, "remote_branch": None,
           "open_pr": None, "summary_comment": None, "problem": None}
    try:
        remote = sprinttracker.remote_state(gh, paths.issue)
        rep["remote_branch"], rep["open_pr"] = remote["branch"], remote["open_pr"]
        rows = gh.api("GET", gh.path("issues", paths.issue, "comments"), paginate=True) or []
        if not isinstance(rows, list):
            raise github.GhError("comments: not a list")
        rep["summary_comment"] = github.marked_comment_id(         # 1.2.0 H2: a collaborator's comment only
            rows, same=lambda first: first in (github.SUMMARY_MARKER, epicmod.SUMMARY_MARKER))
    except github.GhError as e:
        rep["problem"] = str(e)[:300]
    marks = records or bool(rep["remote_branch"]) or rep["open_pr"] is not None or rep["summary_comment"] is not None
    rep["owned"] = True if marks else (None if rep["problem"] else False)
    return rep


def _owned(args, environ, out, units=None):
    paths = _paths(args, environ)
    gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
    rep = owned_report(paths, gh)
    if args.json:
        out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
    elif rep["owned"]:
        what = [w for w, on in (("engine records on this machine", rep["records"]),
                                (f"{driver.BRANCH_PREFIX}{paths.issue} on the remote", rep["remote_branch"]),
                                (f"its pull request #{rep['open_pr']}", rep["open_pr"] is not None),
                                ("the engine's summary comment", rep["summary_comment"] is not None)) if on]
        out.write(f"engine Issue {paths.repo}#{paths.issue}: {', '.join(what)} — use /gld resume {paths.issue} "
                  f"(state: /gld status {paths.issue})\n")
    elif rep["owned"] is None:
        out.write(f"cannot tell whether the engine works on {paths.repo}#{paths.issue}: {rep['problem']}\n")
    else:
        out.write(f"not an engine Issue: {paths.repo}#{paths.issue}\n")
    return EXIT_OK if rep["owned"] is False else EXIT_REFUSED


# --- 1.2.0 RB1: rollback ------------------------------------------------------------------------------------------------

def _rollback(args, environ, out, units=None):
    home = pathsmod.engine_home(environ)
    if args.mark_reverted is not None:
        if args.apply or args.keep_remote or args.delete_remote or args.close_followups:
            out.write("refused: --mark-reverted takes no --apply / --keep-remote / --delete-remote / "
                      "--close-followups\n")
            return EXIT_REFUSED
        wrote = rollbackmod.mark_reverted(home, args.repo, args.issue, args.mark_reverted)
        rep = {"repo": args.repo, "issue": args.issue, "revert_pr": args.mark_reverted, "recorded": wrote}
        out.write(json.dumps(rep, indent=2) + "\n" if args.json else
                  f"#{args.issue}: reverted by PR #{args.mark_reverted} — "
                  + ("recorded in the digest\n" if wrote else "the digest had it already\n"))
        return EXIT_OK
    if args.keep_remote and args.delete_remote:
        out.write("refused: --keep-remote and --delete-remote say opposite things — pick one\n")
        return EXIT_REFUSED
    gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
    rc, rep = rollbackmod.Rollback(home, args.repo, args.issue, gh, environ=environ, keep_remote=args.keep_remote,
                                   delete_remote=args.delete_remote,
                                   close_followups=args.close_followups).run(apply=args.apply)
    if args.json:
        out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
        return rc
    out.write(_rollback_text(rep))
    return rc


def _rollback_text(rep):
    head = f"rollback {rep['repo']}#{rep['issue']}"
    if rep["case"] != rollbackmod.CASE_UNDO or not rep["steps"]:
        return f"{head}: refused ({rep['case']}): {rep['problem']}\n"
    lines = [head + (" — applied" if rep["applied"] else " — dry run (nothing changed; --apply does it)")]
    for s in rep["steps"]:
        lines.append(f"  {s['step']}: {s['status']} — {s['detail']}")
    for f in rep["followups"]:
        if f["action"] != "listed":
            lines.append(f"    follow-up #{f['number']}: {f['action']}" + (f" ({f['why']})" if f["why"] else ""))
    for w in rep["warnings"]:
        lines.append(f"  warning: {w}")
    if rep["stopped_at"]:
        lines.append(f"stopped at {rep['stopped_at']} — what is above it is done; run it again after fixing that")
    elif rep["applied"]:
        lines.append(f"rolled back — /gld dev {rep['issue']} starts over")
    return "\n".join(lines) + "\n"


# 1.2.0 DC5: what taken / triage --facts-only say when the default branch's settings were not read — every switch at
# its default (features.KNOWN; 1.2.0 K1 turned eight on), as sprint plan / check read None (sprint.member_blocks).
FEATURES_NOT_READ = "not read — every switch counts at its default"


def _default_branch_features(gh):
    """1.1.0 E1: the feature switches (features.state) of the engine settings committed on the default branch — what a
    run starting now reads (sprint plan asks `features.epics`, epic.md §4.2). No settings file → the defaults; GitHub
    not answering or a file that is not a JSON object → None (FEATURES_NOT_READ: the plan reads None as the
    defaults — `features.epics` off; 1.2.0 K1: the eight switches on by default count as on, features.KNOWN)."""
    try:
        text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
    except github.GhError:
        return None
    return featuresmod.state(None) if text is None else featuresmod.from_text(text)


def _epic(args, environ, out, units=None):
    """`engine.py epic check` (1.1.0 E8, epic.md §4.14): the children of epic `--issue`, their order, the sibling /
    outside dependencies, what a run would start now and on which base, why the rest waits — GitHub and this
    machine's records read only (no write, no session). Exit 0; 4 when GitHub does not answer or the dependencies
    have a cycle."""
    u = units or driver.Units()
    gh = u.make_gh(args.repo, environ, _plugin_root())
    try:
        default = sprinttracker.default_branch(gh)
        rep = epicmod.look(gh, u.epic or epicmod.default_units(None), pathsmod.engine_home(environ), args.repo,
                           args.issue, default)
    except (github.GhError, epicgraph.EpicGraphError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if args.json else epicmod.check_text(rep))
    return EXIT_OK


def _preflight(args, environ, out, units=None):
    """`engine.py preflight` (1.5.14 N10, gxengine/preflight.py): gh-auth and repo; 1.5.14 N11 `--checkout`: the
    setup notices (harnesswrite.setup_checks — hook, harness-version), `--local`: those only. Exit 0, 4 when one
    fails (a notice never does)."""
    if not args.checkout and (args.local or not args.repo):
        out.write("refused: " + ("--local reads only the --checkout notices" if args.local else
                                 "without --repo the repository is the --checkout's origin") + " — name the checkout\n")
        return EXIT_USAGE
    repo, why = args.repo, ""
    if not repo and not args.local:
        repo, why = preflightmod.origin_repo(os.path.realpath(args.checkout), environ)
    if args.local:
        checks = []
    elif repo is None:
        fix = "run it with --repo OWNER/REPO (the GitHub repository this checkout works on)"
        checks = [preflightmod.check("gh-auth", preflightmod.SKIP, why),
                  preflightmod.check("repo", preflightmod.FAIL, why, fix)]
    else:
        checks = preflightmod.github_checks(
            repo, environ, lambda: (units or driver.Units()).make_gh(repo, environ, _plugin_root()))
    if args.checkout:
        deps = harnesswrite.bind(initharness.harness_deps())
        top = deps.top_of(os.path.realpath(args.checkout), environ)
        checks += (harnesswrite.setup_checks(top, _plugin_root(), environ) if top else
                   [preflightmod.check("harness", preflightmod.WARN, f"{args.checkout} is not a git checkout")])
    return preflightmod.write(preflightmod.report(repo, checks), out, as_json=args.json)


def _taken(args, environ, out, units=None):
    """`engine.py taken`: {closing_prs: {N: [{number, head, via}]}, engine_branches: [N], features: features.state of
    the default branch's settings or null}. Exit 0; 4 when GitHub does not answer the first two (sprint plan then
    decides nothing from it) — the switches not read are null, no refusal."""
    gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
    try:
        closing, branches = github.open_closing_map(gh), sprinttracker.engine_branches(gh)
    except github.GhError as e:
        out.write(f"refused: cannot tell which Issues are taken: {e}\n")
        return EXIT_REFUSED
    feats = _default_branch_features(gh)
    flowing = None
    if feats and (feats["known"].get("flow") or {}).get("enabled"):                  # 1.4.0 F1-5: the flow's items
        flowing = flowmod.in_progress(pathsmod.FlowPaths(pathsmod.engine_home(environ), args.repo))
    if args.json:
        obj = {"closing_prs": {str(n): v for n, v in sorted(closing.items())}, "engine_branches": branches,
               "features": feats}
        if flowing is not None:
            obj["flow"] = flowing
        out.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK
    taken = sorted(set(closing) | set(branches) | set(flowing or ()))
    out.write("features (default branch settings): "
              + (featuresmod.describe(feats) if feats else FEATURES_NOT_READ) + "\n")
    out.write(f"taken Issues of {args.repo}: {len(taken)}\n")
    for n in taken:
        what = []
        if n in closing:
            what.append("open pull request " + ", ".join("#%d (%s)" % (p["number"], p["head"]) for p in closing[n]))
        if n in branches:
            what.append(f"{driver.BRANCH_PREFIX}{n} on the remote")
        if n in (flowing or ()):
            what.append("the flow's item (engine.py flow status)")
        out.write(f"  #{n}: {' · '.join(what)}\n")
    return EXIT_OK


# --- 1.2.0 triage (readiness/v110/triage.md) -----------------------------------------------------------------------

def _triage_facts_text(inp, feats):
    out = ["features (default branch settings): "
           + (featuresmod.describe(feats) if feats else FEATURES_NOT_READ),
           f"triage queue of {inp['repo']}: {len(inp['candidates'])} engine follow-up(s) waiting"]
    for c in inp["candidates"]:
        d, o = c["discovery"], c["origin"]
        pr = f" (PR #{o['pr']} {o['pr_state'] or 'state unknown'})" if o["pr"] else ""
        out.append(f"  #{c['number']} {c['title']} — from #{o['issue']}{pr} · {d['kind'] or '?'} · {d['where'] or '?'}")
        hits = inp["clues"]["search"].get(str(c["number"]))
        shown = "not answered" if hits is None else (", ".join(f"#{h['number']} ({h['state']})" for h in hits)
                                                     or "no hit")
        out.append("    search: " + shown)
    sk = inp["skipped"]
    if sk["not_engine"]:
        out.append("  not the engine's (no marker — never in a meeting): " + ", ".join(f"#{n}" for n in sk["not_engine"]))
    if sk["over_limit"]:
        out.append("  over this meeting's limit (next meeting): " + ", ".join(f"#{n}" for n in sk["over_limit"]))
    out.append(f"pairs to look at: {len(inp['clues']['pairs'])}")
    out += [f"  #{p['a']} · #{p['b']}: {'; '.join(p['why'])}" for p in inp["clues"]["pairs"]]
    out.append(f"open follow-ups shown as clues: {len(inp['clues']['open_followups'])}")
    a = inp["allowed"]
    out.append("allowed: " + ", ".join(a["decisions"]) + "".join(f" (no {d}: {why})" for d, why in a["narrowed"]))
    return "\n".join(out) + "\n"


def _triage_report_text(rep, dry):
    if rep["failure"]:
        where = f"meeting {rep['meeting']} " if rep["meeting"] else ""
        return (f"triage {where}not held: {rep['failure']['code']} — {rep['failure']['detail']} "
                "(the follow-ups keep waiting)\n")
    if rep["meeting"] is None:
        return "triage: nothing waiting\n"
    out = [f"triage meeting {rep['meeting']} held{' (dry run — nothing written to GitHub)' if dry else ''}: "
           f"{len(rep['applied'])} decision(s), ${rep['cost_usd']:.2f}"]
    for r in rep["applied"]:
        out.append(f"  #{r['number']}: {r['decision']} ({r['priority']}) — {r['status']}"
                   + (f": {r['error']}" if r["error"] else ""))
    for p in rep["prs"]:
        out.append(f"  PR #{p['number']}: {p['status']}")
    return "\n".join(out) + "\n"


def _triage_meeting(args, environ, out, units, gh):
    """`engine.py triage` without --facts-only (TR4): the switch and the settings of the default branch, then one
    meeting (triage.run). Exit 0 held or nothing waiting · 4 switched off, settings unreadable, meeting not held · 3
    another meeting holds the lock."""
    try:
        text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
        raw = json.loads(text) if text is not None else None
    except (github.GhError, ValueError) as e:
        out.write(f"refused: cannot read the engine settings of the default branch: {e}\n")
        return EXIT_REFUSED
    if not featuresmod.enabled(raw, "triage"):
        out.write(f"refused: switched off — {featuresmod.off_reason(raw, 'triage')}\n")
        return EXIT_REFUSED
    cfg = repoconfig.RepoConfig(raw)
    dry = bool(args.dry_run or cfg.followups_dry_run())
    tp = pathsmod.TriagePaths(pathsmod.engine_home(environ), args.repo)
    factory = getattr(units, "triage_seats", None) or (lambda t, k: triagemod.SessionSeats(
        t, k, environ=environ, plugin_root=_plugin_root(), config_raw=cfg.raw))
    say = (lambda line: None) if args.json else (lambda line: out.write(line + "\n"))
    rep = triagemod.run(gh, tp, trigger=triagemod.MANUAL, dry_run=dry, seats_factory=factory, say=say,
                        max_usd=cfg.triage_meeting_max_usd())                  # 1.5.7 D (H14)
    if args.json:
        out.write(json.dumps(dict(rep, dry_run=dry), ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(_triage_report_text(rep, dry))
    if rep["failure"] and rep["failure"]["code"] == "lock-busy":
        return EXIT_LOCKED
    return EXIT_REFUSED if rep["failure"] else EXIT_OK


def _triage(args, environ, out, units=None):
    """`engine.py triage`: --facts-only reads the queue and the clues and prints the meeting input — no session, no
    GitHub write, whatever the switch says (the switch is shown); otherwise one meeting (_triage_meeting)."""
    units = units or driver.Units()
    gh = units.make_gh(args.repo, environ, _plugin_root())
    if not args.facts_only:
        return _triage_meeting(args, environ, out, units, gh)
    feats = _default_branch_features(gh)
    try:
        inp = triagemod.collect(gh, trigger=triagemod.MANUAL)
    except github.GhError as e:
        out.write(f"refused: cannot read the triage queue: {e}\n")
        return EXIT_REFUSED
    if args.json:
        out.write(json.dumps({"features": feats, "input": inp}, ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(_triage_facts_text(inp, feats))
    return EXIT_OK


# --- dev / resume --------------------------------------------------------------------------

def _note_path(paths):
    return os.path.join(paths.issue_dir, NOTE_FILE)


def _read_note(path):
    with open(path, "rb") as f:
        data = f.read(NOTE_MAX_BYTES + 1)
    if len(data) > NOTE_MAX_BYTES:
        raise ValueError(f"the note file is larger than {NOTE_MAX_BYTES} bytes")
    return data.decode("utf-8")


def _pr_mode(args):
    return bool(args.pr_review or args.dismiss)


def _mode_problem(args, stage):
    """Stage 3: --pr-review / --dismiss stand alone. None when the arguments fit together. 1.3.0 E2: --evidence too."""
    if args.reason_file and not args.dismiss:
        return "--reason-file goes with --dismiss only"
    if args.evidence:
        if stage < 3:
            return "--evidence exists from stage 3"
        if args.pr_review or args.dismiss or args.answer or args.step or args.close_reason or args.template or args.add \
                or args.note_file or args.reason or args.allow_test_change or args.sprint or args.epic:
            return "--evidence stands alone (no answer, step, note, reason or other resume)"
        return None
    if not _pr_mode(args):
        return None
    if stage < 3:
        return "--pr-review and --dismiss exist from stage 3"
    if args.pr_review and args.dismiss:
        return "--pr-review and --dismiss are two different resumes"
    if args.allow_test_change or args.sprint or args.epic:
        return "--pr-review / --dismiss take no --allow-test-change, --sprint or --epic"
    if args.answer or args.step or args.close_reason or args.template or args.add or args.note_file or args.reason:
        return "--pr-review / --dismiss take no answer, step, note or reason code"
    if args.dismiss and not (args.reason_file or args.note_from_records):
        return "--dismiss needs --reason-file"
    return None


def _stage4_problem(args, stage, note):
    """Stage 4: --allow-test-change (H21) and --sprint (D6) of a resume. None when the arguments fit together."""
    if args.sprint or args.epic:
        flag = "--sprint" if args.sprint else "--epic"
        if stage < codes.STAGE4:
            return f"{flag} exists from stage 4"
        if not args.foreground or args.answer != codes.LeaderAnswer.RERUN.value or args.step or args.allow_test_change:
            return f"{flag} goes with --foreground --answer rerun and nothing else"
    if args.allow_test_change:
        if stage < codes.STAGE4:
            return "--allow-test-change exists from stage 4"
        return testchange.args_problem(args.answer, args.step, args.allow_test_change, note)
    return None


ADD_REFUSED = ("refused: --add goes with --answer plan only (from stage 3) - a replan goes back to the plan gate, "
               "whose plan answer adds steps\n")
"""1.1.2: a human's `--add STEP` (catalog steps the plan adds, the leader's `adjust`) with any other answer."""


def _check_resume(args, paths, out, stage=None):
    """Validate a resume before detaching. Returns an exit code or None (go on).

    Stage 2: a needs_leader stop takes no answer (D24 — the engine calls the leader again);
    `--close-reason` goes with close-as-decided only and close-as-decided needs it (D17)."""
    stage = defaults.ENGINE_STAGE if stage is None else stage
    if args.close_reason and args.answer != codes.LeaderAnswer.CLOSE_AS_DECIDED.value:
        out.write("refused: --close-reason goes with --answer close-as-decided only\n")
        return EXIT_REFUSED
    if args.answer == codes.LeaderAnswer.CLOSE_AS_DECIDED.value and not args.close_reason:
        out.write(f"refused: close-as-decided needs --close-reason {'|'.join(codes.CloseReason.values())}\n")
        return EXIT_REFUSED
    if args.template and (args.answer != codes.LeaderAnswer.PLAN.value or stage < 3):
        out.write("refused: --template goes with --answer plan only (from stage 3)\n")
        return EXIT_REFUSED
    if args.add and (args.answer != codes.LeaderAnswer.PLAN.value or stage < 3):
        out.write(ADD_REFUSED)
        return EXIT_REFUSED
    holder = lifecycle.lock_holder(paths)
    if holder is not None:
        out.write(lifecycle.locked_text(paths, holder.get("pid")) + "\n")
        return EXIT_LOCKED
    try:
        state = store.load_state(paths)
    except store.FormatMismatch as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    if state is None:
        if epicmod.has_record(paths.engine_home, paths.repo, paths.issue) and not _pr_mode(args):
            return _check_epic_resume(args, paths, out)
        out.write("refused: there is no engine state for this Issue (run dev first)\n")
        return EXIT_REFUSED
    if args.evidence:
        stop = state.get("stop") or {}
        if stop.get("reason") != codes.StopReason.HUMAN_EVIDENCE.value or not state.get("human_evidence"):
            out.write("refused: --evidence answers a human-evidence stop, and none waits\n")
            return EXIT_REFUSED
        return None
    if _pr_mode(args):
        problem = lifecycle.pr_review_problem(state) if args.pr_review else \
            lifecycle.dismiss_problem(paths, state, args.dismiss)
        if problem:
            out.write(f"refused: {problem}\n")
            return EXIT_REFUSED
        return None
    q = lifecycle.pending_question(state, stage, soft_answered=lifecycle.soft_budget_answered(paths, state),
                                   procedure=driver.recorded_procedure(state, stage))
    if q is None:
        if args.answer:
            out.write("refused: the Issue is not stopped — nothing to answer\n")
            return EXIT_REFUSED
        return None
    if q["crashed"]:
        if args.answer:
            out.write("refused: the engine died mid-step; resume without --answer reruns that step\n")
            return EXIT_REFUSED
        return None
    if q.get("leader_turn"):
        if args.answer:
            out.write(f"refused: the leader answers the {q['reason']} stop (needs_leader) — resume without "
                      "--answer calls the leader again\n")
            return EXIT_REFUSED
        return None
    if not args.answer:
        out.write(f"refused: stopped for {q['reason']} at {q.get('step') or '—'}; "
                  f"--answer one of: {', '.join(q['allowed_answers'])}\n")
        return EXIT_REFUSED
    if args.answer not in q["allowed_answers"]:
        out.write(f"refused: answer {args.answer!r} is not allowed for {q['reason']}; "
                  f"allowed: {', '.join(q['allowed_answers'])}\n")
        return EXIT_REFUSED
    return None


def _check_epic_resume(args, paths, out):
    """1.1.0 E4: a resume of an epic parent (epic.json, no state.json). Without an answer the children are looked at
    again; an answer must fit the epic's stop (codes.EPIC_ALLOWED_ANSWERS)."""
    try:
        rec = store.load_epic(paths)
    except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath) as e:
        out.write(f"refused: epic.json: {e}\n")
        return EXIT_REFUSED
    stop = (rec or {}).get("stop")
    if args.step or args.close_reason or args.template or args.add or args.allow_test_change or args.reason:
        out.write("refused: an epic's answer takes no --step, --reason, --close-reason, --template, --add or "
                  "--allow-test-change\n")
        return EXIT_REFUSED
    if not args.answer:
        return None
    if not stop:
        out.write(f"refused: epic #{paths.issue} is not stopped — nothing to answer\n")
        return EXIT_REFUSED
    allowed = epicmod.allowed_answers(stop)
    if args.answer not in allowed:
        out.write(f"refused: answer {args.answer!r} is not allowed for {stop['reason']}; allowed: {', '.join(allowed)}\n")
        return EXIT_REFUSED
    return None


def _detach(paths, argv_tail, environ, out):
    root = store._root(paths)
    fsafe.make_dirs(paths.issue_dir, root=root)
    holder = lifecycle.lock_holder(paths)
    if holder is not None:
        out.write(lifecycle.locked_text(paths, holder.get("pid")) + "\n")
        return EXIT_LOCKED
    argv = lifecycle.engine_argv(_plugin_root(), argv_tail + ["--foreground"])
    pid = lifecycle.spawn_detached(argv, paths.engine_log, paths.engine_rc, env=environ, cwd=os.getcwd())
    out.write(f"engine started (pid {pid})\nlog: {paths.engine_log}\nrc: {paths.engine_rc}\n")
    dashboardmod.after_start(paths.engine_home, environ, out, _plugin_root(), paths=paths,   # 1.3.0 D1 F8
                             checkout=argv_tail[argv_tail.index("--checkout") + 1] if "--checkout" in argv_tail else None)
    return EXIT_OK


def _dev(args, environ, out, units=None, stage=None):
    paths = _paths(args, environ)
    tail = ["dev", "--repo", args.repo, "--issue", str(args.issue), "--mode", args.mode]
    checkout = os.path.realpath(args.checkout or os.getcwd())
    tail += ["--checkout", checkout]
    stage = defaults.ENGINE_STAGE if stage is None else stage
    start = _start_options(args)
    if args.base is not None:                                         # 1.5.11 S: a person's stack
        if start is not None or args.epic_run is not None or args.until is not None:
            out.write("refused: --base is a person's stack — not with a sprint's or an epic's start input\n")
            return EXIT_REFUSED
        tail += ["--base", str(args.base)]
    epic_run = None
    if args.epic_run is not None or args.until is not None:
        if args.epic_run is None or start is not None or not args.foreground or \
                args.mode != codes.RunMode.UNATTENDED.value:
            out.write("refused: --epic-run [--until] goes with --foreground --mode unattended and no start input\n")
            return EXIT_REFUSED
        epic_run = {"sprint": args.epic_run, "until": args.until}
    if start is not None:
        problem = start.problem(args.mode, stage) or (
            None if args.foreground else "a sprint member runs in the foreground (the supervisor starts it)")
        if problem:
            out.write(f"refused: {problem}\n")
            return EXIT_REFUSED
    if not args.foreground:
        return _detach(paths, tail, environ, out)
    before = _made(paths)
    rc = driver.run_issue(args.repo, args.issue, args.mode, _plugin_root(), environ, checkout=checkout,
                          units=units, out=out, stage=stage, **({"start": start} if start is not None else {}),
                          **({"epic_run": epic_run} if epic_run is not None else {}),
                          **({"base_pr": args.base} if args.base is not None else {}))
    _triage_run_end(args, environ, out, units, paths, before, member=start is not None or epic_run is not None)
    return rc


def _start_options(args):
    """driver.StartOptions of the hidden sprint arguments, or None when none was given."""
    if args.base_sha is None and args.base_branch is None and not args.draft and args.sprint is None \
            and args.epic is None:
        return None
    return driver.StartOptions(args.base_sha, args.base_branch, args.draft, args.sprint, args.epic)


def _resume(args, environ, out, units=None, stage=None):
    paths = _paths(args, environ)
    note = ""
    problem = _mode_problem(args, defaults.ENGINE_STAGE if stage is None else stage)
    if problem:
        out.write(f"refused: {problem}\n")
        return EXIT_REFUSED
    note_file = args.reason_file or args.note_file
    if args.note_from_records:
        try:
            note = _read_note(_note_path(paths))
        except FileNotFoundError:
            note = ""
    elif note_file:
        try:
            note = _read_note(note_file)
        except (OSError, ValueError, UnicodeDecodeError) as e:
            out.write(f"refused: cannot read the note file: {e}\n")
            return EXIT_REFUSED
    problem = _stage4_problem(args, defaults.ENGINE_STAGE if stage is None else stage, note)
    if problem:
        out.write(f"refused: {problem}\n")
        return EXIT_REFUSED
    if args.foreground and (args.close_reason and args.answer != codes.LeaderAnswer.CLOSE_AS_DECIDED.value):
        out.write("refused: --close-reason goes with --answer close-as-decided only\n")
        return EXIT_REFUSED
    if args.foreground and args.template and args.answer != codes.LeaderAnswer.PLAN.value:
        out.write("refused: --template goes with --answer plan only (from stage 3)\n")
        return EXIT_REFUSED
    if args.foreground and args.add and (args.answer != codes.LeaderAnswer.PLAN.value
                                         or (defaults.ENGINE_STAGE if stage is None else stage) < 3):
        out.write(ADD_REFUSED)
        return EXIT_REFUSED
    if not args.foreground:
        rc = _check_resume(args, paths, out, stage)
        if rc is not None:
            return rc
        rc = _flow_handover(args, environ, out, note)                       # 1.4.0 F1-5
        if rc is not None:
            return rc
        tail = ["resume", "--repo", args.repo, "--issue", str(args.issue)]
        if args.answer:
            tail += ["--answer", args.answer]
        if args.step:
            tail += ["--step", args.step]
        if args.reason:
            tail += ["--reason", args.reason]
        if args.close_reason:
            tail += ["--close-reason", args.close_reason]
        if args.template:
            tail += ["--template", args.template]
        for a in args.add or ():
            tail += ["--add", a]
        for p in args.allow_test_change or ():
            tail += ["--allow-test-change", p]
        if args.pr_review:
            tail += ["--pr-review"]
        if args.dismiss:
            tail += ["--dismiss", args.dismiss]
        if args.evidence:
            tail += ["--evidence", os.path.realpath(os.path.abspath(args.evidence))]
        if note or args.dismiss:
            root = store._root(paths)
            fsafe.make_dirs(paths.issue_dir, root=root)
            fsafe.write_text(_note_path(paths), note, root=root, mode=0o600)
            tail += ["--note-from-records"]
        return _detach(paths, tail, environ, out)
    answer = None
    if args.answer:
        answer = {"answer": args.answer, "step": args.step, "reason": args.reason, "note": note,
                  "close_reason": args.close_reason, "template": args.template}
        if args.add:
            answer["add"] = list(args.add)
        if args.allow_test_change:
            answer["allow_test_change"] = list(args.allow_test_change)
        if args.sprint:
            answer["sprint"] = args.sprint
        if args.epic:
            answer["epic"] = args.epic
    elif args.pr_review:
        answer = {"pr_review": True}
    elif args.dismiss:
        answer = {"dismiss": args.dismiss, "note": note}
    elif args.evidence:
        answer = {"evidence": os.path.realpath(os.path.abspath(args.evidence))}      # 1.3.0 E2
    before = _made(paths)
    rc = driver.run_issue(args.repo, args.issue, codes.RunMode.ATTENDED.value, _plugin_root(), environ,
                          units=units, out=out, answer=answer, stage=defaults.ENGINE_STAGE if stage is None else stage)
    if args.note_from_records:
        try:
            os.unlink(_note_path(paths))
        except FileNotFoundError:
            pass
    _triage_run_end(args, environ, out, units, paths, before, member=bool(args.sprint or args.epic))
    return rc


def _made(paths):
    """1.5.7 M: triage.waiting_made of the Issue's state.json now (0 when there is none or it cannot be read)."""
    try:
        return triagemod.waiting_made(store.load_state(paths))
    except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, OSError, ValueError):
        return 0


def _triage_run_end(args, environ, out, units, paths, before, member):
    """1.5.7 M R3 (readiness/v110/triage.md §2.3; features.triage-auto): after a foreground `dev` / `resume` — its
    Issue lock released — one triage meeting when this run made new follow-up Issues (waiting_made after minus
    `before`). Never for a supervisor's member (`member`: a start input, a sprint / epic seat's rerun, a sprint's epic
    run), nor while the repository's supervisor runs (a sprint's or a flow's, the repository's sprint.lock — a
    sprint's R1 / R2 and, 1.5.7 E, a flow's `flow-item` take the queue). The switch is the default branch's settings,
    as `engine.py triage` reads them (one GitHub read, only after a run that made a follow-up). Says what happened;
    never changes the run's exit code."""
    say = lambda line: out.write(line + "\n")                                   # noqa: E731
    try:
        new = _made(paths) - before
        if new <= 0 or member:
            return
        home, u = pathsmod.engine_home(environ), units or driver.Units()
        gh = u.make_gh(args.repo, environ, _plugin_root())
        try:
            text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
            raw = json.loads(text) if text is not None else None
        except (github.GhError, ValueError) as e:
            say(f"triage (run-end) not held: the engine settings of the default branch are not readable: {e}"[:1000])
            return
        if not featuresmod.enabled(raw, triagemod.AUTO_SWITCH):
            return
        if lifecycle.sprint_lock_holder(pathsmod.FlowPaths(home, args.repo)) is not None:
            say("triage (run-end): a sprint or flow supervisor runs in this repository — no meeting after this run "
                "(the follow-ups keep waiting)")
            return
        triagemod.auto(gh, pathsmod.TriagePaths(home, args.repo), trigger=triagemod.RUN_END, config=raw, new=new,
                       environ=environ, plugin_root=_plugin_root(), seats_factory=getattr(u, "triage_seats", None),
                       say=say)
    except Exception as e:  # noqa: BLE001 — §2.3: the meeting never changes the run that triggered it
        say(f"triage (run-end) not held: error — {type(e).__name__}: {e}"[:1000])


def _canary_summary(rec):
    line = f"{rec['kind']} canary {rec['key']}: {'PASS' if rec.get('ok') else 'FAIL'}"
    if rec.get("cost_usd") is not None:
        line += f" (cost ${rec['cost_usd']:.4f})"
    lines = [line]
    for i, (want, got) in sorted((rec.get("failed") or {}).items()):
        lines.append(f"  - {i}: expected {want}, got {got}")
    for n in rec.get("notes") or []:
        lines.append(f"  note: {n}")
    for i, why in sorted((rec.get("unprobed") or {}).items()):
        lines.append(f"  unprobed {i}: {why}")
    return "\n".join(lines) + "\n"


def _canary(args, environ, out):
    """`engine.py canary` (P4): role canary (paid) and/or srt canary (free) → records, exit 0/4."""
    home = pathsmod.engine_home(environ)
    os.makedirs(home, mode=0o700, exist_ok=True)
    plugin_root = _plugin_root()
    recs = []
    cfg = {}
    if args.config:
        with open(args.config, "rb") as f:
            cfg = repoconfig.RepoConfig.from_text(f.read().decode("utf-8")).raw
    exc = cfg.get("sandbox_exceptions") or {}
    user_tmp = driver._user_tmp() if defaults.USER_TMP_TOKEN in (exc.get("allow_write") or []) else None
    if args.code_mode and (args.srt_only or args.role_class == codes.RoleClass.WORK.value):
        out.write("usage: --code-mode is the judge class's role canary (not with --role-class work or --srt-only)\n")
        return EXIT_USAGE
    if not args.srt_only:
        classes = [args.role_class] if args.role_class else [codes.RoleClass.WORK.value, codes.RoleClass.JUDGE.value]
        if args.code_mode:                                # 1.2.0 DC3: the code-mode judge template only
            classes = [codes.RoleClass.JUDGE.value]
        cap = args.max_usd if args.max_usd is not None else defaults.CANARY_TOTAL_MAX_USD
        spent = 0.0
        with canaryrun.role_canary_lock(home):            # K8-1: never beside an engine's own canary
            for rc in classes:
                work = rc == codes.RoleClass.WORK.value   # P5 F2: the developer's key includes the exceptions
                rec = canaryrun.run_role_canary(rc, environ, plugin_root, home, model=args.model, effort=args.effort,
                                                max_total_usd=cap, spent_before=spent,
                                                budget_probe=args.budget_probe and rc == classes[-1],
                                                keep_layout=args.keep_layout, out=None if args.json else out,
                                                sandbox_exceptions=(exc or None) if work else None,
                                                user_tmp=user_tmp if work else None,
                                                **({"code_mode": True} if args.code_mode else {}))
                spent += float(rec.get("cost_usd") or 0.0)
                recs.append(rec)
    if not args.no_srt:
        srt = driver.default_srt_bin(pathsmod.EnginePaths(home, "gld/canary", 1), environ)
        if srt is None:
            out.write("refused: srt is not installed (GLD_SRT_BIN, ~/.gld/srt or PATH)\n")
            return EXIT_REFUSED
        recs.append(canaryrun.run_srt_canary(srt, home, sandbox_exceptions=exc or None,
                                             registry_hosts=cfg.get("registry_hosts"),
                                             secret_paths=cfg.get("secret_paths"), user_tmp=user_tmp,
                                             base_env=environ, out=None if args.json else out))
    if args.json:
        out.write(json.dumps(recs, ensure_ascii=False, indent=2) + "\n")
    else:
        for r in recs:
            out.write(_canary_summary(r))
    return EXIT_OK if recs and all(r.get("ok") is True for r in recs) else EXIT_REFUSED


# --- stage 4: sprint · init · base-check -------------------------------------------------------------

def _outside(environ):
    """(srt path or None, user temp folder or None) — what the sprint / init / base-check modules may not look up
    themselves (they import no driver)."""
    home = pathsmod.engine_home(environ)
    return driver.default_srt_bin(pathsmod.EnginePaths(home, "gld/canary", 1), environ), driver._user_tmp()


def _linked_checkout(checkout, environ):
    """1.5.2 B: a sprint / flow supervisor started from a LINKED worktree is refused once, before anything is made (no
    records, no detach, no GitHub call) — dev's words (driver.linked_refusal), as each member would be refused. A
    folder git cannot read says nothing here (the run refuses or fails as before)."""
    try:
        return driver.linked_refusal(checkout, environ)
    except (gitops.GitError, OSError, subprocess.TimeoutExpired):
        return None


def _sprint(args, environ, out, stage, units=None):
    home = pathsmod.engine_home(environ)
    sp = pathsmod.SprintPaths(home, args.repo, args.tracker)
    if args.action == "status":
        deadline = time.time() + max(0.0, args.wait)
        while args.wait > 0 and sprintmod.read_rc(sp) is None and time.time() < deadline:
            time.sleep(min(WAIT_POLL_S, max(0.0, deadline - time.time())))
        return sprintmod.status(sp, out, as_json=args.json)
    if args.action == "report":
        return sprintmod.report(sp, out, as_json=args.json)
    if args.action == "check":
        gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
        return sprintmod.check(gh, args.tracker, out, home=home)
    if args.action == "facts":
        gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
        return sprintfactsmod.run(gh, sp, out, as_json=args.json)
    if args.action == "stop":
        return sprintmod.stop(sp, out)
    if args.window is not None:
        sprintdag.parse_window(args.window)                      # a bad window is refused here, before detaching
    checkout = os.path.realpath(args.checkout)
    linked = _linked_checkout(checkout, environ)
    if linked:
        out.write(f"refused: {linked}\n")
        return EXIT_REFUSED
    if not args.foreground:
        return _sprint_detach(args, sp, checkout, environ, out)
    srt, user_tmp = _outside(environ)
    options = sprintmod.SprintOptions(
        repo=args.repo, tracker=args.tracker, checkout=checkout, plugin_root=_plugin_root(),
        engine_home=home, environ=environ, out=out, window=args.window, allow_red_base=args.allow_red_base,
        take_over=args.take_over, srt=srt, user_tmp=user_tmp, stage=stage)
    return sprintmod.run(options, units or sprintmod.default_units(
        lambda: _sprint_self_check(args.repo, args.tracker, home, environ, out, stage),
        meetings=triagemod))                                                  # 1.5.7 M: R1 / R2


def _sprint_self_check(repo, tracker, home, environ, out, stage):
    """D3: the engine's own start checks (srt, the gate hook), once for the whole sprint. (ok, message)."""
    env = driver.IssueEnv(pathsmod.EnginePaths(home, repo, tracker), repo, tracker, codes.RunMode.UNATTENDED.value,
                          _plugin_root(), environ, driver.Units(), stage, out)
    ok, message = env.units.self_check(env)
    return (ok, message) if not ok else canary.check_hook_script(_plugin_root())


def _sprint_detach(args, sp, checkout, environ, out):
    """The supervisor outlives the conversation (lifecycle.spawn_detached). §2.6: with a window in effect and
    `caffeinate` on PATH it runs under `caffeinate -i` (no idle sleep; a closed lid still sleeps)."""
    holder = lifecycle.sprint_lock_holder(sp)
    if holder is not None:
        out.write(f"locked: a supervisor (pid {holder.get('pid')}, sprint {holder.get('issue')}) runs for this repository\n")
        return EXIT_LOCKED
    argv = ["sprint", "run", "--repo", args.repo, "--tracker", str(args.tracker), "--checkout", checkout]
    argv += ["--window", args.window] if args.window is not None else []
    argv += [flag for flag, on in (("--allow-red-base", args.allow_red_base), ("--take-over", args.take_over)) if on]
    argv = lifecycle.engine_argv(_plugin_root(), argv + ["--foreground"])
    window = sprintdag.parse_window(args.window) if args.window is not None else (store.load_sprint(sp) or {}).get("window")
    awake = shutil.which("caffeinate", path=environ.get("PATH", "")) if window else None
    if awake:
        argv = [os.path.realpath(awake), "-i"] + argv
    fsafe.make_dirs(sp.dir, root=store._root(sp))
    pid = lifecycle.spawn_detached(argv, sp.supervisor_log, sp.supervisor_rc, env=environ, cwd=checkout)
    out.write(f"sprint supervisor started (pid {pid})" + (f", window {window}" if window else "")
              + f"\nlog: {sp.supervisor_log}\nrc: {sp.supervisor_rc}\n")
    dashboardmod.after_start(sp.engine_home, environ, out, _plugin_root(), checkout=checkout)   # 1.3.0 D1 F8
    return EXIT_OK


def _stage4(args, environ, out, stage, units=None):
    """sprint · init · base-check: refused before stage 4; a shell that has no body yet refuses too."""
    if stage < codes.STAGE4:
        out.write(f"refused: `{args.command}` exists from stage 4 (this engine runs stage {stage})\n")
        return EXIT_REFUSED
    try:
        if args.command == "sprint":
            return _sprint(args, environ, out, stage, units)
        if args.command == "init" and args.action in initharness.ACTIONS:
            gh = None
            # 1.5.3 N1: --no-labels asks GitHub nothing (a session that may not read GitHub runs the dry run too)
            if args.action == "migrate" and not args.repo.startswith("local/") and not args.no_labels:
                try:
                    gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
                except (github.GhError, ValueError):
                    gh = None                                    # the labels line then says why they were not read
            return initharness.run(args.action, args, environ, out, plugin_root=_plugin_root(), gh=gh)
        srt, user_tmp = _outside(environ)
        kw = {"plugin_root": _plugin_root(), "srt": srt, "user_tmp": user_tmp}
        if args.command == "init":
            return initconfig.run(args.action, args, environ, out, **kw)
        return basecheck.run_cli(args, environ, out, **kw)
    except NotImplementedError as e:
        out.write(f"refused: `{args.command}` is not available in this engine ({e})\n")
        return EXIT_REFUSED


# --- 1.4.0 F1: the flow (commands/engine/flow.md) -------------------------------------------------------------------

def _flow(args, environ, out, stage, units=None):
    """`engine.py flow …`: refused before stage 4 (a sprint's stage — the same supervisor)."""
    if stage < codes.STAGE4:
        out.write(f"refused: `flow` exists from stage 4 (this engine runs stage {stage})\n")
        return EXIT_REFUSED
    home = pathsmod.engine_home(environ)
    if args.action == "status":
        fp = pathsmod.FlowPaths(home, args.repo)
        deadline = time.time() + max(0.0, args.wait)
        while args.wait > 0 and flowmod.read_rc(fp) is None and time.time() < deadline:
            time.sleep(min(WAIT_POLL_S, max(0.0, deadline - time.time())))
        return flowmod.status(fp, out, as_json=args.json)
    if args.action == "stop":
        return flowmod.stop(pathsmod.FlowPaths(home, args.repo), out)
    if args.action == "answer":
        return _flow_answer(args, environ, out, stage, home)
    if args.action == "report":                                                       # 1.4.0 F1-7
        return flowmod.report(pathsmod.FlowPaths(home, args.repo), out, args.segment)
    if args.action == "tune":                                                         # 1.5.0 item 1
        return flowmod.tune_cli(pathsmod.FlowPaths(home, args.repo), args, out,
                                lambda: (units or driver.Units()).make_gh(args.repo, environ, _plugin_root()))
    if args.action == "run":
        linked = _linked_checkout(os.path.realpath(args.checkout), environ)     # 1.5.2 B: before any GitHub read
        if linked:
            out.write(f"refused: {linked}\n")
            return EXIT_REFUSED
    gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
    if args.action == "queue":
        return flowmod.queue_cli(gh, home, args.repo, out, args.json, time.time())
    if args.action == "facts":                                                        # 1.4.0 F1-7
        obj = flowmod.facts_object(gh, pathsmod.FlowPaths(home, args.repo), segment=args.segment)
        out.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n" if args.json else flowmod.facts_text(obj))
        return EXIT_OK
    return _flow_run(args, environ, out, stage, home, gh, units)


def _flow_answer(args, environ, out, stage, home):
    """`flow answer` (F1-5, §4.2): the flow's stopped item only; the answer passes resume's own checks first, then it
    waits in the flow inbox for the supervisor (nothing is started here)."""
    fp = pathsmod.FlowPaths(home, args.repo)
    if not flowmod.stopped_item(fp, args.issue):
        out.write(f"refused: #{args.issue} is not a stopped item of this repository's flow — answer it with "
                  f"/gld resume {args.issue}\n")
        return EXIT_REFUSED
    argv = ["resume", "--repo", args.repo, "--issue", str(args.issue), "--answer", args.answer]
    argv += ["--step", args.step] if args.step else []
    argv += ["--close-reason", args.close_reason] if args.close_reason else []
    ns = build_parser().parse_args(argv)
    rc = _check_resume(ns, _paths(ns, environ), out, stage)
    if rc is not None:
        return rc
    path = flowmod.write_answer(fp, args.issue, {"answer": args.answer, "step": args.step, "note": args.note,
                                                 "close_reason": args.close_reason})
    out.write(f"answer for #{args.issue} in the flow's inbox ({os.path.basename(path)}): the flow runs it at its next "
              "item boundary — /gld flow status\n")
    return EXIT_OK


def _flow_handover(args, environ, out, note):
    """F1-5 (§4.2): `/gld resume N --answer A` of a stop the live flow holds goes to the flow's inbox instead of a
    second engine — one Issue at a time (FL-9). The flow runs only with features.flow on, so a live flow is the
    switch. None when it does not apply (no live flow here, not its stopped item, a resume that is no answer)."""
    if not args.answer or args.pr_review or args.dismiss or args.evidence:
        return None
    fp = pathsmod.FlowPaths(pathsmod.engine_home(environ), args.repo)
    if flowmod.running(fp) is None or not flowmod.stopped_item(fp, args.issue):
        return None
    flowmod.write_answer(fp, args.issue, {"answer": args.answer, "step": args.step, "reason": args.reason, "note": note,
                                          "close_reason": args.close_reason, "template": args.template,
                                          "add": list(args.add or ()), "allow_test_change": list(args.allow_test_change
                                                                                                 or ())})
    out.write(f"#{args.issue} is the running flow's item: the answer went to the flow's inbox, the flow runs it at "
              "its next item boundary — /gld flow status\n")
    return EXIT_OK


def _flow_run(args, environ, out, stage, home, gh, units=None):
    """`flow run`: features.flow of the default branch's settings first (refused before detaching), then the detached
    supervisor (supervisor.log / supervisor.rc in the flow's records; under `caffeinate -i` with a window)."""
    if args.window is not None:
        sprintdag.parse_window(args.window)
    config = _default_config_raw(gh)
    problem = flowmod.switch_problem(config)
    if problem:
        out.write(f"refused: {problem}\n")
        return EXIT_REFUSED
    fp = pathsmod.FlowPaths(home, args.repo, args.tracker)
    checkout = os.path.realpath(args.checkout)
    if args.foreground:
        srt, user_tmp = _outside(environ)
        options = flowmod.FlowOptions(
            repo=args.repo, tracker=args.tracker, checkout=checkout, plugin_root=_plugin_root(), engine_home=home,
            environ=environ, out=out, window=args.window, max_open_prs=args.max_open_prs,
            max_human_waits=args.max_human_waits, max_usd=args.max_usd, max_issues=args.max_issues, every=args.every,
            idle_exit_s=None if args.idle_exit is None else args.idle_exit * 60.0, unattended=args.unattended,
            retro=args.retro, take_over=args.take_over, srt=srt, user_tmp=user_tmp, stage=stage)
        return flowmod.run(options, (getattr(units, "flow", None) if units is not None else None)
                           or flowmod.default_units(lambda: _sprint_self_check(args.repo, args.tracker, home, environ,
                                                                               out, stage),
                                                    meetings=triagemod), config=config)     # 1.5.7 E: flow-item
    holder = lifecycle.sprint_lock_holder(fp)
    if holder is not None:
        out.write(f"locked: a supervisor (pid {holder.get('pid')}, tracker {holder.get('issue')}) runs for this "
                  "repository\n")
        return EXIT_LOCKED
    argv = ["flow", "run", "--repo", args.repo, "--tracker", str(args.tracker), "--checkout", checkout]
    for flag, v in (("--window", args.window), ("--max-open-prs", args.max_open_prs),
                    ("--max-human-waits", args.max_human_waits), ("--max-usd", args.max_usd),
                    ("--max-issues", args.max_issues), ("--every", args.every), ("--idle-exit", args.idle_exit)):
        if v is not None:
            argv += [flag, str(v)]
    argv += [flag for flag, on in (("--unattended", args.unattended), ("--retro", args.retro),
                                   ("--take-over", args.take_over)) if on]
    argv = lifecycle.engine_argv(_plugin_root(), argv + ["--foreground"])
    window = sprintdag.parse_window(args.window) if args.window is not None else (flowmod.load(fp) or {}).get("window")
    awake = shutil.which("caffeinate", path=environ.get("PATH", "")) if window else None
    if awake:
        argv = [os.path.realpath(awake), "-i"] + argv
    fsafe.make_dirs(fp.dir, root=store._root(fp))
    pid = lifecycle.spawn_detached(argv, fp.supervisor_log, fp.supervisor_rc, env=environ, cwd=checkout)
    out.write(f"flow supervisor started (pid {pid})" + (f", window {window}" if window else "")
              + f"\nlog: {fp.supervisor_log}\nrc: {fp.supervisor_rc}\n")
    dashboardmod.after_start(home, environ, out, _plugin_root(), checkout=checkout)
    return EXIT_OK


def _default_config_raw(gh):
    """The default branch's settings as a dict (None: no file, not readable — the switches' defaults)."""
    try:
        text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
    except github.GhError:
        return None
    try:
        raw = json.loads(text) if text is not None else None
    except ValueError:
        return None
    return raw if isinstance(raw, dict) else None


# --- readiness R1: incidents · records -------------------------------------------------------------------------

def _mb(n):
    return f"{(n or 0) / 1048576:.1f} MB"


def _incident_line(s):
    if "problem" in s:
        return f"  [?] {s['slug']} — unreadable: {s['problem']}\n      {s['path']}\n"
    last = s["last"]
    where = f"{last['repo']}" + (f"#{last['issue']}" if last.get("issue") else f" sprint #{last['tracker']}")
    fix = {"unfixed": "", "fixed": f" · fixed ({', '.join(s['fixes'])}) — the next retro removes it",
           "recurred": f" · RECURRED after {', '.join(s['fixes'])}"}[s["fix_status"]]
    return (f"  [{s['kind']}] {s['signature']} — {s['count']}x · last {where}"
            + (f" {last['step']}" if last.get("step") else "") + f" ({(last.get('at') or '')[:10]}){fix}\n"
            + f"      {s['path']}\n")


def _incidents(args, environ, out, units=None):
    home = pathsmod.engine_home(environ)
    if args.action == "list":
        rows = incidents.summaries(home)
        if args.json:
            out.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            kinds = {k: sum(1 for r in rows if r.get("kind") == k) for k in incidents.KINDS}
            out.write(f"engine incidents: {len(rows)} (defect {kinds['defect']} · suspect {kinds['suspect']})\n")
            for r in rows:
                out.write(_incident_line(r))
        return EXIT_OK
    rows = incidents.prune(home, apply=args.apply)
    if args.json:
        out.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK
    for r in rows:
        if "problem" in r:
            out.write(f"kept (unreadable): {r['slug']} — {r['problem']}\n")
            continue
        fixes = " · ".join(f"{f['id']} ({f['version']}" + (f" {f['commit']}" if f["commit"] else "") + f") {f['summary']}"
                           for f in r["fixes"])
        if r["action"] in ("removed", "would-remove"):
            out.write(f"{r['action']}: {r['signature']} — {fixes}\n")
        elif r["fix_status"] == incidents.FIX_RECURRED:
            out.write(f"kept, recurred: {r['signature']} — after {', '.join(f['id'] for f in r['fixes'])}, "
                      f"occurrence(s) {', '.join(map(str, r['recurred']))} · {r['path']}\n")
        else:
            out.write(f"kept: {r['signature']} (not in the fixed-defects list)\n")
    return EXIT_OK


def _member_pr_facts(gh):
    def facts(issue, state):
        return sprinttracker.member_prs(gh, issue)
    return facts


DIGEST_TEXT_DAYS = 30


def _records_digest(args, home, out):
    """1.2.0 EV3 (readiness/v110/evolve-monitoring.md §4.2): read the ledger (no network), or --backfill /
    --prune-older-than. Exit 0, or 4 (refused)."""
    if args.backfill and args.prune_older_than is not None:
        out.write("refused: --backfill and --prune-older-than are two commands\n")
        return EXIT_REFUSED
    if args.apply and args.prune_older_than is None:
        out.write("refused: --apply goes with --prune-older-than DAYS\n")
        return EXIT_REFUSED
    if args.prune_older_than is not None:
        rep = digestmod.prune(home, args.repo, args.prune_older_than, apply=args.apply)
        if args.json:
            out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
        else:
            verb = "removed" if args.apply else "would remove"
            out.write(f"digest {args.repo}: {verb} {rep['removed']} line(s) older than {args.prune_older_than} days, "
                      f"kept {rep['kept']}" + (f" ({rep['broken']} unreadable, kept)" if rep["broken"] else "") + "\n")
        return EXIT_OK
    if args.backfill:
        rep = digestmod.backfill(home, args.repo)
        if args.json:
            out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
        else:
            out.write(f"digest {args.repo}: added {len(rep['added'])}, already there {len(rep['present'])}, "
                      f"skipped {len(rep['skipped'])}\n")
            for s in rep["skipped"]:
                out.write(f"  #{s['issue']}: {s['why']}\n")
        return EXIT_OK
    lines, broken = digestmod.read(home, args.repo)
    since = args.since
    if since is None and not args.json:
        since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - DIGEST_TEXT_DAYS * 86400))
    got = digestmod.select(lines, since=since, issues=set(args.issue or ()), kind=args.kind)
    if args.json:
        inc = [r for r in incidents.summaries(home) if (r.get("last") or {}).get("repo") == args.repo]
        out.write(json.dumps({"repo": args.repo, "since": since, "lines": got, "broken": broken,
                              "summary": digestmod.summary(got), "incidents": inc}, ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK
    s = digestmod.summary(got)
    i = s["issues"]
    out.write(f"digest {args.repo} since {since}: {i['count']} Issue(s), {i['lines']} line(s)"
              + (f" · {broken} unreadable line(s)" if broken else "") + "\n")
    if i["count"]:
        out.write("  outcome: " + " · ".join(f"{k} {v}" for k, v in sorted(i["by_outcome"].items()))
                  + f" · automated (PR, no human answer) {i['automated']}\n")
        out.write(f"  cost: ${i['cost']['total']:.2f} (roles ${i['cost']['role']:.2f} · leader "
                  f"${i['cost']['leader']:.2f})\n")
    if i["stop_reasons"]:
        out.write("  stops: " + " · ".join(f"{r} {n}" for r, n in i["stop_reasons"]) + "\n")
    if i.get("local"):                                   # 1.5.11 R2: the local seat of the Issues
        out.write(f"  local model ({i['local']['issues']} Issue(s)): {localprovider.seat_text(i['local'])}\n")
    if s["triage"]["meetings"]:
        out.write(f"  triage: {s['triage']['meetings']} meeting(s), {s['triage']['held']} held, "
                  f"${s['triage']['cost_usd']:.2f}\n")
    if s["rollback"]["rolled_back"] or s["rollback"]["reverted"]:
        out.write(f"  rollback: {s['rollback']['rolled_back']} rolled back · {s['rollback']['reverted']} reverted\n")
    return EXIT_OK


def _worktree_line(r):
    pr = f"PR #{r['pr']} {r['pr_state'] or '?'}" if r.get("pr") else "no PR in the records"
    age = f" · {r['age_days']} days" if r.get("age_days") is not None else ""
    if r["action"] == worktreesmod.WOULD:
        what = f"removable ({r['verdict']})"
    else:
        what = r["action"] + (f" ({r['why']}" + (f": {r['detail']}" if r.get("detail") else "") + ")" if r["why"] else "")
    if "run" in r:                                    # 1.5.9 E: an evolve run's worktree
        pr = f"PR #{r['pr']} {r['pr_state'] or '?'}" if r.get("pr") else "no PR opened"
        return f"  evolve-{r['run']} run-{r['run']}/{worktreesmod.EVOLVE_TREE} — {what} · {pr}{age}"
    return f"  #{r['issue']} {os.path.basename(r['path'] or '')} — {what} · {pr}{age}"


def _records_worktrees(args, home, environ, out, units):
    """1.5.9 W (worktrees.py): list the engine's Issue worktrees of the checkout's repository with what would happen
    to each (the dry run: reads git and the PRs' states, removes nothing), or --apply: the --pick ones checked again
    and removed / the temporary trees dead runs left. Exit 0, or 4 (refused — git or a records file that cannot be
    read too, W6 — or a pick kept)."""
    try:
        return _records_worktrees_run(args, home, environ, out, units)
    except (gitops.GitError, fsafe.UnsafePath, OSError, ValueError) as e:
        out.write(f"refused: {type(e).__name__}: {e}"[:500] + " — nothing more was removed\n")
        return EXIT_REFUSED


def _records_worktrees_run(args, home, environ, out, units):
    if args.days < 1:
        out.write("refused: --days must be at least 1\n")
        return EXIT_REFUSED
    sweeps = args.temp_trees or args.evidence_trees or args.replay_trees
    if args.apply and not (args.pick or sweeps):
        out.write("refused: --apply goes with --pick N (one or more), --temp-trees, --evidence-trees or "
                  "--replay-trees\n")
        return EXIT_REFUSED
    if (args.pick or sweeps) and not args.apply:
        out.write("refused: --pick, --temp-trees, --evidence-trees and --replay-trees go with --apply (without it: "
                  "the list)\n")
        return EXIT_REFUSED
    try:
        main = worktreesmod.main_of(os.path.abspath(args.checkout), environ)
    except gitops.GitError as e:
        out.write(f"refused: {args.checkout} is not a checkout: {e}"[:500] + "\n")
        return EXIT_REFUSED
    gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())

    def pr_state(n):
        return github.pr_state(gh, n)
    picks = [p for p in args.pick if isinstance(p, int)]
    runs = [p[1] for p in args.pick if isinstance(p, tuple)]
    if args.apply:
        rows = (worktreesmod.remove_picked(home, args.repo, main, picks, pr_state, days=args.days,
                                           base_env=environ) if picks else [])
        evolve_rows = (worktreesmod.remove_picked_evolve(home, args.repo, main, runs, pr_state, base_env=environ)
                       if runs else [])
        temp, temp_error, evid, evid_error = [], None, [], None
        if args.temp_trees:
            try:                                          # W6: the picks' rows are said whatever happens here
                ctx = gitops.read_context(main, worktreesmod._head(main, environ), environ)
                temp = worktreesmod.clear_run_trees(ctx, home, args.repo)
            except (gitops.GitError, fsafe.UnsafePath, OSError) as e:
                temp_error = f"{type(e).__name__}: {e}"[:300]
        if args.evidence_trees:                           # 1.5.9 E
            try:
                ctx = gitops.read_context(main, worktreesmod._head(main, environ), environ)
                evid = worktreesmod.clear_evidence_trees(ctx, home)
            except (gitops.GitError, fsafe.UnsafePath, OSError) as e:
                evid_error = f"{type(e).__name__}: {e}"[:300]
        replay_rows, replay_error = [], None
        if args.replay_trees:                             # 1.5.9 E
            try:
                replay_rows = replaymod.clear_leftover_trees(home, args.repo, main, environ)
            except (gitops.GitError, fsafe.UnsafePath, OSError) as e:
                replay_error = f"{type(e).__name__}: {e}"[:300]
        if args.json:
            out.write(json.dumps({"picked": rows, "evolve_picked": evolve_rows, "temp_trees_removed": temp,
                                  "temp_trees_error": temp_error, "evidence_trees_removed": evid,
                                  "evidence_trees_error": evid_error, "replay_trees": replay_rows,
                                  "replay_trees_error": replay_error}, ensure_ascii=False, indent=2) + "\n")
        else:
            for r in rows:
                out.write(f"#{r['issue']}: {r['action']}" + (f" ({r['why']})" if r["why"] else "")
                          + (f" — {r['detail']}" if r.get("detail") else "") + "\n")
            for r in evolve_rows:
                out.write(f"evolve-{r['run']}: {r['action']}" + (f" ({r['why']})" if r["why"] else "")
                          + (f" — {r['detail']}" if r.get("detail") else "") + "\n")
            if args.temp_trees:
                out.write(f"temporary trees removed: {len(temp)}"
                          + (f" — not cleared: {temp_error}" if temp_error else "") + "\n")
            if args.evidence_trees:
                out.write(f"evidence-run trees removed: {len(evid)}"
                          + (f" — not cleared: {evid_error}" if evid_error else "") + "\n")
            if args.replay_trees:
                out.write(f"replay worktrees removed: {sum(1 for r in replay_rows if r['action'] == 'removed')}"
                          + (f" — not cleared: {replay_error}" if replay_error else "") + "\n")
                for r in replay_rows:
                    if r["action"] != "removed":
                        out.write(f"  {os.path.basename(r['path'])}: kept — {r['why']}\n")
        if temp_error or evid_error or replay_error or any(r["action"] != "removed" for r in replay_rows):
            return EXIT_REFUSED                           # 1.5.9 E: a kept replay tree is said as a kept pick is
        return (EXIT_OK if all(r["action"] in (worktreesmod.REMOVED, worktreesmod.GONE) for r in rows + evolve_rows)
                else EXIT_REFUSED)
    rep = worktreesmod.survey(home, args.repo, main, pr_state, days=args.days, base_env=environ)
    rep["replay_trees"] = replaymod.leftover_trees(home, args.repo, main, environ)        # 1.5.9 E
    if args.json:
        out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK
    items = rep["items"]
    can = [r for r in items if r["action"] == worktreesmod.WOULD]
    gone = sum(1 for r in items if r["action"] == worktreesmod.GONE)
    by = {}
    for r in can:
        by[r["verdict"]] = by.get(r["verdict"], 0) + 1
    out.write(f"engine worktrees of {rep['main']} ({args.repo}): {len(items)} — removable {len(can)}"
              + (" (" + " · ".join(f"{k} {v}" for k, v in sorted(by.items())) + ")" if by else "")
              + f", kept {len(items) - len(can) - gone}" + (f", already gone {gone}" if gone else "")
              + " · nothing removed (stale: no activity for {rep['days']} days and no "
              "open PR)\n")
    for r in items:
        out.write(_worktree_line(r) + "\n")
    ev = rep.get("evolve") or []
    ev_can = [r for r in ev if r["action"] == worktreesmod.WOULD]
    if ev:                                                    # 1.5.9 E: the evolve runs' worktrees
        out.write(f"evolve run worktrees: {len(ev)} — removable {len(ev_can)}, kept "
                  f"{sum(1 for r in ev if r['action'] == worktreesmod.KEPT)}\n")
        for r in ev:
            out.write(_worktree_line(r) + "\n")
    if rep["temp_trees"]:
        out.write(f"temporary trees dead runs left: {len(rep['temp_trees'])} — `--apply --temp-trees` removes them\n")
    if rep.get("evidence_trees"):
        out.write(f"evidence-run trees a stopped helper left: {len(rep['evidence_trees'])} — `--apply "
                  "--evidence-trees` removes them\n")
    left = [r for r in rep["replay_trees"] if not r["running"]]
    if left:
        out.write(f"replay worktrees a killed replay run left: {len(left)} — `--apply --replay-trees` removes the "
                  "ones with no change\n")
    if rep["prunable"]:
        out.write(f"registrations without a folder: {len(rep['prunable'])} — `--apply --temp-trees` prunes them\n")
    if can or ev_can:
        out.write("remove (each checked again): engine.py records worktrees --repo " + args.repo + " --checkout "
                  + rep["main"] + " --apply" + "".join(f" --pick {r['issue']}" for r in can)
                  + "".join(f" --pick evolve-{r['run']}" for r in ev_can) + "\n")
    return EXIT_OK


def _records(args, environ, out, units=None):
    home = pathsmod.engine_home(environ)
    if args.action == "digest":
        return _records_digest(args, home, out)
    if args.action == "worktrees":
        return _records_worktrees(args, home, environ, out, units)
    if args.action == "prune":
        gh = (units or driver.Units()).make_gh(args.repo, environ, _plugin_root())
        try:
            rows = retention.prune_members(home, args.repo, args.tracker, _member_pr_facts(gh), apply=args.apply,
                                           only=args.issue, environ=environ)
        except retention.Refused as e:
            out.write(f"refused: {e}\n")
            return EXIT_REFUSED
        if args.json:
            out.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
            return EXIT_OK
        for r in rows:
            prs = ", ".join(f"#{p['number']} {p['state']}" for p in r["prs"]) or "—"
            w = r.get("worktree") or {}
            wt = (f" · worktree {w['action']}" + (f" ({w['why']})" if w.get("why") else "")) \
                if w and w.get("action") != "off" else ""
            out.write(f"#{r['issue']}: {r['action']} ({r['why']}) — records {_mb(r['records_bytes'])}, "
                      f"tmp {_mb(r['tmp_bytes'])} · PR {prs}{wt}\n")
        return EXIT_OK
    if args.days < 1:
        out.write("refused: --days must be at least 1\n")
        return EXIT_REFUSED
    if args.apply != bool(args.pick):
        out.write("refused: --apply goes with one or more --pick OWNER/REPO#N (and --pick with --apply)\n")
        return EXIT_REFUSED
    if args.apply:
        rows = retention.remove_stale(home, args.pick, days=args.days)
        if args.json:
            out.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            for r in rows:
                out.write(f"{r['pick']}: {r['action']}" + (f" ({r['why']})" if r["why"] else "")
                          + (f" — {_mb(sum(r['removed'].values()))}" if r["removed"] else "") + "\n")
        return EXIT_OK if all(r["action"] == "removed" for r in rows) else EXIT_REFUSED
    rep = retention.stale(home, days=args.days)
    if args.json:
        out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK
    total = sum(i["records_bytes"] + i["tmp_bytes"] for i in rep["items"])
    out.write(f"engine records untouched for more than {rep['days']} days: {len(rep['items'])} ({_mb(total)})\n")
    for n, i in enumerate(rep["items"], 1):
        out.write(f"  {n}. {i['pick']} — last activity {i['last_activity'][:10]} ({i['age_days']} days) · "
                  f"{_mb(i['records_bytes'] + i['tmp_bytes'])}\n")
    for k in rep["kept"]:
        out.write(f"  kept: {k['pick']} ({k['why']})\n")
    return EXIT_OK


# --- the two-channel era's file (single name since 11-28) -----------------------------------------------------------

WRITE_COMMANDS = ("dev", "resume", "sprint", "init", "base-check")
"""The engine commands that act on a repository: they say one line when the repository's `.claude/guild-channel`
still names the retired development channel (sprint: `run` only). Nothing is refused (readiness R4-14 ended)."""


def _entry_checkout(args, environ):
    """The checkout a write command acts on, or None (nothing to look at)."""
    if args.command == "sprint":
        return args.checkout if args.action == "run" else None
    if args.command == "resume":
        try:
            state = store.load_state(_paths(args, environ))
        except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, ValueError):
            return None                                   # the resume path itself refuses it
        return ((state or {}).get("git") or {}).get("main_checkout")
    return getattr(args, "checkout", None) or os.getcwd()


def _legacy_channel_notice(args, environ, err=None):
    """`notice: …` on stderr (stdout may be JSON) when a write command's checkout keeps a `.claude/guild-channel` that
    names the retired development channel."""
    if args.command not in WRITE_COMMANDS:
        return None
    checkout = _entry_checkout(args, environ)
    note = channelmod.legacy_notice(os.path.realpath(checkout), environ) if checkout else None
    if note:
        (err or sys.stderr).write(f"notice: {note}\n")
    return note


def main(argv=None, environ=None, out=None, units=None, stage=None):
    """Entry point; returns an exit code. `stage` = the engine stage (default
    defaults.ENGINE_STAGE, 2 since Q6 — stage-1 tests pass 1, D21)."""
    environ = dict(os.environ if environ is None else environ)
    out = out or sys.stdout
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code not in (0, None) else EXIT_OK
    try:
        _legacy_channel_notice(args, environ)
        if args.command == "status":
            return _status(args, environ, out, stage)
        if args.command == "owned":
            return _owned(args, environ, out, units)
        if args.command == "rollback":
            return _rollback(args, environ, out, units)
        if args.command == "taken":
            return _taken(args, environ, out, units)
        if args.command == "epic":
            return _epic(args, environ, out, units)
        if args.command == "preflight":                                  # 1.5.14 N10
            return _preflight(args, environ, out, units)
        if args.command == "triage":
            return _triage(args, environ, out, units)
        if args.command == "dev":
            return _dev(args, environ, out, units, stage)
        if args.command == "resume":
            return _resume(args, environ, out, units, stage)
        if args.command == "canary":
            return _canary(args, environ, out)
        if args.command == "evidence":                                  # 1.3.0 E2: the human evidence helper
            def attach(path):
                ns = build_parser().parse_args(["resume", "--repo", args.repo, "--issue", str(args.issue),
                                                "--evidence", path])
                return _resume(ns, environ, out, units, stage)
            return evidencehelper.run(args.repo, args.issue, environ, out, attach=attach,
                                      engine_version=driver._plugin_version(_plugin_root()))
        if args.command in ("sprint", "init", "base-check"):
            return _stage4(args, environ, out, defaults.ENGINE_STAGE if stage is None else stage, units)
        if args.command == "metrics":
            if args.what == "aftermath":                                         # 1.3.0 V11
                return aftermathmod.run_cli(args, environ, out)
            if args.what == "methods":                                           # 1.4.0 H1-7
                return methodstats.run_cli(args, environ, out)
            return measuremod.run(args, environ, out)
        if args.command == "replay":
            return replaymod.run_cli(args, environ, out, _plugin_root())
        if args.command == "evalset":
            if args.action == "hidden":                                      # 1.3.0 V4: evalset hidden verify
                return evalrunmod.verify_cli(args, environ, out)
            if args.action == "compare":                                     # 1.3.0 V8: evalset compare
                return evalcomparemod.run_cli(args, environ, out)
            if args.action in ("wait", "stop"):                              # 1.5.0 oe7: a detached runner
                return (evalrunmod.wait_cli if args.action == "wait" else evalrunmod.stop_cli)(args, environ, out)
            return (evalrunmod.run_cli if args.action == "run" else evalsetmod.run_cli)(args, environ, out)
        if args.command == "stages":
            return stagesim.run_cli(args, environ, out)
        if args.command == "experiment":                                         # 1.3.0 V9
            return experimentsmod.run_cli(args, environ, out)
        if args.command == "feed":
            return feedmod.run_cli(args, environ, out, _plugin_root())
        if args.command == "dashboard":
            return dashboardmod.run_cli(args, environ, out, _plugin_root())
        if args.command == "llm":
            return llmwork.run_cli(args, environ, out, _plugin_root())
        if args.command == "knowledge":
            return knowingest.run_cli(args, environ, out)
        if args.command == "contracts":                                          # 1.4.0 P3 (read only)
            return overridesmod.run_cli(args, environ, out)
        if args.command == "harness":                                            # 1.4.2: init / update writes
            return harnesswrite.run_cli(args, environ, out, plugin_root=_plugin_root(),
                                        deps=initharness.harness_deps())
        if args.command == "goals":                                              # 1.4.0 G1 GP2
            return goalsmod.run_cli(args, environ, out)
        if args.command == "watch":                                              # 1.4.0 G1 W2
            return watchrun.run_cli(args, environ, out, plugin_root=_plugin_root())
        if args.command == "flow":                                               # 1.4.0 F1
            return _flow(args, environ, out, defaults.ENGINE_STAGE if stage is None else stage, units)
        if args.command == "health":                                             # 1.4.0 H1
            return healthscan.run_cli(args, environ, out, plugin_root=_plugin_root())
        if args.command == "maintenance":                                        # 1.5.0 item 2
            srt, user_tmp = _outside(environ)
            return maintscan.run_cli(args, environ, out, plugin_root=_plugin_root(), srt=srt, user_tmp=user_tmp,
                                     make_gh=lambda: (units or driver.Units()).make_gh(args.repo, environ,
                                                                                       _plugin_root()))
        if args.command == "evolve":
            if args.action in ("worktree", "apply", "commit", "pr"):                 # 1.2.0 E5 · E5c: the PR path
                return evolvepr.run_cli(args, environ, out, plugin_root=_plugin_root())
            if args.action in ("issues", "outcomes"):                                # 1.4.0 G1 GP5 · GP8
                return evolveissues.run_cli(args, environ, out, plugin_root=_plugin_root())
            return {"rules": evolverules.run_cli, "check-proposal": evolvesig.run_check_cli}.get(
                args.action, evolvesig.run_cli)(args, environ, out)
        if args.command in ("incidents", "records"):
            try:
                return (_incidents if args.command == "incidents" else _records)(args, environ, out, units)
            except fsafe.UnsafePath as e:
                out.write(f"refused: {e}\n")
                return EXIT_REFUSED
    except (ValueError, OSError, repoconfig.ConfigError, store.CorruptFile, store.FormatMismatch,
            canaryrun.CanaryRunError, measuremod.MeasureError, replaymod.ReplayError, evalsetmod.EvalsetError,
            evolvesig.SignalsError, evolverules.RulesError, evolvepr.EvolvePrError, goalsmod.GoalsError,
            watchmod.WatchError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    return EXIT_USAGE
