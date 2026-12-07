"""1.2.0 R5: work notes (design/guild/24-redesign/v120/plan-4-5.md §3.1 R5; token-split design-draft S18, B6 cue and
evidence).

With features.work-notes on (stage 3+), a role session may return `notes` in its result: facts it established, each
with a `cue` (when it matters) and its `evidence` (`path:line` or `path:start-end` of a file in the branch). When the
session ends the engine checks every evidence against the branch's HEAD — the path is a regular file there and has
those lines (`check`) — and records the attempt's notes, kept and dropped, in runs/<step>/<attempt>/notes.json
(`record`; the artifact notes.work). A later role session of the Issue gets the kept notes of the earlier attempts as
in/notes.md (`notes_md`), each marked with whether its file is the same blob at that session's HEAD. The file is a
pointer, never pasted into the instruction: a session reads it when it needs it, and a judge session judges from the
files themselves (the note says where to look).

Off (the default): the result schema has no `notes` (results.result_schema), the instruction no section
(instructions.notes_section), no notes.json and no in/notes.md — the engine of before byte for byte.

Layer: L3 (codes, defaults, gitops, store). Never raises into the Issue: a note is an aid, so a note or a record that
cannot be read or checked is dropped or left out with why.
"""

import re

from . import codes, defaults, gitops, store

SWITCH = "work-notes"
PROPERTY = "notes"
IN_FILE = codes.InFile.NOTES.value
NOTES_MAX = 20
"""Notes read from one result (the instruction says so; the rest are ignored)."""
TEXT_MAX = 500
EVIDENCE_MAX = 300
MD_NOTES_MAX = 60
"""Kept notes in one in/notes.md — the newest ones (the file says how many older ones it left out)."""
_EVIDENCE = re.compile(r"\A(?P<path>.+):(?P<start>[1-9][0-9]{0,8})(?:-(?P<end>[1-9][0-9]{0,8}))?\Z")


def _text(v, limit=TEXT_MAX):
    return " ".join(v.split())[:limit]


def parse(result):
    """The `notes` of a role result — [{fact, cue, evidence}], at most NOTES_MAX, texts on one line and clipped. An
    entry that is not an object of three strings is skipped (the schema check already failed such a result). [] when
    the result has none or is not an object."""
    raw = result.get(PROPERTY) if isinstance(result, dict) else None
    out = []
    for e in raw if isinstance(raw, list) else ():
        if not (isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("fact", "cue", "evidence"))):
            continue
        out.append({"fact": _text(e["fact"]), "cue": _text(e["cue"]), "evidence": _text(e["evidence"], EVIDENCE_MAX)})
        if len(out) == NOTES_MAX:
            break
    return out


def evidence(text):
    """(path, start, end) of an evidence `path:line` / `path:start-end` (surrounding backticks and a leading `./`
    allowed), or a str saying why it is not one."""
    t = (text or "").strip().strip("`").strip()
    m = _EVIDENCE.match(t)
    if not m:
        return "not `path:line` or `path:start-end`"
    path, start = m.group("path"), int(m.group("start"))
    end = int(m.group("end")) if m.group("end") else start
    while path.startswith("./"):
        path = path[2:]
    parts = path.split("/")
    if (not path or path.startswith("/") or "\\" in path or "\0" in path or path != path.strip()
            or any(p in ("", ".", "..") for p in parts)):
        return f"{path!r} is not a repository-relative path"
    if end < start:
        return f"the range {start}-{end} ends before it starts"
    return path, start, end


def _lines(data):
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def check(notes, read):
    """{"kept": [...], "dropped": [...]} of `notes` (parse): `read(path)` → (blob id, bytes) of a regular file at the
    branch's HEAD, or None. Kept = the evidence names such a file and its lines exist (+ path, start, end, blob);
    dropped = anything else (+ why)."""
    kept, dropped, cache = [], [], {}
    for n in notes:
        got = evidence(n["evidence"])
        if isinstance(got, str):
            dropped.append(dict(n, why=got))
            continue
        path, start, end = got
        if path not in cache:
            try:
                cache[path] = read(path)
            except Exception:                    # noqa: BLE001 — a reader that fails reads nothing
                cache[path] = None
        blob = cache[path]
        if blob is None:
            dropped.append(dict(n, why=f"{path} is not a regular file at HEAD"))
            continue
        count = _lines(blob[1])
        if end > count:
            dropped.append(dict(n, why=f"line {end} is past the end of {path} ({count} lines)"))
            continue
        kept.append(dict(n, path=path, start=start, end=end, blob=blob[0]))
    return {"kept": kept, "dropped": dropped}


