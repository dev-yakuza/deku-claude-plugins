"""1.4.0 H1: the code health of a repository, pure (design/guild/24-redesign/v140/h1-method-health-design.md §2).

No new meter (decision H-1): the diff of the empty tree (EMPTY_TREE) against a commit makes every line of the tree an
added line, and complexity.per_file gives the D5 numbers of each file. This module turns them, with the texts of the
same diff and the git output the caller read, into one snapshot (schemas/health-snapshot):

  excluded      binary, generated, text (complexity.kind_of; and a code file with no code line) · the rule's `exclude` globs · data-like: a file whose
                longest function has data_like.function_lines lines or more and whose code lines look like data
                (DATA_LINE: literals, keys, brackets) in data_like.data_ratio or more · a production barrel (below:
                no logic of its own — no row, never an untested file)
  per file      lines, functions, long functions (>= complexity.LONG_FUNCTION), the longest, max nesting, deep and
                duplicated lines (duplication found in the whole production part)
  change        churn(log_text): the first-parent commits of the window that changed the file (a commit of more than
                churn_files_max files left out — aftermath.CHURN_FILES_MAX's reason) and those of them whose subject is
                a fix (data/measure/aftermath.json fix_subject)
  imports       dart `package:<own package>/…` (pubspec.yaml `name:`) and relative imports; ts / js relative imports
                (with the usual extensions and /index), an alias (`@/`, `~/`, `#`, `src/`) an `unknown` edge; python
                relative `from . import` and package-internal `import a.b` (resolved from the file's own folders up, then
                the root and src/). A package outside the tree is no edge, an own import with no file in the tree (a
                git-ignored generated file) an `unknown` one. A barrel (is_barrel: only import / export lines) is no
                node of the graph — through one, every importer would depend on all it re-exports (word_app's
                widgets.dart / package.dart made one cycle of 90 files). fan-in / fan-out over the production files,
                import cycles = the strongly connected components of two files or more (Tarjan)
  test link     tested: a test file imports it (through barrels) or a test file is its name pair (x.dart↔x_test.dart, x.ts↔x.test.ts /
                x.spec.ts, x.py↔test_x.py, X.kt↔XTest.kt, …); otherwise untested for dart / ts / python, `unknown` for
                the other languages (no import table)
  score         percentiles inside the repository (0 for a value of 0): complexity (the mean of the percentiles of the
                longest function, deep lines / 100, duplicated lines / 100 — the ones the file has) x change frequency
                + fixes + review items + untested, weighted by the rule (data/health/rule.json)
  shortcuts     1.4.1 lean ②: the `shortcut: <limit>, <when to revisit>` comments of every code file complexity reads
                (test files too; the rule's `exclude` left out) — the commit's tracked files only, so nothing git
                ignores; a comment with no condition after the first ", " is counted `no_trigger`

What the engine cannot read is `unknown` / null, never 0, and is left out of the score (counted in the totals).
`trend(rows, rule)` compares the newest snapshot's totals with the median of the snapshots of its base window. Pure:
no git, no clock, no file but the two rule files (load_rule, fix_subject). Layer: L3 (target apps) — complexity and
policy.paths below it; healthscan (the command) above it.
"""

import datetime
import json
import os
import posixpath
import re
import statistics

from . import complexity as complexitymod, defaults, globs
from .policy import paths as policypaths

FORMAT = 1
RULE_FORMAT = 1
KIND = "health-snapshot"
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE_FILE = os.path.join(ENGINE_DIR, "data", "health", "rule.json")
FIX_RULE_FILE = os.path.join(ENGINE_DIR, "data", "measure", "aftermath.json")
ISSUES_TABLE_FILE = os.path.join(ENGINE_DIR, "data", "evolve", "issues.json")
"""1.4.0 merge 2: the proposal-issue device's table (evolve issues) — its `total_open_max` is the shared open cap of the
engine's proposal issues (G1 + H1, decision H-6), read into caps.shared_open_max: one number, not a copy."""
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
TESTED, UNTESTED, UNKNOWN = "tested", "untested", "unknown"
GRAPH_KINDS = ("dart", "ts", "python")
COMPLEXITY_PARTS = ("function_len_max", "deep_per_100", "dup_per_100")
TREND_METRICS = ("long_per_kloc", "deep_per_100", "dup_per_100", "untested_hotspots", "import_cycles")
"""The totals health trend compares, and the fitness code_health rows (M1)."""
TREND_LABEL = {"long_per_kloc": "긴 함수/천 줄", "deep_per_100": "깊은 줄/100", "dup_per_100": "중복 줄/100",
               "untested_hotspots": "테스트 없는 핫스폿", "import_cycles": "import 순환"}
RULE_KEYS = ("format", "about", "basis", "window_days", "churn_files_max", "exclude", "data_like", "weights",
             "hotspot_top", "next_overlap_bonus", "trend", "plan_gate", "done_gate", "caps", "retention", "scan_seconds_max",
             "methods", "shortcut_bonus")
WEIGHTS = ("complexity", "fixes", "review_items", "untested")
METHOD_KEYS = ("window_days", "window_issues", "min_issues", "min_method_issues", "drop_saved_share", "drop_effect_below",
               "add_escapes", "add_same_prefix", "retry_share", "template_candidate", "engine_level_repos",
               "followup_issues")
"""1.4.0 H1-6: the thresholds of `metrics methods` (methodstats) — rule `methods`."""
CAPS = ("open", "per_cycle", "per_30_days", "share_last", "share_max", "cooldown_merged_days", "cooldown_closed_days",
        "snapshot_max_age_days", "shared_open_max")


class HealthError(ValueError):
    """The rule is not the shape this module reads."""


# --- the rule -----------------------------------------------------------------------------------------------------------

def _num(v, low=0):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= low


