#!/usr/bin/env python3
"""The guild-plugin tests a change can reach — for the loop while developing; the release still runs everything.

Usage: bash tests/affected.sh <base-ref> [--list] [run_all options…]
  Changed files = `git diff --name-only <base-ref>` (commits since it and the working tree) + untracked files, inside
  plugins/guild-plugin. Picked:
    engine unittest modules   a changed tests/test_*.py itself; every test module that imports a changed engine
                              module (gxengine/*, tests helpers, worlds) directly or through other modules
                              (the import graph, read with ast); every test module whose text names a changed
                              file (its file name, e.g. `convert_config.py`, `gate_precommit.py`, `leader.md`)
    shell tests               a changed tests/*_test.sh itself; every shell test whose text names a changed file;
                              when the engine's code changes (gxengine/*, engine.py), every shell test that runs
                              the engine (names engine.py / gxengine)
  Fail-safe — everything runs (run_all.sh) when: the base is unknown, a changed file reaches no test by either rule,
  a changed engine module does not parse, or the test tools themselves change (unit_shards.py, run_all.*,
  affected.*, engine_test.*, test_times.json).
  --list prints the choice (and why) without running it. Other options go to run_all.py (-j, --keep …).
"""
import ast
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)                                              # plugins/guild-plugin
ENGINE = os.path.join(ROOT, "skills", "gld", "engine")
TOOLS = {"tests/unit_shards.py", "tests/run_all.py", "tests/run_all.sh", "tests/affected.py", "tests/affected.sh",
         "tests/engine_test.sh", "tests/engine_test.py"}
IGNORED = {"tests/test_times.json"}                                       # measured seconds: no test reads them
RUNS_ENGINE = ("engine.py", "gxengine")


def git(*args):
    p = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True)
    return p.returncode, p.stdout


def changed_files(base):
    """Paths relative to ROOT of files changed since `base` (committed, staged, unstaged, untracked); None when the
    base is unknown."""
    rc, _ = git("rev-parse", "--verify", "-q", base + "^{commit}")
    if rc != 0:
        return None
    rc1, diff = git("diff", "--name-only", "--relative", base, "--", ".")          # both relative to ROOT
    rc2, new = git("ls-files", "--others", "--exclude-standard", "--", ".")
    if rc1 or rc2:
        return None
    return sorted({ln.strip() for ln in (diff + new).splitlines() if ln.strip()})


def module_name(path):
    """Dotted name of an engine Python file as the tests import it (cwd = ENGINE), else None."""
    rel = os.path.relpath(path, ENGINE).replace(os.sep, "/")
    if rel.startswith("..") or not rel.endswith(".py"):
        return None
    rel = rel[:-3]
    if rel.endswith("/__init__"):
        rel = rel[: -len("/__init__")]
    return rel.replace("/", ".")


def engine_py_files():
    for d, dirs, files in os.walk(ENGINE):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", "fixtures", "out", "decisions")]
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(d, f)


