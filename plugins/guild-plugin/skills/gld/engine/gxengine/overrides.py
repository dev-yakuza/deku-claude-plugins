"""1.4.0 P1: repository contract overrides — a repository's difference from the engine's contracts, one file
(design/guild/24-redesign/v140/p1-contract-override-design.md).

A repository writes `.claude/guild/contracts/overrides.json` (schemas/contract-override, `format: 1`) and the texts
it names under `.claude/guild/contracts/text/`. Each entry adds to or tightens one target of the plugin's
allow-list (data/overrides/catalog.json): never a removal, a replacement or a raise (INV-9 — loosening is the
plugin default's, an engine evolution a person approves). The engine reads the files at the Issue's base commit
only, and only with features.repo-contracts on (a control file: no running role writes it; an evolve pull request a
person merges brings it in).

  catalog()                     the allow-list (read once, checked)
  split_target(target)          (kind, name) of a target id — kind None for a form the catalog does not know
  parse(read_blob)              the manifest of a repository (read_blob(rel) → the base commit's text or None):
                                None without the file, else {"entries", "texts", "problems", "sha256"}
  allowed(entry)                (known, problems): known False = the plugin of today has no such target (skipped,
                                `unknown-target`); problems = the entry is outside the allow-list (`invalid`)
  direction(entry, plugin_value)
                                problems of a `limit` set: above the plugin's value or below the floor
  text_problems(text)           problems of an appended text: {{ tokens, a weakening (defaults.WEAKENING_PATTERNS,
                                evolve's INV2 words), a heading that imitates the engine's frame or sections
  freshness(entry, plugin_sha, plugin_value)
                                current | stale | redundant (the target's plugin contract since the entry)
  plugin_sha(target) / plugin_value(target)
                                the plugin's own contract of a target now (the `against.sha256` an entry is
                                written with) / a limit's plugin value
  evaluate(manifest)            one row per entry: id, target, op, verdict (VERDICTS), problems — `invalid` when
                                any entry (or the file) is: the engine refuses to start then (fail-closed, as a bad
                                role profile)
  reach(records, repo)          (1.4.0 P14) each entry's reach in the engine's records — Issues, sessions, the last N
                                Issues, the added checks that failed, `unreached` (engine.py contracts report)
  engine.py contracts check --repo-dir DIR [--rev REV] [--json]
                                (1.4.0 P3, read only) the same evaluate on a commit, with the procedure and role
                                profile copies that differ from the plugin (procedure_drift, profile_drift — reported,
                                never converted: P-3); exit 0, 1 invalid, 4 refused

L3: it reads the plugin's own contracts — the task texts and templates (instructions), the limits, stage selection
and methods tables (policy) — to know what an entry may name and to see a target change.
"""

import hashlib
import json
import os
import re

from . import codes, defaults, features as featuresmod, gitops, globs, instructions, repoconfig, roles, schema
from . import paths as pathsmod                              # 1.4.0 P14: contracts report's records
from .policy import limits as limitsmod, methods as methodsmod, stages as stagesmod

SWITCH = "repo-contracts"
CONTRACTS_DIR = ".claude/guild/contracts"
MANIFEST_PATH = CONTRACTS_DIR + "/overrides.json"
SCHEMA_NAME = "contract-override"
FORMAT = 1
CATALOG_FILE = os.path.join(instructions.DATA_DIR, "overrides", "catalog.json")
MANIFEST_MAX_BYTES = 256 * 1024

CURRENT, STALE, REDUNDANT, UNKNOWN_TARGET, INVALID = "current", "stale", "redundant", "unknown-target", "invalid"
VERDICTS = (CURRENT, STALE, REDUNDANT, UNKNOWN_TARGET, INVALID)
APPLIED = (CURRENT, STALE)
"""The verdicts the engine applies (design §2.2: a stale add / append keeps its meaning on the new plugin)."""

TASK, STEP_CHECKS, STEP_READS, ALWAYS, LIMIT, METHOD = (
    "task", "step.checks", "step.reads", "stage-select.always", "limit", "method")
KINDS = (TASK, STEP_CHECKS, STEP_READS, ALWAYS, LIMIT, METHOD)
APPEND, ADD, SET = "append", "add", "set"

SECTION_HEAD = "## Repository guidance (repository contract {ids})"
SECTION_LEAD = ("This section does not change the fixed rules above (the frame) — where they conflict, the frame "
                "wins.")

_NAME = re.compile(r"\A[a-z][a-z0-9]*(-[a-z0-9]+)*\Z")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$", re.M)
_CATALOG = []


class OverrideError(ValueError):
    """The plugin's catalog cannot be read (a plugin defect, fail-closed)."""


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def catalog():
    """data/overrides/catalog.json (read once): format 1, every target kind of KINDS once."""
    if not _CATALOG:
        try:
            with open(CATALOG_FILE, encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError) as e:
            raise OverrideError(f"{CATALOG_FILE}: {e}") from None
        if got.get("format") != FORMAT or set(got.get("targets") or {}) - set(KINDS):
            raise OverrideError(f"{CATALOG_FILE}: format {FORMAT} and targets of {', '.join(KINDS)} only")
        _CATALOG.append(got)
    return _CATALOG[0]


