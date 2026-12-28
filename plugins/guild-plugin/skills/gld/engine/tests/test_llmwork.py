"""1.3.0 L3: `engine.py llm …` against a fake Ollama (tests/fake_ollama.py) and the synthetic records of
tests/feed_world.py — never a real model.

The heavy-run rules (§2.3): the heavy-run lock held → the turn is skipped at once; mode idle with an engine running →
skipped; another model loaded → skipped; at most batch_max_calls / batch_max_s, the last call keep_alive 0; a
failure waits 24 hours, then once more; calls.jsonl has no text; the records are not written.
"""

import fcntl
import hashlib
import io
import json
import os
import re
import tempfile
import unittest

from gxengine import (cli, defaults, llmtasks as T, llmwork as LW, localllm as L, localprovider, paths as pathsmod,
                      schema as S)
from tests.helpers import fakes
from tests import feed_world as W
from tests.fake_ollama import FakeOllama, chat_answer

HERE = os.path.dirname(os.path.abspath(__file__))
STORY = {"story": "implement 단계를 거쳐 review-design 에서 노트가 남았다."}
LOG = "Resolving dependencies...\nGot dependencies!\nsomething strange broke here\nexit status 1\n"


def tree_digest(root):
    h = hashlib.sha256()
    for dirpath, dirs, files in sorted(os.walk(root)):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(dirpath, f)
            st = os.lstat(p)
            h.update(p.encode())
            h.update(str((st.st_size, st.st_mtime_ns)).encode())
            with open(p, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()


def red_run(home, issue, step="test", n=2, log=LOG, name="test", exit_code=1, timed_out=False, detail="run-nonzero"):
    """A red run attempt with its run.log (added to the world's Issue `issue`)."""
    p = pathsmod.EnginePaths(home, W.REPO, issue)
    d = p.attempt_dir(step, n)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "facts.json"), "w") as f:
        json.dump({"format": 1, "issue": issue, "step": step, "attempt": n, "kind": "run",
                   "run": {"name": name, "exit_code": exit_code, "timed_out": timed_out, "log_file": "run.log"},
                   "outcome": {"status": "failed", "code": "check-failed", "detail": detail, "stop": None}}, f)
    with open(os.path.join(d, "run.log"), "w") as f:
        f.write(log)


def by_task(body):
    """The fake model's answer by the asked schema: a story, or a kind with a line of the test log."""
    if "story" in body["format"]["properties"]:
        return chat_answer(STORY)
    return chat_answer({"kind": "other", "evidence_line": "something strange broke here"})


class World(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.root, "gld")
        W.build(self.home)
        red_run(self.home, 3)                       # #1 runs (its lock is this process): no job, `active` for run_once
        self.srv = FakeOllama().__enter__()
        self.env = W.env(self.home)
        self.cfg = dict(T.default_config(), enabled=True, base_url=self.srv.url, model_digest="d" * 63 + "0",
                        ollama_version="0.40.21")
        LW.write_config(self.home, self.cfg)
        self.ticks = [0.0]

    def tearDown(self):
        self.srv.__exit__(None, None, None)

    def clock(self):
        return self.ticks[0]

    def client(self):
        return LW.client_of(self.cfg, self.env)

    def jobs(self, tasks=("issue-story", "run-failure-kind")):
        jobs, _ = LW.find_jobs(self.home, self.env, list(tasks), W.NOW_EPOCH, repo_on=lambda row: True)
        return jobs

    def batch(self, jobs=None, **kw):
        return LW.run_batch(self.home, self.env, self.cfg, self.jobs() if jobs is None else jobs, self.client(),
                            W.NOW_EPOCH, clock=self.clock, wallclock=lambda: W.NOW_EPOCH, **kw)

    def calls(self):
        with open(os.path.join(self.home, "llm", "calls.jsonl")) as f:
            return [json.loads(l) for l in f]


class Jobs(World):
    def test_finished_or_stopped_issues_and_the_unknown_red_runs(self):
        jobs = self.jobs()
        self.assertEqual(sorted((j["task"], j["issue"]) for j in jobs),
                         [("issue-story", 2), ("issue-story", 3), ("issue-story", 4), ("issue-story", 5),
                          ("run-failure-kind", 3)])
        [c1] = [j for j in jobs if j["task"] == "run-failure-kind"]
        self.assertEqual((c1["step"], c1["attempt"], c1["rule"]), ("test", 2, "unknown"))
        self.assertIn("something strange broke here", c1["input"])
        for j in jobs:
            self.assertNotIn(W.SECRET, j["input"])
            self.assertNotIn(self.home, j["input"])

    def test_the_rules_first(self):
        red_run(self.home, 2, step="test", n=1, log="sh: flutter: command not found\n", exit_code=127)
        red_run(self.home, 2, step="implement", n=2, detail="foreign-output")
        self.assertEqual([j["issue"] for j in self.jobs(["run-failure-kind"])], [3],
                         "a rule's kind and another detail are no model work")
        ruled, _ = LW.find_jobs(self.home, self.env, ["run-failure-kind"], W.NOW_EPOCH, repo_on=lambda row: True,
                                include_ruled=True)
        self.assertEqual(sorted((j["issue"], j["rule"]) for j in ruled), [(2, "missing-tool"), (3, "unknown")])

    def test_the_repository_switch(self):
        jobs, _ = LW.find_jobs(self.home, self.env, ["issue-story"], W.NOW_EPOCH)
        self.assertEqual(jobs, [], "features.local-llm off (the world's settings are not readable): nothing")
        self.assertTrue(LW.repo_switch_on({"features": {"local-llm": {"on": True, "reason": "repository"}}}))
        self.assertFalse(LW.repo_switch_on({"features": None}))

    def test_an_input_is_the_same_in_another_environment(self):
        a = self.jobs()
        env = dict(self.env, ANOTHER_TOKEN="xyz-123456789", GH_TOKEN="ghp_" + "a" * 36)
        b, _ = LW.find_jobs(self.home, env, ["issue-story", "run-failure-kind"], W.NOW_EPOCH, repo_on=lambda r: True)
        self.assertEqual([j["input"] for j in a], [j["input"] for j in b])


