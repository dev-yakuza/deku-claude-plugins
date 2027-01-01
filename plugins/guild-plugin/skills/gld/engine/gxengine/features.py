"""Feature switches of a repository (the 11-28 distribution decision ④ — design/guild/24-redesign/readiness/transition/
single-name.md §4).

A large new capability ships switched off. A repository turns it on in its engine settings
(`.claude/guild/config.json`, committed — the engine reads the base commit's file):

    "features": {"epics": true}

and once it has been checked there, a later version makes it the default (KNOWN[name]["default"] = True — a
repository that wrote `false` keeps it off: `"features": {"disclosure": false}`; a switch the settings do not name
takes the default, so init and convert_config never write one).

1.2.0 K1 (v120/k1-switch-table.md "K1 — 1.2.0 기본값"): on by default — disclosure, slim-review-diff, allow-test-change,
risk-to-leader, allow-foreign-file, role-text-v2, leader-limits, delta-review (replayed against a control run, the
evaluation cases clean, no open defect of the switch, every `requires` on by default too). Off by default —
allow-config-change, work-notes, methods, code-mode, stage-select, epics, triage. 1.3.0 C1: code-comments on by
default (coordinator decision of 12-08, before its measurement — it blocks nothing). 1.3.0 C2 adds
test-files-not-irreversible, on by default (a false-positive fix, see its entry). 1.3.0 D1 adds dashboard and
review-feed, off by default (D-4 / D-5: until two repositories ran with them). 1.3.0 E1: evidence-facts on,
e2e-evidence off (coordinator decision D1 of 12-08). 1.3.0 V13 adds evolve-aftermath, off by default (V-9).
1.3.0 L6 adds local-llm, off by default (L-1: and the machine's llm.json too; L-6: on by default only after the §3
measurement and two weeks).
1.3.0 K1 adds knowledge, off by default (K-3: until its replay and one repository's real Issues).
1.3.0 E2 adds human-evidence, off by default (coordinator decision of 12-08).
1.4.0 P4 adds repo-contracts, off by default (coordinator decision P-1 of 12-09).
1.4.0 G1 adds goal-proposals, off by default (decision G-8).
1.4.0 G1 W6 adds watch-issues, off by default (decision G-8).
1.4.0 F1 adds flow, off by default (FL-16), and flow-evolve (requires flow), off by default (FL-7: a repository
turns it on).
1.4.0 H1 adds health-facts and health-propose (requires health-facts), off by default (coordinator decision H-2 of
12-09). 1.4.0 merge 2 (H1-10) adds evolve-method (requires repo-contracts), off by default (H-2).
1.4.1 lean ③ adds review-lean, off by default (design v141/lean-design.md §③).
1.4.1 know adds knowledge-triggers (requires knowledge), off by default (v141/know-design.md §1: until a replay with it
and one repository's real Issues), and knowledge-usage (requires knowledge), off by default (§2: the result schema of a
session given knowledge changes).
1.5.0 item 2 adds maintenance (requires flow), off by default (v150/2-maintenance-slot-design.md MT-9: until one
dependency Issue was measured end to end, M2).
1.5.0 item 1 adds retro-tune (requires flow), off by default (v150/1-retro-tune-design.md RT-5: after its shadow, and one
repository's flow with it).
1.5.0 adds delete-orphan-goldens (requires allow-test-change, hence disclosure), off by default (design
v143/delete-dead-tests-design.md §4, user decision 12-12: a person turns it on in word_app first, then its default is set).
1.5.6 G7 adds flow-aftercare (requires flow), off by default (v156/flow-aftercare-design.md, user decision 12-22: the
work after the pull request is the flow's only, behind a switch a person turns on).
1.5.7 B adds board-cards, on by default (the user's decision of 12-24: the sprint run and the flow move the sprint
board's cards; the board itself is the opt-in — nothing happens without `/gld sprint board --setup`'s sprint.board).
1.5.7 M adds triage-auto (requires triage), off by default (user decision 12-24: the meetings R1–R3
open by themselves, each one paid sessions). 1.5.7 E: the same switch holds the flow's `flow-item` meeting (after an item that
made new follow-ups — v157-m-report §7-1, user decision 12-24).
1.5.7 E adds transient-infra-stop, on by default (ops/v157-q-report.md P8, user decision 12-24: a misclassification
fix — word_app #1918 / #2515 were outside transient failures reported as engine-error).
1.5.7 P5 adds prerequisite-wait, off by default (user decision 12-24: the plan gate parks an Issue whose prerequisite
is open instead of asking a person, and starts analyze again once it is merged).
1.5.7 A adds plan-decision-reuse, off by default (user decision 12-24 on ops/v157-q-report.md P1: a human's plan-gate
decision handed to the leader when the same analysis comes back).
1.5.7 A also adds plan-notes-to-done-gate, off by default (the same decision, P2: the acceptance criteria a person's
plan-gate note deferred are not asked about again at the done gate).
1.5.7 D2 P7 adds bug-route (requires disclosure, risk-to-leader), on by default (user decision 12-24: a tests-only
bug is planned on the refactor template — the bug template's repro-red cannot be red after a fix of the same file;
a docs-only / config-only bug on the feature template).
1.5.7 D2 P1b adds additive-schema, off by default (user decision 12-24: a repository opts in — a schema change that
only adds is the leader's to plan, and the engine checks the real diff against the analysis' word).
1.5.8 A adds test-change-reuse, off by default (v158-a: a person's --allow-test-change is taken again after a
rollback when the same files, or fewer, need it — the base content of each the one the person allowed).
1.5.8 A also adds done-approval-reuse, off by default (v158-a: a person's done-gate approve is carried to the done
gate after a PR review while the analysis is the same — the leader decides, the engine bounds the unmet criteria).
1.5.9 W adds worktree-cleanup, on by default (the user's request of 12-28, ops/v159-w-report.md: local folders only —
the branch stays, so it can be brought back; every removal through worktrees.remove's safeguards). No requires: the
flow's after-the-PR tick removes a merged / closed PR's Issue worktree only with flow-aftercare on as well (that tick is
where the flow reads the PR), retro's `records prune` with it alone.

  - `built`: whether THIS version has the capability's code. A switch that is on for a capability this version
    does not have changes nothing (fail-closed): `enabled` is False and the reason says why.
  - `requires` (1.2.0 A2, optional): the switches this one needs, a tuple of names (1.2.0 FR1: more than one; it lists
    what those require too, so the list alone says everything a repository turns on with it) — on without one of them,
    the switch is not enabled (no effect; status, init and taken say so), and the settings are not refused.
  - Names this version does not know are accepted and ignored (a newer version's switch must not break an older
    engine reading the same file); `state` lists them so init and status can show a typo.
  - The schema (schemas/repo-config) takes any lower-case name with a boolean value; anything else refuses the
    settings like every other bad key.

⚠ The first public version (1.0.0) refuses any unknown settings key: commit `features` to a repository only after
the version that knows it is released and installed there.
"""