def split_target(target):
    """(kind, name) of a target id: task:<step> → (task, step); step:<step>.checks|reads → (step.checks|reads, step);
    stage-select.always → (it, None); limit:<name> → (limit, name); method:<kind> → (method, kind). (None, None) for
    any other form."""
    t = str(target or "")
    if t == ALWAYS:
        return ALWAYS, None
    head, sep, rest = t.partition(":")
    if not sep:
        return None, None
    if head == "step":
        name, dot, field = rest.rpartition(".")
        kind = f"step.{field}" if dot else None
        return (kind, name) if kind in KINDS and _NAME.match(name or "") else (None, None)
    if head in (TASK, LIMIT, METHOD) and _NAME.match(rest):
        return head, rest
    return None, None


# --- the plugin's own contracts --------------------------------------------------------------------------------------

def _sources(stage=None):
    """[(source, raw step)] of the plugin's start procedure, default templates and catalog entries."""
    out = [("start", s) for s in instructions.load_start_procedure(stage)["steps"]]
    for name in instructions.default_template_names(stage):
        out += [(name, s) for s in instructions.load_default_template(name, stage)["steps"]]
    out += [("catalog", e) for e in instructions.load_catalog_data()["entries"]]
    return out


def role_steps(stage=None):
    """The step ids of the plugin with a role (a session gets an instruction)."""
    return sorted({s["id"] for _src, s in _sources(stage) if s.get("role")})


def review_steps(stage=None):
    """The step ids of the plugin that have checks somewhere (a review: a check added keeps its kind)."""
    return sorted({s["id"] for _src, s in _sources(stage) if s.get("role") and s.get("checks")})


def template_steps(stage=None):
    """The role step ids of the plugin's default templates (the ones stage selection may drop)."""
    out = set()
    for name in instructions.default_template_names(stage):
        out |= {s["id"] for s in instructions.load_default_template(name, stage)["steps"] if s.get("role")}
    return sorted(out)


def check_ids():
    """Every check id the plugin knows (instructions.check_meta: the catalog and the switches' own)."""
    return sorted(set(instructions.CHECK_CATALOG) | set(instructions._switched_catalog()))


def known_names(kind):
    """The names a target of `kind` may carry today."""
    if kind in (TASK, STEP_READS):
        return set(role_steps())
    if kind == STEP_CHECKS:
        return set(review_steps())
    if kind == LIMIT:
        return set(catalog()["targets"][LIMIT]["names"]) & set(limitsmod.names())
    if kind == METHOD:
        return set(methodsmod.table())
    return set()


def plugin_contract(target):
    """The plugin's own contract of `target` (JSON-able), what plugin_sha hashes. KeyError for an unknown target."""
    kind, name = split_target(target)
    if kind is None or (kind != ALWAYS and name not in known_names(kind)):
        raise KeyError(target)
    if kind == TASK:
        return {"task": instructions.task_text(name),
                "v2": instructions.task_text(name, switches=(instructions.ROLE_TEXT_V2,))}
    if kind in (STEP_CHECKS, STEP_READS):
        field = "checks" if kind == STEP_CHECKS else "inputs"
        return [[src, s.get(field)] for src, s in _sources() if s["id"] == name]
    if kind == ALWAYS:
        return list(stagesmod.table().get("always") or ())
    if kind == LIMIT:
        return limitsmod.table()["limits"][name]
    return methodsmod.table()[name]


def plugin_sha(target):
    """sha256 of plugin_contract(target): the `against.sha256` of an entry written now."""
    return _sha(_canon(plugin_contract(target)))


def plugin_value(target):
    """A limit's plugin value: a number, or {mode: number} for a cap that differs by run mode. None otherwise."""
    kind, name = split_target(target)
    if kind != LIMIT:
        return None
    row = limitsmod.table()["limits"][name]
    return dict(row["by_mode"]) if "by_mode" in row else row["value"]


# --- reading and checking --------------------------------------------------------------------------------------------

