"""1.4.2 — the Chromium of one `e2e` run, started by the engine in a boundary of its own (design
24-redesign/v142/e2e-browser-design.md).

Chromium cannot start in srt on macOS: seatbelt refuses the Mach name it registers for its own child processes and srt
0.0.83 has no setting for it (v141/e2e-sandbox.md). With the approved exception `sandbox_exceptions.browser`
(`playwright-chromium@X.Y.Z`) the `e2e` command still runs in the plain srt boundary; only the browser runs here: srt's
own profile, narrowed (render.render_browser_srt), plus exactly two lines (render.BROWSER_RULES). Playwright's test runner
connects to it through PW_TEST_CONNECT_WS_ENDPOINT (render.BROWSER_WS_ENV) — no repository file changes.

  * The Playwright that serves the browser is the engine home's — `<engine home>/playwright/X.Y.Z/`, installed by a
    person, outside every write root of a role or a run — never the worktree's node_modules: that is role-written code,
    and it would run inside the wider boundary.
  * The profile comes from the srt install the engine runs, through its public API (browser/srt_profile.mjs); the caller
    (`profile_of`) checks its shape and appends the two lines. Nothing here takes a rule as an argument.
  * browser/browser_server.cjs tries the boundary before the browser starts (a read, a write and a connection that must
    be refused) — at every start, instead of a canary record.
  * One server per command run, under the heavy-run lock, ended in every case: its stdin closes (also when the engine
    dies), then its process group, then Chromium's own group. The browser's temp folder goes with it.

This module knows no boundary text and no repository setting: runner.run_named gives it the rendered pieces.
"""

import contextlib
import json
import os
import platform
import selectors
import shutil
import signal
import subprocess
import time

from . import fsafe

PLAYWRIGHT_DIR = "playwright"
CORE_REL = os.path.join("node_modules", "playwright-core")
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
SCRIPTS_REL = "skills/gld/engine/browser"
"""Not engine/scripts: that folder is first on PATH in a code-mode session (render.QUERY_SCRIPTS_REL)."""
PROFILE_SCRIPT = "srt_profile.mjs"
SERVER_SCRIPT = "browser_server.cjs"
SERVER_LOG = "server.log"
PROFILE_TIMEOUT_S = 60
START_TIMEOUT_S = 60
STOP_GRACE_S = 10
LOST_EXIT = 4
"""1.5.9 L: browser/browser_server.cjs's exit when its browser ended by itself — also when it learns it only as the engine
closes its stdin (the browser was gone by then; Playwright 1.59 says 'close' on the browser process's 'close', after
every holder of its stdio ended — later than its 'exit')."""
ENV_KEPT = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "PLAYWRIGHT_BROWSERS_PATH")
"""All the server gets of the engine's environment (+ its own TMPDIR): no credential, no NODE_OPTIONS, no repository
`run_env`. PLAYWRIGHT_BROWSERS_PATH is the person's own, when they keep Playwright's browsers elsewhere."""


class BrowserError(Exception):
    """The browser could not be started inside its boundary — the command is not run (never red, never green)."""


def core_dir(engine_home, version):
    """`<engine home>/playwright/<version>/node_modules/playwright-core`."""
    return os.path.join(engine_home, PLAYWRIGHT_DIR, version, CORE_REL)


def install_command(engine_home, version):
    """The command a person runs once per Playwright version (shown when the install is missing)."""
    prefix = os.path.join(engine_home, PLAYWRIGHT_DIR, version)
    return (f"npm install --prefix {prefix} --ignore-scripts playwright-core@{version} && "
            f"node {core_dir(engine_home, version)}/cli.js install chromium-headless-shell")


def srt_index(srt_bin):
    """The library entry beside the srt command (`…/sandbox-runtime/dist/cli.js` → `dist/index.js`)."""
    return os.path.join(os.path.dirname(os.path.realpath(srt_bin)), "index.js")


