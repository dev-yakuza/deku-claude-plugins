"""1.2.0 S4: facts.inputs (what an attempt read, by the artifact registry) and the stale-shadow log (behaviour
unchanged — the engine's resets are compared with the fingerprints and a different answer is only logged)."""

import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import artifacts as A, codes, driver, procedure as PR, schema, store
from tests import a_layout
from tests.helpers.switches import pinned

ISSUE = a_layout.ISSUE
SPECS = f"docs/specs/{ISSUE}"
FP1 = "sha256:" + "1" * 64
FP2 = "sha256:" + "2" * 64


def step(raw):
    return PR.Step(raw)


class InputsRecord(unittest.TestCase):
    def test_complete_only_without_unfingerprinted_inputs_and_without_the_tree(self):
        r = A.inputs_record({"spec.analysis": FP1, "diff.review": FP2})
        self.assertEqual(r, {"artifacts": {"diff.review": FP2, "spec.analysis": FP1}, "complete": True,
                             "not_fingerprinted": [], "tree": False})
        self.assertFalse(A.inputs_record({}, ["docs/x.md"])["complete"])
        self.assertFalse(A.inputs_record({"spec.analysis": FP1}, tree=True)["complete"])

    def test_compare(self):
        prev = A.inputs_record({"spec.analysis": FP1, "diff.review": FP1})
        self.assertEqual(A.compare(prev, {"spec.analysis": FP1, "diff.review": FP1}), (A.SAME, []))
        self.assertEqual(A.compare(prev, {"spec.analysis": FP1, "diff.review": FP2}), (A.CHANGED, ["diff.review"]))
        self.assertEqual(A.compare(prev, {"spec.analysis": FP1, "diff.review": FP1, "issue.text": FP1}),
                         (A.CHANGED, ["issue.text"]), "read now, not then")
        self.assertEqual(A.compare(prev, {"spec.analysis": FP1}), (A.CHANGED, ["diff.review"]), "read then, not now")
        self.assertEqual(A.compare(prev, {"spec.analysis": FP1}, ["diff.review"]), (A.UNKNOWN, []))
        self.assertEqual(A.compare(prev, {"spec.analysis": FP2}, ["diff.review"]), (A.CHANGED, ["spec.analysis"]),
                         "a known difference is enough")

    def test_no_usable_record_is_unknown_never_an_error(self):
        now = {"spec.analysis": FP1}
        for prev in (None, {}, "x", {"artifacts": now, "complete": False}, {"artifacts": None, "complete": True},
                     A.inputs_record(now, tree=True)):
            self.assertEqual(A.compare(prev, now), (A.UNKNOWN, []), prev)
        self.assertEqual(A.compare(A.inputs_record(now), None), (A.UNKNOWN, []))

    def test_default_is_loaded_once(self):
        self.assertIs(A.default(), A.default())