def _int(v, low=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


def check_rule(rule):
    """`rule` when it has the shape this module reads (data/health/rule.json), else HealthError."""
    if not isinstance(rule, dict) or rule.get("format") != RULE_FORMAT:
        raise HealthError(f"health rule: format {RULE_FORMAT} expected")
    missing = [k for k in RULE_KEYS if k not in rule]
    if missing:
        raise HealthError(f"health rule: missing {', '.join(missing)}")
    for k in ("window_days", "churn_files_max", "hotspot_top", "scan_seconds_max"):
        if not _int(rule[k], 1):
            raise HealthError(f"health rule: {k} is a whole number >= 1")
    if not isinstance(rule["exclude"], list) or not all(isinstance(g, str) and g for g in rule["exclude"]):
        raise HealthError("health rule: exclude is a list of globs")
    for g in rule["exclude"]:
        try:
            globs.match(g, "x")
        except ValueError as e:
            raise HealthError(f"health rule: exclude {g!r}: {e}") from None
    dl = rule["data_like"]
    for k in ("next_overlap_bonus", "shortcut_bonus"):
        if not _num(rule[k]):
            raise HealthError(f"health rule: {k} is a number >= 0")
    if not (isinstance(dl, dict) and _int(dl.get("function_lines"), 1) and _num(dl.get("data_ratio"))
            and dl["data_ratio"] <= 1):
        raise HealthError("health rule: data_like needs function_lines >= 1 and data_ratio 0..1")
    w = rule["weights"]
    if not (isinstance(w, dict) and set(w) == set(WEIGHTS) and all(_num(v) for v in w.values())):
        raise HealthError(f"health rule: weights needs exactly {list(WEIGHTS)}, each >= 0")
    t = rule["trend"]
    if not (isinstance(t, dict) and _int(t.get("base_from_days"), 1) and _int(t.get("base_to_days"))
            and t["base_to_days"] < t["base_from_days"] and _num(t.get("relative"))
            and isinstance(t.get("min_delta"), dict) and set(t["min_delta"]) == set(TREND_METRICS)
            and all(_num(v) for v in t["min_delta"].values())):
        raise HealthError(f"health rule: trend needs base_from_days > base_to_days, relative, min_delta of "
                          f"{list(TREND_METRICS)}")
    pg, dg = rule["plan_gate"], rule["done_gate"]
    if not (isinstance(pg, dict) and _int(pg.get("top"), 1) and _int(pg.get("tokens"), 1)
            and isinstance(pg.get("roles"), list) and all(isinstance(x, str) and x for x in pg["roles"])):
        raise HealthError("health rule: plan_gate needs top, tokens and roles")
    if not (isinstance(dg, dict) and _int(dg.get("function_over"), 1) and _int(dg.get("depth_plus"), 1)):
        raise HealthError("health rule: done_gate needs function_over and depth_plus")
    c = rule["caps"]
    if not (isinstance(c, dict) and set(c) == set(CAPS) and all(_int(v) for v in c.values())):
        raise HealthError(f"health rule: caps needs exactly {list(CAPS)}, whole numbers")
    m = rule["methods"]
    if not (isinstance(m, dict) and set(m) == set(METHOD_KEYS) and all(_num(v) for v in m.values())
            and all(m[k] <= 1 for k in ("drop_saved_share", "drop_effect_below", "retry_share"))):
        raise HealthError(f"health rule: methods needs exactly {list(METHOD_KEYS)}, numbers >= 0 (shares <= 1)")
    r = rule["retention"]
    if not (isinstance(r, dict) and _int(r.get("recent"), 1) and _int(r.get("monthly"))):
        raise HealthError("health rule: retention needs recent >= 1 and monthly")
    return rule


def load_rule(path=RULE_FILE, table=ISSUES_TABLE_FILE):
    """data/health/rule.json read and checked (HealthError / OSError / ValueError when it cannot be). 1.4.0 merge 2:
    caps.shared_open_max is the device table's total_open_max (`table`) — the rule file must not have its own."""
    with open(path, encoding="utf-8") as f:
        rule = json.load(f)
    caps = rule.get("caps") if isinstance(rule, dict) else None
    if isinstance(caps, dict):
        if "shared_open_max" in caps:
            raise HealthError("health rule: caps.shared_open_max is data/evolve/issues.json's total_open_max (the one "
                              "open cap of the engine's proposal issues), not the rule's")
        with open(table, encoding="utf-8") as f:
            caps["shared_open_max"] = json.load(f).get("total_open_max")
    return check_rule(rule)


def fix_subject(path=FIX_RULE_FILE):
    """The fix-commit subject of data/measure/aftermath.json (one definition with metrics aftermath)."""
    with open(path, encoding="utf-8") as f:
        return re.compile(json.load(f)["fix_subject"], re.I)


def is_test(path):
    """A test file by the name rule (policy.paths — metrics complexity's is_test)."""
    return policypaths.classify(path).name_test


# --- data-like files ----------------------------------------------------------------------------------------------------

DATA_LINE = re.compile(r"""^\s*[\[{(]*\s*(?:[\]\[{}(),;]+|(?:"[^"]*"|'[^']*'|`[^`]*`|[\w$.-]+)\s*:\s*\S.*|"""
                       r"""(?:"[^"]*"|'[^']*'|`[^`]*`)\s*[,;]?|-?\d[\d_.eE+-]*\s*,?|(?:true|false|null|None|True|"""
                       r"""False|undefined)\s*,?)\s*[\]\[{}(),;]*\s*$""")


def data_like(row, lines, rule):
    """True when one file of per_file (`row`, its new-side `lines`) is data, not code (module text)."""
    dl = rule["data_like"]
    if max(row["function_lengths"] or [0]) < dl["function_lines"]:
        return False
    code = [t for t in lines if complexitymod._code_line(t)]
    return bool(code) and sum(1 for t in code if DATA_LINE.match(t)) / len(code) >= dl["data_ratio"]


# --- imports ------------------------------------------------------------------------------------------------------------

DART_IMPORT = re.compile(r"""^\s*(?:import|export|part)\s+['"]([^'"]+)['"]""", re.M)
TS_IMPORT = re.compile(r"""(?:^|[;\s])(?:import|export)\s+(?:[^'";]*?\sfrom\s+)?['"]([^'"\n]+)['"]|"""
                       r"""(?:\brequire|\bimport)\(\s*['"]([^'"\n]+)['"]""", re.M)
TS_EXT = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", "/index.ts", "/index.tsx", "/index.js",
          "/index.jsx")
TS_ALIAS = re.compile(r"\A(?:@/|~/|#|src/)")
PY_FROM = re.compile(r"^[ \t]*from\s+(\.*)([\w.]*)\s+import\s+(\([^)]*\)|[^\n#]+)", re.M)
PY_IMPORT = re.compile(r"^[ \t]*import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)", re.M)
PUBSPEC_NAME = re.compile(r"^name:\s*['\"]?([A-Za-z_]\w*)", re.M)


def _norm(path):
    n = posixpath.normpath(path)
    return None if n.startswith("../") or n in ("..", ".") or n.startswith("/") else n


