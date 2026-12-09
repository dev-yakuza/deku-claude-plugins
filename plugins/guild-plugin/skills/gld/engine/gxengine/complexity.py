"""1.2.0 M6: complexity — approximate, language-agnostic complexity numbers of one diff (design/guild/24-redesign/v120/
plan-1-2.md §3.1 M6; 1.2.0-direction '코드 이해 가능성': the engine measures the complexity change and discloses it;
the baseline is engine PRs against the people's code).

`measure(diff_text, is_test=None)` reads the patch text of one `git diff` (any range, default 3 context lines, `-M`
or not) and returns plain numbers. Pure module: no git, no gxengine import, no file but its rule (D5, below), never
raises for a patch it cannot read (a file it cannot read is counted, never guessed). Nothing decides with it (D5
discloses it).

Every file of the patch gets one kind:

  kind        which files                                              what is counted
  binary      "Binary files … differ" / "GIT binary patch"             the file only
  generated   GENERATED_NAMES (lock files) · GENERATED_SUFFIXES        the file only
              (.g.dart, .freezed.dart, .min.js, …) · a GENERATED_DIR
              part · GENERATED_MARK in its first GENERATED_HEAD lines
  dart, ts,   LANGS (by suffix)                                        lines, functions and classes, nesting,
  python                                                               duplication
  code        CODE_SUFFIXES (other source languages)                   lines, nesting, duplication (no functions)
  text        everything else (prose, data, config)                    lines only (`text`)

A code file (dart, ts, python, code) is in `test` when `is_test(path)` says so (the caller's judgment — measure
passes policy.paths' name rule), else in `prod`. Each of the two parts:

  files / files_new      code files changed / added
  added / removed        '+' / '-' lines (blank lines included, as git counts them)
  functions / classes    added lines that open a function / a class-like type (FUNCTION_TABLE: per language)
  function_lengths       for each added function: its non-blank lines on the new side — from the opening line
                         to the first later line indented no deeper than it (included when it closes: `}`, `)`,
                         `]`; the walk goes on when that line opens again: `}) async {`, `) -> int:`), or the end of
                         its hunk
  max_depth              the deepest nesting of an added code line — its indent ÷ the file's indent unit (INDENT:
                         2 for dart / ts, 4 for python, for `code` 4 when every indent is a multiple of 4, else 2;
                         a tab is one level)
  depth_sum / depth_lines   Σ depth and the number of the added code lines measured (mean = sum / lines)
  deep_lines             added code lines at DEEP_DEPTH or deeper
  dup_lines              added code lines inside a window of DUP_WINDOW consecutive non-trivial added lines that
                         appears twice or more in this diff's part (trivial: blank, comment-only, an import line,
                         fewer than two word characters — `});`). Repetition inside the change only: a copy of code
                         the base already has is not seen

A code line for depth and duplication is an added line that is not blank and not comment-only.

1.2.0 D5 — the judgment (1.2.0-direction '코드 이해 가능성': disclosed, a large one judged by the leader, never
blocked). `judge(summary(measure(…)), repo)` compares a branch's production numbers with the lines of RULE_FILE
(data/measure/complexity-rule.json — the repository's baseline lines, or the absolute ones): METRICS of the change, the
ones that reach their line (`over`), `large` when at least `min_over` do. `row(diff_text, is_test, repo)` measures and
judges in one call and never raises (status failed with the error). The only file it reads is RULE_FILE.

1.2.0 D5 extension (plan-4-5 「추가 반영」, ideas/2026-12-04-list-of-slop: MacGyver class, disposable abstraction,
load-bearing façade) — `reach(diff_text, is_test, hits)`: where the functions and classes the branch adds to its
production code are used. Disclosed, never judged: the leader and the reviewer read it.

  names       the added production lines of REACH_LANGS (the function / class table languages above) that open a
              function or a class-like type (opens_function / opens_class), by declared name (declared_name). Left
              out (`skipped`): a declaration right under an annotation / decorator line (`@override`, `@app.route` —
              the framework calls it), a Python dunder, a name of one character, an indented Dart / TS callable whose
              name starts upper case (a constructor). A name declared twice in the change is one name.
  references  `hits(names)` — the caller's: {name: [(path, line, text)]}, the lines of the branch's tree where the
              name stands as a word (codequery.word_hits — gldq's grep, secrets left out). A line counts when its
              file is source code (REACH_SOURCES — not a document, data or a generated file) and it is not one of
              the name's own declaration lines, comment-only or an import / export line; a line is one reference
              however often it names it.
  single      one production reference (`prod` 1) — a function or class used in one place
  test_only   no production reference and at least one in a test file (`is_test`) — code only the tests hold up
  unknown     production code files of other languages (CODE_SUFFIXES) the branch adds lines to: no table reads
              them, nothing is said about them (counted, never disclosed)

Approximate by design: a word match counts a same-named other symbol (fewer findings, never more) and a framework
that calls by reflection or by name in data is not seen (a test-only finding can be such a callback). At most
REACH_NAMES_MAX names are looked up (the rest `truncated`), at most REACH_SHOWN of each list kept.
`row(…, hits=)` adds the result as the row's `reach` (status ok) or {status failed, error}; without `hits` the row is
the row of before.
"""

