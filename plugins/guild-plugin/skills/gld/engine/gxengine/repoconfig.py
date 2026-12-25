"""Repository settings `.claude/guild/config.json` — load and query (design §7.10, §7.4, §7.11, §7.12 S8) — U16.

The engine reads the settings ONLY from the recorded base SHA blob (gitops.blob, §7.12
S3) and validates them against `schemas/repo-config`. It interprets nothing about the
repository: it looks commands up by name, passes cache env through, matches paths
against rule globs. No role or leader can add a command string (§7.10).

Loading is fail-closed: anything the schema or the checks below do not accept raises
`ConfigError` (→ `needs_human` at Issue start); nothing is repaired or defaulted away
except what the design names as a default (secret paths, run timeout, §7.8 allow-lists).

The conversion script that builds this file from 0.98.7 `.claude/<stable>/config.json`
(§9.2 stage 0, I11) is `engine/tools/convert_config.py` (U16).
"""

import copy
import fnmatch
import json
import os
import re

from . import codes, defaults, features as featuresmod, fsafe, globs, schema

CONFIG_PATH = ".claude/guild/config.json"
TEMPLATES_DIR = ".claude/guild/procedures"

CACHE_PLACEHOLDER = "{cache}"

# §7.12 S8 — user-home toolchain / cache locations a sandbox exception may never open
# for writing (home-relative prefixes). The list is deliberately broad: a human who
# really needs one of these changes the design, not the settings.
HOME_TOOLCHAIN_PREFIXES = (
    ".cache", ".pub-cache", ".gradle", ".npm", ".nvm", ".pnpm-store", ".yarn", ".cargo",
    ".rustup", ".m2", ".dart-tool", ".dartServer", ".flutter", ".fvm", "fvm", ".pyenv",
    ".rbenv", ".bun", ".deno", ".volta", ".local", ".config", ".ssh", ".aws", ".gnupg",
    "Library", ".claude",
)

_PLACEHOLDER = re.compile(r"\{[^{}]*\}")


class ConfigError(Exception):
    """The settings are missing or invalid (→ needs_human at Issue start)."""


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ConfigError(f"duplicate key in config.json: {key!r}")
        out[key] = value
    return out


def _bad_allow_write(path, home):
    """Why `path` may not be a sandbox write exception, or None (§7.12 S8)."""
    if not isinstance(path, str) or not path.strip():
        return "empty path"
    if path == defaults.USER_TMP_TOKEN:
        return None     # resolved by the engine (getconf DARWIN_USER_TEMP_DIR); unresolvable → refused there
    if ".." in path.replace("\\", "/").split("/"):
        return "contains .."
    if path.startswith(("~", "$")):
        return "starts with ~ or $ (home-relative or variable path)"
    norm = os.path.normpath(path)
    if norm == "/" or norm == home:
        return "the root or home folder"
    if os.path.isabs(norm):
        # P3-0: an ancestor of home would open home (and its secrets) for writing
        if home.startswith(norm.rstrip(os.sep) + os.sep):
            return "an ancestor of the home folder"
        rel = os.path.relpath(norm, home) if (norm == home or norm.startswith(home + os.sep)) else None
        if rel is not None and rel.split(os.sep)[0] in HOME_TOOLCHAIN_PREFIXES:
            return "a user home toolchain/cache location"
        # P3-0: never inside (or at) a home secret (defaults.HOME_SECRETS, case-insensitive — APFS)
        if rel is not None:
            low = rel.lower()
            for s in defaults.HOME_SECRETS:
                s = s.lower()
                if low == s or low.startswith(s + os.sep):
                    return f"inside the home secret {s!r}"
        if norm.startswith("/tmp/claude-") or norm.startswith("/private/tmp/claude-"):
            return "the Claude sandbox temp area (engine records never live there)"
    return None


HOME_TOKEN = "{home}"
TEMP_AREAS = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders", "/var/tmp", "/private/var/tmp")
"""Folders any process (a run, a role's Bash) may write: never a toolchain sync source."""


