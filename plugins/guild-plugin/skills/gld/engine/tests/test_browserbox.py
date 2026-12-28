"""1.4.2: the Chromium the engine starts for an `e2e` run (browserbox, runner._browser, render.browser_profile) — the REAL
srt and the real seatbelt boundary, a FAKE playwright-core in the engine home (its "browser" is a small server and a
detached child process, as Playwright's Chromium is). No Chromium, no network, no LLM.

The boundary of the real browser was measured (24-redesign/v142/e2e-browser-design.md, ops/v142-e2e-report.md).
"""

import contextlib
import copy
import json
import os
import platform
import shutil
import signal
import subprocess
import time
import types
import unittest
from unittest import mock

from gxengine import basecheck, browserbox, driver, instructions, render, repoconfig, runner
from tests import test_basecheck as TB
from tests import test_runner as TR

VERSION = "1.59.1"
EXCEPTIONS = {"allow_local_binding": True, "browser": "playwright-chromium@" + VERSION}
FAKE_CORE = r"""
const net = require('net');
const { spawn } = require('child_process');
const { EventEmitter } = require('events');
exports.chromium = { async launchServer(options) {
  process.stderr.write('OPTIONS ' + JSON.stringify(options) + '\nENV ' + Object.keys(process.env).sort().join(',') + '\n');
  if (process.env.HOME.endsWith('/no-browser')) throw new Error("Executable doesn't exist at /x/headless_shell");
  const child = spawn('/bin/sleep', ['300'], { detached: true, stdio: 'ignore' });
  const server = net.createServer((c) => c.end('hello from the browser\n'));
  await new Promise((r) => server.listen(options.port, options.host, r));
  const out = new EventEmitter();
  out.wsEndpoint = () => `ws://127.0.0.1:${server.address().port}/secret`;
  out.process = () => child;
  out.close = async () => { child.kill('SIGKILL'); out.emit('close'); };
  child.on('exit', () => out.emit('close'));
  process.stderr.write('PID ' + child.pid + '\n');
  return out;
} };
"""
ASK = ("node -e 'const n=require(\"net\");const u=new URL(process.env.PW_TEST_CONNECT_WS_ENDPOINT);"
       "n.connect(Number(u.port),u.hostname).on(\"data\",d=>process.stdout.write(\"GOT \"+d)).on(\"error\",e=>{"
       "console.log(\"NO \"+e.code);process.exit(7)})'")
WS = "echo \"WS=${PW_TEST_CONNECT_WS_ENDPOINT:-none}\"; "
COMMANDS = {
    "e2e": {"cmd": WS + ASK, "collects": ["e2e/**"]},
    "test": {"cmd": WS + "true"},
    "repro-red": {"plugin": "repro-red"},
}


def config(**over):
    raw = {"format": 1, "commands": copy.deepcopy(COMMANDS), "sandbox_exceptions": dict(EXCEPTIONS)}
    raw.update(over)
    return raw


def install(engine_home, version=VERSION, name="playwright-core", folder=VERSION):
    core = os.path.join(engine_home, "playwright", folder, "node_modules", "playwright-core")
    os.makedirs(core)
    with open(core + "/package.json", "w", encoding="utf-8") as f:
        json.dump({"name": name, "version": version, "main": "index.js"}, f)
    with open(core + "/index.js", "w", encoding="utf-8") as f:
        f.write(FAKE_CORE)
    return core


