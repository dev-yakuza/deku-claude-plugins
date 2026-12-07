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
  4. no engine input other than review.diff differs from what that attempt got. leader-decision.md (1.1.12):
     the engine only ever appends to it (lifecycle._write_decision, newest last) — when that attempt's copy is
     the start of the text now (answers were added, nothing rewritten), the added answers are no reason by
     themselves: what they made the steps change is judged by rule 5, and the step a `rerun` answer names is
     the target of a return (rule 2 — that is how a leader or human sends one review to look again). Before
     1.1.12 any answer since ran every review again (word_app #2134: a one-line release-note fix after a
     done-gate rerun ran every review, about $7, and the leader escalated over the budget instead).
     A copy that is not the start of the text now (rewritten, missing) runs the review;
     repro-evidence.md is left out only for a `code`-scope review (it is made from the test files and the base);
  5. the paths changed since that attempt's start HEAD (committed and dirty) are all outside the review's scope:
       - a declared repository input of the step → in scope (the review reads it);
       - docs/specs/<N>/ owned by a judge step (a judgment document, the §4.4-3 exemption) → outside;
       - scope `code` (every check of the step is a `reuse_scope: code` check of
         instructions.CHECK_CATALOG, 1.2.0 W0 or a switch file's — check_meta): a path of the repository's
         `test-code` rule → outside;
       - (1.1.12) a prose document — `prose` names it: prose_path() holds (a .md / .markdown / .txt / .rst /
         .adoc file, no dot folder, no well-known build or web file name), no path rule of the repository
         (verification, risk, irreversible, test-code, safety-net) matches it, and git counted its lines (no
         binary, no untracked file) — → outside for a review whose checks are all catalog checks a prose change
         cannot touch (prose_reusable: not i18n-completeness, whose texts are in every language; no unknown
         check), when the prose documents outside docs/specs/<N>/ changed at most PROSE_LINES_MAX lines in all
         (added + deleted). This is the narrow rerun: a release-note line, a README sentence, the developer's
         evidence file;
       - everything else → in scope: production code, tests, configuration, any other docs/specs/<N>/ file
         (procedure.yaml, a script).

The done-gate is never reused (it is a check step, not a review): it reads the whole diff at the final HEAD
every time it opens, and the leader input marks a review whose verdict was kept with the HEAD it was given at.

1.2.0 L9 (plan-4-5 §3.2, token-split S2) — the delta review, features.delta-review: a review that cannot keep its
pass for no other reason than a change in its scope (`delta`: DELTA_REASONS — rules 1-4 held) runs as a delta
session when its change is small (`delta_small`): its in/ gets, besides its engine inputs (review.diff still the
whole branch), DELTA_FILES — the diff since the pass (review.interdiff), that pass's result (previous_result_text)
and what changed since (changed_since_md: the paths, the step attempts that changed them, the answers added to
leader-decision.md since — answers_since). The done gate still reads the whole diff (guard 1).
"""

import json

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
R_PROSE_LINES = "prose-change-too-large"

# the engine inputs `decide` knows how to compare; a review with any other one runs again
KNOWN_IN = (codes.InFile.REVIEW_DIFF.value, codes.InFile.LEADER_DECISION.value, codes.InFile.REPRO_EVIDENCE.value)

# 1.1.12 narrow rerun (rule 5): what a prose document is, by its path alone. Conservative: a file type that is
# also a build or dependency input (requirements.txt, CMakeLists.txt) or a public web file (robots.txt …), a
# legal text, and anything under a dot folder (.github/, .claude/, .well-known/ …) is not prose.
PROSE_SUFFIXES = (".md", ".markdown", ".txt", ".rst", ".adoc")
NOT_PROSE_NAMES = ("cmakelists.txt", "robots.txt", "ads.txt", "app-ads.txt", "humans.txt", "security.txt",
                   "llms.txt", "llms-full.txt")
NOT_PROSE_PREFIXES = ("requirements", "constraints", "license", "licence", "copying", "notice")
PROSE_LINES_MAX = 20
"""The most lines (added + deleted) the prose documents outside docs/specs/<N>/ may change in all for a review to
keep its pass across them."""
NO_DECISION_TEXT = "No leader decision has been made for this Issue.\n"   # lifecycle.NO_DECISION_TEXT (L3 has no
#                                                                           lifecycle import; test_review_reuse pins it)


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
    if checks and all((instructions.check_meta(c) or {}).get("reuse_scope") == SCOPE_CODE for c in checks):
        return SCOPE_CODE
    return SCOPE_DIFF


def prose_path(path):
    """1.1.12: True when the path alone says prose document (PROSE_SUFFIXES, no dot folder, not a well-known build,
    web or legal file). The caller adds the repository's path rules and git's line count."""
    if not isinstance(path, str) or not path or path.startswith("/"):
        return False
    parts = path.split("/")
    if any(not p or p.startswith(".") for p in parts):
        return False
    name = parts[-1].lower()
    if not name.endswith(PROSE_SUFFIXES) or name in NOT_PROSE_NAMES or name.startswith(NOT_PROSE_PREFIXES):
        return False
    return name not in ("claude.md", "claude.local.md", "agents.md")       # control files (never written anyway)


def prose_reusable(checks):
    """1.1.12: True when every check is a catalog check a prose-only change cannot touch (`reuse_prose` not False;
    an unknown check, or none, is not)."""
    checks = list(checks or ())
    return bool(checks) and all(instructions.check_meta(c) is not None
                                and instructions.check_meta(c).get("reuse_prose", True) for c in checks)


def appended(prev, now):
    """1.1.12 rule 4: leader-decision.md `now` is `prev` with answers added after it (lifecycle._write_decision
    strips the trailing newlines and appends; the first answer replaces NO_DECISION_TEXT with the header)."""
    if not isinstance(prev, str) or not isinstance(now, str):
        return False
    if prev == now or prev == NO_DECISION_TEXT:
        return True
    head = prev.rstrip("\n")
    return bool(head) and now.startswith(head + "\n")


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
           specs_dir, judge_owned, is_test_code, prose=None):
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
    judge_owned   path → True when a judge step owns it (policy.ownership.owner)
    is_test_code  path → True when the repository's test-code rule matches it
    prose         {path: lines changed (added + deleted)} of the changed paths that are prose documents
                  (driver: prose_path, no repository path rule, git numstat); None / {} = none (1.1.12)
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
    answered = False
    for n in names:
        if n == codes.InFile.LEADER_DECISION.value and in_now.get(n) != in_prev.get(n) \
                and appended(in_prev.get(n), in_now.get(n)):
            answered = True                               # rule 4: answers added since — rule 5 judges their effect
            continue
        if in_prev.get(n) is None or in_now.get(n) != in_prev.get(n):
            return Verdict(False, R_IN_FILE, file=n)
    if changed is None:
        return Verdict(False, R_CHANGES_UNKNOWN)
    scope = scope_of(checks)
    inputs = {i for i in step.inputs if not i.startswith(codes.IN_PREFIX)}
    prose = prose if prose_reusable(checks) and isinstance(prose, dict) else {}
    outside, kept_prose = [], []
    for p in changed:
        if p in inputs:
            return Verdict(False, R_INPUT, path=p)
        if p.startswith(specs_dir) and judge_owned(p):
            outside.append(p)
            continue
        if not p.startswith(specs_dir) and scope == SCOPE_CODE and is_test_code(p):
            outside.append(p)
            continue
        if p in prose and isinstance(prose[p], int) and not isinstance(prose[p], bool) and prose[p] >= 0:
            kept_prose.append(p)
            continue
        return Verdict(False, R_SCOPE, path=p, scope=scope)
    lines = sum(prose[p] for p in kept_prose if not p.startswith(specs_dir))
    if lines > PROSE_LINES_MAX:
        return Verdict(False, R_PROSE_LINES, lines=lines, max=PROSE_LINES_MAX, paths=sorted(kept_prose))
    data = {"scope": scope, "outside": sorted(outside + kept_prose)}
    if kept_prose:
        data.update(prose=sorted(kept_prose), prose_lines=lines)
    if answered:
        data["answers_since"] = True
    return Verdict(True, REUSED, **data)


# --- 1.2.0 L9: the delta review (features.delta-review) ------------------------------------------------------------

DELTA_SWITCH = "delta-review"
DELTA_REASONS = (R_INPUT, R_SCOPE, R_PROSE_LINES)
"""The reasons of `decide` a delta session may follow: rules 1-4 held — the same step, checks, inputs and base as a
pass, no engine input other than review.diff differs (an appended leader-decision.md included, 1.1.12) — and paths in
its scope changed. Any other reason runs the whole review: no pass to start from, a return to it (a leader, a human or
a later step sends it to look again), another definition, a moved base, an engine input that differs, unknown
changes, a review with outputs."""
DELTA_SHARE_MAX = 0.5
"""The most the interdiff may be of the whole review diff (bytes): above it a delta session saves nothing — the
review reads the whole diff."""
DELTA_FILES = (codes.InFile.REVIEW_INTERDIFF.value, codes.InFile.PREVIOUS_RESULT.value,
               codes.InFile.CHANGED_SINCE.value)
"""The in/ files of a delta session, after the step's engine inputs, in this order."""
CHANGED_SINCE_PATHS_MAX = 200


def delta(verdict):
    """1.2.0 L9: True when the review `decide` did not keep (`verdict`) may run as a delta session from its last pass —
    the reason is one of DELTA_REASONS and the pass's start HEAD is known (the driver's data `from_head`)."""
    return (isinstance(verdict, Verdict) and not verdict.reuse and verdict.reason in DELTA_REASONS
            and isinstance(verdict.data.get("from_head"), str) and len(verdict.data["from_head"]) == 40)


def delta_small(interdiff, whole):
    """1.2.0 L9: the interdiff is not empty and at most DELTA_SHARE_MAX of the whole review diff (bytes)."""
    if not isinstance(interdiff, str) or not isinstance(whole, str) or not interdiff.strip():
        return False
    return len(interdiff.encode("utf-8", "surrogateescape")) <= DELTA_SHARE_MAX * len(
        whole.encode("utf-8", "surrogateescape"))


def answers_since(prev, now):
    """1.2.0 L9: the part of leader-decision.md `now` added after the copy `prev` an attempt got ("" — none), None when
    `now` is not `prev` with answers appended (`appended`)."""
    if not appended(prev, now):
        return None
    if prev == now:
        return ""
    if prev == NO_DECISION_TEXT:
        return now
    return now[len(prev.rstrip("\n")) + 1:]


def previous_result_text(attempt, head, result):
    """1.2.0 L9: in/previous-result.json — the pass a delta session starts from: its attempt, the HEAD it ran at and
    its result.json as recorded."""
    return json.dumps({"attempt": attempt, "head": head, "result": result}, ensure_ascii=False, indent=1) + "\n"


def changed_since_md(delta_, head, rows, work, answers):
    """1.2.0 L9: in/changed-since.md. `delta_` the brief's delta ({from_attempt, from_head, reason}); `head` this
    attempt's HEAD; `rows` git's name-status of from_head..head ([(change, path, from)] — gitops.parse_name_status);
    `work` the role attempts of other steps that started after the pass and changed files ([{step, attempt, paths}]);
    `answers` answers_since of leader-decision.md (None: not known, "" none)."""
    by_path = {}
    for w in sorted(work or (), key=lambda w: (w["step"], w["attempt"])):      # the engine's and replay's order alike
        for p in w.get("paths") or ():
            by_path.setdefault(p, []).append(f"`{w['step']}` attempt {w['attempt']}")
    lines = ["Changed since your last pass (the engine's facts)", "",
             f"Your pass: attempt {delta_['from_attempt']} at HEAD `{delta_['from_head']}`. This attempt: HEAD `{head}`.",
             "", f"Paths changed since (`git diff --name-status {delta_['from_head'][:12]}..{head[:12]}`), with the step "
                 "attempts since your pass that changed them:", ""]
    rows = list(rows or ())
    for change, path, old in rows[:CHANGED_SINCE_PATHS_MAX]:
        who = by_path.get(path) or (by_path.get(old) if old else None)
        name = f"`{old}` → `{path}`" if old else f"`{path}`"
        lines.append(f"- {change} {name} — " + (", ".join(who) if who else "no step attempt since your pass "
                                                                          "recorded it (an engine commit)"))
    if not rows:
        lines.append("- none committed")
    elif len(rows) > CHANGED_SINCE_PATHS_MAX:
        lines.append(f"- … {len(rows) - CHANGED_SINCE_PATHS_MAX} more (review.interdiff has them all)")
    lines += ["", "Leader and human answers given since your pass (added to leader-decision.md):", ""]
    if answers is None:
        lines.append("Not known: leader-decision.md is not the copy your pass got with answers added — read it whole.")
    elif not answers.strip():
        lines.append("None.")
    else:
        lines.append(answers.rstrip("\n"))
    return "\n".join(lines) + "\n"
