"""1.2.0 D1: policy.disclosure — which changes of a branch a role must disclose (1.2.0-direction §2), computed.

Direction §2: allowed → the role declares an exception (what, why, evidence) → the engine compares it with the real
change → the leader judges it at the done-gate → the PR shows it. D1 is the engine's half of the comparison, in shadow:
nothing decides with it, the driver only records `disclosure.report` (runs/<step>/<attempt>/disclosure.json) when a
developer attempt ends. D2: with features.disclosure on, the developer's result declares `exceptions` (DECLARABLE)
and the driver passes them as `declared`; off, nothing is declared and every item is `undeclared`.

`sensitive(changes, ctx)` → the items, one per (kind, path):

  kind                 when                                                        path judgment (policy.paths)
  fix-without-repro    the Issue is a bug fix and the engine knows it was not      — (ctx.bugfix / ctx.reproduced)
                       reproduced (no passed reproduction)
  test-deleted         a base test file deleted                                     test = gate_test or issue_test,
                                                                                    category none or test
  assertion-decrease   a base test file lost more assertion lines than it gained,  test; ASSERT_RE / COMMENT_LINE_RE
                       copies added to another test file not counted (moved)       (copies of the commit gate's)
  skip-added           an added non-comment line of a test file is a skip / focus  test; SKIP_RE (the gate's)
  test-modified        a base test file changed (content, type or renamed)         test
  test-extended        ctx.extended (features.disclosure on) only: a base test     test
                       file whose change only adds lines (modified, no line
                       removed — so no assertion removed either); it replaces
                       test-modified and is `exempt` — nothing to declare
  golden-change        a file under a verification rule of category golden         category
  golden-orphaned      Context.orphaned (features.delete-orphan-goldens in effect)    category golden; the
                       only: a deleted golden no file names any more (the caller's  caller's git facts
                       facts) — it replaces that file's golden-change item
  ci-change            … category ci                                               category
  config-change        … category runner or comparison-config                      category
  config-loosening     ctx.loosening (features.allow-config-change in effect) only: category ci / runner /
                       a file of category ci, runner or comparison-config whose     comparison-config;
                       lines make a check weaker (loosening — data/policy/          LOOSENING_FILE
                       loosening.json); it replaces that file's ci-change /
                       config-change item
  verification-change  … a verification rule without a category                    verification
  other-role-file      the file is another step's output (ctx.owners)              — (procedure.owner_of, driver)
  rule-doc             a repository instruction / rule / role document (detail:    rule_doc
                       its added lines with a MARKER_RE marker — prose, any line)
  exception-comment    an added comment line names an exception, a workaround, a   prose files skipped (by suffix)
                       TODO, an ignore / skip, or a lint suppression anywhere
  high-risk            a `risk` path rule matches and no `irreversible` one        rules
  irreversible         an `irreversible` path rule matches (level 3 — the human's; listed so nothing is silent) —
                       1.3.0 C2: not a test file every matching rule exempts (Context.test_files_exempt,
                       policy.judgment.test_file_exempt); no high-risk item in its place either
  soft-cost-cap        the Issue's cost this round reached the soft cap            — (ctx.cost)

A change that only adds is exempt for test-extended alone (jli #269). The other kinds, checked the same way — kept,
because an addition is where their risk is:

  kind                 an addition only                             kept because
  golden-change        a new baseline image (golden_reasons new-    the image IS the expectation: a person sees the
                       case)                                        screen it fixes once, before it guards anything
  ci-change            a new job / step / key                       `continue-on-error`, `if: false`, `paths-ignore`
                                                                    — added lines that switch a check off
  config-change        a new runner / comparison key                a threshold, an ignore pattern, a retry — added
                                                                    keys that loosen a comparison
  verification-change  a new line under a verification rule         no category: nothing tells a harmless addition
  rule-doc             a new rule / instruction line                an added line is how an exception enters a rule
  other-role-file      lines added to another step's output         another role's contract changed by the developer
  skip-added,          the kind is an added line                    —
  exception-comment
  high-risk,           a new file on a risk / irreversible path     a new migration or release file is the risk
  irreversible
  test-deleted,        never an addition                            —
  assertion-decrease
  test-modified        a rename / type change that also adds        the file's identity changes (a runner glob may
                                                                    stop reaching it): not an addition only

The markers of exception-comment are the only new patterns (12-03 decision, ideas/2026-12-03-all-code-is-slop #7: the
mechanically visible part only — no judgment of what a comment means). Path judgments are policy.paths'; the line
judgments are copies of the commit gate's (tests/test_disclosure.py keeps them equal).

`parse(name_status, diff_text)` turns `git diff --name-status -M` rows (authoritative list) and the patch text of the
same range into FileChange rows; a file the patch does not show (binary, unparsed) keeps `added` / `removed` None and
its line kinds are not judged (`unknown`).

`cross_check(declared, items, changed)`: a computed item is `declared` when a declared entry has its kind and names
its path (or the item has no path); a declared path no computed item of that kind has is `not_found` when the change
does not have it, and `not_computed` when it does (DC1, jli #279: no rule of the kind covers the path in this
repository — the declaration stands, nothing bears it out) — for a computed kind only (D2: design-deviation / other
are recorded as declared, nothing computes them). An ISSUE_KINDS kind (fix-without-repro, soft-cost-cap — no path) is
never paired by paths: declared with an item of it → that item is declared; without one → `not_computed` (path None).
DC1b (word_app #2184): each `not_computed` entry has a `reason` — `not-found-by-engine` when the engine computed the
kind there and found no such change (ENGINE_SCOPE, engine_judged: assertions counted on a test file, the Issue's
reproduction known), `no-rule` otherwise (RULE_KINDS, or a path / fact outside the kind's scope).
An item of EXEMPT_KINDS (test-extended, ctx.extended only) is `exempt` — nothing to declare, counted only.

`report(...)` / `failed(...)`: the schemas/disclosure record — each item also names its paths as `paths` (`path`, then
`from`: `item_paths`), the name the declaration uses, so a reader of the record finds them where the role wrote its
own. 1.2.0 D4: `summary(report)` — what the work log, the PR
and the done-gate leader read of the branch's report (the last developer step's latest attempt, D3's `branch`):
counts (declared, undeclared, declared but not found), per kind, the items undeclared first, the declarations;
`covered(summary)` — the paths its items name (one fact shown once: prbody and leader leave them out of their own
path lists). 1.2.0 D5: `report(…, complexity=row)` keeps complexity.row's disclosure row of the same change (the
caller measures it — this package imports no complexity) as the record's `complexity`, and `summary` passes it on;
`is_test(path, ctx)` is the test judgment the measurement takes (the one the items use). Absent, nothing of either
changes. 1.3.0 C1: `report(…, comments=row)` keeps comments.row of the same change (the caller's, as complexity)
as the record's `comments`; `summary(report, comments=True)` passes it on — only then (features.code-comments: off,
the summary of before, the record still keeps it). 1.2.0 A2: `SWITCH_KINDS` — the kinds each ③ rule switch is about; `undeclared_of(report, kinds)` — the
undeclared items of those kinds (the common device R sends the developer step back once for them, RETURNS_MAX);
`return_errors(items)` — what that step is told. 1.2.0 A3: `undeclared_of(…, granted=paths)` — an item of
allow-test-change's kinds on a path a test-change allowance of the Issue names counts as declared (plan-e-3 §2.2 ③-a:
the allowance path stays, what it allowed is "declared"). Pure module — no git, no files, never raises for a change it cannot
judge (it says so in `unknown`).

1.2.0 B2 (plan-e-3 §2.2 ③-b): `config-loosening` — with Context.loosening (features.allow-config-change in effect) a
file of a verification category the loosening table names (ci, runner, comparison-config) whose patch lines loosen a
check is that kind instead of its category's: a net loss of command lines, an added skip / exclude / ignore /
continue-on-error / allow_failure / `if: false` / swallowed failure, a minimum lowered or a tolerance raised
(`loosening(added, removed)` — the rules are data, data/policy/loosening.json; detail `rules`, `lines`, `samples`).
The done-gate leader judges its basis (allow or rerun); the other config kinds are disclosed. Off (no
Context.loosening): the kind is never computed — the items of before. The module reads that one table file (once).
"""

