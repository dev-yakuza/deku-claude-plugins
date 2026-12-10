"""The agent knowledge store records/<owner>/<repo>/knowledge/ (1.3.0 K1 — design/guild/24-redesign/v130/
k1-knowledge-design.md §2).

Local only (the engine home, never the repository — decision K-1); built by the engine from its own records and the
repository's curated knowledge ⑥, never by a model; nothing here reads git or the network.

    items.jsonl     item events, appended (schemas/knowledge-item: the item an `add` carries and the events fold)
    edges.jsonl     edges, appended (schemas/knowledge-edge; (type, from, to) written once)
    knowledge.lock  flock — the read-check-append is one step (as digest.lock)
    sync.json       what the collectors already did: {format, base_sha, facts: {path: blob}, issues: {N: {...}}}

Item ids are content hashes (`k:` + sha256(kind, normalized text, first anchor path)[:16]): the same bytes collected
again write no second item — `record` adds the Issue to `seen` once (a second collection of the same Issue is no
event at all).

Events (one JSON object per line, `ev`): `add` {item} · `seen` {id, issue, at} · `state` {id, state, reason, at} ·
`use` {id, given, cited; 1.4.1 with features.knowledge-usage: used, issue} · `annotate` {id, field, value, by, at} (a local model's hook / keywords, provenance llm —
shown, never scored) · `forget` {id, reason, by, at} (tombstoned: the events stay). `fold` applies them in file order.

1.4.1 (v141/know-design.md §1): a ⑥ fact may carry one `- **Applies**: when|before|after … — path `…` · command `…` ·
error `…`` line — `parse_applies` reads it into the item's optional `applies` {moment, text, paths, commands, errors}
(an item without it is the item of before: path keys only). An item collected before that field was read gets it from
a second `add` of the same id (`record` writes it once, `fold` fills it in — nothing else of the item changes).

Reading is tolerant: a last line without its newline is one being written (skipped, `incomplete`), a line that is not
an event is counted `broken`, never guessed. No index file: a query reads and folds (thousands of items).
"""

import hashlib
import json
import os
import re
import time

from . import fsafe, paths as pathsmod, schema

FORMAT = 1
DIR = "knowledge"
ITEMS_FILE, EDGES_FILE, LOCK_FILE, SYNC_FILE = "items.jsonl", "edges.jsonl", "knowledge.lock", "sync.json"
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_SYNC_BYTES = 16 * 1024 * 1024

KINDS = ("decision", "discovery", "finding", "fact", "note", "ac", "followup")
TRUSTS = ("curated", "engine", "role")
STATES = ("pending", "live", "changed", "stale", "superseded", "resolved", "tombstoned")
SOURCE_TYPES = ("leader-answer", "human-answer", "discovery", "finding", "work-note", "specs", "knowledge-md")
EDGE_TYPES = ("from_issue", "about", "touched", "pr_of", "followup_of", "refers", "cochange", "supersedes", "resolves")
EVENTS = ("add", "seen", "state", "use", "annotate", "forget")
ANNOTATION_FIELDS = ("hook", "keywords")
TEXT_MAX, TITLE_MAX, ANCHORS_MAX = 600, 120, 8
COCHANGE_MIN = 2                    # a file pair counts when this many Issues touched both

APPLIES_MOMENTS = ("when", "before", "after")
APPLIES_LABELS = {"path": "paths", "command": "commands", "error": "errors"}
APPLIES_TEXT_MAX, APPLIES_VALUE_MAX, APPLIES_VALUES_MAX, APPLIES_ERROR_MIN = 300, 200, 8, 4

ITEM_SCHEMA, EDGE_SCHEMA = "knowledge-item", "knowledge-edge"
_SPACE = re.compile(r"\s+")
_APPLIES_LINE = re.compile(r"^[ \t]*[-*][ \t]+\*\*Applies\*\*[ \t]*[:：][ \t]*(?P<rest>[^\n]*?)[ \t]*$", re.M | re.I)
_APPLIES_TRIGGER = re.compile(r"(?i)\b(path|command|error)s?[ \t]+`([^`\n]+)`")