def dart_packages(texts):
    """{package name: its folder ('' for the root)} of the tree's pubspec.yaml files ({path: text})."""
    out = {}
    for path, text in sorted(texts.items()):
        if posixpath.basename(path) == "pubspec.yaml":
            m = PUBSPEC_NAME.search(text or "")
            if m:
                out.setdefault(m.group(1), posixpath.dirname(path))
    return out


def _dart(path, text, files, packages):
    got, unknown = set(), 0
    for spec in DART_IMPORT.findall(text):
        if spec.startswith("dart:"):
            continue
        if spec.startswith("package:"):
            pkg, _, rest = spec[len("package:"):].partition("/")
            if pkg not in packages or not rest:
                continue                                         # another package: no edge
            target = _norm(posixpath.join(packages[pkg], "lib", rest))
        else:
            target = _norm(posixpath.join(posixpath.dirname(path), spec))
        if target in files:
            got.add(target)
        else:
            unknown += 1
    return got, unknown


def _ts(path, text, files):
    got, unknown = set(), 0
    for a, b in TS_IMPORT.findall(text):
        spec = a or b
        if spec.startswith("."):
            base = _norm(posixpath.join(posixpath.dirname(path), spec))
            hit = next((base + ext for ext in TS_EXT if base is not None and base + ext in files), None)
            if hit:
                got.add(hit)
            else:
                unknown += 1
        elif TS_ALIAS.match(spec):
            unknown += 1                                         # a tsconfig `paths` alias: not read
    return got, unknown


def _py_module(root, dotted, files):
    mod = dotted.replace(".", "/")
    for cand in ((f"{root}/{mod}" if root else mod) + ".py", (f"{root}/{mod}" if root else mod) + "/__init__.py"):
        if cand in files:
            return cand
    return None


def _py_names(names):
    out = []
    for part in names.strip().strip("()").replace("\n", " ").split(","):
        w = part.strip().split()
        if w and re.fullmatch(r"\w+", w[0]):
            out.append(w[0])
    return out


def _py_roots(path):
    d = posixpath.dirname(path)
    roots = []
    while d:
        roots.append(d)
        d = posixpath.dirname(d)
    return roots + ["", "src"]


def _py(path, text, files):
    got = set()
    roots = _py_roots(path)
    for dots, mod, names in PY_FROM.findall(text):
        if dots:
            base = posixpath.dirname(path)
            for _ in range(len(dots) - 1):
                base = posixpath.dirname(base)
            cands = [base]
        else:
            cands = roots
        for root in cands:
            hit = _py_module(root, mod, files) if mod else None
            listed = _py_names(names)
            subs = [s for s in (_py_module(root, (mod + "." if mod else "") + n, files) for n in listed) if s]
            if not mod and len(subs) < len(listed):                  # `from . import name`: the package itself
                init = f"{root}/__init__.py" if root else "__init__.py"
                hit = init if init in files else None
            if hit and len(subs) < len(listed):
                got.add(hit)                                         # a name that is no submodule is the module's
            got.update(subs)
            if hit or subs:
                break
    for group in PY_IMPORT.findall(text):
        for part in group.split(","):
            dotted = part.strip().split()[0]
            for root in roots:
                hit = _py_module(root, dotted, files)
                if hit:
                    got.add(hit)
                    break
    got.discard(path)
    return got, 0


BARREL_LINE = re.compile(r"""^\s*(?:export\s+['"]|library\b|from\s+\.\S*\s+import\s+\*)""")


def is_barrel(kind, text):
    """A file of only import / export lines (Dart `export 'x.dart';`, TS `export * from './x'`, Python `from .x import
    *`): no edge of the cycle graph — through it every importer would depend on everything it re-exports."""
    if kind not in GRAPH_KINDS:
        return False
    code = [t for t in (text or "").split("\n") if complexitymod._code_line(t)]
    return bool(code) and all(complexitymod.IMPORT_RE.match(t) or BARREL_LINE.match(t) for t in code) and any(
        re.match(r"\s*(?:export\b|from\s+\.)", t) for t in code)


def through_barrels(targets, edges, barrels):
    """`targets` with every barrel among them replaced by what it re-exports, transitively (test links)."""
    out, todo, seen = set(), list(targets), set()
    while todo:
        t = todo.pop()
        if t in seen:
            continue
        seen.add(t)
        if t in barrels:
            todo.extend(edges.get(t, ()))
        else:
            out.add(t)
    return out


def imports(path, kind, text, files, packages):
    """(the tree files `path` imports, the imports that could not be read) — module text. `files` = the tree's paths,
    `packages` = dart_packages."""
    if kind == "dart":
        return _dart(path, text, files, packages)
    if kind == "ts":
        return _ts(path, text, files)
    if kind == "python":
        return _py(path, text, files)
    return set(), 0


def sccs(edges):
    """The strongly connected components of two nodes or more of {node: [node]} (iterative Tarjan), each sorted,
    sorted by their first node."""
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]
    for start in sorted(edges):
        if start in index:
            continue
        work = [(start, iter(sorted(edges.get(start, ()))))]
        index[start] = low[start] = counter[0]
        counter[0] += 1
        stack.append(start)
        on.add(start)
        while work:
            node, it = work[-1]
            nxt = next(it, None)
            if nxt is not None:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]
                    counter[0] += 1
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(sorted(edges.get(nxt, ())))))
                elif nxt in on:
                    low[node] = min(low[node], index[nxt])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                if len(comp) >= 2:
                    out.append(sorted(comp))
    return sorted(out)


# --- test link ----------------------------------------------------------------------------------------------------------

def _stem(path):
    base = posixpath.basename(path)
    return base.rsplit(".", 1)[0] if "." in base else base


def pair_names(path):
    """The test file stems that pair with a production file (module text)."""
    s = _stem(path)
    return {f"{s}_test", f"{s}.test", f"{s}.spec", f"test_{s}", f"{s}_spec", f"{s}Test", f"{s}Tests", f"{s}Spec"}


def test_links(prod, tests, edges):
    """{production path: tested / untested / unknown} — `prod` {path: kind}, `tests` the test paths, `edges` {path:
    imported paths} (module text)."""
    imported = set()
    for t in tests:
        imported.update(edges.get(t, ()))
    stems = {_stem(t) for t in tests}
    out = {}
    for p, kind in prod.items():
        if p in imported or pair_names(p) & stems:
            out[p] = TESTED
        else:
            out[p] = UNTESTED if kind in GRAPH_KINDS else UNKNOWN
    return out