import json
import os
import re
from collections import Counter, namedtuple

from .. import codes
from . import judgment
from . import paths as policypaths

FORMAT = 1
ITEMS_MAX = 200
SAMPLES_MAX = 3
SAMPLE_CHARS = 200
ERROR_CHARS = 500

FIX_WITHOUT_REPRO = "fix-without-repro"
TEST_DELETED = "test-deleted"
ASSERTION_DECREASE = "assertion-decrease"
SKIP_ADDED = "skip-added"
TEST_MODIFIED = "test-modified"
TEST_EXTENDED = "test-extended"
GOLDEN_CHANGE = "golden-change"
GOLDEN_ORPHANED = "golden-orphaned"
CI_CHANGE = "ci-change"
CONFIG_CHANGE = "config-change"
CONFIG_LOOSENING = "config-loosening"
VERIFICATION_CHANGE = "verification-change"
OTHER_ROLE_FILE = "other-role-file"
RULE_DOC = "rule-doc"
EXCEPTION_COMMENT = "exception-comment"
HIGH_RISK = "high-risk"
IRREVERSIBLE = "irreversible"
SOFT_COST_CAP = "soft-cost-cap"
KINDS = (FIX_WITHOUT_REPRO, TEST_DELETED, ASSERTION_DECREASE, SKIP_ADDED, TEST_MODIFIED, TEST_EXTENDED, GOLDEN_CHANGE,
         GOLDEN_ORPHANED, CI_CHANGE, CONFIG_CHANGE, CONFIG_LOOSENING, VERIFICATION_CHANGE, OTHER_ROLE_FILE, RULE_DOC, EXCEPTION_COMMENT,
         HIGH_RISK, IRREVERSIBLE, SOFT_COST_CAP)
"""Every kind, in report order (schemas/disclosure keeps the same list)."""

ISSUE_KINDS = (FIX_WITHOUT_REPRO, SOFT_COST_CAP)
"""DC1: the kinds of the Issue, not of a path (their item's `path` is None) — a declaration's `paths` are never paired
with them (cross_check)."""

NO_RULE, NOT_FOUND_BY_ENGINE = "no-rule", "not-found-by-engine"
"""DC1b: why a declaration is `not_computed` (its `reason`) — NO_RULE: the engine did not compare it (no rule of the
kind covers the path in this repository, or the engine could not judge the kind: `unknown`); NOT_FOUND_BY_ENGINE: the
engine computed the kind there (it counted the lines, judged the file or the Issue) and found no such change (word_app
#2184: assertion-decrease declared on a test file whose assertions the engine counted and saw not fall). A
`not_computed` entry without a reason (a DC1 report) reads as NO_RULE (not_computed_reason)."""
ENGINE_SCOPE = {
    FIX_WITHOUT_REPRO: "reproduction", TEST_DELETED: "test", ASSERTION_DECREASE: "test-lines",
    SKIP_ADDED: "test-lines", TEST_MODIFIED: "test", TEST_EXTENDED: "test-lines", CONFIG_LOOSENING: "loosening-lines",
    EXCEPTION_COMMENT: "code-lines", SOFT_COST_CAP: "cost",
}
"""DC1b: the kinds the engine computes itself, kind → where it does (engine_judged): `test` a test file of the
repository (is_test), `test-lines` one whose patch lines the engine read, `code-lines` a code file (not prose, not a
rule document, not under the Issue's specs) whose lines it read, `loosening-lines` (Context.loosening only) a file of a
loosening category whose lines it read, `reproduction` / `cost` the Issue when that fact is known (not in `unknown`).
There, a declared change of the kind with no item is NOT_FOUND_BY_ENGINE; elsewhere NO_RULE."""
BASIS_RULES = {
    NOT_FOUND_BY_ENGINE: ("net-assertions", "new-file", "deleted-file", "not-deleted", "no-skip-line", "no-marker",
                          "no-loosening-line", "not-bugfix", "reproduced", "under-soft-cap", "no-item"),
    NO_RULE: ("no-path-rule", "test-file-exempt", "settings-unknown", "no-owner", "owners-unknown", "not-test-file",
              "lines-unread", "not-code", "loosening-off", "not-loosening-file", "not-orphaned", "path-unknown",
              "fact-unknown",
              "no-item"),
}
"""DC2: the `basis.rule` of a `not_computed` entry (not_computed_basis) by its reason — what the engine computed and
found nothing in (net-assertions: a base test file's removed / added / moved assertion counts, the
assertion-decrease rule being removed − moved > added; new-file: no base file, so nothing was deleted, modified or
lost; not-deleted; no-skip-line / no-marker / no-loosening-line: no added line of that kind; not-bugfix / reproduced;
under-soft-cap: spent < soft) or why it did not compare (no-path-rule: no rule of this repository's settings puts the
path in that kind; test-file-exempt (1.3.0 C2): an irreversible rule covers the path, but it is a test file the
rule exempts, Context.test_files_exempt; no-owner: no other step owns it; not-test-file; lines-unread; not-code: prose, a rule document or
the Issue's specs; loosening-off / not-loosening-file; not-orphaned (1.5.0: golden-orphaned declared on a path the
engine, with features.delete-orphan-goldens in effect, did not find orphaned); settings-, owners-, path-, fact-unknown). schemas/disclosure and
leader-input keep the same values."""
RULE_KINDS = (GOLDEN_CHANGE, GOLDEN_ORPHANED, CI_CHANGE, CONFIG_CHANGE, VERIFICATION_CHANGE, OTHER_ROLE_FILE, RULE_DOC, HIGH_RISK,
              IRREVERSIBLE)
"""DC1b: the kinds that exist only where the repository's path rules (or the procedure's owners) put one — an item of
them is written for every file such a rule covers, so a declaration of one with no item is always NO_RULE (jli #279:
config-change on pnpm-lock.yaml, no runner / comparison-config rule). With ENGINE_SCOPE, every kind (tests keep it)."""

EXEMPT_KINDS = {TEST_EXTENDED: TEST_MODIFIED}
"""Computed kinds nothing needs to declare (status EXEMPT) → the declared kind that names the same change: jli #269 —
a test file the branch only added to weakens no verification, the leader judged it 「정당」 and it still took the PR's
first 「리뷰어가 볼 것」 place. Not DECLARABLE; a declaration of the older kind naming its path is not `not_found`."""

