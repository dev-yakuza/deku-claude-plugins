"""1.2.0 L9 (plan-4-5 §3.2, token-split S2): features.delta-review — a review that runs again after a pass reads the
change since that pass.

  Helpers   reviewreuse: which reruns may be delta sessions, the size rule, the answers added since, the two text
            files (previous-result.json, changed-since.md)
  Section   instructions.delta_section and its place in build_instruction (absent `delta`: the text of before)
  World     the real engine (test_return_edges' world): the done gate sends the developer back, the reviews that
            passed run again as delta sessions (qa — a review with outputs — whole), the done gate reads the whole
            diff (guard 1); the replay variant delta-review on the switch-off form of those sessions gives the
            engine's in/ files and instruction byte for byte, and `replay plan --after-pass` picks them
"""

import json
import os
import shutil
import tempfile
import unittest

from gxengine import codes, instructions, replay, replay_variants as V, reviewreuse as R, schema, store
from tests import test_return_edges as RE
from tests import z_world as Z
from tests.helpers.switches import pinned

H1, H2 = "a" * 40, "b" * 40


def verdict(reason, **data):
    return R.Verdict(False, reason, **dict({"from_head": H1}, **data))


class Helpers(unittest.TestCase):
    def test_only_a_change_in_scope_after_a_pass_is_a_delta(self):
        for reason in (R.R_INPUT, R.R_SCOPE, R.R_PROSE_LINES):
            with self.subTest(reason=reason):
                self.assertTrue(R.delta(verdict(reason)))
        for reason in (R.R_NO_PREVIOUS, R.R_OUTPUTS, R.R_RETURNED, R.R_SAME, R.R_BASE, R.R_IN_FILE, R.R_UNKNOWN_IN,
                       R.R_CHANGES_UNKNOWN):
            with self.subTest(reason=reason):
                self.assertFalse(R.delta(verdict(reason)))
        self.assertFalse(R.delta(R.Verdict(True, R.REUSED, from_head=H1)), "a kept pass runs no session")
        self.assertFalse(R.delta(R.Verdict(False, R.R_SCOPE)), "no start HEAD of the pass")
        self.assertFalse(R.delta(R.Verdict(False, R.R_SCOPE, from_head="abc")))
        self.assertFalse(R.delta(None))

    def test_the_interdiff_is_small(self):
        whole = "x" * 100
        self.assertTrue(R.delta_small("y" * 50, whole))
        self.assertFalse(R.delta_small("y" * 51, whole), "above DELTA_SHARE_MAX of the whole diff")
        self.assertFalse(R.delta_small("", whole), "nothing to judge")
        self.assertFalse(R.delta_small("  \n", whole))
        self.assertFalse(R.delta_small(None, whole))
        self.assertFalse(R.delta_small("y", None))

    def test_answers_since(self):
        prev = "# Leader decisions\n\n- 1: rerun\n"
        now = prev + "- 2: approve\n"
        self.assertEqual(R.answers_since(prev, now), "- 2: approve\n")
        self.assertEqual(R.answers_since(prev, prev), "")
        self.assertEqual(R.answers_since(R.NO_DECISION_TEXT, now), now)
        self.assertIsNone(R.answers_since(prev, "rewritten\n"))
        self.assertIsNone(R.answers_since(None, now))

    def test_previous_result(self):
        res = {"verdict": "pass", "findings": [{"severity": "minor", "file": "a.py", "line": 3, "text": "é"}],
               "reviewed": ["a.py"]}
        got = json.loads(R.previous_result_text(2, H1, res))
        self.assertEqual(got, {"attempt": 2, "head": H1, "result": res})
        self.assertIn("é", R.previous_result_text(2, H1, res), "UTF-8 as is")

    def test_changed_since(self):
        d = {"from_attempt": 1, "from_head": H1, "reason": R.R_SCOPE}
        rows = [("M", "src/app.py", None), ("R", "src/new.py", "src/old.py"), ("A", "docs/x.md", None)]
        work = [{"step": "implement", "attempt": 2, "paths": ["src/app.py", "src/old.py"]},
                {"step": "fix", "attempt": 1, "paths": ["src/app.py"]}]
        md = R.changed_since_md(d, H2, rows, work, "- 2: rerun implement\n")
        self.assertIn(f"Your pass: attempt 1 at HEAD `{H1}`. This attempt: HEAD `{H2}`.", md)
        self.assertIn("- M `src/app.py` — `fix` attempt 1, `implement` attempt 2", md, "by step, then attempt")
        self.assertIn("- R `src/old.py` → `src/new.py` — `implement` attempt 2", md)
        self.assertIn("- A `docs/x.md` — no step attempt since your pass recorded it (an engine commit)", md)
        self.assertTrue(md.endswith("- 2: rerun implement\n"))
        self.assertIn("None.", R.changed_since_md(d, H2, [], [], ""))
        self.assertIn("- none committed", R.changed_since_md(d, H2, [], [], ""))
        self.assertIn("Not known", R.changed_since_md(d, H2, rows, [], None))
        many = [("M", f"f{i}", None) for i in range(R.CHANGED_SINCE_PATHS_MAX + 3)]
        self.assertIn("- … 3 more", R.changed_since_md(d, H2, many, [], ""))

    def test_the_files_are_engine_inputs_of_stage_3(self):
        self.assertEqual(R.DELTA_FILES, ("review.interdiff", "previous-result.json", "changed-since.md"))
        self.assertLessEqual(set(R.DELTA_FILES), set(codes.InFile.values()))
        self.assertLessEqual(set(R.DELTA_FILES), set(codes.STAGE3_IN_FILES))
        self.assertEqual((V.DELTA_FILES, V.DELTA_REVIEW), (R.DELTA_FILES, R.DELTA_SWITCH), "replay_variants' copies")
        self.assertEqual(set(R.DELTA_REASONS),
                         set(schema.load_schema("brief")["properties"]["delta"]["properties"]["reason"]["enum"]))