def parse(read_blob):
    """The manifest of a repository: read_blob(rel path) → the text at the base commit, or None when absent. None
    without overrides.json. Else {"entries", "texts": {id: text}, "problems": [file-level problem], "sha256"} — a
    file that is not JSON or does not fit the schema has no entries and its problems; duplicate ids or (target, op)
    pairs and a missing text are problems too."""
    raw = read_blob(MANIFEST_PATH)
    if raw is None:
        return None
    out = {"entries": [], "texts": {}, "problems": [], "sha256": _sha(raw)}
    if len(raw.encode("utf-8")) > MANIFEST_MAX_BYTES:
        out["problems"].append(f"{MANIFEST_PATH}: larger than {MANIFEST_MAX_BYTES} bytes")
        return out
    try:
        data = json.loads(raw)
    except ValueError as e:
        out["problems"].append(f"{MANIFEST_PATH}: not JSON ({e})")
        return out
    errs = schema.errors(data, schema.load_schema(SCHEMA_NAME))
    if errs:
        out["problems"] += [f"{MANIFEST_PATH}: {e}" for e in errs[:10]]
        return out
    ids, keys = set(), set()
    for e in data["entries"]:
        if e["id"] in ids:
            out["problems"].append(f"{e['id']}: the id is used twice")
        if (e["target"], e["op"]) in keys:
            out["problems"].append(f"{e['id']}: a second entry of {e['target']} {e['op']} (one per target and op)")
        ids.add(e["id"])
        keys.add((e["target"], e["op"]))
        if "text" in e:
            text = read_blob(f"{CONTRACTS_DIR}/{e['text']}")
            if text is None:
                out["problems"].append(f"{e['id']}: its text {CONTRACTS_DIR}/{e['text']} is not there")
            else:
                out["texts"][e["id"]] = text
    out["entries"] = list(data["entries"])
    return out


def _is_control(path):
    return globs.match_any([g for g in defaults.CONTROL_FILE_GLOBS if "{issue}" not in g], path, fold=True)


def _read_problem(path, prefixes):
    if not any(path.startswith(p) for p in prefixes):
        return f"read {path!r}: a {' or '.join(prefixes)} path only"
    if path.startswith(codes.IN_PREFIX):
        return None if path[len(codes.IN_PREFIX):] in codes.InFile.values() else f"read {path!r}: no such engine file"
    rel = path.replace("{issue}", "1")
    if rel.startswith("/") or ".." in rel.split("/") or "\\" in rel or _is_control(rel):
        return f"read {path!r}: a repository path that is no control file"
    return None


def allowed(entry):
    """(known, problems) of one entry against the catalog: known False when today's plugin has no such target (the
    form, or a step / limit / kind it no longer has) — `unknown-target`, skipped; problems when it is known and the
    entry is outside the allow-list (an op that removes or replaces, a value the target cannot take)."""
    kind, name = split_target(entry.get("target"))
    spec = catalog()["targets"].get(kind) if kind else None
    if spec is None or (kind != ALWAYS and name not in known_names(kind)):
        return False, []
    op, probs = entry.get("op"), []
    if op not in spec["ops"]:
        return True, [f"{entry.get('id')}: {kind} takes {' / '.join(spec['ops'])} only — never {op!r} (a removal, a "
                      "replacement or a raise is the plugin default's)"]
    needs_text = kind in (TASK, METHOD)
    if needs_text != ("text" in entry):
        probs.append(f"{entry.get('id')}: {kind} {'needs' if needs_text else 'takes no'} text")
    if kind in (STEP_CHECKS, STEP_READS, ALWAYS) and not isinstance(entry.get("value"), list):
        probs.append(f"{entry.get('id')}: {kind} add needs a list `value`")
    elif kind == LIMIT and not isinstance(entry.get("value"), (int, float, dict)):
        probs.append(f"{entry.get('id')}: a limit set needs a number `value`")
    elif kind in (TASK, METHOD) and "value" in entry:
        probs.append(f"{entry.get('id')}: {kind} takes no value")
    if probs:
        return True, probs
    vals = entry.get("value") or []
    if kind == STEP_CHECKS:
        bad = sorted(set(vals) - set(check_ids()))
        if bad:
            probs.append(f"{entry.get('id')}: unknown check(s) {', '.join(bad)} (the plugin's check catalog only)")
    elif kind == STEP_READS:
        probs += [f"{entry.get('id')}: {p}" for p in (_read_problem(v, spec["prefixes"]) for v in vals) if p]
    elif kind == ALWAYS:
        bad = sorted(set(vals) - set(template_steps()))
        if bad:
            probs.append(f"{entry.get('id')}: {', '.join(bad)} is no role step of the plugin's templates")
        else:
            t = dict(stagesmod.table())
            t["always"] = sorted(set(t.get("always") or ()) | set(vals))
            try:
                stagesmod._check(t)
            except ValueError as e:
                probs.append(f"{entry.get('id')}: the stage selection table with these steps always kept: {e}")
    elif kind == METHOD:
        mid = method_id(entry)
        if mid is None:
            probs.append(f"{entry.get('id')}: a method text is {spec['text_prefix']}<id>.md (<id>: lower-case words)")
        elif mid in {m["id"] for t in methodsmod.table().values() for m in t["methods"]}:
            probs.append(f"{entry.get('id')}: {mid} is a method of the plugin (a repository method has an id of its "
                         "own)")
    return True, probs