DESIGN_DEVIATION = "design-deviation"
OTHER = "other"
DECLARABLE = tuple(k for k in KINDS if k not in EXEMPT_KINDS) + (DESIGN_DEVIATION, OTHER)
"""1.2.0 D2: the kinds a role may declare (schemas/result-work-s3 `exceptions[].kind` keeps the same list): every
computed kind but the EXEMPT_KINDS, `design-deviation` (an implementation that differs from the design — nothing
computes it) and `other`. A declared kind outside KINDS is recorded, never compared (never `not_found`).
1.2.0 B2: config-loosening is one of them, but a result schema offers it only with allow-config-change in effect
(results.result_schema, SWITCH_DECLARABLE)."""
SWITCH_DECLARABLE = {"allow-config-change": (CONFIG_LOOSENING,), "delete-orphan-goldens": (GOLDEN_ORPHANED,)}
"""1.2.0 B2: declarable kinds a result schema offers only with that ③ rule switch in effect — nothing computes them
otherwise, and the schema of before stays byte for byte. 1.5.0: golden-orphaned (delete-orphan-goldens)."""

DECLARED, UNDECLARED, EXEMPT = "declared", "undeclared", "exempt"
"""An item's status: the role declared it, did not, or it is of an EXEMPT_KINDS kind — nothing to declare, counted
only (the PR's 「신고·대조」 counts; no line of 「가정과 검토할 결정」, no 「리뷰어가 볼 것」 candidate)."""

HIGH_KINDS = (FIX_WITHOUT_REPRO, TEST_DELETED, ASSERTION_DECREASE, SKIP_ADDED, CONFIG_LOOSENING, HIGH_RISK, IRREVERSIBLE)
"""1.2.0 D4: the kinds that weaken a verification or carry a high risk — a DECLARED item of these ranks before the
other declared ones in the PR's 「리뷰어가 볼 것」 (undeclared items rank first of all)."""
SWITCH_KINDS = {
    "allow-test-change": (TEST_DELETED, ASSERTION_DECREASE, SKIP_ADDED, TEST_MODIFIED),
    "allow-config-change": (GOLDEN_CHANGE, CI_CHANGE, CONFIG_CHANGE, CONFIG_LOOSENING),
    "allow-foreign-file": (OTHER_ROLE_FILE,),
    "risk-to-leader": (HIGH_RISK, FIX_WITHOUT_REPRO),
    "delete-orphan-goldens": (GOLDEN_ORPHANED,),
}
"""1.2.0 A2 (plan-e-3 §2.1–§2.2): the ③ rule switch (features.KNOWN) → the computed kinds it is about — ③-a the test
changes (B1 / B2 / B3, frozen test files, net-scope `existed`), ③-b the frozen golden / ci / runner /
comparison-config categories (1.2.0 B2: and config-loosening, the leader's; 1.5.0: delete-orphan-goldens a deleted
golden nothing names any more, golden-orphaned), ③-c foreign-output, ③-d RISK_HIGH (not level 3) and BUG_WITHOUT_REPRO. With a switch in
effect, an UNDECLARED item of its kinds sends the developer step back once (R, driver._disclosure_return). Not here:
verification-change (a verification rule without a category — §2.2 names no switch for it), rule-doc,
exception-comment, irreversible (level 3 — the human's), soft-cost-cap (⑤), test-extended (exempt)."""
GRANT_DECLARES = SWITCH_KINDS["allow-test-change"] + (GOLDEN_CHANGE, CI_CHANGE, CONFIG_CHANGE)
"""1.2.0 A3 / B2: the kinds an item of which counts as declared on a path a test-change allowance names
(undeclared_of `granted`)."""
RETURNS_MAX = 1
"""1.2.0 A2 (direction §2, R): how many times a step is sent back for undeclared items of switched kinds — counted
in state.steps[].disclosure_returns, apart from on_fail; after that the done-gate leader judges what is left."""
RETURN_LINES_MAX = 20
MISSING, UNREADABLE = "missing", "unreadable"
"""1.2.0 D4: summary statuses beside the report's ok / failed — no report (no developer attempt, or it ended without
facts), or one the engine could not read (D3's row statuses)."""
SUMMARY_ITEMS_MAX = 50
SUMMARY_TEXT_MAX = 300

_C = codes.VerificationCategory
CATEGORY_KIND = {_C.GOLDEN.value: GOLDEN_CHANGE, _C.CI.value: CI_CHANGE, _C.RUNNER.value: CONFIG_CHANGE,
                 _C.COMPARISON_CONFIG.value: CONFIG_CHANGE}
"""Verification category → kind. Category test is the test kinds' (a base test file only)."""

# --- copies of the commit gate's line rules (gates/gate_precommit.py; tests/test_disclosure.py keeps them equal) ----
ASSERT_RE = re.compile(
    r"\b(expect|verify|should)\b\s*\(|"
    r"\bexpectLater\s*\(|"
    r"\bassert\w*\s*\(|"
    r"\bassert\b",
    re.IGNORECASE)
COMMENT_LINE_RE = re.compile(r"^\s*(//|#|\*|/\*|--|<!--)")
SKIP_RE = re.compile(
    r"\b(xit|xdescribe|xtest|xcontext|pytest\.mark\.skip|todo!\()"
    r"|\.skip\(\s*(?:\)|['\"])"
    r"|(?<![\w.])@(Skip|Ignore|Disabled)\b"
    r"|\bskip\s*[:=]\s*(true|True)\b"
    r"|^\s*#\[ignore\]"
    r"|\b(it|describe|test|context)\.only\s*\(|\b(fit|fdescribe|ftest)\s*\(",
    re.IGNORECASE)

# --- new (D1, #7): markers of an exception written in a comment — what the line says, never what it means ---------
MARKER_RE = re.compile(
    r"\b(todo|fixme|hack|xxx|workaround|work[- ]around|temporar(?:y|ily)|for now|ignore[ds]?|skip(?:s|ped|ping)?"
    r"|bypass(?:es|ed)?|except for|exception to)\b"
    r"|예외|우회|임시|무시|건너뛰|例外|回避|暫定|一時的|無視|スキップ",
    re.IGNORECASE)
"""On a comment line (COMMENT_LINE_RE)."""
STRONG_RE = re.compile(
    r"\b(TODO|FIXME|HACK|XXX)\b"
    r"|\bnoqa\b|\btype:\s*ignore\b|//\s*ignore(_for_file)?:|eslint-disable|@ts-(ignore|expect-error|nocheck)\b"
    r"|\bNOLINT|pragma:\s*no\s*cover|@Suppress(Warnings)?\b|swiftlint:disable|rubocop:disable"
    r"|istanbul ignore|c8 ignore|coverage:ignore")
"""Anywhere on an added line (a trailing comment or a tool directive): the upper-case work markers and lint / coverage
suppressions — case-sensitive, they are tokens."""
PROSE_SUFFIXES = (".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc")
"""Files whose lines are prose, not code: no comment markers are read from them (a rule document is `rule-doc`)."""

FileChange = namedtuple("FileChange", "path change from_path added removed")
"""One file of the change: `change` = gitops' word (added / modified / deleted / renamed / copied / type-changed),
`from_path` = the source of a rename / copy, `added` / `removed` = the patch lines (without the sign), None when the
patch does not show the file (binary, unparsed)."""

Context = namedtuple("Context", "settings issue owners bugfix reproduced cost attempt_paths extended loosening "
                                "test_files_exempt orphaned")
