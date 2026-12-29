"""1.5.8 D: one rule for 「사람 답」 and 「사람 질문」 on the engine's log.

codes.is_human_answer(line): an answer line with who human (a dismissal is one) — not the leader's, not the sprint /
flow supervisor's, not a test-change-allowed line (it rides on an answer line of the same seat). codes.asks_person(
stop line): to needs_human and not one of WAITING_STOPS (waits_for_person's rule on the log); 1.5.10 M (D §6-2): and
not answered by a supervisor's seat (codes.SUPERVISOR_SEATS — the sprint / flow / epic quota rerun asked nobody),
read on a whole log through codes.person_questions / codes.answer_seats. Every count reads them: digest's issue line,
measure (answers, the human wait, questions, per Issue), evalset's recorded answers and its escalate tag, driver's
lookups of a person's earlier answer — and no module writes the comparison by hand again (the source checks below).

The rule table (one row each):

| line | 사람 답 | 사람 질문 |
|---|---|---|
| answer who=human (a dismissal too) | yes | — |
| answer who=leader / who=sprint (sprint·flow·epic), test-change-allowed, a flow log answer (no who) | no | — |
| stop to=needs_human, code not prerequisite-wait, next answer not who=sprint (or none yet) | — | yes |
| stop to=needs_human, code prerequisite-wait (WAITING_STOPS) | — | no |
| stop to=needs_human whose next answer is who=sprint (a supervisor's quota rerun, 1.5.10 M) | — | no |
| stop to=needs_leader | — | no |
"""

import json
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


SUPERVISED = [
    # alone: a person resumes the quota stop — a question and a human wait
    {"event": "stop", "to": "needs_human", "code": "infra-stop", "ts": "2026-12-02T00:00:00Z"},
    {"event": "answer", "who": "human", "code": "infra-stop", "ts": "2026-12-02T01:00:00Z", "data": {"answer": "rerun"}},
    # under a sprint / flow / epic: the supervisor reruns it past its reset (who sprint) — nobody was asked
    {"event": "stop", "to": "needs_human", "code": "infra-stop", "ts": "2026-12-02T02:00:00Z"},
    {"event": "answer", "who": "sprint", "code": "infra-stop", "ts": "2026-12-02T05:00:00Z", "data": {"answer": "rerun"}},
    {"event": "stop", "to": "needs_human", "code": "blocked", "ts": "2026-12-02T06:00:00Z"},
    {"event": "answer", "who": "human", "code": "blocked", "ts": "2026-12-02T06:30:00Z",
     "data": {"answer": "rerun", "target": "implement"}},
    # the last stop: nobody answered yet — it asks a person (it waits)
    {"event": "stop", "to": "needs_human", "code": "infra-stop", "ts": "2026-12-02T07:00:00Z"},
]