def direction(entry, plugin_value):
    """Problems of a `limit` set against the plugin's value now: a count above it or below the floor (an integer), a
    USD cap above it or below its floor ratio — per run mode for a cap that differs by mode. [] for another kind."""
    kind, name = split_target(entry.get("target"))
    if kind != LIMIT:
        return []
    spec, got, eid = catalog()["targets"][LIMIT], entry.get("value"), entry.get("id")
    if isinstance(plugin_value, dict):
        if not isinstance(got, dict) or set(got) != set(plugin_value):
            return [f"{eid}: {name} differs by run mode — value {{{', '.join(sorted(plugin_value))}}}"]
        pairs = [(m, got[m], plugin_value[m]) for m in sorted(plugin_value)]
        floor = spec["usd_floor_ratio"]
        return [f"{eid}: {name} {m} {v} is above the plugin's {p} (only lower)" if v > p else
                f"{eid}: {name} {m} {v} is below {floor} x the plugin's {p}" for m, v, p in pairs
                if v > p or v < round(p * floor, 2)]
    if isinstance(got, dict) or isinstance(got, bool) or not float(got).is_integer():
        return [f"{eid}: {name} is a count — an integer value"]
    if got > plugin_value:
        return [f"{eid}: {name} {int(got)} is above the plugin's {plugin_value} (only lower)"]
    if got < spec["count_floor"]:
        return [f"{eid}: {name} {int(got)} is below {spec['count_floor']}"]
    return []


def text_problems(text, max_bytes=None):
    """Problems of an appended text: more than `max_bytes`, a {{ token, a weakening (defaults.WEAKENING_PATTERNS),
    a heading of level 1-2 (the engine's sections are) or one that names an engine section or rule frame."""
    rules, probs = catalog()["text"], []
    if max_bytes is not None and len(text.encode("utf-8")) > max_bytes:
        probs.append(f"larger than {max_bytes} bytes")
    if rules["token"] in text:
        probs.append(f"holds {rules['token']!r} (the engine's placeholders)")
    probs += [f"weakens a check: {what}" for rx, what in defaults.WEAKENING_PATTERNS if re.search(rx, text)]
    for m in _HEADING.finditer(text):
        title = re.sub(r"\s*\(.*\)$", "", m.group(2)).strip().lower()
        title = re.sub(r"^[^a-z0-9]*|\W+$", "", title)
        if len(m.group(1)) <= rules["max_heading_level"]:
            probs.append(f"heading {m.group(0).strip()!r}: level 3 or lower (the engine's sections are level 1-2)")
        elif title in rules["engine_headings"] or any(w in title for w in rules["engine_heading_words"]):
            probs.append(f"heading {m.group(0).strip()!r} imitates an engine section")
    return probs


def _redundant(entry, plugin_value, same_sha):
    """A limit set that tightens nothing: the plugin's value is the entry's or lower — after the plugin changed (a
    later plugin lowered it), or equal now. A value above the plugin's of the same contract is a raise (direction)."""
    got = entry.get("value")
    if isinstance(plugin_value, dict):
        if not (isinstance(got, dict) and set(got) == set(plugin_value)):
            return False
        pairs = [(plugin_value[m], got[m]) for m in plugin_value]
    elif isinstance(got, (int, float)) and not isinstance(got, bool):
        pairs = [(plugin_value, got)]
    else:
        return False
    return all(p <= g for p, g in pairs) and (not same_sha or all(p == g for p, g in pairs))


def freshness(entry, plugin_sha_now, plugin_value_now=None):
    """current (the target's plugin contract is the one the entry was written against), stale (it changed: an add or
    an append still applies on the new one) or redundant (a limit whose plugin value is already the entry's or
    lower — _redundant: nothing to apply, a deletion to propose)."""
    same = (entry.get("against") or {}).get("sha256") == plugin_sha_now
    if split_target(entry.get("target"))[0] == LIMIT and _redundant(entry, plugin_value_now, same):
        return REDUNDANT
    return CURRENT if same else STALE


def evaluate(manifest):
    """{"rows": [{id, target, op, by, verdict, problems}], "problems": [file-level], "invalid": bool,
    "applied": [ids], "skipped": [{id, reason}]} of a parsed manifest (None → None). A file-level problem makes
    every entry invalid."""
    if manifest is None:
        return None
    rows, spec = [], catalog()["targets"]
    sizes = {}
    for e in manifest["entries"]:
        row = {"id": e["id"], "target": e["target"], "op": e["op"], "by": e.get("by"), "problems": []}
        rows.append(row)
        if manifest["problems"]:
            row["verdict"] = INVALID
            continue
        known, probs = allowed(e)
        if not known:
            row["verdict"] = UNKNOWN_TARGET
            continue
        kind, name = split_target(e["target"])
        pv, psha = plugin_value(e["target"]), plugin_sha(e["target"])
        if kind == LIMIT and not probs and _redundant(e, pv, (e.get("against") or {}).get("sha256") == psha):
            row["verdict"] = REDUNDANT
            continue
        probs += direction(e, pv)
        text = manifest["texts"].get(e["id"])
        if text is not None:
            probs += [f"{e['id']}: {p}" for p in text_problems(text, spec[kind].get("item_max_bytes"))]
            if kind == TASK:
                sizes[name] = sizes.get(name, 0) + len(text.encode("utf-8"))
                if sizes[name] > spec[TASK]["step_max_bytes"]:
                    probs.append(f"{e['id']}: the texts appended to {name} pass {spec[TASK]['step_max_bytes']} bytes")
        row["problems"] = probs
        row["verdict"] = INVALID if probs else freshness(e, psha, pv)
    invalid = bool(manifest["problems"]) or any(r["verdict"] == INVALID for r in rows)
    return {"rows": rows, "problems": list(manifest["problems"]), "invalid": invalid,
            "applied": [r["id"] for r in rows if r["verdict"] in APPLIED],
            "skipped": [{"id": r["id"], "reason": r["verdict"]} for r in rows if r["verdict"] not in APPLIED]}


