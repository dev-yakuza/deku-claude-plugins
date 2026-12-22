"""1.2.0 P-a: policy.allowance — may this test change go (design target-design §4.2 `allowance.*`, migration-plan ③-a).

Same-behaviour stage. The test-change allowance is decided today in several places; this module answers the same
questions **as they are answered now**, from one table (data/policy/allowance.json) — it adds no rule and settles no
disagreement between them. 1.2.0 A1 made these callers of it (their old code removed, tests/helpers/
allowance_before_a1 keeps it as the reference): testchange.allowed / leader_grants / allowances / removal_allowances,
driver.REMOVAL_CHECKS / _test_removal_allowances, leader._test_moves `allowed`. Not yet: testchange.apply (may_grant),
leader._test_change_bases (offered_bases), the runner's frozen / scope checks (ruling). Not at all: the commit gate —
the repository's installed copy of gates/gate_precommit.py (a person's commits: git hook, lefthook, their Claude
session) has no engine beside it, so the gate keeps its own B1 / B2 / B3 (test_policy_allowance.Gate holds the two
equal, GateStandsAlone the gate alone). 1.2.0 A3 correction: the engine's own sessions and verify-gate run the
plugin's copy, never the repository's (render: the --settings PreToolUse hook, `--setting-sources ""`, git hooks off
— test_test_change_switch.WhichGateRuns).
The judges it repeats:

  function          the question                                   today's judges it repeats
  grants(state)     the allowances this Issue holds                testchange.allowed / leader_grants / allowances /
                    (Grant: seat, path, kind, basis, ac, reason,   removal_allowances (views: allowed, leader_grants,
                    at)                                            allowances, held)
  may_grant(…)      may this seat give this allowance now          testchange.apply (args_problem, leader_problem, the
                                                                   per-path and basis checks), driver._allow_test_changes
                                                                   / _leader_test_changes (stage), leader.
                                                                   _test_change_bases (offered_bases)
  ruling(…)         may this judge take this change                gates/gate_precommit.py B1 (gate.delete), B2 per
                                                                   removed line (gate.assertions) and its tally
                                                                   (gate.assertion-drop), B3 (gate.skip-focus);
                                                                   runner.frozen_violations (frozen); safety-net-proof
                                                                   net-scope / no-production-change excused paths
                                                                   (scope.net / scope.production; repro-red: scope.repro);
                                                                   leader._test_moves `allowed` (check_failed → judge)
  removal_checks()  the checks that take `allowed_test_removals`   driver.REMOVAL_CHECKS
  switched(…)       1.2.0 A3: does a ③ rule switch in effect turn   table["switched"] (no judge of today: the new
                    this refusal into a disclosure                 rule of plan-e-3 §2.2 ③-a; B2: ③-b)
  fenced(path, …)   1.2.0 B2: may no switch ever disclose this     table["fenced"], defaults.CONTROL_FILE_GLOBS, the
                    path (control file, gate wiring, secret)       settings' secret paths (absolute lines 1 and 2)
  explain(rule, …)  1.2.0 A4: the instruction sentence of a rule   the sentences the task, frame and role files held
  expand(text, …)   (target-design §4.3) / a text with its         by hand (leader-stage3/needs-leader, leader-stage4
                    {{allowance:<rule>}} tokens filled             plan-gate / done-gate, stage4 review-tests /
                                                                   review-audit / qa / transform / safety-net /
                                                                   analyze, frames review / stage4-work, roles/auditor)

`Ruling(verdict, rule, level, reason, needs)` (target-design §4.1): verdict "allow" / "refuse" (the commit gate blocks;
for gate.assertions: the removed line counts toward the INV2 tally, which gate.assertion-drop judges) / "return" (a run
check fails → the work step again); `level` = the lowest seat that could change this answer today — 0 the engine (an
allow), 2 the leader (an allowance of a seat would excuse it), 3 a human (no allowance kind excuses it: dismissed.md,
a human decision); `reason` = today's refusal text where today's judge has one (testchange.Refused, exactly), else a
short line; `needs` = None (no `disclose` before ③-a's switch).

1.2.0 A3 (plan-e-3 §2.2 ③-a): with a ③ rule switch in effect (`ctx["switches"]`, the names features.enabled says
are on — the caller asks; this module reads no settings), a non-allow ruling whose judge and change kind the table's
`switched.<switch>` lists, and whose `needs` hold, is `Ruling("disclose", rule, 2, reason, needs=<policy.disclosure
kind>)`: the change goes, the role declares it in `exceptions`, the done-gate leader judges it. `switched(judge,
change, ctx)` is that lookup alone (the disclosure kind, or None). Needs: `engine` — ctx["engine"], the commit is
made in an engine session (the gate: the engine says so in the session's environment; a person's own commit never
is); `category-test` — ctx["category"] == "test", every verification rule over the path has category test (frozen,
the safety net's existing files: runner / CI / golden / comparison files are ③-b's). Never switched: a focus
directive (change kind `focus-added`, absolute line 3), a safety net's change outside its globs, no-production-change
(absolute line 10), a type change. The commit gate cannot import this module (GateStandsAlone): it carries the same
rule itself (GLD_DISCLOSE_TEST_CHANGES) and test_policy_allowance.GateSwitched holds the two equal.

1.5.0 (design v143/delete-dead-tests-design.md §3 A, user decision 12-12): `delete-orphan-goldens` (requires
allow-test-change) switches the judge `frozen` for a base file the branch DELETED whose verification categories are
golden and test only (need `category-golden`, golden_only) and that is orphaned (need `orphan`: ctx["orphan"] is True —
the runner asks gitops.orphan_facts and `orphaned`: no file at HEAD names it, and at the base only test files the
branch deleted or changed did) → `golden-orphaned`; need `not-fenced` as for B2. A modified or renamed golden, a
golden something still names and every other category keep their verdict. No allowance kind is added: an allowance
is still a change of content (testchange refuses one for a deleted file).

1.2.0 B2 (plan-e-3 §2.2 ③-b): `allow-config-change` switches the judge `frozen` for a base file every verification
rule of which has a category of golden / ci / runner / comparison-config (ctx["categories"], need `category-config`):
modified / renamed / deleted → golden-change / ci-change / config-change by the first category (`by-category`). Need
`not-fenced` (ctx["fenced"] is False — the caller asks `fenced`): a control file, the gate wiring and a secret path stay
the judge's (absolute lines 1 and 2), whatever rule covers them. A line that loosens such a file is policy.disclosure's
`config-loosening` (the leader judges it), not this table's: the frozen judge sees blobs, not lines. RULE_SWITCHES —
the switches of this table, the names a caller asks features.enabled for.

A judge's facts come in `ctx` (a dict); a judge reads only the keys it needs:

  stage          the Issue's stage — no allowance reaches any judge below table["from_stage"] (driver / render pass
                 them from stage 4 only)
  grants         grants(state)
  removals       {path: {removed, unmoved, …}} — the commit gate's --test-removals at the judged HEAD ({} = no verdict)
  test           the path is a test for this judge (gate: TEST_PATH_RE or a visual.tests glob; frozen: a verification
                 rule covers it)
  comment        the line is a comment line (gate COMMENT_LINE_RE)
  dismissed      dismissed.md matches the path (gate)
  file_deleted   the file is deleted by the commit (gate B2)
  own            added by this Issue since its base (gate: a new test file / an assertion line the base did not have)
  moved_to       the other test file an added copy of this removed line was found in (gate B2m), or None
  human          the path holds what people pushed (frozen: facts.human_kept)
  same_mode      HEAD has the path with the base's mode (frozen)
  regular        HEAD's path is a regular file (frozen)
  removed_only   gitops.removed_only at the judged HEAD (scope)
  switches       1.2.0 A3: the ③ rule switches in effect (names) — absent / empty = none (today's answers)
  engine         1.2.0 A3: the commit is made in an engine session (gate judges, switched need `engine`)
  category       1.2.0 A3: "test" when every verification rule over the path has category test (switched need
                 `category-test`)
  categories     1.2.0 B2: the categories of every verification rule over the path, in rule order (None for an
                 uncategorised one — switched need `category-config`)
  fenced         1.2.0 B2: fenced(path, secrets) — False is required by need `not-fenced` (absent = fenced)
  orphan         1.5.0: the deleted golden is orphaned (orphaned(gitops.orphan_facts …)) — True is required by need
                 `orphan` (absent = not orphaned)

1.2.0 A4 (migration-plan ③-a 4, target-design §4.3): the sentences an instruction says about this allowance come from
the table too — `explain` section, one `off` text per rule with placeholders filled from the values above (the
leader's answers, the done gate's share of them by policy.judgment, the plan gate's bases before a developer step, the
first stage). A task, frame or role file holds `{{allowance:<rule>}}` where the sentence stood; instructions fills it
(`expand`). The filled text is the hand-written one of before byte for byte (tests/fixtures/explain/before).

Pure module: no git, no files but the table, no state written. The table is read once.
"""

