"""1.2.0 P-c: policy.ownership gives today's answers — equivalence matrices against the ownership lookups it repeats.

Each matrix asks the old code and policy.ownership the same question with the same facts and compares the answers
(a ValueError where the old code raises one). Mismatches: 0. Where today's lookups already answer one path
differently, `Disagreements` pins it (not fixed here — C1 keeps them, ③-c decides).

1.2.0 C1: the three lookups now call policy.ownership (procedure's two moved out of the core module). "Old code" is
then two things, both asked: the lookups as they were before C1 — frozen copies below (`legacy_*`, the code of
P-c's tree (7ccf904e), unchanged) — and the call path the engine takes now (results.owner_step / owned_files /
add_boundary_facts, testchange's and the driver's owner calls go through policy.ownership.owner). A cell matches when
all of them give one answer.

  matrix          old code                                                  cells
  Owner           legacy Procedure.owner_of and results.owner_step, the     procedure × path × owned
                  call path results.owner_step
  FileOwned       legacy Procedure.file_owned_steps, the steps               procedure
                  results.owned_files reads
  Foreign         legacy results._ownership / judge_writes_outside and the  procedure × step × owned / recorded ×
                  call path add_boundary_facts (the ownership fact and      path
                  judge_writes_outside, fake trees) read as judge_role
                  does: the security stop first, then foreign-output
  TableIsRead     each value of data/policy/ownership.json changed alone     the matrices find a mismatch
                  makes a matrix fail

Procedures: every template × engine stage it exists at (tests.test_contracts_cover_templates.build), the stage-4 bug
and refactor-net templates with each catalog step a plan may add, and test_stage3_ownership's two hand-made ones plus
one with two work steps whose globs overlap (no template has such a pair today). No LLM, no network, no git.
"""

import contextlib
import copy
import itertools
import unittest
from types import SimpleNamespace
from unittest import mock

from gxengine import catalog as catmod, codes, facts as F, gitops, globs, instructions, procedure as procmod
from gxengine import results as R
from gxengine.policy import ownership as O
from tests import test_contracts_cover_templates as CT
from tests import test_stage3_ownership as S3O

BASE, HEAD = "BASE", "HEAD"
MODE = "100644"

FIXED_PATHS = (
    "lib/main.dart", "src/app.dart", "test/widget_test.dart", "test/a/deep_test.dart", "Test/widget_test.dart",
    "test/safety_net/net_test.dart", "test/safety_net/x/deep_test.dart", "TEST/SAFETY_NET/net_test.dart",
    "test/safety_net/net_safety_net_test.dart", "integration_test/flow_test.dart",
    "docs/specs/42/analysis.md", "docs/specs/42/ANALYSIS.md", "docs/specs/42/procedure.yaml", "docs/specs/42/other.md",
    "docs/specs/42/qa-report.md", "Docs/Specs/42/qa-report.md", "README.md", "old/output.md",
)
STALE = "old/output.md"
BAD_PATHS = ("", "/abs.dart", "a//b.dart", "../x.dart", "test/", "./a.dart", "a/\0b")


# --- the lookups as they were before C1 (frozen copies: P-c's tree, 7ccf904e) -----------------------------------------

def legacy_file_owned_steps(proc):
    return [s.id for s in proc.steps if s.role_class == codes.RoleClass.WORK.value and s.outputs]


def legacy_owner_of(proc, path, owned=None):
    owned = owned or {}
    for s in proc.steps:
        if s.id in owned:
            if path in owned[s.id]:
                return s.id
            continue
        for pat in s.outputs:
            if globs.match(pat, path):
                return s.id
    return None


def legacy_owner_step(procedure, path, owned=None):
    for p in procedure.steps:
        if owned is not None and p.id in owned:
            if path in owned[p.id]:
                return p.id
        elif p.outputs and globs.match_any(p.outputs, path) is not None:
            return p.id
    return None


