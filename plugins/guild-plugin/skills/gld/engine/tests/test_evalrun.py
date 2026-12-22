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

FREE_GB = 1000.0
REAL_FREE_GB = evalrun.free_gb
"""1.5.2 C: what evalrun.free_gb answers in these tests, so the disk check (--min-free-gb, default 10) passes whatever
the machine running them has free; test_m2d4_too_little_free_disk alone reads the real disk."""


def plenty_of_disk(test):
    evalrun.free_gb = lambda path: FREE_GB
    test.addCleanup(setattr, evalrun, "free_gb", REAL_FREE_GB)


LAUNCH = ("import sys; sys.path.insert(0, sys.argv[1]); from gxengine import cli, evalrun; "
          f"evalrun.free_gb = lambda path: {FREE_GB!r}; sys.exit(cli.main(sys.argv[2:]))")
"""The runner in a process of its own, with plenty_of_disk's free space."""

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
        plenty_of_disk(self)
        steps = W.template()["steps"]              # implement → test → review → pr, with the qa step before pr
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
        self.assertIn("| app-42 #1 (e2e) | ran | done → done | 1/1 | 0 | 1/1 | — | — | 예 | $3.00 → $4.00 |", out2)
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


class EndToEndHidden(EndToEnd):
    """1.3.0 V5: the same real engine run, the case with hidden tests — after the engine ended they are written over
    the branch head and run through the real srt; the result carries `hidden`."""

    def setUp(self):
        super().setUp()
        repo = self.w.repo
        base = repo.head()
        repo.git("checkout", "-q", "-b", "merged-pr")
        repo.write("src/app.py", "x = 2\n")
        repo.write("tests/app_test.sh", "grep -q 'x = 2' src/app.py\n")
        repo.write("tests/other_test.sh", "grep -q 'y = 3' src/app.py\n")
        merged = repo.commit("feat: quiz type (#7)")
        repo.git("checkout", "-q", "main")
        blob = lambda p: repo.git("rev-parse", f"{merged}:{p}")
        case, snap = make_case(base)
        case["hidden"] = {"merged_sha": merged, "pr": 7, "cmd": "for f in {files}; do sh $f || exit 1; done", "cwd": None,
                          "support": [], "files": [{"path": "tests/app_test.sh", "blob": blob("tests/app_test.sh"),
                                                    "kind": "behavior"},
                                                   {"path": "tests/other_test.sh", "blob": blob("tests/other_test.sh"),
                                                    "kind": "api"}],
                          "verified": {"at": "x", "base_fail": True, "merge_pass": 3, "merge_runs": 3, "flaky": False,
                                       "engine": "x"}}
        shutil.rmtree(self.cases)
        write_cases(self.cases, (case, snap))

    def test_one_case_end_to_end_then_scored(self):
        env = self.w.environ
        rc, out = run_cli(["evalset", "run", "--cases", self.cases, "--checkout", f"acme/app={self.w.repo.path}",
                           "--max-total-usd", "10", "--yes", "--run-id", "e2e", "--engine-stage", "1",
                           "--poll", "0.2"], env)
        self.assertEqual(rc, 0, out)
        self.assertIn("[1] app-42: hidden tests ran, solved True", out)
        run_dir = os.path.join(self.w.engine_home, "evalset", "runs", "e2e")
        with open(os.path.join(run_dir, "results", "app-42.json"), encoding="utf-8") as f:
            res = evalset.check_result(json.load(f), "result")
        h = res["hidden"]
        self.assertEqual((h["status"], h["solved"], h["verified"]), ("ran", True, True))
        self.assertEqual((h["behavior"]["exit_code"], h["api"]["exit_code"]), (0, 1))
        self.assertEqual(h["overlaid_branch_file"], [])
        self.assertTrue(os.path.isfile(os.path.join(run_dir, h["behavior"]["log"])), h["behavior"]["log"])
        self.assertTrue(h["behavior"]["log"].startswith("cases/1-app-42/hidden/"))
        self.assertFalse(os.path.lexists(os.path.join(self.w.engine_home, "tmp", "evalset", "e2e")))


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
                        "config": open(os.path.join(co, ".claude/guild/config.json")).read()
                        if co and os.path.isfile(os.path.join(co, ".claude/guild/config.json")) else None,
                        "tokens": sorted(k for k in os.environ if k.startswith(("GH_", "GITHUB_")))}) + "\n")
if args[0] == "knowledge":             # 1.5.0 sw3: `knowledge ingest --checkout CLONE --ref REF` (the seed)
    import subprocess
    ref = args[args.index("--ref") + 1]
    got = subprocess.run(["git", "show", ref + ":.claude/guild/knowledge/facts/db.md"], cwd=co, capture_output=True,
                         text=True)
    ls = subprocess.run(["git", "ls-tree", "--name-only", ref + ":.claude/guild/knowledge/facts"], cwd=co,
                        capture_output=True, text=True)
    with open(os.path.join(here, "seed.jsonl"), "a") as f:
        f.write(json.dumps({"argv": args, "home": os.environ["GLD_ENGINE_HOME"], "facts": got.stdout if
                            got.returncode == 0 else None, "names": ls.stdout.split()}) + "\n")
    sys.exit(0)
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
if mode == "peek":                     # 1.3.0 V10: may this engine read the cases folder?
    cases = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(here)))), "cases")
    try:
        os.listdir(cases)
        got = "read"
    except PermissionError:
        got = "PermissionError"
    open(os.path.join(here, "peek.txt"), "w").write(got)
if mode == "commit":                   # 1.3.0 V5: a branch head in the clone, src/app.py and a test file changed
    import subprocess
    run = lambda *a: subprocess.run(["git", *a], cwd=co, check=True, capture_output=True, text=True).stdout.strip()
    run("checkout", "-q", "-b", "gld/" + issue)
    with open(os.path.join(co, "src", "app.py"), "w") as f:
        f.write("x = 2\n")
    os.makedirs(os.path.join(co, "tests"), exist_ok=True)
    with open(os.path.join(co, "tests", "app_test.sh"), "w") as f:
        f.write("true\n")
    run("add", "-A")
    run("commit", "-q", "-m", "feat")
    state()
    st = json.load(open(os.path.join(d, "state.json")))
    st["last_head"] = run("rev-parse", "HEAD")
    st["base_sha"] = run("rev-parse", "HEAD~1")
    json.dump(st, open(os.path.join(d, "state.json"), "w"))
    sys.exit(0)
if mode == "quota":
    state(cost=0.5)
    log({"event": "wait", "step": "implement", "code": "infra", "data": {"wait_s": 3600, "reset_at": 1764900000}})
    time.sleep(120)
    sys.exit(0)
def sessions():                        # 1.5.0 oe5: recorded sessions the totals (0.5) do not hold yet
    for n, facts, stream in ((1, {"session": {"cost_usd": 1.0}}, None),
                             (2, None, {"type": "result", "total_cost_usd": 0.75}),
                             (3, None, {"type": "assistant", "message": {"content": []}})):
        sd = os.path.join(d, "runs", "implement", str(n))
        os.makedirs(sd, exist_ok=True)
        if facts:
            json.dump(facts, open(os.path.join(sd, "facts.json"), "w"))
        if stream:
            open(os.path.join(sd, "stream.jsonl"), "w").write(json.dumps(stream) + "\n")
if mode == "slow":
    state(cost=0.5)
    sessions()
    open(os.path.join(here, "slow-ready"), "w").close()      # 1.5.6 B: the test waits for this, not a fixed time
    time.sleep(120)
    sys.exit(0)
if mode == "nospace" and args[0] == "dev":   # 1.5.0 M2-D4: the engine error on a full disk, recorded as needs_human
    print("engine error: RunnerError: toolchain sync /fvm/3.47.7 → /x/gld/cache/acme/app/flutter-sdk failed: "
          "[Errno 28] No space left on device")
    state(stop={"status": "needs_human", "reason": "engine-error", "step": "ac-format", "at": "x",
                "note": "RunnerError: toolchain sync /fvm/3.47.7 → /x/gld/cache/acme/app/flutter-sdk failed: "
                        "[Errno 28] No space left on device"}, cost=0.5)
    sys.exit(10)
if mode == "cache":                    # 1.5.0 M2-D4: a toolchain copy in the case's engine cache
    c = os.path.join(os.environ["GLD_ENGINE_HOME"], "cache", *repo.split("/"), "flutter-sdk", "bin")
    os.makedirs(c, exist_ok=True)
    open(os.path.join(c, "dart"), "wb").write(b"x" * 4096)
    os.chmod(os.path.join(c, "dart"), 0o555)
    os.chmod(c, 0o555)
