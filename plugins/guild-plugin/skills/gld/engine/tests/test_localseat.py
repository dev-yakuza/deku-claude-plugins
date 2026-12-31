"""1.5.11 R2: the local model's seat of an engine run (localseat, features.local-test-cases) — before the start (every
skip code, the switch off sends the server nothing), the lock and the server at the start, the verdict after it (every
fallback code), undoing its trace and setting its files aside, and what the records count. No model, no claude: a fake
Ollama and fake session results; the driver's own path is tests/test_e2e_local."""

import json
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, defaults, features, gitops, llmtasks, localprovider, localseat, paths as pathsmod, runner
from tests.c_world import ANALYSIS, ISSUE, PLUGIN_ROOT, SPECS
from tests.fake_ollama import FakeOllama
from tests.helpers.gitrepo import GitRepo

MODEL = "gld-review:latest"
DIGEST = "e" * 64
CLI = "2.1.323"
ON = {"format": 1, "features": {localseat.SWITCH: True}}
STEP = defaults.LOCAL_RUN_STEPS[0]
DOC = defaults.LOCAL_WRITER_OUTPUTS[STEP].replace("{issue}", str(ISSUE))
GOOD = f"# Test cases — #{ISSUE}\n\n## Quiz type row [AC #1]\n\n- C1 [AC #1]: the settings screen shows the row.\n"
BAD = f"# Test cases — #{ISSUE}\n\n## Something\n\n- C1: no criterion named.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gld-localseat-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "gld")
        os.makedirs(self.home)
        self.wt = os.path.join(self.tmp, "wt")
        os.makedirs(os.path.join(self.wt, SPECS))
        with open(os.path.join(self.wt, SPECS, "analysis.md"), "w", encoding="utf-8") as f:
            f.write(ANALYSIS)
        self.in_dir = os.path.join(self.tmp, "in")
        os.makedirs(self.in_dir)
        with open(os.path.join(self.in_dir, "leader-decision.md"), "w", encoding="utf-8") as f:
            f.write("# Leader decision\n")
        self.environ = {"HOME": self.tmp, "PATH": os.environ.get("PATH", "")}

    def server(self):
        srv = FakeOllama()
        srv.models.append({"name": MODEL, "model": MODEL, "digest": DIGEST, "size": 1})
        return srv

    def llm_json(self, base_url, **review):
        smoke = {"at": "2026-12-30T00:00:00Z", "ok": True, "cli_version": CLI, "model_digest": DIGEST}
        r = dict(localprovider.default_review(), enabled=True, model=MODEL, num_ctx=65536, model_digest=DIGEST,
                 smoke=smoke, steps=list(defaults.LOCAL_STEPS))
        r.update(review)
        with open(llmtasks.config_path(self.home), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "base_url": base_url, "review": r}, f)

    def plan(self, config=ON, steps=(), instruction="Write the test cases.", environ=None, step=STEP):
        return localseat.plan(config, step, ISSUE, environ or self.environ, self.home, CLI, instruction, "system",
                              self.in_dir, self.wt, [f"{SPECS}/analysis.md", os.path.join(self.in_dir, "x.md")],
                              list(steps))


