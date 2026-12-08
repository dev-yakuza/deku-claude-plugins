"""1.3.0 C1: comments — the comments one diff adds and removes, counted (design/guild/24-redesign/v130/
c1-code-comments-design.md §3; research v130/code-comments-research.md (c): the facts a machine can count about
comments, the judgment being the review's).

`measure(diff_text, is_test=None, repo=None)` reads the patch text of one `git diff` (the parser of complexity) and
returns plain numbers. Pure module: no git, no file but its rule (RULE_FILE, data/measure/comment-rule.json), never
raises for a patch it cannot read. Nothing decides with it: the disclosure record keeps it (policy.disclosure
`comments`), the review and the done-gate leader read it.

Files: complexity.kind_of — binary and generated files are left out; COMMENT_LANGS by suffix are read, every other
code file (complexity's dart / ts / python / code) is counted in `unread_files` only, prose and data not at all.
`is_test(path)` (the caller's — policy.disclosure.is_test) splits them into `prod` and `test`.

  language  suffixes                       implementation      doc              strings skipped
  ts        complexity.LANGS ts / js ones  `//`, `/* */`       `/** */`         ' " ` (a `${}` inside one is read as
                                                                                string); a regex literal after ( , = :
                                                                                [ ! & | ? { } ; or a line's start
  dart      .dart                          `//`, `/* */`       `///`, `/** */`  ' " ''' \"\"\" and raw r'…'
  python    .py                            `#`                 a triple-quoted string right after a `def` / `class`
                                                               line or at the top of the file (a hunk at line 1)
  astro     .astro                         at a line's start   `/** */`         none: a `//` after other text (prose,
            only: `//`, `/* */`, `{/* */}`,                                     a URL) is never a comment
            `<!-- -->`

A deleted file is left out (its comments go with its code), and so is every file under the rule's `left_out` folders
(docs/specs/: the Issue's working documents and one-off scripts). A block comment is followed through the hunk, context lines included (each side on its own: the new side for added
lines, the old side for removed ones). A hunk whose first line starts with `*` (not `*/` followed by code) starts
inside a block — read as a doc block (complexity's COMMENT_RE approximation). Where the reading is approximate (a regex
literal, `${}` nesting) it errs on the side of seeing less comment, never more.

Per part (prod, test) — added lines that are not blank:

  code / doc / impl  lines with code / doc-comment-only lines / implementation-comment-only lines (a block's
                     `/**`, ` *`, `*/` lines included)
  trailing           code lines that also carry an implementation comment
  legal              comment-only lines of an implementation comment matching `legal` (Copyright, License, SPDX) —
                     counted here, not in impl
  ratio              (doc + impl) / (code + doc + impl), None without such lines — recorded, never a threshold
  removed_doc / removed_impl   removed comment-only lines (the risk of losing a why or an API doc)
  tracking.strong    comment lines with task-tracking metadata (rule `tracking_strong`) — 0 expected; on a TODO line
                     that carries a link (an owner, URL or Issue reference) the links are not counted (research d-4:
                     a TODO's or workaround's link is where an issue reference belongs), its other patterns are
  tracking.weak      comment lines with a date or change-history words (rule `tracking_weak`) — recorded only
  commented_out      implementation-comment-only lines whose text looks like code (rule `commented_out`; prose — Hangul,
                     kana, CJK or four plain words in a row outside quotes — never is) — 0 expected
  suppressions.count / .without_reason   lint / type suppressions, and those without a reason (rule `suppressions`:
                     the directive's own text, or the added line right above is a comment-only line that is no
                     directive and no commented-out code)
  todo.count / .unlinked   TODO / FIXME / HACK / XXX lines, and those without an owner, URL or Issue reference

`shown` lists the lines behind the counts that matter (SHOWN_KINDS), each {path, line (new side), rule, text (the
comment's first SHOWN_CHARS characters)}, at most SHOWN_MAX of each, prod and test together in patch order.
`row(diff_text, is_test, repo)` measures in one call and never raises ({status failed, error}). `fact_text(row)` is the
one-line fact review-design reads (1.3.0 C1 commit 7: brief facts `code comments`).
"""

