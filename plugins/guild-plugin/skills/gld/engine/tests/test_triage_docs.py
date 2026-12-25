"""1.2.0 TR7 — the LLM documents that read what the triage meeting leaves (readiness/v110/triage.md §2.8, §5).

sprint plan (candidates: `guild:triage` out, `guild:next-sprint` first with the priority from the decision comment),
daily (the queue, the meetings, what a meeting closed), retro (the meetings' line), review (the PR line's note) quote
strings the engine writes; every quoted fragment here is built by the engine's own functions, so a renamed label, a
changed comment line or a new CLI flag shows. And the documents must not promise what this edition does not do (no
automatic meeting unless features.triage-auto is on — TR6, 1.5.7 M; no member added to a running sprint — TR5).
"""

import inspect
import os
import unittest

from gxengine import digest, github, triage

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMANDS = os.path.join(os.path.dirname(ENGINE), "commands")


def read(*rel):
    with open(os.path.join(COMMANDS, *rel), encoding="utf-8") as f:
        return f.read()


class Quotes(unittest.TestCase):
    def setUp(self):
        self.plan, self.daily = read("sprint", "plan.md"), read("sprint", "daily.md")
        self.retro, self.review = read("sprint", "retro.md"), read("review.md")

    def test_labels_are_the_engine_s(self):
        self.assertEqual((github.TRIAGE_LABEL, github.NEXT_SPRINT_LABEL, github.BACKLOG_LABEL),
                         ("guild:triage", "guild:next-sprint", "guild:backlog"))
        for doc in (self.plan, self.daily, self.retro):
            self.assertIn("guild:next-sprint" if doc is not self.daily else "guild:triage", doc)
        self.assertIn("`gh issue edit <n> --remove-label guild:next-sprint`", self.plan)

    def test_the_decision_comment_line_plan_and_daily_read(self):
        d = {"id": 7, "decision": triage.NEXT_SPRINT, "priority": "P1", "duplicate_of": None, "reason": "r"}
        body = triage.decision_comment(3, d, [])
        marker = triage.DECISION_MARKER.format(meeting=3, key="D1:x")
        posted = marker + "\n" + body                                   # github.comment_once puts the marker first
        self.assertEqual(posted.split("\n")[1], "**Guild (gld) 트리아지 회의 3 — 결정: 다음 스프린트 (P1)**")
        self.assertIn("`**Guild (gld) 트리아지 회의 <k> — 결정: 다음 스프린트 (P1)**`", self.plan)
        close = triage.decision_comment(3, dict(d, decision=triage.CLOSE, priority="P3"), [])
        self.assertTrue(close.startswith("**Guild (gld) 트리아지 회의 3 — 결정: 닫음 (P3)**"))
        self.assertIn("`**Guild (gld) 트리아지 회의 <k> — 결정: 닫음 (P3)**`", self.daily)
        prefix = marker.split(" key=")[0].rsplit("=", 1)[0] + "="           # "<!-- guild:triage meeting="
        self.assertEqual(prefix, "<!-- guild:triage meeting=")
        jq = "select(.body | startswith(\"<!-- guild:triage meeting=\")) | .body | split(\"\\n\")[1]"
        for doc in (self.plan, self.daily):
            self.assertIn(jq, doc)

    def test_the_pr_note_review_carries(self):
        for decision, shown in ((triage.NEXT_SPRINT, "다음 스프린트"), (triage.BACKLOG, "백로그"),
                                (triage.CLOSE, "닫음")):
            self.assertEqual(triage.pr_note({"decision": decision}), f" · 회의: {shown}")
        self.assertEqual(triage.pr_note({"decision": triage.DUPLICATE, "duplicate_of": 5}), " · 회의: 중복 #5")
        self.assertIn("` · 회의: <다음 스프린트|백로그|닫음|중복 #m>`", self.review)

    def test_the_cli_and_the_digest_fields(self):
        self.assertIn("engine.py triage --repo OWNER/REPO --facts-only --json", self.daily)
        self.assertIn("`input.candidates`", self.daily)
        for doc in (self.daily, self.retro):
            self.assertIn("engine.py records digest --repo OWNER/REPO --kind triage --json", doc)
        line = digest.triage_line({"meeting": 1, "repo": "o/r", "held": True, "decisions": [{"decision": "close"}],
                                   "candidates": [1], "applied": [1], "cost_usd": 1.2})
        for field in ("meeting", "held", "failure", "candidates", "decisions", "applied", "cost_usd", "dry_run"):
            self.assertIn(field, line)
            self.assertIn(field, self.daily, field)

    def test_no_promise_this_edition_does_not_keep(self):
        for doc in (self.plan, self.daily, self.retro):
            self.assertIn("only when a human runs", doc)
            self.assertNotIn("the meeting will run\" ", doc)
            self.assertIn("`features.triage-auto`", doc, "1.5.7 M: the switch that opens them on their own")
        self.assertIn('features.known["triage-auto"].enabled', self.daily)
        self.assertEqual(triage.AUTO_SWITCH, "triage-auto")
        self.assertIn("a meeting cannot add a member to a running sprint", self.retro)
        # what the retro sentence rests on: nothing in this build passes can_add=True (TR5 will)
        self.assertIs(inspect.signature(triage.allowed).parameters["can_add"].default, False)
        self.assertNotIn(triage.THIS_SPRINT, triage.allowed(triage.MEMBER)["decisions"])


if __name__ == "__main__":
    unittest.main()
