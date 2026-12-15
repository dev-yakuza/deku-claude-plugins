"""Knowledge collection — items and edges from the engine's records, docs/specs and the curated knowledge ⑥ (1.3.0 K1 —
design/guild/24-redesign/v130/k1-knowledge-design.md §2.2, §2.3).

Mechanical, never a model: the same records and texts give the same items and edges, byte for byte. The collectors
read and never write (knowledge.record writes what they return).

    issue_items(paths)                 one Issue's records folder → (items, edges, info)
      decision   leader-decision.md entries (`**<ts> — leader|human answer `A`** for stop `S` …`) — trust engine,
                 `detail` A@S (decay rule 5)
      discovery  each role step's latest result `discoveries` {kind, where, note}; the done gate's disposition (its
                 leader-input numbering D1…Dn, its answer's `discoveries`) makes it trust engine, `detail` kind/disp.
                 (a follow-up's with its Issue: debt/followup#30 — decay rule 4)
      finding    review findings of severity major / blocker, every attempt; `detail` severity/fixed when a later
                 attempt of that review passed, else severity/open — trust role
      note       runs/*/*/notes.json kept notes (work-notes on) — trust role
      followup   state.followups with a number — trust engine
      edges      from_issue, about (anchors), touched (the attempts' changed files, docs/specs left out; none for an
                 Issue that changed more than TOUCHED_MAX files),
                 pr_of, followup_of, refers (`#M` of in/issue.md)
    specs_items(issue, analysis, issue_md) the AC lines of docs/specs/N/analysis.md (acparse, else the `- AC #n:` lines)
                                       and the `#M` refers edges of analysis.md / issue.md — trust engine
    fact_items(files)                  ⑥: one item per `## ` section of facts/*.md and per index.md list line — curated,
                                       live; ref `path#heading` (index lines: `path#<linked file>`)

Texts are the source's words (cut at 600 characters), passed through incidents.redact_text, with a user's home
written `~` — no item holds an absolute path; a ref is relative to the repository's records folder (`N/…`) or the
repository (`path#heading`).
"""

import json
import os
import re

from . import acparse, codes, defaults, fsafe, gitops, incidents, knowledge as K, knowsearch, paths as pathsmod, store

LEADER_DECISION = "leader-decision.md"          # lifecycle.LEADER_DECISION_FILE (lifecycle is L4)
_ENTRY = re.compile(r"^\*\*(?P<ts>[0-9T:Z-]+) — (?P<who>leader|human|sprint|epic) answer `(?P<answer>[^`]+)`\*\* for stop "
                    r"`(?P<stop>[^`]+)`(?: at step `(?P<step>[^`]+)`)?(?P<rest>[^\n]*)$", re.M)
_WHERE = re.compile(r"\A(?P<path>[^\s:]+?)(?::(?P<a>[1-9][0-9]{0,8})(?:-(?P<b>[1-9][0-9]{0,8}))?)?\Z")
_PATHISH = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.[A-Za-z0-9]{1,8})(?::[0-9]+(?:-[0-9]+)?)?(?![\w/])")
_BACKTICK = re.compile(r"`([^`\s]+)`")
_REF = re.compile(r"(?<![\w&/#])#([1-9][0-9]{0,6})(?![\w])")
_AC_REFS = re.compile(r"(?i)\b(?:AC|TC|C|E|R|D|F|O)\s*#\s*[0-9]+(?:\s*(?:[,~\-–〜～]|and|·)\s*#?\s*[0-9]+)*")
_HOME = re.compile(r"(?<![\w.])/(?:Users|home)/[^/\s`'\")]+")
_AC_LINE = re.compile(r"^\s*[-*]\s+\**AC\s*#?\s*([1-9][0-9]{0,3})\**\s*[:：.]\s*(.+)$", re.M | re.I)
_INDEX_LINE = re.compile(r"^- (?P<keys>.+?)\s*→\s*\[[^\]]*\]\((?P<target>[^)\s]+)\)\s*(?:—\s*(?P<what>.*))?$")
REVIEW_SEVERITIES = ("major", "blocker")
TOUCHED_MAX = 200
"""An Issue that changed more files than this gets no `touched` edges (one real Issue changed 48,023 files: its pairs
would be a billion cochange candidates and say nothing about which files change together)."""
SPECS_PREFIX = "docs/specs/"


def clean(text):
    """A source text as an item holds it: secrets replaced (incidents.redact_text), a user's home written `~`."""
    text, _ = incidents.redact_text(text or "")
    return _HOME.sub("~", text)


def _json(paths, path):
    try:
        raw = fsafe.read_bytes(path, root=paths.engine_home, max_bytes=store.MAX_RECORD_BYTES)
        obj = json.loads(raw.decode("utf-8"))
    except (FileNotFoundError, ValueError, UnicodeDecodeError, fsafe.UnsafePath, OSError):
        return None
    return obj if isinstance(obj, dict) else None


def _text(paths, path):
    try:
        return fsafe.read_bytes(path, root=paths.engine_home, max_bytes=store.MAX_RECORD_BYTES).decode(
            "utf-8", errors="replace")
    except (FileNotFoundError, fsafe.UnsafePath, OSError):
        return None


def _rel(paths, path):
    """A path below the repository's records folder (`N/runs/…`)."""
    return os.path.relpath(path, os.path.dirname(paths.issue_dir))


def _steps(paths):
    """{step id: [attempt numbers]} of runs/, sorted."""
    out = {}
    try:
        names = sorted(os.listdir(os.path.join(paths.issue_dir, "runs")))
    except OSError:
        return out
    for sid in names:
        if os.path.islink(os.path.join(paths.issue_dir, "runs", sid)):
            continue
        ns = store.attempt_numbers(paths, sid) if os.path.isdir(paths.step_dir(sid)) else []
        if ns:
            out[sid] = ns
    return out


def _anchor(where):
    """{path, lines?} of a `path[:a[-b]]` location, or None (an absolute path, `..`, a space)."""
    m = _WHERE.match((where or "").strip())
    if not m or m.group("path").startswith(("/", "~")) or ".." in m.group("path").split("/"):
        return None
    a = {"path": m.group("path")}
    if m.group("a"):
        a["lines"] = m.group("a") + (f"-{m.group('b')}" if m.group("b") else "")
    return a


def _mentioned(text, known):
    """Anchors for the repository paths `known` (the Issue's changed files) that `text` names, in text order."""
    out, seen = [], set()
    for m in _PATHISH.finditer(text or ""):
        p = m.group(1)
        if p in known and p not in seen:
            seen.add(p)
            out.append({"path": p})
    return out


def _ok_anchors(anchors):
    out, seen = [], set()
    for a in anchors:
        if a and a["path"] not in seen:
            seen.add(a["path"])
            out.append(a)
    return out[:K.ANCHORS_MAX]


def _role_steps(paths, steps):
    """{step id: (role, latest attempt)} of the role steps — the role their latest brief.json names (read as JSON only:
    a brief of an older engine format still says its kind)."""
    out = {}
    for sid, ns in steps.items():
        brief = _json(paths, paths.attempt_file(sid, ns[-1], "brief.json"))
        if brief and brief.get("kind") == codes.StepKind.ROLE.value:
            out[sid] = (brief.get("role"), ns[-1])
    return out


def _changed_files(paths, steps):
    """The repository paths the Issue's attempts changed (facts.json changed_files), docs/specs left out, sorted."""
    files = set()
    for sid, ns in steps.items():
        for n in ns:
            f = _json(paths, paths.attempt_file(sid, n, "facts.json"))
            for c in (f or {}).get("changed_files") or ():
                p = c.get("path") if isinstance(c, dict) else None
                if isinstance(p, str) and p and not p.startswith(SPECS_PREFIX) and _anchor(p):
                    files.add(p)
    return sorted(files)


def _norm(s):
    return " ".join((s or "").split())[:200]


def _dispositions(paths, steps, followups=()):
    """{(kind, where, note[:200]): disposition} of the latest done-gate call (leader-input numbering + its answer) — a
    follow-up's with its Issue number (`followup#30`, state.followups keyed `D1:…`), for decay rule 4."""
    numbers = {str(f.get("key") or "").split(":", 1)[0]: f.get("number") for f in followups
               if isinstance(f, dict) and isinstance(f.get("number"), int)}
    out = {}
    for sid, ns in steps.items():
        n = ns[-1]
        inp = _json(paths, os.path.join(paths.in_dir(sid, n), codes.InFile.LEADER_INPUT.value))
        if not inp or not isinstance(inp.get("done_gate"), dict):        # only the done gate's input has the section
            continue
        res = _json(paths, paths.attempt_file(sid, n, "result.json")) or {}
        disp = {d.get("id"): d.get("disposition") for d in res.get("discoveries") or () if isinstance(d, dict)}
        for d in (inp.get("done_gate") or {}).get("discoveries") or ():
            if isinstance(d, dict) and disp.get(d.get("id")):
                n = numbers.get(d["id"]) if disp[d["id"]] == "followup" else None
                out[(d.get("kind"), _norm(d.get("where")), _norm(d.get("note")))] = disp[d["id"]] + (f"#{n}" if n else "")
    return out


def _item(kind, text, *, title=None, issue, stype, ref, at, anchors=(), trust, **extra):
    t = clean(text)
    if not K.normalize(t):
        return None
    return K.make_item(kind, t, title=clean(title) if title is not None else None, issue=issue,
                       source={"type": stype, "ref": ref, "at": at}, anchors=_ok_anchors(anchors), trust=trust,
                       at=at, **extra)


def _decisions(paths, issue, changed):
    path = os.path.join(paths.issue_dir, LEADER_DECISION)
    text = _text(paths, path)
    if not text:
        return []
    out, heads = [], list(_ENTRY.finditer(text))
    for i, m in enumerate(heads):
        body = text[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)].strip()
        if not body or body == "(no note)":
            continue
        human = m.group("who") == codes.Actor.HUMAN.value
        stype = "human-answer" if human else "leader-answer"
        situation = stype if human else m.group("stop")
        title = f"{m.group('answer')} @ {m.group('stop')} — {body.split(chr(10), 1)[0]}"
        it = _item("decision", body, title=title, issue=issue, stype=stype, ref=_rel(paths, path),
                   at=m.group("ts"), anchors=_mentioned(body, changed), trust="engine", situation=situation,
                   detail=f"{m.group('answer')}@{m.group('stop')}")
        if it:
            out.append(it)
    return out


def _discoveries(paths, issue, steps, roles, at, followups=()):
    disp = _dispositions(paths, steps, followups)
    out = []
    for sid in sorted(roles):
        n = roles[sid][1]
        res = _json(paths, paths.attempt_file(sid, n, "result.json")) or {}
        for d in res.get("discoveries") or ():
            if not isinstance(d, dict) or not isinstance(d.get("note"), str):
                continue
            kind, where = d.get("kind"), d.get("where") or ""
            dd = disp.get((kind, _norm(where), _norm(d["note"])))
            it = _item("discovery", d["note"], issue=issue, stype="discovery",
                       ref=_rel(paths, paths.attempt_file(sid, n, "result.json")), at=at, anchors=[_anchor(where)],
                       trust="engine" if dd else "role", detail=f"{kind}/{dd}" if dd else kind)
            if it:
                out.append(it)
    return out