class Batch(World):
    def test_a_batch_writes_the_cache_and_the_call_log(self):
        before = tree_digest(os.path.join(self.home, "records"))
        self.srv.responder = by_task
        rep = self.batch()
        self.assertEqual((rep["skipped"], rep["calls"], rep["ok"], rep["fallback"], rep["unloaded"]),
                         (None, 5, 5, 0, True))
        self.assertEqual(tree_digest(os.path.join(self.home, "records")), before, "the records are not written")
        chats = self.srv.chats()
        self.assertEqual([c["keep_alive"] for c in chats], ["60s"] * 4 + [0], "the last call unloads")
        for j in LW.keyed(self.jobs(), self.cfg, self.cfg["model_digest"]):
            e = T.read_cache(self.home, j["task"], j["repo"], j["key"])
            self.assertEqual(e["status"], "ok")
            S.validate(e, "llm-cache")
            self.assertEqual(os.stat(T.cache_path(self.home, j["task"], j["repo"], j["key"])).st_mode & 0o777, 0o600)
        calls = self.calls()
        self.assertEqual(len(calls), 5)
        for c in calls:
            S.validate(c, "llm-call")
        text = json.dumps(calls)
        for part in (STORY["story"], "노트가", "strange", "Dark mode", W.SECRET):
            self.assertNotIn(part, text, "no text in calls.jsonl")
        self.assertEqual(set(calls[0]), {"at", "task", "repo", "issue", "key", "model_digest", "load_ms", "prompt_ms",
                                         "eval_ms", "total_ms", "prompt_tokens", "eval_tokens", "wall_ms", "status",
                                         "code"})
        self.assertEqual(os.stat(os.path.join(self.home, "llm", "calls.jsonl")).st_mode & 0o777, 0o600)
        again = self.batch()
        self.assertEqual(again["skipped"], "nothing-due")
        self.assertEqual(len(self.srv.chats()), 5)

    def test_a_check_failure_is_a_fallback(self):
        self.srv.answers += [chat_answer({"story": "PR #2145 로 머지 완료됐다."})]
        rep = self.batch(jobs=self.jobs(["issue-story"])[:1])
        self.assertEqual((rep["ok"], rep["fallback"], rep["codes"]), (0, 1, {"check:outcome-word": 1}))

    def test_the_heavy_run_lock_held_skips_at_once(self):
        path = pathsmod.heavy_run_lock(self.home)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            rep = self.batch()
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(rep["skipped"], "heavy-run")
        self.assertEqual(self.srv.chats(), [])

    def test_the_worker_lock_held_skips(self):
        fd = LW.take(LW.worker_lock(self.home), self.home, {"pid": 1})
        try:
            self.assertEqual(LW.holder(LW.worker_lock(self.home)), {"pid": 1})
            self.assertEqual(self.batch()["skipped"], "worker-busy")
        finally:
            LW.let_go(fd)
        self.assertIsNone(LW.holder(LW.worker_lock(self.home)))

    def test_idle_waits_for_a_running_engine(self):
        self.assertEqual(self.batch(active=True)["skipped"], "engine-running")
        self.cfg["mode"] = "between"
        self.srv.answers += [chat_answer(STORY)] * 5
        self.assertIsNone(self.batch(active=True)["skipped"])

    def test_another_model_loaded_skips(self):
        self.srv.loaded.append("someone-else:70b")
        self.assertEqual(self.batch()["skipped"], "other-model-loaded")
        self.assertEqual(self.srv.chats(), [])
        self.srv.loaded[:] = [self.cfg["model"]]
        self.srv.answers += [chat_answer(STORY)] * 5
        self.assertIsNone(self.batch()["skipped"], "its own model loaded is fine")

    def test_at_most_batch_max_calls(self):
        jobs = [dict(j, input=j["input"] + f"\n#{k}") for k in range(3) for j in self.jobs(["issue-story"])]
        self.srv.answers += [chat_answer(STORY)] * 12
        rep = self.batch(jobs=jobs)
        self.assertEqual((rep["planned"], rep["calls"]), (defaults.LOCAL_LLM_BATCH_MAX_CALLS, 6))
        self.assertEqual(self.srv.chats()[-1]["keep_alive"], 0)
        self.assertEqual(self.batch(jobs=jobs, limit=2)["calls"], 2, "--limit narrows it")

    def test_at_most_batch_max_s_then_the_model_is_unloaded(self):
        self.srv.answers += [chat_answer(STORY)] * 5
        orig = self.client

        def slow_client():
            c = orig()
            chat = c.chat

            def tick(*a, **kw):
                self.ticks[0] += 50.0
                return chat(*a, **kw)
            c.chat = tick
            return c
        self.client = slow_client
        rep = self.batch()
        self.assertEqual((rep["calls"], rep["stopped"], rep["unloaded"]), (2, "batch-time", True))
        self.assertEqual(self.srv.requests[-1], ("POST", "/api/chat", {"model": self.cfg["model"], "messages": [],
                                                                       "keep_alive": 0}))

    def test_a_failure_waits_24_hours_then_once_more(self):
        job = self.jobs(["issue-story"])[:1]
        self.srv.answers.append(("status", 500))
        self.assertEqual(self.batch(jobs=job)["codes"], {"http-500": 1})
        [k] = LW.keyed(job, self.cfg, self.cfg["model_digest"])
        self.assertFalse(LW.due(self.home, k, W.NOW_EPOCH + 3600))
        self.assertTrue(LW.due(self.home, k, W.NOW_EPOCH + T.FAILURE_RETRY_S))
        self.srv.answers.append(("status", 500))
        LW.run_batch(self.home, self.env, self.cfg, job, self.client(), W.NOW_EPOCH + T.FAILURE_RETRY_S,
                     wallclock=lambda: W.NOW_EPOCH + T.FAILURE_RETRY_S)
        self.assertEqual(T.read_cache(self.home, "issue-story", W.REPO, k["key"])["tries"], 2)
        self.assertFalse(LW.due(self.home, k, W.NOW_EPOCH + 10 * T.FAILURE_RETRY_S), "tried twice: never again")

    def test_a_server_gone_stops_the_batch(self):
        self.cfg["base_url"] = "http://127.0.0.1:9"
        rep = self.batch()
        self.assertEqual(rep["skipped"], "unreachable")

    def test_a_new_model_digest_is_new_keys(self):
        self.srv.answers += [chat_answer(STORY)] * 5
        self.batch(jobs=self.jobs(["issue-story"]))
        self.srv.models[0]["digest"] = "e" * 64
        self.srv.answers += [chat_answer(STORY)] * 5
        rep = self.batch(jobs=self.jobs(["issue-story"]))
        self.assertEqual(rep["calls"], 4, "every key changed with the model")
        self.assertEqual(T.read_config(self.home)[0]["model_digest"], "e" * 64, "the settings follow the server")

    def test_off_by_environment(self):
        env = dict(self.env, GLD_LLM="off")
        self.assertEqual(LW.machine(self.home, env), (None, "GLD_LLM=off"))
        rep = LW.run_batch(self.home, env, self.cfg, self.jobs(), LW.client_of(self.cfg, env), W.NOW_EPOCH)
        self.assertEqual(rep["skipped"], "off")
        self.assertEqual(self.srv.requests, [])

    def test_prune(self):
        self.srv.answers += [chat_answer(STORY)]
        self.batch(jobs=self.jobs(["issue-story"])[:1])
        self.assertEqual(LW.prune(self.home, self.cfg, W.NOW_EPOCH + 40 * 86400), 0, "not stale")
        self.assertEqual(LW.prune(self.home, dict(self.cfg, model_digest="f" * 64), W.NOW_EPOCH + 40 * 86400), 1)


