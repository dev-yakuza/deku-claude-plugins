"""1.5.6 G1 E3: a test's child python never writes __pycache__ into the plugin.

`python3 -I` ignores every PYTHON* variable — PYTHONDONTWRITEBYTECODE too — so a child started with -I and without -B
writes the .pyc of every plugin module it imports beside it (gxengine/__pycache__, tools/…/__pycache__), whatever the
test run set (1.5.6 B §2-C: the shell suites that count .pyc in the plugin saw another run's). A child without -I
honours PYTHONDONTWRITEBYTECODE only when the caller set it, and run_all does not. So every python child a test starts
on a file carries -B. `-c` code written inline as a plain string literal that names neither gxengine nor sys.path is
left as it is (the standard library only — nothing of the plugin is cached); 1.5.13 P E3b: `-c` code held in a name
(or an f-string) carries -B too — test_lifecycle's line-buffer child imported gxengine.lifecycle with `-I -c code`
and left gxengine/__pycache__ (13 files) in the plugin. A line that compares a product's argv (assert…: the product's
own argv, not a child) is left as it is.

The product's own python children (the engine's detached engine, evalset run --detach, scan_engine, the gate and
ledger children, the plugin check scripts' command line, sbx's stand-in human — ops/v156-g1-report.md §3-3) carry -B
too since 1.5.13 P E3b: `test_every_python_child_of_the_product_runs_with_B` holds the product's argv lists to it.

The written lines (1.5.13 P E3c, narrowed by P2): a line that runs engine.py stays `python3 -I <…>/engine.py` — the
form of 1.5.12 and before, the prefix a person's sandbox.excludedCommands or "don't ask again" rule lists — because
engine.py turns bytecode off itself before any gxengine import (a `-B` there does nothing and would ask that person
once more); every other written `python3 -I` (gldq's and the scripts' / tools' shebangs and usage lines) carries -B.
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


def argv_sites(text, prefix_ok=False):
    """(line, why) of every python argv in a test's text that runs a file without -B. `prefix_ok` (an engine test):
    `-X pycache_prefix=<a folder>` sends the child's bytecode to that folder, not beside the plugin."""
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
            else:                                              # flags only: a prefix for children ([*PY, script])
                if "-I" in flags and not any("B" in f for f in flags):
                    out.append((n, line.strip()))
                continue
            if "-m" in flags:
                continue
            if prefix_ok and flags[-1:] == ["-X"] and re.match(r"""f?["']pycache_prefix=[^"'\s]""", parts[len(flags)]):
                continue                                       # its bytecode goes to that folder, not the plugin
            if "-c" in flags:
                code = parts[len(flags)]
                if code[:1] in "\"'" and "gxengine" not in code and "sys.path" not in code:
                    continue                                   # inline standard-library code

            if not any("B" in f for f in flags):
                out.append((n, line.strip()))
    return out


ARGS_I = re.compile(r'"args"\s*:\s*\[\s*"-I"\s*,(?!\s*"-B")')
"""The args of a configured command (an MCP server's) that start python with -I and no -B after it."""


def args_sites(text):
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1) if ARGS_I.search(line)]


def product_files():
    """The plugin's own python files: skills/ and tools/, without any tests/ folder."""
    out = []
    for top in ("skills", "tools"):
        for path in glob.glob(os.path.join(PLUGIN, top, "**", "*.py"), recursive=True):
            if f"{os.sep}tests{os.sep}" not in path:
                out.append(path)
    return sorted(out)


DOC_PY = re.compile(r"python3((?:[ \t]+-[A-Za-z]+)+)([ \t]*\n?[ \t]*)")
"""A written `python3 -…` → (its flags, the space after them); what it runs follows."""
ENGINE_AT = re.compile(r"""(?:<<?[^<>\n]*>>?|[^\s`'"<])*/engine\.py(?!\w)|engine\.py(?!\w)|\{engine(?:_py)?\}"""
                       r"""|"?\$\{?ENGINE(?:_PY)?\b|<this file>""")
"""What a line that runs engine.py names after the flags: a path ending in engine.py (placeholders with spaces in them,
a pattern's `:*` after it), the bare name, a name it is formatted from (humanevidence's `{engine_py}`, a shell
`$ENGINE`), engine.py's own `<this file>`."""
DOC_KEEP = {
    "skills/gld/engine/gxengine/render.py": ('"python3 -I {plugin_root}/"',),
    "skills/gld/engine/gxengine/lifecycle.py": ('f"python3 -I {script}:*"',),
    "skills/gld/engine/README.md": ("`python3 -I`. Entry:",),
    "skills/gld/engine/gxengine/__init__.py": ("run with `python3 -I`.",),
    "skills/gld/engine/engine.py": ("#!/usr/bin/env -S python3 -I\n",),
}
"""What stays `python3 -I` without an engine.py word after it: render's role-session hook lines (in the role canary
key — E3b), the engine's own pattern (`{script}` is engine.py), engine.py's own shebang and the two words that say
how the engine runs."""


