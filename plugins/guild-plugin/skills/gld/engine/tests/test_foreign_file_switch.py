"""1.2.0 C1 — the ③-c switch allow-foreign-file (plan-e-3 §2.2 ③-c, §2.3 C1; direction §2).

With features.allow-foreign-file in effect (with features.disclosure, stage 3+):

  judge                               off (the engine of before)              on
  results.judge_role rule 7           check-failed foreign-output             a work step's foreign item is no failure:
  (foreign-output)                                                            policy.ownership.foreign_output rules it
                                                                              `disclose` (level 2, needs other-role-file)
  a review / judge / other step's     check-failed foreign-output             the same (no switched row for them)
  foreign item
  judge-outside (a judge writes       security stop                           the same — an absolute line
  outside its outputs)
  the disclosure report's owners      the paths THIS attempt changed that     + every item of the attempt's ownership
                                      another step owns                       fact (driver._disclosure_report)
  a foreign path the report does      —                                       fails as before (driver._foreign_unshown)
  not show
  the steps after the work step       —                                       a step that is no work role takes the
                                                                              blob the work attempt kept (facts
                                                                              ownership.disclosed) as a reference too
  testchange.apply owned refusal      refused (E10)                           not refused
  (E10)
  a red run naming the regression     back to reproduce / safety-net (F12)    back to the on_fail target when its
  test or the safety net                                                      contract writes code.change (the
                                                                              developer step); a document's owner
                                                                              is still sent to

R (A2) sends an undeclared other-role-file item back once; the done-gate leader judges what is left. No LLM, no
network; the Results classes use test_results' temp repository and fake claude.
"""

import functools
import types
import unittest
from unittest import mock

from gxengine import codes, driver, facts as F, gitops, statemachine, testchange
from gxengine import results as R
from gxengine.policy import disclosure as D
from gxengine.policy import ownership as O
from tests.helpers import fakes
from tests.helpers.switches import pinned
from tests import s3_world as S
from tests import test_policy_allowance as PA
from tests import test_policy_ownership as PO
from tests import test_results as TR

SW = (O.FOREIGN_FILE,)
CF = codes.CheckFailedReason
ANALYSIS = "docs/specs/42/analysis.md"


class Policy(unittest.TestCase):
    def setUp(self):
        self.bug = dict(PO.PROCS)["bug@3"]
        self.ctx = {"procedure": self.bug}

    def test_off_is_the_ruling_of_before(self):
        for ctx in (self.ctx, dict(self.ctx, switches=()), dict(self.ctx, switches=("allow-test-change",))):
            self.assertEqual(O.may_write("fix", "test/a_test.dart", ctx),
                             O.Ruling("return", "ownership.foreign-output", 3,
                                      "test/a_test.dart belongs to step reproduce", None))
            self.assertEqual(O.foreign_output("fix", "test/a_test.dart", "reproduce", ctx).verdict, "return")

    def test_on_a_work_step_discloses(self):
        on = dict(self.ctx, switches=SW)
        want = O.Ruling("disclose", "ownership.foreign-output", 2, "test/a_test.dart belongs to step reproduce",
                        D.OTHER_ROLE_FILE)
        self.assertEqual(O.may_write("fix", "test/a_test.dart", on), want)
        self.assertEqual(O.foreign_output("fix", "test/a_test.dart", "reproduce", on), want)

    def test_on_another_step_and_the_judge_scope_stay(self):
        on = dict(self.ctx, switches=SW)
        review = next(s for s in self.bug.steps if s.is_review)
        self.assertEqual(O.foreign_output(review, "test/a_test.dart", "reproduce", on).verdict, "return")
        self.assertEqual(O.may_write("analyze", "src/app.dart", on).rule, "ownership.judge-outside")
        self.assertEqual(O.may_write("analyze", "src/app.dart", on).verdict, "refuse")

    def test_the_switched_row_is_read(self):
        """The table's `rulings.foreign-output.switched` decides it (the switch name, the role class, the kind)."""
        t = O.table()["rulings"]["foreign-output"]["switched"]
        self.assertEqual(set(t), {O.FOREIGN_FILE})
        self.assertIn(O.FOREIGN_FILE, D.SWITCH_KINDS)
        self.assertEqual((t[O.FOREIGN_FILE]["kind"],), D.SWITCH_KINDS[O.FOREIGN_FILE])
        self.assertNotIn("switched", O.table()["rulings"]["judge-outside"])

    def test_foreign_kept(self):
        items = [{"path": "test/a_test.dart", "owner_step": "reproduce", "blob": "x"}]
        fix = self.bug.step("fix")
        self.assertEqual(R.foreign_kept(self.bug, fix, items), items)
        self.assertEqual(R.foreign_kept(self.bug, fix, items, ("allow-test-change",)), items)
        self.assertEqual(R.foreign_kept(self.bug, fix, items, SW), [])
        review = next(s for s in self.bug.steps if s.is_review)
        self.assertEqual(R.foreign_kept(self.bug, review, items, SW), items)


