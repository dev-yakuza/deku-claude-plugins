"""1.2.0 R8a: policy.methods — which ways of working an Issue may pick (plan-4-5 §3.1 R8a, 1.2.0 direction 추가 결정:
방법론; pending-for-user 12-01 "방법론 선택·진화").

Same-behaviour stage: nothing in the engine calls it (R8b puts the candidates in `in:methods.md`, has analyze / design
answer `method{id, why}`, the plan-gate leader confirm it and the work log say it). The methods are data —
data/methods/<kind>.json, one file per kind of work (test, bug, refactor, design) — and this module holds no method,
kind or step name (target-design §6 R4). The engine narrows (judgment 0); the role picks; the leader confirms.

  candidates(repo_facts, analysis) → {kind: {"default", "candidates", "reasons"}}
      repo_facts  {"paths": [tracked path], "dependencies": [name], "tags": [tag]} — each optional (an absent list:
                  the signals read from it are unknown) — or None
      analysis    the analysis fields (acparse.parse_analysis' dict: type, size, risk_kinds, changes, …; L5 adds
                  surfaces) or None
    one entry per kind whose `applies_if` is true (absent: always). `candidates` = the default first, then each
    alternative whose `when` is true; `reasons` = [{"method", "action": offer | skip, "value": true | false | null,
    "why"}], one row per alternative. Unknown never offers an alternative: the default stays (a missing signal must
    not add a choice).
  signals(kind, repo_facts) → {"repo.<signal>": true | false | None}
  text(method_id)            the procedure of a method (data/methods/<id>.md) — loaded only for the picked method
  table()                    {kind: the file} (read once, checked: the default is a method, method ids are unique
                             over every kind, each has its .md and each .md a method, a bad condition is a ValueError)

1.4.0 P8: set_repo_methods / repo_methods / kind_methods — the methods a repository's contract overrides add for the
Issue this process runs (always offered, their text the repository's).

Conditions are policy.stages' (data/policy/stage-select.json `_about`): one condition language for the engine's
narrowing rules. A signal is the analysis-like field `repo.<signal>`, so a condition reads
{"field": "repo.<signal>", "in": [true]}. Pure: no git, no state, no files but data/methods.
"""

import json
import os
import re

from .. import globs
from . import stages

METHODS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                           "methods")
FORMAT = 1
OFFER, SKIP = "offer", "skip"
SIGNAL_FIELD = "repo."
SOURCES = ("paths", "dependencies", "tags")
_NAME = re.compile(r"\A[a-z][a-z0-9]*(-[a-z0-9]+)*\Z")

_TABLE = {}


def _check(kind, t, seen):
    where = f"data/methods/{kind}.json"
    if t.get("format") != FORMAT:
        raise ValueError(f"{where}: format {t.get('format')!r}, expected {FORMAT}")
    for name, sig in (t.get("signals") or {}).items():
        if not _NAME.match(name) or not isinstance(sig, dict) or len(sig) != 1 or next(iter(sig)) not in SOURCES:
            raise ValueError(f"{where}: signal {name!r} is one of {', '.join(SOURCES)} with a list")
        (source, values), = sig.items()
        if not isinstance(values, list) or not values or not all(isinstance(v, str) and v for v in values):
            raise ValueError(f"{where}: signal {name}: a list of names or globs")
        if source != "dependencies":
            for g in values:
                globs.match(g, "x")             # a pattern globs cannot read is a ValueError here, not at a path
    if "applies_if" in t:
        stages._check_condition(t["applies_if"], set(), f"{where} applies_if")
    ids = []
    for m in t.get("methods") or ():
        mid = m.get("id")
        if not isinstance(mid, str) or not _NAME.match(mid) or mid in seen or mid in ids:
            raise ValueError(f"{where}: method {mid!r} — an id of its own over every kind")
        if not m.get("why"):
            raise ValueError(f"{where}: method {mid}: a why")
        if "when" in m:
            stages._check_condition(m["when"], set(), f"{where} {mid}.when")
            _check_signals(m["when"], t.get("signals") or {}, f"{where} {mid}.when")
        elif mid != t.get("default"):
            raise ValueError(f"{where}: method {mid}: an alternative has a `when`")
        if not os.path.isfile(os.path.join(METHODS_DIR, mid + ".md")):
            raise ValueError(f"{where}: method {mid}: no data/methods/{mid}.md")
        ids.append(mid)
    if t.get("default") not in ids:
        raise ValueError(f"{where}: the default {t.get('default')!r} is one of its methods")
    if "when" in next(m for m in t["methods"] if m["id"] == t["default"]):
        raise ValueError(f"{where}: the default has no `when`")
    return ids


def _check_signals(c, names, where):
    """A `repo.<signal>` field names a signal of its file."""
    for key in ("all", "any", "first_known"):
        for x in c.get(key) or ():
            _check_signals(x, names, where)
    if "not" in c:
        _check_signals(c["not"], names, where)
    field = c.get("field") or ""
    if field.startswith(SIGNAL_FIELD) and field[len(SIGNAL_FIELD):] not in names:
        raise ValueError(f"{where}: no signal {field[len(SIGNAL_FIELD):]!r} in the file")


