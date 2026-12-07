"""1.2.0 P-c: policy.ownership — whose file is this path, may this step change it (design target-design §4.2
`ownership.*`, migration-plan ③-c, plan-e-3 §2.2 ③-c).

Same-behaviour stage. Ownership is looked up today in three places; this module answers the same questions **as they
are answered now**, from one table (data/policy/ownership.json) — it adds no rule and settles no disagreement between
them. 1.2.0 C1: the three places call it — Procedure.owner_of / file_owned_steps are gone (a core module may not
import policy: testchange, the driver and statemachine.reverify's `judge_owned` ask `owner`), results.owner_step /
owned_files / _ownership / judge_writes_outside keep only their git side. The judges it repeats:

  function               the question                                today's judges it repeats
  owner(path, ctx)       which step owns this path (first in         procedure.Procedure.owner_of, results.owner_step
                         procedure order), or None                   — the same answer today (lookup `owner`); asked by
                                                                     testchange.apply (owned refusal, E10),
                                                                     driver._disclosure_owners (other-role-file),
                                                                     results.block_target / run_failure_owner (I3),
                                                                     statemachine reverify and driver review reuse
                                                                     (judge_owned, without `owned`)
  claimants(step, path,  the other steps whose outputs claim this    results._ownership's candidate sets (lookup
            ctx)         path for the foreign-output check, in       `foreign-output`): () when the step's own outputs
                         procedure order                             cover the path
  may_write(step, path,  may this step change this path              results.add_boundary_facts + judge_role:
            ctx)                                                     judge_writes_outside (security stop, first), then
                                                                     the ownership fact (foreign-output, rule 7)
  file_owned(ctx)        the steps that own the files they really    procedure.Procedure.file_owned_steps, the steps
                         changed instead of their output globs       results.owned_files reads (stage 3, K2)

`ctx` (a dict):

  procedure   the Procedure (anything with `.steps`; a step has `.id`, `.kind`, `.outputs`, `.role_class`,
              `.is_judge`) — required
  owned       results.owned_files — {file-owned step id: {path: blob, None = gone}}: such a step owns exactly
              these paths, every other step its output globs. None / absent = every step by its globs (stage 1-2,
              and the askers that pass none)
  recorded    {step id: the paths its latest done attempt recorded as existing outputs with a blob}
              (results.owner_facts → facts `outputs`) — the foreign-output lookup reads them, owner() does not (table)

The two lookups differ today (table `lookups`): `owner` matches globs case-sensitively, reads no recorded outputs, and a
step named in `owned` owns its `owned` paths even with no outputs; `foreign-output` folds case (globs P3-A), adds the
recorded paths, skips a step without outputs, and lets a step change a path its own outputs cover (folded) whoever else
claims it. test_policy_ownership.Disagreements pins where that gives two answers for one path.

`may_write` answers `Ruling(verdict, rule, level, reason, needs)` (target-design §4.1): "allow" (rule None, level 0);
"refuse" with rule ownership.judge-outside — a judge step changed a path outside its outputs (exact case; a path the
glob dialect cannot express is outside): today the security-boundary stop judge-wrote-outside; "return" with rule
ownership.foreign-output — the path is another step's (the first claimant): today check-failed foreign-output, the
same step again. `level` 3: no allowance of any seat excuses either today. `needs` None — 1.2.0 C1: with the ③-c
switch allow-foreign-file in ctx["switches"] (the caller passes the switches in effect), foreign-output of a work
step is "disclose" (level 2, needs other-role-file; table `rulings.foreign-output.switched`) — `foreign_output` gives
the same for an item the ownership check found. judge-outside has no switched row: an absolute line. Order as today: the claimants are looked up first (a path the dialect cannot express raises ValueError there —
today facts.FactMissing, an infra outcome), then the judge scope, then the claimants. A step of another kind (check,
op) has no ownership fact: only the judge scope applies (to none of them today).

Pure module: no git, no files but the table, no state written. The table is read once.
"""

import json
import os
from collections import namedtuple

from .. import globs

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "ownership.json")
FORMAT = 1
OWNER, FOREIGN = "owner", "foreign-output"
ALLOW = "allow"
DISCLOSE = "disclose"
FOREIGN_FILE = "allow-foreign-file"
"""1.2.0 C1: the ③-c rule switch (features.KNOWN) — the table's `switched` rows name it."""
JUDGE_OUTSIDE = "judge-outside"
RULE_PREFIX = "ownership."
ENGINE_LEVEL = 0

Ruling = namedtuple("Ruling", "verdict rule level reason needs")

_TABLE = []