import json
import os
import re
from collections import namedtuple

from .. import codes, defaults, globs
from . import judgment
from . import paths as policypaths

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "allowance.json")
FORMAT = 1
LEADER, HUMAN = "leader", "human"
ALLOW, REFUSE, DISCLOSE = "allow", "refuse", "disclose"
TEST_CHANGE = "allow-test-change"
"""1.2.0 A3: the ③-a rule switch (features.KNOWN) — the name a caller puts in ctx["switches"] when it is in effect."""
CONFIG_CHANGE = "allow-config-change"
"""1.2.0 B2: the ③-b rule switch (features.KNOWN) — CI, configuration and golden files."""
ORPHAN_GOLDENS = "delete-orphan-goldens"
"""1.5.0 (design v143/delete-dead-tests-design.md §3 A, user decision 12-12): a golden the branch deleted that nothing
names any more (orphaned) is disclosed `golden-orphaned` — features.delete-orphan-goldens, requires allow-test-change."""
RULE_SWITCHES = (TEST_CHANGE, CONFIG_CHANGE, ORPHAN_GOLDENS)
"""1.2.0 B2: the ③ rule switches whose rules this table holds, in table order — what a caller asks features.enabled
for when it passes ctx["switches"] (the others, C1 / D1, are not this table's). 1.5.0: delete-orphan-goldens."""
GOLDEN_CATEGORIES = ("golden", "test")
"""1.5.0: a path every verification rule of which says one of these, one of them golden, is in the golden category
for delete-orphan-goldens (word_app's `test/**/goldens/**` is under its `test/**` rule too); any other category or an
uncategorised rule over it keeps it out (CI, runner and comparison files stay allow-config-change's)."""
BY_CATEGORY = "by-category"
ENGINE_LEVEL, LEADER_LEVEL, HUMAN_LEVEL = 0, 2, 3