def _findings(paths, issue, steps, roles, at):
    out = []
    for sid in sorted(roles):
        ns = steps[sid]
        verdicts = {}
        results = {}
        for n in ns:
            results[n] = _json(paths, paths.attempt_file(sid, n, "result.json")) or {}
            verdicts[n] = results[n].get("verdict")
        for n in ns:
            fixed = any(verdicts[m] == "pass" for m in ns if m > n)
            for f in results[n].get("findings") or ():
                if not isinstance(f, dict) or f.get("severity") not in REVIEW_SEVERITIES or not f.get("text"):
                    continue
                where = f.get("file") or ""
                if f.get("line"):
                    where = f"{where}:{f['line']}"
                it = _item("finding", f["text"], issue=issue, stype="finding",
                           ref=_rel(paths, paths.attempt_file(sid, n, "result.json")), at=at,
                           anchors=[_anchor(where)], trust="role",
                           detail=f"{f['severity']}/{'fixed' if fixed else 'open'}")
                if it:
                    out.append(it)
    return out


def _notes(paths, issue, steps, at):
    out = []
    for sid in sorted(steps):
        for n in steps[sid]:
            p = paths.attempt_file(sid, n, store.WORK_NOTES_FILE)
            rec = _json(paths, p)
            for note in (rec or {}).get("kept") or ():
                if not isinstance(note, dict) or not note.get("fact"):
                    continue
                a = _anchor(note.get("evidence") if isinstance(note.get("evidence"), str) else "")
                if a and isinstance(note.get("blob"), str) and re.match(r"\A[0-9a-f]{40}([0-9a-f]{24})?\Z", note["blob"]):
                    a["blob"] = note["blob"]
                text = note["fact"] + (f"\n{note['cue']}" if note.get("cue") else "")
                it = _item("note", text, title=note["fact"], issue=issue, stype="work-note", ref=_rel(paths, p),
                           at=rec.get("created_at") or at, anchors=[a], trust="role")
                if it:
                    out.append(it)
    return out


def _followups(paths, issue, state, steps, at):
    titles = {}
    for sid, ns in steps.items():
        res = _json(paths, paths.attempt_file(sid, ns[-1], "result.json")) or {}
        for d in res.get("discoveries") or ():
            if isinstance(d, dict) and d.get("id") and d.get("title"):
                titles[d["id"]] = d["title"]
    items, edges = [], []
    for f in state.get("followups") or ():
        if not isinstance(f, dict) or f.get("disposition") != "followup" or not isinstance(f.get("number"), int):
            continue
        did = str(f.get("key") or "").split(":", 1)[0]
        title = titles.get(did) or f"follow-up #{f['number']} ({f.get('kind')})"
        it = _item("followup", f"#{f['number']}: {title}", title=title, issue=issue, stype="discovery",
                   ref=_rel(paths, paths.state),
                   at=f.get("at") or at, trust="engine", detail=f.get("kind"))
        if it:
            items.append(it)
        edges.append(K.edge("followup_of", f"issue:{f['number']}", f"issue:{issue}", f.get("at") or at))
    return items, edges


def refs(text, issue):
    """The Issue numbers `#M` a text names (not `issue` itself, not an AC list's `AC #1, #2`), sorted."""
    text = _AC_REFS.sub(" ", text or "")
    return sorted({int(m.group(1)) for m in _REF.finditer(text)} - {issue})


def _issue_md(paths, steps):
    for sid in sorted(steps):
        for n in reversed(steps[sid]):
            t = _text(paths, os.path.join(paths.in_dir(sid, n), codes.InFile.ISSUE.value))
            if t:
                return t
    return None


def issue_info(paths, state):
    """What the collectors and the decay rules keep of an Issue in sync.json."""
    gh = state.get("github") or {}
    return {"key": f"{state.get('last_head')}@{state.get('updated_at')}", "head": state.get("last_head"),
            "branch": state.get("branch"), "base_sha": state.get("base_sha"), "pr": gh.get("pr_number"),
            "ended_at": state.get("updated_at"), "specs": f"{SPECS_PREFIX}{paths.issue}"}


def issue_items(paths, state=None):
    """(items, edges, info) of one Issue's records folder — see the module docstring. `state`: state.json (read when
    not given; None → nothing)."""
    if state is None:
        try:
            state = store.load_state(paths)
        except Exception:  # noqa: BLE001 — an unreadable state: nothing to collect
            state = None
    if not state:
        return [], [], None
    issue, at = paths.issue, state.get("updated_at")
    steps = _steps(paths)
    roles = _role_steps(paths, steps)
    changed = _changed_files(paths, steps)
    items = _decisions(paths, issue, set(changed))
    items += _discoveries(paths, issue, steps, roles, at, state.get("followups") or ())
    items += _findings(paths, issue, steps, roles, at)
    items += _notes(paths, issue, steps, at)
    fitems, edges = _followups(paths, issue, state, steps, at)
    items += fitems
    node = f"issue:{issue}"
    for it in items:
        edges.append(K.edge("from_issue", it["id"], node, at))
        for a in it["anchors"]:
            edges.append(K.edge("about", it["id"], f"file:{a['path']}", at))
    if len(changed) <= TOUCHED_MAX:                    # a mass change (a reformat, vendored files) says nothing
        edges += [K.edge("touched", node, f"file:{p}", at) for p in changed]
    pr = (state.get("github") or {}).get("pr_number")
    if isinstance(pr, int) and pr >= 1:
        edges.append(K.edge("pr_of", f"pr:{pr}", node, at))
    edges += [K.edge("refers", node, f"issue:{m}", at) for m in refs(_issue_md(paths, steps), issue)]
    return _unique(items), _unique_edges(edges), issue_info(paths, state)


def specs_items(issue, analysis=None, issue_md=None, at=None, stage=3):
    """(items, edges) of an Issue's analysis.md: one `ac` item per AC (acparse.parse_analysis, else every `- AC #n:`
    line — a document of the SDD era) and the `refers` edges of analysis.md and issue.md."""
    items, edges = [], []
    acs = {}
    if analysis:
        try:
            parsed = acparse.parse_analysis(analysis, stage=stage)
            acs = {n: parsed["ac_text"][n] for n in parsed["acs"]}
        except (acparse.AcError, ValueError, KeyError):
            acs = {}
            for m in _AC_LINE.finditer(analysis):
                acs.setdefault(int(m.group(1)), m.group(2).strip())
    ref = f"{SPECS_PREFIX}{issue}/analysis.md#acceptance-criteria"
    for n in sorted(acs):
        it = _item("ac", f"AC #{n}: {acs[n]}", issue=issue, stype="specs", ref=ref, at=at,
                   anchors=[{"path": f"{SPECS_PREFIX}{issue}/analysis.md"}], trust="engine", detail=f"AC #{n}")
        if it:
            items.append(it)
    node = f"issue:{issue}"
    for it in items:
        edges.append(K.edge("from_issue", it["id"], node, at))
    for m in sorted(set(refs(analysis, issue)) | set(refs(issue_md, issue))):
        edges.append(K.edge("refers", node, f"issue:{m}", at))
    return _unique(items), _unique_edges(edges)


def _sections(text):
    """[(heading, body)] of the `## ` sections (fenced code is body; the text before the first heading is left out)."""
    out, cur, buf, fence = [], None, [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        if not fence and line.startswith("## "):
            if cur is not None:
                out.append((cur, "\n".join(buf).strip()))
            cur, buf = line[3:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, "\n".join(buf).strip()))
    return out


def _paths_in(text):
    """Repository paths a ⑥ text names in backticks (no glob, no absolute path), in text order."""
    out = []
    for m in _BACKTICK.finditer(text or ""):
        p = m.group(1).rstrip(".,;:)")
        if "*" in p or ("/" not in p and "." not in p) or p.startswith(("/", "~", "http")):
            continue
        a = _anchor(p)
        if a:
            out.append(a)
    return out


def fact_items(files, at=None):
    """(items, edges) of the curated knowledge ⑥: `files` {repository path: text} of `<knowledge dir>/index.md` and
    `facts/*.md` — one item per `## ` section of a facts file, one per index.md list line. 1.4.1: a section's
    `- **Applies**:` line becomes the item's `applies` (knowledge.parse_applies)."""
    items = []
    for rel in sorted(files):
        text = files[rel] or ""
        if os.path.basename(rel) == "index.md":
            for line in text.split("\n"):
                m = _INDEX_LINE.match(line.strip())
                if not m:
                    continue
                what = m.group("what") or m.group("keys")
                it = _item("fact", f"{what} ({m.group('keys')})", title=what, issue=None, stype="knowledge-md",
                           ref=f"{rel}#{m.group('target')}", at=at, anchors=_paths_in(m.group("keys")),
                           trust="curated", state="live")
                if it:
                    items.append(it)
            continue
        for heading, body in _sections(text):
            if not body:
                continue
            applies = K.parse_applies(clean(body))[0]          # 1.4.1: None — the item of before
            it = _item("fact", body, title=heading, issue=None, stype="knowledge-md", ref=f"{rel}#{heading}"[:400],
                       at=at, anchors=_paths_in(heading + "\n" + body), trust="curated", state="live",
                       **({"applies": applies} if applies else {}))
            if it:
                items.append(it)
    edges = [K.edge("about", it["id"], f"file:{a['path']}", at) for it in _unique(items) for a in it["anchors"]]
    return _unique(items), _unique_edges(edges)


def _unique(items):
    out, seen = [], set()
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    return out


def _unique_edges(edges):
    out, seen = [], set()
    for e in edges:
        if K.edge_key(e) not in seen:
            seen.add(K.edge_key(e))
            out.append(e)
    return out


# --- the repository (read-only git) ------------------------------------------------------------------------------------

SPECS_DIR = "docs/specs"
ANALYSIS = "analysis.md"


def _git(checkout, *args):
    return gitops.read_only(checkout, list(args))


def repo_blobs(checkout, ref, prefix):
    """{path: blob} of the regular files below `prefix` at `ref` (git ls-tree; {} when the folder is not there)."""
    try:
        raw = _git(checkout, "ls-tree", "-r", "-z", "--full-tree", ref, "--", prefix)
    except gitops.GitError:
        return {}
    out = {}
    for rec in raw.decode("utf-8", errors="surrogateescape").split("\0"):
        meta, sep, path = rec.partition("\t")
        parts = meta.split()
        if sep and len(parts) == 3 and parts[1] == "blob" and parts[0] in ("100644", "100755"):
            out[path] = parts[2]
    return out


