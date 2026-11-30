"""1.0.4 (D4): an Issue closed on GitHub while the engine runs stops it before the next step (`issue-closed`, a
human's: rerun once reopened, or escalate). Before, `_pre_step` never looked at the Issue's state: the engine went on
and opened a pull request for a closed Issue."""

import copy
import unittest

from gxengine import codes, driver, lifecycle, statemachine
from tests import c_world as W
from tests import s3_world as S


def rules(open_reads=None):
    """gh rules whose Issue reads OPEN `open_reads` times, then CLOSED (None: always CLOSED)."""
    r = W.gh_rules()
    view = next(x for x in r["rules"] if x["args"][:2] == ["issue", "view"])
    closed = copy.deepcopy(view)
    closed["json"].update(state="CLOSED", stateReason="NOT_PLANNED")
    at = r["rules"].index(view)
    if open_reads is None:
        r["rules"][at] = closed
    else:
        view["times"] = open_reads
        r["rules"].insert(at + 1, closed)
    return r


class Codes(unittest.TestCase):
    def test_a_humans_stop(self):
        R = codes.StopReason.ISSUE_CLOSED.value
        self.assertEqual(R, "issue-closed")
        self.assertEqual(codes.STAGE3_ALLOWED_ANSWERS[R], ("rerun", "escalate"))
        self.assertNotIn(R, codes.STAGE3_LEADER_SITUATIONS)
        self.assertEqual(statemachine.stop_status(R, 4), "needs_human")
        self.assertEqual(codes.stop_cause(R), "issue")


class ClosedWhileRunning(S.Stage3):
    def test_the_next_step_does_not_run_and_rerun_goes_on_once_reopened(self):
        self.w.set_gh(rules(open_reads=2))              # the start and the first step read it open
        ld = self.leader()
        self.assertEqual(self.run3(ld), driver.EXIT_NEEDS_HUMAN)
        st = self.state()
        self.assertEqual((st["stop"]["status"], st["stop"]["reason"]), ("needs_human", "issue-closed"))
        self.assertIn("NOT_PLANNED", st["stop"]["note"])
        stopped = st["stop"]["step"]
        self.assertNotEqual(stopped, st["steps"][0]["id"])
        self.assertEqual(next(s for s in st["steps"] if s["id"] == stopped)["status"], "pending")
        self.assertEqual(ld.calls, [], "a human's stop: the leader is not asked")
        self.assertEqual(lifecycle.allowed_answers("issue-closed", st, stage=3), ["rerun", "escalate"])
        self.w.set_gh(rules())                           # still closed: rerun stops again at once
        self.assertEqual(self.run3(ld, answer={"answer": "rerun"}), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual((self.state()["stop"]["reason"], self.state()["stop"]["step"]), ("issue-closed", stopped))
        self.w.set_gh(W.gh_rules())                      # reopened
        self.ok(self.run3(ld, answer={"answer": "rerun"}))

    def test_escalate_while_still_closed_is_not_refused(self):
        """trunk (RB2 × D4): RB2 refuses a resume of an unfinished run of a closed Issue, but not at this stop —
        escalate is the documented way to stop for good while the Issue stays closed."""
        self.w.set_gh(rules(open_reads=2))
        ld = self.leader()
        self.assertEqual(self.run3(ld), driver.EXIT_NEEDS_HUMAN)
        self.w.set_gh(rules())
        code = self.run3(ld, answer={"answer": "escalate", "reason": "needs-human-decision", "note": "not now"})
        self.assertNotEqual(code, driver.EXIT_REFUSED, self.w.out.getvalue())
        self.assertNotIn("reopen it to continue", self.w.out.getvalue())


if __name__ == "__main__":
    unittest.main()
