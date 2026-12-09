"""1.2.0 R8b (plan-4-5 §3.1 R8b) — the `methods` feature switch: the analysis picks a method per kind of work from
the ones the engine narrowed for this repository, the plan-gate leader sees the picks, the later steps get the
procedures of the methods the Issue uses beyond the defaults.

Off     no features.methods (or written false, or stage 2): no in:methods.md anywhere, ac-format without
        `--fields methods`, the parse of before.
On      in:methods.md for the step that writes analysis.md (to pick from) and for each later step that reads it
        (the procedures), ac-format with `--fields methods`.
"""
import unittest
from unittest import mock

from gxengine import acparse, codes, driver, features, instructions, leader
from gxengine.policy import methods
from tests import s3_world as S

SPECS = S.SPECS
ON = {"methods": True}
GOLDEN = "\n## Methods\n\n- golden: the settings screen is checked against its golden like the other screens\n"


def built():
    """features.methods built (True since R8b's last commit; the tests pin both states — OnNotBuilt the other)."""
    return mock.patch.dict(features.KNOWN["methods"], built=True)


class Wiring(unittest.TestCase):
    def test_in_effect(self):
        from tests.test_test_change_switch import env_of
        for is_built in (False, True):
            for feats, stage, want in ((None, 4, False), ({"methods": False}, 4, False), (ON, 2, False),
                                       (ON, 3, True), (ON, 4, True)):
                with self.subTest(built=is_built, features=feats, stage=stage):
                    with mock.patch.dict(features.KNOWN["methods"], built=is_built):
                        env = env_of(feats, stage)
                        self.assertIs(driver._methods_on(env), want and is_built)
                        self.assertEqual(driver._methods_kw(env),
                                         {"methods": instructions.method_ids()} if want and is_built else {})


class Rows(unittest.TestCase):
    """leader.method_rows: the engine checks the picks against policy.methods.candidates — it judges nothing."""
    FACTS = {"paths": ["test/goldens/a.png"], "dependencies": [], "tags": []}

    def an(self, *picks, type_="feature"):
        return {"type": type_, "methods": [{"id": i, "kind": k, "why": "w"} for i, k in picks] or None}

    def test_default_picked_not_offered_not_applying(self):
        rows = {r["kind"]: r for r in leader.method_rows(self.FACTS, self.an(
            ("golden", "test"), ("state-transition", "design"), ("git-bisect", "bug")))}
        self.assertEqual(set(rows), {"test", "design", "bug"})
        self.assertEqual((rows["test"]["status"], rows["test"]["used"]), ("picked", "golden"))
        self.assertEqual((rows["design"]["status"], rows["design"]["used"]), ("not-offered", "skeleton"))
        self.assertEqual((rows["bug"]["status"], rows["bug"]["used"]), ("kind-not-applying", None))
        none = {r["kind"]: r for r in leader.method_rows(self.FACTS, self.an())}
        self.assertEqual({k: (r["status"], r["used"], r["picked"]) for k, r in none.items()},
                         {"test": ("default", "tdd", None), "design": ("default", "skeleton", None)})
        self.assertEqual(none["test"]["offered"], ["tdd", "golden"])


class Texts(unittest.TestCase):
    def test_pick(self):
        text = instructions.methods_pick_md({"paths": ["test/goldens/a.png"], "dependencies": None, "tags": None})
        self.assertTrue(text.startswith(instructions.METHODS_PICK_HEAD))
        self.assertIn("- `golden` — offered: the repository's facts make it true; when the repository has `goldens` "
                      "(yes)", text)
        self.assertIn("- `property-based` — not offered here; when the repository has `property-library` (unknown)",
                      text)
        self.assertIn("- `state-transition` — offered when your analysis makes it true", text)
        for kind in methods.table():
            self.assertIn(f"## {kind} — ", text)

    def test_use(self):
        rows = leader.method_rows({"paths": ["test/goldens/a.png"]},
                                  {"type": "feature", "methods": [{"id": "golden", "kind": "test", "why": "w"}]})
        text = instructions.methods_use_md(rows)
        self.assertIn("## test: `golden` (instead of `tdd`)", text)
        self.assertIn(methods.text("golden").rstrip(), text)
        self.assertNotIn(methods.text("skeleton").rstrip(), text)
        self.assertIsNone(instructions.methods_use_md(leader.method_rows({}, {"type": "feature", "methods": None})))