class Results(TR.Flow):
    """judge_role and the ownership reference in a temp repository: the developer step changes analyze's file."""

    def attempt_on(self, step_id, scenario, switches=SW):
        with mock.patch.object(R, "judge_role", functools.partial(R.judge_role, switches=switches)):
            return self.attempt(step_id, scenario)

    def test_off_fails_as_before(self):
        self.analyze_done()
        out, fx, dec = self.attempt_on("implement", fakes.scn("a-developer-foreign-output.json"), switches=())
        self.assertCheckFailed(out, dec, CF.FOREIGN_OUTPUT.value)

    def test_on_the_developer_passes_with_the_item_in_its_facts(self):
        self.analyze_done()
        out, fx, dec = self.attempt_on("implement", fakes.scn("a-developer-foreign-output.json"))
        self.assertEqual(out.status, "done", out)
        self.assertEqual(TR._without_blob(fx["ownership"]["foreign"]), [{"path": ANALYSIS, "owner_step": "analyze"}])

    def kept(self, fx, blob=None):
        head = gitops.head(self.ctx)
        at = gitops.blob(self.ctx, head, ANALYSIS)
        fx["ownership"]["disclosed"] = [{"path": ANALYSIS, "owner_step": "analyze",
                                         "blob": blob if blob is not None else at[1]}]
        self.owner["implement"] = fx

    def test_a_later_review_takes_the_kept_blob(self):
        self.analyze_done()
        out, fx, _ = self.attempt_on("implement", fakes.scn("a-developer-foreign-output.json"))
        self.assertEqual(out.status, "done", out)
        self.assertFalse(R.check_ownership(self.ctx, self.lay.procedure, self.state, "review", self.owner)["ok"],
                         "without the record the review is charged")
        self.kept(fx)
        self.assertEqual(R.check_ownership(self.ctx, self.lay.procedure, self.state, "review", self.owner),
                         {"ok": True, "foreign": []})
        own = R.check_ownership(self.ctx, self.lay.procedure, self.state, "implement", self.owner)
        self.assertFalse(own["ok"], "a work step is charged again: it discloses the item again")

    def test_another_blob_is_still_foreign(self):
        self.analyze_done()
        out, fx, _ = self.attempt_on("implement", fakes.scn("a-developer-foreign-output.json"))
        self.kept(fx, blob="0" * 40)
        own = R.check_ownership(self.ctx, self.lay.procedure, self.state, "review", self.owner)
        self.assertEqual(TR._without_blob(own["foreign"]), [{"path": ANALYSIS, "owner_step": "analyze"}])


class _Env(types.SimpleNamespace):
    def log(self, event, **fields):
        self.lines.append(dict(fields, event=event))


def env(stage=4, features=None):
    """1.2.0 K1: the switches `features` does not name are written off (tests.helpers.switches); the defaults:
    Driver.test_on_by_default."""
    feats = {"disclosure": True, O.FOREIGN_FILE: True} if features is None else features
    return _Env(stage=stage, config=S.config(features=pinned(feats)), lines=[], ctx=None)


WORK = types.SimpleNamespace(id="fix", role_class=codes.RoleClass.WORK.value, kind="role")
FOREIGN = [{"path": "test/a_test.dart", "owner_step": "reproduce", "blob": "o1"}]


def facts(foreign=FOREIGN):
    return {"end_head": "h" * 40, "ownership": {"ok": not foreign, "foreign": [dict(f) for f in foreign]}}


def report(*items, status="ok"):
    return {"status": status, "items": [dict({"status": D.UNDECLARED}, **i) for i in items]}