import json
import os
import re
import statistics

FORMAT = 1

LANGS = {".dart": "dart", ".ts": "ts", ".tsx": "ts", ".mts": "ts", ".cts": "ts", ".js": "ts", ".jsx": "ts",
         ".mjs": "ts", ".cjs": "ts", ".py": "python"}
"""Languages with a function / class table. JavaScript is read with the TypeScript table (a subset of its forms)."""
CODE_SUFFIXES = (".kt", ".kts", ".java", ".swift", ".m", ".mm", ".h", ".c", ".cc", ".cpp", ".cxx", ".hpp", ".go",
                 ".rs", ".rb", ".php", ".cs", ".scala", ".sh", ".bash", ".zsh", ".astro", ".vue", ".svelte", ".gs",
                 ".lua", ".pl", ".r", ".sql")
"""Other source languages: line, nesting and duplication numbers only."""
GENERATED_NAMES = ("pubspec.lock", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
                   "bun.lockb", "podfile.lock", "gemfile.lock", "poetry.lock", "uv.lock", "pipfile.lock",
                   "cargo.lock", "go.sum", "composer.lock", "package.resolved", "flake.lock")
GENERATED_SUFFIXES = (".g.dart", ".freezed.dart", ".mocks.dart", ".gr.dart", ".pb.dart", ".pbenum.dart",
                      ".pbjson.dart", ".pbserver.dart", ".pbgrpc.dart", ".min.js", ".min.css", ".js.map", ".css.map",
                      ".pb.go", "_pb2.py", "_pb2_grpc.py", ".generated.ts", ".d.ts.map")
GENERATED_DIRS = ("generated", "__generated__", ".dart_tool", "node_modules", "vendor")
GENERATED_MARK = re.compile(r"GENERATED CODE|DO NOT (?:EDIT|MODIFY)|@generated|auto-?generated|Code generated by",
                            re.IGNORECASE)
GENERATED_HEAD = 5
"""GENERATED_MARK is looked for in the file's first lines this many (a hunk at line 1 only: a modified file's added
"do not edit" comment in the middle is not a generated file)."""

INDENT = {"dart": 2, "ts": 2, "python": 4}
DEEP_DEPTH = 6
DUP_WINDOW = 4
LONG_FUNCTION = 50
"""A new function this long (non-blank lines) or longer is counted in `long_functions` of the summary."""

COMMENT_RE = re.compile(r"^\s*(//|#|\*|/\*|\*/|<!--|-->|\"\"\"|''')")
IMPORT_RE = re.compile(r"^\s*(import\b|export\s+\*|export\s+\{[^}]*\}\s+from\b|from\s+\S+\s+import\b|part\s+(of\s+)?'|"
                       r"library\b|require\(|#include\b|using\s+[\w.]+;|package\s+[\w.]+;?$)")
WORD2_RE = re.compile(r"\w\w")

# --- the function / class table ---------------------------------------------------------------------------------------

PY_FUNC = re.compile(r"^\s*(?:async\s+)?def\s+[A-Za-z_]\w*\s*\(")
PY_CLASS = re.compile(r"^\s*class\s+[A-Za-z_]\w*\s*[(:]")
DART_CLASS = re.compile(r"^\s*(?:(?:abstract|sealed|base|final|interface)\s+)*"
                        r"(?:class|mixin(?:\s+class)?|enum|extension(?:\s+type)?)\s+[A-Za-z_$][\w$]*")
TS_CLASS = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:class|interface|enum)\s+"
                      r"[A-Za-z_$][\w$]*")
DART_GETTER = re.compile(r"^\s*(?:static\s+)?[\w$<>?,\[\]. ]+\s+get\s+[A-Za-z_$][\w$]*\s*(?:async\s*)?(?:\{|=>)")
TS_ARROW = re.compile(r"^\s*(?:export\s+)?(?:(?:const|let|var)\s+|(?:(?:public|private|protected|static|readonly)\s+)+)?"
                      r"[A-Za-z_$][\w$]*\s*(?::[^=]+)?=\s*(?:async\s+)?"
                      r"(?:function\b|\([^()]*\)\s*(?::\s*[^=]+?)?\s*=>|[A-Za-z_$][\w$]*\s*=>|\(\s*$)")