def table():
    """data/policy/ownership.json (read once)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            got = json.load(fh)
        if got.get("format") != FORMAT:
            raise ValueError(f"{TABLE_FILE}: format {got.get('format')!r}, expected {FORMAT}")
        _TABLE.append(got)
    return _TABLE[0]


def _steps(ctx):
    return ctx["procedure"].steps


def _step(ctx, step):
    if not isinstance(step, str):
        return step
    for s in _steps(ctx):
        if s.id == step:
            return s
    raise KeyError(f"no step {step!r} in the procedure")


def _claims(s, path, look, owned, recorded):
    """Does step `s` claim `path` under the lookup `look` (a table row)? None = the lookup skips the step."""
    if not s.outputs and not (look["outputless_owned"] and owned is not None and s.id in owned):
        return None
    if owned is not None and s.id in owned:
        return path in owned[s.id]
    hit = globs.match_any(s.outputs, path, fold=look["fold"]) is not None
    return hit or (look["recorded"] and path in (recorded.get(s.id) or ()))


def owner(path, ctx):
    """The step id that owns `path` — the first in procedure order — or None. ValueError for a path (or an output
    glob) the dialect cannot express, raised when a step that matches by globs is reached (as today)."""
    look = table()["lookups"][OWNER]
    owned = ctx.get("owned") or None
    recorded = ctx.get("recorded") or {}
    for s in _steps(ctx):
        if _claims(s, path, look, owned, recorded):
            return s.id
    return None


def claimants(step, path, ctx):
    """The ids of the other steps whose outputs claim `path` for the foreign-output check, in procedure order — ()
    when `step`'s own outputs cover it (folded). Every step is asked (a ValueError of any of them is raised)."""
    look = table()["lookups"][FOREIGN]
    cur = _step(ctx, step)
    owned = ctx.get("owned")
    recorded = ctx.get("recorded") or {}
    out = []
    for s in _steps(ctx):
        if s.id == cur.id:
            continue
        if _claims(s, path, look, owned, recorded):
            out.append(s.id)
    if out and cur.outputs and globs.match_any(cur.outputs, path, fold=look["fold"]) is not None:
        return ()
    return tuple(out)


def _inside(step, path):
    """judge_writes_outside's test: inside the step's outputs (case as table judge_scope; inexpressible = outside)."""
    if not step.outputs:
        return False
    try:
        return globs.match_any(step.outputs, path, fold=table()["judge_scope"]["fold"]) is not None
    except ValueError:
        return False


def _ruling(name, reason, cur=None, ctx=None):
    """The table's ruling `name`; 1.2.0 C1: the first ③ rule switch in effect (ctx["switches"]) whose `switched` row
    of that ruling holds for the step (its role class) gives that row instead — `needs` = the policy.disclosure kind
    the change is disclosed as."""
    row = table()["rulings"][name]
    for sw in (ctx or {}).get("switches") or ():
        on = (row.get("switched") or {}).get(sw)
        if on is not None and cur is not None and cur.role_class == on["role_class"]:
            return Ruling(on["verdict"], RULE_PREFIX + name, on["level"], reason, on["kind"])
    return Ruling(row["verdict"], RULE_PREFIX + name, row["level"], reason, None)


def may_write(step, path, ctx):
    """Ruling: may `step` (an id or a step) change `path` — today's answer (see the module text)."""
    cur = _step(ctx, step)
    checked = cur.kind in table()["lookups"][FOREIGN]["kinds"]
    others = claimants(cur, path, ctx) if checked else ()
    if cur.is_judge and not _inside(cur, path):
        return _ruling(JUDGE_OUTSIDE, f"{path}: outside the outputs of judge step {cur.id}")
    if others:
        return _ruling(FOREIGN, f"{path} belongs to step {others[0]}", cur, ctx)
    return Ruling(ALLOW, None, ENGINE_LEVEL, None, None)


def foreign_output(step, path, owner_step, ctx):
    """1.2.0 C1: the ruling of one item the ownership check found (results._ownership: `path` differs from what
    `owner_step` left) — may_write's ownership.foreign-output for it, without looking the claimants up again: `return`
    (level 3, today), or with allow-foreign-file in ctx["switches"] and a work step `disclose` (level 2, needs
    other-role-file: the change stays, the disclosure report shows it, R and the done-gate leader judge it)."""
    return _ruling(FOREIGN, f"{path} belongs to step {owner_step}", _step(ctx, step), ctx)


def file_owned(ctx):
    """The ids of the steps that own the files they really changed (stage 3, K2), in procedure order."""
    row = table()["file_owned"]
    return [s.id for s in _steps(ctx)
            if s.role_class == row["role_class"] and (bool(s.outputs) or not row["needs_outputs"])]