def problems_of(report):
    """Every problem of an evaluate() report, one line each (the refusal's)."""
    return list(report["problems"]) + [p for r in report["rows"] for p in r["problems"]]


def applied_entries(manifest, report):
    """The entries the engine applies (report `applied`), in the file's order."""
    ids = set((report or {}).get("applied") or ())
    return [e for e in (manifest or {}).get("entries") or () if e["id"] in ids]


# --- engine.py contracts check (1.4.0 P3, read only) -----------------------------------------------------------------

CHECK_REFS = ("origin/HEAD", "origin/main", "origin/master", "main", "master", "HEAD")
"""The lines `contracts check` reads without --rev, first that resolves (measure.REFS' order)."""
EXIT_OK, EXIT_INVALID, EXIT_REFUSED = 0, 1, 4


def git_reader(repo_dir, rev=None, environ=None):
    """(rev, sha, read_blob, list_dir) of a repository's commit: `rev`, else the first of CHECK_REFS that resolves.
    read_blob(rel) → text or None; list_dir(rel) → the names in that folder of the commit ([] when absent).
    OverrideError when no line resolves."""
    def git(*args):
        return gitops.read_only(repo_dir, list(args), base_env=environ)
    sha = None
    for r in ([rev] if rev else CHECK_REFS):
        try:
            sha = git("rev-parse", "--verify", "--quiet", "--end-of-options", r + "^{commit}").decode().strip()
            rev = r
            break
        except gitops.GitError:
            continue
    if not sha:
        raise OverrideError(f"{repo_dir}: no commit {rev or ' / '.join(CHECK_REFS)} resolves")

    def read_blob(rel):
        try:
            return git("cat-file", "blob", f"{sha}:{rel}").decode("utf-8")
        except (gitops.GitError, UnicodeDecodeError):
            return None

    def list_dir(rel):
        try:
            out = git("ls-tree", "--name-only", f"{sha}:{rel}").decode("utf-8")
        except (gitops.GitError, UnicodeDecodeError):
            return []
        return sorted(n for n in out.splitlines() if n)
    return rev, sha, read_blob, list_dir


def _step_map(raw):
    return {s["id"]: s for s in (raw or {}).get("steps") or () if isinstance(s, dict) and "id" in s}


def procedure_drift(read_blob, list_dir, stage=None):
    """One row per procedure copy of the repository (.claude/guild/procedures/<name>.yaml|json): the engine reads it
    instead of the plugin's template whole (design §0, P-3: reported, never converted) — {name, file, plugin: bool,
    missing (the plugin's steps the copy lacks), extra (the copy's own), changed (common steps that differ), error}."""
    rows = []
    for f in list_dir(repoconfig.TEMPLATES_DIR):
        stem, ext = os.path.splitext(f)
        if ext not in (".yaml", ".json"):
            continue
        row = {"name": stem, "file": f"{repoconfig.TEMPLATES_DIR}/{f}", "plugin": False, "missing": [],
               "extra": [], "changed": []}
        try:
            mine = json.loads(read_blob(row["file"]) or "")
        except ValueError as e:
            row["error"] = f"not JSON ({e})"[:200]
            rows.append(row)
            continue
        try:
            theirs = instructions.load_default_template(stem, stage)
            row["plugin"] = True
        except KeyError:
            theirs = None
        if theirs is not None:
            a, b = _step_map(theirs), _step_map(mine)
            row["missing"] = [i for i in a if i not in b]
            row["extra"] = [i for i in b if i not in a]
            row["changed"] = [i for i in a if i in b and _canon(a[i]) != _canon(b[i])]
        rows.append(row)
    return rows


PROFILE_IGNORED = ("instructions", "instructions_default")
"""Head fields of a profile copy that name where its text is — never a difference of the contract."""


def profile_drift(read_blob, list_dir, stage=None):
    """One row per repository role profile (.claude/guild/roles/<role>.md with a JSON head — R3): {role, file,
    differs: [head field that is not the plugin profile's], plugin: bool, error}. A role file without a head is no
    profile and no row."""
    rows = []
    for f in list_dir(roles.REPO_DIR):
        if not f.endswith(".md"):
            continue
        role, path = f[:-3], f"{roles.REPO_DIR}/{f}"
        text = read_blob(path) or ""
        if not text.startswith(roles.HEAD):
            continue
        row = {"role": role, "file": path, "plugin": False, "differs": []}
        try:
            head = roles.split(text, path)[0]
        except roles.ProfileError as e:
            row["error"] = str(e)[:200]
            rows.append(row)
            continue
        plug = roles.plugin(role, defaults.ENGINE_STAGE if stage is None else stage)
        if plug is not None:
            row["plugin"] = True
            with open(roles._plugin_path(role), encoding="utf-8") as fh:
                theirs = roles.split(fh.read(), role)[0]
            keys = (set(head) | set(theirs)) - set(PROFILE_IGNORED)
            row["differs"] = sorted(k for k in keys if _canon(head.get(k)) != _canon(theirs.get(k)))
        rows.append(row)
    return rows


