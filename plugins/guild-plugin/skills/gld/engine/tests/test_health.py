"""1.4.0 H1-2: gxengine/health.py — the code health of a tree, pure (v140/h1-method-health-design.md §2, §9).

Synthetic texts only: import edges of dart / ts / python, an alias as an unknown edge, barrels, cycles (SCC), the test
link by import and by name pair, data-like exclusion, the score and its tie order, the change frequency of a git log
text, the trend window and the rule check.
"""

import copy
import re
import unittest

from gxengine import health, schema as S


def diff_of(files):
    """The empty-tree diff of {path: text}."""
    out = []
    for path, text in files.items():
        lines = text.split("\n")
        out.append(f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
                   f"@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{l}\n" for l in lines))
    return "".join(out)


META = {"repo": "o/n", "ref": "origin/HEAD", "sha": "a" * 40, "date": "2026-12-09", "scanned_at": "2026-12-09T00:00:00Z",
        "seconds": 0.5}


def body(n, indent="  "):
    return "\n".join(f"{indent}x{i} = {i} + y;" for i in range(n))


class Rule(unittest.TestCase):
    def test_the_plugin_rule_loads(self):
        rule = health.load_rule()
        self.assertEqual(rule["caps"]["open"], 2)
        self.assertEqual(set(rule["trend"]["min_delta"]), set(health.TREND_METRICS))
        self.assertTrue(health.fix_subject().match("fix(app): x"))

    def test_bad_rules_are_refused(self):
        rule = health.load_rule()
        for change in (lambda r: r.update(format=2), lambda r: r.pop("caps"), lambda r: r["weights"].pop("fixes"),
                       lambda r: r["caps"].update(open=-1), lambda r: r.update(exclude=["/abs"]),
                       lambda r: r["trend"].update(base_to_days=100), lambda r: r["data_like"].update(data_ratio=2),
                       lambda r: r.update(shortcut_bonus=-1), lambda r: r.pop("shortcut_bonus")):
            bad = copy.deepcopy(rule)
            change(bad)
            with self.subTest(bad=bad):
                with self.assertRaises(health.HealthError):
                    health.check_rule(bad)


class Imports(unittest.TestCase):
    FILES = {"lib/a.dart", "lib/b/c.dart", "pkg/lib/d.dart", "src/x.ts", "src/y/index.ts", "src/z.tsx",
             "app/__init__.py", "app/m.py", "app/sub/__init__.py", "app/sub/n.py", "tools/t.py"}

    def test_dart(self):
        packages = health.dart_packages({"pubspec.yaml": "name: app\n", "pkg/pubspec.yaml": "name: other\n"})
        self.assertEqual(packages, {"app": "", "other": "pkg"})
        text = ("import 'dart:io';\nimport 'package:app/b/c.dart';\nimport 'package:flutter/material.dart';\n"
                "export 'b/c.dart';\nimport 'package:other/d.dart';\nimport 'package:app/env/env.dart';\n")
        got, unknown = health.imports("lib/a.dart", "dart", text, self.FILES, packages)
        self.assertEqual((got, unknown), ({"lib/b/c.dart", "pkg/lib/d.dart"}, 1))

    def test_ts_relative_index_and_alias(self):
        text = ("import { a } from './y';\nimport z from \"./z\";\nimport x from '@/lib/x';\nimport react from 'react';\n"
                "import {\n  q,\n} from '@scope/pkg';\nconst m = require('./missing');\n")
        got, unknown = health.imports("src/x.ts", "ts", text, self.FILES, {})
        self.assertEqual(got, {"src/y/index.ts", "src/z.tsx"})
        self.assertEqual(unknown, 2)                                 # the alias and the missing relative file

    def test_python(self):
        text = "from . import sub\nfrom .sub import n\nimport os\nfrom app import (\n    m as mm,\n)\n"
        got, _ = health.imports("app/m.py", "python", text, self.FILES, {})
        self.assertEqual(got, {"app/sub/__init__.py", "app/sub/n.py"})
        got, _ = health.imports("tools/t.py", "python", "import app.sub.n\nfrom app import m\n", self.FILES, {})
        self.assertEqual(got, {"app/sub/n.py", "app/m.py"})

    def test_other_languages_have_no_table(self):
        self.assertEqual(health.imports("a.kt", "code", "import a.b.C", self.FILES, {}), (set(), 0))


