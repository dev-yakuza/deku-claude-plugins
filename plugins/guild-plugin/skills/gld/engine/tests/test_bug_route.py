"""1.5.7 D2 P7 (ops/v157-q-report.md §3 P7, user decision 12-24; omc #706): a bug whose fix changes no production code.

Basis    omc #706 (1.5.2): analysis `type: bug`, `changes: tests-only` — the defect was a test's own fixed wait. The plan
         gate offered bug only; repro-red runs the reproduce step's test file as it is at HEAD, and the fix changed that
         very file, so it could never be red after it: reproduce 5 times, the leader's escalate (`repeated-failure`), a
         human's `rerun analyze` as `type: refactor`. 1.5.3 N6 / 1.5.6 A1 told analyze and the leader (a note, a rerun);
         the engine still offered only the template that cannot finish.
Rule     features.bug-route (on by default; needs disclosure and risk-to-leader): the plan gate offers a `type: bug`
         analysis whose fix changes no production code another row (leader.BUG_ROUTES / template_row) — tests-only:
         refactor's (no repro-red; its existing tests are the net, verification-frozen discloses their change);
         docs-only / config-only (stage-select): feature's. The developer declares fix-without-repro. Bug's own row
         again when none of the routed row can run here (stage 3 without allow-test-change takes a freezing refactor
         out, a repository without it, the Issue already running bug). Off: as before.
Same kind (the table of ops/v157-d2-report.md §P7): a template whose evidence cannot exist for the declared change.
"""

import copy
import unittest

from gxengine import codes, features, instructions, leader, schema
from tests import test_leader as TL
from tests import test_leader_stage3 as S3
from tests.helpers.switches import pinned

BUG_TESTS_ONLY = {"type": "bug", "safety_net": "none", "changes": "tests-only"}
FROZEN_REFACTOR = dict(S3.REFACTOR, steps=["transform", "verification-frozen", "done", "pr"])


def names(ts):
    return [t["name"] for t in ts]


def template_enums(node):
    """Every `template` property's enum in a rendered answer schema."""
    out = []
    if isinstance(node, dict):
        t = (node.get("properties") or {}).get("template")
        if isinstance(t, dict) and "enum" in t:
            out.append([v for v in t["enum"] if v is not None])
        for v in node.values():
            out += template_enums(v)
    elif isinstance(node, list):
        for v in node:
            out += template_enums(v)
    return out


class Switch(unittest.TestCase):
    def test_on_by_default_with_what_it_needs(self):
        spec = features.KNOWN[leader.BUG_ROUTE]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (True, True, ("disclosure", "risk-to-leader")))
        self.assertTrue(features.enabled(None, leader.BUG_ROUTE))
        self.assertFalse(features.enabled({"features": {"risk-to-leader": False}}, leader.BUG_ROUTE))
        self.assertFalse(features.enabled({"features": {leader.BUG_ROUTE: False}}, leader.BUG_ROUTE))


class Row(unittest.TestCase):
    def test_template_row(self):
        self.assertEqual(leader.template_row(BUG_TESTS_ONLY, route_bug=True), ("refactor",))
        self.assertEqual(leader.template_row(BUG_TESTS_ONLY), ("bug",))                    # off: as before
        for changes in ("docs-only", "config-only"):                                       # stage-select's values
            self.assertEqual(leader.template_row(dict(BUG_TESTS_ONLY, changes=changes), route_bug=True), ("feature",))
        self.assertEqual(set(leader.BUG_ROUTES), {"tests-only", "docs-only", "config-only"})
        self.assertNotIn("production", leader.BUG_ROUTES)
        for other in (dict(BUG_TESTS_ONLY, changes="production"), dict(BUG_TESTS_ONLY, changes="mixed"),
                      dict(BUG_TESTS_ONLY, changes="none"),
                      {"type": "bug", "safety_net": "none"}, dict(BUG_TESTS_ONLY, type="refactor"),
                      dict(BUG_TESTS_ONLY, type="feature")):
            with self.subTest(other=other):
                self.assertEqual(leader.template_row(other, route_bug=True),
                                 codes.templates_for(other["type"], other["safety_net"]))

    def offered(self, analysis=BUG_TESTS_ONLY, templates=S3.ALL_TEMPLATES, stage=4, test_change=False, origin=None,
                on=True):
        return names(leader._row_templates(dict(analysis), copy.deepcopy(templates), origin, stage=stage,
                                           test_change=test_change, route_bug=on))

    def test_the_refactor_row_in_place_of_bug(self):
        self.assertEqual(self.offered(), ["refactor"])
        self.assertEqual(self.offered(on=False), ["bug"])
        self.assertEqual(self.offered(dict(BUG_TESTS_ONLY, changes="production")), ["bug"])

    def test_docs_and_config_only_get_the_feature_row(self):
        for changes in ("docs-only", "config-only"):
            with self.subTest(changes=changes):
                an = dict(BUG_TESTS_ONLY, changes=changes)
                self.assertEqual(self.offered(an), ["feature"])
                self.assertEqual(self.offered(an, on=False), ["bug"])
                self.assertEqual(self.offered(an, templates=[S3.BUG]), ["bug"])        # no feature here: as before
                note = leader.templates_note(an, [copy.deepcopy(S3.FEATURE)], [], None, stage=4, route_bug=True)
                self.assertEqual(note, [leader.NO_PRODUCTION_BUG_NOTE.format(changes=changes)])
                self.assertIn(f"changes: {changes} — the engine offers the feature template in place of bug",
                              note[0])

    def test_bug_again_when_refactor_cannot_run(self):
        frozen = [S3.FEATURE, S3.BUG, FROZEN_REFACTOR]
        # stage 3 without allow-test-change takes a freezing refactor out of a tests-only analysis (1.2.0 C1)
        self.assertEqual(self.offered(templates=frozen, stage=3), ["bug"])
        self.assertEqual(self.offered(templates=frozen, stage=3, test_change=True), ["refactor"])
        self.assertEqual(self.offered(templates=frozen, stage=4), ["refactor"])          # 1.1.5: allow_test_changes
        self.assertEqual(self.offered(templates=[S3.FEATURE, S3.BUG]), ["bug"])           # not in this repository
        self.assertEqual(self.offered(origin="bug"), ["bug"])                              # L22: it runs bug already


