"""1.2.0 RV1 — the replay's rebuilt instruction (replay.rebuilt_instruction, replay_variants.REBUILT).

The defect: the variants role-text-v2 and stage-select took a recorded session only when its frame and task were
today's texts byte for byte, so 1 of 73 recorded analyze sessions qualified — every frame / task change since a record
(the engine's name, a new rule paragraph) left it out. Now the control `rebuilt` and those variants run on the
instruction this engine writes again from the record's inputs; the recorded text is the original's only."""

import json
import os
import tempfile
import unittest

from gxengine import codes, instructions, replay, replay_variants
from tests.test_role_text_v2 import ON, _fields

V = replay_variants


def older(text):
    """`text` as an older engine wrote it: the frame named the experimental engine (a real change of 11-29)."""
    new = "of the Guild engine"
    assert new in text, "the frame's first sentence moved — pick another older wording"
    return text.replace(new, "of the gx engine (the experimental Guild)", 1)  # old-channel: an older engine's frame


class Records(unittest.TestCase):
    """A records folder of one Issue: a role session (stage 4: escalation in its brief, the Issue's leader input
    says 4) and a done-gate leader session."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.issue = os.path.join(os.path.realpath(self._tmp.name), "records", "acme", "app", "42")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, name, obj):
        d = os.path.join(self.issue, rel)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            json.dump(obj, f)
        return d

    def role(self, src, step_id, stage=4, rich=False, text=None):
        raw = (instructions.load_start_procedure(stage) if src == "start"
               else instructions.load_default_template(src, stage))
        step = [s for s in raw["steps"] if s["id"] == step_id][0]
        f = _fields(step, stage, rich)
        f["in_dir"] = os.path.join(self.issue, "runs", step_id, "1", "in")
        rec = text(instructions.build_instruction({"id": step_id}, f, stage=stage)) if text else \
            instructions.build_instruction({"id": step_id}, f, stage=stage)
        brief = dict(f, kind="role", step=step_id, instruction=rec,
                     session={"model": "sonnet", "escalation": {"base": {}}})
        folder = self.write(f"runs/{step_id}/1", "brief.json", brief)
        item = {"dir": folder, "folder": f"runs/{step_id}/1"}
        return item, brief, f

    def leader_input(self, stage, rel="runs/done-gate/1", **extra):
        return self.write(f"{rel}/in", "leader-input.json", dict({"stage": stage}, **extra))

    def test_a_role_session_of_an_older_text(self):
        self.leader_input(4)
        new_in = "/replay/run/sessions/1/in"
        for src, step_id in (("start", "analyze"), ("feature", "review-tests"), ("feature", "review-design"),
                             ("feature", "design"), ("bug", "diagnose"), ("feature", "qa")):
            for rich in (False, True):
                with self.subTest(step=step_id, rich=rich):
                    item, brief, f = self.role(src, step_id, rich=rich, text=older)
                    want = instructions.build_instruction({"id": step_id}, dict(f, in_dir=new_in), stage=4)
                    got = replay.rebuilt_instruction(item, brief, brief["instruction"], new_in, None)
                    self.assertEqual(got, want)
                    self.assertNotEqual(brief["instruction"].replace(f["in_dir"], new_in), want)
                    # before RV1 the variant refused the recorded text; on the rebuilt one it is the engine's
                    with self.assertRaises(V.VariantError):
                        V.role_text_v2(json.loads(json.dumps(brief)), new_in)
                    on = V.role_text_v2(dict(json.loads(json.dumps(brief)), instruction=got), new_in)[0]
                    self.assertEqual(on["instruction"], instructions.build_instruction(
                        {"id": step_id}, dict(f, in_dir=new_in, checks=on["checks"]), stage=4, switches=ON))

    def test_outside_checks_come_from_the_base_settings(self):
        self.leader_input(4)
        item, brief, f = self.role("feature", "review-tests")
        cfg = {"outside_checks": [{"name": "device", "what": "a real phone", "cmd": "flutter drive"}]}
        got = replay.rebuilt_instruction(item, brief, brief["instruction"], f["in_dir"], cfg)
        self.assertIn("### Checks a person runs outside the engine", got)
        self.assertEqual(got, instructions.build_instruction({"id": "review-tests"}, f, stage=4,
                                                             outside_checks=cfg["outside_checks"]))

    def test_recorded_stage(self):
        item, brief, f = self.role("feature", "review-tests", stage=3)
        self.assertIsNone(replay.recorded_stage(item, brief), "no leader input of the Issue names a stage")
        with self.assertRaises(replay.ReplayError):
            replay.rebuilt_instruction(item, brief, brief["instruction"], f["in_dir"], None)
        self.leader_input(3)
        self.assertEqual(replay.recorded_stage(item, brief), 3)
        self.assertEqual(replay.rebuilt_instruction(item, brief, brief["instruction"], f["in_dir"], None),
                         brief["instruction"], "a record of today's engine is written again byte for byte")
        self.leader_input(4, rel="leader/1")
        self.assertIsNone(replay.recorded_stage(item, brief), "two stages: unknown")
        self.assertEqual(replay.recorded_stage(item, dict(brief, session={})), 2, "no escalation: stage 1-2")

    def test_a_leader_session(self):
        f = {"issue": 42, "step": "done", "attempt": 1, "in_dir": os.path.join(self.issue, "runs/done-gate/1/in"),
             "in_files": ["leader-input.json"], "docs": ["docs/specs/42/analysis.md"]}
        today = instructions.build_leader_instruction(codes.StopReason.DONE_GATE.value, f, stage=4)
        call = V.THIS_CALL
        rec_call = today.split(call, 1)[1] + "\n## Your answer\n\nas recorded\n"
        recorded = older(today.split(call, 1)[0]) + call + rec_call
        folder = self.leader_input(4, done_gate={})
        brief = {"leader": {"situation": codes.StopReason.DONE_GATE.value}, "instruction": recorded}
        item = {"dir": os.path.dirname(folder), "folder": "runs/done-gate/1"}
        self.assertEqual(replay.recorded_stage(item, brief), 4)
        got = replay.rebuilt_instruction(item, brief, recorded, f["in_dir"], None)
        self.assertEqual(got, today.split(call, 1)[0] + call + rec_call, "today's frame and task, the call as recorded")
        # recorded with features.disclosure on: the section stays
        self.leader_input(4, done_gate={"disclosure": {}})
        got = replay.rebuilt_instruction(item, brief, recorded, f["in_dir"], None)
        self.assertIn(instructions.disclosure_review_section(), got.split(call, 1)[0])
        with self.assertRaises(replay.ReplayError):
            replay.rebuilt_instruction(item, brief, recorded.replace(call, "\n\n## Call\n"), f["in_dir"], None)

    def test_the_registry(self):
        self.assertIs(V.get("rebuilt"), V.rebuilt)
        self.assertEqual(V.rebuilt({"a": 1}, "/x/in"), ({"a": 1}, "/x/in"))
        self.assertLessEqual({V.REBUILT_CONTROL, V.ROLE_TEXT_V2, V.STAGE_SELECT}, set(V.REBUILT))
        self.assertNotIn(V.NONE, V.REBUILT)
        self.assertNotIn(V.SLIM_REVIEW_DIFF, V.REBUILT, "an input-only variant keeps the recorded text")
        # every variant that edits the instruction text (the same kind as role-text-v2's head check)
        text = {V.DISCLOSURE_ON, V.ALLOW_TEST_CHANGE, V.ALLOW_TEST_CHANGE_PLAN, V.ALLOW_TEST_CHANGE_TEXT,
                V.OPEN_FINDINGS, V.ALLOW_FOREIGN_FILE, V.RISK_TO_LEADER, V.ALLOW_CONFIG_CHANGE, V.ROLE_TEXT_V2,
                V.STAGE_SELECT, V.WORK_NOTES,
                V.METHODS, V.LEADER_LIMITS, V.DELTA_REVIEW,                      # 1.2.0 R8b: the input list line
                V.CODE_MODE,                                                     # 1.2.0 R4b: the code-query section
                V.STAGE_SELECT_PLAN,               # 1.2.0 L6: the plan-gate drop sentence (L5: and the chained claims)
                V.CODE_COMMENTS,                   # 1.3.0 C1: review-design's head and facts, the done-gate paragraph
                V.EVIDENCE_FACTS,                  # 1.3.0 E1: the plan-gate section, the author's facts
                V.KNOWLEDGE}                       # 1.3.0 K1-10: the frame's knowledge sentence
        self.assertEqual(set(V.REBUILT), text | {V.REBUILT_CONTROL})
        self.assertEqual(set(V.NAMED) - set(V.REBUILT), {V.NONE, V.SLIM_REVIEW_DIFF},
                         "a new named variant says whether it edits the text")

    def test_explain_on_finds_today_s_sentences_only(self):
        """The leader variants' sentences: an older wording is not turned (why they run on the rebuilt text)."""
        from gxengine.policy import allowance
        today = instructions.build_leader_instruction(codes.StopReason.DONE_GATE.value, {}, stage=4)
        n_today = V.explain_on(today)[1]
        self.assertGreater(n_today, 0)
        off = [o for o, _ in V._explain_pairs((allowance.TEST_CHANGE,)) if o in today][0]
        self.assertEqual(V.explain_on(today.replace(off, off.upper()))[1], n_today - today.count(off))


if __name__ == "__main__":
    unittest.main()
