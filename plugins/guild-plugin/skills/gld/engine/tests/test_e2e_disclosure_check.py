"""1.2.0 D3 end to end: a repository with features.disclosure on runs the bug template with disclosure-check — the
step the contract data/steps/disclosure-check.json alone adds — inside the REAL driver loop (z_world: real units,
fake claude and gh, real git and srt; no paid call).

  - the plan's revision has disclosure-check right before the first review step (after e2e)
  - it passes, its facts carry run.checker with the fix step's disclosure.report summed up, run.log the lines
  - the Issue reaches its PR as the bug template does without it
"""

import json
import os
import unittest

from gxengine import driver, store
from tests import z_world as Z
from tests.test_e2e_stage3 import START, Base, steps_of
from tests.helpers import heavyjob

setUpModule, tearDownModule = heavyjob.module_lock(__name__)   # 1.5.6 G1 N6: a heavy job of the machine


class DisclosureCheckOn(Base):
    cfg_extra = {"features": {"disclosure": True}}

    def test_bug_with_the_switch_on(self):
        self.bug_until_done_gate()
        self.leader("done-gate", Z.approve3())
        rc = self.w.run()
        self.assertEqual(rc, driver.EXIT_OK, self.out())
        st = self.w.state()
        self.assert_all_done(st)
        tpl = [s["id"] for s in Z.instructions.load_default_template("bug", stage=3)["steps"]]
        at = tpl.index("review-design")
        self.assertEqual([s["id"] for s in st["steps"]], START + tpl[:at] + ["disclosure-check"] + tpl[at:])
        proc = json.loads(self.w.wt_git("show", f"HEAD:{Z.SPECS}/procedure.yaml"))
        self.assertIn({"id": "disclosure-check", "run": "disclosure-check"}, proc["steps"])
        self.assertEqual(steps_of(st)["disclosure-check"], "done")
        fx = store.read_facts(self.w.paths(), "disclosure-check", 1)
        run = fx["run"]
        self.assertEqual((run["exit_code"], run["checker"]["module"]), (0, "disclosure_check"))
        rows = run["checker"]["summary"]["reports"]
        self.assertEqual([r["step"] for r in rows], ["reproduce", "fix"])
        self.assertEqual([r["status"] for r in rows], ["ok", "ok"], rows)
        self.assertEqual(run["checker"]["summary"]["branch"], rows[-1])
        with open(os.path.join(self.w.paths().attempt_dir("disclosure-check", 1), "run.log"), encoding="utf-8") as f:
            self.assertIn("report only", f.read())
        self.assertEqual(len(self.w.posts("/pulls")), 1)


if __name__ == "__main__":
    unittest.main()