def imports_of(path, name):
    """Engine module names `path` (module `name`) imports. Raises SyntaxError."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    pkg = name if path.endswith("__init__.py") else name.rpartition(".")[0]
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                found.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg.split(".")
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                mod = ".".join([*base, node.module] if node.module else base)
            else:
                mod = node.module or ""
            found.add(mod)
            for a in node.names:                                            # from gxengine import driver
                found.add(f"{mod}.{a.name}")
    return found


def import_graph():
    """{module: set of engine modules it imports}, and the modules that did not parse."""
    files = {module_name(p): p for p in engine_py_files()}
    files.pop(None, None)
    graph, broken = {}, []
    for name, path in files.items():
        try:
            graph[name] = imports_of(path, name)          # unfiltered: a deleted module's users still reach it
        except SyntaxError:
            broken.append(name)
            graph[name] = set()
    return graph, files, broken


def reach(graph, start):
    """Every module that imports one of `start`, directly or through others (start included)."""
    users = {}
    for m, deps in graph.items():
        for d in deps:
            users.setdefault(d, set()).add(m)
    seen, todo = set(start), list(start)
    while todo:
        for u in users.get(todo.pop(), ()):
            if u not in seen:
                seen.add(u)
                todo.append(u)
    return seen


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def choose(changed):
    """(engine test modules, shell tests, reasons, full: str or None)."""
    graph, files, broken = import_graph()
    test_mods = sorted(m for m in files if m.startswith("tests.") and m.rsplit(".", 1)[-1].startswith("test_"))
    shells = sorted(f for f in os.listdir(HERE) if f.endswith("_test.sh") and f != "engine_test.sh")
    alltexts = {m: read(p) for m, p in files.items()}                       # every engine module, tests too
    texts = {m: alltexts[m] for m in test_mods}
    stexts = {s: read(os.path.join(HERE, s)) for s in shells}
    pick_m, pick_s, why = set(), set(), {}
    engine_rel = os.path.relpath(ENGINE, ROOT).replace(os.sep, "/") + "/"
    fixtures_rel = engine_rel + "tests/fixtures/"

    for rel in changed:
        if rel in IGNORED:
            continue
        if rel in TOOLS:
            return [], [], {}, f"the test tools changed ({rel})"
        base = os.path.basename(rel)
        mod = module_name(os.path.join(ROOT, rel))
        if mod in broken:
            return [], [], {}, f"{rel} does not parse"
        hits = []                                                           # (kind, item, reason) of this file
        if rel.startswith("tests/") and base.endswith("_test.sh"):
            hits.append(("s", base, "changed"))
        # seeds: the module itself + every engine module naming the file (a script run by path, a data file)
        seeds = {m for m, t in alltexts.items() if base in t} | ({mod} if mod else set())
        if rel.startswith(fixtures_rel):                                    # read by computed paths: the folder
            top = rel[len(fixtures_rel):].split("/")[0]
            seeds |= {m for m, t in texts.items() if f'"{top}"' in t or f"fixtures/{top}" in t}
            if not seeds:
                hits += [("m", m, "a fixture no test names — every engine test") for m in texts]
        elif rel.startswith(engine_rel) and not mod:                        # data, schemas: computed paths
            hits += [("m", m, f"engine data ({base}) — every engine test") for m in texts]
        reached = reach(graph, seeds)
        hits += [("m", m, "changed" if m == mod else f"reaches {base}") for m in sorted(reached) if m in texts]
        hits += [("s", s, f"names {base}") for s, t in stexts.items() if base in t]
        if any(m.startswith("gxengine") or m == "engine" for m in reached):
            hits += [("s", s, "runs the engine") for s, t in stexts.items() if any(k in t for k in RUNS_ENGINE)]
        if not hits:
            return [], [], {}, f"{rel} reaches no test by import or by name"
        for kind, item, reason in hits:
            (pick_m if kind == "m" else pick_s).add(item)
            why.setdefault(item, reason)
    return sorted(pick_m), sorted(pick_s), why, None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-"):
        print("usage: affected.sh <base-ref> [--list] [run_all options…]", file=sys.stderr)
        return 2
    base, rest = argv[0], argv[1:]
    listing = "--list" in rest
    rest = [x for x in rest if x != "--list"]
    changed = changed_files(base)
    if changed is None:
        mods, shs, why, full = [], [], {}, f"the base {base!r} is no commit here"
    elif not changed:
        print(f"affected: nothing changed since {base} in plugins/guild-plugin")
        return 0
    else:
        mods, shs, why, full = choose(changed)
    print(f"affected: {len(changed or [])} changed file(s) since {base}")
    for c in changed or []:
        print(f"  changed  {c}")
    if full:
        print(f"affected: everything — {full} (fail-safe)")
        run = [] if listing else rest
    else:
        for m in mods:
            print(f"  engine   {m}  ({why[m]})")
        for s in shs:
            print(f"  shell    {s}  ({why[s]})")
        if not mods and not shs:
            print("affected: no test reaches these files")
            return 0
        run = ["--modules", ",".join(mods), "--shell-tests", ",".join(shs)] + rest
    if listing:
        return 0
    sys.path.insert(0, HERE)
    import run_all
    return run_all.main(run)


if __name__ == "__main__":
    sys.exit(main())