class Switch(unittest.TestCase):
    def test_the_switch_is_the_last_known_one_and_off(self):
        names = list(features.KNOWN)
        self.assertEqual(names.index(localseat.SWITCH), names.index("worktree-cleanup") + 1)
        spec = features.KNOWN[localseat.SWITCH]
        self.assertIs(spec["default"], False)
        self.assertIs(spec["built"], True)
        self.assertNotIn("requires", spec)

    def test_the_seats_of_an_engine_run_are_data_and_writer_seats_only(self):
        self.assertTrue(defaults.LOCAL_RUN_STEPS)
        self.assertLessEqual(set(defaults.LOCAL_RUN_STEPS), set(defaults.LOCAL_WRITER_STEPS))
        self.assertFalse(set(defaults.LOCAL_RUN_STEPS) & set(defaults.LOCAL_REVIEW_STEPS),
                         "the review seats are not given to the local model in an engine run (their measurement)")
        with open(defaults.LOCAL_SEATS_FILE, encoding="utf-8") as f:
            self.assertEqual(tuple(json.load(f)["engine_run"]), defaults.LOCAL_RUN_STEPS)

    def test_the_numbers_have_their_reasons(self):
        self.assertEqual(defaults.LOCAL_RUN_LOCK_WAIT_S, 0, "never waits for the lock")
        lo, hi = defaults.LOCAL_RUN_NUM_CTX_RANGE
        self.assertTrue(lo <= 65536 <= hi < 98304, "the measured 64k in, the slow 96k out")
        self.assertTrue(12.2 * 60 < defaults.LOCAL_RUN_WALL_CLOCK_S < defaults.LOCAL_REVIEW_WALL_CLOCK_S)
        self.assertFalse(set(localseat.SKIP_CODES) & set(localseat.FALLBACK_CODES))


class Plan(Base):
    def test_off_or_not_a_seat_is_none_and_the_server_hears_nothing(self):
        with self.server() as srv:
            self.llm_json(srv.url)
            self.assertIsNone(self.plan(config={"format": 1}))
            self.assertIsNone(self.plan(config={"format": 1, "features": {localseat.SWITCH: False}}))
            self.assertIsNone(self.plan(step="review-tests"), "a review seat is never an engine run's local seat")
            self.assertEqual(srv.requests, [])

    def test_ready(self):
        with self.server() as srv:
            self.llm_json(srv.url)
            p = self.plan()
        self.assertIsNone(p.skip)
        self.assertEqual((p.model, p.digest, p.document()), (MODEL, DIGEST, DOC))
        self.assertEqual(p.estimate["num_ctx"], 65536)
        self.assertEqual(p.estimate["docs"], len(ANALYSIS.encode()), "the worktree's input document is counted")
        self.assertEqual(p.limits(), {"wall_clock_s": defaults.LOCAL_RUN_WALL_CLOCK_S,
                                      "no_output_s": defaults.LOCAL_REVIEW_NO_OUTPUT_S})
        self.assertEqual(p.local_input(), {"base_url": srv.url, "model": MODEL, "num_ctx": 65536, "thinking": "on",
                                           "model_digest": DIGEST})

    def test_a_lower_wall_clock_of_llm_json_wins(self):
        with self.server() as srv:
            self.llm_json(srv.url, wall_clock_s=300)
            self.assertEqual(self.plan().limits()["wall_clock_s"], 300)

    def skip(self, code, **kw):
        p = self.plan(**kw)
        self.assertIsNotNone(p)
        self.assertEqual(p.skip[0], code, p.skip)
        return p

    def test_every_reason_not_to_start(self):
        with self.server() as srv:
            self.skip(localseat.CODE_OFF, environ=dict(self.environ, GLD_LLM="off"))
            self.skip(localseat.CODE_CONFIG)                                       # no llm.json
            self.llm_json(srv.url, enabled=False)
            self.skip(localseat.CODE_CONFIG)
            self.llm_json(srv.url, steps=list(defaults.LOCAL_REVIEW_STEPS))
            self.skip(localseat.CODE_STEP)
            self.llm_json(srv.url, num_ctx=98304)
            self.assertIn("57344..73728", self.skip(localseat.CODE_NUM_CTX).skip[1])
            self.llm_json(srv.url, num_ctx=None)
            self.skip(localseat.CODE_NUM_CTX)
            self.llm_json(srv.url, smoke=None)
            self.skip(localseat.CODE_SMOKE)
            self.llm_json(srv.url, smoke={"at": "x", "ok": True, "cli_version": "2.0.0", "model_digest": DIGEST})
            self.skip(localseat.CODE_SMOKE)
            self.llm_json(srv.url)
            self.skip(localseat.CODE_STICKY, steps=[{"id": STEP, "local": {"fallbacks": 1}}])
            self.skip(localseat.CODE_ISSUE_CAP, steps=[{"id": "other", "local": {"seconds": 2700}}])
            p = self.skip(localseat.CODE_SIZE, instruction="x" * 200_000)
            self.assertGreater(p.estimate["tokens"], p.estimate["limit"])
            self.llm_json(srv.url, model="gld-other")
            self.skip(localseat.CODE_NO_MODEL)
            self.llm_json(srv.url, smoke={"at": "x", "ok": True, "cli_version": CLI, "model_digest": "f" * 64})
            self.skip(localseat.CODE_SMOKE)
            gets = [r for r in srv.requests if r[0] == "GET"]
            self.assertTrue(all(r[1] == "/api/tags" for r in gets), "only the model list is read before the start")
            self.assertFalse([r for r in srv.requests if r[0] == "POST"], "nothing is generated or loaded")

    def test_an_absent_server_is_a_skip_at_once(self):
        with self.server() as srv:
            url = srv.url
        self.llm_json(url)                                                         # the server is gone
        self.assertEqual(self.skip(localseat.CODE_SERVER).skip[0], localseat.CODE_SERVER)


