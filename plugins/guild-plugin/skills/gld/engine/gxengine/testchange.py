"""E9-2: base verification files a HUMAN allows an Issue to modify (stage-4 scope §2.10 H21, VB5).

The driver (resume --allow-test-change) calls `apply` under the lock BEFORE the rerun answer is applied;
the runner gets `allowed(state)`. Stage >= 4 only. Until 1.1.2 the leader had no way to give one (no field in any
answer schema — TT4); see 1.1.3 below.

1.0.4 (audit C, word_app #1946): a human decides the allowance when the need is known, not only after a work
step stopped on it — also with `--answer plan` at a plan-gate that waits for a human (checked against the
procedure that plan makes) and with `--answer replan` at a blocked / on-fail-exceeded stop. Before, a human who
wrote the allowed files into the note of a plan or replan answer had no way to register them, and the work step
stopped twice more on the same files.

An allowance is one exact path and one thing: the CONTENT of that base file may change. Deleting it,
renaming it, changing its type or mode stays a violation (runner.frozen_violations), and everything else
that looks at a test change (test-change-review) still does. verify-gate runs the commit gate over base..HEAD and,
from 1.1.5 (jli #283), gets the allowance like the role sessions' hook (below).

1.1.3 (jli #274, human decision 2026-12-01): THE LEADER may give one too — `allow_test_changes` in its answer at
a plan-gate, a done-gate, a blocked or an on-fail-exceeded stop (codes.TEST_CHANGE_SITUATIONS, stage 4) — only
when it holds mechanically: `moved` (every assertion line the base file lost on the branch has an added copy in
another test file — the commit gate's own rule, asked with `gate_precommit.py --test-removals`, see
test_removals) or `issue-requires` (`ac` is an acceptance criterion of the analysis — the id is checked, its
meaning cannot be). Same function, `who=leader`; the entry records `by`, `basis`, `ac` and `reason`. And every
allowance, a human's or the leader's, now reaches the repository's commit gate for that Issue only: the role
sessions of the Issue get `GLD_ALLOWED_TEST_CHANGES` = allowed(state) (render.render_env), and the gate lets
assertion removals in exactly those paths through — never a file deletion, a skip, or anything else. #274: a
move into another file was refused per file by the gate, the human allowance never reached the gate, and the
leader recommended a permanent dismissed.md entry instead.

1.1.6 (path audit F3 / F4 / F7, one rule for every judge of the Issue): a HUMAN's allowance is at least the leader's —
no verification-frozen run is needed (the commit gate and the safety-net checks freeze base tests in every template),
a path the commit gate lists as a test that lost assertions is allowed like one under a verification rule, it goes
with a done-gate `rerun` too, and the safety-net checks count it (removal_allowances). The LEADER's `issue-requires`
covers any verification file of the base (golden, runner, CI, comparison config — an acceptance criterion requires
the change), `moved` stays for test files. A base file DELETED on the branch is refused for either seat at once:
an allowance is a content change; deleting a base test file has no allowance kind before 1.2.0.

1.5.8 A (features.test-change-reuse, off by default): a person's allowance is gone after `/gld rollback` (the state is
archived with the records folder) and the new run stopped on the same files again. With the switch on, a person's
allowance logs the base blob of each file (BASE_BLOBS); before a verification-frozen run of a later run of the same Issue
the engine (driver._reuse_test_changes) takes those allowances again (`reuse`) when every file the check would fail on
is one the person allowed, with the same base blob — the same files or fewer. A new file, a change that is no content
change, another base version or a condition apply would refuse → nothing is reused, the stop of before.
"""

import hashlib
import json
import os
import subprocess
import sys

from . import codes, gitops
from .policy import allowance, ownership
from .policy import paths as policypaths


class Refused(ValueError):
    """The allowance is refused; state.json and the log are unchanged (TT3). The driver reports it as a refused answer."""


STOPS = (codes.StopReason.BLOCKED.value, codes.StopReason.ON_FAIL_EXCEEDED.value)
ANSWERS = {codes.LeaderAnswer.RERUN.value: STOPS + (codes.StopReason.DONE_GATE.value,),
           codes.LeaderAnswer.REPLAN.value: STOPS,
           codes.LeaderAnswer.PLAN.value: (codes.StopReason.PLAN_GATE.value,)}