class Graph(unittest.TestCase):
    def test_sccs(self):
        edges = {"a": ["b"], "b": ["c"], "c": ["a", "d"], "d": [], "e": ["f"], "f": ["e"], "g": ["g"]}
        self.assertEqual(health.sccs(edges), [["a", "b", "c"], ["e", "f"]])
        self.assertEqual(health.sccs({}), [])

    def test_barrel(self):
        self.assertTrue(health.is_barrel("dart", "library x;\nexport 'a.dart';\nexport 'b.dart';\n"))
        self.assertTrue(health.is_barrel("ts", "// re-exports\nexport * from './a';\nexport { b } from './b';\n"))
        self.assertTrue(health.is_barrel("python", "from .a import *\nfrom .b import thing\n"))
        self.assertFalse(health.is_barrel("dart", "import 'a.dart';\n"))           # imports only: no re-export
        self.assertFalse(health.is_barrel("dart", "export 'a.dart';\nvoid f() {}\n"))
        self.assertFalse(health.is_barrel("code", "export a"))
        self.assertEqual(health.through_barrels({"w.dart", "x.dart"}, {"w.dart": ["y.dart", "v.dart"],
                                                                       "v.dart": ["z.dart"]}, {"w.dart", "v.dart"}),
                         {"x.dart", "y.dart", "z.dart"})


class TestLink(unittest.TestCase):
    def test_import_name_pair_and_unknown(self):
        prod = {"lib/a.dart": "dart", "lib/b.dart": "dart", "src/c.ts": "ts", "app/d.py": "python", "x/E.kt": "code",
                "x/F.kt": "code"}
        tests = ["test/a_test.dart", "test/other_test.dart", "src/c.test.ts", "tests/test_d.py", "x/ETest.kt"]
        edges = {"test/other_test.dart": {"lib/b.dart"}}
        self.assertEqual(health.test_links(prod, tests, edges),
                         {"lib/a.dart": "tested", "lib/b.dart": "tested", "src/c.ts": "tested", "app/d.py": "tested",
                          "x/E.kt": "tested", "x/F.kt": "unknown"})
        self.assertEqual(health.test_links({"lib/z.dart": "dart"}, [], {}), {"lib/z.dart": "untested"})


class Churn(unittest.TestCase):
    def test_changes_fixes_and_big_commits(self):
        log = ("\x1e" + "1" * 40 + "\x1ffeat: add a\n\nlib/a.dart\nlib/b.dart\n"
               "\x1e" + "2" * 40 + "\x1ffix(app): a again\n\nlib/a.dart\n"
               "\x1e" + "3" * 40 + "\x1fchore: format\n\n" + "".join(f"f{i}.dart\n" for i in range(5)))
        got = health.churn(log, 4, health.fix_subject())
        self.assertEqual(got, {"lib/a.dart": {"changes": 2, "fixes": 1}, "lib/b.dart": {"changes": 1, "fixes": 0}})
        self.assertEqual(health.churn("", 4, health.fix_subject()), {})


class Percentiles(unittest.TestCase):
    def test_zero_none_and_ties(self):
        got = health.percentiles({"a": 0, "b": 5, "c": 5, "d": 10, "e": None})
        self.assertEqual(got, {"a": 0.0, "b": 0.75, "c": 0.75, "d": 1.0, "e": None})


