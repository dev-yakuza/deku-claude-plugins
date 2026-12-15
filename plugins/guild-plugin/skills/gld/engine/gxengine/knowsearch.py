"""Knowledge search — pure functions over folded knowledge items (1.3.0 K1 — design/guild/24-redesign/v130/
k1-knowledge-design.md §3.2). No file, no git, no clock: the same items and query give the same bytes.

Tokens (`tokenize`): ASCII identifiers in their own form and split (camelCase, snake_case, kebab and dotted parts,
digits apart), path pieces, Hangul runs as 2-grams (a one-syllable run as itself) — no morphological analyser — and a
few English stop words left out.

Score of an item for a query (`Index.search`):

    BM25(query words, title + text + anchor paths; k1 1.2, b 0.75 — the query paths are places, not words) × trust weight (curated 1.3 · engine 1.0 · role 0.8)
      × state weight (live 1.0 · pending 0.8 · changed 0.7 · stale 0.5, only with include_stale)
      × unused weight (0.5 when given ≥ 10 and cited 0 — decay rule 7)
    + path bonus (an anchor among the query paths +2.0, else one in the same folder +0.5)
    + 1-hop bonus (hops 1, no path bonus: an anchor one hop from a query path — a file `cochange`d with it, or one
      an Issue that `touched` a query path touched too, or an item `from_issue` such an Issue — half the path bonus,
      +1.0)

Ties go by id. The budget is filled best first; an item that does not fit is skipped and the next one tried. Every
candidate with a score above 0 that is not given is listed with why: dup-current-issue (the Issue the query is for —
notes.md and leader-decision.md carry it), stale · superseded · resolved (state), kind, trust, budget; the first 30
by score, the rest counted. A tombstoned item is never a candidate.
"""

import math
import os
import re

RESULT_SCHEMA, RESULT_VERSION = "gld-knowledge", 1
K1, B = 1.2, 0.75
TRUST_WEIGHT = {"curated": 1.3, "engine": 1.0, "role": 0.8}
STATE_WEIGHT = {"live": 1.0, "pending": 0.8, "changed": 0.7, "stale": 0.5}
UNUSED_GIVEN, UNUSED_WEIGHT = 10, 0.5
PATH_EXACT, PATH_FOLDER, HOP_FACTOR = 2.0, 0.5, 0.5
OMITTED_MAX = 30
DEFAULT_BUDGET = 1200
REASONS = ("budget", "stale", "superseded", "resolved", "kind", "trust", "dup-current-issue")
HIDDEN_STATES = ("stale", "superseded", "resolved")
STOP = frozenset("a an and are as at be by for from in into is it of on or that the this to was were with".split())

_WORD = re.compile(r"[A-Za-z0-9_]+|[가-힣]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z]|[0-9]|\b|_)|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")


def _hangul(run):
    if len(run) == 1:
        return [run]
    return [run[i:i + 2] for i in range(len(run) - 1)]


def tokenize(text):
    """The search tokens of `text`, in order (repeats kept — BM25 counts them)."""
    out = []
    for w in _WORD.findall(text or ""):
        if "가" <= w[0] <= "힣":
            out.extend(_hangul(w))
            continue
        low = w.lower()
        parts = [p.lower() for piece in w.split("_") if piece for p in _CAMEL.findall(piece)]
        if low not in STOP:
            out.append(low)
        if len(parts) > 1 or (parts and parts[0] != low):
            out.extend(p for p in parts if p not in STOP and p != low)
    return out


def estimate_tokens(text):
    """Model tokens of `text`, estimated conservatively: ceil(UTF-8 bytes / 3) (Korean text included)."""
    return math.ceil(len((text or "").encode("utf-8", errors="surrogatepass")) / 3)


def item_tokens(item):
    """What an item costs in a brief: its title, text and anchors."""
    return estimate_tokens(" ".join([item.get("title") or "", item.get("text") or ""]
                                    + [_anchor_text(a) for a in item.get("anchors") or ()]))


def _anchor_text(a):
    return a["path"] + (f":{a['lines']}" if a.get("lines") else "")