Context.__new__.__defaults__ = (None,) * 11
Context.__doc__ = """What sensitive() needs beside the change. settings = repoconfig.RepoConfig or None; issue = the
Issue number; owners = {path: the step whose output it is} for paths owned by ANOTHER step than the one judged
(None = unknown);
bugfix = True / False / None (unknown); reproduced = True / False / None; cost = {"spent": usd, "soft": usd} or None;
attempt_paths = the paths THIS attempt changed (items get `in_attempt`) or None; extended = True (features.disclosure
on): a base test file the change only adds lines to is `test-extended`, not `test-modified` — falsy, the items of
before; loosening = True (1.2.0 B2, features.allow-config-change in effect): a CI / runner / comparison-config file whose
lines loosen a check is `config-loosening` — falsy, never computed; test_files_exempt = True (1.3.0 C2,
features.test-files-not-irreversible in effect): a test file every matching `irreversible` rule exempts
(policy.judgment.test_file_exempt) gets no irreversible item — falsy, the items of before; orphaned = {path: {names,
base_refs}} (1.5.0, features.delete-orphan-goldens in effect — the caller's git facts, gitops.orphan_facts judged by
policy.allowance.orphaned): a DELETED golden of it is `golden-orphaned` (detail `orphan`) instead of golden-change —
falsy, the items of before."""


# --- parsing ----------------------------------------------------------------------------------------------------

_ESC = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def unquote(s):
    """A path as git prints it in a patch: C-quoted ("…" with \\ escapes and octal bytes) or plain."""
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        return s
    out, i, body = bytearray(), 0, s[1:-1]
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if re.fullmatch(r"[0-7]{3}", body[i + 1:i + 4]):
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            if nxt in _ESC:
                out.append(_ESC[nxt])
                i += 2
                continue
        out += ch.encode("utf-8", "surrogateescape")
        i += 1
    return out.decode("utf-8", "surrogateescape")


def _side(raw, prefix):
    raw = raw.rstrip("\n")
    if "\t" in raw and not raw.startswith('"'):
        raw = raw.split("\t", 1)[0]                 # `--- a/x\t(timestamp)` from some diff tools
    if raw == "/dev/null":
        return None
    p = unquote(raw)
    return p[len(prefix):] if p.startswith(prefix) else p


def _header_path(rest):
    """The path of `diff --git a/P b/P` when both sides are the same (no rename) — or None."""
    if rest.startswith('"'):
        m = re.match(r'("(?:[^"\\]|\\.)*")\s+("(?:[^"\\]|\\.)*"|\S.*)$', rest)
        if m:
            return _side(m.group(2).strip(), "b/")
        return None
    n = len(rest)
    if (n - 5) % 2:
        return None
    p = rest[2:2 + (n - 5) // 2]
    return p if rest == f"a/{p} b/{p}" else None


def _blocks(diff_text):
    """{path: (added, removed)} of a patch text (new path, or old path for a deletion)."""
    out = {}
    cur = None

    def close(c):
        if c is None:
            return
        path = c["new"] or c["old"] or c["header"]
        if path is not None:
            out[path] = (c["added"], c["removed"])

    for line in (diff_text or "").splitlines():
        if line.startswith("diff --git "):
            close(cur)
            cur = {"header": _header_path(line[len("diff --git "):]), "old": None, "new": None, "added": [],
                   "removed": [], "hunk": False}
            continue
        if cur is None:
            continue
        if not cur["hunk"]:
            if line.startswith("--- "):
                cur["old"] = _side(line[4:], "a/")
            elif line.startswith("+++ "):
                cur["new"] = _side(line[4:], "b/")
            elif line.startswith("rename from ") or line.startswith("copy from "):
                cur["old"] = unquote(line.split(" ", 2)[2])
            elif line.startswith("rename to ") or line.startswith("copy to "):
                cur["new"] = unquote(line.split(" ", 2)[2])
            elif line.startswith("@@"):
                cur["hunk"] = True
            continue
        if line.startswith("@@"):
            continue
        if line.startswith("+"):
            cur["added"].append(line[1:])
        elif line.startswith("-"):
            cur["removed"].append(line[1:])
    close(cur)
    return out


def parse(name_status, diff_text):
    """[FileChange] — one per `name_status` row ([(change, path, from)], gitops.name_status), lines from the patch
    text of the same range (`git diff -M`). A row the patch does not show gets added / removed None."""
    blocks = _blocks(diff_text)
    out = []
    for change, path, src in name_status or ():
        got = blocks.get(path)
        if got is None and src:
            got = blocks.get(src)
        added, removed = got if got is not None else (None, None)
        out.append(FileChange(path, change, src, added, removed))
    return out


# --- judging ----------------------------------------------------------------------------------------------------

def _classify(path, ctx):
    if not path:
        return None
    try:
        return policypaths.classify(path, ctx.settings, issue=ctx.issue)
    except ValueError:
        return None


def _is_test(c):
    """A test file: the gate's or the issue_test answer — unless a verification rule gives it another category (a
    golden under test/, flutter_test_config.dart: that category's kind, not a test file too)."""
    return c is not None and bool(c.gate_test or c.issue_test) and c.category in (None, _C.TEST.value)


def is_test(path, ctx=None):
    """1.2.0 D5: True for a test file of `ctx`'s settings and Issue (the items' judgment: gate_test or issue_test, no
    other verification category) — complexity.measure's `is_test`. A path policy.paths refuses is not a test."""
    return _is_test(_classify(path, ctx or Context()))


def _exempt_side(path, c, ctx):
    """1.3.0 C2: every `irreversible` rule that covers `path` (class `c`) exempts it as a test file."""
    sw = (judgment.TEST_FILES_NOT_IRREVERSIBLE,)
    irrev = codes.PathRuleKind.IRREVERSIBLE.value
    rules = ctx.settings.matches(irrev, path)
    return bool(rules) and all(judgment.test_file_exempt(r, path, _is_test(c), sw) for r in rules)


def _irreversible_exempt(fc, c, co, ctx):
    """1.3.0 C2 (jli #278 — the done-gate leader judged an undeclared `irreversible` item on a read-only test file):
    with Context.test_files_exempt, a changed path whose irreversible rules all exempt it as a test file, on each
    side a rule covers (a rename from a non-test file under the rule keeps the item). The risk rule it shadowed stays
    shadowed — no high-risk item takes its place (the items of before for every other path)."""
    if not ctx.test_files_exempt or ctx.settings is None:
        return False
    irrev = codes.PathRuleKind.IRREVERSIBLE.value
    sides = [(fc.path, c)] + ([(fc.from_path, co)] if co is not None else [])
    return all(_exempt_side(p, k, ctx) for p, k in sides if k.has(irrev))


def _test_basis(c):
    out = []
    if c.gate_test:
        out.append("gate")
    if c.name_test:
        out.append("name")
    if c.category:
        out.append("category:" + c.category)
    out += ["rule:" + r for r in sorted(c.rules)]
    return out


def _code(line):
    return not COMMENT_LINE_RE.match(line)


def _asserts(lines):
    return Counter(ln.strip() for ln in lines or () if _code(ln) and ASSERT_RE.search(ln))


def _samples(lines):
    return [ln.strip()[:SAMPLE_CHARS] for ln in lines[:SAMPLES_MAX]]


def _marker_lines(lines):
    """Added lines of a code file that carry a marker: a comment line with MARKER_RE, or any line with STRONG_RE."""
    return [ln for ln in lines or () if (COMMENT_LINE_RE.match(ln) and MARKER_RE.search(ln)) or STRONG_RE.search(ln)]


LOOSENING_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                              "policy", "loosening.json")
LOOSENING_FORMAT = 1
_LOOSENING = []
_NUMBER = (r"(?<![\w-])(?:--)?[\"']?(?P<key>{key})[\"']?\s*[:=]?\s*[\"']?(?P<num>-?\d+(?:\.\d+)?)(?![\w.])")


