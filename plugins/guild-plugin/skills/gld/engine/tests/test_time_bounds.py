"""1.5.7 K1: no engine test guards speed with a wall-clock bound.

A time an engine test measures moves with the machine: test_knowledge_search's 5000 items took 1.18 s against a
0.8 s bound at load 31 with no change in the code (1.5.6 run_all-1). Speed is guarded by the work the code does,
counted (tests/helpers/workcount — lines a module executed, calls by name), and "it did not wait for X" by a fact
(the child X is still alive, the fake was ended by a signal, the limit that fired) — design ops/v156-a-report.md A2,
ops/v157-k-report.md.

Two rules over every test file of the engine:
  1. No speed clock: time.perf_counter / process_time / thread_time (and their _ns) and timeit exist to time code —
     a test that uses one is timing code.
  2. Every wall-clock upper bound left (`assertLess(time.monotonic() - t, N)`, `assertLess(elapsed, N)`) is in
     BOUNDS with why it stays: a liveness backstop whose alternative (the regression it catches) takes far longer
     than the bound, and whose bound is far above the time the step takes. A new one is added there on purpose — or,
     better, turned into a fact.
"""

import glob
import os
import re
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELF = os.path.abspath(__file__)

SPEED_CLOCK = re.compile(r"\b(?:perf_counter|process_time|thread_time)(?:_ns)?\s*\(|\btimeit\b")
UPPER_BOUND = re.compile(r"\bassert(?:Less|LessEqual)\(\s*(?:time\.(?:monotonic|time)\(\)\s*-|elapsed\b)"
                         r"|\bassert(?:Greater|GreaterEqual)\(\s*[0-9.]+\s*,\s*(?:time\.(?:monotonic|time)\(\)\s*-|elapsed\b)")

BOUNDS = {
    ("test_heavy_job.py", "self.assertLess(time.monotonic() - t0, 30)"):
        "30 s against a suite that ignores SIGTERM with grace 0.5; the 128+15 exit and the one 'did not stop within' line are facts (1.5.13 P X11)",
    ("test_replay_resume.py", '"the hanging claude did not hold the stop"'):
        "60 s against a 120 s hang; the exit code and the interrupted line are asserted too (1.5.6 B kept it)",
    ("test_fakes.py", "self.assertLess(time.time() - t0, 10)"):
        "times only killpg + wait of a fake already killed; its hang is the TimeoutExpired fact before it",
    ("test_sbx.py", "self.assertLess(time.monotonic() - t0, 40)"):
        "40 s against a 60 s hang with --timeout 2; the INCONCLUSIVE verdict and its 'timed out' reason are facts",
    ("test_session.py", '"waited for the escaped child"'):
        "15 s against the escaped child's 60 s; the fact is asserted after it (the child is still alive)",
    ("test_session.py", "self.assertLess(time.monotonic() - t, 20)"):
        "20 s against a 30 s hang with a 1 s no-output limit; killed == no-output is the fact",
    ("test_runner.py", '"waited for the escaped child instead of DRAIN_S"'):
        "8 s against the escaped child's 60 s (≈ 1 s idle); the child is still alive after it (fact)",
    ("test_runner.py", '"waited for the escaped child instead of the limit + DRAIN_S"'):
        "13 s against a 30 s leader and a 60 s escaped child (≈ 5.5 s idle: a 5 s limit, 1.5.9); the child is still "
        "alive after it (fact)",
}


def test_files():
    return sorted(p for p in glob.glob(os.path.join(ENGINE, "tests", "**", "*.py"), recursive=True)
                  if os.path.abspath(p) != SELF)


def speed_clock_sites(text):
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1)
            if SPEED_CLOCK.search(line) and not line.lstrip().startswith("#")]


def upper_bound_sites(text):
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1) if UPPER_BOUND.search(line)]


def pinned(name, line):
    return next((k for k in BOUNDS if k[0] == name and k[1] in line), None)


class Rules(unittest.TestCase):
    def test_the_rules_themselves(self):
        self.assertEqual(len(speed_clock_sites("t0 = time.perf_counter()\nx = time.process_time_ns()\n"
                                               "import timeit\n# perf_counter() in a comment\nt = time.monotonic()")),
                         3)
        self.assertEqual([n for n, _ in upper_bound_sites(
            "self.assertLess(time.monotonic() - t0, 8)\n"
            "self.assertLess(elapsed, 15, 'x')\n"
            "self.assertGreater(9, time.time() - t)\n"
            "self.assertLessEqual(time.time() - t, 2)\n"
            "self.assertGreaterEqual(time.monotonic() - start, 0.5)\n"       # a lower bound: load only lengthens it
            "self.assertLess(out.duration_s, out.queue_wait_s)\n"            # two measured times, no constant bound
            "deadline = time.monotonic() + 60\n")], [1, 2, 3, 4])


class EngineTests(unittest.TestCase):
    def test_no_test_uses_a_speed_clock(self):
        found = []
        for p in test_files():
            with open(p, encoding="utf-8") as f:
                found += [f"{os.path.relpath(p, ENGINE)}:{n} {line}" for n, line in speed_clock_sites(f.read())]
        self.assertEqual(found, [], "count the work instead (tests/helpers/workcount) — a time moves with the "
                                    "machine's load")

    def test_every_wall_clock_upper_bound_is_a_known_liveness_backstop(self):
        unknown, seen = [], set()
        for p in test_files():
            with open(p, encoding="utf-8") as f:
                for n, line in upper_bound_sites(f.read()):
                    key = pinned(os.path.basename(p), line)
                    if key is None:
                        unknown.append(f"{os.path.relpath(p, ENGINE)}:{n} {line}")
                    else:
                        seen.add(key)
        self.assertEqual(unknown, [], "a wall-clock upper bound fails on a loaded machine: assert a count (speed) or "
                                      "a fact (it did not wait) — or add it to BOUNDS with why it stays")
        self.assertEqual(sorted(set(BOUNDS) - seen), [], "BOUNDS names a bound no test has any more")


if __name__ == "__main__":
    unittest.main()
