"""1.2.0 S1: architecture baseline (ratchet) — structure counts may go down, never up.

Counted now and compared with tests/fixtures/architecture-baseline.json:
- step_names            special_cases.py's step / run / check / op / role name sites, per module (design
                        coupling-measurements §3.1, recorded 108 / 17 modules)
- step_names_same_kind  the other forms of choosing by such a name (call argument, subscript, match, template
                        name, module constants holding names and the tests against them), per module
- same_layer            the declared same-layer exceptions of tests/test_contracts.py SAME_LAYER (recorded 51) and
                        how many of them no import uses
- target_layers         imports test_contracts.TARGET_LAYERS calls wrong (report-only table, design target-design §1.1)
- rule_markers          engine-rule marker phrases in data/tasks/**, frames/**, roles/** per file and marker
                        (design target-design §6 R7)

A count above the baseline fails. A count below it passes and prints a note to lower the baseline — the test never
writes the file. `python3 -B -m tests.test_architecture_baseline --print` prints the current numbers in the file's
shape.
"""

import json
import os
import sys
import unittest

from tests.helpers import architecture as A
from tests.test_contracts import LAYERS, SAME_LAYER, TARGET_LAYERS

BASELINE = os.path.join(A.ENGINE, "tests", "fixtures", "architecture-baseline.json")


def load_baseline():
    with open(BASELINE, encoding="utf-8") as f:
        return json.load(f)


def current(markers):
    sl = A.same_layer(LAYERS, SAME_LAYER)
    up, same = A.target_violations(TARGET_LAYERS)
    return {
        "step_names": A.per_module(A.step_name_sites()),
        "step_names_same_kind": A.per_module(A.same_kind_sites()),
        "same_layer": {"declared": sl["declared"], "unused": len(sl["unused"])},
        "target_layers": {"upward": len(up), "same_layer": len(same)},
        "rule_markers": A.rule_markers(markers),
    }


def _flat(d, prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flat(v, key + " / "))
        else:
            out[key] = v
    return out


def _markers(base):
    return [m for group in base["rule_markers"]["markers"].values() for m in group]


class ArchitectureBaseline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = load_baseline()
        cls.now = current(_markers(cls.base))

    def ratchet(self, section, base, now):
        """Every key of `now` at most its baseline value (a key the baseline lacks is 0); a lower value is a note."""
        base, now = _flat(base), _flat(now)
        grown = {k: (base.get(k, 0), v) for k, v in now.items() if v > base.get(k, 0)}
        lower = {k: (v, now.get(k, 0)) for k, v in base.items() if now.get(k, 0) < v}
        if lower:
            sys.stderr.write(f"\narchitecture baseline [{section}] went down — lower {os.path.relpath(BASELINE, A.ENGINE)}: "
                             + ", ".join(f"{k} {a} -> {b}" for k, (a, b) in sorted(lower.items())) + "\n")
        self.assertEqual(grown, {}, f"[{section}] grew above the baseline (baseline, now). A structure count may only "
                                    "go down: move the name / import / rule text where target-design puts it instead")

    def test_step_name_sites_do_not_grow(self):
        self.ratchet("step_names", self.base["step_names"], self.now["step_names"])

    def test_same_kind_name_sites_do_not_grow(self):
        self.ratchet("step_names_same_kind", self.base["step_names_same_kind"], self.now["step_names_same_kind"])

    def test_same_layer_exceptions_do_not_grow(self):
        self.ratchet("same_layer", self.base["same_layer"], self.now["same_layer"])

    def test_target_layer_violations_do_not_grow(self):
        self.ratchet("target_layers", self.base["target_layers"], self.now["target_layers"])

    def test_rule_markers_in_instructions_do_not_grow(self):
        self.ratchet("rule_markers", with_v2(self.base["rule_markers"]["files"], self.now["rule_markers"]),
                     self.now["rule_markers"])


class PlainRun(unittest.TestCase):
    """1.3.0 E2 (design §6 commit 6, §8): runner.run_plain runs a command WITHOUT the sandbox. Only the human evidence
    helper — started by a person in a terminal, who types the request id — may call it; the engine never runs a role's
    code outside srt by its own decision (E1 §6, F11)."""

    def test_only_the_helper_calls_run_plain(self):
        import re
        pkg = os.path.join(A.ENGINE, "gxengine")
        callers = []
        for dirpath, _, names in os.walk(pkg):
            for n in names:
                if not n.endswith(".py"):
                    continue
                path = os.path.join(dirpath, n)
                with open(path, encoding="utf-8") as f:
                    if re.search(r"\brun_plain\b", f.read()):
                        callers.append(os.path.relpath(path, pkg))
        self.assertEqual(sorted(callers), ["evidencehelper.py", "runner.py"])


def with_v2(base, now):
    """The baseline with each v2 text (1.2.0 R6: data/<kind>/v2/<path>, which takes its original's place once W0 picks
    it) held to its original's counts — the second edition may keep a marker its original has, never add one (and
    one it keeps fewer of asks no fixture line: the fixture holds no v2 key)."""
    out = dict(base)
    for f, counts in now.items():
        kind, sep, rel = f.partition("/v2/")
        if sep and f not in out:
            orig = base.get(f"{kind}/{rel}", {})
            out[f] = {m: min(n, orig.get(m, 0)) for m, n in counts.items()}
    return out


class Counters(unittest.TestCase):
    """The counters themselves see what they claim to see (a counter that sees nothing keeps every ratchet green)."""

    def test_the_counted_forms(self):
        import ast
        cl = A._Classifier()
        src = (
            "from . import codes\n"
            "LOCAL = ('repro-red', 'x')\n"
            "ONE = 'done-gate'\n"
            "def f(step, d, t):\n"
            "    if step == 'create-pr': pass\n"                       # special_cases: name
            "    if step in codes.EVIDENCE_COMMANDS: pass\n"           # special_cases: name-set
            "    x = {'developer': 1}\n"                               # special_cases: dict-key:role
            "    g(d, 'done-gate')\n"                                  # same kind: call-arg
            "    d['repro-red']\n"                                     # same kind: subscript
            "    if t == 'refactor-net': pass\n"                       # same kind: template (not a step name)
            "    if step in LOCAL or step == ONE: pass\n"              # same kind: local-set-test ×2
            "    step.startswith('review-')\n"                         # same kind: prefix
            "    match step:\n"
            "        case 'safety-net-proof': pass\n"                  # same kind: match
        )
        tree = ast.parse(src)
        v = A._SpecialCases(cl)
        v.visit(tree)
        self.assertEqual(sorted(h[3] for h in v.hits), ["dict-key:role", "name", "name-set"])
        sets, every = A._local_name_sets(cl, tree)
        self.assertEqual((set(sets), every), ({"LOCAL"}, {"LOCAL", "ONE"}))
        w = A._SameKind(cl, every)
        w.visit(tree)
        self.assertEqual(sorted(h[3] for h in w.hits),
                         ["call-arg", "local-set-test", "local-set-test", "match", "prefix", "subscript", "template"])


if __name__ == "__main__":
    if "--print" in sys.argv:
        print(json.dumps(current(_markers(load_baseline())), indent=2, ensure_ascii=False))
    else:
        unittest.main()
