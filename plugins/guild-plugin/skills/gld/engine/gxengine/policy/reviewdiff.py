"""1.2.0 D6s: policy.reviewdiff — what a review role's review.diff leaves out (design/guild/24-redesign/v120/
d6-design.md §7: the Issue's documents stay on the branch; the engine's review input leaves them out).

D6s2 (the D6s replay, v120/baseline/d6s-replay.md): only the documents the role is given apart. A review reads
some of this Issue's documents as its own inputs (the procedure step's inputs — the step contract's `reads`); the
other files of docs/specs/<N>/ (a diagnosis, the execute evidence, a qa report …) it sees only in this diff, so they
stay in it.

`given(inputs, issue)`: the paths of docs/specs/<issue>/ among a step's inputs (procedure step inputs, or a brief's
`inputs`) — what leave_out may take out. No step name decides it.

`leave_out(text, issue, paths)`: the review diff `text` (gitops.review_diff_text — `git diff --no-renames` without
`-a`) without the file sections of those `paths` that are under this Issue's folder (docs/specs/<issue>/ — another
Issue's folder, every other document and every other file of the folder stay), and in front of the rest one block
that lists what it left out: per path the lines added and deleted (`binary` when git showed no lines), new /
deleted. Nothing to leave out → `text` itself, the same string.

A section is left out only when its header names a path under the folder on both sides in git's own form:
`diff --git a/<p> b/<p>`, or C-quoted `diff --git "a/<q>" "b/<q>"` (a non-ASCII or control character). A section
whose header it cannot read that way (a prefix setting of the repository — diff.noprefix, diff.mnemonicPrefix,
diff.srcPrefix — or anything else) stays in: the doubt keeps the text. A type change (a file replaced by a symlink)
is two sections of one path: one row.

Pure: no git, no file. The driver gives the review roles' text (with features.slim-review-diff on and a step whose
checks allow it — instructions.slim_review_diff); replay_variants.slim_review_diff gives a recorded one.

1.5.8 R1 (v158-l-report.md §3 R1-2): the local model's diet — `diet(text, issue)`: the review diff of a session the
local model answers without the sections of four kinds (diet_kind), listed in front instead (path, ±lines, kind; at
most DIET_LISTED rows): `spec` — every file of this Issue's docs/specs/<issue>/ (not only the session's inputs: the
spec documents were 39% of the seats' diffs, and the role reads its inputs apart), `lock` — a dependency lock file,
`asset` — a binary-like file, or a file under an assets folder that is not code (1.5.10 C2) or is a built bundle,
`generated` — a file a generator writes (build_runner parts, protobuf, minified bundles, a generated folder, a gen
folder's data or marked code). Source and test sections stay byte for byte; 1.5.10 C1: so does a translation file
wherever it is (policy.paths.l10n — easy_localization's assets/translations/*.json was an asset by its folder);
1.5.10 C2: and code under an assets or gen folder (SOURCE_EXTS / _CONFIG_NAME: Phoenix assets/js and
assets/package.json, Rails app/assets, a shader, Go cmd/gen/main.go) unless the section shows a tool wrote it — a
hashed bundle name with a minifier's line (BUILT_LINE), a generator's name (_GENERATED_FILE) or its mark in the
file's first lines (GENERATED_MARK); a section whose header leave_out could not read stays too. No step name
decides it — the local seats' input alone (replay_variants.local_diet; the engine never gives it to a Claude
session).
"""

import posixpath
import re

from .. import defaults
from . import paths as policypaths

LISTED_MAX = 40
"""The most rows the block lists; the rest are one line with their count and lines."""

_SECTION = "diff --git "


def folder(issue):
    """docs/specs/<issue>/ — the folder whose sections leave_out may take out."""
    return defaults.SPECS_DIR.replace("{issue}", str(issue)) + "/"


def given(inputs, issue):
    """The paths under docs/specs/<issue>/ among `inputs` (a step's inputs: procedure step inputs or a brief's
    `inputs`) — the documents the role is given apart. An `in:` file, a resolved in/ path, a path group
    `{path:<kind>}` or a folder is none."""
    top = folder(issue)
    return frozenset(i for i in inputs or () if isinstance(i, str) and i.startswith(top) and not i.endswith("/"))


