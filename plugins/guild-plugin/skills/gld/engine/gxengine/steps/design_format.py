"""design-format (1.2.0 R7, contract data/steps/design-format.json): the design documents of the steps before this
one hold their sections — the headings data/design/artifacts.json asks for (always, and those the Issue's analysis
asks for) and the structure fit's one `Decision:` line (policy.designdoc). The headings and that line only: what is
written under them is the review's.

A heading counts at any level, as one of the section's titles with a leading number, a trailing parenthesis or colon,
emphasis or code marks, case folded; fenced code, HTML comments and quotes are left out the way acparse reads
analysis.md (an unclosed fence or comment is a problem, fail-closed). The decision is the section's one
`Decision: <value>` line — missing, twice, an unknown value or a value that needs its reason without one is a problem.

Which documents: those whose writing step (the table's `step`) comes before this run in the procedure — a skeleton
after the design step, a diagnosis after diagnose. Read from the Issue's worktree (inp.worktree, read only — the run
starts on a clean tree, so the file is the committed one); the analysis fields from docs/specs/<N>/analysis.md decide
the conditional sections (an analysis that does not parse: none asked — said in the log).

Summary
  documents  one row per document: check_document's row, or {document, file, status: missing | unreadable,
             problems}
  structure  the decision of the last document that has one (as-is | tidy-first | separate-issue | debt) or null —
             policy.stages' `structure` field (review-design-size)
  analysis   read | missing | unreadable: <error>

Passed when every document is ok; else check-failed run-nonzero (the run's own failure, like a format command's exit),
the procedure's on_fail returns to the writing step with the log's problems. No such document step before it: passed,
nothing to check. No worktree in the input: raises (the runner records infra, never a pass).
"""

import re

from .. import acparse, codes
from ..policy import designdoc
from . import Result

ANALYSIS = "analysis.md"
ERROR_CHARS = 300
OK, FAILED = "ok", "failed"
_MARKUP = re.compile(r"[*_`]")


def _title_re(title):
    return re.compile(r"\A(?:\d+[.)][ \t]*)?" + re.escape(title) + r"(?:[ \t]*[(（][^)）]*[)）])?[ \t]*:?\Z", re.I)


def _headings(lines):
    """[(index in lines, level, title without emphasis or code marks)]."""
    out = []
    for i, (_no, line) in enumerate(lines):
        m = acparse.HEADING_RE.match(line)
        if m:
            out.append((i, len(m.group(1)), _MARKUP.sub("", m.group(2)).strip()))
    return out


def _body(lines, heads, k):
    i, level = heads[k][0], heads[k][1]
    end = next((j for j, lv, _t in heads[k + 1:] if lv <= level), len(lines))
    return lines[i + 1:end]


def _decision(body, dec):
    """(value or None, [problem]) of the one `<key>: <value>` line of a section body."""
    line_re = re.compile(r"\A[ \t]*(?:[-*+][ \t]+)?[*_]{0,2}" + re.escape(dec["key"])
                         + r"[*_]{0,2}[ \t]*:[ \t]*[*_`]{0,2}(?:\(\d\)[ \t]*)?([A-Za-z-]+)[*_`]{0,2}(.*)\Z", re.I)
    found = [(no, m.group(1).lower(), m.group(2)) for no, line in body for m in [line_re.match(line)] if m]
    values = dec["values"]
    names = ", ".join(values)
    if not found:
        return None, [f"no `{dec['key']}: <{' | '.join(values)}>` line"]
    if len(found) > 1:
        return None, [f"{len(found)} `{dec['key']}:` lines (lines {', '.join(str(f[0]) for f in found)}) — one"]
    no, value, rest = found[0]
    if value not in values:
        return None, [f"line {no}: decision {value!r} is none of {names}"]
    if values[value].get("reason") and not rest.strip(" \t*_`—–-:;,.()"):
        return value, [f"line {no}: decision {value} without its reason on that line"]
    return value, []


