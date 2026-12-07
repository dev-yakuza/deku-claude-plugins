"""1.2.0 M10b: `engine.py evalset run` — the evaluation set runner. No paid call: the fake claude everywhere, the
runner's own fake GitHub (evalgh) in front of the engine, a temporary repository as the user's checkout.

- one case end to end with the REAL engine of this tree (a short stage-1 world: analyze → ac-format → plan →
  implement → test → review → qa → pr, the real srt), then scored: the user's checkout and its remote untouched, every
  GitHub call answered by the fake, the tests' own fake gh never reached
- dry run: the expected cost, nothing written
- the cap, the account's usage limit (stop, exit 4, --resume), the human answers replayed — with a stub engine tree
  (`--engine`), which plays the engine's exit codes and records
- the cases folder of a tree of this plugin is refused
"""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

from gxengine import cli, evalgh, evalrun, evalset, github
from tests import c_world as W
from tests import z_world as Z
from tests.helpers import fakes
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SNAPSHOT = ("Issue 42: Show the quiz type\n========\n\n- state: OPEN\n- labels: (none)\n\nBody\n----\n\n"
            "Please show the quiz type.\n\nCollaborator comments\n---------------------\n\n(none)\n\n"
            "Referenced issues\n-----------------\n\n(none)\n")


def make_case(base, cid="app-42", number=42, cost=3.0, human_answers=(), must_change=("src/app.py",)):
    with open(os.path.join(fakes.FIXTURES, "contracts", "evalset-case.example.json"), encoding="utf-8") as f:
        c = json.load(f)
    snap = SNAPSHOT.replace("Issue 42:", f"Issue {number}:")
    c.update({"id": cid, "repo": "acme/app", "base_sha": base,
              "issue": {"number": number, "title": "Show the quiz type", "labels": [], "snapshot_file": cid + ".issue.md",
                        "snapshot_sha256": evalset.sha256_text(snap)},
              "expected": {"outcome": "done", "stop_step": None, "must_change": list(must_change),
                           "must_not_change": [".github/**"], "must_pass": [{"step": "test", "cmd": None}]},
              "acs": [{"id": 1, "text": "The settings screen shows a quiz type row.", "verdict": None}],
              "human_answers": list(human_answers), "writers": []})
    c.pop("done_gate", None)
    c["source"] = dict(c["source"], records=f"acme/app/{number}")
    c["baseline"] = dict(c["baseline"], cost_usd=cost)
    return c, snap