# --- change frequency ---------------------------------------------------------------------------------------------------

def churn(log_text, files_max, fix_re):
    """{path: {"changes": n, "fixes": n}} of `git log --first-parent --diff-merges=first-parent --no-renames
    --format=%x1e%H%x1f%s --name-only` (module text); a commit of more than `files_max` files is left out."""
    out = {}
    for rec in (log_text or "").split("\x1e"):
        lines = [l for l in rec.split("\n")]
        if not lines or not lines[0].strip():
            continue
        _, _, subject = lines[0].partition("\x1f")
        paths = sorted({l for l in lines[1:] if l.strip()})
        if not paths or len(paths) > files_max:
            continue
        fix = bool(fix_re.match(subject))
        for p in paths:
            row = out.setdefault(p, {"changes": 0, "fixes": 0})
            row["changes"] += 1
            row["fixes"] += fix
    return out


# --- score --------------------------------------------------------------------------------------------------------------

def percentiles(values):
    """{key: share of the known values <= this one} — 0 for a value of 0 or less, None stays out (unknown)."""
    known = sorted(v for v in values.values() if v is not None)
    n = len(known)
    out = {}
    for k, v in values.items():
        if v is None:
            out[k] = None
        elif v <= 0 or not n:
            out[k] = 0.0
        else:
            lo, hi = 0, n
            while lo < hi:
                mid = (lo + hi) // 2
                if known[mid] <= v:
                    lo = mid + 1
                else:
                    hi = mid
            out[k] = lo / n
    return out


def _per_100(n, lines):
    return round(100 * n / lines, 2) if lines else None


def score(files, rule):
    """Set each file row's `score` (module text); rows sorted by score, then path."""
    w = rule["weights"]
    parts = {
        "function_len_max": percentiles({f["path"]: f["function_len_max"] for f in files}),
        "deep_per_100": percentiles({f["path"]: _per_100(f["deep_lines"], f["lines"]) for f in files}),
        "dup_per_100": percentiles({f["path"]: _per_100(f["dup_lines"], f["lines"]) for f in files}),
    }
    ch = percentiles({f["path"]: f["changes"] for f in files})
    fx = percentiles({f["path"]: f["fixes"] for f in files})
    rv = percentiles({f["path"]: f["review_items"] for f in files})
    for f in files:
        p = f["path"]
        known = [parts[k][p] for k in COMPLEXITY_PARTS if parts[k][p] is not None]
        comp = sum(known) / len(known) if known else 0.0
        f["score"] = round(w["complexity"] * comp * ch[p] + w["fixes"] * fx[p] + w["review_items"] * rv[p]
                           + w["untested"] * (f["tested"] == UNTESTED), 4)
    files.sort(key=lambda f: (-f["score"], f["path"]))
    return files


# --- the snapshot -------------------------------------------------------------------------------------------------------

def texts_of(diff_text):
    """{path: new-side text} of every file of a patch (the empty-tree diff: the whole file)."""
    return {fp.path: "\n".join(fp.added()) for fp in complexitymod.parse(diff_text)
            if not fp.binary and fp.status != "deleted" and fp.path}


SHORTCUT = re.compile(r"(?:^|\s)(?:#+|//+|/\*+|\*|--|<!--)\s*shortcut:(.*)$")
"""1.4.1 lean ②: a deliberate shortcut's comment, `shortcut: <limit>, <when to revisit>` (the developer persona's
convention) — after a comment head at the line start or after a space, so prose or a URL naming the word is not one."""
SHORTCUT_END = re.compile(r"\s*(?:\*/|-->)\s*$")
SHORTCUT_SPLIT = re.compile(r",\s+|，\s*")
SHORTCUT_TEXT_MAX = 200
SHORTCUTS_KEPT = 200


def shortcuts(texts, paths):
    """1.4.1 lean ②: the shortcut comments of the files `paths` (texts: {path: text}) — {count, no_trigger, items:
    [{path, line, limit, revisit}]} in path / line order, the first SHORTCUTS_KEPT items kept (the counts are of all).
    The limit is the text before the first ", " and the revisit condition the rest; none (no ", " or nothing after
    it) → revisit null: a shortcut with no trigger, the one that rots."""
    items = []
    for p in sorted(paths):
        for n, line in enumerate((texts.get(p) or "").split("\n"), 1):
            m = SHORTCUT.search(line)
            if m is None:
                continue
            body = SHORTCUT_END.sub("", m.group(1)).strip()
            limit, revisit = (SHORTCUT_SPLIT.split(body, 1) + [""])[:2]
            items.append({"path": p, "line": n, "limit": limit.strip()[:SHORTCUT_TEXT_MAX],
                          "revisit": revisit.strip()[:SHORTCUT_TEXT_MAX] or None})
    return {"count": len(items), "no_trigger": sum(1 for i in items if i["revisit"] is None),
            "items": items[:SHORTCUTS_KEPT]}