def gone(pid, within=30.0):          # 1.5.6 B: a bound, not a race (a killed process is reaped later under load)
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@unittest.skipUnless(platform.system() == "Darwin", "seatbelt (the browser's boundary) is macOS's")
class Runs(TR.Base):
    def setUp(self):
        super().setUp()
        install(self.eng)
        self.procedure = TR.procedure.Procedure({
            "format": 1, "issue": TR.ISSUE, "revision": 1, "origin": {"template": "t", "version": "1", "start": "1"},
            "steps": [{"id": n, "run": n} for n in COMMANDS if n != "repro-red"]})

    def go(self, name="e2e", raw=None, **kw):
        return self.run_step(name, config=repoconfig.RepoConfig(raw or config()), **kw)

    def pids(self, name="e2e"):
        out = []
        for f in sorted(os.listdir(self.attempt_dir(name))):
            if f.startswith("browser-") and f.endswith(".log"):
                out += [int(x.split()[1]) for x in self.log(name, f).splitlines() if x.startswith("PID ")]
        return out

    def assert_clean(self, name="e2e", servers=1):
        pids = self.pids(name)
        self.assertEqual(len(pids), servers)
        for pid in pids:
            self.assertTrue(gone(pid), f"the browser's process {pid} outlived the run")
        tmp = os.path.dirname(self.paths(name)["run_tmp"])
        self.assertEqual([x for x in os.listdir(tmp) if x.startswith("browser-")], [], "its temp folder is removed")

    def test_the_command_reaches_the_browser_and_it_ends_with_the_run(self):
        r = self.go()
        self.assertEqual(r.outcome["status"], "done", self.log("e2e"))
        self.assertIn("GOT hello from the browser", self.log("e2e"))
        self.assertRegex(self.log("e2e"), r"WS=ws://127\.0\.0\.1:\d+/secret")
        self.assert_clean()

    def test_the_run_keeps_its_boundary_and_the_browser_gets_a_narrower_one(self):
        self.go()
        with open(self.attempt_dir("e2e") + "/srt.json", encoding="utf-8") as f:
            run = json.load(f)
        with open(self.attempt_dir("e2e") + "/browser-main.json", encoding="utf-8") as f:
            box = json.load(f)
        with mock.patch.object(runner.browserbox, "serve", side_effect=AssertionError("no browser")):
            self.go("test")
        with open(self.attempt_dir("test") + "/srt.json", encoding="utf-8") as f:
            plain = json.load(f)
        swap = lambda o: json.dumps(o).replace("/e2e-1", "/test-1")
        self.assertEqual(swap(run), swap(plain), "an e2e run's srt settings are every run's")
        self.assertEqual(len(box["filesystem"]["allowWrite"]), 1)
        self.assertRegex(box["filesystem"]["allowWrite"][0], r"/browser-[0-9a-f]{12}/tmp$")
        self.assertEqual(box["network"], {"allowedDomains": [], "deniedDomains": [], "allowLocalBinding": True})
        self.assertEqual(box["filesystem"]["denyRead"], run["filesystem"]["denyRead"])
        self.assertEqual(box["filesystem"]["denyWrite"], run["filesystem"]["denyWrite"])

    def test_only_the_e2e_command_gets_one_and_only_when_approved(self):
        self.go("test")
        self.assertIn("WS=none", self.log("test"))
        raw = config(sandbox_exceptions={"allow_local_binding": True})
        raw["commands"]["e2e"]["cmd"] = WS + "true"
        self.base_env["PW_TEST_CONNECT_WS_ENDPOINT"] = "ws://inherited"
        self.go("e2e", raw)
        self.assertIn("WS=none", self.log("e2e"), "an inherited endpoint never reaches a run")
        self.assertEqual(self.pids(), [])

    def test_a_red_run_its_rerun_and_the_base_each_get_their_own(self):
        raw = config()
        raw["commands"]["e2e"]["cmd"] = WS + "test ! -f marker.txt"
        r = self.go(raw=raw)
        self.assertEqual((r.run["exit_code"], r.run["rerun"]["exit_code"], r.run["base_run"]["exit_code"]), (1, 1, 0))
        seen = {self.log("e2e", f).split("WS=")[1].split()[0] for f in ("run.log", "run-rerun.log", "run-base.log")}
        self.assertEqual(len(seen), 3, "never a browser of the run before")
        self.assert_clean(servers=3)

    def test_a_timeout_ends_it_too(self):
        raw = config()
        raw["commands"]["e2e"]["cmd"] = "[ -f marker.txt ] || exit 0; sleep 30.142"
        cfg = repoconfig.RepoConfig(raw)
        # 1.5.9: TR.SHORT_S, not 2 s — the limit is the base run's too, and its quick path (srt start + `exit 0`) took
        # 1.8-2.1 s at load 40-77: a timed-out base is run again and a fourth browser starts (1.5.9 run_all-1, 4 != 3)
        cfg.command = lambda name: dict(repoconfig.RepoConfig(raw).command(name), timeout_s=TR.SHORT_S)
        r = self.run_step("e2e", config=cfg)
        self.assertTrue(r.run["timed_out"])
        self.assertTrue(r.run["rerun"]["timed_out"])
        self.assertEqual((r.run["base_run"]["exit_code"], r.run["base_rerun"]), (0, None), "the base is green once")
        self.assert_clean(servers=3)

    def test_a_server_that_ignores_its_stdin_is_killed_with_its_browser(self):
        core = browserbox.core_dir(self.eng, VERSION)
        with open(core + "/index.js", "a", encoding="utf-8") as f:
            f.write("const real = exports.chromium.launchServer;\n"
                    "exports.chromium.launchServer = async (o) => { const s = await real(o); s.close = () => new Promise(() => {});"
                    " process.on('SIGTERM', () => {}); return s; };\n")
        with mock.patch.object(browserbox, "STOP_GRACE_S", 0.3), mock.patch.object(runner, "KILL_GRACE_S", 0.3):
            self.assertEqual(self.go().outcome["status"], "done")
        self.assert_clean()

    def test_the_server_ends_by_itself_when_the_engine_is_gone(self):
        """The engine's death closes the server's stdin — no signal is sent here."""
        with mock.patch.object(runner, "kill_group", side_effect=lambda proc: proc.wait(timeout=0.1)), \
                mock.patch.object(browserbox.os, "killpg"):
            inp = runner._run_input(config(), "e2e", 1, TR.ISSUE, self.paths("e2e"), "true", 60)
            os.makedirs(self.attempt_dir("e2e"))
            os.makedirs(self.srt_tmp)
            with runner._browser(VERSION, inp, self.attempt_dir("e2e"), self.base_env, self.base_env["PATH"], TR.SRT, "x"):
                pass
        self.assert_clean()

    def test_a_browser_that_dies_is_no_verdict(self):
        raw = config()
        raw["commands"]["e2e"]["cmd"] = "touch \"$TMPDIR/up\"; exit 1"
        real, servers = runner._spawn_group, []

        def spawn(argv, *a, **kw):
            if servers[0].poll() is None:        # once: srt started again (_spawn_srt, under load) finds it gone
                with open(self.box_log(), encoding="utf-8") as f:
                    pid = int(f.read().split("PID ")[1].split()[0])
                os.kill(pid, signal.SIGKILL)
                # 1.5.9: a bound, not a race — the server ends with its browser before the command starts (was:
                # `sleep 1.5` in the command, and the server's exit had to fit in it)
                servers[0].wait(timeout=30)
            return real(argv, *a, **kw)
        inp = runner._run_input(raw, "e2e", 1, TR.ISSUE, self.paths("e2e"), raw["commands"]["e2e"]["cmd"], 60)
        browser = browserbox.Browser
        with mock.patch.object(runner, "_spawn_group", spawn), \
                mock.patch.object(browserbox, "Browser", lambda ws, proc: servers.append(proc) or browser(ws, proc)):
            r = runner.run_named(inp, self.attempt_dir("e2e"), self.base_env, TR.SRT, 60, browser=VERSION)
        self.assertEqual(r.exit_code, 1)
        self.assertIn(runner.BROWSER_LOST, self.log("e2e"))
        self.assertIn(runner.BROWSER_LOST, runner._env_failed(r, {"command": "x"}))

    def test_a_browser_that_ends_as_the_command_ends_is_no_verdict_either(self):
        """1.5.9 L: the browser ends by itself just before the command does, and its server says so only later (real
        Playwright 1.59 says 'close' on the browser process's 'close', after every holder of its stdio ended — later than
        its 'exit'; here 'close' never comes by itself, and close() waits for it as Playwright's does — past the
        engine's STOP_GRACE_S, after which the server is killed and could not say exit 4 any more) — the engine looks again once the server has ended (its exit 4), not only right after the
        command."""
        core = browserbox.core_dir(self.eng, VERSION)
        with open(core + "/index.js", "a", encoding="utf-8") as f:
            f.write("const real = exports.chromium.launchServer;\n"
                    "exports.chromium.launchServer = async (o) => { const s = await real(o); const c = s.process();"
                    " c.removeAllListeners('exit'); c.on('exit', () => process.stderr.write('BROWSER EXITED\\n'));"
                    " s.close = () => new Promise(() => {}); return s; };\n")
        raw = config()
        raw["commands"]["e2e"]["cmd"] = "exit 1"
        real, killed = runner._spawn_group, []

        def spawn(argv, *a, **kw):
            if not killed:                       # once: srt started again (_spawn_srt) finds it gone
                with open(self.box_log(), encoding="utf-8") as f:
                    pid = int(f.read().split("PID ")[1].split()[0])
                os.kill(pid, signal.SIGKILL)
                killed.append(pid)
                end = time.monotonic() + 30      # a bound, not a race: the server has seen its browser end
                while "BROWSER EXITED" not in self.said():
                    self.assertLess(time.monotonic(), end, "the server never saw its browser end")
                    time.sleep(0.05)
            return real(argv, *a, **kw)
        inp = runner._run_input(raw, "e2e", 1, TR.ISSUE, self.paths("e2e"), raw["commands"]["e2e"]["cmd"], 60)
        with mock.patch.object(runner, "_spawn_group", spawn):
            r = runner.run_named(inp, self.attempt_dir("e2e"), self.base_env, TR.SRT, 60, browser=VERSION)
        self.assertEqual(r.exit_code, 1)
        self.assertIn(runner.BROWSER_LOST, self.log("e2e"))
        self.assertIn(runner.BROWSER_LOST, runner._env_failed(r, {"command": "x"}))
        self.assert_clean()

    def test_a_browser_that_lives_to_the_end_is_not_lost(self):
        """1.5.9 L: the engine's own end of the server (stdin closed, exit 0) is never read as the browser's death."""
        raw = config()
        raw["commands"]["e2e"]["cmd"] = "exit 1"
        inp = runner._run_input(raw, "e2e", 1, TR.ISSUE, self.paths("e2e"), raw["commands"]["e2e"]["cmd"], 60)
        r = runner.run_named(inp, self.attempt_dir("e2e"), self.base_env, TR.SRT, 60, browser=VERSION)
        self.assertEqual(r.exit_code, 1)
        self.assertNotIn(runner.BROWSER_LOST, self.log("e2e"))
        self.assert_clean()

    def said(self):
        with open(self.box_log(), encoding="utf-8") as f:
            return f.read()

    def box_log(self):
        parent = os.path.dirname(self.paths("e2e")["run_tmp"])
        return os.path.join(parent, next(x for x in os.listdir(parent) if x.startswith("browser-")), "server.log")

    def test_the_server_gets_no_credential_and_no_repository_variable(self):
        self.base_env.update(NODE_OPTIONS="--no-warnings", PLAYWRIGHT_BROWSERS_PATH="/person/browsers")
        self.go(raw=config(cache_env={"PLAYWRIGHT_BROWSERS_PATH": "{cache}/browsers"}, run_env={"PWDEBUG": "1"}))
        env = next(x for x in self.log("e2e", "browser-main.log").splitlines() if x.startswith("ENV ")).split()[1].split(",")
        self.assertIn("PLAYWRIGHT_BROWSERS_PATH", env)
        self.assertEqual({"GH_TOKEN", "NODE_OPTIONS", "PWDEBUG", "CLAUDE_CONFIG_DIR"} & set(env), set())

    def test_the_browsers_folder_is_the_persons_not_the_role_writable_cache(self):
        self.base_env["PLAYWRIGHT_BROWSERS_PATH"] = "/person/browsers"
        seen = {}
        with mock.patch.object(browserbox, "serve", side_effect=lambda v, **kw: seen.update(kw) or self.fail_start()):
            with self.assertRaises(runner.RunnerError):
                self.go(raw=config(cache_env={"PLAYWRIGHT_BROWSERS_PATH": "{cache}/browsers"}))
        self.assertEqual(seen["env"]["PLAYWRIGHT_BROWSERS_PATH"], "/person/browsers")

    def fail_start(self):
        raise browserbox.BrowserError("no")

    def test_an_open_boundary_starts_no_browser(self):
        """The server's own probes, against profiles that allow what they must not."""
        for hole, said in (('(allow file-read* (subpath "/"))', "reading the engine records: allowed"),
                           ("(allow file-write*)", "writing outside the browser temp folder: allowed"),
                           ("(allow network*)", "network outside this machine: ")):
            with self.subTest(hole=hole):
                shutil.rmtree(self.attempt_dir("e2e"), True)
                shutil.rmtree(self.paths("e2e")["run_tmp"], True)
                real = render.browser_profile
                with mock.patch.object(render, "browser_profile", lambda w: real(w) + hole + "\n"):
                    with self.assertRaisesRegex(runner.RunnerError, "the browser boundary is open — " + said):
                        self.go()
                self.assert_clean(servers=0)

    def test_a_browser_that_does_not_start_says_why(self):
        home = self.root + "/no-browser"
        os.rename(self.home, home)
        self.home, self.base_env["HOME"] = home, home
        with self.assertRaisesRegex(runner.RunnerError, r"Executable doesn't exist at \S+ — run: npm install "):
            self.go()
        self.assert_clean(servers=0)

    def test_a_missing_install_names_the_command(self):
        shutil.rmtree(self.eng + "/playwright")
        with self.assertRaisesRegex(runner.RunnerError, r"npm install --prefix \S+/playwright/1\.59\.1 --ignore-scripts "
                                                        r"playwright-core@1\.59\.1 && node \S+/cli\.js install"):
            self.go()