def resolve_home(src, home):
    """A sync source with `{home}` filled (the user's real home)."""
    if src == HOME_TOKEN:
        return home
    if src.startswith(HOME_TOKEN + "/"):
        return home.rstrip("/") + src[len(HOME_TOKEN):]
    return src


def _bad_sync_source(path):
    """Why `path` may not be a toolchain sync source (static part), or None. The runner also
    refuses a source inside the engine home or any worktree (it knows those paths)."""
    norm = os.path.normpath(path)
    if not os.path.isabs(norm) or norm != path.rstrip("/") or norm == "/":
        return "not a canonical absolute folder"
    for t in TEMP_AREAS:
        if norm == t or norm.startswith(t + "/"):
            return "a temp area (writable by runs)"
    return None


class RepoConfig:
    """Validated repository settings. `catalog` (stage ≥ 3: {id: catalog.Entry}): also refuse a risk
    rule whose `gate` is no diff-review catalog entry (`gate_problems`, E25)."""

    def __init__(self, raw, home=None, catalog=None):
        if not isinstance(raw, dict):
            raise ConfigError("config.json must be a JSON object")
        try:
            schema.validate(raw, "repo-config")
        except schema.ValidationError as e:
            raise ConfigError(f"config.json does not match schemas/repo-config: {e}") from e
        self.raw = raw
        home = os.path.realpath(home or os.path.expanduser("~"))
        self._check_semantics(home)
        problems = [] if catalog is None else self.gate_problems(catalog)
        if problems:
            raise ConfigError("; ".join(problems))

    @classmethod
    def from_text(cls, text, home=None, catalog=None):
        try:
            raw = json.loads(text, object_pairs_hook=_no_duplicate_keys)
        except ValueError as e:
            raise ConfigError(f"config.json is not valid JSON: {e}") from e
        return cls(raw, home=home, catalog=catalog)

    # --- checks beyond the schema ------------------------------------------------------

    def _check_semantics(self, home):
        raw = self.raw
        for env_name, value in (raw.get("cache_env") or {}).items():
            stray = [p for p in _PLACEHOLDER.findall(value) if p != CACHE_PLACEHOLDER]
            if stray:
                raise ConfigError(f"cache_env.{env_name}: only {CACHE_PLACEHOLDER} may be used as a placeholder, got {stray[0]}")
        for path in (raw.get("sandbox_exceptions") or {}).get("allow_write", []):
            why = _bad_allow_write(path, home)
            if why:
                raise ConfigError(f"sandbox_exceptions.allow_write {path!r} refused: {why} (§7.12 S8)")
        exc = raw.get("sandbox_exceptions") or {}
        if exc.get("browser") and exc.get("allow_local_binding") is not True:
            raise ConfigError("sandbox_exceptions.browser needs allow_local_binding: true — the e2e run connects to the "
                              "browser on 127.0.0.1 (1.4.2)")
        for kind in ("allowed_models", "allowed_efforts"):
            if kind in raw and not raw[kind]:
                raise ConfigError(f"{kind} must not be empty when present")
        both = sorted(set(raw.get("run_env") or {}) & set(raw.get("cache_env") or {}))
        if both:
            raise ConfigError(f"run_env and cache_env both name {both[0]!r} — one variable, one slot (P3-0)")
        for env_name in raw.get("run_env") or {}:
            if any(fnmatch.fnmatchcase(env_name, p) for p in defaults.ENV_SCRUB_PATTERNS):
                raise ConfigError(f"run_env.{env_name}: the engine scrubs this name (§6.2)")
        for name, entry in raw["commands"].items():
            if "collects" in entry and name != "e2e":
                raise ConfigError(f"commands.{name}.collects: only the `e2e` command names the files it collects "
                                  "(1.3.0 E1)")
            fc = entry.get("files_cmd")
            if fc is None:
                continue
            if name not in ("test", "e2e"):
                raise ConfigError(f"commands.{name}.files_cmd: only the `test` and `e2e` commands run single files "
                                  "(B4, 1.3.0 E1)")
            if fc.count("{files}") != 1:
                raise ConfigError(f"commands.{name}.files_cmd must contain {{files}} exactly once")
        pattern = (raw.get("pr_title") or {}).get("pattern")
        if pattern is not None:
            try:
                re.compile(pattern)
            except re.error as e:
                raise ConfigError(f"pr_title.pattern is not a regular expression: {e} (1.1.2)") from e
        seen = set()
        for e in raw.get("outside_checks") or []:
            if e["name"] in seen:
                raise ConfigError(f"outside_checks: the name {e['name']!r} is used twice")
            seen.add(e["name"])
            if "files_cmd" in e and not e.get("collects"):
                raise ConfigError(f"outside_checks.{e['name']}.files_cmd: goes with `collects` (1.3.0 E2)")
            if "files_cmd" in e and e["files_cmd"].count("{files}") != 1:
                raise ConfigError(f"outside_checks.{e['name']}.files_cmd must contain {{files}} exactly once")
        names, dests = set(), []
        for e in raw.get("toolchain_prepare") or []:
            if e["name"] in names:
                raise ConfigError(f"toolchain_prepare: the name {e['name']!r} is used twice")
            names.add(e["name"])
            if "sync" not in e:
                continue
            for src in e["sync"]["from"]:
                why = _bad_sync_source(resolve_home(src, home))
                if why:
                    raise ConfigError(f"toolchain_prepare.{e['name']}.sync.from {src!r} refused: {why} (§7.12 S8)")
            to = e["sync"]["to"]
            for d in dests:
                if to == d or to.startswith(d + "/") or d.startswith(to + "/"):
                    raise ConfigError(f"toolchain_prepare.{e['name']}.sync.to {to!r} overlaps another sync destination")
            dests.append(to)

    # --- queries ------------------------------------------------------------------------

    def command_names(self):
        """Every named command (repo commands and plugin entries), in file order."""
        return list(self.raw["commands"])

    def command(self, name):
        """{"cmd": str | None, "plugin": str | None, "timeout_s": int} — 1.3.0 E1: and "collects" (a list) for an `e2e`
        command that names them. KeyError if unknown."""
        entry = self.raw["commands"][name]
        minutes = entry.get("timeout_min") or self.raw.get("run_timeout_min") or defaults.RUN_TIMEOUT_MIN
        out = {"cmd": entry.get("cmd"), "plugin": entry.get("plugin"), "timeout_s": int(minutes) * 60}
        if entry.get("collects"):
            out["collects"] = list(entry["collects"])
        return out

    def path_rules(self, kind):
        """The rules of one codes.PathRuleKind value."""
        kinds = {k.value for k in codes.PathRuleKind}
        value = getattr(kind, "value", kind)
        if value not in kinds:
            raise ValueError(f"unknown path rule kind {kind!r}")
        return [copy.deepcopy(r) for r in self.raw.get("path_rules", []) if r["kind"] == value]

    def matches(self, kind, path):
        """The rules of `kind` whose globs match a worktree-relative path (globs.match)."""
        return [r for r in self.path_rules(kind) if globs.match_any(r["globs"], path) is not None]

    def verification_category(self, path):
        """Stage 3 (E33): the codes.VerificationCategory value of a path, or None (no matching rule
        has one). golden / comparison-config win over the others whatever the rule order — a
        broader `test/**` rule must not hide a baseline image; else the first matching rule's."""
        C = codes.VerificationCategory
        found = [r["category"] for r in self.matches(codes.PathRuleKind.VERIFICATION.value, path) if r.get("category")]
        for value in (C.GOLDEN.value, C.COMPARISON_CONFIG.value):
            if value in found:
                return value
        return found[0] if found else None

    def irreversible_level(self, category, rule=None):
        """Stage 3 (E22, E24): (level, default level, lowered) of an irreversible category.

        level = the path rule's own `level`, else `irreversible_levels`, else the plugin default;
        a role code has no rule. lowered = weaker than the plugin default (shown in every PR)."""
        value = getattr(category, "value", category)
        if value not in defaults.IRREVERSIBLE_DEFAULT_LEVEL:
            raise ValueError(f"unknown irreversible category {category!r}")
        if rule is not None and (rule.get("kind") != codes.PathRuleKind.IRREVERSIBLE.value or rule.get("category") != value):
            raise ValueError(f"not an irreversible path rule of category {value!r}: {rule!r}")
        default = defaults.IRREVERSIBLE_DEFAULT_LEVEL[value]
        level = (rule or {}).get("level") or (self.raw.get("irreversible_levels") or {}).get(value) or default
        order = defaults.IRREVERSIBLE_LEVEL_ORDER
        return level, default, order.index(level) < order.index(default)

    def feature(self, name):
        """The feature switch `name` (features.py): on for this repository and in this version."""
        return featuresmod.enabled(self.raw, name)

    def pr_title(self):
        """1.1.2: the pull request title rule {"pattern"?, "prefix"?} (prbody.title), or None — absent = the Issue
        title as before. word_app: 7 engine PRs from engine-written follow-up Issues failed CI's `type: …` title check."""
        rule = self.raw.get("pr_title")
        return copy.deepcopy(rule) if rule is not None else None

    def triage_meeting_max_usd(self):
        """1.5.7 D (H14): what one triage meeting may spend before its next session — the settings'
        `triage_meeting_max_usd` (schema: 0.5 to defaults.TRIAGE_MEETING_MAX_USD_CEILING), else
        defaults.TRIAGE_MEETING_MAX_USD ($3, decided 12-23). A manual meeting and any automatic one alike."""
        return float(self.raw.get("triage_meeting_max_usd", defaults.TRIAGE_MEETING_MAX_USD))

    def followups_dry_run(self):
        """Stage 3 (A4): True = create-followups only records what it would write."""
        return self.raw.get("followups_dry_run", defaults.FOLLOWUPS_DRY_RUN_DEFAULT)

    def gate_problems(self, catalog):
        """Stage 3 (E25): why a risk rule's `gate` is no gate — it must be a `diff-review` entry of
        the step catalog ({id: entry with .cls}). [] = fine. Whether the role can run is not
        asked here (rules.evaluate → rule-unfillable)."""
        out = []
        for rule in self.path_rules(codes.PathRuleKind.RISK.value):
            entry = catalog.get(rule["gate"])
            if entry is None or entry.cls != codes.CatalogClass.DIFF_REVIEW.value:
                out.append(f"path_rules: the risk area {rule['area']!r} names gate {rule['gate']!r}, which is not a "
                           f"{codes.CatalogClass.DIFF_REVIEW.value} step of the plugin catalog")
        return out

    def path_globs(self, kind):
        """Stage 3 (E4): the globs of every rule of `kind`, file order, no repeats ([] = no rule) —
        what `{path:<kind>}` of a template becomes (procedure.expand_paths)."""
        out = []
        for rule in self.path_rules(kind):
            out += [g for g in rule["globs"] if g not in out]
        return out

    def cache_env(self, cache_dir):
        """cache_env with {cache} filled."""
        return {k: v.replace(CACHE_PLACEHOLDER, cache_dir) for k, v in (self.raw.get("cache_env") or {}).items()}

    def run_env(self):
        """run_env (literal, non-path values for runs and toolchain prepare, P3-0)."""
        return dict(self.raw.get("run_env") or {})

    def secret_paths(self):
        """Repo secret globs (defaults.REPO_SECRET_DEFAULTS when absent or empty — fail-closed)."""
        listed = self.raw.get("secret_paths")
        return list(listed) if listed else list(defaults.REPO_SECRET_DEFAULTS)

    def registry_hosts(self):
        return list(self.raw.get("registry_hosts", []))

    def toolchain_prepare(self):
        """[{"name", "cmd", "sync", "timeout_s"}] in file order (§7.12 S8, P3-Z decision 4).

        `sync` = {"from": [...], "to": ...} (a file copy outside the sandbox, `cmd` None) or
        None (`cmd` runs INSIDE srt with the run boundary)."""
        default = self.raw.get("run_timeout_min") or defaults.RUN_TIMEOUT_MIN
        out = []
        for e in self.raw.get("toolchain_prepare", []):
            sync = e.get("sync")
            out.append({"name": e["name"], "cmd": e.get("cmd"),
                        "sync": {"from": list(sync["from"]), "to": sync["to"]} if sync else None,
                        "timeout_s": int(e.get("timeout_min") or default) * 60})
        return out

    def worktree_prepare(self):
        """[{"copy": glob, "note": str | None}] — files copied main checkout → Issue worktree."""
        return [{"copy": e["copy"], "note": e.get("note")} for e in self.raw.get("worktree_prepare", [])]

    def worktree_prepare_missing(self, found):
        """1.2.0 DC4: the worktree_prepare globs that match none of `found` — the paths a source tree holds that the
        copy would take (regular files, no control file, no secret path). Every place that copies them (an Issue's
        start and refresh, base-check, evolve's worktree, the evaluation runner) warns with prepare_missing_note
        instead of copying nothing in silence (v120-ev2 D1: a fresh clone holds none of the ignored generated files,
        so lint was red on the base)."""
        found = list(found)
        return [e["copy"] for e in self.worktree_prepare() if not any(globs.match(e["copy"], r) for r in found)]

    def sandbox_exceptions(self):
        """The approved exceptions ({} when none): allow_write, allow_hosts, allow_local_binding,
        weaker_network_isolation, browser (1.4.2)."""
        return copy.deepcopy(self.raw.get("sandbox_exceptions") or {})

    def not_checked_locally(self):
        """[{"name", "note"}] — CI checks that cannot run locally (PR body, §7.2-2)."""
        return [dict(e) for e in self.raw.get("not_checked_locally", [])]

    def quarantine(self):
        return [dict(e) for e in self.raw.get("quarantine", [])]

    def outside_checks(self):
        """1.0.4 (D1): [{"name", "what", "cmd", "note"?}] — the check kinds a human registered that a PERSON runs
        outside the engine. [] when absent (the default): every acceptance criterion needs the engine's evidence.
        1.3.0 E2: and "collects" / "files_cmd" when the entry has them (the human evidence run)."""
        return [dict(e) for e in self.raw.get("outside_checks") or []]

    def allowed_models(self):
        return list(self.raw.get("allowed_models") or defaults.ALLOWED_MODELS)

    def allowed_efforts(self):
        return list(self.raw.get("allowed_efforts") or defaults.ALLOWED_EFFORTS)


