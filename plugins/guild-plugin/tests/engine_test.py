"""tests/engine_test.sh: the engine unittest suite in one process (unittest discover over skills/gld/engine/tests).

1.5.13 P X11: the whole suite is a heavy job of the machine like tests/run_all (1.5.6 G1 N6, paths.heavy_job_lock) —
it holds <engine home>/heavy-job.lock of the engine home it was started with (GLD_ENGINE_HOME or ~/.gld) for its
whole length, so it does not run beside run_all, an end-to-end test module or an evalset run (their load made the
timing-sensitive tests fail). Its unittest child gets GLD_HEAVY_JOB (the end-to-end modules in it do not take the lock
again — they would wait for their own parent). Held by another job → not started, exit 3, the holder named;
--wait-lock waits for it. Started under GLD_HEAVY_JOB (run_all's job, another heavy job's child) → that job holds it.
The suite runs in its own process group: SIGINT / SIGTERM / SIGHUP to this launcher (^C, `timeout`) go on to that group
(SIGINT as SIGINT — the tests' finally blocks run as before —, the others as SIGTERM), a group still there after
run_all.STOP_GRACE_S is killed, and only then is the lock released (1.5.13 P review: the lock must not go free while a
suite or the engines a test started still run).

    bash plugins/guild-plugin/tests/engine_test.sh [--wait-lock] [-v] [-k pattern] …   (the rest goes to unittest)

Standard library only; python3 -I -B (no cwd / PYTHON* on the import path, no __pycache__ in the plugin).
"""

import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import run_all                                                 # noqa: E402 (machine_lock, the engine's folder)

NAME = "engine_test"
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
OWN_VALUE = ("-k", "-p", "-s", "-t")
"""unittest options whose next word is their value (a `-k --wait-lock` pattern stays unittest's)."""


def unittest_argv(args):
    return [*run_all.PY, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-p", "test_*.py", *args]


def split_wait(argv):
    """(wait, the rest): --wait-lock is this launcher's, except as the value of a unittest option."""
    rest, wait = [], False
    for i, a in enumerate(argv):
        if a == "--wait-lock" and not (i and argv[i - 1] in OWN_VALUE):
            wait = True
        else:
            rest.append(a)
    return wait, rest


def run_suite(argv, cwd, env, grace=None, say=None):
    """unittest in its own process group → its exit code (a signal: 128 + N). A stop signal to this process goes on to
    the group; after `grace` seconds (run_all.STOP_GRACE_S) a group still there is killed. Returns only when the
    suite's process has ended and its group was told to end."""
    grace = run_all.STOP_GRACE_S if grace is None else grace
    got = []
    old = {s: signal.signal(s, lambda signum, _frame: got.append(signum)) for s in STOP_SIGNALS}
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=True)
        while not got:
            try:
                rc = p.wait(timeout=0.2)
                return 128 - rc if rc < 0 else rc
            except subprocess.TimeoutExpired:
                pass
        run_all._signal_group(p.pid, signal.SIGINT if got[0] == signal.SIGINT else signal.SIGTERM)
        try:
            p.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            if say:
                say(f"{NAME}: the suite did not stop within {grace:.0f} s — its group was killed")
        run_all._signal_group(p.pid, signal.SIGKILL)           # the rest of its group, if any
        p.wait()
        return 128 + got[0]
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def main(argv, environ=None, out=sys.stdout, err=sys.stderr, lock_path=None, run=None):
    """The suite's exit code (3: another heavy job holds the lock). `lock_path` / `run`: the tests' fakes (`run` as
    run_suite: argv, cwd, env → exit code)."""
    env = dict(os.environ if environ is None else environ)
    wait, args = split_wait(argv)
    held, lock, refused = run_all.machine_lock(env, wait, out, lock_path=lock_path, name=NAME)
    if refused:
        print(refused, file=err, flush=True)
        return run_all.EXIT_BUSY
    try:
        if lock:
            env[run_all.pathsmod.HEAVY_JOB_ENV] = lock
        rc = (run or (lambda a, cwd, env: run_suite(a, cwd, env, say=lambda t: print(t, file=err, flush=True))))(
            unittest_argv(args), cwd=run_all.ENGINE, env=env)
    finally:
        if held is not None:
            os.close(held)
    print("engine: PASS" if rc == 0 else f"engine: FAIL (rc={rc})", file=out, flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
