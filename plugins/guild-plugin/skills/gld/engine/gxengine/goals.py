"""A repository's goals, read from its documents (1.4.0 G1, design/guild/24-redesign/v140/g1-goal-watch-design.md
§2.1) — the goal-based proposals' first input.

Where the goals come from, in this order (each read from the repository's default line by the caller — `read(path)`
gives the committed bytes or None; the working folder never counts):

    | 1 | .claude/guild/goals.md     | when it exists, the only source of goals, non-goals and values      |
    | 2 | docs/standards/charter.md  | else: its 「목표 & 우선순위 / Goals」「논스코프 / Non-goals」「밸류 /    |
    |   |                            |   Values」 sections (names: data/goals/sections.json, ko · en)      |
    | 3 | .claude/guild/fitness.json | goals[] — the success metrics (text, baseline, target, and a        |
    |   |   goals[]                  |   person's current · at)                                           |
    | 4 | goals.md `sources:`        | at most SOURCES_MAX markdown files (roadmaps, plans), each at most  |
    |   |                            |   SOURCE_MAX_BYTES: their headings and list lines only              |

Neither 1 nor 2, or a document whose goal section holds nothing: no goals (`empty`), the report's first line says
목표 문서 없음 and evolve proposes no goal-based work — it writes one `decide:` line; the engine never drafts or edits a
goal document (EV1: the whole document is a person's).

Every item has a stable id `goal:<8 hex>` — a hash of its kind and its text with every blank and the list mark taken
out, so re-wrapping a line or changing `-` to `*` keeps the id. Its kind is goal, nongoal, value, metric or source; its
place `file:line`. A document's `status` (front matter: confirmed / draft) and its sha256 are in the report — a
draft document caps the run's `issue` proposals at one (evolve.md).

`collect` is pure (the caller gives the reader). `engine.py goals show --repo O/N --repo-dir D [--ref R] [--json F]
[--md F]` (GP2) reads the repository's default line (measure._resolve — the commit `switch_on` reads; the working
folder's files never count) and writes only the --json / --md files it is given (never inside the repository).
"""

import hashlib
import json
import os
import re

from . import gitops, measure

FORMAT = 1
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECTIONS_FILE = os.path.join(ENGINE_DIR, "data", "goals", "sections.json")
GOALS_PATH = ".claude/guild/goals.md"
CHARTER_PATH = "docs/standards/charter.md"
FITNESS_PATH = ".claude/guild/fitness.json"
KINDS = ("goal", "nongoal", "value", "metric", "source")
ID_RE = re.compile(r"^goal:[0-9a-f]{8}$")
SOURCES_MAX = 3
SOURCE_MAX_BYTES = 64 * 1024
DOC_MAX_BYTES = 256 * 1024
TEXT_MAX = 500
NO_GOALS = "목표 문서 없음"
DECIDE_LINE = ("decide: 목표 문서 초안이 필요합니다 — .claude/guild/goals.md 또는 docs/standards/charter.md 의 "
               "「목표 & 우선순위」 절 (엔진은 목표 문서를 쓰지 않음)")

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")
PAREN_RE = re.compile(r"\(([^()]*)\)")
_SECTIONS = []


class GoalsError(Exception):
    """The sections table cannot be read (a plugin error), never a repository's document."""


def load_sections(path=SECTIONS_FILE):
    """{kind: [names]} of data/goals/sections.json (cached for the default file)."""
    if path == SECTIONS_FILE and _SECTIONS:
        return _SECTIONS[0]
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        raise GoalsError(f"{path}: {e}") from None
    kinds = raw.get("kinds") if isinstance(raw, dict) else None
    if raw.get("format") != FORMAT or not isinstance(kinds, dict) or set(kinds) - set(KINDS):
        raise GoalsError(f"{path}: not a goal sections table (format {FORMAT}, kinds of {', '.join(KINDS)})")
    got = {k: [_fold(n) for n in v] for k, v in kinds.items()}
    if path == SECTIONS_FILE:
        _SECTIONS.append(got)
    return got


def _fold(text):
    return " ".join(str(text).split()).casefold()


def normalize(text):
    """The text an id is made of: no list mark, no blank at all."""
    m = LIST_RE.match(text)
    return "".join((m.group(2) if m else text).split())