class KnowledgeError(Exception):
    """The store cannot be read or written (unsafe path, a bad item or event)."""


# --- paths -----------------------------------------------------------------------------------------------------------

def store_dir(engine_home, repo):
    """records/<owner>/<repo>/knowledge/ — beside digest.jsonl; `records prune` / `records stale` never remove it."""
    return os.path.join(pathsmod.repo_records(engine_home, repo), DIR)


def _file(engine_home, repo, name):
    return os.path.join(store_dir(engine_home, repo), name)


def _root(engine_home):
    if not os.path.lexists(engine_home):
        os.makedirs(engine_home, mode=0o700, exist_ok=True)
    if os.path.islink(engine_home) or not os.path.isdir(engine_home):
        raise fsafe.UnsafePath(engine_home, "the engine home is not a plain directory")
    return engine_home


def exists(engine_home, repo):
    """Whether the repository has a store (an items file) — reading never creates one."""
    try:
        return os.path.isfile(_file(engine_home, repo, ITEMS_FILE)) and not os.path.islink(
            _file(engine_home, repo, ITEMS_FILE))
    except ValueError:
        return False


# --- ids and items ---------------------------------------------------------------------------------------------------

def normalize(text):
    """The text an id hashes: whitespace runs as one space, trimmed."""
    return _SPACE.sub(" ", text or "").strip()


def item_id(kind, text, anchor_path=None):
    """`k:` + the first 16 hex of sha256(kind NUL normalized text NUL first anchor path)."""
    raw = "\0".join((kind, normalize(text), anchor_path or "")).encode("utf-8", errors="surrogatepass")
    return "k:" + hashlib.sha256(raw).hexdigest()[:16]


def _cut(text, limit):
    text = text or ""
    return (text, False) if len(text) <= limit else (text[:limit - 1].rstrip() + "…", True)


def make_item(kind, text, *, title=None, issue=None, source, anchors=(), trust, at=None, state="pending", **extra):
    """A new item (schemas/knowledge-item) — the text cut at TEXT_MAX (`truncated`), the title at TITLE_MAX (default:
    the text's first line), at most ANCHORS_MAX anchors (the first is the id's). `extra`: situation, detail."""
    if kind not in KINDS:
        raise KnowledgeError(f"unknown kind {kind!r}")
    anchors = [dict(a) for a in anchors][:ANCHORS_MAX]
    full = normalize(text)
    body, truncated = _cut(full, TEXT_MAX)
    first = (text or "").strip().split("\n", 1)[0]
    head, _ = _cut(normalize(title if title is not None else first), TITLE_MAX)
    item = {"format": FORMAT, "id": item_id(kind, full, anchors[0]["path"] if anchors else None), "kind": kind,
            "title": head, "text": body, "issue": issue, "source": dict(source), "anchors": anchors, "trust": trust,
            "state": state, "seen": {"first": at, "last": at, "count": 1, "issues": [issue] if issue else []},
            "uses": {"given": 0, "cited": 0}}
    if truncated:
        item["truncated"] = True
    for k in ("situation", "detail"):
        if extra.get(k) is not None:
            item[k] = str(extra[k])[:64]
    if extra.get("applies") is not None:                 # 1.4.1: a ⑥ fact's Applies line (parse_applies)
        item["applies"] = json.loads(json.dumps(extra["applies"]))
    for k in set(extra) - {"situation", "detail", "applies"}:
        raise KnowledgeError(f"unknown item field {k!r}")
    _check_item(item)
    return item


def _check_item(item):
    try:
        schema.validate(item, ITEM_SCHEMA)
    except schema.ValidationError as e:
        raise KnowledgeError(f"not a knowledge item: {e}") from None


def edge(type_, from_, to, at=None):
    """One edge line (schemas/knowledge-edge)."""
    e = {"format": FORMAT, "type": type_, "from": from_, "to": to, "at": at}
    try:
        schema.validate(e, EDGE_SCHEMA)
    except schema.ValidationError as err:
        raise KnowledgeError(f"not a knowledge edge: {err}") from None
    return e


