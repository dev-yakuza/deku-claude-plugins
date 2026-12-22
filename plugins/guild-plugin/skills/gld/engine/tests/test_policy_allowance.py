"""1.2.0 P-a: policy.allowance gives today's answers — equivalence matrices against every judge it repeats.

Each matrix asks the old judge and policy.allowance the same question with the same facts and compares the answers
(and a refusal's text, where the old judge has one). Mismatches: 0. Where two of today's judges already answer one
question differently, `Disagreements` pins it (not fixed here — A1 keeps them, ③-a decides).

  matrix                    old judge                                               cells
  Views                     testchange.allowed / leader_grants / allowances /       states × removals
                            removal_allowances; driver._test_removal_allowances
  MayGrant*                 testchange.apply (fake git), driver stage refusals      path facts × seat / basis;
                                                                                    human situations; leader entries
  Offered                   leader._test_change_bases                              stage × situation × developer
  Gate                      gates/gate_precommit.py B1 / B2 / B3 (real git, the     path × origin × base × change
                            role session's PreToolUse call)                         × allowance source
  Frozen                    runner.frozen_violations (fake trees)                   path × change × human × source
                                                                                    × stage
  Production                runner.production_violations (fake changes)             change × removed-only × source
                                                                                    × stage
  TestMoves                 leader._test_moves `allowed`                            check-failed detail × source
                                                                                    × gate verdict
  GateStandsAlone           (1.2.0 A1) the gate imports no engine module; an        —
                            installed copy with no engine beside it judges
                            through the real hook

1.2.0 A1: where a judge now calls policy.allowance (testchange's views, driver removal allowances, _test_moves), the
matrix compares that call path with the removed code, kept verbatim in tests/helpers/allowance_before_a1.

No LLM, no network; the Gate matrix makes a few temporary repositories.
"""

import copy
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from gxengine import codes, driver, gitops, leader, lifecycle, repoconfig, runner, testchange
from gxengine.policy import allowance as A
from tests import test_runner_stage3 as S3
from tests.helpers import allowance_before_a1 as B
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(os.path.dirname(ENGINE), "gates", "gate_precommit.py")
BASE, HEAD = "a" * 40, "b" * 40
TEST = "test/a_test.sh"
NOTE = "why (human)"
NOW = "2026-12-04T00:00:00Z"

# allowance sources: (name, state rows); a leader `moved` grant is held only while the gate says it is a move
SOURCES = {
    "none": [],
    "human": [{"path": TEST, "at": NOW, "note_sha256": "x"}],
    "leader-moved": [{"path": TEST, "at": NOW, "by": "leader", "basis": "moved", "ac": None, "reason": "moved"}],
    "leader-issue": [{"path": TEST, "at": NOW, "by": "leader", "basis": "issue-requires", "ac": 2, "reason": "AC 2"}],
}
REMOVALS = {"no-verdict": {}, "moved": {TEST: {"from": TEST, "removed": 3, "unmoved": 0}},
            "unmoved": {TEST: {"from": TEST, "removed": 3, "unmoved": 1}},
            "none-lost": {TEST: {"from": TEST, "removed": 0, "unmoved": 0}}}


def state_of(rows, **kw):
    return dict({"allowed_test_changes": copy.deepcopy(rows)}, **kw)


