"""1.5.6 G1 N6: an end-to-end test module is a heavy job of the machine (paths.heavy_job_lock) — it holds the machine's
heavy-job lock from its setUpModule to its tearDownModule, so it does not run beside tests/run_all, another such module
or an evalset run (their load made the timing-sensitive end-to-end tests fail: v142 QuotaE2E, 1.5.6 B #1 · #4).

    from tests.helpers import heavyjob
    setUpModule, tearDownModule = heavyjob.module_lock(__name__)

The lock is the one of the engine home the test process was started with (GLD_ENGINE_HOME or ~/.gld — read before
any test isolates its own home). Under run_all (GLD_HEAVY_JOB set: run_all holds it) nothing is taken. Held by
another job → the module errors at once with the holder named (not skipped: a skipped module would look green);
GLD_HEAVY_JOB_WAIT=1 waits for it instead.

MODULES names the modules that take it: the modules that run the engine end to end (driver runs from the first step to
the PR). test_e2e_where and test_e2e_targeted test the `e2e` step's own line and texts with unit-sized fakes — not
heavy, not listed (test_contracts.HeavyJobModules holds the list against the files).
"""

import os
import sys

from gxengine import paths as pathsmod

WAIT_ENV = "GLD_HEAVY_JOB_WAIT"

MODULES = ("tests.test_e2e", "tests.test_e2e_stage2", "tests.test_e2e_stage3", "tests.test_e2e_stage4",
           "tests.test_e2e_disclosure_check", "tests.test_e2e_local")
NOT_HEAVY = ("tests.test_e2e_where", "tests.test_e2e_targeted")


def take(name, environ=None, lock_path=None, err=None):
    """The fd held for module `name`, or None (under a heavy job that holds it). RuntimeError naming the holder when
    another job has it and WAIT_ENV is not 1. `lock_path`: the tests' fake one."""
    env = os.environ if environ is None else environ
    if env.get(pathsmod.HEAVY_JOB_ENV):
        return None
    path = lock_path or pathsmod.heavy_job_lock(pathsmod.engine_home(env))
    wait = env.get(WAIT_ENV) == "1"
    out = err or sys.stderr
    try:
        return pathsmod.take_heavy_job(path, f"end-to-end test module {name}", wait=wait,
                                       say=lambda t: print(f"{name}: waiting — {t}", file=out, flush=True))
    except pathsmod.HeavyJobBusy as e:
        raise RuntimeError(f"{name} not run — {e}. Run it when that one has ended, or with {WAIT_ENV}=1 to wait "
                           "for it") from None


def module_lock(name):
    """(setUpModule, tearDownModule) for module `name`."""
    held = []

    def set_up():
        fd = take(name)
        if fd is not None:
            held.append(fd)

    def tear_down():
        while held:
            os.close(held.pop())

    return set_up, tear_down