class Driver(unittest.TestCase):
    def test_the_switches(self):
        for stage, feats, want in ((4, None, SW), (3, None, SW), (2, None, ()), (4, {O.FOREIGN_FILE: True}, ()),
                                   (4, {"disclosure": True}, ()),
                                   (4, {"disclosure": True, "allow-test-change": True, O.FOREIGN_FILE: True},
                                    ("allow-test-change", O.FOREIGN_FILE))):
            with self.subTest(stage=stage, features=feats):
                e = env(stage, feats)
                self.assertEqual(driver._rule_switches(e), want)
                self.assertEqual(driver._foreign_file_disclosed(e), O.FOREIGN_FILE in want)
                self.assertEqual(driver._owned_switch_kw(e), {"switches": want} if O.FOREIGN_FILE in want else {})

    def test_on_by_default(self):
        """1.2.0 K1: settings without `features` — allow-foreign-file and disclosure are on by default."""
        e = _Env(stage=4, config=S.config(), lines=[], ctx=None)
        self.assertIn(O.FOREIGN_FILE, driver._rule_switches(e))
        self.assertIs(driver._foreign_file_disclosed(e), True)
        self.assertEqual(driver._owned_switch_kw(e), {"switches": driver._rule_switches(e)})

    def unshown(self, e, fx, rep, outcome=None, step=WORK):
        outcome = outcome or statemachine.Outcome("done")
        with mock.patch.object(driver, "_disclosure_computed", return_value=rep) as comp, \
                mock.patch.object(gitops, "blob", return_value=("100644", "k" * 40, b"x")):
            got = driver._foreign_unshown(e, step, 2, outcome, fx)
        return got, comp.call_count

    def test_off_or_nothing_to_look_at(self):
        done = statemachine.Outcome("done")
        for e, fx, step, outcome in ((env(features={}), facts(), WORK, done), (env(), facts([]), WORK, done),
                                     (env(), facts(), WORK, statemachine.Outcome("failed", code="check-failed")),
                                     (env(), None, WORK, done),
                                     (env(), facts(), types.SimpleNamespace(id="qa", role_class="judge"), done)):
            (out, rep), n = self.unshown(e, fx, report(), outcome, step)
            self.assertIs(out, outcome)
            self.assertIsNone(rep)
            self.assertEqual(n, 0)
            if fx:
                self.assertNotIn("disclosed", fx["ownership"])

    def test_shown_stays_done_and_is_kept(self):
        fx = facts()
        rep = report({"kind": D.OTHER_ROLE_FILE, "path": "test/a_test.dart"})
        (out, got), n = self.unshown(env(), fx, rep)
        self.assertEqual((out.status, got, n), ("done", rep, 1))
        self.assertEqual(fx["ownership"]["disclosed"],
                         [{"path": "test/a_test.dart", "owner_step": "reproduce", "blob": "k" * 40}])

    def test_a_rename_s_source_is_shown(self):
        fx = facts()
        (out, _), _ = self.unshown(env(), fx, report({"kind": D.OTHER_ROLE_FILE, "path": "test/b_test.dart",
                                                       "from": "test/a_test.dart"}))
        self.assertEqual(out.status, "done")

    def test_unshown_fails_as_before(self):
        for rep in (report(), report({"kind": D.TEST_MODIFIED, "path": "test/a_test.dart"}),
                    report({"kind": D.OTHER_ROLE_FILE, "path": "test/a_test.dart"}, status="failed")):
            with self.subTest(report=rep):
                e, fx = env(), facts()
                (out, got), _ = self.unshown(e, fx, rep)
                self.assertEqual((out.status, out.code, out.detail),
                                 ("failed", "check-failed", CF.FOREIGN_OUTPUT.value))
                self.assertEqual(list(out.errors), [R.foreign_error(f) for f in FOREIGN])
                self.assertIs(got, rep)
                self.assertNotIn("disclosed", fx["ownership"])
                self.assertIn("the disclosure report does not show", e.lines[-1]["note"])

    def test_r_takes_the_report_computed_once(self):
        e = env()
        e.state, e.proc = {"steps": [{"id": "fix"}]}, None
        e.units = types.SimpleNamespace(testchange=types.SimpleNamespace(allowed=lambda st: ()))
        rep = report({"kind": D.OTHER_ROLE_FILE, "path": "test/a_test.dart"})
        with mock.patch.object(driver, "_disclosure_computed", side_effect=AssertionError("computed twice")), \
                mock.patch.object(driver.statemachine, "return_undeclared", return_value="decision") as ret:
            got, sent = driver._disclosure_return(e, WORK, 1, statemachine.Outcome("done"), facts(), rep)
        self.assertIs(got, rep)
        self.assertEqual(sent[0].detail, CF.UNDECLARED_EXCEPTION.value)
        self.assertEqual(ret.call_args.kwargs["data"]["kinds"], [D.OTHER_ROLE_FILE])