class Run(S.Stage3):
    """A stage-3 run of the feature template (design, implement, review read analysis.md)."""
    extra = {"test/goldens/settings.png": "png\n"}
    features = None

    def setUp(self):
        self.cfg = S.config(**({"features": self.features} if self.features is not None else {}))
        super().setUp()

    def go(self, analysis_text, ld=None):
        sess = self.sess(analyze=[{"write": {f"{SPECS}/analysis.md": analysis_text}, "structured": S.result()}])
        ld = ld or self.leader()
        rc = self.run3(ld, session=sess, acparse=acparse)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        return sess

    def in_files(self, step):
        return self.brief(step, 1)["in_files"]


class Off(Run):
    patched = True

    def test_no_file_no_field(self):
        ld = self.leader()
        with mock.patch.dict(features.KNOWN["methods"], built=self.patched):
            self.go(S.analysis() + GOLDEN, ld)
        self.assertTrue(all(c["request"].methods is None for c in ld.calls))
        for step in ("analyze", "design", "implement", "review"):
            self.assertNotIn(codes.InFile.METHODS.value, self.in_files(step), step)
        args = [c["plugin_args"] for c in self.runner.s3 if c["step"] == "ac-format"]
        self.assertTrue(args)
        self.assertTrue(all("--fields" not in a for a in args), args)


class OnNotBuilt(Off):
    features = ON
    patched = False


class On(Run):
    features = ON

    def test_pick_then_use(self):
        ld = self.leader()
        with built():
            sess = self.go(S.analysis() + GOLDEN, ld)
        req = next(c["request"] for c in ld.calls if c["situation"] == "plan-gate")
        self.assertEqual({r["kind"]: (r["status"], r["used"]) for r in req.methods},
                         {"test": ("picked", "golden"), "design": ("default", "skeleton")})
        self.assertIn(codes.InFile.METHODS.value, self.in_files("analyze"))
        pick = self.in_file("analyze", 1, codes.InFile.METHODS.value)
        self.assertTrue(pick.startswith(instructions.METHODS_PICK_HEAD))
        self.assertIn("`golden` — offered: the repository's facts make it true", pick)
        call = next(c for c in sess.calls if c["step"] == "analyze")
        self.assertIn("- `methods.md` — " + instructions.IN_FILE_NOTES[codes.InFile.METHODS.value], call["instruction"])
        for step in ("design", "implement", "review"):
            with self.subTest(step=step):
                self.assertIn(codes.InFile.METHODS.value, self.in_files(step))
                use = self.in_file(step, 1, codes.InFile.METHODS.value)
                self.assertTrue(use.startswith(instructions.METHODS_USE_HEAD))
                self.assertIn(methods.text("golden").rstrip(), use)
        args = [c["plugin_args"] for c in self.runner.s3 if c["step"] == "ac-format"]
        self.assertTrue(args and all(a[-2:] == ["--fields", "methods"] for a in args), args)

    def test_every_default_kept_no_file_after_analyze(self):
        with built():
            self.go(S.analysis())
        self.assertIn(codes.InFile.METHODS.value, self.in_files("analyze"))
        for step in ("design", "implement", "review"):
            self.assertNotIn(codes.InFile.METHODS.value, self.in_files(step), step)


class RepoMethod(Run):
    """1.4.0 P8: a repository's `method:test` contract override (features.repo-contracts on) — offered to analyze,
    accepted by ac-format, its text given to the later steps."""
    features = dict(ON, **{"repo-contracts": True})
    TEXT = "### Screenshot first\n\nTake the screen's screenshot before you change it.\n"

    def setUp(self):
        import json
        from gxengine import overrides as O
        e = {"id": "ov-1", "target": "method:test", "op": "add", "text": "text/method-shot-first.md",
             "against": {"plugin": "1.4.0", "sha256": O.plugin_sha("method:test")}, "why": "our screens break first",
             "by": "human"}
        self.extra = {"test/goldens/settings.png": "png\n",
                      O.MANIFEST_PATH: json.dumps({"format": 1, "entries": [e]}) + "\n",
                      f"{O.CONTRACTS_DIR}/text/method-shot-first.md": self.TEXT}
        super().setUp()

    def test_offered_picked_and_used(self):
        ld = self.leader()
        with built():
            self.go(S.analysis() + "\n## Methods\n\n- shot-first: the settings screen changes\n", ld)
        pick = self.in_file("analyze", 1, codes.InFile.METHODS.value)
        self.assertIn("- `shot-first` — this repository's method (contract ov-1), offered: our screens break first",
                      pick)
        req = next(c["request"] for c in ld.calls if c["situation"] == "plan-gate")
        self.assertEqual({r["kind"]: (r["status"], r["used"]) for r in req.methods},
                         {"test": ("picked", "shot-first"), "design": ("default", "skeleton")})
        args = [c["plugin_args"] for c in self.runner.s3 if c["step"] == "ac-format"]
        self.assertTrue(args and all(tuple(a[-2:]) == ("--repo-methods", "shot-first:test") for a in args), args)
        use = self.in_file("design", 1, codes.InFile.METHODS.value)
        self.assertIn(self.TEXT.rstrip(), use)
        self.assertEqual(methods.repo_methods(), [], "emptied when the run ends")