import json
import os
import re

from . import complexity

FORMAT = 1
KIND = "comments"
OK, FAILED = "ok", "failed"
ERROR_CHARS = 300
SHOWN_MAX = 10
"""At most this many lines of each `shown` list (the review facts and the done-gate summary read them)."""
SHOWN_CHARS = 80
SHOWN_KINDS = ("tracking_strong", "commented_out", "without_reason", "todo_unlinked", "tracking_weak")
"""The `shown` lists, in the order a reader takes them: the two expected-0 counts first."""

COMMENT_LANGS = {s: "ts" for s, lang in complexity.LANGS.items() if lang == "ts"}
COMMENT_LANGS.update({".dart": "dart", ".py": "python", ".astro": "astro"})
"""Suffix → the comment syntax read (module text). Every other code file is `unread_files`."""

RULE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "measure",
                         "comment-rule.json")
RULE_FORMAT = 1
_RULES = {}


class RuleError(ValueError):
    """RULE_FILE (or a rule given) is not the shape measure() reads."""


def _compiled(rule, repo):
    """The rule's patterns compiled for `repo` (owner/name or None)."""
    try:
        ts, tw, co, su = (rule["tracking_strong"], rule["tracking_weak"], rule["commented_out"],
                          rule["suppressions"])
        strong = [("issue-url", re.compile(ts["repo_url"].replace("{repo}", re.escape(repo)), re.IGNORECASE))] \
            if repo else []
        strong += [("spec-path", re.compile("|".join(re.escape(p) for p in ts["paths"])))]
        strong += [(k, re.compile(v)) for k, v in ts["patterns"].items()]
        return {
            "strong": strong, "issue_hash": re.compile(ts["issue_hash"]), "colors": set(ts["color_digits"]),
            "ticket": re.compile(ts["ticket_key"]), "ticket_not": set(ts["ticket_not"]),
            "weak": [("date", re.compile(tw["date"])), ("history", re.compile(tw["history_head"], re.IGNORECASE)),
                     ("history", re.compile(tw["history_any"], re.IGNORECASE))],
            "co_starts": tuple(co["starts"]), "co_ends": tuple(co["ends"]), "co_contains": tuple(co["contains"]),
            "co_after": re.compile(co["after_start"]), "co_scripts": re.compile(co["prose_scripts"]),
            "co_words": re.compile(r"\b[A-Za-z]+" + r" [A-Za-z]+" * (int(co["prose_words"]) - 1) + r"\b"),
            "left_out": tuple(rule["left_out"]),
            "suppress": [(k, re.compile(v)) for k, v in su["patterns"].items()],
            "eslint_reason": re.compile(su["eslint_reason"]), "ts_reason": re.compile(su["ts_reason"]),
            "todo": re.compile(rule["todo"]), "todo_linked": re.compile(rule["todo_linked"]),
            "url": re.compile(rule["url"]), "legal": re.compile(rule["legal"]),
        }
    except (KeyError, TypeError, AttributeError, re.error) as e:
        raise RuleError(f"comment rule: {type(e).__name__}: {e}") from None


def load_rule(path=RULE_FILE):
    """RULE_FILE read (RuleError when it is not format RULE_FORMAT or its patterns do not compile)."""
    with open(path, encoding="utf-8") as f:
        rule = json.load(f)
    if not isinstance(rule, dict) or rule.get("format") != RULE_FORMAT:
        raise RuleError(f"format {RULE_FORMAT} expected")
    _compiled(rule, "owner/name")
    return rule


def _rules(rule, repo):
    if rule is not None:
        return _compiled(rule, repo)
    key = (repo or "").lower()
    if key not in _RULES:
        _RULES[key] = _compiled(load_rule(), repo)
    return _RULES[key]