class TestChange(unittest.TestCase):
    """E10: a file a step owns is never allowed — with allow-foreign-file in effect it is."""

    def apply(self, **kw):
        proc = PA._Proc(True, {PA.TEST: "net"})
        cfg = PA._Cfg({PA.TEST}, {PA.TEST})
        state = {"stop": {"status": "needs_human", "reason": "blocked", "step": "dev"}, "allowed_test_changes": []}
        with mock.patch.object(gitops, "head", lambda ctx: PA.HEAD), \
                mock.patch.object(gitops, "blob", lambda ctx, sha, p: PA.BLOBS["regular"]):
            testchange.apply(state, [PA.TEST], PA.NOTE, step="dev", procedure=proc, config=cfg,
                             ctx=types.SimpleNamespace(base_sha=PA.BASE), owned={}, now=PA.NOW, **kw)
        return state["allowed_test_changes"]

    def test_off_refused(self):
        for kw in ({}, {"switches": ()}, {"switches": ("allow-test-change",)}):
            with self.assertRaisesRegex(testchange.Refused, "owned by step 'net'"):
                self.apply(**kw)

    def test_on_allowed(self):
        self.assertEqual([r["path"] for r in self.apply(switches=SW)], [PA.TEST])


class RedRun(unittest.TestCase):
    """F12 (path-audit): `test` red on the regression test went back to reproduce — the developer, who must turn it
    green, never heard of it. With allow-foreign-file the contract decides: the developer writes code.change."""

    def setUp(self):
        from gxengine import contracts
        self.contracts = contracts
        self.bug = dict(PO.PROCS)["bug@3"]
        self.changed = ["test/widget_test.dart", "lib/main.dart", "docs/specs/42/diagnosis.md"]
        self.owned = {"reproduce": {"test/widget_test.dart": "o1"}}

    def test_the_contracts(self):
        for sid in ("implement", "fix", "transform", "fix-discovery"):
            self.assertTrue(self.contracts.writes_artifact(sid, driver.CODE_CHANGE), sid)
        for sid in ("reproduce", "safety-net", "analyze", "test", "nope"):
            self.assertFalse(self.contracts.writes_artifact(sid, driver.CODE_CHANGE), sid)

    def own(self, text, **kw):
        return R.run_failure_owner(self.bug, "test", [text], self.changed, owned=self.owned, **kw)

    def test_results(self):
        red = "test/widget_test.dart: Expected: <2> Actual: <1>\n"
        self.assertEqual(self.own(red), "reproduce", "the engine of before")
        self.assertIsNone(self.own(red, repaired=("reproduce",)), "the on_fail target: fix")
        doc = "docs/specs/42/diagnosis.md:3 warning\n"
        self.assertEqual(self.own(doc, repaired=("reproduce",)), "diagnose", "a document's owner is still sent to")
        self.assertEqual(self.own(red + doc, repaired=("reproduce",)), "diagnose")

    def driver_kw(self, features):
        import os
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp)
        with open(os.path.join(tmp, "run.log"), "w", encoding="utf-8") as f:
            f.write("test/widget_test.dart: Expected: <2>\n")
        seen = {}

        def fake(*a, **kw):
            seen.update(kw)
            return None
        e = env(features=features)
        e.proc, e.state = self.bug, {"steps": []}
        e.paths = types.SimpleNamespace(attempt_dir=lambda sid, n: tmp)
        e.units = types.SimpleNamespace(results=types.SimpleNamespace(
            RUN_LOG_SCAN_MAX=R.RUN_LOG_SCAN_MAX, run_failure_owner=fake, named_files=R.named_files,
            owned_files=lambda paths, proc: self.owned))
        fx = {"run": {"log_file": "run.log"}, "changed_files": [{"path": "test/widget_test.dart", "change": "added"}]}
        driver._run_failure_owner(e, self.bug.step("test"), 1, fx)
        return seen

    def test_driver(self):
        self.assertEqual(self.driver_kw(None).get("repaired"), ("reproduce",))
        self.assertNotIn("repaired", self.driver_kw({"disclosure": True}))
        self.assertNotIn("repaired", self.driver_kw({}))


from tests import test_disclosure as TD  # noqa: E402