class Stage4Log(Run):
    """A stage-4 run: the work log gets stage4["methods"] on (the rows of the committed analysis), nothing off; the
    PR body's stage-4 dict never has it."""

    def run_on(self, feats):
        from tests import test_stage4_wiring as T4
        self.features = feats
        self.tearDown()
        self.setUp()
        self.runner, self.prbody = T4.Runner4(), T4.Prbody4()
        sess = self.sess(analyze=[{"write": {f"{SPECS}/analysis.md": S.analysis() + GOLDEN}, "structured": S.result()}])
        with built():
            rc = self.w.run(self.units(self.leader(), session=sess, acparse=acparse), stage=4, mode="attended")
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        return self.prbody

    def test_on_and_off(self):
        on = self.run_on(ON)
        self.assertTrue(on.logs)
        self.assertEqual([{r["kind"]: r["used"] for r in x["methods"]} for x in on.logs],
                         [{"test": "golden", "design": "skeleton"}] * len(on.logs))
        self.assertTrue(all("methods" not in x for x in on.stage4 if isinstance(x, dict)))
        off = self.run_on(None)
        self.assertTrue(off.logs)
        self.assertTrue(all("methods" not in x for x in off.logs))


class WorkLog(unittest.TestCase):
    """prbody: the work log's 「방법」 fold (stage4["methods"]) after 「모델·effort」; absent, the work log of before;
    the PR body never has it."""

    def test_fold(self):
        from gxengine import prbody
        from tests.test_stage4_pr_body import FULL, bug_body, bug_log
        rows = leader.method_rows({"tags": ["v1.0"]}, {"type": "bug", "methods": [
            {"id": "git-bisect", "kind": "bug", "why": "a regression | since v1.0"}]})
        log = bug_log(dict(FULL, methods=rows))
        self.assertEqual(bug_log(dict(FULL, methods=[])), bug_log(FULL))
        part = log.split(f"<summary>{prbody.METHODS_TITLE}")[1].split("</details>")[0]
        self.assertTrue(part.startswith(" — 2종 · 기본 아님 1개"), part[:40])
        self.assertIn("| bug | `git-bisect` | repro-first | `git-bisect` (고름) | a regression \\| since v1.0 |", part)
        self.assertIn("| test | `tdd` | tdd | 기본 | — |", part)
        self.assertLess(log.index("<summary>단계 이력"), log.index(f"<summary>{prbody.METHODS_TITLE}"))
        self.assertLess(log.index(f"<summary>{prbody.METHODS_TITLE}"), log.index("<summary>엔진 기록"))
        self.assertEqual(bug_body(dict(FULL, methods=rows)), bug_body(FULL))

    def test_kind_not_applying_says_why(self):
        """DC2: a pick of a kind this Issue does not have says so and that nothing is used — not "해당 없음" alone."""
        from tests.test_stage4_pr_body import FULL, bug_log
        rows = leader.method_rows({"paths": ["test/goldens/a.png"]}, {"type": "feature", "methods": [
            {"id": "git-bisect", "kind": "bug", "why": "v"}]})
        self.assertIn("| bug | — | — | `git-bisect` (이 이슈에 없는 종류의 일 → 쓰지 않음) | v |",
                      bug_log(dict(FULL, methods=rows)))