STEP = {"id": "review-tests", "kind": "role", "checks": ["test-quality"]}


def fields(**over):
    f = {"issue": 7, "attempt": 2, "role": "review-tests", "role_class": "judge", "inputs": ["docs/specs/7/analysis.md"],
         "in_dir": "/eh/in", "in_files": ["review.diff", "leader-decision.md"], "outputs": [], "checks": ["test-quality"],
         "rule_checks": [], "facts": {}, "returned": None, "reentry": None}
    f.update(over)
    return f


class Section(unittest.TestCase):
    D = {"from_attempt": 1, "from_head": H1, "reason": R.R_SCOPE}

    def test_the_section(self):
        s = instructions.delta_section(self.D, ["review.diff"])
        self.assertTrue(s.startswith(instructions.DELTA_HEADING + "\n\n"))
        for name in R.DELTA_FILES:
            self.assertIn(f"- `{name}` — ", s)
        self.assertIn(f"Attempt 1 of this step passed at HEAD `{H1}`.", s)
        self.assertIn("`review.diff` is still the whole branch's diff.", s)
        self.assertIn("The done gate reads the whole diff at the final HEAD.", s)
        self.assertIn("in the files themselves.", instructions.delta_section(self.D, []))

    def test_after_the_inputs_and_absent_without_delta(self):
        before = instructions.build_instruction(STEP, fields(), stage=3)
        self.assertNotIn(instructions.DELTA_HEADING, before)
        files = ["review.diff", "leader-decision.md", *R.DELTA_FILES]
        got = instructions.build_instruction(STEP, fields(in_files=files, delta=self.D), stage=3)
        sec = instructions.delta_section(self.D, files)
        self.assertEqual(got.count(sec), 1)
        self.assertLess(got.index("- `changed-since.md`"), got.index(sec))
        self.assertLess(got.index(sec), got.index("### Outputs"))
        self.assertEqual(got.replace(sec + "\n\n", ""), instructions.build_instruction(
            STEP, fields(in_files=files), stage=3), "the section and the three names are all it adds")

    def test_the_brief_field(self):
        sch = schema.load_schema("brief")["properties"]["delta"]
        self.assertEqual(sch["required"], ["from_attempt", "from_head", "reason"])
        self.assertFalse(sch["additionalProperties"])


