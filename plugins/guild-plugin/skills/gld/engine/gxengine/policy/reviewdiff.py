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
"""

from .. import defaults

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
