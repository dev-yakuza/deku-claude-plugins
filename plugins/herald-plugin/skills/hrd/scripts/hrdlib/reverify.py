"""Re-verify after a human edit (ship §2 and §5 — every `stage pass --stage verify --amend`, 0.25.1).

Code, not the fact-checker, decides what the human changed. Each judged body is cut into units — a
sentence of a prose line (list, quote and heading markers aside, so renumbering is no edit), a
table cell, a heading — and aligned in order with the same file's units at the last verified commit
(`base`). A unit outside the aligned equal blocks is changed: a word, a sign, a dropped qualifier,
a moved line. Every character of a changed unit must lie in a text this verify judged — a
claims-map entry (each needs its verdict) or a text listed in `verdicts` — so an old entry still
matching inside a longer new sentence leaves the added words unjudged, and a refusal names every
unjudged unit at once; the unchanged sentences around it are judged as before. A changed unit that
states no fact may be listed `not-factual` with its `why` outside the map; those and the map
entries the edit removed from the body (`removed`) go to a human before the merge (ship §5).

`edited` previews the same units for the fact-checker — the check never reads a file an agent
could edit. `keep` / `prior` / `clear`: a failed re-verify's delta (research, claims maps, verify
record) is kept under `.claude/herald/memory/reverify/<id>/pr-<n>/` for the next ship's delta
research; the next ledger push (or base-commit) record clears it. Kept files are pointers, never
verdicts.
"""

import difflib
import os
import re
import shutil
import subprocess
import time

from .util import HeraldError, git, git_ok, read_json, write_json

KEPT = ("research.md", "verify.json", "verify.md")  # plus every claims-map*.json
_IGNORABLE_RE = re.compile(r"[\s|*_`]")  # whitespace, table pipes, emphasis and code marks
# images (judged under `images`), tags with a name, comments, and ruby readings (a gloss of the base text)
_MARKUP_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<(r[tp])\b[^>]*>.*?</\1\s*>|</?[A-Za-z][^>]*>", re.S)
_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
_MARK_RE = re.compile(r"^[ \t]*(?:(?:\d+[.)]|[-+*]|>|#{1,6}|\[[ xX]\])[ \t]+)*")  # list, task, quote, heading
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_LIST_RE = re.compile(r"(?:\d+[.)]|[-+*])[ \t]+")
_SEP_RE = re.compile(r"^[\s|:\-]*-[\s|:\-]*$")  # a table's separator row
_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
_END_RE = re.compile(r"[.!?][\"'”’)）」』]*(?=\s|$)|[。！？][\"'”’)）」』]*")  # a sentence end, CJK with no space


def _store():
    from . import store
    return store


def _blob(root, rev, rel):
    """The file at `rev` as stored (bytes decoded; no newline translation), or None."""
    p = subprocess.run(["git", "show", "%s:%s" % (rev, rel)], cwd=root, capture_output=True)
    if p.returncode != 0:
        return None
    return p.stdout.decode("utf-8", errors="replace")


def base(root, cfg, tid, slug, head="HEAD"):
    """(sha, how) of the last verified commit. With a ledger line for the topic: its `sha` when that
    commit's bundle hash is the line's `verified_hash`, else the newest first-parent commit of
    `head` with that hash (`ledger`). Without one (another machine wrote the PR): the newest
    first-parent commit whose committed state.json `verified_hash` is its own bundle hash — the
    committed record, trust grade (`state`). (None, None) when neither is found."""
    st = _store()
    from .hashing import bundle_tree_hash

    led = st.ledger_latest(root, tid)
    commits = git(root, "rev-list", "--first-parent", "--max-count=100", head, check=False).split()
    if led:
        vh, sha = led.get("verified_hash"), str(led.get("sha") or "")
        if sha and git_ok(root, "cat-file", "-e", sha + "^{commit}") and bundle_tree_hash(root, cfg, sha, slug) == vh:
            return sha, "ledger"
        for c in commits:
            if bundle_tree_hash(root, cfg, c, slug) == vh:
                return c, "ledger"
        return None, None
    for c in commits:
        s = st.read_json_at(root, c, st.work_rel(tid, "state.json"))
        vh = (s or {}).get("verified_hash")
        if vh and vh == bundle_tree_hash(root, cfg, c, slug):
            return c, "state"
    return None, None


def _key(s):
    return re.sub(r"\s+", " ", s.replace("\r", "")).strip()