TS_ARROW_OPEN = re.compile(r"=\s*async\s+\(\s*$")
"""A multi-line arrow head: only `= async (` — a bare `= (` is as often a parenthesized expression (JSX)."""
CALLABLE_HEAD = re.compile(r"(?P<pre>(?:[\w$<>?,\[\]. *]+?\s+)?)(?P<name>[A-Za-z_$][\w$.]*)\s*(?:<[^()]*>)?\s*\(")
CONTROL = frozenset(("if", "for", "while", "switch", "catch", "return", "else", "do", "try", "await", "throw", "new",
                     "yield", "case", "default", "assert", "super", "this", "with", "typeof", "delete", "in", "of",
                     "is", "as", "rethrow", "finally", "elif", "except", "lambda", "not", "and", "or", "print"))
CONST_ONLY = frozenset(("const", "new", "export", "default"))
"""A head of only these words before `Name(` is a call in an expression (`const Padding(`, `export default
defineConfig(`), not a declaration (a declared constructor with a body has no `const`)."""
OPENS = ("{", "(", "[", ":", "=>")
CLOSERS = ("}", ")", "]")

FUNCTION_TABLE = {
    "python": "def (async def) …(",
    "dart": "<type or modifier> name(…) { / => / multi-line `(` · <type> get name { / => · an indented name(…) {",
    "ts": "function name( · const name = (…) => / function · <modifier> name(…) { · an indented name(…) {",
}
CLASS_TABLE = {"python": "class Name( / :", "dart": "class · mixin · enum · extension · extension type",
               "ts": "class · interface · enum"}