def switch_on(config):
    """features.repo-contracts in effect for settings `config` (a RepoConfig or its raw dict) — False for settings
    that are no object, or an engine without the switch."""
    raw = getattr(config, "raw", config)
    return bool(isinstance(raw, dict) and SWITCH in featuresmod.KNOWN and featuresmod.enabled(raw, SWITCH))


def check(read_blob, list_dir, stage=None):
    """The report of `engine.py contracts check`: the switch (features.repo-contracts of the commit's settings),
    the overrides file evaluated (evaluate — the same function the engine's start uses), the procedure and profile
    copies that drift from the plugin."""
    try:
        cfg = json.loads(read_blob(repoconfig.CONFIG_PATH) or "{}")
    except ValueError:
        cfg = {}
    manifest = parse(read_blob)
    rep = evaluate(manifest)
    return {"switch": switch_on(cfg),
            "manifest": None if manifest is None else {"path": MANIFEST_PATH, "sha256": manifest["sha256"],
                                                       "entries": len(manifest["entries"])},
            "rows": (rep or {}).get("rows") or [], "problems": (rep or {}).get("problems") or [],
            "invalid": bool(rep and rep["invalid"]),
            "procedures": procedure_drift(read_blob, list_dir, stage),
            "profiles": profile_drift(read_blob, list_dir, stage)}


def _cell(xs):
    return ", ".join(xs) if xs else "—"


def check_text(rep):
    """The table `contracts check` prints (the update report's too)."""
    sw = "on" if rep["switch"] else "off — the engine does not read the file"
    out = [f"contracts check — {rep.get('rev')} {str(rep.get('sha') or '')[:12]}, features.{SWITCH} {sw}", ""]
    if rep["manifest"] is None:
        out.append(f"overrides: no {MANIFEST_PATH}")
    else:
        out += [f"overrides: {MANIFEST_PATH} — {rep['manifest']['entries']} entr"
                f"{'y' if rep['manifest']['entries'] == 1 else 'ies'}" + (", INVALID (the engine refuses to start "
                                                                         "with the switch on)" if rep["invalid"] else "")]
        out += [f"  - {p}" for p in rep["problems"]]
        if rep["rows"]:
            out += ["", "| id | target | op | verdict | problems |", "|---|---|---|---|---|"]
            out += [f"| {r['id']} | {r['target']} | {r['op']} | {r['verdict']} | {_cell(r['problems'])} |"
                    for r in rep["rows"]]
    drift = [r for r in rep["procedures"] if r.get("error") or r["missing"] or r["extra"] or r["changed"]
             or not r["plugin"]]
    out += ["", f"procedure copies: {len(rep['procedures'])} ({len(drift)} differ from the plugin — reported only)"]
    if drift:
        out += ["| template | plugin steps the copy lacks | the copy's own steps | changed steps |", "|---|---|---|---|"]
        out += [f"| {r['name']} | {_cell(r['missing'])} | {_cell(r['extra'])} | "
                f"{r.get('error') or _cell(r['changed']) if r['plugin'] or r.get('error') else 'no plugin template'} |"
                for r in drift]
    pd = [r for r in rep["profiles"] if r.get("error") or r["differs"] or not r["plugin"]]
    out += ["", f"role profile copies: {len(rep['profiles'])} ({len(pd)} differ from the plugin — reported only)"]
    if pd:
        out += ["| role | fields not the plugin's |", "|---|---|"]
        out += [f"| {r['role']} | {r.get('error') or (_cell(r['differs']) if r['plugin'] else 'no plugin profile')} |"
                for r in pd]
    return "\n".join(out) + "\n"


def add_parsers(sub, parser_class):
    """engine.py contracts check (cli registers; the parsing stays here with the command)."""
    c = sub.add_parser("contracts", help="1.4.0 P3: the repository's contract overrides (read only)").add_subparsers(
        dest="action", required=True, parser_class=parser_class)
    x = c.add_parser("check", allow_abbrev=False,
                     help="the overrides file of a commit checked as the engine's start checks it (current / stale / "
                          "redundant / unknown-target / invalid) and the procedure / role profile copies that differ "
                          "from the plugin")
    x.add_argument("--repo-dir", required=True, metavar="DIR", help="the repository's checkout (read only)")
    x.add_argument("--rev", help="the commit to read (default: origin/HEAD, origin/main, origin/master, main, "
                                 "master, HEAD — the first that resolves)")
    x.add_argument("--json", action="store_true", help="the report as JSON")
    r = c.add_parser("report", allow_abbrev=False,
                     help="1.4.0 P14: each contract override's reach from the engine's records — the Issues and "
                          "sessions it touched, in the last N Issues too, the added checks that failed, the ones "
                          "that reached nothing (read only, no model)")
    r.add_argument("--repo", required=True, help="owner/name")
    r.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    r.add_argument("--repo-dir", metavar="DIR", help="the repository's checkout: the entries of its overrides file "
                                                     "at --rev (default: every id the records name)")
    r.add_argument("--rev", help="the commit --repo-dir is read at (default: as contracts check)")
    r.add_argument("--last", type=int, default=REACH_WINDOW, metavar="N",
                   help=f"the window: the last N Issues with the switch on (default {REACH_WINDOW})")
    r.add_argument("--json", action="store_true", help="the report as JSON")
    return c