def legacy_ownership(ctx, procedure, state, step, owner_facts, head_sha, owned=None):
    cur = procedure.step(step) if isinstance(step, str) else step
    head_sha = head_sha or gitops.head(ctx)
    algo = R._hash_algo(ctx)
    base = R._tree(ctx, ctx.base_sha)
    head = R._tree(ctx, head_sha)
    disk = F.worktree_files(ctx)
    universe = set(base) | set(head) | set(disk)
    ranges = F.human_ranges(state)
    human = F.HumanBlobs(ctx, ranges) if ranges else None
    foreign = {}
    for other in procedure.steps:
        if other.id == cur.id or not other.outputs:
            continue
        recorded = {}
        if owned is not None and other.id in owned:
            recorded = dict(owned[other.id])
            cands = set(recorded)
        else:
            for o in (owner_facts.get(other.id) or {}).get("outputs") or []:
                if o.get("exists") and o.get("blob"):
                    recorded[o["path"]] = o["blob"]
            cands = {p for p in universe if globs.match_any(other.outputs, p, fold=True)}
            cands |= {p for p in recorded}
        for p in sorted(cands):
            if cur.outputs and globs.match_any(cur.outputs, p, fold=True):
                continue
            if p in recorded:
                want = recorded[p]
            else:
                b = base.get(p)
                want = b[1] if b else None
            if human is not None:
                want = human.after(p, want)
            h = head.get(p)
            d = R._disk_entry(ctx, p, algo)
            if (h[1] if h else None) != want or (d[1] if d else None) != want or \
                    (d is not None and d[0] in ("other", R._LINK_MODE)) or (h is not None and h[0] == R._LINK_MODE):
                foreign.setdefault(p, (other.id, want))
    items = [{"path": p, "owner_step": o, "blob": b} for p, (o, b) in sorted(foreign.items())]
    return {"ok": not items, "foreign": items}


def legacy_judge_writes_outside(procedure, step, changed):
    p = procedure.step(step) if isinstance(step, str) else step
    if not p.is_judge:
        return None
    out = []
    for path in sorted(set(changed)):
        try:
            inside = globs.match_any(p.outputs, path) is not None if p.outputs else False
        except ValueError:
            inside = False
        if not inside:
            out.append(path)
    return out


def concrete(pattern):
    """A path the glob `pattern` matches (`**` → one directory or none, `*` → x)."""
    if pattern.endswith("/"):
        pattern += "**"
    segs = []
    for i, seg in enumerate(pattern.split("/")):
        if seg == "**":
            segs.append("d" if i else "")
            continue
        segs.append(seg.replace("**", "*").replace("*", "x").replace("?", "q"))
    return "/".join(s for s in segs if s) or "x"


def sample_paths(proc):
    out = list(FIXED_PATHS)
    for s in proc.steps:
        for pat in s.outputs:
            c = concrete(pat)
            for p in (c, c.upper(), c[:1].upper() + c[1:]):
                if p not in out:
                    out.append(p)
    return out


def _two_work_steps():
    raw = S3O.bug_procedure()
    raw["steps"][3]["outputs"] = ["test/**"]          # fix: a work step whose globs cover reproduce's files
    return procmod.Procedure(raw)


def procedures():
    """[(name, Procedure)] — see the module text."""
    out = []
    for name in CT.TEMPLATES:
        for stage in (1, 2, 3, codes.STAGE4):
            try:
                tpl = instructions.load_default_template(name, stage)
            except KeyError:
                continue
            out.append((f"{name}@{stage}", CT.build(instructions.load_start_procedure(stage), tpl, stage)))
    cat = catmod.load()
    for name in ("bug", "refactor-net"):
        tpl = instructions.load_default_template(name, codes.STAGE4)
        for sid in catmod.requestable_ids(cat):
            adjust = [{"op": codes.RequestOp.ADD.value, "step": sid}]
            try:
                p = CT.build(instructions.load_start_procedure(codes.STAGE4), tpl, codes.STAGE4, adjust, cat)
            except procmod.ProcedureError:
                continue
            out.append((f"{name}@4+{sid}", p))
    out.append(("hand-bug", procmod.Procedure(S3O.bug_procedure())))
    out.append(("hand-safety-net", procmod.Procedure(S3O.safety_net_procedure())))
    out.append(("hand-two-work", _two_work_steps()))
    return out


