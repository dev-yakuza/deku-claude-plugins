#!/usr/bin/env python3
"""Every guild-plugin test at once — the engine unittest suite in shards (unit_shards.py) beside the shell tests
tests/*_test.sh — the same tests and checks as `engine_test.sh` + each shell test in a row, in less wall time.

Usage: bash tests/run_all.sh [--shards N] [-j J] [--only engine|shell] [--times FILE] [--save-times] [--keep]
                             [--wait-lock]
  --shards N    engine shards (default: the CPU count less a third, at least 4 — see DEFAULT_SHARDS)
  -j J          jobs at the same time (default: the CPU count)
  --only        only the engine shards or only the shell tests
  --times FILE  measured seconds to balance by (default tests/test_times.json)
  --save-times  write this run's seconds back into tests/test_times.json (after a green run)
  --keep        keep the work folder (logs, results) after a green run too (it is always kept after a red one)
  --wait-lock   wait for the machine's heavy-job lock when another heavy job holds it (default: not started, exit 3)

Each job gets its own folder (WORK/<job>/): TMPDIR there, GLD_ENGINE_HOME there (with `srt` linked to the real
engine home's srt, read only, so the tests that run the real sandbox still find it) — no two jobs share a temp file,
an engine home or its heavy-run lock, and none touches the real ~/.gld. HOME stays (git and the tests read it).
PATH gets WORK/bin (only `python3`) and WORK/gitprefix/bin (only `git`) first → the binaries those names resolve
to anyway (fast_bin).
Exit 0 only when every job passed and the engine shards ran exactly the tests the serial discover finds.

1.5.6 G1 N6: one heavy job of the machine at a time (paths.heavy_job_lock: run_all, 1.5.13 P X11 engine_test.sh, an
end-to-end test module, evalset run). run_all holds <engine home>/heavy-job.lock of the engine home this run was started with (GLD_ENGINE_HOME or
~/.gld — the machine's, not the homes it gives its jobs) from before its first job to its end, and gives every job
GLD_HEAVY_JOB (the end-to-end modules in its shards do not take it again). Held by another job → not started, exit 3,
the holder named (--wait-lock: wait for it). Started under GLD_HEAVY_JOB (a job of another heavy job) → that job holds
it. The engine's heavy-run lock is a separate file (heavy_job_lock says why); run_all only says when it is held at the
start — an engine's repository command or a heavy measurement runs beside it, the timing tests may be slow.

1.5.6 G1 (B §5 4 · 6) — the summary is what is left of a run: the disk's free space at the start and again after a red
run (each file system of the work folder, the plugin and the engine home once); a red job whose log names a full disk
(No space left on device / ENOSPC / [Errno 28]) said apart as one (free the disk and run again — not a test to chase);
and each red job's FAIL: / ERROR: blocks (unittest's, the shell tests' FAIL lines), at most FAIL_LINES lines a job —
or its log's last FAIL_LINES lines when it has none (a shard that died) — so a failure seen once keeps its name and
message after the work folder is gone.

1.5.6 G1 N5 — a green run of the whole suite (no --only / --modules / --shell-tests) on a clean plugin tree writes its
record <engine home>/run-all/green-<commit>.json (paths.run_all_green: commit, tests, wall time, at) — what
`promote.py ship` looks for before it releases that commit. A red, partial or dirty run writes none (and says why).

1.5.7 K2 — an interrupted run (Ctrl-C) stops its jobs for good: SIGTERM to each job's process group, then SIGKILL to
a group still there after STOP_GRACE_S (named). A shard whose test runs the engine in its own process (the test
worlds) does not die of SIGTERM: the engine's handler (driver._interruptible) ends that run with 128 + 15, the test
fails on it and the shard goes on with the next test — it would outlive run_all (1.5.6 G1's `kill` of a test module
showed the same: an F, and the process ran on until kill -9).
"""
import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)                                   # plugins/guild-plugin
ENGINE = os.path.join(ROOT, "skills", "gld", "engine")
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
from gxengine import paths as pathsmod                         # noqa: E402 (the engine's folder first)