def edge_key(e):
    return (e["type"], e["from"], e["to"])


def parse_applies(text):
    """(applies or None, problems) of a ⑥ fact's body (1.4.1): its `- **Applies**:` line — the first word when /
    before / after (the moment), then `path` / `command` / `error` each followed by a backticked value (a path may be a
    glob). `applies` = {moment, text (the line, APPLIES_TEXT_MAX), paths, commands, errors} — at most APPLIES_VALUES_MAX
    of each, each value cut at APPLIES_VALUE_MAX, an error shorter than APPLIES_ERROR_MIN characters left out (it would
    match any line); None without a line or when its first word is not a moment. `problems` (what evolve's
    check-proposal refuses, in Korean like its table): no line, more than one, no moment, no trigger, a short error."""
    lines = [m.group("rest") for m in _APPLIES_LINE.finditer(text or "")]
    if not lines:
        return None, ["**Applies** 줄이 없음"]
    problems = [] if len(lines) == 1 else [f"**Applies** 줄이 {len(lines)}개 — 하나만"]
    rest = lines[0]
    word = (rest.split(None, 1) or [""])[0].strip(".,:;—-").lower()
    if word not in APPLIES_MOMENTS:
        return None, problems + [f"**Applies** 가 when / before / after 로 시작하지 않음 ({word or '빈 줄'!r})"]
    got = {"paths": [], "commands": [], "errors": []}
    for label, value in _APPLIES_TRIGGER.findall(rest):
        key, value = APPLIES_LABELS[label.lower()], normalize(value)[:APPLIES_VALUE_MAX]
        if key == "errors" and len(value) < APPLIES_ERROR_MIN:
            problems.append(f"error `{value}` 가 {APPLIES_ERROR_MIN}자보다 짧음 — 아무 줄에나 걸림")
            continue
        if value and value not in got[key] and len(got[key]) < APPLIES_VALUES_MAX:
            got[key].append(value)
    if not any(got.values()):
        problems.append("**Applies** 에 계기(path / command / error 와 백틱 값)가 없음")
    return {"moment": word, "text": normalize(rest)[:APPLIES_TEXT_MAX], **got}, problems


# --- the lock and the files ------------------------------------------------------------------------------------------

class locked:
    """flock on records/<o>/<r>/knowledge/knowledge.lock — engines of one repository end together (sprint)."""

    def __init__(self, engine_home, repo):
        self.home, self.repo, self.fd = engine_home, repo, None

    def __enter__(self):
        import fcntl
        root = _root(self.home)
        lock = _file(self.home, self.repo, LOCK_FILE)
        fsafe.make_dirs(os.path.dirname(lock), root=root)
        fsafe.check_parents(lock, root)
        self.fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        import fcntl
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None
        return False


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _append(engine_home, repo, name, objs):
    """Append the objects as lines with one write(2) (O_APPEND, no link followed) and fsync. The caller holds the
    lock."""
    if not objs:
        return 0
    root = _root(engine_home)
    path = _file(engine_home, repo, name)
    fsafe.make_dirs(os.path.dirname(path), root=root)
    target = fsafe.check_parents(path, root)
    fsafe._check_leaf(target)
    data = "".join(_dumps(o) + "\n" for o in objs).encode("utf-8", errors="surrogatepass")
    try:
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_CLOEXEC", 0), 0o644)
    except OSError as e:
        raise fsafe.UnsafePath(target, f"cannot open without following links ({e.__class__.__name__})") from None
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return len(objs)


