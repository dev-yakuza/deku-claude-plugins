"""1.2.0 L4: policy.stages — which steps of a template an Issue runs (plan-4-5 §3.2 L4, 1.2.0 direction §5).

1.2.0 L6: with features.stage-select in effect the plan answer's revision skips the steps select drops and the
leader's `plan.drop` (driver._stage_select_plan), and the developer step's change puts back what put_back says
(driver._stage_select_put_back); the read command `engine.py stages simulate` applies it to the records. The rules
are data — data/policy/stage-select.json — this module holds no step or template name (target-design §6 R4):

  select(template, analysis, changed_paths, issue=None) → (steps, reasons)
      template       a template object (data/templates/<name>.json: {"template", "steps": [{"id", "role"?, …}]})
      analysis       the analysis fields (acparse.analysis_fields' dict: size, changes, …; L5 adds surfaces, R7 the
                     structure decision) or None
      changed_paths  the Issue's change — [path] or [{"path", "change"}] (facts.changed_files' rows) — or None while
                     it is not known (before the developer step)
      issue          the Issue number: its own docs/specs/<N>/ paths are the engine's documents, left out
    steps    the template's step ids in order without the dropped ones — None when a template rule says the template
             does not fit (pick another)
    reasons  [{"step" | "template", "rule", "action": keep | drop | exclude, "value": true | false | null, "why"}] —
             one row per rule that names a step of the template (value null = unknown: the step stays)

  reconcile(template, analysis, changed_paths, issue=None) → {"claims", "restore", "template"}   (1.2.0 L5)
      what the analysis said about the change (`changes` docs-only / config-only, `surfaces` — the table's `claims`)
      against the change once it is known, and what that undoes of a selection made on the analysis alone (paths
      unknown, the plan):
    claims    [{"claim", "field", "claimed", "paths", "why"}] — a claim whose `when` is true and whose `holds` is false
              on the change; `paths` = the changed paths that alone make it false
    restore   [{"step", "rules", "why"}] — the steps select dropped without the change and keeps with it, template order
              (the engine puts them back: L6), `rules` = the rules that dropped it on the analysis alone
    template  keep | exclude — exclude when a template rule says, on the change, that the template does not fit
  leader_droppable(template)   (1.2.0 L6) the role steps of the template a plan-gate leader may drop (`leader_drop`)
  put_back(template, dropped, analysis_then, analysis_now, changed_paths, issue=None) → [{"step", "by", "rules",
                               "why"}]   (1.2.0 L6) the dropped steps that go back on what is known now
  expand(text, switches)       (1.2.0 L5) `text` with every {{stage-select:<key>}} filled from the table's `texts`:
                               `on` with SWITCH among `switches` (features.stage-select in effect — the caller asks),
                               else `off`; ValueError for a key the table lacks
  path_kind(path) → (kind, screen)   kind = test | code | docs | config (the table's `path_kinds`), screen = a non-test
                                     path of a user-facing screen
  table()                            the rules (read once, checked: a rule may not name a step of `always`)

Three-valued: a condition is True, False or None (unknown — the analysis has no such field, the change is not known).
An unknown keeps the step and keeps the template. Pure: no git, no state, no file but the table.
"""

import json
import os
import re

from .. import codes, defaults, globs
from . import paths as policypaths

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "stage-select.json")
FORMAT = 1
KEEP, DROP, EXCLUDE = "keep", "drop", "exclude"
BY_ENGINE, BY_LEADER = "rule", "plan-drop"
"""1.2.0 L6: who dropped a step (state.stage_select.dropped[].by)."""
TEST, CODE = "test", "code"
SCREEN = "screen"
CHANGES = ("added", "modified", "deleted", "renamed")
_ABSENT = {"unknown": None, "false": False}
_SIZES = tuple(codes.Size.values())

SWITCH = "stage-select"
TEXT_TOKEN = re.compile(r"\{\{stage-select:([a-z0-9.-]+)\}\}")

_TABLE = []