if mode == "steal":                    # 1.5.0 M2-D1: another live run's lock marker over the cases folder (pid 1)
    cases = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(here)))), "cases")
    open(os.path.realpath(cases) + ".gld-lock", "w").write(json.dumps({"pid": 1, "mode": 493}))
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


def slow_ready(eng):
    """1.5.6 B: the slow stub wrote its state and its sessions (cost 0.5 in the totals, 1.75 in the sessions)."""
    return os.path.exists(os.path.join(eng, "slow-ready"))


def stub_calls(eng):
    try:
        with open(os.path.join(eng, "calls.jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except FileNotFoundError:
        return []


TEMPLATE = {}
for _role in ("developer", "tech-lead"):
    with open(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "templates", "agents", _role + ".md"),
              encoding="utf-8") as _f:
        TEMPLATE[_role] = _f.read()


class PersonaVariant(unittest.TestCase):
    """1.4.1 lean ④: the variant's lines are the templates' — each group of after stands once in the template's persona
    region, off then on gives the template back, and a region without the lines is refused."""

    def test_the_lines_are_the_templates(self):
        for role, pairs in evalrun.PERSONA_LEAN_LINES.items():
            with self.subTest(role=role):
                old = evalrun.persona_variant(evalrun.PERSONA_LEAN_OFF, role, TEMPLATE[role])
                self.assertNotEqual(old, TEMPLATE[role])
                self.assertEqual(evalrun.persona_variant(evalrun.PERSONA_LEAN, role, old), TEMPLATE[role])
                for before, _after in pairs:
                    self.assertIn("\n".join(before), old)
                with self.assertRaisesRegex(evalrun.EvalRunError, "does not hold"):
                    evalrun.persona_variant(evalrun.PERSONA_LEAN, role, TEMPLATE[role])

    def test_crlf_and_outside_the_region(self):
        old = evalrun.persona_variant(evalrun.PERSONA_LEAN_OFF, "developer", TEMPLATE["developer"])
        crlf = old.replace("\n", "\r\n")
        self.assertEqual(evalrun.persona_variant(evalrun.PERSONA_LEAN, "developer", crlf),
                         TEMPLATE["developer"].replace("\n", "\r\n"))
        outside = old.replace(evalrun.PERSONA_START, "x").replace(evalrun.PERSONA_END, "y")
        with self.assertRaisesRegex(evalrun.EvalRunError, "no single persona region"):
            evalrun.persona_variant(evalrun.PERSONA_LEAN, "developer", outside)


class WithAStubEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-evalrun-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        plenty_of_disk(self)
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
        self.assertIn("| | 합 | | | | | | | $42.00 | 96 |", out)        # 1.5.0 oe7: 2 × 2400 s × 1.2
        self.assertIn("| $12.00 | 48 |", out)
        self.assertNotIn("--detach 권장", out)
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
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", LAUNCH, ENGINE, *self.argv("--max-total-usd", "50")],
                             env=self.env, cwd=self.tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid = None
        try:
            deadline = time.monotonic() + 600                  # 1.5.6 B: a loaded machine; a dead runner ends it
            while pid is None and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.1)
                try:
                    rows = self.run_json()["rows"]
                except (OSError, ValueError):
                    continue
                if rows[0].get("engine_pid") and stub_calls(self.eng) and slow_ready(self.eng):
                    pid = rows[0]["engine_pid"]
            self.assertIsNotNone(pid, "the running row names the engine")
        finally:
            p.kill()                                             # the runner only (its own pid)
            p.wait()
        try:
            rep = self.run_json()
            self.assertEqual([r["status"] for r in rep["rows"]], ["running", "not-started: pending"])
            self.assertNotIn("ended_at", rep)
            with open(os.path.realpath(self.cases) + ".gld-lock", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["engine"], pid, "1.5.6 E9: the lock names the engine")
            # 1.5.6 E9: the orphan engine keeps the cases folder locked — neither this run's --resume nor a run of
            # another id opens it (before: the dead runner's marker was stale and the folder was opened)
            for extra in (("--resume",), ("--run-id", "r2")):
                rc, out = run_cli(self.argv("--max-total-usd", "50", *extra), self.env)
                self.assertEqual(rc, cli.EXIT_REFUSED, out)
                self.assertIn(f"locked by engine process group {pid}", out)
            self.assertEqual(os.stat(self.cases).st_mode & 0o7777, 0, "still locked")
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
        self.assertEqual(rep["rows"][0].get("killed_cost_usd"), None, "the row ran again: its new row")
        self.assertEqual([r["status"] for r in rep["rows"]], ["ran", "ran"])
        # 1.5.0 oe5 · oe6: the killed attempt's $1.75 (its sessions, not the totals' 0.5) went into the spend when
        # --resume started; case 1 went on in its own folders (no attempt-1) and ended at $1.75 — nothing more — then
        # case 2 $1.00
        self.assertAlmostEqual(rep["spent_usd"], 2.75)
        self.assertEqual(rep["resumes"][-1]["continued"], [1])
        self.assertEqual((self.result("app-42")["resumed"], self.result("app-42")["cost_usd"]), (1, 1.75))
        self.assertEqual(len(stub_calls(self.eng)), 3)
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "cases", "1-app-42.attempt-1")))
        self.assertFalse(os.path.lexists(os.path.join(self.home, "tmp", "evalset", "r1")))

    def test_sigterm_stops_the_engine_and_the_run_cleanly(self):
        """1.2.0 RR1: `kill <pid>` (SIGTERM) of the runner while case 1's engine runs: the engine is stopped, the case
        `interrupted` with its $0.50, run.json written, exit 128 + 15; --resume runs case 1 and 2. 1.5.0 oe6: the cut
        case's temp folder (its clone) is kept and --resume goes on with it; without it the case would start over."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("slow")
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", LAUNCH, ENGINE, *self.argv("--max-total-usd", "50")],
                             env=self.env, cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        pid = None
        try:
            deadline = time.monotonic() + 600                  # 1.5.6 B: a loaded machine; a dead runner ends it
            while pid is None and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.1)
                try:
                    rows = self.run_json()["rows"]
                except (OSError, ValueError):
                    continue
                if rows[0].get("engine_pid") and stub_calls(self.eng) and slow_ready(self.eng):
                    pid = rows[0]["engine_pid"]
            self.assertIsNotNone(pid)
            p.send_signal(signal.SIGTERM)                      # the runner this test started
            out, _ = p.communicate(timeout=120)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        self.assertEqual(p.returncode, 128 + signal.SIGTERM, out)
        self.assertFalse(evalrun.engine_alive(pid), "the engine was stopped")
        self.assertIn("interrupted (signal 15) — 2 case(s) not run, spent $1.75", out)
        rep = self.run_json()
        self.assertEqual([r["status"] for r in rep["rows"]], ["interrupted", "not-started: pending"])
        self.assertEqual(rep["stopped"], {"reason": "interrupted", "case": 1, "signal": 15})
        self.assertEqual(self.result("app-42")["status"], "infra-failed")
        # 1.5.0 oe5: the cut case's cost is its sessions' (facts 1.0 + a stream's result 0.75; one unpriced), not the
        # totals' 0.5
        self.assertEqual((self.result("app-42")["cost_usd"], self.result("app-42")["cost_usd_partial"]), (1.75, 1.75))
        self.assertEqual((rep["rows"][0]["cost_usd"], rep["rows"][0]["cost_usd_partial"]), (1.75, 1.75))
        tmp = os.path.join(self.home, "tmp", "evalset", "r1")
        self.assertEqual(os.listdir(tmp), ["1"], "1.5.0 oe6: the cut case's clone is kept to continue")
        self.assertEqual(rep["rows"][0]["tmp_removed"], False)
        # without its clone the case would start over (the reason said); with it, it goes on
        cases = list(evalset.load_cases(self.cases).values())
        runner = evalrun.Runner(self.env, self.cases, cases, 50, engine_dir=self.eng, run_id="r1",
                                checkouts={"acme/app": self.repo.path})
        os.rename(os.path.join(tmp, "1", "app"), os.path.join(tmp, "1", "away"))
        self.assertEqual(runner.remaining()[0]["rows"][0]["restart_reason"], "no the clone left — run again from the start")
        os.rename(os.path.join(tmp, "1", "away"), os.path.join(tmp, "1", "app"))
        self.assertEqual(runner.remaining()[0]["rows"][0]["continue"], {"counted": 1.75})
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("done")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("[1] app-42: continuing the cut attempt in its own folders (resume 1)", out)
        rep = self.run_json()
        self.assertEqual([r["status"] for r in rep["rows"]], ["ran", "ran"])
        self.assertAlmostEqual(rep["spent_usd"], 2.75, msg="1.75 counted at the cut + nothing more + case 2's 1.00")
        r1 = self.result("app-42")
        self.assertEqual((r1["resumed"], r1["cost_usd"], r1["cost_usd_partial"]), (1, 1.75, 1.75))
        self.assertGreater(r1["duration_s"], 0.5, "the cut segment's minutes are added")
        calls = stub_calls(self.eng)
        self.assertEqual([c["argv"][0] for c in calls], ["dev", "dev", "dev"])
        self.assertEqual(calls[0]["argv"][calls[0]["argv"].index("--checkout") + 1],
                         calls[1]["argv"][calls[1]["argv"].index("--checkout") + 1], "the same clone")
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "cases", "1-app-42.attempt-1")))
        self.assertFalse(os.path.lexists(tmp))

    def test_case_wall_min_stops_a_long_case(self):
        """1.5.0 oe6: --case-wall-min N bounds one case (minutes); the stopped case keeps its sessions' cost (oe5)."""
        write_cases(self.cases, make_case(self.repo.head()))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("slow")
        # 1.5.6 B: the wall counts from the case's start (its clone and setup too), so 0.03 min (1.8 s) left the stub
        # a loaded machine's second or less to write its sessions; 0.25 min (15 s) is still far below its 120 s sleep
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--case-wall-min", "0.25"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("stopped: the case ran past 15s", out)
        r = self.result("app-42")
        self.assertEqual((r["status"], r["cost_usd"], r["cost_usd_partial"]), ("infra-failed", 1.75, 1.75))
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--case-wall-min", "0", "--run-id", "r2"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)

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
        with open(os.path.join(self.run_dir, "cases", "1-app-42", evalrun.HUMAN_FILE), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"given": 1, "skipped": [0], "left": None},
                             "1.5.6 E8(a): written before the answer went to the engine")
        # the engine saw the fake gh first on PATH, no GitHub token, an empty gh config
        for c in calls:
            self.assertEqual(c["gh"], os.path.join(self.run_dir, "cases", "1-app-42", "bin", "gh"))
            self.assertEqual(c["tokens"], ["GH_CONFIG_DIR"])
            self.assertEqual(os.listdir(c["GH_CONFIG_DIR"]), [])
        # the machine's heavy-run lock is the same file (one queue with the user's engines)
        self.assertTrue(os.path.samefile(os.path.join(self.home, "heavy-run.lock"),
                                         os.path.join(self.run_dir, "cases", "1-app-42", "gld", "heavy-run.lock")))

    def test_kept_cut_names_the_clones_no_resume_took(self):
        """1.5.6 E8(b) (v150-e-impl §6 (b)): an interrupted case never resumed keeps its clone under <engine home>/tmp/
        evalset/<run>/<n> — every `evalset run` (the dry run too) names them; a live run's, the one resuming now and
        a folder of no run are left out."""
        write_cases(self.cases, make_case(self.repo.head()))
        tmp = os.path.join(self.home, "tmp", "evalset")
        for rid, ns in (("old", ("2", "1")), ("live", ("1",)), ("r1", ("1",)), ("stray", ("1",))):
            for n in ns:
                os.makedirs(os.path.join(tmp, rid, n, "app"))
            if rid != "stray":
                os.makedirs(os.path.join(self.home, "evalset", "runs", rid), exist_ok=True)
        os.makedirs(os.path.join(tmp, "old.run"))                       # hidden verify's, not a run's
        evalrun.write_runner_pid(os.path.join(self.home, "evalset", "runs", "live"))    # this process: alive
        self.assertEqual([(r, ns) for r, ns, _ in evalrun.kept_cut(self.home)], [("old", [1, 2]), ("r1", [1])])
        self.assertEqual([r for r, _, _ in evalrun.kept_cut(self.home, skip="r1")], ["old"])
        rc, out = run_cli(self.argv("--run-id", "fresh", run=False), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"kept for --resume: run old case(s) 1, 2 — {os.path.join(tmp, 'old')} (the clones a cut left); "
                      "`evalset run --run-id old --resume` continues them", out)
        self.assertNotIn("run live", out)

    def test_human_of_a_killed_runners_case(self):
        """1.5.6 E8(a) (v150-e-impl §6 (a)): a runner SIGKILLed after an answer leaves no row.json — the answers go on
        from the case folder's human.json, not from the first one again; row.json, when there, comes first."""
        cdir = os.path.join(self.tmp, "case")
        os.makedirs(cdir)
        self.assertEqual(evalrun.human_of({}, cdir), ({"given": 0, "skipped": [], "left": None}, None))
        with open(os.path.join(cdir, evalrun.HUMAN_FILE), "w", encoding="utf-8") as f:
            json.dump({"given": 2, "skipped": [0], "left": {"step": "x", "reason": "y"}}, f)
        self.assertEqual(evalrun.human_of({}, cdir), ({"given": 2, "skipped": [0], "left": None}, "human.json"))
        self.assertEqual(evalrun.human_of({}, cdir, recollect=True)[0]["left"], {"step": "x", "reason": "y"})
        prev = {"human_answers": {"given": 3, "skipped": [], "left": None}}
        self.assertEqual(evalrun.human_of(prev, cdir), ({"given": 3, "skipped": [], "left": None}, "row.json"))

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

    def hidden_case(self, kinds=("behavior",), cid="app-42", number=42):
        repo = self.repo
        base = repo.head()
        repo.git("checkout", "-q", "-b", f"merged-{number}")
        repo.write("src/app.py", "x = 2\n")
        repo.write("tests/app_test.sh", "grep -q 'x = 2' src/app.py\n")
        repo.write("tests/fixtures/f.txt", "f\n")
        merged = repo.commit("feat (#5)")
        repo.git("checkout", "-q", "main")
        case, snap = make_case(base, cid=cid, number=number)
        case["hidden"] = {"merged_sha": merged, "pr": 5, "cmd": "for f in {files}; do sh $f || exit 1; done",
                          "cwd": None, "support": ["tests/fixtures/f.txt"], "verified": None,
                          "files": [{"path": "tests/app_test.sh", "blob": repo.git("rev-parse", f"{merged}:tests/app_test.sh"),
                                     "kind": k} for k in kinds]}
        return case, snap

    def runner(self, cases, **kw):
        from gxengine import evalhidden
        return evalrun.Runner(self.env, self.cases, cases, 50, engine_dir=self.eng, run_id="r1", poll_s=0.1,
                              checkouts={"acme/app": self.repo.path}, hidden_run=lambda w, c: evalhidden.ShellRun(
                                  self.env, log_dir=w), **kw)

    def test_hidden_tests_run_over_the_branch_head(self):
        """1.3.0 V5: the stub engine commits src/app.py and its own tests/app_test.sh on gld/42; the hidden test is
        written over it (overlaid_branch_file) and passes; not F2P-verified, so `verified` false."""
        write_cases(self.cases, self.hidden_case())
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        facts = repo_facts(self.repo.path, self.repo.env)
        self.runner(list(evalset.load_cases(self.cases).values())).run()
        h = self.result("app-42")["hidden"]
        self.assertEqual((h["status"], h["solved"], h["verified"], h["overlaid_branch_file"]),
                         ("ran", True, False, ["tests/app_test.sh"]))
        self.assertEqual(h["behavior"]["files"], ["tests/app_test.sh"])
        self.assertIsNone(h["api"])
        self.assertEqual(repo_facts(self.repo.path, self.repo.env), facts, "the user's checkout is only read")

    def test_merge_ready_after_the_run_and_fit(self):
        """1.3.0 V6: the base's settings name lint and typecheck, the run had no such step — both run once after it
        (setup first) on the branch head: lint green, typecheck red → checks_ok false; fit against the merged PR."""
        self.repo.write(".claude/guild/config.json", json.dumps({"format": 1, "commands": {
            "setup": {"cmd": "true"}, "lint": {"cmd": "true"}, "typecheck": {"cmd": "grep -q 'x = 1' src/app.py"},
            "test": {"cmd": "true"}}}))
        self.repo.commit("settings")
        write_cases(self.cases, self.hidden_case())
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        self.runner(list(evalset.load_cases(self.cases).values())).run()
        r = self.result("app-42")
        self.assertEqual(r["merge_ready"]["checks"], {"lint": {"exit_code": 0, "from": "after-run"},
                                                      "typecheck": {"exit_code": 1, "from": "after-run"}})
        self.assertIs(r["merge_ready"]["checks_ok"], False)
        f = r["fit"]
        self.assertEqual((f["new_files"], f["tests_removed"], f["outside"], f["added_ratio"]), (1, [], [], 1.0))
        self.assertEqual((f["run"]["prod_added"], f["merged"]["prod_added"]), (1, 1))
        self.assertEqual(f["comments"], {"tracking": 0, "commented_out": 0})
        self.assertEqual(r["hidden"]["solved"], True)

    def test_merge_ready_from_the_records(self):
        sess = lambda step, kind, result, fx=None: ("t", f"runs/{step}/1", "/x", fx or {},
                                                    {"step": step, "result_kind": kind}, result)
        rejected = {"outcome": {"status": "failed", "code": "output-format"}}
        got = evalrun.merge_ready_of(
            [{"step": "lint", "exit_code": 0}, {"step": "test", "exit_code": 1}, {"step": "lint", "exit_code": 2}],
            [sess("review-design", "review", {"verdict": "block"}), sess("review-design", "review", {"verdict": "pass"}),
             sess("qa", "review", {"verdict": "block"}, rejected), sess("implement", "work", {"verdict": "x"})],
            {"answer": "approve", "ac_verdicts": []})
        self.assertEqual(got, {"checks": {"lint": {"exit_code": 2, "from": "run-step"}}, "checks_ok": False,
                               "review_pass": True, "reviews": {"review-design": "pass"}, "done_gate_approve": True})

    def test_done_gate_reruns_and_outside_pr(self):
        """1.5.0 oe1: the done-gate's accepted `rerun` answers are counted (an escalate or approve ends the gate, a
        rejected answer is no answer); a case without hidden gets fit.outside_pr — the changed paths outside its
        must_change, tests and docs/specs/ left out."""
        rejected = {"outcome": {"status": "failed", "code": "output-format"}}
        dg = lambda n, answer, fx=None: ("t", f"runs/done-gate/{n}", "/x", fx or {}, {"step": "done-gate"},
                                         {"answer": answer, "ac_verdicts": []})
        self.assertEqual(evalset.done_gate_reruns([dg(1, "rerun"), dg(2, "rerun", rejected), dg(3, "rerun"),
                                                  dg(4, "escalate"), ("t", "leader/1", "/x", {}, {}, {"answer": "rerun"})]),
                         2)
        write_cases(self.cases, make_case(self.repo.head(), must_change=("src/*.py",)))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        self.runner(list(evalset.load_cases(self.cases).values())).run()
        r = self.result("app-42")
        self.assertEqual((r["fit"]["outside_pr"], r["done_gate_reruns"]), ([], 0))
        self.assertNotIn("outside", r["fit"])
        case = {"expected": {"must_change": ["src/app.py"]}}
        self.assertEqual(evalset.outside_pr(case, ["src/app.py", "src/extra.py", "tests/app_test.py",
                                                   "docs/specs/42/design.md", "README.md"]),
                         ["README.md", "src/extra.py"])

    def test_config_patch_is_one_commit_in_the_clone_only(self):
        """1.3.0 V7: --config-patch merges a JSON object into the base's settings as one commit in the clone's origin
        — the engine starts from it, the changed paths do not hold it, the user's checkout gets no ref or object."""
        self.repo.write(".claude/guild/config.json", json.dumps({"format": 1, "commands": {"test": {"cmd": "true"}},
                                                                 "features": {"dashboard": False}}))
        self.repo.commit("settings")
        write_cases(self.cases, make_case(self.repo.head()))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        patch = os.path.join(self.tmp, "patch.json")
        with open(patch, "w", encoding="utf-8") as f:
            json.dump({"features": {"dashboard": True, "code-mode": True}}, f)
        facts = repo_facts(self.repo.path, self.repo.env)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--config-patch", patch), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("config patch", out)
        cfg = json.loads(stub_calls(self.eng)[0]["config"])
        self.assertEqual(cfg["features"], {"dashboard": True, "code-mode": True})
        self.assertEqual(cfg["commands"], {"test": {"cmd": "true"}})
        r = self.result("app-42")
        import hashlib
        with open(patch, "rb") as f:
            self.assertEqual(r["config_patch"]["sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertNotIn(".claude/guild/config.json", r["changed_paths"])
        self.assertIn("src/app.py", r["changed_paths"])
        self.assertEqual(self.run_json()["config_patch"], {"sha256": r["config_patch"]["sha256"], "file": patch},
                         "1.5.0 oe2: the file as given, for compare's header")
        self.assertEqual(self.run_json()["rows"][0]["config_patch"]["commit"], r["config_patch"]["commit"])
        self.assertEqual(repo_facts(self.repo.path, self.repo.env), facts, "no ref, no object in the user's checkout")
        # the same patch over the same base: the same commit (fixed author and date)
        from gxengine import evalrun as E
        tmp = os.path.join(self.tmp, "again")
        os.makedirs(tmp)
        got = E.prepare_repository(self.repo.path, self.repo.head(), "app", tmp, self.env,
                                   patch=E.load_config_patch(patch)[0])
        self.assertEqual(got[3], r["config_patch"]["commit"])
        # a patch that breaks the settings is refused; resuming with another file is refused
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"commands": None}, f)
        os.makedirs(os.path.join(self.tmp, "x"))
        with self.assertRaisesRegex(E.EvalRunError, "the patched settings are refused"):
            E.prepare_repository(self.repo.path, self.repo.head(), "app", os.path.join(self.tmp, "x"), self.env,
                                 patch=E.load_config_patch(bad)[0])
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume", "--config-patch", bad), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("not the same --config-patch", out)

    def test_override_is_the_same_one_commit(self):
        """1.4.0 P11: --override FILE (a contract overrides file, its texts beside it) goes into the clone with
        features.repo-contracts on as one commit over the base; the results carry its sha256, commit and blob; an
        invalid file is refused before anything runs; resuming with another file is refused."""
        import subprocess
        from gxengine import evalrun as E, overrides as O
        self.repo.write(".claude/guild/config.json", json.dumps({"format": 1, "commands": {"test": {"cmd": "true"}}}))
        self.repo.commit("settings")
        write_cases(self.cases, make_case(self.repo.head()))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        d = os.path.join(self.tmp, "contracts")
        os.makedirs(os.path.join(d, "text"))
        e = {"id": "ov-1", "target": "task:design", "op": "append", "text": "text/ov-1.md",
             "against": {"plugin": "1.4.0", "sha256": O.plugin_sha("task:design")}, "why": "w", "by": "human"}
        path = os.path.join(d, "overrides.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "entries": [e]}, f)
        with open(os.path.join(d, "text", "ov-1.md"), "w", encoding="utf-8") as f:
            f.write("- Name the goldens.\n")
        facts = repo_facts(self.repo.path, self.repo.env)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--override", path), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("contract overrides", out)
        cfg = json.loads(stub_calls(self.eng)[0]["config"])
        self.assertEqual(cfg["features"], {"repo-contracts": True})
        r = self.result("app-42")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(r["overrides"]["sha256"], O._sha(text))
        self.assertEqual(r["overrides"]["blob"], E.git_blob_sha(text))
        self.assertRegex(r["overrides"]["commit"], "^[0-9a-f]{40}$")
        self.assertNotIn(O.MANIFEST_PATH, r["changed_paths"])
        self.assertEqual(self.run_json()["overrides"], {"sha256": r["overrides"]["sha256"], "file": path})
        self.assertEqual(repo_facts(self.repo.path, self.repo.env), facts, "no ref, no object in the user's checkout")
        tmp = os.path.join(self.tmp, "again")
        os.makedirs(tmp)
        from gxengine import replay
        got = E.prepare_repository(self.repo.path, self.repo.head(), "app", tmp, self.env,
                                   override=replay.read_override_file(path))
        self.assertEqual(got[3], r["overrides"]["commit"], "the same commit (fixed author and date)")
        show = subprocess.run(["git", "-C", got[0], "show", f"{got[3]}:{O.CONTRACTS_DIR}/text/ov-1.md"],
                              capture_output=True, text=True, env=self.env)
        self.assertEqual(show.stdout, "- Name the goldens.\n")
        blob = subprocess.run(["git", "-C", got[0], "rev-parse", f"{got[3]}:{O.MANIFEST_PATH}"],
                              capture_output=True, text=True, env=self.env).stdout.strip()
        self.assertEqual(blob, r["overrides"]["blob"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "entries": [dict(e, op="replace")]}, f)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--override", path), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "entries": [dict(e, why="other")]}, f)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume", "--override", path), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("not the same --override", out)

    def test_variant_persona_lean_is_the_same_one_commit(self):
        """1.4.1 lean ④: --variant persona-lean writes the base's developer / tech-lead personas with 1.4.1 lean ①'s
        lines (the files the engine reads as those sessions' bodies) as one commit over the base in the clone only; the
        results and run.json carry the name; persona-lean-off takes them out again; a base that has them already is
        refused for its case; resuming with another variant is refused; the control key differs."""
        from gxengine import evalrun as E, instructions
        old = {r: E.persona_variant(E.PERSONA_LEAN_OFF, r, TEMPLATE[r]) for r in E.PERSONA_LEAN_LINES}
        for role, text in old.items():
            self.repo.write(instructions.role_file_path(role), text)
        self.repo.commit("personas of 1.4.0")
        write_cases(self.cases, make_case(self.repo.head()))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        facts = repo_facts(self.repo.path, self.repo.env)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--variant", "persona-lean"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("variant persona-lean", out)
        r = self.result("app-42")
        self.assertEqual(r["variant"]["name"], "persona-lean")
        self.assertRegex(r["variant"]["commit"], "^[0-9a-f]{40}$")
        self.assertNotIn(".claude/agents/developer.md", r["changed_paths"])
        self.assertEqual(self.run_json()["variant"], "persona-lean")
        self.assertEqual(repo_facts(self.repo.path, self.repo.env), facts, "no ref, no object in the user's checkout")
        tmp = os.path.join(self.tmp, "again")
        os.makedirs(tmp)
        got = E.prepare_repository(self.repo.path, self.repo.head(), "app", tmp, self.env, variant="persona-lean")
        self.assertEqual(got[3], r["variant"]["commit"], "the same commit (fixed author and date)")
        for role in E.PERSONA_LEAN_LINES:
            path = instructions.role_file_path(role)
            self.assertEqual(path, f".claude/agents/{role}.md")       # what the engine reads as the session body
            show = subprocess.run(["git", "-C", got[0], "show", f"{got[3]}:{path}"], capture_output=True, text=True,
                                  env=self.env)
            self.assertEqual(show.stdout, TEMPLATE[role], role)        # ①'s lines in, nothing else changed
        changed = subprocess.run(["git", "-C", got[0], "diff", "--name-only", self.repo.head(), got[3]],
                                 capture_output=True, text=True, env=self.env).stdout.split()
        self.assertEqual(changed, [".claude/agents/developer.md", ".claude/agents/tech-lead.md"])
        for d in ("back", "off"):
            os.makedirs(os.path.join(self.tmp, d))
        with self.assertRaisesRegex(E.EvalRunError, "does not hold"):
            E.prepare_repository(got[0], got[3], "app", os.path.join(self.tmp, "back"), self.env,
                                 variant="persona-lean")
        off = E.prepare_repository(got[0], got[3], "app", os.path.join(self.tmp, "off"), self.env,
                                   variant="persona-lean-off")
        show = subprocess.run(["git", "-C", off[0], "show", f"{off[3]}:.claude/agents/developer.md"],
                              capture_output=True, text=True, env=self.env)
        self.assertEqual(show.stdout, old["developer"])
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume", "--variant", "persona-lean-off"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("not the same --variant", out)
        runner = E.Runner(self.env, self.cases, [], None, engine_dir=self.eng)
        lean = E.Runner(self.env, self.cases, [], None, engine_dir=self.eng, variant="persona-lean")
        self.assertIsNone(runner.patch_key())
        self.assertNotEqual(lean.patch_key(), runner.patch_key())

    def seeds(self):
        try:
            with open(os.path.join(self.eng, "seed.jsonl"), encoding="utf-8") as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    def test_seed_knowledge_from_a_folder_is_one_commit_and_an_ingest_before_the_engine(self):
        """1.5.0 sw3: --seed-knowledge-from DIR writes DIR's facts over the base's in the one commit over it, and the
        case's engine home gets them (`knowledge ingest --checkout CLONE --ref <that commit>`) before the engine runs;
        the same folder gives the same commit in another run (both arms); --resume with another seed is refused."""
        self.repo.write(".claude/guild/knowledge/facts/db.md", "# Facts: db\n\n## old\n- **Fact**: x\n")
        self.repo.write(".claude/guild/knowledge/facts/old.md", "# Facts: old\n\n## gone since\n- **Fact**: y\n")
        self.repo.commit("facts")
        write_cases(self.cases, make_case(self.repo.head()))
        seed = os.path.join(self.tmp, "seed")
        os.makedirs(seed)
        text = "# Facts: db\n\n## old\n- **Fact**: x\n- **Applies**: when the DB test fails — error `no such table`\n"
        with open(os.path.join(seed, "db.md"), "w", encoding="utf-8") as f:
            f.write(text)
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        facts = repo_facts(self.repo.path, self.repo.env)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--seed-knowledge-from", seed), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("knowledge seed:", out)
        self.assertIn("[1] app-42: knowledge seeded from the clone at", out)
        r = self.result("app-42")
        sk = r["seed_knowledge"]
        self.assertEqual((sk["from"], len(sk["sha256"]), len(sk["commit"])), (os.path.realpath(seed), 64, 40))
        self.assertEqual(self.run_json()["seed_knowledge"], {"from": os.path.realpath(seed), "sha256": sk["sha256"]})
        (one,) = self.seeds()
        self.assertEqual(one["argv"][:2], ["knowledge", "ingest"])
        self.assertEqual(one["argv"][one["argv"].index("--ref") + 1], sk["commit"])
        self.assertEqual(one["facts"], text, "the seed folder's facts at that commit")
        self.assertEqual(one["home"], os.path.join(self.run_dir, "cases", "1-app-42", "gld"))
        self.assertEqual(stub_calls(self.eng)[0]["argv"][0], "knowledge")
        self.assertEqual(stub_calls(self.eng)[1]["argv"][0], "dev", "the seed before the engine")
        self.assertNotIn(".claude/guild/knowledge/facts/db.md", r["changed_paths"])
        self.assertEqual(repo_facts(self.repo.path, self.repo.env), facts, "the user's checkout is only read")
        self.assertEqual(one["names"], ["db.md"], "1.5.6 E8(d): the base's old.md (not in the seed) taken out")
        self.assertIn(f"knowledge seed: the base's old.md taken out (not in {seed})", self.run_json()["rows"][0]["notes"])
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--seed-knowledge-from", seed, "--run-id", "r2"), self.env)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.home, "evalset", "runs", "r2", "results", "app-42.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["seed_knowledge"]["commit"], sk["commit"], "the same commit in both arms")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume", "--seed-knowledge"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("not the same --seed-knowledge", out)

    def test_seed_knowledge_of_the_base_and_a_refused_ingest(self):
        write_cases(self.cases, make_case(self.repo.head()))
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--seed-knowledge"), self.env)
        self.assertEqual(rc, 0, out)
        (one,) = self.seeds()
        self.assertEqual(one["argv"][one["argv"].index("--ref") + 1], self.repo.head(), "no seed folder: the base")
        self.assertEqual(self.result("app-42")["seed_knowledge"], {"from": None, "sha256": None})
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--seed-knowledge-from", empty, "--run-id", "r3"),
                          self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("no *.md file", out)

    def two_repositories(self):
        """acme/app (facts db.md) and acme/web (facts ui.md, its checkout's origin an ssh URL of acme/web), a case of
        each, and a seed folder of each outside any checkout."""
        self.repo.write(".claude/guild/knowledge/facts/db.md", "# Facts: db\n\n## old\n- **Fact**: x\n")
        self.repo.commit("facts")
        web = GitRepo.create(self.tmp, name="web", files={"README.md": "web\n", "src/app.py": "x = 1\n",
                                                           ".claude/guild/knowledge/facts/ui.md": "# Facts: ui\n"})
        subprocess.run(["git", "-C", web.path, "remote", "set-url", "origin", "git@personal:acme/web.git"],
                       check=True, env=web.env)
        c, snap = make_case(web.head(), cid="web-7", number=7)
        c["repo"], c["source"] = "acme/web", dict(c["source"], records="acme/web/7")
        write_cases(self.cases, make_case(self.repo.head()), (c, snap))
        seeds = {}
        for name, fname in (("seed-app", "db.md"), ("seed-web", "ui.md")):
            seeds[name] = os.path.join(self.tmp, name)
            os.makedirs(seeds[name])
            with open(os.path.join(seeds[name], fname), "w", encoding="utf-8") as f:
                f.write(f"# Facts: {name}\n\n## old\n- **Fact**: x\n- **Applies**: when it fails — error `{name} broke`\n")
        return web, seeds

    def test_a_seed_is_for_its_repositorys_cases_only(self):
        """1.5.0 M1-D2: --seed-knowledge-from [O/N=]DIR, one per repository of the cases — the M1 run wrote one
        repository's facts over every case's base. Refused: a folder whose repository cannot be told, a repository with
        none, one named against its checkout's origin, one of no case, another repository's facts (no file name of the
        base's facts folder); each case gets its own repository's folder."""
        web, seeds = self.two_repositories()
        app, wseed = seeds["seed-app"], seeds["seed-web"]
        argv = lambda *x: self.argv("--checkout", f"acme/web={web.path}", *x, run=False)
        for extra, why in (((app,), "which repository's?"),
                           ((f"acme/app={app}",), "none for acme/web"),
                           ((f"acme/app={app}", f"acme/app={wseed}"), "two for acme/app"),
                           ((f"acme/app={app}", f"acme/web={app}"), "no file of the seed (db.md) is a facts file"),
                           ((f"acme/app={app}", f"acme/api={wseed}"), "of acme/api, and the run is not"),
                           ((f"acme/app={app}", f"acme/app={web.path}/.claude/guild/knowledge/facts"),
                            "is in a checkout of acme/web, not of acme/app")):
            rc, out = run_cli(argv(*[x for v in extra for x in ("--seed-knowledge-from", v)]), self.env)
            self.assertEqual(rc, cli.EXIT_REFUSED, (extra, out))
            self.assertIn(why, out, extra)
        over = os.path.join(self.tmp, "contracts", "overrides.json")
        rc, out = run_cli(argv("--override", over), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn(f"--override {over}: which repository's?", out, "a contracts file the same way")
        rc, out = run_cli(argv("--seed-knowledge-from", f"acme/app={app}", "--seed-knowledge-from",
                               f"{web.path}/.claude/guild/knowledge/facts"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("in place of the base's of acme/web", out, "a bare folder: its checkout's origin")
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("commit")
        rc, out = run_cli(self.argv("--checkout", f"acme/web={web.path}", "--max-total-usd", "50",
                                    "--seed-knowledge-from", f"acme/app={app}", "--seed-knowledge-from",
                                    f"acme/web={wseed}"), self.env)
        self.assertEqual(rc, 0, out)
        got = {cid: self.result(cid)["seed_knowledge"] for cid in ("app-42", "web-7")}
        self.assertEqual({cid: g["from"] for cid, g in got.items()}, {"app-42": app, "web-7": wseed})
        rj = self.run_json()["seed_knowledge"]
        self.assertEqual((rj["from"], sorted(rj["repos"])), (None, ["acme/app", "acme/web"]))
        self.assertEqual(rj["sha256"], evalrun._one_sha({r: g["sha256"] for r, g in
                                                   zip(("acme/app", "acme/web"), got.values())}))
        facts = [s["facts"] for s in self.seeds()]
        self.assertIn("app broke", facts[0])
        self.assertIsNone(facts[1], "web's clone has no db.md: its seed is ui.md, not app's db.md")

    def test_a_config_patch_of_one_repositorys_keys_is_refused_for_several(self):
        """1.5.6 E12 (v150-m1fix §2.2): --config-patch goes into every case's base — a key of one repository's own
        settings (commands, paths, hosts) is refused when the cases are of several; arm keys pass; one repository:
        anything."""
        web, _ = self.two_repositories()
        argv = lambda *x: self.argv("--checkout", f"acme/web={web.path}", *x, run=False)
        for name, obj, ok in (("arm", {"features": {"knowledge": True}, "allowed_efforts": ["low"]}, True),
                              ("cmd", {"features": {"x": True}, "commands": {"test": "make t"}}, False),
                              ("hosts", {"registry_hosts": ["x.example"], "path_rules": {}}, False)):
            patch = os.path.join(self.tmp, f"{name}.json")
            with open(patch, "w", encoding="utf-8") as f:
                json.dump(obj, f)
            with self.subTest(name=name):
                rc, out = run_cli(argv("--config-patch", patch), self.env)
                if ok:
                    self.assertEqual(rc, 0, out)
                    continue
                self.assertEqual(rc, cli.EXIT_REFUSED, out)
                self.assertIn(f"--config-patch {patch}: "
                              + ("commands is" if name == "cmd" else "path_rules, registry_hosts are")
                              + " one repository's settings and the cases are of acme/app, acme/web", out)
                rc, out = run_cli(argv("--config-patch", patch, "--case", "app-42"), self.env)
                self.assertEqual(rc, 0, f"one repository's cases: {out}")
        self.assertEqual(evalrun.patch_repo_keys({"features": {}, "format": 1, "cache_env": {}}), ["cache_env"])

    def test_per_repo(self):
        repos = ["acme/app", "acme/web"]
        load = lambda full: full
        self.assertEqual(evalrun.per_repo("--x", None, repos, load), {})
        self.assertEqual(evalrun.per_repo("--x", ["/a"], ["acme/app"], load), {"acme/app": "/a"}, "one repository: it")
        self.assertEqual(evalrun.per_repo("--x", ["acme/app=/a", "ACME/WEB=/b"], repos, load),
                         {"acme/app": "/a", "acme/web": "/b"})
        with self.assertRaisesRegex(evalrun.EvalRunError, "give one O/N=PATH for each"):
            evalrun.Runner(self.env, self.cases, [{"id": "a", "repo": r} for r in repos], None, engine_dir=self.eng,
                     override={"sha256": "x", "path": "/o"})

    def test_seed_knowledge_with_this_engines_ingest(self):
        """1.5.0 sw3: the real `knowledge ingest` of this engine tree puts the clone's ⑥ facts at the ref into a fresh
        case home (no records there yet)."""
        from gxengine import knowledge as K
        self.repo.write(".claude/guild/knowledge/facts/db.md",
                        "# Facts: db\n\n## migrations need the schema\n- **Fact**: `lib/db/schema.g.dart` is generated.\n")
        head = self.repo.commit("facts")
        home = os.path.join(self.tmp, "case", "gld")
        env = evalrun.engine_environ(self.env, os.path.join(self.tmp, "nobin"), home, os.path.join(self.tmp, "ghc"),
                                     self.home)
        evalrun.seed_knowledge(evalrun.THIS_ENGINE, None, home, "acme/app", self.repo.path, head, env)
        self.assertTrue(K.exists(home, "acme/app"))
        self.assertIn("migrations need the schema", [it.get("title") for it in K.load(home, "acme/app").items.values()])
        with self.assertRaisesRegex(evalrun.EvalRunError, "knowledge ingest exit"):
            evalrun.seed_knowledge(evalrun.THIS_ENGINE, None, home, "acme/app", self.repo.path, "f" * 40, env)

    def test_repeat_runs_every_case_k_times(self):
        """1.3.0 V8: --repeat 2 runs the cases repeat by repeat (42, 43, 42, 43); the second repeat's results are
        <id>.r2.json; run.json says repeat, the engine commit (none: the stub tree is no git tree) and no control key;
        evalset compare reads the run."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--repeat", "2"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("4 case(s)", out)
        self.assertIn("repeat 2 · engine commit none · control key none", out)
        self.assertEqual(sorted(os.listdir(os.path.join(self.run_dir, "results"))),
                         ["app-42.json", "app-42.r2.json", "app-43.json", "app-43.r2.json"])
        self.assertEqual(json.load(open(os.path.join(self.run_dir, "results", "app-43.r2.json")))["repeat"], 2)
        rep = self.run_json()
        self.assertEqual((rep["repeat"], rep["engine_commit"], rep["control_key"]), (2, None, None))
        self.assertEqual([(r["case"], r["repeat"], r["status"]) for r in rep["rows"]],
                         [("app-42", 1, "ran"), ("app-43", 1, "ran"), ("app-42", 2, "ran"), ("app-43", 2, "ran")])
        self.assertEqual(len(stub_calls(self.eng)), 4)
        rc, out = run_cli(["evalset", "compare", "r1", "r1", "--cases", self.cases, "--json",
                           os.path.join(self.tmp, "c.json")], self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("r1 vs r1: inconclusive", out)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--repeat", "2", "--resume"), self.env)
        self.assertIn("0 case(s) of 2 (resume)", out)

    def test_engine_commit_of_a_clean_git_tree(self):
        from tests.helpers.gitrepo import GitRepo
        g = GitRepo.create(os.path.join(self.tmp, "eng"), name="e", files={"engine.py": "x\n"}, with_remote=False)
        self.assertEqual(evalrun.engine_commit(g.path, g.env), g.head())
        g.write("engine.py", "y\n")
        self.assertIsNone(evalrun.engine_commit(g.path, g.env), "uncommitted changes: no commit, no control key")

    def test_the_cases_are_locked_while_the_engine_runs(self):
        """1.3.0 V10: the stub engine tries to list the cases folder while it runs — refused; after the run the folder
        is readable again and no lock marker is left."""
        write_cases(self.cases, make_case(self.repo.head()))
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write("peek")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.eng, "peek.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "PermissionError")
        self.assertEqual(sorted(evalset.load_cases(self.cases)), ["app-42"])
        self.assertFalse(os.path.exists(self.cases + evalset.LOCK_SUFFIX))

    def test_a_lock_that_does_not_hold_refuses_the_run(self):
        write_cases(self.cases, make_case(self.repo.head()))
        old = evalset.lock_cases
        self.addCleanup(setattr, evalset, "lock_cases", old)
        evalset.lock_cases = lambda folder: os.stat(folder).st_mode & 0o7777      # a file system ignoring the mode
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("stays readable while it is locked", out)
        self.assertEqual(stub_calls(self.eng), [])

    def test_no_branch_head_is_not_run_and_a_plain_case_has_no_hidden(self):
        case, snap = self.hidden_case()
        plain, psnap = make_case(self.repo.head(), cid="app-43", number=43)
        write_cases(self.cases, (case, snap), (plain, psnap))
        self.runner([evalset.load_cases(self.cases)[c] for c in ("app-42", "app-43")]).run()
        h = self.result("app-42")["hidden"]
        self.assertEqual((h["status"], h["reason"], h["solved"]), ("not-run", "the run left no branch head", None))
        self.assertNotIn("hidden", self.result("app-43"))
        # 1.3.0 V6: merge_ready beside the 1.2.0 keys (no head: no fit); 1.5.0 oe1: done_gate_reruns
        self.assertEqual(sorted(self.result("app-43")), sorted(_example_result_keys() + ["merge_ready",
                                                                                         "done_gate_reruns"]))
        self.assertEqual(self.result("app-43")["merge_ready"], {"checks": {}, "checks_ok": None, "review_pass": None,
                                                                "reviews": {}, "done_gate_approve": None})

    def test_cases_of_a_tree_of_this_plugin_are_refused(self):
        for argv in (["evalset", "run", "--cases", os.path.join(evalset.PLUGIN_ROOT, "x")],
                     ["evalset", "run", "--cases", os.path.join(evalset.PLUGIN_ROOT, "x"), "--yes", "--max-total-usd", "1"]):
            rc, out = run_cli(argv, self.env)
            self.assertEqual(rc, cli.EXIT_REFUSED, out)
            self.assertIn("a tree of this plugin", out)
        self.assertFalse(os.path.lexists(os.path.join(self.home, "evalset")))


    # -- 1.5.0 M2: the machine's failures (ops/v150-measure2-report.md §5) ------------------------------------------

    def mode(self, m):
        with open(os.path.join(self.eng, "mode"), "w", encoding="utf-8") as f:
            f.write(m)

    def write_run_json(self, rep):
        with open(os.path.join(self.run_dir, "run.json"), "w", encoding="utf-8") as f:
            json.dump(rep, f)

    def test_m2d1_a_second_run_of_the_same_cases_folder_is_refused(self):
        """M2-D1 (m2-C and m2-S started together): the second run of a cases folder is refused before it writes or
        starts anything — `--detach` too, before it spawns a runner; the dry run warns; the lease goes with the run."""
        write_cases(self.cases, make_case(self.repo.head()))
        fd = evalset.lease_cases(self.cases, "evaluation run m2-C")
        try:
            for extra in ((), ("--detach",)):
                rc, out = run_cli(self.argv("--max-total-usd", "50", *extra), self.env)
                self.assertEqual(rc, cli.EXIT_REFUSED, out)
                self.assertIn("is in use by evaluation run m2-C", out)
            self.assertFalse(os.path.lexists(self.run_dir), "nothing written")
            self.assertEqual(stub_calls(self.eng), [])
            rc, out = run_cli(self.argv("--max-total-usd", "50", run=False), self.env)
            self.assertEqual(rc, 0, out)
            self.assertIn("⚠ the cases folder", out)
        finally:
            os.close(fd)
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIsNone(evalset.cases_busy(self.cases), "released when the run ended")

    def test_m2d1_a_folder_locked_mid_run_stops_and_resume_runs_the_rest(self):
        """M2-D1: case 1's engine leaves the cases folder locked by another live process (its marker, pid 1): the
        runner does not take that lock over (it is that process's to give back); case 2 meets the locked folder —
        infra-failed `cases-locked`, the run stops (before: every later case infra-failed within seconds and
        --resume ran none of them); case 3 not-started. Once the other lock is gone --resume runs 2 and 3."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43),
                    make_case(self.repo.head(), cid="app-44", number=44))
        marker = self.cases + evalset.LOCK_SUFFIX
        self.addCleanup(lambda: os.path.lexists(marker) and os.unlink(marker))
        self.addCleanup(os.chmod, self.cases, 0o755)
        self.mode("steal")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("stopped: cases-locked at case 2", out)
        rep = self.run_json()
        self.assertEqual([r["status"] for r in rep["rows"]], ["ran", "infra-failed", "not-started: cases-locked"])
        self.assertEqual(rep["rows"][1]["env"], {"kind": "cases-locked"})
        self.assertIn("PermissionError", rep["rows"][1]["reason"])
        self.assertEqual(rep["stopped"]["reason"], "cases-locked")
        dead = subprocess.Popen(["true"])
        dead.wait()
        with open(marker, "w", encoding="utf-8") as f:                    # the other run ended (its process gone)
            json.dump({"pid": dead.pid, "mode": 0o755}, f)
        self.mode("done")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("2 case(s) of 3 (resume)", out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["ran", "ran", "ran"])
        self.assertEqual(len(stub_calls(self.eng)), 3)
        self.assertEqual(os.stat(self.cases).st_mode & 0o777, 0o755)

    def test_m2d1_an_earlier_runners_lock_conflict_row_is_run_again(self):
        """The m2-C rows (written before M2): infra-failed with a PermissionError on a file of the cases folder and no
        `env` — --resume reads them as cases-locked and runs them."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        rep = self.run_json()
        rep["rows"][1] = {"n": 2, "case": "app-43", "status": "infra-failed", "outcome": None, "cost_usd": None,
                          "reason": f"PermissionError: [Errno 13] Permission denied: '{self.cases}/app-43.issue.md'"}
        self.write_run_json(rep)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 case(s) of 2 (resume)", out)
        self.assertEqual(self.result("app-43")["status"], "ran")
        self.assertEqual(len(stub_calls(self.eng)), 3)

    def test_m2d2_an_after_run_check_that_raises_never_ends_the_run(self):
        """M2-D2 (word_app: the run render refused — RunnerError — the after-run lint of a case stopped before lint):
        the check is left out and said, the hidden tests not-run with the reason, the case ran, the next case runs."""
        from gxengine import runner as R
        self.repo.write(".claude/guild/config.json", json.dumps({"format": 1, "commands": {
            "lint": {"cmd": "true"}, "test": {"cmd": "true"}}}))
        self.repo.commit("settings")
        hidden, hsnap = self.hidden_case()
        write_cases(self.cases, (hidden, hsnap), make_case(self.repo.head(), cid="app-43", number=43))
        self.mode("commit")

        def refused(tctx, cfg, cmd, label):
            raise R.RunnerError("render refused the run input: sandbox_exceptions.allow_write uses {user_tmp} but "
                                "paths.user_tmp is not given (getconf DARWIN_USER_TEMP_DIR) — refused")
        r = evalrun.Runner(self.env, self.cases, [evalset.load_cases(self.cases)[c] for c in ("app-42", "app-43")], 50,
                           engine_dir=self.eng, run_id="r1", poll_s=0.1, checkouts={"acme/app": self.repo.path},
                           hidden_run=lambda w, c: refused)
        rep = r.run()
        self.assertEqual([x["status"] for x in rep["rows"]], ["ran", "ran"])
        res = self.result("app-42")
        self.assertEqual(res["merge_ready"]["checks"], {}, "lint left out, not a failure")
        self.assertEqual((res["hidden"]["status"], res["hidden"]["reason"][:11]), ("not-run", "RunnerError"))
        self.assertTrue(rep["rows"][0]["after_run_error"].startswith("RunnerError: render refused"))
        self.assertIn("fit", res)

    def flaky_collect(self, exc):
        orig = evalrun.collect
        self.addCleanup(setattr, evalrun, "collect", orig)
        calls = []

        def collect(*a, **kw):
            calls.append(1)
            if len(calls) == 1:
                raise exc
            return orig(*a, **kw)
        evalrun.collect = collect
        return orig

    def test_m2d3_a_failed_collect_keeps_the_case_and_resume_collects_it(self):
        """M2-D3 (m2-C3: the engine ended `all steps done`, the runner died collecting — the case `ran` with no
        outcome, taken as ended): the case is infra-failed `collect-failed` with its clone kept, the run goes on; --resume
        collects it again from its folders — no engine call, its cost counted once."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        orig = self.flaky_collect(ValueError("a record the collector did not expect"))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 case(s) failed for the machine (collect-failed) — run again", out)
        row = self.run_json()["rows"][0]
        self.assertEqual((row["status"], row["env"], row["recollect"], row["tmp_removed"]),
                         ("infra-failed", {"kind": "collect-failed"}, True, False))
        self.assertTrue(os.path.isdir(os.path.join(self.home, "tmp", "evalset", "r1", "1", "app", ".git")))
        self.assertEqual(self.result("app-43")["status"], "ran", "the run went on")
        evalrun.collect = orig
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("[1] app-42: collecting its result again", out)
        self.assertEqual(len(stub_calls(self.eng)), 2, "no engine call")
        rep = self.run_json()
        self.assertEqual((rep["rows"][0]["status"], rep["rows"][0]["recollected"]), ("ran", 1))
        self.assertEqual((self.result("app-42")["status"], self.result("app-42")["outcome"]), ("ran", "done"))
        self.assertAlmostEqual(rep["spent_usd"], 2.0, msg="case 1's $1 once")
        self.assertFalse(os.path.lexists(os.path.join(self.home, "tmp", "evalset", "r1")))

    def test_m2d3_a_broken_python_stops_the_run(self):
        """An ImportError collecting (m2-C3: Homebrew python replaced under the runner) is runner-broken: the run stops
        (every later case would fail alike), exit 4; --resume collects case 1 and runs case 2."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        orig = self.flaky_collect(ModuleNotFoundError("No module named '_strptime'"))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("stopped: runner-broken at case 1", out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["infra-failed", "not-started: runner-broken"])
        evalrun.collect = orig
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["ran", "ran"])
        self.assertEqual(len(stub_calls(self.eng)), 2)

    def test_m2d3_an_earlier_runners_ran_row_with_no_outcome_runs_again(self):
        """The m2-C3 shape: run.json says running, the case's row.json `ran` with no outcome, its clone gone — --resume
        runs it again from the start (before: taken as ended)."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        rep = self.run_json()
        rep["rows"][0] = {"n": 1, "case": "app-42", "status": "running", "pid": 1}
        rep.pop("ended_at")
        self.write_run_json(rep)
        rj = os.path.join(self.run_dir, "cases", "1-app-42", "row.json")
        with open(rj, encoding="utf-8") as f:
            row = json.load(f)
        with open(rj, "w", encoding="utf-8") as f:
            json.dump(dict(row, outcome=None), f)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 case(s) of 2 (resume)", out)
        self.assertEqual(self.run_json()["rows"][0]["outcome"], "done")
        self.assertTrue(os.path.isdir(os.path.join(self.run_dir, "cases", "1-app-42.attempt-1")))
        self.assertEqual(len(stub_calls(self.eng)), 3)

    def test_m2d4_an_engine_stopped_on_a_full_disk_is_the_machines(self):
        """M2-D4 (m2-C2: the toolchain sync failed with ENOSPC, the engine recorded needs_human, the result said
        ran / needs_human — a normal ending to compare): infra-failed `disk-full`, the run stops, the rest not started;
        an earlier runner's such `ran` row is read the same way; --resume runs them."""
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        self.mode("nospace")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("stopped: disk-full at case 1", out)
        rep = self.run_json()
        self.assertEqual([r["status"] for r in rep["rows"]], ["infra-failed", "not-started: disk-full"])
        self.assertEqual(rep["rows"][0]["env"], {"kind": "disk-full"})
        self.assertIn("No space left on device", rep["rows"][0]["reason"])
        r = self.result("app-42")
        self.assertEqual((r["status"], r["outcome"], r["cost_usd"]), ("infra-failed", None, 0.5))
        rep["rows"][0] = {k: v for k, v in rep["rows"][0].items() if k != "env"}   # as a runner before M2 wrote it
        rep["rows"][0].update(status="ran", outcome="needs_human", reason=None)
        self.write_run_json(rep)
        self.mode("done")
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("2 case(s) of 2 (resume)", out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["ran", "ran"])

    def test_m2d4_the_engine_caches_go_with_the_case(self):
        """M2-D4: a case's engine cache (a read-only toolchain copy) is removed when it ends; its records stay."""
        write_cases(self.cases, make_case(self.repo.head()))
        self.mode("cache")
        rc, out = run_cli(self.argv("--max-total-usd", "50"), self.env)
        self.assertEqual(rc, 0, out)
        cdir = os.path.join(self.run_dir, "cases", "1-app-42")
        self.assertFalse(os.path.lexists(os.path.join(cdir, "gld", "cache")))
        self.assertTrue(os.path.isfile(os.path.join(cdir, "gld", "records", "acme", "app", "42", "state.json")))
        self.assertEqual(self.run_json()["rows"][0]["caches_removed"], ["gld/cache"])
        self.assertEqual(self.result("app-42")["outcome"], "done")

    def test_m2d4_too_little_free_disk(self):
        """M2-D4: --min-free-gb (default 10) — a run refused before it writes anything; before each case the rest not
        started (disk-full, the run stopped, exit 4) and --resume runs them when there is room."""
        evalrun.free_gb = REAL_FREE_GB                         # this test alone: the real disk (setUp's cleanup stays)
        self.assertEqual(evalrun.Runner(self.env, self.cases, [], None, engine_dir=self.eng).min_free_gb, 10.0)
        write_cases(self.cases, make_case(self.repo.head()), make_case(self.repo.head(), cid="app-43", number=43))
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--min-free-gb", "1e9", run=False), self.env)
        self.assertIn("less than --min-free-gb 1e+09 — the run is refused", out)
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--min-free-gb", "1e9"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertFalse(os.path.lexists(self.run_dir))
        old = evalrun.free_gb
        self.addCleanup(setattr, evalrun, "free_gb", old)
        ended = os.path.join(self.run_dir, "cases", "1-app-42", "row.json")
        evalrun.free_gb = lambda p: 2.0 if os.path.exists(ended) else 50.0       # case 1 filled the disk
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--min-free-gb", "10"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("[2] app-43: not started — 2.0 GB free on the disk of", out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["ran", "not-started: disk-full"])
        evalrun.free_gb = old
        rc, out = run_cli(self.argv("--max-total-usd", "50", "--min-free-gb", "0", "--resume"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertEqual([r["status"] for r in self.run_json()["rows"]], ["ran", "ran"])

    def test_m2_resumable_and_env_of_rows(self):
        cases = "/c/cases"
        self.assertTrue(evalrun.resumable({"status": "infra-failed", "env": {"kind": "disk-full"}}))
        self.assertFalse(evalrun.resumable({"status": "infra-failed", "reason": "engine exit 1: boom"}))
        self.assertTrue(evalrun.resumable({"status": "not-started: cases-locked"}))
        e = lambda **r: evalrun.env_of_row(r, cases)
        self.assertEqual(e(status="infra-failed", reason="PermissionError: [Errno 13] Permission denied: "
                                                         "'/c/cases/x.issue.md'"), "cases-locked")
        self.assertIsNone(e(status="infra-failed", reason="PermissionError: [Errno 13] Permission denied: '/elsewhere/x'"))
        self.assertEqual(e(status="infra-failed", reason="GitError: fatal: write error: No space left on device"),
                         "disk-full")
        self.assertEqual(e(status="infra-failed", reason="ModuleNotFoundError: No module named '_strptime'"),
                         "runner-broken")
        self.assertEqual(e(status="ran", outcome=None), "collect-failed")
        self.assertIsNone(e(status="ran", outcome="done"))
        self.assertEqual(evalrun.env_of_row({"status": "ran", "outcome": "needs_human"}, cases,
                                            {"stop": {"reason": "engine-error", "note": "[Errno 28] No space left"}}),
                         "disk-full")
        self.assertEqual(evalrun.env_failure(OSError(28, "No space left on device"), cases), "disk-full")
        self.assertEqual(evalrun.env_failure(PermissionError(13, "denied", "/c/cases/a.json"), cases), "cases-locked")
        self.assertIsNone(evalrun.env_failure(PermissionError(13, "denied", "/x/a.json"), cases))
        self.assertIsNone(evalrun.env_failure(ValueError("x"), cases))

def _example_result_keys():
    """The keys a 1.2.0 runner result has (the M10b runner's, before 1.3.0)."""
    return ["format", "case", "engine_version", "run_id", "repeat", "status", "outcome", "stop_step", "changed_paths",
            "runs", "done_gate", "writer_outputs", "human_answers", "cost_usd", "turns", "duration_s"]


if __name__ == "__main__":
    unittest.main()
