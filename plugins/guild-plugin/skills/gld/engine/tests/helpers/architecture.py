"""1.2.0 S1: structure counts of the engine for tests/test_architecture_baseline.py (read only, standard library).

Moved from the design folder's architecture/tools/special_cases.py and layers.py (the originals stay there) so the
baseline test does not depend on that folder. `step_name_sites` counts exactly what special_cases.py counts (the
recorded 108 of coupling-measurements §3.1); `same_kind_sites` counts the other forms of "choose by a step / role /
template name" that special_cases.py does not see; `same_layer` is layers.py's same-layer part; `rule_markers` counts
the engine-rule marker phrases in the hand-written instructions (target-design §6 R7).
"""

import ast
import json
import os
import re
from collections import defaultdict

ENGINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PKG = os.path.join(ENGINE, "gxengine")
DATA = os.path.join(ENGINE, "data")

# --- special_cases.py ---------------------------------------------------------------------------------------------

NAME_CLASSES = ("PluginCommand", "CheckKind", "OpKind", "PathRuleKind", "SafetyNet")
NAME_SETS = {"EVIDENCE_COMMANDS", "GIT_FACT_COMMANDS", "STAGE2_PLUGIN_COMMANDS", "WORK_ROLES", "STAGE3_OPS",
             "STAGE1_OPS", "STAGE2_OPS", "TYPE_TEMPLATES", "STAGE3_TEMPLATES", "TEMPLATE_PATH_KINDS"}
GENERIC = {"test", "lint", "build", "setup", "design", "pr", "e2e", "typecheck", "fix", "followups", "qa"}
# 'qa' kept out of plain-literal matching (also a label / stage name); counted via role tests
KIND_NAMES = {"ROLE", "RUN", "CHECK", "OP"}


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def vocabulary():
    """-> (step / run / check / op names, role names, template names, codes members naming a step) of the engine."""
    names, roles, templates = set(), set(), set()
    tdir = os.path.join(DATA, "templates")
    for f in sorted(os.listdir(tdir)):
        t = _load(os.path.join(tdir, f))
        templates.add(t["template"])
        for s in t["steps"]:
            names.add(s["id"])
            for k in ("run", "check", "op"):
                if k in s:
                    names.add(s[k])
            if "role" in s:
                roles.add(s["role"])
    for e in _load(os.path.join(DATA, "catalog.json"))["entries"]:
        names.add(e["id"])
        roles.add(e["role"])
    templates.add(_load(os.path.join(DATA, "start.json"))["template"])     # not in special_cases.py: same-kind only
    names |= {"plan-gate", "ac-format", "analyze", "triage"}
    roles |= {"leader", "requirements-engineer", "tech-lead"}
    from gxengine import codes
    member_vals = {}
    for cls in NAME_CLASSES:
        c = getattr(codes, cls, None)
        if c is None:
            continue
        for m in c:
            if cls in ("PathRuleKind", "SafetyNet") and m.value not in ("safety-net", "test-code"):
                continue      # path-rule kinds (irreversible, risk, verification ...) and the analysis value "none"
            member_vals[(cls, m.name)] = m.value
    return names, roles, templates, member_vals


def attr_chain(n):
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
    return list(reversed(parts))