class Table(unittest.TestCase):
    """Every value of data/policy/allowance.json is the value of the code it repeats."""

    def setUp(self):
        self.t = A.table()

    def test_stage_situations_answers_bases(self):
        self.assertEqual(self.t["from_stage"], codes.STAGE4)
        lead = self.t["seats"]["leader"]
        self.assertEqual(lead["situations"], list(codes.TEST_CHANGE_SITUATIONS))
        self.assertEqual(lead["answers"], list(codes.TEST_CHANGE_ANSWERS))
        self.assertEqual(list(lead["bases"]), list(codes.TestChangeBasis.values()))
        self.assertEqual(list(lead["before_developer"]), [codes.StopReason.PLAN_GATE.value])
        human = self.t["seats"]["human"]
        self.assertEqual(human["answers"], {k: list(v) for k, v in testchange.ANSWERS.items()})
        self.assertEqual(human["needs_status"], codes.StepStatus.NEEDS_HUMAN.value)
        self.assertEqual(set(human["step"]), set(testchange.ANSWERS))
        self.assertEqual(codes.RoleClass.WORK.value, "work")             # allowance.may_grant's step class

    def test_checks_and_details(self):
        P = codes.PluginCommand
        self.assertEqual(set(self.t["checks"]), {P.VERIFICATION_FROZEN.value, P.SAFETY_NET_PROOF.value,
                                                 P.NO_PRODUCTION_CHANGE.value, P.REPRO_RED.value})
        self.assertEqual(A.removal_checks(), driver.REMOVAL_CHECKS)
        self.assertEqual(driver.REMOVAL_CHECKS, B.REMOVAL_CHECKS)      # 1.2.0 A1: the driver's tuple, unchanged
        self.assertEqual(set(self.t["check_failed"]), set(leader._PATH_CHECK_FAILS.values()))
        for plugin, detail in leader._PATH_CHECK_FAILS.items():
            self.assertEqual(A.judge_of(check=plugin), A.judge_of(failed=detail), plugin)
        for judge in set(self.t["checks"].values()) | set(self.t["check_failed"].values()):
            self.assertIn(judge, self.t["judges"])

    def test_the_driver_passes_allowances_from_stage_4_only(self):
        """runner kwargs and the role session's GLD_ALLOWED_TEST_CHANGES (render paths) are set under this test."""
        with open(driver.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('    if env.stage >= codes.STAGE4:\n        kw.update(_heavy_kw(env))', src)
        self.assertIn('if env.stage >= codes.STAGE4 and env.state:\n            # 1.1.3 (jli #274)', src)


class Views(unittest.TestCase):
    """grants(state) and its views == testchange's four views, driver._test_removal_allowances == held. 1.2.0 A1: the
    four views call policy.allowance now — each is compared with its pre-A1 code (tests/helpers/allowance_before_a1)
    through the call path the engine uses (testchange.*)."""

    ROWS = [dict({"path": p, "at": NOW, "note_sha256": "n"}, **extra)
            for p in (TEST, "goldens/b.png")
            for extra in ({}, {"by": "human"}, {"by": "sprint"}, {"by": "leader", "basis": "moved", "ac": None,
                                                                     "reason": "r"},
                          {"by": "leader", "basis": "issue-requires", "ac": 3, "reason": ""},
                          {"by": "leader", "basis": "other", "ac": None, "reason": None},
                          {"by": "leader", "basis": "moved", "ac": None})]

    def states(self):
        yield {}
        yield {"allowed_test_changes": None}
        for n in (1, 2):
            for rows in itertools.permutations(self.ROWS, n):
                yield state_of(list(rows))

    def test_views(self):
        cells = 0
        for st in self.states():
            gs = A.grants(st)
            for view in ("allowed", "leader_grants", "allowances"):
                want = getattr(B, view)(st)
                self.assertEqual(getattr(testchange, view)(st), want, (view, st))
                self.assertEqual(getattr(A, view)(gs), want, (view, st))
            for removals in list(REMOVALS.values()) + [{"goldens/b.png": {"removed": 2, "unmoved": 0}}]:
                want = B.removal_allowances(st, removals)
                self.assertEqual(testchange.removal_allowances(st, removals), want, (st, removals))
                self.assertEqual(A.held(gs, removals), want, (st, removals))
                cells += 1
        self.assertGreater(cells, 900)

    def test_driver_removal_allowances(self):
        """1.2.0 A1: driver._test_removal_allowances calls policy.allowance now — the same answer and the same gate
        calls as its pre-A1 code (B.test_removal_allowances)."""
        for st in self.states():
            for name, removals in REMOVALS.items():
                for refused in (False, True):
                    asked = []

                    def test_removals(ctx, root, removals=removals, refused=refused):
                        asked.append(1)
                        if refused:
                            raise testchange.Refused("no verdict")
                        return removals
                    env = SimpleNamespace(state=st, ctx=None, plugin_root=None,
                                          units=SimpleNamespace(testchange=SimpleNamespace(test_removals=test_removals)))
                    want = B.test_removal_allowances(env)
                    asked_before = len(asked)
                    del asked[:]
                    old = driver._test_removal_allowances(env)
                    self.assertEqual(old, want, (st, name, refused))
                    self.assertEqual(len(asked), asked_before, (st, name, refused))
                    gs = A.grants(st)
                    if not st.get("allowed_test_changes"):
                        self.assertEqual(old, ())
                        continue
                    ask = A.needs_removals(gs)
                    self.assertEqual(bool(asked), ask, st)
                    self.assertEqual(old, tuple(A.held(gs, removals if ask and not refused else {})), (st, name))


# --- may_grant -----------------------------------------------------------------------------------------------------

class _Cfg:
    def __init__(self, ver, cat):
        self.ver, self.cat = ver, cat

    def matches(self, kind, path):
        return ["r"] if kind == codes.PathRuleKind.VERIFICATION.value and path in self.ver else []

    def verification_category(self, path):
        return codes.VerificationCategory.TEST.value if path in self.cat else None


class _Proc:
    """`owners` {path: step id}: each owner is a step whose outputs are exactly its paths (1.2.0 C1: testchange asks
    policy.ownership.owner, which reads the steps' outputs)."""

    def __init__(self, has_work, owners):
        self.steps = ([SimpleNamespace(id="dev", role_class="work", outputs=[])] if has_work else []) + \
                     [SimpleNamespace(id="rev", role_class="judge", outputs=[])]
        for sid in sorted(set(owners.values())):
            self.steps.append(SimpleNamespace(id=sid, role_class="work",
                                              outputs=sorted(p for p, o in owners.items() if o == sid)))
        self.owners = owners

    def step(self, sid):
        for s in self.steps:
            if s.id == sid:
                return s
        raise KeyError(sid)


BLOBS = {"regular": ("100644", "x", "t"), "none": None, "symlink": ("120000", "x", "t"), "binary": ("100644", "x", None)}


def path_facts(base="regular", at_head=True, verification=True, base_test=True, owner=None):
    return {"base": base, "at_head": at_head, "verification": verification, "base_test": base_test, "owner": owner}


class _MayGrant(unittest.TestCase):
    cells = 0

    def old(self, seat, sit, req, facts):
        """testchange.apply on fakes built from the same facts → None (applied) or the Refused text."""
        pf = facts["paths"]
        proc = _Proc(sit["has_work_step"], {p: f["owner"] for p, f in pf.items() if f.get("owner")})
        cfg = _Cfg({p for p, f in pf.items() if f.get("verification")}, {p for p, f in pf.items() if f.get("base_test")})

        def blob(ctx, sha, p):
            f = pf.get(p) or {"base": "none", "at_head": False}
            if sha == BASE:
                return BLOBS[f["base"]]
            return ("100644", "y", "u") if f.get("at_head") else None
        state = {"stop": {"status": sit["stop_status"], "reason": sit["stop_reason"], "step": "dev"},
                 "allowed_test_changes": []}
        kw = dict(step=req.get("step"), procedure=proc, config=cfg, ctx=SimpleNamespace(base_sha=BASE), owned={},
                  now=NOW, answer=req.get("answer"), removals=facts.get("removals"), acs=facts.get("acs"))
        if seat == "leader":
            kw.update(who="leader", grants=req.get("grants"))
        with mock.patch.object(gitops, "head", lambda ctx: HEAD), mock.patch.object(gitops, "blob", blob):
            try:
                testchange.apply(state, list(req.get("paths") or []), req.get("note") or "", **kw)
            except testchange.Refused as e:
                return str(e)
        return None

    def new(self, seat, sit, req, facts):
        proc = _Proc(sit["has_work_step"], {})
        step = req.get("step")
        cls = None if step is None else next((s.role_class for s in proc.steps if s.id == step), "missing")
        situation = dict(sit, stage=sit.get("stage", 4), step_class=cls)
        policy_facts = dict(facts, base_sha=BASE,
                            paths={p: dict(f, base="regular" if f["base"] == "regular" else "other")
                                   for p, f in facts["paths"].items()})
        r = A.may_grant(seat, situation, req, policy_facts)
        self.assertIn(r.verdict, ("allow", "refuse"))
        return None if r.verdict == "allow" else r.reason

    def same(self, seat, sit, req, facts):
        old, new = self.old(seat, sit, req, facts), self.new(seat, sit, req, facts)
        self.assertEqual(new, old, (seat, sit, req, facts))
        _MayGrant.cells += 1
        return old


HUMAN_SIT = {"stop_status": "needs_human", "stop_reason": "blocked", "has_work_step": True}
HUMAN_REQ = {"answer": "rerun", "step": "dev", "paths": [TEST], "note": NOTE}


def leader_req(basis, ac=None, path=TEST, answer="rerun"):
    g = {"path": path, "basis": basis, "ac": ac, "reason": "because"}
    return {"answer": answer, "step": None, "paths": [path], "note": "n", "grants": [g]}


class MayGrantPaths(_MayGrant):
    """Path facts × seat / basis, the situation valid: base (regular / none / symlink / binary) × at HEAD × under a
    verification rule × category test × the gate's --test-removals (absent / moved / unmoved / none lost) × owned."""

    def test_matrix(self):
        seats = [("human", HUMAN_REQ), ("leader", leader_req("moved")), ("leader", leader_req("issue-requires", 1)),
                 ("leader", leader_req("issue-requires", 2))]
        n = 0
        for base, at_head, ver, cat, rem, owner in itertools.product(
                BLOBS, (True, False), (True, False), (True, False), REMOVALS, (None, "net")):
            facts = {"paths": {TEST: path_facts(base, at_head, ver, cat, owner)}, "removals": REMOVALS[rem],
                     "acs": [1]}
            for seat, req in seats:
                self.same(seat, HUMAN_SIT, req, facts)
                n += 1
        self.assertEqual(n, 4 * 2 * 2 * 2 * 4 * 2 * 4)

    def test_two_paths_in_order(self):
        """The per-path checks run over every path before the leader's basis checks (apply's order)."""
        other = "test/b_test.sh"
        for fa, fb in itertools.product((path_facts(), path_facts(base="none"), path_facts(owner="net")), repeat=2):
            facts = {"paths": {TEST: fa, other: fb}, "removals": REMOVALS["unmoved"], "acs": [1]}
            self.same("human", HUMAN_SIT, dict(HUMAN_REQ, paths=[TEST, other]), facts)
            req = {"answer": "rerun", "step": None, "paths": [TEST, other], "note": "n",
                   "grants": [{"path": TEST, "basis": "moved", "ac": None, "reason": "r"},
                              {"path": other, "basis": "issue-requires", "ac": 5, "reason": "r"}]}
            self.same("leader", HUMAN_SIT, req, facts)


class MayGrantSituations(_MayGrant):
    """Human: answer × stop status × stop reason × step × work step in the procedure × note, then the path
    arguments; leader: answer × entries × work step × paths that are not the entries' paths."""

    FACTS = {"paths": {TEST: path_facts()}, "removals": {}, "acs": [1, 3]}
    BAD_PATHS = [[], [TEST, TEST], ["test/*.sh"], ["test/a?_test.sh"], ["test/"], ["/etc/hosts"], ["../a"],
                 ["test//a"], ["./test/a"], [""], ["a\\b"], ["a\nb"], ["a\x7fb"], [None]]

    def test_human(self):
        n = 0
        for answer, status, reason, step, has_work, note in itertools.product(
                ("rerun", "replan", "plan", "escalate", None), ("needs_human", "running"),
                ("blocked", "on-fail-exceeded", "done-gate", "plan-gate", "budget"), (None, "dev", "rev", "nope"),
                (True, False), (NOTE, " ")):
            sit = {"stop_status": status, "stop_reason": reason, "has_work_step": has_work}
            self.same("human", sit, {"answer": answer, "step": step, "paths": [TEST], "note": note}, self.FACTS)
            n += 1
        for paths in self.BAD_PATHS:
            self.assertIsNotNone(self.same("human", HUMAN_SIT, dict(HUMAN_REQ, paths=paths), self.FACTS), paths)
        self.assertEqual(n, 800)

    def test_leader(self):
        ok = [{"path": TEST, "basis": "moved", "ac": None, "reason": "moved to test/b_test.sh"},
              {"path": "test/c_test.sh", "basis": "issue-requires", "ac": 3, "reason": "AC 3"}]
        entries = [ok, ok[:1], ok[1:], [], None, "x", ["x"], [dict(ok[0], ac=1)], [dict(ok[1], ac=None)],
                   [dict(ok[1], ac=True)], [dict(ok[1], ac="3")], [dict(ok[0], basis="dismissed")],
                   [dict(ok[0], reason=" ")], [dict(ok[0], reason=None)], [dict(ok[0], path="test/*.sh")],
                   [dict(ok[0], path="/etc/x")], [dict(ok[0], path=None)], [dict(ok[0], path="a\x7fb")],
                   [ok[0], ok[0]]]
        facts = {"paths": {TEST: path_facts(), "test/c_test.sh": path_facts()}, "acs": [1, 3],
                 "removals": REMOVALS["moved"]}
        for answer, es, has_work, mismatch in itertools.product(
                ("rerun", "replan", "plan", "escalate", "approve"), entries, (True, False), (False, True)):
            paths = [g.get("path") for g in es if isinstance(g, dict)] if isinstance(es, list) else []
            if mismatch:
                paths = paths[:-1] + ["test/zz_test.sh"] if paths else ["test/zz_test.sh"]
            sit = dict(HUMAN_SIT, has_work_step=has_work)
            self.same("leader", sit, {"answer": answer, "step": None, "paths": paths, "note": "n", "grants": es},
                      facts)

    def test_stage_refusals(self):
        """Below stage 4 the driver refuses before testchange: the same text."""
        for stage in (1, 2, 3):
            env = SimpleNamespace(stage=stage)
            with self.assertRaises(lifecycle.AnswerRefused) as h:
                driver._allow_test_changes(env, {"answer": "rerun"})
            with self.assertRaises(lifecycle.AnswerRefused) as l_:
                driver._leader_test_changes(env, "rerun", [], "", None)
            for seat, cm, req in (("human", h, HUMAN_REQ), ("leader", l_, leader_req("moved"))):
                r = A.may_grant(seat, dict(HUMAN_SIT, stage=stage, step_class="work"), req, dict(self.FACTS))
                self.assertEqual((r.verdict, r.reason), ("refuse", str(cm.exception)), (seat, stage))


class Offered(unittest.TestCase):
    def test_bases_offered(self):
        sits = list(codes.StopReason.values()) + [None, "nope"]
        n = 0
        for stage, sit, started in itertools.product((None, 1, 2, 3, 4, 5), sits, (True, False, None)):
            st = None if started is None else {"developer_started": started}
            old = leader._test_change_bases(stage or 0, sit, st)
            self.assertEqual(A.offered_bases(stage, sit, bool(started)), list(old), (stage, sit, started))
            n += 1
        self.assertGreater(n, 100)


# --- the commit gate (real git) ------------------------------------------------------------------------------------

FILE = """void main() {
  test('old one', () {
    expect(a(), 1);
    expect(b(), 2);
    expect(c(), 3);
  });
  // expect(d(), 4);
  // expect(e(), 5);
  // expect(f(), 6);
}
"""
ASSERTS = ["    expect(a(), 1);\n", "    expect(b(), 2);\n", "    expect(c(), 3);\n"]
COMMENTS = ["  // expect(d(), 4);\n", "  // expect(e(), 5);\n", "  // expect(f(), 6);\n"]
MOVED = "test/moved_test.dart"
CHANGES = ("delete", "drop3", "drop2", "move3", "comment3", "skip", "focus")


def load_gate():
    spec = importlib.util.spec_from_file_location("gx_gate_for_allowance_test", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Gate(unittest.TestCase):
    """B1 / B2 / B3 of gates/gate_precommit.py (run_checks for `git commit -m x`: the index, the Issue's `--base`,
    GLD_ALLOWED_TEST_CHANGES) == ruling gate.delete / gate.assertions / gate.assertion-drop / gate.skip-focus with
    the scenario's facts. Allowance sources: none, the engine's (any seat — the environment carries paths only),
    dismissed.md. The gate module runs in this process (one run per cell, its caches reset); `test_the_hook_agrees`
    runs a few cells as the role session's hook does (`python3 -I`, PreToolUse) and gets the same findings."""

    BLOCKS = {"verification:test-deleted": "B1", "verification:assertion-drop": "B2", "verification:test-skip": "B3"}
    INFO = {"info:new-since-base": "own", "info:moved-assertion": "moved", "info:engine-allowance": "grant",
            "info:disclosed": "disclosed"}
    DISCLOSE = None     # 1.2.0 A3: GLD_DISCLOSE_TEST_CHANGES of the run (GateSwitched: "1")

    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-allowance-"))
        cls.gate = load_gate()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def repo_for(self, path, origin):
        """A repository whose branch gld/1 holds `path` — on the base (origin base) or added after it (own)."""
        name = f"r{len(os.listdir(self.tmp))}"
        files = {"README.md": "x\n"} if origin == "own" else {"README.md": "x\n", path: FILE}
        repo = GitRepo.create(self.tmp, name=name, with_remote=False, files=files)
        base = repo.head()
        repo.git("checkout", "-q", "-b", "gld/1")
        if origin == "own":
            repo.write(path, FILE)
        repo.write("lib/x.dart", "int x() => 1;\n")
        return repo, base, repo.commit("branch work")

    def prepare(self, repo, tip, path, kind, source):
        repo.git("reset", "-q", "--hard", tip)
        dm = os.path.join(repo.path, ".claude", "guild", "gates", "dismissed.md")
        if source == "dismissed":
            repo.write(dm, f"- `{path}` — accepted (test)\n")
        elif os.path.exists(dm):
            os.remove(dm)
        if kind == "move3":
            repo.write(MOVED, "void main() {\n  test('m', () {\n" + "".join(ASSERTS) + "  });\n}\n")
            repo.commit("copies first")
        if kind == "delete":
            repo.git("rm", "-q", path)
            return
        text = FILE
        if kind in ("drop3", "move3"):
            text = text.replace("".join(ASSERTS), "")
        elif kind == "drop2":
            text = text.replace("".join(ASSERTS[:2]), "")
        elif kind == "comment3":
            text = text.replace("".join(COMMENTS), "")
        elif kind == "skip":
            text = text.replace("  //", "  test('s', () {}, skip: true);\n  //", 1)
        elif kind == "focus":
            text = text.replace("  });\n  //", "  });\n  fit('f', () {});\n  //")
        repo.write(path, text)
        repo.git("add", "-A")

    def judged(self, repo, base, env_paths):
        """(blocks, infos) of the gate's run_checks over the index."""
        g = self.gate
        g._SH_CACHE.clear()
        g._BASE_ARG[0] = base
        env = self.env_of(repo, env_paths)
        with mock.patch.dict(os.environ, env, clear=True):
            block, warn = g.run_checks(repo.path, g.commit_scope("git commit -m x"))
        return ({self.BLOCKS[f["rule"]] for f in block if f["rule"] in self.BLOCKS},
                {self.INFO[f["rule"]] for f in warn if f["rule"] in self.INFO})

    def env_of(self, repo, env_paths):
        env = dict(repo.env, CLAUDE_PROJECT_DIR=repo.path)
        env.pop("GLD_ALLOWED_TEST_CHANGES", None)
        env.pop("GLD_DISCLOSE_TEST_CHANGES", None)
        if env_paths:
            env["GLD_ALLOWED_TEST_CHANGES"] = json.dumps(env_paths)
        if self.DISCLOSE is not None:
            env["GLD_DISCLOSE_TEST_CHANGES"] = self.DISCLOSE
        return env

    def hook(self, repo, base, env_paths):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        env = self.env_of(repo, env_paths)
        args = ["--no-records"] + (["--base", base] if base else [])
        return subprocess.run(["python3", "-I", "-B", GATE] + args, input=payload, cwd=repo.path, env=env,
                              capture_output=True, text=True, timeout=120)

    def expected(self, path, origin, with_base, kind, source):
        """(blocks, infos) by policy.allowance for the scenario."""
        own = origin == "own" and with_base
        ctx = {"stage": 4, "grants": A.grants(state_of([{"path": path}] if source == "engine" else [])),
               "test": path.startswith("test/"), "dismissed": source == "dismissed"}
        if self.DISCLOSE == "1":           # 1.2.0 A3: the engine's session with allow-test-change in effect
            ctx.update(switches=("allow-test-change",), engine=True)
        blocks, infos = set(), set()
        if kind == "delete":
            r = A.ruling(A.Change(path, "deleted"), "gate.delete", dict(ctx, own=own))
            blocks |= {"B1"} if r.verdict == "refuse" else set()
            infos |= {"own"} if r.rule == "allowance.own" else set()
            infos |= {"disclosed"} if r.verdict == "disclose" else set()
        removed = {"delete": ASSERTS + COMMENTS, "drop3": ASSERTS, "drop2": ASSERTS[:2], "move3": ASSERTS,
                   "comment3": COMMENTS}.get(kind, [])
        counted = 0
        for line in removed:
            r = A.ruling(A.Change(path, "assertion-removed"), "gate.assertions",
                         dict(ctx, comment=line.lstrip().startswith("//"), file_deleted=kind == "delete", own=own,
                              moved_to=MOVED if kind == "move3" and with_base else None))
            counted += r.verdict == "refuse"
            infos |= {{"allowance.own": "own", "allowance.moved": "moved", "allowance.grant": "grant"}
                      .get(r.rule)} - {None}
        r = A.ruling(A.Change(None, "assertion-drop"), "gate.assertion-drop", dict(ctx, removed=counted, added=0))
        blocks |= {"B2"} if r.verdict == "refuse" else set()
        infos |= {"disclosed"} if r.verdict == "disclose" else set()
        if kind in ("skip", "focus"):
            r = A.ruling(A.Change(path, "focus-added" if kind == "focus" else "skip-added"), "gate.skip-focus",
                         dict(ctx, comment=False))
            blocks |= {"B3"} if r.verdict == "refuse" else set()
            infos |= {"disclosed"} if r.verdict == "disclose" else set()
        return blocks, infos

    def run_cells(self, path, cells):
        """cells: [(origin, with_base, changes, sources)] — the product of each row."""
        n = 0
        for origin, with_base, changes, sources in cells:
            repo, base, tip = self.repo_for(path, origin)
            for kind, source in itertools.product(changes, sources):
                self.prepare(repo, tip, path, kind, source)
                got = self.judged(repo, base if with_base else None, [path] if source == "engine" else None)
                cell = (path, origin, with_base, kind, source)
                self.assertEqual(got, self.expected(path, origin, with_base, kind, source), cell)
                n += 1
        return n

    def test_a_test_file(self):
        """Every change × source on the base, with and without --base; a file the Issue added: the changes where
        `own` decides (a deletion, removed lines, a move, a skip)."""
        every = ("none", "engine", "dismissed")
        n = self.run_cells("test/old_test.dart", (("base", True, CHANGES, every), ("base", False, CHANGES, every),
                                                  ("own", True, ("delete", "drop3", "move3", "skip"), every),
                                                  ("own", False, ("delete", "drop3"), ("none", "engine"))))
        self.assertEqual(n, 7 * 3 * 2 + 4 * 3 + 2 * 2)

    def test_a_file_the_gate_does_not_call_a_test(self):
        n = self.run_cells("lib/old_util.dart", (("base", True, ("delete", "drop3", "skip", "focus"), ("none",)),))
        self.assertEqual(n, 4)

    def test_the_hook_agrees(self):
        """The role session's hook (subprocess, `python3 -I`, PreToolUse) on a few cells: exit 2 exactly when the
        in-process run blocks, and the same block / info lines (by their text)."""
        path = "test/old_test.dart"
        marks = {"B1": "테스트 파일 삭제", "B2": "assertion 순감소", "B3": "skip/focus 지시자"}
        infos = {"own": ("이 Issue 가 만든 것", "이 Issue 가 추가한 것"), "moved": ("줄(이동)",),
                 "grant": ("이 Issue 의 엔진 허용",)}
        for origin, kind, source in (("base", "delete", "none"), ("base", "move3", "engine"),
                                     ("own", "skip", "none")):
            repo, base, tip = self.repo_for(path, origin)
            self.prepare(repo, tip, path, kind, source)
            env_paths = [path] if source == "engine" else None
            blocks, info = self.judged(repo, base, env_paths)
            r = self.hook(repo, base, env_paths)
            self.assertEqual(r.returncode, 2 if blocks else 0, (origin, kind, source, r.stderr))
            self.assertEqual({k for k, m in marks.items() if m in r.stderr}, blocks, r.stderr)
            self.assertEqual({k for k, ms in infos.items() if any(m in r.stderr for m in ms)}, info, r.stderr)


class GateSwitched(Gate):
    """1.2.0 A3: the same matrix with GLD_DISCLOSE_TEST_CHANGES=1 (the engine's session, allow-test-change in effect)
    == ruling with switches (allow-test-change) and engine: a base test file's deletion, a net drop of 3+ and a skip
    are info lines (`disclosed`), a focus directive is still B3 — and everything the engine excused before
    (own, moved, an allowance, dismissed.md, a file the gate does not call a test) is excused the same way."""

    DISCLOSE = "1"

    def test_the_hook_agrees(self):
        """The role session's hook (subprocess, `python3 -I`): exit 2 exactly when the in-process run blocks; a
        disclosed change names the disclosure; a focus directive names itself."""
        path = "test/old_test.dart"
        for origin, kind, source in (("base", "delete", "none"), ("base", "drop3", "none"), ("base", "skip", "none"),
                                     ("base", "focus", "none"), ("base", "move3", "engine")):
            repo, base, tip = self.repo_for(path, origin)
            self.prepare(repo, tip, path, kind, source)
            env_paths = [path] if source == "engine" else None
            blocks, info = self.judged(repo, base, env_paths)
            r = self.hook(repo, base, env_paths)
            self.assertEqual(r.returncode, 2 if blocks else 0, (origin, kind, source, r.stderr))
            self.assertEqual("GLD_DISCLOSE_TEST_CHANGES)로 거부하지 않고 기록" in r.stderr, "disclosed" in info, r.stderr)
            self.assertEqual("focus 지시자 추가" in r.stderr, kind == "focus", r.stderr)


class GateStandsAlone(unittest.TestCase):
    """1.2.0 A1 leaves the commit gate's B1 / B2 / B3 in the gate (it calls no policy.allowance): a person's commit —
    the git hook (gates/pre-commit.sh, a lefthook `run:` line), their own Claude session's PreToolUse hook
    (settings.json) — runs the repository's copy, .claude/guild/gates/scripts/gate_precommit.py, and no engine is
    beside it. (1.2.0 A3 correction: the engine's role sessions and verify-gate run the plugin's copy —
    test_test_change_switch.WhichGateRuns.) A gate that asked the
    engine first would take that path in this repository's tests only. `Gate` above holds gate == policy.allowance;
    this class holds the gate standing alone."""

    def test_the_gate_imports_no_engine_module(self):
        with open(GATE, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("gxengine", src)
        self.assertNotRegex(src, r"sys\.path\.(insert|append)")

    def test_an_installed_copy_with_no_engine_beside_it_judges(self):
        """A temporary repository set up as init leaves it — the gate copied alone into .claude/guild/gates/scripts,
        gates/pre-commit.sh as .git/hooks/pre-commit — refuses a base test file's deletion through the real hook and
        through the lefthook line, and lets an ordinary change through."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = GitRepo.create(tmp, with_remote=False, files={"README.md": "x\n", "test/old_test.dart": FILE,
                                                                 "lib/x.dart": "int x() => 1;\n"})
            scripts = os.path.join(repo.path, ".claude", "guild", "gates", "scripts")
            os.makedirs(scripts)
            shutil.copy(GATE, os.path.join(scripts, "gate_precommit.py"))
            repo.commit("install the gate")
            self.assertFalse(os.path.exists(os.path.join(scripts, "..", "engine")))
            self.assertFalse(os.path.exists(os.path.join(repo.path, ".claude", "guild", "engine")))
            hooks = os.path.join(repo.path, ".git", "hooks")
            os.makedirs(hooks, exist_ok=True)
            shutil.copy(os.path.join(os.path.dirname(GATE), "pre-commit.sh"), os.path.join(hooks, "pre-commit"))
            os.chmod(os.path.join(hooks, "pre-commit"), 0o755)
            repo.git("config", "core.hooksPath", hooks)

            def run(*args):
                return subprocess.run(list(args), cwd=repo.path, env=dict(repo.env), capture_output=True, text=True,
                                      timeout=120)
            repo.git("rm", "-q", "test/old_test.dart")
            r = run("git", "commit", "-q", "-m", "drop a base test")
            self.assertNotEqual(r.returncode, 0, r.stderr)
            self.assertIn("테스트 파일 삭제", r.stderr)
            r = run("python3", ".claude/guild/gates/scripts/gate_precommit.py", "--git-hook")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("테스트 파일 삭제", r.stderr)
            repo.git("reset", "-q", "--hard")
            repo.write("lib/x.dart", "int x() => 2;\n")
            repo.git("add", "-A")
            r = run("git", "commit", "-q", "-m", "an ordinary change")
            self.assertEqual(r.returncode, 0, r.stderr)


# --- runner checks (fake trees) ------------------------------------------------------------------------------------

def _grant_state(source, stage):
    return state_of(SOURCES[source]), stage


class Frozen(unittest.TestCase):
    """runner.frozen_violations with the driver's `allowed` (testchange.allowed from stage 4) == ruling frozen."""

    HEADS = {   # kind → (head entries for p, extra head entries, changed_files rows, policy kind)
        "unchanged": ({"m": "100644", "b": "b1"}, {}, [], "unchanged"),
        "content": ({"m": "100644", "b": "h1"}, {}, [], "modified"),
        "mode": ({"m": "100755", "b": "h1"}, {}, [], "modified"),
        "mode-only": ({"m": "100755", "b": "b1"}, {}, [], "modified"),
        "type": ({"m": "120000", "b": "h1"}, {}, [], "type-changed"),
        "deleted": (None, {}, [], "deleted"),
        "renamed": (None, {"test/b_test.sh": ("100644", "h1")}, ["test/b_test.sh"], "renamed"),
        "exact-move": (None, {"test/c_test.sh": ("100644", "b1")}, [], "exact-move"),
        "move-out": (None, {"lib/c.sh": ("100644", "b1")}, [], "deleted"),
        "symlink-content": ({"m": "120000", "b": "h1", "base": "120000"}, {}, [], "modified"),
    }

    def test_matrix(self):
        cfg = repoconfig.RepoConfig(copy.deepcopy(S3.CONFIG))
        n = 0
        for p, kind, human, source, stage in itertools.product(
                (TEST, "lib/a.sh"), self.HEADS, (False, True), SOURCES, (3, 4)):
            mine, extra, renamed, pkind = self.HEADS[kind]
            rows = [dict(r, path=p) for r in SOURCES[source]]
            st = state_of(rows)
            base = {p: ((mine or {}).get("base", "100644"), "b1")}
            head = dict({k: v for k, v in extra.items()}, **({p: (mine["m"], mine["b"])} if mine else {}))
            changed = [{"where": "committed", "change": "renamed", "from": p, "path": q} for q in renamed]
            allowed = testchange.allowed(st) if stage >= codes.STAGE4 else ()
            with mock.patch.object(runner, "_entries", lambda ctx, sha: base if sha == BASE else head), \
                    mock.patch.object(gitops, "changed_files", lambda ctx, sha: changed):
                bad = runner.frozen_violations(SimpleNamespace(base_sha=BASE), cfg, HEAD, allowed=allowed,
                                               human=(p,) if human else ())
            old = any(v["path"] == p or v["from"] == p for v in bad)
            ctx = {"stage": stage, "grants": A.grants(st), "test": bool(cfg.matches("verification", p)),
                   "human": human, "same_mode": bool(mine) and mine["m"] == base[p][0],
                   "regular": bool(mine) and gitops.is_regular_mode(mine["m"])}
            r = A.ruling(A.Change(p, pkind), "frozen", ctx)
            self.assertEqual(r.verdict == "return", old, (p, kind, human, source, stage, bad))
            n += 1
        self.assertEqual(n, 2 * 10 * 2 * 4 * 2)


class FrozenSwitched(unittest.TestCase):
    """1.2.0 A3: runner.frozen_violations(disclosed=[]) — features.allow-test-change in effect — == ruling frozen with
    switches (allow-test-change) and the path's category (runner.test_category): a violation stays exactly when the
    ruling is `return`, is disclosed (with the ruling's kind) exactly when it is `disclose`. Paths under a category-
    test rule and under a golden rule."""

    def test_matrix(self):
        cfg = repoconfig.RepoConfig(copy.deepcopy(S3.CONFIG))
        n = 0
        for p, kind, human, source, stage in itertools.product(
                (TEST, "goldens/a.png"), Frozen.HEADS, (False, True), SOURCES, (3, 4)):
            mine, extra, renamed, pkind = Frozen.HEADS[kind]
            if p != TEST:
                extra = {k.replace("test/", "goldens/").replace("_test.sh", ".png"): v for k, v in extra.items()}
                renamed = [q.replace("test/", "goldens/").replace("_test.sh", ".png") for q in renamed]
            rows = [dict(r, path=p) for r in SOURCES[source]]
            st = state_of(rows)
            base = {p: ((mine or {}).get("base", "100644"), "b1")}
            head = dict({k: v for k, v in extra.items()}, **({p: (mine["m"], mine["b"])} if mine else {}))
            changed = [{"where": "committed", "change": "renamed", "from": p, "path": q} for q in renamed]
            allowed = testchange.allowed(st) if stage >= codes.STAGE4 else ()
            disclosed = []
            with mock.patch.object(runner, "_entries", lambda ctx, sha: base if sha == BASE else head), \
                    mock.patch.object(gitops, "changed_files", lambda ctx, sha: changed):
                bad = runner.frozen_violations(SimpleNamespace(base_sha=BASE), cfg, HEAD, allowed=allowed,
                                               human=(p,) if human else (), disclosed=disclosed)
            ctx = {"stage": stage, "grants": A.grants(st), "test": bool(cfg.matches("verification", p)),
                   "human": human, "same_mode": bool(mine) and mine["m"] == base[p][0],
                   "regular": bool(mine) and gitops.is_regular_mode(mine["m"]),
                   "switches": (A.TEST_CHANGE,), "category": runner.test_category(cfg, p)}
            r = A.ruling(A.Change(p, pkind), "frozen", ctx)
            cell = (p, kind, human, source, stage, bad, disclosed)
            self.assertEqual(r.verdict == "return", any(v["path"] == p or v["from"] == p for v in bad), cell)
            self.assertEqual([d["kind"] for d in disclosed], [r.needs] if r.verdict == "disclose" else [], cell)
            n += 1
        self.assertEqual(n, 2 * 10 * 2 * 4 * 2)


class Production(unittest.TestCase):
    """runner.production_violations with the driver's `removals` (driver._test_removal_allowances from stage 4) ==
    ruling scope.production."""

    def test_matrix(self):
        n = 0
        for change, removed_only, source, rem, stage in itertools.product(
                ("modified", "renamed", "deleted", "type-changed"), (True, False), SOURCES, REMOVALS, (3, 4)):
            st = state_of(SOURCES[source])
            env = SimpleNamespace(state=st, ctx=None, plugin_root=None, units=SimpleNamespace(
                testchange=SimpleNamespace(test_removals=lambda ctx, root, rem=rem: REMOVALS[rem])))
            removals = driver._test_removal_allowances(env) if stage >= codes.STAGE4 else ()
            rows = [{"path": TEST, "from": "test/old.sh" if change == "renamed" else None, "change": change,
                     "where": "committed"}]
            with mock.patch.object(gitops, "changed_files", lambda ctx, sha: rows), \
                    mock.patch.object(runner, "_entries", lambda ctx, sha: {TEST: ("100644", "h")}), \
                    mock.patch.object(runner, "_removed_only", lambda ctx, p, sha: removed_only):
                bad = runner.production_violations(SimpleNamespace(base_sha=BASE), 7, HEAD, [], removals=removals)
            ctx = {"stage": stage, "grants": A.grants(st), "removals": REMOVALS[rem], "removed_only": removed_only}
            r = A.ruling(A.Change(TEST, change), "scope.production", ctx)
            self.assertEqual(r.verdict == "return", bool(bad), (change, removed_only, source, rem, stage))
            n += 1
        self.assertEqual(n, 4 * 2 * 4 * 4 * 2)


class TestMoves(unittest.TestCase):
    """leader._test_moves `allowed` (stage 4) == ruling of the judge of the check-failed detail. 1.2.0 A1: _test_moves
    calls that ruling now — its rows are compared with the pre-A1 `allowed` (tests/helpers/allowance_before_a1)."""

    def test_matrix(self):
        P, C = codes.PluginCommand, codes.CheckFailedReason
        n = 0
        for plugin, source, rem in itertools.product(
                (P.VERIFICATION_FROZEN.value, P.SAFETY_NET_PROOF.value, P.NO_PRODUCTION_CHANGE.value), SOURCES,
                list(REMOVALS) + ["refused"]):
            detail = leader._PATH_CHECK_FAILS[plugin]
            run = ({"evidence": {"scope": {"outside": [TEST]}}} if detail == C.NET_SCOPE.value
                   else {"paths_check": {"violations": [{"path": TEST, "change": "modified"}]}})
            fx = {"outcome": {"code": codes.FailureCode.CHECK_FAILED.value, "detail": detail}, "run": run}
            cfg = SimpleNamespace(command_names=lambda: ["chk"], command=lambda name, plugin=plugin: {"plugin": plugin})
            st = state_of(SOURCES[source], steps=[{"id": "s1", "latest_attempt": 1}])
            r = SimpleNamespace(procedure=SimpleNamespace(steps=[SimpleNamespace(kind=leader._RUN, name="chk", id="s1")]),
                                state=st, ctx=None, plugin_root=None)

            def test_removals(ctx, root, rem=rem):
                if rem == "refused":
                    raise testchange.Refused("no verdict")
                return REMOVALS[rem]
            with mock.patch.object(leader, "_config", lambda r, cfg=cfg: cfg), \
                    mock.patch.object(leader, "_fact", lambda name, fn, *a: HEAD), \
                    mock.patch.object(leader, "_read_facts", lambda r, sid, k, required, fx=fx: fx), \
                    mock.patch.object(gitops, "removed_only", lambda ctx, p, h: True), \
                    mock.patch.object(testchange, "test_removals", test_removals):
                rows = leader._test_moves(r)
            self.assertEqual(len(rows), 1)
            ctx = {"stage": 4, "grants": A.grants(st), "removals": {} if rem == "refused" else REMOVALS[rem],
                   "test": True, "removed_only": True, "same_mode": True, "regular": True}
            got = A.ruling(A.Change(TEST, "modified"), A.judge_of(failed=detail), ctx)
            want = B.test_moves_allowed(st, ctx["removals"], TEST, detail)
            self.assertEqual(rows[0]["allowed"], want, (plugin, source, rem))
            self.assertEqual(got.verdict == "allow", want, (plugin, source, rem))
            n += 1
        self.assertEqual(n, 3 * 4 * 5)


class Levels(unittest.TestCase):
    """The level of a non-allow: 2 when an allowance of a seat would excuse this kind of change, else 3."""

    def test_levels(self):
        r = A.ruling(A.Change(TEST, "deleted"), "gate.delete", {"test": True})
        self.assertEqual((r.verdict, r.level), ("refuse", 3))
        r = A.ruling(A.Change(TEST, "assertion-removed"), "gate.assertions", {"test": True})
        self.assertEqual((r.verdict, r.level), ("refuse", 2))
        r = A.ruling(A.Change(TEST, "skip-added"), "gate.skip-focus", {"test": True})
        self.assertEqual((r.verdict, r.level), ("refuse", 3))
        r = A.ruling(A.Change(TEST, "modified"), "frozen", {"test": True, "same_mode": True, "regular": True})
        self.assertEqual((r.verdict, r.level), ("return", 2))
        r = A.ruling(A.Change(TEST, "deleted"), "frozen", {"test": True})
        self.assertEqual((r.verdict, r.level), ("return", 3))
        r = A.ruling(A.Change(TEST, "modified"), "scope.repro", {"removed_only": True})
        self.assertEqual((r.verdict, r.level), ("return", 3))
        r = A.ruling(A.Change(TEST, "modified"), "frozen", {"test": False})
        self.assertEqual((r.verdict, r.rule, r.level), ("allow", "allowance.not-test", 0))


class Switched(unittest.TestCase):
    """1.2.0 A3: table["switched"] — with no switch in effect every ruling is today's; with allow-test-change in effect
    exactly the listed (judge, change kind) refusals become `disclose`, and only where their needs hold. The absolute
    lines never move: a focus directive, a safety net outside its globs (scope.net), no-production-change, a type
    change."""

    JUDGES = ("gate.delete", "gate.assertions", "gate.assertion-drop", "gate.skip-focus", "frozen", "scope.net",
              "scope.production", "scope.repro", "scope.existed")
    KINDS = ("deleted", "assertion-removed", "assertion-drop", "skip-added", "focus-added", "modified", "type-changed",
             "renamed", "unchanged", "exact-move")

    def test_table(self):
        from gxengine import features
        from gxengine.policy import disclosure
        t = A.table()
        for name, judges in t["switched"].items():
            if name.startswith("_"):
                continue
            self.assertIn(name, features.KNOWN)
            for judge, row in judges.items():
                self.assertIn(judge, t["judges"])
                kinds = set(row["kinds"].values()) - {A.BY_CATEGORY} | set(row.get("by_category", {}).values())
                self.assertLessEqual(kinds, set(disclosure.SWITCH_KINDS[name]), judge)
                self.assertLessEqual(set(row["needs"]), set(A._SWITCH_NEEDS), judge)
                self.assertEqual(A.BY_CATEGORY in row["kinds"].values(), "by_category" in row, judge)
        self.assertEqual(A.RULE_SWITCHES, tuple(n for n in t["switched"] if not n.startswith("_")))
        sw = t["switched"]["allow-test-change"]
        self.assertNotIn("focus-added", sw["gate.skip-focus"]["kinds"])
        for judge in ("scope.net", "scope.production", "scope.repro"):
            self.assertNotIn(judge, sw)

    def test_matrix(self):
        """judge × kind × switches × engine × category: off == today's ruling, field by field; on == the table."""
        n = 0
        sw = A.table()["switched"]["allow-test-change"]
        for judge, kind, engine, category, test in itertools.product(
                self.JUDGES, self.KINDS, (False, True), (None, "test", "runner"), (False, True)):
            base = {"stage": 4, "test": test, "removed": 3, "added": 0, "engine": engine, "category": category}
            change = A.Change(None if judge == "gate.assertion-drop" else TEST, kind)
            off = A.ruling(change, judge, base)
            self.assertEqual(off, A.ruling(change, judge, dict(base, switches=())), (judge, kind))
            self.assertIsNone(off.needs)
            on = A.ruling(change, judge, dict(base, switches=("allow-test-change",)))
            row = sw.get(judge) or {"kinds": {}, "needs": ()}
            needs_hold = all({"engine": engine, "category-test": category == "test"}[x] for x in row["needs"])
            if off.verdict != "allow" and kind in row["kinds"] and needs_hold:
                self.assertEqual(on, A.Ruling("disclose", off.rule, 2, off.reason, row["kinds"][kind]),
                                 (judge, kind, engine, category))
            else:
                self.assertEqual(on, off, (judge, kind, engine, category))
            n += 1
        self.assertEqual(n, 9 * 10 * 2 * 3 * 2)

    def test_a_person_s_commit_and_focus_stay_refused(self):
        on = {"test": True, "switches": ("allow-test-change",), "category": "test"}
        self.assertEqual(A.ruling(A.Change(TEST, "deleted"), "gate.delete", on).verdict, "refuse")
        self.assertEqual(A.ruling(A.Change(TEST, "deleted"), "gate.delete", dict(on, engine=True)).verdict,
                         "disclose")
        self.assertEqual(A.ruling(A.Change(TEST, "focus-added"), "gate.skip-focus", dict(on, engine=True)).verdict,
                         "refuse")
        self.assertEqual(A.ruling(A.Change(TEST, "skip-added"), "gate.skip-focus", dict(on, engine=True)).needs,
                         "skip-added")
        self.assertEqual(A.ruling(A.Change(TEST, "modified"), "scope.net", on).verdict, "return")
        self.assertEqual(A.ruling(A.Change(TEST, "type-changed"), "frozen", on).verdict, "return")
        self.assertEqual(A.switched("frozen", A.Change(TEST, "modified"), on), "test-modified")
        self.assertIsNone(A.switched("frozen", A.Change(TEST, "modified"), dict(on, category="ci")))


class ConfigSwitched(unittest.TestCase):
    """1.2.0 B2: table["switched"]["allow-config-change"] — the frozen judge only; a base file every verification rule
    of which has a category of golden / ci / runner / comparison-config, not fenced, modified / renamed / deleted →
    that category's disclosure kind. Every other judge, kind, category mix and a fenced path keep today's ruling."""

    CATS = ((), ("test",), ("golden",), ("ci",), ("runner",), ("comparison-config",), ("runner", "ci"),
            ("runner", None), ("test", "runner"), ("golden", "comparison-config"))
    WANT = {"golden": "golden-change", "ci": "ci-change", "runner": "config-change",
            "comparison-config": "config-change"}

    def test_table_mirrors_the_disclosure_categories(self):
        from gxengine.policy import disclosure
        row = A.table()["switched"][A.CONFIG_CHANGE]
        self.assertEqual(set(row), {"frozen"})
        self.assertEqual(row["frozen"]["by_category"], disclosure.CATEGORY_KIND)
        self.assertEqual(A.switch_kinds(A.CONFIG_CHANGE), ["golden-change", "ci-change", "config-change"])
        self.assertEqual(A.switched_checks(A.CONFIG_CHANGE), ("verification-frozen",))

    def test_matrix(self):
        n = 0
        for judge, kind, cats, fenced, test_on in itertools.product(
                Switched.JUDGES, Switched.KINDS, self.CATS, (False, True, None), (False, True)):
            category = runner_category(cats)
            base = {"stage": 4, "test": True, "removed": 3, "added": 0, "engine": True, "category": category,
                    "categories": cats, **({} if fenced is None else {"fenced": fenced})}
            change = A.Change(None if judge == "gate.assertion-drop" else TEST, kind)
            tests = ("allow-test-change",) if test_on else ()
            before = A.ruling(change, judge, dict(base, switches=tests))
            on = A.ruling(change, judge, dict(base, switches=tests + (A.CONFIG_CHANGE,)))
            config = (judge == "frozen" and kind in ("modified", "renamed", "deleted") and fenced is False
                      and bool(cats) and all(c in self.WANT for c in cats) and before.verdict == "return")
            if config:
                self.assertEqual(on, A.Ruling("disclose", before.rule, 2, before.reason, self.WANT[cats[0]]),
                                 (judge, kind, cats, fenced))
            else:
                self.assertEqual(on, before, (judge, kind, cats, fenced, test_on))
            n += 1
        self.assertEqual(n, 9 * 10 * 10 * 3 * 2)

    def test_fenced(self):
        for p in ("lefthook.yml", ".lefthook.yml", "Lefthook.YML", ".husky/pre-commit", ".pre-commit-config.yaml",
                  ".githooks/pre-push", ".claude/guild/config.json", ".claude/settings.json", "CLAUDE.md",
                  "pkg/AGENTS.md", "docs/specs/12/procedure.yaml"):
            self.assertTrue(A.fenced(p), p)
        for p in (".github/workflows/ci.yml", "package.json", "pubspec.yaml", "dart_test.yaml", "test/goldens/a.png",
                  "docs/specs/12/analysis.md"):
            self.assertFalse(A.fenced(p), p)
        self.assertTrue(A.fenced(".env.ci", [".env*"]))
        self.assertFalse(A.fenced(".env.ci"))
        from gxengine import channel
        for p in channel.MANAGED_FILES:
            self.assertTrue(A.fenced(p), p)


def runner_category(cats):
    """runner.test_category's answer for a path whose rules have `cats`."""
    if cats and all(c == "test" for c in cats):
        return "test"
    return next((c for c in cats if c and c != "test"), None)


class Disagreements(unittest.TestCase):
    """Where today's judges already answer one question differently — pinned, not fixed (A1 keeps them; ③-a and
    B1 decide). Each test names the judges and asserts both answers through policy.allowance and the old code."""

    def test_d1_a_leader_moved_grant_that_is_no_longer_a_move(self):
        """The commit gate (B2) and verification-frozen take ANY allowance of the Issue as long as it exists; the
        safety-net path checks (net-scope, no-production-change) and leader._test_moves for them take a leader
        `moved` allowance only while the gate still says it is a move (testchange.removal_allowances)."""
        st = state_of(SOURCES["leader-moved"])
        ctx = {"stage": 4, "grants": A.grants(st), "removals": REMOVALS["unmoved"], "test": True,
               "removed_only": True, "same_mode": True, "regular": True}
        self.assertEqual(A.ruling(A.Change(TEST, "assertion-removed"), "gate.assertions", ctx).verdict, "allow")
        self.assertEqual(A.ruling(A.Change(TEST, "modified"), "frozen", ctx).verdict, "allow")
        self.assertEqual(A.ruling(A.Change(TEST, "modified"), "scope.net", ctx).verdict, "return")
        self.assertEqual(A.ruling(A.Change(TEST, "modified"), "scope.production", ctx).verdict, "return")
        self.assertEqual(testchange.allowed(st), [TEST])
        self.assertEqual(testchange.removal_allowances(st, REMOVALS["unmoved"]), [])

    def test_d2_the_leader_format_check_lets_a_del_character_through(self):
        """leader._test_change_rules (the answer's format check, fixed by the session) refuses control characters
        below 32 only; testchange / policy.paths.plain also refuse DEL (127) — the engine refuses such a path only
        when the answer is applied (a human stop instead of a format retry)."""
        p = "test/a\x7fb_test.sh"
        ans = {"answer": "rerun", "allow_test_changes": [{"path": p, "basis": "issue-requires", "ac": 1,
                                                          "reason": "r"}]}
        self.assertEqual(leader._test_change_rules(ans), [])
        self.assertTrue(testchange.leader_problem("rerun", ans["allow_test_changes"]))
        r = A.may_grant("leader", {"stage": 4, "has_work_step": True},
                        {"answer": "rerun", "paths": [p], "grants": ans["allow_test_changes"]}, {"paths": {}})
        self.assertEqual(r.verdict, "refuse")

    def test_d3_a_test_the_gate_protects_without_a_verification_rule(self):
        """The gate calls `src/foo.spec.ts` a test (TEST_PATH_RE): deleting it is refused (B1). No verification
        rule covers it, so verification-frozen lets the deletion through, and neither seat can allow a content
        change of it unless the gate lists an assertion it lost (testchange: verification rule or listed)."""
        p = "src/foo.spec.ts"
        cfg = repoconfig.RepoConfig(copy.deepcopy(S3.CONFIG))
        self.assertEqual(cfg.matches("verification", p), [])
        self.assertEqual(A.ruling(A.Change(p, "deleted"), "gate.delete", {"test": True}).verdict, "refuse")
        self.assertEqual(A.ruling(A.Change(p, "deleted"), "frozen", {"test": False}).verdict, "allow")
        r = A.may_grant("human", dict(HUMAN_SIT, stage=4, step_class="work"), dict(HUMAN_REQ, paths=[p]),
                        {"paths": {p: path_facts(verification=False, base_test=False)}, "removals": {}})
        self.assertIn("nothing freezes it", r.reason)

    def test_d4_dismissed_md_is_the_gate_s_only(self):
        """A dismissed.md entry lets the gate take a base test file's deletion (B1); verification-frozen does not
        read dismissed.md and still fails the run for that file."""
        self.assertEqual(A.ruling(A.Change(TEST, "deleted"), "gate.delete",
                                  {"test": True, "dismissed": True}).verdict, "allow")
        self.assertEqual(A.ruling(A.Change(TEST, "deleted"), "frozen", {"test": True, "dismissed": True}).verdict,
                         "return")
        self.assertNotIn("dismissed", A.table()["judges"]["frozen"]["excuses"])


if __name__ == "__main__":
    unittest.main()