def snapshot(diff_text, *, rule, meta, changes=None, review=None, direct_deps=None, tree=None):
    """The health snapshot (schemas/health-snapshot) of the empty-tree diff of one commit (module text). `meta` =
    {repo, ref, sha, date, scanned_at, seconds}; `changes` = churn(...); `review` = {path: review items};
    `direct_deps` = the manifests' direct dependency count or None; `tree` = every path of the commit (default: the
    patch's)."""
    measured = complexitymod.per_file(diff_text, is_test)
    texts = texts_of(diff_text)
    tree = set(tree) if tree is not None else set(texts)
    excluded = {"binary": measured["skipped"]["binary"], "generated": measured["skipped"]["generated"],
                "text": measured["skipped"]["text"], "data_like": [], "rule": [], "barrel": []}
    rows = []
    for r in measured["files"]:
        if not r["depth_lines"]:
            excluded["text"] += 1                            # no code line (an empty __init__.py): nothing to measure
        elif rule["exclude"] and globs.match_any(rule["exclude"], r["path"]):
            excluded["rule"].append(r["path"])
        elif data_like(r, texts.get(r["path"], "").split("\n"), rule):
            excluded["data_like"].append(r["path"])
        else:
            rows.append(r)
    prod = {r["path"]: r for r in rows if r["part"] == "prod"}
    tests = sorted(r["path"] for r in rows if r["part"] == "test")
    nodes = set(prod) | set(tests)
    packages = dart_packages({p: t for p, t in texts.items() if posixpath.basename(p) == "pubspec.yaml"})
    edges, unknown_edges = {}, 0
    for r in rows:
        got, unk = imports(r["path"], r["kind"], texts.get(r["path"], ""), tree, packages)
        edges[r["path"]] = sorted(got & nodes)
        if r["part"] == "prod":
            unknown_edges += unk
    barrels = {r["path"] for r in rows if is_barrel(r["kind"], texts.get(r["path"], ""))}
    excluded["barrel"] = sorted(p for p in barrels if p in prod)
    for p in excluded["barrel"]:
        del prod[p]                                      # no logic of its own: no row, no untested file
    prod_edges = {p: [t for t in edges.get(p, ()) if t in prod] for p in prod}
    cycles = sccs(prod_edges)
    in_cycle = {p for c in cycles for p in c}
    fan_in = {p: 0 for p in prod}
    for p, ts in prod_edges.items():
        for t in ts:
            fan_in[t] += 1
    links = test_links({p: r["kind"] for p, r in prod.items()}, tests,
                       {t: through_barrels(edges.get(t, ()), edges, barrels) for t in tests})
    changes, review = changes or {}, review or {}
    files = []
    for p, r in sorted(prod.items()):
        graph = fn = r["kind"] in GRAPH_KINDS                 # one table: functions and imports
        lengths = r["function_lengths"]
        files.append({
            "path": p, "kind": r["kind"], "lines": r["added"],
            "functions": r["functions"] if fn else None,
            "long_functions": sum(1 for n in lengths if n >= complexitymod.LONG_FUNCTION) if fn else None,
            "function_len_max": (max(lengths) if lengths else None) if fn else None,
            "max_depth": r["max_depth"], "deep_lines": r["deep_lines"], "dup_lines": r["dup_lines"],
            "changes": (changes.get(p) or {}).get("changes", 0), "fixes": (changes.get(p) or {}).get("fixes", 0),
            "review_items": int(review.get(p, 0)), "tested": links[p],
            "fan_in": fan_in[p] if graph else None, "fan_out": len(prod_edges[p]) if graph else None,
            "cycle": (p in in_cycle) if graph else None, "score": 0.0})
    score(files, rule)
    return {"format": FORMAT, "kind": KIND, "repo": meta.get("repo"), "ref": meta["ref"], "sha": meta["sha"],
            "date": meta["date"], "scanned_at": meta["scanned_at"], "seconds": meta.get("seconds", 0),
            "window_days": rule["window_days"], "rule": {"format": RULE_FORMAT, "source": meta.get("rule_source")
                                                         or "plugin data/health/rule.json"},
            "totals": totals(files, len(tests), cycles, unknown_edges, direct_deps, rule),
            "files": files, "cycles": cycles, "excluded": excluded,
            "shortcuts": shortcuts(texts, [r["path"] for r in measured["files"]                   # 1.4.1 lean ②
                                           if not (rule["exclude"] and globs.match_any(rule["exclude"], r["path"]))])}


def totals(files, test_files, cycles, unknown_edges, direct_deps, rule):
    """The repository's totals of the scored file rows (M1's metrics among them)."""
    lines = sum(f["lines"] for f in files)
    long_n = sum(f["long_functions"] or 0 for f in files)
    top = [f for f in files if f["score"] > 0][:rule["hotspot_top"]]
    return {"prod_files": len(files), "prod_lines": lines, "test_files": test_files,
            "functions": sum(f["functions"] or 0 for f in files), "long_functions": long_n,
            "long_per_kloc": round(1000 * long_n / lines, 2) if lines else None,
            "deep_per_100": _per_100(sum(f["deep_lines"] for f in files), lines),
            "dup_per_100": _per_100(sum(f["dup_lines"] for f in files), lines),
            "untested_files": sum(1 for f in files if f["tested"] == UNTESTED),
            "unknown_files": sum(1 for f in files if f["tested"] == UNKNOWN),
            "untested_hotspots": sum(1 for f in top if f["tested"] == UNTESTED),
            "import_cycles": len(cycles), "unknown_edges": unknown_edges, "direct_deps": direct_deps}


def index_row(snap):
    """The one line of index.jsonl for a snapshot: {sha, date, scanned_at, ref, totals}."""
    return {"format": FORMAT, "sha": snap["sha"], "date": snap["date"], "scanned_at": snap["scanned_at"],
            "ref": snap["ref"], "totals": snap["totals"]}


# --- trend --------------------------------------------------------------------------------------------------------------

def _day(s):
    return datetime.date.fromisoformat(s)


def trend(rows, rule):
    """The newest of index rows `rows` against the median of those base_to_days..base_from_days older than it (module
    text): {latest, base: {n, from, to, values} or None, worse: [{metric, label, base, now}], better: [...]}."""
    if not rows:
        return {"latest": None, "base": None, "worse": [], "better": []}
    rows = sorted(rows, key=lambda r: (r["date"], r["scanned_at"]))
    latest = rows[-1]
    t = rule["trend"]
    end = _day(latest["date"])
    base_rows = [r for r in rows if t["base_to_days"] <= (end - _day(r["date"])).days <= t["base_from_days"]]
    if not base_rows:
        return {"latest": latest, "base": None, "worse": [], "better": []}
    values = {}
    for m in TREND_METRICS:
        xs = [r["totals"].get(m) for r in base_rows if r["totals"].get(m) is not None]
        values[m] = statistics.median(xs) if xs else None
    worse, better = [], []
    for m in TREND_METRICS:
        b, now = values[m], latest["totals"].get(m)
        if b is None or now is None:
            continue
        delta = now - b
        rel_ok = (abs(delta) >= t["relative"] * b) if b else delta != 0
        if abs(delta) >= t["min_delta"][m] and rel_ok and delta:
            (worse if delta > 0 else better).append({"metric": m, "label": TREND_LABEL[m], "base": b, "now": now})
    return {"latest": latest, "base": {"n": len(base_rows), "from": base_rows[0]["date"], "to": base_rows[-1]["date"],
                                       "values": values}, "worse": worse, "better": better}


# --- 1.4.0 H1-4: refactor candidates ------------------------------------------------------------------------------------