def item_id(kind, text):
    """goal:<8 hex> of the kind and the normalized text."""
    return "goal:" + hashlib.sha256(f"{kind}\n{normalize(text)}".encode("utf-8")).hexdigest()[:8]


def doc_hash(data):
    return hashlib.sha256(data).hexdigest()[:12]


def front_matter(text):
    """({key: value}, the number of lines it takes) of a `---` front matter; a list value (`key: [a, b]` or the
    `  - a` lines under `key:`) is a list. No front matter: ({}, 0)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, 0
    out, key = {}, None
    for n, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            return out, n
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key is not None:
            if not isinstance(out.get(key), list):
                out[key] = []
            out[key].append(_unquote(item.group(1)))
            continue
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if val.startswith("[") and val.endswith("]"):
            out[key] = [_unquote(v) for v in val[1:-1].split(",") if v.strip()]
        else:
            out[key] = _unquote(val) if val else []
    return {}, 0                                            # never closed: not a front matter


def _unquote(v):
    v = v.strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v


def heading_kind(title, sections):
    """The kind whose names hold the heading's text or its parenthesised text, else None."""
    parts = [PAREN_RE.sub("", title)] + PAREN_RE.findall(title)
    for p in (_fold(x) for x in parts):
        if not p:
            continue
        for kind, names in sections.items():
            if p in names:
                return kind
    return None


def _short(text):
    text = " ".join(text.split())
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX - 1] + "…"


def _section_items(rows):
    """[(line, text)] of a section's lines [(line, text)]: its list items (a continuation line joins the item
    before), or — a section without a list — its paragraphs. A quote line (`>`) is no item."""
    items, cur, has_list = [], None, any(LIST_RE.match(t) for _, t in rows)
    for n, t in rows:
        s = t.strip()
        if not s or s.startswith(">"):
            cur = None
            continue
        m = LIST_RE.match(t) if has_list else None
        if m:
            cur = [n, m.group(2)]
            items.append(cur)
        elif cur is not None and (not has_list or t[:1].isspace()):
            cur[1] += " " + s
        elif has_list:
            cur = None
        else:
            cur = [n, s]
            items.append(cur)
    return [(n, _short(text)) for n, text in items if text.strip()]


def parse_doc(text, path, sections):
    """{status, items} of a goal document: every item of a section `sections` names, with its id, kind, text and
    place. A heading of the same or a higher level ends a section."""
    fm, skip = front_matter(text)
    lines = text.split("\n")
    items, kind, level, rows = [], None, 0, []

    def close():
        if kind:
            for n, t in _section_items(rows):
                items.append({"id": item_id(kind, t), "kind": kind, "text": t, "at": f"{path}:{n}"})

    fence = False
    for n, line in enumerate(lines, 1):
        if n <= skip:
            continue
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        h = None if fence else HEADING_RE.match(line)
        if h and (kind is None or len(h.group(1)) <= level):
            close()
            kind, level, rows = heading_kind(h.group(2), sections), len(h.group(1)), []
            continue
        if kind:
            rows.append((n, line))
    close()
    status = fm.get("status") if isinstance(fm.get("status"), str) and fm.get("status") else None
    return {"status": status, "front": fm, "items": items}


def source_items(text, path):
    """A `sources:` document's headings and list lines, kind source."""
    out, fence = [], False
    for n, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        h, m = HEADING_RE.match(line), LIST_RE.match(line)
        t = h.group(2) if h else (m.group(2) if m else None)
        if t and t.strip():
            t = _short(t)
            out.append({"id": item_id("source", t), "kind": "source", "text": t, "at": f"{path}:{n}"})
    return out


def metric_items(goals, where):
    """fitness goals[] → metric items (text, and the numbers a person wrote: baseline, target, current, at)."""
    out = []
    for i, g in enumerate(goals or ()):
        if not isinstance(g, dict) or not isinstance(g.get("text"), str) or not g["text"].strip():
            continue
        t = _short(g["text"])
        it = {"id": item_id("metric", t), "kind": "metric", "text": t, "at": f"{where}:goals[{i}]"}
        for k in ("baseline", "target", "current"):
            if k in g:
                it[k] = g[k]
        if "at" in g:
            it["measured_at"] = g["at"]
        if isinstance(g.get("id"), str):
            it["name"] = g["id"]
        out.append(it)
    return out