def loosening_table():
    """1.2.0 B2: data/policy/loosening.json with its patterns compiled (read once): {categories, removed, added,
    numbers} — removed / added: [(rule, regex)], numbers: [(rule, regex, looser)], in table order."""
    if not _LOOSENING:
        with open(LOOSENING_FILE, encoding="utf-8") as fh:
            raw = json.load(fh)
        if raw.get("format") != LOOSENING_FORMAT:
            raise ValueError(f"{LOOSENING_FILE}: format {raw.get('format')!r}, expected {LOOSENING_FORMAT}")

        def rx(row, pattern):
            return re.compile(pattern, re.IGNORECASE if row.get("fold") else 0)
        _LOOSENING.append({
            "categories": tuple(raw["categories"]),
            "removed": [(k, rx(v, v["pattern"])) for k, v in raw["removed"].items() if not k.startswith("_")],
            "added": [(k, rx(v, v["pattern"])) for k, v in raw["added"].items() if not k.startswith("_")],
            "numbers": [(k, re.compile(_NUMBER.format(key=v["key"]), re.IGNORECASE), v["looser"])
                        for k, v in raw["numbers"].items() if not k.startswith("_")]})
    return _LOOSENING[0]


def _numbers(lines, regex):
    out = {}
    for ln in lines:
        for m in regex.finditer(ln):
            out.setdefault(m.group("key").lower(), []).append((float(m.group("num")), ln))
    return out


def loosening(added, removed):
    """1.2.0 B2: the lines of one file's patch that loosen a check (loosening_table) → [{rule, line}] in table order,
    [] when none. Comment lines are not read; a line both removed and added (stripped) is no change."""
    t = loosening_table()
    add = [ln for ln in added or () if _code(ln) and ln.strip()]
    rem = [ln for ln in removed or () if _code(ln) and ln.strip()]
    gone, new = Counter(ln.strip() for ln in rem), Counter(ln.strip() for ln in add)
    fresh = [ln for ln in add if gone[ln.strip()] == 0]
    out = []
    for rule, regex in t["removed"]:
        lost = [ln for ln in rem if regex.search(ln)]
        if len(lost) > sum(1 for ln in add if regex.search(ln)):
            out += [{"rule": rule, "line": ln} for ln in lost if new[ln.strip()] == 0]
    for rule, regex in t["added"]:
        out += [{"rule": rule, "line": ln} for ln in fresh if regex.search(ln)]
    for rule, regex, looser in t["numbers"]:
        before, after = _numbers(rem, regex), _numbers(add, regex)
        for key in before.keys() & after.keys():
            (old, _), (val, line) = before[key][0], after[key][0]
            if (looser == "lower" and val < old) or (looser == "higher" and val > old) or (looser == "any"
                                                                                         and val != old):
                out.append({"rule": rule, "line": line})
    return out


def _prose(path):
    return path.lower().endswith(PROSE_SUFFIXES)


def sensitive(changes, ctx=None):
    """The items to disclose of `changes` ([FileChange]) — [{kind, path, from?, basis, detail}] in KINDS order, then
    path. Never raises for a path it cannot judge (classify refusing it: the path is skipped and named in the
    second value). → (items, unknown) — unknown = what could not be judged: "reproduction", "cost", "settings",
    "owners", "lines:<path>", "path:<path>"."""
    items, unknown, _ = _scan(changes, ctx)
    return items, unknown


