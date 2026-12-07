"""1.2.0 L5 A wiring 4 (ops/v120-l5-report.md): the replay chain analyze → plan-gate.

A recorded plan gate cannot show L5's claims: the recorded analysis has no `surfaces` and no docs-only / config-only.
`replay run --variant stage-select-plan --from-run <a stage-select analyze run>` gives the plan-gate leader the
claims of the analysis the replayed analyze session of the same Issue wrote (replay.chained_analysis_of: the latest
finished analyze session created before the gate), in its leader-input.json `plan_gate.analysis` as the leader puts
them; L6's offer (`plan_gate.stage_select`) is computed over them. Runner refuses --from-run with another variant and
a run of another variant; without --from-run the variant is L6's alone (merge 4: one variant, the chain optional).
"""

import json
import os
import tempfile
import unittest

from gxengine import replay, replay_variants as V

TEXT = ("# Analysis — #42\n\ntype: feature\nsize: small\nrisk: low\nsplit: none\nprerequisite: none\n"
        "safety_net: none\n{extra}\n## Acceptance criteria\n\n- AC #1: a (must)\n\n"
        "## Requirement map\n\n| Requirement | AC |\n|---|---|\n| the thing | AC #1 |\n")
AN = "docs/specs/42/analysis.md"
GATE = {"format": 1, "issue": 42, "stage": 3, "situation": "plan-gate",
        "plan_gate": {"analysis": {"type": "feature", "size": "small", "risk": "low", "split": False,
                                   "prerequisite_open": False, "safety_net": "none", "risk_scope": None,
                                   "changes": "production"},
                      "acs": ["1"]}}


def _w(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj))