import json

SETTINGS_KEY = "features"
SETTINGS_FILE = ".claude/guild/config.json"      # repoconfig.CONFIG_PATH (features imports nothing of the engine)
KNOWN = {
    "epics": {
        "default": False,
        "built": True,           # 1.1.0 E1 (readiness/v110/epic.md §4.2); the supervisor itself is E4 — until then an
                                 # epic with the switch on is refused saying so (driver._epic_route)
        "what": "epic Issues (guild:children): the children's order and stack, the parent's integration check",
    },
    "triage": {
        "default": False,
        "built": True,           # 1.2.0 TR1 (readiness/v110/triage.md §2.10): a follow-up the engine creates waits
                                 # for the triage meeting (guild:triage); `engine.py triage` holds the meeting (TR2–TR4)
        "what": "the triage meeting: when each engine-made follow-up Issue is done (next sprint, backlog, close …)",
    },
    "disclosure": {
        "default": True,
        "built": True,           # 1.2.0 D2 (v120/plan-1-2 §2): every behaviour change of ② (disclosure) is behind it —
                                 # the developer declares its exceptions (result `exceptions`), the engine compares them
        "what": "exception disclosure: the developer declares what departs from a rule or the design, the engine "
                "compares it with the branch",
    },
    "slim-review-diff": {
        "default": True,
        "built": True,           # 1.2.0 D6s (v120/d6-design.md §7): the review roles' in/review.diff leaves out this
                                 # Issue's docs/specs/<N>/ documents that are the step's own inputs (D6s2; a list of
                                 # what it left out at the top); the documents stay on the branch and every reader of
                                 # them is unchanged
        "what": "a slimmer review diff: the review roles' review.diff leaves out the working documents "
                "(docs/specs/<N>/) they get as inputs, listed at its top",
    },
    # 1.2.0 ③ (v120/plan-e-3 §2.1): the four rule switches (1.2.0 K1: on by default but allow-config-change). Each one
    # needs `disclosure` on — on without it, it is not in effect (enabled False, the status line says so; the settings
    # are not refused). A2 built the switches and the common device R (driver: an undeclared item of a switched kind sends the developer step back once —
    # policy.disclosure.SWITCH_KINDS); the rule each one relaxes comes with A3 / B2 / C1 / D1.
    "allow-test-change": {
        "default": True,
        "built": True,
        "requires": ("disclosure",),
        "what": "test changes with a reason: a test changed, deleted, weakened or skipped is declared, not refused "
                "(rule change: A3; until then the undeclared-item return R only)",
    },
    "allow-config-change": {
        "default": False,
        "built": True,
        "requires": ("disclosure",),
        "what": "CI, configuration and golden changes with a reason: declared, the leader judges a loosening "
                "(rule change: B2; until then the undeclared-item return R only)",
    },
    "allow-foreign-file": {
        "default": True,
        "built": True,
        "requires": ("disclosure",),
        "what": "a file another step owns, changed with a reason: declared, the leader judges it at the done-gate "
                "(rule change: C1; until then the undeclared-item return R only)",
    },
    "risk-to-leader": {
        "default": True,
        "built": True,
        "requires": ("disclosure",),
        "what": "a risk that is not a human's (level 3) goes to the leader, not straight to a human "
                "(rule change: D1; until then the undeclared-item return R only)",
    },
    # 1.2.0 ④⑤ (v120/plan-4-5 §2): the seven switches of role permissions and the leader's limits, all written here at
    # once by W0 (one owner of this table; each bundle flips `built` when its code is in). Off by default until
    # 1.2.0 K1 turned role-text-v2, leader-limits and delta-review on.
    "role-text-v2": {
        "default": True,
        "built": True,           # W0: instructions picks data/<kind>/v2/ texts, and the switched step checks
                                 # (driver._role_text_v2)
        "requires": ("disclosure",),
        "what": "the second edition of the role instructions — goal, done-when, context, never — with the engine's "
                "checks after a role generated, and review-design's simplicity-consistency check (R6, L7)",
    },
    "code-mode": {
        "default": False,
        "built": True,           # R4b: a judge or writer role whose profile names code-query gets Bash for `gldq …`
                                 # only (driver._code_mode — the code-mode judge template, its canary, the instruction's
                                 # "Code queries" section); in:code-search.md stays
        "what": "code queries for the judge and writer roles: read-only git through the engine's gate (R4b)",
    },
    "work-notes": {
        "default": False,
        "built": True,           # R5: a role result's `notes`, checked at HEAD (worknotes), in/notes.md for the
                                 # later sessions (driver._work_notes)
        "what": "work notes: a session's facts with their path:line evidence, checked and given to the next "
                "session (R5)",
    },
    "methods": {
        "default": False,
        "built": True,           # R8b: analyze gets in:methods.md and writes `## Methods`, the plan-gate leader sees
                                 # the picks (plan_gate.methods), the later steps get the procedures, the work log 「방법」
        "what": "methods: the analysis picks a way of working per kind of work from the ones the engine offered for "
                "this repository, the leader confirms it at the plan gate, the later steps get its procedure and the "
                "work log says why (R8b)",
    },
    "leader-limits": {
        "default": True,
        "built": True,           # L2: statemachine.round_counts recorded at a review round (driver._round_base), …;
                                 # L3's soft-budget input is lane A's wiring under the same switch
        "what": "limits per round, and the leader decides once more when one is reached; the soft budget's input "
                "(L2, L3)",
    },
    "stage-select": {
        "default": False,
        "built": True,           # L5: analysis docs-only / config-only / surfaces; L6: the plan skips the steps
                                 # policy.stages drops and the leader's plan.drop, the change puts one back
                                 # (driver._stage_select_plan / _put_back), design-format after design / diagnose
        "requires": ("disclosure", "role-text-v2"),   # FR1 (K1 mismatch 4): the analysis' docs-only / config-only /
                                 # surfaces sentences are only in the v2 texts, design-format needs both; role-text-v2
                                 # needs disclosure
        "what": "the engine picks the optional steps from the analysis and the leader may drop one (L5, L6)",
    },
    "delta-review": {
        "default": True,
        "built": True,           # L9: driver._delta_review — a review that runs again after a pass only for a change
                                 # in its scope (reviewreuse.delta) gets the interdiff, its previous result and
                                 # changed-since.md; the done gate still reads the whole diff
        "what": "a review that runs again after a pass reads the change since that pass (L9)",
    },
    # 1.3.0 C1 (v130/c1-code-comments-design.md §4, coordinator decision 1 of 12-08): on by default from the dev
    # version — the user asked for the rule and nothing of it blocks (a check that fails goes back the review's way, at
    # most twice). The facts themselves are recorded with `disclosure` alone (comments.row in the disclosure record).
    "code-comments": {
        "default": True,
        "built": True,           # C1: the work frame's comment rule and review-design's `code-comments` check
                                 # (driver._code_comments, _template_switch, _text_switches)
        "requires": ("disclosure", "role-text-v2"),
        "what": "comments only for what the code cannot say: the developer's rule in the work frame, the design "
                "review's `code-comments` check, and the engine's comment facts shown to the review, the leader and "
                "the PR (C1)",
    },
    # 1.3.0 C2 (jli #240 / #256 / #257 / #278, v130-c2-report.md): on by default — a false-positive fix whose every
    # recorded case was one (four test files under a human-executed `infra/gas/src/**`, no true positive in the records);
    # the rule a repository names its tests with still wins (policy.judgment.test_file_exempt). `false` keeps it off.
    "test-files-not-irreversible": {
        "default": True,
        "built": True,           # driver._detect_paths (stage 3+: an irreversible-exempt log line, no detection, no
                                 # label); policy.disclosure (Context.test_files_exempt: no irreversible item, a
                                 # declaration on it not_computed test-file-exempt); prbody's stage-1/2 「머지 뒤
                                 # 되돌리기 어려운 변경」 lines (_test_file_exempt)
        "what": "a test file under an irreversible path rule of hard-to-revert or human-executed is not an "
                "irreversible change (logged, no label) unless the rule names the test itself",
    },
    # 1.3.0 D1 (v130/d1-dashboard-design.md §2.3, §4): off by default (D-4) until two repositories ran with it
    "dashboard": {
        "default": False,
        "built": True,           # F8: cli._dashboard_after_start — dev, resume and sprint run (detached) make sure a
                                 # dashboard watcher runs (dashboard.ensure_watcher) and print `dashboard: <index.html>`;
                                 # the engine run itself never draws (nothing in the driver)
        "what": "the engine dashboard: dev, resume and sprint run start the dashboard watcher when none runs and "
                "say where its pages are (engine.py dashboard)",
    },
    # 1.3.0 D1 F10 (§4, D-5): off by default — a change of the review command's instruction (commands/review.md Step 1)
    "review-feed": {
        "default": False,
        "built": True,           # F10: commands/review.md Step 1 reads `engine.py feed review` first when the settings
                                 # turn it on; nothing in the engine reads it (the conversation does)
        "what": "/gld review opens with what the engine verified — evidence runs, mutations, review verdicts, the done "
                "gate (engine.py feed review) — before its walkthrough",
    },
    # 1.3.0 E1 (v130/e1-e2e-evidence-design.md §5.1, coordinator decision D1 of 12-08): the facts are on by default —
    # they block nothing; the e2e evidence run is off — it depends on the machine (measured M1: no browser starts in
    # srt on macOS) and has not given a green yet.
    "evidence-facts": {
        "default": True,
        "built": True,           # E1: the plan gate's `evidence`, the diagnose brief's evidence fact, the not-checked-
                                 # locally note of evidence-not-collected, the plan note notice (driver / leader)
        "what": "where evidence runs on this machine: the test runner and the e2e state, told to the plan-gate leader, "
                "diagnose and reproduce, and in the evidence-not-collected summary (E1)",
    },
    "e2e-evidence": {
        "default": False,
        "built": True,           # E1: a reproduction inside commands.e2e.collects runs with the `e2e` command
                                 # (runner.e2e_targeted), before and after the fix
        "requires": ("evidence-facts",),
        "what": "browser / device evidence: a reproduction inside commands.e2e.collects runs with the e2e command (E1)",
    },
    # 1.3.0 V13 (v130/v1-eval-evolve-design.md §5, §7, coordinator decision V-9): off by default — few signals yet
    "evolve-aftermath": {
        "default": False,
        "built": True,           # V13: evolvesig's `aftermath` source (engine.py metrics aftermath — follow-up fixes and
                                 # reverts of the engine's merged PRs); nothing in an engine run reads it
        "what": "/gld evolve's signals also hold what became of the engine's merged PRs — the follow-up fixes and "
                "reverts (engine.py metrics aftermath)",
    },
    # 1.3.0 L6 (v130/l1-local-llm-design.md §4, §6, L-1): off by default — the machine's own settings (<engine
    # home>/llm.json, engine.py llm setup) must turn the local model on too; an outside dependency (Ollama, a 37 GB model)
    "local-llm": {
        "default": False,
        "built": True,           # L3–L6: engine.py llm run / worker send this repository's record texts (the feed's,
                                 # redacted) to the machine's local model; feed / dashboard show its checked answers
                                 # (issue.llm, llm_story, failure_kind source llm); a dashboard watcher keeps a worker;
                                 # nothing on an engine run's path reads it (test_contracts)
        "what": "the local model of this machine (Ollama, loopback; <engine home>/llm.json on too) summarises and "
                "classifies this repository's record texts for the dashboard and as clues — never a judgement "
                "(engine.py llm)",
    },
    # 1.3.0 K1 (v130/k1-knowledge-design.md §7, decision K-3): off by default until the replay (M1) and real Issues of
    # one repository (M2) show it pays. The collection itself has no switch (K-2): only what a session gets is here.
    "knowledge": {
        "default": False,
        "built": True,           # K1-7: driver._knowledge_text — a writing role's in/knowledge.md (policy.knowledge's
                                 # rows) and the leader's plan gate / stopped situations, the frames' sentence
                                 # (instructions._knowledge_switch); never a review, qa or the done gate (K-4)
        "what": "agent knowledge: the engine matches what earlier Issues decided and found, and the curated knowledge, "
                "to a writing step and the leader's plan gate within a token budget (in/knowledge.md)",
    },
    # 1.3.0 E2 (v130/e2-human-evidence-design.md §5.1, coordinator decision of 12-08): off — never run on a real Issue
    # yet, it needs a person's hands, and its settings key can be committed only after 1.3.0 is released.
    "human-evidence": {
        "default": False,
        "built": True,           # E2: a reproduction inside outside_checks[].collects stops for a person's run of the
                                 # evidence helper (engine.py evidence run) — before the fix red, after it green
        "requires": ("evidence-facts",),
        "what": "human evidence: a reproduction inside outside_checks[].collects is run by a person with the engine's "
                "evidence helper outside the sandbox, and the engine judges its logs (E2)",
    },
    # 1.4.0 P4 (v140/p1-contract-override-design.md §7, coordinator decision P-1 of 12-09): off by default until both
    # repositories ran 5 real Issues each with an entry (no refusal, no defect), a rebuilt replay agreed and one entry
    # showed its effect (§8)
    "repo-contracts": {
        "default": False,
        "built": True,           # P4: driver._overrides — .claude/guild/contracts/overrides.json at the base commit,
                                 # an invalid one refuses the start, state `overrides`; P5-P8 apply its entries
        "what": "repository contract overrides: the engine applies the repository's .claude/guild/contracts/overrides.json "
                "at the Issue's base — additions and tightenings of the plugin's allow-list only (task text appended, "
                "checks / reads added, steps always kept, caps lowered, methods added), brought in by an evolve PR",
    },
    # 1.4.0 G1 (v140/g1-goal-watch-design.md §6, decision G-8): off by default until two repositories ran evolve twice
    # each with it, adoption ≥ 0.3 and not-planned closes after the panel ≤ 0.5.
    "goal-proposals": {
        "default": False,
        "built": True,           # GP7: /gld evolve's goal phase (goals show → Phase 2 ranks by goal ids → Phase 3b
                                 # `issue` proposals → check-proposal --goals → one panel lens → evolve issues);
                                 # `evolve issues` of the goal row refuses with it off; nothing in an engine run reads it
        "what": "goal-based proposals: /gld evolve reads the repository's goals (engine.py goals show), proposes the work "
                "a goal lacks as `issue` proposals, and engine.py evolve issues opens them as guild:proposal issues a "
                "person adopts by taking the label off",
    },
    # 1.4.0 G1 W6 (v140/g1-goal-watch-design.md §3.4, §6, decision G-8): off by default until four weeks of the shadow
    # give repo-env a precision ≥ 0.8.
    "watch-issues": {
        "default": False,
        "built": True,           # W6: engine.py watch file-issue — a raised repo-env finding becomes one guild:watch
                                 # issue in its repository (or a count comment on the open one); refused with it off on
                                 # the repository's default line; nothing in an engine run reads it
        "what": "watch issues: engine.py watch file-issue opens a raised repository-environment finding of watch as a "
                "guild:watch issue in that repository (one per signature, at most 3 open and 2 new a week)",
    },
    # 1.4.0 F1 (v140/f1-flow-mode-design.md §7.1, FL-16): off by default — until jli and word_app each ran two flows
    # (10 items or more together) with no defect of the flow and no back-pressure breach; on, a person still starts it
    "flow": {
        "default": False,
        "built": True,           # F1-4: engine.py flow run (the flow supervisor: one Ready Issue after the other, the
                                 # back-pressure, human-wait and budget caps); F1-5: flow answer's inbox, /gld resume
                                 # hands a flow item's answer to it, taken lists the flow's items
        "what": "the flow: one Ready Issue (guild:ready) after the other, unattended, with caps on open engine pull "
                "requests, stops waiting for a person and the run's spend (engine.py flow run)",
    },
    # 1.4.0 F1-11 (v140/f1-flow-mode-design.md §3 C4b, §7.1; the user's FL-7 decision of 12-09): off by default — a
    # repository turns it on; until three unattended evolve PRs were all merged or closed with a reason in review
    "flow-evolve": {
        "default": False,
        "built": True,           # F1-11: flow._Run.run_evolve — at the boundary after a checkpoint with evolve_due (and
                                 # no --retro conversation to run it), `claude -p "/guild-plugin:gld evolve"` headless
                                 # (GLD_UNATTENDED=1, no permission bypassed, its own spend cap) up to the PR
        "requires": ("flow",),
        "what": "the flow's unattended evolve: at a checkpoint where evolve is due the engine runs /gld evolve itself, "
                "up to its pull request (the merge stays a person's)",
    },
    # 1.4.0 H1 (v140/h1-method-health-design.md §4, §7, decision H-2 of 12-09): off by default — facts only, never a
    # stop or a question; promoted after two repositories ran five Issues each with it (M6, M7)
    "health-facts": {
        "default": False,
        "built": True,           # H1-8: driver._health_plan / _health_done — the plan-gate leader's plan_gate.health
                                 # (trend, hotspots of the Issue's paths), the design-writing role's in/health.md, the
                                 # done-gate leader's done_gate.health (the changed files before / after) and the work
                                 # log's 「코드 건강」 fold; a base without a snapshot is scanned once (engine.py health scan)
        "what": "code health facts: the plan-gate leader and the design role see the hotspots of the Issue's paths and "
                "the repository's trend, the done-gate leader and the work log what the change did to them (H1)",
    },
    # 1.4.0 H1-9 (§5, decisions H-2 / H-5 / H-7): off by default — promoted after the closed-unmerged share (M3)
    "health-propose": {
        "default": False,
        "built": True,           # H1-9: engine.py health propose — the deterministic drafts of the Issues the caps
                                 # allow, opened by G1's proposal-issue device (1.4.0 merge 2: evolve issues' health row);
                                 # sprint plan's refactor slot step 2 reads `health candidates` instead of scan_git
        "requires": ("health-facts",),
        "what": "health Issues: the engine proposes refactor / safety-net Issues of its code health hotspots under "
                "caps (open 2, 1 a cycle, 20% of the started), and the sprint's refactor slot drafts from them (H1)",
    },
    # 1.4.0 merge 2 H1-10 (v140/h1-method-health-design.md §3, §7, decisions H-2 / H-12 of 12-09): off by default — the
    # method proposals are repository contract overrides, so it needs repo-contracts; promoted with H1's switches (§7)
    "evolve-method": {
        "default": False,
        "built": True,           # H1-10: evolve signals' sources method-stats / health / health-rejected and the
                                 # evolve proposal kind `method` (check-proposal: a stricter P1 override, or a
                                 # p1-unsupported proposal for a person); nothing in an engine run reads it
        "requires": ("repo-contracts",),
        "what": "method evolution: /gld evolve reads the method statistics (engine.py metrics methods), the code health "
                "trend and the declined health Issues as signals and proposes `method` changes — a stricter repository "
                "contract override by PR, a drop or a loosening as a proposal for a person only (H1)",
    },
    # 1.4.1 lean ③ (v141/lean-design.md §③): off by default — until a repository's reviews show the lean findings
    # are worth their reading
    "review-lean": {
        "default": False,
        "built": True,           # the independent auditor's third axis `lean`: /gld review Step 2.5 and the execute
                                 # copy read it on the default branch (taken --json); the engine's audit step through
                                 # driver._text_switches ({{review-lean:audit}}, policy.lean)
        "what": "the independent auditor's lean axis: dead code, a helper the repository already has, a dependency "
                "the standard library or an installed one covers, near-copies — only what the diff adds, with "
                "evidence (MINOR; a new dependency may be MAJOR)",
    },
    # 1.4.1 know ① (v141/know-design.md §1, the user's decision of 12-09): off by default — a ⑥ fact's Applies
    # triggers (an error string, a command) matched against a failure; promoted after a replay and real Issues with it
    "knowledge-triggers": {
        "default": False,
        "built": True,           # know T2: driver._knowledge_triggers — the end of in/failure-summary.md of a role
                                 # attempt that was sent back (knowsearch.triggers), recorded in knowledge-triggers.json
        "requires": ("knowledge",),
        "what": "knowledge triggers: when an attempt is sent back, the ⑥ facts whose Applies line names an error string "
                "or a command of its failure output are put at the end of in/failure-summary.md (1.4.1)",
    },
    # 1.4.1 know ② (v141/know-design.md §2, the user's decision of 12-09): off by default — the result schema of a
    # session given knowledge gets `knowledge_used`; promoted with knowledge-triggers, after a replay with it
    "knowledge-usage": {
        "default": False,
        "built": True,           # know U1: results.result_schema(knowledge_used=True) for an attempt that was given
                                 # knowledge, the log's knowledge-used line, the store's use events counting `used`
        "requires": ("knowledge",),
        "what": "knowledge usage: a session given knowledge names the items it used (`knowledge_used` in its result); "
                "the engine logs it and counts given / used per item (engine.py knowledge usage), and evolve sees ⑥ "
                "facts long given and never used as densify candidates (1.4.1)",
    },
    # 1.5.0 item 2 (v150/2-maintenance-slot-design.md §6, MT-9): off by default — until a dependency Issue was measured
    # end to end in a sandbox (M2), then jli turns it on; promoted after three dependency PRs were merged (or closed
    # with a reason) and no security Issue was a false positive
    "maintenance": {
        "default": False,
        "built": True,           # item 2: engine.py maintenance file at the flow's start and every checkpoint (the
                                 # security Issues and the rolling dependency bundle, guild:maintenance), flowqueue's
                                 # SECURITY rank and the dependency share (share-full); off, the flow does not start
                                 # one `file --once` made (maintenance-off). Not behind it (M2b-D1): prbody's head and
                                 # Supersedes lines — the Issue's label and marker say what it is
        "requires": ("flow",),
        "what": "the flow's maintenance slot: high / critical security alerts become Issues at the head of the queue, "
                "open Dependabot pull requests and outdated packages one rolling dependency Issue within 2 of 10 "
                "starts; majors and ecosystems the sandbox cannot reach are listed for a person (1.5.0)",
    },
    # 1.5.0 item 1 (v150/1-retro-tune-design.md §5, decision RT-5): off by default — promoted after one repository's flow
    # closed 6 segments with it: 3 adjustments or more, at most half taken back by the engine, no halt of the flow's making
    "retro-tune": {
        "default": False,
        "built": True,           # rt4: flow._Run.tune_checkpoint / tune_sync — tune.checkpoint's one change of one cap of
                                 # data/tune/knobs.json into the flow's local ledger; a person's flag always wins
        "requires": ("flow",),
        "what": "the flow's small adjustments: at a checkpoint the engine moves at most one of the flow's caps (open "
                "engine pull requests, stops waiting for a person, items per checkpoint) by one step, measures it at "
                "the next one and takes it back when it got worse (engine.py flow tune; this machine's records only)",
    },
    # 1.5.0 (v143/delete-dead-tests-design.md §3 A / §4, user decision 12-12; word_app #2149: a golden harness test could
    # be deleted, the four PNGs only it compared against could not): off by default — a person turns it on in word_app
    # and the default is decided from there (K1's order). Golden only: CI, runner and comparison files stay
    # allow-config-change's.
    "delete-orphan-goldens": {
        "default": False,
        "built": True,           # runner.frozen_violations (policy.allowance switched `delete-orphan-goldens`, need
                                 # `orphan` — gitops.orphan_facts / allowance.orphaned), the disclosure kind
                                 # golden-orphaned (driver._orphaned_goldens → disclosure Context.orphaned), the leader's
                                 # stopped.base_deletions `disclosed`, the explain texts' on rows
        "requires": ("disclosure", "allow-test-change"),
        "what": "orphaned goldens: a golden the branch deletes that no file names any more — at the base only the tests "
                "this Issue deleted or changed did — is declared `golden-orphaned` and disclosed, not refused by "
                "verification-frozen (golden files only)",
    },
    # 1.5.6 G7 (v156/flow-aftercare-design.md §9, user decision 12-22): off by default — a person turns it on with a
    # settings pull request; flow only (the sprint gets no new capability)
    "flow-aftercare": {
        "default": False,
        "built": True,           # G7: flow._Run.aftercare_tick → aftercare.tick at the item boundaries and the waits
                                 # (every AFTERCARE_POLL_S): the flow's pull requests read, a merged one's Issue closed
                                 # when GitHub left it open (not a reopened one), its guild labels cleaned, one tracker
                                 # comment and one desktop notification per tick; flow/aftercare.json
        "requires": ("flow",),
        "what": "the flow's work after its pull requests: while the flow runs it reads them every 10 minutes — a merged "
                "one's Issue is closed when GitHub left it open (never one a person reopened) and its guild:ready, "
                "guild:needs-human and step labels are taken off; a merge, a review asking for changes, new review "
                "comments, a failed CI run, a stop waiting for a person and (1.5.13) an item waiting 7 days or more for its prerequisites (never expired, never lifted) are said in one flow tracker comment and "
                "one macOS notification (1.5.6). No push, merge, retarget or branch deletion",
    },
    # 1.5.7 B (the user's decision of 12-24, ops/v157-b-report.md): on by default — its on is "a board is set up": a
    # repository without the LLM commands' sprint.board (null until `/gld sprint board --setup`, a person's step) gets no
    # call at all; `false` turns it off with a board set up. No requires: the sprint run and the flow both write.
    "board-cards": {
        "default": True,
        "built": True,           # 1.5.7 B: boardcards.Cards through memberrun's card hooks (a member / item start and
                                 # end, the merged sweep at the boundaries and the run's end); records/…/board.json
        "what": "the sprint board's cards: with a board set up (/gld sprint board --setup), the sprint run and the flow "
                "move an Issue's card when it starts (In progress), stops for a person or fails (Blocked + the Needs "
                "human token), opens its pull request (In review) and is merged or closed (Done); a failed write never "
                "stops the run and is tried again at the next chance (1.5.7). Only the board's column and Needs human "
                "fields",
    },
    # 1.5.7 M (readiness/v110/triage.md §2.3 TR6, user decision 12-24): off by default — every meeting is paid
    # sessions (opinion seats and the leader, at most triage_meeting_max_usd a meeting)
    "triage-auto": {
        "default": False,
        "built": True,           # triage.auto: R1 / R2 sprint._Run.member_then_triage / finish, R3 cli._triage_run_end,
                                 # 1.5.7 E flow-item flow._Run.triage_after_items (memberrun.Supervisor.hold_triage)
        "requires": ("triage",),
        "what": "automatic triage meetings: between two sprint members (R1), at a sprint run's end (R2), after a "
                "dev / resume outside a sprint or flow (R3) and after a flow item (flow-item), when that work made new "
                "follow-up Issues",
    },
    # 1.5.7 E P8 (ops/v157-q-report.md P8, user decision 12-24): on by default — a misclassification fix (as
    # test-files-not-irreversible): the stop's code and note say what failed; `false` brings engine-error back
    "transient-infra-stop": {
        "default": True,
        "built": True,           # codes.outside_transient: driver._engine_error → _transient_stop (infra-stop /
                                 # op-failed), epic's catch-all, memberrun.Supervisor.uncaught (sprint / flow halt
                                 # infra-stop, no incident), basecheck problem `srt-not-started` (the supervisors halt infra-stop)
        "what": "an outside failure that may pass — GitHub still failing after the engine's retries, srt that did not "
                "start a command three times on a loaded machine, a git remote that did not answer — stops the Issue "
                "infra-stop (and halts a sprint or flow infra-stop) with what failed, not engine-error (1.5.7)",
    },
    # 1.5.7 P5 (ops/v157-q-report.md §3 P5, user decision 12-24): off by default — a person turns it on with a settings
    # pull request; stage 4 only. No requires: a resume, the sprint run and the flow all look again.
    "prerequisite-wait": {
        "default": False,
        "built": True,           # driver._park_on_prerequisites (the plan gate's leader turn) / _look_at_prerequisites
                                 # (a resume without an answer; memberrun.continue_argv for the sprint and the flow;
                                 # flowqueue's prerequisite-wait skip), github.prerequisite_state
        "what": "the plan gate waits for an open prerequisite instead of asking a person: when the analysis says "
                "`prerequisite: open` and names its open Issues / pull requests (or the Issue's `Depends on:` line "
                "does), the Issue stops prerequisite-wait (no guild:needs-human label); a resume without an answer, "
                "the sprint run and the flow look again — every one merged (closed as completed) → analyze runs again "
                "on the moved base, one closed without merge → the plan gate goes to a person as before (1.5.7)",
    },
    # 1.5.7 A P1 (ops/v157-q-report.md §3 P1, user decision 12-24 "P1·P1b(설정, 기본 꺼짐)"): off by default — it
    # hands a human's earlier plan-gate decision to the leader in place of asking the human again
    "plan-decision-reuse": {
        "default": False,
        "built": True,           # driver._human_plan_reuse (the plan gate's leader request) → leader.allowed_answers
                                 # human_plan (policy.judgment switched.plan-decision-reuse); driver.apply_answer
                                 # writes the decided analysis' basis on a human's plan answer line
        "what": "a human's plan-gate decision reused: when the plan gate comes again for the same Issue (a rerun of "
                "analyze, a pull request review, a rollback and a new dev) and the new analysis has the same type, "
                "its risk kinds and acceptance criteria are the ones a person last answered `plan` to or fewer, the "
                "leader is called with that decision and its note instead of the risk-high stop going to a person "
                "again (1.5.7)",
    },
    "plan-notes-to-done-gate": {
        "default": False,
        "built": True,           # driver.apply_answer records the AC ids a person's plan note names (note_acs);
                                 # driver._human_plan_decisions → leader done_gate.human_plan_decisions →
                                 # leader.check_answer / driver._followup_work (prbody.followup_items deferred_acs)
        "what": "a human's plan-gate notes at the done gate: the done-gate leader sees every `plan` note a person wrote "
                "with the acceptance criteria it names, and may approve with a criterion that note deferred left "
                "unmet — the engine opens one follow-up Issue for it instead of asking the person again (1.5.7)",
    },
    # 1.5.7 D2 P7 (ops/v157-q-report.md §3 P7, user decision 12-24; omc #706): on by default — a routing fix of the
    # combinations whose bug template cannot finish: a fix that changes no production code leaves the bug template's
    # reproduction nothing to turn green (tests-only: its only reproduction may be the file the fix changes). Needs
    # risk-to-leader (the leader plans a bug Issue on a template without repro-red, the pull request discloses
    # fix-without-repro) and so disclosure.
    "bug-route": {
        "default": True,
        "built": True,           # D2 P7: leader.BUG_ROUTES / template_row — the plan gate offers a `type: bug` analysis
                                 # of `changes: tests-only` the refactor row, of docs-only / config-only (stage-select)
                                 # the feature row (driver._type_templates, leader._row_templates, templates_note's
                                 # TESTS_ONLY_BUG_NOTE / NO_PRODUCTION_BUG_NOTE); bug's row again when none can run here
        "requires": ("disclosure", "risk-to-leader"),
        "what": "a bug whose fix changes no production code is planned on a template without repro-red, not on bug's: "
                "`changes: tests-only` on refactor (the existing tests the net), docs-only / config-only on feature — "
                "no reproduction that could never be red before the fix and green after it; the change is declared "
                "fix-without-repro",
    },
    # 1.5.7 D2 P1b (ops/v157-q-report.md §3 P1b, user decision 12-24; word_app #1611 / #1998 / #2005 / #2170): off by
    # default, a repository's opt-in — the risk kind additive-schema (a new table or column only, a migration test)
    # is the leader's (judgment.json switched.additive-schema), not a human's like data-migration.
    "additive-schema": {
        "default": False,
        "built": True,           # D2 P1b: acparse `## Schema change`, policy.judgment switched.additive-schema (level 2,
                                 # the leader's plan gate with data-design / data-review — leader.additive_schema_lifted,
                                 # _additive_schema_plan_rules), prbody.additive_schema_line (first in 「리뷰어가 볼 것」),
                                 # driver._additive_schema_breaches (the diff that alters what exists → a human)
        "requires": (),
        "what": "a schema change that only adds (a new table or column, a migration test — risk kind additive-schema "
                "with its `## Schema change`) is planned by the leader with data-design and data-review, listed first "
                "for the reviewer; a diff that drops, renames or alters what exists still stops for a human",
    },
    "test-change-reuse": {
        "default": False,
        "built": True,           # 1.5.8 A: testchange.apply record_base (data.base_blobs), driver._reuse_test_changes
                                 # before a verification-frozen run → testchange.reuse (state entry `reused`), the
                                 # human-decision-reused line (kind test-change), prbody's line
        "what": "a person's --allow-test-change after a rollback: when a later run of the same Issue changes base "
                "verification files again, and every file the verification-frozen check would fail on is one the person "
                "allowed with the same base content (the same files or fewer), the engine allows them again with that "
                "record instead of asking the person again; a new file stops as before (1.5.8)",
    },
    "done-approval-reuse": {
        "default": False,
        "built": True,           # 1.5.8 A: driver._with_done_basis (data.done_basis on a person's done-gate approve),
                                 # driver._human_done_approval → leader done_gate.human_approval / the human-approval
                                 # sentence / check_answer (human_approved_acs), policy.judgment.approval_reuse
        "what": "a person's done-gate approve after a PR review: when the done gate comes again after a pull request "
                "review and the analysis is the same (type, risk, risk kinds, every criterion's text), with no new plan "
                "and nothing irreversible detected, the done-gate leader gets that approval and what changed since, and "
                "may approve on the person's grounds instead of asking again (1.5.8)",
    },
    # 1.5.9 W (the user's request of 12-28 "the engine leaves worktrees without end", ops/v159-w-report.md): on by
    # default — what goes is a local folder and its git registration only (never the branch gld/<N>, never anything on
    # GitHub), and only through worktrees.remove (no change git would lose, no engine on the Issue, the engine's own
    # path and branch, no commit GitHub does not have). `false` keeps every Issue worktree as before 1.5.9.
    "worktree-cleanup": {
        "default": True,
        "built": True,           # 1.5.9 W: aftercare._Tick.worktrees (flow, with flow-aftercare: a merged / closed PR's
                                 # Issue worktree), retention.prune_members (retro `records prune`: a pruned member's
                                 # worktree before its records) → worktrees.remove
        "what": "the engine's Issue worktrees (.gld-<repo>-<N>) removed when their work is over: the flow's after-the-PR "
                "tick (with flow-aftercare) removes the worktree of a pull request seen merged or closed, retro's "
                "records prune the worktree of a member it prunes — only a worktree with nothing git would lose, no "
                "engine running on the Issue, on the engine's own path and branch gld/<N>, with no commit GitHub does "
                "not have (that one is kept and said); the branch always stays (1.5.9)",
    },
    # 1.5.11 R2 (the user's decision of 12-30, ops/v1511-r-report.md): off by default — it needs this machine's local
    # model (llm.json review, `engine.py llm setup --review`), and its answer is checked by the seat's script before the
    # run keeps it. Without the model, or with the switch off, every session is the Claude session of before.
    "local-test-cases": {
        "default": False,
        "built": True,           # 1.5.11 R2: driver._local_seat → localseat (plan, hold, verdict, revert, set_aside)
        "what": "the local model writes test-cases first: in an engine run the test-cases session runs on this "
                "machine's review model (Ollama, llm.json review: smoke passed, test-cases among its steps, num_ctx "
                "about 64k) when its estimated input fits review.size_ratio × num_ctx and the heavy-run lock is free; "
                "an overflow, a runaway, its own time limit (15 minutes), no output, no result, no document or a "
                "failed ac-coverage check undo what it wrote and the Claude session runs in the same attempt "
                "(no question, no extra attempt; status and the records count local answers and fallbacks) (1.5.11)",
    },
}


