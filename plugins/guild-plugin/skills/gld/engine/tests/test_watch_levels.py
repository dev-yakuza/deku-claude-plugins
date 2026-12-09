"""1.4.0 G1 W4–W5: watch mark / report — the shadow comparison (precision, recall per kind) — and the levels
(design v140/g1-goal-watch-design.md §3.2, §3.3, §4)."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, experiments, watch as W, watchrun as R
from tests.test_watch import issue, stop_line


class Marks(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        self.env = {"GLD_ENGINE_HOME": self.home, "HOME": self.tmp}

    def cli(self, *argv):
        out = io.StringIO()
        return cli.main(["watch", *argv], environ=self.env, out=out), out.getvalue()

    def raised(self, code, step, n=2, repo="o/a", issue_no=1):
        issue(self.home, repo, issue_no, [stop_line(f"2026-12-0{i + 1}T10:00:00Z", code, step) for i in range(n)])
        return R.scan(self.env)

    def fid(self, rep, where):
        return next(f["id"] for f in rep["findings"] if f["where"] == where)

    def test_agree_disagree_and_the_report(self):
        rep = self.raised("session-limit", "implement")
        a = self.fid(rep, "session-limit @ implement")
        rep = self.raised("output-format-twice", "test", issue_no=2)
        b = self.fid(rep, "output-format-twice @ test")
        self.assertEqual(self.cli("mark", a, "--as", "agree", "--note", "the  quota\nagain")[0], 0)
        self.assertEqual(self.cli("mark", b, "--as", "disagree")[0], 0)
        self.assertEqual(self.cli("mark", b, "--as", "agree")[0], 0)            # the last mark counts
        rc, text = self.cli("report", "--json")
        row = next(r for r in json.loads(text)["kinds"] if r["kind"] == "engine-stop")
        self.assertEqual({k: row[k] for k in ("raised", "marked", "agree", "disagree", "precision", "recall")},
                         {"raised": 2, "marked": 2, "agree": 2, "disagree": 0, "precision": 1.0, "recall": 1.0})
        f = R.state(R.read_ledger(self.env)[0])[a]
        self.assertEqual(f["marks"][0]["note"], "the quota again")
        rc, text = self.cli("show", a)
        self.assertIn("판정 agree", text)

    def test_missed_by_evidence_id_and_by_a_watching_finding(self):
        rep = self.raised("session-limit", "implement", n=1)
        w = self.fid(rep, "session-limit @ implement")
        self.assertEqual(self.cli("mark", w, "--as", "agree")[0], 4)           # never raised
        self.assertEqual(self.cli("mark", w, "--as", "missed")[0], 0)
        self.assertEqual(self.cli("mark", "stop:o/b#9:2026-12-01T00:00:00Z:base-red", "--as", "missed")[0], 4)
        rc, text = self.cli("mark", "stop:o/b#9:2026-12-01T00:00:00Z:base-red", "--as", "missed", "--kind", "repo-env")
        self.assertEqual(rc, 0)
        self.assertEqual(self.cli("mark", "w:000000000000", "--as", "missed", "--kind", "repo-env")[0], 4)
        self.assertEqual(self.cli("mark", "stop:x", "--as", "agree")[0], 4)
        rep = R.report(self.env)
        rows = {r["kind"]: r for r in rep["kinds"]}
        self.assertEqual((rows["engine-stop"]["missed"], rows["engine-stop"]["recall"]), (1, 0.0))
        self.assertEqual((rows["repo-env"]["missed"], rows["repo-env"]["precision"]), (1, None))
        rep2 = self.raised("session-limit", "implement", n=2, issue_no=3)
        self.assertEqual(self.cli("mark", self.fid(rep2, "session-limit @ implement"), "--as", "missed")[0], 4)

    def test_the_report_table(self):
        rep = self.raised("session-limit", "implement")
        self.cli("mark", self.fid(rep, "session-limit @ implement"), "--as", "disagree")
        rc, text = self.cli("report")
        self.assertIn("| engine-stop | 1 | 1 | 0 | 1 | 0 | 0.0 | — | L0 |", text)
        self.assertNotIn("| repo-env |", text)


def finding(kind="engine-stop", marks=(), handling=(), fid="w:000000000001"):
    return {"id": fid, "kind": kind, "marks": [{"as": m, "at": "t"} for m in marks], "handling": list(handling)}


class Levels(unittest.TestCase):
    """W5: L0 → L1 → L2 boundaries, the stop rules (data/watch/levels.json)."""

    def test_the_table(self):
        t = W.load_levels()
        self.assertEqual([l["level"] for l in t["levels"]], ["L0", "L1", "L2", "L3"])
        self.assertEqual((t["levels"][1]["up"], t["levels"][1]["down"], t["levels"][2]["up"], t["stop"]),
                         ({"precision_min": 0.7, "marks_min": 10}, {"precision_below": 0.5},
                          {"proposals_min": 5, "moved_ratio_min": 0.6}, {"failed_experiments": 2, "disagree_freeze": 3}))
        self.assertFalse(t["levels"][3]["enabled"])

    def stats(self, agree, disagree, proposals=0, moved=0):
        fs = [finding(marks=["agree"], fid=f"w:{i:012x}") for i in range(agree)]
        fs += [finding(marks=["disagree"], fid=f"w:{100 + i:012x}") for i in range(disagree)]
        props = [f["id"] for f in fs[:proposals]]
        for f in fs[:moved]:
            f["handling"].append({"kind": "experiment", "ref": "exp-1", "state": "open", "at": "t"})
        return W.kind_stats(fs, props)["engine-stop"]

    def test_l0_to_l1_at_precision_0_7_over_10_marks(self):
        self.assertEqual(W.level_of(self.stats(6, 3))[0], "L0")                  # 9 marks
        self.assertEqual(W.level_of(self.stats(7, 3))[0], "L1")                  # 0.7 over 10
        self.assertEqual(W.level_of(self.stats(6, 4))[0], "L0")                  # 0.6
        self.assertIn("정밀도 <0.5", W.level_of(self.stats(4, 6))[1])

    def test_l1_to_l2_at_5_proposals_and_0_6_moved(self):
        self.assertEqual(W.level_of(self.stats(10, 0, proposals=4, moved=4))[0], "L1")
        self.assertEqual(W.level_of(self.stats(10, 0, proposals=5, moved=2))[0], "L1")   # 0.4
        self.assertEqual(W.level_of(self.stats(10, 0, proposals=5, moved=3))[0], "L2")   # 0.6
        self.assertEqual(W.level_of(self.stats(6, 4, proposals=5, moved=5))[0], "L0")    # L1's condition first

    def test_two_failed_experiments_stop_three_disagrees_freeze(self):
        h = [{"kind": "experiment", "ref": f"exp-{i}", "state": s, "at": "t"}
             for i, s in enumerate(("discarded", "inconclusive"))]
        self.assertEqual(W.stopped(finding(handling=h[:1])), None)
        self.assertEqual(W.stopped(finding(handling=h))[0], "stop")
        self.assertEqual(W.stopped(finding(marks=["disagree", "agree", "disagree"])), None)
        self.assertEqual(W.stopped(finding(marks=["disagree"] * 3))[0], "freeze")


class Next(Marks):
    """W5: watch next, and experiment new --evidence w:<id> written back into the finding ledger."""

    def test_l0_next_steps_and_an_experiment_written_back(self):
        rep = self.raised("session-limit", "implement")
        fid = self.fid(rep, "session-limit @ implement")
        rc, text = self.cli("next", fid)
        self.assertEqual(rc, 0)
        self.assertIn(f"{fid} engine-stop (guild) raised — L0", text)
        self.assertIn(f"`watch mark {fid} --as agree|disagree`", text)
        self.assertNotIn("실험 초안", text)
        line, _ = experiments.new(self.env, "fewer session-limit stops", "threshold",
                                  "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n", evidence=[fid])
        rep = R.next_step(self.env, fid)
        self.assertEqual(rep["status"], "raised")                     # the ledger's status until the next scan
        got = R.state(R.read_ledger(self.env)[0])[fid]["handling"]
        self.assertEqual([(h["kind"], h["ref"], h["state"]) for h in got], [("experiment", line["id"], "open")])
        scan = R.scan(self.env)
        self.assertEqual(next(f for f in scan["findings"] if f["id"] == fid)["status"], "handled")
        experiments.record(self.env, line["id"], {"verdict": "discard", "reason": "no change"})
        R.scan(self.env)
        got = R.state(R.read_ledger(self.env)[0])[fid]
        self.assertEqual((got["status"], got["handling"][-1]["state"]), ("raised", "discarded"))
        rc, text = self.cli("next", fid, "--json")
        self.assertEqual(json.loads(text)["level"], "L0")

    def test_a_repository_environment_finding_is_not_the_engine_s(self):
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "blocked", "verify", reason="env-problem"),
                                    stop_line("2026-12-02T10:00:00Z", "blocked", "verify", reason="env-problem")])
        rep = R.scan(self.env)
        fid = self.fid(rep, "blocked @ verify")
        self.assertIn("저장소 환경", R.next_step(self.env, fid)["actions"][0])
        self.assertEqual(self.cli("next", "w:000000000000")[0], 4)


if __name__ == "__main__":
    unittest.main()