Ruling = namedtuple("Ruling", "verdict rule level reason needs")
Grant = namedtuple("Grant", "seat path kind basis ac reason at")
"""One allowance of the Issue (state["allowed_test_changes"] row): seat leader / human (any other `by` reads as a
human's, as testchange does); kind = table["grant_kind"] (the content of one base file may change); basis / ac /
reason as the state holds them (a human's: whatever the row has — the views drop them)."""
Change = namedtuple("Change", "path kind")
"""kind: deleted · assertion-removed · assertion-drop (path None) · skip-added (a skip directive; with no switch in
effect a focus directive may be named so too — gate.skip-focus judges both alike) · focus-added (1.2.0 A3: a focus
directive, `.only` / `fit` …) · modified · type-changed · renamed · unchanged · exact-move (frozen: the same blob at a
covered new path)."""

_TABLE = []


def table():
    """data/policy/allowance.json (read once)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            got = json.load(fh)
        if got.get("format") != FORMAT:
            raise ValueError(f"{TABLE_FILE}: format {got.get('format')!r}, expected {FORMAT}")
        _TABLE.append(got)
    return _TABLE[0]


def _allow(rule, reason=None):
    return Ruling(ALLOW, rule, ENGINE_LEVEL, reason, None)


# --- grants ------------------------------------------------------------------------------------------------------

def grants(state):
    """The Issue's allowances, in state order."""
    kind = table()["grant_kind"]
    return [Grant(LEADER if x.get("by") == LEADER else HUMAN, x["path"], kind, x.get("basis"), x.get("ac"),
                  x.get("reason"), x.get("at"))
            for x in (state or {}).get("allowed_test_changes") or ()]


def allowed(gs):
    """testchange.allowed: every allowed path, sorted."""
    return sorted({g.path for g in gs})


def leader_grants(gs):
    """testchange.leader_grants: the leader's entries {path, basis, ac, reason ("" when none)}."""
    return [{"path": g.path, "basis": g.basis, "ac": g.ac, "reason": g.reason or ""} for g in gs if g.seat == LEADER]