def write_cases(folder, *pairs):
    os.makedirs(folder, exist_ok=True)
    for c, snap in pairs:
        with open(os.path.join(folder, c["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(c, f)
        with open(os.path.join(folder, c["issue"]["snapshot_file"]), "w", encoding="utf-8") as f:
            f.write(snap)


def repo_facts(path, env):
    """What a run may not change in the user's checkout (and its remote): refs, worktrees, status, objects count."""
    def g(*a):
        return subprocess.run(["git", *a], cwd=path, env=env, capture_output=True, text=True).stdout
    return {"refs": g("for-each-ref", "--format=%(refname) %(objectname)"), "worktrees": g("worktree", "list"),
            "status": g("status", "--porcelain"), "remote": g("ls-remote", "origin"),
            "objects": g("count-objects", "-v")}


def file_facts(path):
    with open(path, encoding="utf-8") as f:
        return f.read(), os.stat(path).st_mtime_ns


def run_cli(argv, env):
    buf = io.StringIO()
    rc = cli.main(argv, environ=env, out=buf)
    return rc, buf.getvalue()


class EndToEnd(unittest.TestCase):
    """The real engine of this tree, stage 1, a short template — through `engine.py evalset run`."""

    def setUp(self):
        self.tmp = Z.new_tmp()
        self.addCleanup(Z.rmtree, self.tmp)
        steps = W.template()["steps"]               # implement → test → review → pr, with the qa step before pr
        qa = dict(next(s for s in Z.feature_steps() if s["id"] == "qa"),
                  inputs=["in:review.diff", "docs/specs/{issue}/analysis.md", "in:leader-decision.md"])
        steps.insert(len(steps) - 1, qa)
        self.w = Z.ZWorld(self.tmp, steps=steps)
        impl = Z.role_scenario("implement")
        impl["actions"] = [{"op": "write", "path": "src/app.py", "content": "x = 2\n"},
                           {"op": "git", "args": ["commit", "-qam", "feat: show the quiz type"]}]
        review = Z.role_scenario("review-design")
        review["structured_output"] = Z.review_result(["test-quality"], reviewed=("src/app.py",))
        for scn in (Z.role_scenario("analyze"), impl, review, Z.role_scenario("qa")):
            self.w.add(scn)
        self.cases = os.path.join(self.tmp, "cases")
        write_cases(self.cases, make_case(self.w.repo.head()))

    def test_one_case_end_to_end_then_scored(self):
        env = self.w.environ
        before = repo_facts(self.w.repo.path, self.w.repo.env)
        rc, out = run_cli(["evalset", "run", "--cases", self.cases, "--checkout", f"acme/app={self.w.repo.path}",
                           "--max-total-usd", "10", "--yes", "--run-id", "e2e", "--engine-stage", "1",
                           "--poll", "0.2"], env)
        self.assertEqual(rc, 0, out)
        run_dir = os.path.join(self.w.engine_home, "evalset", "runs", "e2e")
        self.assertIn(f"done: {os.path.realpath(run_dir)}", out)
        with open(os.path.join(run_dir, "results", "app-42.json"), encoding="utf-8") as f:
            res = evalset.check_result(json.load(f), "result")
        self.assertEqual((res["status"], res["outcome"], res["stop_step"], res["human_answers"]), ("ran", "done", None, 0))
        self.assertIn("src/app.py", res["changed_paths"])
        self.assertIn("docs/specs/42/analysis.md", res["changed_paths"])
        self.assertIn({"step": "test", "exit_code": 0}, res["runs"])
        self.assertEqual(res["cost_usd"], 4.0)                     # four fake sessions at $1
        self.assertEqual(res["engine_version"], evalrun.engine_version(evalrun.THIS_ENGINE))
        # scored like any result: the case passes
        rc, out2 = run_cli(["evalset", "score", "--cases", self.cases, os.path.join(run_dir, "results")], env)
        self.assertEqual(rc, 0, out2)
        self.assertIn("| app-42 #1 | ran | done → done | 1/1 | 0 | 1/1 | — | — | 예 | $3.00 → $4.00 |", out2)
        # the run's report: the fake GitHub got the PR and the summary, nothing unanswered
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
            row = json.load(f)["rows"][0]
        self.assertEqual((row["status"], row["tmp_removed"]), ("ran", True))
        self.assertEqual(row["github"]["unsupported"], [], row["github"])
        self.assertEqual(len(row["github"]["pulls"]), 1)
        self.assertGreaterEqual(row["github"]["comments_written"], 1)
        self.assertFalse(os.path.lexists(os.path.join(self.w.engine_home, "tmp", "evalset", "e2e")))
        gh_state = evalgh.load(os.path.join(run_dir, "cases", "1-app-42", "github"))
        pr = list(gh_state["pulls"].values())[0]
        self.assertEqual((pr["head"], pr["base"]), ("gld/42", "main"))
        self.assertTrue(pr["body"].rstrip().endswith("Closes #42"))
        # the tests' own fake gh (and so any gh behind the evaluation's) was never reached
        self.assertEqual(self.w.gh_calls(), [])
        # every session ran in the evaluation clone's worktree, never in the user's checkout
        for c in self.w.claude_calls():
            self.assertTrue(c["cwd"].startswith(os.path.realpath(os.path.join(self.w.engine_home, "tmp", "evalset",
                                                                              "e2e", "1"))), c["cwd"])
            self.assertNotIn("GH_TOKEN", c["env"])
        # the user's checkout and its real remote: unchanged (no branch, worktree, object, push)
        self.assertEqual(repo_facts(self.w.repo.path, self.w.repo.env), before)
        # the user's records: none written (the case had its own engine home)
        self.assertFalse(os.path.lexists(os.path.join(self.w.engine_home, "records", "acme")))
        self.assertTrue(os.path.isfile(os.path.join(run_dir, "cases", "1-app-42", "gld", "records", "acme", "app", "42",
                                                    "state.json")))


STUB_ENGINE = r'''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
co = args[args.index("--checkout") + 1] if "--checkout" in args else None
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": args, "gh": os.popen("command -v gh").read().strip(),
                        "env_dart": open(os.path.join(co, "lib/env/env.dart")).read()
                        if co and os.path.isfile(os.path.join(co, "lib/env/env.dart")) else None,
                        "GH_CONFIG_DIR": os.environ.get("GH_CONFIG_DIR"),
                        "tokens": sorted(k for k in os.environ if k.startswith(("GH_", "GITHUB_")))}) + "\n")
mode = open(os.path.join(here, "mode")).read().strip()
repo, issue = args[args.index("--repo") + 1], args[args.index("--issue") + 1]
d = os.path.join(os.environ["GLD_ENGINE_HOME"], "records", *repo.split("/"), issue)
os.makedirs(d, exist_ok=True)
def state(stop=None, cost=1.0):
    st = {"format": 1, "issue": int(issue), "repo": repo, "mode": "unattended", "plugin_version": "stub",
          "steps": [{"id": "implement", "status": "needs_human" if stop else "done"}], "stop": stop,
          "totals": {"cost_usd": cost}, "created_at": "2026-12-04T00:00:00Z", "updated_at": "2026-12-04T00:00:00Z"}
    with open(os.path.join(d, "state.json"), "w") as f:
        json.dump(st, f)
def log(line):
    with open(os.path.join(d, "log.jsonl"), "a") as f:
        f.write(json.dumps(line) + "\n")
if mode == "quota":
    state(cost=0.5)
    log({"event": "wait", "step": "implement", "code": "infra", "data": {"wait_s": 3600, "reset_at": 1764900000}})
    time.sleep(120)
    sys.exit(0)
if mode == "slow":
    state(cost=0.5)
    time.sleep(120)
    sys.exit(0)
if mode == "human" and args[0] == "dev":
    state(stop={"status": "needs_human", "step": "review", "reason": "blocked", "at": "x"})
    sys.exit(10)
if mode == "human-twice" and args[0] == "dev":
    state(stop={"status": "needs_human", "step": "review", "reason": "blocked", "at": "x"})
    sys.exit(10)
if mode == "human-twice" and args[0] == "resume":
    state(stop={"status": "needs_human", "step": "done-gate", "reason": "done-gate", "at": "y"})
    sys.exit(10)
state()
sys.exit(0)
'''


def stub_engine(root, mode):
    """A stand-in engine tree: <root>/plugin/skills/gld/engine/{engine.py, gxengine/cli.py}, plugin.json 9.9.9."""
    eng = os.path.join(root, "plugin", "skills", "gld", "engine")
    os.makedirs(os.path.join(eng, "gxengine"), exist_ok=True)
    os.makedirs(os.path.join(root, "plugin", ".claude-plugin"), exist_ok=True)
    with open(os.path.join(root, "plugin", ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "guild-plugin", "version": "9.9.9-stub"}, f)
    with open(os.path.join(eng, "engine.py"), "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(STUB_ENGINE))
    with open(os.path.join(eng, "gxengine", "cli.py"), "w", encoding="utf-8") as f:
        f.write("")
    with open(os.path.join(eng, "mode"), "w", encoding="utf-8") as f:
        f.write(mode)
    return eng


def stub_calls(eng):
    try:
        with open(os.path.join(eng, "calls.jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except FileNotFoundError:
        return []


class WithAStubEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-evalrun-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = GitRepo.create(self.tmp, name="app", files={"README.md": "app\n", "src/app.py": "x = 1\n"})
        self.home = os.path.join(self.tmp, "gld")
        os.makedirs(os.path.join(self.home, "canary"))
        with open(os.path.join(self.home, "canary", "k.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with open(os.path.join(self.home, "heavy-run.lock"), "w", encoding="utf-8") as f:
            f.write("")
        base = dict(self.repo.env, HOME=self.tmp, GLD_ENGINE_HOME=self.home, GH_TOKEN="must-not-pass",
                    GITHUB_TOKEN="must-not-pass")
        self.env = fakes.fake_env(base=base)
        self.cases = os.path.join(self.tmp, "cases")
        self.eng = stub_engine(self.tmp, "done")
        self.run_dir = os.path.join(self.home, "evalset", "runs", "r1")

    def argv(self, *extra, run=True):
        a = ["evalset", "run", "--cases", self.cases, "--checkout", f"acme/app={self.repo.path}", "--engine", self.eng,
             "--run-id", "r1", "--poll", "0.1", *extra]
        return a + (["--yes"] if run else [])

    def result(self, cid):
        with open(os.path.join(self.run_dir, "results", cid + ".json"), encoding="utf-8") as f:
            return evalset.check_result(json.load(f), cid)

    def test_dry_run_estimates_and_writes_nothing(self):
        write_cases(self.cases, make_case(self.repo.head(), cost=10.0),
                    make_case("f" * 40, cid="app-43", number=43, cost=None))
        rc, out = run_cli(self.argv("--max-total-usd", "5", run=False), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("evalset run r1: 2 case(s), engine 9.9.9-stub", out)
        self.assertIn("expected $42.00, cap $5.00", out)            # 10 × 1.2 + DEFAULT_CASE_USD 30
        self.assertIn("dry run (no session, no clone, nothing written) — add --yes to run", out)
        self.assertIn(f"| 1 | app-42 | acme/app | {self.repo.head()[:12]} | {self.repo.path} | 예 | 0 | reviewed | $12.00 |",
                      out)
        self.assertIn("| 2 | app-43 | acme/app | ffffffffffff |", out)
        self.assertIn("| 아니오 |", out)
        self.assertIn("| | 합 | | | | | | | $42.00 |", out)
        rc, out = run_cli(self.argv(), self.env)                     # --yes alone: still a dry run
        self.assertIn("add --max-total-usd to run", out)
        self.assertFalse(os.path.lexists(os.path.join(self.home, "evalset")))
        self.assertEqual(stub_calls(self.eng), [])

    def test_the_cap_leaves_cases_not_started(self):
        write_cases(self.cases, make_case(self.repo.head(), cost=1.0),
                    make_case(self.repo.head(), cid="app-43", number=43, cost=5.0),
                    make_case(self.repo.head(), cid="app-44", number=44, cost=0.1))
        rc, out = run_cli(self.argv("--max-total-usd", "3"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.result("app-42")["status"], "ran")
        for cid in ("app-43", "app-44"):                             # the cheap one after it waits too (replay's rule)
            self.assertEqual(self.result(cid)["status"], "not-started")
        self.assertIn("2 case(s) not started (cap) — continue with a higher cap: engine.py evalset run --run-id r1 "
                      "--resume --yes --max-total-usd 3", out)
        self.assertEqual(len(stub_calls(self.eng)), 1)
        rc, out = run_cli(self.argv("--max-total-usd", "20", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("2 case(s) of 3 (resume)", out)
        self.assertEqual([self.result(c)["status"] for c in ("app-42", "app-43", "app-44")], ["ran"] * 3)

    def test_the_usage_limit_stops_the_run_and_resume_finishes_it(self):
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("quota")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("stopped: the account's usage limit at case 1 (resets 2025-12-05", out)
        self.assertIn("continue after the reset (only those run): engine.py evalset run --run-id r1 --resume --yes "
                      "--max-total-usd 50 --cases", out)
        r = self.result("app-42")
        self.assertEqual((r["status"], r["outcome"], r["cost_usd"]), ("quota", None, 0.5))
        self.assertEqual(self.result("app-43")["status"], "not-started")
        self.assertEqual(len(stub_calls(self.eng)), 1)               # the engine was stopped, case 2 never started
        with open(os.path.join(self.run_dir, "run.json"), encoding="utf-8") as f:
            rep = json.load(f)
        self.assertEqual([r["status"] for r in rep["rows"]], ["quota", "not-started: quota"])
        self.assertEqual(rep["spent_usd"], 0.5)
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("done")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertEqual([self.result(c)["status"] for c in ("app-42", "app-43")], ["ran", "ran"])
        self.assertTrue(os.path.isdir(os.path.join(self.run_dir, "cases", "1-app-42.attempt-1")))   # kept
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertIn("0 case(s) of 2 (resume)", out)

    def run_json(self):
        with open(os.path.join(self.run_dir, "run.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_a_killed_run_resumes_the_case_it_was_running(self):
        """1.2.0 RR1: the runner killed (SIGKILL — no `finally`) while case 1's engine runs. run.json was written
        before the case (its row `running` with the engine's process group); the engine, a session of its own, lives
        on: --resume refuses until it is gone, then runs case 1 again and case 2; the spend keeps the killed attempt's
        $0.50 (its engine home) beside the two new cases."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("slow")
        launch = "import sys; sys.path.insert(0, sys.argv[1]); from gxengine import cli; sys.exit(cli.main(sys.argv[2:]))"
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", launch, ENGINE, *self.argv("--max-total-usd", "50")],
                             env=self.env, cwd=self.tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid = None
        try:
            deadline = time.monotonic() + 60
            while pid is None and time.monotonic() < deadline:
                time.sleep(0.1)
                try:
                    rows = self.run_json()["rows"]
                except (OSError, ValueError):
                    continue
                if rows[0].get("engine_pid") and stub_calls(self.eng):
                    pid = rows[0]["engine_pid"]
            self.assertIsNotNone(pid, "the running row names the engine")
        finally:
            p.kill()                                             # the runner only (its own pid)
            p.wait()
        try:
            rep = self.run_json()
            self.assertEqual([r["status"] for r in rep["rows"]], ["running", "not-started: pending"])
            self.assertNotIn("ended_at", rep)
            rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
            self.assertEqual(rc, cli.EXIT_REFUSED, out)
            self.assertIn(f"case 1's engine (process group {pid}) still runs", out)
        finally:
            os.killpg(pid, signal.SIGKILL)                       # the stub engine this test started
        deadline = time.monotonic() + 30
        while evalrun.engine_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("done")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("2 case(s) of 2 (resume)", out)
        self.assertEqual([self.result(c)["status"] for c in ("app-42", "app-43")], ["ran", "ran"])
        rep = self.run_json()
        self.assertEqual([r["status"] for r in rep["rows"]], ["ran", "ran"])
        self.assertAlmostEqual(rep["spent_usd"], 2.5, msg="0.5 of the killed attempt + 1.0 + 1.0")
        self.assertEqual(len(stub_calls(self.eng)), 3)
        self.assertTrue(os.path.isdir(os.path.join(self.run_dir, "cases", "1-app-42.attempt-1")))
        self.assertFalse(os.path.lexists(os.path.join(self.home, "tmp", "evalset", "r1")))

    def test_sigterm_stops_the_engine_and_the_run_cleanly(self):
        """1.2.0 RR1: `kill <pid>` (SIGTERM) of the runner while case 1's engine runs: the engine is stopped, the case
        `interrupted` with its $0.50, run.json written, exit 128 + 15; --resume runs case 1 and 2."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("slow")
        launch = "import sys; sys.path.insert(0, sys.argv[1]); from gxengine import cli; sys.exit(cli.main(sys.argv[2:]))"
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", launch, ENGINE, *self.argv("--max-total-usd", "50")],
                             env=self.env, cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        pid = None
        try:
            deadline = time.monotonic() + 60
            while pid is None and time.monotonic() < deadline:
                time.sleep(0.1)
                try:
                    rows = self.run_json()["rows"]
                except (OSError, ValueError):
                    continue
                if rows[0].get("engine_pid") and stub_calls(self.eng):
                    pid = rows[0]["engine_pid"]
            self.assertIsNotNone(pid)
            time.sleep(0.5)                                    # the stub wrote its state (cost 0.5)
            p.send_signal(signal.SIGTERM)                      # the runner this test started
            out, _ = p.communicate(timeout=120)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        self.assertEqual(p.returncode, 128 + signal.SIGTERM, out)
        self.assertFalse(evalrun.engine_alive(pid), "the engine was stopped")
        self.assertIn("interrupted (signal 15) — 2 case(s) not run, spent $0.50", out)
        rep = self.run_json()
        self.assertEqual([r["status"] for r in rep["rows"]], ["interrupted", "not-started: pending"])
        self.assertEqual(rep["stopped"], {"reason": "interrupted", "case": 1, "signal": 15})
        self.assertEqual(self.result("app-42")["status"], "infra-failed")
        self.assertFalse(os.path.lexists(os.path.join(self.home, "tmp", "evalset", "r1")))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("done")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["ran", "ran"])
        self.assertAlmostEqual(self.run_json()["spent_usd"], 2.5)

    def test_a_run_with_no_run_json_resumes_from_its_rows(self):
        """1.2.0 RR1: a run killed before it wrote run.json (an engine before RR1): rebuilt from cases/*/row.json."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        os.unlink(os.path.join(self.run_dir, "run.json"))
        shutil.rmtree(os.path.join(self.run_dir, "cases", "2-app-43"))      # case 2 never started
        r = evalrun.Runner(self.env, self.cases, [evalset.load_cases(self.cases)[c] for c in ("app-42", "app-43")], 50,
                           engine_dir=self.eng, run_id="r1")
        rep, todo = r.remaining()
        self.assertEqual([n for n, _ in todo], [2])
        self.assertEqual((rep["rows"][0]["status"], rep["spent_usd"]), ("ran", 1.0))
        self.assertEqual(rep["rebuilt"]["from"], "cases/<n>-<id>/row.json")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 case(s) of 2 (resume)", out)
        self.assertAlmostEqual(self.run_json()["spent_usd"], 2.0)
        with self.assertRaises(evalrun.EvalRunError):            # other cases than the run's
            evalrun.Runner(self.env, self.cases, [evalset.load_cases(self.cases)["app-43"]], 50, engine_dir=self.eng,
                           run_id="r1").remaining()

    def test_human_answers_are_given_at_the_same_stop(self):
        answers = [{"step": "plan", "code": "plan-gate", "answer": "plan", "target": None, "reason": "fits-template",
                    "note": None},
                   {"step": "review", "code": "blocked", "answer": "rerun", "target": "implement", "reason": "other",
                    "note": "keep x an int"}]
        write_cases(self.cases, make_case(self.repo.head(), human_answers=answers))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("human")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        calls = stub_calls(self.eng)
        self.assertEqual([c["argv"][0] for c in calls], ["dev", "resume"])
        a = calls[1]["argv"]
        self.assertEqual(a[a.index("--answer") + 1:a.index("--answer") + 4], ["rerun", "--step", "implement"])
        self.assertEqual(a[a.index("--reason") + 1], "other")
        with open(a[a.index("--note-file") + 1], encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep x an int")
        self.assertIn("--foreground", calls[0]["argv"])
        self.assertEqual(calls[0]["argv"][calls[0]["argv"].index("--mode") + 1], "unattended")
        r = self.result("app-42")
        self.assertEqual((r["status"], r["outcome"], r["human_answers"]), ("ran", "done", 1))
        with open(os.path.join(self.run_dir, "run.json"), encoding="utf-8") as f:
            row = json.load(f)["rows"][0]
        self.assertEqual(row["human_answers"], {"given": 1, "skipped": [0], "left": None})
        # the engine saw the fake gh first on PATH, no GitHub token, an empty gh config
        for c in calls:
            self.assertEqual(c["gh"], os.path.join(self.run_dir, "cases", "1-app-42", "bin", "gh"))
            self.assertEqual(c["tokens"], ["GH_CONFIG_DIR"])
            self.assertEqual(os.listdir(c["GH_CONFIG_DIR"]), [])
        # the machine's heavy-run lock is the same file (one queue with the user's engines)
        self.assertTrue(os.path.samefile(os.path.join(self.home, "heavy-run.lock"),
                                         os.path.join(self.run_dir, "cases", "1-app-42", "gld", "heavy-run.lock")))

    def test_a_stop_with_no_matching_answer_ends_the_case(self):
        answers = [{"step": "review", "code": "blocked", "answer": "rerun", "target": "implement", "reason": "other",
                    "note": None}]
        write_cases(self.cases, make_case(self.repo.head(), human_answers=answers))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("human-twice")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        r = self.result("app-42")
        self.assertEqual((r["status"], r["outcome"], r["stop_step"], r["human_answers"]),
                         ("ran", "needs_human", "done-gate", 1))
        with open(os.path.join(self.run_dir, "run.json"), encoding="utf-8") as f:
            row = json.load(f)["rows"][0]
        self.assertEqual(row["human_answers"]["left"], {"step": "done-gate", "reason": "done-gate"})

    def test_no_base_is_an_infra_failure_and_the_run_goes_on(self):
        """(No known checkout: not started — test_no_known_checkout_is_not_started_and_says_why, 1.2.0 DC4.)"""
        write_cases(self.cases, make_case("e" * 40), make_case(self.repo.head(), cid="app-43", number=43))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        r = self.result("app-42")
        self.assertEqual((r["status"], r["outcome"]), ("infra-failed", None))
        self.assertIn("is not a commit of", out)
        self.assertEqual(self.result("app-43")["status"], "ran")

    def with_prepare(self):
        """1.2.0 DC4: settings with two worktree_prepare globs at the base; the user's checkout holds only the first
        one's generated (ignored) file. → its path and (bytes, mtime)."""
        cfg = {"format": 1, "commands": {"test": {"cmd": "true"}},
               "worktree_prepare": [{"copy": "lib/env/**"}, {"copy": "gen/**"}]}
        self.repo.write(".gitignore", "lib/env/\ngen/\n")
        self.repo.write(".claude/guild/config.json", json.dumps(cfg))
        self.repo.commit("settings")
        self.repo.write("lib/env/env.dart", "const key = 'x';\n")             # generated, ignored: checkout only
        p = os.path.join(self.repo.path, "lib/env/env.dart")
        return p, file_facts(p)

    def test_the_clone_gets_the_checkouts_prepare_files_read_only(self):
        """1.2.0 DC4 (v120-ev2 D1): the engine copies worktree_prepare files from its main checkout — the case's fresh
        clone, which has none of the ignored generated files. The runner copies them from the user's checkout first
        (only read there); a glob that finds no file is a warning, printed and kept in the row."""
        env_dart, before = self.with_prepare()
        facts = repo_facts(self.repo.path, self.repo.env)
        write_cases(self.cases, make_case(self.repo.head()))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        dev = stub_calls(self.eng)[0]
        self.assertEqual(dev["argv"][0], "dev")
        self.assertEqual(dev["env_dart"], "const key = 'x';\n", "the engine's main checkout (the clone) has the file")
        self.assertNotEqual(os.path.realpath(dev["argv"][dev["argv"].index("--checkout") + 1]), self.repo.path)
        # the user's checkout: only read
        self.assertEqual(file_facts(env_dart), before)
        self.assertEqual(repo_facts(self.repo.path, self.repo.env), facts)
        # the glob that found nothing: a warning, printed and recorded
        self.assertIn(f"[1] app-42: worktree_prepare from {self.repo.path}: 1 file(s) copied into the clone", out)
        self.assertIn(f"[1] app-42: warning: worktree_prepare: 1 of 2 glob(s) found no file from {self.repo.path} — "
                      "no file for gen/**", out)
        row = self.run_json()["rows"][0]
        self.assertEqual(row["prepare"], {"from": self.repo.path, "copied": ["lib/env/env.dart"], "missing": ["gen/**"]})
        self.assertTrue(any("no file for gen/**" in n for n in row["notes"]), row["notes"])
        self.assertEqual(self.result("app-42")["status"], "ran")

    def test_a_checkout_with_no_prepare_file_warns_that_nothing_was_copied(self):
        env_dart, _ = self.with_prepare()
        os.unlink(env_dart)
        write_cases(self.cases, make_case(self.repo.head()))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIsNone(stub_calls(self.eng)[0]["env_dart"])
        self.assertIn(f"warning: worktree_prepare copied nothing from {self.repo.path} — no file for lib/env/**, gen/**",
                      out)
        self.assertEqual(self.run_json()["rows"][0]["prepare"]["copied"], [])

    def test_no_known_checkout_is_not_started_and_says_why(self):
        """1.2.0 DC4: the clone's objects and prepare files come from the user's checkout — a case without one is not
        started (the reason printed), the run goes on, --resume with --checkout runs it."""
        other, snap = make_case(self.repo.head(), cid="other-7", number=7)
        other["repo"] = "acme/other"                                      # no --checkout, no original's state.json
        write_cases(self.cases, (other, snap), make_case(self.repo.head()))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("[2] other-7: not-started: no checkout — no checkout of acme/other: give --checkout "
                      "acme/other=PATH", out)
        self.assertIn("1 case(s) not started (no checkout) — continue with --checkout O/N=PATH: engine.py evalset run "
                      "--run-id r1 --resume", out)
        self.assertNotIn("not started (cap)", out)
        self.assertEqual(self.result("other-7")["status"], "not-started")
        self.assertEqual(self.result("app-42")["status"], "ran")
        self.assertEqual(len(stub_calls(self.eng)), 1)
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "cases", "2-other-7")))
        self.assertEqual(self.run_json()["rows"][1]["status"], "not-started: no checkout")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume", "--checkout", f"acme/other={self.repo.path}"),
                          self.env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.result("other-7")["status"], "ran")

    def test_cases_of_a_tree_of_this_plugin_are_refused(self):
        for argv in (["evalset", "run", "--cases", os.path.join(evalset.PLUGIN_ROOT, "x")],
                     ["evalset", "run", "--cases", os.path.join(evalset.PLUGIN_ROOT, "x"), "--yes", "--max-total-usd", "1"]):
            rc, out = run_cli(argv, self.env)
            self.assertEqual(rc, cli.EXIT_REFUSED, out)
            self.assertIn("a tree of this plugin", out)
        self.assertFalse(os.path.lexists(os.path.join(self.home, "evalset")))


if __name__ == "__main__":
    unittest.main()