def _check_condition(c, names, where):
    if not isinstance(c, dict) or not c:
        raise ValueError(f"{where}: a condition is an object, not {c!r}")
    if "absent" in c and c["absent"] not in _ABSENT:
        raise ValueError(f"{where}: absent is one of {sorted(_ABSENT)}")
    if "all" in c or "any" in c or "first_known" in c:
        (key, items), = c.items()
        if not isinstance(items, list) or not items:
            raise ValueError(f"{where}: {key} needs a list of conditions")
        for i, x in enumerate(items):
            _check_condition(x, names, f"{where}.{key}[{i}]")
    elif "not" in c:
        _check_condition(c["not"], names, f"{where}.not")
    elif "ref" in c:
        if c["ref"] not in names:
            raise ValueError(f"{where}: unknown condition {c['ref']!r}")
    elif "field" in c:
        if ("in" in c) == ("at_least" in c):
            raise ValueError(f"{where}: a field condition has `in` or `at_least`")
        if "at_least" in c and c["at_least"] not in _SIZES:
            raise ValueError(f"{where}: at_least is a size ({', '.join(_SIZES)})")
    elif "paths" in c:
        if c["paths"] not in ("any", "only") or not isinstance(c.get("kinds"), list) or not c["kinds"]:
            raise ValueError(f"{where}: paths any | only with kinds")
        if set(c.get("changes") or ()) - set(CHANGES):
            raise ValueError(f"{where}: changes are {', '.join(CHANGES)}")
    else:
        raise ValueError(f"{where}: unknown condition {c!r}")


def _check(t):
    if t.get("format") != FORMAT:
        raise ValueError(f"{TABLE_FILE}: format {t.get('format')!r}, expected {FORMAT}")
    always = set(t.get("always") or ())
    names = set(t.get("conditions") or {})
    for name, c in (t.get("conditions") or {}).items():
        _check_condition(c, names, f"conditions.{name}")
    seen = set()
    for r in t.get("rules") or ():
        rid = r.get("id")
        if not rid or rid in seen:
            raise ValueError(f"rule {rid!r}: an id of its own")
        seen.add(rid)
        if not r.get("steps") or set(r["steps"]) & always:
            raise ValueError(f"rule {rid}: steps, none of `always` ({sorted(set(r.get('steps') or ()) & always)})")
        if ("drop_if" in r) == ("keep_if" in r):
            raise ValueError(f"rule {rid}: drop_if or keep_if")
        _check_condition(r.get("drop_if") or r.get("keep_if"), names, f"rules.{rid}")
        if not r.get("why"):
            raise ValueError(f"rule {rid}: a why")
    for r in t.get("template_rules") or ():
        rid = r.get("id")
        if not rid or rid in seen or not r.get("template") or not r.get("why"):
            raise ValueError(f"template rule {rid!r}: an id of its own, a template and a why")
        seen.add(rid)
        _check_condition(r.get("exclude_if"), names, f"template_rules.{rid}")
    for r in t.get("claims") or ():
        rid = r.get("id")
        if not rid or rid in seen or not r.get("why") or "when" not in r or "holds" not in r:
            raise ValueError(f"claim {rid!r}: an id of its own, when, holds and a why")
        seen.add(rid)
        _check_condition(r["when"], names, f"claims.{rid}.when")
        _check_condition(r["holds"], names, f"claims.{rid}.holds")
    for key, row in (t.get("texts") or {}).items():
        if key != "_about" and not (isinstance(row, dict) and isinstance(row.get("off"), str)
                                    and isinstance(row.get("on"), str)):
            raise ValueError(f"texts.{key}: off and on, each a text")
    kinds = t.get("path_kinds") or {}
    if not kinds.get("fallback") or not isinstance(kinds.get("first"), list):
        raise ValueError("path_kinds: first and fallback")
    bad = sorted(set(t.get("leader_drop") or ()) & always)
    if bad:
        raise ValueError(f"leader_drop: none of `always` ({bad})")
    for row in kinds["first"]:
        for g in row.get("globs") or ():
            globs.match(g, "x")                 # a pattern globs cannot read is a ValueError here, not at a path
    for g in kinds.get("screen") or ():
        globs.match(g, "x")
    return t