def allowances(gs):
    """testchange.allowances: [{path, by, basis, ac, reason}] in state order; a human's basis / ac / reason null."""
    return [{"path": g.path, "by": g.seat, "basis": g.basis if g.seat == LEADER else None,
             "ac": g.ac if g.seat == LEADER else None,
             "reason": (g.reason or None) if g.seat == LEADER else None} for g in gs]


def _still_moved(removals, path):
    r = (removals or {}).get(path)
    return bool(r) and bool(r.get("removed")) and not r.get("unmoved")


def held(gs, removals):
    """testchange.removal_allowances: the allowed paths the safety-net path checks may leave out, sorted — a human's
    always, a leader basis by its table `held` (always / while-moved: `removals` still says a move)."""
    t = table()
    bases = t["seats"][LEADER]["bases"]
    out = set()
    for g in gs:
        rule = t["human_held"] if g.seat == HUMAN else (bases.get(g.basis) or {}).get("held")
        if rule == "always" or (rule == "while-moved" and _still_moved(removals, g.path)):
            out.add(g.path)
    return sorted(out)


def needs_removals(gs):
    """driver._test_removal_allowances asks the commit gate only when a leader grant is held while it is a move."""
    bases = table()["seats"][LEADER]["bases"]
    return any(g.seat == LEADER and (bases.get(g.basis) or {}).get("held") == "while-moved" for g in gs)


def removal_checks():
    """driver.REMOVAL_CHECKS: the checks whose judge takes `held` grants (runner `allowed_test_removals`)."""
    t = table()
    return tuple(c for c, j in t["checks"].items() if t["judges"][j].get("grant") == "held")


def switched_checks(switch):
    """1.2.0 B2: the run checks (plugin commands) whose judge table.switched.<switch> has a row of — the checks the
    driver tells the switch is in effect (allow-config-change: verification-frozen)."""
    t = table()
    rows = t["switched"].get(switch, {})
    return tuple(c for c, j in t["checks"].items() if j in rows)


def judge_of(check=None, failed=None):
    """The judge kind of a check (its plugin command) or of a check-failed detail (leader._test_moves), or None."""
    t = table()
    return t["checks"].get(check) if check is not None else t["check_failed"].get(failed)


# --- may_grant ---------------------------------------------------------------------------------------------------

def offered_bases(stage, situation, developer_started):
    """leader._test_change_bases: the bases a leader call offers (`{test_change_bases}`), [] = no field."""
    t = table()
    leader = t["seats"][LEADER]
    if stage is None or stage < t["from_stage"] or situation not in leader["situations"]:
        return []
    if not developer_started and situation in leader["before_developer"]:
        return list(leader["before_developer"][situation])
    return list(leader["bases"])


def _path_problem(path, label):
    problem = policypaths.plain(path)
    if problem is None:
        return None
    return f"{label}: {problem}" if problem == "an empty path" else f"{label} {problem}"


def _human_args(t, answer, step, paths, note):
    """testchange.args_problem."""
    human = t["seats"][HUMAN]
    if answer not in human["answers"]:
        return "--allow-test-change goes with --answer rerun, plan or replan only"
    if human["step"][answer] == "required" and not step:
        return "--allow-test-change needs --step (the work step that may change the file)"
    if human["step"][answer] == "none" and step:
        return f"--allow-test-change with --answer {answer} takes no --step (it is for the procedure's work steps)"
    if not isinstance(note, str) or not note.strip():
        return "--allow-test-change needs --note-file (why a human allows it)"
    if not paths:
        return "--allow-test-change names no file"
    for p in paths:
        problem = _path_problem(p, "--allow-test-change")
        if problem:
            return problem
    if len(set(paths)) != len(paths):
        return "--allow-test-change names the same file twice"
    return None


def _leader_entries(t, answer, entries):
    """testchange.leader_problem."""
    leader = t["seats"][LEADER]
    if answer not in leader["answers"]:
        return f"allow_test_changes goes with {' / '.join(leader['answers'])} only, not {answer!r}"
    if not entries or not isinstance(entries, list):
        return "allow_test_changes names no file"
    seen = set()
    for g in entries:
        if not isinstance(g, dict):
            return f"allow_test_changes: not an entry {g!r}"
        p = g.get("path")
        problem = _path_problem(p, "allow_test_changes")
        if problem:
            return problem
        if p in seen:
            return f"allow_test_changes names {p!r} twice"
        seen.add(p)
        if g.get("basis") not in leader["bases"]:
            return f"{p}: basis {g.get('basis')!r} is not one of {list(leader['bases'])}"
        ac = g.get("ac")
        need_ac = leader["bases"][g["basis"]]["ac"]
        if need_ac != (ac is not None) or (ac is not None and (isinstance(ac, bool) or not isinstance(ac, int))):
            return f"{p}: ac is an acceptance-criterion id exactly when the basis is issue-requires"
        if not isinstance(g.get("reason"), str) or not g["reason"].strip():
            return f"{p}: the reason is blank"
    return None