class Switch(unittest.TestCase):
    def test_on_by_default(self):
        """1.2.0 K1: delta-review is on by default — with no settings driver._delta_review goes past the switch to the
        rerun; written false (or stage 1-2) it is (None, None), the whole review of before."""
        import types
        from unittest import mock
        from gxengine import driver

        class Reached(Exception):
            pass
        step, rerun = types.SimpleNamespace(id="review-tests"), types.SimpleNamespace(data={}, reason=R.R_SCOPE)
        with mock.patch.object(driver.reviewreuse, "delta", return_value=True), \
                mock.patch.object(driver, "_sstate", side_effect=Reached):
            for cfg, stage, reached in ((None, 3, True), (Z.config3(), 4, True),
                                        (Z.config3({"features": {R.DELTA_SWITCH: False}}), 3, False),
                                        (None, 2, False)):
                env = types.SimpleNamespace(config=cfg, stage=stage)
                with self.subTest(cfg=cfg, stage=stage):
                    if reached:
                        with self.assertRaises(Reached):
                            driver._delta_review(env, step, "h", rerun)
                    else:
                        self.assertEqual(driver._delta_review(env, step, "h", rerun), (None, None))


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class World(unittest.TestCase):
    go = RE.WorldRun.go
    assert_own_changes = RE.WorldRun.assert_own_changes
    assert_inputs_recorded = RE.WorldRun.assert_inputs_recorded

    def test_the_reviews_after_a_done_gate_rerun_are_delta_sessions(self):
        # 1.2.0 K1: every other switch on by default written off — the world's scripted sessions are of before
        self.go("feature", "done-gate", "implement", "leader",
                cfg=Z.config3({"features": pinned({R.DELTA_SWITCH: True})}))
        p = self.w.paths()
        starts = {l["step"]: l["data"] for l in self.w.log()
                  if l["event"] == "attempt-start" and l["step"] in RE.REVIEWS and l["attempt"] == 2}
        for sid in ("review-design", "review-tests", "review-audit"):
            with self.subTest(step=sid):
                first = store.read_facts(p, sid, 1)["start_head"]
                self.assertEqual((starts[sid]["rerun_reason"], starts[sid]["delta_from"]), (R.R_SCOPE, first))
                brief = store.read_brief_or_none(p, sid, 2)
                self.assertEqual(brief["delta"], {"from_attempt": 1, "from_head": first, "reason": R.R_SCOPE})
                self.assertEqual(brief["in_files"][-3:], list(R.DELTA_FILES))
                self.assertIn(instructions.delta_section(brief["delta"], brief["in_files"]), brief["instruction"])
                d = p.in_dir(sid, 2)
                inter, whole = _read(os.path.join(d, "review.interdiff")), _read(os.path.join(d, "review.diff"))
                self.assertIn("src/app.py", inter)
                self.assertNotIn(Z.SPECS + "/analysis.md", inter, "the analysis did not change since the pass")
                self.assertIn(Z.SPECS + "/analysis.md", whole, "review.diff stays the whole branch's")
                prev = json.loads(_read(os.path.join(d, "previous-result.json")))
                self.assertEqual((prev["attempt"], prev["head"], prev["result"]["verdict"]), (1, first, "pass"))
                since = _read(os.path.join(d, "changed-since.md"))
                self.assertIn("`src/app.py` — `implement` attempt 2", since)
                self.assertNotIn("None.", since, "the done gate's rerun answer was added since")
        self.assertNotIn("delta_from", starts["qa"], "a review with outputs reads the whole diff")
        self.assertNotIn("delta", store.read_brief_or_none(p, "qa", 2))
        n = max(store.attempt_numbers(p, "done-gate"))
        gate = _read(os.path.join(p.attempt_dir("done-gate", n), "in", "review.diff"))
        self.assertIn(Z.SPECS + "/analysis.md", gate, "guard 1: the done gate reads the whole diff")
        self.replay_gives_the_engine_s_bytes(p)

    def replay_gives_the_engine_s_bytes(self, p):
        """The records copied, each delta session put back to its switch-off form (no delta files, no `delta`, the
        instruction without the section): the variant gives the engine's in/ files and instruction again."""
        tmp = tempfile.mkdtemp(dir=self.w.tmp)
        records = os.path.join(tmp, "records")
        root = os.path.dirname(os.path.dirname(os.path.dirname(p.issue_dir)))
        shutil.copytree(root, records)
        idir = os.path.join(records, os.path.relpath(p.issue_dir, root))
        repo = os.path.relpath(os.path.dirname(p.issue_dir), root)
        cands, _ = replay.scan(records, after_pass=True)
        self.assertEqual({(c["step"], c["attempt"], c["after_pass"]) for c in cands},
                         {(s, 2, 1) for s in RE.REVIEWS}, "--after-pass: the four reviews that ran again")
        for sid in ("review-design", "review-tests", "review-audit", "qa"):
            with self.subTest(step=sid):
                folder = os.path.join(idir, "runs", sid, "2")
                with open(os.path.join(folder, "brief.json"), encoding="utf-8") as f:
                    on = json.load(f)
                files = {n: _read(os.path.join(folder, "in", n)) for n in R.DELTA_FILES
                         if os.path.exists(os.path.join(folder, "in", n))}
                if on.get("delta"):
                    off = dict(on, in_files=on["in_files"][:-3])
                    off.pop("delta")
                    off["instruction"] = on["instruction"].replace(
                        instructions.delta_section(on["delta"], on["in_files"]) + "\n\n", "")
                    for n in R.DELTA_FILES:
                        os.remove(os.path.join(folder, "in", n))
                    with open(os.path.join(folder, "brief.json"), "w", encoding="utf-8") as f:
                        json.dump(off, f)
                item = replay.candidate(repo, Z.ISSUE, f"runs/{sid}/2", folder)
                r = replay.Runner(self.w.environ, variant=V.DELTA_REVIEW, records=records,
                                  checkouts={repo: self.w.repo.path})
                sdir = os.path.join(tmp, sid)
                row, got = r.prepare(1, item, sdir)
                if not on.get("delta"):
                    self.assertIsNone(got)
                    self.assertIn("review-with-outputs", row["status"])
                    continue
                self.assertIsNotNone(got, row)
                for n in R.DELTA_FILES:
                    self.assertEqual(_read(os.path.join(sdir, "in", n)), files[n], n)
                text = got[0]["instruction"].replace(os.path.join(sdir, "in"), on["in_dir"])
                self.assertEqual(text, on["instruction"])
                self.assertEqual(got[0]["delta"], on["delta"])
                self.assertEqual(got[0]["in_files"], on["in_files"])
        # an engine before 1.1.12 ran it again for leader-decision.md (answers appended): today's decide → delta
        brief = json.loads(_read(os.path.join(idir, "runs", "review-tests", "2", "brief.json")))
        item = replay.candidate(repo, Z.ISSUE, "runs/review-tests/2", os.path.join(idir, "runs", "review-tests", "2"))
        log = os.path.join(idir, "log.jsonl")
        lines = _read(log).splitlines()
        for reason, detail, applies in ((R.R_IN_FILE, {"file": "leader-decision.md"}, True),
                                        (R.R_IN_FILE, {"file": "repro-evidence.md"}, False),
                                        (R.R_SAME, {}, False), (None, None, True)):
            with self.subTest(reason=reason, detail=detail):
                out = []
                for line in lines:
                    ev = json.loads(line)
                    if (ev.get("event"), ev.get("step"), ev.get("attempt")) == ("attempt-start", "review-tests", 2):
                        ev["data"] = {k: v for k, v in ev["data"].items() if not k.startswith("rerun_")}
                        if reason:
                            ev["data"].update(rerun_reason=reason, rerun_detail=detail)
                    out.append(json.dumps(ev))
                with open(log, "w", encoding="utf-8") as f:
                    f.write("\n".join(out) + "\n")
                got = replay.delta_of(item, self.w.repo.path, brief)
                self.assertEqual("skip" not in got, applies, got.get("skip"))
                if applies:
                    self.assertEqual(got["delta"]["reason"], R.R_SCOPE)
                    self.assertEqual(got["assumed"], reason or "none recorded")


if __name__ == "__main__":
    unittest.main()