FAIL_LINES = 40
"""1.5.6 G1: lines of a red job's failure blocks the summary shows (its whole log stays in the work folder)."""
FULL_DISK = re.compile(r"No space left on device|\bENOSPC\b|\[Errno 28\]")
UNITTEST_BLOCK = re.compile(r"^(FAIL|ERROR|UNEXPECTED SUCCESS): ")
SHELL_FAIL = re.compile(r"^\s*(FAIL|ERROR|not ok)\b")
BLOCK_END = re.compile(r"^(={20,}|Ran \d+ tests? in )")

EXIT_BUSY = 3
STOP_GRACE_S = 10.0
"""1.5.7 K2: how long an interrupted run's jobs get after SIGTERM before their groups are killed."""
"""1.5.6 G1 N6: another heavy job holds the machine's heavy-job lock — nothing was started."""
SHARDS = os.path.join(HERE, "unit_shards.py")
TIMES = os.path.join(HERE, "test_times.json")
PY = [sys.executable, "-I", "-B"]
CPUS = os.cpu_count() or 4
DEFAULT_SHARDS = max(4, CPUS - CPUS // 3)


def shell_tests():
    return sorted(f for f in os.listdir(HERE) if f.endswith("_test.sh") and f != "engine_test.sh")


def machine_lock(environ, wait, out=sys.stdout, lock_path=None, name="run_all"):
    """1.5.6 G1 N6: (fd or None, lock path, refusal text or None). The lock of the engine home `environ` names
    (`lock_path` instead: the tests' fake one); under HEAVY_JOB_ENV no lock is taken (the job that started this one has
    it). `wait` → a line on `out` when another holder has it, then wait. `name`: the heavy job that asks — run_all, or
    1.5.13 P X11 engine_test (tests/engine_test.py) — in the holder record and every line."""
    held = environ.get(pathsmod.HEAVY_JOB_ENV)
    if held:
        print(f"{name}: the heavy-job lock {held} is held by the job that started this run", file=out, flush=True)
        return None, held, None
    try:
        path = lock_path or pathsmod.heavy_job_lock(pathsmod.engine_home(environ))
    except ValueError as e:
        return None, None, f"{name}: no engine home for the heavy-job lock ({e}) — set GLD_ENGINE_HOME or HOME"
    try:
        fd = pathsmod.take_heavy_job(path, f"{name} ({ROOT})", wait=wait,
                                     say=lambda t: print(f"{name}: waiting — {t}", file=out, flush=True))
    except pathsmod.HeavyJobBusy as e:
        return None, path, (f"{name}: not started — {e}. Run it again when that one has ended, or with --wait-lock "
                            "to wait for it")
    except OSError as e:
        return None, path, f"{name}: the heavy-job lock {path} could not be taken ({e})"
    return fd, path, None


def heavy_run_note(environ, lock_path=None):
    """1.5.6 G1 N6: a line when the engine's heavy-run lock (of the same engine home) is held now, else None — a
    probe (a shared flock released at once; a missing file is not held)."""
    try:
        path = lock_path or pathsmod.heavy_run_lock(pathsmod.engine_home(environ))
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    except (OSError, ValueError):
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return (f"run_all: note — the engine's heavy-run lock {path} is held now (an engine's repository command or a "
                "heavy measurement runs beside this run; timing-sensitive tests may be slow)")
    finally:
        os.close(fd)
    return None


def disk_line(places):
    """1.5.6 G1: `run_all: disk — 12.3 GB free on /x (work folder); …` — each file system of `places` [(label, path)]
    once; a path that is not there is left out."""
    seen, parts = set(), []
    for label, path in places:
        try:
            dev, free = os.stat(path).st_dev, shutil.disk_usage(path).free
        except (OSError, TypeError):
            continue
        if dev in seen:
            continue
        seen.add(dev)
        parts.append(f"{free / 1e9:.1f} GB free on {path} ({label})")
    return "run_all: disk — " + ("; ".join(parts) if parts else "not measured")


def full_disk(text):
    """1.5.6 G1: the first line of `text` naming a full disk, or None."""
    for line in text.splitlines():
        if FULL_DISK.search(line):
            return line.strip()[:300]
    return None


def failure_lines(text, limit=FAIL_LINES):
    """1.5.6 G1: a red job's failure in at most `limit` lines — unittest's FAIL: / ERROR: blocks (from the header to the
    next separator), else the shell tests' FAIL / ERROR / not ok lines, else the log's last lines."""
    lines, out, inside = text.splitlines(), [], False
    for line in lines:
        if UNITTEST_BLOCK.match(line):
            inside = True
        elif inside and BLOCK_END.match(line):
            inside = False
        if inside:
            out.append(line)
    if not out:
        out = [line for line in lines if SHELL_FAIL.match(line)]
    if not out:
        out = lines[-limit:]
    return out[:limit] + ([f"… {len(out) - limit} more line(s) in the log"] if len(out) > limit else [])


def real_srt_home():
    eh = os.environ.get("GLD_ENGINE_HOME") or os.path.join(os.path.expanduser("~"), ".gld")
    d = os.path.join(os.path.expanduser(eh), "srt")
    return d if os.path.isdir(d) else None


def _out(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _init_listing(git, where, env):
    """What `git init` makes (paths and file bytes under .git, minus the random parts) — to compare two gits."""
    os.makedirs(where)
    if subprocess.run([git, "init", "-q", where], capture_output=True, env=env).returncode != 0:
        return None
    out = []
    for d, dirs, files in os.walk(os.path.join(where, ".git")):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f)
            rel = os.path.relpath(p, where)
            with open(p, "rb") as fh:
                out.append((rel, fh.read() if rel != os.path.join(".git", "index") else b""))
    return out


def _git_prefix(work, real):
    """WORK/gitprefix: bin/ holding only `git` → the real git, every other entry of the real prefix linked as is.
    git finds its templates, exec path and system config from the folder it was started from (RUNTIME_PREFIX), so
    a bare link elsewhere would make `git init` without hooks; through this prefix it finds the real ones."""
    prefix = os.path.dirname(os.path.dirname(real))                      # …/usr of …/usr/bin/git
    root = os.path.join(work, "gitprefix")
    os.makedirs(os.path.join(root, "bin"))
    os.symlink(real, os.path.join(root, "bin", "git"))
    for entry in os.listdir(prefix):
        if entry != "bin":
            os.symlink(os.path.join(prefix, entry), os.path.join(root, entry))
    return os.path.join(root, "bin")


def fast_bin(work):
    """PATH folders putting the programs `python3` and `git` really run first — the same binaries the tests would
    get, without a launcher shim in between. Measured on the development Mac: the pyenv shim costs ~125 ms per
    python3 start (the interpreter itself ~25 ms), /usr/bin/git (the xcrun shim) ~16 ms per call against ~8 ms
    for the git it runs; one engine run starts python3 ~13 000 and git ~130 000 times (and an endpoint agent
    inspects every start). git is used only when it reports the same --version and `git init` makes byte for
    byte the same .git as through the shim; else PATH is left as it is for that program.
    Returns ([folders], {name: target})."""
    links, folders = {}, []
    if shutil.which("python3"):
        exe = _out(["python3", "-I", "-c", "import sys; print(sys.executable)"])
        if exe and os.path.isabs(exe) and os.access(exe, os.X_OK):
            d = os.path.join(work, "bin")
            os.makedirs(d)
            os.symlink(exe, os.path.join(d, "python3"))
            links["python3"], folders = exe, [d]
    shim = shutil.which("git")
    if shim:
        exec_path, version = _out(["git", "--exec-path"]), _out(["git", "--version"])
        real = os.path.realpath(os.path.join(exec_path, "..", "..", "bin", "git")) if exec_path else None
        if real and version and os.access(real, os.X_OK) and real != os.path.realpath(shim):
            gbin = _git_prefix(work, real)
            fast = os.path.join(gbin, "git")
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            mine = _init_listing(fast, os.path.join(work, "gitcheck", "a"), env)
            theirs = _init_listing(shim, os.path.join(work, "gitcheck", "b"), env)
            same = _out([fast, "--version"]) == version and theirs is not None and mine == theirs
            shutil.rmtree(os.path.join(work, "gitcheck"), ignore_errors=True)
            if same:
                links["git"] = real
                folders.append(gbin)
    return folders, links


def job_env(work, name, folders, lock=None):
    d = os.path.join(work, name)
    tmp, eng = os.path.join(d, "tmp"), os.path.join(d, "gld")
    os.makedirs(tmp)
    os.makedirs(eng)
    srt = real_srt_home()
    if srt:
        os.symlink(srt, os.path.join(eng, "srt"))
    env = dict(os.environ, TMPDIR=tmp + "/", GLD_ENGINE_HOME=eng,
               PYTHONDONTWRITEBYTECODE="1")                    # 1.5.6 G1 E3: a test's child without -I writes no .pyc
    # 1.5.6 run_all-3: a test's own `git commit` starts a detached `git maintenance run --auto` (git 2.54) that wrote
    # objects/info/packs into a repository its tearDown was removing (test_knowledge_decay: rmtree "Directory not
    # empty"); the engine's own calls carry -c maintenance.auto=false (gitops.SAFE_CONFIG)
    env["GIT_CONFIG_PARAMETERS"] = " ".join(x for x in (os.environ.get("GIT_CONFIG_PARAMETERS", ""),
                                                        "'maintenance.auto'='false'") if x)
    if lock:
        env[pathsmod.HEAVY_JOB_ENV] = lock                    # 1.5.6 G1 N6: this run holds it
    if folders:
        env["PATH"] = os.pathsep.join(folders + [env.get("PATH", "")])
    return env


def places(work):
    """1.5.6 G1: where the disk's free space matters — the work folder (every job's temp), the plugin, the engine home."""
    try:
        home = pathsmod.engine_home(os.environ)
    except ValueError:
        home = None
    return [("work folder", work), ("plugin", ROOT), ("engine home", home)]


def load_times(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def fmt(s):
    return f"{int(s // 60)}m{int(s % 60):02d}s"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="run_all.sh")
    ap.add_argument("--shards", type=int, default=DEFAULT_SHARDS)
    ap.add_argument("-j", type=int, default=CPUS)
    ap.add_argument("--only", choices=("engine", "shell"))
    ap.add_argument("--times", default=TIMES)
    ap.add_argument("--save-times", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--wait-lock", action="store_true")
    ap.add_argument("--modules", help=argparse.SUPPRESS)          # affected.py: these engine test modules only
    ap.add_argument("--shell-tests", help=argparse.SUPPRESS)      # affected.py: these shell tests only
    a = ap.parse_args(argv)
    if a.modules == "":
        a.only = "shell" if a.only != "engine" else "none"
    if a.shell_tests == "":
        a.only = "engine" if a.only != "shell" else "none"
    times = load_times(a.times)
    _held, lock, refused = machine_lock(os.environ, a.wait_lock)        # held to the end of this process
    if refused:
        print(refused, file=sys.stderr)
        return EXIT_BUSY
    note = heavy_run_note(os.environ)
    if note:
        print(note, flush=True)
    state = source_state()                                     # 1.5.6 G1 N5: what this run tests
    work = os.path.realpath(tempfile.mkdtemp(prefix="gld-runall-"))
    print(f"run_all: work folder {work}", flush=True)
    print(disk_line(places(work)), flush=True)                  # 1.5.6 G1

    jobs = []                       # dicts: name, argv, est, kind
    expected = None
    if a.only not in ("shell", "none"):
        plan_path = os.path.join(work, "plan.json")
        with open(plan_path, "w") as f:
            p = subprocess.run(PY + [SHARDS, "plan", "--shards", str(a.shards), "--times", a.times]
                               + (["--modules", a.modules] if a.modules else []), stdout=f, cwd=ROOT)
        if p.returncode != 0:
            print("run_all: the shard plan failed", file=sys.stderr)
            return 2
        with open(plan_path) as f:
            plan = json.load(f)
        expected = plan["tests"]
        for k, s in enumerate(plan["shards"]):
            if not s["classes"]:
                continue
            jobs.append({"name": f"engine-{k}", "kind": "engine", "est": s["seconds"],
                         "out": os.path.join(work, f"engine-{k}.json"),
                         "argv": PY + [SHARDS, "run", "--plan", plan_path, "--shard", str(k),
                                       "--out", os.path.join(work, f"engine-{k}.json")]})
    if a.only not in ("engine", "none"):
        shell_times = times.get("shell_seconds", {})
        want = set(a.shell_tests.split(",")) if a.shell_tests else None
        for t in shell_tests():
            if want is not None and t not in want:
                continue
            jobs.append({"name": t[:-3], "kind": "shell", "est": shell_times.get(t, 60.0),
                         "argv": ["bash", os.path.join(HERE, t)]})
    jobs.sort(key=lambda j: -j["est"])

    t0 = time.monotonic()
    pending, running, done = list(jobs), [], []
    folders, links = fast_bin(work)
    for name, target in links.items():
        print(f"run_all: {name} = {target} (first on PATH — what `{name}` runs, without its shim)", flush=True)
    try:
        schedule(a, work, t0, pending, running, done, folders, lock)
    except KeyboardInterrupt:
        for name in stop_jobs(running):
            print(f"run_all: {name} did not stop on SIGTERM within {STOP_GRACE_S:.0f} s — its group was killed "
                  "(a test running the engine in its own process turns SIGTERM into a failure and goes on)",
                  file=sys.stderr)
        print(f"run_all: interrupted — logs in {work}", file=sys.stderr)
        return 130
    wall = time.monotonic() - t0
    rc = summary(a, work, times, expected, done, wall)
    try:
        home = pathsmod.engine_home(os.environ)
    except ValueError as e:
        path, why = None, str(e)
    else:
        path, why = green_record(a, rc == 0, state, expected, wall, home)            # 1.5.6 G1 N5
    print(f"run_all: green record {path}" if path else f"run_all: no green record ({why})")
    return rc


def _signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
        return True
    except OSError:                    # gone (macOS: EPERM for a group left with only its zombie leader)
        return False


def stop_jobs(running, grace=STOP_GRACE_S):
    """1.5.7 K2: SIGTERM to each running job's process group; a job still running after `grace` seconds gets its group
    killed (SIGKILL), and so does a group whose leader ended but whose other processes may not have. The names of the
    jobs SIGTERM did not stop."""
    for j in running:
        _signal_group(j["proc"].pid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    for j in running:
        try:
            j["proc"].wait(timeout=max(deadline - time.monotonic(), 0.01))
        except subprocess.TimeoutExpired:
            pass
    killed = []
    for j in running:
        if j["proc"].poll() is None:
            killed.append(j["name"])
        _signal_group(j["proc"].pid, signal.SIGKILL)
        j["proc"].wait()
    return killed


def schedule(a, work, t0, pending, running, done, folders, lock=None):
    while pending or running:
        while pending and len(running) < a.j:
            j = pending.pop(0)
            env = job_env(work, j["name"], folders, lock)
            j["log"] = os.path.join(work, j["name"] + ".log")
            j["fh"] = open(j["log"], "w")
            j["start"] = time.monotonic()
            j["proc"] = subprocess.Popen(j["argv"], cwd=ROOT, env=env, stdout=j["fh"], stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, start_new_session=True)
            running.append(j)
        time.sleep(0.5)
        for j in list(running):
            rc = j["proc"].poll()
            if rc is None:
                continue
            j["rc"], j["secs"] = rc, time.monotonic() - j["start"]
            j["fh"].close()
            running.remove(j)
            done.append(j)
            print(f"  {'ok  ' if rc == 0 else 'FAIL'} {j['name']:<28} {fmt(j['secs']):>7}  "
                  f"(at {fmt(time.monotonic() - t0)}, {len(pending) + len(running)} left)", flush=True)


def source_state(root=ROOT):
    """1.5.6 G1 N5: (HEAD commit or None, dirty) of the plugin tree — as promote.py reads it."""
    rev = _out(["git", "-C", root, "rev-parse", "HEAD"])
    status = _out(["git", "-C", root, "status", "--porcelain", "--", "."])
    return rev, status is None or bool(status)


def green_record(a, ok, state, tests, wall, engine_home, root=ROOT):
    """1.5.6 G1 N5: write <engine home>/run-all/green-<commit>.json after a whole, green run of a clean tree whose HEAD
    is still the commit it started on → (path or None, why not)."""
    rev, dirty = state
    if not ok:
        return None, "red"
    if a.only or a.modules is not None or a.shell_tests is not None:
        return None, "a part of the suite (--only / affected)"
    if not rev or dirty:
        return None, "the plugin tree had uncommitted changes at the start" if rev else "not a git tree"
    if source_state(root)[0] != rev:
        return None, "HEAD moved during the run"
    try:
        path = pathsmod.run_all_green(engine_home, rev)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + f".{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump({"format": 1, "commit": rev, "ok": True, "full": True, "dirty": False, "tests": tests,
                       "wall_s": round(wall), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "plugin": root}, f)
            f.write("\n")
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        return None, f"not written ({e})"
    return path, None


def summary(a, work, times, expected, done, wall):
    bad, eng_run, eng_skip, eng_fail, failed_ids = [], 0, 0, 0, []
    new_times = {"class_seconds": dict(times.get("class_seconds", {})),
                 "shell_seconds": dict(times.get("shell_seconds", {}))}
    print("\njob                           rc     time  counts")
    for j in sorted(done, key=lambda j: j["name"]):
        counts = ""
        if j["kind"] == "engine":
            try:
                with open(j["out"]) as f:
                    r = json.load(f)
                eng_run += r["tests_run"]
                eng_skip += r["skipped"]
                eng_fail += r["failures"] + r["errors"] + r["unexpected_successes"]
                failed_ids += r["failed_ids"]
                new_times["class_seconds"].update(r["class_seconds"])
                counts = (f"run {r['tests_run']} · fail {r['failures']} · error {r['errors']} · skip {r['skipped']}")
            except (OSError, ValueError, KeyError):
                counts = "no result file"
                bad.append(j["name"])
        else:
            new_times["shell_seconds"][j["name"] + ".sh"] = round(j["secs"], 1)
            with open(j["log"], errors="replace") as f:
                tail = f.read()[-4000:]
            m = re.findall(r"PASS[=: ]+(\d+)[ ,·]+FAIL[=: ]+(\d+)", tail)
            counts = f"PASS {m[-1][0]} · FAIL {m[-1][1]}" if m else ""
        if j["rc"] != 0 and j["name"] not in bad:
            bad.append(j["name"])
        print(f"{j['name']:<28} {j['rc']:>4} {fmt(j['secs']):>8}  {counts}")
    ok = not bad
    if expected is not None:
        same = eng_run == expected
        print(f"\nengine: {eng_run} tests run in {sum(1 for j in done if j['kind'] == 'engine')} shards, "
              f"the discover{' (selected modules)' if a.modules else ''} holds {expected} — "
              f"{'same' if same else 'DIFFERENT'}; {eng_skip} skipped, "
              f"{eng_fail} failed")
        ok = ok and same
        for t in failed_ids[:40]:
            print(f"  failed: {t}")
    red = [j for j in sorted(done, key=lambda j: j["name"]) if j["name"] in bad]
    if red:                                                    # 1.5.6 G1 (B §5 4 · 6)
        print("\n" + disk_line(places(work)))
        texts = {}
        for j in red:
            try:
                with open(j["log"], errors="replace") as f:
                    texts[j["name"]] = f.read()
            except OSError:
                texts[j["name"]] = ""
        full = {n: full_disk(t) for n, t in texts.items()}
        full = {n: line for n, line in full.items() if line}
        if full:
            print(f"run_all: ENOSPC — a full disk in the log of {', '.join(sorted(full))} (free disk space and run "
                  "again before reading these as test failures):")
            for n, line in sorted(full.items()):
                print(f"  {n}: {line}")
        print(f"\nfailures (each red job's FAIL / ERROR blocks, at most {FAIL_LINES} lines; the whole log: "
              f"{work}/<job>.log)")
        for j in red:
            print(f"--- {j['name']}" + (" [ENOSPC]" if j["name"] in full else ""))
            for line in failure_lines(texts[j["name"]]):
                print(f"  {line}")
    t = os.times()
    cpu = t.children_user + t.children_system                  # every job and what it waited for
    print(f"wall time {fmt(wall)} · cpu {fmt(cpu)} (≈ {cpu / max(wall, 1):.1f} of {CPUS} CPUs busy) · "
          f"load average {os.getloadavg()[0]:.1f} at the end · work folder {work}")
    with open(os.path.join(work, "times.json"), "w") as f:
        json.dump(new_times, f, indent=1, sort_keys=True)
    if ok and a.save_times:
        with open(TIMES, "w") as f:
            json.dump(new_times, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"times saved to {TIMES}")
    if ok and not a.keep:
        shutil.rmtree(work, ignore_errors=True)
    print("run_all: PASS" if ok else f"run_all: FAIL ({', '.join(bad) or 'test count'}) — logs in {work}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