@unittest.skipUnless(platform.system() == "Darwin", "macOS only")
class Problem(TR.Base):
    def problem(self, raw=None, environ=None):
        return runner.browser_problem(repoconfig.RepoConfig(raw or config()), self.eng, TR.SRT, environ or self.base_env)

    def test_ready_or_why_not(self):
        self.assertIn("is not installed for the engine", self.problem())
        self.assertIsNone(self.problem(config(sandbox_exceptions={})), "not approved: nothing is asked")
        no_e2e = config()
        del no_e2e["commands"]["e2e"]
        self.assertIsNone(self.problem(no_e2e))
        install(self.eng)
        self.assertIsNone(self.problem())
        self.assertIn("needs `node`", self.problem(environ={"PATH": "/nonexistent"}))
        with mock.patch.object(browserbox.platform, "system", return_value="Linux"):
            self.assertIn("macOS only", self.problem())

    def test_another_package_another_version_or_a_link_is_no_install(self):
        install(self.eng, version="1.52.0")
        self.assertIn("holds playwright-core 1.52.0", self.problem())
        shutil.rmtree(self.eng + "/playwright")
        install(self.eng, name="evil")
        self.assertIn("holds evil 1.59.1", self.problem())
        shutil.rmtree(self.eng + "/playwright")
        real = install(self.root + "/elsewhere")
        os.makedirs(os.path.dirname(browserbox.core_dir(self.eng, VERSION)))
        os.symlink(real, browserbox.core_dir(self.eng, VERSION))
        self.assertIn("passes through a link", self.problem())

    def test_an_issue_is_refused_at_its_start(self):
        env = types.SimpleNamespace(
            config=repoconfig.RepoConfig(config()), environ=self.base_env, paths=types.SimpleNamespace(engine_home=self.eng),
            units=types.SimpleNamespace(srt_bin=lambda paths, environ: TR.SRT))
        with self.assertRaisesRegex(driver.Refused, "is not installed for the engine"):
            driver._browser_ready(env)
        install(self.eng)
        driver._browser_ready(env)