def _matching_paren(s, i):
    """The index of the `)` closing the `(` at s[i], or None (strings are not read: an approximation)."""
    depth = 0
    for j in range(i, len(s)):
        c = s[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j
    return None


def opens_function(lang, line):
    """True when `line` (an added line) opens a function in the language's table (FUNCTION_TABLE)."""
    if lang == "python":
        return bool(PY_FUNC.match(line))
    if lang not in ("dart", "ts"):
        return False
    s = line.strip()
    if not s or s[0] in ".?@})]<*/#'\"`" or COMMENT_RE.match(s):
        return False
    first = re.match(r"[A-Za-z_$][\w$]*", s)
    if first and first.group(0) in CONTROL:
        return False
    if lang == "dart" and DART_GETTER.match(s):
        return True
    if lang == "ts":
        if re.match(r"(?:export\s+)?(?:default\s+)?(?:async\s+)?function\b", s):
            return True
        if TS_ARROW.match(s) and ("=>" in s or "function" in s or TS_ARROW_OPEN.search(s)):
            return True
    m = CALLABLE_HEAD.match(s)
    if not m:
        return False
    pre = m.group("pre").split()
    if m.group("name") in CONTROL or any(w in CONTROL for w in pre) or (pre and all(w in CONST_ONLY for w in pre)):
        return False
    open_at = m.end() - 1
    close_at = _matching_paren(s, open_at)
    if close_at is None:                                       # a signature over several lines
        return bool(pre) and s.endswith(("(", "({", "(["))
    rest = s[close_at + 1:].strip()
    if re.match(r"(?:async\*?|sync\*)?\s*(?::\s*[^={;]+?)?\s*(?:\{|=>)", rest):
        return bool(pre) or (_lead(line) != "" and s.endswith(("{", "}")) and not rest.startswith("=>"))
    return False


def opens_class(lang, line):
    if lang == "python":
        return bool(PY_CLASS.match(line))
    if lang == "dart":
        return bool(DART_CLASS.match(line))
    if lang == "ts":
        return bool(TS_CLASS.match(line))
    return False


# --- reading the patch ----------------------------------------------------------------------------------------------

def unquote(s):
    """A path as git prints it: C-quoted ("…", ASCII with \\ escapes and octal bytes) or plain."""
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            return s[1:-1].encode("ascii").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except (UnicodeError, ValueError):
            return s[1:-1]
    return s


def _side(raw, prefix):
    raw = raw.rstrip("\r")
    if "\t" in raw and not raw.startswith('"'):
        raw = raw.split("\t", 1)[0]
    if raw == "/dev/null":
        return None
    p = unquote(raw)
    return p[len(prefix):] if p.startswith(prefix) else p


HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class FilePatch:
    """One file of a patch: path (new side, old for a deletion), old, status, binary, hunks = [[(tag, text)]]
    where tag is '+', '-' or ' ', starts = the new-side first line number of each hunk."""

    __slots__ = ("path", "old", "status", "binary", "hunks", "starts", "_header")

    def __init__(self, header):
        self._header = header
        self.path = self.old = None
        self.status = "modified"
        self.binary = False
        self.hunks = []
        self.starts = []

    def head(self):
        """The first new-side lines of the file when a hunk starts at line 1 (else none)."""
        for start, h in zip(self.starts, self.hunks):
            if start <= 1:
                return [t for tag, t in h if tag != "-"][:GENERATED_HEAD]
        return []

    def added(self):
        return [t for h in self.hunks for tag, t in h if tag == "+"]

    def removed(self):
        return [t for h in self.hunks for tag, t in h if tag == "-"]


def _header_path(rest):
    """`a/P b/P` of a `diff --git` line → P when both sides are the same, else None."""
    if rest.startswith('"'):
        return None
    n = len(rest)
    if (n - 5) % 2:
        return None
    p = rest[2:2 + (n - 5) // 2]
    return p if rest == f"a/{p} b/{p}" else None


def parse(diff_text):
    """[FilePatch] of a patch text. Hunk lines are read by the counts of their `@@` header, so a removed line that
    looks like a header (`--- x`) is still a line."""
    files = []
    cur = None
    left = [0, 0]
    for raw in (diff_text or "").split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        if cur is not None and cur.hunks and (left[0] > 0 or left[1] > 0):
            tag = line[:1]
            if tag in ("+", "-", " ") or line == "":
                text = line[1:]
                tag = tag or " "
                cur.hunks[-1].append((tag, text))
                if tag != "+":
                    left[0] -= 1
                if tag != "-":
                    left[1] -= 1
                continue
            if line.startswith("\\"):
                continue
            left = [0, 0]
        if line.startswith("diff --git "):
            cur = FilePatch(_header_path(line[len("diff --git "):]))
            cur.path = cur._header
            files.append(cur)
            continue
        if cur is None:
            continue
        m = HUNK_RE.match(line)
        if m:
            cur.hunks.append([])
            cur.starts.append(int(m.group(2)))
            left = [int(m.group(1)) if m.group(1) is not None else 1, int(m.group(3)) if m.group(3) is not None else 1]
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("new file mode"):
            cur.status = "added"
        elif line.startswith("deleted file mode"):
            cur.status = "deleted"
        elif line.startswith("rename from ") or line.startswith("copy from "):
            cur.old = unquote(line.split(" ", 2)[2])
            cur.status = "renamed"
        elif line.startswith("rename to ") or line.startswith("copy to "):
            cur.path = unquote(line.split(" ", 2)[2])
            cur.status = "renamed"
        elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            cur.binary = True
        elif line.startswith("--- "):
            old = _side(line[4:], "a/")
            if old is not None:
                cur.old = cur.old or old
        elif line.startswith("+++ "):
            new = _side(line[4:], "b/")
            if new is not None:
                cur.path = new
            elif cur.old is not None:
                cur.path = cur.old
    for f in files:
        if f.path is None:
            f.path = f.old
    return files


# --- judging one file ------------------------------------------------------------------------------------------------

def kind_of(path, head=()):
    """binary is the caller's (the patch says so); here: generated / dart / ts / python / code / text. `head` = the
    file's first lines (FilePatch.head) — GENERATED_MARK is looked for only there."""
    p = (path or "").replace("\\", "/")
    low = p.lower()
    base = low.rsplit("/", 1)[-1]
    parts = low.split("/")[:-1]
    if base in GENERATED_NAMES or low.endswith(GENERATED_SUFFIXES) or any(d in parts for d in GENERATED_DIRS):
        return "generated"
    if any(GENERATED_MARK.search(t) for t in list(head)[:GENERATED_HEAD]):
        return "generated"
    dot = base.rfind(".")
    suffix = base[dot:] if dot > 0 else ""
    if suffix in LANGS:
        return LANGS[suffix]
    if suffix in CODE_SUFFIXES:
        return "code"
    return "text"


def _lead(text):
    n = len(text) - len(text.lstrip(" \t"))
    return text[:n]


def _unit(lang, hunks):
    if lang in INDENT:
        return INDENT[lang]
    widths = [len(_lead(t)) for h in hunks for tag, t in h if tag != "-" and t.strip() and "\t" not in _lead(t)]
    widths = [w for w in widths if w]
    return 4 if widths and all(w % 4 == 0 for w in widths) else 2


def _depth(text, unit):
    lead = _lead(text)
    tabs = lead.count("\t")
    return tabs + (len(lead) - tabs) // unit


def _code_line(text):
    return bool(text.strip()) and not COMMENT_RE.match(text)


def _trivial(text):
    return not _code_line(text) or bool(IMPORT_RE.match(text)) or not WORD2_RE.search(text)


def _function_length(new_side, i):
    """Non-blank lines of the function opened at new_side[i] (see the module text)."""
    start = len(_lead(new_side[i][1]).expandtabs(4))
    n = 1
    for _, t in new_side[i + 1:]:
        s = t.strip()
        if not s:
            continue
        if len(_lead(t).expandtabs(4)) > start:
            n += 1
            continue
        if s.startswith(CLOSERS) and len(_lead(t).expandtabs(4)) == start:
            n += 1
            if s.endswith(OPENS):
                continue
        break
    return n


def _file_numbers(fp, lang, unit):
    out = {"functions": 0, "classes": 0, "function_lengths": [], "max_depth": 0, "depth_sum": 0, "depth_lines": 0,
           "deep_lines": 0}
    for h in fp.hunks:
        new_side = [(tag, t) for tag, t in h if tag != "-"]
        for i, (tag, t) in enumerate(new_side):
            if tag != "+":
                continue
            if _code_line(t):
                d = _depth(t, unit)
                out["max_depth"] = max(out["max_depth"], d)
                out["depth_sum"] += d
                out["depth_lines"] += 1
                if d >= DEEP_DEPTH:
                    out["deep_lines"] += 1
            if opens_class(lang, t):
                out["classes"] += 1
            elif opens_function(lang, t):
                out["functions"] += 1
                out["function_lengths"].append(_function_length(new_side, i))
    return out


def _runs(fp):
    """Runs of consecutive added lines (a context or removed line ends one), trivial lines dropped."""
    out = []
    for h in fp.hunks:
        cur = []
        for tag, t in h:
            if tag == "+":
                if not _trivial(t):
                    cur.append(" ".join(t.split()))
            elif cur:
                out.append(cur)
                cur = []
        if cur:
            out.append(cur)
    return out


def _dup_lines(runs_by_file):
    """Added lines inside a window of DUP_WINDOW lines that appears twice or more (module text)."""
    return len(_dup_marked(runs_by_file))


def _dup_marked(runs_by_file):
    """The (file index, run index, line index) of every duplicated line (_dup_lines counts them; per_file splits them
    by file)."""
    seen = {}
    for fi, runs in enumerate(runs_by_file):
        for ri, run in enumerate(runs):
            for k in range(len(run) - DUP_WINDOW + 1):
                seen.setdefault(tuple(run[k:k + DUP_WINDOW]), []).append((fi, ri, k))
    marked = set()
    for where in seen.values():
        if len(where) < 2:
            continue
        for fi, ri, k in where:
            for j in range(k, k + DUP_WINDOW):
                marked.add((fi, ri, j))
    return marked


def _part():
    return {"files": 0, "files_new": 0, "added": 0, "removed": 0, "functions": 0, "classes": 0,
            "function_lengths": [], "max_depth": 0, "depth_sum": 0, "depth_lines": 0, "deep_lines": 0,
            "dup_lines": 0}


def measure(diff_text, is_test=None):
    """The numbers of one patch text (module text). `is_test(path)` → True for a test file (None: no file is)."""
    files = {"changed": 0, "new": 0, "deleted": 0, "renamed": 0, "binary": 0, "generated": 0}
    parts = {"prod": _part(), "test": _part()}
    runs = {"prod": [], "test": []}
    text = {"files": 0, "added": 0, "removed": 0}
    langs = {}
    for fp in parse(diff_text):
        files["changed"] += 1
        if fp.status in ("added", "deleted", "renamed"):
            files[{"added": "new"}.get(fp.status, fp.status)] += 1
        if fp.binary:
            files["binary"] += 1
            continue
        added, removed = fp.added(), fp.removed()
        lang = kind_of(fp.path, fp.head())
        if lang == "generated":
            files["generated"] += 1
            continue
        if lang == "text":
            text["files"] += 1
            text["added"] += len(added)
            text["removed"] += len(removed)
            continue
        part = "test" if is_test is not None and is_test(fp.path) else "prod"
        p = parts[part]
        p["files"] += 1
        p["files_new"] += fp.status == "added"
        p["added"] += len(added)
        p["removed"] += len(removed)
        langs[lang] = langs.get(lang, 0) + len(added)
        if fp.status == "deleted":
            continue
        got = _file_numbers(fp, lang, _unit(lang, fp.hunks))
        for k in ("functions", "classes", "depth_sum", "depth_lines", "deep_lines"):
            p[k] += got[k]
        p["function_lengths"] += got["function_lengths"]
        p["max_depth"] = max(p["max_depth"], got["max_depth"])
        runs[part].append(_runs(fp))
    for part in parts:
        parts[part]["dup_lines"] = _dup_lines(runs[part])
    return {"format": FORMAT, "files": files, "prod": parts["prod"], "test": parts["test"], "text": text,
            "added_by_lang": dict(sorted(langs.items()))}


def summary(m):
    """The scalar numbers of a measure() result, one row per diff (engine.py metrics complexity)."""
    p, t = m["prod"], m["test"]
    lengths = p["function_lengths"]
    return {
        "files": m["files"]["changed"], "files_new": m["files"]["new"],
        "files_binary": m["files"]["binary"], "files_generated": m["files"]["generated"],
        "prod_added": p["added"], "prod_removed": p["removed"], "prod_files": p["files"],
        "prod_files_new": p["files_new"],
        "functions": p["functions"], "classes": p["classes"],
        "function_len_max": max(lengths) if lengths else None,
        "function_len_median": statistics.median(lengths) if lengths else None,
        "long_functions": sum(1 for n in lengths if n >= LONG_FUNCTION),
        "max_depth": p["max_depth"] if p["depth_lines"] else None,
        "mean_depth": round(p["depth_sum"] / p["depth_lines"], 4) if p["depth_lines"] else None,
        "deep_lines": p["deep_lines"], "dup_lines": p["dup_lines"],
        "test_added": t["added"], "test_removed": t["removed"], "test_dup_lines": t["dup_lines"],
        "text_added": m["text"]["added"],
    }


def per_file(diff_text, is_test=None):
    """1.4.0 H1-1 (design/guild/24-redesign/v140/h1-method-health-design.md §2.1): measure()'s numbers split by file —
    {"files": [row], "skipped": {binary, generated, text, deleted}}. One row per code file (dart, ts, python, code)
    that is not deleted, in patch order: {path, kind, part (prod / test), status, added, removed, functions, classes,
    function_lengths, max_depth, depth_sum, depth_lines, deep_lines, dup_lines}. The duplicated lines are found in
    the whole part (prod or test) as measure() finds them and each is counted in its own file, so the rows of a part
    add up to measure()'s part (removed, files and files_new aside: a deleted file has no row). Given the diff of the
    empty tree against a commit, every line of the tree is added — the numbers of the whole tree (health scan). Pure."""
    skipped = {"binary": 0, "generated": 0, "text": 0, "deleted": 0}
    rows, runs = [], {"prod": [], "test": []}
    owner = {"prod": [], "test": []}
    for fp in parse(diff_text):
        if fp.binary:
            skipped["binary"] += 1
            continue
        lang = kind_of(fp.path, fp.head())
        if lang in ("generated", "text"):
            skipped[lang] += 1
            continue
        if fp.status == "deleted":
            skipped["deleted"] += 1
            continue
        part = "test" if is_test is not None and is_test(fp.path) else "prod"
        got = _file_numbers(fp, lang, _unit(lang, fp.hunks))
        row = {"path": fp.path, "kind": lang, "part": part, "status": fp.status, "added": len(fp.added()),
               "removed": len(fp.removed()), **got, "dup_lines": 0}
        rows.append(row)
        runs[part].append(_runs(fp))
        owner[part].append(row)
    for part in runs:
        for fi, _, _ in _dup_marked(runs[part]):
            owner[part][fi]["dup_lines"] += 1
    return {"files": rows, "skipped": skipped}


# --- 1.2.0 D5: the judgment ------------------------------------------------------------------------------------------

RULE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "measure",
                         "complexity-rule.json")
RULE_FORMAT = 1
KIND = "complexity-increase"
"""The disclosure row's kind (policy.disclosure.report `complexity`)."""
OK, FAILED = "ok", "failed"
BASELINE, ABSOLUTE = "baseline", "absolute"
ERROR_CHARS = 300


def _deep_per_100(s):
    return round(100 * s["deep_lines"] / s["prod_added"], 1) if s["prod_added"] else None


METRICS = {
    "deep_per_100": _deep_per_100,
    "max_depth": lambda s: s["max_depth"],
    "function_len_max": lambda s: s["function_len_max"],
    "dup_lines": lambda s: s["dup_lines"],
}
"""The judged metrics, each from a summary() row (RULE_FILE `metrics` names the same ones, in this order)."""


class RuleError(ValueError):
    """RULE_FILE (or a rule given) is not the shape judge() reads."""


def check_rule(rule):
    """`rule` when it has the shape judge() reads, else RuleError."""
    def lines_ok(entry, where):
        if not isinstance(entry, dict) or not isinstance(entry.get("basis"), str) or not isinstance(
                entry.get("lines"), dict) or set(entry["lines"]) != set(METRICS) or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 1 for v in entry["lines"].values()):
            raise RuleError(f"{where}: needs `basis` and a line >= 1 for each of {sorted(METRICS)}")
    if not isinstance(rule, dict) or rule.get("format") != RULE_FORMAT:
        raise RuleError(f"format {RULE_FORMAT} expected")
    if not isinstance(rule.get("metrics"), dict) or list(rule["metrics"]) != list(METRICS):
        raise RuleError(f"metrics: exactly {list(METRICS)}, in that order")
    for name, m in rule["metrics"].items():
        needs = m.get("needs", {}) if isinstance(m, dict) else None
        if not isinstance(needs, dict) or not set(needs) <= {"prod_added", "deep_lines"} or not all(
                isinstance(v, int) and v >= 0 for v in needs.values()):
            raise RuleError(f"metrics.{name}.needs: prod_added / deep_lines minimums only")
    mo = rule.get("min_over")
    if not isinstance(mo, int) or isinstance(mo, bool) or not 1 <= mo <= len(METRICS):
        raise RuleError(f"min_over: 1..{len(METRICS)}")
    lines_ok(rule.get("absolute"), "absolute")
    if not isinstance(rule.get("repos"), dict):
        raise RuleError("repos: an object")
    for slug, entry in rule["repos"].items():
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", slug):
            raise RuleError(f"repos: {slug!r} is not owner/name")
        lines_ok(entry, f"repos.{slug}")
    return rule


