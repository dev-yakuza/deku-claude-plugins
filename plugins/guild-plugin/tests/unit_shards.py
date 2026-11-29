#!/usr/bin/env python3
"""The engine unittest suite in shards — the same tests `engine_test.sh` discovers, split by TestCase class.

Run as `python3 -I -B tests/unit_shards.py <command> …` (standard library only; -B: no __pycache__ in the plugin).

  list                                  every test id the serial discover finds, one per line (the count check)
  plan  --shards N [--times F] [--modules M1,M2]
                                        the shard plan (JSON) — classes balanced by measured seconds (F, a
                                        times file a run wrote); a class F does not know weighs the median;
                                        --modules: only those test modules (affected.py)
  run   --plan P --shard K --out O [-v] run shard K of plan P; O gets the result JSON (counts, per-class and
                                        per-test seconds); exit 0 only when every test of the shard passed
  run   --all --out O                   the whole discover in one process, timed (the measuring run)
  merge --out F O1 O2 …                 one times file from shard results (the next plan balances with it)

Order: a shard runs its classes in the serial discover order, so a test sees the same predecessors within its
class as in the serial run. Class and module fixtures (setUpClass / setUpModule) run in every shard that holds a
class of that module — each shard is its own process, as `engine_test.sh` is.
"""
import argparse
import json
import os
import statistics
import sys
import time
import unittest

ENGINE = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "gld", "engine"))


def discover():
    """The suite `python3 -m unittest discover -s tests -t . -p 'test_*.py'` builds from ENGINE."""
    if ENGINE not in sys.path:
        sys.path.insert(0, ENGINE)
    os.chdir(ENGINE)
    return unittest.defaultTestLoader.discover("tests", pattern="test_*.py", top_level_dir=ENGINE)


def flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flatten(t)
        else:
            yield t


def class_key(test):
    c = type(test)
    return f"{c.__module__}.{c.__qualname__}"


def groups(suite):
    """[(class key, [tests])] in discover order."""
    out, index = [], {}
    for t in flatten(suite):
        k = class_key(t)
        if k not in index:
            index[k] = len(out)
            out.append((k, []))
        out[index[k]][1].append(t)
    return out


class TimedSuite(unittest.TestSuite):
    """One class's tests; the wall time of its run (setUpClass included; the previous class's tearDownClass too —
    unittest runs it when the next class starts) goes to `sink[key]`."""

    def __init__(self, key, tests, sink):
        super().__init__(tests)
        self.key, self.sink = key, sink

    def run(self, result, debug=False):
        t0 = time.monotonic()
        try:
            return super().run(result, debug)
        finally:
            self.sink[self.key] = self.sink.get(self.key, 0.0) + time.monotonic() - t0


class TimedResult(unittest.TextTestResult):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.test_seconds = {}
        self._t0 = None

    def startTest(self, test):
        self._t0 = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        if self._t0 is not None:
            self.test_seconds[test.id()] = round(time.monotonic() - self._t0, 3)


def cmd_list(_):
    for t in flatten(discover()):
        print(t.id())
    return 0


def load_times(path):
    if not path or not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f).get("class_seconds", {})


def cmd_plan(a):
    g = groups(discover())
    if a.modules is not None:                                            # affected.py: these test modules only
        want = {m for m in a.modules.split(",") if m}
        g = [(k, ts) for k, ts in g if k.rsplit(".", 1)[0] in want]
    times = load_times(a.times)
    known = [times[k] for k, _ in g if k in times]
    default = statistics.median(known) if known else 1.0
    weight = {k: times.get(k, default) for k, _ in g}
    n = max(1, a.shards)
    bins = [{"seconds": 0.0, "classes": []} for _ in range(n)]
    for k in sorted(weight, key=lambda k: (-weight[k], k)):          # longest first into the lightest shard
        b = min(bins, key=lambda b: b["seconds"])
        b["classes"].append(k)
        b["seconds"] += weight[k]
    order = {k: i for i, (k, _) in enumerate(g)}
    for b in bins:
        b["classes"].sort(key=order.__getitem__)
        b["seconds"] = round(b["seconds"], 1)
    json.dump({"tests": sum(len(ts) for _, ts in g), "classes": len(g), "shards": bins}, sys.stdout, indent=1)
    print()
    return 0


def run_suite(pairs, out_path, verbosity):
    sink = {}
    suite = unittest.TestSuite(TimedSuite(k, ts, sink) for k, ts in pairs)
    runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=verbosity, resultclass=TimedResult)
    t0 = time.monotonic()
    r = runner.run(suite)
    wall = time.monotonic() - t0
    module_seconds = {}
    for k, s in sink.items():
        m = k.rsplit(".", 1)[0]
        module_seconds[m] = module_seconds.get(m, 0.0) + s
    data = {
        "ok": r.wasSuccessful(),
        "tests_run": r.testsRun,
        "failures": len(r.failures), "errors": len(r.errors), "skipped": len(r.skipped),
        "expected_failures": len(r.expectedFailures), "unexpected_successes": len(r.unexpectedSuccesses),
        "failed_ids": sorted({t.id() for t, _ in r.failures + r.errors} | {t.id() for t in r.unexpectedSuccesses}),
        "skipped_ids": sorted(t.id() for t, _ in r.skipped),
        "wall_seconds": round(wall, 1),
        "class_seconds": {k: round(v, 3) for k, v in sink.items()},
        "module_seconds": {k: round(v, 3) for k, v in module_seconds.items()},
        "test_seconds": r.test_seconds,
    }
    with open(out_path, "w") as f:
        json.dump(data, f, indent=1)
    return 0 if r.wasSuccessful() else 1


def cmd_run(a):
    g = groups(discover())
    if a.all:
        pairs = g
    else:
        with open(a.plan) as f:
            plan = json.load(f)
        want = plan["shards"][a.shard]["classes"]
        have = dict(g)
        missing = [k for k in want if k not in have]
        if missing:
            print(f"unit_shards: the plan names classes discover no longer finds: {missing[:5]}", file=sys.stderr)
            return 2
        wanted = set(want)
        pairs = [(k, ts) for k, ts in g if k in wanted]
    return run_suite(pairs, a.out, 2 if a.verbose else 1)


def cmd_merge(a):
    classes = {}
    for p in a.results:
        with open(p) as f:
            classes.update(json.load(f).get("class_seconds", {}))
    with open(a.out, "w") as f:
        json.dump({"class_seconds": classes}, f, indent=1, sort_keys=True)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="unit_shards.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    pp = sub.add_parser("plan")
    pp.add_argument("--shards", type=int, required=True)
    pp.add_argument("--times")
    pp.add_argument("--modules", help="comma-separated test modules (tests.test_x) — only their classes")
    pr = sub.add_parser("run")
    pr.add_argument("--plan")
    pr.add_argument("--shard", type=int)
    pr.add_argument("--all", action="store_true")
    pr.add_argument("--out", required=True)
    pr.add_argument("-v", "--verbose", action="store_true")
    pm = sub.add_parser("merge")
    pm.add_argument("--out", required=True)
    pm.add_argument("results", nargs="+")
    a = p.parse_args(argv)
    if a.cmd == "run" and not a.all and (a.plan is None or a.shard is None):
        p.error("run needs --all or --plan and --shard")
    if a.cmd == "run":                                  # discover() changes directory: absolute paths first
        a.out = os.path.abspath(a.out)
        a.plan = a.plan and os.path.abspath(a.plan)
    if a.cmd == "plan" and a.times:
        a.times = os.path.abspath(a.times)
    return {"list": cmd_list, "plan": cmd_plan, "run": cmd_run, "merge": cmd_merge}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