def _covers(cover, f, listed):
    return any((c == "verification" and f.get("verification")) or (c == "base-test" and f.get("base_test"))
               or (c == "listed" and listed) for c in cover)


def _basis_problem(t, g, removals, acs):
    """testchange._leader_basis_problem."""
    p = g["path"]
    if t["seats"][LEADER]["bases"][g["basis"]]["holds"] == "moved":
        r = (removals or {}).get(p)
        if r is None or not r.get("removed"):
            return (f"{p}: no assertion line of it was removed on the branch (base..HEAD) — nothing to verify as "
                    "moved (a move the role commits passes the commit gate by itself)")
        if r.get("unmoved"):
            return (f"{p}: {r['unmoved']} of the {r['removed']} assertion line(s) it lost are in no other test file "
                    "of the branch — not a move; a real deletion is a human's (escalate)")
        return None
    if g["ac"] not in set(acs or ()):
        return f"{p}: acceptance criterion #{g['ac']} is not in the analysis"
    return None


def may_grant(seat, situation, request, facts):
    """May `seat` (leader / human) give the allowance `request` in `situation` — testchange.apply's answer, in its
    order, with the driver's stage refusal before it. A refusal's `reason` is today's text (testchange.Refused /
    the driver's AnswerRefused before testchange); an allow is level 2 (leader) / 3 (human).

    situation: {stage, stop_status, stop_reason, step_class (the request step's role class; "missing" = no such
                step; None = no step named), has_work_step}
    request:   {answer, step, paths, note, grants (the leader's allow_test_changes entries)}
    facts:     {base_sha, paths: {path: {base ("regular" | "none" | "other"), at_head, verification, base_test,
                owner}}, removals ({} / None = none listed), acs}
    Git read errors are the caller's (testchange keeps them)."""
    t = table()
    leader = seat == LEADER
    stage = situation.get("stage")

    def refuse(reason):
        return Ruling(REFUSE, "allowance.grant", HUMAN_LEVEL, reason, None)

    if stage is None or stage < t["from_stage"]:
        return refuse("allow_test_changes exists from stage 4" if leader else "--allow-test-change exists from stage 4")
    answer, paths = request.get("answer"), list(request.get("paths") or [])
    entries = request.get("grants")
    if leader:
        problem = _leader_entries(t, answer, entries)
        if problem is None and sorted(paths) != sorted(g["path"] for g in entries):
            problem = "allow_test_changes: the paths are not the entries' paths"
    else:
        problem = _human_args(t, answer, request.get("step"), paths, request.get("note"))
    if problem:
        return refuse(problem)
    human = t["seats"][HUMAN]
    if not leader and (situation.get("stop_status") != human["needs_status"]
                       or situation.get("stop_reason") not in human["answers"][answer]):
        return refuse(f"--allow-test-change with --answer {answer} answers a {' or '.join(human['answers'][answer])} "
                      "stop that waits for a human")
    step = request.get("step")
    if step is None:
        if not situation.get("has_work_step"):
            return refuse("the procedure has no work step — no step would change the file")
    elif situation.get("step_class") == "missing":
        return refuse(f"no step {step!r} in the procedure")
    elif situation.get("step_class") != "work":
        return refuse(f"{step!r} is not a work step — only a developer step changes files")
    by_path = {g["path"]: g for g in entries or ()} if leader else {}
    removals = facts.get("removals") or {}
    base_sha = facts.get("base_sha") or ""
    for p in paths:
        f = (facts.get("paths") or {}).get(p) or {}
        if f.get("base") != "regular":
            return refuse(f"{p}: not a regular file of the recorded base {base_sha[:12]} "
                          "(a new test file needs no allowance)")
        if not f.get("at_head"):
            return refuse(f"{p}: deleted on the branch — an allowance lets the content of a base file change, never "
                          "delete it (deleting a base test file has no allowance before 1.2.0: keep the file with what "
                          "remains, or escalate)")
        basis = t["seats"][LEADER]["bases"][by_path[p]["basis"]] if leader else None
        if not _covers(basis["covers"] if leader else human["covers"], f, p in removals):
            if leader and basis["holds"] == "moved":
                return refuse(f"{p}: not a test of the base (no verification rule of category test, and the commit "
                              "gate lists no assertion it lost) — `moved` is for test files")
            return refuse(f"{p}: under no verification rule of the repository settings, and the commit gate lists no "
                          "assertion it lost — nothing freezes it")
        if f.get("owner") is not None:
            return refuse(f"{p}: owned by step {f['owner']!r} — such a file (a safety net) can never be allowed (E10)")
    for g in entries or () if leader else ():
        problem = _basis_problem(t, g, removals, facts.get("acs"))
        if problem:
            return refuse(problem)
    return Ruling(ALLOW, "allowance.grant", LEADER_LEVEL if leader else HUMAN_LEVEL, None, None)