class Hold(Base):
    def ready(self, srv, **review):
        self.llm_json(srv.url, **review)
        p = self.plan()
        self.assertIsNone(p.skip)
        return p

    def test_the_lock_is_held_for_the_session_and_the_model_unloaded_before_it_goes(self):
        with self.server() as srv:
            p = self.ready(srv)
            lock = pathsmod.heavy_run_lock(self.home)
            with localseat.hold(p, self.home, self.environ) as held:
                with self.assertRaises(runner.HeavyBusy):
                    with runner.HeavyQueue(lock).hold(wait_s=0):
                        pass
                self.assertEqual(held.local["base_url"], srv.url)
                self.assertIsNone(held.relay)
                self.assertTrue(held.config_dir.endswith("/llm/claude-config"))
                unloads = [b for m, path, b in srv.requests if path == "/api/chat"]
                self.assertEqual(unloads, [])
            self.assertEqual(held.unload, "ok")
            self.assertEqual([b for m, path, b in srv.requests if path == "/api/chat"],
                             [localprovider.unload_body(MODEL)])
            with runner.HeavyQueue(lock).hold(wait_s=0):                            # released
                pass

    def test_thinking_off_runs_behind_the_relay(self):
        with self.server() as srv:
            smoke = {"at": "x", "ok": True, "cli_version": CLI, "model_digest": DIGEST, "thinking": "off",
                     "thinking_means": localprovider.THINKING_MEANS}
            p = self.ready(srv, thinking="off", smoke=smoke)
            with localseat.hold(p, self.home, self.environ) as held:
                self.assertIsNotNone(held.relay)
                self.assertEqual(held.local["relay"], held.relay.url)

    def test_a_held_lock_is_claude_at_once(self):
        with self.server() as srv:
            p = self.ready(srv)
            with runner.HeavyQueue(pathsmod.heavy_run_lock(self.home)).hold(wait_s=0):
                with self.assertRaises(localseat.Skip) as c:
                    with localseat.hold(p, self.home, self.environ):
                        self.fail("no session under another holder's lock")
            self.assertEqual(c.exception.code, localseat.CODE_LOCK)
            self.assertFalse([r for r in srv.requests if r[1] in ("/api/ps", "/api/chat")])

    def test_another_loaded_model_is_busy_and_the_lock_goes(self):
        with self.server() as srv:
            p = self.ready(srv)
            srv.loaded = ["qwen4:35b-a3b-q4_K_M"]
            with self.assertRaises(localseat.Skip) as c:
                with localseat.hold(p, self.home, self.environ):
                    self.fail("not beside another model")
            self.assertEqual(c.exception.code, localseat.CODE_BUSY_MODEL)
            srv.loaded = [MODEL]                                                    # its own model loaded is fine
            with localseat.hold(p, self.home, self.environ):
                pass
        with runner.HeavyQueue(pathsmod.heavy_run_lock(self.home)).hold(wait_s=0):
            pass

    def test_the_model_is_unloaded_when_the_session_raises(self):
        with self.server() as srv:
            p = self.ready(srv)
            with self.assertRaises(RuntimeError):
                with localseat.hold(p, self.home, self.environ):
                    raise RuntimeError("boom")
            self.assertEqual(len([r for r in srv.requests if r[1] == "/api/chat"]), 1)


