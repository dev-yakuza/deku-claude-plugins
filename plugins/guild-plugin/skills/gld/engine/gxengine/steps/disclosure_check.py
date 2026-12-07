"""disclosure-check (1.2.0 D3, contract data/steps/disclosure-check.json): what the developer's latest attempts must
disclose — the D1 disclosure.report of each developer (work role) step before this one, with what it declared (D2) —
summed up as the run's result (facts.run.checker.summary) and its run log. Report only: it always passes; showing it
(work log, PR, done-gate) is D4's.

Summary
  reports  one row per developer step before this step, in procedure order: its latest attempt's report —
           status ok (files, items, counts by kind, undeclared, declared, not_found, unknown, head), failed (the
           engine could not compute it: error), missing (no report: no attempt, or the attempt ended without facts)
           or unreadable (error)
  branch   the row of the last developer step: a report covers merge-base..end_head, so the last one is the
           branch's; null without a developer step

1.2.0 D5: a report with a `complexity` row (features.disclosure on: complexity.row of the same change) adds
`complexity` to its row — status ok {status, basis, large, over} or failed {status, error} — and one clause to its
line. A report without one: the row and the line of before. DC1: a report with `not_computed` (declarations no item
of their kind bears out) adds its count to the row and one clause to the line; without: as before. DC1b: the clause
is per reason (policy.disclosure.not_computed_counts) and the row has `not_computed_reasons` {reason: count} — a DC1
report's entries (no reason) are no-rule, its clause the one of before.
"""

from .. import codes
from ..policy import disclosure
from . import Result

REPORT_FILE = "disclosure.json"            # store.DISCLOSURE_FILE
REPORT_SCHEMA = "disclosure"
ERROR_CHARS = 300
_WORK = codes.RoleClass.WORK.value


def _developer_steps(procedure, step_id):
    return [s.id for s in procedure.steps[:procedure.index(step_id)]
            if s.role_class == _WORK]                       # a role step's class (None for any other kind)


def _row(inp, step_id):
    attempts = inp.attempts(step_id)
    if not attempts:
        return {"step": step_id, "attempt": None, "status": "missing"}
    row = {"step": step_id, "attempt": attempts[-1]}
    try:
        rep = inp.read_record(step_id, attempts[-1], REPORT_FILE, REPORT_SCHEMA)
    except FileNotFoundError:
        return dict(row, status="missing")
    except Exception as e:  # noqa: BLE001 — OSError, not JSON, not the schema, a link: a report it cannot read
        return dict(row, status="unreadable", error=f"{type(e).__name__}: {e}"[:ERROR_CHARS])
    if rep["status"] != "ok":
        return dict(row, status="failed", error=rep["error"])
    out = dict(row, status="ok", head=rep["head"], files=rep["files"], items=sum(rep["counts"].values()),
               counts=dict(sorted(rep["counts"].items())), undeclared=rep["undeclared"],
               declared=len(rep["declared"]), not_found=len(rep["not_found"]), unknown=len(rep["unknown"]))
    if rep.get("not_computed"):                                     # DC1: only when there is one
        out["not_computed"] = len(rep["not_computed"])
        out["not_computed_reasons"] = disclosure.not_computed_counts(rep["not_computed"])     # DC1b
    cx = rep.get("complexity")
    if cx is not None:                                              # 1.2.0 D5
        out["complexity"] = ({"status": cx["status"], "basis": cx["basis"], "large": cx["large"],
                              "over": list(cx["over"])} if cx["status"] == "ok"
                             else {"status": cx["status"], "error": cx["error"]})
    return out


NOT_COMPUTED_WORDS = {disclosure.NO_RULE: "declared beyond the engine's rules",
                      disclosure.NOT_FOUND_BY_ENGINE: "declared but the engine computed none"}
"""DC1b: the line's words of each not_computed reason."""


def _reasons(row):
    if not row.get("not_computed"):
        return {}
    return row.get("not_computed_reasons") or {disclosure.NO_RULE: row["not_computed"]}


def _complexity_clause(cx):
    if cx["status"] != "ok":
        return f"; complexity not measured — {cx['error']}"
    over = ", ".join(cx["over"]) or "none"
    return f"; complexity ({cx['basis']}) over its line: {over} — " + ("large" if cx["large"] else "not large")


def _line(row):
    head = f"{row['step']}" + (f" attempt {row['attempt']}" if row["attempt"] else "")
    if row["status"] != "ok":
        return f"{head}: {row['status']}" + (f" — {row['error']}" if row.get("error") else "")
    kinds = ", ".join(f"{k} {n}" for k, n in row["counts"].items()) or "none"
    return (f"{head}: {row['items']} item(s) over {row['files']} changed file(s) at {row['head'][:12]} — "
            f"undeclared {row['undeclared']}, declared {row['declared']}, declared but not found {row['not_found']}"
            + "".join(f", {NOT_COMPUTED_WORDS[r]} {n}" for r, n in _reasons(row).items())
            + f", not judged {row['unknown']}; by kind: {kinds}"
            + (_complexity_clause(row["complexity"]) if "complexity" in row else ""))


def check(inp):
    """steps.Result: always passed; the summary and log lines of the developer steps' latest reports."""
    rows = [_row(inp, sid) for sid in _developer_steps(inp.procedure, inp.step.id)]
    lines = [f"[gld engine] {inp.step.id}: report only — what the developer's latest attempts must disclose "
             "(disclosure.json of each attempt)"]
    lines += [_line(r) for r in rows] or ["no developer step before this one"]
    if rows:
        lines.append(f"the branch (the last developer step's report): {_line(rows[-1])}")
    return Result(True, {"reports": rows, "branch": rows[-1] if rows else None}, lines)