def load_rule(path=RULE_FILE):
    """RULE_FILE read and checked (RuleError / OSError / ValueError when it cannot be)."""
    with open(path, encoding="utf-8") as f:
        return check_rule(json.load(f))


def lines_for(rule, repo):
    """(basis BASELINE / ABSOLUTE, the entry) of `repo` (owner/name, any case; None: absolute)."""
    want = (repo or "").lower()
    for slug, entry in rule["repos"].items():
        if slug.lower() == want:
            return BASELINE, entry
    return ABSOLUTE, rule["absolute"]


def judge(s, repo=None, rule=None):
    """The disclosure row of one summary() `s` against `repo`'s lines: {kind, status ok, basis, source, metrics,
    lines, over, min_over, large, prod_added}. A metric without a value (no production line, no new function) or short
    of its `needs` is never over. Pure but for RULE_FILE when `rule` is None."""
    rule = load_rule() if rule is None else check_rule(rule)
    basis, entry = lines_for(rule, repo)
    values = {name: fn(s) for name, fn in METRICS.items()}
    over = []
    for name, value in values.items():
        needs = rule["metrics"][name].get("needs") or {}
        if value is None or any(s.get(k, 0) < n for k, n in needs.items()):
            continue
        if value >= entry["lines"][name]:
            over.append(name)
    return {"kind": KIND, "status": OK, "basis": basis, "source": entry["basis"], "metrics": values,
            "lines": dict(entry["lines"]), "over": over, "min_over": rule["min_over"],
            "large": len(over) >= rule["min_over"], "prod_added": s["prod_added"]}