class Command(World):
    def cli(self, *argv, env=None):
        out = io.StringIO()
        rc = cli.main(["llm", *argv, "--home", self.home, "--now", W.NOW], environ=env or self.env, out=out)
        return rc, out.getvalue()

    def test_setup(self):
        os.remove(T.config_path(self.home))
        rc, out = self.cli("setup", "--base-url", self.srv.url)
        self.assertEqual(rc, 0, out)
        cfg, _ = T.read_config(self.home)
        self.assertEqual((cfg["enabled"], cfg["model_digest"], cfg["ollama_version"], cfg["base_url"]),
                         (True, "d" * 63 + "0", "0.40.21", self.srv.url))
        self.assertEqual(os.stat(T.config_path(self.home)).st_mode & 0o777, 0o600)
        with open(T.config_path(self.home)) as f:
            S.validate(json.load(f), "llm-config")
        self.assertEqual(self.srv.chats(), [], "setup generates nothing")
        for argv, why in ((("--base-url", "http://10.1.2.3:11434"), "loopback"),
                          (("--base-url", self.srv.url, "--model", "absent:1b"), "no-model")):
            with self.subTest(why=why):
                rc, out = self.cli("setup", *argv)
                self.assertEqual(rc, LW.EXIT_REFUSED, out)
                self.assertIn(why, out)
        self.srv.version = "0.5.1"
        rc, out = self.cli("setup", "--base-url", self.srv.url)
        self.assertEqual(rc, LW.EXIT_REFUSED, out)
        rc, out = self.cli("setup", env=dict(self.env, GLD_LLM="off"))
        self.assertEqual(rc, LW.EXIT_REFUSED, out)

    def test_status(self):
        rc, out = self.cli("status")
        self.assertEqual(rc, 0, out)
        self.assertIn("machine: on", out)
        self.assertIn("ollama: http://127.0.0.1:", out)
        self.assertIn("version 0.40.21", out)
        self.assertIn("not loaded", out)
        self.assertIn("repositories: acme/app local-llm off (settings unread)", out)
        self.assertIn("worker: not running", out)
        rc, out = self.cli("status", "--json")
        rep = json.loads(out)
        self.assertEqual((rep["on"], rep["server"]["version"], rep["tasks"]),
                         (True, "0.40.21", {"issue-story": True, "run-failure-kind": True, "stop-class-hint": False,
                                                    "review-item-kind": False, "sprint-story": False}))
        rc, out = self.cli("status", env=dict(self.env, GLD_LLM="off"))
        self.assertIn("machine: off (GLD_LLM=off)", out)
        self.assertIn("ollama: not asked", out)
        self.assertEqual(self.srv.chats(), [])

    def test_run_off_and_dry_run(self):
        os.remove(T.config_path(self.home))
        rc, out = self.cli("run")
        self.assertEqual(rc, LW.EXIT_REFUSED)
        self.assertIn("off: no llm.json", out)
        LW.write_config(self.home, self.cfg)
        rc, out = self.cli("run", "--dry-run")
        self.assertEqual((rc, out), (0, "due: 0 (keys of model digest dddddddddddd; nothing called)\n"),
                         "the repository switch is off")
        rc, out = self.cli("run", "--issue", "3")
        self.assertEqual(rc, LW.EXIT_REFUSED)
        out = io.StringIO()
        LW.run_once(self.home, self.env, self.cfg, ["issue-story"], W.NOW_EPOCH, out, dry_run=True,
                    repo_on=lambda r: True)
        self.assertEqual(len(re.findall(r"^issue-story acme/app#[0-9]+ [0-9a-f]{12}$", out.getvalue(), re.M)), 4)
        self.assertEqual(self.srv.chats(), [])

    def test_run(self):
        out = io.StringIO()
        LW.run_once(self.home, self.env, self.cfg, ["issue-story"], W.NOW_EPOCH, out, repo_on=lambda r: True)
        self.assertEqual(out.getvalue(), "skipped: engine-running\n", "mode idle: #1 runs")
        self.srv.answers += [chat_answer(STORY)] * 4
        out = io.StringIO()
        LW.run_once(self.home, self.env, dict(self.cfg, mode="between"), ["issue-story"], W.NOW_EPOCH, out,
                    repo_on=lambda r: True)
        self.assertEqual(out.getvalue(), "calls 4 of 4: ok 4 · fallback 0 · model unloaded\n")

    def test_eval_set_and_eval(self):
        sets = os.path.join(self.root, "llm-eval", "run-failure-kind")
        red_run(self.home, 2, step="test", n=1, log="sh: flutter: command not found\n", exit_code=127)
        rc, out = self.cli("eval-set", "build", "--task", "run-failure-kind", "--out", sets)
        self.assertEqual(rc, 0, out)
        self.assertIn("2 cases written, 0 kept", out)
        cdir = os.path.join(sets, "cases")
        cases = {f: json.load(open(os.path.join(cdir, f))) for f in sorted(os.listdir(cdir))}
        self.assertEqual(sorted((c["rule"], c["expected"]) for c in cases.values()),
                         [("missing-tool", {"kind": "missing-tool"}), ("unknown", None)])
        unknown = next(f for f, c in cases.items() if c["rule"] == "unknown")
        cases[unknown]["expected"] = {"kind": "other"}
        with open(os.path.join(cdir, unknown), "w") as f:
            json.dump(cases[unknown], f)
        rc, out = self.cli("eval-set", "build", "--task", "run-failure-kind", "--out", sets)
        self.assertIn("0 cases written, 2 kept", out, "an answered case is kept")
        # missing-tool case first (sorted ids: …__2__test__1 before …__3__test__2), three runs
        self.srv.answers += [chat_answer({"kind": "missing-tool", "evidence_line": "sh: flutter: command not found"}),
                             chat_answer({"kind": "other", "evidence_line": "something strange broke here"}),
                             chat_answer({"kind": "missing-tool", "evidence_line": "sh: flutter: command not found"}),
                             chat_answer({"kind": "env", "evidence_line": "exit status 1"}),
                             chat_answer({"kind": "missing-tool", "evidence_line": "flutter: command not found"}),
                             chat_answer({"kind": "other", "evidence_line": "something strange broke here"})]
        rc, out = self.cli("eval", "--task", "run-failure-kind", "--set", sets, "--runs", "3")
        self.assertEqual(rc, 0, out)
        summary = json.loads(out[: out.rindex("answers:")])
        self.assertEqual({k: summary[k] for k in ("cases", "calls", "check_pass", "accuracy", "accuracy_model_share",
                                                 "rule_accuracy", "evidence_exact", "flip_rate")},
                         {"cases": 2, "calls": 6, "check_pass": 0.833, "accuracy": 0.667, "accuracy_model_share": 0.667,
                          "rule_accuracy": 1.0, "evidence_exact": 0.833, "flip_rate": 0.5})
        [run] = os.listdir(os.path.join(sets, "runs"))
        self.assertEqual(sorted(os.listdir(os.path.join(sets, "runs", run))), ["results.jsonl", "summary.json"])
        self.assertTrue(all(c["keep_alive"] == "60s" for c in self.srv.chats()))
        self.assertEqual(self.srv.requests[-1][2], {"model": self.cfg["model"], "messages": [], "keep_alive": 0})
        rc, out = self.cli("eval-set", "build", "--task", "issue-story", "--out", os.path.join(self.home, "records",
                                                                                                 "x"))
        self.assertEqual(rc, LW.EXIT_REFUSED, "never inside the records")

    def test_eval_of_stories_writes_them_for_a_person(self):
        sets = os.path.join(self.root, "llm-eval", "issue-story")
        rc, out = self.cli("eval-set", "build", "--task", "issue-story", "--out", sets, "--limit", "2")
        self.assertEqual(rc, 0, out)
        case = json.load(open(os.path.join(sets, "cases", sorted(os.listdir(os.path.join(sets, "cases")))[0])))
        self.assertRegex(case["head"], r"^#[0-9]+ · ")
        self.srv.answers += [chat_answer(STORY)] * 2
        rc, out = self.cli("eval", "--task", "issue-story", "--set", sets, "--runs", "1")
        self.assertEqual(rc, 0, out)
        [run] = os.listdir(os.path.join(sets, "runs"))
        with open(os.path.join(sets, "runs", run, "stories.md")) as f:
            self.assertIn(STORY["story"], f.read())