def table():
    """{kind: data/methods/<kind>.json} (read once, checked — see the module docstring)."""
    if not _TABLE:
        out, seen = {}, set()
        for f in sorted(os.listdir(METHODS_DIR)):
            if f.endswith(".json"):
                with open(os.path.join(METHODS_DIR, f), encoding="utf-8") as fh:
                    t = json.load(fh)
                seen.update(_check(f[:-len(".json")], t, seen))
                out[f[:-len(".json")]] = t
        extra = sorted(f[:-len(".md")] for f in os.listdir(METHODS_DIR) if f.endswith(".md")
                       and f[:-len(".md")] not in seen)
        if extra:
            raise ValueError(f"data/methods: procedures without a method: {', '.join(extra)}")
        _TABLE.update(out)
    return _TABLE


def _signal(spec, repo_facts):
    (source, values), = spec.items()
    got = (repo_facts or {}).get(source)
    if got is None:
        return None
    if source == "dependencies":
        return bool(set(values) & set(got))
    return any(globs.match_any(values, x) is not None for x in got if isinstance(x, str) and x)


def signals(kind, repo_facts):
    """{"repo.<signal>": True / False / None} of one kind's signals over `repo_facts`."""
    return {SIGNAL_FIELD + name: _signal(spec, repo_facts)
            for name, spec in (table()[kind].get("signals") or {}).items()}


_REPO = []
"""1.4.0 P8: the methods a repository's `method:<kind>` contract overrides add for the Issue this process runs —
[{"kind", "id", "why", "text", "entry"}] (the driver sets it with features.repo-contracts on, run_issue empties it).
Empty: the plugin's methods only."""


def set_repo_methods(rows):
    """Replace the repository methods with `rows` (see _REPO): a kind of the table, an id of its own over every kind
    and the plugin's ids, a why and a text — else a ValueError and none (fail-closed)."""
    del _REPO[:]
    ids = {m["id"] for t in table().values() for m in t["methods"]}
    out = []
    for r in rows or ():
        if r.get("kind") not in table():
            raise ValueError(f"repository method {r.get('id')!r}: no kind {r.get('kind')!r}")
        if not isinstance(r.get("id"), str) or not _NAME.match(r["id"]) or r["id"] in ids:
            raise ValueError(f"repository method {r.get('id')!r}: an id of its own over every kind")
        if not r.get("why") or not isinstance(r.get("text"), str) or not r["text"].strip():
            raise ValueError(f"repository method {r['id']}: a why and a text")
        ids.add(r["id"])
        out.append({k: r.get(k) for k in ("kind", "id", "why", "text", "entry")})
    _REPO.extend(out)


def repo_methods():
    """A copy of the repository methods (see _REPO)."""
    return [dict(r) for r in _REPO]


def kind_methods():
    """{kind: [method]} — the table's methods, then the repository's of the kind ({"id", "why", "repository": entry
    id}: no `when`, always offered)."""
    out = {kind: list(t["methods"]) for kind, t in table().items()}
    for r in _REPO:
        out[r["kind"]].append({"id": r["id"], "why": r["why"], "repository": r["entry"]})
    return out


def candidates(repo_facts, analysis):
    """{kind: {"default", "candidates", "reasons"}} — see the module docstring. 1.4.0 P8: a repository method of a kind
    that applies is offered after the plugin's (a reason row with `repository`: its entry id)."""
    out = {}
    for kind, t in table().items():
        facts = dict(analysis or {}, **signals(kind, repo_facts))
        if "applies_if" in t and stages.evaluate(t["applies_if"], facts, None, {}) is not True:
            continue
        offered, reasons = [t["default"]], []
        for m in t["methods"]:
            if "when" not in m:
                continue
            v = stages.evaluate(m["when"], facts, None, {})
            reasons.append({"method": m["id"], "action": OFFER if v is True else SKIP, "value": v, "why": m["why"]})
            if v is True:
                offered.append(m["id"])
        for r in _REPO:
            if r["kind"] == kind:
                reasons.append({"method": r["id"], "action": OFFER, "value": True, "why": r["why"],
                                "repository": r["entry"]})
                offered.append(r["id"])
        out[kind] = {"default": t["default"], "candidates": offered, "reasons": reasons}
    return out


def text(method_id):
    """The procedure of `method_id` (data/methods/<id>.md; 1.4.0 P8: a repository method's own text). KeyError for an
    id no kind names."""
    for r in _REPO:
        if r["id"] == method_id:
            return r["text"]
    if not any(m["id"] == method_id for t in table().values() for m in t["methods"]):
        raise KeyError(method_id)
    with open(os.path.join(METHODS_DIR, method_id + ".md"), encoding="utf-8") as fh:
        return fh.read()