def _blank(text, spans):
    """`text` with each span's characters (newlines kept) turned to spaces: offsets stay put."""
    chars = list(text)
    for a, b in spans:
        for i in range(a, b):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _lines(text):
    """(start, end, body, kind) of each line — kind `fence` (a fence line or inside a fenced
    block), `code` (an indented code block), `blank`, `sep` (a table separator) or `prose` — by one
    rule shared by the unit cut and the comment finder, so they never disagree. CommonMark: a fence
    closes only on its own character, at least as long; ```x``` on a line is inline code; an
    indented line after a blank is code unless it continues a list item (a lazy line stays in it)."""
    pos, fence, prev_blank, in_list = 0, None, True, False
    for ln in text.splitlines(True):
        a, pos = pos, pos + len(ln)
        body = ln.rstrip("\r\n")
        e = a + len(body)
        m = _FENCE_RE.match(body)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not body[m.end():].strip():
                fence = None
            yield a, e, body, "fence"
            continue
        if m and not (m.group(1)[0] == "`" and "`" in body[m.end():]):
            fence = m.group(1)
            yield a, e, body, "fence"
            continue
        if not body.strip():
            prev_blank = True
            yield a, e, body, "blank"
            continue
        indented = body.startswith("    ") or body.startswith("\t")
        listed = bool(_LIST_RE.match(body.lstrip(" \t")))
        if prev_blank and indented and not listed and not in_list:
            yield a, e, body, "code"
            continue
        in_list = listed or (in_list and (indented or not prev_blank))
        prev_blank = False
        yield a, e, body, "sep" if _SEP_RE.match(body) else "prose"


def comments(text):
    """Spans of HTML comments a reader never sees. Outside code blocks one left-to-right pass:
    whichever starts first wins — a code span (closed by the same run of backticks within its
    paragraph, else literal) or a comment (to the next `-->`) — so a `<!--` in code and a `-->`
    in a diagram or in code are never one comment."""
    masked, ends = list(text), []  # ends: the end of each paragraph (a code span stays inside one)
    for a, e, body, kind in _lines(text):
        if kind in ("fence", "code"):
            for i in range(a, e):
                masked[i] = " "
        heading = kind == "prose" and body.lstrip().startswith("#")
        if kind == "prose" and not heading:
            if ends and ends[-1][1] == "open":
                ends[-1] = (e, "open")
            else:
                ends.append((e, "open"))
        else:
            if ends and ends[-1][1] == "open":
                ends[-1] = (ends[-1][0], "closed")
            if heading:
                ends.append((e, "closed"))
    para_ends = sorted(x for x, _ in ends)
    s = "".join(masked)
    out, i, n = [], 0, len(s)
    while i < n:
        c = s.find("<!--", i)
        b = s.find("`", i)
        if c < 0 and b < 0:
            break
        if b >= 0 and (c < 0 or b < c):
            run = len(s[b:]) - len(s[b:].lstrip("`"))
            para_end = next((x for x in para_ends if x >= b), n)
            m = re.compile(r"(?<!`)%s(?!`)" % ("`" * run)).search(s, b + run, para_end)
            i = m.end() if m else b + run
            continue
        end = s.find("-->", c + 4)
        if end < 0:
            ls = s.rfind("\n", 0, c) + 1
            if s[ls:c].strip(" ") or c - ls > 3:
                i = c + 4  # an unclosed `<!--` inside a paragraph is plain text
                continue
            end = n  # at a line's start it opens an HTML block that runs on (CommonMark)
        else:
            end += 3
        out.append((c, end))
        i = end
    return out


def units(text, lo=0):
    """(start, end, key) of each judgeable unit from `lo`, in order: the sentences of a prose line,
    a table row's cells, a heading. Code, table separators and blank lines are left out (`_lines`).
    An HTML comment is blank here — readers never see it, so text moved into one is taken out."""
    text = _blank(text, comments(text))
    out = []
    for a, e, body, kind in _lines(text):
        if kind != "prose" or e <= lo:
            continue
        s = a + len(_MARK_RE.match(body).group(0))
        if body.lstrip().startswith("|") or body.count("|") >= 2:
            x = s
            for cell in text[s:e].split("|"):
                c0 = x + len(cell) - len(cell.lstrip())
                c1 = x + len(cell.rstrip())
                if c1 > c0:
                    out.append((c0, c1, _key(text[c0:c1])))
                x += len(cell) + 1
            continue
        x = s
        for m2 in _END_RE.finditer(text, s, e):
            if text[x:m2.end()].strip():
                c0 = x + len(text[x:m2.end()]) - len(text[x:m2.end()].lstrip())
                out.append((c0, m2.end(), _key(text[c0:m2.end()])))
            x = m2.end()
        if text[x:e].strip():
            c0 = x + len(text[x:e]) - len(text[x:e].lstrip())
            out.append((c0, e - (len(text[x:e]) - len(text[x:e].rstrip())), _key(text[c0:e])))
    return out


