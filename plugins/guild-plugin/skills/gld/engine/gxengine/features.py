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
