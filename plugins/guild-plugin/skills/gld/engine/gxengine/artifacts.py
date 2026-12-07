"""1.2.0 S3: the artifact registry (`data/artifacts.json`, schemas/artifacts) — loader and fingerprints.

target-design §3.1 names every artifact one Issue's steps make or read once: the engine-made in/ files, the
documents in docs/specs/<N>/, the path groups a template names as `{path:<kind>}`, the change of a work step that
declares no outputs, and the engine's records of the Issue. Each entry says where it lives, who makes it, who reads
it and how its fingerprint is taken.

Nothing in the engine decides with this module yet (S3 is a restatement): codes.InFile, the templates' inputs /
outputs and the defaults / leader / runner tables are still what the driver uses, and tests/test_artifacts.py holds
the registry equal to them. S4 records, per attempt, the fingerprints of what the attempt read (facts.inputs:
`inputs_of` / `inputs_record`; the driver reads the files and blobs) and compares them (`compare`) for the stale-shadow log only — nothing
decides with them yet (target-design §3.4 shadow mode).

A fingerprint is a short string that changes when the artifact's content changes and only then:
  text-sha256  "sha256:<hex>" of an in/ file's text (UTF-8, surrogateescape — the way the engine reads it)
  file-sha256  "sha256:<hex>" of a records file's bytes
  blob         "blob:<sha>" — the git blob id of a document at HEAD (git already hashed the content)
  path-set     "paths:<hex>" — sha256 of the sorted "<path>\\0<blob id or ->\\n" lines of a group of files
               ("-" = the path is deleted at HEAD)
and ABSENT when the artifact does not exist. The functions are pure: the caller reads the file / blob ids.

Layer: core by target (target-design §1); imports base modules only (codes, defaults, schema).
"""

import hashlib
import json
import os
import re

from . import codes, defaults, schema

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
REGISTRY_FILE = os.path.join(DATA_DIR, "artifacts.json")
SCHEMA_NAME = "artifacts"
KINDS = ("engine-input", "doc", "path-group", "change-set", "record")
FINGERPRINTS = ("text-sha256", "blob", "path-set", "file-sha256")
ABSENT = "absent"
"""The fingerprint of an artifact that does not exist (no in/ file, no document at HEAD, no records file)."""
SPECS_REF = defaults.SPECS_DIR + "/"
PATH_REF = "{path:%s}"
_ISSUE_TOKEN = "{issue}"
_SHA_RE = re.compile(r"\A[0-9a-f]{40}([0-9a-f]{24})?\Z")


class RegistryError(ValueError):
    """The registry file is unreadable, breaks its schema, or names an id / place twice."""


# --- fingerprints -------------------------------------------------------------------