def check_document(doc, text, analysis):
    """{"document", "file", "status": ok | failed, "sections": [{"id", "title", "asked", "found"}], "missing": [title],
    "decision": value | None, "problems": [text]} of one document row of policy.designdoc and its text: the headings
    and the decision line only."""
    out = {"document": doc["id"], "file": doc["file"], "status": OK, "sections": [], "missing": [], "decision": None,
           "problems": []}
    try:
        lines = acparse._clean_lines(text)
    except acparse.AcError as e:
        out.update(status=FAILED, problems=[str(e)])
        return out
    heads = _headings(lines)
    rows = {r["id"]: r for r in designdoc.sections(doc, analysis)}
    for s in doc["sections"]:
        res = [_title_re(t) for t in s["titles"]]
        k = next((k for k, (_i, _lv, title) in enumerate(heads) if any(r.match(title) for r in res)), None)
        asked = rows[s["id"]]["asked"]
        out["sections"].append({"id": s["id"], "title": s["titles"][0], "asked": asked, "found": k is not None})
        if k is None:
            if asked:
                out["missing"].append(s["titles"][0])
                out["problems"].append(f"no `## {s['titles'][0]}` section — {rows[s['id']]['why']}")
            continue
        if s.get("decision"):
            value, problems = _decision(_body(lines, heads, k), designdoc.table()["decision"])
            out["decision"] = value
            out["problems"] += [f"`## {s['titles'][0]}`: {p}" for p in problems]
    if out["problems"]:
        out["status"] = FAILED
    return out


def _analysis(inp):
    try:
        text = acparse.read_spec(inp.worktree, inp.issue, ANALYSIS)
        if text is None:
            return None, "missing"
        return acparse.parse_analysis(text, inp.stage), "read"
    except (acparse.SpecFileError, acparse.AcError) as e:
        return None, f"unreadable: {e}"[:ERROR_CHARS]


def _row(inp, doc, analysis):
    try:
        text = acparse.read_spec(inp.worktree, inp.issue, doc["file"])
    except acparse.SpecFileError as e:
        return {"document": doc["id"], "file": doc["file"], "status": "unreadable", "problems": [str(e)[:ERROR_CHARS]]}
    if text is None:
        return {"document": doc["id"], "file": doc["file"], "status": "missing",
                "problems": [f"no docs/specs/{inp.issue}/{doc['file']}"]}
    return check_document(doc, text, analysis)


def _line(row):
    head = f"{row['file']}: {row['status']}"
    if row["status"] == OK:
        found = ", ".join(s["title"] for s in row["sections"] if s["found"])
        return head + f" — sections {found}" + (f"; decision {row['decision']}" if row["decision"] else "")
    return head + " — " + "; ".join(row["problems"])


def check(inp):
    """steps.Result: passed when every design document before this step holds its sections and decision."""
    before = inp.procedure.step_ids[:inp.procedure.index(inp.step.id)]
    docs = designdoc.documents(before)
    lines = [f"[gld engine] {inp.step.id}: the design documents' sections (headings and the structure decision only)"]
    if not docs:
        return Result(True, {"documents": [], "structure": None, "analysis": None},
                      lines + ["no step before this one writes a design document"])
    if inp.worktree is None:
        raise ValueError(f"{inp.step.id} reads the Issue's worktree and the runner gave none")
    analysis, how = _analysis(inp)
    rows = [_row(inp, d, analysis) for d in docs]
    structure = next((r["decision"] for r in reversed(rows) if r.get("decision")), None)
    lines.append(f"analysis.md: {how}" + ("" if analysis is not None else " — only the sections always asked for"))
    lines += [_line(r) for r in rows]
    passed = all(r["status"] == OK for r in rows)
    return Result(passed, {"documents": rows, "structure": structure, "analysis": how}, lines,
                  detail=None if passed else codes.CheckFailedReason.RUN_NONZERO.value)