class ReplayVariant(unittest.TestCase):
    """replay_variants `methods`: a recorded analyze session as the engine writes it with features.methods on — the
    pick file in in/, in in_files and as the input list's last line; every other step is not applicable."""

    def setUp(self):
        import tempfile
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def run_variant(self, brief, facts=None):
        import json
        import os
        from gxengine import replay_variants
        in_dir = os.path.join(self.tmp, "s", "in")
        os.makedirs(in_dir, exist_ok=True)
        if facts is not None:
            with open(os.path.join(self.tmp, "s", replay_variants.METHOD_FACTS_FILE), "w") as f:
                json.dump(facts, f)
        got = replay_variants.get("methods")(json.loads(json.dumps(brief)), in_dir)[0]
        with open(os.path.join(in_dir, codes.InFile.METHODS.value), encoding="utf-8") as f:
            return got, f.read()

    def test_analyze_is_the_engine_s_text(self):
        import tests.test_role_text_v2 as RV
        from gxengine import replay_variants
        facts = {"paths": ["test/goldens/a.png"], "dependencies": None, "tags": []}
        for stage in (3, 4):
            with self.subTest(stage=stage):
                brief, _, f = RV.Variant().brief("start", "analyze", stage)
                got, text = self.run_variant(brief, facts)
                want = dict(f, in_files=f["in_files"] + [codes.InFile.METHODS.value])
                self.assertEqual(got["instruction"], instructions.build_instruction({"id": "analyze"}, want,
                                                                                    stage=stage))
                self.assertEqual(got["in_files"], want["in_files"])
                self.assertEqual(text, instructions.methods_pick_md(facts))
        self.assertIn("methods", replay_variants.REBUILT)
        self.assertIn("methods", replay_variants.names())

    def test_not_applicable(self):
        import tests.test_role_text_v2 as RV
        from gxengine import replay_variants
        for src, step_id in (("feature", "design"), ("feature", "review-tests"), ("feature", "implement")):
            with self.subTest(step=step_id), self.assertRaises(replay_variants.VariantError):
                self.run_variant(RV.Variant().brief(src, step_id)[0])

    def test_facts_of_a_checkout(self):
        import json
        import os
        from gxengine import gitops, history, replay
        from tests.helpers.gitrepo import GitRepo
        repo = GitRepo.create(self.tmp, files={"package.json": json.dumps({"dependencies": {"xstate": "5"}}),
                                               "a.ts": "x\n"}, with_remote=False)
        repo.git("tag", "v1")
        sha = repo.git("rev-parse", "HEAD").strip()
        git_dir = os.path.join(os.path.realpath(repo.path), ".git")
        ctx = gitops.GitContext(git_dir, git_dir, repo.path, repo.path, sha, None, None, base_env=repo.env)
        got = replay.method_facts_of(repo.path, {"base_sha": sha}, repo.env)
        self.assertEqual(got, history.method_facts_at(ctx, sha))
        self.assertEqual(got["dependencies"], ["xstate"])


class PlanGate(unittest.TestCase):
    """The plan gate's leader input and instruction: off (methods None) the ones of before; on the rows, schema-valid,
    and the generated section before "## Your answer"."""

    def setUp(self):
        import tests.test_leader_stage3 as L3

        class Case(L3.Stage3Case):
            def runTest(self):
                pass
        self.L3, self.case = L3, Case()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.w = L3.plan_world(self.case.tmp, type="feature")

    def instruction(self, req):
        inp, al = self.case.build(req)
        return inp, leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])

    def test_off(self):
        inp, text = self.instruction(self.L3.plan_request(self.w))
        self.assertNotIn("methods", inp["plan_gate"])
        self.assertNotIn(leader.METHODS_HEADING, text)

    def test_on(self):
        from gxengine import schema
        rows = leader.method_rows({"paths": ["test/goldens/a.png"]},
                                  {"type": "feature", "methods": [{"id": "golden", "kind": "test", "why": "w"},
                                                                  {"id": "git-bisect", "kind": "bug", "why": "v"}]})
        inp, text = self.instruction(self.L3.plan_request(self.w, methods=rows))
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["plan_gate"]["methods"], rows)
        self.assertEqual([(r["kind"], r["status"]) for r in rows],
                         [("design", "default"), ("test", "picked"), ("bug", "kind-not-applying")])
        self.assertIn(leader.methods_section(), text)
        self.assertLess(text.index(leader.METHODS_HEADING), text.index("## Your answer"))
        empty, _ = self.instruction(self.L3.plan_request(self.w, methods=[]))
        self.assertEqual(empty["plan_gate"]["methods"], [])


if __name__ == "__main__":
    unittest.main()