def repo_text(checkout, blob, max_bytes=2 * 1024 * 1024):
    """A blob's text (None when it cannot be read or is larger than `max_bytes`)."""
    try:
        size = int(_git(checkout, "cat-file", "-s", blob).decode().strip())
        if size > max_bytes:
            return None
        return _git(checkout, "cat-file", "blob", blob).decode("utf-8", errors="replace")
    except (gitops.GitError, ValueError):
        return None


def resolve_ref(checkout, ref=None):
    """The commit `ref` names in the checkout (default HEAD)."""
    return _git(checkout, "rev-parse", "--verify", "--quiet", (ref or "HEAD") + "^{commit}").decode().strip()


# --- ingest ------------------------------------------------------------------------------------------------------------

def record_issues(engine_home, repo):
    """The Issue numbers with a records folder (no link, not a rolled-back copy), sorted."""
    d = pathsmod.repo_records(engine_home, repo)
    try:
        names = os.listdir(d)
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sorted(int(n) for n in names if n.isdigit() and n == str(int(n)) and int(n) >= 1
                  and os.path.isdir(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n)))


def _issue_md_of(paths):
    return _issue_md(paths, _steps(paths))


def ingest_issue(engine_home, repo, issue, *, sync=None, force=False, analysis=None):
    """Collect one Issue's records (and `analysis`, its analysis.md text when the caller has it) into the store. A key
    the sync file already holds is not collected again (unless `force`). Returns {issue, added, seen, unchanged, edges,
    skipped} — the caller writes `sync` (the lock is taken by knowledge.record)."""
    paths = pathsmod.EnginePaths(engine_home, repo, issue)
    items, edges, info = issue_items(paths)
    row = {"issue": issue, "added": 0, "seen": 0, "unchanged": 0, "edges": 0, "skipped": None}
    if info is None:
        row["skipped"] = "no state.json"
        return row
    have = (sync or {}).get("issues", {}).get(str(issue)) or {}
    if not force and have.get("key") == info["key"] and analysis is None:
        row["skipped"] = "already collected"
        return row
    if analysis is not None:
        si, se = specs_items(issue, analysis, _issue_md_of(paths), at=info["ended_at"])
        items, edges = items + si, edges + se
    got = K.record(engine_home, repo, items, edges)
    row.update({k: got[k] for k in ("added", "seen", "unchanged", "edges")})
    if sync is not None:
        sync.setdefault("issues", {})[str(issue)] = dict(have, **info)
    return row


def ingest(engine_home, repo, *, checkout=None, ref=None, backfill=False, issues=None):
    """`engine.py knowledge ingest`: every records Issue not collected yet (all with `backfill`); with a checkout, the
    curated knowledge ⑥ at `ref` (again when a blob changed — a section gone is `stale`, reason fact-removed) and, with
    `backfill`, every docs/specs/<N>/analysis.md at `ref` (decision K-10: the SDD-era folders too — ACs only).
    Returns {issues: [rows], facts: {...} | None, specs: {...} | None, ref}."""
    sync = K.read_sync(engine_home, repo)
    numbers = issues if issues is not None else record_issues(engine_home, repo)
    out = {"issues": [], "facts": None, "specs": None, "ref": None}
    specs = {}
    if checkout:
        sha = resolve_ref(checkout, ref)
        out["ref"] = sha
        specs = repo_blobs(checkout, sha, SPECS_DIR) if backfill else {}
        out["facts"] = _ingest_facts(engine_home, repo, checkout, sha, sync)
    analysis_of = {}
    for path, blob in specs.items():
        parts = path.split("/")
        if len(parts) == 4 and parts[3] == ANALYSIS and parts[2].isdigit():
            analysis_of[int(parts[2])] = (path, blob)
    for n in numbers:
        text = None
        if n in analysis_of and (sync.get("specs") or {}).get(str(n)) != analysis_of[n][1]:
            text = repo_text(checkout, analysis_of[n][1])
        out["issues"].append(ingest_issue(engine_home, repo, n, sync=sync, force=backfill, analysis=text))
        if text is not None:
            sync.setdefault("specs", {})[str(n)] = analysis_of[n][1]
    if backfill and checkout:
        rows = []
        for n in sorted(set(analysis_of) - set(numbers)):          # SDD-era: no records, the ACs only
            path, blob = analysis_of[n]
            if (sync.get("specs") or {}).get(str(n)) == blob:
                continue
            si, se = specs_items(n, repo_text(checkout, blob))
            K.record(engine_home, repo, si, se)
            sync.setdefault("specs", {})[str(n)] = blob
            rows.append(n)
        out["specs"] = {"folders": len(analysis_of), "without_records": rows}
    with K.locked(engine_home, repo):
        K.write_sync(engine_home, repo, dict(sync, base_sha=out["ref"] or sync.get("base_sha")))
    return out


def _ingest_facts(engine_home, repo, checkout, sha, sync):
    blobs = repo_blobs(checkout, sha, defaults.KNOWLEDGE_DIR)
    blobs = {p: b for p, b in blobs.items() if p.endswith(".md")}
    same = blobs == (sync.get("facts") or {})
    if same and sync.get("facts_format") == K.FACTS_FORMAT:
        return {"files": len(blobs), "changed": False, "added": 0, "stale": 0}
    texts = {p: repo_text(checkout, b) or "" for p, b in blobs.items()}
    items, edges = fact_items(texts)
    got = K.record(engine_home, repo, items, edges)
    if same:                     # 1.4.1: the same files read once more for their Applies lines — nothing else
        sync["facts_format"] = K.FACTS_FORMAT
        return {"files": len(blobs), "changed": False, "added": got["added"], "stale": 0}
    keep = {it["id"] for it in items}
    st = K.load(engine_home, repo)
    gone = [{"ev": "state", "id": i, "state": "stale", "reason": "fact-removed", "at": K.now_ts()}
            for i, it in st.items.items() if it["kind"] == "fact" and i not in keep and it["state"] == "live"]
    K.events(engine_home, repo, gone)
    sync["facts"], sync["facts_format"] = blobs, K.FACTS_FORMAT
    return {"files": len(blobs), "changed": True, "added": got["added"], "stale": len(gone)}


# --- the queries -------------------------------------------------------------------------------------------------------

HOOK_MAX, KEYWORDS_MAX, KEYWORD_MAX = 80, 8, 40
_SENTENCE = re.compile(r"(?<=[.!?。])\s|(?<=다\.)\s")


def issue_query(engine_home, repo, issue):
    """The query text of an Issue (the brief's and `search --issue`'s): its newest in/issue.md (title and body) and the
    ACs the store holds of it."""
    paths = pathsmod.EnginePaths(engine_home, repo, issue)
    parts = [_issue_md_of(paths) or ""]
    st = K.load(engine_home, repo)
    parts += [it["text"] for it in st.items.values() if it["kind"] == "ac" and it["issue"] == issue]
    return "\n".join(p for p in parts if p)


def index_of(store):
    return knowsearch.Index(store.items, store.edges, store.cochange())


def hook(item):
    """The deterministic hook of an item (L1's fallback): its first sentence, cut at HOOK_MAX characters."""
    first = _SENTENCE.split(item.get("text") or "", 1)[0].strip()
    return first if len(first) <= HOOK_MAX else first[:HOOK_MAX - 1].rstrip() + "…"


def needs_hook(store):
    """`knowledge items --needs-hook`: the live / pending / changed items no local model annotated yet, oldest first."""
    out = []
    for it in store.items.values():
        if it["state"] in ("live", "pending", "changed") and "hook" not in (it.get("annotations") or {}):
            out.append({"id": it["id"], "kind": it["kind"], "title": it["title"], "text": it["text"],
                        "anchors": it["anchors"], "issue": it["issue"], "hook": hook(it)})
    return out


def check_annotation(item, field, value):
    """L1's output check, held here too: a hook of at most HOOK_MAX characters (one line); keywords at most
    KEYWORDS_MAX, each in the item's title, text or an anchor path piece (case-insensitive). ValueError says why."""
    if field == "hook":
        if not isinstance(value, str) or not value.strip() or len(value) > HOOK_MAX or "\n" in value:
            raise ValueError(f"a hook is one line of 1–{HOOK_MAX} characters")
        return value.strip()
    if field == "keywords":
        if not isinstance(value, list) or not value or len(value) > KEYWORDS_MAX:
            raise ValueError(f"1–{KEYWORDS_MAX} keywords")
        hay = " ".join([item["title"], item["text"]] + [a["path"] for a in item["anchors"]]).lower()
        for k in value:
            if not isinstance(k, str) or not k.strip() or len(k) > KEYWORD_MAX or k.lower() not in hay:
                raise ValueError(f"keyword {k!r} is not in the item's text or paths")
        return [k.strip() for k in value]
    raise ValueError(f"unknown field {field!r} (hook, keywords)")


def stats(store):
    """`knowledge stats`: items by kind, state and trust, uses, conflict candidates (one anchor, items of more than one
    trust), the store's problems."""
    by = {"kind": {}, "state": {}, "trust": {}}
    given = cited = 0
    trusts = {}
    for it in store.items.values():
        for k in by:
            by[k][it[k]] = by[k].get(it[k], 0) + 1
        given += it["uses"]["given"]
        cited += it["uses"]["cited"]
        if it["state"] not in ("tombstoned", "superseded", "resolved", "stale"):
            for a in it["anchors"]:
                trusts.setdefault(a["path"], set()).add(it["trust"])
    unused = sum(1 for it in store.items.values()
                 if it["uses"]["given"] >= knowsearch.UNUSED_GIVEN and not it["uses"]["cited"])
    return {"items": len(store.items), "edges": len(store.edges), "cochange_pairs": len(store.cochange()),
            "by_kind": dict(sorted(by["kind"].items())), "by_state": dict(sorted(by["state"].items())),
            "by_trust": dict(sorted(by["trust"].items())), "uses": {"given": given, "cited": cited, "unused": unused},
            "conflict_candidates": sum(1 for t in trusts.values() if len(t) > 1), "problems": store.problems}


# --- given / used per item (1.4.1 know ②) ---------------------------------------------------------------------------------

USAGE_FORMAT = 1


def usage(store, *, min_given=K.UNUSED_MIN_GIVEN, unused_only=False):
    """`engine.py knowledge usage` (reads only): {format, min_given, counted, items: [{id, kind, trust, state, title,
    given, cited, used, since_used, last_given, last_used, candidate}]} — the items given at least once, the
    candidates first (most givings since used), then by given; `counted` = how many have their uses counted with
    features.knowledge-usage (`used` null: an item counted before it)."""
    rows = []
    for i, it in store.items.items():
        u = it.get("uses") or {}
        if not u.get("given"):
            continue
        cand = K.unused(it, min_given)
        if unused_only and not cand:
            continue
        rows.append({"id": i, "kind": it["kind"], "trust": it["trust"], "state": it["state"], "title": it["title"],
                     "given": u.get("given", 0), "cited": u.get("cited", 0), "used": u.get("used"),
                     "since_used": u.get("since_used"), "last_given": u.get("last_given"),
                     "last_used": u.get("last_used"), "candidate": cand})
    rows.sort(key=lambda r: (not r["candidate"], -(r["since_used"] or 0) if r["candidate"] else 0, -r["given"], r["id"]))
    return {"format": USAGE_FORMAT, "min_given": min_given,
            "counted": sum(1 for it in store.items.values() if "used" in (it.get("uses") or {})), "items": rows}


