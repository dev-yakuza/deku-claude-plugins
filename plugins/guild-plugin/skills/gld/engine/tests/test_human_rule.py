"""1.5.8 D: one rule for 「사람 답」 and 「사람 질문」 on the engine's log.

codes.is_human_answer(line): an answer line with who human (a dismissal is one) — not the leader's, not the sprint /
flow supervisor's, not a test-change-allowed line (it rides on an answer line of the same seat). codes.asks_person(
stop line): to needs_human and not one of WAITING_STOPS (waits_for_person's rule on the log). Every count reads them:
digest's issue line, measure (answers, the human wait, questions, per Issue), evalset's recorded answers, driver's
lookups of a person's earlier answer — and no module writes the comparison by hand again (the source check below).
"""

import os
import re
import tempfile
import unittest

from gxengine import codes, digest, evalset, measure

GX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gxengine")

LOG = [
    {"event": "stop", "to": "needs_human", "code": "plan-gate", "ts": "2026-12-01T00:00:00Z"},
    {"event": "answer", "who": "human", "code": "plan-gate", "ts": "2026-12-01T01:00:00Z",
     "data": {"answer": "plan"}},
    {"event": "stop", "to": "needs_leader", "code": "blocked", "ts": "2026-12-01T02:00:00Z"},
    {"event": "answer", "who": "leader", "code": "blocked", "ts": "2026-12-01T02:01:00Z",
     "data": {"answer": "rerun", "target": "implement"}},
    {"event": "test-change-allowed", "who": "leader", "ts": "2026-12-01T02:01:00Z", "data": {"paths": ["t/a_test.x"]}},
    {"event": "stop", "to": "needs_human", "code": "prerequisite-wait", "ts": "2026-12-01T03:00:00Z"},
    {"event": "answer", "who": "sprint", "code": "infra-stop", "ts": "2026-12-01T03:30:00Z", "data": {"answer": "rerun"}},
    {"event": "stop", "to": "needs_human", "code": "blocked", "ts": "2026-12-01T04:00:00Z"},
    {"event": "answer", "who": "human", "code": "blocked", "ts": "2026-12-01T06:00:00Z",
     "data": {"answer": "rerun", "target": "implement"}},
    {"event": "test-change-allowed", "who": "human", "ts": "2026-12-01T06:00:00Z", "data": {"paths": ["t/b_test.x"]}},
]


class Rule(unittest.TestCase):
    def test_is_human_answer(self):
        self.assertEqual([i for i, l in enumerate(LOG) if codes.is_human_answer(l)], [1, 8])
        self.assertTrue(codes.is_human_answer({"event": "answer", "who": "human", "data": {"dismiss": "review-tests"}}))
        for line in ({"event": "answer", "data": {"answer": "rerun"}},              # a flow log relay: no who
                     {"event": "answer", "who": "engine"}, None, "answer"):
            self.assertFalse(codes.is_human_answer(line))

    def test_asks_person(self):
        self.assertEqual([i for i, l in enumerate(LOG) if l["event"] == "stop" and codes.asks_person(l)], [0, 7])
        self.assertTrue(codes.asks_person({"to": "needs_human", "code": "blocked"}))        # measure's stop row
        self.assertFalse(codes.asks_person(None))


class EveryCountAgrees(unittest.TestCase):
    """The same log through every counter that reads a person's answers or questions."""

    def test_the_counters(self):
        self.assertEqual([a["answer"] for a in digest._human_answers(LOG)], ["plan", "rerun"])
        self.assertEqual(measure._human_wait(LOG), ([3600.0, 7200.0], False))
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "log.jsonl"), "w", encoding="utf-8") as f:
                f.write("".join(__import__("json").dumps(l) + "\n" for l in LOG))
            self.assertEqual([a["answer"] for a in evalset._human_answers(tmp)], ["plan", "rerun"])
        rows = [{"to": l["to"], "code": l["code"]} for l in LOG if l["event"] == "stop"]
        self.assertEqual(measure.metrics([_facts(rows)])["human-questions"]["stops"], 2)


def _facts(stops):
    """The fewest issue facts measure.metrics reads."""
    rows = [dict(s, ts=None, step=None, cause="label", **{"class": "gate"}, basis="", key="") for s in stops]
    return {"issue": 1, "folder": "1", "outcome": "done", "stops": rows, "human_answers": 2, "test_change_allowed": 2,
            "leader_reruns": {}, "back_to": 0, "back_to_by_cause": {}, "reverify": 0, "on_fail_sum": 0,
            "done_gate_answers": {}, "verdicts": {}, "review_effect": {}, "attempt_duration_s": None,
            "human_waits_s": [], "waiting_for_human": False, "elapsed_s": None, "turns": [],
            "canary": {"runs": 0, "cost_usd": 0.0}, "cost": {"total": None, "role": None, "leader": None,
                                                              "split": None},
            "template": None, "size": None, "version": None, "prs": []}


class NoHandWrittenComparison(unittest.TestCase):
    """No engine module but codes compares an answer line's seat with human by hand (a second rule drifts — the
    digest counted test-change-allowed lines of any seat until 1.5.8)."""

    PAT = re.compile(r"LogEvent\.ANSWER\.value\s*(?:and|or)\s*\S*\.get\(\"who\"\)\s*[!=]=\s*\S*HUMAN", re.S)

    def test_source(self):
        found = []
        for root, _, files in os.walk(GX):
            for name in files:
                if not name.endswith(".py") or (root == GX and name == "codes.py"):
                    continue
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    text = f.read()
                found += [f"{name}:{text[:m.start()].count(chr(10)) + 1}" for m in self.PAT.finditer(text)]
        self.assertEqual(found, [], "use codes.is_human_answer")


if __name__ == "__main__":
    unittest.main()