"""The human answers an allowance may go with → the stops (at needs_human) each may answer. rerun names the work
step (--step); plan and replan name none (the allowance is for the work steps of the procedure). 1.1.6 (F4): a
done-gate rerun too — the leader may give one there, so the human may."""
FROZEN = codes.PluginCommand.VERIFICATION_FROZEN.value
GATE_REL = os.path.join("skills", "gld", "gates", "gate_precommit.py")
GATE_TIMEOUT_S = 120
REASON_MAX = 300
"""A leader's `reason` is kept in the state (and shown in the PR body) up to this many characters."""


def _path_problem(path):
    """policy.paths.plain with the --allow-test-change label (1.2.0 B1: plain is the one definition)."""
    problem = policypaths.plain(path)
    if problem is None:
        return None
    return f"--allow-test-change: {problem}" if problem == "an empty path" else f"--allow-test-change {problem}"


def args_problem(answer, step, paths, note):
    """Why these resume arguments cannot be an allowance, or None — pure, checked before detaching.

    answer must be `rerun` with a step, or `plan` / `replan` without one; every path a plain relative path (no
    glob character, not empty, no duplicate), the note not empty."""
    if answer not in ANSWERS:
        return "--allow-test-change goes with --answer rerun, plan or replan only"
    if answer == codes.LeaderAnswer.RERUN.value and not step:
        return "--allow-test-change needs --step (the work step that may change the file)"
    if answer != codes.LeaderAnswer.RERUN.value and step:
        return f"--allow-test-change with --answer {answer} takes no --step (it is for the procedure's work steps)"
    if not isinstance(note, str) or not note.strip():
        return "--allow-test-change needs --note-file (why a human allows it)"
    if not paths:
        return "--allow-test-change names no file"
    for p in paths:
        problem = _path_problem(p)
        if problem:
            return problem
    if len(set(paths)) != len(paths):
        return "--allow-test-change names the same file twice"
    return None


def leader_problem(answer, grants):
    """Why a leader's `allow_test_changes` cannot be an allowance, or None — pure (leader.check_answer checks the
    same before; this is the engine side again, fail-closed): an answer of codes.TEST_CHANGE_ANSWERS, at least one
    entry, each a plain relative path once, a TestChangeBasis, `ac` an integer exactly for issue-requires, a reason."""
    if answer not in codes.TEST_CHANGE_ANSWERS:
        return f"allow_test_changes goes with {' / '.join(codes.TEST_CHANGE_ANSWERS)} only, not {answer!r}"
    if not grants or not isinstance(grants, list):
        return "allow_test_changes names no file"
    seen = set()
    for g in grants:
        if not isinstance(g, dict):
            return f"allow_test_changes: not an entry {g!r}"
        p = g.get("path")
        problem = _path_problem(p)
        if problem:
            return problem.replace("--allow-test-change", "allow_test_changes")
        if p in seen:
            return f"allow_test_changes names {p!r} twice"
        seen.add(p)
        if g.get("basis") not in codes.TestChangeBasis.values():
            return f"{p}: basis {g.get('basis')!r} is not one of {codes.TestChangeBasis.values()}"
        ac = g.get("ac")
        need_ac = g["basis"] == codes.TestChangeBasis.ISSUE_REQUIRES.value
        if need_ac != (ac is not None) or (ac is not None and (isinstance(ac, bool) or not isinstance(ac, int))):
            return f"{p}: ac is an acceptance-criterion id exactly when the basis is issue-requires"
        if not isinstance(g.get("reason"), str) or not g["reason"].strip():
            return f"{p}: the reason is blank"
    return None


