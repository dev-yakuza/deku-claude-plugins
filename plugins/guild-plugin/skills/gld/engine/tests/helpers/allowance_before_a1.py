"""1.2.0 A1: the test-change allowance judges as they were before A1 replaced them with policy.allowance calls — kept
verbatim (only renamed) as the reference test_policy_allowance's equivalence matrices compare the new call paths with.
Not engine code: nothing but tests imports it.

  here                          was
  allowed                       testchange.allowed
  leader_grants                 testchange.leader_grants
  allowances                    testchange.allowances
  removal_allowances            testchange.removal_allowances
  REMOVAL_CHECKS                driver.REMOVAL_CHECKS
  test_removal_allowances       driver._test_removal_allowances (its testchange calls → the copies above)
  test_moves_allowed            leader._test_moves `row["allowed"]` (the same)
"""

from gxengine import codes
from gxengine import testchange as testchangemod


def allowed(state):
    return sorted({x["path"] for x in state.get("allowed_test_changes") or []})


def leader_grants(state):
    return [{"path": x["path"], "basis": x.get("basis"), "ac": x.get("ac"), "reason": x.get("reason") or ""}
            for x in state.get("allowed_test_changes") or () if x.get("by") == codes.Actor.LEADER.value]


def allowances(state):
    out = []
    for x in state.get("allowed_test_changes") or ():
        leader = x.get("by") == codes.Actor.LEADER.value
        out.append({"path": x["path"], "by": codes.Actor.LEADER.value if leader else codes.Actor.HUMAN.value,
                    "basis": x.get("basis") if leader else None, "ac": x.get("ac") if leader else None,
                    "reason": (x.get("reason") or None) if leader else None})
    return out


def removal_allowances(state, removals):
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


REMOVAL_CHECKS = (codes.PluginCommand.SAFETY_NET_PROOF.value, codes.PluginCommand.NO_PRODUCTION_CHANGE.value)


def test_removal_allowances(env):
    if not env.state.get("allowed_test_changes"):
        return ()
    grants = leader_grants(env.state)
    removals = {}
    if any(g["basis"] == codes.TestChangeBasis.MOVED.value for g in grants):
        try:
            removals = env.units.testchange.test_removals(env.ctx, env.plugin_root)
        except testchangemod.Refused:
            removals = {}
    return tuple(removal_allowances(env.state, removals))


def test_moves_allowed(state, removals, path, detail):
    """`allowed` of one leader._test_moves row (removals: the gate's answer, {} when it gave none)."""
    allowed_ = set(allowed(state or {}))
    excused = set(removal_allowances(state or {}, removals))
    return path in (allowed_ if detail == codes.CheckFailedReason.VERIFICATION_CHANGED.value else excused)
