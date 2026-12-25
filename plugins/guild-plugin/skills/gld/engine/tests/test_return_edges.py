"""Every way back (readiness audit A): the "later step → earlier step" edges of the plugin templates, end to end.

The 1.0.x stops in real runs (word_app #2016, jli #224) were all on a path that goes BACK: a step that runs again
after later steps committed. This file

  1. enumerates every return edge from the plugin data (`return_edges`): each template's on_fail back_to to an
     earlier step, each review's I3 return to an earlier owner of a file (results.block_target), each catalog
     diff-review's return to the developer step, and the leader's rerun from the done-gate;
  2. sorts each edge into the class of its mechanics (`edge_class`) and requires every class to have a world
     run below (or a recorded reason) — a new kind of edge fails `Catalogue` until it is looked at;
  3. runs one world per class: the REAL engine (every unit real, the fake claude for each role and leader
     session, the fake gh, a bare remote) goes "earlier step → later steps commit → back → the earlier step
     again → on to the PR", and checks that the engine did not stop, that there was exactly the one return the
     scenario made, and that each role attempt was charged with nothing but what its own session wrote.

The run commands use a pass-through `srt` (the sandbox is not what is tested here; z_world's runs use the real
one) — every other unit is the one a real run uses, at the engine's own stage (defaults.ENGINE_STAGE).
No paid call, no GitHub call.
"""

import json
import os
import unittest

from gxengine import catalog as catalogmod, codes, defaults, driver, instructions, roles, store
from tests import z_world as Z
from tests.helpers.switches import pinned

STAGE = defaults.ENGINE_STAGE
SPECS = Z.SPECS
FAKE_SRT = """#!/bin/sh
# test world only: `srt --settings <file> -c <command>` runs the command without a sandbox
[ "$1" = "--settings" ] || exit 97
[ "$3" = "-c" ] || exit 98
exec /bin/sh -c "$4"
"""


# --- 1. the edges -------------------------------------------------------------------------------------------

def template_steps(name):
    """The start procedure + a plugin template, as the engine runs it (raw step dicts)."""
    return instructions.load_start_procedure(STAGE)["steps"] + instructions.load_default_template(name, STAGE)["steps"]


def _developer(steps, added=()):
    first = next((i for i, s in enumerate(steps) if s.get("checks") and "role" in s and s["id"] not in added),
                 len(steps))
    dev = None
    for s in steps[:first]:
        if "role" in s and roles.role_class(s["role"]) == codes.RoleClass.WORK.value and s["id"] not in added:
            dev = s["id"]
    return dev


def return_edges():
    """[(template, source, target, kind)]: every edge that sends an Issue back to an EARLIER step.

    kind  on-fail       the source's on_fail back_to (a self-return is a retry, not listed)
          owner         I3: a review's blocking finding on a file an earlier role step owns
          catalog       a catalog diff-review (inserted before the first review) → `@developer`, or (I3) → an
                        earlier owner of its finding's file
          leader-rerun  the done-gate leader (or a human) answers rerun --step <target>
          pr-review     after the PR: the pr-review leader (or a human) answers rerun --step <target> (E31)
    The other stops' rerun answers (blocked, on-fail-exceeded, …) go back the same way as leader-rerun."""
    out = []
    catalog = catalogmod.load()
    for name in codes.STAGE3_TEMPLATES:
        steps = template_steps(name)
        ids = [s["id"] for s in steps]
        dev = _developer(steps)
        for i, s in enumerate(steps):
            of = s.get("on_fail")
            if of and ids.index(of["back_to"]) < i:
                out.append((name, s["id"], of["back_to"], "on-fail"))
            if "role" in s and s.get("checks"):
                for o in steps[:i]:
                    if "role" in o and o.get("outputs"):
                        out.append((name, s["id"], o["id"], "owner"))
            if s.get("check") == codes.CheckKind.DONE_GATE.value:
                out += [(name, s["id"], t["id"], "leader-rerun") for t in steps[:i] if "role" in t]
            if s.get("op") == codes.OpKind.CREATE_PR.value:
                out += [(name, s["id"], t["id"], "pr-review") for t in steps[:i] if "role" in t]
        for e in catalog.values():
            if e.cls == codes.CatalogClass.DIFF_REVIEW.value and dev is not None:
                out.append((name, e.id, dev, "catalog"))
                out += [(name, e.id, o["id"], "catalog") for o in steps[:ids.index(dev)]
                        if "role" in o and o.get("outputs")]
    return out


def _kind_of(steps, step_id):
    s = next(x for x in steps if x["id"] == step_id)
    if "run" in s:
        return {"repro-red": "evidence", "safety-net-proof": "evidence", "verification-frozen": "git-fact",
                "no-production-change": "git-fact", "verify-gate": "verify-gate"}.get(s["run"], "run")
    if "check" in s:
        return s["check"]
    if "role" not in s:
        return "op"
    if s.get("checks"):
        return "review-with-outputs" if s.get("outputs") else "review"
    if roles.role_class(s["role"]) == codes.RoleClass.WORK.value:
        return "work-with-outputs" if s.get("outputs") else "work"
    return "start-judge" if s["id"] in [x["id"] for x in instructions.load_start_procedure(STAGE)["steps"]] \
        else "judge"


