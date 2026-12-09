"""1.4.0 merge 2 (wiring b): `engine.py health propose` through G1's proposal-issue device (evolveissues.make_drafts,
the `health` row of data/evolve/issues.json) against evalgh, the fake GitHub of an evaluation run — the engine's own
GitHub layer resolving `gh` on PATH, every write kept in the fake's state file, nothing reaching GitHub
(design v140/h1-method-health-design.md §5.2–§5.4, §9 last row: the caps, the cooling, the back-pressure, the triage
label). No model call."""

import datetime
import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, evalgh, evolveissues as EI, health, healthscan as HS
from tests.helpers.gitrepo import GitRepo
from tests.test_evalgh import snapshot as issue_md

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO = "acme/app"
TODAY = "2026-12-09"
ON = {"features": {"health-facts": True, "health-propose": True}}
MARK = "<!-- guild:health path={} -->"


class Base(unittest.TestCase):
    config = ON
    labels = ("type:refactor",)

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-hdev-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        with open(os.path.join(ENGINE, "tests", "fixtures", "contracts", "health-snapshot.example.json"),
                  encoding="utf-8") as f:
            snap = json.load(f)
        snap["scanned_at"] = "2026-12-08T00:00:00Z"
        HS.save(self.home, REPO, snap, health.load_rule())
        self.repo = GitRepo.create(self.tmp, name="app", files={".claude/guild/config.json": json.dumps(self.config)})
        self.state_dir = os.path.join(self.tmp, "gh")
        st = evalgh.new_state(REPO, "main", self.repo.remote, issue_md(), created_at="2026-11-20T00:00:00Z")
        st["labels"] = sorted(set(st["labels"]) | set(self.labels))
        evalgh.install(os.path.join(self.tmp, "bin"), self.state_dir, st)
        self.env = dict(self.repo.env, PATH=os.path.join(self.tmp, "bin") + os.pathsep + "/usr/bin:/bin",
                        HOME=self.tmp, GLD_ENGINE_HOME=self.home)
        os.makedirs(os.path.join(self.home, "records"), exist_ok=True)

    def add_issue(self, labels, body="", state="OPEN", reason=None, closed_at=None):
        st = evalgh.load(self.state_dir)
        n = st["next_number"]
        st["next_number"] += 1
        st["issues"][str(n)] = {"number": n, "title": f"issue {n}", "body": body, "labels": list(labels),
                                "state": state, "state_reason": reason, "created_at": "2026-12-01T00:00:00Z",
                                "closed_at": closed_at, "kind": "issue"}
        st["labels"] = sorted(set(st["labels"]) | set(labels))
        with open(os.path.join(self.state_dir, evalgh.STATE_FILE), "w", encoding="utf-8") as f:
            json.dump(st, f)
        return n

    def propose(self, *argv):
        args = cli.build_parser().parse_args(["health", "propose", "--repo", REPO, "--home", self.home, "--git",
                                              self.repo.path, "--github", "--records",
                                              os.path.join(self.home, "records"), "--today", TODAY, "--json", *argv])
        out = io.StringIO()
        rc = HS.run_cli(args, self.env, out, plugin_root=PLUGIN_ROOT)
        return rc, out.getvalue()

    def made(self):
        """The guild:health issues the engine created in the fake: {number: issue}."""
        st = evalgh.load(self.state_dir)
        return {int(n): it for n, it in st["issues"].items()
                if it.get("login") == evalgh.ENGINE_LOGIN and "guild:health" in it["labels"]}

    def writes(self):
        return [c for c in evalgh.calls(self.state_dir) if c["kind"] != evalgh.READ]