# --- reading one line ------------------------------------------------------------------------------------------------

_REGEX_BEFORE = "(,=:[!&|?{};"
_PY_DEF = re.compile(r"^\s*(?:async\s+)?(?:def|class)\b")
_PY_STR = re.compile(r"([rRbBuUfF]{0,2})('''|\"\"\"|'|\")")


class _State:
    """Where a side of a hunk is between lines: None (code), ("block", doc, end), ("str", delim, raw) — a string that
    goes on, ("docstr", delim, raw) — a Python docstring that goes on."""

    __slots__ = ("open", "prev")

    def __init__(self):
        self.open = None
        self.prev = None          # python: the last line with code (docstring position)


def _string_end(line, i, delim, raw):
    """The index after the string's closing `delim` from line[i:], or -1 when it goes on past the line."""
    while i < len(line):
        if not raw and line[i] == "\\":
            i += 2
            continue
        if line.startswith(delim, i):
            return i + len(delim)
        i += 1
    return -1


def _regex_end(line, i):
    """The index after a regex literal starting at line[i] == '/', or len(line) (an approximation)."""
    j, klass = i + 1, False
    while j < len(line):
        c = line[j]
        if c == "\\":
            j += 2
            continue
        if c == "[":
            klass = True
        elif c == "]":
            klass = False
        elif c == "/" and not klass:
            return j + 1
        j += 1
    return len(line)


def _c_like(lang, line, st):
    """(code, [(doc?, text)]) of one line of TS / Dart, `st` carried."""
    code, out, i, n = False, [], 0, len(line)
    last = ""                                        # the last code character (regex literal context)
    while i < n:
        if st.open is not None and st.open[0] == "block":
            end = line.find("*/", i)
            out.append((st.open[1], line[i:end if end >= 0 else n]))
            if end < 0:
                return code, out
            st.open, i = None, end + 2
            continue
        if st.open is not None and st.open[0] == "str":
            end = _string_end(line, i, st.open[1], st.open[2])
            code = True
            if end < 0:
                return code, out
            st.open, i, last = None, end, "'"
            continue
        c = line[i]
        if c.isspace():
            i += 1
            continue
        if line.startswith("//", i):
            doc = lang == "dart" and line.startswith("///", i) and not line.startswith("////", i)
            out.append((doc, line[i + (3 if doc else 2):]))
            return code, out
        if line.startswith("/*", i):
            doc = line.startswith("/**", i) and not line.startswith("/**/", i)
            st.open = ("block", doc, "*/")
            i += 3 if doc else 2
            continue
        code = True
        if lang == "dart" and c in "'\"":
            raw = i > 0 and line[i - 1] in "rR" and (i < 2 or not (line[i - 2].isalnum() or line[i - 2] == "_"))
            delim = c * 3 if line.startswith(c * 3, i) else c
            end = _string_end(line, i + len(delim), delim, raw)
            if end < 0:
                if len(delim) == 3:
                    st.open = ("str", delim, raw)
                return code, out
            i, last = end, "'"
            continue
        if lang == "ts" and c in "'\"`":
            end = _string_end(line, i + 1, c, False)
            if end < 0:
                if c == "`":
                    st.open = ("str", "`", False)
                return code, out
            i, last = end, "'"
            continue
        if lang == "ts" and c == "/" and (last == "" or last in _REGEX_BEFORE):
            i, last = _regex_end(line, i), "/"
            continue
        last = c
        i += 1
    return code, out