def _source_path_problem(p):
    if not isinstance(p, str) or not p.strip():
        return "빈 경로"
    if p.startswith("/") or "\\" in p or any(s in ("", ".", "..") for s in p.split("/")):
        return "저장소 안의 상대 경로가 아님"
    if not p.lower().endswith(".md"):
        return "md 파일이 아님 (PDF 등은 사람이 md 로 옮김)"
    return None


def collect(read, sections=None, fitness_goals=None, fitness_where=FITNESS_PATH):
    """The goals report body (the caller adds repo, ref, sha): `read(path)` → the committed bytes or None.
    {source, status, documents, items, notes, empty}."""
    sections = sections or load_sections()
    docs, items, notes = [], [], []
    main, source = None, None
    for path, role in ((GOALS_PATH, "goals"), (CHARTER_PATH, "charter")):
        data = read(path)
        if data is None:
            continue
        if len(data) > DOC_MAX_BYTES:
            notes.append(f"{path}: {DOC_MAX_BYTES} 바이트보다 큼 — 읽지 않음")
            continue
        parsed = parse_doc(data.decode("utf-8", errors="replace"), path, sections)
        docs.append({"path": path, "role": role, "status": parsed["status"], "hash": doc_hash(data),
                     "bytes": len(data)})
        main, source = parsed, role
        items += parsed["items"]
        if role == "goals":
            notes.append(f"{CHARTER_PATH} 는 읽지 않음 ({GOALS_PATH} 우선)")
        break
    if fitness_goals:
        got = metric_items(fitness_goals, fitness_where)
        if got:
            docs.append({"path": fitness_where, "role": "fitness", "status": None, "hash": None, "bytes": None})
            items += got
    srcs = (main or {}).get("front", {}).get("sources") if source == "goals" else None
    if isinstance(srcs, str):
        srcs = [srcs] if srcs else []
    for i, p in enumerate(srcs or ()):
        if i >= SOURCES_MAX:
            notes.append(f"sources: {SOURCES_MAX}개까지만 읽음 — {p} 안 읽음")
            continue
        why = _source_path_problem(p)
        data = None if why else read(p)
        if why is None and data is None:
            why = "기본 줄에 없음"
        if why is None and len(data) > SOURCE_MAX_BYTES:
            why = f"{SOURCE_MAX_BYTES} 바이트보다 큼"
        if why:
            notes.append(f"sources: {p} 안 읽음 — {why}")
            continue
        docs.append({"path": p, "role": "source", "status": None, "hash": doc_hash(data), "bytes": len(data)})
        items += source_items(data.decode("utf-8", errors="replace"), p)
    seen, uniq = set(), []
    for it in items:                                         # the same line twice in one document: one item
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        uniq.append(it)
    empty = not any(it["kind"] == "goal" for it in uniq)
    if source is None:
        notes.insert(0, f"{GOALS_PATH} 도 {CHARTER_PATH} 도 기본 줄에 없음")
    elif empty:
        notes.insert(0, f"{docs[0]['path']}: 목표 절이 비어 있음")
    return {"source": source, "status": (main or {}).get("status"), "documents": docs, "items": uniq,
            "notes": notes, "empty": empty}


def ids(report, kind=None):
    """The item ids of a goals report (of one kind)."""
    return [it["id"] for it in report.get("items", []) if kind is None or it["kind"] == kind]


def is_draft(report):
    return (report.get("status") or "").lower() == "draft"


# --- 1.4.0 G1 GP2: engine.py goals show (the repository's default line, read only) --------------------------------

def read_at(repo_dir, environ, ref=None):
    """(read, ref, sha) — `read(path)` gives a file of the repository's default line (measure._resolve: origin/HEAD,
    origin/main, …; `ref` when given) or None; the working folder never counts (as features.switch_on)."""
    rp = measure._Repo(repo_dir, environ)
    ref, sha = measure._resolve(rp, ref)

    def read(path):
        try:
            return measure._git(rp, "show", f"{sha}:{path}")
        except gitops.GitError:
            return None
    return read, ref, sha


def _fitness_goals(read, notes):
    data = read(FITNESS_PATH)
    if data is None:
        return None
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        notes.append(f"{FITNESS_PATH}: JSON 이 아님 — 성공 지표 없음")
        return None
    got = raw.get("goals") if isinstance(raw, dict) else None
    return got if isinstance(got, list) else None