def _sha256(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def fingerprint_text(text):
    """text-sha256: an in/ file's text; None → ABSENT."""
    if text is None:
        return ABSENT
    if not isinstance(text, str):
        raise TypeError(f"fingerprint_text wants a str, not {type(text).__name__}")
    return _sha256(text.encode("utf-8", "surrogateescape"))


def fingerprint_bytes(data):
    """file-sha256: a records file's bytes; None → ABSENT."""
    if data is None:
        return ABSENT
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError(f"fingerprint_bytes wants bytes, not {type(data).__name__}")
    return _sha256(bytes(data))


def fingerprint_blob(blob_sha):
    """blob: the git blob id of a document at HEAD; None → ABSENT."""
    if blob_sha is None:
        return ABSENT
    if not isinstance(blob_sha, str) or not _SHA_RE.match(blob_sha):
        raise ValueError(f"not a git object id: {blob_sha!r}")
    return "blob:" + blob_sha


def fingerprint_paths(pairs):
    """path-set: [(path, blob id or None)] of a group of files, in any order; None = deleted at HEAD. An empty group
    is ABSENT (a step that changed none of its files made nothing). A path given twice with two blobs → ValueError."""
    if pairs is None:
        return ABSENT
    seen = {}
    for path, blob in pairs:
        if not isinstance(path, str) or not path or "\0" in path or "\n" in path:
            raise ValueError(f"bad path in a path set: {path!r}")
        if blob is not None and (not isinstance(blob, str) or not _SHA_RE.match(blob)):
            raise ValueError(f"not a git object id for {path!r}: {blob!r}")
        if path in seen and seen[path] != blob:
            raise ValueError(f"{path!r} given twice with different blobs")
        seen[path] = blob
    if not seen:
        return ABSENT
    lines = "".join(f"{p}\0{seen[p] or '-'}\n" for p in sorted(seen))
    return "paths:" + hashlib.sha256(lines.encode("utf-8", "surrogateescape")).hexdigest()


_BY_METHOD = {"text-sha256": fingerprint_text, "file-sha256": fingerprint_bytes, "blob": fingerprint_blob,
              "path-set": fingerprint_paths}


def fingerprint(artifact, value):
    """The fingerprint of one artifact entry (a registry dict) from `value` — the text / bytes / blob id / path list
    its method takes (module docstring)."""
    method = artifact.get("fingerprint")
    fn = _BY_METHOD.get(method)
    if fn is None:
        raise RegistryError(f"{artifact.get('id')!r}: unknown fingerprint method {method!r}")
    return fn(value)


# --- registry -----------------------------------------------------------------------

def reference(artifact):
    """The string a template / procedure names the artifact with — `in:<name>`, `docs/specs/{issue}/<name>`,
    `{path:<kind>}` — or None (a change set or a record: no template names it)."""
    w = artifact["where"]
    if "in" in w:
        return codes.IN_PREFIX + w["in"]
    if "specs" in w:
        return SPECS_REF + w["specs"]
    if "path_kind" in w:
        return PATH_REF % w["path_kind"]
    return None


class Registry:
    """The loaded registry. `artifacts` keeps the file's order; lookups by id and by reference."""

    def __init__(self, doc):
        self.about = doc.get("about")
        self.artifacts = [dict(a) for a in doc["artifacts"]]
        self._by_id, self._by_ref = {}, {}
        for a in self.artifacts:
            if a["id"] in self._by_id:
                raise RegistryError(f"artifact id {a['id']!r} twice")
            self._by_id[a["id"]] = a
            ref = reference(a)
            if ref is not None:
                if ref in self._by_ref:
                    raise RegistryError(f"{ref!r} is both {self._by_ref[ref]!r} and {a['id']!r}")
                self._by_ref[ref] = a["id"]

    def ids(self):
        return [a["id"] for a in self.artifacts]

    def get(self, artifact_id):
        try:
            return self._by_id[artifact_id]
        except KeyError:
            raise RegistryError(f"no artifact {artifact_id!r}") from None

    def by_kind(self, kind):
        if kind not in KINDS:
            raise RegistryError(f"unknown artifact kind {kind!r}")
        return [a for a in self.artifacts if a["kind"] == kind]

    def reference(self, artifact_id):
        return reference(self.get(artifact_id))

    def resolve(self, ref, issue=None):
        """The id a template / procedure reference names, or None. With `issue`, a specs path written with the Issue
        number (`docs/specs/42/analysis.md`) resolves too."""
        if ref in self._by_ref:
            return self._by_ref[ref]
        if issue is not None and isinstance(ref, str):
            concrete = SPECS_REF.replace(_ISSUE_TOKEN, str(issue))
            if ref.startswith(concrete):
                return self._by_ref.get(SPECS_REF + ref[len(concrete):])
        return None

    def in_names(self):
        """The in/ file names (codes.InFile values today)."""
        return {a["where"]["in"] for a in self.artifacts if "in" in a["where"]}

    def made_by_step(self, step_id):
        """Ids whose made_by.steps names the step — what it owns; target-design `on_fail.repair` points at one."""
        return [a["id"] for a in self.artifacts if step_id in a["made_by"].get("steps", ())]

    def read_by_step(self, step_id):
        """Ids whose read_by.steps names the step (its template inputs; the role / leader inputs are apart)."""
        return [a["id"] for a in self.artifacts if step_id in a["read_by"].get("steps", ())]


def load(path=None):
    """Read, schema-check and index the registry (default: the plugin's data/artifacts.json)."""
    p = path or REGISTRY_FILE
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise RegistryError(f"{p}: {e}") from None
    try:
        schema.validate(doc, SCHEMA_NAME)
    except schema.ValidationError as e:
        raise RegistryError(str(e)) from None
    return Registry(doc)


_DEFAULT = []


def default():
    """The plugin's registry, loaded once per process (the file ships with the engine and does not change under it)."""
    if not _DEFAULT:
        _DEFAULT.append(load())
    return _DEFAULT[0]


# --- what an attempt read (S4: facts.inputs) ----------------------------------------

def inputs_record(read, not_fingerprinted=(), tree=False):
    """facts.inputs of one attempt: `read` = {artifact id: fingerprint} of the registry artifacts it was given;
    `not_fingerprinted` = the references it was given that have no fingerprint (not in the registry, a document
    dirty at the start, a path group); `tree` = it also reads the working tree beyond them (a repository command, a
    developer session, an op). `complete` = its fingerprints are all it read — only then can an unchanged set of
    fingerprints say "this attempt would read the same again" (target-design §3.4)."""
    nf = sorted(set(not_fingerprinted))
    return {"artifacts": {k: read[k] for k in sorted(read)}, "complete": not nf and not tree,
            "not_fingerprinted": nf, "tree": bool(tree)}


def inputs_of(refs, in_texts, blob_of, issue=None, dirty=(), in_unknown=(), tree=False, registry=None):
    """facts.inputs (inputs_record) of one attempt → (record, ids that could not be fingerprinted).

    `refs` = the step's procedure inputs (`in:` ones are taken from `in_texts`); `in_texts` = {in/ file name: text}
    the attempt got (its in/ folder; or, for a comparison, the texts the engine would write now); `in_unknown` = in/
    file names it cannot make or read — not fingerprinted, their ids are the second value (so are a dirty
    document's); `blob_of(path)` = the
    git blob id of a document at the attempt's start HEAD (None: absent); `dirty` = the paths dirty then (a dirty
    document has no blob: not fingerprinted). A reference the registry does not name, or names as anything but a
    docs/specs/<N>/ document, is not fingerprinted. `tree`: see inputs_record. Raises what blob_of raises."""
    reg = registry or default()
    read, nf, unknown = {}, [], []
    dirty = set(dirty or ())
    for ref in refs:
        if ref.startswith(codes.IN_PREFIX):
            continue
        aid = reg.resolve(ref, issue)
        if aid is None or "specs" not in reg.get(aid)["where"] or ref in dirty:
            nf.append(ref)
            if aid is not None and ref in dirty:
                unknown.append(aid)
            continue
        read[aid] = fingerprint_blob(blob_of(ref))
    for name, text in sorted((in_texts or {}).items()):
        aid = reg.resolve(codes.IN_PREFIX + name)
        if aid is None:
            nf.append(codes.IN_PREFIX + name)
        else:
            read[aid] = fingerprint_text(text)
    for name in in_unknown or ():
        nf.append(codes.IN_PREFIX + name)
        aid = reg.resolve(codes.IN_PREFIX + name)
        if aid is not None:
            unknown.append(aid)
    return inputs_record(read, nf, tree=tree), unknown


SAME, CHANGED, UNKNOWN = "same", "changed", "unknown"


def compare(prev, now, now_unknown=()):
    """Compare a recorded facts.inputs (`prev`) with fingerprints taken now (`now` = {id: fingerprint}; the ids the
    caller could not fingerprint now in `now_unknown`) → (SAME | CHANGED | UNKNOWN, [changed ids]).

    CHANGED: an artifact `prev` read has another fingerprint now, one is read now that `prev` did not read, or one
    `prev` read is not read now (and not in `now_unknown`) — a known difference is enough. UNKNOWN: no usable record
    (an earlier engine's facts, not `complete`), or nothing differs but some of `prev`'s artifacts could not be
    fingerprinted now. SAME: every artifact `prev` read has the same fingerprint now and nothing else is read.
    Never raises on a bad record (→ UNKNOWN)."""
    if not isinstance(prev, dict) or prev.get("complete") is not True or not isinstance(prev.get("artifacts"), dict) \
            or not isinstance(now, dict):
        return UNKNOWN, []
    was = prev["artifacts"]
    unknown = set(now_unknown or ())
    changed = {k for k, v in now.items() if was.get(k) != v} | {k for k in was if k not in now and k not in unknown}
    if changed:
        return CHANGED, sorted(changed)
    if any(k not in now for k in was):
        return UNKNOWN, []
    return SAME, []