class Creates(Base):
    def test_one_issue_its_mark_labels_body_and_ledger_line(self):
        rc, text = self.propose()
        self.assertEqual(rc, 0, text)
        rep = json.loads(text)
        (n, it), = self.made().items()
        self.assertEqual(rep["created"], [{"path": "lib/a.dart", "number": n, "status": "created", "why": "만듦"}])
        self.assertFalse(rep["dry_run"])
        first, rest = it["body"].split("\n", 1)
        self.assertEqual(first, MARK.format("lib/a.dart"))
        self.assertEqual(it["body"].count("<!-- guild:health"), 1, "the device writes the mark once")
        self.assertIn("**제품 코드는 바꾸지 않는다**", rest)                     # the draft's own body (H-5)
        self.assertEqual(it["title"], "test(health): safety net for lib/a.dart")
        self.assertEqual(it["labels"], ["guild:health", "type:refactor"])
        self.assertNotIn("guild:proposal", it["labels"])                      # GP6 never refuses it (H-7)
        led = list(EI.read_ledger(self.home, REPO).values())
        self.assertEqual([(e["kind"], e["path"], e["run"], e["source"], e["evidence"]) for e in led],
                         [("health", "lib/a.dart", None, "health-propose", ["health:0123456789ab:lib/a.dart"])])
        self.assertEqual(EI.outcomes(EI.read_ledger(self.home, REPO), "health",
                                     datetime.date(2026, 12, 9))["made"], 1)

    def test_no_type_label_the_repository_does_not_have(self):
        st = evalgh.load(self.state_dir)
        st["labels"] = [x for x in st["labels"] if x != "type:refactor"]
        with open(os.path.join(self.state_dir, evalgh.STATE_FILE), "w", encoding="utf-8") as f:
            json.dump(st, f)
        self.assertEqual(self.propose()[0], 0)
        (_, it), = self.made().items()
        self.assertEqual(it["labels"], ["guild:health"])

    def test_dry_run_makes_no_write(self):
        rc, text = self.propose("--dry-run")
        self.assertEqual(rc, 0, text)
        self.assertEqual(json.loads(text)["created"], [{"path": "lib/a.dart", "number": None, "status": "dry-run"}])
        self.assertEqual((self.made(), self.writes()), ({}, []))

    def test_the_next_call_takes_the_next_file_and_the_open_cap_of_two_holds(self):
        self.assertEqual(self.propose()[0], 0)
        rc, text = self.propose()                       # lib/a.dart has an open issue: left out; lib/b.dart next
        self.assertEqual([c["path"] for c in json.loads(text)["created"]], ["lib/b.dart"])
        rc, text = self.propose()                       # 2 open guild:health = H1's own cap (rule caps.open)
        rep = json.loads(text)
        self.assertEqual((rep["created"], rep["blocked_by"]), ([], ["open"]))
        self.assertEqual(len(self.made()), 2)


class Caps(Base):
    def test_the_shared_open_cap_counts_both_rows(self):
        for _ in range(4):
            self.add_issue(["guild:proposal"])
        rc, text = self.propose()
        rep = json.loads(text)
        self.assertEqual((rc, rep["created"], rep["blocked_by"]), (0, [], ["shared-open"]))
        self.assertEqual(self.writes(), [])

    def test_the_device_holds_the_one_cap_even_when_the_state_is_stale(self):
        """`health propose --state FILE` with a stale count (0 open proposals) still meets the device's own count of
        every row's label: total_open_max of data/evolve/issues.json — one number."""
        for _ in range(4):
            self.add_issue(["guild:proposal"])
        state = os.path.join(self.tmp, "state.json")
        with open(state, "w", encoding="utf-8") as f:
            json.dump({"health_issues": [], "proposals_open": 0, "held_paths": [], "started": [], "next_paths": []}, f)
        args = cli.build_parser().parse_args(["health", "propose", "--repo", REPO, "--home", self.home, "--git",
                                              self.repo.path, "--state", state, "--today", TODAY, "--json"])
        out = io.StringIO()
        self.assertEqual(HS.run_cli(args, self.env, out, plugin_root=PLUGIN_ROOT), 0, out.getvalue())
        c, = json.loads(out.getvalue())["created"]
        self.assertEqual((c["status"], c["number"]), ("skipped", None))
        self.assertIn("합계 4/4", c["why"])
        self.assertEqual(self.made(), {})

    def test_the_rule_has_no_shared_cap_of_its_own(self):
        rule = health.load_rule()
        self.assertEqual(rule["caps"]["shared_open_max"], EI.load_table()["total_open_max"])
        with open(health.RULE_FILE, encoding="utf-8") as f:
            self.assertNotIn("shared_open_max", json.load(f)["caps"])
        bad = os.path.join(self.tmp, "rule.json")
        with open(health.RULE_FILE, encoding="utf-8") as f:
            r = json.load(f)
        r["caps"]["shared_open_max"] = 9
        with open(bad, "w", encoding="utf-8") as f:
            json.dump(r, f)
        with self.assertRaises(health.HealthError):
            health.load_rule(bad)

    def test_the_label_is_one(self):
        from gxengine import github
        self.assertEqual(health.HEALTH_LABEL, github.HEALTH_LABEL)
        self.assertEqual(HS.other_labels(), [github.PROPOSAL_LABEL])
        self.assertEqual(health.HEALTH_MARK.search(EI.HEALTH_MARKER.format(path="lib/x.dart")).group(1), "lib/x.dart")
        self.assertEqual(health.TYPE_LABEL, EI.load_table()["kinds"]["health"]["type_labels"]["refactor"])

    def test_cooling_after_a_close_without_a_merge(self):
        """A health issue of lib/a.dart closed as not planned 8 days ago: its folder lib/ cools 90 days — both
        candidates are in it, so nothing is made and no write is sent; one merged (completed) 70 days ago no longer
        cools (60 days)."""
        n = self.add_issue(["guild:health"], body=MARK.format("lib/a.dart") + "\nx", state="CLOSED",
                           reason="NOT_PLANNED", closed_at="2026-12-01T00:00:00Z")
        rep = json.loads(self.propose()[1])
        self.assertEqual(rep["created"], [])
        self.assertEqual(self.writes(), [])
        st = evalgh.load(self.state_dir)
        st["issues"][str(n)].update(state_reason="COMPLETED", closed_at="2026-09-30T00:00:00Z")
        with open(os.path.join(self.state_dir, evalgh.STATE_FILE), "w", encoding="utf-8") as f:
            json.dump(st, f)
        rep = json.loads(self.propose()[1])
        self.assertEqual([c["status"] for c in rep["created"]], ["created"])

    def test_back_pressure_makes_nothing(self):
        rc, text = self.propose("--backpressure")
        rep = json.loads(text)
        self.assertEqual((rc, rep["created"], rep["blocked_by"]), (0, [], ["backpressure"]))
        self.assertEqual(self.writes(), [])