PROCS = procedures()


def _matching(step, paths):
    return [p for p in paths if F.path_matches(step.outputs, p)]


def owned_variants(proc, paths):
    """{name: owned} — None (no owned_files), the shapes owned_files gives, and two it never gives (a path outside
    the globs; a step with no outputs) so every table value is exercised."""
    work = legacy_file_owned_steps(proc)
    out = {"none": None, "empty": {w: {} for w in work}}
    first, every = {}, {}
    for w in work:
        m = _matching(proc.step(w), paths)
        first[w] = {m[0]: "o1"} if m else {}
        every[w] = dict({x: "o1" for x in m[1:]}, **({m[0]: None} if m else {}))
    out["first"], out["every"] = first, every
    out["outside-globs"] = {w: {"lib/main.dart": "o1"} for w in work}
    bare = [s.id for s in proc.steps if s.kind == codes.StepKind.ROLE.value and not s.outputs]
    out["outputless"] = dict(first, **({bare[0]: {"src/app.dart": "o1", "lib/main.dart": None}} if bare else {}))
    return out


def recorded_variants(proc, paths, owned):
    """{name: {step id: [paths]}} for the steps owned_files does not hold: none, their sample files, a stale one."""
    held = set(owned or ())
    rest = [s for s in proc.steps if s.outputs and s.id not in held]
    return {"none": {},
            "files": {s.id: _matching(s, paths)[:2] for s in rest},
            "stale": {s.id: [STALE] for s in rest}}


COMBOS = (("none", "none"), ("none", "files"), ("none", "stale"), ("empty", "none"), ("first", "none"),
          ("first", "files"), ("every", "stale"), ("outside-globs", "none"), ("outputless", "files"))


def owner_facts(recorded):
    return {sid: {"outputs": [{"path": p, "exists": True, "blob": "r:" + p} for p in ps]}
            for sid, ps in recorded.items()}


def old_boundary(proc, step, universe, attempt, owned, recorded, legacy=False):
    """results.add_boundary_facts over fake trees: every path of `universe` is on the base and differs at HEAD and on
    disk from the base, from its recorded blob and from its owned blob — so every candidate the check has for another
    step is foreign. Returns the facts (`ownership`, `judge_writes_outside`) or the exception. `legacy`: with the
    ownership check and judge scope of before C1 (legacy_ownership / legacy_judge_writes_outside)."""
    base = {p: (MODE, "b:" + p) for p in universe}
    head = {p: (MODE, "h:" + p) for p in universe}
    patches = [mock.patch.object(R, "check_control_files", lambda *a: {"ok": True}),
               mock.patch.object(R, "_tree", lambda ctx, sha: base if sha == BASE else head),
               mock.patch.object(R, "_disk_entry", lambda ctx, p, algo: head.get(p)),
               mock.patch.object(R, "_hash_algo", lambda ctx: "sha1"),
               mock.patch.object(F, "worktree_files", lambda ctx: sorted(universe)),
               mock.patch.object(F, "attempt_changes", lambda *a: list(attempt))]
    if legacy:
        patches += [mock.patch.object(R, "_ownership", legacy_ownership),
                    mock.patch.object(R, "judge_writes_outside", legacy_judge_writes_outside)]
    fx = {"end_head": HEAD, "start_head": "START", "end_tree": {"clean": True}}
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        try:
            return R.add_boundary_facts(SimpleNamespace(base_sha=BASE), proc, {}, step, fx, "PROC",
                                        owner_facts(recorded), owned)
        except F.FactMissing as e:
            return e


def _same(a, b):
    """Two old_boundary results agree: the same facts, or both a missing fact."""
    if isinstance(a, F.FactMissing) or isinstance(b, F.FactMissing):
        return isinstance(a, F.FactMissing) and isinstance(b, F.FactMissing)
    return a == b