def table():
    """data/policy/stage-select.json (read once, checked)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            _TABLE.append(_check(json.load(fh)))
    return _TABLE[0]


def path_kind(path):
    """(kind, screen) of one changed path: kind test (policy.paths: the commit gate's test path or the name rule),
    else the first `path_kinds.first` row whose globs match, else the fallback; screen = not a test and a screen glob."""
    pk = table()["path_kinds"]
    pc = policypaths.classify(path)
    if pc.gate_test or pc.name_test:
        return TEST, False
    kind = next((row["kind"] for row in pk["first"] if globs.match_any(row["globs"], path)), pk["fallback"])
    return kind, globs.match_any(pk.get("screen") or (), path) is not None


def _rows(changed_paths, issue):
    """[(path, change, kind, screen)] of the Issue's change, without its own docs/specs/<N>/."""
    if changed_paths is None:
        return None
    own = defaults.SPECS_DIR.replace("{issue}", str(issue)) + "/" if issue is not None else None
    out = []
    for p in changed_paths:
        path, change = (p.get("path"), p.get("change")) if isinstance(p, dict) else (p, None)
        if not isinstance(path, str) or not path or (own and path.startswith(own)):
            continue
        kind, screen = path_kind(path)
        out.append((path, change, kind, screen))
    return out


def _absent(c):
    return _ABSENT[c.get("absent", "unknown")]


def _field(c, analysis):
    v = (analysis or {}).get(c["field"]) if isinstance(analysis, dict) else None
    if v is None or v == [] or v == "":
        return _absent(c)
    if "at_least" in c:
        if v not in _SIZES:
            return None
        return _SIZES.index(v) >= _SIZES.index(c["at_least"])
    values = v if isinstance(v, (list, tuple)) else [v]
    return any(x in c["in"] for x in values)


def _paths(c, rows):
    if rows is None:
        return _absent(c)
    kinds = set(c["kinds"])
    if c["paths"] == "only":
        return bool(rows) and all(kind in kinds for _, _, kind, _ in rows)
    changes = set(c.get("changes") or ())
    return any((kind in kinds or (screen and SCREEN in kinds)) and (not changes or change in changes)
               for _, change, kind, screen in rows)


def evaluate(c, analysis, rows, conditions=None):
    """True / False / None (unknown) of one condition (see the module docstring)."""
    conditions = (table().get("conditions") or {}) if conditions is None else conditions
    if "ref" in c:
        return evaluate(conditions[c["ref"]], analysis, rows, conditions)
    if "not" in c:
        v = evaluate(c["not"], analysis, rows, conditions)
        return None if v is None else not v
    if "all" in c:
        vs = [evaluate(x, analysis, rows, conditions) for x in c["all"]]
        return False if False in vs else None if None in vs else True
    if "any" in c:
        vs = [evaluate(x, analysis, rows, conditions) for x in c["any"]]
        return True if True in vs else None if None in vs else False
    if "first_known" in c:
        for x in c["first_known"]:
            v = evaluate(x, analysis, rows, conditions)
            if v is not None:
                return v
        return None
    if "field" in c:
        return _field(c, analysis)
    return _paths(c, rows)


def select(template, analysis, changed_paths, issue=None):
    """(steps, reasons) — see the module docstring."""
    t = table()
    rows = _rows(changed_paths, issue)
    name = template.get("template")
    reasons = []
    for r in t.get("template_rules") or ():
        if r["template"] == name:
            v = evaluate(r["exclude_if"], analysis, rows)
            reasons.append({"template": name, "rule": r["id"], "action": EXCLUDE if v else KEEP, "value": v,
                            "why": r["why"]})
            if v:
                return None, reasons
    ids = [s["id"] for s in template.get("steps") or ()]
    roles = {s["id"]: s.get("role") for s in template.get("steps") or ()}
    dropped = set()
    for r in t.get("rules") or ():
        for step in r["steps"]:
            if step not in roles:
                continue
            if not roles[step]:
                raise ValueError(f"rule {r['id']}: {step} has no role (a machine or engine step stays)")
            if "drop_if" in r:
                v = evaluate(r["drop_if"], analysis, rows)
                drop = v is True
            else:
                v = evaluate(r["keep_if"], analysis, rows)
                drop = v is False
            reasons.append({"step": step, "rule": r["id"], "action": DROP if drop else KEEP, "value": v,
                            "why": r["why"]})
            if drop:
                dropped.add(step)
    for step, lead in (t.get("follows") or {}).items():
        if step in roles and lead in dropped:
            dropped.add(step)
            reasons.append({"step": step, "rule": "follows", "action": DROP, "value": True,
                            "why": f"its input is {lead}'s output, and {lead} is dropped"})
    return [s for s in ids if s not in dropped], reasons


def _fields_of(c):
    """The analysis fields a condition names (in order, once)."""
    out = []
    if "field" in c:
        out.append(c["field"])
    for key in ("all", "any", "first_known"):
        for x in c.get(key) or ():
            out += _fields_of(x)
    if "not" in c:
        out += _fields_of(c["not"])
    return list(dict.fromkeys(out))


def reconcile(template, analysis, changed_paths, issue=None):
    """1.2.0 L5: {"claims", "restore", "template"} — see the module docstring. ValueError when the change is not known
    (changed_paths None): there is nothing to check the analysis against."""
    if changed_paths is None:
        raise ValueError("reconcile needs the change (changed_paths)")
    t = table()
    rows = _rows(changed_paths, issue)
    claims = []
    for r in t.get("claims") or ():
        if evaluate(r["when"], analysis, None) is not True or evaluate(r["holds"], analysis, rows) is not False:
            continue
        paths = [row[0] for row in rows if evaluate(r["holds"], analysis, [row]) is False]
        if not paths:
            continue                    # no changed path says otherwise (an empty change contradicts no claim)
        fields = _fields_of(r["when"])
        claims.append({"claim": r["id"], "field": fields[0] if fields else None,
                       "claimed": (analysis or {}).get(fields[0]) if fields else None, "paths": paths, "why": r["why"]})
    planned, plan_reasons = select(template, analysis, None, issue)
    actual, _ = select(template, analysis, changed_paths, issue)
    restore = []
    if planned is not None and actual is not None:
        for step in actual:
            if step not in planned:
                rules = [x["rule"] for x in plan_reasons if x.get("step") == step and x["action"] == DROP]
                why = [x["why"] for x in plan_reasons if x.get("step") == step and x["action"] == DROP]
                restore.append({"step": step, "rules": rules, "why": why[0] if why else ""})
    return {"claims": claims, "restore": restore, "template": EXCLUDE if actual is None else KEEP}


def leader_droppable(template):
    """1.2.0 L6: the role steps of `template` a plan-gate leader may drop (the table's `leader_drop`), in order."""
    allowed = set(table().get("leader_drop") or ())
    return [s["id"] for s in template.get("steps") or () if s["id"] in allowed and s.get("role")]


def _keep_rules(step):
    return [r for r in table().get("rules") or () if step in r["steps"] and "keep_if" in r]


def put_back(template, dropped, analysis_then, analysis_now, changed_paths, issue=None):
    """1.2.0 L6: which of the `dropped` steps ([{"step", "by": BY_ENGINE | BY_LEADER}]) go back now —
    [{"step", "by", "rules", "why"}] in template order.

    An engine drop goes back when select keeps the step on what is known now (`analysis_now` — the analysis with the
    later facts, the design's structure decision — and the change); a leader drop when a keep rule of the step is
    true now and was not on what the leader saw (`analysis_then`, the change unknown) — the change or a later fact
    made the step necessary, the leader's reason predates it. A step a `follows` row ties to one that goes back goes
    back with it. Unknown is no reason to put a step back (the drop stands)."""
    by = {d["step"]: d.get("by") for d in dropped or ()}
    if not by:
        return []
    order = [s["id"] for s in template.get("steps") or ()]
    rows = _rows(changed_paths, issue)
    kept, reasons = select(template, analysis_now, changed_paths, issue)
    out = {}
    for step, who in by.items():
        if who == BY_LEADER:
            hit = [r for r in _keep_rules(step) if evaluate(r["keep_if"], analysis_now, rows) is True
                   and evaluate(r["keep_if"], analysis_then, None) is not True]
            if hit:
                out[step] = {"step": step, "by": who, "rules": [r["id"] for r in hit], "why": hit[0]["why"]}
        elif kept is not None and step in kept:
            why = [x for x in reasons if x.get("step") == step and x["action"] == KEEP and x["value"] is True] or \
                [x for x in reasons if x.get("step") == step and x["action"] == KEEP and x["value"] is not None]
            out[step] = {"step": step, "by": who, "rules": [x["rule"] for x in why],
                         "why": why[0]["why"] if why else "no rule drops it on what is known now"}
    for step, lead in (table().get("follows") or {}).items():
        if step in by and step not in out and lead in out:
            out[step] = {"step": step, "by": by[step], "rules": ["follows"], "why": f"it goes with {lead}"}
    return [out[s] for s in order if s in out]


def expand(text, switches=()):
    """1.2.0 L5: `text` with its {{stage-select:<key>}} tokens filled — see the module docstring."""
    if "{{stage-select:" not in text:
        return text
    rows = table().get("texts") or {}
    side = "on" if SWITCH in (switches or ()) else "off"

    def fill(m):
        if m.group(1) not in rows or m.group(1) == "_about":
            raise ValueError(f"no stage-select text {m.group(1)!r}")
        return rows[m.group(1)][side]
    return TEXT_TOKEN.sub(fill, text)