def row(diff_text, is_test=None, repo=None, rule=None, hits=None):
    """judge(summary(measure(diff_text, is_test)), repo, rule) — or {kind, status failed, error}: never raises.
    With `hits` (the D5 extension) an ok row also has `reach` = reach(diff_text, is_test, hits), or {status failed,
    error} when that fails — the row's own numbers stand."""
    try:
        out = judge(summary(measure(diff_text, is_test)), repo, rule)
    except Exception as e:  # noqa: BLE001 — a measurement that fails is disclosed as such, the engine goes on
        return {"kind": KIND, "status": FAILED, "error": f"{type(e).__name__}: {e}"[:ERROR_CHARS]}
    if hits is not None:
        try:
            out["reach"] = reach(diff_text, is_test, hits)
        except Exception as e:  # noqa: BLE001 — as above: the lookup failing is disclosed, the numbers stay
            out["reach"] = {"status": FAILED, "error": f"{type(e).__name__}: {e}"[:ERROR_CHARS]}
    return out


# --- 1.2.0 D5 extension: reach --------------------------------------------------------------------------------------

REACH_LANGS = ("dart", "ts", "python")
"""The languages whose added functions and classes are named (the FUNCTION_TABLE / CLASS_TABLE languages)."""
REACH_SOURCES = REACH_LANGS + ("code",)
"""The files a reference counts in: source code (kind_of). A document, data or a generated file naming the function
(docs/specs/<N>/skeleton.md, a lock file) is no use of it."""
REACH_NAMES_MAX = 60
REACH_SHOWN = 20
SINGLE, TEST_ONLY = "single", "test_only"
_PY_NAME = re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)")
_DART_CLASS_NAME = re.compile(r"(?:class|mixin(?:\s+class)?|enum|extension(?:\s+type)?)\s+([A-Za-z_$][\w$]*)")
_TS_CLASS_NAME = re.compile(r"(?:class|interface|enum)\s+([A-Za-z_$][\w$]*)")
_GETTER_NAME = re.compile(r"\bget\s+([A-Za-z_$][\w$]*)")
_TS_FUNCTION_NAME = re.compile(r"\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)")
_ARROW_NAME = re.compile(r"^\s*(?:export\s+)?(?:(?:const|let|var)\s+|(?:(?:public|private|protected|static|readonly)"
                         r"\s+)+)?([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=")