def run_cli(args, environ, out):
    """engine.py contracts check: exit 0, 1 when an entry (or the file) is invalid, 4 refused (no commit). 1.4.0 P14:
    contracts report (run_report_cli)."""
    if args.action == "report":
        return run_report_cli(args, environ, out)
    try:
        rev, sha, read_blob, list_dir = git_reader(os.path.abspath(args.repo_dir), args.rev, environ)
    except OverrideError as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    rep = dict(check(read_blob, list_dir), rev=rev, sha=sha)
    out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else check_text(rep))
    return EXIT_INVALID if rep["invalid"] else EXIT_OK


# --- applying (1.4.0 P6) ---------------------------------------------------------------------------------------------

def apply_steps(raw, entries):
    """(a copy of template / start procedure `raw` with the `step:<id>.checks` / `.reads` adds of `entries`, {step id:
    [entry ids that changed it]}). A check goes to a step that has a role and checks already (a review stays a review:
    INV-6), a read to a step with a role; an id already there is not added twice. The caller checks the result with
    the template rules again (driver: template_problems / build_start)."""
    adds = [(e, split_target(e["target"])) for e in entries or ()]
    adds = [(e, kind, name) for e, (kind, name) in adds if kind in (STEP_CHECKS, STEP_READS)]
    if not adds:
        return raw, {}
    out, touched = json.loads(json.dumps(raw)), {}
    for s in out["steps"]:
        for e, kind, name in adds:
            if s.get("id") != name or not s.get("role"):
                continue
            field = "checks" if kind == STEP_CHECKS else "inputs"
            if kind == STEP_CHECKS and not s.get("checks"):
                continue
            have = list(s.get(field) or ())
            new = [v for v in e["value"] if v not in have]
            if new:
                s[field] = have + new
                touched.setdefault(s["id"], []).append(e["id"])
    return out, touched


def always_added(entries):
    """The step ids the `stage-select.always` adds of `entries` keep (no rule and no leader drops them)."""
    return sorted({v for e in entries or () if split_target(e["target"])[0] == ALWAYS for v in e["value"]})


def limit_values(entries):
    """1.4.0 P7: {cap: value} of the `limit:<name>` sets of `entries` (defaults.set_limit_overlay's input) — a count as
    an integer, the soft budget as {run mode: USD}."""
    out = {}
    for e in entries or ():
        kind, name = split_target(e["target"])
        if kind == LIMIT:
            v = e["value"]
            out[name] = {m: float(x) for m, x in v.items()} if isinstance(v, dict) else int(v)
    return out


def method_id(entry):
    """1.4.0 P8: the method id of a `method:<kind>` add — its text's file name after the catalog's text_prefix
    (text/method-<id>.md), or None for a name that is no method id."""
    prefix = catalog()["targets"][METHOD]["text_prefix"]
    text = str(entry.get("text") or "")
    if not (text.startswith(prefix) and text.endswith(".md")):
        return None
    mid = text[len(prefix):-len(".md")]
    return mid if _NAME.match(mid) else None


def method_rows(entries, texts):
    """1.4.0 P8: policy.methods.set_repo_methods' rows of the `method:<kind>` adds of `entries` (texts: {entry id:
    text}) — {"kind", "id", "why", "text", "entry"}."""
    out = []
    for e in entries or ():
        kind, name = split_target(e["target"])
        if kind == METHOD and e["id"] in (texts or {}):
            out.append({"kind": name, "id": method_id(e), "why": e.get("why"), "text": texts[e["id"]],
                        "entry": e["id"]})
    return out


# --- engine.py contracts report (1.4.0 P14, read only) ----------------------------------------------------------------

REACH_WINDOW = 10
"""design §8: an entry that reached no session (no Issue for a cap / method / always) in the last N Issues that ran
with the switch on is a deletion to propose (기억과 소멸)."""
SESSION_KINDS = (TASK, STEP_CHECKS, STEP_READS)
"""The kinds that reach a session (the brief's `overrides.ids`); the others reach the Issue (state.overrides.applied)."""


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _issue_sessions(issue_dir):
    """[(step, brief, result)] of every role attempt of one Issue's records (runs/<step>/<attempt>/)."""
    out, runs = [], os.path.join(issue_dir, "runs")
    for step in sorted(os.listdir(runs)) if os.path.isdir(runs) else ():
        sd = os.path.join(runs, step)
        for att in sorted(os.listdir(sd)) if os.path.isdir(sd) else ():
            brief = _read_json(os.path.join(sd, att, "brief.json"))
            if brief is not None:
                out.append((step, brief, _read_json(os.path.join(sd, att, "result.json"))))
    return out