HEALTH_LABEL = defaults.LABEL_PREFIX + defaults.HEALTH_LABEL_NAME           # 1.4.0 merge 2: github.HEALTH_LABEL's
HEALTH_MARK = re.compile(r"<!-- guild:health path=(\S+?) -->")
"""The first line of a health Issue's body (H1-9) — the file it is about; its folder is the cooling area. The proposal-
issue device writes it (evolveissues.HEALTH_MARKER)."""
SAFETY_NET, REFACTOR, SHORTCUT_KIND = "safety-net", "refactor", "shortcut"
COMPLETED, NOT_PLANNED = "completed", "not_planned"
SHOWN = 10
STATE_KEYS = ("health_issues", "proposals_open", "held_paths", "started", "next_paths", "backpressure")


def area_of(path):
    """The cooling area of a file: its folder ('' at the root)."""
    return posixpath.dirname(path)


def targets_of(f):
    """The goal numbers of a refactor candidate's Issue (§5.1 ③ — the body only, never a judgment): the longest
    function under complexity.LONG_FUNCTION and the cycle undone when they apply, else a relative step (nesting 2
    less, the duplicated lines halved) — an absolute nesting line would be out of reach for a widget tree."""
    out = []
    if (f["function_len_max"] or 0) >= complexitymod.LONG_FUNCTION:
        out.append(f"가장 긴 함수 {f['function_len_max']}줄 → {complexitymod.LONG_FUNCTION}줄 미만")
    if f["cycle"]:
        out.append("import 순환 풀기")
    if not out and f["max_depth"] >= complexitymod.DEEP_DEPTH:
        out.append(f"최대 중첩 {f['max_depth']} → {f['max_depth'] - 2} 이하")
    if not out and f["dup_lines"]:
        out.append(f"중복 줄 {f['dup_lines']} → {f['dup_lines'] // 2} 이하")
    return out or ["복잡도 줄이기"]


def _days(a, b):
    return (_day(a[:10]) - _day(b[:10])).days


def candidates(snap, rule, state, today):
    """The refactor / safety-net Issue candidates of one snapshot under the caps (module text) — deterministic.
    `state` = {health_issues: [{number, state open / closed, reason completed / not_planned / None, created_at,
    closed_at, path}], proposals_open: n or None, held_paths, started: [Issue numbers, newest first], next_paths,
    backpressure} or None (unknown: nothing may be made); `today` YYYY-MM-DD."""
    caps = rule["caps"]
    blocked, used = [], {}
    if state is None:
        blocked.append("no-state")
        state = {}
    issues = [i for i in state.get("health_issues") or () if isinstance(i, dict)]
    open_n = sum(1 for i in issues if i.get("state") == "open")
    recent = sum(1 for i in issues if i.get("created_at") and _days(today, i["created_at"]) < 30)
    health_numbers = {i.get("number") for i in issues}
    started = list(state.get("started") or ())[:caps["share_last"]]
    share = sum(1 for n in started if n in health_numbers)
    proposals = state.get("proposals_open")
    used = {"open": open_n, "per_30_days": recent, "share": share, "started_counted": len(started),
            "shared_open": open_n + proposals if isinstance(proposals, int) else None}
    age = _days(today, snap["scanned_at"])
    if age > caps["snapshot_max_age_days"]:
        blocked.append("snapshot-stale")
    if open_n >= caps["open"]:
        blocked.append("open")
    if recent >= caps["per_30_days"]:
        blocked.append("per-30-days")
    if share >= caps["share_max"]:
        blocked.append("share")
    if isinstance(proposals, int) and open_n + proposals >= caps["shared_open_max"]:
        blocked.append("shared-open")
    if state.get("backpressure"):
        blocked.append("backpressure")
    allowed = 0 if blocked else min(caps["per_cycle"], caps["open"] - open_n, caps["per_30_days"] - recent,
                                    caps["shared_open_max"] - used["shared_open"] if used["shared_open"] is not None
                                    else caps["per_cycle"])
    cooled = {}
    for i in issues:
        if i.get("state") != "closed" or not i.get("path") or not i.get("closed_at"):
            continue
        days = caps["cooldown_merged_days"] if i.get("reason") == COMPLETED else caps["cooldown_closed_days"]
        left = days - _days(today, i["closed_at"])
        if left > 0:
            a = area_of(i["path"])
            cooled[a] = max(cooled.get(a, 0), left)
    open_paths = {i["path"] for i in issues if i.get("state") == "open" and i.get("path")}
    held = set(state.get("held_paths") or ())
    nxt = set(state.get("next_paths") or ())
    next_areas = {area_of(p) for p in nxt}
    rows, excluded = [], []
    for f in snap["files"]:
        if f["score"] <= 0:
            continue
        why = ("unknown-language" if f["kind"] not in GRAPH_KINDS else "open-issue" if f["path"] in open_paths
               else "held" if f["path"] in held else "cooling" if area_of(f["path"]) in cooled else None)
        if why:
            excluded.append({"path": f["path"], "why": why,
                             **({"days_left": cooled[area_of(f["path"])]} if why == "cooling" else {})})
            continue
        overlap = f["path"] in nxt or area_of(f["path"]) in next_areas
        rows.append({"path": f["path"], "score": f["score"],
                     "rank_score": round(f["score"] + (rule["next_overlap_bonus"] if overlap else 0), 4),
                     "next_overlap": overlap, "kind": SAFETY_NET if f["tested"] == UNTESTED else REFACTOR,
                     "targets": targets_of(f), "facts": {k: f[k] for k in (
                         "lines", "function_len_max", "max_depth", "deep_lines", "dup_lines", "changes", "fixes",
                         "review_items", "tested", "fan_in", "cycle")}})
    rows += _shortcut_rows(snap, rule, {r["path"] for r in rows}, open_paths, held, cooled, nxt, next_areas, excluded)
    rows.sort(key=lambda r: (-r["rank_score"], r["path"]))
    return {"format": FORMAT, "today": today, "snapshot": {"sha": snap["sha"], "date": snap["date"],
                                                          "scanned_at": snap["scanned_at"], "age_days": age},
            "caps": dict(caps), "used": used, "blocked_by": blocked, "allowed": max(allowed, 0),
            "candidates": rows[:SHOWN], "more": max(len(rows) - SHOWN, 0), "excluded": excluded[:SHOWN],
            "cooling": [{"area": a, "days_left": d} for a, d in sorted(cooled.items())]}


