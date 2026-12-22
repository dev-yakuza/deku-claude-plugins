"""1.5.6 G1 N6: the machine's heavy-job lock — paths.take_heavy_job, run_all's lock and note, the end-to-end modules'
lock (tests.helpers.heavyjob) and evalset run's (evalrun.heavy_job). Every lock here is a fake one in a temp folder;
nothing reads or writes the real engine home."""

import glob
import io
import os
import sys
import tempfile
import threading
import time
import unittest

from gxengine import evalrun, paths as pathsmod
from tests.helpers import heavyjob

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_TESTS = os.path.realpath(os.path.join(ENGINE, "..", "..", "..", "tests"))


def run_all_module():
    if PLUGIN_TESTS not in sys.path:
        sys.path.insert(0, PLUGIN_TESTS)
    import run_all
    return run_all


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.lock = pathsmod.heavy_job_lock(self.home)

    def hold(self, who="run_all (/somewhere/plugins/guild-plugin)"):
        fd = pathsmod.take_heavy_job(self.lock, who)
        self.addCleanup(lambda: _close(fd))
        return fd


def _close(fd):
    try:
        os.close(fd)
    except OSError:
        pass


class TakeHeavyJob(Base):
    def test_the_lock_is_its_own_file_beside_the_heavy_run_lock(self):
        self.assertEqual(self.lock, os.path.join(self.home, "heavy-job.lock"))
        self.assertNotEqual(self.lock, pathsmod.heavy_run_lock(self.home))

    def test_a_second_holder_is_refused_with_the_first_named(self):
        self.hold()
        with self.assertRaises(pathsmod.HeavyJobBusy) as c:
            pathsmod.take_heavy_job(self.lock, "evalset run r1")
        text = str(c.exception)
        self.assertIn(f"the heavy-job lock {self.lock} is held by run_all (/somewhere/plugins/guild-plugin)", text)
        self.assertIn(f"(pid {os.getpid()}, since ", text)
        self.assertIn(f", in {os.getcwd()})", text)
        self.assertIn("one heavy job at a time on this machine (tests/run_all, an end-to-end test module, "
                      "evalset run)", text)

    def test_released_when_closed_and_not_inherited(self):
        fd = pathsmod.take_heavy_job(self.lock, "a")
        self.assertFalse(os.get_inheritable(fd))
        os.close(fd)
        os.close(pathsmod.take_heavy_job(self.lock, "b"))
        self.assertEqual(pathsmod.heavy_job_holder(self.lock)["who"], "b")

    def test_wait_says_the_holder_once_then_takes_it(self):
        fd = self.hold("the first")
        said = []
        threading.Timer(0.3, lambda: os.close(fd)).start()
        got = pathsmod.take_heavy_job(self.lock, "the second", wait=True, say=said.append, poll_s=0.05)
        self.addCleanup(lambda: _close(got))
        self.assertEqual(len(said), 1)
        self.assertIn("is held by the first", said[0])
        self.assertEqual(pathsmod.heavy_job_holder(self.lock)["who"], "the second")

    def test_the_engine_home_is_made(self):
        lock = pathsmod.heavy_job_lock(os.path.join(self.home, "new-home"))
        os.close(pathsmod.take_heavy_job(lock, "a"))
        self.assertTrue(os.path.isfile(lock))


