#!/usr/bin/env python3
"""Guild release tool (single name since 11-28 — design/guild/24-redesign/readiness/transition/single-name.md).

The development tree (the private engine repository's plugins/guild-plugin, version X.Y.Z-dev.N) is the only source.
A release copies it — no rename, the names are the same — into the public repository's plugins/guild-plugin with
version X.Y.Z, points the public marketplace entry at the release tag, and makes one commit and an annotated tag
there. Nothing is pushed: the tool prints the push command for a human to run after the checks.

Usage (standard library only; `python3 -I -B`):
  promote.py build --out DIR [--src PLUGIN_DIR] [--replace] [--allow-dirty] [--rc] [--rev REV] [--json]
      the release copy DIR/guild-plugin/ (version X.Y.Z, PROMOTED.md) — DIR must be outside the source repository.
      1.5.7 R --rc: DIR/X.Y.Z-rc.N/guild-plugin, N the next free; refused when X.Y.Z is released (its tag exists) or
      the last rc is the same clean commit.
      1.5.13 T --rev REV: build commit REV, not --src's working tree (read as ship --rev reads it; the working tree,
      the index and the refs untouched) — with --rc, the rc of that commit.
      1.5.13 T: a build (no --rc) of a released version is made with a warning (text `warning:`, --json `warnings`)
  promote.py public-worktree --path DIR [--src PLUGIN_DIR] [--repo CHECKOUT] [--no-fetch] [--json]
      1.5.7 R: a new worktree DIR of the public repository on release/guild-X.Y.Z at origin/main (fetched first) —
      the CHECKOUT release and ship take; the user's own checkout stays as it is
  promote.py release --public CHECKOUT [--src PLUGIN_DIR] [--branch B] [--source tag|relative] [--allow-dirty]
                     [--any-base] [--json]
      build into CHECKOUT/plugins/guild-plugin, the marketplace entry (version, source), one commit, the tag. The
      branch is the checkout's (main or release/guild-X.Y.Z; --branch only confirms it) and HEAD must be origin/main
      when the checkout knows it (--any-base: release on another base anyway)
  promote.py compare RELEASED [--src PLUGIN_DIR]      a release copy = the development tree (but version, PROMOTED.md)
  promote.py compare RELEASED --rc DIR                1.5.8 R: a release (a build, the public tree) = the rc build DIR
                                                      (X.Y.Z-rc.N) — the same version, every file but PROMOTED.md
  promote.py check-version [PLUGIN_DIR] [--marketplace FILE]   the version rule of a development or a released tree
      (1.5.13 T: a development tree whose repository holds the tag of its X.Y.Z passes with a warning — next-dev
      forgotten)
  promote.py check-names [PLUGIN_DIR]                 no name of the retired development channel outside an
                                                      `old-channel:` line
  promote.py check-excluded [PLUGIN_DIR]              no shipped script leans on a folder build leaves out (outside a
                                                      skip guard that names it) — so the release copy needs no
                                                      separate engine run
  promote.py next-dev [PLUGIN_DIR] [--marketplace FILE] [--minor|--patch|--n]   the development version after a release
      (in place, uncommitted)
  promote.py next-dev [PLUGIN_DIR] --worktree DIR --minor|--patch [--from REV] [--branch B]
      1.5.7 R: open the line after a release — branch feat/gld-<next X.Y.Z> and its worktree DIR from REV (default:
      the commit the release was made from), plugin.json + marketplace.json at the next X.Y.Z-dev.1, one commit
  promote.py ship --public CHECKOUT --out DIR [--src PLUGIN_DIR] [--branch B] [--source tag|relative] [--replace]
                  [--green-dir DIR] [--any-base] [--rev REV] [--rc DIR] [--json]
      1.5.6 G1 N5: the whole release in one command, each step only after the one before passed — (1.5.7 R) no
      release tag of the version yet, run_all's green record of the source commit (GREEN_DIR), build --out DIR,
      compare, (1.5.8 R --rc) the build = the rc DIR, check-names, check-excluded and check-version on the build,
      release into CHECKOUT, check-version on CHECKOUT's tree and marketplace. Nothing is pushed: the push, the plugin
      update and the next development version are printed for a human. A step that fails stops it, every problem of
      it listed (exit 1; after release: the commit and the tag stay local, with the two commands that undo them).
      release and ship print the push command alone on the last line of their text output.
      1.5.8 R --rev REV: release commit REV (its green record), not --src's working tree — REV's plugin tree is read
      into a temporary folder (git ls-tree + cat-file: no checkout, no worktree entry) and removed at the end
Exit: 0 ok · 1 a check failed · 2 usage / refused.
The whole release procedure, step by step with what stays by hand: tools/promote/README.md.

The public repository's CI (.github/workflows/guild-channel.yml, added at the first promotion) runs check-version,
check-names, tests/version_rule_test.sh and tests/promote_test.sh on the released tree — the names of this file,
those two commands and those two tests stay as they are for it.
"""
import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

PLUGIN = "guild-plugin"
PLUGIN_DIR = "plugins/guild-plugin"                   # the same in the engine repository and the public one
TAG_PREFIX = "guild-plugin--v"
PUBLIC_URL = "https://github.com/dev-yakuza/deku-claude-plugins.git"
MARKETPLACE = ".claude-plugin/marketplace.json"
PUBLIC_BRANCH = "main"                                # the public repository's branch the users' marketplace reads
PUBLIC_REMOTE = "origin"                              # the public repository as a checkout's remote
RELEASE_BRANCH_PREFIX = "release/guild-"              # release/guild-X.Y.Z: a public worktree's local branch
DEV_BRANCH_PREFIX = "feat/gld-"                       # feat/gld-X.Y.Z: the development line of X.Y.Z-dev.N
DEV_RULE = r"^(\d+)\.(\d+)\.(\d+)-dev\.(\d+)$"
STABLE_RULE = r"^(\d+)\.(\d+)\.(\d+)$"
# PROMOTED.md's source line; -exp.N is the first promotion's (1.0.0 from 1.0.0-exp.5 of the development channel)
PROVENANCE = re.compile(r"promoted from: \S+ (\d+\.\d+\.\d+)-(?:dev|exp)\.\d+")
PROVENANCE_COMMIT = re.compile(r"at commit `([0-9a-f]{7,40})`")   # PROMOTED.md: the commit a build was made from
PLUGIN_JSON = ".claude-plugin/plugin.json"
GENERATED = ("PROMOTED.md",)                         # written by build, never copied, not compared
# development records of other repositories (readiness R4-6 D): never released, not compared. tools/evalset/ (1.2.0
# M10): the evaluation set — frozen Issue snapshots of the (private) repositories the engine ran on
EXCLUDE_DIRS = ("skills/gld/engine/tools/out/", "skills/gld/engine/tools/decisions/", "skills/gld/engine/tools/evalset/")
JUNK = ("__pycache__", ".DS_Store", ".pytest_cache")
# old-channel: the retired development channel's names (until the first promotion: /gldx, guild-exp,
# old-channel: .claude/guild-exp, gx: labels, gx/N branches, ~/.gldx, .gldx- worktrees, GX_* engine variables).
# A line that names one on purpose carries `old-channel: <why>` in a comment.
OLD_NAMES = re.compile(                                                         # old-channel: the names looked for
    r"(?<![\w])gldx(?![\w])|guild-exp|(?<![\w-])gx(?=:|%3A)|(?<![\w.-])gx/|(?<![\w])GX_[A-Z]")  # old-channel: same
OLD_TAG = re.compile(r"(?:#|<!--)[^\n]*?\bold-channel:")


class Refused(Exception):
    pass


# --- small helpers ------------------------------------------------------------------------------------------------

def _git(cwd, *args, check=True):
    p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed in {cwd}: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout.strip() if p.returncode == 0 else None


def _git_top(path):
    try:
        return _git(path, "rev-parse", "--show-toplevel", check=False) or None
    except OSError:
        return None


def _inside(path, top):
    path, top = os.path.realpath(path), os.path.realpath(top)
    return path == top or path.startswith(top + os.sep)


