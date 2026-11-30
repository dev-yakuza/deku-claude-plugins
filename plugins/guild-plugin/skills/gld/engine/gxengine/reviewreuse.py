"""1.1.0 cost lever 1: may a review step that is pending again keep its previous verdict? Pure functions.

A review that already passed is pending again after a return (on_fail / I3 / a run failing after it), a leader or
human rerun, or §4.4-3. Before 1.1.0 every such review started a new session. The 11-29 records
(design/guild/24-redesign/readiness/cost/measure.md) show the reviews that ran again were 12–13 % of the Issue
cost. Most of them saw a real change in what they judge; some did not — a test-only return after a review-tests
block made review-design (root cause / design) read the same production change again.

`decide` keeps the previous verdict ONLY when every one of these holds (anything else, or a fact the engine
cannot read, runs the review — the doubt goes to quality):

  1. the step is a review without outputs, its latest attempt is done with verdict `pass`, and it has a brief;
  2. the step is not itself the target of a return (`returned`);
  3. the same role, checks (rule-added ones too), inputs and engine inputs as that attempt, on the same base;
  4. no engine input other than review.diff differs from what that attempt got — leader-decision.md is one:
     any leader or human answer since (a done-gate rerun, a rerun after a stop, a continue …) runs every review
     again, because the engine cannot read the free text the answer may aim at any review with;
     repro-evidence.md is left out only for a `code`-scope review (it is made from the test files and the base);
  5. the paths changed since that attempt's start HEAD (committed and dirty) are all outside the review's scope:
       - a declared repository input of the step → in scope (the review reads it);
       - docs/specs/<N>/ owned by a judge step (a judgment document, the §4.4-3 exemption) → outside;
         any other docs/specs/<N>/ file (procedure.yaml, a developer's evidence file) → in scope;
       - scope `code` (every check of the step is a `reuse_scope: code` check of
         instructions.CHECK_CATALOG): a path of the repository's `test-code` rule → outside;
       - everything else → in scope.

The done-gate is never reused (it is a check step, not a review): it reads the whole diff at the final HEAD
every time it opens, and the leader input marks a review whose verdict was kept with the HEAD it was given at.
"""

from . import codes, instructions

SCOPE_CODE = "code"
SCOPE_DIFF = "diff"

# reason codes (log: review-reused data.reason = REUSED; attempt-start data.rerun_reason = any other)
REUSED = "nothing-in-scope-changed"
R_NO_PREVIOUS = "no-previous-pass"
R_OUTPUTS = "review-with-outputs"
R_RETURNED = "returned-to"
R_SAME = "step-changed"
R_BASE = "base-moved"
R_IN_FILE = "engine-input-changed"
R_UNKNOWN_IN = "engine-input-unknown"
R_CHANGES_UNKNOWN = "changes-unknown"
R_INPUT = "input-changed"
R_SCOPE = "change-in-scope"

# the engine inputs `decide` knows how to compare; a review with any other one runs again
KNOWN_IN = (codes.InFile.REVIEW_DIFF.value, codes.InFile.LEADER_DECISION.value, codes.InFile.REPRO_EVIDENCE.value)


class Verdict:
    """reuse: bool; reason: one of the codes above; data: the facts behind it (log payload)."""

    def __init__(self, reuse, reason, **data):
        self.reuse, self.reason, self.data = bool(reuse), reason, data

    def __repr__(self):
        return f"Verdict({self.reuse}, {self.reason!r}, {self.data!r})"


def scope_of(checks):
    """SCOPE_CODE when every check is a `reuse_scope: code` check of the catalog, else SCOPE_DIFF (an unknown
    check, or none, is the whole diff)."""
    checks = list(checks or ())
    if checks and all((instructions.CHECK_CATALOG.get(c) or {}).get("reuse_scope") == SCOPE_CODE for c in checks):
        return SCOPE_CODE
    return SCOPE_DIFF


def compared_in_files(step, checks):
    """The engine inputs whose text must equal the previous attempt's (None: the step has one `decide` does not
    know — it runs again)."""
    names = list(step.engine_inputs())
    if any(n not in KNOWN_IN for n in names):
        return None
    code = scope_of(checks) == SCOPE_CODE
    return [n for n in names if n != codes.InFile.REVIEW_DIFF.value
            and not (code and n == codes.InFile.REPRO_EVIDENCE.value)]


def _prev_inputs(brief):
    """The previous brief's `inputs` written back as the procedure writes them (in:<name> for the in/ folder)."""
    in_dir = (brief.get("in_dir") or "").rstrip("/")
    out = []
    for i in brief.get("inputs") or ():
        if in_dir and isinstance(i, str) and i.startswith(in_dir + "/"):
            out.append(codes.IN_PREFIX + i[len(in_dir) + 1:])
        else:
            out.append(i)
    return out


def decide(step, checks, *, prev_brief, prev_result, prev_status, returned, base_sha, in_now, in_prev, changed,
           specs_dir, judge_owned, is_test_code):
    """Verdict for one review step that is about to run again (see the module doc).

    step          procedure.Step (a review)
    checks        its checks now (rules.step_checks: template + rule-added)
    prev_brief    brief.json of its latest attempt (None: no record)
    prev_result   result.json of that attempt (None: none)
    prev_status   facts outcome status of that attempt ("done" …, None: unknown)
    returned      True when the step is the target of a return now (driver.env.returned / return_sources)
    base_sha      the recorded base now
    in_now        {engine input name: text it would get now} for compared_in_files(step, checks)
    in_prev       {engine input name: text that attempt got, None when missing}
    changed       paths changed since that attempt's start HEAD (committed + dirty), None when unknown
    specs_dir     "docs/specs/<N>/"
    judge_owned   path → True when a judge step owns it (procedure.owner_of)
    is_test_code  path → True when the repository's test-code rule matches it
    """
    if step.outputs:
        return Verdict(False, R_OUTPUTS)
    if not isinstance(prev_brief, dict) or not isinstance(prev_result, dict) or prev_status != "done" \
            or prev_result.get("verdict") != codes.Verdict.PASS.value:
        return Verdict(False, R_NO_PREVIOUS)
    if returned:
        return Verdict(False, R_RETURNED)
    if (prev_brief.get("role") != step.name or list(prev_brief.get("checks") or ()) != list(checks)
            or _prev_inputs(prev_brief) != list(step.inputs)):
        return Verdict(False, R_SAME)
    if not base_sha or prev_brief.get("base_sha") != base_sha:
        return Verdict(False, R_BASE)
    names = compared_in_files(step, checks)
    if names is None:
        return Verdict(False, R_UNKNOWN_IN)
    for n in names:
        if in_prev.get(n) is None or in_now.get(n) != in_prev.get(n):
            return Verdict(False, R_IN_FILE, file=n)
    if changed is None:
        return Verdict(False, R_CHANGES_UNKNOWN)
    scope = scope_of(checks)
    inputs = {i for i in step.inputs if not i.startswith(codes.IN_PREFIX)}
    outside = []
    for p in changed:
        if p in inputs:
            return Verdict(False, R_INPUT, path=p)
        if p.startswith(specs_dir):
            if judge_owned(p):
                outside.append(p)
                continue
            return Verdict(False, R_SCOPE, path=p, scope=scope)
        if scope == SCOPE_CODE and is_test_code(p):
            outside.append(p)
            continue
        return Verdict(False, R_SCOPE, path=p, scope=scope)
    return Verdict(True, REUSED, scope=scope, outside=sorted(outside))