def usage_text(res):
    out = [f"knowledge usage: {len(res['items'])} item(s) given · {res['counted']} counted with knowledge-usage · "
           f"candidate = given {res['min_given']}+ times since last used"]
    for r in res["items"]:
        used = "—" if r["used"] is None else f"{r['used']} (last #{r['last_used']})" if r["last_used"] else str(r["used"])
        out.append(f"{'*' if r['candidate'] else ' '} {r['id']} [{r['kind']}·{r['trust']}·{r['state']}] given "
                   f"{r['given']} · opened {r['cited']} · used {used}"
                   + (f" · {r['since_used']} since" if r["since_used"] is not None else "") + f" — {r['title']}")
    return "\n".join(out) + "\n"


# --- engine.py knowledge … ---------------------------------------------------------------------------------------------

EXIT_OK, EXIT_USAGE, EXIT_REFUSED = 0, 2, 4


class Refused(Exception):
    """The command cannot run (no records of the repository, no store, an unknown item)."""


def add_parsers(sub, repo_type, issue_type, parser_class):
    """engine.py knowledge … (cli registers; the parsing stays with the command)."""
    import argparse
    kn = sub.add_parser("knowledge", help="1.3.0 K1: the agent knowledge of a repository (local, from the engine "
                                          "records; exit 0, 2 bad arguments, 4 refused)").add_subparsers(
        dest="action", required=True, parser_class=parser_class)

    def common(x, json_flag=True):
        x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
        x.add_argument("--home", help=argparse.SUPPRESS)                    # instead of GLD_ENGINE_HOME (tests)
        if json_flag:
            x.add_argument("--json", action="store_true", help="JSON instead of text")
        return x
    x = common(kn.add_parser("ingest", allow_abbrev=False,
                             help="collect the Issues not collected yet (records), and with --checkout the curated "
                                  "knowledge; --backfill: every Issue again and every docs/specs analysis"))
    x.add_argument("--checkout", help="the repository's main checkout (read with git, never written)")
    x.add_argument("--ref", help="the commit to read docs/specs and the knowledge folder at (default HEAD)")
    x.add_argument("--backfill", action="store_true", help="every records Issue and docs/specs/<N>/analysis.md")
    x = common(kn.add_parser("sync", allow_abbrev=False,
                             help="the decay rules against the base line: merged Issues live, gone anchors stale, "
                                  "later decisions supersede, merged follow-ups resolve; ⑥ again when it changed"))
    x.add_argument("--checkout", required=True, help="the repository's main checkout (read with git, never written)")
    x.add_argument("--ref", help="the base line (default origin/HEAD, origin/main, origin/master, main, master, HEAD)")
    common(kn.add_parser("eval", allow_abbrev=False,
                         help="M0, no model: each Issue searched in the store as of its start, against the files it "
                              "changed and the other Issues' specs it read (recall, specs hit, determinism)"))
    x = common(kn.add_parser("compact", allow_abbrev=False,
                             help=f"rewrite items.jsonl as one line per item when above {K.COMPACT_BYTES // 2**20} MB"))
    x.add_argument("--force", action="store_true", help="whatever its size")
    x = common(kn.add_parser("search", allow_abbrev=False, help="the items for a query, best first, in a token budget"))
    q = x.add_mutually_exclusive_group(required=True)
    q.add_argument("--query", help="the query words")
    q.add_argument("--issue", type=issue_type, help="the query of an Issue (its issue.md and ACs); its own items "
                                                     "are left out (dup-current-issue)")
    x.add_argument("--paths", nargs="+", default=[], help="repository paths: weigh by place, start of the 1-hop")
    x.add_argument("--budget-tokens", type=int, default=knowsearch.DEFAULT_BUDGET, help="default 1200")
    x.add_argument("--kinds", nargs="+", choices=K.KINDS, default=[])
    x.add_argument("--trust", nargs="+", choices=K.TRUSTS, default=[])
    x.add_argument("--hops", type=int, choices=(0, 1), default=1)
    x.add_argument("--include-stale", action="store_true")
    x = common(kn.add_parser("show", allow_abbrev=False, help="one item with its events' result and its edges"))
    x.add_argument("id")
    common(kn.add_parser("stats", allow_abbrev=False, help="items by kind, state and trust; uses; conflict "
                                                           "candidates"))
    x = common(kn.add_parser("usage", allow_abbrev=False,
                             help="1.4.1: per item, how often it was given, opened and named as used "
                                  "(features.knowledge-usage); --unused: the long-unused ones (cleanup candidates)"))
    x.add_argument("--unused", action="store_true", help="only the cleanup candidates")
    x.add_argument("--min-given", type=int, default=K.UNUSED_MIN_GIVEN,
                   help=f"a candidate was given this many times since it was last used (default {K.UNUSED_MIN_GIVEN})")
    x = common(kn.add_parser("forget", allow_abbrev=False, help="tombstone an item (its events stay; never searched)"),
               json_flag=False)
    x.add_argument("id")
    x.add_argument("--reason", required=True)
    x.add_argument("--by", default="human")
    x = common(kn.add_parser("items", allow_abbrev=False, help="items for a local model (L1): --needs-hook"))
    x.add_argument("--needs-hook", action="store_true", required=True,
                   help="the items with no hook yet, each with the deterministic one")
    x = common(kn.add_parser("annotate", allow_abbrev=False,
                             help="keep a local model's hook / keywords on an item (provenance llm; shown, never "
                                  "scored)"), json_flag=False)
    x.add_argument("id")
    a = x.add_mutually_exclusive_group(required=True)
    a.add_argument("--hook", help=f"one line, at most {HOOK_MAX} characters")
    a.add_argument("--keywords", nargs="+", help=f"at most {KEYWORDS_MAX}, each in the item's text or paths")
    x.add_argument("--by", required=True, help="the model id")
    x = common(kn.add_parser("applies-mine", allow_abbrev=False,
                             help="1.5.0 sw2: Applies candidates for the ⑥ facts sections from the recorded retries "
                                  "whose failure names a section's paths (read only, deterministic)"))
    x.add_argument("--checkout", required=True, help="the repository's main checkout (read with git, never written)")
    x.add_argument("--ref", help="the commit the facts are read at (default HEAD)")
    x.add_argument("--replay-match", action="store_true",
                   help="also count the recorded retries the sections' Applies lines would match (an Issue's own "
                        "evidence left out) — after an Applies PR is merged")
    return sub


def home_of(args, environ):
    if getattr(args, "home", None):
        env = dict(environ)
        env[pathsmod.ENV_ENGINE_HOME] = args.home
        return pathsmod.engine_home(env)
    return pathsmod.engine_home(environ)


def _need_records(home, repo):
    if not os.path.isdir(pathsmod.repo_records(home, repo)) or os.path.islink(pathsmod.repo_records(home, repo)):
        raise Refused(f"no engine records of {repo} here")


def _need_store(home, repo):
    _need_records(home, repo)
    if not K.exists(home, repo):
        raise Refused(f"no knowledge of {repo} yet (engine.py knowledge ingest --repo {repo} --backfill)")
    return K.load(home, repo)


def _item_of(st, item_id):
    it = st.items.get(item_id)
    if it is None:
        raise Refused(f"no item {item_id}")
    return it


def search_text(res):
    lines = [f"budget {res['budget']} · used {res['used_tokens']} · candidates {res['candidates_seen']} · "
             f"omitted {len(res['omitted']) + res['omitted_more']}"]
    for it in res["items"]:
        where = ", ".join(knowsearch._anchor_text(a) for a in it["anchors"][:3]) or "-"
        lines.append(f"{it['id']}  {it['score']:.3f}  [{it['kind']}·{it['trust']}·{it['state']}]  {it['title']}  "
                     f"({where}" + (f" · #{it['issue']}" if it["issue"] else "") + ")")
    for o in res["omitted"]:
        lines.append(f"  omitted {o['reason']}: {o['id']} {o['title']}")
    return "\n".join(lines) + "\n"