def switches(config):
    """The `features` object of a config (a RepoConfig, its raw dict, or None) — {} when absent."""
    raw = getattr(config, "raw", config) or {}
    got = raw.get(SETTINGS_KEY) if isinstance(raw, dict) else None
    return dict(got) if isinstance(got, dict) else {}


def state(config):
    """{"known": {name: {on, source: repository|default, built, enabled[, requires]}}, "unknown": [names]}.
    1.2.0 A2: a switch with `requires` (KNOWN) also names them (a list), and is enabled only when they all are."""
    sw = switches(config)
    known = {}
    for name, spec in KNOWN.items():
        on = bool(sw[name]) if name in sw else spec["default"]
        known[name] = {"on": on, "source": "repository" if name in sw else "default", "built": spec["built"],
                       "enabled": enabled(config, name)}
        if spec.get("requires"):
            known[name]["requires"] = list(spec["requires"])
    return {"known": known, "unknown": sorted(n for n in sw if n not in KNOWN)}


def enabled(config, name):
    """True when the capability `name` runs for this repository: switched on (or on by default) and in this version
    — and, for a switch with `requires` (1.2.0 A2), each of those enabled too (on alone it has no effect, never a
    refusal). KeyError for a name the engine does not know (a code error, fail-closed)."""
    spec = KNOWN[name]
    sw = switches(config)
    if not (bool(sw[name] if name in sw else spec["default"]) and spec["built"]):
        return False
    return all(enabled(config, need) for need in spec.get("requires", ()))