class Note(unittest.TestCase):
    def note(self, offered, stage=4, test_change=False, on=True, current=None):
        return leader.templates_note(dict(BUG_TESTS_ONLY), [copy.deepcopy(t) for t in offered], [], current,
                                     stage=stage, test_change=test_change, route_bug=on)

    def test_routed_line_first_no_n6_line(self):
        self.assertEqual(self.note([S3.REFACTOR]), [leader.TESTS_ONLY_BUG_NOTE])
        self.assertNotIn(leader.TEST_CODE_DEFECT_NOTE, self.note([S3.REFACTOR]))
        self.assertEqual(self.note([FROZEN_REFACTOR], test_change=True),
                         [leader.TESTS_ONLY_BUG_NOTE, instructions.TEST_CHANGE_TEMPLATE_NOTE.format(name="refactor")])
        got = self.note([FROZEN_REFACTOR])
        self.assertEqual(got[0], leader.TESTS_ONLY_BUG_NOTE)
        self.assertIn("plan it only with allow_test_changes", got[1])
        self.assertIn("the engine offers the refactor template in place of bug", leader.TESTS_ONLY_BUG_NOTE)
        self.assertIn("fix-without-repro", leader.TESTS_ONLY_BUG_NOTE)
        self.assertIn("which side to change is a human's decision (escalate)", leader.TESTS_ONLY_BUG_NOTE)

    def test_bug_offered_keeps_the_n6_line(self):
        self.assertEqual(self.note([S3.BUG]), [leader.TEST_CODE_DEFECT_NOTE])               # fallback: as before
        self.assertEqual(self.note([S3.BUG], on=False), [leader.TEST_CODE_DEFECT_NOTE])

    def test_a_running_bug_template_is_named(self):
        got = self.note([S3.REFACTOR], current="bug")
        self.assertIn("this Issue runs template 'bug', which a bug of changes: tests-only no longer takes "
                      "(features.bug-route: the refactor row)", got)


class PlanGate(S3.Stage3Case):
    """omc #706's first plan gate with the switch: refactor offered, `plan` kept, bug refused by the schema."""

    def world(self, changes="tests-only", fresh=False):
        w = S3.World3(self.subdir() if fresh else self.tmp, procedure=TL.START, analysis=S3.analysis_text(type="bug").replace(
            "safety_net: none\n", f"safety_net: none\nchanges: {changes}\n"))
        w.done_upto("ac-format")
        w.set("plan", "running", attempts=0)
        return w

    def request(self, config=None, **over):        # over: world()'s
        return S3.plan_request(self.world(**over), templates=copy.deepcopy(S3.ALL_TEMPLATES), stage=4,
                               config=config if config is not None else dict(TL.CONFIG))

    def test_on_by_default(self):
        req = self.request()
        inp, al = self.build(req)
        self.assertEqual(names(inp["plan_gate"]["templates"]), ["refactor"])
        self.assertEqual(inp["plan_gate"]["templates_note"][0], leader.TESTS_ONLY_BUG_NOTE)
        self.assertIn("plan", al.answers)
        self.assertNotIn(codes.NarrowReason.BUG_WITHOUT_REPRO.value, [n for n, _ in al.narrowed])
        schema.validate(inp, "leader-input")
        self.assertEqual(template_enums(self.schema_of(req)), [["refactor"]])        # bug cannot be planned

    def test_the_leader_text_says_so_with_the_switch(self):
        req = self.request()
        self.assertIn(leader.BUG_ROUTE, leader._text_switches(req))
        on = instructions.leader_task_text("plan-gate", 4, switches=leader._text_switches(req))
        self.assertIn("With features.bug-route on (1.5.7, omc #706)", on)
        off = dict(TL.CONFIG, features=pinned({"disclosure": True, "risk-to-leader": True}))
        sw = leader._text_switches(self.request(config=off, fresh=True))
        self.assertNotIn(leader.BUG_ROUTE, sw)
        self.assertNotIn("features.bug-route", instructions.leader_task_text("plan-gate", 4, switches=sw))

    def test_a_bug_issue_is_not_narrowed(self):
        req = self.request()
        req.bug_issue = {"evidence": ["label bug"], "repro_templates": ["bug"]}
        _, al = self.build(req)
        self.assertIn("plan", al.answers)                    # risk-to-leader (required): fix-without-repro disclosed

    def test_off_as_before(self):
        off = dict(TL.CONFIG, features=pinned({"disclosure": True, "risk-to-leader": True}))
        inp, al = self.build(self.request(config=off))
        self.assertEqual(names(inp["plan_gate"]["templates"]), ["bug"])
        self.assertEqual(inp["plan_gate"]["templates_note"], [leader.TEST_CODE_DEFECT_NOTE])
        self.assertIn("plan", al.answers)

    def test_a_production_bug_keeps_bug(self):
        inp, _ = self.build(self.request(changes="production"))
        self.assertEqual(names(inp["plan_gate"]["templates"]), ["bug"])
        self.assertEqual(inp["plan_gate"]["templates_note"], [])


if __name__ == "__main__":
    unittest.main()