def run_cli(args, environ, out):
    """engine.py knowledge …: exit 0, or 4 refused (`refused: …`)."""
    try:
        home = home_of(args, environ)
        repo = args.repo
        if args.action == "ingest":
            _need_records(home, repo)
            if args.backfill and not args.checkout:
                raise Refused("--backfill reads docs/specs and the knowledge folder: give --checkout")
            if args.checkout and not os.path.isdir(args.checkout):
                raise Refused(f"no checkout at {args.checkout}")
            res = ingest(home, repo, checkout=os.path.abspath(args.checkout) if args.checkout else None, ref=args.ref,
                         backfill=args.backfill)
            if args.json:
                out.write(json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
            else:
                done = [r for r in res["issues"] if not r["skipped"]]
                out.write(f"knowledge ingest {repo}: {len(done)} Issue(s) collected, "
                          f"{sum(r['added'] for r in done)} item(s) added, {sum(r['seen'] for r in done)} seen again"
                          + (f"; facts {res['facts']}" if res["facts"] else "")
                          + (f"; specs {res['specs']}" if res["specs"] else "") + "\n")
            return EXIT_OK
        if args.action == "applies-mine":                                     # 1.5.0 sw2: read only
            _need_records(home, repo)
            if not os.path.isdir(args.checkout):
                raise Refused(f"no checkout at {args.checkout}")
            mined = applies_mine(home, repo, os.path.abspath(args.checkout), ref=args.ref)
            match = replay_match(mined, home, repo) if args.replay_match else None
            out.write(json.dumps(dict(mined, replay_match=match), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
                      if args.json else mine_markdown(mined, match))
            return EXIT_OK
        st = _need_store(home, repo)
        if args.action in ("sync", "compact"):
            if args.action == "sync":
                if not os.path.isdir(args.checkout):
                    raise Refused(f"no checkout at {args.checkout}")
                res = sync(home, repo, os.path.abspath(args.checkout), ref=args.ref)
            else:
                res = K.compact(home, repo, force=args.force)
            out.write(json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True) + "\n" if args.json else
                      "".join(f"{k}: {v}\n" for k, v in sorted(res.items())))
        elif args.action == "eval":
            res = evaluate_repo(home, repo)
            out.write(json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True) + "\n" if args.json else
                      f"M0 {repo}: file recall {res['file_recall']} (≥ {M0_RECALL}) · specs hit {res['specs_hit']} "
                      f"(≥ {M0_SPECS}, {res['specs_reads']} reads) · deterministic {res['deterministic']} · "
                      f"{len(res['issues'])} Issues\n")
        elif args.action == "search":
            if args.budget_tokens < 0:
                raise Refused("--budget-tokens must be 0 or more")
            query = args.query if args.query is not None else issue_query(home, repo, args.issue)
            res = index_of(st).search(query, paths=args.paths, budget=args.budget_tokens, kinds=args.kinds,
                                      trust=args.trust, hops=args.hops, include_stale=args.include_stale,
                                      current_issue=args.issue)
            out.write(json.dumps(res, ensure_ascii=False, indent=1) + "\n" if args.json else search_text(res))
        elif args.action == "show":
            it = _item_of(st, args.id)
            edges = [e for e in st.edges if args.id in (e["from"], e["to"])]
            doc = {"item": it, "edges": edges}
            if args.json:
                out.write(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
            else:
                out.write(f"{it['id']} [{it['kind']}·{it['trust']}·{it['state']}] {it['title']}\n{it['text']}\n"
                          + "".join(f"  {a['path']}{':' + a['lines'] if a.get('lines') else ''}\n"
                                    for a in it["anchors"])
                          + f"  source {it['source']['type']} {it['source']['ref']}\n"
                          + "".join(f"  {e['type']} {e['from']} -> {e['to']}\n" for e in edges))
        elif args.action == "stats":
            s = stats(st)
            out.write(json.dumps(s, ensure_ascii=False, indent=1, sort_keys=True) + "\n" if args.json else
                      "".join(f"{k}: {v}\n" for k, v in s.items()))
        elif args.action == "usage":
            if args.min_given < 1:
                raise Refused("--min-given must be 1 or more")
            res = usage(st, min_given=args.min_given, unused_only=args.unused)
            out.write(json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True) + "\n" if args.json else
                      usage_text(res))
        elif args.action == "forget":
            _item_of(st, args.id)
            K.events(home, repo, [{"ev": "forget", "id": args.id, "reason": args.reason[:200], "by": args.by[:100],
                                   "at": K.now_ts()}])
            out.write(f"forgot {args.id}\n")
        elif args.action == "items":
            rows = needs_hook(st)
            out.write(json.dumps(rows, ensure_ascii=False, indent=1) + "\n" if args.json else
                      "".join(f"{r['id']} {r['hook']}\n" for r in rows))
        elif args.action == "annotate":
            it = _item_of(st, args.id)
            field = "hook" if args.hook is not None else "keywords"
            value = check_annotation(it, field, args.hook if args.hook is not None else args.keywords)
            K.events(home, repo, [{"ev": "annotate", "id": args.id, "field": field, "value": value,
                                   "by": args.by[:100], "at": K.now_ts()}])
            out.write(f"annotated {args.id} {field}\n")
        else:
            raise Refused(f"unknown knowledge action {args.action!r}")
    except (Refused, K.KnowledgeError, fsafe.UnsafePath, gitops.GitError, ValueError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    return EXIT_OK


# --- decay: "기억과 소멸" (design §4) ----------------------------------------------------------------------------------

UNMERGED_DAYS = 60
SUPERSEDE_JACCARD = 0.5
RENAME_LOOKUPS_MAX = 200
_LIVE = ("live", "pending", "changed")


def _epoch(ts):
    import calendar
    import time as _t
    try:
        return calendar.timegm(_t.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def base_ref(checkout, ref=None):
    """The base line's commit: `ref`, else the first of origin/HEAD, origin/main, origin/master, main, master, HEAD."""
    for r in ([ref] if ref else ["origin/HEAD", "origin/main", "origin/master", "main", "master", "HEAD"]):
        try:
            return resolve_ref(checkout, r)
        except gitops.GitError:
            continue
    raise gitops.GitError(f"no base commit ({ref or 'origin/HEAD … HEAD'})", [], 1, "")


def _tree(checkout, base):
    """{path: blob} of every regular file at `base`."""
    return repo_blobs(checkout, base, ".")


def _is_ancestor(checkout, head, base):
    """True / False, or None when `head` is not known here."""
    if not (isinstance(head, str) and re.match(r"\A[0-9a-f]{40}([0-9a-f]{24})?\Z", head)):
        return None
    try:
        _git(checkout, "merge-base", "--is-ancestor", head, base)
        return True
    except gitops.GitError as e:
        return False if getattr(e, "returncode", None) == 1 else None


def _renamed(checkout, base, path):
    """Where `path` went when the base line renamed it, or None: the newest commit that took the path away, compared
    with its first parent with rename detection (-M) — a path filter would hide the new name from git."""
    try:
        commit = _git(checkout, "log", "-1", "--format=%H", "--diff-filter=D", base, "--", path).decode().strip()
        if not commit:
            return None
        raw = _git(checkout, "diff", "-M", "--name-status", f"{commit}^", commit)
    except gitops.GitError:
        return None
    for line in raw.decode("utf-8", errors="replace").split("\n"):
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R") and parts[1] == path:
            return parts[2]
    return None


def git_facts(checkout, base, store, sync):
    """What the decay rules need from the repository, read once: {tree, merged {issue: bool}, renamed {path: new}}.
    An Issue is merged when its last head is an ancestor of the base, or (a squash merge, an SDD-era Issue) its
    docs/specs/<N>/ folder is in the base tree."""
    tree = _tree(checkout, base)
    specs = {int(p.split("/")[2]) for p in tree if p.startswith(SPECS_PREFIX) and p.count("/") >= 3
             and p.split("/")[2].isdigit()}
    issues = {it["issue"] for it in store.items.values() if it["issue"]}
    issues |= {int(k) for k in (sync.get("issues") or {})}
    for it in store.items.values():
        f = _followup_of(it)
        if f:
            issues.add(f)
    merged = {}
    for n in sorted(issues):
        info = (sync.get("issues") or {}).get(str(n)) or {}
        if n in specs or info.get("merged") is True:            # merged stays merged: no git call again
            merged[n] = True
            continue
        merged[n] = bool(_is_ancestor(checkout, info.get("head"), base))
    renamed, looked = {}, 0
    for it in store.items.values():
        if it["state"] not in _LIVE:
            continue
        for a in it["anchors"]:
            p = a["path"]
            if p in tree or p in renamed or looked >= RENAME_LOOKUPS_MAX:
                continue
            looked += 1
            renamed[p] = _renamed(checkout, base, p)
    return {"tree": tree, "merged": merged, "renamed": renamed}


def _followup_of(item):
    m = re.search(r"followup#([1-9][0-9]*)", item.get("detail") or "")
    return int(m.group(1)) if item["kind"] == "discovery" and m else None


def _jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a and b else 0.0


def decay(store, sync, facts, now):
    """(state events, edges, report) of the decay rules over the folded store — pure: `facts` is git_facts' answer,
    `now` epoch seconds. A curated (⑥) item is never superseded, resolved or made stale here (rule 2 lists it only)."""
    at = K.now_ts(now)
    tree, merged, renamed = facts["tree"], facts["merged"], facts["renamed"]
    issues = sync.get("issues") or {}
    state = {i: (it["state"], it.get("state_reason")) for i, it in store.items.items()}
    edges, report = [], {"merged": [], "unmerged": [], "anchor_gone": 0, "renamed": 0, "changed": 0,
                         "superseded": 0, "overturned": 0, "resolved": 0, "curated_anchor_gone": []}

    def put(i, st, why):
        if state[i][0] in ("tombstoned",) or state[i] == (st, why):
            return False
        state[i] = (st, why)
        return True

    # rule 1 — not merged weighs less: pending until the base has it; 60 days unmerged → stale
    for n in sorted({it["issue"] for it in store.items.values() if it["issue"]}):
        if merged.get(n):
            report["merged"].append(n)
        ended = _epoch((issues.get(str(n)) or {}).get("ended_at"))
        old = not merged.get(n) and ended is not None and now - ended > UNMERGED_DAYS * 86400
        if old:
            report["unmerged"].append(n)
        for i, it in store.items.items():
            if it["issue"] != n or it["trust"] == "curated":
                continue
            if merged.get(n) and state[i][0] == "pending":
                put(i, "live", "merged")
            elif old and state[i][0] == "pending":
                put(i, "stale", "unmerged")
    # rules 2 and 6 — the anchors at the base
    for i, it in store.items.items():
        if state[i][0] not in _LIVE or not it["anchors"]:
            continue
        here = [a for a in it["anchors"] if a["path"] in tree]
        moved = [a for a in it["anchors"] if a["path"] not in tree and renamed.get(a["path"]) in tree]
        if not here and not moved:
            if it["trust"] == "curated":
                report["curated_anchor_gone"].append(i)
            elif put(i, "stale", "anchor-gone"):
                report["anchor_gone"] += 1
            continue
        report["renamed"] += len(moved)
        if state[i][0] == "live" and any(a.get("blob") and tree.get(a["path"]) not in (None, a["blob"])
                                         for a in here):
            if put(i, "changed", "anchor-changed"):
                report["changed"] += 1
    # rule 3 — a later decision on the same situation and files takes an earlier one's place
    decisions = sorted((it for i, it in store.items.items() if it["kind"] == "decision" and it["trust"] != "curated"
                        and state[i][0] in _LIVE), key=lambda it: (it["seen"]["first"] or "", it["id"]))
    for k, old in enumerate(decisions):
        for new in reversed(decisions[k + 1:]):
            if (new["issue"] != old["issue"] and new.get("situation") == old.get("situation")
                    and (new["seen"]["first"] or "") > (old["seen"]["first"] or "")
                    and _jaccard([a["path"] for a in new["anchors"]], [a["path"] for a in old["anchors"]])
                    >= SUPERSEDE_JACCARD):
                if put(old["id"], "superseded", f"by {new['id']}"):
                    report["superseded"] += 1
                    edges.append(K.edge("supersedes", new["id"], old["id"], at))
                break
    # rule 5 — a human answer at the same stop of the same Issue overturns the leader's
    for it in decisions:
        if it.get("situation") != "human-answer" or "@" not in (it.get("detail") or ""):
            continue
        answer, stop = it["detail"].split("@", 1)
        for lead in decisions:
            if (lead["issue"] == it["issue"] and lead.get("situation") == stop
                    and (lead.get("detail") or "").split("@", 1)[0] != answer
                    and (lead["seen"]["first"] or "") < (it["seen"]["first"] or "")
                    and put(lead["id"], "superseded", f"overturned by {it['id']}")):
                report["overturned"] += 1
                edges.append(K.edge("supersedes", it["id"], lead["id"], at))
    # rule 4 — a discovery is resolved by its merged follow-up, or by a later merged change of its file with no
    # discovery there again
    touched = {}
    for e in store.edges:
        if e["type"] == "touched":
            touched.setdefault(e["to"][len("file:"):], set()).add(int(e["from"].split(":")[1]))
    for i, it in store.items.items():
        if it["kind"] != "discovery" or state[i][0] not in _LIVE:
            continue
        f = _followup_of(it)
        if f and merged.get(f):
            if put(i, "resolved", f"follow-up #{f} merged"):
                report["resolved"] += 1
                edges.append(K.edge("resolves", f"issue:{f}", i, at))
            continue
        mine = (issues.get(str(it["issue"])) or {}).get("ended_at") or it["seen"]["first"] or ""
        for a in it["anchors"]:
            later = sorted(m for m in touched.get(a["path"], ()) if m != it["issue"] and merged.get(m)
                           and ((issues.get(str(m)) or {}).get("ended_at") or "") > mine)
            again = any(o["kind"] == "discovery" and o["issue"] in later and o["id"] != i
                        and a["path"] in [b["path"] for b in o["anchors"]] for o in store.items.values())
            if later and not again:
                if put(i, "resolved", f"file changed by #{later[0]}"):
                    report["resolved"] += 1
                    edges.append(K.edge("resolves", f"issue:{later[0]}", i, at))
                break
    events = [{"ev": "state", "id": i, "state": st, "reason": why, "at": at}
              for i, (st, why) in state.items() if (st, why) != (store.items[i]["state"],
                                                                 store.items[i].get("state_reason"))]
    return events, edges, report


def sync(engine_home, repo, checkout, *, ref=None, now=None):
    """The engine-start sync (design §3.1): the base line's commit, then ⑥ again when a blob changed, the decay rules
    (merge, anchors, renames, supersede, overturn, resolve) and the compaction past COMPACT_BYTES. Reads git, writes
    only the store. Returns the report (with `base`)."""
    import time as _t
    now = _t.time() if now is None else now
    base = base_ref(checkout, ref)
    st0 = K.read_sync(engine_home, repo)
    facts_report = _ingest_facts(engine_home, repo, checkout, base, st0)
    store = K.load(engine_home, repo)
    facts = git_facts(checkout, base, store, st0)
    events, edges, report = decay(store, st0, facts, now)
    K.events(engine_home, repo, events)
    K.record(engine_home, repo, [], edges)
    for n, m in facts["merged"].items():
        if str(n) in (st0.get("issues") or {}):
            st0["issues"][str(n)]["merged"] = m
    with K.locked(engine_home, repo):
        K.write_sync(engine_home, repo, dict(st0, base_sha=base))
    report.update({"base": base, "facts": facts_report, "events": len(events),
                   "compact": K.compact(engine_home, repo)})
    return report


def paths_in_text(text):
    """Repository paths a document names (`dir/file.ext`, with or without backticks or a `:line`), in text order, once
    each — no absolute path, no `..`."""
    out, seen = [], set()
    for m in _PATHISH.finditer(text or ""):
        a = _anchor(m.group(1))
        if a and a["path"] not in seen:
            seen.add(a["path"])
            out.append(a["path"])
    return out


# --- what the sessions were given and opened (1.3.0 K1-8) ---------------------------------------------------------------

KNOWLEDGE_RECORD, LEADER_RECORD, STREAM = "knowledge.json", "knowledge-leader.json", "stream.jsonl"
TRIGGERS_RECORD = "knowledge-triggers.json"            # 1.4.1 know ①: driver.KNOWLEDGE_TRIGGERS_RECORD
READ_TOOLS = {"Read": ("file_path",), "Grep": ("path",), "Glob": ("path",)}
_SPECS_PATH = re.compile(r"\Adocs/specs/([1-9][0-9]*)(?:/|\Z)")


def stream_paths(paths, step, attempt, work_tree):
    """The repository paths a session read or searched (its stream's Read file_path, Grep / Glob path), relative to
    its work tree (a path outside it is left out), in order, once each."""
    from . import streamjson
    try:
        raw = fsafe.read_bytes(paths.attempt_file(step, attempt, STREAM), root=paths.engine_home,
                               max_bytes=store.MAX_RECORD_BYTES)
    except (FileNotFoundError, fsafe.UnsafePath, OSError):
        return []
    out, seen = [], set()
    roots = [r for r in {work_tree, os.path.realpath(work_tree) if work_tree else None} if r]
    for use in streamjson.tool_uses(list(streamjson.iter_events(raw.split(b"\n")))):
        for key in READ_TOOLS.get(use["name"], ()):
            p = use["input"].get(key)
            if not isinstance(p, str) or not p:
                continue
            if os.path.isabs(p):
                base = next((r for r in roots if p == r or p.startswith(r.rstrip("/") + "/")), None)
                if base is None:
                    continue
                p = os.path.relpath(p, base)
            p = os.path.normpath(p)
            if p.startswith("..") or p in seen:
                continue
            seen.add(p)
            out.append(p)
    return out


def issue_uses(paths, state):
    """(summary, uses) of one Issue's sessions that got in/knowledge.md (1.4.1: or knowledge at the end of
    in/failure-summary.md — knowledge-triggers.json, its items given too): summary {sessions, given_items, given_tokens,
    omitted, cited, missed} (the digest's `knowledge`), uses [(key `N/step/attempt`, given ids, cited ids)] — the
    store's `use` events. A leader call's record counts as given; a leader session's reads are not followed. 1.4.1:
    each use is (key, given, cited, named — the ids its knowledge-used log line names, None without one)."""
    wt = ((state or {}).get("git") or {}).get("work_tree")
    total = {"sessions": 0, "given_items": 0, "given_tokens": 0, "omitted": 0, "cited": 0, "missed": 0}
    uses = []
    recs = []
    for sid, ns in sorted(_steps(paths).items()):
        for n in ns:
            rec = _json(paths, paths.attempt_file(sid, n, KNOWLEDGE_RECORD))
            trig = _json(paths, paths.attempt_file(sid, n, TRIGGERS_RECORD))     # 1.4.1: the failure's knowledge
            if trig and isinstance(trig.get("items"), list):
                rec = dict(rec or {"items": [], "used_tokens": 0, "omitted": [], "omitted_more": 0})
                have = {it.get("id") for it in rec.get("items") or () if isinstance(it, dict)}
                rec["items"] = list(rec.get("items") or ()) + [it for it in trig["items"]
                                                               if isinstance(it, dict) and it.get("id") not in have]
            if rec:
                recs.append((f"{paths.issue}/{sid}/{n}", rec, stream_paths(paths, sid, n, wt)))
    lead = _json(paths, os.path.join(paths.issue_dir, LEADER_RECORD))
    if lead:
        recs.append((f"{paths.issue}/leader", lead, []))
    named = _named(paths)                            # 1.4.1 know ②: the log's knowledge-used lines
    for key, rec, read in recs:
        given = rec.get("items") or []
        ids = [it["id"] for it in given if isinstance(it, dict) and it.get("id")]
        hit = knowsearch.cited(given, read)
        from_issues = {it.get("issue") for it in given}
        missed = {m for m in (_SPECS_PATH.match(p) for p in read) if m}
        total["sessions"] += 1
        total["given_items"] += len(ids)
        total["given_tokens"] += int(rec.get("used_tokens") or 0)
        total["omitted"] += len(rec.get("omitted") or ()) + int(rec.get("omitted_more") or 0)
        total["cited"] += len(hit)
        total["missed"] += len({int(m.group(1)) for m in missed} - {paths.issue} - from_issues)
        uses.append((key, ids, hit, named.get(key)))
    return total, uses


def _named(paths):
    """{`N/step/attempt`: [ids]} of the Issue's knowledge-used log lines (1.4.1 know ②) — the given ids each session
    named; a session without a line is absent."""
    out = {}
    try:
        lines = list(store.read_log(paths))
    except Exception:  # noqa: BLE001 — a log that cannot be read counts nothing
        return out
    for line in lines:
        if line.get("event") == "knowledge-used" and line.get("step") and line.get("attempt"):
            ids = (line.get("data") or {}).get("ids")
            if isinstance(ids, list):
                out.setdefault(f"{paths.issue}/{line['step']}/{line['attempt']}", []).extend(
                    i for i in ids if isinstance(i, str))
    return out


def count_uses(engine_home, repo, uses, sync, *, usage=False):
    """The `use` events of the sessions not counted yet (sync.json `uses` keeps the keys). Returns how many. 1.4.1
    `usage` (features.knowledge-usage): each event also says whether the session named the item (`used`) and its
    Issue — off, the events of before."""
    done = set(sync.get("uses") or ())
    evs = []
    for key, given, hit, *rest in uses:
        if key in done:
            continue
        done.add(key)
        named = set((rest[0] if rest else None) or ())
        for i in given:
            ev = {"ev": "use", "id": i, "given": 1, "cited": 1 if i in hit else 0}
            if usage:
                ev.update(used=1 if i in named else 0, issue=int(key.split("/", 1)[0]))
            evs.append(ev)
    st = K.load(engine_home, repo)
    evs = [e for e in evs if e["id"] in st.items]
    K.events(engine_home, repo, evs)
    sync["uses"] = sorted(done)
    return len(evs)


# --- as of a moment: M0 and the replay variant (1.3.0 K1-10) -----------------------------------------------------------

M0_RECALL, M0_SPECS = 0.4, 0.6
"""The M0 pass marks (decision K-8): file recall at the budget, other Issues' specs read that the brief named."""


def as_of(store, cutoff, issue=None):
    """(items, edges) of the store as it could have been at `cutoff` (a ts) for Issue `issue`: the items first seen
    before it, of another Issue (no ⑥ item — its text has no time, a later evolve may have written it — and no item
    without an Issue), every one as live (a later decay is later knowledge), the edges of the Issues kept. Nothing of
    `issue` or after `cutoff` is in it."""
    items = {}
    for i, it in store.items.items():
        first = it["seen"]["first"] or ""
        if it["issue"] is None or it["issue"] == issue or it["state"] == "tombstoned" or not first or first >= cutoff:
            continue
        x = json.loads(json.dumps(it))
        x["state"], x["uses"] = "live", {"given": 0, "cited": 0}
        x["seen"]["issues"] = [n for n in x["seen"]["issues"] if n != issue]
        items[i] = x
    kept = {f"issue:{it['issue']}" for it in items.values()}
    edges = [e for e in store.edges if (e["type"] == "touched" and e["from"] in kept)
             or (e["type"] in ("from_issue", "about") and e["from"] in items)]
    return items, edges


def index_as_of(store, cutoff, issue=None):
    items, edges = as_of(store, cutoff, issue)
    return knowsearch.Index(items, edges, K.Store(items, edges, {}).cochange())


M0_BUDGETS = (1500, 1200)
"""The M0 budgets: the issue-text query (analyze's row) and the path query (the developer's row)."""


def evaluate(store, rows, budgets=M0_BUDGETS):
    """M0 (design §6, no model): for each Issue row {issue, started, query, paths, changed, read_specs} in time order,
    search the store as of its start (index_as_of) with the analyze query (its issue text) and the developer query
    (the paths its issue names), and compare with what it really changed and which other Issues' specs it read.
    Returns {issues: [...], file_recall, specs_hit, pass: {...}} — rounded, deterministic."""
    text_budget, path_budget = budgets
    out, recalls, hits, reads = [], [], 0, 0
    for r in sorted(rows, key=lambda r: (r["started"] or "", r["issue"])):
        ix = index_as_of(store, r["started"] or "", r["issue"])
        a = ix.search(r["query"], budget=text_budget, current_issue=r["issue"])
        d = ix.search("", paths=r["paths"], budget=path_budget, current_issue=r["issue"]) if r["paths"] \
            else {"items": []}
        given = a["items"] + d["items"]
        files = {an["path"] for it in given for an in it["anchors"]}
        changed = set(r["changed"])
        recall = round(len(files & changed) / len(changed), 4) if changed else None
        from_issues = {it["issue"] for it in given} | {int(p.split("/")[2]) for p in files
                                                         if _SPECS_PATH.match(p)}
        read = set(r["read_specs"]) - {r["issue"]}
        if recall is not None:
            recalls.append(recall)
        hits += len(read & from_issues)
        reads += len(read)
        out.append({"issue": r["issue"], "given": len(given), "file_recall": recall,
                    "specs_read": sorted(read), "specs_hit": sorted(read & from_issues)})
    rec = round(sum(recalls) / len(recalls), 4) if recalls else None
    spec = round(hits / reads, 4) if reads else None
    return {"issues": out, "file_recall": rec, "specs_hit": spec, "specs_reads": reads,
            "pass": {"file_recall": rec is not None and rec >= M0_RECALL,
                     "specs_hit": spec is not None and spec >= M0_SPECS}}


def eval_rows(records_home, repo):
    """The M0 rows of every records Issue of `repo` below `records_home` (read only)."""
    rows = []
    for n in record_issues(records_home, repo):
        paths = pathsmod.EnginePaths(records_home, repo, n)
        try:
            state = store.load_state(paths)
        except Exception:  # noqa: BLE001 — an unreadable state is no row
            state = None
        if not state:
            continue
        steps = _steps(paths)
        text = _issue_md_of(paths) or ""
        wt = (state.get("git") or {}).get("work_tree")
        read = set()
        for sid, ns in steps.items():
            for k in ns:
                for p in stream_paths(paths, sid, k, wt):
                    m = _SPECS_PATH.match(p)
                    if m:
                        read.add(int(m.group(1)))
        rows.append({"issue": n, "started": state.get("created_at"), "query": text,
                     "paths": paths_in_text(text)[:30], "changed": _changed_files(paths, steps),
                     "read_specs": sorted(read)})
    return rows


def evaluate_repo(engine_home, repo, records_home=None):
    """`engine.py knowledge eval`: M0 over the store of `engine_home` and the records of `records_home` (default the
    same home), run twice — `deterministic` is whether both give the same bytes."""
    st = K.load(engine_home, repo)
    rows = eval_rows(records_home or engine_home, repo)
    one = evaluate(st, rows)
    two = evaluate(K.load(engine_home, repo), eval_rows(records_home or engine_home, repo))
    one["deterministic"] = json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)
    one["pass"]["deterministic"] = one["deterministic"]
    return one


# --- 1.5.0 sw2: Applies candidates from the records (v150/4-switch-defaults-ab-design.md §2) ---------------------------

FACTS_DIR = defaults.KNOWLEDGE_DIR + "/facts"
MINE_ERROR_MIN, MINE_ERROR_MAX = 4, 200
MINE_TOP = 5
MINE_RUN_TAIL = 40
MINE_RUN_BYTES = 512 * 1024
"""1.5.0 M1-D1: how much of a failed run step's run.log (its end) the error candidates are read from — the failing test's
lines are often above the 40-line tail the matching reads (flutter prints them before its summary)."""
_MINE_NOISE = re.compile(r"\A(?:#|\||-{3,}|={3,}|`{3,}|>|\{|\}|\[|\]|\*\*?[^*]+\*\*?:?\Z)")
_MINE_WORD = (r"\b(?:fail(?:s|ed|ure|ures|ing)?|errors?|exceptions?|assert\w*|expected|panic(?:s|ked)?|traceback|fatal"
              r"|not ok|no such|cannot|could not|unable to|denied|missing|undefined)\b")
_MINE_FAIL = re.compile(r"(?i:" + _MINE_WORD + r")|[a-z](?:Error|Exception|Failure)\b|\bERR_[A-Z0-9_]+|\[E\]"
                        r"|[✗✕✘×]|\A\d+\) ")
"""A failure mark (1.5.0 M1-D1): a line of run output an Applies `error` may be cut from — words and runner marks
(vitest `×` / `FAIL`, playwright `1) [chromium] › …`, pnpm `ERR_PNPM_…`, flutter `[E]`, `Expected: …`, an exception
name), not a framework's grammar."""
_MINE_COUNT = re.compile(r"(?i)\b\d+\s+(?:tests?\s+|files?\s+)?(?:fail(?:ed|ures?|ing)?|errors?|exceptions?|passed|"
                         r"pass(?:ing|es)?|skipped|pending|todo|warnings?|flaky|broken|interrupted)\b")
"""A count (`1 failed | 20 passed`, `0 errors`) — a summary line whose only failure mark is a count is no candidate."""
_MINE_WRAP = re.compile(r"(?i)\bexit(?:ed)?(?:\s+with)?(?:\s+(?:code|status))?\s*[:(]?\s*\d+\b")
"""A wrapper's line (`ELIFECYCLE Command failed with exit code 1.`, `ERROR run failed: command exited (1)`): it says a
command failed, not why — every red run of the repository has it."""
_MINE_RULE = r"[─-╿⎯]"
_MINE_BANNER = re.compile(r"\A" + _MINE_RULE + r"{2,}")
"""A runner's banner (`⎯⎯⎯ Failed Tests 1 ⎯⎯⎯`, `══╡ EXCEPTION CAUGHT BY FLUTTER TEST FRAMEWORK ╞══`): a frame, not
the failure. A rule at a line's end only (playwright's `1) [chromium] › a.spec.ts:3:5 › title ────`) is cut, the line
kept (_MINE_RULE_TAIL)."""
_MINE_RULE_TAIL = re.compile(r"\s*" + _MINE_RULE + r"{2,}\Z")
_MINE_MATCHER = re.compile(r"\A(?:Actual|Which):")
"""package:matcher's `Actual:` / `Which:` lines: the line below them is the test's own reason (`expect(…, reason: …)`)."""
_MINE_CONTENT_MIN = 6
"""What a candidate must say besides its failure words (`Expected: false`, `- Expected` say nothing of this failure)."""
_MINE_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\x1b[@-Z\\-_]")
_MINE_HEAD = re.compile(r"\A(?:(?:@[\w.-]+/)?[\w.-]+[:#][A-Za-z][\w-]*:\s+|\d+:\d+ \+\d+(?: ~\d+)?(?: -\d+)?: "
                        r"|\d+:\d+(?::\d+)?\s+)")
"""A runner's line head that is not the failure: turbo's `<package>:<task>: ` / `<package>#<task>: `, flutter's
`mm:ss +n ~n -n: ` progress, a linter's `line:col ` position."""
_MINE_TAIL = re.compile(r"\s+\(?\d+(?:\.\d+)?\s?m?s\)?\Z")
_MINE_TREE = re.compile(r"(?:/[^/\s'\"`()]+)*/\.gld-[^/\s'\"`()]+-\d+/")
"""An Issue worktree's absolute prefix (paths.issue_worktree `<parent>/.gld-<repo>-<N>/`) — cut: the path is the repo's."""
_SECTION = re.compile(r"^## (.+)$", re.M)


def fact_sections(checkout, ref=None):
    """[{file, heading, anchors, applies}] of the ⑥ facts files (.claude/guild/knowledge/facts/*.md) at `ref` (default
    HEAD) of the checkout — read with git, never written. anchors = the repository paths the heading and body name
    (paths_in_text); applies = the section's Applies line as K.parse_applies reads it (None: no line)."""
    rev = ref or "HEAD"
    try:
        names = gitops.read_only(checkout, ["ls-tree", "--name-only", rev, "--", FACTS_DIR + "/"]).decode(
            "utf-8", "replace").split("\n")
    except gitops.GitError as e:
        raise Refused(f"{checkout} at {rev}: {e}") from None
    out = []
    for path in sorted(n for n in names if n.endswith(".md")):
        try:
            text = gitops.read_only(checkout, ["show", f"{rev}:{path}"]).decode("utf-8", "replace")
        except gitops.GitError:
            continue
        heads = list(_SECTION.finditer(text))
        for i, m in enumerate(heads):
            body = text[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
            out.append({"file": path, "heading": m.group(1).strip(), "anchors": paths_in_text(m.group(0) + body),
                        "applies": K.parse_applies(body)[0]})
    return out


def _tail(path, n):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "\n".join(f.read().splitlines()[-n:])
    except OSError:
        return ""


def _cmd_of(cmd):
    """The command a run step ran, as a trigger reads it: the last statement of its line (its exports dropped)."""
    if not isinstance(cmd, str):
        return None
    last = [p.strip() for p in re.split(r";|&&", cmd) if p.strip()]
    return K.normalize(last[-1])[:K.APPLIES_VALUE_MAX] if last else None


def retries(engine_home, repo):
    """[{issue, step, attempt, text, errors, commands}] of every recorded role attempt that was sent back
    (in/failure-summary.md) — its text that summary and the tail of the failed run steps' run.log it names (`from
    step:`), what the matching reads; errors (1.5.0 M1-D1) the error candidates of the runs' own output only
    (_error_lines of the summary's `````text` lines — knowsearch.output_lines — and of those run.logs' end,
    MINE_RUN_BYTES): no role's result.json, no engine words; commands those run steps' command lines (_cmd_of).
    Read only, sorted."""
    owner, name = repo.split("/")
    root = os.path.join(engine_home, "records", owner, name)
    out = []
    for issue in sorted((x for x in os.listdir(root) if x.isdigit()), key=int) if os.path.isdir(root) else ():
        runs = os.path.join(root, issue, "runs")
        for step in sorted(os.listdir(runs)) if os.path.isdir(runs) else ():
            sd = os.path.join(runs, step)
            for n in sorted((x for x in os.listdir(sd) if x.isdigit()), key=int) if os.path.isdir(sd) else ():
                fs = os.path.join(sd, n, "in", codes.InFile.FAILURE_SUMMARY.value)
                if not os.path.isfile(fs) or os.path.islink(fs):
                    continue
                text = _tail(fs, 10 ** 6)
                cmds, extra, errors = [], [], _error_lines(knowsearch.output_lines(text))
                for m in re.finditer(r"^- from step: ([a-z0-9][a-z0-9-]*) \(attempt (\d+)\)", text, re.M):
                    ad = os.path.join(runs, m.group(1), m.group(2))
                    brief = _read_json(os.path.join(ad, "brief.json"))
                    c = _cmd_of(((brief or {}).get("run") or {}).get("cmd")) if isinstance(brief, dict) else None
                    if c:
                        cmds.append(c)
                        extra.append(_tail(os.path.join(ad, "run.log"), MINE_RUN_TAIL))
                        errors += [v for v in _error_lines(_end(os.path.join(ad, "run.log"), MINE_RUN_BYTES)
                                                           .split("\n")) if v not in errors]
                out.append({"issue": int(issue), "step": step, "attempt": int(n), "text": "\n".join([text] + extra),
                            "errors": errors, "commands": cmds})
    return out


def _end(path, n):
    """The last `n` bytes of a file as text (its cut first line dropped), "" when it cannot be read."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - n))
            data = f.read()
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace")
    return text.split("\n", 1)[1] if size > n and "\n" in text else text


def _clean(line):
    """A line of run output as a candidate reads it: colours and carriage-return redraws dropped, whitespace normalized,
    a bullet, a runner's head (_MINE_HEAD) and a trailing duration cut, an Issue worktree's absolute prefix cut (the
    repo's path stays)."""
    s = _MINE_ANSI.sub("", line or "").rsplit("\r", 1)[-1]
    s = _MINE_TREE.sub("", K.normalize(s).lstrip("-*• ").strip())
    for _ in range(3):
        s, n = _MINE_HEAD.subn("", s, count=1)
        if not n:
            break
    return _MINE_TAIL.sub("", _MINE_RULE_TAIL.sub("", s)).strip()


def _marked(s):
    return bool(_MINE_FAIL.search(_MINE_COUNT.sub(" ", s)))


def failure_line(line, after_head=False):
    """1.5.0 M1-D1: the Applies `error` candidate a line of run output is (_clean), or None — kept only when it has a
    failure mark (_MINE_FAIL) besides a count (`Tests  1 failed | 723 passed` is every red run's line, not this
    failure's) or comes right `after_head` (the message below `The following assertion was thrown running a test:`),
    is no wrapper's exit line (_MINE_WRAP), no banner (_MINE_BANNER), no head itself (ends with `:`) and says at least
    _MINE_CONTENT_MIN characters besides its failure words."""
    s = _clean(line)
    if not s or _MINE_NOISE.match(s) or s.endswith(":") or _MINE_WRAP.search(s) or _MINE_BANNER.search(s):
        return None
    if not after_head and not _marked(s):
        return None
    said = re.sub(r"[\W_]+", "", re.sub(r"(?i)" + _MINE_WORD, " ", _MINE_COUNT.sub(" ", s)))
    if len(said) < _MINE_CONTENT_MIN:
        return None
    return s if MINE_ERROR_MIN <= len(s) <= MINE_ERROR_MAX else None


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _error_lines(lines):
    """The distinct error candidates (failure_line) of lines of run output, in order — the first line below a head
    that has a failure mark and ends with `:` (flutter's `The following TestFailure was thrown running a test:`) or
    below a matcher's `Actual:` / `Which:` line (an `expect`'s reason) counts as marked."""
    out, head = [], False
    for line in lines:
        v = failure_line(line, after_head=head)
        if v and v not in out:
            out.append(v)
        s = _clean(line)
        if s:
            head = (s.endswith(":") and _marked(s)) or bool(_MINE_MATCHER.match(s))
    return out


def applies_mine(engine_home, repo, checkout, ref=None):
    """1.5.0 sw2 (§2.1 ①, read only, deterministic): for each ⑥ facts section, the recorded retries whose failure text
    names one of its anchor paths, and from them Applies candidates — `error` lines (1.5.0 M1-D1: only the failed
    runs' own output — the retry's `errors` (retries), never a role's result.json or the engine's words; a line
    in more than half of the Issues with any such line left out as the runner's own words; the lines of more Issues
    first, then the lines fewer other Issues show), the failed run `command`s, the anchor `path`s — with the evidence
    (issue, step, attempt).
    A section with an Applies line already is listed with its matched retries (replay_match's evidence), not mined."""
    sections = fact_sections(checkout, ref)
    tries = retries(engine_home, repo)
    common = {}
    for t in tries:
        for v in t["errors"]:
            common.setdefault(v, set()).add(t["issue"])
    red = len({t["issue"] for t in tries if t["errors"]})
    boiler = {v for v, i in common.items() if red >= 3 and len(i) * 2 > red}
    out = []
    for sec in sections:
        row = dict(sec, matched=[], candidates={"errors": [], "commands": [], "paths": []})
        hits = [t for t in tries if any(a in t["text"] for a in sec["anchors"])] if sec["anchors"] else []
        row["matched"] = [{"issue": t["issue"], "step": t["step"], "attempt": t["attempt"]} for t in hits]
        if sec["applies"] is None and hits:
            by = {}
            for t in hits:
                for v in t["errors"]:
                    if v not in boiler:
                        by.setdefault(v, set()).add(t["issue"])
            row["candidates"]["errors"] = [{"error": v, "issues": sorted(i)} for v, i in sorted(
                by.items(), key=lambda kv: (-len(kv[1]), len(common[kv[0]]), kv[0]))[:MINE_TOP]]
            cmds = {}
            for t in hits:
                for c in t["commands"]:
                    cmds.setdefault(c, set()).add(t["issue"])
            row["candidates"]["commands"] = [{"command": c, "issues": sorted(i)} for c, i in
                                             sorted(cmds.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:MINE_TOP]]
            row["candidates"]["paths"] = [a for a in sec["anchors"] if any(a in t["text"] for t in hits)]
        out.append(row)
    return {"repo": repo, "ref": ref or "HEAD", "sections": out, "retries": len(tries)}


def replay_match(mined, engine_home, repo):
    """1.5.0 sw2 (§2.2, the shadow): with the Applies lines the sections have (a merged Applies PR), how many recorded
    retries knowsearch.trigger_hits would have matched — a retry of an Issue the section was mined from (its `matched`:
    the retries whose failure names its paths) is not counted (no answering its own question). → {matched_retries, by_section {file ## heading: n}, retries}."""
    tries = retries(engine_home, repo)
    items = {}
    for k, sec in enumerate(mined["sections"]):
        if sec["applies"] is not None:
            items[f"s{k}"] = {"state": "live", "trust": "curated", "applies": sec["applies"], "id": f"s{k}",
                              "evidence": sorted({m["issue"] for m in sec.get("matched") or ()})}
    matched, by = 0, {}
    for t in tries:
        own = {i for i, it in items.items() if t["issue"] in it["evidence"]}
        res = knowsearch.trigger_hits
        hit = [i for i, it in items.items() if i not in own
               and (lambda h: h and (h["errors"] or h["commands"]))(res(it, t["text"], " ".join(t["commands"])))]
        if hit:
            matched += 1
            for i in hit:
                sec = mined["sections"][int(i[1:])]
                key = f"{sec['file']} ## {sec['heading']}"
                by[key] = by.get(key, 0) + 1
    return {"matched_retries": matched, "by_section": dict(sorted(by.items())), "retries": len(tries)}


def mine_markdown(mined, match=None):
    lines = [f"# knowledge applies-mine — {mined['repo']} @ {mined['ref']}", "",
             f"⑥ 절 {len(mined['sections'])} · 기록된 재시도 {mined['retries']}", "",
             "| 파일 ## 절 | Applies | 일치 재시도 | error 후보 | command 후보 | path |", "|---|---|---|---|---|---|"]
    for s in mined["sections"]:
        c = s["candidates"]
        cell = lambda xs, k: "<br>".join(f"`{x[k]}` ({len(x['issues'])})" for x in xs) or "—"
        lines.append(f"| {s['file']} ## {s['heading']} | {'있음' if s['applies'] else '—'} | {len(s['matched'])} "
                     f"| {cell(c['errors'], 'error')} | {cell(c['commands'], 'command')} "
                     f"| {', '.join(f'`{p}`' for p in c['paths']) or '—'} |")
    lines += ["", "후보는 근거일 뿐 — `when …` 문장은 사람(또는 조율자)이 쓰고 저장소 PR 로 더한다(머지는 사람). 후보가 없는 절은 "
              "비워 둔다(Applies 는 선택).", ""]
    if match is not None:
        lines += [f"## 일치율 (그림자) — 다른 이슈 재시도 {match['matched_retries']} / {match['retries']}", ""]
        lines += [f"- {k}: {v}" for k, v in match["by_section"].items()] or ["- 없음"]
        lines.append("")
    return "\n".join(lines)


def replay_triggers(engine_home, repo, issue, brief, failure_text, command=None):
    """1.5.0 sw1: the knowledge-triggers result the engine with today's Applies lines would have given a recorded role
    session sent back with `failure_text` (its in/failure-summary.md) — knowsearch.triggers over the store as of the
    session's `created_at` (as_of: no later Issue, not its own) and today's ⑥ items that have an Applies line (as_of
    leaves every ⑥ item out — its text has no time — but the Applies lines are what the measurement adds: v150/4 §2·§3;
    an item mined from this very Issue's failure is the caller's to leave out of its sample). None: no store."""
    if not K.exists(engine_home, repo):
        return None
    st = K.load(engine_home, repo)
    items, _ = as_of(st, brief.get("created_at") or "", issue)
    for i, it in st.items.items():
        if it["issue"] is None and isinstance(it.get("applies"), dict) and it["state"] != "tombstoned":
            items[i] = dict(json.loads(json.dumps(it)), state="live")
    return knowsearch.triggers(items, failure_text, command)


def replay_result(engine_home, repo, issue, brief, read_doc, situation=None):
    """The search result the engine with features.knowledge would have given a recorded session (the replay variant
    `knowledge`): the store as of the session's `created_at` (index_as_of — no later Issue, not its own), the row of its
    role (policy.knowledge.role_brief) or of its leader situation, the query from its in/issue.md text and the named
    documents (`read_doc(name)` → that docs/specs/<N>/ text at the session's start, or None); `situation`: a leader
    call's (its leader-input.json), None for a role session. None: no row, no store."""
    from .policy import knowledge as policyknowledge
    row = policyknowledge.leader_brief(situation) if situation else policyknowledge.role_brief(brief.get("role"))
    if row is None or brief.get("result_kind") == "review" or not K.exists(engine_home, repo):
        return None
    words, named = [], []
    for q in row["query"]:
        words.append((read_doc("issue") if q == "issue" else read_doc(q)) or "")
    for d in row["paths"]:
        named += paths_in_text(read_doc(d) or "")
    ix = index_as_of(K.load(engine_home, repo), brief.get("created_at") or "", issue)
    return ix.search("\n".join(w for w in words if w), paths=sorted(set(named))[:30], budget=row["budget"],
                     kinds=row["kinds"], trust=row["trust"], hops=1, current_issue=issue)