def _doc_text(item):
    return " ".join([item.get("title") or "", item.get("text") or ""] + [a["path"] for a in item.get("anchors") or ()])


def _folder(path):
    return os.path.dirname(path)


class Index:
    """The items of one store, tokenized once, and the file graph of its edges (`touched`, `from_issue`, cochange
    pairs). `items`: {id: folded item}; `edges`: the store's edges; `cochange`: Store.cochange()."""

    def __init__(self, items, edges=(), cochange=None):
        self.items = {i: it for i, it in items.items() if it.get("state") != "tombstoned"}
        self.tf, self.length, self.df = {}, {}, {}
        for i, it in self.items.items():
            toks = tokenize(_doc_text(it))
            counts = {}
            for t in toks:
                counts[t] = counts.get(t, 0) + 1
            self.tf[i], self.length[i] = counts, len(toks)
            for t in counts:
                self.df[t] = self.df.get(t, 0) + 1
        self.n = len(self.items)
        self.avg = (sum(self.length.values()) / self.n) if self.n else 0.0
        self.touched, self.item_issue = {}, {}
        for e in edges:
            if e["type"] == "touched":
                self.touched.setdefault(e["from"], set()).add(e["to"][len("file:"):])
            elif e["type"] == "from_issue":
                self.item_issue.setdefault(e["from"], set()).add(e["to"])
        self.cochange = {}
        for (a, b), _w in (cochange or {}).items():
            a, b = a[len("file:"):], b[len("file:"):]
            self.cochange.setdefault(a, set()).add(b)
            self.cochange.setdefault(b, set()).add(a)

    def bm25(self, query_tokens, item_id):
        tf, dl, score = self.tf[item_id], self.length[item_id], 0.0
        for t in set(query_tokens):
            f = tf.get(t)
            if not f:
                continue
            df = self.df.get(t, 0)
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            score += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / (self.avg or 1)))
        return score

    def _hop(self, paths):
        """(files one hop from the query paths, Issues that touched a query path)."""
        issues = {i for i, files in self.touched.items() if files & paths}
        files = set()
        for p in paths:
            files |= self.cochange.get(p, set())
        for i in issues:
            files |= self.touched[i]
        return files - paths, issues

    def score(self, item_id, query_tokens, paths, folders, hop_files, hop_issues, include_stale=False):
        it = self.items[item_id]
        state_w = STATE_WEIGHT.get(it["state"], 1.0)    # superseded / resolved: scored for the omitted list only
        uses = it.get("uses") or {}
        unused = UNUSED_WEIGHT if uses.get("given", 0) >= UNUSED_GIVEN and not uses.get("cited", 0) else 1.0
        s = self.bm25(query_tokens, item_id) * TRUST_WEIGHT[it["trust"]] * state_w * unused
        anchors = [a["path"] for a in it.get("anchors") or ()]
        if any(a in paths for a in anchors):
            s += PATH_EXACT
        elif any(_folder(a) in folders for a in anchors):
            s += PATH_FOLDER
        elif hop_files is not None and (any(a in hop_files for a in anchors)
                                        or self.item_issue.get(item_id, set()) & hop_issues):
            s += PATH_EXACT * HOP_FACTOR
        return s

    def search(self, query="", *, paths=(), budget=DEFAULT_BUDGET, kinds=(), trust=(), hops=1, include_stale=False,
               current_issue=None):
        """The gld-knowledge v1 result (schemas/knowledge-search-result) — see the module docstring."""
        paths = sorted({p for p in paths if p})
        pset = set(paths)
        folders = {_folder(p) for p in paths}
        qtoks = tokenize(query or "")                  # the paths weigh by place, not as words
        hop_files, hop_issues = self._hop(pset) if hops and pset else (None, set())
        scored = []
        for i in self.items:
            s = self.score(i, qtoks, pset, folders, hop_files, hop_issues, include_stale)
            if s > 0:
                scored.append((-round(s, 9), i, s))
        scored.sort()
        given, omitted, used = [], [], 0
        for _, i, s in scored:
            it = self.items[i]
            reason = _reason(it, kinds, trust, include_stale, current_issue)
            cost = item_tokens(it)
            if reason is None and used + cost > budget:
                reason = "budget"
            if reason:
                omitted.append({"id": i, "kind": it["kind"], "title": it["title"], "score": round(s, 4),
                                "reason": reason})
                continue
            used += cost
            given.append({"id": i, "kind": it["kind"], "title": it["title"], "text": it["text"],
                          "anchors": it["anchors"], "issue": it["issue"], "trust": it["trust"], "state": it["state"],
                          "score": round(s, 4), "tokens": cost})
        return {"schema": RESULT_SCHEMA, "version": RESULT_VERSION,
                "query": {"text": query or "", "paths": paths, "kinds": sorted(kinds or ()),
                          "trust": sorted(trust or ()), "hops": 1 if hops else 0, "issue": current_issue,
                          "include_stale": bool(include_stale)},
                "items": given, "used_tokens": used, "budget": budget, "candidates_seen": len(scored),
                "omitted": omitted[:OMITTED_MAX], "omitted_more": max(len(omitted) - OMITTED_MAX, 0)}