# --- ruling ------------------------------------------------------------------------------------------------------

_EXCUSE_RULES = {"not-test": "allowance.not-test", "comment": "allowance.comment", "dismissed": "allowance.dismissed",
                 "dismissed-deleted": "allowance.dismissed", "own": "allowance.own", "moved": "allowance.moved",
                 "unchanged": "allowance.unchanged", "human": "allowance.human-kept",
                 "exact-move": "allowance.exact-move", "grant": "allowance.grant"}


def _needs_met(needs, change, ctx):
    have = {"modified": change.kind == "modified", "same-mode": bool(ctx.get("same_mode")),
            "regular": bool(ctx.get("regular")), "removed-only": bool(ctx.get("removed_only"))}
    return all(have[n] for n in needs)


def _granted(j, change, ctx):
    """A grant of this Issue reaches the judge and excuses this change (stage, the judge's grant set, its needs)."""
    t = table()
    stage = ctx.get("stage")
    if not j.get("grant") or stage is None or stage < t["from_stage"]:
        return False
    gs = ctx.get("grants") or ()
    pool = allowed(gs) if j["grant"] == "any" else held(gs, ctx.get("removals"))
    return change.path in pool and _needs_met(j.get("grant_needs") or (), change, ctx)


def _excuse(name, j, change, ctx):
    if name == "not-test":
        return not ctx.get("test")
    if name in ("comment", "dismissed", "own", "human"):
        return bool(ctx.get(name))
    if name == "dismissed-deleted":
        return bool(ctx.get("dismissed")) and bool(ctx.get("file_deleted"))
    if name == "moved":
        return ctx.get("moved_to") is not None
    if name in ("unchanged", "exact-move"):
        return change.kind == name
    if name == "grant":
        return _granted(j, change, ctx)
    raise ValueError(f"unknown excuse {name!r}")


_SWITCH_NEEDS = {
    "engine": lambda ctx, row: bool(ctx.get("engine")),
    "category-test": lambda ctx, row: ctx.get("category") == "test",
    "category-config": lambda ctx, row: bool(ctx.get("categories"))
    and all(c in row.get("by_category", {}) for c in ctx["categories"]),
    "not-fenced": lambda ctx, row: ctx.get("fenced") is False,
    "category-golden": lambda ctx, row: golden_only(ctx.get("categories")),
    "orphan": lambda ctx, row: ctx.get("orphan") is True,
}


def golden_only(categories):
    """1.5.0: True when the verification categories of a path (runner.verification_categories, rule order) hold golden
    and nothing but golden / test (GOLDEN_CATEGORIES) — an uncategorised rule (None) or another category: False."""
    cats = tuple(categories or ())
    return "golden" in cats and all(c in GOLDEN_CATEGORIES for c in cats)


def orphaned(facts, is_test):
    """1.5.0 (features.delete-orphan-goldens, design v143/delete-dead-tests-design.md §3 A ①②): is the deleted golden
    of gitops.orphan_facts `facts` an orphan of this Issue — ① no file at HEAD names it (`head_refs` empty), ② the base
    had at least one file naming it and every one of them is a test file (`is_test(path)`) the branch deleted or
    changed. No base reference at all is an old orphan, not this Issue's (False); None facts (git failed): False —
    fail closed. ③ (each of those test changes passes on its own) is the frozen judge's (runner)."""
    if not isinstance(facts, dict) or facts.get("head_refs"):
        return False
    refs = facts.get("base_refs") or ()
    return bool(refs) and all(is_test(r["path"]) and r["change"] in ("deleted", "modified") for r in refs)