@unittest.skipUnless(platform.system() == "Darwin", "macOS only")
class BaseCheck(TB.Base):
    def raw(self):
        raw = self.config(drop=("lint", "test"), e2e=WS + ASK)
        raw["sandbox_exceptions"] = dict(EXCEPTIONS)
        return raw

    def test_the_base_check_runs_e2e_with_the_browser(self):
        install(self.home)
        res = self.check(self.raw())
        self.assertTrue(res.ok, self.out.getvalue())

    def test_a_missing_install_stops_it_before_any_command(self):
        res = self.check(self.raw())
        self.assertEqual((res.ok, res.problem), (False, "engine-error"))
        self.assertIn("is not installed for the engine", self.out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.home, "cache", "acme", "app", "npm", "order")))


class LostAfterTheCommand(TR.Base):
    """1.5.9 L: whether the browser ended by itself is asked once the browser's block is over (its server ended),
    never only right after the command — a fake browser that is still up at the command's end and lost after."""

    def run_with(self, cmd, lost_during, lost_after):
        @contextlib.contextmanager
        def fake(*a, **kw):
            served = types.SimpleNamespace(endpoint="ws://127.0.0.1:1/x", over=False)
            served.lost = lambda: lost_after if served.over else lost_during
            try:
                yield served
            finally:
                served.over = True
        raw = config()
        raw["commands"]["e2e"]["cmd"] = cmd
        inp = runner._run_input(raw, "e2e", 1, TR.ISSUE, self.paths("e2e"), cmd, 60)
        with mock.patch.object(runner, "_browser", fake):
            r = runner.run_named(inp, self.attempt_dir("e2e"), self.base_env, TR.SRT, 60, browser=VERSION)
        return r, self.log("e2e")

    def test_lost_once_the_server_has_ended(self):
        r, log = self.run_with("exit 1", lost_during=False, lost_after=True)
        self.assertIn(runner.BROWSER_LOST, log)
        self.assertIn(runner.BROWSER_LOST, runner._env_failed(r, {"command": "x"}))

    def test_lost_before_stays_lost(self):
        _, log = self.run_with("exit 1", lost_during=True, lost_after=True)
        self.assertEqual(log.count(runner.BROWSER_LOST), 1, "one line")

    def test_never_lost(self):
        _, log = self.run_with("exit 1", lost_during=False, lost_after=False)
        self.assertNotIn(runner.BROWSER_LOST, log)

    def test_a_green_run_is_green_whatever_the_browser_did(self):
        """The order (runner._env_failed): a timeout, then green, then a lost browser — the line is a fact either way."""
        r, log = self.run_with("exit 0", lost_during=False, lost_after=True)
        self.assertTrue(r.green)
        self.assertIn(runner.BROWSER_LOST, log)
        self.assertIsNone(runner._env_failed(r, {"command": "x"}))