def test_removals(ctx, plugin_root):
    """{base path: {"path", "from", "deleted", "removed", "unmoved"}} — the base test files that lost assertion
    lines on the branch (ctx.base_sha..HEAD), from the commit gate's own `--test-removals` mode, run from the plugin
    install path in the Issue worktree with the engine's pinned git environment. Refused when the gate gives no
    answer (missing, crashed, not judged, unexpected output) — never read as "nothing removed" (fail-closed)."""
    script = os.path.join(plugin_root or "", GATE_REL)
    if not plugin_root or not os.path.isabs(plugin_root) or not os.path.isfile(script):
        raise Refused(f"the commit gate is not at {script} — a move cannot be verified")
    try:
        p = subprocess.run([sys.executable, "-I", "-B", script, "--test-removals", "--base", ctx.base_sha],
                           cwd=ctx.work_tree, env=ctx.env(), stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=GATE_TIMEOUT_S)
        got = json.loads(p.stdout.decode("utf-8", "surrogateescape")) if p.returncode == 0 else None
        files = got.get("files") if isinstance(got, dict) and got.get("base") == ctx.base_sha else None
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        raise Refused(f"the commit gate could not say which test lines moved: {e}") from None
    if not isinstance(files, list):
        raise Refused(f"the commit gate could not say which test lines moved (rc={p.returncode}): "
                      f"{p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return {f["from"]: f for f in files if isinstance(f, dict) and isinstance(f.get("from"), str)}


def _leader_basis_problem(grant, removals, acs):
    """Why one checked leader entry does not hold on the branch (moved: the gate's answer; issue-requires: `acs`)."""
    p = grant["path"]
    if grant["basis"] == codes.TestChangeBasis.MOVED.value:
        r = (removals or {}).get(p)
        if r is None or not r.get("removed"):
            return (f"{p}: no assertion line of it was removed on the branch (base..HEAD) — nothing to verify as "
                    "moved (a move the role commits passes the commit gate by itself)")
        if r.get("unmoved"):
            return (f"{p}: {r['unmoved']} of the {r['removed']} assertion line(s) it lost are in no other test file "
                    "of the branch — not a move; a real deletion is a human's (escalate)")
        return None
    if grant["ac"] not in set(acs or ()):
        return f"{p}: acceptance criterion #{grant['ac']} is not in the analysis"
    return None


def apply(state, paths, note, *, step, procedure, config, ctx, owned, now, answer=codes.LeaderAnswer.RERUN.value,
          who=codes.Actor.HUMAN.value, grants=None, removals=None, acs=None, switches=(), record_base=False):
    """Add `paths` to state["allowed_test_changes"] and return [log (event, fields)]; Refused otherwise.

    Conditions (all): the stop waits for a human and is one `answer` answers (ANSWERS: rerun — `blocked`,
    `on-fail-exceeded` or `done-gate`, replan — `blocked` or `on-fail-exceeded`, plan — `plan-gate`); `step` is a work
    step (plan / replan: no step, the procedure has a work step — for `plan` the procedure the plan makes); every path
    is a regular file of the recorded base (ctx.base_sha) that HEAD still holds (F7: a deletion is no content change),
    under a `verification` rule of `config` or listed by the commit gate's --test-removals (`removals`, 1.1.6 F4), and
    in no step's files (`owned` = results.owned_files for the work steps, output globs for the others — a safety-net
    file can never be allowed, E10). The state changes only when every path passes. A path allowed before keeps its
    first entry. 1.1.6 (F4): no verification-frozen run is needed any more.

    1.1.3 — `who=leader`: `grants` = the leader's checked `allow_test_changes` entries (`paths` = their paths, `note`
    = the answer's note), at the leader's own call (the driver offers the field only in
    codes.TEST_CHANGE_SITUATIONS, so no needs_human stop is required). Per path: `moved` — a test of the base
    (verification category `test`, or a file the gate's --test-removals lists); `issue-requires` — 1.1.6 (F3) any
    verification file of the base (golden, runner, CI, comparison config too) or a file the gate lists; and the basis
    must hold: `removals` = test_removals(ctx, plugin_root) for `moved`, `acs` = the analysis' AC ids for
    `issue-requires`. 1.2.0 C1: `switches` = the ③ rule switches in effect — with allow-foreign-file a file a step owns
    is no refusal (E10 lifted: the developer may change it, disclosed as other-role-file). 1.5.8 A: `record_base` (a
    person's allowance with features.test-change-reuse in effect) — the log line's data also carries BASE_BLOBS."""
    leader = who == codes.Actor.LEADER.value
    if leader:
        problem = leader_problem(answer, grants)
        if problem is None and sorted(paths) != sorted(g["path"] for g in grants):
            problem = "allow_test_changes: the paths are not the entries' paths"
    else:
        problem = args_problem(answer, step, paths, note)
    if problem:
        raise Refused(problem)
    stop = state.get("stop") or {}
    if not leader and (stop.get("status") != codes.StepStatus.NEEDS_HUMAN.value
                       or stop.get("reason") not in ANSWERS[answer]):
        raise Refused(f"--allow-test-change with --answer {answer} answers a {' or '.join(ANSWERS[answer])} stop "
                      "that waits for a human")
    if step is None:
        if not any(s.role_class == codes.RoleClass.WORK.value for s in procedure.steps):
            raise Refused("the procedure has no work step — no step would change the file")
    else:
        try:
            target = procedure.step(step)
        except KeyError:
            raise Refused(f"no step {step!r} in the procedure") from None
        if target.role_class != codes.RoleClass.WORK.value:
            raise Refused(f"{step!r} is not a work step — only a developer step changes files")
    by_path = {g["path"]: g for g in grants or ()} if leader else {}
    moved = {p for p, g in by_path.items() if g["basis"] == codes.TestChangeBasis.MOVED.value}
    base_blobs = _checked_paths(paths, ctx=ctx, config=config, procedure=procedure, owned=owned, removals=removals,
                                switches=switches, moved=moved)
    for g in grants or () if leader else ():
        problem = _leader_basis_problem(g, removals, acs)
        if problem:
            raise Refused(problem)
    have = list(state.get("allowed_test_changes") or [])
    known = {x["path"] for x in have}
    digest = hashlib.sha256(note.encode("utf-8", "surrogatepass")).hexdigest()
    if leader:
        rows = [{"path": p, "at": now, "note_sha256": hashlib.sha256(
                    by_path[p]["reason"].encode("utf-8", "surrogatepass")).hexdigest(),
                 "by": codes.Actor.LEADER.value, "basis": by_path[p]["basis"], "ac": by_path[p]["ac"],
                 "reason": by_path[p]["reason"].strip()[:REASON_MAX]} for p in paths if p not in known]
    else:
        rows = [{"path": p, "at": now, "note_sha256": digest} for p in paths if p not in known]
    state["allowed_test_changes"] = have + rows
    data = {"paths": sorted(paths), "note_sha256": digest,
            **({"answer": answer} if answer != codes.LeaderAnswer.RERUN.value else {})}
    if leader:
        data["grants"] = [{"path": g["path"], "basis": g["basis"], "ac": g["ac"]} for g in grants]
    elif record_base:                                   # 1.5.8 A: features.test-change-reuse — what the person allowed
        data[BASE_BLOBS] = {p: base_blobs[p] for p in sorted(paths)}
    return [(codes.LogEvent.TEST_CHANGE_ALLOWED.value,
             {"who": codes.Actor.LEADER.value if leader else codes.Actor.HUMAN.value, "step": step or stop.get("step"),
              "data": data})]


SWITCH = "test-change-reuse"
"""1.5.8 A: the switch (features.KNOWN) that reuses a person's allowance after a rollback."""
BASE_BLOBS = "base_blobs"
"""1.5.8 A (features.test-change-reuse): the `test-change-allowed` log line data key of a person's allowance — {path: the
blob sha of that file at the recorded base} — the version of the file the person allowed to change; a later run of the
same Issue after a rollback reuses the allowance only for a file whose base blob is still this one (reuse)."""


def _checked_paths(paths, *, ctx, config, procedure, owned, removals, switches, moved=(), same_mode=False):
    """The per-path conditions of an allowance (apply's, and reuse's again) → {path: its blob sha at the recorded base};
    Refused at the first path that fails: a regular file of the recorded base (ctx.base_sha) that HEAD still holds,
    under a `verification` rule of `config` or listed by the commit gate (`removals`) — a `moved` path (a leader's) a
    test of the base — and in no step's files (`owned`, E10; allow-foreign-file among `switches` lifts it). `same_mode`
    (reuse): HEAD holds it with the base's mode too — what an allowance covers is the content alone."""
    try:
        head = gitops.head(ctx)
    except gitops.GitError as e:
        raise Refused(f"HEAD could not be read: {e}") from e
    out = {}
    for p in paths:
        try:
            got = gitops.blob(ctx, ctx.base_sha, p)
            at_head = gitops.blob(ctx, head, p)
        except gitops.GitError as e:
            raise Refused(f"{p}: the recorded base could not be read: {e}") from e
        if got is None or got[2] is None or not gitops.is_regular_mode(got[0]):
            raise Refused(f"{p}: not a regular file of the recorded base {ctx.base_sha[:12]} "
                          "(a new test file needs no allowance)")
        if at_head is None:
            raise Refused(f"{p}: deleted on the branch — an allowance lets the content of a base file change, never "
                          "delete it (deleting a base test file has no allowance before 1.2.0: keep the file with what "
                          "remains, or escalate)")
        if same_mode and at_head[0] != got[0]:
            raise Refused(f"{p}: its mode changed on the branch ({got[0]} → {at_head[0]}) — an allowance covers the "
                          "content alone")
        listed = p in (removals or {})
        kind = policypaths.classify(p, config)                       # 1.2.0 B1: the one path definition
        if p in moved:
            if not kind.base_test and not listed:
                raise Refused(f"{p}: not a test of the base (no verification rule of category test, and the commit "
                              "gate lists no assertion it lost) — `moved` is for test files")
        elif not kind.verification and not listed:
            raise Refused(f"{p}: under no verification rule of the repository settings, and the commit gate lists no "
                          "assertion it lost — nothing freezes it")
        owner = ownership.owner(p, {"procedure": procedure, "owned": owned})
        if owner is not None and ownership.FOREIGN_FILE not in switches:                      # 1.2.0 C1
            raise Refused(f"{p}: owned by step {owner!r} — such a file (a safety net) can never be allowed (E10)")
        out[p] = got[1]
    return out


def reuse(state, decided, *, procedure, config, ctx, owned, now, removals=None, switches=()):
    """1.5.8 A (features.test-change-reuse): a person's allowances from a rolled-back run of this Issue, taken again by
    the engine — `decided` = {path: {"blob", "records", "at", "note_sha256"}} (driver._rolled_back_test_changes, only the
    paths the check needs now). Each path passes apply's conditions again (_checked_paths) and its blob at the recorded
    base is the one the person allowed (`blob` — another version of the file is another decision: Refused). All or
    nothing: the state changes only when every path passes. A path allowed in this run already keeps its entry. The new
    entries are a person's (no `by`) with `reused` {records, at}. Returns the new entries."""
    paths = sorted(decided)
    if not paths:
        raise Refused("no allowance to reuse")
    base = _checked_paths(paths, ctx=ctx, config=config, procedure=procedure, owned=owned, removals=removals,
                          switches=switches, same_mode=True)
    for p in paths:
        if base[p] != decided[p].get("blob"):
            raise Refused(f"{p}: the recorded base holds another version of it than the one the person allowed "
                          f"({str(decided[p].get('blob'))[:12]} then, {base[p][:12]} now)")
    have = list(state.get("allowed_test_changes") or [])
    known = {x["path"] for x in have}
    rows = [{"path": p, "at": now, "note_sha256": decided[p]["note_sha256"],
             "reused": {"records": decided[p]["records"], "at": decided[p]["at"]}} for p in paths if p not in known]
    state["allowed_test_changes"] = have + rows
    return rows


def reused(state):
    """1.5.8 A: {path: {"records", "at"}} of the entries reuse made (the PR body says whose decision they carry)."""
    return {x["path"]: dict(x["reused"]) for x in (state or {}).get("allowed_test_changes") or ()
            if isinstance(x, dict) and isinstance(x.get("reused"), dict)}


def allowed(state):
    """The allowed paths (sorted) of a state — runner.run_step `allowed_test_changes`, prbody stage4, and (1.1.3)
    the role sessions' GLD_ALLOWED_TEST_CHANGES (driver.render_paths). 1.2.0 A1: policy.allowance answers it."""
    return allowance.allowed(allowance.grants(state))


def leader_grants(state):
    """1.1.3: the entries the leader gave ({path, basis, ac, reason}) — prbody stage4 `test_change_grants`. 1.2.0 A1:
    policy.allowance answers it."""
    return allowance.leader_grants(allowance.grants(state))


def allowances(state):
    """1.1.5 (jli #283): every applied allowance of the Issue as the judge / review sessions see it (brief
    `test_change_allowances`, instructions.allowances_section) — [{path, by, basis, ac, reason}] in state order; a
    human's entry has by human and basis / ac / reason null (its note is in leader-decision.md). 1.2.0 A1:
    policy.allowance answers it."""
    return allowance.allowances(allowance.grants(state))


def removal_allowances(state, removals):
    """1.1.4 (jli #274): the paths of THIS Issue's allowances (each verified by apply when it was given) that the path
    checks of a safety net — safety-net-proof `net-scope`, no-production-change — may leave out, sorted. Leader
    `issue-requires`: always; `moved`: only while it is still a move — `removals` = test_removals at the HEAD the check
    judges ({} = the gate gave no verdict = none of them). 1.1.6 (F4): a human's allowance always (a human decision
    covers what a leader's covers). The check itself still asks gitops.removed_only (a removal — import lines aside —
    nothing added) for each path. 1.2.0 A1: policy.allowance.held answers it (the table's `held` per seat / basis)."""
    return allowance.held(allowance.grants(state), removals)