def edge_class(edge):
    """(kind, what the source is, what the target is) — edges of one class go through the same engine code."""
    name, src, dst, kind = edge
    steps = template_steps(name)
    if kind == "catalog":
        return kind, "diff-review", _kind_of(steps, dst)
    return kind, _kind_of(steps, src), _kind_of(steps, dst)


# class → the world test that runs it (WORLD) or why there is none (NOT_RUN)
WORLD = {
    ("on-fail", "run", "work"): "test_lint_back_to_implement",
    ("on-fail", "run", "judge"): "test_ac_coverage_back_to_test_cases",
    ("on-fail", "evidence", "work-with-outputs"): "test_repro_red_back_to_reproduce",
    ("on-fail", "git-fact", "work"): "test_verification_frozen_back_to_transform",
    ("on-fail", "verify-gate", "work"): "test_verify_gate_back_to_implement",
    ("on-fail", "review", "work"): "test_review_tests_back_to_implement",
    ("on-fail", "review", "work-with-outputs"): "test_review_tests_back_to_safety_net_by_on_fail",
    ("on-fail", "review-with-outputs", "work"): "test_qa_block_back_to_implement",
    ("on-fail", "review-with-outputs", "work-with-outputs"): "test_qa_block_back_to_implement",
    ("owner", "review", "start-judge"): "test_review_design_finding_on_the_analysis_back_to_analyze",
    ("owner", "review", "judge"): "test_review_audit_finding_on_the_skeleton_back_to_design",
    ("owner", "review", "work-with-outputs"): "test_review_tests_finding_on_the_net_back_to_safety_net",
    ("owner", "review-with-outputs", "start-judge"): "test_qa_finding_on_the_test_cases_back_to_test_cases",
    ("owner", "review-with-outputs", "judge"): "test_qa_finding_on_the_test_cases_back_to_test_cases",
    ("owner", "review-with-outputs", "work-with-outputs"): "test_qa_finding_on_the_test_cases_back_to_test_cases",
    ("leader-rerun", "done-gate", "work"): "test_done_gate_rerun_back_to_implement",
    ("leader-rerun", "done-gate", "work-with-outputs"): "test_done_gate_rerun_back_to_implement",
    ("leader-rerun", "done-gate", "judge"): "test_done_gate_rerun_back_to_implement",
    ("leader-rerun", "done-gate", "start-judge"): "test_review_design_finding_on_the_analysis_back_to_analyze",
    ("leader-rerun", "done-gate", "review"): "test_done_gate_rerun_back_to_implement",
    ("leader-rerun", "done-gate", "review-with-outputs"): "test_done_gate_rerun_back_to_implement",
}
NOT_RUN = {
    ("on-fail", "git-fact", "work-with-outputs"): "no-production-change → safety-net: no step of the template reaches "
                                                  "it — safety-net-proof (before it) refuses each change of the "
                                                  "safety-net step it would (net-scope: outside the net globs, or a "
                                                  "base file); test_net_scope_back_to_safety_net runs that world. "
                                                  "Only a commit no step made (a human push) gets to it",
    ("on-fail", "run", "work-with-outputs"): "safety-net template only (test → safety-net): safety-net-proof and "
                                             "no-production-change refuse first every change that could make `test` "
                                             "red; the run → developer return is test_lint_back_to_implement",
    ("on-fail", "verify-gate", "work-with-outputs"): "safety-net template only: no-production-change (before it) refuses "
                                                     "every test edit verify-gate's INV2 would; the target's rerun is "
                                                     "the net worlds' (test_net_proof_back_to_safety_net)",
    ("on-fail", "run", "start-judge"): "ac-format → analyze: runs before any later step committed (analyze's own "
                                       "file only) — test_e2e_stage2 / test_scenario_stage2",
}
_NO_CATALOG = ("the world's repository has no catalog role file (no usable catalog entry, z_world.plan3); the return "
               "itself goes through the review → work / review → owner code the worlds above run")
for _t in ("work", "judge", "start-judge", "work-with-outputs"):
    NOT_RUN[("catalog", "diff-review", _t)] = _NO_CATALOG
for _t in ("work", "judge", "start-judge", "work-with-outputs", "review", "review-with-outputs"):
    NOT_RUN[("pr-review", "op", _t)] = ("after the PR (E31): test_e2e_stage3.PrReviewEndToEnd runs pr-review rerun → "
                                        "fix to the same PR; the return is the leader-rerun code of "
                                        "test_done_gate_rerun_back_to_implement")