def _reason(it, kinds, trust, include_stale, current_issue):
    if current_issue is not None and (it.get("issue") == current_issue
                                      or current_issue in ((it.get("seen") or {}).get("issues") or ())):
        return "dup-current-issue"
    if it["state"] in HIDDEN_STATES and not (include_stale and it["state"] == "stale"):
        return it["state"]
    if kinds and it["kind"] not in kinds:
        return "kind"
    if trust and it["trust"] not in trust:
        return "trust"
    return None


# --- in/knowledge.md -----------------------------------------------------------------------------------------------------

MD_OMITTED_MAX = 10
TRUST_NOTE = {"curated": "curated knowledge", "engine": "engine record", "role": "reported by a role, to be checked"}


def _two_lines(text, width=200):
    out, rest = [], " ".join((text or "").split())
    while rest and len(out) < 2:
        out.append(rest[:width])
        rest = rest[width:]
    if rest:
        out[-1] = out[-1][:-1] + "…"
    return out


def brief_md(res, *, show_hint=None, used_hint=None):
    """in/knowledge.md of a search result: the head line (budget, used, candidates, left out by reason), one entry per
    item — `[kind · trust] title — anchors · #issue`, `(changed since)` for a changed anchor, a role's report marked to
    be checked — with two lines of its source text, then the titles left out (at most 10). `show_hint`: the command line
    that shows one item in full (work sessions only — a session without Bash gets none). 1.4.1 `used_hint`: the last
    line, asking the session to name an item it used (features.knowledge-usage; None — the file of before)."""
    left = len(res["omitted"]) + res["omitted_more"]
    reasons = {}
    for o in res["omitted"]:
        reasons[o["reason"]] = reasons.get(o["reason"], 0) + 1
    if res["omitted_more"]:
        reasons["more"] = res["omitted_more"]
    why = " · ".join(f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0])))
    lines = ["Knowledge the engine matched for this step (read-only; from this repository's earlier Issues and "
             "curated knowledge)", "",
             f"budget {res['budget']} tokens, {res['used_tokens']} used · {res['candidates_seen']} candidates · "
             f"{left} left out" + (f" ({why})" if why else ""), ""]
    if not res["items"]:
        lines += ["Nothing matched within the budget.", ""]
    for it in res["items"]:
        where = ", ".join(_anchor_text(a) for a in it["anchors"][:3])
        bits = [b for b in (where, f"#{it['issue']}" if it["issue"] else "",
                            "(changed since)" if it["state"] == "changed" else "",
                            TRUST_NOTE[it["trust"]] if it["trust"] == "role" else "") if b]
        lines.append(f"- [{it['kind']} · {it['trust']}] {it['title']}" + (f" — {' · '.join(bits)}" if bits else ""))
        lines += [f"  {line}" for line in _two_lines(it["text"])]
        lines.append(f"  id `{it['id']}`")
    if res["omitted"]:
        lines += ["", "Left out (title · why):"]
        lines += [f"- {o['title']} · {o['reason']} · `{o['id']}`" for o in res["omitted"][:MD_OMITTED_MAX]]
        if show_hint:
            lines.append(f"Show one in full: `{show_hint}`")
    if used_hint and res["items"]:
        lines += ["", used_hint]
    return "\n".join(lines).rstrip() + "\n"