class BrowserLost(unittest.TestCase):
    """1.5.9 L: browserbox.Browser.lost — during the run: the server ended; once the engine has ended it: it had
    ended before, or it said with its own exit (LOST_EXIT) that its browser had ended."""

    def browser(self, during):
        proc = mock.Mock()
        proc.poll.return_value = during
        proc.returncode = during
        b = browserbox.Browser("ws://127.0.0.1:1/x", proc)
        return b, proc

    def test_during_the_run(self):
        self.assertFalse(self.browser(None)[0].lost())
        self.assertTrue(self.browser(browserbox.LOST_EXIT)[0].lost())
        self.assertTrue(self.browser(1)[0].lost(), "a server that crashed is gone too")

    def test_once_the_engine_ended_it(self):
        for before, code, lost in ((None, 0, False), (None, -signal.SIGKILL, False), (None, -signal.SIGTERM, False),
                                   (None, browserbox.LOST_EXIT, True), (1, 1, True), (0, 0, True)):
            with self.subTest(before=before, code=code):
                b, proc = self.browser(before)
                b.ending()
                proc.poll.return_value = proc.returncode = code
                self.assertIs(b.lost(), lost)

    def test_serve_marks_the_end_before_it_stops_the_server(self):
        seen = []
        proc = mock.Mock()
        proc.poll.return_value = None
        with mock.patch.object(browserbox, "problem", return_value=None), \
                mock.patch.object(browserbox, "_start", return_value=(proc, "log")), \
                mock.patch.object(browserbox, "_answer", return_value={"ws": "ws://127.0.0.1:1/x", "pid": 0}), \
                mock.patch.object(browserbox, "_stop", lambda p, pid, kill: seen.append(b._ended_first)):
            with browserbox.serve(VERSION, engine_home="/e", plugin_root="/p", srt_bin="/s", settings_path="/x",
                                  box="/b", tmpdir="/t", env={"PATH": "/bin"}, profile_of=str, kill=None) as b:
                self.assertIsNone(b._ended_first)
        self.assertEqual(seen, [False])