def reach(records, repo, window=REACH_WINDOW, entries=None):
    """The after-the-fact measures of a repository's contract overrides from its records (design §8 — records only,
    no model): {"issues": [N the switch was on for, by start], "window": [the last `window` of them], "entries": {id:
    {"target", "issues", "sessions", "window_issues", "window_sessions", "checks_failed", "last_issue",
    "unreached"}}}. `entries` ([entry] of the file now, or None — every id the records name): an entry that is not
    in the records gets zeros. checks_failed: the review sessions it touched whose result fails a check it added
    (the 맞음 count's candidates — whether the leader or a person took them is the reviewer's)."""
    owner, _, name = repo.partition("/")
    root = os.path.join(records, owner, name)
    issues = []
    for folder in os.listdir(root) if os.path.isdir(root) else ():
        if not (folder.isdigit() and folder == str(int(folder))):
            continue
        st = _read_json(os.path.join(root, folder, "state.json"))
        ov = (st or {}).get("overrides")
        if isinstance(ov, dict):
            issues.append((str(st.get("created_at") or ""), int(folder), ov, os.path.join(root, folder)))
    issues.sort()
    win = {n for _, n, _, _ in issues[-window:]} if window else set()
    targets = {e["id"]: e for e in entries or ()}
    rows = {}

    def row(eid, target=None):
        return rows.setdefault(eid, {"target": target, "issues": 0, "sessions": 0, "window_issues": 0,
                                     "window_sessions": 0, "checks_failed": 0, "last_issue": None,
                                     "unreached": False})
    for eid, e in targets.items():
        row(eid, e.get("target"))
    for _ts, n, ov, d in issues:
        for eid in ov.get("applied") or ():
            if entries is not None and eid not in targets:
                continue
            r = row(eid)
            r["issues"] += 1
            r["window_issues"] += n in win
            r["last_issue"] = n
        for step, brief, result in _issue_sessions(d):
            bov = brief.get("overrides") if isinstance(brief.get("overrides"), dict) else {}
            for eid in bov.get("ids") or ():
                if entries is not None and eid not in targets:
                    continue
                r = row(eid)
                r["sessions"] += 1
                r["window_sessions"] += n in win
                added = (targets.get(eid) or {}).get("value") if split_target((targets.get(eid) or {}).get(
                    "target"))[0] == STEP_CHECKS else None
                if added and isinstance(result, dict):
                    r["checks_failed"] += any(c.get("id") in added and c.get("result") == "fail"
                                              for c in result.get("checks") or () if isinstance(c, dict))
    full = len(issues) >= window > 0
    for eid, r in rows.items():
        kind = split_target(r["target"] or (targets.get(eid) or {}).get("target"))[0]
        r["unreached"] = bool(full and (r["window_sessions"] if kind in SESSION_KINDS else r["window_issues"]) == 0)
    return {"issues": [n for _, n, _, _ in issues], "window": [n for _, n, _, _ in issues[-window:]] if window else [],
            "entries": rows}


def report_text(rep):
    """The table `contracts report` prints."""
    out = [f"contracts report — {rep['repo']}: {len(rep['issues'])} Issue(s) with features.{SWITCH} on, the last "
           f"{len(rep['window'])} the window", ""]
    if not rep["entries"]:
        return "\n".join(out + ["no contract override in the records"]) + "\n"
    out += ["| id | target | Issues | sessions | in the window (Issues / sessions) | checks failed | last Issue | "
            "unreached |", "|---|---|---|---|---|---|---|---|"]
    for eid, r in sorted(rep["entries"].items()):
        out.append(f"| {eid} | {r['target'] or '?'} | {r['issues']} | {r['sessions']} | {r['window_issues']} / "
                   f"{r['window_sessions']} | {r['checks_failed']} | {r['last_issue'] or '—'} | "
                   f"{'yes — propose its deletion' if r['unreached'] else '—'} |")
    return "\n".join(out) + "\n"


def run_report_cli(args, environ, out):
    """engine.py contracts report: exit 0, 4 refused (no records folder, a bad --repo-dir)."""
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else os.path.join(
        pathsmod.engine_home(environ), "records")
    if not os.path.isdir(records):
        out.write(f"refused: no records folder {records}\n")
        return EXIT_REFUSED
    entries = None
    if args.repo_dir:
        try:
            _rev, _sha, read_blob, _ls = git_reader(os.path.abspath(args.repo_dir), args.rev, environ)
        except OverrideError as e:
            out.write(f"refused: {e}\n")
            return EXIT_REFUSED
        entries = (parse(read_blob) or {}).get("entries") or []
    rep = dict(reach(records, args.repo, args.last, entries), repo=args.repo)
    out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else report_text(rep))
    return EXIT_OK