_ANNOTATION = re.compile(r"^\s*@")
_REEXPORT = re.compile(r"^\s*export\s+['\"]")
"""A Dart `export 'x.dart' show name;` — a re-export, no use (IMPORT_RE has the TS forms)."""
NOT_A_NAME = frozenset(("on", "type"))
"""`extension on X` (Dart) has no name: the class table reads `on` there."""


def declared_name(lang, line, cls):
    """The name an added line declares — a class-like type (`cls`) or a function — or None when the table cannot say."""
    if lang == "python":
        m = _PY_NAME.match(line)
    elif cls:
        m = (_DART_CLASS_NAME if lang == "dart" else _TS_CLASS_NAME).search(line)
    else:
        s = line.strip()
        m = None
        if lang == "dart" and DART_GETTER.match(s):
            m = _GETTER_NAME.search(s)
        elif lang == "ts" and re.match(r"(?:export\s+)?(?:default\s+)?(?:async\s+)?function\b", s):
            m = _TS_FUNCTION_NAME.search(s)
        elif lang == "ts" and TS_ARROW.match(s):
            m = _ARROW_NAME.match(s)
        if m is None:
            m = CALLABLE_HEAD.match(s)
            if m is not None:
                return m.group("name") if "." not in m.group("name") else None
    name = m.group(1) if m else None
    return None if name in NOT_A_NAME else name