def sres(end=codes.SessionEnd.COMPLETED.value, structured=None, code=None, duration=42.0):
    return types.SimpleNamespace(end=end, structured=structured, duration_s=duration,
                                 local={"model": MODEL, "num_ctx": 65536, "turns": 3, "prompt_tokens_max": 30000,
                                        "output_tokens_max": 2000, "code": code})


DONE = {"status": "done", "outputs": [DOC], "requests": [], "blocked_by": None, "discoveries": [], "note": ""}


class Verdict(Base):
    def verdict(self, s):
        return localseat.verdict(s, self.wt, ISSUE, STEP, PLUGIN_ROOT, self.environ)

    def write(self, text):
        with open(os.path.join(self.wt, DOC), "w", encoding="utf-8") as f:
            f.write(text)

    def test_every_fallback_code(self):
        cases = [
            (sres(code=localprovider.CODE_OVERFLOW, structured=DONE), localseat.CODE_OVERFLOW),
            (sres(code=localprovider.CODE_RUNAWAY), localseat.CODE_RUNAWAY),
            (sres(end=codes.SessionEnd.WALL_CLOCK.value), localseat.CODE_TIMEOUT),
            (sres(end=codes.SessionEnd.NO_OUTPUT.value), localseat.CODE_NO_OUTPUT),
            (sres(end=codes.SessionEnd.ERROR.value), localseat.CODE_SESSION),
            (sres(end=codes.SessionEnd.BUDGET.value), localseat.CODE_SESSION),
            (sres(), localseat.CODE_NO_RESULT),
            (sres(structured=dict(DONE, status="blocked")), localseat.CODE_NOT_DONE),
            (sres(structured=DONE), localseat.CODE_NO_FILE),
        ]
        for s, want in cases:
            with self.subTest(want=want):
                self.assertEqual(self.verdict(s)[0], want)
        self.write("")
        self.assertEqual(self.verdict(sres(structured=DONE))[0], localseat.CODE_NO_FILE, "an empty file is none")

    def test_the_seat_s_check_decides_last(self):
        self.write(BAD)
        code, why, check = self.verdict(sres(structured=DONE))
        self.assertEqual((code, check["check"], check["result"]), (localseat.CODE_CHECK, "ac-coverage", "fail"))
        self.assertIn("ac-coverage fail", why)
        self.write(GOOD)
        code, why, check = self.verdict(sres(structured=DONE))
        self.assertEqual((code, why, check["result"]), (None, None, "pass"))