class Snapshot(unittest.TestCase):
    def tree(self):
        long_fn = "void big() {\n" + body(60) + "\n}"
        return {
            "pubspec.yaml": "name: app\n",
            "lib/a.dart": "import 'package:app/b.dart';\n" + long_fn,
            "lib/b.dart": "import 'a.dart';\nvoid small() {\n  return;\n}",
            "lib/c.dart": "void c() {\n  return;\n}",
            "lib/all.dart": "export 'a.dart';\nexport 'c.dart';",
            "test/c_test.dart": "import 'package:app/all.dart';\nvoid main() {\n  c();\n}",
            "android/Main.kt": "fun main() {\n    println(1)\n}",
            "lib/data.dart": "const data = [\n" + "\n".join(f"  {{'k': {i}}}," for i in range(30)) + "\n];",
            ".claude/guild/gates/x.py": "def f():\n    return 1\n",
            "lib/gen.g.dart": "// GENERATED CODE - DO NOT MODIFY\nvoid g() {}",
            "README.md": "# x",
        }

    def snap(self, **kw):
        files = self.tree()
        return health.snapshot(diff_of(files), rule=health.load_rule(), meta=META, tree=set(files), **kw)

    def test_shape_cycle_links_and_exclusions(self):
        s = self.snap(changes={"lib/a.dart": {"changes": 4, "fixes": 2}, "lib/b.dart": {"changes": 1, "fixes": 0}},
                      review={"lib/b.dart": 2}, direct_deps=3)
        S.validate(s, "health-snapshot")
        by = {f["path"]: f for f in s["files"]}
        self.assertEqual(s["cycles"], [["lib/a.dart", "lib/b.dart"]])
        self.assertEqual((by["lib/a.dart"]["cycle"], by["lib/c.dart"]["cycle"], by["android/Main.kt"]["cycle"]),
                         (True, False, None))
        self.assertEqual(by["lib/c.dart"]["tested"], "tested")                    # through the barrel
        self.assertEqual(by["lib/a.dart"]["tested"], "tested")                    # the barrel re-exports it too
        self.assertEqual(by["lib/b.dart"]["tested"], "untested")
        self.assertEqual(by["android/Main.kt"]["tested"], "unknown")
        self.assertEqual((by["android/Main.kt"]["functions"], by["android/Main.kt"]["fan_in"]), (None, None))
        self.assertEqual((by["lib/a.dart"]["long_functions"], by["lib/a.dart"]["function_len_max"]), (1, 62))
        self.assertEqual(s["excluded"]["rule"], [".claude/guild/gates/x.py"])
        self.assertEqual((s["excluded"]["generated"], s["excluded"]["barrel"]), (1, ["lib/all.dart"]))
        self.assertNotIn("test/c_test.dart", by)
        t = s["totals"]
        self.assertEqual((t["prod_files"], t["test_files"], t["import_cycles"], t["untested_files"], t["unknown_files"],
                          t["direct_deps"], t["long_functions"]), (len(by), 1, 1, 2, 1, 3, 1))
        self.assertEqual(s["files"][0]["path"], "lib/a.dart")                     # complexity x churn + fixes

    def test_score_ties_sort_by_path_and_untested_counts(self):
        s = self.snap()
        zero = [f["path"] for f in s["files"] if f["score"] == 0]
        self.assertEqual(zero, sorted(zero))
        w = health.load_rule()["weights"]["untested"]
        self.assertEqual({f["path"]: f["score"] for f in s["files"] if f["tested"] == "untested"},
                         {"lib/b.dart": w, "lib/data.dart": w})

    def test_data_like(self):
        rule = health.load_rule()
        rule["data_like"] = {"function_lines": 10, "data_ratio": 0.6}
        data = "const t = () => {\n  return [\n" + "\n".join(f"    {{'a': {i}, 'b': 'x'}}," for i in range(20)) \
            + "\n  ];\n};"
        code = "const t = () => {\n" + body(20) + "\n};"
        s = health.snapshot(diff_of({"src/data.ts": data, "src/code.ts": code}), rule=rule, meta=META)
        self.assertEqual(s["excluded"]["data_like"], ["src/data.ts"])
        self.assertEqual([f["path"] for f in s["files"]], ["src/code.ts"])

    def test_deterministic(self):
        self.assertEqual(self.snap(), self.snap())

    def test_shortcuts(self):
        """1.4.1 lean ②: the `shortcut: <limit>, <when to revisit>` comments of the code files complexity reads —
        test code too, the rule's exclude, markdown and generated files left out; no condition → revisit null;
        prose, a URL or a number's comma is no marker / no split."""
        files = dict(self.tree())
        files["lib/c.dart"] = ("void c() {\n  // shortcut: whole list in memory, more than 1,000 items -> a query\n"
                               "  return; /* shortcut: no retry */\n}")
        files["test/c_test.dart"] += "\n// shortcut: fixed clock"
        files["src/q.py"] = ("x = 1  # shortcut: one process only, a second worker\ny = 'see http://shortcut:8080'\n"
                             "z = 2  # a shortcut: is mentioned here\n")
        files["README.md"] = "# x\n<!-- shortcut: docs, never -->\n// shortcut: in prose"
        files[".claude/guild/gates/x.py"] += "# shortcut: harness, never\n"
        files["lib/gen.g.dart"] += "\n// shortcut: generated, never"
        s = health.snapshot(diff_of(files), rule=health.load_rule(), meta=META, tree=set(files))
        S.validate(s, "health-snapshot")
        self.assertEqual(s["shortcuts"], {"count": 4, "no_trigger": 2, "items": [
            {"path": "lib/c.dart", "line": 2, "limit": "whole list in memory",
             "revisit": "more than 1,000 items -> a query"},
            {"path": "lib/c.dart", "line": 3, "limit": "no retry", "revisit": None},
            {"path": "src/q.py", "line": 1, "limit": "one process only", "revisit": "a second worker"},
            {"path": "test/c_test.dart", "line": 5, "limit": "fixed clock", "revisit": None}]})
        self.assertEqual(self.snap()["shortcuts"], {"count": 0, "no_trigger": 0, "items": []})
        old = self.snap()
        del old["shortcuts"]
        S.validate(old, "health-snapshot")                                         # a 1.4.0 snapshot stays valid