def _out(path, top, paths):
    return path is not None and path.startswith(top) and path in paths


def _unquote(q):
    """git's C-style quoted path body (no surrounding quotes) → the path (UTF-8, surrogateescape), or None."""
    out = bytearray()
    simple = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    i = 0
    while i < len(q):
        c = q[i]
        if c != "\\":
            out += c.encode("utf-8", "surrogateescape")
            i += 1
            continue
        nxt = q[i + 1:i + 2]
        if nxt in simple:
            out.append(simple[nxt])
            i += 2
        elif len(q) >= i + 4 and all(x in "01234567" for x in q[i + 1:i + 4]):
            out.append(int(q[i + 1:i + 4], 8) & 0xFF)
            i += 4
        else:
            return None
    return out.decode("utf-8", "surrogateescape")


def section_path(header):
    """The path a `diff --git …` header line names on both sides, or None when it is not git's default form."""
    rest = header[len(_SECTION):].rstrip("\n") if header.startswith(_SECTION) else ""
    if rest.startswith("a/") and (len(rest) - 5) % 2 == 0 and len(rest) > 5:
        p = rest[2:2 + (len(rest) - 5) // 2]
        if rest == f"a/{p} b/{p}":
            return p
    if rest.startswith('"a/') and (len(rest) - 9) % 2 == 0 and len(rest) > 9:
        q = rest[3:3 + (len(rest) - 9) // 2]
        if rest == f'"a/{q}" "b/{q}"':
            return _unquote(q)
    return None


def _sections(text):
    """[(path or None, [lines])] — the text before the first section is one with path None."""
    out = []
    pieces = text.split("\n")                       # "\n" only: a CR or form feed inside a line is the line's
    lines = [p + "\n" for p in pieces[:-1]] + ([pieces[-1]] if pieces[-1] else [])
    for line in lines:
        if line.startswith(_SECTION):
            out.append((section_path(line), [line]))
        elif out:
            out[-1][1].append(line)
        else:
            out.append((None, [line]))
    return out


def _count(lines):
    """(added, deleted, binary, new, deleted_file) of one section's lines."""
    added = deleted = 0
    binary = new = gone = False
    hunks = False
    for line in lines[1:]:
        if not hunks:
            if line.startswith("@@"):
                hunks = True
            elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                binary = True
            elif line.startswith("new file mode"):
                new = True
            elif line.startswith("deleted file mode"):
                gone = True
        elif line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            deleted += 1
    return added, deleted, binary, new, gone


def left_out(text, issue, paths):
    """[{path, added, deleted, binary, new, deleted_file}] of the sections leave_out takes out, in diff order (a path
    of two sections — a type change — is one row, its counts summed)."""
    top = folder(issue)
    rows = {}
    for path, lines in _sections(text):
        if not _out(path, top, paths):
            continue
        a, d, b, n, g = _count(lines)
        r = rows.setdefault(path, {"path": path, "added": 0, "deleted": 0, "binary": False, "new": False,
                                   "deleted_file": False})
        r["added"] += a
        r["deleted"] += d
        r["binary"] |= b
        r["new"] |= n
        r["deleted_file"] |= g
    for r in rows.values():
        if r["new"] and r["deleted_file"]:          # a type change: neither new nor gone
            r["new"] = r["deleted_file"] = False
    return list(rows.values())


def _shown(path):
    return path if path.isprintable() else repr(path)


def _row(r):
    counts = "binary" if r["binary"] and not (r["added"] or r["deleted"]) else f"+{r['added']} -{r['deleted']}"
    what = " (new)" if r["new"] else " (deleted)" if r["deleted_file"] else ""
    return f"  {_shown(r['path'])}: {counts}{what}\n"


def block(rows, issue):
    """The lines leave_out puts in front of the diff for `rows` (left_out's), "" for none."""
    if not rows:
        return ""
    added, deleted = sum(r["added"] for r in rows), sum(r["deleted"] for r in rows)
    head = (f"Left out of this diff: this Issue's documents under {folder(issue)} that are your inputs — {len(rows)} "
            f"file{'' if len(rows) == 1 else 's'}, +{added} -{deleted} lines. The branch changes them as listed; the "
            f"rest of the branch follows whole, the folder's other files included. Read their content from your "
            f"inputs or with Read.\n")
    shown = rows[:LISTED_MAX]
    out = [head] + [_row(r) for r in shown]
    rest = rows[LISTED_MAX:]
    if rest:
        out.append(f"  … and {len(rest)} more under {folder(issue)}: +{sum(r['added'] for r in rest)} "
                   f"-{sum(r['deleted'] for r in rest)}\n")
    return "".join(out) + "\n"


def leave_out(text, issue, paths):
    """`text` without the sections of `paths` under docs/specs/<issue>/ and with block() in front; `text` itself when
    it has none."""
    top = folder(issue)
    paths = frozenset(paths or ())
    parts = _sections(text)
    if not any(_out(p, top, paths) for p, _ in parts):
        return text
    rows = left_out(text, issue, paths)
    kept = "".join("".join(lines) for p, lines in parts if not _out(p, top, paths))
    return block(rows, issue) + kept


# --- 1.5.8 R1: the local model's diet ------------------------------------------------------------------------------

DIET_LISTED = 60
"""The most rows diet's block lists; the rest are one line per kind with their count and lines."""
DIET_KINDS = ("spec", "lock", "asset", "generated")
DIET_RULES = 2
"""1.5.10 C3: the edition of diet_kind's rules — 1: 1.5.8 R1 (an assets / gen folder whole); 2: 1.5.10 C1 / C2
(translations, and code without a tool's name, stay). A replay row's `diet` carries it (a row without it: 1) and
replay compare shows the editions it read: two runs of different editions did not give the same sessions the same
input."""

LOCK_NAMES = frozenset({"pubspec.lock", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
                        "bun.lockb", "podfile.lock", "gemfile.lock", "cargo.lock", "poetry.lock", "pipfile.lock",
                        "composer.lock", "go.sum", "package.resolved", "flake.lock", "uv.lock", "mix.lock",
                        "packages.lock.json", "gradle.lockfile"})
ASSET_EXTS = frozenset({"png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "icns", "svg", "heic", "tif", "tiff",
                        "ttf", "otf", "woff", "woff2", "eot", "mp3", "wav", "ogg", "m4a", "aac", "flac", "mp4", "mov",
                        "webm", "pdf", "db", "sqlite", "sqlite3", "riv", "lottie", "zip", "gz", "jar", "keystore"})
ASSET_DIRS = frozenset({"assets", "asset"})
GENERATED_DIRS = frozenset({"generated", "__generated__"})
GEN_DIRS = frozenset({"gen"})
"""1.5.10 C2: a gen folder holds a generator's output (crawler data, buf's gen/go) and generators' own code (Go
cmd/gen/main.go, tools/gen/) alike — code under it is "generated" by its name (_GENERATED_FILE) or by the generator's
mark in the file's first lines when the section shows them (GENERATED_MARK); without either it stays."""
_GENERATED_FILE = re.compile(r"\.(g|freezed|gr|mocks|config|pb|pbenum|pbjson|pbserver|chopper|reflectable)\.dart\Z"
                             r"|_pb2(_grpc)?\.pyi?\Z|\.pb\.(go|cc|h|swift)\Z|\.min\.(js|css)\Z"
                             r"|\.(generated|gen)\.[A-Za-z0-9]+\Z|\.(js|css)\.map\Z"
                             r"|_(pb|connect|grpc_pb)\.(d\.ts|ts|js|mjs)\Z|\.connect\.go\Z|\.grpc\.swift\Z")
"""1.5.10 C2 review: + protobuf-es / connect-es (*_pb.ts, *_connect.ts), grpc-js (*_grpc_pb.js), connect-go
(*.connect.go), grpc-swift (*.grpc.swift) — buf's gen/ output by name."""
SOURCE_EXTS = frozenset({"js", "mjs", "cjs", "jsx", "ts", "tsx", "mts", "cts", "css", "scss", "sass", "less", "styl",
                         "html", "htm", "vue", "svelte", "astro", "dart", "py", "rb", "php", "go", "rs", "java", "kt",
                         "kts", "swift", "m", "mm", "c", "h", "cc", "cpp", "hpp", "cs", "scala", "lua", "sh", "sql",
                         "glsl", "frag", "vert", "wgsl", "hlsl", "metal", "coffee", "es6", "erb", "elm", "hbs",
                         "handlebars", "mustache", "ejs", "pug", "haml", "twig", "liquid", "njk", "tmpl", "tpl", "j2"})
"""1.5.10 C2: code a person writes (and its templates: Rails *.js.erb / *.hbs, a generator's *.go.tmpl) — under an
assets or a gen folder it stays in the diet unless the section shows a tool wrote it."""
_CONFIG_NAME = re.compile(r"(package|jsconfig|tsconfig(\.[\w-]+)?|babel\.config)\.json\Z"
                          r"|\.(babelrc|browserslistrc|eslintrc(\.json)?|prettierrc(\.json)?)\Z")
"""1.5.10 C2 review: the build settings an assets folder holds (Phoenix assets/package.json, tsconfig.json) — kept as
code is; data json under assets/ is an asset still."""
_BUILT_NAME = re.compile(r"[-.](?=[A-Za-z0-9_-]*[0-9A-Z])[A-Za-z0-9_-]{8,}\.(js|mjs|cjs|css)\Z")
"""A bundler's output name: a content hash of 8 or more characters with a digit or a capital after `-` / `.` —
vite index-BAeUX663.js / index-Cg-KqCNy.css, webpack main.3f2a1b9c.js, a Rails digest application-<hex>.css. A name
alone also fits a person's chart-utils-v2.js / theme-darkMode.css: diet takes a file out by it only with a BUILT_LINE
line in its section (diet_kind's `lines`)."""
BUILT_LINE = 500
"""1.5.10 C2 review: a changed line this long or longer is a minifier's (a bundle is one or a few such lines); a
person's code has none."""
GENERATED_MARK = re.compile(r"GENERATED CODE|DO NOT (?:EDIT|MODIFY)|@generated|auto-?generated|Code generated by",
                            re.IGNORECASE)
"""complexity.GENERATED_MARK's copy (a policy module imports no complexity — the same layer; tests keep them equal),
looked for in the file's first GENERATED_HEAD lines only."""
GENERATED_HEAD = 5
_HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _evidence(lines):
    """(head, long) of a path's section lines: `head` = the file's first GENERATED_HEAD lines when a hunk shows them
    (the new side from line 1, or a deleted file's old side from line 1) else None; `long` = a changed line of
    BUILT_LINE characters or more."""
    head, long, take, hunks = None, False, None, False
    for line in lines:
        if line.startswith("diff --git "):              # a type change: the path's next section
            take, hunks = None, False
            continue
        m = _HUNK.match(line)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            first = not hunks
            hunks = True
            take = ("+ " if new == 1 else "- " if new == 0 and old == 1 else None) if first else None
            if take and head is None:
                head = []
            continue
        if not hunks or line[:1] not in "+- ":
            continue                                    # the section's header lines, "\ No newline …"
        if line[:1] in "+-" and len(line.rstrip("\n")) - 1 >= BUILT_LINE:
            long = True
        if take and line[:1] in take and len(head) < GENERATED_HEAD:
            head.append(line[1:])
    return head, long


def diet_kind(path, issue, lines=None):
    """The kind of `path` diet takes out of a local session's review diff — "spec" (under docs/specs/<issue>/),
    "lock", "asset", "generated" — or None (it stays: source, tests, configuration, other documents, l10n). 1.5.10 C1:
    a translation file (policy.paths.l10n) stays wherever it is — assets/translations/*.json was an "asset" by its
    folder (a lock file in an i18n package is a lock still). 1.5.10 C2: code (SOURCE_EXTS, _CONFIG_NAME) under an
    assets or gen folder stays unless its section shows a tool wrote it — `lines` = the path's section lines (diet
    gives them): a built bundle is a hashed name with a BUILT_LINE line, gen/ code a generator's name or its
    GENERATED_MARK in the first lines. Without `lines` (a path alone) the name decides: a hashed name is a bundle, gen/
    code without a generator's name stays."""
    if not isinstance(path, str) or not path:
        return None
    if path.startswith(folder(issue)):
        return "spec"
    name = posixpath.basename(path).lower()
    parts = [p.lower() for p in path.split("/")[:-1]]
    if name in LOCK_NAMES or name.endswith(".lock"):
        return "lock"
    if policypaths.l10n(path):
        return None
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    source = ext in SOURCE_EXTS or bool(_CONFIG_NAME.search(name))     # 1.5.10 C2: a folder alone takes no code out
    head, long = _evidence(lines) if lines is not None else (None, None)
    if any(p in GENERATED_DIRS for p in parts) or _GENERATED_FILE.search(name):
        return "generated"
    if any(p in GEN_DIRS for p in parts) and (not source or any(GENERATED_MARK.search(t) for t in head or ())):
        return "generated"
    if ext in ASSET_EXTS:
        return "asset"
    if any(p in ASSET_DIRS for p in parts) and (not source or (_BUILT_NAME.search(posixpath.basename(path))
                                                               and long is not False)):   # the hash's case kept
        return "asset"
    return None


def _kinds(parts, issue):
    """{path: diet_kind} of the sections `parts` (_sections), each path judged once with all its sections' lines (a
    type change is two sections of one path)."""
    lines = {}
    for p, ls in parts:
        if p is not None:
            lines.setdefault(p, []).extend(ls)
    return {p: diet_kind(p, issue, ls) for p, ls in lines.items()}


def diet_rows(text, issue):
    """[{path, kind, added, deleted, binary, new, deleted_file}] of the sections diet takes out, in diff order (a path
    of two sections — a type change — is one row)."""
    rows = {}
    parts = _sections(text)
    kinds = _kinds(parts, issue)
    for path, lines in parts:
        kind = kinds.get(path)
        if kind is None:
            continue
        a, d, b, n, g = _count(lines)
        r = rows.setdefault(path, {"path": path, "kind": kind, "added": 0, "deleted": 0, "binary": False,
                                   "new": False, "deleted_file": False})
        r["added"] += a
        r["deleted"] += d
        r["binary"] |= b
        r["new"] |= n
        r["deleted_file"] |= g
    for r in rows.values():
        if r["new"] and r["deleted_file"]:
            r["new"] = r["deleted_file"] = False
    return list(rows.values())


def diet_block(rows, issue):
    """The lines diet puts in front of the diff for `rows` (diet_rows'), "" for none."""
    if not rows:
        return ""
    added, deleted = sum(r["added"] for r in rows), sum(r["deleted"] for r in rows)
    kinds = ", ".join(k for k in DIET_KINDS if any(r["kind"] == k for r in rows))
    head = (f"Left out of this diff for this session: {len(rows)} file{'' if len(rows) == 1 else 's'}, +{added} "
            f"-{deleted} lines — this Issue's documents under {folder(issue)}, lock files, assets and generated files "
            f"({kinds}). The branch changes them as listed; every source and test file of the branch follows whole. "
            f"Read one with Read only when your review needs its content.\n")
    out = [head] + [_row(r).rstrip("\n") + f" [{r['kind']}]\n" for r in rows[:DIET_LISTED]]
    rest = rows[DIET_LISTED:]
    for k in DIET_KINDS:
        ks = [r for r in rest if r["kind"] == k]
        if ks:
            out.append(f"  … and {len(ks)} more [{k}]: +{sum(r['added'] for r in ks)} -{sum(r['deleted'] for r in ks)}\n")
    return "".join(out) + "\n"


def diet(text, issue):
    """`text` without the sections diet_kind names and with diet_block() in front; `text` itself when it has none."""
    parts = _sections(text)
    kinds = _kinds(parts, issue)
    if not any(kinds.values()):
        return text
    rows = diet_rows(text, issue)
    kept = "".join("".join(lines) for p, lines in parts if kinds.get(p) is None)
    return diet_block(rows, issue) + kept