def blob_reader(ctx, rev):
    """read(path) for check / notes_md: (blob id, bytes) of a regular file at `rev` in ctx's repository, else None."""
    def read(path):
        try:
            got = gitops.blob(ctx, rev, path)
        except (gitops.GitError, ValueError, OSError):
            return None
        if got is None or not gitops.is_regular_mode(got[0]) or got[2] is None:
            return None
        return got[1], got[2]
    return read


def record(ctx, paths, step, attempt, result):
    """After a role session with the switch on: check its notes at the branch's HEAD now and write
    runs/<step>/<attempt>/notes.json. → (the record or None when the result has no note, None) or (None, why) when it
    could not be checked or written — never raises."""
    notes = parse(result)
    if not notes:
        return None, None
    try:
        head = gitops.head(ctx)
        got = check(notes, blob_reader(ctx, head))
        obj = {"format": defaults.FORMAT, "issue": paths.issue, "step": step, "attempt": attempt, "head": head,
               "created_at": store.now_ts(), "kept": got["kept"], "dropped": got["dropped"]}
        store.write_work_notes(paths, step, attempt, obj)
        return obj, None
    except Exception as e:                       # noqa: BLE001 — an aid: the Issue goes on without it
        return None, f"work notes of {step} attempt {attempt} not recorded: {type(e).__name__}: {e}"[:1000]


def earlier(paths, step_ids):
    """The kept notes of every attempt of `step_ids` that has a notes.json, oldest first:
    [(created_at, step, attempt, note)], and the number of records that could not be read."""
    rows, bad = [], 0
    for i, sid in enumerate(step_ids):
        for n in store.attempt_numbers(paths, sid):
            try:
                rec = store.read_work_notes(paths, sid, n)
            except FileNotFoundError:
                continue
            except Exception:                    # noqa: BLE001 — left out, counted
                bad += 1
                continue
            rows += [(rec["created_at"], i, n, sid, note) for note in rec["kept"]]
    rows.sort(key=lambda r: r[:3])
    return [(r[0], r[3], r[2], r[4]) for r in rows], bad


def notes_md(paths, step_ids, read, head):
    """The text of in/notes.md for a new role attempt at `head` (`read`: blob_reader at it), or None when no earlier
    attempt kept a note (no file is written)."""
    rows, bad = earlier(paths, step_ids)
    if not rows:
        return None
    left = len(rows) - MD_NOTES_MAX
    rows = rows[-MD_NOTES_MAX:]
    lines = ["# Work notes of this Issue", "",
             "Facts earlier sessions of this Issue wrote down, each with where it can be seen. The engine checked "
             "every `path:line` at the branch's HEAD when that session ended; the mark after it says whether the file "
             f"is the same at this attempt's HEAD ({head[:12]}). A note says where to look — read the lines before "
             "you rely on it; it never replaces reading what your step judges.", ""]
    if left > 0:
        lines += [f"({left} older notes left out.)", ""]
    if bad:
        lines += [f"({bad} notes record(s) could not be read and are left out.)", ""]
    cache = {}
    for _ts, sid, n, note in rows:
        p = note["path"]
        if p not in cache:
            try:
                cache[p] = read(p)
            except Exception:                    # noqa: BLE001
                cache[p] = None
        now = cache[p]
        mark = ("the file is gone at this HEAD" if now is None else
                "same file" if now[0] == note["blob"] else "the file changed since — the lines may have moved")
        first, last = note["start"], note["end"]
        where = f"{p}:{first}" + (f"-{last}" if last != first else "")
        lines += [f"- `{sid}` attempt {n}: {note['fact']}", f"  - when: {note['cue']}", f"  - see: `{where}` — {mark}"]
    return "\n".join(lines) + "\n"