def _off_needs(st, name):
    """1.2.0 FR1: the switches `name` requires that are switched off in the state `st` (state()), in the order of its
    `requires` — the ones a repository has to turn on; a list that names what those require too names the root one.
    When none is off (one is on but not in this version), the ones not enabled."""
    needs = KNOWN[name].get("requires", ())
    return ([n for n in needs if not st["known"][n]["on"]] or [n for n in needs if not st["known"][n]["enabled"]])


def off_reason(config, name):
    """Why `name` does not run here, in one clause (for a refusal), or None when it runs."""
    if enabled(config, name):
        return None
    spec, sw = KNOWN[name], switches(config)
    if not spec["built"]:
        on = bool(sw.get(name, spec["default"]))
        return (f"{name} are not supported yet" + (f" (features.{name} is on, but this version has no {name} support)"
                                                    if on else ""))
    off = _off_needs(state(config), name)
    if off and bool(sw.get(name, spec["default"])):
        return (f"{name} has no effect without {' and '.join(off)} (features.{name} is on, "
                + ", ".join(f"features.{n}" for n in off) + f" {'is' if len(off) == 1 else 'are'} off in "
                ".claude/guild/config.json)")
    return f"{name} are switched off for this repository (features.{name} in .claude/guild/config.json)"


def describe(st):
    """`epics off (default; not in this version)` … for one state() — one line, every known switch. 1.2.0 A2: a
    switch that is on while one it requires is not says so (`needs disclosure on — no effect`; 1.2.0 FR1: the ones
    that are off, _off_needs): the warning of the status line, the settings stand."""
    parts = []
    for name, s in st["known"].items():
        word = "on" if s["on"] else "off"
        why = [s["source"]] + ([] if s["built"] else ["not in this version"])
        if s["on"] and s["built"] and s.get("requires") and not s["enabled"]:
            why.append(f"needs {' and '.join(_off_needs(st, name))} on — no effect")
        parts.append(f"{name} {word} ({'; '.join(why)})")
    line = ", ".join(parts)
    if st["unknown"]:
        line += f"; unknown: {', '.join(st['unknown'])} (ignored)"
    return line


