"""Readiness T4 P1 → single name: R4-12 with an Issue that Guild 0.98.7 labelled, and one the retired development
channel labelled.

Guild 0.98.7's stage labels (OLD below) are this edition's own prefix: such an Issue starts from analyze and its old
stage labels come off, the done label on an open Issue without a pull request stops for a human (done-unconfirmed), an
open 0.98.7 pull request that closes it refuses the start (open-closing-pr). The retired development channel's
labels are nobody's any more: nothing refuses them (until the single name: `stable-label`) and the engine leaves them
where they are."""

import unittest

from gxengine import defaults
from tests.test_t1_guards import T1, issue_rules, pr, pr_list

OLD = ("guild:execute", "guild:qa", "guild:design")
OLD_DONE = "guild:done"
OLD_GONE = ("guild%3Aexecute", "guild%3Aqa", "guild%3Adesign")
RETIRED = ("gx:plan", "gx:needs-human")                 # old-channel: labels of the retired development channel


class Prefixes(unittest.TestCase):
    def test_the_engine_names(self):
        self.assertEqual(defaults.LABEL_PREFIX, "guild:")
        self.assertEqual(defaults.MARKER_PREFIX, "<!-- guild:")


class Guild0987Issue(T1):
    def deletes(self):
        return [c["argv"][3].rsplit("/", 1)[1] for c in self.w.gh.calls
                if c["argv"][:3] == ["api", "-X", "DELETE"] and "/labels/" in c["argv"][3]]

    def test_stage_labels_without_records(self):
        self.w.set_gh(issue_rules(labels=OLD + ("type:feature",)))
        rc = self.run4(self.leader(), mode="unattended")
        self.ok(rc)
        self.assertEqual(self.state()["steps"][0]["id"], "analyze")
        self.assertEqual(self.session.calls[0]["step"], "analyze", "the work starts from analyze")
        gone = self.deletes()
        for name in OLD_GONE:
            self.assertEqual(gone.count(name), 1, (name, gone))
        self.assertNotIn("type%3Afeature", gone)
        self.assertIn("starting from analyze", self.w.out.getvalue())
        self.assertFalse([l for l in self.log() if (l.get("data") or {}).get("refused")], "no refusal on the way")

    def test_done_without_a_pull_request(self):
        for mode in ("attended", "unattended"):
            with self.subTest(mode=mode):
                self.w.set_gh(issue_rules(labels=(OLD_DONE,)))
                self.assertRefusedBeforeAnything(self.run4(self.leader(), mode=mode), "done-unconfirmed")

    def test_done_with_its_0987_pull_request_open(self):
        rows = [pr(1924, "feature/#42-quiz", body="Adds the row.\n\nCloses #42")]
        self.w.set_gh(issue_rules(labels=(OLD_DONE, "guild:qa"), extra=[pr_list(rows)]))
        self.assertRefusedBeforeAnything(self.run4(self.leader(), mode="unattended"), "open-closing-pr")


class RetiredChannelIssue(T1):
    def test_its_labels_neither_refuse_nor_come_off(self):
        self.w.set_gh(issue_rules(labels=RETIRED + ("type:feature",)))
        rc = self.run4(self.leader(), mode="unattended")
        self.ok(rc)
        self.assertEqual(self.session.calls[0]["step"], "analyze")
        gone = [c["argv"][3] for c in self.w.gh.calls
                if c["argv"][:3] == ["api", "-X", "DELETE"] and "/labels/" in c["argv"][3]]
        self.assertFalse([g for g in gone if "gx%3A" in g], gone)            # old-channel: its labels stay
        self.assertFalse([l for l in self.log() if (l.get("data") or {}).get("refused")], "no refusal on the way")


if __name__ == "__main__":
    unittest.main()