def fenced(path, secrets=()):
    """1.2.0 B2: True when no ③ rule switch may disclose a change of `path` (table["fenced"], direction §1 absolute
    lines 1 and 2): a control file (defaults.CONTROL_FILE_GLOBS — `{issue}` any Issue —, case folded as
    globs.is_control_file folds it), the gate wiring (`gate_wiring`, case folded) or a secret path (`secrets`: the
    repository settings' secret_paths, as the sandbox reads them)."""
    wiring = [g.replace("{issue}", "*") for g in defaults.CONTROL_FILE_GLOBS] + list(table()["fenced"]["gate_wiring"])
    return (globs.match_any(wiring, path, fold=True) is not None
            or bool(secrets) and globs.match_any(list(secrets), path) is not None)


def _row_kind(row, change, ctx):
    kind = row["kinds"].get(change.kind)
    if kind == BY_CATEGORY:
        cats = ctx.get("categories") or ()
        kind = row.get("by_category", {}).get(cats[0]) if cats else None
    return kind


def switched(judge, change, ctx):
    """1.2.0 A3: the policy.disclosure kind a ③ rule switch in effect (ctx["switches"]) discloses this change of
    `judge` as — the table's `switched.<switch>.<judge>.kinds[change.kind]` when every one of its `needs` holds —, or
    None (no switch in effect, or none lists it: the judge's own verdict stands). 1.2.0 B2: a kind `by-category` is
    the row's by_category value of ctx["categories"][0] (need category-config: every category of the path is one of
    by_category's); need not-fenced: ctx["fenced"] is False (fenced — absent is fenced, fail closed)."""
    rows = table()["switched"]
    for name in ctx.get("switches") or ():
        row = (rows.get(name) or {}).get(judge)
        if row and change.kind in row["kinds"] and all(_SWITCH_NEEDS[n](ctx, row) for n in row.get("needs") or ()):
            kind = _row_kind(row, change, ctx)
            if kind is not None:
                return kind
    return None


def _refused(verdict, rule, level, reason, judge, change, ctx):
    kind = switched(judge, change, ctx)
    if kind is not None:
        return Ruling(DISCLOSE, rule, LEADER_LEVEL, reason, kind)
    return Ruling(verdict, rule, level, reason, None)


def ruling(change, judge, ctx):
    """May `judge` take `change` — today's answer of that judge for one path (one removed line for gate.assertions;
    the commit's tally for gate.assertion-drop: ctx {removed, added}). The first excuse of the judge's table list
    that holds allows it (rule = the excuse); none → the judge's verdict, level 2 when a grant could have excused
    this kind of change (the judge takes grants and the change meets its needs but for the grant), else 3.
    1.2.0 A3: that verdict becomes `disclose` (level 2, needs = the disclosure kind) when `switched` lists it."""
    t = table()
    j = t["judges"][judge]
    if "threshold" in j:
        net = int(ctx.get("removed") or 0) - int(ctx.get("added") or 0)
        if net >= j["threshold"]:
            return _refused(j["verdict"], f"allowance.{judge}", LEADER_LEVEL, f"assertion net drop ~{net}", judge,
                            change, ctx)
        return _allow("allowance.under-threshold")
    for name in j["excuses"]:
        if _excuse(name, j, change, ctx):
            return _allow(_EXCUSE_RULES[name])
    could = bool(j.get("grant")) and _needs_met(j.get("grant_needs") or (), change, ctx)
    return _refused(j["verdict"], f"allowance.{judge}", LEADER_LEVEL if could else HUMAN_LEVEL,
                    f"{change.path}: {change.kind}", judge, change, ctx)


# --- explain (1.2.0 A4) ------------------------------------------------------------------------------------------

EXPLAIN_TOKEN = re.compile(r"\{\{allowance:([a-z0-9][a-z0-9.-]*)\}\}")
"""Where a task, frame or role file says what this allowance lets through: `{{allowance:<rule>}}` (explain)."""


def _ticks(names):
    return " / ".join(f"`{n}`" for n in names)


