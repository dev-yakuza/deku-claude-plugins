"""`setup.py show-copy <path>…` (0.2.7, fix-0207-plan §6, F1): show a picture or a PDF of the repository to the
person from a copy, so that a viewer that saves what it opens (the self-check: a logo PNG re-saved 6 s after `open`,
then refused by `init plan` as changed since its commit) cannot change the repository's file — board captures and
logos are bound by their bytes. Plugin-only; the guard allows the call without a person when `problem` finds nothing
(the same function), so the rules are strict: a relative or absolute path without `..`, whose parent folder resolves
inside the repository, naming a regular file (not a link) with a picture or PDF extension, at most MAX_BYTES each and
MAX_FILES in all; never under `.git/` or `.claude/`; under `<studio_root>/local/` only an internal video's pictures
(`local/videos/<v>/assets/`) and renders (`local/out/`). Names are compared case-folded (macOS volumes ignore case).
`copy` opens exactly the path `problem` checked and checks the opened file again."""

import json
import os
import stat
import tempfile

EXTS = ("png", "jpg", "jpeg", "gif", "webp", "svg", "pdf")
MAX_FILES = 20
MAX_BYTES = 20 * 1024 * 1024


def _inside(p, root):
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


def _studio_root(top):
    try:
        with open(os.path.join(top, ".claude", "studio", "config.json"), encoding="utf-8") as f:
            v = json.load(f).get("studio_root")
    except (OSError, ValueError, AttributeError):
        v = None
    return v if isinstance(v, str) and v and "/" not in v and v not in (".", "..") else "studio"


def resolve(top, rel_or_abs, cwd=None):
    """(canonical path, None) or (None, why): the path `copy` opens — the parent folder's realpath + the name."""
    if not rel_or_abs or "\0" in rel_or_abs:
        return None, "no path"
    if ".." in rel_or_abs.replace("\\", "/").split("/"):
        return None, "a path with `..`"
    real_top = os.path.realpath(top)
    p = rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(cwd or top, rel_or_abs)
    name = os.path.basename(p)
    if not name or name in (".", ".."):
        return None, "not a file name"
    parent = os.path.realpath(os.path.dirname(p))
    if not _inside(parent, real_top) or parent == real_top and name.lower() in (".git", ".claude"):
        return None, "outside the repository"
    canon = os.path.join(parent, name)
    parts = [x.lower() for x in os.path.relpath(canon, real_top).split(os.sep)]
    if parts[0] in (".git", ".claude"):
        return None, "a folder Studio does not show from (%s)" % parts[0]
    sr = _studio_root(real_top).lower()
    if len(parts) > 2 and parts[0] == sr and parts[1] == "local":
        ok = (parts[2] == "out" and len(parts) > 4) or \
             (parts[2] == "videos" and len(parts) > 5 and parts[4] == "assets")
        if not ok:
            return None, "a folder Studio does not show from (%s/local)" % parts[0]
    return canon, None


def problem(top, rel_or_abs, cwd=None):
    """Why this path cannot be copied (a short reason), or None. `top`: the repository's top folder."""
    canon, why = resolve(top, rel_or_abs, cwd)
    if why:
        return why
    if os.path.splitext(canon)[1].lower().lstrip(".") not in EXTS:
        return "not a picture or a PDF"
    try:
        st = os.lstat(canon)
    except OSError:
        return "no such file"
    if not stat.S_ISREG(st.st_mode):
        return "not a regular file (a link or a folder)"
    if st.st_size > MAX_BYTES:
        return "larger than %d MB" % (MAX_BYTES // (1024 * 1024))
    return None


def problems(top, paths, cwd=None):
    if not paths:
        return ["show-copy needs at least one path"]
    if len(paths) > MAX_FILES:
        return ["at most %d files" % MAX_FILES]
    return ["%s: %s" % (p, why) for p in paths for why in [problem(top, p, cwd)] if why]


def copy(top, paths, cwd=None):
    """Copy each file into a new temporary folder (0700); the copies' paths (in order). Opens the canonical path that
    `problem` checked with O_NOFOLLOW | O_NONBLOCK and checks the opened file (regular, size) again."""
    out_dir = tempfile.mkdtemp(prefix="studio-show-")
    out = []
    for n, p in enumerate(paths, 1):
        canon, why = resolve(top, p, cwd)
        if why:
            raise OSError("%s: %s" % (p, why))
        try:
            seen = os.lstat(canon)
        except OSError:
            raise OSError("%s: no such file" % p)
        fd = os.open(canon, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES or \
                    (st.st_dev, st.st_ino) != (seen.st_dev, seen.st_ino):
                raise OSError("%s is not the regular file of at most %d MB that was checked"
                              % (p, MAX_BYTES // (1024 * 1024)))
            data = f.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise OSError("%s grew beyond %d MB" % (p, MAX_BYTES // (1024 * 1024)))
            dst = os.path.join(out_dir, "%02d-%s" % (n, os.path.basename(canon)))
            with open(dst, "wb") as g:
                g.write(data)
        out.append(dst)
    return out