class Worker(World):
    """1.3.0 L6: `llm worker` — one per engine home, a turn every interval, idle exit; the watcher's way to start it."""

    def run_worker(self, **kw):
        out = io.StringIO()
        clock = iter(range(0, 10 ** 6, 60))
        rc = LW.worker(self.home, self.env, out, sleep=lambda s: None, wallclock=lambda: W.NOW_EPOCH + next(clock),
                       client_factory=lambda cfg, env: LW.client_of(cfg, env), **kw)
        return rc, out.getvalue()

    def test_turns_then_idle_exit(self):
        LW.write_config(self.home, dict(self.cfg, mode="between"))
        self.srv.responder = by_task
        rc, out = self.run_worker(idle_exit_s=120, repo_on=lambda r: True)
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertRegex(lines[0], r"^2026-12-08T12:0[0-9]:00Z calls 5 of 5: ok 5 · fallback 0 · model unloaded$")
        self.assertRegex(lines[1], r"skipped: nothing-due$")
        self.assertRegex(lines[-1], r"no call for 2 minutes — stopped$")
        self.assertIsNone(T.lock_holder(T.worker_pid_path(self.home)), "worker.pid let go")

    def test_one_worker_per_engine_home(self):
        fd = LW.take(T.worker_pid_path(self.home), self.home, {"pid": 4242})
        try:
            rc, out = self.run_worker(max_ticks=1)
        finally:
            LW.let_go(fd)
        self.assertEqual((rc, out), (LW.EXIT_LOCKED, "locked: a local model worker (pid 4242) runs for this engine "
                                                     "home\n"))

    def test_the_machine_off_stops_it(self):
        rc, out = self.run_worker(max_ticks=3)
        self.assertEqual(rc, 0)
        self.assertNotIn("off", out, "on: idle turns (#1 runs, mode idle)")
        LW.write_config(self.home, dict(self.cfg, enabled=False))
        rc, out = self.run_worker(max_ticks=3)
        self.assertRegex(out, r"\A2026-12-08T12:0[0-9]:00Z off: llm.json has enabled false — stopped\n\Z")

    def test_ensure_worker(self):
        spawned = []

        def spawn(argv, log, rc, env=None, cwd=None):
            spawned.append((argv[3:], os.path.relpath(log, self.home), os.path.relpath(rc, self.home), cwd))
            return 777
        self.assertEqual(LW.ensure_worker(self.home, self.env, "/plug", spawn=spawn), (777, True))
        self.assertEqual(spawned, [(["llm", "worker", "--interval", "120", "--idle-exit", "30", "--home", self.home],
                                    "llm/worker.log", "llm/worker.rc", os.path.join(self.home, "llm"))])
        fd = LW.take(T.worker_pid_path(self.home), self.home, {"pid": 4242})
        try:
            self.assertEqual(LW.ensure_worker(self.home, self.env, "/plug", spawn=spawn), (4242, False))
        finally:
            LW.let_go(fd)
        self.assertEqual(len(spawned), 1)

    def test_the_dashboard_watcher_starts_it(self):
        from unittest import mock
        from gxengine import dashboard as D, feed
        spawned = []

        def watch(switch):
            b = D.Builder(self.home, D.default_out(self.home), self.env, None, "/plug", offset=0)
            b.spawn = lambda argv, log, rc, env=None, cwd=None: spawned.append(argv[3:5]) or 99
            with mock.patch.object(feed, "llm_switch", lambda feats: switch):
                D.watch(b, idle_exit_s=0, sleep=lambda s: None, clock=lambda: W.NOW_EPOCH, max_ticks=1, out=io.StringIO())
        watch(False)
        self.assertEqual(spawned, [], "no repository with features.local-llm on")
        watch(True)
        self.assertEqual(spawned, [["llm", "worker"]])
        os.remove(T.config_path(self.home))
        watch(True)
        self.assertEqual(len(spawned), 1, "the machine's local model off")


