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

    def test_a_leader_session_keeps_its_recorded_in_files(self):
        """1.4.0 (P1 pre-check): the rebuilt leader frame is read with the brief's recorded in_files, as a role
        session's is — a call that got in/knowledge.md keeps the frame's knowledge sentence it was given."""
        sit = codes.StopReason.PLAN_GATE.value
        for in_files in (["leader-input.json"], ["leader-input.json", codes.InFile.KNOWLEDGE.value]):
            with self.subTest(in_files=in_files):
                f = {"issue": 42, "step": "plan", "attempt": 1, "in_dir": os.path.join(self.issue, "runs/plan/1/in"),
                     "in_files": in_files, "docs": []}
                today = instructions.build_leader_instruction(sit, f, stage=4)
                folder = self.leader_input(4, rel="runs/plan/1")
                brief = {"leader": {"situation": sit}, "instruction": today, "in_files": in_files}
                item = {"dir": os.path.dirname(folder), "folder": "runs/plan/1"}
                self.assertEqual(replay.rebuilt_instruction(item, brief, today, f["in_dir"], None), today,
                                 "a record of today's engine is written again byte for byte")
        self.assertNotEqual(instructions.build_leader_instruction(sit, {"in_files": [codes.InFile.KNOWLEDGE.value]},
                                                                  stage=4).split(V.THIS_CALL)[0],
                            instructions.build_leader_instruction(sit, {}, stage=4).split(V.THIS_CALL)[0],
                            "the knowledge sentence is in the frame (before the call part)")

    def test_a_role_session_keeps_its_contract_overrides(self):
        """1.4.0 P10: a role session the repository's `task:` overrides appended texts to is written again with them —
        read from the manifest at the commit its brief names, each text the recorded sha256 (the defect: rebuilt
        wrote it without them, so control and variant both lost the repository's guidance)."""
        import hashlib
        import subprocess
        from gxengine import overrides as O
        repo = os.path.join(os.path.realpath(self._tmp.name), "checkout")
        os.makedirs(os.path.join(repo, O.CONTRACTS_DIR, "text"))
        text = "- Every golden file changes with the test that reads it.\n"
        entry = {"id": "ov-1", "target": "task:design", "op": "append", "text": "text/ov-1.md",
                 "against": {"plugin": "1.4.0", "sha256": "0" * 64}, "why": "w", "by": "human"}
        with open(os.path.join(repo, O.MANIFEST_PATH), "w", encoding="utf-8") as fh:
            json.dump({"format": 1, "entries": [entry]}, fh)
        with open(os.path.join(repo, O.CONTRACTS_DIR, "text", "ov-1.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@x")
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "c"]):
            subprocess.run(["git", "-C", repo] + args, check=True, env=env)
        commit = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True, capture_output=True,
                                text=True).stdout.strip()
        self.leader_input(4)
        item, brief, f = self.role("feature", "design")
        recorded = instructions.build_instruction({"id": "design"}, f, stage=4, contract=[("ov-1", text)])
        brief = dict(brief, instruction=recorded,
                     overrides={"commit": commit, "manifest_blob": "b" * 40, "ids": ["ov-1"],
                                "texts": {"ov-1": hashlib.sha256(text.encode()).hexdigest()}})
        got = replay.rebuilt_instruction(item, brief, recorded, f["in_dir"], None, repo)
        self.assertEqual(got, recorded, "written again byte for byte, the repository's section in it")
        self.assertIn(instructions.contract_section([("ov-1", text)]), got)
        plain = dict(brief, overrides={"commit": commit, "manifest_blob": None, "ids": ["ov-2"], "texts": {}})
        self.assertNotIn("Repository guidance", replay.rebuilt_instruction(item, plain, recorded, f["in_dir"], None,
                                                                           repo), "a step override: no text")
        for bad in (dict(brief["overrides"], texts={"ov-1": "0" * 64}), dict(brief["overrides"], texts={"ov-9": "x"}),
                    dict(brief["overrides"], commit="f" * 40)):
            with self.subTest(bad=bad), self.assertRaises(replay.ReplayError):
                replay.rebuilt_instruction(item, dict(brief, overrides=bad), recorded, f["in_dir"], None, repo)

    def test_the_override_variant(self):
        """1.4.0 P10: `replay run --variant override --override FILE` — the file read and checked as the engine reads
        it (texts beside it), what it does to a session's step (override_of), the transform and the rebuilt text."""
        from gxengine import overrides as O
        root = os.path.join(os.path.realpath(self._tmp.name), "variant", "contracts")
        os.makedirs(os.path.join(root, "text"))
        text = "- Name the golden files you checked.\n"
        es = [{"id": "ov-1", "target": "task:design", "op": "append", "text": "text/ov-1.md",
               "against": {"plugin": "1.4.0", "sha256": O.plugin_sha("task:design")}, "why": "w", "by": "human"},
              {"id": "ov-2", "target": "step:design.reads", "op": "add", "value": ["docs/arch.md"],
               "against": {"plugin": "1.4.0", "sha256": O.plugin_sha("step:design.reads")}, "why": "w", "by": "human"}]
        path = os.path.join(root, "overrides.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"format": 1, "entries": es}, fh)
        with open(os.path.join(root, "text", "ov-1.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        ov = replay.read_override_file(path)
        self.assertEqual((ov["path"], [e["id"] for e in ov["entries"]]), (path, ["ov-1", "ov-2"]))
        self.leader_input(4)
        item, brief, f = self.role("feature", "design")
        got = replay.override_of(ov, brief)
        self.assertEqual(got["contract"], [["ov-1", text]])
        self.assertEqual(got["inputs"], list(brief["inputs"]) + ["docs/arch.md"])
        self.assertEqual(got["ids"], ["ov-1", "ov-2"])
        sdir = os.path.join(os.path.realpath(self._tmp.name), "session")
        os.makedirs(os.path.join(sdir, "in"))
        with open(os.path.join(sdir, V.OVERRIDE_FILE), "w", encoding="utf-8") as fh:
            json.dump(got, fh)
        work, _ = V.override(json.loads(json.dumps(brief)), os.path.join(sdir, "in"))
        written = replay.rebuilt_instruction(item, work, brief["instruction"], f["in_dir"], None)
        want = instructions.build_instruction({"id": "design"}, dict(f, inputs=got["inputs"]), stage=4,
                                              contract=[("ov-1", text)])
        self.assertEqual(written, want, "the engine's text with the file's overrides")
        with open(os.path.join(sdir, V.OVERRIDE_FILE), "w", encoding="utf-8") as fh:
            json.dump(replay.override_of(ov, dict(brief, step="qa")), fh)
        with self.assertRaises(V.VariantError):
            V.override(dict(brief, step="qa"), os.path.join(sdir, "in"))
        with self.assertRaises(V.VariantError):
            V.override(dict(brief, kind="leader"), os.path.join(sdir, "in"))
        bad = dict(es[1], op="remove")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"format": 1, "entries": [bad]}, fh)
        with self.assertRaises(replay.ReplayError):
            replay.read_override_file(path)
        with self.assertRaises(replay.ReplayError):
            replay.read_override_file(os.path.join(root, "nope.json"))
        with self.assertRaises(replay.ReplayError):
            replay.Runner({"HOME": self._tmp.name}, variant=V.OVERRIDE)
        with self.assertRaises(replay.ReplayError):
            replay.Runner({"HOME": self._tmp.name}, variant=V.NONE, override=path)

    def test_an_override_file_is_for_its_repositorys_sessions(self):
        """1.5.0 M1-D2: a replay sample of several repositories (`--repo` each) and one repository's contracts file —
        `--override [O/N=]FILE`, one per repository, each session its repository's; the run.json record of several."""
        from gxengine import overrides as O
        paths = {}
        for repo in ("acme/app", "acme/web"):
            root = os.path.join(os.path.realpath(self._tmp.name), repo.replace("/", "-"), "contracts")
            os.makedirs(root)
            paths[repo] = os.path.join(root, "overrides.json")
            with open(paths[repo], "w", encoding="utf-8") as fh:
                json.dump({"format": 1, "entries": [{
                    "id": f"ov-{repo[-3:]}", "target": "step:design.reads", "op": "add", "value": ["docs/a.md"],
                    "against": {"plugin": "1.4.0", "sha256": O.plugin_sha("step:design.reads")}, "why": "w",
                    "by": "human"}]}, fh)
        repos = sorted(paths)
        with self.assertRaisesRegex(replay.ReplayError, "which repository's"):
            replay.per_repo("--override", [paths["acme/app"]], repos, replay.read_override_file)
        with self.assertRaisesRegex(replay.ReplayError, "none for acme/web"):
            replay.per_repo("--override", [f"acme/app={paths['acme/app']}"], repos, replay.read_override_file)
        got = replay.per_repo("--override", [f"{r}={p}" for r, p in paths.items()], repos, replay.read_override_file)
        runner = replay.Runner({"HOME": self._tmp.name}, variant=V.OVERRIDE, override=got)
        self.assertEqual(runner.override_for({"repo": "acme/web"})["path"], paths["acme/web"])
        rec = runner.override_record()
        self.assertEqual((rec["file"], sorted(rec["repos"]), rec["applied"]), (None, repos, ["ov-app", "ov-web"]))
        one = replay.Runner({"HOME": self._tmp.name}, variant=V.OVERRIDE, override=paths["acme/app"])
        self.assertEqual(one.override_record()["file"], paths["acme/app"], "one file: every session's, as before")
        self.assertEqual(one.override_for({"repo": "acme/web"})["path"], paths["acme/app"])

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
                V.KNOWLEDGE,                       # 1.3.0 K1-10: the frame's knowledge sentence
                V.HEALTH}                          # 1.4.0 H1-12: the plan / done gate's health section
        text |= {V.OVERRIDE}                     # 1.4.0 P10: the repository's section, reads and checks
        text |= {V.REVIEW_LEAN, V.KNOWLEDGE_TRIGGERS, V.KNOWLEDGE_USAGE}   # 1.5.0 sw1: the audit paragraph, the
                                                                         # knowledge sentence (with knowledge's)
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