def old_verdict(step, fx, path):
    """(verdict, rule, first owner) as judge_role reads the facts for one path: the security stop (results._security:
    judge_writes_outside) before rule 7 (ownership → foreign-output)."""
    if step.is_judge and path in (fx.get("judge_writes_outside") or ()):
        return ("refuse", "ownership.judge-outside", None)
    own = fx.get("ownership")
    for f in (own or {}).get("foreign") or ():
        if f["path"] == path:
            return ("return", "ownership.foreign-output", f["owner_step"])
    return ("allow", None, None)


def new_verdict(step, path, ctx):
    r = O.may_write(step, path, ctx)
    first = (O.claimants(step, path, ctx) or (None,))[0] if r.rule == "ownership.foreign-output" else None
    return (r.verdict, r.rule, first)


def _call(fn, *a):
    try:
        return fn(*a)
    except ValueError:
        return ValueError


# --- the matrices (each returns (cells, mismatches)) -----------------------------------------------------------------

def owner_matrix(procs=None):
    """owner() is also given recorded outputs (stale ones too): today's lookups read none, so they must not count.
    C1: the legacy lookups, the call path results.owner_step and owner() give one answer."""
    cells, bad = 0, []
    for name, proc in procs or PROCS:
        paths = sample_paths(proc) + list(BAD_PATHS)
        for oname, owned in owned_variants(proc, paths).items():
            for rname, recorded in recorded_variants(proc, paths, owned).items():
                ctx = {"procedure": proc, "owned": owned, "recorded": recorded}
                for p in paths:
                    a = _call(legacy_owner_of, proc, p, owned)
                    b = _call(legacy_owner_step, proc, p, owned)
                    c = _call(O.owner, p, ctx)
                    d = _call(R.owner_step, proc, p, owned)
                    cells += 1
                    if not (a == b == c == d):
                        bad.append((name, oname, rname, p, a, b, c, d))
    return cells, bad


def file_owned_matrix(procs=None):
    cells, bad = 0, []
    with mock.patch.object(F, "step_files", lambda paths, sid, pats: {"net": {}, "owned": []}):
        for name, proc in procs or PROCS:
            a = legacy_file_owned_steps(proc)
            b = list(R.owned_files(None, proc))
            c = O.file_owned({"procedure": proc})
            cells += 1
            if not (a == b == c):
                bad.append((name, a, b, c))
    return cells, bad


def foreign_matrix(procs=None):
    """C1: the legacy facts and the call path's facts are equal for every step, and either is read as may_write."""
    cells, bad = 0, []
    for name, proc in procs or PROCS:
        paths = sample_paths(proc)
        variants = owned_variants(proc, paths)
        for oname, rname in COMBOS:
            owned = variants[oname]
            recorded = recorded_variants(proc, paths, owned)[rname]
            ctx = {"procedure": proc, "owned": owned, "recorded": recorded}
            for step in proc.steps:
                fx = old_boundary(proc, step, paths, paths, owned, recorded, legacy=True)
                now = old_boundary(proc, step, paths, paths, owned, recorded)
                if isinstance(fx, Exception):
                    bad.append((name, oname, rname, step.id, "old raised", fx))
                    continue
                if not _same(fx, now):
                    bad.append((name, oname, rname, step.id, "call path", fx, now))
                for p in paths:
                    cells += 1
                    want = old_verdict(step, fx, p)
                    got = _call(new_verdict, step, p, ctx)
                    if got != want:
                        bad.append((name, oname, rname, step.id, p, want, got))
                for p in BAD_PATHS:          # one path the dialect cannot express: the old fact is missing
                    cells += 1
                    fx = old_boundary(proc, step, [p], [p], owned, recorded, legacy=True)
                    now = old_boundary(proc, step, [p], [p], owned, recorded)
                    if not _same(fx, now):
                        bad.append((name, oname, rname, step.id, p, "call path", fx, now))
                    want = ValueError if isinstance(fx, F.FactMissing) else old_verdict(step, fx, p)
                    got = _call(new_verdict, step, p, ctx)
                    if got != want:
                        bad.append((name, oname, rname, step.id, p, want, got))
    return cells, bad