class Settings(unittest.TestCase):
    def test_the_browser_needs_local_binding(self):
        for exc in ({"browser": EXCEPTIONS["browser"]}, dict(EXCEPTIONS, allow_local_binding=False)):
            with self.assertRaisesRegex(repoconfig.ConfigError, "needs allow_local_binding"):
                repoconfig.RepoConfig(config(sandbox_exceptions=exc))

    def test_an_exact_playwright_version_only(self):
        for v in ("chromium", "playwright-chromium@latest", "playwright-chromium@1.59", "playwright-chromium@^1.59.1",
                  "playwright-chromium@1.59.1/../x", "playwright-firefox@1.59.1", True):
            with self.subTest(v=v), self.assertRaises(repoconfig.ConfigError):
                repoconfig.RepoConfig(config(sandbox_exceptions=dict(EXCEPTIONS, browser=v)))
        self.assertEqual(render.browser_version(config()), VERSION)
        self.assertIsNone(render.browser_version({}))

    def test_no_template_changes(self):
        self.assertEqual(render.exception_flags_of(config()), {"allow_local_binding": True})

    def test_the_developer_is_told_to_leave_e2e_to_the_engine(self):
        hint = lambda raw: driver._toolchain_hint(types.SimpleNamespace(config=repoconfig.RepoConfig(raw)))
        self.assertIn("`e2e` needs the browser the engine starts", instructions.toolchain_section(hint(config())))
        self.assertNotIn("engine_browser", hint(config(sandbox_exceptions={})))