def _read_lines(engine_home, repo, name):
    """(objects, problems {broken, incomplete}) of a JSONL file; ([], zeros) when it is not there. Never creates the
    engine home."""
    problems = {"broken": 0, "incomplete": 0}
    if not os.path.isdir(engine_home):
        return [], problems
    path = _file(engine_home, repo, name)
    try:
        data = fsafe.read_bytes(path, root=engine_home, max_bytes=MAX_FILE_BYTES)
    except FileNotFoundError:
        return [], problems
    text = data.decode("utf-8", errors="replace")
    lines = text.split("\n")
    if lines and lines[-1] != "":
        problems["incomplete"] += 1                    # a line being written: its newline is not there yet
    out = []
    for raw in lines[:-1]:
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            problems["broken"] += 1
            continue
        if not isinstance(obj, dict):
            problems["broken"] += 1
            continue
        out.append(obj)
    return out, problems


# --- folding ---------------------------------------------------------------------------------------------------------

def _ts_key(ts):
    return ts if isinstance(ts, str) else ""


def _apply(items, ev, problems):
    kind = ev.get("ev")
    if kind == "add":
        item = ev.get("item")
        if not isinstance(item, dict) or not schema.is_valid(item, ITEM_SCHEMA):
            problems["broken"] += 1
            return
        if item["id"] not in items:
            items[item["id"]] = json.loads(json.dumps(item))
        else:                                         # two collectors raced: the second is a sighting
            have = items[item["id"]]
            if "applies" in item and "applies" not in have:     # 1.4.1: collected before Applies was read
                have["applies"] = json.loads(json.dumps(item["applies"]))
                return
            issues = item["seen"]["issues"]
            if issues:
                _seen(have, issues[0], item["seen"]["last"])
        return
    it = items.get(ev.get("id"))
    if kind not in EVENTS or it is None:
        problems["broken"] += 1
        return
    if kind == "seen":
        _seen(it, ev.get("issue"), ev.get("at"))
    elif kind == "state":
        if ev.get("state") in STATES and it["state"] != "tombstoned":
            it["state"], it["state_reason"] = ev["state"], ev.get("reason")
    elif kind == "use":
        for k in ("given", "cited"):
            n = ev.get(k)
            if isinstance(n, int) and not isinstance(n, bool) and n > 0:
                it["uses"][k] += n
        if "used" in ev:                              # 1.4.1 know ②: a session of features.knowledge-usage
            _used(it["uses"], ev)
    elif kind == "annotate":
        if ev.get("field") in ANNOTATION_FIELDS:
            it.setdefault("annotations", {})[ev["field"]] = {"value": ev.get("value"), "by": ev.get("by"),
                                                             "at": ev.get("at"), "provenance": "llm"}
    elif kind == "forget":
        it["state"], it["state_reason"] = "tombstoned", ev.get("reason")


def _count(n):
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0


def _used(uses, ev):
    """1.4.1 know ②: `used` (the sessions that named the item), `since_used` (the givings since the last of them),
    `last_given` / `last_used` (their Issues) — an item of before has none of them (never counted, not "unused")."""
    given, used, issue = _count(ev.get("given")), _count(ev.get("used")), ev.get("issue")
    issue = issue if _count(issue) else None
    uses["used"] = uses.get("used", 0) + used
    uses.setdefault("since_used", 0)
    uses.setdefault("last_used", None)
    uses.setdefault("last_given", None)
    if given and issue is not None:
        uses["last_given"] = issue
    if used:
        uses["since_used"], uses["last_used"] = 0, issue if issue is not None else uses["last_used"]
    else:
        uses["since_used"] += given


def _seen(it, issue, at):
    s = it["seen"]
    if isinstance(issue, int) and not isinstance(issue, bool) and issue >= 1:
        if issue in s["issues"]:
            return
        s["issues"] = sorted(s["issues"] + [issue])
    s["count"] += 1
    if _ts_key(at) > _ts_key(s["last"]):
        s["last"] = at


def fold(events):
    """({id: item} in the order the items were first added, problems {broken}) — the events applied in order."""
    items, problems = {}, {"broken": 0}
    for ev in events:
        _apply(items, ev, problems)
    return items, problems