class SupervisedRerunAsksNobody(unittest.TestCase):
    """1.5.10 M (1.5.8 D §6-2): a quota stop the sprint / flow / epic supervisor reran (the stop's next answer is the
    supervisor's, who sprint) asked nobody — not a question, no human wait. Alone, a person's resume of the same stop
    is a question. The rule table's row; every count reads codes.person_questions / codes.asks_person."""

    def test_rule(self):
        self.assertEqual([SUPERVISED.index(l) for l in codes.person_questions(SUPERVISED)], [0, 4, 6])
        self.assertEqual(codes.answer_seats(SUPERVISED), {0: "human", 2: "sprint", 4: "human", 6: None})
        self.assertTrue(codes.is_supervisor_answer(SUPERVISED[3]))
        self.assertFalse(codes.is_supervisor_answer(SUPERVISED[1]))
        self.assertFalse(codes.asks_person(SUPERVISED[2], "sprint"))
        self.assertTrue(codes.asks_person(SUPERVISED[2], "human"))
        self.assertFalse(codes.asks_person({"to": "needs_human", "code": "infra-stop", "answered_by": "sprint"}))
        # D's table, unchanged: a prerequisite-wait asks nobody whoever answers it
        self.assertFalse(codes.asks_person({"to": "needs_human", "code": "prerequisite-wait"}, "human"))
        self.assertEqual(codes.person_questions(LOG), [LOG[0], LOG[7]])

    def test_a_stop_settled_without_an_answer_keeps_its_question(self):
        """Review of M1: a stop settled with no answer line (a human-evidence stop resume --evidence clears, a
        prerequisite-wait looked at again) does not take a later supervisor's answer — an answer settles the stops
        since the last stop line that was no refusal (a refused resume's line joins them)."""
        log = [{"event": "stop", "to": "needs_human", "code": "human-evidence", "ts": "2026-12-03T00:00:00Z"},
               {"event": "status", "from": "needs_human", "to": "pending", "ts": "2026-12-03T02:00:00Z"},
               {"event": "stop", "to": "needs_human", "code": "infra-stop", "ts": "2026-12-03T03:00:00Z"},
               {"event": "stop", "to": "needs_human", "code": "infra-stop", "ts": "2026-12-03T03:10:00Z",
                "data": {"refused": True}},
               {"event": "answer", "who": "sprint", "code": "infra-stop", "ts": "2026-12-03T05:00:00Z",
                "data": {"answer": "rerun"}}]
        self.assertEqual(codes.answer_seats(log), {0: None, 2: "sprint", 3: "sprint"})
        self.assertEqual(codes.person_questions(log), [log[0]])
        self.assertEqual(measure._human_wait(log), ([], True))   # the evidence stop: asked, no person's answer line

    def test_the_counters(self):
        self.assertEqual(measure._human_wait(SUPERVISED), ([3600.0, 1800.0], True))
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "7")
            os.makedirs(d)
            with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
                json.dump({"steps": [], "created_at": "2026-12-02T00:00:00Z"}, f)
            with open(os.path.join(d, "log.jsonl"), "w", encoding="utf-8") as f:
                f.write("".join(json.dumps(l) + "\n" for l in SUPERVISED))
            fa = measure.issue_facts(d, "o/r", 7, measure.load_classes())
        self.assertEqual([s["answered_by"] for s in fa["stops"]], ["human", "sprint", "human", None])
        self.assertEqual(fa["human_waits_s"], [3600.0, 1800.0])
        m = measure.metrics([_facts(fa["stops"])])
        self.assertEqual(m["human-questions"]["stops"], 3)
        self.assertEqual(m["human-questions"]["by_code"], {"infra-stop": 2, "blocked": 1})
        self.assertIn("escalate", evalset.tags_of(fa))
        nobody = [dict(s, answered_by="sprint") if s["code"] == "infra-stop" else s for s in fa["stops"]
                  if s["code"] != "blocked"] + [{"to": "needs_human", "code": "prerequisite-wait", "answered_by": None}]
        self.assertNotIn("escalate", evalset.tags_of(dict(fa, stops=nobody)))   # asked nobody: no escalate tag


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

    _TO = r"(?:\[[\"']to[\"']\]|\.get\([\"']to[\"'][^)]*\))"
    _NH = r"(?:\S*NEEDS_HUMAN\b(?:\.value)?|[\"']needs_human[\"'])"
    QUESTION = re.compile(rf"{_TO}\s*(?:==|!=)\s*{_NH}|{_NH}\s*(?:==|!=)\s*[\w.\[\]\"']*{_TO}")
    QUESTION_OK = {"incidents.py"}      # _stop_index finds the stop's own line for the bundle — no count
    ONE_ARG = re.compile(r"asks_person\(([^,()]+)\)")
    ROWS = {"measure.py", "evalset.py"}  # their `s` is a stop row of measure.issue_facts (it carries answered_by)
    ATOMS = os.path.join(os.path.dirname(os.path.dirname(GX)), "commands", "atoms")   # scan_engine and the like

    def test_no_hand_written_question(self):
        """1.5.10 M: no module but codes decides 「사람 질문」 by `to == needs_human` alone (evalset's escalate tag did,
        so a prerequisite-wait and a supervisor's quota rerun were escalations) — either side of the comparison, the
        enum or the literal, either quote; the engine and commands/atoms — and asks_person with one argument reads only
        measure's stop rows (they carry `answered_by` — measure, evalset); on a log line it is person_questions."""
        found = []
        for top in (GX, self.ATOMS):
            for root, _, files in os.walk(top):
                for name in files:
                    if not name.endswith(".py") or (root == GX and name == "codes.py"):
                        continue
                    with open(os.path.join(root, name), encoding="utf-8") as f:
                        text = f.read()
                    at = lambda m: f"{name}:{text[:m.start()].count(chr(10)) + 1}"  # noqa: E731
                    if name not in self.QUESTION_OK:
                        found += [at(m) for m in self.QUESTION.finditer(text)]
                    found += [at(m) for m in self.ONE_ARG.finditer(text)
                              if not (name in self.ROWS and m.group(1).strip() == "s")]
        self.assertEqual(found, [], "use codes.person_questions / codes.asks_person(line, seat)")

    def test_the_check_sees_them(self):
        """The patterns above on the shapes a hand-written question takes (and not on what is no question)."""
        for text in ('s["to"] == measuremod.NEEDS_HUMAN', "l.get('to') == 'needs_human'",
                     'codes.StepStatus.NEEDS_HUMAN.value == line.get("to")', 'o.get("to", None) != NEEDS_HUMAN'):
            self.assertTrue(self.QUESTION.search(text), text)
        for text in ('stop.get("status") == NEEDS_HUMAN', 'l.get("to") in (NEEDS_HUMAN, NEEDS_LEADER)'):
            self.assertFalse(self.QUESTION.search(text), text)
        self.assertEqual([m.group(1) for m in self.ONE_ARG.finditer("asks_person(log[i]) asks_person(s, seat)")],
                         ["log[i]"])


if __name__ == "__main__":
    unittest.main()