class _Classifier:
    def __init__(self):
        self.names, self.roles, self.templates, self.member_vals = vocabulary()

    def literal(self, v):
        """kind of a string literal: name / role / None (special_cases.py's rule)."""
        if v in self.names and v not in GENERIC:
            return "name"
        if v in self.roles:
            return "role"
        return None

    def classify(self, node):
        """-> list of (label, kind) for a comparison operand (special_cases.py's classify)."""
        out = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                k = self.literal(sub.value)
                if k:
                    out.append((sub.value, k))
            elif isinstance(sub, ast.Attribute):
                ch = attr_chain(sub)
                for i in range(len(ch) - 1):
                    key = (ch[i], ch[i + 1])
                    if key in self.member_vals:
                        out.append((self.member_vals[key], "name"))
                    if ch[i] == "StepKind" and ch[i + 1] in KIND_NAMES:
                        out.append(("StepKind." + ch[i + 1], "kind"))
                if ch and ch[-1] in NAME_SETS:
                    out.append((ch[-1], "name-set"))
            elif isinstance(sub, ast.Name) and sub.id in NAME_SETS:
                out.append((sub.id, "name-set"))
            elif isinstance(sub, ast.Name) and sub.id in ("ROLE", "RUN", "CHECK", "OP", "_ROLE", "_RUN", "_CHECK", "_OP"):
                out.append(("StepKind." + sub.id.strip("_"), "kind"))
        return out

    def direct(self, node, templates=False):
        """(label, kind) of one expression that is itself a step / role (/ template) name, else None. A template name
        ("start", "feature", "bug") is also a plain word — only constants and comparisons look for it."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            k = self.literal(node.value)
            if k:
                return node.value, k
            if templates and node.value in self.templates:
                return node.value, "template"
            return None
        if isinstance(node, ast.Attribute):
            ch = attr_chain(node)
            for i in range(len(ch) - 1):
                if (ch[i], ch[i + 1]) in self.member_vals:
                    return self.member_vals[(ch[i], ch[i + 1])], "name"
        return None


class _SpecialCases(ast.NodeVisitor):
    def __init__(self, cl):
        self.cl = cl
        self.hits = []
        self.fn = ["<module>"]

    def visit_FunctionDef(self, n):
        self.fn.append(n.name)
        self.generic_visit(n)
        self.fn.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Compare(self, n):
        seen = set()
        for side in [n.left] + list(n.comparators):
            for lab, kind in self.cl.classify(side):
                if (lab, kind) not in seen:
                    seen.add((lab, kind))
                    self.hits.append((n.lineno, self.fn[-1], lab, kind))
        self.generic_visit(n)

    def visit_Dict(self, n):
        for k in n.keys:
            if k is None:
                continue
            for lab, kind in self.cl.classify(k):
                if kind in ("name", "role"):
                    self.hits.append((k.lineno, self.fn[-1], lab, "dict-key:" + kind))
        self.generic_visit(n)


def _modules():
    for f in sorted(os.listdir(PKG)):
        if f.endswith(".py"):
            with open(os.path.join(PKG, f), encoding="utf-8") as fh:
                yield f[:-3], ast.parse(fh.read())


def step_name_sites():
    """{module: [(line, function, label, kind)]} — special_cases.py's sites without the grammar kind tests
    (StepKind.ROLE / RUN / CHECK / OP). Its TOTAL minus 'kind' is the recorded 108."""
    cl = _Classifier()
    out = {}
    for mod, tree in _modules():
        v = _SpecialCases(cl)
        v.visit(tree)
        hits = [h for h in v.hits if h[3] != "kind"]
        if hits:
            out[mod] = hits
    return out


# --- the same kind that special_cases.py does not see -------------------------------------------------------------

STRING_TESTS = {"startswith", "endswith", "removeprefix", "removesuffix"}


class _SameKind(ast.NodeVisitor):
    """Other forms of choosing by a step / role / template name:
    call-arg       f(state, "done-gate"), x.get("repro-red"), find(codes.PluginCommand.REPRO_RED)
    subscript      d["done-gate"]
    match          case "create-pr":
    template       a template name compared (template == "bug") — special_cases.py knows no template names
    local-set      a module / class constant holding names (_DONE_GATE_DOCS = ("analysis", …), TEMPLATE_NAME = "feature")
    local-set-test a comparison against such a constant (x in _LOCAL_NAMES)
    prefix         s.startswith("review-") — a part of a name chooses steps
    """

    def __init__(self, cl, local_sets):
        self.cl = cl
        self.local_sets = local_sets
        self.hits = []
        self.fn = ["<module>"]

    def visit_FunctionDef(self, n):
        self.fn.append(n.name)
        self.generic_visit(n)
        self.fn.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def _hit(self, node, lab, kind):
        self.hits.append((node.lineno, self.fn[-1], lab, kind))

    def visit_Call(self, n):
        f = n.func
        if isinstance(f, ast.Attribute) and f.attr in STRING_TESTS:
            for a in n.args:
                for c in ast.walk(a):
                    if isinstance(c, ast.Constant) and isinstance(c.value, str) and self._prefix(c.value):
                        self._hit(n, c.value, "prefix")
        else:
            for a in list(n.args) + [k.value for k in n.keywords]:
                d = self.cl.direct(a)
                if d:
                    self._hit(n, d[0], "call-arg")
        self.generic_visit(n)

    def _prefix(self, v):
        if len(v) < 3 or self.cl.literal(v):
            return False
        every = self.cl.names | self.cl.roles | self.cl.templates
        return sum(1 for x in every if x != v and (x.startswith(v) or x.endswith(v))) >= 2

    def visit_Subscript(self, n):
        d = self.cl.direct(n.slice)
        if d:
            self._hit(n, d[0], "subscript")
        self.generic_visit(n)

    def visit_MatchValue(self, n):
        d = self.cl.direct(n.value)
        if d:
            self._hit(n, d[0], "match")
        self.generic_visit(n)

    def visit_Compare(self, n):
        for side in [n.left] + list(n.comparators):
            for sub in ast.walk(side):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and not self.cl.literal(sub.value) \
                        and sub.value in self.cl.templates:
                    self._hit(n, sub.value, "template")
                elif isinstance(sub, ast.Name) and sub.id in self.local_sets:
                    self._hit(n, sub.id, "local-set-test")
                elif isinstance(sub, ast.Attribute) and sub.attr in self.local_sets:
                    self._hit(n, sub.attr, "local-set-test")
        self.generic_visit(n)


def _local_name_sets(cl, tree):
    """Module-level constants (not NAME_SETS, not a dict — dict keys are special_cases.py's) whose value holds a step /
    role / template name -> ({collection name: line}, {every such name}). Class bodies (the codes enums: the names'
    one definition) and single-string constants (a directory or label name as often as a step) are not counted as
    definitions; a comparison against any of them is."""
    sets, every = {}, set()
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            target, value = n.targets[0].id, n.value
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            target, value = n.target.id, n.value
        else:
            continue
        if target in NAME_SETS or isinstance(value, ast.Dict):
            continue
        if any(cl.direct(c, templates=True) for c in ast.walk(value) if isinstance(c, (ast.Constant, ast.Attribute))):
            every.add(target)
            if isinstance(value, (ast.Tuple, ast.List, ast.Set, ast.Call)):
                sets[target] = n.lineno
    return sets, every


def same_kind_sites():
    """{module: [(line, function, label, kind)]} of the forms in _SameKind (none of them counted in step_name_sites)."""
    cl = _Classifier()
    out = {}
    for mod, tree in _modules():
        sets, every = _local_name_sets(cl, tree)
        v = _SameKind(cl, every)
        v.visit(tree)
        hits = list(v.hits) + [(line, "<module>", name, "local-set") for name, line in sets.items()]
        if hits:
            out[mod] = sorted(hits)
    return out


def per_module(sites):
    return {m: len(h) for m, h in sorted(sites.items())}


# --- layers.py ----------------------------------------------------------------------------------------------------

def internal_imports(path):
    """gxengine modules one file imports (relative or absolute)."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level >= 1:
                if node.module:
                    out.add(node.module.split(".")[0])
                else:
                    out.update(a.name for a in node.names)
            elif node.module and node.module.split(".")[0] == "gxengine":
                rest = node.module.split(".")[1:]
                out.update(rest[:1] or [a.name for a in node.names])
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] == "gxengine" and "." in a.name:
                    out.add(a.name.split(".")[1])
    return out


