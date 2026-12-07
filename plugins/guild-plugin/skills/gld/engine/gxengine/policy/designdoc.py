"""1.2.0 R7: policy.designdoc — what a design document holds (plan-4-5 §3.1 R7, 1.2.0 direction 설계 산출물·구조를
고려한 작업).

The sections are data — data/design/artifacts.json — and this module holds no step, section or document name
(target-design §6 R4). Always: the specification, the technical direction, the decisions (reason, dropped
alternative), the files and their boundaries, and the structure fit with one decision — (1) as-is, (2) tidy-first,
(3) separate-issue, (4) debt with its reason. Asked by the analysis: components, interfaces, UI / UX, data and API
contracts. A bug's diagnosis: reproduction, root cause, blast radius and the same structure fit.

  documents(step_ids)          the document rows whose writing step is one of `step_ids` (table order)
  sections(doc, analysis)      every section of a document row: {"id", "title", "why", "asked", "value"} — asked =
                               always, or its `when` is true for `analysis` (value: true | false | null; null for an
                               always section and for an unknown condition, which does not ask)
  explain(doc_id, analysis)    the sections the analysis asks for beyond the always ones, one list item each ("" when
                               none) — what fills `{{design-sections}}` of tasks/v2/design.md, the line after its
                               section list (lane A wires it)
  table()                      the file (read once, checked)

What a document holds is asked here; whether a written one holds it is the design-format run's
(gxengine/steps/design_format.py: the headings and the decision line, read the way acparse reads analysis.md — a policy
module may not import acparse, a module of its own layer). The decision is what policy.stages' `structure` field names
(data/policy/stage-select.json review-design-size): the run gives it as facts.run.checker.summary.structure.
Conditions are stages' language. Pure: no git, no state, no file but the table.
"""

import json
import os
import re

from . import stages

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "design", "artifacts.json")
FORMAT = 1
TOKEN = "{{design-sections}}"
_NAME = re.compile(r"\A[a-z][a-z0-9]*(-[a-z0-9]+)*\Z")

_TABLE = []


def _check(t):
    if t.get("format") != FORMAT:
        raise ValueError(f"{TABLE_FILE}: format {t.get('format')!r}, expected {FORMAT}")
    dec = t.get("decision") or {}
    if not dec.get("key") or not dec.get("values") or not all(_NAME.match(v) and r.get("why")
                                                              for v, r in dec["values"].items()):
        raise ValueError("decision: a key and values, each a name with a why")
    ids = set()
    for d in t.get("documents") or ():
        did = d.get("id")
        if not isinstance(did, str) or not _NAME.match(did) or did in ids or not d.get("step") or \
                not re.match(r"\A[a-z0-9][a-z0-9._-]*\Z", d.get("file") or ""):
            raise ValueError(f"document {did!r}: an id of its own, a step and a file name")
        ids.add(did)
        seen = set()
        for s in d.get("sections") or ():
            sid = s.get("id")
            if not isinstance(sid, str) or not _NAME.match(sid) or sid in seen or not s.get("why") or \
                    not s.get("titles") or not all(isinstance(x, str) and x.strip() for x in s["titles"]):
                raise ValueError(f"document {did}: section {sid!r} — an id of its own, titles and a why")
            seen.add(sid)
            if "when" in s:
                stages._check_condition(s["when"], set(), f"document {did}.{sid}.when")
        if not seen:
            raise ValueError(f"document {did}: sections")
    return t


def table():
    """data/design/artifacts.json (read once, checked)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            _TABLE.append(_check(json.load(fh)))
    return _TABLE[0]


def document(doc_id):
    """The document row `doc_id`; KeyError for none."""
    for d in table()["documents"]:
        if d["id"] == doc_id:
            return d
    raise KeyError(doc_id)


def documents(step_ids):
    """The document rows whose `step` is one of `step_ids`, in table order."""
    ids = set(step_ids)
    return [d for d in table()["documents"] if d["step"] in ids]


def sections(doc, analysis):
    """[{"id", "title", "why", "asked", "value"}] of every section of `doc` (see the module docstring)."""
    out = []
    for s in doc["sections"]:
        v = stages.evaluate(s["when"], analysis or {}, None, {}) if "when" in s else None
        out.append({"id": s["id"], "title": s["titles"][0], "why": s["why"], "asked": "when" not in s or v is True,
                    "value": v})
    return out


def explain(doc_id, analysis):
    """The sections `analysis` asks for beyond the always ones as list items of the task's section list, one line
    each ("" when none) — the token stands on its own line after that list."""
    doc = document(doc_id)
    whens = {s["id"] for s in doc["sections"] if "when" in s}
    rows = [s for s in sections(doc, analysis) if s["asked"] and s["id"] in whens]
    return "".join(f"- `## {s['title']}` — {s['why']}.\n" for s in rows)