def problem(engine_home, version, srt_bin, path):
    """Why the browser of `version` cannot start on this machine, or None — files only, nothing is run."""
    if platform.system() != "Darwin" or not os.path.isfile(SANDBOX_EXEC):
        return "sandbox_exceptions.browser works on macOS only (the browser runs under a seatbelt profile)"
    if shutil.which("node", path=path) is None:
        return "sandbox_exceptions.browser needs `node` on PATH"
    if not srt_bin or not os.path.isfile(srt_index(srt_bin)):
        return f"sandbox_exceptions.browser: no srt library beside {srt_bin}"
    core = core_dir(engine_home, version)
    missing = f"Playwright {version} is not installed for the engine — run: {install_command(engine_home, version)}"
    if os.path.realpath(core) != os.path.join(os.path.realpath(engine_home), PLAYWRIGHT_DIR, version, CORE_REL):
        return f"{core} passes through a link — the engine takes a plain install only; {missing}"
    try:
        with open(os.path.join(core, "package.json"), encoding="utf-8") as f:
            pkg = json.load(f)
        have = (pkg.get("name"), pkg.get("version"))
    except (OSError, ValueError, AttributeError):
        return missing
    if have != ("playwright-core", version):
        return f"{core} holds {have[0]} {have[1]}; {missing}"
    return None


class Browser:
    """A running browser server: `endpoint` (ws://127.0.0.1:…/…)."""

    def __init__(self, endpoint, proc):
        self.endpoint, self._proc = endpoint, proc
        self._ended_first = None                 # None: the engine has not begun to end the server

    def ending(self):
        """serve: the engine begins to end the server — whether it had already ended is kept for lost()."""
        if self._ended_first is None:
            self._ended_first = self._proc.poll() is not None

    def lost(self):
        """True when the browser ended by itself: the server ended before the engine began to end it, or (1.5.9 L) —
        asked once serve's block is over — it said so with its exit (LOST_EXIT). Asked during the block: the server
        has ended. A server the engine had to kill (its stdin was not enough) is not lost: it never said so."""
        if self._ended_first is None:
            return self._proc.poll() is not None
        return self._ended_first or self._proc.returncode == LOST_EXIT


def _node(script, plugin_root, env):
    return [shutil.which("node", path=env["PATH"]), os.path.join(plugin_root, SCRIPTS_REL, script)]


def _wrapped(srt_bin, plugin_root, settings_path, cwd, env):
    """What srt makes of the command `true` under `settings_path` (browser/srt_profile.mjs)."""
    argv = _node(PROFILE_SCRIPT, plugin_root, env) + [srt_index(srt_bin), settings_path]
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=PROFILE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise BrowserError(f"srt's profile could not be read: {e}") from e
    if p.returncode != 0:
        raise BrowserError(f"srt's profile could not be read (exit {p.returncode}): "
                           + p.stderr.decode("utf-8", "replace").strip()[-1000:])
    return p.stdout.decode("utf-8", "replace")


def _first_line(proc, timeout_s):
    """The first stdout line of `proc`, or None when it ended or `timeout_s` passed without one."""
    fd, buf, end = proc.stdout.fileno(), b"", time.monotonic() + timeout_s
    with selectors.DefaultSelector() as sel:
        sel.register(fd, selectors.EVENT_READ)
        while b"\n" not in buf:
            left = end - time.monotonic()
            if left <= 0 or not sel.select(left):
                return None
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                return None
            buf += chunk
    return buf.split(b"\n", 1)[0].decode("utf-8", "replace")


def _tail(path, size=1500):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()[-size:].strip()
    except OSError:
        return ""