def _skipped(lang, name, line, cls, before):
    if len(name) < 2 or (lang == "python" and name.startswith("__") and name.endswith("__")):
        return True
    if before is not None and _ANNOTATION.match(before):
        return True
    return not cls and lang in ("dart", "ts") and _lead(line) != "" and name[:1].isupper()


def new_names(diff_text, is_test=None):
    """({name: {name, kind, path, line, at}}, skipped, unknown files) of the production declarations the patch adds
    (module text, D5 extension) — `at` = every (path, new-side line) declaring the name, `line` the first."""
    names, skipped, unknown = {}, 0, 0
    for fp in parse(diff_text):
        if fp.binary or fp.status == "deleted" or (is_test is not None and is_test(fp.path)):
            continue
        lang = kind_of(fp.path, fp.head())
        if lang == "code":
            unknown += bool(fp.added())
        if lang not in REACH_LANGS:
            continue
        for start, h in zip(fp.starts, fp.hunks):
            n, before = start - 1, None
            for tag, t in h:
                if tag == "-":
                    continue
                n += 1
                if tag == "+":
                    cls = opens_class(lang, t)
                    name = declared_name(lang, t, cls) if cls or opens_function(lang, t) else None
                    if name is not None:
                        if _skipped(lang, name, t, cls, before):
                            skipped += 1
                        elif name in names:
                            names[name]["at"].append((fp.path, n))
                        else:
                            names[name] = {"name": name, "kind": "class" if cls else "function", "path": fp.path,
                                           "line": n, "at": [(fp.path, n)]}
                if t.strip():
                    before = t
    return names, skipped, unknown


def reach(diff_text, is_test, hits):
    """The D5 extension's row (module text): {status ok, langs, names, skipped, unknown, truncated, single,
    test_only} — `single` / `test_only` = [{name, kind, path, line, prod, test}] (at most REACH_SHOWN each, in patch
    order), `names` / `single_count` / `test_only_count` the counts. Raises what `hits` raises."""
    found, skipped, unknown = new_names(diff_text, is_test)
    rows = list(found.values())
    looked = rows[:REACH_NAMES_MAX]
    got = hits([r["name"] for r in looked]) if looked else {}
    out = {SINGLE: [], TEST_ONLY: []}
    for r in looked:
        own = set(r["at"])
        prod = test = 0
        for path, line, text in got.get(r["name"]) or ():
            if (path, line) in own or kind_of(path) not in REACH_SOURCES or not _code_line(text) \
                    or IMPORT_RE.match(text) or _REEXPORT.match(text):
                continue
            if is_test is not None and is_test(path):
                test += 1
            else:
                prod += 1
        what = SINGLE if prod == 1 else TEST_ONLY if prod == 0 and test else None
        if what:
            out[what].append({"name": r["name"], "kind": r["kind"], "path": r["path"], "line": r["line"],
                              "prod": prod, "test": test})
    return {"status": OK, "langs": list(REACH_LANGS), "names": len(looked), "skipped": skipped, "unknown": unknown,
            "truncated": len(rows) > len(looked), "single_count": len(out[SINGLE]),
            "test_only_count": len(out[TEST_ONLY]), SINGLE: out[SINGLE][:REACH_SHOWN],
            TEST_ONLY: out[TEST_ONLY][:REACH_SHOWN]}