def _scan(changes, ctx=None):
    """sensitive()'s computation → (items, unknown, facts) — facts = {path: {"change", "assertions"?}} for each
    classified FileChange, under its path and a rename's source: its change and, for a base test file whose lines were
    read, the assertion counts the assertion-decrease rule compared ((removed, added, moved) — the same numbers, the
    same pass: a `not_computed` entry's basis says why the rule found nothing, not_computed_basis)."""
    ctx = ctx or Context()
    facts = {}
    items, unknown = [], []
    owners = ctx.owners or {}
    risk, irrev = codes.PathRuleKind.RISK.value, codes.PathRuleKind.IRREVERSIBLE.value
    if ctx.settings is None:
        unknown.append("settings")
    if ctx.owners is None:
        unknown.append("owners")

    def add(kind, path, basis, detail=None, src=None):
        row = {"kind": kind, "path": path, "basis": list(basis), "detail": dict(detail or {})}
        if src:
            row["from"] = src
        items.append(row)

    rows = []
    for fc in changes or ():
        c, co = _classify(fc.path, ctx), _classify(fc.from_path, ctx)
        if c is None:
            unknown.append("path:" + str(fc.path))
            continue
        rows.append((fc, c, co))
        fact = {"change": fc.change}
        facts[fc.path] = fact
        if fc.from_path:
            facts.setdefault(fc.from_path, fact)

    # assertion lines added per test file — a removal with a copy in another test file is a move (the gate's B2m)
    pool = {fc.path: _asserts(fc.added) for fc, c, _ in rows if _is_test(c) and fc.added}

    for fc, c, co in rows:
        base_side = co if fc.change == "renamed" and co is not None else c
        existed = fc.change in ("modified", "deleted", "renamed", "type-changed")
        lines_known = fc.added is not None
        if not lines_known and fc.change != "deleted":
            unknown.append("lines:" + fc.path)
        src = fc.from_path if fc.change in ("renamed", "copied") else None
        # tests
        if existed and _is_test(base_side):
            basis = _test_basis(base_side)
            if fc.change == "deleted":
                add(TEST_DELETED, fc.path, basis,
                    {"assertions_removed": sum(_asserts(fc.removed).values())} if fc.removed is not None else {})
            else:
                detail = {"change": fc.change}
                if lines_known:
                    detail.update(added=len(fc.added), removed=len(fc.removed))
                extended = (ctx.extended and fc.change == "modified" and lines_known and fc.added and not fc.removed)
                add(TEST_EXTENDED if extended else TEST_MODIFIED, fc.path, basis, detail, src)
                if lines_known:
                    rm, ad = _asserts(fc.removed), _asserts(fc.added)
                    left = rm - ad
                    moved = 0
                    for key, n in sorted(left.items()):
                        for _ in range(n):
                            for other in sorted(pool):
                                if other != fc.path and pool[other].get(key, 0) > 0:
                                    pool[other][key] -= 1
                                    moved += 1
                                    break
                    facts[fc.path]["assertions"] = (sum(rm.values()), sum(ad.values()), moved)
                    if sum(rm.values()) - moved > sum(ad.values()):
                        add(ASSERTION_DECREASE, fc.path, basis,
                            {"removed": sum(rm.values()), "added": sum(ad.values()), "moved": moved}, src)
        if _is_test(c) and lines_known:
            skips = [ln for ln in fc.added if _code(ln) and SKIP_RE.search(ln)]
            if skips:
                add(SKIP_ADDED, fc.path, _test_basis(c), {"lines": len(skips), "samples": _samples(skips)}, src)
        # verification files other than tests
        for side in (c, co):
            if side is None or not side.verification:
                continue
            if side.category == _C.TEST.value:
                continue
            kind = CATEGORY_KIND.get(side.category, VERIFICATION_CHANGE)
            basis = ["category:" + side.category] if side.category else ["rule:" + codes.PathRuleKind.VERIFICATION.value]
            detail = {"change": fc.change}
            orphan = (ctx.orphaned or {}).get(fc.path) if fc.change == "deleted" else None
            if kind == GOLDEN_CHANGE and isinstance(orphan, dict):           # 1.5.0 — off: never computed
                kind, basis = GOLDEN_ORPHANED, basis + ["orphan"]
                detail["orphan"] = {"names": list(orphan.get("names") or ()),
                                    "base_refs": [dict(r) for r in orphan.get("base_refs") or ()]}
            if ctx.loosening and lines_known and side.category in loosening_table()["categories"]:
                hits = loosening(fc.added, fc.removed)            # 1.2.0 B2 — off: never computed
                if hits:
                    rules = list(dict.fromkeys(h["rule"] for h in hits))
                    kind, basis = CONFIG_LOOSENING, basis + ["loosening:" + r for r in rules]
                    detail.update(rules=rules, lines=len(hits), samples=_samples([h["line"] for h in hits]))
            add(kind, fc.path, basis, detail, src)
            break
        # another step's output
        owner = owners.get(fc.path) or (owners.get(fc.from_path) if fc.from_path else None)
        if owner:
            add(OTHER_ROLE_FILE, fc.path, ["owner"], {"owner": owner, "change": fc.change}, src)
        # rule / role documents and exception comments
        if c.rule_doc or (co is not None and co.rule_doc):
            marked = [ln for ln in fc.added if MARKER_RE.search(ln)] if lines_known else []      # prose: any line
            detail = {"change": fc.change}
            if lines_known:
                detail.update(added=len(fc.added), marker_lines=len(marked), samples=_samples(marked))
            add(RULE_DOC, fc.path, ["rule-doc"], detail, src)
        elif lines_known and not _prose(fc.path) and not c.specs:
            marked = _marker_lines(fc.added)
            if marked:
                add(EXCEPTION_COMMENT, fc.path, ["marker"], {"lines": len(marked), "samples": _samples(marked)}, src)
        # risk
        if c.has(irrev) or (co is not None and co.has(irrev)):
            if not _irreversible_exempt(fc, c, co, ctx):
                add(IRREVERSIBLE, fc.path, ["rule:" + irrev], {"change": fc.change}, src)
        elif c.has(risk) or (co is not None and co.has(risk)):
            add(HIGH_RISK, fc.path, ["rule:" + risk], {"change": fc.change}, src)

    # what is not a path
    if ctx.bugfix:
        if ctx.reproduced is False:
            add(FIX_WITHOUT_REPRO, None, ["bugfix", "not-reproduced"])
        elif ctx.reproduced is None:
            unknown.append("reproduction")
    elif ctx.bugfix is None:
        unknown.append("reproduction")
    cost = ctx.cost
    if isinstance(cost, dict) and isinstance(cost.get("spent"), (int, float)) and isinstance(cost.get("soft"),
                                                                                             (int, float)):
        if cost["spent"] >= cost["soft"]:
            add(SOFT_COST_CAP, None, ["soft-cap"], {"spent": round(cost["spent"], 4), "soft": cost["soft"]})
    else:
        unknown.append("cost")
    rank = {k: i for i, k in enumerate(KINDS)}
    items.sort(key=lambda r: (rank[r["kind"]], r["path"] or ""))
    return items, sorted(set(unknown)), facts


def item_paths(item):
    """The paths an item names — `path`, then `from` (a rename's source) — as a list: the record's `paths`, the name
    the declaration uses for the same thing (`declared[].paths`). Empty for a kind that is not a path. An item of a
    report written before `paths` existed gives the same list."""
    return [p for p in (item.get("path"), item.get("from")) if p]


def changed_paths(changes):
    """DC1: every path the change names — each FileChange's path and the source of a rename / copy: what a declared
    path is looked for in before it can be `not_found`."""
    return {p for fc in changes or () for p in (fc.path, fc.from_path) if p}


def engine_judged(kind, path, ctx=None, unknown=()):
    """DC1b: True when the engine computed `kind` on `path` (None: the Issue) for `ctx`'s settings and Issue — the kind
    is one of ENGINE_SCOPE and the path (or the Issue's fact) is in its scope; `unknown` = sensitive()'s second value
    (a path it could not classify, lines it did not read, a fact it did not know). False for RULE_KINDS, a kind
    outside KINDS and a path policy.paths refuses. Pure."""
    scope = ENGINE_SCOPE.get(kind)
    unknown = set(unknown or ())
    if scope in ("reproduction", "cost"):
        return scope not in unknown
    if scope is None or not path or "path:" + path in unknown:
        return False
    ctx = ctx or Context()
    c = _classify(path, ctx)
    if c is None:
        return False
    lines = "lines:" + path not in unknown
    if scope == "test":
        return _is_test(c)
    if scope == "test-lines":
        return _is_test(c) and lines
    if scope == "code-lines":
        return lines and not _prose(path) and not c.rule_doc and not c.specs
    return bool(ctx.loosening) and lines and bool(c.verification) and c.category in loosening_table()["categories"]