def cited(given, read_paths):
    """The ids of `given` items (search result items) an anchor of which the session opened: a path among
    `read_paths` (its stream's Read / Grep / Glob paths, relative), or below one of them (a searched folder), sorted."""
    paths = {p.rstrip("/") for p in read_paths if p}

    def hit(a):
        return a in paths or any(a.startswith(p + "/") for p in paths if p not in ("", "."))
    return sorted({it["id"] for it in given if any(hit(a["path"]) for a in it.get("anchors") or ())})


# --- 1.4.1: knowledge whose trigger matches a failure (features.knowledge-triggers) --------------------------------------

TRIGGERS_SCHEMA, TRIGGERS_VERSION = "gld-knowledge-triggers", 1
TRIGGERS_MAX_ITEMS, TRIGGERS_MAX_BYTES, TRIGGER_LINE_MAX = 3, 1500, 200
TRIGGER_STATES = ("live", "pending", "changed")
TRIGGERS_HEAD = "Knowledge whose trigger matches this failure (engine-matched, read-only)"
_PATH_TOKEN = re.compile(r"(?<![\w./-])((?:[\w.-]+/)+[\w.-]+)")


def _fold(text):
    return " ".join((text or "").casefold().split())


def _glob_hit(path, pattern):
    import fnmatch
    if any(c in pattern for c in "*?["):
        return fnmatch.fnmatchcase(path, pattern)
    pattern = pattern.rstrip("/")
    return path == pattern or path.startswith(pattern + "/")


OUTPUT_FENCE = "text"
"""The info string of the fence driver._failure_summary puts a run's own output in (`````text`); a role's result is in a
`````json` fence, the engine's heads and `- code:` bullets in no fence."""


def output_lines(text):
    """1.5.0 M1-D1: the lines of a failure text (in/failure-summary.md) that are a run's own output — the lines inside
    its `````text` fences (the failed run step's run.log, the red output), not the engine's own words (heads, `- from
    step:` / `- code:` bullets) nor a role's result.json (`````json`: `"checks": [`, `"severity": "major",` …) nor
    the knowledge section at its end (outside any fence). [] for a text without such a fence."""
    out, kind = [], None
    for line in (text or "").split("\n"):
        bare = line.rstrip("\r")
        if kind is None:
            if bare.startswith("````") and bare.strip("`").strip():
                kind = bare.strip("`").strip()
            continue
        if bare.startswith("````") and not bare.strip("`").strip():
            kind = None
        elif kind == OUTPUT_FENCE:
            out.append(bare)
    return out


def _error_line(lines, needle):
    """The first line of the failure text holding `needle` (folded), cut at TRIGGER_LINE_MAX, or None (it is only in
    the text as a whole — across a line break). trigger_hits puts the run output's lines (output_lines) first: the
    line shown is the failure's own, not a reviewer's JSON line naming the same string."""
    for line in lines:
        if needle in _fold(line):
            line = " ".join(line.split())
            return line if len(line) <= TRIGGER_LINE_MAX else line[:TRIGGER_LINE_MAX - 1] + "…"
    return None


def trigger_hits(item, failure_text, command=None):
    """{errors: [(error, line)], commands: [command], paths: [pattern]} of one item's `applies` against a failure — an
    error (folded: case and whitespace) in the failure text, a command in the failed run's command line or the text, a
    path pattern matching a path the text names. None when the item has no `applies`."""
    ap = item.get("applies")
    if not isinstance(ap, dict):
        return None
    text = _fold(failure_text)
    lines = output_lines(failure_text) + (failure_text or "").split("\n")
    cmd = _fold(command)
    named = set(_PATH_TOKEN.findall(failure_text or ""))
    errors = [(e, _error_line(lines, _fold(e))) for e in ap.get("errors") or () if _fold(e) and _fold(e) in text]
    commands = [c for c in ap.get("commands") or () if _fold(c) and (_fold(c) in cmd or _fold(c) in text)]
    paths = [p for p in ap.get("paths") or () if any(_glob_hit(n, p) for n in named)]
    return {"errors": errors, "commands": commands, "paths": paths}