def import_graph():
    return {f[:-3]: internal_imports(os.path.join(PKG, f))
            for f in sorted(os.listdir(PKG)) if f.endswith(".py") and f != "__init__.py"}


def same_layer(layers, declared):
    """layers.py's same-layer facts: declared, used, declared-but-unused."""
    deps = import_graph()
    used = {(m, d) for m, ds in deps.items() for d in ds if layers.get(d) == layers.get(m)}
    return {"declared": len(declared), "used": len(used & set(declared)),
            "unused": sorted(set(declared) - used)}


TARGET_ORDER = ("base", "infra", "core", "policy", "steps", "apps")
SAME_LAYER_OK = {"base", "infra", "apps"}
"""target-design §1: same-layer imports stay only within base and infra; apps may use anything; core, policy and steps
modules do not import each other's layer (steps never import steps)."""


def target_violations(target):
    """-> (upward imports, same-layer imports outside base / infra / apps) under the target layer table."""
    rank = {n: i for i, n in enumerate(TARGET_ORDER)}
    up, same = [], []
    for m, ds in import_graph().items():
        for d in sorted(ds):
            if d not in target or m not in target:
                continue
            if rank[target[d]] > rank[target[m]]:
                up.append((m, d))
            elif target[d] == target[m] and target[m] not in SAME_LAYER_OK:
                same.append((m, d))
    return sorted(up), sorted(same)


# --- rule markers in the hand-written instructions ----------------------------------------------------------------

INSTRUCTION_DIRS = ("tasks", "frames", "roles")


def rule_markers(markers):
    """{relative path: {marker: count}} of every marker (case-insensitive) in data/tasks/**, frames/**, roles/**."""
    pats = {m: re.compile(re.escape(m), re.IGNORECASE) for m in markers}
    out = {}
    for d in INSTRUCTION_DIRS:
        for dirpath, _, files in os.walk(os.path.join(DATA, d)):
            for f in sorted(files):
                if not f.endswith(".md"):
                    continue
                p = os.path.join(dirpath, f)
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
                counts = {m: len(r.findall(text)) for m, r in pats.items()}
                counts = {m: n for m, n in counts.items() if n}
                if counts:
                    out[os.path.relpath(p, DATA).replace(os.sep, "/")] = counts
    return dict(sorted(out.items()))