def not_computed_basis(kind, path, judged, ctx=None, unknown=(), facts=None):
    """DC2 (EV2 poc-service #274): why the engine has no item of `kind` on `path` (None: the Issue) a role declared —
    the `basis` of a `not_computed` entry, {"rule": one of BASIS_RULES, …the numbers it compared}. `judged` = the
    entry's reason is NOT_FOUND_BY_ENGINE (engine_judged); `unknown` / `facts` = _scan's. A reader sees the rule
    and its numbers, not only the conclusion: a test moved to another file is `net-assertions` with removed 3 /
    moved 3 — assertions were removed from that file, and the rule does not count a copy added elsewhere. Pure."""
    ctx = ctx or Context()
    unknown = set(unknown or ())
    if kind == FIX_WITHOUT_REPRO:
        if "reproduction" in unknown:
            return {"rule": "fact-unknown"}
        return {"rule": "reproduced" if ctx.bugfix else "not-bugfix"}
    if kind == SOFT_COST_CAP:
        cost = ctx.cost
        if "cost" in unknown or not isinstance(cost, dict):
            return {"rule": "fact-unknown"}
        return {"rule": "under-soft-cap", "spent": round(cost["spent"], 4), "soft": cost["soft"]}
    if kind == OTHER_ROLE_FILE:
        return {"rule": "owners-unknown" if "owners" in unknown else "no-owner"}
    if kind == IRREVERSIBLE and path and ctx.test_files_exempt and ctx.settings is not None:
        c = _classify(path, ctx)
        if c is not None and c.has(codes.PathRuleKind.IRREVERSIBLE.value) and _exempt_side(path, c, ctx):
            return {"rule": "test-file-exempt"}
    if kind == GOLDEN_ORPHANED and ctx.orphaned is not None and path and (facts or {}).get(path) is not None:
        return {"rule": "not-orphaned"}                       # 1.5.0: judged, and no orphan (its golden-change item)
    if kind in RULE_KINDS:
        return {"rule": "settings-unknown" if "settings" in unknown else "no-path-rule"}
    fact = (facts or {}).get(path) if path else None
    if fact is None or "path:" + path in unknown:
        return {"rule": "path-unknown"}
    scope = ENGINE_SCOPE.get(kind)
    if not judged:
        if scope in ("test", "test-lines") and not is_test(path, ctx):
            return {"rule": "not-test-file"}
        if "lines:" + path in unknown:
            return {"rule": "lines-unread"}
        if scope == "code-lines":
            return {"rule": "not-code"}
        if scope == "loosening-lines":
            return {"rule": "loosening-off" if not ctx.loosening else "not-loosening-file"}
        return {"rule": "no-item"}
    change = fact["change"]
    new = change in ("added", "copied")
    if kind == TEST_DELETED:
        return {"rule": "new-file"} if new else {"rule": "not-deleted", "change": change}
    if kind in (TEST_MODIFIED, ASSERTION_DECREASE) and new:
        return {"rule": "new-file"}
    if kind == ASSERTION_DECREASE:
        if change == "deleted":
            return {"rule": "deleted-file"}
        if fact.get("assertions"):
            removed, added, moved = fact["assertions"]
            return {"rule": "net-assertions", "removed": removed, "added": added, "moved": moved}
    if kind == SKIP_ADDED:
        return {"rule": "no-skip-line"}
    if kind == EXCEPTION_COMMENT:
        return {"rule": "no-marker"}
    if kind == CONFIG_LOOSENING:
        return {"rule": "no-loosening-line"}
    return {"rule": "no-item"}


def not_computed_reason(entry):
    """DC1b: the reason of a `not_computed` entry — its `reason`, NO_RULE for an entry of a DC1 report (none)."""
    return entry.get("reason") or NO_RULE


def not_computed_counts(entries):
    """DC1b: {reason: count} of `not_computed` entries, NO_RULE then NOT_FOUND_BY_ENGINE, reasons with one only —
    what prbody and disclosure-check count by (one judgment, not_computed_reason)."""
    got = Counter(not_computed_reason(e) for e in entries or ())
    return {r: got[r] for r in (NO_RULE, NOT_FOUND_BY_ENGINE) if got[r]}


def cross_check(declared, items, changed=None, judged=None):
    """Compare what a role declared ([{kind, paths?}], D2's exceptions) with sensitive()'s items →
    (items with `status` declared / undeclared — exempt for an EXEMPT_KINDS item, declared or not —, not_found,
    not_computed). A declaration of a kind sensitive() does not compute (DESIGN_DEVIATION, OTHER) is in neither list.

    not_found = [{kind, path}] — a declared path of a path kind the change does not have (`changed`, changed_paths;
    None = unknown: every unpaired declared path, as before DC1). not_computed = [{kind, path, reason}] (DC1, jli #279)
    — a declared path the change HAS but no item of that kind names, and an ISSUE_KINDS kind declared with no item of
    it (path None). DC1b: `reason` NOT_FOUND_BY_ENGINE when `judged(kind, path)` (engine_judged: the engine computed
    the kind there and found no such change — word_app #2184), NO_RULE otherwise (no rule of the kind covers the path
    — a lockfile beside a runner `package.json` —, or the engine could not judge it); `judged` None → by the kind
    alone (ENGINE_SCOPE). An ISSUE_KINDS item is declared by a declaration of its kind whatever paths it names: the
    paths are the role's pointers, never paired. A declaration of the older kind naming an exempt item's path is
    found."""
    if judged is None:
        judged = lambda k, p: k in ENGINE_SCOPE                     # noqa: E731
    reason = lambda k, p: NOT_FOUND_BY_ENGINE if judged(k, p) else NO_RULE      # noqa: E731
    want = {}
    for d in declared or ():
        if isinstance(d, dict) and isinstance(d.get("kind"), str):
            want.setdefault(d["kind"], set()).update(p for p in d.get("paths") or () if isinstance(p, str))
    out = []
    seen = set()
    for it in items:
        if it["kind"] in EXEMPT_KINDS:
            older = EXEMPT_KINDS[it["kind"]]
            seen.update((older, p) for p in item_paths(it))
            out.append(dict(it, status=EXEMPT))
            continue
        paths = want.get(it["kind"])
        ok = paths is not None and (it["path"] is None or it["path"] in paths or it.get("from") in paths)
        if ok:
            seen.add((it["kind"], it["path"]))
            if it.get("from"):
                seen.add((it["kind"], it["from"]))
        out.append(dict(it, status=DECLARED if ok else UNDECLARED))
    not_found, not_computed = [], []
    for k, ps in want.items():
        if k not in KINDS:
            continue
        if k in ISSUE_KINDS:
            if (k, None) not in seen:
                not_computed.append({"kind": k, "path": None, "reason": reason(k, None)})
            continue
        for p in ps:
            if (k, p) in seen:
                continue
            if changed is not None and p in changed:
                not_computed.append({"kind": k, "path": p, "reason": reason(k, p)})
            else:
                not_found.append({"kind": k, "path": p})
    key = lambda r: (r["kind"], r["path"] or "")                     # noqa: E731
    return out, sorted(not_found, key=key), sorted(not_computed, key=key)


def report(changes, ctx, *, issue, step, attempt, base, head, declared=(), complexity=None, comments=None):
    """The disclosure.report record (schemas/disclosure) of `changes` — status ok; each item with `in_attempt` and
    `paths` (item_paths); DC1: `not_found` against the change's paths (changed_paths) and `not_computed` (cross_check)
    only when there is one, each with its `reason` (DC1b: engine_judged with `ctx` and the items' `unknown`). 1.2.0
    D5: `complexity` (the complexity.row of the same change, or None) is kept as the record's `complexity` (None: no
    such key). DC2: each `not_computed` entry has its `basis` (not_computed_basis — the rule and the numbers it
    compared). 1.3.0 C1: `comments` (the comments.row of the same change, or None) likewise, as `comments`."""
    items, unknown, facts = _scan(changes, ctx)
    rows, not_found, not_computed = cross_check(declared, items, changed_paths(changes),
                                                lambda k, p: engine_judged(k, p, ctx, unknown))
    for e in not_computed:
        e["basis"] = not_computed_basis(e["kind"], e["path"], e["reason"] == NOT_FOUND_BY_ENGINE, ctx, unknown,
                                        facts)
    attempt_paths = ctx.attempt_paths if ctx is not None else None
    for r in rows:
        r["in_attempt"] = (None if attempt_paths is None or r["path"] is None
                           else r["path"] in attempt_paths or (r.get("from") or "") in attempt_paths)
        r["paths"] = item_paths(r)
    counts = dict(Counter(r["kind"] for r in rows))
    return {"format": FORMAT, "issue": issue, "step": step, "attempt": attempt, "status": "ok",
            "base": base, "head": head, "files": len(changes or ()),
            "items": rows[:ITEMS_MAX], "truncated": len(rows) > ITEMS_MAX, "counts": counts,
            "undeclared": sum(1 for r in rows if r["status"] == UNDECLARED),
            "declared": list(declared or ()), "not_found": not_found, "unknown": unknown,
            **({"not_computed": not_computed} if not_computed else {}),
            **({"complexity": complexity} if complexity is not None else {}),
            **({"comments": comments} if comments is not None else {})}


