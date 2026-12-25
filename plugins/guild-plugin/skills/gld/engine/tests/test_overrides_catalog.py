"""1.4.0 P2 — the allow-list baseline of repository contract overrides (data/overrides/catalog.json): what a
repository may never override (v140/p1-contract-override-design.md §1.2, INV-1..9) is not in it. Adding a target or an
op to the catalog means changing this file on purpose."""

import unittest

from gxengine import defaults, overrides as O
from gxengine.policy import limits as limitsmod

V1_TARGETS = {"task": ["append"], "step.checks": ["add"], "step.reads": ["add"],   # 1.5.7 D (H9): no stage-select.always
              "limit": ["set"], "method": ["add"]}

NEVER = (
    # INV-1 the frames
    "frames:work", "frame:leader", "task:frames", "frames.common",
    # INV-2 / INV-5 the absolute lines, control and secret globs, evolve's apply lists
    "control-files", "secrets", "apply-denied", "apply-control", "limit:absolute-budget",
    # INV-3 / INV-4 judgment, allowance, ownership, loosening
    "policy:judgment", "judgment.levels", "limit:judgment", "policy:allowance", "policy:ownership",
    "policy:loosening", "allowance", "ownership", "loosening",
    # INV-6 a step's kind, role, tools, judgment, writes, on_fail; the mandatory steps
    "step:review-tests.kind", "step:review-tests.role", "step:review-tests.tools", "step:review-tests.judgment",
    "step:review-tests.writes", "step:review-tests.on_fail", "step:review-tests.outputs", "step:test.checks",
    "step:verify-gate.checks", "step:done-gate.reads", "step:pr.reads",
    # INV-7 result schemas, {{engine-checks}}, the brief
    "schema:result-review", "result-schema", "engine-checks", "brief",
    # INV-8 evolve, evalset, fitness
    "evolve:ladder", "evalset", "fitness", "limit:fitness",
)


class Baseline(unittest.TestCase):
    def test_the_v1_targets_and_ops(self):
        self.assertEqual({k: v["ops"] for k, v in O.catalog()["targets"].items()}, V1_TARGETS)

    def test_no_op_removes_replaces_or_raises(self):
        ops = {op for v in O.catalog()["targets"].values() for op in v["ops"]}
        self.assertEqual(ops, {"append", "add", "set"})
        self.assertEqual([k for k, v in O.catalog()["targets"].items() if "set" in v["ops"]], ["limit"],
                         "only a limit is set (and only lower: overrides.direction)")

    def test_no_never_target_is_known(self):
        for target in NEVER:
            with self.subTest(target=target):
                kind, name = O.split_target(target)
                self.assertFalse(kind is not None and (kind == O.ALWAYS or name in O.known_names(kind)), target)
                for op in ("append", "add", "set", "remove", "replace"):
                    self.assertEqual(O.allowed({"id": "x", "target": target, "op": op, "value": 1}), (False, []))

    def test_limits(self):
        spec = O.catalog()["targets"]["limit"]
        self.assertNotIn("absolute-budget", spec["names"])
        self.assertLessEqual(set(spec["names"]), set(limitsmod.names()))
        self.assertEqual(set(limitsmod.names()) - set(spec["names"]), {"absolute-budget"})
        self.assertGreaterEqual(spec["count_floor"], 1)
        self.assertGreaterEqual(spec["usd_floor_ratio"], 0.5)

    def test_reads_never_reach_a_control_file(self):
        spec = O.catalog()["targets"]["step.reads"]
        self.assertEqual(spec["prefixes"], ["docs/", "in:"])
        for path in ("docs/../.claude/guild/config.json", ".claude/guild/config.json", "docs/.claude/x.md",
                     "docs/CLAUDE.md", "docs/a/AGENTS.md"):
            with self.subTest(path=path):
                self.assertIsNotNone(O._read_problem(path, spec["prefixes"]))

    def test_no_engine_only_step_takes_an_add(self):
        """INV-6: the mandatory and machine steps (no role) are no target of any kind."""
        roleless = {"test", "verify-gate", "done-gate", "pr", "followups", "lint", "build", "typecheck", "e2e",
                    "setup", "ac-coverage", "ac-format", "plan"}
        for kind in (O.TASK, O.STEP_CHECKS, O.STEP_READS):
            self.assertEqual(O.known_names(kind) & roleless, set(), kind)
        self.assertEqual(set(O.template_steps()) & roleless, set())

    def test_text_rules(self):
        rules = O.catalog()["text"]
        self.assertEqual(rules["token"], "{{")
        self.assertEqual(rules["max_heading_level"], 2)
        self.assertTrue(defaults.WEAKENING_PATTERNS)
        self.assertLessEqual(O.catalog()["targets"]["task"]["item_max_bytes"], 2048)
        self.assertLessEqual(O.catalog()["targets"]["task"]["step_max_bytes"], 6144)


if __name__ == "__main__":
    unittest.main()