def doc_sites(rel, text):
    """(line, why) of every written `python3 -I` of a shipped file against the rule (DOC_KEEP taken out first)."""
    for k in DOC_KEEP.get(rel, ()):
        text = text.replace(k, "\n" * k.count("\n"))                # the line numbers after it stay
    out = []
    for m in DOC_PY.finditer(text):
        flags = m.group(1).split()
        if not any("I" in f for f in flags):
            continue
        n = text.count("\n", 0, m.start()) + 1
        engine, with_b = bool(ENGINE_AT.match(text, m.end())), any("B" in f for f in flags)
        if engine and (m.group(1) != " -I" or not re.fullmatch(r" |\n[ \t]*", m.group(2))):   # a markdown line break
            out.append((n, "engine.py: write `python3 -I <…>/engine.py` (engine.py turns bytecode off itself)"))
        elif not engine and not with_b:
            out.append((n, "write `python3 -I -B` (python -I ignores PYTHONDONTWRITEBYTECODE)"))
    return out


def shipped_text_files():
    """The shipped plugin's text: skills/gld/**/*.md and *.py outside tests/, the extensionless scripts (gldq), and
    tools/ the same way (sbx, promote — their *.md, *.py and the extensionless files of a bin/ or scripts/ folder)."""
    out = []
    for top in (os.path.join("skills", "gld"), "tools"):
        for path in glob.glob(os.path.join(PLUGIN, top, "**", "*"), recursive=True):
            if f"{os.sep}tests{os.sep}" in path or "__pycache__" in path or not os.path.isfile(path):
                continue
            if path.endswith((".md", ".py")) or os.path.basename(os.path.dirname(path)) in ("scripts", "bin") and \
                    "." not in os.path.basename(path):
                out.append(path)
    return sorted(out)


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
                bad += [f"{os.path.relpath(path, ENGINE)}:{n}: {line}" for n, line in argv_sites(f.read(), True)]
        self.assertEqual(bad, [], "add -B after -I (python -I ignores PYTHONDONTWRITEBYTECODE)")

    def test_every_python_child_of_a_plugin_test_runs_with_B(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(PLUGIN, "tests", "*"))):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            sites = argv_sites(text) if path.endswith(".py") else shell_sites(text) if path.endswith(".sh") else []
            bad += [f"tests/{os.path.basename(path)}:{n}: {line}" for n, line in sites]
        self.assertEqual(bad, [], "add -B (python -I ignores PYTHONDONTWRITEBYTECODE)")

    def test_every_python_child_of_the_product_runs_with_B(self):
        """1.5.13 P E3b: the plugin's own code (skills/, tools/ — not their tests) starts no python child on a file
        with -I and without -B: an argv list, the args of a configured command (sbx's human-mcp.json) and the plugin
        check scripts' command line."""
        bad = []
        for path in product_files():
            with open(path, encoding="utf-8") as f:
                text = f.read()
            rel = os.path.relpath(path, PLUGIN)
            bad += [f"{rel}:{n}: {line}" for n, line in argv_sites(text) + args_sites(text)]
        self.assertEqual(bad, [], "add -B after -I (python -I ignores PYTHONDONTWRITEBYTECODE)")
        from gxengine import runner
        line = runner.plugin_command_line("ac-format", PLUGIN, 1)
        self.assertTrue(line.startswith("python3 -I -B "), line)

    def test_every_documented_python_command_runs_with_B(self):
        """1.5.13 P E3c / P2: every `python3 -I …` the shipped skill writes — a command file, an atom, the engine
        README, a docstring, a printed line, a script's shebang (gldq's is what a code-mode role session runs) — carries
        -B, except a line that runs engine.py: that one is `python3 -I <…>/engine.py` exactly (engine.py turns bytecode
        off itself — test_engine_py_writes_no_bytecode_without_B), the prefix of the engine's own sandbox pattern
        (lifecycle.engine_command_pattern). Left as they are (DOC_KEEP): the role sessions' hook lines (render — E3b: the
        canary key), the pattern's own format, engine.py's own shebang and the words that say how the engine runs."""
        bad = []
        for path in shipped_text_files():
            rel = os.path.relpath(path, PLUGIN)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            bad += [f"{rel}:{n}: {why}" for n, why in doc_sites(rel, text)]
        self.assertEqual(bad, [])
        for rel, keep in DOC_KEEP.items():
            with open(os.path.join(PLUGIN, rel), encoding="utf-8") as f:
                text = f.read()
            self.assertEqual([k for k in keep if k not in text], [], f"{rel}: a DOC_KEEP entry no longer there")

    def test_the_documented_engine_lines_are_the_sandbox_pattern_prefix(self):
        """The engine's self-check hint names `lifecycle.engine_command_pattern`; a command file's engine line is the
        same words with <<SKILL_DIR>> for <plugin>/skills/gld — so a person who listed it is never asked again."""
        from gxengine import lifecycle
        prefix = lifecycle.engine_command_pattern("/R")[:-len(":*")].replace("/R/skills/gld", "<<SKILL_DIR>>")
        self.assertEqual(prefix, "python3 -I <<SKILL_DIR>>/engine/engine.py")
        lines = 0
        for path in glob.glob(os.path.join(PLUGIN, "skills", "gld", "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for m in re.finditer(r"python3\S*((?:\s+-[A-Za-z]+)*)\s+<<SKILL_DIR>>/engine/engine\.py", text):
                lines += 1                                     # a line broken after -I (two in 1.5.12) reads as one
                self.assertEqual(re.sub(r"\n[ \t]*", " ", m.group(0)), prefix, os.path.relpath(path, PLUGIN))
        self.assertGreater(lines, 200)

    def test_engine_py_writes_no_bytecode_without_B(self):
        """engine.py sets sys.dont_write_bytecode before any gxengine import, so `python3 -I engine.py` caches nothing
        of the plugin (measured into a pycache_prefix, which mirrors the source path — nothing is written beside the
        plugin either way, and the standard library python loads before engine.py's first line is not the plugin's;
        the control, the same import without engine.py, does cache the plugin's modules there)."""
        import subprocess
        import sys
        import tempfile
        with open(os.path.join(ENGINE, "engine.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertLess(src.index("sys.dont_write_bytecode = True"), src.index("from gxengine"))

        def plugin_cached(cache):
            mirror = os.path.join(cache, os.path.realpath(ENGINE).lstrip(os.sep))
            return sorted(f for _, _, fs in os.walk(mirror) for f in fs)

        with tempfile.TemporaryDirectory() as cache:
            p = subprocess.run([sys.executable, "-I", "-X", f"pycache_prefix={cache}", os.path.join(ENGINE, "engine.py"),
                                "--help"], capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(plugin_cached(cache), [])
        with tempfile.TemporaryDirectory() as cache:
            code = f"import sys; sys.path.insert(0, {os.path.realpath(ENGINE)!r}); from gxengine import cli"
            p = subprocess.run([sys.executable, "-I", "-X", f"pycache_prefix={cache}", "-c", code],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotEqual(plugin_cached(cache), [], "the control caches")

    def test_the_tests_read_the_documented_commands_in_their_form(self):
        """1.5.13 P2: a test that parses the documented engine lines (`python3 -I <<SKILL_DIR>>/engine/engine.py …`)
        with the `-I -B` form of 1.5.13's development would find none and pass on nothing."""
        old = re.compile(r"python3 -I(?:\s|\\s[+*]?)+-B(?:\s|\\s[+*]?)+" + "<<SKILL_DIR>>/engine/engine")
        bad = []
        for path in sorted(glob.glob(os.path.join(ENGINE, "tests", "**", "*.py"), recursive=True)
                           + glob.glob(os.path.join(PLUGIN, "tests", "*"))):
            if os.path.isfile(path) and os.path.realpath(path) != os.path.realpath(__file__):
                with open(path, encoding="utf-8") as f:
                    bad += [f"{os.path.relpath(path, PLUGIN)}:{n}" for n, line in enumerate(f, 1) if old.search(line)]
        self.assertEqual(bad, [])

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
        self.assertEqual(len(argv_sites('spawn([sys.executable, "-I", "-c", code], log, rc)')), 1)
        self.assertEqual(len(argv_sites('spawn([sys.executable, "-I", "-c", f"import x{y}"], log, rc)')), 1)
        self.assertEqual(len(argv_sites('run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, d)"])')), 1)
        self.assertEqual(argv_sites('spawn([sys.executable, "-I", "-B", "-c", code], log, rc)'), [])
        self.assertEqual(argv_sites('self.assertEqual(argv[:3], [sys.executable, "-I", ENGINE_PY])'), [])
        self.assertEqual(argv_sites('self.assertEqual(x, [sys.executable, "-I"])'), [])
        self.assertEqual(len(argv_sites('PY = [sys.executable, "-I"]')), 1)            # run([*PY, script]) later
        self.assertEqual(argv_sites('PY = [sys.executable, "-I", "-B"]'), [])
        self.assertEqual(argv_sites('run([sys.executable, "-I", "-X", f"pycache_prefix={d}", ENGINE_PY])', True), [])
        self.assertEqual(len(argv_sites('run([sys.executable, "-I", "-X", f"pycache_prefix={d}", ENGINE_PY])')), 1)
        self.assertEqual(len(argv_sites('run([sys.executable, "-I", "-X", "pycache_prefix=", ENGINE_PY])', True)), 1)
        self.assertEqual(len(argv_sites('run([sys.executable, "-I", "-X", "utf8", ENGINE_PY])', True)), 1)
        self.assertEqual(len(args_sites('"args": ["-I", HUMAN, "--repo", repo]')), 1)
        self.assertEqual(args_sites('"args": ["-I", "-B", HUMAN, "--repo", repo]'), [])
        self.assertEqual(len(shell_sites('out="$(python3 -I "$ROOT/tools/promote/promote.py" build)"')), 1)
        self.assertEqual(shell_sites('exec python3 -I -B "$HERE/run_all.py" "$@"'), [])
        self.assertEqual(shell_sites("n=\"$(printf x | python3 -I -c 'import json')\""), [])
        R = "skills/gld/x.md"
        self.assertEqual(doc_sites(R, "`python3 -I <<SKILL_DIR>>/engine/engine.py status --repo R`"), [])
        self.assertEqual(doc_sites(R, "read it with `python3 -I\n<<SKILL_DIR>>/engine/engine.py flow status`"), [])
        self.assertEqual(doc_sites(R, "- read it with `python3 -I\n  <<SKILL_DIR>>/engine/engine.py flow status`"), [])
        self.assertEqual(doc_sites(R, "`python3 -I <<SKILL_DIR>>/engine/engine.py:*`"), [])
        self.assertEqual(doc_sites(R, 'return f"python3 -I {engine_py} evidence run"'), [])
        self.assertEqual(len(doc_sites(R, "`python3 -I -B <<SKILL_DIR>>/engine/engine.py status`")), 1)
        self.assertEqual(len(doc_sites(R, "`python3 -I -B <plugin>/skills/gld/engine/engine.py dev`")), 1)
        self.assertEqual(len(doc_sites(R, "#!/usr/bin/env -S python3 -I -B\n")), 0)
        self.assertEqual(len(doc_sites(R, "#!/usr/bin/env -S python3 -I\n")), 1)        # gldq's: not engine.py
        self.assertEqual(len(doc_sites(R, "`python3 -I <plugin root>/skills/gld/engine/scripts/gldq`")), 1)
        self.assertEqual(doc_sites(R, "`python3 -I -B tools/gen_contracts.py --check`"), [])
        self.assertEqual(len(doc_sites(R, "`python3 -I tools/scan_engine.py`")), 1)     # a name that ends in engine.py
        self.assertEqual(len(doc_sites(R, "run with `python3 -I`.")), 1)
        self.assertEqual(len(doc_sites(R, "`python3 -IB <plugin>/skills/gld/engine/engine.py dev`")), 1)
        self.assertEqual(len(doc_sites(R, "`python3 -I -B <plugin root>/skills/gld/engine/engine.py dev`")), 1)
        self.assertEqual(doc_sites(R, "`python3 -I <plugin root>/skills/gld/engine/engine.py dev`"), [])
        self.assertEqual(len(doc_sites(R, 'python3 -I -B "$ENGINE" status')), 1)
        self.assertEqual(len(doc_sites(R, "python3 -I -B {engine} status")), 1)
        self.assertEqual(len(doc_sites(R, "`python3  -I <<SKILL_DIR>>/engine/engine.py status`")), 1)
        self.assertEqual(len(doc_sites(R, "`python3 -I  <<SKILL_DIR>>/engine/engine.py status`")), 1)
        self.assertEqual(len(doc_sites(R, "python3 -IB tools/gen_contracts.py")), 0)
        self.assertEqual(len(doc_sites(R, "python3 -I $P/tools/sbx/sbx.py list")), 1)
        self.assertEqual(doc_sites(R, "`python3 -I engine.py <command>`"), [])


if __name__ == "__main__":
    unittest.main()