def _python(line, st, first):
    """(code, [(doc?, text)]) of one Python line. `first`: the side's hunk starts at line 1 and no code came yet."""
    code, out, i, n = False, [], 0, len(line)
    while i < n:
        if st.open is not None:
            kind, delim, raw = st.open
            end = _string_end(line, i, delim, raw)
            if kind == "docstr":
                out.append((True, line[i:end - len(delim) if end >= 0 else n]))
            else:
                code = True
            if end < 0:
                return code, out
            st.open, i = None, end
            continue
        c = line[i]
        if c.isspace():
            i += 1
            continue
        if c == "#":
            out.append((False, line[i + 1:]))
            return code, out
        m = _PY_STR.match(line, i)
        if m and (m.group(1) == "" or not (i > 0 and (line[i - 1].isalnum() or line[i - 1] == "_"))):
            prefix, delim = m.groups()
            raw = "r" in prefix.lower()
            start = m.end()
            at_statement = not code and not line[:i].strip()
            doc = len(delim) == 3 and at_statement and not prefix.lower().replace("r", "") and (
                (st.prev is not None and _PY_DEF.match(st.prev) and st.prev.rstrip().endswith(":"))
                or (st.prev is None and first))
            end = _string_end(line, start, delim, raw)
            if doc:
                out.append((True, line[start:end - 3 if end >= 0 else n]))
            else:
                code = True
            if end < 0:
                if len(delim) == 3:
                    st.open = ("docstr" if doc else "str", delim, raw)
                return code, out
            i = end
            continue
        code = True
        i += 1
    return code, out


_ASTRO_OPEN = (("{/*", False, "*/}"), ("/**", True, "*/"), ("/*", False, "*/"), ("<!--", False, "-->"))


def _astro(line, st):
    """(code, [(doc?, text)]) of one Astro line — comments at the line's start only (module text)."""
    s = line.lstrip()
    if st.open is None:
        if not s:
            return False, []
        if s.startswith("//"):
            return False, [(False, s[2:])]
        for token, doc, end in _ASTRO_OPEN:
            if s.startswith(token) and not (token == "/**" and s.startswith("/**/")):
                st.open, s = ("block", doc, end), s[len(token):]
                break
        else:
            return True, []
    _, doc, end = st.open
    at = s.find(end)
    if at < 0:
        return False, [(doc, s)]
    st.open = None
    return bool(s[at + len(end):].strip()), [(doc, s[:at])]


def _read(lang, line, st, first):
    if lang == "python":
        got = _python(line, st, first)
        if got[0]:
            st.prev = line
        return got
    if lang == "astro":
        return _astro(line, st)
    return _c_like(lang, line, st)


def _starts_inside(lang, side):
    """True when the first non-blank line of a hunk side reads as a block comment's middle (module text)."""
    if lang == "python":
        return False
    for t in side:
        s = t.strip()
        if not s:
            continue
        return s.startswith("*") and not (s.startswith("*/") and s[2:].strip())
    return False


# --- judging one comment line ----------------------------------------------------------------------------------------

def _strong(text, r):
    """The rule of the first task-tracking pattern in a comment's text, or None (rule `tracking_strong`)."""
    linked_todo = bool(r["todo"].search(text)) and bool(r["todo_linked"].search(text))
    for name, rx in r["strong"]:
        if name == "issue-url" and linked_todo:
            continue
        if rx.search(text):
            return name
    if linked_todo:
        return None
    bare = r["url"].sub(" ", text)
    for m in r["issue_hash"].finditer(bare):
        if len(m.group(1)) not in r["colors"]:
            return "issue-number"
    for m in r["ticket"].finditer(bare):
        if m.group(1) not in r["ticket_not"]:
            return "ticket-key"
    return None


def _weak(text, r):
    s = _body(text)
    for name, rx in r["weak"]:
        if rx.search(s):
            return name
    return None


def _body(text):
    """A comment line's text without a block's leading `*`."""
    s = text.strip()
    return s[1:].strip() if s.startswith("*") and not s.startswith("*/") else s


_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"|`[^`]*`")


def _commented_out(text, r):
    s = _body(text)
    if not s or r["todo"].search(s) or r["url"].search(s):
        return False
    bare = _QUOTED.sub("", s)
    if r["co_scripts"].search(bare) or r["co_words"].search(bare):
        return False                                    # prose (rule `commented_out`)
    start = next((k for k in r["co_starts"] if s.startswith(k)), None)
    if start is not None and start.endswith(" ") and not r["co_after"].match(s[len(start):]):
        start = None
    return (start is not None or s.endswith(r["co_ends"])) and any(c in s for c in r["co_contains"])