class InputsOf(unittest.TestCase):
    """artifacts.inputs_of through driver._inputs_of (documents by their git blob at the attempt's start HEAD)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lay = a_layout.Layout(self._tmp.name)
        self.lay.write(f"{SPECS}/analysis.md", "# analysis\n")
        self.lay.commit("analysis")
        self.head = self.lay.git("rev-parse", "HEAD").strip()

    def take(self, raw, in_texts=None, dirty=(), in_unknown=()):
        env = mock.Mock(ctx=self.lay.ctx, issue=ISSUE)
        return driver._inputs_of(env, step(raw), self.head, dirty, in_texts or {}, in_unknown=in_unknown)

    def test_a_judge_session_reading_registered_inputs_is_complete(self):
        rec, unknown = self.take({"id": "review", "role": "tech-lead",
                                  "inputs": ["in:review.diff", f"{SPECS}/analysis.md", f"{SPECS}/test-cases.md"]},
                                 {"review.diff": "diff\n", "issue.md": "issue\n"})
        blob = self.lay.git("rev-parse", f"HEAD:{SPECS}/analysis.md").strip()
        self.assertEqual(rec["artifacts"], {"diff.review": A.fingerprint_text("diff\n"),
                                            "issue.text": A.fingerprint_text("issue\n"),
                                            "spec.analysis": "blob:" + blob,
                                            "spec.test-cases": A.ABSENT})
        self.assertEqual((rec["complete"], rec["not_fingerprinted"], rec["tree"], unknown), (True, [], False, []))

    def test_what_has_no_fingerprint_is_named_and_the_record_is_not_complete(self):
        rec, unknown = self.take({"id": "design", "role": "tech-lead",
                                  "inputs": [f"{SPECS}/analysis.md", f"{SPECS}/design.md"]},
                                 {"leader-decision.md": "x", "mystery.md": "y"}, dirty=[f"{SPECS}/analysis.md"],
                                 in_unknown=["review.diff"])
        self.assertEqual(rec["not_fingerprinted"],
                         sorted([f"{SPECS}/analysis.md", f"{SPECS}/design.md", "in:mystery.md", "in:review.diff"]))
        self.assertEqual(list(rec["artifacts"]), ["leader.decision"])
        self.assertFalse(rec["complete"])
        self.assertEqual(unknown, ["spec.analysis", "diff.review"], "a dirty document and an in/ file not made")

    def test_steps_that_read_the_tree(self):
        for raw in ({"id": "implement", "role": "developer", "inputs": [f"{SPECS}/analysis.md"]},
                    {"id": "test", "run": "test"}, {"id": "ac", "run": "ac-coverage", "inputs": [f"{SPECS}/analysis.md"]},
                    {"id": "pr", "op": "create-pr", "inputs": [f"{SPECS}/analysis.md"]}):
            rec, _ = self.take(raw)
            self.assertEqual((rec["tree"], rec["complete"]), (True, False), raw["id"])

    def test_the_record_fits_the_facts_schema_and_old_records_still_do(self):
        rec, _ = self.take({"id": "review", "role": "tech-lead", "inputs": ["in:review.diff", f"{SPECS}/analysis.md"]},
                           {"review.diff": "d"})
        prop = schema.load_schema("facts")["properties"]["inputs"]
        self.assertEqual(schema.errors(rec, prop), [])
        self.assertNotIn("inputs", schema.load_schema("facts")["required"])
        for bad in (dict(rec, artifacts={"spec.analysis": "md5:x"}), dict(rec, artifacts={"Bad Id": FP1}),
                    {k: v for k, v in rec.items() if k != "tree"}):
            self.assertNotEqual(schema.errors(bad, prop), [], bad)


class DriverRecord(unittest.TestCase):
    """driver._attempt_inputs: the in/ folder as written, never an exception."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lay = a_layout.Layout(self._tmp.name)
        self.head = self.lay.git("rev-parse", "HEAD").strip()
        proc = PR.Procedure(json.loads(json.dumps(a_layout.PROCEDURE)))
        self.env = mock.Mock(proc=proc, paths=self.lay.ep, ctx=self.lay.ctx, issue=ISSUE)
        os.makedirs(self.lay.ep.in_dir("review", 1), exist_ok=True)
        store.write_in_file(self.lay.ep, "review", 1, "review.diff", "the diff\n")

    def fx(self):
        return {"start_head": self.head, "start_tree": {"clean": True, "dirty_files": []}}

    def test_the_in_folder_is_fingerprinted(self):
        rec = driver._attempt_inputs(self.env, "review", 1, self.fx())
        self.assertEqual(rec["artifacts"], {"diff.review": A.fingerprint_text("the diff\n")})
        self.assertTrue(rec["complete"])
        self.assertEqual(driver._attempt_inputs(self.env, "test", 1, self.fx())["tree"], True)

    def test_a_failure_leaves_no_record_and_raises_nothing(self):
        with mock.patch.object(A, "inputs_of", side_effect=RuntimeError("boom")):
            self.assertIsNone(driver._attempt_inputs(self.env, "review", 1, self.fx()))
        self.assertIsNone(driver._attempt_inputs(self.env, "review", 1, {}))          # no start_head
        self.assertIsNone(driver._attempt_inputs(self.env, "no-such-step", 1, self.fx()))