class Owners(unittest.TestCase):
    """driver._disclosure_report: with allow-foreign-file in effect the owners hold every item of the attempt's
    ownership fact too — a foreign output this attempt did not touch (an earlier attempt changed it) is an
    other-role-file item; off, only what this attempt changed (test/a_test.dart, test-cases') is."""

    setUp = TD.Driver.setUp
    WORK = TD.Driver.WORK

    def other_role(self, features):
        import json
        import os
        with open(os.path.join(TD.FIX, "word_app-config.json"), encoding="utf-8") as f:
            raw = json.load(f)
        raw["features"] = pinned(features)                    # 1.2.0 K1: the rest written off
        self.env.config = TD.repoconfig.RepoConfig(raw)
        fx = dict(self.facts, ownership={"ok": False, "foreign": [
            {"path": "lib/a.dart", "owner_step": "design", "blob": None}]})
        with mock.patch.object(driver, "_bug_issue", return_value=None), \
                mock.patch.object(driver.resultsmod, "owned_files", return_value={}):
            rep = driver._disclosure_report(self.env, self.WORK, 1, fx)
        return sorted((i["path"], i["detail"]["owner"]) for i in rep["items"] if i["kind"] == D.OTHER_ROLE_FILE)

    def test_on_and_off(self):
        self.facts["attempt_files"] = [{"path": "test/a_test.dart", "old_blob": None, "new_blob": None}]
        self.assertEqual(self.other_role({"disclosure": True}), [("test/a_test.dart", "test-cases")])
        self.assertEqual(self.other_role({"disclosure": True, O.FOREIGN_FILE: True}),
                         [("lib/a.dart", "design"), ("test/a_test.dart", "test-cases")])


if __name__ == "__main__":
    unittest.main()


from tests import test_disclosure_public as DP  # noqa: E402


class ReplayVariant(DP.ReplayVariantTestChange):
    """replay_variants `allow-foreign-file` — a recorded done-gate session (switches off) turned into what the engine
    gives with features.disclosure and features.allow-foreign-file on: disclosure-on's input and the instruction leader
    makes with both (the other-role-file paragraph after "the diff and the facts win.") — byte for byte. Applicable to
    every done-gate session of stage 3+ (the replay's summary has no owners)."""

    ON = {"disclosure": True, O.FOREIGN_FILE: True}

    def test_the_variant_is_the_engine_with_the_switch_on(self):
        summ = D.summary(DP.report())
        for stage in (3, 4):
            with self.subTest(stage=stage):
                _, off, off_text = self.engine(stage, None)
                _, on, on_text = self.engine(stage, summ, self.ON)
                self.assertIn("**Another step's file** (`allow-foreign-file`)", on_text)
                brief, in_dir = self.session(off, off_text, summ)
                got, _ = DP.replay_variants.get(O.FOREIGN_FILE)(brief, in_dir)
                self.assertEqual(got["instruction"], on_text)
                with open(DP.os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
                    text = f.read()
                on["done_gate"]["commits"] = off["done_gate"].get("commits", on["done_gate"].get("commits"))
                if "commits" not in off["done_gate"]:
                    on["done_gate"].pop("commits", None)
                self.assertEqual(text, DP.json.dumps(on, ensure_ascii=False, indent=1) + "\n")

    def test_recorded_with_disclosure_on(self):
        """A session the engine recorded with features.disclosure on: only the paragraph and the sentences change."""
        summ = D.summary(DP.report())
        _, rec, rec_text = self.engine(4, summ, {"disclosure": True})
        _, on, on_text = self.engine(4, summ, self.ON)
        brief, in_dir = self.session(rec, rec_text, None)
        got, _ = DP.replay_variants.allow_foreign_file(brief, in_dir)
        self.assertEqual(got["instruction"], on_text)
        with open(DP.os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            self.assertEqual(DP.json.load(f), rec, "its own input, untouched")

    def test_not_applicable(self):
        _, off, text = self.engine(3, None)
        for inp, summ, t in ((dict(off, situation="plan-gate", done_gate=None), D.summary(DP.report()), text),
                             (dict(off, stage=2), D.summary(DP.report()), text), (off, None, text),
                             (off, D.summary(DP.report()), text.replace(DP.replay_variants.FOREIGN_PLACE, "x"))):
            brief, in_dir = self.session(inp, t, summ)
            with self.subTest(situation=inp["situation"], stage=inp["stage"]), \
                    self.assertRaises(DP.replay_variants.VariantError):
                DP.replay_variants.allow_foreign_file(brief, in_dir)

    def test_named_and_listed(self):
        self.assertIs(DP.replay_variants.get(O.FOREIGN_FILE), DP.replay_variants.allow_foreign_file)
        self.assertIn(O.FOREIGN_FILE, DP.replay_variants.NEEDS_SUMMARY)
        self.assertIn(O.FOREIGN_FILE, DP.replay_variants.names())

    def test_the_leader_paragraph(self):
        self.skipTest("test_policy_explain.On.test_the_foreign_file_texts")

    def test_the_test_change_variant_is_not_moved(self):
        """allow-test-change's explain_on reads no C1 rule (their off texts move only with allow-foreign-file)."""
        _, off, off_text = self.engine(4, None)
        self.assertEqual(DP.replay_variants.explain_on(off_text)[0].count("allow-foreign-file"), 0)