class Store:
    """The folded store of one repository: `items` {id: item}, `edges` [edge] (file order, without cochange),
    `problems` {broken, incomplete}."""

    def __init__(self, items, edges, problems):
        self.items, self.edges, self.problems = items, edges, problems

    def cochange(self, minimum=COCHANGE_MIN):
        """{(file node a, file node b) with a < b: weight} — two files both `touched` by `minimum` Issues or more."""
        by_issue = {}
        for e in self.edges:
            if e["type"] == "touched":
                by_issue.setdefault(e["from"], set()).add(e["to"])
        pairs = {}
        for files in by_issue.values():
            fs = sorted(files)
            for i, a in enumerate(fs):
                for b in fs[i + 1:]:
                    pairs[(a, b)] = pairs.get((a, b), 0) + 1
        return {k: v for k, v in sorted(pairs.items()) if v >= minimum}


def load(engine_home, repo):
    """The repository's store, folded (an empty one when there is none — nothing is created)."""
    events, p1 = _read_lines(engine_home, repo, ITEMS_FILE)
    items, p2 = fold(events)
    raw, p3 = _read_lines(engine_home, repo, EDGES_FILE)
    edges, seen = [], set()
    for e in raw:
        if not schema.is_valid(e, EDGE_SCHEMA):
            p3["broken"] += 1
            continue
        if edge_key(e) not in seen:
            seen.add(edge_key(e))
            edges.append(e)
    return Store(items, edges, {"broken": p1["broken"] + p2["broken"] + p3["broken"],
                                "incomplete": p1["incomplete"] + p3["incomplete"]})


# --- given / used (1.4.1 know ②) ----------------------------------------------------------------------------------------

UNUSED_MIN_GIVEN = 10
"""A cleanup candidate (`knowledge usage --unused`, evolve's knowledge-unused): its uses counted with
features.knowledge-usage and given this many times since a session last named it (never named: every giving since)."""


def unused(item, min_given=UNUSED_MIN_GIVEN):
    """Whether an item is a cleanup candidate: not tombstoned / superseded / resolved, its uses counted with the switch
    (`used` there) and `since_used` ≥ min_given. Time alone never makes one; removing it stays a person's (evolve's PR,
    or `knowledge forget`)."""
    u = item.get("uses") or {}
    return (item.get("state") not in ("tombstoned", "superseded", "resolved") and "used" in u
            and u.get("since_used", 0) >= min_given)


# --- writing ---------------------------------------------------------------------------------------------------------