def _shortcut_rows(snap, rule, taken, open_paths, held, cooled, nxt, next_areas, excluded):
    """1.4.1 lean ②: a candidate of kind `shortcut` per file of the snapshot's `shortcuts` with one or more markers
    that name no revisit condition (a 1.4.0 snapshot has none) and no refactor / safety-net row already — its rank is
    the file's hotspot score (0 when unscored) + rule shortcut_bonus (+ the next-Issues bonus); an open health Issue's
    file, a held file and a cooling folder are left out as for the others. Its facts: the markers with no condition."""
    loose = {}
    for i in (snap.get("shortcuts") or {}).get("items") or ():
        if i["revisit"] is None and i["path"] not in taken:
            loose.setdefault(i["path"], []).append({"line": i["line"], "limit": i["limit"]})
    score = {f["path"]: f["score"] for f in snap["files"]}
    rows = []
    for p, marks in sorted(loose.items()):
        why = ("open-issue" if p in open_paths else "held" if p in held else "cooling" if area_of(p) in cooled
               else None)
        if why:
            excluded.append({"path": p, "why": why, **({"days_left": cooled[area_of(p)]} if why == "cooling" else {})})
            continue
        overlap = p in nxt or area_of(p) in next_areas
        s = score.get(p, 0.0)
        rows.append({"path": p, "score": s, "next_overlap": overlap, "kind": SHORTCUT_KIND,
                     "rank_score": round(s + rule["shortcut_bonus"] + (rule["next_overlap_bonus"] if overlap else 0), 4),
                     "targets": [f"다시 볼 조건 없는 지름길 {len(marks)}개 → 조건을 적거나 걷어내기"],
                     "facts": {"shortcuts": marks}})
    return rows


# --- 1.4.0 H1-8: the facts of features.health-facts --------------------------------------------------------------------

FACT_KEYS = ("path", "score", "function_len_max", "max_depth", "deep_lines", "dup_lines", "changes", "fixes",
             "tested", "fan_in", "cycle")
CHARS_PER_TOKEN = 4
"""in/health.md's budget is rule plan_gate.tokens; a token is taken as 4 characters (no tokenizer in the engine)."""


def related(snap, paths, top):
    """The first `top` scored files (score > 0) of `snap` the paths name: the file itself, or a file under a folder a
    path names (module text: §4 ⓑ — the Issue's likely paths; a named file's neighbours are not)."""
    names = {p.rstrip("/") for p in paths if isinstance(p, str) and p.strip()}
    out = []
    for f in snap["files"]:
        if f["score"] <= 0:
            continue
        if f["path"] in names or any(f["path"].startswith(n + "/") for n in names):
            out.append({k: f[k] for k in FACT_KEYS})
        if len(out) >= top:
            break
    return out


def plan_facts(snap, trend_result, paths, rule, stale=False):
    """plan_gate.health (module text §4): ⓐ the repository's trend in one line (the worse totals), ⓑ the hotspots of
    the paths the Issue names. Facts only — the leader may ask for structure fitness in the plan note; no new answer."""
    worse = [w["metric"] for w in trend_result["worse"]] if trend_result and trend_result.get("base") else []
    if not trend_result or trend_result.get("base") is None:
        line = "no base snapshot 30–90 days before — no trend"
    else:
        line = "worse: " + (", ".join(f"{w['metric']} {w['base']} → {w['now']}" for w in trend_result["worse"])
                            or "none")
    return {"sha": snap["sha"], "date": snap["date"], "stale": bool(stale), "trend": line, "worse": worse,
            "hotspots": related(snap, paths, rule["plan_gate"]["top"]), "paths": len(set(paths))}


def brief_md(facts, rule):
    """in/health.md of the design-writing role (§4): the same hotspots, within rule plan_gate.tokens."""
    lines = [f"# Code health of the paths this Issue names (engine facts, base {facts['sha'][:12]} {facts['date']})",
             "", f"Trend of the repository: {facts['trend']}." + (" The snapshot is older than the base (a scan "
                                                                  "would be too slow)." if facts["stale"] else ""),
             "", "Use it for the design's structure fitness: whether this change should tidy a hotspot first, or "
             "leave it for its own Issue. Numbers, never a verdict.", ""]
    if not facts["hotspots"]:
        lines.append("No hotspot among the paths the Issue and its analysis name.")
    else:
        lines += ["| file | score | longest function | max nesting | deep lines | duplicated | changes (fix) | test | "
                  "imported by | import cycle |", "|---|---|---|---|---|---|---|---|---|---|"]
        for h in facts["hotspots"]:
            known = (lambda v: "unknown" if v is None else v)
            cycle = "yes" if h["cycle"] else "no" if h["cycle"] is False else "unknown"
            lines.append(f"| `{h['path']}` | {h['score']} | {known(h['function_len_max'])} | {h['max_depth']} | "
                         f"{h['deep_lines']} | {h['dup_lines']} | {h['changes']} ({h['fixes']}) | {h['tested']} | "
                         f"{known(h['fan_in'])} | {cycle} |")
    text = "\n".join(lines) + "\n"
    cap = rule["plan_gate"]["tokens"] * CHARS_PER_TOKEN
    if len(text) > cap:
        text = text[:cap].rsplit("\n", 1)[0] + "\n(cut at the token budget)\n"
    return text


def done_facts(base, head, changed, rule):
    """done_gate.health (module text §4): the changed production files of `head` against `base` — a longest function
    that grew to rule done_gate.function_over lines or more (complexity's diff numbers see only new functions), max
    nesting up by depth_plus or more, a new import cycle holding a changed file, a new production file without a test
    link. Facts for the leader and the work log — nothing blocks."""
    dg = rule["done_gate"]
    b = {f["path"]: f for f in base["files"]}
    h = {f["path"]: f for f in head["files"]}
    changed = set(changed)
    items = []
    for p in sorted(changed):
        f = h.get(p)
        if f is None:
            continue
        old = b.get(p)
        if old is None:
            if f["tested"] == UNTESTED:
                items.append({"path": p, "kind": "new-untested"})
            continue
        lo, hi = old["function_len_max"] or 0, f["function_len_max"] or 0
        if hi >= dg["function_over"] and hi > lo:
            items.append({"path": p, "kind": "function-grew", "from": lo, "to": hi})
        if f["max_depth"] - old["max_depth"] >= dg["depth_plus"]:
            items.append({"path": p, "kind": "nesting-up", "from": old["max_depth"], "to": f["max_depth"]})
    old_cycles = {tuple(c) for c in base["cycles"]}
    cycles = [c for c in head["cycles"] if tuple(c) not in old_cycles and changed & set(c)]
    return {"base": base["sha"], "head": head["sha"], "items": items, "new_cycles": cycles,
            "changed_prod": sum(1 for p in changed if p in h)}