class ShadowEnv(unittest.TestCase):
    """An IssueEnv stand-in whose log is the real log.jsonl (validated against log-line)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lay = a_layout.Layout(self._tmp.name)
        self.head = self.lay.git("rev-parse", "HEAD").strip()
        ep = self.lay.ep
        self.env = mock.Mock(proc=PR.Procedure(json.loads(json.dumps(a_layout.PROCEDURE))), paths=ep,
                             ctx=self.lay.ctx, issue=ISSUE, stale_seen=set(),
                             log=lambda event, **f: store.append_log(ep, event, **f))
        self.facts = {}                                 # (step, attempt) → facts (store.read_facts stand-in)

    def lines(self):
        return [l for l in store.read_log(self.lay.ep) if l["event"] == codes.LogEvent.STALE_SHADOW.value]

    def finished(self, step_id, n, inputs, status="done"):
        self.facts[(step_id, n)] = {"outcome": {"status": status}, **({"inputs": inputs} if inputs else {})}

    def patched(self):
        def read_facts(paths, step_id, n):
            if (step_id, n) not in self.facts:
                raise FileNotFoundError(n)
            return self.facts[(step_id, n)]
        return mock.patch.multiple(store, read_facts=mock.Mock(side_effect=read_facts),
                                   attempt_numbers=mock.Mock(side_effect=lambda p, sid: sorted(
                                       n for (x, n) in self.facts if x == sid)))


class Writer(ShadowEnv):
    def test_one_line_per_step_and_finished_attempt_and_a_cap(self):
        driver._stale_shadow(self.env, "rerun", "review", 1, "run", A.SAME, attempt=2)
        driver._stale_shadow(self.env, "reverify", "review", 1, "reset", A.SAME)
        driver._stale_shadow(self.env, "review-reuse", "review", 2, "reuse", A.CHANGED, ["diff.review"] * 30)
        got = self.lines()
        self.assertEqual([(l["step"], l.get("attempt"), l["data"]["where"], l["data"]["since"]) for l in got],
                         [("review", 2, "rerun", 1), ("review", None, "review-reuse", 2)])
        self.assertEqual(len(got[1]["data"]["changed"]), driver.STALE_SHADOW_CHANGED_MAX)
        self.assertEqual(got[0]["data"], {"where": "rerun", "engine": "run", "artifacts": "same", "since": 1,
                                          "changed": []})
        for n in range(driver.STALE_SHADOW_MAX + 5):
            driver._stale_shadow(self.env, "rerun", "design", n + 1, "run", A.SAME)
        self.assertEqual(len(self.lines()), driver.STALE_SHADOW_MAX)

    def test_never_raises(self):
        self.env.log = mock.Mock(side_effect=OSError("disk"))
        driver._stale_shadow(self.env, "rerun", "review", 1, "run", A.SAME)
        self.env.stale_seen = None
        driver._stale_shadow(self.env, "rerun", "review", 1, "run", A.SAME)


class Rerun(ShadowEnv):
    REC = A.inputs_record({"diff.review": FP1, "spec.analysis": FP2})

    def run_(self, attempt, inputs):
        with self.patched():
            driver._shadow_rerun(self.env, "review", attempt, inputs)
        return self.lines()

    def test_the_same_artifacts_as_the_finished_attempt_is_a_line(self):
        self.finished("review", 1, self.REC)
        self.finished("review", 2, None, status="failed")         # a failed try in between is not compared
        got = self.run_(3, self.REC)
        self.assertEqual([(l["attempt"], l["data"]["since"], l["data"]["engine"], l["data"]["artifacts"])
                          for l in got], [(3, 1, "run", "same")])

    def test_no_line_when_the_engine_and_the_fingerprints_agree_or_cannot_be_compared(self):
        self.finished("review", 1, self.REC)
        self.assertEqual(self.run_(2, A.inputs_record({"diff.review": FP2, "spec.analysis": FP2})), [], "changed")
        self.assertEqual(self.run_(2, A.inputs_record({"diff.review": FP1, "spec.analysis": FP2}, tree=True)), [],
                         "not complete now")
        self.facts.clear()
        self.finished("review", 1, None)                           # an earlier engine's record: no inputs
        self.assertEqual(self.run_(2, self.REC), [])
        self.facts.clear()
        self.assertEqual(self.run_(1, self.REC), [], "the first attempt")
        self.finished("review", 1, self.REC, status="failed")
        self.assertEqual(self.run_(2, self.REC), [], "never finished")

    def test_a_rerun_for_a_check_a_rule_added_is_not_a_saving(self):
        self.finished("review", 1, self.REC)
        briefs = {1: {"role": "tech-lead", "checks": ["diff-review"]},
                  2: {"role": "tech-lead", "checks": ["diff-review", "rule-x"]}}
        with mock.patch.object(store, "read_brief_or_none", side_effect=lambda p, sid, n: briefs.get(n)):
            self.assertEqual(self.run_(2, self.REC), [])
            briefs[2] = dict(briefs[1])
            self.assertEqual(len(self.run_(2, self.REC)), 1, "the same contract: a saving candidate")

    def test_never_raises(self):
        with mock.patch.object(store, "attempt_numbers", side_effect=RuntimeError("boom")):
            driver._shadow_rerun(self.env, "review", 2, self.REC)
        driver._shadow_rerun(self.env, "review", 2, None)


class Now(ShadowEnv):
    """_shadow_now — reviewreuse's kept pass and §4.4-3's reset / keep against the fingerprints now."""
    REC = A.inputs_record({"diff.review": A.fingerprint_text("d1"), "issue.text": A.fingerprint_text("i")})

    def shadow(self, engine, texts, unknown=(), sid="review", where="review-reuse"):
        self.finished(sid, 1, self.REC)
        with self.patched(), mock.patch.object(driver, "_in_texts_now", return_value=(texts, list(unknown))):
            driver._shadow_now(self.env, where, self.env.proc.step(sid), self.head, engine, {})
        got = [(l["data"]["where"], l["data"]["engine"], l["data"]["artifacts"], l["data"]["since"],
                l["data"]["changed"]) for l in self.lines()]
        self.env.stale_seen.clear()
        return got

    def test_a_kept_pass_whose_inputs_changed(self):
        self.assertEqual(self.shadow("reuse", {"review.diff": "d2", "issue.md": "i"}),
                         [("review-reuse", "reuse", "changed", 1, ["diff.review"])])
        self.assertEqual(self.shadow("keep", {"review.diff": "d2", "issue.md": "i"}, where="reverify")[-1:],
                         [("reverify", "keep", "changed", 1, ["diff.review"])])

    def test_a_reset_whose_inputs_are_the_same(self):
        self.assertEqual(self.shadow("reset", {"review.diff": "d1", "issue.md": "i"}, where="reverify")[-1:],
                         [("reverify", "reset", "same", 1, [])])

    def test_agreement_and_unknown_write_nothing(self):
        before = len(self.lines())
        self.shadow("reuse", {"review.diff": "d1", "issue.md": "i"})
        self.shadow("reset", {"review.diff": "d2", "issue.md": "i"}, where="reverify")
        self.shadow("reset", {"issue.md": "i"}, unknown=["review.diff"], where="reverify")   # cannot tell
        self.shadow("keep", {"review.diff": "d1", "issue.md": "i"}, where="reverify")
        self.shadow("keep", {"review.diff": "d2"}, sid="test", where="reverify")              # a run step
        self.assertEqual(len(self.lines()), before)

    def test_never_raises(self):
        self.finished("review", 1, self.REC)
        with self.patched(), mock.patch.object(driver, "_in_texts_now", side_effect=RuntimeError("boom")):
            driver._shadow_now(self.env, "reverify", self.env.proc.step("review"), self.head, "reset", {})
        self.assertEqual(self.lines(), [])

    def test_the_texts_now_are_the_texts_a_new_attempt_gets(self):
        """_in_texts_now makes what _write_in_files writes (the names it can make without a side effect)."""
        self.lay.write("src/a.py", "x = 3  # review me\n")
        self.lay.commit("work")
        head = self.lay.git("rev-parse", "HEAD").strip()
        env = self.env
        env.issue_md = "# Issue 42\n\nreview me\n"
        env.issue_data = {"number": ISSUE, "title": "review me", "body": "x = 3", "comments": []}
        env.config = {"features": pinned()}     # 1.2.0 K1: slim-review-diff (on by default) written off — on: below
        review = env.proc.step("review")
        written = driver._write_in_files(env, review, 1, head)
        texts, unknown = driver._in_texts_now(env, review, head, {})
        self.assertEqual((sorted(texts), unknown), (sorted(written), []))
        for name in written:
            with open(os.path.join(self.lay.ep.in_dir("review", 1), name), encoding="utf-8") as f:
                self.assertEqual(texts[name], f.read(), name)
        design = env.proc.step("design")                  # failure-summary / git-history: not made now
        self.assertEqual(driver._in_texts_now(env, design, head, {})[1], [])
        analyze = env.proc.step("analyze")
        self.assertEqual(driver._in_texts_now(env, analyze, head, {})[1], ["github-facts.md"])

    def test_with_the_slim_review_diff_the_texts_now_are_still_the_written_ones(self):
        """1.2.0 D6s: with features.slim-review-diff on, _in_texts_now slims review.diff the way _write_in_files does
        (the cache keeps the branch's diff, shared by steps; the slim copy is per step), so the fingerprint of a
        finished review's in/review.diff and the one made now agree — and a step the slim diff is not for gets the
        whole diff from the same cache."""
        self.lay.write("src/a.py", "x = 3  # review me\n")
        self.lay.write(f"{SPECS}/analysis.md", "# analysis\n\nAC 1 changed\n")
        self.lay.commit("work")
        head = self.lay.git("rev-parse", "HEAD").strip()
        env = self.env
        env.issue_md = "# Issue 42\n"
        env.issue_data = {"number": ISSUE, "title": "review me", "body": "x = 3", "comments": []}
        env.config = {"features": {"slim-review-diff": True}}
        base_review = env.proc.step("review")             # D6s2: only the review's own document inputs leave the diff
        raw = base_review.to_json()
        raw["inputs"] = list(raw.get("inputs", [])) + [f"{SPECS}/analysis.md"]
        review = PR.Step(raw)
        own = PR.Step({"id": "own", "role": "tester", "inputs": ["in:review.diff"], "outputs": [],
                       "checks": ["repo-own-check"]})
        env.state = {"steps": [{"id": "review"}, {"id": "own"}]}
        self.assertTrue(review.checks and driver._slim_review_diff(env, review))
        driver._write_in_files(env, review, 1, head)
        with open(os.path.join(self.lay.ep.in_dir("review", 1), "review.diff"), encoding="utf-8") as f:
            written = f.read()
        self.assertTrue(written.startswith("Left out of this diff: this Issue's documents under "), written[:120])
        self.assertIn("x = 3", written)
        self.assertNotIn(f"diff --git a/{SPECS}/", written)
        cache = {}
        self.assertEqual(driver._in_texts_now(env, review, head, cache)[0]["review.diff"], written)
        whole = driver._in_texts_now(env, own, head, cache)[0]["review.diff"]
        self.assertIn(f"diff --git a/{SPECS}/analysis.md", whole)
        self.assertEqual(driver._in_texts_now(env, review, head, cache)[0]["review.diff"], written)


if __name__ == "__main__":
    unittest.main()