def _trigger_entry(it, hits, used_hint=False):
    bits = [f"error `{e}`" for e, _ in hits["errors"]] + [f"command `{c}`" for c in hits["commands"]]
    lines = [f"- [{it['kind']} · {it['trust']}] {it['title']} — matched {' · '.join(bits)}"]
    lines += [f"  failure line: `{line.replace('`', chr(39))}`" for _, line in hits["errors"] if line][:2]
    ap = it["applies"]
    lines.append(f"  applies {ap['text']}"[:TRIGGER_LINE_MAX + 10])
    lines += [f"  {line}" for line in _two_lines(it.get("text"))]
    lines.append(f"  id `{it['id']}`")
    return "\n".join(lines)


def _triggers_head():
    return f"\n{TRIGGERS_HEAD}\n{'=' * len(TRIGGERS_HEAD)}\n\n"


def triggers(items, failure_text, command=None, *, max_items=TRIGGERS_MAX_ITEMS, max_bytes=TRIGGERS_MAX_BYTES):
    """The gld-knowledge-triggers v1 result of a failure (pure): the items (folded, {id: item}) in a live / pending /
    changed state whose `applies` an error or a command of the failure matches (a path alone never does — the paths
    are in/knowledge.md's), best first — more errors matched, a command, a path, curated before engine before role, then
    id — up to `max_items` whose entries and the section's head fit `max_bytes` together (one that does not fit is
    skipped, the next tried).
    {schema, version, items [{id, kind, title, trust, anchors, matched {errors, commands, paths}, bytes}], used_bytes,
    max_bytes, candidates}."""
    rank = {"curated": 0, "engine": 1, "role": 2}
    cands = []
    for i, it in (items or {}).items():
        if it.get("state") not in TRIGGER_STATES:
            continue
        hits = trigger_hits(it, failure_text, command)
        if not hits or not (hits["errors"] or hits["commands"]):
            continue
        cands.append(((-len(hits["errors"]), -len(hits["commands"]), -len(hits["paths"]), rank.get(it["trust"], 3),
                       i), it, hits))
    cands.sort(key=lambda c: c[0])
    out, used = [], len(_triggers_head().encode("utf-8"))           # the head counts too
    for _, it, hits in cands:
        if len(out) >= max_items:
            break
        size = len(_trigger_entry(it, hits).encode("utf-8", errors="replace")) + 1
        if used + size > max_bytes:
            continue
        used += size
        out.append({"id": it["id"], "kind": it["kind"], "title": it["title"], "trust": it["trust"],
                    "state": it["state"], "text": it.get("text") or "", "anchors": it.get("anchors") or [],
                    "applies": it["applies"], "issue": it.get("issue"),
                    "matched": {"errors": [{"error": e, "line": line} for e, line in hits["errors"]],
                                "commands": hits["commands"], "paths": hits["paths"]}, "bytes": size})
    return {"schema": TRIGGERS_SCHEMA, "version": TRIGGERS_VERSION, "items": out, "used_bytes": used,
            "max_bytes": max_bytes, "candidates": len(cands)}


def triggers_md(res, *, used_hint=None):
    """The section in/failure-summary.md ends with (1.4.1) — "" when nothing matched (the summary of before, byte for
    byte). `used_hint`: the line that asks the session to name an item it used (features.knowledge-usage)."""
    if not res or not res.get("items"):
        return ""
    out = _triggers_head()
    for x in res["items"]:
        hits = {"errors": [(e["error"], e["line"]) for e in x["matched"]["errors"]],
                "commands": x["matched"]["commands"], "paths": x["matched"]["paths"]}
        out += _trigger_entry(x, hits) + "\n"
    return out + (f"\n{used_hint}\n" if used_hint else "")