def row(date, **totals):
    base = {m: 0 for m in health.TREND_METRICS}
    base.update(totals)
    return {"sha": "b" * 40, "date": date, "scanned_at": date + "T00:00:00Z", "ref": "origin/HEAD", "totals": base}


class Trend(unittest.TestCase):
    def test_base_window_and_thresholds(self):
        rule = health.load_rule()
        rows = [row("2026-08-01", long_per_kloc=9.0),                             # 130 days: outside the base
                row("2026-09-20", long_per_kloc=2.0, import_cycles=1, deep_per_100=10.0),
                row("2026-10-20", long_per_kloc=2.0, import_cycles=1, deep_per_100=10.0),
                row("2026-12-01", long_per_kloc=1.0),                             # 8 days: outside the base
                row("2026-12-09", long_per_kloc=2.3, import_cycles=3, deep_per_100=10.4, dup_per_100=0.4)]
        got = health.trend(rows, rule)
        self.assertEqual((got["base"]["n"], got["base"]["from"], got["base"]["to"]), (2, "2026-09-20", "2026-10-20"))
        self.assertEqual([w["metric"] for w in got["worse"]], ["long_per_kloc", "import_cycles"])
        self.assertEqual(got["better"], [])
        # deep +0.4 (4%) is under both lines; dup from 0 by 0.4 is under min_delta 0.5

    def test_no_base(self):
        got = health.trend([row("2026-12-09")], health.load_rule())
        self.assertEqual((got["base"], got["worse"]), (None, []))
        self.assertEqual(health.trend([], health.load_rule())["latest"], None)


def cand_snap(files, scanned="2026-12-09T00:00:00Z"):
    rows = []
    for path, score, tested, kind in files:
        rows.append({"path": path, "kind": kind, "lines": 100, "functions": 2, "long_functions": 1,
                     "function_len_max": 80, "max_depth": 7, "deep_lines": 3, "dup_lines": 4, "changes": 3, "fixes": 1,
                     "review_items": 0, "tested": tested, "fan_in": 1, "fan_out": 1, "cycle": False, "score": score})
    return {"sha": "c" * 40, "date": "2026-12-08", "scanned_at": scanned, "files": rows}


def hi(number, state="open", reason=None, created="2026-12-01", closed=None, path=None):
    return {"number": number, "state": state, "reason": reason, "created_at": created, "closed_at": closed, "path": path}


EMPTY = {"health_issues": [], "proposals_open": 0, "held_paths": [], "started": [], "next_paths": [],
         "backpressure": False}