def align(old, new, lo_old=0, lo_new=0):
    """(changed, deleted): the units of `new` outside the equal blocks of an in-order alignment with
    `old`'s units, as (start, end) spans into `new`; and the units of `old` the edit took out — a
    deleted block, or an old unit of a replaced block no new unit there resembles (a rewrite is a
    change, not a removal) — as spans into `old`."""
    ou, nu = units(old, lo_old), units(new, lo_new)
    sm = difflib.SequenceMatcher(None, [u[2] for u in ou], [u[2] for u in nu], autojunk=False)
    ch, gone = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        ch += [(nu[j][0], nu[j][1]) for j in range(j1, j2)]
        taken = set()  # one old unit per new unit: a rewrite keeps one, the others were taken out
        for j in range(j1, j2):
            best = max(((difflib.SequenceMatcher(None, ou[i][2], nu[j][2]).ratio(), i) for i in range(i1, i2)
                        if i not in taken), default=(0, None))
            if best[0] >= 0.5:
                taken.add(best[1])
        gone += [(ou[i][0], ou[i][1]) for i in range(i1, i2) if i not in taken]
    return ch, gone


def changed(old, new, lo_old=0, lo_new=0):
    return align(old, new, lo_old, lo_new)[0]


def groups(text, regs):
    """Changed units next to each other (only whitespace between) joined: a sentence the unit cut
    splits ("e.g. …", 「…。」と…) is one text here."""
    out = []
    for a, b in regs:
        if out and not text[out[-1][1]:a].strip():
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return [text[a:b].strip() for a, b in out]


def unjudged(text, lo, regs, texts):
    """The changed units (spans of `text`) holding a character no judged text covers — `texts`
    found markdown-insensitively in the body; a link's target counts with its label, and images,
    tags, ruby readings, whitespace, pipes and emphasis marks need nothing."""
    st = _store()
    body = st._Body(text, lo)
    cov = bytearray(len(text) + 1)

    def mark(a, b):
        a, b = max(a, 0), min(b, len(text))
        if b > a:
            cov[a:b] = b"\x01" * (b - a)

    from .translation import normalize
    for t in dict.fromkeys(x for x in texts if x):
        occ = body.find(t)
        if len(occ) > 1 and len(normalize(t)) < 20:
            continue  # a short text found more than once (a value like "Yes"): it judges no particular changed unit
        for a, b in occ:
            mark(a, b)
    for m in _LINK_RE.finditer(text):
        if any(cov[m.start(1):m.end(1)]):
            mark(m.start(), m.end())
    for m in _MARKUP_RE.finditer(text):
        mark(m.start(), m.end())
    for a, b in comments(text):
        mark(a, b)
    bad = []
    for a, b in regs:
        if any(not cov[i] and not _IGNORABLE_RE.match(text[i]) for i in range(a, b)):
            u = text[a:b].strip()
            if u not in bad:
                bad.append(u)
    return bad


def _bodies(cfg, slug):
    yield None, cfg.body_path(slug)
    for t in cfg.targets():
        if t.get("lang"):
            yield t["lang"], cfg.body_path(slug, t["lang"])


def _read(root, rel):
    try:
        with open(os.path.join(root, rel), encoding="utf-8", newline="") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def body_edit(root, tid, sha, rel, map_name=None):
    """One body's edit since `sha`: its text, the changed unit spans and their texts, and — with
    `map_name` — the map entries of that commit's map that had a place in its body and have none now."""
    st = _store()
    new = _read(root, rel)
    if new is None:
        return None
    old = _blob(root, sha, rel)
    lo = st._body_start(new) or 0
    lo_old = (st._body_start(old) or 0) if old else 0
    regs, gone = align(old or "", new, lo_old, lo)
    out = {"rel": rel, "text": new, "lo": lo, "regs": regs, "units": [new[a:b].strip() for a, b in regs],
           "groups": groups(new, regs), "new_file": old is None, "removed": []}
    was = st.read_json_at(root, sha, st.work_rel(tid, map_name)) if (old and map_name) else None
    if isinstance(was, dict) and gone:
        ob, nb = st._Body(old, lo_old), st._Body(new, lo)
        ou, nu = [(a, b) for a, b, _ in units(old, lo_old)], [(a, b) for a, b, _ in units(new, lo)]

        def live(body, spans, t):  # occurrences a reader sees: in a unit (not code, not a comment)
            return [o for o in body.find(t) if any(o[0] < y and x < o[1] for x, y in spans)]

        for e in was.get("sentences") or []:
            t = str((e or {}).get("text") or "").strip() if isinstance(e, dict) else ""
            occ = live(ob, ou, t) if t else []
            if occ and len(live(nb, nu, t)) < len(occ) and any(a < y and x < b for a, b in occ for x, y in gone):
                out["removed"].append(t)  # a mapped sentence the human took out (a rewrite is judged instead)
    return out