class Chain(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.issue = os.path.join(self.tmp, "records", "acme", "app", "42")
        self.gate = {"dir": os.path.join(self.issue, "leader", "2"), "folder": "leader/2", "issue": 42,
                     "repo": "acme/app", "created_at": "2026-12-01T02:00:00Z"}
        self.run = os.path.join(self.tmp, "home", "replay", "ss")
        rows = []
        for n, (attempt, at, extra) in enumerate(((1, "2026-12-01T00:00:00Z", "changes: production\n"),
                                                  (2, "2026-12-01T01:00:00Z", "changes: docs-only\nsurfaces: none\n"),
                                                  (3, "2026-12-01T03:00:00Z", "changes: config-only\n")), 1):
            src = os.path.join(self.issue, "runs", "analyze", str(attempt))
            _w(os.path.join(src, "brief.json"), {"step": "analyze", "created_at": at, "outputs": [AN]})
            _w(os.path.join(self.run, "sessions", str(n), "outputs", "docs", "specs", "42", "analysis.md"),
               TEXT.format(extra=extra))
            rows.append({"n": n, "id": f"acme/app#42/runs/analyze/{attempt}", "source": src, "step": "analyze",
                         "status": "done"})
        other = os.path.join(self.tmp, "records", "acme", "app", "43", "runs", "analyze", "1")
        _w(os.path.join(other, "brief.json"), {"step": "analyze", "created_at": "2026-12-01T01:30:00Z",
                                               "outputs": ["docs/specs/43/analysis.md"]})
        rows.append({"n": 4, "id": "acme/app#43/runs/analyze/1", "source": other, "step": "analyze",
                     "status": "done"})
        _w(os.path.join(self.run, "run.json"), {"variant": "stage-select", "sessions": rows})

    def variant(self, chain, gate=None):
        sdir = os.path.join(self.tmp, "s")
        in_dir = os.path.join(sdir, "in")
        _w(os.path.join(in_dir, V.LEADER_INPUT), json.dumps(gate or GATE, indent=1) + "\n")
        _w(os.path.join(sdir, V.CHAIN_FILE), chain)
        V.get("stage-select-plan")({"instruction": "x " + V._plan_drop_text("off")}, in_dir)
        with open(os.path.join(in_dir, V.LEADER_INPUT), encoding="utf-8") as f:
            return json.load(f)

    def test_the_latest_analysis_before_the_gate(self):
        got = replay.chained_analysis_of(self.run, self.gate)
        self.assertEqual(got["from"], "acme/app#42/runs/analyze/2", "not attempt 3 (after the gate), not #43")
        self.assertEqual(got["analysis"]["changes"], "docs-only")
        self.assertEqual(got["analysis"]["surfaces"], ["none"])
        li = self.variant(got)
        self.assertEqual(li["plan_gate"]["analysis"],
                         dict(GATE["plan_gate"]["analysis"], changes="docs-only", surfaces=["none"]))
        self.assertEqual({k: v for k, v in li.items() if k != "plan_gate"},
                         {k: v for k, v in GATE.items() if k != "plan_gate"})
        self.assertEqual(li["plan_gate"]["acs"], GATE["plan_gate"]["acs"])
        self.assertEqual(li["plan_gate"]["stage_select"], {"templates": []}, "L6's offer, over no offered template")

    def test_without_the_chain_the_recorded_analysis_stays(self):
        sdir = os.path.join(self.tmp, "s")
        in_dir = os.path.join(sdir, "in")
        _w(os.path.join(in_dir, V.LEADER_INPUT), json.dumps(GATE, indent=1) + "\n")
        V.get("stage-select-plan")({"instruction": "x " + V._plan_drop_text("off")}, in_dir)
        with open(os.path.join(in_dir, V.LEADER_INPUT), encoding="utf-8") as f:
            li = json.load(f)
        self.assertEqual(li["plan_gate"]["analysis"], GATE["plan_gate"]["analysis"])
        self.assertIn("stage_select", li["plan_gate"])

    def test_not_applicable(self):
        early = dict(self.gate, created_at="2026-11-30T00:00:00Z")
        none = replay.chained_analysis_of(self.run, early)
        self.assertIsNone(none["analysis"])
        with self.assertRaisesRegex(V.VariantError, "no finished analyze"):
            self.variant(none)
        same = {"from": "x", "analysis": {"changes": "production", "surfaces": None}}
        with self.assertRaisesRegex(V.VariantError, "claims what"):
            self.variant(same)
        for gate in (dict(GATE, situation="done-gate"), dict(GATE, stage=2)):
            with self.subTest(gate=gate["situation"], stage=gate["stage"]), self.assertRaises(V.VariantError):
                self.variant(replay.chained_analysis_of(self.run, self.gate), gate)

    def test_runner_needs_the_run_of_its_variant(self):
        env = {"HOME": self.tmp, "GLD_ENGINE_HOME": os.path.join(self.tmp, "home")}
        recs = os.path.join(self.tmp, "records")
        r = replay.Runner(env, variant="stage-select-plan", records=recs, from_run=self.run)
        self.assertEqual(r.from_run, self.run)
        alone = replay.Runner(env, variant="stage-select-plan", records=recs)
        self.assertIsNone(alone.from_run, "the chain is optional")
        with self.assertRaisesRegex(replay.ReplayError, "--from-run"):
            replay.Runner(env, records=recs, variant="rebuilt", from_run=self.run)
        _w(os.path.join(self.run, "run.json"), {"variant": "rebuilt", "sessions": []})
        with self.assertRaisesRegex(replay.ReplayError, "not a replay run of the variant stage-select"):
            replay.Runner(env, variant="stage-select-plan", records=recs, from_run=self.run)

    def test_registry_and_cli(self):
        self.assertIn("stage-select-plan", V.REBUILT)
        self.assertIn("stage-select-plan", V.names())
        from gxengine import cli
        args = cli.build_parser().parse_args(["replay", "run", "--variant", "stage-select-plan", "--from-run", "/x"])
        self.assertEqual(args.from_run, "/x")


if __name__ == "__main__":
    unittest.main()