class Catalogue(unittest.TestCase):
    def test_every_return_edge_has_a_class_that_is_run_or_explained(self):
        edges = return_edges()
        self.assertGreater(len(edges), 100)
        missing = sorted({edge_class(e) for e in edges} - set(WORLD) - set(NOT_RUN))
        self.assertEqual(missing, [], "a new kind of return edge: add a world run for it (or the reason it has none)")
        for cls, test in WORLD.items():
            self.assertTrue(any(hasattr(c, test) for c in WORLD_CLASSES), (cls, test))

    def test_the_jli_224_and_word_app_2016_edges_are_enumerated(self):
        edges = set(return_edges())
        self.assertIn(("bug", "review-tests", "reproduce", "owner"), edges)       # jli #224 (1.0.3)
        self.assertIn(("bug", "repro-red", "reproduce", "on-fail"), edges)
        self.assertIn(("refactor-net", "review-tests", "safety-net", "owner"), edges)
        self.assertNotIn(("feature", "implement", "implement", "on-fail"), edges)  # a retry is not a return


# --- the draft of a returned judge (driver._discard_judge_draft) --------------------------------------------

class JudgeDraft(unittest.TestCase):
    """A judge attempt that sends the Issue back to another step leaves no draft of its outputs behind."""

    def setUp(self):
        import tempfile
        from types import SimpleNamespace
        from gxengine import gitops, procedure
        from tests import a_layout
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lay = a_layout.Layout(self._tmp.name)
        self.gitops = gitops
        self.logged = []
        self.env = SimpleNamespace(ctx=self.lay.ctx, log=lambda event, **f: self.logged.append((event, f)))
        self.qa = procedure.Step({"id": "qa", "role": "qa", "inputs": [], "checks": ["qa-acceptance"],
                                  "outputs": [f"{SPECS}/manual-test-checklist.md", f"{SPECS}/qa/*.md"],
                                  "on_fail": {"back_to": "implement", "max": 2}})

    def test_new_and_changed_outputs_go_back_to_head_and_nothing_else_is_touched(self):
        self.lay.write(f"{SPECS}/qa/old.md", "committed by the last done qa\n")
        self.lay.commit("docs: qa output")
        self.lay.write(f"{SPECS}/qa/old.md", "a draft\n")                   # changed, tracked
        self.lay.write(f"{SPECS}/manual-test-checklist.md", "a draft\n")    # new, untracked
        self.lay.git("add", f"{SPECS}/manual-test-checklist.md")             # staged too
        self.lay.write("src/other.py", "someone else's\n")                  # not the judge's: untouched
        gone = driver._discard_judge_draft(self.env, self.qa, 1)
        self.assertEqual(gone, [f"{SPECS}/manual-test-checklist.md", f"{SPECS}/qa/old.md"])
        self.assertEqual(self.gitops.tree_state(self.lay.ctx)["dirty_files"], ["src/other.py"])
        with open(os.path.join(self.lay.ctx.work_tree, SPECS, "qa", "old.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "committed by the last done qa\n")
        self.assertFalse(os.path.lexists(os.path.join(self.lay.ctx.work_tree, SPECS, "manual-test-checklist.md")))
        self.assertIn("discarded before the return", self.logged[-1][1]["note"])

    def test_a_path_behind_a_link_stays(self):
        os.makedirs(os.path.join(self._tmp.name, "elsewhere"))
        os.symlink(os.path.join(self._tmp.name, "elsewhere"), os.path.join(self.lay.ctx.work_tree, SPECS, "qa"))
        self.lay.write(f"{SPECS}/manual-test-checklist.md", "a draft\n")
        with open(os.path.join(self._tmp.name, "elsewhere", "x.md"), "w", encoding="utf-8") as f:
            f.write("outside\n")
        driver._discard_judge_draft(self.env, self.qa, 1)
        self.assertTrue(os.path.exists(os.path.join(self._tmp.name, "elsewhere", "x.md")))


# --- 3. the worlds ------------------------------------------------------------------------------------------

def _w(path, content):
    return {"op": "write", "path": path, "content": content}


def _rm(path):
    return {"op": "git", "args": ["rm", "-q", "--", path]}


def _commit(msg):
    return [{"op": "git", "args": ["add", "-A"]}, {"op": "git", "args": ["commit", "-q", "-m", msg]}]


ANALYSIS_ROW = {"feature": ("feature", "none"), "bug": ("bug", "none"), "refactor": ("refactor", "none"),
                "refactor-net": ("refactor", "with-refactor"), "safety-net": ("refactor", "only")}
REVIEW_CHECKS = {
    "feature": {"review-design": ["design-conformance"], "review-tests": ["test-quality", "test-change-review"]},
    "bug": {"review-design": ["root-cause-addressed"],
            "review-tests": ["test-quality", "regression-proof", "test-change-review"]},
    "refactor": {"review-design": ["structure-improved", "behavior-preserved"],
                 "review-tests": ["test-quality", "test-change-review"]},
    "refactor-net": {"review-design": ["structure-improved", "behavior-preserved"],
                     "review-tests": ["test-quality", "net-public-behavior", "test-change-review"]},
    "safety-net": {"review-tests": ["test-quality", "net-public-behavior", "test-change-review"]},
}
GOOD_APP = {"feature": "x = 2\n", "bug": "x = 2\n", "refactor": "VALUE = 1\nx = VALUE\n",
            "refactor-net": "VALUE = 1\nx = VALUE\n"}
REVIEWS = ("review-design", "review-tests", "review-audit", "qa")
REVIEWED = ("src/app.py", "tests/test_app.py", "tests/test_bug.py", "tests/test_safety_net_x.py", "tests/test_keep.py")
KEEP_TEST = "assert 1 + 1 == 2\nprint('OK keep')\n"
TEST_CASES_BAD = f"# Test cases — #{Z.ISSUE}\n\n## The value of x (AC #2)\n\n- C1 (AC #2): x is 2.\n"
NET_RED_ON_BASE = Z.SAFETY_NET_TEST.replace("app.x == 1", "app.x == 2")
REPRO_GREEN_ON_BASE = Z.REGRESSION_TEST.replace("app.x == 2", "app.x in (1, 2)")
STRONGER_REPRO = Z.REGRESSION_TEST.replace("print(", "assert isinstance(app.x, int)\nprint(")
BASE_TEST_APP = "import sys\nsys.path.insert(0, 'src')\nimport app\nprint('OK')\n"     # z_world's base test


# 1.1.0 cost lever 1 (reviewreuse): the reviews whose pass the engine keeps on the way back to the end, per world —
# nothing in their scope changed since they passed (no session, a review-reused log line). Every other world runs
# every review again: a production change, an input document of the review, the review itself being the source
# (1.1.12: a leader answer added to leader-decision.md is no reason by itself — what the rerun changed decides).
KEPT = {
    ("bug", "review-tests", "reproduce", "owner"): {"review-design"},      # test only → root-cause-addressed kept
    ("feature", "qa", "test-cases", "owner"): {"review-design"},           # test-cases.md: not design-conformance's
    ("feature", "verify-gate", "implement", "verify-gate"): {"review-design"},   # tests/test_keep.py restored
    ("feature", "review-audit", "design", "owner"): {"review-tests"},      # skeleton.md: no input of review-tests
    # 1.1.12 narrow rerun (word_app #2134): the done-gate rerun's fix is one release-note line and the developer's
    # evidence file — every review without outputs keeps its pass (qa writes its checklist: it runs)
    ("feature", "done-gate", "implement", "prose"): {"review-design", "review-tests", "review-audit"},
}
PROSE_FIX = {"release_notes/en.txt": "- Wrong words tab: counts, last miss.\n",
             f"{SPECS}/execute-evidence.md": "$ scripts/verify_release_notes_length.sh\nen 41 PASS\n"}


class Script:
    """The fake-claude sessions of one world run, in the order the engine will ask for them.

    `walk` follows the procedure from the start: every role step is one session, the plan-gate and the done-gate
    a leader session; at the first visit of `source` it goes back to `target` (the return the world makes) and
    then on to the end. `writes` = [(step, attempt, paths the session wrote)] of the role sessions. A review the
    engine keeps (KEPT) has no session on its second visit."""

    def __init__(self, template, source, target, how):
        self.t, self.source, self.target, self.how = template, source, target, how
        self.steps = template_steps(template)
        self.visits = {}
        self.scenarios, self.writes = [], []
        self.returned = False
        self.kept = KEPT.get((template, source, target, how), set())

    def walk(self):
        ids = [s["id"] for s in self.steps]
        i = 0
        while i < len(self.steps):
            s = self.steps[i]
            sid = s["id"]
            back = sid == self.source and not self.returned
            if sid in self.kept and self.visits.get(sid):
                i += 1                     # kept by the engine: no session, the attempt number stays
                continue
            n = self.visits[sid] = self.visits.get(sid, 0) + 1
            if "role" in s:
                self._role(s, n, back)
            elif s.get("check") == codes.CheckKind.PLAN_GATE.value:
                # plan-gate again (1.0.4, L22 relaxed): the templates are offered like the first time, the same
                # template keeps the procedure
                plan = Z.plan3(self.t, note="The template fits.")
                self.scenarios.append(Z.leader_scenario("plan-gate", plan))
            elif s.get("check") == codes.CheckKind.DONE_GATE.value:
                if back:
                    rerun = Z.approve3(evidence="tests/test_app.py runs green")
                    rerun.update(answer="rerun", reason="real-defect", step=self.target, note="x must stay an int.")
                    self.scenarios.append(Z.leader_scenario("done-gate", rerun))
                else:
                    self.scenarios.append(Z.leader_scenario("done-gate", Z.approve3(
                        evidence="tests/test_app.py runs green")))
            if back:
                self.returned = True
                i = ids.index(self.target)
                continue
            i += 1
        return self

    # -- one role session
    def _role(self, s, n, back):
        sid = s["id"]
        writes = []
        if back:
            structured = self._failing(sid)
            actions = self._failing_actions(sid, writes)
        else:
            structured, actions = self._normal(sid, n, writes)
        self.scenarios.append({"format": 1, "description": f"return-edges: {sid}", "stream": Z.STREAM,
                               "init_from_argv": True, "structured_output": structured, "actions": actions,
                               "result": {"total_cost_usd": 0.5}})
        self.writes.append((sid, n, sorted(set(writes))))

    def _put(self, writes, path, content):
        writes.append(path)
        return _w(path, content)

    def _normal(self, sid, n, writes):
        t, first = self.t, self.visits[sid] == 1
        again = sid == self.target and n == 2          # the step the return came back to
        if sid == "analyze":
            ty, net = ANALYSIS_ROW[t]
            return Z.work_result3([f"{SPECS}/analysis.md"]), [
                self._put(writes, f"{SPECS}/analysis.md", Z.analysis3(ty, net) + ("\n- Re-read.\n" if again else ""))]
        if sid in ("test-cases", "diagnose", "design"):
            out = {"test-cases": "test-cases.md", "diagnose": "diagnosis.md", "design": "skeleton.md"}[sid]
            text = {"test-cases": Z.TEST_CASES3, "diagnose": Z.DIAGNOSIS, "design": Z.SKELETON}[sid]
            if sid == "test-cases" and self.how == "ac-coverage" and first:
                text = TEST_CASES_BAD
            elif sid == "design" and self.how == "lint-owner" and first:
                text += "\nLINT-BAD [0,3]\n"        # the remark warning of word_app #1946, in design's file
            elif again:
                text += "\n- Revised after the return.\n"
            return Z.work_result3([f"{SPECS}/{out}"]), [self._put(writes, f"{SPECS}/{out}", text)]
        if sid in ("implement", "fix", "transform"):
            return Z.work_result3(note="done"), self._developer(sid, n, writes)
        if sid == "reproduce":
            if first:
                body = REPRO_GREEN_ON_BASE if self.how == "repro-red" else Z.REGRESSION_TEST
                return Z.work_result3(["tests/test_bug.py"]), [self._put(writes, "tests/test_bug.py", body),
                                                              *_commit("test: reproduce")]
            if again:
                body = Z.REGRESSION_TEST if self.how == "repro-red" else STRONGER_REPRO
                return Z.work_result3(["tests/test_bug.py"]), [
                    self._put(writes, "tests/test_bug.py", body), *_commit("test: reproduce, after the return")]
            return Z.work_result3(["tests/test_bug.py"]), []
        if sid == "safety-net":
            return Z.work_result3(["tests/test_safety_net_x.py"]), self._net(n, writes)
        if sid in ("review-design", "review-tests", "review-audit"):
            return self._review(sid), []
        if sid == "qa":
            r = dict(self._review(sid), outputs=[f"{SPECS}/manual-test-checklist.md"])
            return r, [self._put(writes, f"{SPECS}/manual-test-checklist.md", Z.CHECKLIST)]
        raise AssertionError(f"no session for {sid}")

    def _developer(self, sid, n, writes):
        """The developer step: the first attempt of a run-failure world leaves the defect the run finds; the
        attempt the return came back to repairs it (or reworks once); every other attempt changes nothing."""
        good = GOOD_APP[self.t]
        if n == 1:
            acts = [self._put(writes, "src/app.py", good)]
            if self.how == "lint":
                acts = [self._put(writes, "src/app.py", "x = (\n")]
            elif self.how == "frozen":
                acts.append(self._put(writes, "tests/test_app.py", BASE_TEST_APP + "# touched\n"))
            elif self.how == "verify-gate":      # a base test deleted: INV2 B1 (verify-gate runs the gate)
                writes.append("tests/test_keep.py")
                acts.append(_rm("tests/test_keep.py"))
            return acts + _commit(f"{sid}: first")
        if sid == self.target and n == 2:
            if self.how == "lint":
                acts = [self._put(writes, "src/app.py", good)]
            elif self.how == "frozen":
                acts = [self._put(writes, "tests/test_app.py", BASE_TEST_APP)]
            elif self.how == "verify-gate":
                acts = [self._put(writes, "tests/test_keep.py", KEEP_TEST)]
            elif self.how == "prose":
                acts = [self._put(writes, path, text) for path, text in PROSE_FIX.items()]
            else:
                acts = [self._put(writes, "src/app.py", good.replace("\n", "  # reworked\n", 1))]
            return acts + _commit(f"{sid}: after the return")
        return []

    def _net(self, n, writes):
        path = "tests/test_safety_net_x.py"
        if n == 1:
            body = NET_RED_ON_BASE if self.how == "net-proof" else Z.SAFETY_NET_TEST
            acts = [self._put(writes, path, body)]
            if self.how == "no-production-change":
                acts.append(self._put(writes, "src/app.py", "x = 1  # touched\n"))
            elif self.how == "verify-gate":
                acts.append(self._put(writes, "tests/test_keep.py", "print('OK keep')\n"))
            return acts + _commit("test: safety net")
        if self.target == "safety-net" and n == 2:
            if self.how == "net-proof":
                acts = [self._put(writes, path, Z.SAFETY_NET_TEST)]
            elif self.how == "no-production-change":
                acts = [self._put(writes, "src/app.py", "x = 1\n")]
            elif self.how == "verify-gate":
                acts = [self._put(writes, "tests/test_keep.py", KEEP_TEST)]
            else:
                acts = [self._put(writes, path, Z.SAFETY_NET_TEST + "assert isinstance(app.x, int)\n")]
            return acts + _commit("test: safety net, after the return")
        return []

    def _checks(self, sid):
        if sid == "review-audit":
            return ["diff-review"]
        if sid == "qa":
            return ["qa-acceptance"]
        return REVIEW_CHECKS[self.t][sid]

    def _review(self, sid, verdict="pass", findings=()):
        return Z.review_result3(self._checks(sid), reviewed=REVIEWED, verdict=verdict, findings=list(findings))

    def _failing(self, sid):
        """The session at the source of the return: a blocking review whose finding points at the target's file."""
        f = {"severity": "blocker", "line": None, "text": "this is not right yet",
             "file": {"analyze": f"{SPECS}/analysis.md", "test-cases": f"{SPECS}/test-cases.md",
                      "design": f"{SPECS}/skeleton.md", "diagnose": f"{SPECS}/diagnosis.md",
                      "reproduce": "tests/test_bug.py", "safety-net": "tests/test_safety_net_x.py"}.get(
                 self.target, "src/app.py") if self.how == "owner" else "src/app.py"}
        r = self._review(sid, verdict="block", findings=[f])
        if sid == "qa":
            r["outputs"] = [f"{SPECS}/manual-test-checklist.md"]
        return r

    def _failing_actions(self, sid, writes):
        if sid == "qa":           # qa writes its checklist, then blocks (the checklist is not committed)
            return [self._put(writes, f"{SPECS}/manual-test-checklist.md", Z.CHECKLIST)]
        return []


class FastWorld(Z.Z3World):
    """Z3World with a pass-through srt (see the module doc)."""

    def __init__(self, tmp, **kw):
        super().__init__(tmp, **kw)
        d = os.path.join(self.tmp, "fake-srt-bin")
        os.makedirs(d)
        self.srt = os.path.join(d, "srt")
        with open(self.srt, "w", encoding="utf-8") as f:
            f.write(FAKE_SRT)
        os.chmod(self.srt, 0o755)
        self._environ()

    def units(self, **over):
        over.setdefault("self_check", lambda env: (True, ""))
        over.setdefault("srt_canary_ok", lambda env, srt, paths: (True, "pass-through-srt"))
        return super().units(**over)


class WorldRun(unittest.TestCase):
    """One world run and what every run checks (`go`); no test of its own. The worlds are split into the classes
    below (1.5.7 P2) so run_all's shards, which split by class, can share them — as one class `Worlds` (19 runs,
    2,372 s in 1.5.6 run_all-1) it set its shard's time. Each run builds its own world (no setUpClass), so the split
    shares nothing and adds nothing but the module import per shard."""

    def go(self, template, source, target, how, cfg=None):
        tmp = Z.new_tmp()
        if os.environ.get("GLD_KEEP_WORLD") != "1":
            self.addCleanup(Z.rmtree, tmp)
        else:
            print("world kept:", tmp)
        self.w = FastWorld(tmp, extra_files={"tests/test_keep.py": KEEP_TEST}, cfg=cfg)
        sc = Script(template, source, target, how).walk()
        for scn in sc.scenarios:
            self.w.add(scn)
        rc = self.w.run(stage=STAGE)
        st = self.w.state()
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue()[-4000:] + json.dumps(st.get("stop")))
        self.assertIsNone(st["stop"])
        self.assertTrue(all(s["status"] == "done" for s in st["steps"]), {s["id"]: s["status"] for s in st["steps"]})
        backs = [(l["data"]["target"], l["data"].get("cause")) for l in self.w.log() if l["event"] == "back-to"]
        self.assertEqual(backs, [(target, source)], "exactly the one return the world made")
        kept = [l for l in self.w.log() if l["event"] == "review-reused"]
        self.assertEqual(sorted(l["step"] for l in kept), sorted(sc.kept), "the reviews the engine kept (KEPT)")
        for l in kept:
            self.assertEqual((l["attempt"], l["data"]["reason"]), (1, "nothing-in-scope-changed"), l)
            self.assertEqual(st["steps"][[s["id"] for s in st["steps"]].index(l["step"])]["latest_attempt"], 1)
        for l in self.w.log():                 # every review that ran again says why it was not kept
            if l["event"] == "attempt-start" and l["step"] in REVIEWS and l["attempt"] > 1:
                self.assertIn("rerun_reason", l["data"], l)
        self.assert_own_changes(sc)
        self.assert_inputs_recorded(st)
        return st

    def assert_inputs_recorded(self, st):
        """1.2.0 S4: every step attempt the driver wrote facts.json for says what it was given (facts.inputs); a judge session
        reading registered inputs only is complete; the stale-shadow lines only say what the engine did (record
        only — the assertions above are the behaviour)."""
        p = self.w.paths()
        for s in st["steps"]:
            for n in store.attempt_numbers(p, s["id"]):
                try:
                    fx = store.read_facts(p, s["id"], n)
                except FileNotFoundError:
                    continue
                if fx["kind"] == "check":
                    continue                     # a leader session (leader.call writes its facts): no inputs
                self.assertIn("inputs", fx, (s["id"], n))
                if fx["kind"] != "role":
                    self.assertTrue(fx["inputs"]["tree"], (s["id"], n))
        for l in self.w.log():
            if l["event"] == "stale-shadow":
                self.assertIn((l["data"]["where"], l["data"]["engine"], l["data"]["artifacts"]),
                              {("rerun", "run", "same"), ("review-reuse", "reuse", "changed"),
                               ("reverify", "reset", "same"), ("reverify", "keep", "changed")}, l)

    def assert_own_changes(self, sc):
        """Each role attempt was charged with the files its own session wrote — nothing a later step committed."""
        p = self.w.paths()
        roles = {s["id"] for s in sc.steps if "role" in s}
        for sid, n, wrote in sc.writes:
            fx = store.read_facts(p, sid, n)
            got = sorted({r["path"] for r in fx.get("attempt_files") or []})
            self.assertEqual([x for x in got if x not in wrote], [], f"{sid} attempt {n} charged with others' files")
            self.assertTrue(fx["ownership"]["ok"], (sid, n, fx["ownership"]))
        for sid in [s["id"] for s in sc.steps if s.get("run") in ("repro-red", "safety-net-proof")]:
            last = store.read_facts(p, sid, max(store.attempt_numbers(p, sid)))
            self.assertEqual(last["run"]["evidence"]["scope"]["outside"], [], sid)
        self.assertTrue(roles)


class WorldsOnFailFeature(WorldRun):
    """On-fail: run → developer / judge, the feature template."""

    def test_lint_back_to_implement(self):
        self.go("feature", "lint", "implement", "lint")

    def test_lint_red_on_the_skeleton_back_to_design(self):
        """1.0.4 (word_app #1946): lint is red on a file design owns - back to design, not to implement (which may
        not change it); design fixes it, implement runs again, lint is green."""
        cfg = Z.config3()
        cfg["commands"]["lint"] = {"cmd": cfg["commands"]["lint"]["cmd"] + " && ! grep -rn LINT-BAD docs"}
        self.go("feature", "lint", "design", "lint-owner", cfg=cfg)
        p = self.w.paths()
        lint = store.read_facts(p, "lint", 1)
        self.assertEqual(lint["run"]["failed_files"], [f"{SPECS}/skeleton.md"])
        notes = " ".join(l.get("note") or "" for l in self.w.log() if l["event"] == "warning")
        self.assertIn("back to design", notes)
        with open(os.path.join(p.attempt_dir("design", 2), "in", "failure-summary.md"), encoding="utf-8") as f:
            self.assertIn(f"{SPECS}/skeleton.md", f.read())

    def test_ac_coverage_back_to_test_cases(self):
        self.go("feature", "ac-coverage", "test-cases", "ac-coverage")

    def test_verify_gate_back_to_implement(self):
        """1.2.0 K1: allow-test-change is on by default (a base test deleted is declared, not refused — an undeclared
        one goes back through R: test_disclosure_return) — this is the gate's refusal with the switches written off."""
        self.go("feature", "verify-gate", "implement", "verify-gate", cfg=Z.config3({"features": pinned()}))


class WorldsOnFailEvidence(WorldRun):
    """On-fail: an evidence / git-fact run → its work step (bug, refactor, safety-net, refactor-net)."""

    def test_repro_red_back_to_reproduce(self):
        self.go("bug", "repro-red", "reproduce", "repro-red")

    def test_verification_frozen_back_to_transform(self):
        self.go("refactor", "verification-frozen", "transform", "frozen")

    def test_net_scope_back_to_safety_net(self):
        """safety-net changes a production file: safety-net-proof (net-scope) sends it back, not
        no-production-change (see NOT_RUN)."""
        self.go("safety-net", "safety-net-proof", "safety-net", "no-production-change")

    def test_net_proof_back_to_safety_net(self):
        self.go("refactor-net", "safety-net-proof", "safety-net", "net-proof")


class WorldsOnFailReview(WorldRun):
    """On-fail: review → developer."""

    def test_review_tests_back_to_implement(self):
        self.go("feature", "review-tests", "implement", "review")

    def test_review_tests_back_to_safety_net_by_on_fail(self):
        self.go("safety-net", "review-tests", "safety-net", "review")

    def test_qa_block_back_to_implement(self):
        self.go("feature", "qa", "implement", "review")


class WorldsOwnerFeature(WorldRun):
    """I3: review → the earlier owner of the finding's file, the feature template."""

    def test_review_audit_finding_on_the_skeleton_back_to_design(self):
        self.go("feature", "review-audit", "design", "owner")

    def test_review_design_finding_on_the_analysis_back_to_analyze(self):
        self.go("feature", "review-design", "analyze", "owner")

    def test_qa_finding_on_the_test_cases_back_to_test_cases(self):
        self.go("feature", "qa", "test-cases", "owner")


class WorldsOwnerNetAndBug(WorldRun):
    """I3: review → the earlier owner of the finding's file, refactor-net and bug."""

    def test_review_tests_finding_on_the_net_back_to_safety_net(self):
        self.go("refactor-net", "review-tests", "safety-net", "owner")

    def test_review_design_finding_on_the_diagnosis_back_to_diagnose(self):
        self.go("bug", "review-design", "diagnose", "owner")

    def test_review_tests_finding_on_the_regression_test_back_to_reproduce(self):
        """jli #224's edge, the returned reproduce changing its test only (#224's stop came from reverting the fix:
        feat/gld-1.0.3)."""
        self.go("bug", "review-tests", "reproduce", "owner")
        # 1.1.0 cost lever 1: the returned reproduce changed its test only — review-design (root cause) kept its pass,
        # and the done-gate leader is told which HEAD that pass was given at
        p = self.w.paths()
        ran_at = store.read_facts(p, "review-design", 1)["start_head"]
        kept = [l for l in self.w.log() if l["event"] == "review-reused"][0]
        self.assertEqual((kept["data"]["from_head"], kept["data"]["scope"], kept["data"]["outside"]),
                         (ran_at, "code", ["tests/test_bug.py"]))
        n = max(store.attempt_numbers(p, "done-gate"))
        with open(os.path.join(p.attempt_dir("done-gate", n), "in", "leader-input.json"), encoding="utf-8") as f:
            reviews = {r["step"]: r for r in json.load(f)["done_gate"]["reviews"]}
        self.assertEqual(reviews["review-design"].get("reused_from"), ran_at)
        self.assertNotIn("reused_from", reviews["review-tests"])


class WorldsLeaderRerun(WorldRun):
    """Leader: the done-gate answers rerun --step."""

    def test_done_gate_rerun_back_to_implement(self):
        self.go("feature", "done-gate", "implement", "leader")
        # the rerun reworked the production code: every review runs again (1.1.12: because src/app.py is in its
        # scope — the leader's answer added to leader-decision.md alone no longer is a reason)
        why = {l["step"]: l["data"].get("rerun_reason") for l in self.w.log()
               if l["event"] == "attempt-start" and l["step"] in REVIEWS and l["attempt"] == 2}
        self.assertEqual(why, {"review-design": "change-in-scope", "review-tests": "change-in-scope",
                               "review-audit": "change-in-scope", "qa": "review-with-outputs"})
        detail = {l["step"]: l["data"]["rerun_detail"]["path"] for l in self.w.log()
                  if l["event"] == "attempt-start" and l["step"] in REVIEWS[:3] and l["attempt"] == 2}
        self.assertEqual(set(detail.values()), {"src/app.py"})

    def test_done_gate_rerun_of_one_release_note_line_keeps_the_reviews_2134(self):
        """1.1.12 narrow rerun (word_app #2134): the done gate sends the developer back for one release-note line and
        the length script's output; lint and test run again, review-design / review-tests / review-audit keep their
        pass (red before: engine-input-changed for each, a new session each), qa runs, the done gate sees which
        HEAD each kept pass was given at."""
        self.go("feature", "done-gate", "implement", "prose")
        p = self.w.paths()
        kept = {l["step"]: l["data"] for l in self.w.log() if l["event"] == "review-reused"}
        for sid in ("review-design", "review-tests", "review-audit"):
            self.assertEqual(kept[sid]["prose"], sorted(PROSE_FIX), sid)
            self.assertEqual((kept[sid]["prose_lines"], kept[sid]["answers_since"]), (1, True), sid)
        self.assertEqual(max(store.attempt_numbers(p, "qa")), 2)
        for run in ("lint", "test"):
            self.assertEqual(max(store.attempt_numbers(p, run)), 2, run)
        n = max(store.attempt_numbers(p, "done-gate"))
        with open(os.path.join(p.attempt_dir("done-gate", n), "in", "leader-input.json"), encoding="utf-8") as f:
            reviews = {r["step"]: r for r in json.load(f)["done_gate"]["reviews"]}
        for sid in ("review-design", "review-tests", "review-audit"):
            self.assertEqual(reviews[sid].get("reused_from"), store.read_facts(p, sid, 1)["start_head"], sid)
        self.assertNotIn("reused_from", reviews["qa"])


WORLD_CLASSES = (WorldsOnFailFeature, WorldsOnFailEvidence, WorldsOnFailReview, WorldsOwnerFeature,
                 WorldsOwnerNetAndBug, WorldsLeaderRerun)


if __name__ == "__main__":
    unittest.main()