def _answer(proc, log, install):
    """({"ws", "pid"}) of a started server; BrowserError with its own words otherwise (`install`: what to run when the
    browser itself is missing — Playwright's own hint would install another version's)."""
    line = _first_line(proc, START_TIMEOUT_S)
    try:
        got = json.loads(line) if line else {}
    except ValueError:
        got = {}
    if isinstance(got, dict) and isinstance(got.get("ws"), str) and got["ws"].startswith("ws://127.0.0.1:") \
            and isinstance(got.get("pid"), int):
        return got
    said = got.get("error") if isinstance(got, dict) else None
    if said and "Executable doesn't exist" in said:
        said = f"{said.splitlines()[0]} — run: {install}"
    raise BrowserError("the browser did not start: " + (said or _tail(log) or f"no answer in {START_TIMEOUT_S} s"))


def _stop(proc, pid, kill):
    """End the server in every case: stdin closed (it closes the browser), its group, then Chromium's own group —
    Playwright starts the browser as a group leader, which the server's group does not hold."""
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=STOP_GRACE_S)
    except subprocess.TimeoutExpired:
        pass
    kill(proc)
    if pid:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass                                 # gone with the server (the usual case)
    proc.stdout.close()


def _start(version, engine_home, plugin_root, srt_bin, settings_path, box, tmpdir, env, profile_of):
    """(server process, its log) — the process started in the browser boundary, not yet answering."""
    cwd, log = os.path.join(box, "cwd"), os.path.join(box, SERVER_LOG)
    try:
        for d in (cwd, os.path.join(box, "tmp")):
            fsafe.make_dirs(d, root=engine_home)
        # srt puts its built-in denies on its cwd: an empty folder, as for a run
        profile = profile_of(_wrapped(srt_bin, plugin_root, settings_path, cwd, dict(env, TMPDIR=tmpdir)))
        sb = os.path.join(box, "profile.sb")
        fsafe.write_text(sb, profile, root=engine_home)
        argv = [SANDBOX_EXEC, "-f", sb] + _node(SERVER_SCRIPT, plugin_root, env) + [
            core_dir(engine_home, version), settings_path, cwd]
        with open(log, "xb") as err:
            return subprocess.Popen(argv, cwd=cwd, env=dict(env, TMPDIR=os.path.join(box, "tmp")),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                    start_new_session=True), log
    except (OSError, fsafe.UnsafePath) as e:
        raise BrowserError(f"the browser could not be started: {e}") from e


@contextlib.contextmanager
def serve(version, *, engine_home, plugin_root, srt_bin, settings_path, box, tmpdir, env, profile_of, kill):
    """The browser server of one command run → Browser; ended when the block ends, whatever ended it. Its `lost()`
    is the final word only after the block (1.5.9 L: the server's exit tells a browser that ended by itself).

    settings_path   the browser's srt settings (render.render_browser_srt, whose one write root is `<box>/tmp`), a
                    file of the engine records: also the file the server must not be able to read
    box             a folder of this run below the engine home, outside the run's own write roots; the caller removes
                    it (SERVER_LOG in it = the server's stderr)
    tmpdir          srt's short TMPDIR (its unix socket)
    env             the engine's own environment with the run's cleaned PATH — NOT the run's: a repository's cache_env
                    may point PLAYWRIGHT_BROWSERS_PATH at the role-writable cache. Only ENV_KEPT of it is used
    profile_of      wrapped command → profile text (render.browser_profile: the shape check and the two lines)
    kill            ends a process group (runner.kill_group)"""
    why = problem(engine_home, version, srt_bin, env.get("PATH"))
    if why:
        raise BrowserError(why)
    env = {k: env[k] for k in ENV_KEPT if k in env}
    proc, log = _start(version, engine_home, plugin_root, srt_bin, settings_path, box, tmpdir, env, profile_of)
    pid, browser = None, None
    try:
        got = _answer(proc, log, install_command(engine_home, version))
        pid = got["pid"]
        browser = Browser(got["ws"], proc)
        yield browser
    finally:
        if browser is not None:
            browser.ending()
        _stop(proc, pid, kill)