def show(repo, repo_dir, environ, ref=None):
    """The goals report (schemas/goals-v1) of a repository's default line."""
    if not os.path.isdir(repo_dir):
        raise GoalsError(f"no repository folder: {repo_dir}")
    read, ref, sha = read_at(repo_dir, environ, ref)
    notes = []
    body = collect(read, fitness_goals=_fitness_goals(read, notes))
    body["notes"] += notes
    return {"format": FORMAT, "kind": "goals", "repo": repo, "ref": ref, "sha": sha, **body}


KIND_WORDS = {"goal": "목표", "nongoal": "논스코프", "value": "밸류", "metric": "성공 지표", "source": "참고 문서"}


def _head(rep):
    if rep["empty"]:
        return [NO_GOALS, DECIDE_LINE]
    doc = rep["documents"][0]
    return [f"목표 출처: {doc['path']} ({rep['status'] or 'status 없음'}"
            + (", 초안 목표 기준 — 이슈 제안 1건 상한" if is_draft(rep) else "") + f") · {rep['ref']} {rep['sha'][:12]}"]


def to_text(rep):
    lines = _head(rep)
    for kind in KINDS:
        got = [it for it in rep["items"] if it["kind"] == kind]
        if got:
            lines.append(f"  {KIND_WORDS[kind]} {len(got)}: " + " · ".join(it["id"] for it in got))
    lines += [f"  note: {n}" for n in rep["notes"]]
    return "\n".join(lines) + "\n"


def _cell(text):
    return " ".join(str(text).split()).replace("|", "\\|")


def to_markdown(rep):
    out = [f"# 목표 — {rep['repo']}", ""] + [f"- {l}" for l in _head(rep)] + [f"- {n}" for n in rep["notes"]]
    if rep["items"]:
        out += ["", "| id | 종류 | 내용 | 위치 |", "|---|---|---|---|"]
        for it in rep["items"]:
            extra = ""
            if it["kind"] == "metric":
                extra = " (" + ", ".join(f"{k} {it[k]}" for k in ("baseline", "target", "current") if k in it) + ")"
            out.append(f"| `{it['id']}` | {KIND_WORDS[it['kind']]} | {_cell(it['text'])}{_cell(extra)} | {it['at']} |")
    if rep["documents"]:
        out += ["", "| 문서 | 역할 | status | 해시 |", "|---|---|---|---|"]
        out += [f"| {d['path']} | {d['role']} | {d['status'] or '—'} | {d['hash'] or '—'} |" for d in rep["documents"]]
    return "\n".join(out) + "\n"


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def add_parsers(sub, repo_type, parser_class):
    """engine.py goals show (cli registers)."""
    g = sub.add_parser("goals", help="1.4.0 G1: a repository's goals from its goal document (read only)")\
        .add_subparsers(dest="action", required=True, parser_class=parser_class)
    x = g.add_parser("show", allow_abbrev=False,
                     help="the goals, non-goals, values and success metrics of the repository's default line, each "
                          "with its id goal:<8 hex> (read only)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--repo-dir", required=True, metavar="DIR", help="the repository's main checkout (read only)")
    x.add_argument("--ref", metavar="REF", help="the line to read (default: origin/HEAD, origin/main, …)")
    x.add_argument("--json", metavar="OUT", help="write the JSON report here (`-` = standard output)")
    x.add_argument("--md", metavar="OUT", help="write the markdown table here")
    return g


def run_cli(args, environ, out):
    """engine.py goals show: exit 0 (also when there is no goal document — the report says so), or GoalsError /
    measure.MeasureError (cli: refused, exit 4)."""
    repo_dir = os.path.abspath(os.path.expanduser(args.repo_dir))
    for p in (args.json, args.md):
        if p and p != "-" and _inside(p, repo_dir):
            raise GoalsError(f"{p} is inside {repo_dir} (this command only reads there)")
    rep = show(args.repo, repo_dir, environ, args.ref)
    if args.json == "-":
        out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
    elif args.json:
        _write(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
    if args.md:
        _write(args.md, to_markdown(rep))
    if args.json != "-":
        out.write(to_text(rep))
    return 0