def prepare_missing_note(missing, total, source):
    """1.2.0 DC4: the one warning text of worktree_prepare globs that found no file in `source`."""
    head = "worktree_prepare copied nothing" if len(missing) == total else \
        f"worktree_prepare: {len(missing)} of {total} glob(s) found no file"
    return (f"{head} from {source} — no file for {', '.join(missing[:10])}"
            + (f" (+{len(missing) - 10})" if len(missing) > 10 else "")
            + " (generated files git ignores: create them in that checkout)")[:800]


def prepare_copy(source, dest, cfg, issue, keep=None):
    """worktree_prepare (§7.3) from the tree `source` into the tree `dest` — basecheck.prepare_tree's copy, moved
    here in 1.2.0 DC4 so the evaluation runner copies with the same function (no app imports another): regular
    files only, never a control file of `issue`, a secret path or an existing file, never through a link; `keep(rel)`
    (optional) is asked after each copy — False removes it again. Only `source` is read.
    → (copied paths, the globs no file of `source` answers — RepoConfig.worktree_prepare_missing)."""
    entries = cfg.worktree_prepare()
    copied, found = [], []
    if not entries:
        return copied, []
    secrets = cfg.secret_paths()
    for dirpath, dirnames, filenames in os.walk(source):
        dirnames[:] = [d for d in dirnames if d != ".git" and not os.path.islink(os.path.join(dirpath, d))]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, source)
            if not any(globs.match(e["copy"], rel) for e in entries) or os.path.islink(full) or not os.path.isfile(full):
                continue
            if globs.is_control_file(rel, issue) or globs.match_any(secrets, rel) is not None:
                continue
            found.append(rel)
            dst = os.path.join(dest, rel)
            if os.path.lexists(dst):
                continue
            fsafe.make_dirs(os.path.dirname(dst), root=dest, mode=0o755)
            fsafe.copy_file(full, dst, root=dest, src_root=source)
            if keep is not None and not keep(rel):
                os.unlink(dst)
                continue
            copied.append(rel)
    return sorted(copied), cfg.worktree_prepare_missing(found)