def is_default(st):
    """True when nothing differs from the defaults (no switch written, no unknown name)."""
    return not st["unknown"] and all(s["source"] == "default" for s in st["known"].values())


def from_text(text):
    """The state of a config.json text, or None when it is not a JSON object (a display helper — never a gate)."""
    try:
        raw = json.loads(text)
    except (TypeError, ValueError):
        return None
    return state(raw) if isinstance(raw, dict) else None


def after_base(base_config, tip_config):
    """1.5.1 SW-B1 (word_app #2149): the switches enabled in `tip_config` (the default branch's latest settings) and not
    in `base_config` (the settings an Issue reads — its base commit's, for its whole run), sorted. Either a RepoConfig,
    its raw dict or None."""
    return sorted(n for n in KNOWN if enabled(tip_config, n) and not enabled(base_config, n))


def after_base_note(issue, fact):
    """1.5.1 SW-B1: the one line a stop says of `fact` ({base, branch, tip, switches} — driver._settings_after_base) to
    the person and the leader: what is on after the base, that this Issue cannot read it, and the way that works."""
    one = len(fact["switches"]) == 1
    names, it = ", ".join(f"`{n}`" for n in fact["switches"]), ("it" if one else "them")
    return (f"{names} {'is' if one else 'are'} on in the settings of {fact['branch']} ({fact['tip'][:12]}) but not in "
            f"this Issue's: it reads the settings of its base {fact['base'][:12]} for its whole run — a change of "
            f"{SETTINGS_FILE} on the Issue branch, a rerun or a resume does not turn {it} on here. To use {it}: "
            f"`/gld rollback {issue}`, then start the Issue again (a person's step); otherwise answer without {it}.")