class OneIssuePerPath(Base):
    """1.4.0 merge 2 (wiring d): the flow's checkpoint (health propose) and the flow's evolve at the next boundary
    (an evolve run's refactor `issue` proposal through `evolve issues --kind health`) about the same file make one
    issue — the device finds the open one by its path mark; the ledger keeps one line."""

    def test_health_propose_then_the_evolve_run(self):
        self.assertEqual(self.propose()[0], 0)
        (n, _), = self.made().items()
        from gxengine import evolvepr
        from tests.test_evolveproposal import example
        p = example("refactor")
        p.update(id="h1", title="refactor(health): split lib/a.dart", path="lib/a.dart")
        rd = evolvepr.run_dir(self.home, REPO, 5)
        os.makedirs(rd)
        with open(os.path.join(rd, "proposals.json"), "w", encoding="utf-8") as f:
            json.dump([p], f)
        from gxengine import github
        rep = EI.run(REPO, 5, self.env, kind="health",
                     make_gh=lambda r: github.Gh(r, env=self.env, plugin_root=PLUGIN_ROOT), now=TODAY + "T01:00:00Z")
        self.assertEqual([(r["issue"], r["created"]) for r in rep["rows"]], [(n, False)])
        self.assertEqual(len(self.made()), 1)
        self.assertEqual(list(EI.read_ledger(self.home, REPO)), [n])


class Switch(Base):
    def test_off_on_github_s_default_branch_refuses(self):
        """--git's line says on, the default branch the device reads through GitHub says off: refused, nothing made."""
        self.repo.write(".claude/guild/config.json", json.dumps({"features": {}}))
        self.repo.commit("off")
        self.repo.push("main")
        self.repo.git("reset", "-q", "--hard", "HEAD~1")
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        rc, text = self.propose()
        self.assertEqual(rc, 4, text)
        self.assertIn("features.health-propose is off on the default branch", text)
        self.assertEqual(self.made(), {})


class Triage(Base):
    config = {"features": {"health-facts": True, "health-propose": True, "triage": True}}

    def test_no_triage_label(self):
        """The triage meeting reads the engine's follow-ups only (guild:followup + its marker): a health issue with
        guild:triage would wait for a meeting that never takes it. It waits by not being Ready instead."""
        self.assertEqual(self.propose()[0], 0)
        (_, it), = self.made().items()
        self.assertNotIn("guild:triage", it["labels"])


if __name__ == "__main__":
    unittest.main()