class Candidates(unittest.TestCase):
    """1.4.0 H1-4: order, kinds, exclusions, the caps and their exact boundaries, cooling, no state."""

    SNAP = cand_snap([("lib/a/x.dart", 1.2, "untested", "dart"), ("lib/b/y.dart", 1.0, "tested", "dart"),
                      ("lib/c/z.dart", 0.9, "tested", "dart"), ("android/K.kt", 2.0, "unknown", "code"),
                      ("lib/d/zero.dart", 0.0, "tested", "dart")])

    def run_(self, state, today="2026-12-09", snap=None):
        return health.candidates(snap or self.SNAP, health.load_rule(), state, today)

    def test_order_kind_targets_and_bonus(self):
        got = self.run_(EMPTY)
        self.assertEqual(got["allowed"], 1)
        self.assertEqual([r["path"] for r in got["candidates"]], ["lib/a/x.dart", "lib/b/y.dart", "lib/c/z.dart"])
        self.assertEqual([r["kind"] for r in got["candidates"]], ["safety-net", "refactor", "refactor"])
        self.assertEqual(got["candidates"][0]["targets"], ["가장 긴 함수 80줄 → 50줄 미만"])
        f = dict(self.SNAP["files"][0], function_len_max=20, max_depth=9)
        self.assertEqual(health.targets_of(f), ["최대 중첩 9 → 7 이하"])
        self.assertEqual(health.targets_of(dict(f, max_depth=2, dup_lines=9)), ["중복 줄 9 → 4 이하"])
        self.assertEqual(health.targets_of(dict(f, max_depth=2, dup_lines=0, cycle=True)), ["import 순환 풀기"])
        self.assertEqual(got["excluded"], [{"path": "android/K.kt", "why": "unknown-language"}])
        bonus = self.run_(dict(EMPTY, next_paths=["lib/c/other.dart"]))
        self.assertEqual(bonus["candidates"][0]["path"], "lib/c/z.dart")           # 0.9 + 0.5
        self.assertTrue(bonus["candidates"][0]["next_overlap"])

    def test_open_cap_boundary(self):
        one = self.run_(dict(EMPTY, health_issues=[hi(1, created="2026-10-01")]))
        self.assertEqual((one["allowed"], one["blocked_by"]), (1, []))
        two = self.run_(dict(EMPTY, health_issues=[hi(1, created="2026-10-01"), hi(2, created="2026-10-02")]))
        self.assertEqual((two["allowed"], two["blocked_by"]), (0, ["open"]))        # exactly 2 open: the 3rd refused

    def test_thirty_day_cap_boundary(self):
        closed = [hi(n, "closed", "completed", created=d, closed="2026-12-05", path=f"x/{n}.dart")
                  for n, d in ((1, "2026-11-10"), (2, "2026-11-11"), (3, "2026-11-12"))]
        self.assertEqual(self.run_(dict(EMPTY, health_issues=closed))["allowed"], 1)
        four = closed + [hi(4, "closed", "completed", created="2026-11-13", closed="2026-12-05", path="x/4.dart")]
        self.assertEqual(self.run_(dict(EMPTY, health_issues=four))["blocked_by"], ["per-30-days"])
        old = closed + [hi(4, "closed", "completed", created="2026-11-09", closed="2026-12-05", path="x/4.dart")]
        self.assertEqual(self.run_(dict(EMPTY, health_issues=old))["allowed"], 1)  # 30 days ago: outside

    def test_share_shared_backpressure_stale(self):
        issues = [hi(5, "closed", "completed", created="2026-09-01", closed="2026-09-20", path="q/a.dart"),
                  hi(6, "closed", "completed", created="2026-09-02", closed="2026-09-20", path="q/b.dart")]
        one = self.run_(dict(EMPTY, health_issues=issues[:1], started=[9, 5, 8]))
        self.assertEqual(one["blocked_by"], [])
        two = self.run_(dict(EMPTY, health_issues=issues, started=[9, 5, 8, 6]))
        self.assertEqual(two["blocked_by"], ["share"])
        far = self.run_(dict(EMPTY, health_issues=issues, started=[1, 2, 3, 4, 7, 8, 9, 10, 11, 12, 5, 6]))
        self.assertEqual(far["blocked_by"], [])                                    # beyond the last 10
        self.assertEqual(self.run_(dict(EMPTY, proposals_open=3))["blocked_by"], [])
        self.assertEqual(self.run_(dict(EMPTY, proposals_open=4))["blocked_by"], ["shared-open"])
        self.assertEqual(self.run_(dict(EMPTY, backpressure=True))["blocked_by"], ["backpressure"])
        self.assertEqual(self.run_(EMPTY, today="2026-12-16")["allowed"], 1)        # 7 days old
        self.assertEqual(self.run_(EMPTY, today="2026-12-17")["blocked_by"], ["snapshot-stale"])
        none = self.run_(None)
        self.assertEqual((none["allowed"], none["blocked_by"]), (0, ["no-state"]))
        self.assertEqual(len(none["candidates"]), 3)

    def test_shortcut_candidates(self):
        """1.4.1 lean ②: a file whose `shortcut:` comments name no revisit condition is a `shortcut` candidate (rank =
        its hotspot score + shortcut_bonus), unless it already is a refactor / safety-net one; the same exclusions,
        caps and draft device; a 1.4.0 snapshot (no `shortcuts`) gives none."""
        def mark(path, line, revisit=None):
            return {"path": path, "line": line, "limit": f"limit {line}", "revisit": revisit}
        snap = dict(self.SNAP, shortcuts={"count": 5, "no_trigger": 4, "items": [
            mark("lib/b/y.dart", 3), mark("lib/d/zero.dart", 7), mark("lib/d/zero.dart", 9),
            mark("lib/e/ok.dart", 1, "a second user"), mark("tool/run.sh", 2)]})
        bonus = health.load_rule()["shortcut_bonus"]
        got = self.run_(EMPTY, snap=snap)
        by = {r["path"]: r for r in got["candidates"]}
        self.assertEqual(by["lib/b/y.dart"]["kind"], "refactor")                   # a hotspot row already
        self.assertEqual((by["lib/d/zero.dart"]["kind"], by["lib/d/zero.dart"]["rank_score"],
                          by["lib/d/zero.dart"]["facts"]),
                         ("shortcut", bonus, {"shortcuts": [{"line": 7, "limit": "limit 7"},
                                                            {"line": 9, "limit": "limit 9"}]}))
        self.assertEqual(by["tool/run.sh"]["rank_score"], bonus)                   # any language
        self.assertNotIn("lib/e/ok.dart", by)                                     # it has its condition
        held = self.run_(dict(EMPTY, held_paths=["tool/run.sh"]), snap=snap)
        self.assertIn({"path": "tool/run.sh", "why": "held"}, held["excluded"])
        self.assertEqual([r["kind"] for r in self.run_(EMPTY)["candidates"]], ["safety-net", "refactor", "refactor"])
        d = health.issue_draft(by["lib/d/zero.dart"], got["snapshot"])
        self.assertEqual(d["title"], "refactor(health): lib/d/zero.dart — 다시 볼 조건 없는 지름길 2개")
        self.assertTrue(d["body"].startswith("<!-- guild:health path=lib/d/zero.dart -->\n"))
        self.assertIn("| 7 | limit 7 |\n| 9 | limit 9 |", d["body"])
        self.assertEqual((d["kind"], d["labels"]), ("shortcut", [health.HEALTH_LABEL, health.TYPE_LABEL]))
        rule = health.load_rule()
        rule["shortcut_bonus"] = 9.0                                               # ranks first: the one drafted
        self.assertEqual(health.drafts(health.candidates(snap, rule, EMPTY, "2026-12-09"))[0]["path"],
                         "lib/d/zero.dart")

    def test_cooling_held_and_open_issue(self):
        state = dict(EMPTY, health_issues=[
            hi(1, "closed", "completed", created="2026-09-01", closed="2026-10-11", path="lib/a/old.dart"),   # 59 days
            hi(2, "closed", "not_planned", created="2026-08-01", closed="2026-09-10", path="lib/b/q.dart"),   # 90 days
            hi(3, "open", created="2026-11-01", path="lib/c/z.dart")], held_paths=["lib/b/y.dart"])
        got = self.run_(state)
        self.assertEqual({e["path"]: e["why"] for e in got["excluded"]},
                         {"lib/a/x.dart": "cooling", "android/K.kt": "unknown-language", "lib/c/z.dart": "open-issue",
                          "lib/b/y.dart": "held"})
        self.assertEqual(got["candidates"], [])                                   # every one is out
        self.assertEqual(got["cooling"], [{"area": "lib/a", "days_left": 1}])
        later = self.run_(state, today="2026-12-10")
        self.assertNotIn("lib/a", [c["area"] for c in later["cooling"]])


if __name__ == "__main__":
    unittest.main()