def nf_check(ed):
    """For `store.coverage`: does a verdict text lie where the human changed the body — its place in
    the raw body (markdown-insensitive) overlaps a changed unit? Position, not substring."""
    st = _store()
    body = st._Body(ed["text"], ed["lo"])
    regs = ed["regs"]

    def ok(t):
        return any(a < y and x < b for a, b in body.find(t) for x, y in regs)
    return ok


def unjudged_problem(where, rel, bad):
    return ("%s leaves %d changed unit(s) of %s unjudged: %s — every sentence, cell or heading the human "
            "changed gets verdicts covering all of it (remap a claims-map entry to the whole new text, or list it; "
            "one that states no fact as `not-factual` with its `why`)"
            % (where, len(bad), rel, " | ".join(repr(x[:100]) for x in bad[:20])))


def edited(root, cfg, tid):
    """Preview (no check): the units the human changed since the last verified commit, per body —
    the same units `stage pass --amend` checks."""
    st = _store()
    slug = st.load_state(root, tid).get("slug")
    if not slug:
        raise HeraldError("slug unknown for %s" % tid)
    path = os.path.join(root, ".claude/herald/memory/reverify", tid, "edited.json")
    if os.path.isfile(path):
        os.remove(path)  # never a preview of an earlier run
    sha, how = base(root, cfg, tid, slug)
    out = {"base": sha[:12] if sha else None, "found_by": how, "bodies": {}}
    if not sha:
        out["note"] = ("no verified commit found (no ledger line, no commit whose state.json matches its own body): "
                       "the edits cannot be listed and are not enforced — verify extracts factual sentences itself")
        return out
    for lang, rel in _bodies(cfg, slug):
        e = body_edit(root, tid, sha, rel)
        if e is not None:
            out["bodies"][lang or "source"] = e["units"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_json(path, out)
    out["file"] = os.path.relpath(path, root)
    return out


def _kept_dir(root, tid, pr):
    return os.path.join(root, ".claude/herald/memory/reverify", tid, "pr-%d" % int(pr))


def keep(root, tid, pr):
    """Copy this re-verify's delta out of the work dir before the fail path discards it."""
    st = _store()
    dst = _kept_dir(root, tid, pr)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)
    kept = []
    wd = os.path.join(root, st.work_rel(tid))
    maps = sorted(n for n in os.listdir(wd) if n.startswith("claims-map") and n.endswith(".json")) \
        if os.path.isdir(wd) else []
    for name in list(KEPT) + maps:
        src = os.path.join(root, st.work_rel(tid, name))
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(dst, name))
            kept.append(name)
    ver = read_json(os.path.join(dst, "verify.json"))
    ver = ver if isinstance(ver, dict) else {}
    recs = [r for r in ver["by_lang"].values() if isinstance(r, dict)] \
        if isinstance(ver.get("by_lang"), dict) and ver["by_lang"] else [ver]
    vs = [v for r in recs for v in r.get("verdicts") or [] if isinstance(v, dict)]
    meta = {"pr": int(pr), "head": git(root, "rev-parse", "HEAD").strip(), "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "unsupported": [{"text": v.get("text"), "why": v.get("why")} for v in vs if v.get("verdict") == "unsupported"],
            "contradicted": [{"text": v.get("text"), "why": v.get("why")} for v in vs
                             if v.get("verdict") == "contradicted"],
            "research_suspects": sorted({s.get("claim") for r in [ver] + recs for s in r.get("research_suspects") or []
                                         if isinstance(s, dict) and s.get("claim")})}
    write_json(os.path.join(dst, "meta.json"), meta)
    return dict(meta, dir=os.path.relpath(dst, root), files=kept)


def prior(root, tid, pr):
    d = _kept_dir(root, tid, pr)
    meta = read_json(os.path.join(d, "meta.json"))
    if not isinstance(meta, dict):
        return {"dir": None}
    return dict(meta, dir=os.path.relpath(d, root), files=sorted(n for n in os.listdir(d) if n != "meta.json"))


def clear(root, tid):
    d = os.path.join(root, ".claude/herald/memory/reverify", tid)
    gone = False
    if os.path.isdir(d):
        for name in os.listdir(d):
            if name.startswith("pr-") or name == "edited.json":
                p = os.path.join(d, name)
                if os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
                gone = True
    return {"cleared": gone}
