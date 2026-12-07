"""1.2.0 L10 — the leader decisions of large effect in the PR body (policy.judgment `large`, prbody, output only).

With features.disclosure on (the disclosure summary given, whatever its status) a large decision is a rank-2
「리뷰어가 볼 것」 candidate: requested steps declined at the add limit, once more past a limit and the soft budget
passed get a `leader-large` line of their own from state.leader_calls; an open major the done gate accepted as it is is
`major-accepted` (its line unchanged); the kinds another line already names keep that line. Off: no byte moves."""

import copy
import unittest
from unittest import mock

from gxengine import prbody
from gxengine.policy import disclosure, judgment
from tests import test_open_findings as OF
from tests import test_prbody as TP
from tests import test_stage4_pr_body as T4

ON = disclosure.summary(None, step="implement", attempt=None)        # on, no report: L10 needs no ok summary


def call(situation, answer, k, step=None, reason="other"):
    return {"kind": "needs-leader", "k": k, "sessions": [k], "situation": situation, "step": step, "answer": answer,
            "reason": reason, "cost_usd": 0.3, "counted": True, "failed": None}


CALLS = [call("on-fail-exceeded", "rerun", 11, "implement", "real-defect"),
         call("soft-budget", "rerun", 12, "implement", "acceptance-met"),
         call("step-add-limit", "continue", 13),
         call("step-removal-request", "skip", 14, "qa"),          # the leader-skip line names it
         call("blocked", "rerun", 15, "implement", "transient"),  # not large
         call("session-limit", "escalate", 16)]                   # not large
NOTES = {prbody.leader_note_key(CALLS[0]): "The flaky timer test is fixed by the second try.\nmore"}


def build(summ=ON, calls=CALLS, stage4=T4.FULL, findings=None, open_findings=None):
    """(items, body) of scenario3 with `calls` appended to state.leader_calls."""
    proc, state, fb, results, cfg, qa, analysis, lead = TP.scenario3(
        TP.answer3(findings=list(findings)) if findings is not None else None)
    state = copy.deepcopy(state)
    state["leader_calls"] = state["leader_calls"] + list(calls)
    lead = dict(lead, notes=dict(lead.get("notes") or {}, **NOTES))
    if open_findings is not None:
        lead["open_findings"] = list(open_findings)
    got = []
    real = prbody._disclosures

    def spy(*a, **kw):
        got.append(real(*a, **kw))
        return got[-1]
    kw = {"disclosure_summary": summ} if summ is not None else {}
    with mock.patch.object(prbody, "_disclosures", spy):
        body = prbody.build(proc, state, fb, results, cfg, T4.QA, analysis, leader=lead, public_repo=False,
                            stage3={"is_private": True, "dry_run": False, "followups": None}, stage4=stage4, **kw)
    return got[0], body


class LeaderLines(unittest.TestCase):
    def test_one_line_per_large_call_no_other_line_names(self):
        items, _ = build()
        large = [d for d in items if d.kind == "leader-large"]
        self.assertEqual([d.line for d in large], [
            "- 리더 판단 (상한 뒤 한 번 더): `on-fail-exceeded` → `rerun` `implement` · 이유 `real-defect` — The flaky "
            "timer test is fixed by the second try.",
            "- 리더 판단 (소프트 예산을 넘어 계속): `soft-budget` → `rerun` `implement` · 이유 `acceptance-met`",
            "- 리더 판단 (요청 단계 거절(추가 상한)): `step-add-limit` → `continue` · 이유 `other`"])
        self.assertTrue(all(d.rank == 2 and not d.listed and d.source == "state:leader_calls" for d in large))

    def test_the_top_names_them_before_the_assumptions(self):
        _, body = build()
        top = T4.top(body)
        self.assertTrue(any("리더 판단 (상한 뒤 한 번 더)" in x for x in top), top)
        at = next(i for i, x in enumerate(top) if "리더 판단 (상한 뒤 한 번 더)" in x)
        later = [i for i, x in enumerate(top) if "분석의 가정" in x]
        self.assertTrue(not later or later[0] > at, top)

    def test_the_work_log_keeps_every_decision(self):
        """「리더 결정」 lists every call, large or not — the PR line is a candidate only."""
        _, body = build(stage4=None)
        for c in CALLS:
            self.assertIn(f"`{c['situation']}`: `{c['answer']}`", body)

    def test_stage_3_and_off_have_no_line(self):
        for summ, stage4 in ((None, T4.FULL), (ON, None)):
            with self.subTest(on=summ is not None, stage4=stage4 is not None):
                items, _ = build(summ=summ, stage4=stage4)
                self.assertNotIn("leader-large", [d.kind for d in items])

    def test_an_unanswered_call_is_no_decision(self):
        items, _ = build(calls=[dict(call("soft-budget", "rerun", 21), answer=None, failed="timeout")])
        self.assertNotIn("leader-large", [d.kind for d in items])


class MajorAccepted(unittest.TestCase):
    def kinds(self, summ):
        items, body = build(summ=summ, calls=(), findings=(OF.ACCEPT_O1, OF.FOLLOW_O2),
                            open_findings=(OF.O1, OF.O2))
        return [(d.kind, d.rank) for d in items if "지적" in d.line], [d.line for d in items if "지적" in d.line]

    def test_accepted_is_rank_2_the_line_unchanged(self):
        on, on_lines = self.kinds(ON)
        off, off_lines = self.kinds(None)
        self.assertEqual(on, [("major-accepted", 2), ("major-finding", 4)])
        self.assertEqual(off, [("major-finding", 4), ("major-finding", 4)])
        self.assertEqual(on_lines, off_lines)


class Table(unittest.TestCase):
    def test_every_shown_by_kind_is_a_pr_line_of_rank_2_or_higher(self):
        for kind in judgment.large_kinds():
            with self.subTest(kind=kind):
                self.assertIn(kind, prbody.LARGE_KIND_KO)
                shown = judgment.large_shown_by(kind)
                self.assertLessEqual(prbody.DISCLOSURE_RANK[shown or "leader-large"], 2)
        self.assertLessEqual(prbody.DISCLOSURE_RANK["major-accepted"], 2)


if __name__ == "__main__":
    unittest.main()