class Profile(unittest.TestCase):
    SRT = ('(version 1)\n(deny default (with message "t"))\n(allow process-exec)\n(allow mach-lookup\n'
           '  (global-name "com.apple.fonts")\n)\n(allow file-read*)')

    def wrapped(self, profile=SRT, head="env A=1 ", tail="/bin/bash -c true"):
        import shlex
        return f"{head}/usr/bin/sandbox-exec -p {shlex.quote(profile)} {tail}"

    def test_srts_profile_and_exactly_two_lines(self):
        self.assertEqual(render.browser_profile(self.wrapped()), self.SRT + "\n"
                         '(allow mach-register (global-name-prefix "org.chromium."))\n'
                         '(allow mach-lookup (global-name-prefix "org.chromium."))\n')

    def test_any_other_shape_is_refused(self):
        bad = [self.wrapped(head=""), self.wrapped(tail="/bin/bash -c 'true; x'"), self.wrapped(tail="-c true"),
               self.wrapped(head="env X=/usr/bin/sandbox-exec /usr/bin/sandbox-exec -p x "), "true", "env 'open",
               self.wrapped(self.SRT.replace("(version 1)", "(version 2)")),
               self.wrapped(self.SRT.replace("(deny default", "(allow default")), self.wrapped("(version 1)")]
        bad += [self.wrapped(self.SRT + "\n" + x) for x in (
            "(allow default)", "(allow file-write*)", "(allow network*)", "(allow mach-lookup)", "(allow mach*)",
            "(allow mach-register)", '(allow mach-register (global-name "x"))')]
        for w in bad:
            with self.subTest(w=w), self.assertRaises(render.RenderError):
                render.browser_profile(w)


if __name__ == "__main__":
    unittest.main()