def _suppression(text, r):
    """(rule, has a reason of its own) of a suppression directive in a comment's text, or None."""
    s = text.strip()
    for name, rx in r["suppress"]:
        if rx.search(s):
            if name == "eslint":
                return name, bool(r["eslint_reason"].search(s))
            if name == "ts":
                return name, bool(r["ts_reason"].search(s))
            return name, False
    return None


def _todo_unlinked(text, r):
    return bool(r["todo"].search(text)) and not r["todo_linked"].search(text)


# --- the measurement -------------------------------------------------------------------------------------------------

def _part():
    return {"code": 0, "doc": 0, "impl": 0, "trailing": 0, "legal": 0, "ratio": None, "removed_doc": 0,
            "removed_impl": 0, "tracking": {"strong": 0, "weak": 0}, "commented_out": 0,
            "suppressions": {"count": 0, "without_reason": 0}, "todo": {"count": 0, "unlinked": 0}}


def _side_lines(lang, hunk, start, keep, first):
    """[(index in hunk, tag, text, code, comments)] of one side of a hunk (`keep` = the tags of that side)."""
    side = [(k, tag, t) for k, (tag, t) in enumerate(hunk) if tag in keep]
    st = _State()
    if _starts_inside(lang, [t for _, _, t in side]):
        st.open = ("block", True, "*/")
    out = []
    for k, tag, t in side:
        code, found = _read(lang, t, st, first)
        out.append((k, tag, t, code, found))
    return out


def measure(diff_text, is_test=None, repo=None, rule=None):
    """The numbers of one patch text (module text). `is_test(path)` → True for a test file (None: no file is);
    `repo` = owner/name (its Issue / PR URLs are tracking); `rule` = a rule object instead of RULE_FILE."""
    r = _rules(rule, repo)
    parts = {"prod": _part(), "test": _part()}
    shown = {k: [] for k in SHOWN_KINDS}
    files, unread, langs = 0, 0, {}

    def show(kind, path, line, name, text):
        if len(shown[kind]) < SHOWN_MAX:
            shown[kind].append({"path": path, "line": line, "rule": name, "text": " ".join(_body(text).split())[:SHOWN_CHARS]})

    for fp in complexity.parse(diff_text):
        if fp.binary or fp.status == "deleted" or fp.path.startswith(r["left_out"]):
            continue
        if complexity.kind_of(fp.path, fp.head()) in ("generated", "text"):
            continue
        base = fp.path.rsplit("/", 1)[-1]
        lang = COMMENT_LANGS.get(base[base.rfind("."):].lower() if base.rfind(".") > 0 else "")
        if lang is None:
            unread += bool(fp.added())
            continue
        files += 1
        langs[lang] = langs.get(lang, 0) + 1
        p = parts["test" if is_test is not None and is_test(fp.path) else "prod"]
        for start, h in zip(fp.starts, fp.hunks):
            for _, tag, t, code, found in _side_lines(lang, h, start, ("-", " "), start <= 1):
                if tag == "-" and t.strip() and not code and found:
                    p["removed_doc" if any(d for d, _ in found) else "removed_impl"] += 1
            n, prev_comment = start - 1, False
            for _, tag, t, code, found in _side_lines(lang, h, start, ("+", " "), start <= 1):
                n += 1
                if tag != "+" or not t.strip():
                    prev_comment = False
                    continue
                text = " ".join(c for _, c in found)
                doc = bool(found) and all(d for d, _ in found)
                if code:
                    p["code"] += 1
                    p["trailing"] += any(not d for d, _ in found)
                elif not found:
                    p["code"] += 1                                  # a line inside a multi-line string
                elif doc:
                    p["doc"] += 1
                elif r["legal"].search(text):
                    p["legal"] += 1
                else:
                    p["impl"] += 1
                if not found:
                    prev_comment = False
                    continue
                name = _strong(text, r)
                if name:
                    p["tracking"]["strong"] += 1
                    show("tracking_strong", fp.path, n, name, text)
                name = _weak(text, r)
                if name:
                    p["tracking"]["weak"] += 1
                    show("tracking_weak", fp.path, n, name, text)
                shaped = not code and not doc and _commented_out(text, r)
                if shaped:
                    p["commented_out"] += 1
                    show("commented_out", fp.path, n, "code-shaped", text)
                sup = _suppression(text, r)
                if sup:
                    p["suppressions"]["count"] += 1
                    if not sup[1] and not prev_comment:
                        p["suppressions"]["without_reason"] += 1
                        show("without_reason", fp.path, n, sup[0], text)
                if r["todo"].search(text):
                    p["todo"]["count"] += 1
                    if _todo_unlinked(text, r):
                        p["todo"]["unlinked"] += 1
                        show("todo_unlinked", fp.path, n, "todo", text)
                prev_comment = not code and sup is None and not shaped
    for p in parts.values():
        lines = p["code"] + p["doc"] + p["impl"]
        p["ratio"] = round((p["doc"] + p["impl"]) / lines, 4) if lines else None
    return {"format": FORMAT, "files": files, "unread_files": unread, "langs": dict(sorted(langs.items())),
            "prod": parts["prod"], "test": parts["test"], "shown": shown}