class Documents(unittest.TestCase):
    """Every engine call commands/engine/llm.md shows parses with exactly those arguments."""

    def test_every_documented_call_parses(self):
        skill = os.path.dirname(os.path.dirname(HERE))
        seen = set()
        with open(os.path.join(skill, "commands", "engine", "llm.md"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)$", line)
                if m:
                    argv = [{"OWNER/REPO": "o/n", "N": "7", "DIR": "/tmp/x"}.get(a, a) for a in m.group(1).split()]
                    args = cli.build_parser().parse_args(argv)
                    seen.add((args.command, args.action))
        self.assertTrue({("llm", a) for a in ("status", "setup", "run", "worker", "eval", "eval-set")} <= seen, seen)

REVIEW_MODEL = defaults.LOCAL_REVIEW_MODEL
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))))


class ReviewSetup(World):
    """1.5.6 L2 A3 (v153/l2-local-llm-stage2-design.md §3.1, §3.6): `llm setup --review` and the `review:` status line —
    the fake Ollama answers /api/show; the smoke runs the fake claude (never a real model or CLI)."""

    def setUp(self):
        super().setUp()
        self.srv.models.append({"name": REVIEW_MODEL, "model": REVIEW_MODEL, "digest": "e" * 64, "size": 1})
        self.srv.shows[REVIEW_MODEL] = {"parameters": "num_ctx 65536\ntemperature 0.6"}

    def cli(self, *argv, env=None):
        out = io.StringIO()
        rc = cli.main(["llm", *argv, "--home", self.home, "--now", W.NOW], environ=env or self.env, out=out)
        return rc, out.getvalue()

    def raw(self):
        with open(T.config_path(self.home), "rb") as f:
            return f.read()

    def test_setup_review_without_smoke(self):
        before, _ = T.read_config(self.home)
        rc, out = self.cli("setup", "--review", "--no-smoke", "--base-url", self.srv.url)
        self.assertEqual(rc, 0, out)
        self.assertIn("num_ctx 65536", out)
        self.assertIn("ineligible until one passes", out)
        cfg, _ = T.read_config(self.home)
        r = cfg["review"]
        self.assertEqual((r["enabled"], r["model"], r["num_ctx"], r["model_digest"], r["base_url"], r["smoke"]),
                         (True, REVIEW_MODEL, 65536, "e" * 64, self.srv.url, None))
        self.assertEqual(r["steps"], list(defaults.LOCAL_REVIEW_STEPS))
        self.assertEqual({k: v for k, v in cfg.items() if k != "review"}, before, "step 1 settings unchanged")
        with open(T.config_path(self.home)) as f:
            S.validate(json.load(f), "llm-config")
        self.assertEqual(self.srv.chats(), [], "nothing generated")
        self.assertIn(("POST", "/api/show", {"model": REVIEW_MODEL}), self.srv.requests)
        self.assertEqual(LW.review_settings(self.home, self.env)[0]["num_ctx"], 65536)
        self.assertEqual(LW.review_settings(self.home, dict(self.env, GLD_LLM="off")), (None, "GLD_LLM=off"))
        rc, out = self.cli("run", "--dry-run")
        self.assertEqual(rc, 0, "step 1 reads its settings as before (the review block is kept, not in its way)")

    def test_setup_review_steps_name_the_writer_seat(self):
        """1.5.8 R3: --steps sets review.steps (the writer seat test-cases only by name); a later setup without it keeps
        them; a step outside LOCAL_STEPS, or --steps without --review, is refused and writes nothing."""
        rc, out = self.cli("setup", "--review", "--no-smoke", "--base-url", self.srv.url,
                           "--steps", "review-tests, qa,test-cases")
        self.assertEqual(rc, 0, out)
        self.assertIn("seats: review-tests, qa, test-cases", out)
        cfg, _ = T.read_config(self.home)
        self.assertEqual(cfg["review"]["steps"], ["review-tests", "qa", "test-cases"])
        with open(T.config_path(self.home)) as f:
            S.validate(json.load(f), "llm-config")
        rc, out = self.cli("setup", "--review", "--no-smoke", "--base-url", self.srv.url)
        self.assertEqual(rc, 0, out)
        self.assertEqual(T.read_config(self.home)[0]["review"]["steps"], ["review-tests", "qa", "test-cases"])
        before = self.raw()
        for argv in (("--review", "--no-smoke", "--steps", "analyze"), ("--review", "--no-smoke", "--steps", "qa,qa"),
                     ("--review", "--no-smoke", "--steps", ","), ("--steps", "test-cases")):
            with self.subTest(argv=argv):
                rc, out = self.cli("setup", *argv, "--base-url", self.srv.url)
                self.assertEqual(rc, LW.EXIT_REFUSED, out)
                self.assertEqual(self.raw(), before)

    def test_refused_writes_nothing(self):
        cases = [("no num_ctx", {"parameters": "temperature 1"}, (), "sets no num_ctx"),
                 ("too large", {"parameters": "num_ctx 131072"}, (), "outside 32768..98304"),
                 ("too small", {"parameters": "num_ctx 16384"}, (), "outside"),
                 ("another host", None, ("--base-url", "http://10.0.0.9:11434"), "loopback"),
                 ("absent model", None, ("--model", "absent:1"), "no-model")]
        for why, show, argv, said in cases:
            with self.subTest(why=why):
                before = self.raw()
                if show is not None:
                    self.srv.shows[REVIEW_MODEL] = show
                rc, out = self.cli("setup", "--review", "--no-smoke", *(argv or ("--base-url", self.srv.url)))
                self.assertEqual(rc, LW.EXIT_REFUSED, out)
                self.assertIn(said, out)
                self.assertEqual(self.raw(), before)
        rc, out = self.cli("setup", "--review", env=dict(self.env, GLD_LLM="off"))
        self.assertEqual(rc, LW.EXIT_REFUSED, out)

    def test_the_smoke_is_recorded_and_a_failed_one_refuses(self):
        seen = []

        def smoke(home, environ, review, client):
            seen.append(dict(review))
            return {"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.352", "model_digest": "e" * 64,
                    "end": "completed", "code": None, "duration_s": 61.0, "turns": 3, "prompt_tokens_max": 14000,
                    "output_tokens_max": 900, "structured": True, "error": "dropped"}
        r = LW.setup_review(self.home, self.env, None, self.srv.url, W.NOW_EPOCH, smoke=smoke)
        self.assertEqual(seen[0]["num_ctx"], 65536, "the smoke runs with the window read from the server")
        self.assertTrue(r["smoke"]["ok"])
        self.assertNotIn("error", r["smoke"])
        self.assertIsNone(localprovider.smoke_stale(r, "2.1.352", "e" * 64))

        def bad(home, environ, review, client):
            return {"at": "2026-12-22T00:00:00Z", "ok": False, "cli_version": "2.1.352", "model_digest": "e" * 64,
                    "end": "error", "code": "context-overflow", "structured": False}
        with self.assertRaises(LW.Refused) as e:
            LW.setup_review(self.home, self.env, None, self.srv.url, W.NOW_EPOCH, smoke=bad)
        self.assertIn("context-overflow", str(e.exception))
        cfg, _ = T.read_config(self.home)
        self.assertFalse(cfg["review"]["smoke"]["ok"], "a failed smoke is written")
        self.assertIn("failed", localprovider.smoke_stale(cfg["review"], "2.1.352", "e" * 64))

    def test_setup_review_thinking(self):
        """1.5.8 R1: `--thinking off|on` sets review.thinking (without it the set value stays); without --review it is
        refused; the status line names thinking off and the smoke's count."""
        rc, out = self.cli("setup", "--review", "--no-smoke", "--thinking", "off", "--base-url", self.srv.url)
        self.assertEqual(rc, 0, out)
        self.assertIn("thinking off · size ratio 0.6\n", out)
        cfg, _ = T.read_config(self.home)
        self.assertEqual(cfg["review"]["thinking"], "off")
        with open(T.config_path(self.home)) as f:
            S.validate(json.load(f), "llm-config")
        rc, out = self.cli("setup", "--review", "--no-smoke", "--base-url", self.srv.url)
        self.assertEqual((rc, T.read_config(self.home)[0]["review"]["thinking"]), (0, "off"), "the set value stays")
        seen = []

        def smoke(home, environ, review, client):
            seen.append(review["thinking"])
            return {"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.352", "model_digest": "e" * 64,
                    "end": "completed", "code": None, "structured": True, "thinking": review["thinking"],
                    "thinking_tokens": 0, "thinking_blocks": 0, "thinking_chars": 0,
                    **({"thinking_means": "relay", "relay": {"requests": 2, "disabled": 2, "errors": 0}}
                       if review["thinking"] == "off" else {})}
        r = LW.setup_review(self.home, self.env, None, self.srv.url, W.NOW_EPOCH, smoke=smoke, thinking="on")
        self.assertEqual((seen, r["thinking"], r["smoke"]["thinking"]), (["on"], "on", "on"))
        r = LW.setup_review(self.home, self.env, None, self.srv.url, W.NOW_EPOCH, smoke=smoke, thinking="off")
        self.assertEqual((seen[-1], r["smoke"]["thinking_tokens"]), ("off", 0))
        self.assertIsNone(localprovider.smoke_stale(r, "2.1.352", "e" * 64))
        with open(T.config_path(self.home)) as f:
            S.validate(json.load(f), "llm-config")
        rep = LW.status_report(self.home, self.env, W.NOW_EPOCH, repos_doc={"data": {"repos": []}},
                               cli_version=lambda: "2.1.352")
        self.assertEqual(LW.format_review(rep["review"]),
                         f"review: on — model {REVIEW_MODEL} · num_ctx 65536 (server 65536) · thinking off · 7 seats · "
                         "smoke ok 2026-12-22T00:00:00Z (CLI 2.1.352) · smoke thinking off: 0 tokens, 0 blocks / 0 chars (relay)")
        before = self.raw()
        rc, out = self.cli("setup", "--thinking", "off", "--base-url", self.srv.url)
        self.assertEqual((rc, self.raw()), (LW.EXIT_REFUSED, before), out)
        rc, out = self.cli("setup", "--review", "--thinking", "low")
        self.assertEqual((rc, self.raw()), (LW.EXIT_USAGE, before), out)

    def test_setup_review_size_ratio(self):
        """1.5.8 R1: `--size-ratio R` (0.5–0.8) sets review.size_ratio; the set value stays without it; outside the
        range refused, nothing written; the status line names a ratio other than 0.6."""
        rc, out = self.cli("setup", "--review", "--no-smoke", "--size-ratio", "0.75", "--base-url", self.srv.url)
        self.assertEqual(rc, 0, out)
        self.assertIn("size ratio 0.75\n", out)
        self.assertEqual(T.read_config(self.home)[0]["review"]["size_ratio"], 0.75)
        with open(T.config_path(self.home)) as f:
            S.validate(json.load(f), "llm-config")
        rc, out = self.cli("setup", "--review", "--no-smoke", "--base-url", self.srv.url)
        self.assertEqual((rc, T.read_config(self.home)[0]["review"]["size_ratio"]), (0, 0.75))
        before = self.raw()
        for bad in ("0.4", "0.81", "1"):
            with self.subTest(bad=bad):
                rc, out = self.cli("setup", "--review", "--no-smoke", "--size-ratio", bad, "--base-url", self.srv.url)
                self.assertEqual((rc, self.raw()), (LW.EXIT_REFUSED, before), out)
                self.assertIn("size_ratio must be a number in 0.5..0.8", out)
        rc, out = self.cli("setup", "--size-ratio", "0.7", "--base-url", self.srv.url)
        self.assertEqual((rc, self.raw()), (LW.EXIT_REFUSED, before), out)
        rep = LW.status_report(self.home, self.env, W.NOW_EPOCH, repos_doc={"data": {"repos": []}},
                               cli_version=lambda: "2.1.352")
        self.assertIn(" · num_ctx 65536 (server 65536) · size ratio 0.75 · 7 seats · smoke none", LW.format_review(rep["review"]))

    def test_status_review_line(self):
        rep = LW.status_report(self.home, self.env, W.NOW_EPOCH, repos_doc={"data": {"repos": []}})
        self.assertIsNone(rep["review"])
        self.assertIn("review: not set (engine.py llm setup --review)", LW.format_status(rep))
        smoke = {"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.352", "model_digest": "e" * 64}
        LW.write_config(self.home, dict(self.cfg, review=dict(localprovider.default_review(), enabled=True,
                                                              num_ctx=65536, model_digest="e" * 64, smoke=smoke,
                                                              base_url=self.srv.url)))
        rep = LW.status_report(self.home, self.env, W.NOW_EPOCH, repos_doc={"data": {"repos": []}},
                               cli_version=lambda: "2.1.352")
        line = LW.format_review(rep["review"])
        self.assertEqual(line, f"review: on — model {REVIEW_MODEL} · num_ctx 65536 (server 65536) · 7 seats · smoke "
                               "ok 2026-12-22T00:00:00Z (CLI 2.1.352)")
        rep = LW.status_report(self.home, self.env, W.NOW_EPOCH, repos_doc={"data": {"repos": []}},
                               cli_version=lambda: "2.1.360")
        self.assertIn("smoke-stale: smoke with CLI 2.1.352, today 2.1.360", LW.format_review(rep["review"]))
        self.srv.shows[REVIEW_MODEL] = {"parameters": "num_ctx 32768"}
        rep = LW.status_report(self.home, self.env, W.NOW_EPOCH, repos_doc={"data": {"repos": []}},
                               cli_version=lambda: "2.1.352")
        self.assertIn("the server's num_ctx 32768 is not the set 65536", LW.format_review(rep["review"]))
        rep = LW.status_report(self.home, dict(self.env, GLD_LLM="off"), W.NOW_EPOCH, repos_doc={"data": {"repos": []}})
        self.assertIn("review: off (GLD_LLM=off)", LW.format_review(rep["review"]))
        self.assertEqual(self.srv.chats(), [])