def switch_kinds(switch):
    """1.2.0 B2: the policy.disclosure kinds table.switched.<switch> lists, in table order (a by-category row: its
    by_category values) — [] for a switch the table has no row of."""
    kinds = []
    for judge, row in table()["switched"].get(switch, {}).items():
        if judge.startswith("_"):
            continue
        for k in row["kinds"].values():
            for kk in row.get("by_category", {}).values() if k == BY_CATEGORY else (k,):
                if kk not in kinds:
                    kinds.append(kk)
    return kinds


def explain_values(switches=()):
    """The placeholders of the explain texts, from the table (see the `explain` section's _about); with `switches` (the
    ③ rule switches whose on-text is filled — a name or several) also <switch>_kinds for each (the switch's name with
    _ for -: allow_test_change_kinds) — switch_kinds as a text."""
    t = table()
    leader = t["seats"][LEADER]
    situations = t["explain"]["situations"]
    facts = {"stage": max(t["from_stage"], 2), "seat": LEADER, "mode": codes.RunMode.ATTENDED.value}
    done_gate = judgment.answers(situations["done_gate_answers"], facts)
    out = {"leader_answers": _ticks(leader["answers"]),
           "done_gate_answers": _ticks([a for a in leader["answers"] if a in done_gate]),
           "before_developer": _ticks(leader["before_developer"][situations["before_developer"]]),
           "from_stage": str(t["from_stage"])}
    for name in (switches,) if isinstance(switches, str) else switches or ():
        out[name.replace("-", "_") + "_kinds"] = ", ".join(f"`{k}`" for k in switch_kinds(name))
    return out


def _on_text(off, row):
    """An `on` row applied to the off template: each [old, new] of `edits` (old exactly once — else ValueError: the
    off text moved under the row; 1.2.0 B2: or under an earlier switch's row), then `append`."""
    text = off
    for old, new in row.get("edits") or ():
        if text.count(old) != 1:
            raise ValueError(f"explain: the on-row edit {old[:60]!r} is not once in the off text")
        text = text.replace(old, new)
    return text + (row.get("append") or "")


def explain(rule, ctx=None):
    """The instruction sentence of `rule` (a key of the table's explain.rules), its placeholders filled
    (explain_values). ValueError for an unknown rule (fail closed: a file naming a rule the table lacks).

    1.2.0 A4: ctx["switches"] — the ③ rule switches in effect (features.enabled; the caller passes the names, as
    for `switched`): an `on` row of the rule gives the text (_on_text); none → `off`, the sentence of before. 1.2.0
    B2: every switch in effect with an `on` row applies, one after the other in the order of the rule's `on` rows
    (the order of ctx["switches"] does not matter).
    1.5.6 G5 (E23): ctx["stage"] below the table's from_stage — the rule's `below_from_stage` edits after the switch
    rows (_below_text): no allowance exists there, so no sentence tells the leader to give or recommend one."""
    rows = table()["explain"]["rules"]
    if rule not in rows:
        raise ValueError(f"no explain text for allowance rule {rule!r}")
    row = rows[rule]
    names = set((ctx or {}).get("switches") or ())
    text, used = row["off"], []
    for name, on in (row.get("on") or {}).items():
        if name in names:
            text = _on_text(text, on)
            used.append(name)
    stage = (ctx or {}).get("stage")
    if stage is not None and stage < table()["from_stage"] and row.get("below_from_stage"):
        text = _below_text(text, row["below_from_stage"])
    return text.format_map(explain_values(tuple(used)))


def _below_text(text, row):
    """1.5.6 G5 (E23): the `below_from_stage` edits — each old at most once (a switch row may have rewritten it:
    then it is absent and its edit is skipped; twice is a ValueError — fail closed)."""
    for old, new in row.get("edits") or ():
        n = text.count(old)
        if n > 1:
            raise ValueError(f"explain: the below-from-stage edit {old[:60]!r} is more than once in the text")
        if n:
            text = text.replace(old, new)
    return text


def expand(text, ctx=None):
    """`text` with every {{allowance:<rule>}} token replaced by explain(rule, ctx) — ctx "switches" and, 1.5.6 G5,
    "stage" (a leader text of an Issue below from_stage); a text without one is returned as it is."""
    if "{{allowance:" not in text:
        return text
    return EXPLAIN_TOKEN.sub(lambda m: explain(m.group(1), ctx), text)