class Table(unittest.TestCase):
    """Every value of data/policy/ownership.json is the value of the code it repeats."""

    def setUp(self):
        self.t = O.table()

    def test_values(self):
        self.assertEqual(self.t["format"], O.FORMAT)
        self.assertEqual(self.t["file_owned"]["role_class"], codes.RoleClass.WORK.value)
        self.assertEqual(self.t["lookups"][O.FOREIGN]["kinds"], [codes.StepKind.ROLE.value, codes.StepKind.RUN.value])
        self.assertEqual(set(self.t["lookups"]), {O.OWNER, O.FOREIGN})
        self.assertEqual(set(self.t["rulings"]), {O.JUDGE_OUTSIDE, O.FOREIGN})

    def test_rule_names_are_the_failure_names_of_today(self):
        """ownership.foreign-output is check-failed foreign-output; judge-outside is results._security's stop, which
        judge_role reads before the ownership fact (old_verdict's order)."""
        self.assertEqual(O.FOREIGN, codes.CheckFailedReason.FOREIGN_OUTPUT.value)
        fx = {"control_files": {"ok": True}, "judge_writes_outside": ["x.md"],
              "ownership": {"ok": False, "foreign": [{"path": "x.md", "owner_step": "a", "blob": None}]}}
        self.assertEqual(R._security(fx, True).stop, codes.StopReason.JUDGE_WROTE_OUTSIDE.value)
        self.assertIsNone(R._security(fx, False))


class Matrices(unittest.TestCase):

    def test_procedures(self):
        names = [n for n, _ in PROCS]
        self.assertEqual(len([n for n in names if "@" in n and "+" not in n]), 12)   # as test_contracts_cover_templates
        self.assertGreaterEqual(len([n for n in names if "+" in n]), 2 * len(catmod.requestable_ids(catmod.load())) - 4)

    def test_owner(self):
        cells, bad = owner_matrix()
        self.assertEqual(len(bad), 0, bad[:5])
        self.assertGreater(cells, 10000)

    def test_file_owned(self):
        cells, bad = file_owned_matrix()
        self.assertEqual(bad, [])
        self.assertEqual(cells, len(PROCS))

    def test_foreign(self):
        cells, bad = foreign_matrix()
        self.assertEqual(len(bad), 0, bad[:5])
        self.assertGreater(cells, 100000)

    def test_every_verdict_is_reached(self):
        """The matrix is not all-allow: each ruling of the table occurs."""
        seen = set()
        for name, proc in PROCS[:14]:
            paths = sample_paths(proc)
            ctx = {"procedure": proc, "owned": owned_variants(proc, paths)["first"]}
            for step, p in itertools.product(proc.steps, paths):
                seen.add(O.may_write(step, p, ctx).rule)
        self.assertEqual(seen, {None, "ownership.judge-outside", "ownership.foreign-output"})

    def test_step_by_id(self):
        proc = dict(PROCS)["bug@3"]
        ctx = {"procedure": proc}
        self.assertEqual(O.may_write("fix", "test/a_test.dart", ctx), O.may_write(proc.step("fix"), "test/a_test.dart", ctx))
        self.assertEqual(O.may_write("fix", "test/a_test.dart", ctx),
                         O.Ruling("return", "ownership.foreign-output", 3, "test/a_test.dart belongs to step reproduce",
                                  None))
        with self.assertRaises(KeyError):
            O.may_write("nope", "x", ctx)


class TableIsRead(unittest.TestCase):
    """Each value of the table changed alone makes one of the matrices fail (the module reads it, nothing is
    hard-coded beside it)."""

    EDITS = (
        ("file_owned", "role_class", "judge"),
        ("file_owned", "needs_outputs", False),
        ("lookups/owner", "fold", True),
        ("lookups/owner", "recorded", True),
        ("lookups/owner", "outputless_owned", False),
        ("lookups/foreign-output", "fold", False),
        ("lookups/foreign-output", "recorded", False),
        ("lookups/foreign-output", "outputless_owned", True),
        ("lookups/foreign-output", "kinds", ["role"]),
        ("judge_scope", "fold", True),
        ("rulings/judge-outside", "verdict", "return"),
        ("rulings/foreign-output", "verdict", "refuse"),
    )
    SMALL = ("bug@3", "refactor-net@4", "hand-bug", "hand-two-work")

    def run_with(self, where, key, value):
        t = copy.deepcopy(O.table())
        row = t
        for k in where.split("/"):
            row = row[k]
        row[key] = value
        procs = [(n, p) for n, p in PROCS if n in self.SMALL]
        with mock.patch.object(O, "_TABLE", [t]):
            return owner_matrix(procs)[1] + file_owned_matrix(procs)[1] + foreign_matrix(procs)[1]

    def test_each_edit_is_seen(self):
        for where, key, value in self.EDITS:
            with self.subTest(where=where, key=key):
                self.assertTrue(self.run_with(where, key, value), "the change was not seen")


