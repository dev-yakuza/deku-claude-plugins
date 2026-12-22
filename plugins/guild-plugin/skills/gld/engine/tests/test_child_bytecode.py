"""1.5.6 G1 E3: a test's child python never writes __pycache__ into the plugin.

`python3 -I` ignores every PYTHON* variable — PYTHONDONTWRITEBYTECODE too — so a child started with -I and without -B
writes the .pyc of every plugin module it imports beside it (gxengine/__pycache__, tools/…/__pycache__), whatever the
test run set (1.5.6 B §2-C: the shell suites that count .pyc in the plugin saw another run's). A child without -I
honours PYTHONDONTWRITEBYTECODE only when the caller set it, and run_all does not. So every python child a test starts
on a file carries -B. `-c` code is left as it is (the main script and the standard library only — nothing of the
plugin is cached), and so is a line that compares a product's argv (assert…: the product's own argv, not a child).

The product's own python children (the engine's detached engine, evalset run --detach, scan_engine, the role sessions'
gldq and the documented `python3 -I …/engine.py` commands) are not the tests' — design ops/v156-g1-report.md lists them.
"""

import glob
import os
import re
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))

PY_ARGV = re.compile(r'\[\s*(?:sys\.executable|"python3")\s*,\s*([^\]\n]*)')
"""A python argv list literal in a test → the rest of its line (the flags and the file)."""
SH_PY = re.compile(r"(?:^|[|;&(]\s*|\$\(\s*|exec\s+)python3((?:\s+-[A-Za-z]+)*)\s+(\S+)")
"""A shell test running python3 → (its flags, the next word). A shell suite sets PYTHONDONTWRITEBYTECODE itself (the
ones that count .pyc) or runs the gate's installed copy in a temp repository — only -I without -B escapes it."""


def argv_sites(text):
    """(line, why) of every python argv in a test's text that runs a file without -B."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(r"\bassert", line):
            continue
        for m in PY_ARGV.finditer(line):
            parts = [p.strip() for p in m.group(1).split(",")]
            flags = []
            for p in parts:
                if re.fullmatch(r'"-[A-Za-z]+"', p):
                    flags.append(p.strip('"'))
                    continue
                break
            else:
                continue                                       # flags only ([sys.executable, "-I"]) — no file
            if "-c" in flags or "-m" in flags:
                continue
            if not any("B" in f for f in flags):
                out.append((n, line.strip()))
    return out


def shell_sites(text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#") or re.match(r"\s*(has|hasfx|hasnt|not_has)\b", line):
            continue
        for m in SH_PY.finditer(line):
            flags, word = m.group(1).split(), m.group(2)
            if word in ("-c", "-") or "-c" in flags or "-I" not in flags:
                continue                                       # without -I the suite's PYTHONDONTWRITEBYTECODE holds
            if not any("B" in f for f in flags):
                out.append((n, line.strip()))
    return out


class TestChildren(unittest.TestCase):
    def test_every_python_child_of_an_engine_test_runs_with_B(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(ENGINE, "tests", "**", "*.py"), recursive=True)):
            with open(path, encoding="utf-8") as f:
                bad += [f"{os.path.relpath(path, ENGINE)}:{n}: {line}" for n, line in argv_sites(f.read())]
        self.assertEqual(bad, [], "add -B after -I (python -I ignores PYTHONDONTWRITEBYTECODE)")

    def test_every_python_child_of_a_plugin_test_runs_with_B(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(PLUGIN, "tests", "*"))):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            sites = argv_sites(text) if path.endswith(".py") else shell_sites(text) if path.endswith(".sh") else []
            bad += [f"tests/{os.path.basename(path)}:{n}: {line}" for n, line in sites]
        self.assertEqual(bad, [], "add -B (python -I ignores PYTHONDONTWRITEBYTECODE)")

    def test_run_all_gives_its_jobs_no_bytecode(self):
        """A child without -I (a test's python on a script, a tool's plain python3) honours the variable."""
        import shutil
        import sys
        import tempfile
        sys.path.insert(0, os.path.join(PLUGIN, "tests"))
        import run_all
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        self.assertEqual(run_all.job_env(work, "engine-0", [])["PYTHONDONTWRITEBYTECODE"], "1")

    def test_the_rule_catches_the_kind(self):
        self.assertEqual(len(argv_sites('p = run([sys.executable, "-I", ENGINE_PY, "status"])')), 1)
        self.assertEqual(len(argv_sites('p = run([sys.executable, os.path.join(SCRIPTS, "gldq"), x])')), 1)
        self.assertEqual(argv_sites('p = run([sys.executable, "-I", "-B", ENGINE_PY, "status"])'), [])
        self.assertEqual(argv_sites('p = run([sys.executable, "-I", "-c", "import time"])'), [])
        self.assertEqual(argv_sites('self.assertEqual(argv[:3], [sys.executable, "-I", ENGINE_PY])'), [])
        self.assertEqual(argv_sites('self.assertEqual(x, [sys.executable, "-I"])'), [])
        self.assertEqual(len(shell_sites('out="$(python3 -I "$ROOT/tools/promote/promote.py" build)"')), 1)
        self.assertEqual(shell_sites('exec python3 -I -B "$HERE/run_all.py" "$@"'), [])
        self.assertEqual(shell_sites("n=\"$(printf x | python3 -I -c 'import json')\""), [])


if __name__ == "__main__":
    unittest.main()