def now_ts(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def record(engine_home, repo, items=(), edges=(), at=None):
    """Add collected items and edges under the lock. An item whose id is new is an `add`; one already there gets a
    `seen` event for an Issue its `seen` does not hold yet, and nothing else (the same Issue collected again, or a ⑥
    slice whose bytes did not change: no event). 1.4.1: a ⑥ item already there without `applies` that now has one gets
    its `add` once more (fold fills the field in; counted unchanged). Returns {added, seen, unchanged, edges}."""
    out = {"added": 0, "seen": 0, "unchanged": 0, "edges": 0}
    items, edges = list(items), list(edges)
    if not items and not edges:
        return out
    for it in items:
        _check_item(it)
    with locked(engine_home, repo):
        st = load(engine_home, repo)
        evs, new = [], {}
        for it in items:
            have = st.items.get(it["id"]) or new.get(it["id"])
            issue = it["issue"]
            if have is None:
                evs.append({"ev": "add", "item": it})
                new[it["id"]] = it
                out["added"] += 1
            elif issue and issue not in have["seen"]["issues"]:
                evs.append({"ev": "seen", "id": it["id"], "issue": issue, "at": it["seen"]["last"] or at})
                have = json.loads(json.dumps(have))
                have["seen"]["issues"].append(issue)
                new[it["id"]] = have
                out["seen"] += 1
            else:
                if "applies" in it and "applies" not in have:     # 1.4.1: fill the field of an older collection
                    evs.append({"ev": "add", "item": it})
                    have = dict(have, applies=it["applies"])
                    new[it["id"]] = have
                out["unchanged"] += 1
        known = {edge_key(e) for e in st.edges}
        add_edges = []
        for e in edges:
            if edge_key(e) not in known:
                known.add(edge_key(e))
                add_edges.append(e)
        _append(engine_home, repo, ITEMS_FILE, evs)
        out["edges"] = _append(engine_home, repo, EDGES_FILE, add_edges)
    return out


def events(engine_home, repo, evs):
    """Append state / use / annotate / forget events under the lock — each one checked against the folded store (an
    unknown id is a KnowledgeError, a state change that changes nothing is not written). Returns how many."""
    with locked(engine_home, repo):
        st = load(engine_home, repo)
        out = []
        for ev in evs:
            it = st.items.get(ev.get("id"))
            if ev.get("ev") not in EVENTS[2:] or it is None:
                raise KnowledgeError(f"bad event or unknown item: {ev.get('ev')!r} {ev.get('id')!r}")
            if ev["ev"] == "state" and (it["state"] == "tombstoned" or
                                        (it["state"], it.get("state_reason")) == (ev["state"], ev.get("reason"))):
                continue
            _apply(st.items, ev, {"broken": 0})
            out.append(ev)
        return _append(engine_home, repo, ITEMS_FILE, out)


# --- sync.json -------------------------------------------------------------------------------------------------------

FACTS_FORMAT = 2
"""sync.json `facts_format`: 2 = the ⑥ files were read with their Applies lines (1.4.1) — below it, the next ingest /
sync reads ⑥ once more even when no blob changed (the same sections give the same ids: nothing new but `applies`)."""


def empty_sync():
    return {"format": FORMAT, "base_sha": None, "facts": {}, "issues": {}, "specs": {}, "uses": [], "facts_format": 0}


def read_sync(engine_home, repo):
    """sync.json, or an empty one (a broken file reads as empty: the collectors then do their work again)."""
    if not os.path.isdir(engine_home):
        return empty_sync()
    try:
        data = fsafe.read_bytes(_file(engine_home, repo, SYNC_FILE), root=engine_home, max_bytes=MAX_SYNC_BYTES)
        obj = json.loads(data.decode("utf-8"))
    except (FileNotFoundError, ValueError, UnicodeDecodeError):
        return empty_sync()
    if not isinstance(obj, dict) or obj.get("format") != FORMAT:
        return empty_sync()
    base = empty_sync()
    base.update({k: obj[k] for k in base if isinstance(obj.get(k), type(base[k])) or k == "base_sha"})
    return base


def write_sync(engine_home, repo, obj):
    """sync.json, atomically (the caller holds the lock)."""
    root = _root(engine_home)
    path = _file(engine_home, repo, SYNC_FILE)
    fsafe.make_dirs(os.path.dirname(path), root=root)
    fsafe.write_text(path, json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1) + "\n", root=root)


# --- compaction (decay rule 9) -----------------------------------------------------------------------------------------

COMPACT_BYTES = 20 * 1024 * 1024


def items_bytes(engine_home, repo):
    try:
        return os.lstat(_file(engine_home, repo, ITEMS_FILE)).st_size
    except (FileNotFoundError, ValueError):
        return 0


def compact(engine_home, repo, force=False):
    """Decay rule 9: when items.jsonl is above COMPACT_BYTES (or `force`), rewrite it atomically as one `add` line per
    item in its folded state (a tombstone stays one) and edges.jsonl without repeats. A line being written or a broken
    line is dropped. Returns {compacted, items, before, after}."""
    with locked(engine_home, repo):
        before = items_bytes(engine_home, repo)
        if not force and before <= COMPACT_BYTES:
            return {"compacted": False, "items": None, "before": before, "after": before}
        st = load(engine_home, repo)
        root = _root(engine_home)
        fsafe.write_text(_file(engine_home, repo, ITEMS_FILE),
                         "".join(_dumps({"ev": "add", "item": it}) + "\n" for it in st.items.values()), root=root)
        fsafe.write_text(_file(engine_home, repo, EDGES_FILE), "".join(_dumps(e) + "\n" for e in st.edges), root=root)
        return {"compacted": True, "items": len(st.items), "before": before,
                "after": items_bytes(engine_home, repo)}