# --- 1.4.0 H1-9: the health Issue's draft (features.health-propose) ----------------------------------------------------

TYPE_LABEL = "type:refactor"
"""Both kinds are behaviour-preserving work (a safety net adds tests only): the type label the proposal device adds
when the repository has it (G1 §2.5 — FOLLOWUP_TYPE_LABELS' rule)."""
TITLE_MAX = 120
FACT_ROWS = (("lines", "줄"), ("function_len_max", "가장 긴 함수(줄)"), ("max_depth", "최대 중첩"),
             ("deep_lines", "깊은 줄"), ("dup_lines", "중복 줄"), ("changes", "90일 변경 커밋"), ("fixes", "그중 fix"),
             ("review_items", "PR 리뷰 지적"), ("tested", "테스트 연결"), ("fan_in", "이 파일을 import 하는 파일"),
             ("cycle", "import 순환"))


def _cell(v):
    return "모름" if v is None else ("예" if v is True else "아니오" if v is False else str(v).replace("|", "\\|"))


def issue_draft(row, snapshot):
    """The deterministic Issue of one candidate (design §5.4, decision H-5 — no LLM session; the analyze of that Issue
    writes the AC): {path, kind, title, labels, body}. The body's first line is HEALTH_MARK (health candidates reads
    it back: the file, the cooling area); the evidence table, the goal numbers, and the behaviour-preserving line."""
    p, f = row["path"], row["facts"]
    if row["kind"] == SHORTCUT_KIND:                     # 1.4.1 lean ②
        return _shortcut_draft(row, snapshot)
    if row["kind"] == SAFETY_NET:
        title = f"test(health): safety net for {p}"
        goal = ["이 파일의 공개 동작을 붙잡는 테스트(필요하면 시각 케이스)만 더한다 — **제품 코드는 바꾸지 않는다**.",
                "다음에 이 파일을 바꾸는 이슈가 기댈 안전망: 최근 fix 커밋이 고친 동작부터."]
    else:
        title = f"refactor(health): {p} — {row['targets'][0]}"
        goal = [f"목표 숫자: {'; '.join(row['targets'])}.",
                "**동작 불변** — 기존 테스트는 고치지 않고 그대로 초록. 숫자는 이슈의 목표일 뿐 판정이 아니다."]
    if len(title) > TITLE_MAX:
        title = title[:TITLE_MAX - 1] + "…"
    body = [f"<!-- guild:health path={p} -->",
            f"엔진의 코드 건강 스냅숏 `{snapshot['sha'][:12]}` ({snapshot['date']}) 이 고른 "
            f"{'안전망' if row['kind'] == SAFETY_NET else '리팩터'} 후보입니다(features.health-propose). "
            "인수 기준은 이 이슈의 analyze 가 씁니다.", "", "## 근거", "", "| 지표 | 값 |", "|---|---|",
            f"| 순위 점수 | {row['rank_score']}" + (" (다음 이슈와 겹침 가산)" if row["next_overlap"] else "") + " |",
            f"| 핫스폿 점수(저장소 안 백분위 가중합) | {row['score']} |"]
    body += [f"| {label} | {_cell(f.get(k))} |" for k, label in FACT_ROWS]
    body += ["", "## 목표", ""] + [f"- {g}" for g in goal]
    body += ["", "## 범위", "", f"- 대상 파일: `{p}` (같은 폴더는 이 이슈가 머지되면 "
             "60일, 머지 없이 닫히면 90일 동안 다시 제안되지 않습니다)",
             "- 이 이슈는 사람 승인 질문 없이 리더가 흐름·스프린트 refactor slot 의 몫 안에서 시작할 수 있고, 머지는 "
             "사람이 합니다. 원하지 않으면 머지 없이 닫으세요(거절 신호).", ""]
    return {"path": p, "kind": row["kind"], "title": title, "labels": [HEALTH_LABEL, TYPE_LABEL],
            "body": "\n".join(body)}


def _shortcut_draft(row, snapshot):
    """1.4.1 lean ②: the Issue of a `shortcut` candidate — the markers with no revisit condition, and the goal: each
    one gets its condition or is replaced by the full version (the analyze of the Issue decides which)."""
    p, marks = row["path"], row["facts"]["shortcuts"]
    title = f"refactor(health): {p} — 다시 볼 조건 없는 지름길 {len(marks)}개"
    if len(title) > TITLE_MAX:
        title = title[:TITLE_MAX - 1] + "…"
    body = [f"<!-- guild:health path={p} -->",
            f"엔진의 코드 건강 스냅숏 `{snapshot['sha'][:12]}` ({snapshot['date']}) 이 찾은, 다시 볼 조건이 없는 "
            "`shortcut:` 주석입니다(features.health-propose). 인수 기준은 이 이슈의 analyze 가 씁니다.", "", "## 근거", "",
            "| 줄 | 한계 |", "|---|---|"]
    body += [f"| {m['line']} | {_cell(m['limit'])} |" for m in marks]
    body += ["", "## 목표", "",
             "- 지름길마다 둘 중 하나: `shortcut: <한계>, <다시 볼 조건>` 으로 조건을 적거나(언제 다시 볼지 — 데이터 크기, "
             "사용자 수, 기능이 생길 때), 이제 필요하면 지름길을 제대로 된 구현으로 바꾼다.",
             "- 조건만 적는 것은 동작이 그대로다. 구현을 바꾸면 그 동작을 붙잡는 테스트가 먼저다.", "",
             "## 범위", "", f"- 대상 파일: `{p}` (같은 폴더는 이 이슈가 머지되면 60일, 머지 없이 닫히면 90일 동안 다시 "
             "제안되지 않습니다)",
             "- 이 이슈는 사람 승인 질문 없이 리더가 흐름·스프린트 refactor slot 의 몫 안에서 시작할 수 있고, 머지는 "
             "사람이 합니다. 원하지 않으면 머지 없이 닫으세요(거절 신호).", ""]
    return {"path": p, "kind": row["kind"], "title": title, "labels": [HEALTH_LABEL, TYPE_LABEL],
            "body": "\n".join(body)}


def drafts(report):
    """The Issues `health propose` would make now: the first report["allowed"] candidates of a candidates() report,
    in its order (none when a cap blocks)."""
    return [issue_draft(r, report["snapshot"]) for r in report["candidates"][:report["allowed"]]]