def row(diff_text, is_test=None, repo=None, rule=None):
    """{kind, status ok, …measure()} — or {kind, status failed, error}: never raises."""
    try:
        return {"kind": KIND, "status": OK, **measure(diff_text, is_test, repo, rule)}
    except Exception as e:  # noqa: BLE001 — a measurement that fails is disclosed as such, the engine goes on
        return {"kind": KIND, "status": FAILED, "error": f"{type(e).__name__}: {e}"[:ERROR_CHARS]}


FACT_LINES = ("tracking_strong", "commented_out", "without_reason")
"""The `shown` lists fact_text names line by line — the expected-0 counts and suppressions without a reason (review Q4,
Q5) — at most SHOWN_MAX together."""
_FACT_WORDS = {"tracking_strong": "tracking", "commented_out": "commented-out", "without_reason": "no reason"}


def _pct(part):
    return f"{100 * part['ratio']:.1f}%" if part["ratio"] is not None else "—"


def fact_text(row):
    """The review's fact of an ok row (module text): the numbers in one line, then the lines to look at. None for a
    row that is not ok."""
    if not isinstance(row, dict) or row.get("status") != OK:
        return None
    p, t = row["prod"], row["test"]
    out = [f"approximate counts of the comments the branch adds — production: doc {p['doc']}, implementation "
           f"{p['impl']} lines beside {p['code']} code lines ({_pct(p)}), {p['trailing']} trailing, removed doc "
           f"{p['removed_doc']} / implementation {p['removed_impl']}; tests: doc {t['doc']}, implementation {t['impl']}, "
           f"removed {t['removed_doc'] + t['removed_impl']}. Expected 0: task-tracking metadata "
           f"{p['tracking']['strong'] + t['tracking']['strong']}, commented-out code "
           f"{p['commented_out'] + t['commented_out']}. Suppressions without a reason "
           f"{p['suppressions']['without_reason'] + t['suppressions']['without_reason']}, TODOs without an owner or "
           f"link {p['todo']['unlinked'] + t['todo']['unlinked']}."]
    lines = [(k, e) for k in FACT_LINES for e in row["shown"].get(k) or ()][:SHOWN_MAX]
    if lines:
        out.append("Look at: " + "; ".join(f"[{_FACT_WORDS[k]} {e['rule']}] {e['path']}:{e['line']} `{e['text']}`"
                                           for k, e in lines))
    if row.get("unread_files"):
        out.append(f"{row['unread_files']} code file(s) of other languages not read.")
    return " ".join(out)
