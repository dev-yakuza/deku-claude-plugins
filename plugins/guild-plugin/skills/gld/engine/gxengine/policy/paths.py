"""1.2.0 S5: policy.paths — what kind of path is this (design target-design §4.2 `paths.classify`, `paths.plain`).

The engine had several separate answers to "is this a test / a verification file / inside the rule of a check"; this
module answers them **as they were, field by field** — it adds no rule and settles no disagreement between them. S5
compared them in the shadow (`policy-mismatch` log lines, none in the real records); since 1.2.0 B1 it is the one
definition: runner's flaky rule and testchange ask it, and their own copies are gone (migration-plan ③-b, F16):

  field            today's judgment it repeats
  gate_test        gates/gate_precommit.py TEST_PATH_RE (the commit gate, a separate process — its `visual.tests`
                   globs are not read here)
  name_test        NAME_TEST_RE (1.1.6 flaky rule, when no repository rule names a test) — the definition since 1.2.0
                   B1 (runner's TEST_FILE_RE copy is gone; runner._issue_tests_named asks `issue_test`)
  rules            repoconfig.RepoConfig.matches(kind, path) for every codes.PathRuleKind (verification, risk,
                   irreversible, test-code, safety-net) — runner.PATH_KINDS / _kind_globs bound a check by one of them
  category         repoconfig.RepoConfig.verification_category(path)
  control          globs.is_control_file(path, issue) (§7.6)
  specs            under defaults.SPECS_DIR of the Issue (runner.production_violations, reviewreuse)

and the answers the engine composes from them (`issue_test`: runner._issue_tests_named; `base_test`: testchange's
`moved` check). GATE_TEST_PATH_RE is a copy; tests/test_policy_paths.py keeps it equal to the gate's. Where today's judgments disagree with each other (the gate folds case, the runner does not, …), the
fields disagree the same way — tests/test_policy_paths.py lists those rows.

One property is new and repeats no judgment: `rule_doc` (1.2.0 D1, for policy.disclosure) — a repository instruction or
rule document, made of two existing lists (defaults.CONTROL_FILE_GLOBS and defaults.REPO_FACTS_RULE_DOCS).

`plain(path)` is the check of a path named in an allowance (one plain repository-relative file) — testchange and
policy.allowance word it with their labels.

What keeps its own text (1.2.0 B1): the commit gate (gates/gate_precommit.py) — the same file is installed into a
repository without an engine beside it and judges people's commits there, so it imports nothing of the engine;
GATE_TEST_PATH_RE is the engine's copy of its TEST_PATH_RE, held equal by a test. Checks bound by the repository's
rules (runner's evidence scope through PATH_KINDS and the step's path_globs, frozen_violations' rule-by-rule cover,
the done-gate / PR body verification filters, review reuse's test-code rule) call RepoConfig.matches — the
definition `rules` / `category` are made of, not a second one.
"""

import re
from collections import namedtuple

from .. import codes, defaults, globs

GATE_TEST_PATH_RE = re.compile(
    r"(^|/)(test|tests|__tests__|spec|e2e|cypress|integration_test)/|"
    r"_test\.|\.test\.|\.spec\.|\.cy\.|"
    r"[A-Za-z0-9]Tests?\.(cs|swift|java|kt)$|"
    r"(^|/)test_[^/]+\.py$",
    re.IGNORECASE)
"""gates/gate_precommit.py TEST_PATH_RE, the same pattern and flags (a test keeps them equal)."""

NAME_TEST_RE = re.compile(r"(^|/)(test|tests|__tests__|spec|e2e|cypress|integration_test)/|_test\.|\.test\.|"
                          r"\.spec\.|\.cy\.|(^|/)test_[^/]*\.py$|[A-Za-z0-9]Tests?\.(cs|swift|java|kt)$")
"""1.1.6: what counts as a test file for the flaky rule when the repository settings name none (the commit gate's
shape of a test path, case kept; tests/test_policy_paths.SourcesDisagree lists where it answers otherwise than the
gate). Once runner.TEST_FILE_RE, the same pattern and flags (1.2.0 B1 moved it here)."""


class PathClass(namedtuple("PathClass", "path gate_test name_test rules category control specs")):
    """classify's answer. `rules` = frozenset of the PathRuleKind values whose repository rules match (empty without
    settings); `category` = the verification category or None; `control` / `specs` = None without an Issue number."""

    __slots__ = ()

    def has(self, kind):
        """A rule of path rule kind `kind` (a codes.PathRuleKind value or member) matches the path."""
        return getattr(kind, "value", kind) in self.rules

    @property
    def verification(self):
        """Under a `verification` rule (testchange, frozen_violations, rules, leader, prbody)."""
        return codes.PathRuleKind.VERIFICATION.value in self.rules

    @property
    def issue_test(self):
        """runner._issue_tests_named: a verification rule of category test, or a test-code rule, or the name."""
        return (self.category == codes.VerificationCategory.TEST.value
                or codes.PathRuleKind.TEST_CODE.value in self.rules or self.name_test)

    @property
    def base_test(self):
        """testchange.apply (`moved`): a verification rule of category test."""
        return self.category == codes.VerificationCategory.TEST.value

    @property
    def rule_doc(self):
        """1.2.0 D1 (disclosure only, no engine judgment uses it): a repository instruction or rule document — a §7.6
        control file (`control`: .claude/**, CLAUDE.md, AGENTS.md at any depth …) other than the Issue's
        procedure.yaml, or a path of defaults.REPO_FACTS_RULE_DOCS (a file, or under a folder entry: docs/standards/).
        Made of those two existing lists, no pattern of its own. None without an Issue number (like `control`)."""
        if self.control is None:
            return None
        if self.control and not self.specs:             # the one control file in docs/specs/<N>/: procedure.yaml
            return True
        return any(self.path == d or (d.endswith("/") and self.path.startswith(d))
                   for d in defaults.REPO_FACTS_RULE_DOCS)


def classify(path, ctx=None, issue=None):
    """The PathClass of a worktree-relative path. `ctx` = the repository settings (repoconfig.RepoConfig) or None;
    `issue` = the Issue number or None. A path globs cannot read (not normalised) raises ValueError, as
    RepoConfig.matches does — the callers ask with paths git or a checked answer gave them."""
    rules = frozenset()
    category = None
    if ctx is not None:
        rules = frozenset(k for k in codes.PathRuleKind.values() if ctx.matches(k, path))
        category = ctx.verification_category(path)
    control = specs = None
    if issue is not None:
        control = globs.is_control_file(path, issue)
        specs = path.startswith(defaults.SPECS_DIR.replace("{issue}", str(issue)) + "/")
    return PathClass(path, bool(GATE_TEST_PATH_RE.search(path)), bool(NAME_TEST_RE.search(path)), rules, category,
                     control, specs)


def plain(path):
    """Why `path` is not one plain repository-relative file path, or None (testchange's allowance check: not empty,
    no glob character or trailing slash, no backslash or control character, not absolute, no empty / . / .. part)."""
    if not isinstance(path, str) or not path:
        return "an empty path"
    if globs.is_glob(path):
        return f"{path!r}: one exact file, not a glob or a folder"
    if "\\" in path or any(ord(c) < 32 or ord(c) == 127 for c in path):
        return f"{path!r}: not a plain path"
    if path.startswith("/") or any(seg in ("", ".", "..") for seg in path.split("/")):
        return f"{path!r}: must be a plain path relative to the repository root"
    return None

