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

1.5.10 C1 adds one more property that repeats no judgment: `l10n(path)` — a translation file (L10N_EXTS anywhere, a
data file in a translations folder or named by a locale right in an assets folder). The engine had no answer to it;
policy.reviewdiff's diet asks it so a local session's review diff keeps the translations an assets folder holds.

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


# --- 1.5.10 C1: a translation file ----------------------------------------------------------------------------------

L10N_EXTS = frozenset({"arb", "po", "pot", "xlf", "xliff", "strings", "stringsdict", "xcstrings", "resx", "ftl"})
"""Formats that hold translations and nothing else: Flutter gen-l10n / intl ARB, gettext PO / POT, XLIFF, Apple
.strings / .stringsdict / String Catalog, .NET resx, Fluent."""
L10N_DIRS = frozenset({"translations", "translation", "locales", "locale", "lang", "langs", "languages", "intl"})
"""Folder names the l10n libraries read translations from by default or in their guides: easy_localization
assets/translations (and the older resources/langs), i18next public/locales, Rails config/locales, Laravel lang,
intl's lib/generated/intl; and every folder whose name has L10N_DIR_PARTS in it — ngx-translate / Transloco
src/assets/i18n, flutter_i18n assets/flutter_i18n, Flutter gen-l10n lib/l10n."""
L10N_DIR_PARTS = ("i18n", "l10n")
"""Parts of a folder name (a substring: i18n, flutter_i18n, l10n). The names are folders here — the role or step of
that name decides nothing (tests/test_contracts.PolicyLayer counts step names in policy code)."""
L10N_DATA_EXTS = frozenset({"json", "json5", "yaml", "yml", "csv", "tsv", "xml", "properties", "toml",
                            "ini"}) | L10N_EXTS
"""The data formats a translations folder or a locale-named file holds (easy_localization: json / csv / yaml / xml)."""
_LOCALE_NAME = re.compile(r"[a-z]{2}(?:[-_](?:[A-Za-z]{2}|[A-Z][a-z]{3}|[0-9]{3}))*\Z")
"""A locale tag as a file stem: en, ko-KR, zh_Hant, pt-br, es-419, zh-Hant-TW (the language in lower case)."""
L10N_LOCALE_DIRS = frozenset({"assets", "asset"})
"""The folder a locale-named data file is a translation in without a translations folder — its own folder:
easy_localization with `path: 'assets'` (assets/ko.json). Anywhere else two letters are too often something else
(.github/workflows/ci.yml, db.json, assets/maps/us.json, a Lottie assets/lottie/ok.json)."""


def l10n(path):
    """1.5.10 C1: True when `path` (worktree-relative) is a translation file — a format of L10N_EXTS anywhere, or a
    data file (L10N_DATA_EXTS) in a translations folder (L10N_DIRS, or a name with i18n / l10n in it, or an Apple
    *.lproj) or named by a locale right in an assets folder (assets/ko.json). Folder names and extensions fold case; a
    locale name does not. Code (lib/l10n/l10n.dart, a generated messages_en.dart), an image beside the translations
    and every other file → False. A file it misses is judged as before — nothing here is taken out."""
    if not isinstance(path, str) or not path:
        return False
    parts = path.split("/")
    name = parts[-1]
    stem, dot, ext = name.rpartition(".")
    ext = ext.lower() if dot else ""
    if ext in L10N_EXTS:
        return True
    if ext not in L10N_DATA_EXTS or not stem:
        return False
    folders = [p.lower() for p in parts[:-1]]
    for p in folders:
        if p in L10N_DIRS or any(x in p for x in L10N_DIR_PARTS) or p.endswith(".lproj"):
            return True
    return bool(_LOCALE_NAME.match(stem)) and bool(folders) and folders[-1] in L10N_LOCALE_DIRS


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

