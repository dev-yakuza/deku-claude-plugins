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
"""

import hashlib
import json
import os
import subprocess
import sys

from . import codes, gitops, globs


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
    if not isinstance(path, str) or not path:
        return "--allow-test-change: an empty path"
    if globs.is_glob(path):
        return f"--allow-test-change {path!r}: one exact file, not a glob or a folder"
    if "\\" in path or any(ord(c) < 32 or ord(c) == 127 for c in path):
        return f"--allow-test-change {path!r}: not a plain path"
    if path.startswith("/") or any(seg in ("", ".", "..") for seg in path.split("/")):
        return f"--allow-test-change {path!r}: must be a plain path relative to the repository root"
    return None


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
        p = subprocess.run([sys.executable, "-I", script, "--test-removals", "--base", ctx.base_sha],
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
          who=codes.Actor.HUMAN.value, grants=None, removals=None, acs=None):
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
    `issue-requires`."""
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
    try:
        head = gitops.head(ctx)
    except gitops.GitError as e:
        raise Refused(f"HEAD could not be read: {e}") from e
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
        listed = p in (removals or {})
        if leader and by_path[p]["basis"] == codes.TestChangeBasis.MOVED.value:
            if config.verification_category(p) != codes.VerificationCategory.TEST.value and not listed:
                raise Refused(f"{p}: not a test of the base (no verification rule of category test, and the commit "
                              "gate lists no assertion it lost) — `moved` is for test files")
        elif not config.matches(codes.PathRuleKind.VERIFICATION.value, p) and not listed:
            raise Refused(f"{p}: under no verification rule of the repository settings, and the commit gate lists no "
                          "assertion it lost — nothing freezes it")
        owner = procedure.owner_of(p, owned)
        if owner is not None:
            raise Refused(f"{p}: owned by step {owner!r} — such a file (a safety net) can never be allowed (E10)")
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
    return [(codes.LogEvent.TEST_CHANGE_ALLOWED.value,
             {"who": codes.Actor.LEADER.value if leader else codes.Actor.HUMAN.value, "step": step or stop.get("step"),
              "data": data})]


def allowed(state):
    """The allowed paths (sorted) of a state — runner.run_step `allowed_test_changes`, prbody stage4, and (1.1.3)
    the role sessions' GLD_ALLOWED_TEST_CHANGES (driver.render_paths)."""
    return sorted({x["path"] for x in state.get("allowed_test_changes") or []})


def leader_grants(state):
    """1.1.3: the entries the leader gave ({path, basis, ac, reason}) — prbody stage4 `test_change_grants`."""
    return [{"path": x["path"], "basis": x.get("basis"), "ac": x.get("ac"), "reason": x.get("reason") or ""}
            for x in state.get("allowed_test_changes") or () if x.get("by") == codes.Actor.LEADER.value]


def allowances(state):
    """1.1.5 (jli #283): every applied allowance of the Issue as the judge / review sessions see it (brief
    `test_change_allowances`, instructions.allowances_section) — [{path, by, basis, ac, reason}] in state order; a
    human's entry has by human and basis / ac / reason null (its note is in leader-decision.md)."""
    out = []
    for x in state.get("allowed_test_changes") or ():
        leader = x.get("by") == codes.Actor.LEADER.value
        out.append({"path": x["path"], "by": codes.Actor.LEADER.value if leader else codes.Actor.HUMAN.value,
                    "basis": x.get("basis") if leader else None, "ac": x.get("ac") if leader else None,
                    "reason": (x.get("reason") or None) if leader else None})
    return out


def removal_allowances(state, removals):
    """1.1.4 (jli #274): the paths of THIS Issue's allowances (each verified by apply when it was given) that the path
    checks of a safety net — safety-net-proof `net-scope`, no-production-change — may leave out, sorted. Leader
    `issue-requires`: always; `moved`: only while it is still a move — `removals` = test_removals at the HEAD the check
    judges ({} = the gate gave no verdict = none of them). 1.1.6 (F4): a human's allowance always (a human decision
    covers what a leader's covers). The check itself still asks gitops.removed_only (a removal — import lines aside —
    nothing added) for each path."""
    out = {x["path"] for x in state.get("allowed_test_changes") or () if x.get("by") != codes.Actor.LEADER.value}
    for g in leader_grants(state):
        if g["basis"] == codes.TestChangeBasis.MOVED.value:
            r = (removals or {}).get(g["path"])
            if not r or not r.get("removed") or r.get("unmoved"):
                continue
        elif g["basis"] != codes.TestChangeBasis.ISSUE_REQUIRES.value:
            continue
        out.add(g["path"])
    return sorted(out)