class ReviewSmoke(World):
    """1.5.6 L2 A3: run_smoke — the fake claude in a disposable canary layout, provider local, under the heavy-run
    lock; the model unloaded at the end."""

    WORD = "gld-smoke-test"

    def setUp(self):
        super().setUp()
        self.srv.models.append({"name": REVIEW_MODEL, "model": REVIEW_MODEL, "digest": "e" * 64, "size": 1})
        self.review = dict(localprovider.default_review(), enabled=True, num_ctx=65536, model_digest="e" * 64,
                           base_url=self.srv.url)
        self.log = os.path.join(self.root, "claude-log")
        self.fake_home = os.path.join(self.root, "realhome")
        os.makedirs(os.path.join(self.fake_home, ".claude"))

    def scenario(self, write=True, verdict="pass", prompt=20000, thought=0, block=None, messages=False):
        out = LW.SMOKE_OUTPUT
        path = os.path.join(self.root, f"smoke-{write}-{verdict}-{prompt}-{thought}-{block}-{messages}.json")
        res = {"status": "done", "outputs": [out], "requests": [], "blocked_by": None, "discoveries": [], "note": "smoke",
               "verdict": verdict, "reviewed": [out], "checks": [{"id": LW.SMOKE_CHECK, "result": "pass", "note": "x"}],
               "findings": []}
        events = [{"type": "system", "subtype": "init", "session_id": "s", "tools": [], "model": "m"},
                  {"type": "assistant", "message": {"id": "a1", "content": [], "usage": {
                      "input_tokens": prompt, "output_tokens": 50}}},
                  {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "total_cost_usd": 0.2,
                   "usage": {}}]
        if thought:                                 # 1.5.8 R1: the CLI's running count while the model thinks
            events[1:1] = [{"type": "system", "subtype": "thinking_tokens", "estimated_tokens": thought // 2,
                            "estimated_tokens_delta": thought // 2},
                           {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": thought,
                            "estimated_tokens_delta": thought - thought // 2}]
        if block:                                   # 1.5.8 T: a thinking block of the model's own words
            events[1:1] = [{"type": "assistant", "message": {"id": "a0", "content": [
                {"type": "thinking", "thinking": block, "signature": ""}]}}]
        actions = [{"op": "write", "path": out, "content": self.WORD + "\n"}] if write else []
        if messages:                                # 1.5.8 T: the CLI's one request to its server
            actions.append({"at": "start", "op": "messages", "path": os.path.join(self.root, "messages-answer.txt")})
        with open(path, "w") as f:
            json.dump({"format": 1, "events": events, "init_from_argv": True, "structured_output": res,
                       "actions": actions}, f)
        return path

    def env_with(self, scn):
        self.log = os.path.join(self.root, f"claude-log-{len(os.listdir(self.root))}")    # one call per log
        env = fakes.fake_env(base=dict(self.env, HOME=self.fake_home,
                                       CLAUDE_CONFIG_DIR=os.path.join(self.fake_home, ".claude")),
                             claude_scenarios=[scn], claude_log=self.log)
        return env

    def smoke(self, scn, **kw):
        client = L.Client(self.srv.url, REVIEW_MODEL)
        return LW.run_smoke(self.home, self.env_with(scn), self.review, client, PLUGIN_ROOT, claude_bin=fakes.FAKE_CLAUDE,
                            word=self.WORD, **kw)

    def test_a_passing_smoke(self):
        rec = self.smoke(self.scenario())
        self.assertTrue(rec["ok"], rec)
        self.assertEqual((rec["end"], rec["code"], rec["turns"], rec["prompt_tokens_max"], rec["cli_version"]),
                         ("completed", None, 1, 20000, "2.1.323"))
        call = fakes.claude_calls(self.log)[0]
        argv, env = call["argv"], call["env"]
        self.assertEqual(argv[argv.index("--model") + 1], REVIEW_MODEL)
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertEqual(env["ANTHROPIC_BASE_URL"], self.srv.url)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], localprovider.config_dir(self.home))
        self.assertEqual(os.stat(localprovider.config_dir(self.home)).st_mode & 0o777, 0o700)
        self.assertEqual(self.srv.requests[-1], ("POST", "/api/chat", localprovider.unload_body(REVIEW_MODEL)))

    def test_failing_smokes(self):
        for why, scn, code in (("no write", self.scenario(write=False), "no-write"),
                               ("a block", self.scenario(verdict="block"), "schema"),
                               ("overflow", self.scenario(prompt=63000), "context-overflow")):
            with self.subTest(why=why):
                rec = self.smoke(scn)
                self.assertFalse(rec["ok"])
                self.assertEqual(rec["code"], code)

    def test_the_smoke_counts_thinking_and_fails_thinking_off_that_still_thinks(self):
        """1.5.8 R1: the smoke runs with review.thinking (off → the CLI's MAX_THINKING_TOKENS 0 in its env) and records
        the thinking tokens its stream counted; thinking off above LOCAL_REVIEW_THINKING_OFF_MAX fails. 1.5.8 T: off
        runs behind the relay — the (fake) CLI's request reaches the server with thinking disabled, the record has the
        relay's counts, `thinking_means` relay and the stream's thinking blocks; one thinking character fails it, and
        so does a session whose requests never went through the relay (nothing disabled)."""
        rec = self.smoke(self.scenario(thought=900, messages=True))
        self.assertTrue(rec["ok"], rec)
        self.assertEqual((rec["thinking"], rec["thinking_tokens"]), ("on", 900))
        call = fakes.claude_calls(self.log)[0]
        self.assertNotIn("MAX_THINKING_TOKENS", call["env"])
        self.assertEqual(call["env"]["ANTHROPIC_BASE_URL"], self.srv.url, "thinking on: no relay")
        self.assertNotIn("thinking_means", rec)
        self.assertNotIn("relay", rec)
        self.assertNotIn("thinking", self.messages()[-1])
        self.review = dict(self.review, thinking="off")
        rec = self.smoke(self.scenario(messages=True))
        self.assertTrue(rec["ok"], rec)
        self.assertEqual((rec["thinking"], rec["thinking_tokens"], rec["thinking_blocks"], rec["thinking_chars"],
                          rec["thinking_means"], rec["relay"]),
                         ("off", 0, 0, 0, "relay", {"requests": 1, "disabled": 1, "errors": 0}))
        env = fakes.claude_calls(self.log)[0]["env"]
        self.assertEqual(env["MAX_THINKING_TOKENS"], "0")
        self.assertNotEqual(env["ANTHROPIC_BASE_URL"], self.srv.url, "the CLI talks to the relay")
        self.assertEqual(self.messages()[-1]["thinking"], {"type": "disabled"})
        self.assertIsNone(localprovider.smoke_stale(dict(self.review, smoke=rec), rec["cli_version"],
                                                    rec["model_digest"]))
        self.assertTrue(self.smoke(self.scenario(thought=defaults.LOCAL_REVIEW_THINKING_OFF_MAX, messages=True))["ok"])
        for why, scn, n in (("tokens", self.scenario(thought=defaults.LOCAL_REVIEW_THINKING_OFF_MAX + 2, messages=True),
                             defaults.LOCAL_REVIEW_THINKING_OFF_MAX + 2),
                            ("a thinking block", self.scenario(block="I think", messages=True), 0),
                            ("no request through the relay", self.scenario(), 0)):
            with self.subTest(why=why):
                rec = self.smoke(scn)
                self.assertEqual((rec["ok"], rec["code"], rec["thinking_tokens"]), (False, "thinking-not-off", n))
        self.assertEqual(rec["relay"], {"requests": 0, "disabled": 0, "errors": 0})
        self.assertEqual(set(rec) - {"error"}, set(localprovider.SMOKE_KEYS))

    def test_the_smoke_asks_for_a_reckoning(self):
        """1.5.8 T: the R1 smoke (read a word, write it) gave a thinking model nothing to think about — 0 thinking with
        thinking on or off; the instruction now asks for a small reckoning first."""
        self.smoke(self.scenario())
        argv = fakes.claude_calls(self.log)[0]["argv"]
        self.assertIn(LW.SMOKE_RECKON, argv[argv.index("-p") + 1])

    def messages(self):
        return [b for m, p, b in self.srv.requests if m == "POST" and p.startswith("/v1/messages")]

    def test_the_heavy_lock_held_refuses_and_unloads_nothing(self):
        fd = LW.take(pathsmod.heavy_run_lock(self.home), self.home)
        try:
            with self.assertRaises(LW.Refused):
                self.smoke(self.scenario())
        finally:
            LW.let_go(fd)
        self.assertEqual(fakes.claude_calls(self.log), [])
        self.assertEqual(self.srv.requests, [])


if __name__ == "__main__":
    unittest.main()