class Revert(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gld-localseat-rev-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = GitRepo.create(self.tmp, files={f"{SPECS}/analysis.md": ANALYSIS, "src/app.py": "x = 1\n"},
                                   with_remote=False)
        g = os.path.join(self.repo.path, ".git")
        self.ctx = gitops.GitContext(g, g, self.repo.path, self.repo.path, self.repo.head(), None, None,
                                     base_env=self.repo.env)

    def test_a_new_document_and_any_new_file_go(self):
        snap = localseat.snapshot(self.ctx, DOC)
        self.repo.write(DOC, BAD)
        self.repo.write(f"{SPECS}/notes.md", "scratch\n")
        gone, clean = localseat.revert(self.ctx, snap, DOC)
        self.assertTrue(clean)
        self.assertEqual(sorted(gone), sorted([f"{SPECS}/notes.md", DOC]))
        self.assertTrue(gitops.tree_state(self.ctx)["clean"])

    def test_a_committed_document_and_a_tracked_file_come_back(self):
        self.repo.write(DOC, GOOD)
        self.repo.commit("test cases")
        snap = localseat.snapshot(self.ctx, DOC)
        self.repo.write(DOC, BAD)
        self.repo.write("src/app.py", "x = 3\n")
        gone, clean = localseat.revert(self.ctx, snap, DOC)
        self.assertTrue(clean)
        with open(os.path.join(self.repo.path, DOC), encoding="utf-8") as f:
            self.assertEqual(f.read(), GOOD)
        with open(os.path.join(self.repo.path, "src/app.py"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "x = 1\n")

    def test_a_tree_dirty_before_stays_as_it_was(self):
        self.repo.write("scratch.txt", "the person's\n")
        snap = localseat.snapshot(self.ctx, DOC)
        self.repo.write(DOC, BAD)
        gone, clean = localseat.revert(self.ctx, snap, DOC)
        self.assertTrue(clean)
        self.assertEqual(gone, [DOC])
        self.assertTrue(os.path.isfile(os.path.join(self.repo.path, "scratch.txt")))


class Records(Base):
    def test_set_aside_moves_the_session_files_and_keeps_its_brief(self):
        adir = os.path.join(self.tmp, "attempt")
        os.makedirs(adir)
        for n in localseat.SET_ASIDE_FILES:
            with open(os.path.join(adir, n), "w", encoding="utf-8") as f:
                f.write(n)
        moved = localseat.set_aside(adir, {"session": {"provider": "local"}}, DONE)
        self.assertEqual(moved, list(localseat.SET_ASIDE_FILES) + ["brief.json", "result.json"])
        self.assertEqual(sorted(os.listdir(adir)), [defaults.LOCAL_RUN_DIR])
        with open(os.path.join(adir, defaults.LOCAL_RUN_DIR, "stream.jsonl"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "stream.jsonl")

    def test_count_and_the_issue_summary(self):
        p = localseat.Plan(STEP, ISSUE, review={"model": MODEL, "wall_clock_s": 1200, "no_output_s": 300},
                           digest=DIGEST, estimate={"bytes": 1, "tokens": 12001, "limit": 39321, "num_ctx": 65536,
                                                    "ratio": 0.6, "docs": 0})
        s = {"id": STEP}
        localseat.count(s, localseat.record(p, localseat.ANSWERED, sres=sres(duration=100.0)))
        localseat.count(s, localseat.record(p, localseat.FALLBACK, localseat.CODE_CHECK, "x", sres=sres(duration=50)))
        localseat.add_fallback_cost(s, 0.8)
        localseat.count(s, localseat.record(p, localseat.SKIPPED, localseat.CODE_LOCK, "held"))
        self.assertEqual(s["local"], {"tried": 2, "answered": 1, "fallbacks": 1, "skipped": 1,
                                      "fallback_codes": {localseat.CODE_CHECK: 1},
                                      "skip_codes": {localseat.CODE_LOCK: 1}, "seconds": 150.0, "fallback_usd": 0.8})
        got = localprovider.seat_summary([s, {"id": "design"}])
        self.assertEqual(got["fallbacks"], 1)
        self.assertEqual(got["steps"], [STEP])
        self.assertIsNone(localprovider.seat_summary([{"id": "design"}]), "never tried: nothing (the line of before)")
        self.assertIn("answered 1", localprovider.seat_text(got))
        self.assertIn("check-failed 1", localprovider.seat_text(got))

    def test_the_record_and_the_log_data_hold_no_text_but_the_why(self):
        p = localseat.Plan(STEP, ISSUE, review={"model": MODEL, "wall_clock_s": 1200, "no_output_s": 300},
                           digest=DIGEST, estimate=None)
        rec = localseat.record(p, localseat.FALLBACK, localseat.CODE_TIMEOUT, "t" * 999, sres=sres())
        self.assertEqual(len(rec["why"]), localseat.WHY_MAX)
        self.assertEqual(rec["limits"], {"wall_clock_s": defaults.LOCAL_RUN_WALL_CLOCK_S, "no_output_s": 300})
        self.assertEqual(localseat.log_data(rec), {"seat": STEP, "result": "fallback", "code": "timeout",
                                                   "duration_s": 42.0})


if __name__ == "__main__":
    unittest.main()


class DriverSeat(Base):
    """driver._local_seat itself (the review of 1.5.11 R2): every way out of a started local session leaves the
    attempt folder, the worktree and the brief to the Claude session — an error after the start is a fallback
    (`local-error`), never an engine error; an interrupt puts the Claude brief back and goes up; an absent server or a
    held lock never starts it. `run` / `role_input` are the driver's own injected functions, faked here."""

    CLAUDE = {"model": "sonnet", "effort": "medium", "wall_clock_s": 3600, "no_output_s": 600, "resume": None}

    def setUp(self):
        super().setUp()
        self.repo = GitRepo.create(self.tmp, files={f"{SPECS}/analysis.md": ANALYSIS}, with_remote=False)
        g = os.path.join(self.repo.path, ".git")
        ctx = gitops.GitContext(g, g, self.repo.path, self.repo.path, self.repo.head(), None, None,
                                base_env=self.repo.env)
        self.logs, self.briefs, self.calls = [], [], []
        self.env = types.SimpleNamespace(ctx=ctx, config=types.SimpleNamespace(raw=ON), issue=ISSUE,
                                         environ=self.environ, paths=pathsmod.EnginePaths(self.home, "acme/app", ISSUE),
                                         state={"steps": []},
                                         log=lambda event, **kw: self.logs.append(dict(kw, event=event)))
        self.adir = self.env.paths.attempt_dir(STEP, 1)
        os.makedirs(self.adir)
        self.s = {"id": STEP, "status": "running", "latest_attempt": 1}

    def seat(self, run):
        from gxengine import driver
        brief = {"instruction": "Write the test cases.", "session": dict(self.CLAUDE)}

        def write_brief(paths, step, attempt, b):
            self.briefs.append(json.loads(json.dumps(b["session"])))

        def counted(inp, lim=None):
            self.calls.append((inp, lim))
            return run(inp, lim)
        with mock.patch.object(driver.store, "write_brief", write_brief):
            return driver._local_seat(self.env, types.SimpleNamespace(id=STEP), 1, brief, {"plugin_root": PLUGIN_ROOT},
                                      lambda resume, **over: over, counted, self.s, CLI,
                                      {"in_dir": self.in_dir, "inputs": [f"{SPECS}/analysis.md"]}, "system")

    def session_files(self):
        for n in localseat.SET_ASIDE_FILES:
            with open(os.path.join(self.adir, n), "w", encoding="utf-8") as f:
                f.write(n)

    def write_doc(self, text):
        self.repo.write(DOC, text)

    def lock_is_free(self):
        with runner.HeavyQueue(pathsmod.heavy_run_lock(self.home)).hold(wait_s=0):
            pass

    def test_an_error_after_the_start_is_a_fallback_with_the_folder_and_tree_cleared(self):
        def run(inp, lim):
            self.assertEqual((inp["provider"], inp["model"], inp["effort"]), ("local", MODEL, "low"))
            self.session_files()
            self.write_doc(BAD)
            raise OSError(24, "Too many open files")
        with self.server() as srv:
            self.llm_json(srv.url, steps=[STEP])
            got, rec = self.seat(run)
            unloads = [b for m, path, b in srv.requests if path == "/api/chat"]
        self.assertIsNone(got)
        self.assertEqual((rec["result"], rec["code"]), (localseat.FALLBACK, localseat.CODE_LOCAL_ERROR))
        self.assertEqual(sorted(os.listdir(self.adir)), [defaults.LOCAL_RUN_DIR], "the Claude session's folder")
        self.assertFalse(os.path.exists(os.path.join(self.repo.path, DOC)), "its document undone")
        self.assertEqual(rec["reverted"], [DOC])
        self.assertEqual(self.briefs[-1], self.CLAUDE)
        self.assertEqual((self.s["local"]["fallbacks"], self.s["local"]["fallback_codes"]),
                         (1, {localseat.CODE_LOCAL_ERROR: 1}))
        self.assertEqual([l["event"] for l in self.logs], [codes.LogEvent.LOCAL_FALLBACK.value])
        self.assertEqual(unloads, [localprovider.unload_body(MODEL)])
        self.lock_is_free()

    def test_a_refused_session_is_a_fallback(self):
        from gxengine import render

        def run(inp, lim):
            raise render.RenderError("a local session must be effort low")
        with self.server() as srv:
            self.llm_json(srv.url, steps=[STEP])
            got, rec = self.seat(run)
        self.assertEqual((got, rec["code"]), (None, localseat.CODE_REFUSED))
        self.assertEqual(self.briefs[-1], self.CLAUDE)
        self.lock_is_free()

    def test_an_interrupt_puts_the_claude_brief_back_and_goes_up(self):
        def run(inp, lim):
            self.session_files()
            raise KeyboardInterrupt
        with self.server() as srv:
            self.llm_json(srv.url, steps=[STEP])
            with self.assertRaises(KeyboardInterrupt):
                self.seat(run)
            unloads = [b for m, path, b in srv.requests if path == "/api/chat"]
        self.assertEqual(self.briefs[-1], self.CLAUDE)
        self.assertEqual(unloads, [localprovider.unload_body(MODEL)])
        self.lock_is_free()

    def test_an_absent_server_or_a_held_lock_never_starts_it(self):
        def run(inp, lim):
            self.fail("no local session")
        with self.server() as srv:
            url = srv.url
        self.llm_json(url, steps=[STEP])                    # the server is gone: Claude at once, nothing written
        got, rec = self.seat(run)
        self.assertEqual((got, rec["result"], rec["code"]), (None, localseat.SKIPPED, localseat.CODE_SERVER))
        self.assertEqual(self.briefs, [])
        with self.server() as srv:
            self.llm_json(srv.url, steps=[STEP])
            with runner.HeavyQueue(pathsmod.heavy_run_lock(self.home)).hold(wait_s=0):
                got, rec = self.seat(run)
        self.assertEqual((got, rec["code"]), (None, localseat.CODE_LOCK))
        self.assertEqual(self.briefs, [], "the brief is written only once the lock is held")
        self.assertEqual(self.s["local"]["skip_codes"], {localseat.CODE_SERVER: 1, localseat.CODE_LOCK: 1})
        self.assertEqual(self.calls, [])

    def test_the_answer_is_the_attempt_s(self):
        def run(inp, lim):
            self.assertEqual(lim, {"wall_clock_s": defaults.LOCAL_RUN_WALL_CLOCK_S, "no_output_s": 300})
            self.session_files()
            self.write_doc(GOOD)
            return sres(structured=DONE)
        with self.server() as srv:
            self.llm_json(srv.url, steps=[STEP])
            got, rec = self.seat(run)
        self.assertIsNotNone(got)
        self.assertEqual((rec["result"], rec["check"]["result"]), (localseat.ANSWERED, "pass"))
        self.assertEqual(self.briefs[-1]["provider"], "local")
        self.assertEqual(sorted(os.listdir(self.adir)), sorted(localseat.SET_ASIDE_FILES), "its files stay")
        self.lock_is_free()


class Replan(unittest.TestCase):
    def test_a_replan_keeps_the_seat_s_counters(self):
        """The review of 1.5.11 R2: statemachine.replace_template_steps keeps `local` of an id the new template has
        too — the sticky rule and the Issue's local time are the Issue's."""
        from gxengine import statemachine
        lo = {"tried": 1, "answered": 0, "fallbacks": 1, "skipped": 0, "fallback_codes": {"check-failed": 1},
              "skip_codes": {}, "seconds": 300.0, "fallback_usd": 1.0}
        state = {"revision": 1, "steps": [{"id": "analyze", "status": "done", "latest_attempt": 1},
                                          {"id": STEP, "status": "done", "latest_attempt": 1, "local": lo},
                                          {"id": "implement", "status": "pending", "latest_attempt": None}]}
        statemachine.replace_template_steps(state, 1, [STEP, "review-tests"], 2)
        self.assertEqual(state["steps"][1], {"id": STEP, "status": "pending", "latest_attempt": 1, "local": lo})
        self.assertNotIn("local", state["steps"][2])