class RunAll(Base):
    def test_free_taken_and_given_to_every_job(self):
        ra = run_all_module()
        out = io.StringIO()
        fd, path, refused = ra.machine_lock({}, False, out, lock_path=self.lock)
        self.addCleanup(lambda: _close(fd))
        self.assertIsNone(refused)
        self.assertEqual(path, self.lock)
        self.assertTrue(pathsmod.heavy_job_holder(self.lock)["who"].startswith("run_all ("))
        work = os.path.join(self.home, "work")
        env = ra.job_env(work, "engine-0", [], path)
        self.assertEqual(env[pathsmod.HEAVY_JOB_ENV], self.lock)
        self.assertNotEqual(env["GLD_ENGINE_HOME"], self.home)          # the job's isolated home, not the machine's

    def test_held_by_another_not_started_with_the_holder_and_how_to_wait(self):
        ra = run_all_module()
        self.hold("end-to-end test module tests.test_e2e_stage3")
        fd, path, refused = ra.machine_lock({}, False, io.StringIO(), lock_path=self.lock)
        self.assertIsNone(fd)
        self.assertIn("run_all: not started — the heavy-job lock", refused)
        self.assertIn("held by end-to-end test module tests.test_e2e_stage3", refused)
        self.assertIn("or with --wait-lock to wait for it", refused)
        self.assertEqual(ra.EXIT_BUSY, 3)

    def test_wait_lock_waits(self):
        ra = run_all_module()
        fd0 = self.hold("evalset run r1")
        threading.Timer(0.3, lambda: os.close(fd0)).start()
        out = io.StringIO()
        real = pathsmod.take_heavy_job
        pathsmod.take_heavy_job = lambda *a, **k: real(*a, **dict(k, poll_s=0.05))
        self.addCleanup(setattr, pathsmod, "take_heavy_job", real)
        fd, _, refused = ra.machine_lock({}, True, out, lock_path=self.lock)
        self.addCleanup(lambda: _close(fd))
        self.assertIsNone(refused)
        self.assertIn("run_all: waiting — the heavy-job lock", out.getvalue())
        self.assertIn("held by evalset run r1", out.getvalue())

    def test_under_a_heavy_job_nothing_taken(self):
        ra = run_all_module()
        out = io.StringIO()
        fd, path, refused = ra.machine_lock({pathsmod.HEAVY_JOB_ENV: self.lock}, False, out,
                                            lock_path=os.path.join(self.home, "other.lock"))
        self.assertEqual((fd, path, refused), (None, self.lock, None))
        self.assertFalse(os.path.exists(os.path.join(self.home, "other.lock")))
        self.assertIn("held by the job that started this run", out.getvalue())

    def test_the_lock_of_the_engine_home_the_run_was_started_with(self):
        ra = run_all_module()
        fd, path, refused = ra.machine_lock({"GLD_ENGINE_HOME": self.home}, False, io.StringIO())
        self.addCleanup(lambda: _close(fd))
        self.assertEqual(path, self.lock)

    def test_heavy_run_note(self):
        ra = run_all_module()
        hr = pathsmod.heavy_run_lock(self.home)
        self.assertIsNone(ra.heavy_run_note({}, lock_path=hr))                       # no file: not held
        self.assertFalse(os.path.exists(hr))
        open(hr, "w").close()
        self.assertIsNone(ra.heavy_run_note({}, lock_path=hr))
        fd = pathsmod.take_heavy_job(hr, "an engine command")                        # any exclusive flock
        self.addCleanup(lambda: _close(fd))
        note = ra.heavy_run_note({}, lock_path=hr)
        self.assertIn(f"the engine's heavy-run lock {hr} is held now", note)


class EndToEndModules(Base):
    def test_every_e2e_module_takes_it_or_is_named_not_heavy(self):
        files = sorted("tests." + os.path.basename(p)[:-3] for p in glob.glob(os.path.join(ENGINE, "tests",
                                                                                       "test_e2e*.py")))
        self.assertEqual(sorted(heavyjob.MODULES + heavyjob.NOT_HEAVY), files)
        for m in files:
            with open(os.path.join(ENGINE, *m.split(".")) + ".py", encoding="utf-8") as f:
                text = f.read()
            self.assertEqual("setUpModule, tearDownModule = heavyjob.module_lock(__name__)" in text,
                             m in heavyjob.MODULES, m)

    def test_held_by_another_an_error_with_the_way_to_wait(self):
        self.hold("run_all (/x)")
        with self.assertRaises(RuntimeError) as c:
            heavyjob.take("tests.test_e2e_stage3", {}, lock_path=self.lock)
        self.assertIn("tests.test_e2e_stage3 not run — the heavy-job lock", str(c.exception))
        self.assertIn("held by run_all (/x)", str(c.exception))
        self.assertIn("GLD_HEAVY_JOB_WAIT=1", str(c.exception))

    def test_under_run_all_nothing_taken(self):
        self.assertIsNone(heavyjob.take("tests.test_e2e", {pathsmod.HEAVY_JOB_ENV: "/elsewhere/heavy-job.lock"},
                                        lock_path=self.lock))
        self.assertFalse(os.path.exists(self.lock))

    def test_free_taken_with_the_module_named(self):
        fd = heavyjob.take("tests.test_e2e", {}, lock_path=self.lock)
        self.addCleanup(lambda: _close(fd))
        self.assertEqual(pathsmod.heavy_job_holder(self.lock)["who"], "end-to-end test module tests.test_e2e")


class EvalsetRun(Base):
    def test_held_by_another_refused(self):
        self.hold("run_all (/x)")
        with self.assertRaisesRegex(evalrun.EvalRunError, "held by run_all \\(/x\\).*wait for it to end, then start"):
            evalrun.heavy_job(self.home, {}, "evalset run r2")
        self.assertIn("held by run_all (/x)", evalrun.heavy_job_busy(self.home, {}))

    def test_free_held_for_the_run(self):
        self.assertIsNone(evalrun.heavy_job_busy(self.home, {}))
        fd = evalrun.heavy_job(self.home, {}, "evalset run r2")
        self.addCleanup(lambda: _close(fd))
        self.assertEqual(pathsmod.heavy_job_holder(self.lock)["who"], "evalset run r2")

    def test_under_the_job_that_holds_the_same_file(self):
        self.hold("run_all (/x)")
        env = {pathsmod.HEAVY_JOB_ENV: self.lock}
        self.assertIsNone(evalrun.heavy_job(self.home, env, "evalset run r2"))
        self.assertIsNone(evalrun.heavy_job_busy(self.home, env))


if __name__ == "__main__":
    unittest.main()