def _read(path):
    with open(path, "rb") as f:
        data = f.read()
    if b"\0" in data:
        return data, None
    try:
        return data, data.decode("utf-8")
    except UnicodeDecodeError:
        return data, None


def _excluded(rel):
    if any(rel.startswith(d) for d in EXCLUDE_DIRS):
        return True
    if any(p in JUNK for p in rel.split("/")):
        return True
    return rel in GENERATED


def tree_files(root):
    """Relative paths of the plugin tree: git's tracked + untracked-not-ignored files in a checkout, else every file."""
    root = os.path.realpath(root)
    if _git_top(root):
        out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
                              "."], capture_output=True, check=True).stdout
        files = [p for p in out.decode("utf-8").split("\0") if p]
        return sorted(p for p in files if os.path.isfile(os.path.join(root, p)))
    found = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for n in names:
            found.append(os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/"))
    return sorted(found)


def plugin_json(root):
    with open(os.path.join(root, PLUGIN_JSON), encoding="utf-8") as f:
        data = json.load(f)
    if data.get("name") != PLUGIN:
        raise Refused(f"{root}: plugin.json names `{data.get('name')}`, not {PLUGIN}")
    return data


def stable_of(dev_version):
    m = re.match(DEV_RULE, dev_version or "")
    if not m:
        raise Refused(f"version {dev_version} is no development version (X.Y.Z-dev.N) — build and release take the "
                      "development tree")
    return ".".join(m.groups()[:3])


def _source_rev(src):
    if not _git_top(src):
        return None, None
    rev = _git(src, "rev-parse", "HEAD", check=False)
    dirty = bool(_git(src, "status", "--porcelain", "--", ".", check=False))
    return rev or None, dirty


class CommitTree:
    """1.5.8 R `ship --rev`: the plugin tree of a commit in a temporary folder, the working tree not used — the blobs
    as the commit holds them (git ls-tree + cat-file: no checkout, no hook, no worktree entry, nothing written in the
    repository), the folders build leaves out not written. `with CommitTree(src, rev) as ct:` → ct.tree (the plugin
    folder), ct.commit (the full sha), ct.repo; the folder is removed on the way out, whatever happened."""

    def __init__(self, src, rev):
        self.src = os.path.realpath(src)
        self.repo = _git_top(self.src)
        if not self.repo:
            raise Refused(f"{src} is not in a git checkout — --rev names a commit of the repository holding --src")
        self.commit = _ref_sha(self.repo, rev)
        if not self.commit:
            raise Refused(f"{rev} is no commit in {self.repo}")
        prefix = os.path.relpath(self.src, self.repo).replace(os.sep, "/")
        self.prefix = "" if prefix == "." else prefix
        self.tmp = self.tree = None

    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix="gld-rev-")
        try:
            top = _git_top(self.tmp)
            if top:          # 1.5.13 T review: tree_files would ask that checkout's git — an ignored folder reads empty
                raise Refused(f"the temporary folder {self.tmp} is inside the git checkout {top} — set TMPDIR to a "
                              "folder outside any checkout")
            self.tree = os.path.join(self.tmp, os.path.basename(self.src))
            self._write()
        except BaseException:
            shutil.rmtree(self.tmp, ignore_errors=True)
            raise
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False

    def _write(self):
        args = ["git", "-C", self.repo, "ls-tree", "-r", "-z", "--full-tree", self.commit]
        p = subprocess.run(args + (["--", self.prefix] if self.prefix else []), capture_output=True)
        if p.returncode != 0:
            raise Refused(f"git ls-tree {self.commit[:12]} failed: {p.stderr.decode(errors='replace').strip()[:300]}")
        entries = []
        for item in (e for e in p.stdout.split(b"\0") if e):
            meta, path = item.split(b"\t", 1)
            mode, kind, oid = meta.decode().split(" ")
            path = os.fsdecode(path)
            if self.prefix and not path.startswith(self.prefix + "/"):
                continue                                                 # a neighbour the pathspec let in
            rel = path[len(self.prefix) + 1:] if self.prefix else path
            if kind != "blob":
                raise Refused(f"{self.commit[:12]}: {rel} is a {kind} (a submodule) — --rev copies files only")
            if rel.startswith("/") or any(part in ("", ".", "..") for part in rel.split("/")):
                raise Refused(f"{self.commit[:12]}: an odd path in the tree: {rel!r}")
            if not _excluded(rel):
                entries.append((mode, oid, rel))
        if not any(rel == PLUGIN_JSON for _, _, rel in entries):
            raise Refused(f"commit {self.commit[:12]} has no {self.prefix or '.'}/{PLUGIN_JSON} in {self.repo}")
        p = subprocess.run(["git", "-C", self.repo, "cat-file", "--batch"], capture_output=True,
                           input=b"".join(oid.encode() + b"\n" for _, oid, _ in entries))
        if p.returncode != 0:
            raise Refused(f"git cat-file failed: {p.stderr.decode(errors='replace').strip()[:300]}")
        out, pos = p.stdout, 0
        for mode, oid, rel in entries:
            end = out.index(b"\n", pos)
            head = out[pos:end].decode().split(" ")
            if len(head) != 3 or head[0] != oid:
                raise Refused(f"git cat-file: {oid} not read ({' '.join(head)})")
            size = int(head[2])
            data, pos = out[end + 1:end + 1 + size], end + 1 + size + 1
            target = os.path.join(self.tree, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if mode == "120000":
                os.symlink(os.fsdecode(data), target)
                continue
            with open(target, "wb") as f:
                f.write(data)
            os.chmod(target, 0o755 if mode == "100755" else 0o644)

    def origin(self):
        """What build / release / green_of take instead of the source folder's git state (`path`: the folder the
        commit's tree stands for — a report names it, not the temporary folder removed at the end)."""
        return {"commit": self.commit, "dirty": False, "repo": self.repo, "path": self.src}


def _set_version_text(text, version):
    """plugin.json text with its top-level version replaced, every other byte kept."""
    new, n = re.subn(r'("version"\s*:\s*")[^"]*(")', lambda m: m.group(1) + version + m.group(2), text, count=1)
    if n != 1 or json.loads(new).get("version") != version:
        raise Refused("plugin.json: cannot find its version in the text")
    return new


# --- build --------------------------------------------------------------------------------------------------------

def promoted_md(dev_version, version, rev, dirty):
    return ("# Released build — do not edit this folder by hand\n\n"
            f"- version: {version}\n"
            f"- promoted from: {PLUGIN} {dev_version} (`{PLUGIN_DIR}/` of the development repository)"
            + (f" at commit `{rev}`" + (" with uncommitted changes" if dirty else "") if rev else "") + "\n"
            "- made by: `tools/promote/promote.py build` — a copy of the development tree with the release version\n"
            "  (no rename since the single name). Change the development tree and release again.\n")


RC_DIR = re.compile(r"^(\d+\.\d+\.\d+)-rc\.(\d+)$")


def rc_out(top, parent, version, rev, dirty):
    """1.5.7 R: the next rc folder parent/X.Y.Z-rc.N (N = 1 + the highest there) — refused when the version is released
    (its tag exists in the source repository `top`) or the last rc is this very commit (clean) already."""
    if tag_in([top], version):
        raise Refused(released_note(version, top) + " — an rc is of the next version")
    names = os.listdir(parent) if os.path.isdir(parent) else []
    ns = sorted(int(m.group(2)) for m in map(RC_DIR.match, names) if m and m.group(1) == version)
    if ns and rev and not dirty:
        last = os.path.join(parent, f"{version}-rc.{ns[-1]}", PLUGIN, "PROMOTED.md")
        text = open(last, encoding="utf-8").read() if os.path.isfile(last) else ""
        m = PROVENANCE_COMMIT.search(text)
        if m and m.group(1) == rev and "with uncommitted changes" not in text:
            raise Refused(f"{version}-rc.{ns[-1]} is commit {rev[:12]} already — use it ({os.path.dirname(last)})")
    return os.path.join(parent, f"{version}-rc.{(ns[-1] if ns else 0) + 1}")


def build(src, out, replace=False, allow_dirty=False, rc=False, origin=None, rev=None):
    """The development tree `src` → out/guild-plugin (version X.Y.Z, PROMOTED.md); with rc, `out` is the folder of the
    rc builds and the copy goes to out/X.Y.Z-rc.N/guild-plugin (`rc_out`). `origin` (1.5.8 R, `CommitTree.origin`):
    `src` is a commit's tree outside the repository — its commit, clean, and the repository out must stay outside of.
    1.5.13 T `rev`: build that commit of the repository holding `src`, not its working tree — the commit's plugin
    tree goes to a temporary folder (`CommitTree`, removed at the end; the working tree, the index and the refs are
    not touched). Returns (dst, report)."""
    if rev is not None:
        if origin:
            raise Refused("build takes a commit (rev) or a commit's tree (origin), not both")
        if allow_dirty:
            raise Refused("--allow-dirty does not go with --rev — a commit has no uncommitted changes")
        with CommitTree(src, rev) as ct:
            return build(ct.tree, out, replace, False, rc, origin=ct.origin())
    src = os.path.realpath(src)
    data = plugin_json(src)
    dev_version = data.get("version")
    version = stable_of(dev_version)
    if origin:
        rev, dirty, top = origin["commit"], bool(origin.get("dirty")), origin["repo"]
    else:
        (rev, dirty), top = _source_rev(src), _git_top(src)
    if dirty and not allow_dirty:
        raise Refused(f"{src} has uncommitted changes — release a commit (or pass --allow-dirty for a trial build)")
    out = os.path.realpath(os.path.expanduser(out))
    if rc:
        if replace:
            raise Refused("--rc makes a new rc folder — --replace does not go with it")
        out = rc_out(top, out, version, rev, dirty)
    if top and _inside(out, top):
        raise Refused(f"{out} is inside the source repository {top} — build writes outside it")
    dst = os.path.join(out, PLUGIN)
    if os.path.lexists(dst):
        if not replace:
            raise Refused(f"{dst} exists — pass --replace to make it again")
        if not os.path.isfile(os.path.join(dst, PLUGIN_JSON)):
            raise Refused(f"{dst} exists and is not a plugin folder — not replaced")
        shutil.rmtree(dst)
    os.makedirs(dst)
    report = {"from": {"version": dev_version, "path": origin.get("path", src) if origin else src, "commit": rev,
                       "dirty": dirty},
              "to": {"version": version, "path": dst}, "files": 0, "skipped": [],
              "rc": os.path.basename(out) if rc else None,
              # 1.5.13 T: a build of a released version is no new release (rc_out refuses one; a plain build — a
              # trial, sbx's — is made, with this said)
              "warnings": [released_note(version, top) + " — this build is not a new release"]
              if tag_in([top], version) else []}
    for rel in tree_files(src):
        if _excluded(rel):
            report["skipped"].append(rel)
            continue
        target = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if rel == PLUGIN_JSON:
            with open(os.path.join(src, rel), encoding="utf-8") as f:
                text = f.read()
            with open(target, "w", encoding="utf-8", newline="") as f:
                f.write(_set_version_text(text, version))
        else:
            shutil.copyfile(os.path.join(src, rel), target)
        shutil.copymode(os.path.join(src, rel), target)
        report["files"] += 1
    with open(os.path.join(dst, "PROMOTED.md"), "w", encoding="utf-8") as f:
        f.write(promoted_md(dev_version, version, rev, dirty))
    return dst, report


# --- compare (a release copy = the development tree) ----------------------------------------------------------------

def compare(released, src, names=("the development tree", "the release")):
    """Differences between the development tree `src` and a release copy: none but plugin.json's version,
    PROMOTED.md and the left-out folders. `names`: what to call the two sides (compare_rc: the rc, the release)."""
    fa = {r for r in tree_files(src) if not _excluded(r)}
    fb = {r for r in tree_files(released) if not _excluded(r)}
    diffs = [f"only in {names[0]}: {r}" for r in sorted(fa - fb)]
    diffs += [f"only in {names[1]}: {r}" for r in sorted(fb - fa)]
    for r in sorted(fa & fb):
        pa, pb = os.path.join(src, r), os.path.join(released, r)
        da, ta = _read(pa)
        db, tb = _read(pb)
        if r == PLUGIN_JSON:
            ja, jb = json.loads(ta), json.loads(tb)
            ja.pop("version", None)
            jb.pop("version", None)
            if ja != jb:
                diffs.append(f"{r}: differs beyond the version")
            continue
        if da != db:
            if ta is not None and tb is not None:
                d = list(difflib.unified_diff(ta.splitlines(), tb.splitlines(), r, r + " (release)", n=0, lineterm=""))
                diffs.append(f"{r}: differs\n" + "\n".join(d[:12]))
            else:
                diffs.append(f"{r}: differs (binary)")
        elif (os.stat(pa).st_mode & 0o111) != (os.stat(pb).st_mode & 0o111):
            diffs.append(f"{r}: the executable bit differs")
    return diffs


def rc_plugin(path):
    """An rc folder (X.Y.Z-rc.N holding guild-plugin/) or the guild-plugin folder itself → the plugin folder."""
    p = os.path.realpath(os.path.expanduser(path))
    for cand in (os.path.join(p, PLUGIN), p):
        if os.path.isfile(os.path.join(cand, PLUGIN_JSON)):
            return cand
    raise Refused(f"{path}: no {PLUGIN} build there (neither {PLUGIN}/{PLUGIN_JSON} nor {PLUGIN_JSON} in it)")


def _made_from(plugin):
    """The commit PROMOTED.md says a build was made from, or None."""
    prov = os.path.join(plugin, "PROMOTED.md")
    m = PROVENANCE_COMMIT.search(open(prov, encoding="utf-8").read()) if os.path.isfile(prov) else None
    return m.group(1) if m else None


def compare_rc(released, rc):
    """1.5.8 R: a release (ship's build, or the public tree after the push) = the rc build the real runs were made on
    (~/projects/.gx-promoted/X.Y.Z-rc.N): the same version, every file the same but PROMOTED.md (the -dev.N and the
    commit it names) and the left-out folders. → (differences, {rc, version, rc_commit, commit})"""
    rcp = rc_plugin(rc)
    released = os.path.realpath(released)
    va, vb = plugin_json(rcp).get("version"), plugin_json(released).get("version")
    diffs = [] if va == vb else [f"version: the rc is {va}, the release {vb} — an rc of another version"]
    diffs += compare(released, rcp, ("the rc", "the release"))
    return diffs, {"rc": rcp, "version": va, "rc_commit": _made_from(rcp), "commit": _made_from(released)}


# --- the marketplace entry ------------------------------------------------------------------------------------------

def tag_source(version):
    return {"source": "git-subdir", "url": PUBLIC_URL, "path": PLUGIN_DIR, "ref": TAG_PREFIX + version}


def marketplace_text(text, version, source_mode):
    """The marketplace file with the guild-plugin entry's version (and source: `tag` = git-subdir at the release tag,
    `relative` = ./plugins/guild-plugin) — the file must be standard 2-space JSON so every other byte stays."""
    data = json.loads(text)
    if json.dumps(data, indent=2, ensure_ascii=False) + "\n" != text:
        raise Refused(f"{MARKETPLACE} is not in the standard 2-space JSON form — change the entry by hand")
    entries = [p for p in data.get("plugins", []) if p.get("name") == PLUGIN]
    if len(entries) != 1:
        raise Refused(f"{MARKETPLACE} has {len(entries)} entries for {PLUGIN} (one expected)")
    entry = entries[0]
    old = {"version": entry.get("version"), "source": entry.get("source")}
    entry["version"] = version
    entry["source"] = tag_source(version) if source_mode == "tag" else "./" + PLUGIN_DIR
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n", old


def marketplace_version_text(text, version):
    """Only the guild-plugin entry's version, by text (any formatting); every other value checked unchanged."""
    data = json.loads(text)
    entries = [p for p in data.get("plugins", []) if p.get("name") == PLUGIN]
    if len(entries) != 1:
        return None
    pat = re.compile(r'("name"\s*:\s*"' + re.escape(PLUGIN) + r'"[^{}]*?(?:\{[^{}]*\}[^{}]*?)?"version"\s*:\s*")([^"]*)(")',
                     re.S)
    new, n = pat.subn(lambda m: m.group(1) + version + m.group(3), text, count=1)
    entries[0]["version"] = version
    if n != 1 or json.loads(new) != data:
        raise Refused(f"{MARKETPLACE}: cannot change only the version of the {PLUGIN} entry")
    return new


# --- release --------------------------------------------------------------------------------------------------------

def release_branch(version):
    """The local branch of a public worktree a release is made on (`public-worktree` makes it from origin/main)."""
    return f"{RELEASE_BRANCH_PREFIX}{version}"


def _ref_sha(cwd, ref):
    return _git(cwd, "rev-parse", "-q", "--verify", ref + "^{commit}", check=False) or None


def tag_in(tops, version):
    """1.5.13 T: the first of the repositories `tops` (None entries skipped) holding the release tag of `version`
    (guild-plugin--vX.Y.Z), or None — the one question every path asks before it makes X.Y.Z again."""
    for top in dict.fromkeys(t for t in tops if t):
        if _ref_sha(top, f"refs/tags/{TAG_PREFIX}{version}"):
            return top
    return None


def released_note(version, top):
    """What a path that may not make a released version again says (refusal or warning)."""
    return (f"the tag {TAG_PREFIX}{version} exists in {top} — {version} is released; open the next development "
            "version (`promote.py next-dev --worktree <DIR> --patch|--minor`)")


def _release_head(public, version, branch=None, any_base=False):
    """The branch the release commit goes on → its name. The checkout's own branch when `branch` is not given — it
    must be the public main or release/guild-<version>; a given `branch` must be the checkout's. When the checkout
    knows the public remote's main (refs/remotes/origin/main), HEAD must be that commit: a HEAD behind it makes a
    push the remote refuses, a HEAD ahead of it pushes commits nobody released (1.5.7 R: the coordinator typed
    --branch for every worktree release and checked the base by eye)."""
    head = _git(public, "rev-parse", "--abbrev-ref", "HEAD")
    if branch is not None and head != branch:
        raise Refused(f"{public} is on {head}, not {branch}")
    if branch is None and head not in (PUBLIC_BRANCH, release_branch(version)):
        raise Refused(f"{public} is on {head} — a release is made on {PUBLIC_BRANCH} or {release_branch(version)} "
                      f"(`promote.py public-worktree` makes that one from {PUBLIC_REMOTE}/{PUBLIC_BRANCH}), or name the "
                      "branch with --branch")
    remote_main = _ref_sha(public, f"refs/remotes/{PUBLIC_REMOTE}/{PUBLIC_BRANCH}")
    here = _ref_sha(public, "HEAD")
    if remote_main and here != remote_main and not any_base:
        ahead = _git(public, "rev-list", "--count", f"{remote_main}..HEAD", check=False) or "?"
        behind = _git(public, "rev-list", "--count", f"HEAD..{remote_main}", check=False) or "?"
        raise Refused(f"{public} HEAD {here[:12]} is not {PUBLIC_REMOTE}/{PUBLIC_BRANCH} {remote_main[:12]} ({ahead} "
                      f"ahead, {behind} behind) — a release starts from the public main as the remote has it: "
                      f"`git fetch {PUBLIC_REMOTE}` and `promote.py public-worktree` (or --any-base to release on top "
                      "of it anyway)")
    return head


def release(src, public, branch=None, source_mode="tag", allow_dirty=False, any_base=False, origin=None):
    """Build `src` into the public checkout, edit its marketplace entry, one commit, an annotated tag. No push.
    `origin`: as build's (1.5.8 R, ship --rev)."""
    src, public = os.path.realpath(src), os.path.realpath(public)
    if _git_top(public) != public:
        raise Refused(f"{public} is not the top of a git checkout")
    src_top = origin["repo"] if origin else _git_top(src)
    if src_top and src_top == public:
        raise Refused("the development tree is inside the public checkout — release copies between two repositories")
    mk = os.path.join(public, MARKETPLACE)
    if not os.path.isfile(mk):
        raise Refused(f"{public} has no {MARKETPLACE} — not the public marketplace repository")
    if _git(public, "status", "--porcelain"):
        raise Refused(f"{public} has uncommitted changes — start from a clean checkout of {branch or PUBLIC_BRANCH}")
    version = stable_of(plugin_json(src).get("version"))
    branch = _release_head(public, version, branch, any_base)
    tag = TAG_PREFIX + version
    where = tag_in([public, src_top], version)                 # 1.5.13 T: the development repository's tags too
    if where:
        raise Refused(released_note(version, where) + " — a released version is never made again")
    with open(mk, encoding="utf-8") as f:
        mk_text = f.read()
    new_mk, old = marketplace_text(mk_text, version, source_mode)     # refuse before anything is written
    work = tempfile.mkdtemp(prefix="gld-release-")
    try:
        built, rep = build(src, work, allow_dirty=allow_dirty, origin=origin)
        dst = os.path.join(public, PLUGIN_DIR)
        if os.path.lexists(dst):
            shutil.rmtree(dst)
        shutil.copytree(built, dst)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    with open(mk, "w", encoding="utf-8", newline="") as f:
        f.write(new_mk)
    _git(public, "add", "-A", "--", PLUGIN_DIR, MARKETPLACE)
    staged = [p for p in (_git(public, "diff", "--cached", "--name-only") or "").splitlines() if p]
    stray = [p for p in staged if not (p == MARKETPLACE or p.startswith(PLUGIN_DIR + "/"))]
    if stray:
        raise Refused(f"staged files outside the release: {stray[:5]}")
    short = (rep["from"]["commit"] or "")[:7]
    msg = (f"{PLUGIN} {version} — released from {PLUGIN} {rep['from']['version']}" + (f" ({short})" if short else "")
           + "\n\nMade by tools/promote/promote.py release: the development tree copied as it is (no rename), "
           f"version {version},\nthe marketplace entry " + ("at the tag " + tag if source_mode == "tag" else
                                                              "at ./" + PLUGIN_DIR) + ".\n")
    _git(public, "commit", "-q", "-m", msg)
    _git(public, "tag", "-a", tag, "-m", f"{PLUGIN} {version}")
    commit = _git(public, "rev-parse", "HEAD")
    return {"version": version, "tag": tag, "commit": commit, "from": rep["from"], "files": rep["files"],
            "staged": len(staged), "marketplace": {"before": old, "source": source_mode},
            "push": f"git -C {public} push --atomic {PUBLIC_REMOTE} {push_ref(branch)} {tag}",
            "confirm": f"git -C {public} ls-remote {PUBLIC_REMOTE} refs/heads/{PUBLIC_BRANCH} 'refs/tags/{tag}^{{}}'"}


def push_ref(branch):
    """The refspec that puts the release commit on the public main: a release made on a local branch (a worktree of
    the public repository, release/guild-X.Y.Z) goes to main, never to a branch of its own name."""
    return branch if branch == PUBLIC_BRANCH else f"{branch}:{PUBLIC_BRANCH}"


# --- public-worktree (1.5.7 R) ----------------------------------------------------------------------------------------

def public_worktree(src, path, repo=None, fetch=True):
    """A new worktree of the public repository at `path` on release/guild-<version of src>, made from the remote's
    main (fetched first unless fetch=False) — the checkout `release` / `ship` take, so the user's own checkout of the
    repository stays as it is. `repo`: any checkout of the public repository (default: the one holding `src` — the
    development line and the public main share one repository). Nothing is pushed; `git fetch` is the only network
    use. → {path, branch, base, version, release}"""
    src = os.path.realpath(src)
    version = stable_of(plugin_json(src).get("version"))
    repo = os.path.realpath(os.path.expanduser(repo)) if repo else _git_top(src)
    if not repo or not _git_top(repo):
        raise Refused(f"{repo or src} is not in a git checkout — pass --repo, a checkout of the public repository")
    path = os.path.realpath(os.path.expanduser(path))
    if os.path.lexists(path):
        raise Refused(f"{path} exists — a public worktree is made new (remove the old one with "
                      f"`git -C {repo} worktree remove {path}`)")
    tops = [repo, _git_top(src)]                          # 1.5.13 T: --repo's tags and the development repository's
    where = tag_in(tops, version)
    if where:
        raise Refused(released_note(version, where))
    branch = release_branch(version)
    if _ref_sha(repo, f"refs/heads/{branch}"):
        raise Refused(f"the branch {branch} exists already — remove its worktree and the branch "
                      f"(`git -C {repo} worktree list`, `git -C {repo} branch -D {branch}`) or release in it")
    if fetch:
        _git(repo, "fetch", "--quiet", PUBLIC_REMOTE, PUBLIC_BRANCH)
    base_ref = f"refs/remotes/{PUBLIC_REMOTE}/{PUBLIC_BRANCH}"
    base = _ref_sha(repo, base_ref)
    if not base:
        raise Refused(f"{repo} has no {PUBLIC_REMOTE}/{PUBLIC_BRANCH} — the public repository must be its "
                      f"`{PUBLIC_REMOTE}` remote")
    _git(repo, "worktree", "add", "--quiet", "--no-track", "-b", branch, path, base)
    tool = os.path.join(src, "tools", "promote", "promote.py")
    return {"path": path, "branch": branch, "base": base, "version": version, "fetched": fetch,
            "release": f"python3 -I -B {tool} ship --src {src} --public {path} --out <DIR>",
            "remove": [f"git -C {repo} worktree remove {path}", f"git -C {repo} branch -D {branch}"]}


# --- check-version / check-names / next-dev ---------------------------------------------------------------------------

# --- ship (1.5.6 G1 N5) ------------------------------------------------------------------------------------------------

GREEN_DIR = "run-all"
"""<engine home>/run-all/green-<commit>.json — tests/run_all.py's record of a whole green run of a clean plugin tree
at that commit (the engine's paths.run_all_green; the same rule here, this tool is standard library only)."""


def green_dir(environ=None):
    env = os.environ if environ is None else environ
    home = env.get("GLD_ENGINE_HOME") or os.path.join(os.path.expanduser("~"), ".gld")
    return os.path.join(os.path.realpath(os.path.expanduser(home)), GREEN_DIR)


def green_of(src, gdir, origin=None):
    """The green record of `src`'s commit (or origin's — 1.5.8 R ship --rev) → (record, None) or (None, why not)."""
    rev, dirty = (origin["commit"], False) if origin else _source_rev(src)
    if not rev:
        return None, f"{src} is not in a git repository — ship releases a commit"
    if dirty:
        return None, f"{src} has uncommitted changes — ship releases a commit"
    path = os.path.join(gdir, f"green-{rev}.json")
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
    except FileNotFoundError:
        return None, (f"no green run_all of {rev[:12]} ({path} missing) — run `bash tests/run_all.sh` on this commit "
                      "(the whole suite, a clean tree) first")
    except (OSError, ValueError) as e:
        return None, f"the green record {path} cannot be read ({e})"
    if not (isinstance(rec, dict) and rec.get("commit") == rev and rec.get("ok") is True and rec.get("full") is True
            and rec.get("dirty") is False):
        return None, f"the record {path} is no whole green run of a clean tree at {rev[:12]}"
    return dict(rec, path=path), None


def ship(src, public, out, branch=None, source_mode="tag", replace=False, gdir=None, say=print, any_base=False,
         rev=None, rc=None):
    """version unreleased → run_all's green record of the source commit → build → compare → (with rc) compare rc →
    check-names → check-excluded → check-version (the build) → release → check-version (the public tree). → the report
    {ok, steps: [{step, ok, detail}], …, push, next}; the first failed step ends it, its whole list of problems in
    `problems`. Never pushes.
    1.5.8 R `rev`: release that commit, not `src`'s working tree (which may be anywhere, dirty or not) — its plugin
    tree goes to a temporary folder (`CommitTree`, removed at the end) and the first step `source commit` names it.
    `rc`: the rc folder the real runs were made on — the build must equal it (`compare_rc`) before release."""
    src = os.path.realpath(src)
    rcp = rc_plugin(rc) if rc else None                                  # a wrong --rc is refused before anything
    if rev is None:
        return _ship(src, src, None, public, out, branch, source_mode, replace, gdir, say, any_base, rcp)
    with CommitTree(src, rev) as ct:
        return _ship(ct.tree, src, ct, public, out, branch, source_mode, replace, gdir, say, any_base, rcp)


def _ship(tree, src, ct, public, out, branch, source_mode, replace, gdir, say, any_base, rcp):
    """ship's steps on `tree` (`src` itself, or a commit's tree `ct` — then origin says its commit and repository)."""
    origin = ct.origin() if ct else None
    steps = []

    def step(name, ok, detail="", problems=None):
        steps.append({"step": name, "ok": bool(ok), "detail": detail})
        say(f"  {'ok  ' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""))
        if not ok and problems:
            steps[-1]["problems"] = list(problems)
        return ok

    def done(ok, **extra):
        rep = dict({"ok": ok, "steps": steps}, **extra)
        if not ok and steps and steps[-1].get("problems"):
            rep["problems"] = steps[-1]["problems"]
        return rep

    def first(items):
        return (": " + items[0].splitlines()[0]) if items else ""

    if ct:
        step("source commit", True, f"{ct.commit} ({ct.prefix or '.'} of that commit — the working tree of {src} "
                                    "is not used)")
    released, why = released_already(tree, public, origin["repo"] if origin else None)
    if not step("version unreleased", not why, why or f"{released}: no tag {TAG_PREFIX}{released} yet"):
        return done(False)
    rec, why = green_of(tree, gdir or green_dir(), origin)
    if not step("run_all green", rec, why or f"{rec['tests']} tests, at {rec.get('at')} ({rec['path']})"):
        return done(False)
    try:
        built, rep = build(tree, out, replace=replace, origin=origin)
    except Refused as e:
        step("build", False, str(e))
        return done(False)
    step("build", True, f"{rep['to']['version']} from {rep['from']['version']}: {built} ({rep['files']} files)")
    diffs = compare(built, tree)
    if not step("compare", not diffs, f"{len(diffs)} difference(s)" + first(diffs), diffs):
        return done(False, built=built)
    if rcp:
        diffs, info = compare_rc(built, rcp)
        same = (f"made from {(info['rc_commit'] or '?')[:12]}, the same commit" if info["rc_commit"] and info["rc_commit"] == info["commit"]
                else f"made from {(info['rc_commit'] or '?')[:12]}, this release from {(info['commit'] or '?')[:12]}")
        if not step("compare rc", not diffs, f"{info['rc']}: {len(diffs)} difference(s)" + first(diffs)
                    + f" ({same})", diffs):
            return done(False, built=built, rc=info)
    names = [f"{r}:{i}: {t}" for r, i, t in check_names(built)]
    if not step("check-names", not names, f"{len(names)} problem(s)" + first(names), names):
        return done(False, built=built)
    excl = [f"{r}:{i}: {t}" for r, i, t in check_excluded(built)]
    if not step("check-excluded", not excl, f"{len(excl)} problem(s)" + first(excl), excl):
        return done(False, built=built)
    cv = check_version(built)
    if not step("check-version (build)", not cv["problems"], f"{cv['kind']} {cv['version']}" + first(cv["problems"]),
                cv["problems"]):
        return done(False, built=built)
    try:
        rel = release(tree, public, branch, source_mode, any_base=any_base, origin=origin)
    except Refused as e:
        step("release", False, str(e))
        return done(False, built=built)
    step("release", True, f"commit {rel['commit'][:12]}, tag {rel['tag']} (local)")
    pub = os.path.realpath(public)
    cv = check_version(os.path.join(pub, PLUGIN_DIR), os.path.join(pub, MARKETPLACE))
    undo = [f"git -C {pub} tag -d {rel['tag']}", f"git -C {pub} reset --hard HEAD~1"]
    if not step("check-version (public)", not cv["problems"], f"{cv['kind']} {cv['version']}" + first(cv["problems"]),
                cv["problems"]):
        return done(False, built=built, release=rel, undo=undo)
    nxt = [rel["push"],
           rel["confirm"] + f"   # after the push: both lines {rel['commit'][:12]}",
           f"update the installed plugin from the marketplace (Claude Code: /plugin → marketplace update) — "
           f"{PLUGIN} {rel['version']} at the tag {rel['tag']}",
           f"python3 -I -B {os.path.join(src, 'tools', 'promote', 'promote.py')} next-dev {src} --worktree <DIR> "
           "--patch   # or --minor — after the push: branch feat/gld-<next>, the version bumped, one commit"]
    return done(True, built=built, release=rel, undo=undo, next=nxt, push=rel["push"])


def released_already(src, public, repo=None):
    """(X.Y.Z, None) when the development tree's release version has no tag yet in the development repository (`repo`,
    default the one holding `src`) nor in the public checkout, else (X.Y.Z or None, why) — 1.5.7 R: after the 1.5.6
    release the line went on at 1.5.6-dev.1 (no next-dev), and a ship of it would build, compare and check before
    release refused the existing tag."""
    try:
        version = stable_of(plugin_json(src).get("version"))
    except (Refused, OSError, ValueError) as e:
        return None, str(e)
    top = tag_in([repo or _git_top(src), _git_top(public) if os.path.isdir(public) else None], version)
    return version, (released_note(version, top) + " and release that" if top else None)


def check_version(root, marketplace=None):
    """The version rule of a development or a released tree → {kind, version, problems, warnings}. 1.5.13 T
    `warnings` (exit 0 still): a development tree X.Y.Z-dev.N whose repository holds the tag of X.Y.Z — the line went
    on after the release without next-dev (1.5.6: 27 commits); the commit that was released warns the same."""
    root = os.path.realpath(root)
    problems, warnings = [], []
    version = plugin_json(root).get("version") or ""
    entries = []
    if marketplace:
        with open(marketplace, encoding="utf-8") as f:
            entries = [p for p in json.load(f).get("plugins", []) if p.get("name") == PLUGIN]
    if re.match(DEV_RULE, version):
        kind = "development"
        for e in entries:
            if e.get("version") != version:
                problems.append(f"{marketplace}: {PLUGIN} {e.get('version')} ≠ {PLUGIN_JSON} {version} — update both")
        top = tag_in([_git_top(root)], stable_of(version))
        if top:
            warnings.append(released_note(stable_of(version), top) + f" — this tree is still at {version}")
    elif re.match(STABLE_RULE, version):
        kind = "release"
        if marketplace and len(entries) != 1:
            problems.append(f"{marketplace}: {len(entries)} entries for {PLUGIN} (one expected)")
        for e in entries:
            if e.get("version") != version:
                problems.append(f"{marketplace}: {PLUGIN} {e.get('version')} ≠ {PLUGIN_JSON} {version} — update both")
            src = e.get("source")
            if isinstance(src, dict) and src.get("ref") not in (None, TAG_PREFIX + version):
                problems.append(f"{marketplace}: the {PLUGIN} entry points at {src.get('ref')}, not {TAG_PREFIX}{version}")
        prov = os.path.join(root, "PROMOTED.md")
        text = open(prov, encoding="utf-8").read() if os.path.isfile(prov) else ""
        m = PROVENANCE.search(text)
        if not m:
            problems.append("PROMOTED.md: no `promoted from: <plugin> <X.Y.Z-dev.N>` line — a released tree is made by "
                            "promote.py build only")
        elif m.group(1) != version:
            problems.append(f"PROMOTED.md: released from {m.group(0).split()[-1]}, so the version is {m.group(1)}, "
                            f"not {version}")
    else:
        kind = "unknown"
        problems.append(f"{PLUGIN_JSON}: version {version} is neither X.Y.Z-dev.N (development) nor X.Y.Z (release)")
    return {"kind": kind, "version": version, "problems": problems, "warnings": warnings}


def check_names(root):
    """[(rel, line no, text)] of lines that name the retired development channel without an `old-channel:` comment
    (paths too: line 0)."""
    root = os.path.realpath(root)
    bad = []
    for rel in tree_files(root):
        if _excluded(rel):
            continue
        if OLD_NAMES.search(rel):
            bad.append((rel, 0, rel))
        data, text = _read(os.path.join(root, rel))
        if text is None:
            continue
        for i, ln in enumerate(text.splitlines(), 1):
            if OLD_NAMES.search(ln) and not OLD_TAG.search(ln):
                bad.append((rel, i, ln.strip()[:160]))
    return bad


# Nothing a released tree runs may lean on what build leaves out (EXCLUDE_DIRS) — then the development tree's green
# tests say the release copy is green too, without running the engine suite again in it. A shipped script (.py,
# .sh, or a file starting with #!) may name a left-out folder only (a) inside a test class or function whose
# unittest.skipUnless / skipIf guard names a left-out folder too (it is skipped in the release copy), or (b) in a
# file below, which names the folders without needing them.
EXCLUDED_REF_OK = {
    "tools/promote/promote.py": "the tool that leaves them out",
    "tests/promote_test.sh": "a synthetic tree's records — build must leave them out",
    "tests/release_tree_test.sh": "sees that the release copy has no tools/out",
    "skills/gld/engine/tools/convert_config.py": "its default --out and the decisions file it is told to read (help, docs)",
    "skills/gld/engine/tests/test_sprint_cli.py": "an allow-list of paths a whole-tree scan may find the flag in",
}


def _excluded_patterns():
    pats = []
    for d in EXCLUDE_DIRS:
        parent, name = d.rstrip("/").split("/")[-2:]
        pats.append(re.compile(re.escape(f"{parent}/{name}") + r"(?![\w.-])"))
        pats.append(re.compile(r"""["']""" + re.escape(parent) + r"""["']\s*,\s*["']""" + re.escape(name) + r"""["']"""))
    return pats


def _guarded_lines(text, pats):
    """Line ranges of the classes / functions of Python `text` that a skipUnless / skipIf naming a left-out folder
    guards (None when the text does not parse)."""
    import ast
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    ranges = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            f = dec.func if isinstance(dec, ast.Call) else None
            fname = getattr(f, "attr", None) or getattr(f, "id", None)
            if fname in ("skipUnless", "skipIf") and any(p.search(ast.get_source_segment(text, dec) or "") for p in pats):
                ranges.append((min([node.lineno] + [d.lineno for d in node.decorator_list]), node.end_lineno))
    return ranges


def _is_script(rel, data):
    return rel.endswith((".py", ".sh")) or data.startswith(b"#!")


def check_excluded(root):
    """[(rel, line no, text)] of shipped script lines that name a folder build leaves out, unguarded."""
    root = os.path.realpath(root)
    pats = _excluded_patterns()
    bad = []
    for rel in tree_files(root):
        if _excluded(rel) or rel in EXCLUDED_REF_OK:
            continue
        data, text = _read(os.path.join(root, rel))
        if text is None or not _is_script(rel, data):
            continue
        hits = [(i, ln) for i, ln in enumerate(text.splitlines(), 1) if any(p.search(ln) for p in pats)]
        if not hits:
            continue
        ranges = _guarded_lines(text, pats) if rel.endswith(".py") else []
        for i, ln in hits:
            if not any(a <= i <= b for a, b in ranges or ()):
                bad.append((rel, i, ln.strip()[:160]))
    return bad


def next_dev(root, marketplace=None, step="minor"):
    """The development version after a release (step minor: X.(Y+1).0-dev.1, patch: X.Y.(Z+1)-dev.1) or during
    development (n: X.Y.Z-dev.(N+1)) — plugin.json and the repository's marketplace entry, together."""
    root = os.path.realpath(root)
    old = plugin_json(root).get("version")
    m = re.match(DEV_RULE, old or "")
    if not m:
        raise Refused(f"version {old} is no development version (X.Y.Z-dev.N)")
    x, y, z, n = (int(g) for g in m.groups())
    new = {"minor": f"{x}.{y + 1}.0-dev.1", "patch": f"{x}.{y}.{z + 1}-dev.1", "n": f"{x}.{y}.{z}-dev.{n + 1}"}[step]
    pj = os.path.join(root, PLUGIN_JSON)
    with open(pj, encoding="utf-8") as f:
        text = f.read()
    changes = [(pj, _set_version_text(text, new))]
    if marketplace:
        with open(marketplace, encoding="utf-8") as f:
            mtext = f.read()
        mnew = marketplace_version_text(mtext, new)
        if mnew is not None:
            changes.append((marketplace, mnew))
    for path, t in changes:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(t)
    return {"from": old, "to": new, "files": [p for p, _ in changes]}



def _show(repo, rev, rel):
    p = subprocess.run(["git", "-C", repo, "show", f"{rev}:{rel}"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else None


def next_dev_worktree(root, path, step, rev=None, branch=None):
    """1.5.7 R: open the development line after a release — a new branch feat/gld-<next X.Y.Z> and its worktree at
    `path`, made from `rev` (default: the commit the release was made from, PROMOTED.md's `at commit` in the tag),
    its plugin.json and marketplace entry at the next X.Y.Z-dev.1 (step minor or patch — no default: 1.5.x took patch,
    the in-place default is minor), one commit. Refused unless the version at `rev` is released (its tag exists) and
    `rev` holds the released commit. Nothing is pushed."""
    if step not in ("minor", "patch"):
        raise Refused("next-dev --worktree needs --minor or --patch (the next release is X.(Y+1).0 or X.Y.(Z+1))")
    repo = _git_top(os.path.realpath(root))
    if not repo:
        raise Refused(f"{root} is not in a git checkout")
    rel_pj = f"{PLUGIN_DIR}/{PLUGIN_JSON}"
    text = _show(repo, rev, rel_pj) if rev else open(os.path.join(root, PLUGIN_JSON), encoding="utf-8").read()
    if text is None:
        raise Refused(f"{rev} has no {rel_pj} in {repo}")
    released = stable_of(json.loads(text).get("version"))
    tag = TAG_PREFIX + released
    tag_commit = _ref_sha(repo, f"refs/tags/{tag}")
    if not tag_commit:
        raise Refused(f"{released} is not released — no tag {tag} in {repo} (`git fetch --tags`, or release first)")
    m = PROVENANCE_COMMIT.search(_show(repo, tag, f"{PLUGIN_DIR}/PROMOTED.md") or "")
    made_from = _ref_sha(repo, m.group(1)) if m else None
    if not made_from:
        raise Refused(f"the tag {tag} names no commit it was released from (PROMOTED.md `at commit`) — pass --from")
    base = _ref_sha(repo, rev or made_from)
    if not base:
        raise Refused(f"{rev} is no commit in {repo}")
    if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", made_from, base]).returncode != 0:
        raise Refused(f"{rev} does not hold {made_from[:12]}, the commit {released} was released from")
    x, y, z = (int(g) for g in released.split("."))
    new = f"{x}.{y + 1}.0-dev.1" if step == "minor" else f"{x}.{y}.{z + 1}-dev.1"
    branch = branch or DEV_BRANCH_PREFIX + new.split("-")[0]
    if _ref_sha(repo, f"refs/heads/{branch}"):
        raise Refused(f"the branch {branch} exists already — the line is open (`git -C {repo} worktree list`)")
    path = os.path.realpath(os.path.expanduser(path))
    if os.path.lexists(path):
        raise Refused(f"{path} exists — the worktree is made new")
    _git(repo, "worktree", "add", "--quiet", "--no-track", "-b", branch, path, base)
    plug = os.path.join(path, PLUGIN_DIR)
    mk = os.path.join(path, MARKETPLACE)
    bumped = next_dev(plug, mk if os.path.isfile(mk) else None, "patch" if step == "patch" else "minor")
    if bumped["to"] != new:
        raise Refused(f"{plug} is at {bumped['from']}, not a {released} development version — the worktree stays "
                      f"for a look: {path}")
    _git(path, "add", "--", *[os.path.relpath(p, path) for p in bumped["files"]])
    _git(path, "commit", "-q", "-m", f"chore(gld): open {new} after the {released} release ({tag}, public "
                                     f"{tag_commit[:8]})")
    published = None
    remote_main = _ref_sha(repo, f"refs/remotes/{PUBLIC_REMOTE}/{PUBLIC_BRANCH}")
    if remote_main:
        published = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", tag_commit,
                                    remote_main]).returncode == 0
    return {"from": bumped["from"], "to": new, "branch": branch, "worktree": path, "base": base,
            "made_from": made_from, "tag": tag, "commit": _git(path, "rev-parse", "HEAD"), "files": bumped["files"],
            "published": published}


# --- command line ---------------------------------------------------------------------------------------------------

SHOW_MAX = 40                                         # ship's text output: a failed step's problems shown
HERE = os.path.dirname(os.path.realpath(__file__))
PLUGIN_ROOT = os.path.dirname(os.path.dirname(HERE))


def _repo_marketplace(root):
    top = _git_top(root)
    cand = os.path.join(top, MARKETPLACE) if top else None
    return cand if cand and os.path.isfile(cand) else None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="promote.py", description="Guild release tool (single name)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--src", default=PLUGIN_ROOT)
    b.add_argument("--out", required=True)
    b.add_argument("--replace", action="store_true")
    b.add_argument("--allow-dirty", action="store_true")
    b.add_argument("--rc", action="store_true", help="1.5.7 R: --out is the folder of the rc builds; the copy goes to "
                   "OUT/X.Y.Z-rc.N/guild-plugin, N the next free")
    b.add_argument("--rev", help="1.5.13 T: build this commit of the repository holding --src, not its working tree "
                   "— its plugin tree is read into a temporary folder, removed at the end")
    b.add_argument("--json", action="store_true")
    r = sub.add_parser("release")
    r.add_argument("--public", required=True)
    r.add_argument("--src", default=PLUGIN_ROOT)
    r.add_argument("--branch", help="default: the checkout's branch — main or release/guild-X.Y.Z")
    r.add_argument("--source", choices=("tag", "relative"), default="tag")
    r.add_argument("--allow-dirty", action="store_true")
    r.add_argument("--any-base", action="store_true", help="release even when HEAD is not origin/main")
    r.add_argument("--json", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("released")
    cg = c.add_mutually_exclusive_group()
    cg.add_argument("--src", help="the development tree to compare with (default: this tool's)")
    cg.add_argument("--rc", metavar="DIR", help="1.5.8 R: compare with an rc build instead — DIR = X.Y.Z-rc.N (or its "
                    "guild-plugin folder); the same version, every file the same but PROMOTED.md")
    v = sub.add_parser("check-version")
    v.add_argument("root", nargs="?", default=PLUGIN_ROOT)
    v.add_argument("--marketplace")
    n = sub.add_parser("check-names")
    n.add_argument("root", nargs="?", default=PLUGIN_ROOT)
    x = sub.add_parser("check-excluded")
    x.add_argument("root", nargs="?", default=PLUGIN_ROOT)
    d = sub.add_parser("next-dev")
    d.add_argument("root", nargs="?", default=PLUGIN_ROOT)
    d.add_argument("--marketplace", help="default: the repository's .claude-plugin/marketplace.json")
    g = d.add_mutually_exclusive_group()
    g.add_argument("--minor", dest="step", action="store_const", const="minor")
    g.add_argument("--patch", dest="step", action="store_const", const="patch")
    g.add_argument("--n", dest="step", action="store_const", const="n")
    d.add_argument("--worktree", metavar="DIR", help="1.5.7 R: open the line after a release — a new branch "
                   "feat/gld-<next> and its worktree DIR, the version bumped there, one commit (--minor or --patch)")
    d.add_argument("--from", dest="rev", metavar="REV", help="with --worktree: the commit the line starts from "
                   "(default: the one the release was made from; it must hold that one)")
    d.add_argument("--branch", help="with --worktree: default feat/gld-<next X.Y.Z>")
    w = sub.add_parser("public-worktree")                                       # 1.5.7 R
    w.add_argument("--path", required=True, help="the new worktree (must not exist)")
    w.add_argument("--src", default=PLUGIN_ROOT)
    w.add_argument("--repo", help="a checkout of the public repository (default: the one holding --src)")
    w.add_argument("--no-fetch", action="store_true", help="use origin/main as the checkout has it")
    w.add_argument("--json", action="store_true")
    s = sub.add_parser("ship")                                                  # 1.5.6 G1 N5
    s.add_argument("--public", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--src", default=PLUGIN_ROOT)
    s.add_argument("--branch", help="default: the checkout's branch — main or release/guild-X.Y.Z")
    s.add_argument("--source", choices=("tag", "relative"), default="tag")
    s.add_argument("--replace", action="store_true")
    s.add_argument("--any-base", action="store_true", help="release even when HEAD is not origin/main")
    s.add_argument("--green-dir", help="default: <GLD_ENGINE_HOME or ~/.gld>/run-all")
    s.add_argument("--rev", help="1.5.8 R: release this commit (its green record needed), not the working tree of --src "
                   "— its plugin tree is read into a temporary folder, removed at the end")
    s.add_argument("--rc", metavar="DIR", help="1.5.8 R: the rc folder the real runs were made on (X.Y.Z-rc.N) — the "
                   "build must equal it before release")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "build":
            dst, rep = build(a.src, a.out, a.replace, a.allow_dirty, a.rc, rev=a.rev)
            if a.json:
                print(json.dumps(rep, ensure_ascii=False))
            else:
                print(f"built {PLUGIN} {rep['to']['version']} from {rep['from']['version']}"
                      + (f" as {rep['rc']}" if rep["rc"] else "") + f": {dst}")
                if a.rev:
                    named = "" if a.rev == rep["from"]["commit"] else f" ({a.rev})"
                    print(f"  commit {rep['from']['commit']}{named} — the working tree of {rep['from']['path']} not used")
                print(f"  {rep['files']} files, {len(rep['skipped'])} left out")
                for w in rep["warnings"]:
                    print(f"warning: {w}")
            return 0
        if a.cmd == "release":
            rep = release(a.src, a.public, a.branch, a.source, a.allow_dirty, a.any_base)
            if a.json:
                print(json.dumps(rep, ensure_ascii=False))
            else:
                print(f"released {PLUGIN} {rep['version']} from {rep['from']['version']}: commit {rep['commit'][:12]}, "
                      f"tag {rep['tag']} ({rep['staged']} files staged; marketplace source: {rep['marketplace']['source']})")
                print("  not pushed — after the checks a human runs the push on the last line:")
                print(rep["push"])
            return 0
        if a.cmd == "compare":
            if a.rc:
                diffs, info = compare_rc(a.released, a.rc)
                print(f"rc {info['rc']}: made from {info['rc_commit'] or '?'}; the release from {info['commit'] or '?'}")
            else:
                diffs = compare(a.released, a.src or PLUGIN_ROOT)
            for x in diffs:
                print(x)
            print(f"compare{' --rc' if a.rc else ''}: {'OK' if not diffs else 'FAIL'} ({len(diffs)} difference(s))")
            return 1 if diffs else 0
        if a.cmd == "check-version":
            res = check_version(a.root, a.marketplace)
            for p in res["problems"]:
                print(p)
            for w in res["warnings"]:
                print(f"warning: {w}")
            print(f"check-version: {res['kind']} {res['version']} {'OK' if not res['problems'] else 'FAIL'}"
                  + (f" ({len(res['warnings'])} warning(s))" if res["warnings"] else ""))
            return 1 if res["problems"] else 0
        if a.cmd == "check-names":
            bad = check_names(a.root)
            for rel, i, text in bad:
                print(f"{rel}:{i}: names the retired development channel — rename it or tag the line "
                      f"`old-channel: <why>`\n    {text}")
            print(f"check-names: {len(bad)} problem(s)")
            return 1 if bad else 0
        if a.cmd == "check-excluded":
            bad = check_excluded(a.root)
            for rel, i, text in bad:
                print(f"{rel}:{i}: names a folder build leaves out ({', '.join(EXCLUDE_DIRS)}) outside a skipUnless / "
                      f"skipIf that names it — the release copy would fail here\n    {text}")
            print(f"check-excluded: {len(bad)} problem(s)")
            return 1 if bad else 0
        if a.cmd == "ship":
            rep = ship(a.src, a.public, a.out, a.branch, a.source, a.replace, a.green_dir,
                       say=(lambda t: None) if a.json else print, any_base=a.any_base, rev=a.rev, rc=a.rc)
            if a.json:
                print(json.dumps(rep, ensure_ascii=False))
                return 0 if rep["ok"] else 1
            if rep["ok"]:
                pub = os.path.realpath(a.public)
                print(f"ship: {PLUGIN} {rep['release']['version']} released locally — nothing pushed. A human, after "
                      f"looking at the commit (git -C {pub} show --stat HEAD):")
                for i, line in enumerate(rep["next"], 1):
                    print(f"  {i}. {line}")
                print("the push (1.), alone on the last line:")
                print(rep["push"])
                return 0
            problems = rep.get("problems") or []
            if len(problems) > 1:                                        # the step's line names the first only
                print(f"  {rep['steps'][-1]['step']}: all {len(problems)} —")
                for line in problems[:SHOW_MAX]:
                    print("    " + line.splitlines()[0])
                if len(problems) > SHOW_MAX:
                    print(f"    … {len(problems) - SHOW_MAX} more (--json has them all)")
            print(f"ship: FAIL at {rep['steps'][-1]['step']} — nothing pushed")
            if rep.get("release"):
                print("  the release commit and tag are local only; to undo them:")
                for line in rep["undo"]:
                    print(f"  {line}")
            return 1
        if a.cmd == "public-worktree":
            rep = public_worktree(a.src, a.path, a.repo, fetch=not a.no_fetch)
            if a.json:
                print(json.dumps(rep, ensure_ascii=False))
                return 0
            print(f"public-worktree: {rep['path']} on {rep['branch']} at {PUBLIC_REMOTE}/{PUBLIC_BRANCH} "
                  f"{rep['base'][:12]}" + ("" if rep["fetched"] else " (not fetched)") + f" — for {PLUGIN} {rep['version']}")
            print(f"  next: {rep['release']}")
            return 0
        if a.cmd == "next-dev" and a.worktree:
            if a.marketplace is not None:
                raise Refused("--marketplace is the worktree's own with --worktree")
            rep = next_dev_worktree(a.root, a.worktree, a.step, a.rev, a.branch)
            print(f"next-dev: {rep['from']} → {rep['to']} on {rep['branch']} at {rep['worktree']} — commit "
                  f"{rep['commit'][:12]} on {rep['base'][:12]} (after {rep['tag']}; nothing pushed)")
            if rep["published"] is False:
                print(f"  note: {rep['tag']} is not on {PUBLIC_REMOTE}/{PUBLIC_BRANCH} as this checkout knows it — "
                      "the release is not pushed yet (or not fetched)")
            return 0
        if a.cmd == "next-dev":
            if a.rev or a.branch:
                raise Refused("--from and --branch go with --worktree")
            mk = a.marketplace if a.marketplace is not None else _repo_marketplace(a.root)
            rep = next_dev(a.root, mk, a.step or "minor")
            print(f"next-dev: {rep['from']} → {rep['to']} ({', '.join(rep['files'])})")
            return 0
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