def failed(*, issue, step, attempt, error):
    """The disclosure.report record of a computation that failed — the engine goes on (status failed, why)."""
    return {"format": FORMAT, "issue": issue, "step": step, "attempt": attempt, "status": "failed",
            "error": f"{type(error).__name__}: {error}"[:ERROR_CHARS] if isinstance(error, BaseException)
            else str(error)[:ERROR_CHARS]}


def _clip(text, n=SUMMARY_TEXT_MAX):
    text = str(text)
    return text if len(text) <= n else text[:n] + "…"


def summary(report, *, step=None, attempt=None, status=MISSING, error=None, comments=False):
    """1.2.0 D4: the disclosure summary of the branch's report (schemas/disclosure record) — what the work log, the PR
    and the done-gate leader read. `report` None → {status (MISSING / UNREADABLE), step, attempt, error}; a failed
    report → {status failed, step, attempt, error}; ok → also head, files, counts {items, declared, undeclared,
    not_found, exempt (only when there is one — EXEMPT_KINDS items, never declared nor undeclared)}, kinds [{kind,
    items, declared, undeclared}] (KINDS order, kinds with items only), items [{kind, path, from?, status,
    in_attempt}] (undeclared first, exempt last, then KINDS order; at most SUMMARY_ITEMS_MAX), declared (the role's
    entries, texts clipped), not_found, unknown, truncated (items left out here or by the report); 1.5.0: an item of
    golden-orphaned also carries its detail's `orphan` {names, base_refs}; 1.2.0 D5: the
    report's `complexity` as it is, when it has one; DC1: the report's `not_computed` and its count
    (counts.not_computed) only when there is one — a report without them gives the summary of before. 1.3.0 C1:
    with `comments` (features.code-comments in effect — the caller's) the report's `comments` as it is, when it has
    one; without, never (the summary of before). Pure."""
    if report is None:
        return {"status": status, "step": step, "attempt": attempt,
                "error": _clip(error, ERROR_CHARS) if error else None}
    head = {"status": report["status"], "step": report["step"], "attempt": report["attempt"]}
    if report["status"] != "ok":
        return dict(head, error=report.get("error"))
    rank = {k: i for i, k in enumerate(KINDS)}
    order = {UNDECLARED: 0, DECLARED: 1, EXEMPT: 2}
    rows = sorted(report["items"], key=lambda r: (order.get(r["status"], 1), rank.get(r["kind"], len(rank)),
                                                  r["path"] or ""))
    total = sum(report["counts"].values())
    exempt = sum(n for k, n in report["counts"].items() if k in EXEMPT_KINDS)
    kinds = []
    for k in KINDS:
        if report["counts"].get(k):
            mine = [r for r in report["items"] if r["kind"] == k]
            kinds.append({"kind": k, "items": report["counts"][k],
                          "declared": sum(1 for r in mine if r["status"] == DECLARED),
                          "undeclared": sum(1 for r in mine if r["status"] == UNDECLARED)})
    items = []
    for r in rows[:SUMMARY_ITEMS_MAX]:
        it = {"kind": r["kind"], "path": r["path"]}
        if r.get("from"):
            it["from"] = r["from"]
        it = dict(it, status=r["status"], in_attempt=r["in_attempt"])
        if r["kind"] == GOLDEN_ORPHANED and isinstance((r.get("detail") or {}).get("orphan"), dict):
            it["orphan"] = r["detail"]["orphan"]                   # 1.5.0: why the engine took it for an orphan
        items.append(it)
    declared = []
    for d in report["declared"]:
        if isinstance(d, dict) and isinstance(d.get("kind"), str):
            declared.append({"kind": d["kind"], **{k: _clip(d.get(k) or "") for k in ("what", "why", "evidence")},
                             "paths": [p for p in d.get("paths") or () if isinstance(p, str)]})
    nc = list(report.get("not_computed") or ())
    return dict(head, head=report["head"], files=report["files"],
                counts={"items": total, "declared": total - report["undeclared"] - exempt,
                        "undeclared": report["undeclared"], "not_found": len(report["not_found"]),
                        **({"exempt": exempt} if exempt else {}), **({"not_computed": len(nc)} if nc else {})},
                kinds=kinds, items=items, declared=declared, not_found=list(report["not_found"]),
                **({"not_computed": nc} if nc else {}),
                unknown=list(report["unknown"]), truncated=bool(report["truncated"]) or len(rows) > SUMMARY_ITEMS_MAX,
                **({"complexity": report["complexity"]} if "complexity" in report else {}),
                **({"comments": report["comments"]} if comments and "comments" in report else {}))


def covered(summ):
    """1.2.0 D4: the paths the summary's items name (path, and the source of a rename) — a fact shown by the
    disclosure is left out of the other path lists (prbody 바뀐 검증 경로, leader verification_paths_changed)."""
    out = set()
    for it in (summ or {}).get("items") or ():
        out.update(item_paths(it))
    return out


def undeclared_of(report, kinds, granted=()):
    """1.2.0 A2 (R): the UNDECLARED items of `kinds` in a disclosure report — [{kind, path, from?}] in the report's
    order; [] for no kinds, no report or one that is not ok (nothing compared: nothing to send back).
    1.2.0 A3: `granted` — the paths a test-change allowance of the Issue names (testchange.allowed: a leader's or a
    human's): an item of SWITCH_KINDS["allow-test-change"] whose path (or `from`) is one of them counts as declared.
    1.2.0 B2: so does one of allow-config-change's golden-change / ci-change / config-change (an `issue-requires`
    allowance may name such a file since 1.1.6) — not a config-loosening: an allowance lets the content change, the
    loosening line still has to say why (GRANT_DECLARES)."""
    if not kinds or not isinstance(report, dict) or report.get("status") != "ok":
        return []
    want, granted = set(kinds), set(granted or ())
    tests = set(GRANT_DECLARES)
    out = []
    for r in report.get("items") or ():
        if r.get("kind") in tests and granted and (r.get("path") in granted or r.get("from") in granted):
            continue
        if r.get("status") == UNDECLARED and r.get("kind") in want:
            it = {"kind": r["kind"], "path": r.get("path")}
            if r.get("from"):
                it["from"] = r["from"]
            out.append(it)
    return out


def return_errors(items):
    """1.2.0 A2 (R): the lines a step sent back for undeclared items reads (brief `returned.errors`, the instruction's
    "Fix exactly these problems") — one per item (at most RETURN_LINES_MAX, then how many more), then what to do."""
    out = []
    for it in items[:RETURN_LINES_MAX]:
        where = f" `{it['path']}`" if it.get("path") else ""
        if it.get("from"):
            where += f" (from `{it['from']}`)"
        out.append(f"undeclared exception: {it['kind']}{where} — the branch carries it and `exceptions` does not "
                   "name it")
    if len(items) > RETURN_LINES_MAX:
        out.append(f"… and {len(items) - RETURN_LINES_MAX} more undeclared item(s) of the same kinds")
    out.append("revert each one, or declare it in `exceptions` (kind, what, why, evidence, paths) — the engine sends "
               "the step back for this once; what is still undeclared after that, the done-gate leader judges")
    return out