class Disagreements(unittest.TestCase):
    """Where today's lookups already give two answers for one path. Kept as they are (C1 keeps them; ③-c decides)."""

    def setUp(self):
        self.bug = dict(PROCS)["bug@3"]

    def test_d1_case_folding(self):
        """foreign-output folds case, owner() does not: the fix step changing reproduce's `Test/widget_test.dart` is
        returned as foreign-output, but owner() says no step owns it — testchange would allow it, disclosure lists no
        other-role-file, block_target / run_failure_owner do not send a finding or a red run back to reproduce."""
        ctx = {"procedure": self.bug}
        p = "Test/widget_test.dart"
        self.assertEqual(O.claimants("fix", p, ctx), ("reproduce",))
        self.assertEqual(O.may_write("fix", p, ctx).rule, "ownership.foreign-output")
        self.assertIsNone(O.owner(p, ctx))
        self.assertIsNone(legacy_owner_of(self.bug, p))
        self.assertEqual(O.owner("test/widget_test.dart", ctx), "reproduce")

    def test_d2_a_recorded_output_outside_the_globs(self):
        """A done step's recorded output its globs no longer match (a later procedure revision changed them) is still
        claimed by the foreign-output check; owner() does not know it."""
        ctx = {"procedure": self.bug, "recorded": {"analyze": [STALE]}}
        self.assertEqual(O.claimants("fix", STALE, ctx), ("analyze",))
        self.assertIsNone(O.owner(STALE, ctx))

    def test_d3_own_globs_cover_another_steps_file(self):
        """A step whose own output globs cover a file another (file-owned) step owns may change it for the
        foreign-output check; owner() names the other step (disclosure: other-role-file; testchange: refused). No
        template has two such work steps today (hand-two-work)."""
        proc = dict(PROCS)["hand-two-work"]
        ctx = {"procedure": proc, "owned": {"reproduce": {"test/a_test.dart": "o1"}}}
        self.assertEqual(O.claimants("fix", "test/a_test.dart", ctx), ())
        self.assertEqual(O.may_write("fix", "test/a_test.dart", ctx).verdict, "allow")
        self.assertEqual(O.owner("test/a_test.dart", ctx), "reproduce")

    def test_d4_a_judges_own_file_in_another_case(self):
        """A judge's own output in another case: its own outputs cover it for the foreign-output check (folded), the
        judge scope says outside (exact) — the security stop wins, as today."""
        ctx = {"procedure": self.bug}
        p = "docs/specs/42/ANALYSIS.md"
        self.assertEqual(O.claimants("analyze", p, ctx), ())
        self.assertEqual(O.may_write("analyze", p, ctx).rule, "ownership.judge-outside")
        self.assertIsNone(O.owner(p, ctx))

    def test_d5_an_owned_step_without_outputs(self):
        """A step named in `owned` with no outputs owns its paths for owner(), not for the foreign-output check.
        results.owned_files never names such a step (file_owned needs outputs), so no answer differs today."""
        ctx = {"procedure": self.bug, "owned": {"fix": {"src/app.dart": "o1"}}}
        self.assertEqual(O.owner("src/app.dart", ctx), "fix")
        self.assertEqual(O.claimants("review-design", "src/app.dart", ctx), ())
        self.assertNotIn("fix", O.file_owned(ctx))


if __name__ == "__main__":
    unittest.main()
