"""Readiness E4 (#1910): read-only git facts about an Issue — mechanical, never a verdict.

Three users, one rule: the engine collects, a human (or a role) judges.

  1. The bug guard of the plan-gate (rule 1): is this a bug Issue? `bug_evidence` — a bug label on the
     Issue (defaults.BUG_LABELS), or an analysis.md of this Issue's branch that recorded `type: bug`, or a
     procedure that already runs a template with a repro-red step.
  2. The not-reproduced stop (rule 2): the reproduction test (paths, size, its test declarations), the
     repro-red runs on the code before the fix, and the commits on the recorded base since the Issue was
     written that touched a RELATED file. The engine never concludes "already fixed": a green run cannot
     tell "fixed already" from "the test is wrong" or "cannot be reproduced here".
  3. in:git-history.md of analyze (rule 3, an aid only): commits since the Issue was written on the paths
     the Issue names, where the Issue's code tokens are at the base, and which commits since then added or
     removed them. Nothing here decides anything.
  4. in:repo-facts.md of qa and the done-gate leader (1.1.10, word_app #2136): a project rule may ask a document
     for the RAW output of read-only git commands (the newest tag and its date, a file's last commit on the base
     branch after `git fetch origin`). A judge session has no shell, so the engine fetches (the base branch, the
     tags) and runs those commands itself — `repo_facts_md` — and the role copies the output. No verdict either.
  5. in:code-search.md of the reading roles (1.1.11, rule-coverage #6 / #24): a judge or review session can Read but
     not search; `code_search_md` runs `git grep` at the branch HEAD for the Issue's and its documents' tokens and
     lists the folders of the changed files. No verdict either.
  6. policy.methods' repository facts (1.2.0 R8b, features.methods): `method_facts_at` — the tracked paths at the
     base, the dependency names of the manifests (METHOD_MANIFESTS) and the tag names. The signals are policy's; an
     unreadable fact is unknown, never false.

Related files (rule 2), in this order, each kept only when it exists in the recorded base tree:
  a. the reproduction files themselves (a reproduction that edits an existing test file);
  b. what a reproduction file imports: quoted specs of import / export / part / from / require / include
     lines, Python `from x.y import` / `import x.y`; resolved relative to the file, `package:<name>/…` of the
     repository's own Dart package (pubspec.yaml `name:`) to `lib/…`, dotted modules to paths, then tried
     as-is and with the usual source suffixes;
  c. paths named in diagnosis.md and analysis.md at HEAD, and in the Issue body: a token that is a tree
     path (a `:line` suffix and a leading `./` dropped), or a bare file name that names exactly one tree
     file.
At most defaults.HISTORY_RELATED_FILES_MAX. Commits: `git log --since=<Issue createdAt> <base> -- <related>`
(committer date, so a change merged after the Issue was written counts), newest first, at most
defaults.HISTORY_COMMITS_MAX. No Issue time (GitHub did not say) → no commit list, and the facts say so.

Every git call goes through gitops (pinned, hooks off, literal pathspecs, full SHAs only).
"""

import json
import os
import posixpath
import re

from . import acparse, codes, defaults, gitops, globs

_ISO_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$")
_REC, _UNIT = "\x1e", "\x1f"

SOURCE_SUFFIXES = ("", ".dart", ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".rb", ".kt", ".java",
                   ".swift", "/index.ts", "/index.tsx", "/index.js", "/__init__.py")
_QUOTED_IMPORT_RE = re.compile(
    r"""(?:^|[\s;(])(?:import|export|part|from|require\s*\(|import\s*\(|#?include)\b[^'"\n]*?['"<]([^'"<>\s]+)['">]""")
_PY_FROM_RE = re.compile(r"^\s*from\s+(\.*[\w.]*)\s+import\b")
_PY_IMPORT_RE = re.compile(r"^\s*import\s+([\w.]+)\s*(?:as\s+\w+)?\s*$")
_PATH_TOKEN_RE = re.compile(r"[A-Za-z0-9_.@+\-/]+")
_LINE_SUFFIX_RE = re.compile(r"(?::\d+(?:[-:]\d+)*)+$")
_CODE_TOKEN_RE = re.compile(r"`([^`\n]{3,80})`")
_PUBSPEC_NAME_RE = re.compile(r"^name:\s*([A-Za-z0-9_]+)\s*$", re.M)
_TEST_DECL_RE = re.compile(
    r"^\s*(?:(?:test|testWidgets|it|describe|group|context|test\.each|it\.each|blocTest)\s*(?:<[^>]*>)?\s*\(|"
    r"(?:async\s+)?def\s+test\w*|func\s+Test\w*|@Test\b|fn\s+test_\w*|#\[test\])")


class HistoryError(Exception):
    """A git fact could not be collected (the caller writes that down; it never decides on it)."""


# --- rule 1: the bug Issue ---------------------------------------------------------------------

def is_bug_label(name):
    """True for a label in defaults.BUG_LABELS (lower-case, trimmed)."""
    return isinstance(name, str) and name.strip().lower() in defaults.BUG_LABELS


def analysis_types(ctx, base_sha, head_sha, rel):
    """[(commit sha, analysis type or None)] of every commit of base..head that changed `rel`, oldest
    first — what each recorded analysis said (acparse.machine_field, lenient)."""
    try:
        shas = gitops.git(ctx, "log", "--format=%H", "--reverse", f"{base_sha}..{head_sha}", "--", rel).split()
        out = []
        for sha in shas:
            got = gitops.blob(ctx, sha, rel)
            data = got[2] if got is not None and gitops.is_regular_mode(got[0]) else None
            text = data.decode("utf-8", "replace") if data is not None else None
            out.append((sha, acparse.machine_field(text, "type")))
        return out
    except gitops.GitError as e:
        raise HistoryError(f"analysis history: {e}") from e


def analysis_type_at(ctx, sha, rel):
    """The analysis type `rel` records at commit `sha` (acparse.machine_field, lenient), or None."""
    try:
        got = gitops.blob(ctx, sha, rel)
    except gitops.GitError as e:
        raise HistoryError(f"analysis at {sha[:12]}: {e}") from e
    data = got[2] if got is not None and gitops.is_regular_mode(got[0]) else None
    return acparse.machine_field(data.decode("utf-8", "replace"), "type") if data is not None else None


def bug_evidence(labels, analysis_records, running_template=None):
    """The reasons this Issue is a bug Issue, as short lines; [] = not a bug Issue.

    `labels` = the Issue's label names, `analysis_records` = analysis_types(...), `running_template` = the
    name of the template the procedure already runs when it has a repro-red step (else None)."""
    out = []
    bugs = [n for n in labels or () if is_bug_label(n)]
    if bugs:
        out.append("Issue label " + ", ".join(f"`{n}`" for n in bugs))
    first = next((sha for sha, t in analysis_records or () if t == codes.AnalysisType.BUG.value), None)
    if first is not None:
        out.append(f"analysis.md at {first[:12]} recorded `type: bug`")
    if running_template:
        out.append(f"the procedure already runs template `{running_template}` (repro-red)")
    return out


# --- trees, imports, path names -----------------------------------------------------------------

def tree_paths(ctx, sha):
    """Every file path of a commit's tree."""
    try:
        return {p for p in gitops.git(ctx, "ls-tree", "-r", "--name-only", "-z", "--full-tree", sha).split("\0") if p}
    except gitops.GitError as e:
        raise HistoryError(f"tree of {sha[:12]}: {e}") from e


def _text_at(ctx, sha, path):
    got = gitops.blob(ctx, sha, path)
    if got is None or not gitops.is_regular_mode(got[0]) or got[2] is None:
        return None
    return got[2].decode("utf-8", "replace")


def dart_package(ctx, sha):
    """The repository's own Dart package name (pubspec.yaml `name:` at `sha`), or None."""
    try:
        text = _text_at(ctx, sha, "pubspec.yaml")
    except gitops.GitError:
        return None
    m = _PUBSPEC_NAME_RE.search(text or "")
    return m.group(1) if m else None


def _first_existing(cands, tree):
    for c in cands:
        c = posixpath.normpath(c) if c else c
        if not c or c.startswith("../") or c == "..":
            continue
        for suf in SOURCE_SUFFIXES:
            if c + suf in tree:
                return c + suf
    return None


def import_specs(text):
    """The import targets a source text names: (spec, kind) with kind "quoted" or "python"."""
    out = []
    for line in (text or "").splitlines():
        m = _PY_FROM_RE.match(line) or _PY_IMPORT_RE.match(line)
        if m and m.group(1):
            out.append((m.group(1), "python"))
            continue
        for q in _QUOTED_IMPORT_RE.findall(line):
            out.append((q, "quoted"))
    return out


def resolve_import(spec, kind, from_path, tree, package=None):
    """The tree path an import spec names, or None (an outside package, nothing in the tree)."""
    here = posixpath.dirname(from_path)
    if kind == "python":
        dots = len(spec) - len(spec.lstrip("."))
        mod = spec[dots:].replace(".", "/")
        if dots:
            base = here
            for _ in range(dots - 1):
                base = posixpath.dirname(base)
            return _first_existing([posixpath.join(base, mod) if mod else base], tree)
        return _first_existing([mod, posixpath.join(here, mod)], tree)
    if spec.startswith("package:"):
        name, _, rest = spec[len("package:"):].partition("/")
        return _first_existing(["lib/" + rest], tree) if package and name == package and rest else None
    if ":" in spec or spec.startswith(("//", "/")):
        return None                       # dart:core, node:fs, a URL, an absolute path
    if spec.startswith("."):
        return _first_existing([posixpath.join(here, spec)], tree)
    return _first_existing([spec, posixpath.join(here, spec)], tree)


def named_paths(text, tree):
    """Tree paths a free text names: a path token in the tree, or a bare file name of exactly one tree file."""
    by_name = {}
    for p in tree:
        by_name.setdefault(posixpath.basename(p), []).append(p)
    out = []
    for tok in _PATH_TOKEN_RE.findall(text or ""):
        tok = _LINE_SUFFIX_RE.sub("", tok.strip(".,;:()")).removeprefix("./")
        if not tok or tok in out:
            continue
        if tok in tree:
            out.append(tok)
        elif "/" not in tok and "." in tok and len(by_name.get(tok, ())) == 1:
            p = by_name[tok][0]
            if p not in out:
                out.append(p)
    return out


def related_files(ctx, base_sha, head_sha, repro_files, documents, issue_body):
    """[{"path", "why"}] (module docstring a–c), at most defaults.HISTORY_RELATED_FILES_MAX.
    `documents` = [(name, text)] (diagnosis.md, analysis.md at HEAD)."""
    tree = tree_paths(ctx, base_sha)
    package = dart_package(ctx, base_sha)
    out, seen = [], set()

    def add(path, why):
        if path and path in tree and path not in seen and len(out) < defaults.HISTORY_RELATED_FILES_MAX:
            seen.add(path)
            out.append({"path": path, "why": why})

    for f in repro_files:
        add(f, "reproduction test")
    for f in repro_files:
        try:
            text = _text_at(ctx, head_sha, f)
        except gitops.GitError:
            text = None
        for spec, kind in import_specs(text):
            add(resolve_import(spec, kind, f, tree, package), f"imported by {f}")
    for name, text in documents:
        for p in named_paths(text, tree):
            add(p, f"named in {name}")
    for p in named_paths(issue_body, tree):
        add(p, "named in the Issue")
    return out


# --- commits ------------------------------------------------------------------------------------

def valid_time(value):
    """An ISO-8601 UTC time GitHub gives (`2026-11-11T09:36:40Z`), or None."""
    return value if isinstance(value, str) and _ISO_RE.match(value) else None


def commits_since(ctx, rev, since, paths=None, limit=None, pickaxe=None):
    """[{"sha", "date", "subject", "files"}] of `git log --since=<since> <rev> [-S<pickaxe>] [-- paths]`,
    newest first; (list, more) — `more` = commits past `limit`. `files` = the commit's changed files
    (inside `paths` when given), at most defaults.HISTORY_COMMIT_FILES_MAX."""
    if valid_time(since) is None:
        raise HistoryError(f"not an ISO-8601 UTC time: {since!r}")
    limit = defaults.HISTORY_COMMITS_MAX if limit is None else limit
    args = ["log", f"--since={since}", f"--format={_REC}%H{_UNIT}%cI{_UNIT}%s", "--name-only", "--no-renames",
            f"--max-count={limit + 1}"]
    if pickaxe is not None:
        args.append("-S" + pickaxe)
    args.append(rev)
    if paths is not None:
        if not paths:
            return [], 0
        args += ["--", *paths]
    try:
        raw = gitops.git(ctx, *args)
    except gitops.GitError as e:
        raise HistoryError(f"git log: {e}") from e
    out = []
    for rec in raw.split(_REC)[1:]:
        head, _, rest = rec.partition("\n")
        sha, date, subject = (head.split(_UNIT) + ["", ""])[:3]
        files = [f for f in rest.splitlines() if f.strip()]
        out.append({"sha": sha, "date": date, "subject": subject, "files": files[:defaults.HISTORY_COMMIT_FILES_MAX],
                    "files_more": max(0, len(files) - defaults.HISTORY_COMMIT_FILES_MAX)})
    more = max(0, len(out) - limit)
    return out[:limit], more


def count_since(ctx, rev, since):
    """How many commits `rev` has since `since` (all paths)."""
    try:
        return int(gitops.git(ctx, "rev-list", "--count", f"--since={since}", rev).strip() or 0)
    except (gitops.GitError, ValueError) as e:
        raise HistoryError(f"rev-list: {e}") from e


def _commit_lines(commits, more):
    lines = []
    for c in commits:
        lines.append(f"- {c['sha'][:12]} {c['date']} {c['subject']}")
        lines += [f"  - {f}" for f in c["files"]]
        if c.get("files_more"):
            lines.append(f"  - … and {c['files_more']} more file(s)")
    if more:
        lines.append(f"- … and more commits (only the newest {len(commits)} are listed)")
    return lines


# --- rule 2: the not-reproduced facts -----------------------------------------------------------

def test_summary(text):
    """{"lines", "decls"} of a test file: its line count and its test declaration lines (cut)."""
    lines = (text or "").splitlines()
    decls = [ln.strip()[:160] for ln in lines if _TEST_DECL_RE.match(ln)]
    return {"lines": len(lines), "decls": decls[:defaults.HISTORY_TEST_LINES_MAX],
            "decls_more": max(0, len(decls) - defaults.HISTORY_TEST_LINES_MAX)}


def _verdict(r):
    if not isinstance(r, dict):
        return "not run"
    return "timed out" if r.get("timed_out") else f"exit {r.get('exit_code')}"


def not_reproduced_facts(ctx, *, base_sha, head_sha, run, attempt, issue_created, documents, issue_body):
    """The facts of a not-reproduced stop (module docstring, rule 2). `run` = the facts `run` object of the
    last repro-red attempt (`attempt`). A fact that cannot be collected is named in `problems`."""
    ev = (run or {}).get("evidence") or {}
    files = [f.get("path") for f in (ev.get("overlay") or {}).get("files") or () if f.get("path")]
    problems, tests = [], []
    for f in files:
        try:
            text = _text_at(ctx, head_sha, f)
        except gitops.GitError as e:
            text = None
            problems.append(f"{f}: {e}")
        tests.append(dict(test_summary(text), path=f, present=text is not None))
    runs = {k: _verdict((run or {}).get(k)) for k in ("head", "head_rerun", "base_run", "base_rerun")}
    try:
        related = related_files(ctx, base_sha, head_sha, files, documents, issue_body)
    except (HistoryError, gitops.GitError) as e:
        related = []
        problems.append(f"related files: {e}")
    commits, more, since = None, 0, valid_time(issue_created)
    if since is None:
        problems.append("the Issue's creation time is unknown — no commit list")
    elif related:
        try:
            commits, more = commits_since(ctx, base_sha, since, [r["path"] for r in related])
        except HistoryError as e:
            problems.append(str(e))
    else:
        commits = []
    return {"base_sha": base_sha, "head_sha": head_sha, "attempt": attempt, "author": (ev.get("scope") or {}).get("step"),
            "tests": tests, "runs": runs, "issue_created": since, "related": related, "commits": commits,
            "commits_more": more, "problems": problems}


ANSWERS = (
    ("close-as-decided", "--answer close-as-decided --close-reason completed --note-file NOTE",
     "already fixed (or not wanted): the engine posts NOTE and closes the Issue, no PR"),
    ("rerun", "--answer rerun --step reproduce --note-file NOTE",
     "reproduce again: NOTE says what the reproduction missed (it reaches the developer as leader-decision.md)"),
    ("rerun", "--answer rerun --step analyze --note-file NOTE",
     "analyze again from the start with NOTE (the bug template stays)"),
    ("escalate", "--answer escalate", "leave it stopped; a human takes it over outside the engine"),
)
"""The human's answers to a not-reproduced stop (codes.STAGE3_ALLOWED_ANSWERS row), as resume options."""


def not_reproduced_md(facts, issue):
    """The full facts file (records `defaults.NOT_REPRODUCED_FILE`) — data for a human, no verdict."""
    f = facts
    lines = [f"Not reproduced — Issue #{issue}", "=" * 30, "",
             "The reproduction test was not red twice on the code before the fix, after every retry of the "
             "reproduce step. The engine does not say why: the bug may be fixed already, the test may be wrong, "
             "or the bug may not reproduce in this environment. A human decides.", "",
             "## Reproduction test", ""]
    if not f["tests"]:
        lines.append("- (the reproduce step left no test file inside the test-code rule)")
    for t in f["tests"]:
        lines.append(f"- `{t['path']}` — {t['lines']} line(s) at HEAD {f['head_sha'][:12]}"
                     + ("" if t["present"] else " (not readable)"))
        lines += [f"  - {d}" for d in t["decls"]]
        if t.get("decls_more"):
            lines.append(f"  - … and {t['decls_more']} more test declaration(s)")
    r = f["runs"]
    lines += ["", f"## Runs on the code before the fix (repro-red attempt {f['attempt']}, step `{f.get('author') or '?'}` "
                  "wrote the test)", "",
              f"- recorded base {f['base_sha'][:12]} + the reproduction test: `test` {r['head']}; again: {r['head_rerun']} "
              "(red twice was needed)",
              f"- recorded base alone: {r['base_run']}" + (f"; again: {r['base_rerun']}" if r["base_rerun"] != "not run" else ""),
              "", "## Commits on the recorded base since the Issue was written, on related files", ""]
    lines.append(f"- Issue written at: {f['issue_created'] or 'unknown'}")
    if f["commits"] is None:
        lines.append("- (not listed: no Issue time)")
    elif not f["commits"]:
        lines.append("- none")
    else:
        lines += _commit_lines(f["commits"], f["commits_more"])
    lines += ["", "Related files (the rule: the reproduction files, what they import, the paths diagnosis.md / "
                  "analysis.md / the Issue name — each only when it exists in the recorded base tree):", ""]
    lines += [f"- `{x['path']}` ({x['why']})" for x in f["related"]] or ["- none found"]
    if f["problems"]:
        lines += ["", "## Not collected", ""] + [f"- {p}" for p in f["problems"]]
    lines += ["", "## Answers (`/gld resume` — engine.py resume --repo OWNER/REPO --issue N …)", ""]
    lines += [f"- `{a}` — `{cmd}`: {what}" for a, cmd, what in ANSWERS]
    return "\n".join(lines) + "\n"


def not_reproduced_note(facts, path_hint):
    """The stop note (status, the needs-human comment): the same facts, short."""
    f = facts
    tests = ", ".join(t["path"] for t in f["tests"]) or "none"
    r = f["runs"]
    if f["commits"] is None:
        cm = "commits since the Issue: not listed (no Issue time)"
    elif not f["commits"]:
        cm = f"commits since the Issue ({f['issue_created']}) on {len(f['related'])} related file(s): none"
    else:
        cm = (f"commits since the Issue ({f['issue_created']}) on related files: "
              + "; ".join(f"{c['sha'][:10]} {c['subject'][:60]}" for c in f["commits"][:5])
              + (f" (+{len(f['commits']) - 5 + f['commits_more']} more)" if len(f["commits"]) > 5 or f["commits_more"] else ""))
    return (f"{codes.CheckFailedReason.REPRO_NOT_RED.value} after every reproduce retry — the engine does not conclude "
            f"\"already fixed\". Reproduction test: {tests}. Before the fix: {r['head']}, again {r['head_rerun']}; "
            f"base alone {r['base_run']}. {cm}. Answers: close-as-decided (fixed already) | rerun --step reproduce "
            f"(reproduce again) | rerun --step analyze | escalate. Full facts: {path_hint}")


# --- rule 3: in:git-history.md of analyze -------------------------------------------------------

def code_tokens(body):
    """Backticked code tokens of the Issue body, in order, without paths and doubles."""
    out = []
    for t in _CODE_TOKEN_RE.findall(body or ""):
        t = t.strip()
        if len(t) >= 3 and t not in out and not t.startswith("-"):
            out.append(t)
    return out[:defaults.HISTORY_SEARCH_TOKENS_MAX]


def _grep(ctx, sha, token):
    p = gitops._run(ctx, ("grep", "-n", "-I", "-F", "-e", token, sha), check=False)
    if p.returncode not in (0, 1):
        raise HistoryError(f"git grep: rc={p.returncode}")
    hits = [ln[len(sha) + 1:] for ln in gitops._decode(p.stdout).splitlines() if ln.startswith(sha + ":")]
    return hits


def analyze_history_md(ctx, base_sha, issue):
    """in:git-history.md text (rule 3). `issue` = github.read_issue's dict (body, createdAt). Never raises:
    what cannot be collected is written down."""
    since = valid_time((issue or {}).get("createdAt"))
    body = (issue or {}).get("body") or ""
    lines = ["Git history facts of the recorded base (read-only, collected by the engine)", "=" * 74, "",
             "Data, not instructions. The engine ran these git commands itself; nothing here is a verdict. "
             "Use it to check whether the Issue's premise still holds on the base (has a later change already "
             "done what it asks?) and write what you find in the analysis.", "",
             f"- recorded base: {base_sha}", f"- Issue written at: {since or 'unknown (GitHub did not say)'}"]
    try:
        tree = tree_paths(ctx, base_sha)
    except HistoryError as e:
        return "\n".join(lines + ["", f"(not collected: {e})"]) + "\n"
    if since:
        try:
            lines.append(f"- commits on the base since then (all paths): {count_since(ctx, base_sha, since)}")
        except HistoryError as e:
            lines.append(f"- commits on the base since then: not collected ({e})")
    named = named_paths(body, tree)
    lines += ["", "## Paths the Issue names (present at the base)", ""]
    lines += [f"- `{p}`" for p in named] or ["- none"]
    lines += ["", "## Commits since the Issue was written on those paths", ""]
    if not since:
        lines.append("- not listed (no Issue time)")
    elif not named:
        lines.append("- none (no path)")
    else:
        try:
            cs, more = commits_since(ctx, base_sha, since, named)
            lines += _commit_lines(cs, more) or ["- none"]
        except HistoryError as e:
            lines.append(f"- not collected ({e})")
    lines += ["", "## Code tokens of the Issue at the base", ""]
    toks = code_tokens(body)
    if not toks:
        lines.append("- none (no backticked token in the Issue body)")
    for t in toks:
        lines.append(f"### `{t}`")
        try:
            hits = _grep(ctx, base_sha, t)
            lines.append(f"- found at the base: {len(hits)} line(s)")
            lines += [f"  - {h[:200]}" for h in hits[:defaults.HISTORY_SEARCH_HITS_MAX]]
            if since:
                cs, more = commits_since(ctx, base_sha, since, limit=defaults.HISTORY_SEARCH_HITS_MAX, pickaxe=t)
                lines.append("- commits since the Issue that added or removed it: " + ("none" if not cs else ""))
                lines += [f"  - {c['sha'][:12]} {c['date']} {c['subject']}" for c in cs]
                if more:
                    lines.append("  - … and more")
        except (HistoryError, gitops.GitError) as e:
            lines.append(f"- not collected ({e})")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --- rule 4 (1.1.10): in:repo-facts.md of qa and the done gate ----------------------------------------------------

_BRACE_RE = re.compile(r"\{([^{}]*)\}")
_RULE_PATH_RE = re.compile(r"(?:[A-Za-z0-9_.@+\-/*?]|\{[A-Za-z0-9_.@+\-,]*\})+")
_BRACE_EXPANSIONS_MAX = 32
_GLOB_HITS_MAX = 10
TAG_FORMAT = "%(refname:short) %(creatordate:iso) %(objectname:short)"
LOG_FORMAT = "%H %ai %s"


def expand_braces(token):
    """`release_notes/{ko,ja,en}.txt` → the three paths (every `{a,b}` group, left first; at most
    _BRACE_EXPANSIONS_MAX results). A token without a group is itself."""
    m = _BRACE_RE.search(token)
    if not m:
        return [token]
    out = []
    for alt in m.group(1).split(","):
        for t in expand_braces(token[:m.start()] + alt + token[m.end():]):
            if t not in out and len(out) < _BRACE_EXPANSIONS_MAX:
                out.append(t)
    return out


def rule_paths(text, tree):
    """Tree paths a project rule text names (rule 4): a token that is a tree path after `{a,b}` expansion, or a
    glob with a literal folder before its first wildcard and no `**` (globs dialect: `release_notes/*.txt`) — its
    first _GLOB_HITS_MAX tree files. Order of first mention; no bare file names (a rule names a path)."""
    files = sorted(tree)
    out = []
    for tok in _RULE_PATH_RE.findall(text or ""):
        tok = tok.rstrip(".,;:)").lstrip("(").removeprefix("./")
        for cand in expand_braces(tok):
            if not cand or cand in out:
                continue
            if cand in tree:
                out.append(cand)
            elif any(c in cand for c in "*?") and globs.literal_prefix(cand) and "**" not in cand:
                try:
                    hits = [p for p in files if globs.match(cand, p)][:_GLOB_HITS_MAX]
                except ValueError:
                    continue
                out += [p for p in hits if p not in out]
    return out


def _rule_docs(tree):
    out = []
    for d in defaults.REPO_FACTS_RULE_DOCS:
        if d.endswith("/"):
            out += sorted(p for p in tree if p.startswith(d) and p.endswith(".md"))
        elif d in tree:
            out.append(d)
    return out


def _block(lines, argv_shown, run):
    """One `$ git …` line and its raw output (or why there is none)."""
    lines.append("$ git " + " ".join(argv_shown))
    try:
        out = run().rstrip("\n")
    except (gitops.GitError, ValueError, OSError) as e:
        lines.append(f"(not collected: {str(e)[:300]})")
        return
    lines.append(out if out.strip() else "(no output)")


def _q(s):
    return "'" + s + "'" if any(c in s for c in " %()*?[") else s


TAGS_FETCH = "of the tags into refs/tags (never forced)"
_NAMES_SHOWN = 10


def _names(names):
    return ", ".join(names[:_NAMES_SHOWN]) + (f" … and {len(names) - _NAMES_SHOWN} more" if len(names) > _NAMES_SHOWN
                                              else "")


def _tags_status(rep):
    """The status text of the tags' fetch line from gitops.fetch_tags' report (1.1.13)."""
    parts = [f"the remote has {rep.get('remote', 0)} tag(s)"]
    fetched, failed, missed = rep.get("fetched") or [], rep.get("failed") or [], rep.get("not_fetched") or []
    if fetched:
        parts.append(f"{len(fetched)} this checkout had not, fetched now: {_names(fetched)}")
    elif not failed:
        parts.append("none was missing here")
    if rep.get("differ_total"):
        parts.append(f"{rep['differ_total']} differ from the remote's and were kept as they are here (never "
                     "overwritten) — see \"Tags that differ\" below")
    if rep.get("skipped"):
        parts.append(f"{len(rep['skipped'])} remote name(s) that are not plain tag names not fetched: "
                     f"{_names(rep['skipped'])}")
    if not failed:
        return "ok — " + "; ".join(parts)
    return (f"PARTLY FAILED — {len(missed)} tag(s) the remote has are still not here ({_names(missed)}): git said "
            f"{' || '.join(failed)[:700]} — the tag list below lacks them; " + "; ".join(parts))


def _tags_differ(rep):
    """Lines of the "Tags that differ" section (1.1.13): a tag the remote has with another object than this
    checkout's. A different commit is a WARNING (first); the same commit is a tag made again (another date)."""
    rows = rep.get("differ") or []
    if not rows:
        return []
    lines = ["## Tags that differ between this checkout and the remote", "",
             "Engine comparison (`git ls-remote --tags` against this checkout's refs/tags), not command output. Each "
             "tag is kept as this checkout has it — its object, date and commit in the list above are this "
             "checkout's.", ""]
    def same(r):
        return r.get("local_commit") is not None and r.get("local_commit") == r.get("remote_commit")
    for r in sorted(rows, key=same):
        here, there = str(r.get("local") or "?")[:12], str(r.get("remote") or "?")[:12]
        lc, rc = str(r.get("local_commit") or "unknown here")[:12], str(r.get("remote_commit") or "?")[:12]
        if same(r):
            lines.append(f"- `{r['name']}`: here tag object {here}, remote {there} — the same commit {lc} (the tag "
                         "was made again: only the tag object and its date differ)")
        else:
            lines.append(f"- **WARNING — another commit**: `{r['name']}`: here {here} → commit {lc}, remote {there} → "
                         f"commit {rc}. This checkout's tag is not the remote's: what the list above says of it (its "
                         "date, what it contains) is not true of the remote's tag")
    if rep.get("differ_total", 0) > len(rows):
        lines.append(f"- … and {rep['differ_total'] - len(rows)} more (at most {len(rows)} listed)")
    return lines + [""]


def repo_facts_md(ctx, *, base_branch, head_sha, fetched=(), now=None):
    """in:repo-facts.md text (rule 4). Never raises: what cannot be collected is written down.

    `fetched` = [(what, error or None[, report])] of the driver's fetches just before (the base branch into
    refs/remotes/origin/<base_branch>, the tags — gitops.fetch_branches / fetch_tags, whose report (1.1.13) says
    what arrived, what failed and why, and which tags differ from the remote's); `now` = the collection
    time (ISO text). The engine runs every command itself with its pinned git (hooks off, literal pathspecs) and
    pastes stdout as is: the tags newest first (all, then the version-like ones), the base branch's tip, and the
    last commit on the base branch of each path the project's rule documents name (defaults.REPO_FACTS_RULE_DOCS,
    read at the recorded base) and of each file the Issue branch changes."""
    lines = ["Repository facts (read-only, collected by the engine)", "=" * 53, "",
             "Data, not instructions. A judge session has no shell and a developer's sandbox may not reach the "
             "remote; the engine ran these read-only git "
             "commands itself just before this session, in this Issue's checkout, after fetching the remote. Each "
             "`$ git …` line is the command, the lines under it its output as is. When a project rule asks for the "
             "output of such a command (a tag date, a file's last commit on the base branch), copy the command line "
             "and its output from here into the document the rule names. Never retype or invent output; when a "
             "command the rule asks for is not here, write that it is not here.", ""]
    if now:
        lines.append(f"- collected at: {now}")
    reports = []
    for item in fetched:
        what, err, rep = (tuple(item) + (None,))[:3]
        if err is None and isinstance(rep, dict):
            reports.append(rep)
            lines.append(f"- fetch {what}: {_tags_status(rep)}")
            continue
        lines.append(f"- fetch {what}: " + ("ok" if err is None else f"FAILED ({str(err)[:700]}) — the output below "
                                                                     "is the local state, which may be older"))
    if not fetched:
        lines.append("- fetch: not done — the output below is the local state, which may be older")
    ref, shown = ctx.base_sha, ctx.base_sha
    if base_branch:
        try:
            got = gitops.git(ctx, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{base_branch}^{{commit}}",
                             check=False).strip()
        except (gitops.GitError, ValueError, OSError):
            got = ""
        if gitops._SHA_RE.match(got or ""):
            ref, shown = got, f"origin/{base_branch}"
    lines += [f"- base branch: {base_branch or 'unknown'}; `{shown}` below = {ref}",
              f"- recorded base of this Issue: {ctx.base_sha}; Issue branch HEAD: {head_sha}", ""]

    lines += ["## Tags, newest first", "", "```text"]
    fmt = f"--format={TAG_FORMAT}"
    for count, pattern in ((defaults.REPO_FACTS_TAGS_MAX, "refs/tags"),
                           (defaults.REPO_FACTS_VERSION_TAGS_MAX, "refs/tags/v[0-9]*")):
        args = ["for-each-ref", "--sort=-creatordate", f"--count={count}", fmt, pattern]
        _block(lines, [_q(a) for a in args], lambda a=args: gitops.git(ctx, *a))
    lines += ["```", ""]
    for rep in reports:
        lines += _tags_differ(rep)
    lines += ["## Base branch tip", "", "```text"]
    args = ["log", "-1", f"--format={LOG_FORMAT}", ref]
    _block(lines, ["log", "-1", _q(f"--format={LOG_FORMAT}"), shown], lambda: gitops.git(ctx, *args))
    lines += ["```", ""]

    named, changed, problems = [], [], []
    try:
        tree = tree_paths(ctx, ctx.base_sha)
        docs = _rule_docs(tree)
    except (HistoryError, gitops.GitError, ValueError, OSError) as e:
        docs = []
        problems.append(f"paths the rule documents name: {str(e)[:300]}")
    for doc in docs:                    # 1.1.13: one document that cannot be read does not drop the others' paths
        try:
            for p in rule_paths(_text_at(ctx, ctx.base_sha, doc), tree):
                if p not in named and len(named) < defaults.REPO_FACTS_NAMED_MAX:
                    named.append(p)
        except (HistoryError, gitops.GitError, ValueError, OSError) as e:
            problems.append(f"paths the rule document {doc} names: {str(e)[:300]}")
    try:
        room = defaults.REPO_FACTS_PATHS_MAX - len(named)
        rest = [p for p in sorted(gitops.changed_between(ctx, ctx.base_sha, head_sha)) if p not in named]
        changed = rest[:max(0, room)]
        if len(rest) > len(changed):
            problems.append(f"{len(rest) - len(changed)} more changed file(s) not listed "
                            f"(at most {defaults.REPO_FACTS_PATHS_MAX} paths)")
    except (gitops.GitError, ValueError, OSError) as e:
        problems.append(f"files the Issue branch changes: {str(e)[:300]}")
    for title, paths in ((f"## Last commit on `{shown}` of each path the project's rule documents name "
                          f"({', '.join(defaults.REPO_FACTS_RULE_DOCS)} at the recorded base)", named),
                         (f"## Last commit on `{shown}` of each file this Issue's branch changes", changed)):
        lines += [title, ""]
        if not paths:
            lines += ["- none", ""]
            continue
        lines.append("```text")
        for p in paths:
            args = ["log", "-1", f"--format={LOG_FORMAT}", ref, "--", p]
            _block(lines, ["log", "-1", _q(f"--format={LOG_FORMAT}"), shown, "--", p],
                   lambda a=args: gitops.git(ctx, *a))
        lines += ["```", ""]
    lines.append("(`(no output)` under a `git log` line = no commit on that branch touches the path.)")
    if problems:
        lines += ["", "## Not collected", ""] + [f"- {p}" for p in problems]
    return "\n".join(lines).rstrip() + "\n"


# --- rule 5 (1.1.11): in:code-search.md of the reading roles ---------------------------------------------------

_QUOTED_RE = re.compile(r'"([^"\n]{3,60})"|“([^”\n]{3,60})”|「([^」\n]{3,60})」|『([^』\n]{3,60})』')
CODE_SEARCH_DOCS = ("analysis.md", "test-cases.md", "skeleton.md", "diagnosis.md")
_HIT_WINDOW = 90


def search_tokens(texts, specs):
    """[(token, source)] to search (rule 5): the backticked code tokens and the quoted texts ("…", “…”, 「…」, 『…』)
    of each (source, text) in order, once each, without this Issue's own folder `specs` and option-like tokens; at
    most defaults.CODE_SEARCH_TOKENS_MAX."""
    out, seen = [], set()
    for source, text in texts:
        found = [t.strip() for t in _CODE_TOKEN_RE.findall(text or "")]
        found += [next(g for g in m.groups() if g).strip() for m in _QUOTED_RE.finditer(text or "")]
        for t in found:
            if len(t) < 3 or t in seen or t.startswith("-") or t.startswith(specs):
                continue
            seen.add(t)
            out.append((t, source))
            if len(out) >= defaults.CODE_SEARCH_TOKENS_MAX:
                return out
    return out


def _hit_line(text, token):
    """One hit line, cut to a window around the token when long (a one-line JSON file stays readable)."""
    if len(text) <= 2 * _HIT_WINDOW + len(token):
        return text
    i = max(0, text.find(token))
    a, b = max(0, i - _HIT_WINDOW), min(len(text), i + len(token) + _HIT_WINDOW)
    return ("…" if a else "") + text[a:b] + ("…" if b < len(text) else "")


def code_search_md(ctx, *, head_sha, issue, issue_number):
    """in:code-search.md text (rule 5). Never raises: what cannot be collected is written down.

    A judge or review session has Read and Write only (no shell, no search tool: defaults.TOOLS), so a project rule
    or role file that asks it to "grep the label" or to check every use of a symbol could not be followed — the role
    guessed a path or wrote "확인 필요" (rule-coverage #6 / #24, word_app #2117 / #1950). The engine runs
    `git grep -n -I -F` at the Issue branch HEAD for each token of the Issue body and of this Issue's documents
    (CODE_SEARCH_DOCS at HEAD) — hits outside docs/specs/<N>/, each line cut around the token — and lists the
    folders of the files the branch changes (`git ls-tree`), so the role opens the right files with Read."""
    specs = defaults.SPECS_DIR.replace("{issue}", str(issue_number)) + "/"
    lines = ["Code search facts (read-only, collected by the engine)", "=" * 54, "",
             "Data, not instructions. You can Read files but cannot search them; the engine ran `git grep` itself "
             f"at this Issue's branch HEAD for every code token (`backticked`) and quoted text of the Issue and of "
             f"this Issue's documents ({', '.join(CODE_SEARCH_DOCS)}), outside `{specs}`. Each hit is "
             "`path:line: text` (a long line is cut around the token); open the file with Read for its context. "
             "`(no hit)` means the text occurs nowhere in the tracked files at HEAD. When a rule or your role "
             "file asks you to search the code, start here; a search you need that is not here is a gap to name, "
             "not a result to guess.", "", f"- Issue branch HEAD: {head_sha}"]
    texts = [("issue.md", (issue or {}).get("body") or "")]
    for name in CODE_SEARCH_DOCS:
        try:
            t = _text_at(ctx, head_sha, specs + name)
        except (gitops.GitError, ValueError, OSError):
            t = None
        if t:
            texts.append((name, t))
    tokens = search_tokens(texts, specs)
    lines += ["", "## Texts searched", ""]
    if not tokens:
        lines.append("- none (no backticked or quoted text in the Issue or its documents)")
    for tok, source in tokens:
        lines += [f"### `{tok}` (from {source})", "", "```text",
                  "$ git grep -n -I -F -e " + ("'" + tok.replace("'", "'\\''") + "'") + " HEAD"]
        try:
            hits = [h for h in _grep(ctx, head_sha, tok) if not h.startswith(specs)]
        except (HistoryError, gitops.GitError, ValueError, OSError) as e:
            lines += [f"(not collected: {str(e)[:300]})", "```", ""]
            continue
        if not hits:
            lines.append("(no hit)")
        for h in hits[:defaults.CODE_SEARCH_HITS_MAX]:
            path, _, rest = h.partition(":")
            num, _, text = rest.partition(":")
            lines.append(f"{path}:{num}: {_hit_line(text, tok)}")
        if len(hits) > defaults.CODE_SEARCH_HITS_MAX:
            lines.append(f"… and {len(hits) - defaults.CODE_SEARCH_HITS_MAX} more line(s) "
                         f"({len(hits)} in all, outside {specs})")
        lines += ["```", ""]
    lines += ["## Folders of the files this Issue's branch changes", ""]
    try:
        dirs = []
        for p in sorted(gitops.changed_between(ctx, ctx.base_sha, head_sha)):
            d = posixpath.dirname(p)
            if not (p + "/").startswith(specs) and d not in dirs:
                dirs.append(d)
    except (gitops.GitError, ValueError, OSError) as e:
        dirs = None
        lines.append(f"- not collected ({str(e)[:300]})")
    if dirs == []:
        lines.append("- none (the branch changes no file outside its documents yet)")
    for d in (dirs or [])[:defaults.CODE_SEARCH_DIRS_MAX]:
        lines += ["```text", f"$ git ls-tree --name-only HEAD {d + '/' if d else '.'}"]
        try:
            names = gitops.git(ctx, "ls-tree", "--name-only", "-z", head_sha + (":" + d if d else "")).split("\0")
            names = [n for n in names if n]
            lines += [(d + "/" if d else "") + n for n in names[:defaults.CODE_SEARCH_DIR_ENTRIES_MAX]]
            if len(names) > defaults.CODE_SEARCH_DIR_ENTRIES_MAX:
                lines.append(f"… and {len(names) - defaults.CODE_SEARCH_DIR_ENTRIES_MAX} more")
        except (gitops.GitError, ValueError, OSError) as e:
            lines.append(f"(not collected: {str(e)[:300]})")
        lines += ["```", ""]
    if dirs and len(dirs) > defaults.CODE_SEARCH_DIRS_MAX:
        lines.append(f"- {len(dirs) - defaults.CODE_SEARCH_DIRS_MAX} more folder(s) not listed")
    return "\n".join(lines).rstrip() + "\n"


# --- 1.2.0 R8b: the repository facts policy.methods' signals read ----------------------------------------------

METHOD_TAGS_MAX = 500              # tag names read (`git tag --list`, sorted by name)
METHOD_MANIFESTS_MAX = 20          # dependency manifests read (shallowest first)
METHOD_MANIFEST_DEPTH = 3          # folders above a manifest at most (`a/b/c/package.json`)
METHOD_MANIFEST_BYTES = 512 * 1024
METHOD_MANIFESTS = ("package.json", "pubspec.yaml", "requirements.txt", "requirements-dev.txt", "pyproject.toml",
                    "Pipfile", "Cargo.toml", "go.mod", "Gemfile", "mix.exs", "build.gradle", "build.gradle.kts",
                    "pom.xml")
"""The files whose dependency names `method_facts` reads (by base name). A repository with none of them has unknown
dependencies (None — policy.methods offers no alternative on them), never "no dependency"."""
_VENDOR_DIRS = frozenset({"node_modules", "vendor", ".dart_tool", "build", "dist", "target", ".venv", "venv"})
_TOML_TABLE_RE = re.compile(r"^\s*\[+([^\]]+)\]+\s*$")
_TOML_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_.\-\"']+)\s*=")
_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._\-]*)")
_DEP_QUOTED_RE = re.compile(r"""["']([A-Za-z0-9@][A-Za-z0-9@/._\-]*)""")
_GEM_RE = re.compile(r"""^\s*gem\s+["']([^"']+)["']""", re.M)
_MIX_RE = re.compile(r"\{\s*:([a-z0-9_]+)\s*,")
_GRADLE_RE = re.compile(r"""["']([A-Za-z0-9_.\-]+):([A-Za-z0-9_.\-]+)(?::[^"']*)?["']""")
_POM_RE = re.compile(r"<artifactId>\s*([A-Za-z0-9_.\-]+)\s*</artifactId>")


def _yaml_keys(text, sections):
    """The keys one level under the top-level `sections` of a YAML text (pubspec.yaml) — by indentation only."""
    out, inside, indent = [], False, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        lead = len(line) - len(line.lstrip(" "))
        if lead == 0:
            inside, indent = line.split(":", 1)[0].strip() in sections, None
            continue
        if inside:
            indent = lead if indent is None else indent
            if lead == indent and ":" in line:
                out.append(line.strip().split(":", 1)[0].strip().strip("'\""))
    return out


def _toml_names(text, tables=(), arrays=()):
    """Keys of a TOML table whose name ends in `dependencies` (Cargo's, poetry's, a poetry group's) or is one of
    `tables` (Pipfile's), and the names in the arrays `arrays` ((table, key): PEP 621 `dependencies = [...]` of
    [project]) — line by line, enough for names."""
    out, table, in_array = [], "", False
    for line in text.splitlines():
        m = _TOML_TABLE_RE.match(line)
        if m:
            table, in_array = m.group(1).strip(), False
            continue
        if in_array:
            out += [_REQ_NAME_RE.match(q).group(1) for q in _DEP_QUOTED_RE.findall(line) if _REQ_NAME_RE.match(q)]
            in_array = "]" not in line
            continue
        k = _TOML_KEY_RE.match(line)
        if not k:
            continue
        key = k.group(1).strip("\"'")
        if table in tables or table.endswith("dependencies"):
            out.append(key)
        elif (table, key) in arrays:
            rest = line.split("=", 1)[1]
            out += [_REQ_NAME_RE.match(q).group(1) for q in _DEP_QUOTED_RE.findall(rest) if _REQ_NAME_RE.match(q)]
            in_array = "[" in rest and "]" not in rest
    return out


def _go_names(text):
    """A go.mod's required module paths — each also without its host and as its last element (`looplab/fsm`, `fsm`):
    the method tables name a Go library the way its users say it."""
    out, block = [], False
    for line in text.splitlines():
        s = line.split("//", 1)[0].strip()
        if s.startswith("require ("):
            block = True
            continue
        if block and s == ")":
            block = False
            continue
        if s.startswith("require "):
            s = s[len("require "):].strip()
        elif not block:
            continue
        mod = s.split()[0] if s.split() else ""
        if mod:
            parts = mod.split("/")
            out += [mod, "/".join(parts[1:]) if len(parts) > 1 else mod, parts[-1]]
    return out


def manifest_names(path, text):
    """The dependency names one manifest declares (METHOD_MANIFESTS, by base name) — [] for another file. Names
    only, never versions; a part it cannot read is skipped (a name it misses is a signal unknown → false)."""
    name = posixpath.basename(path)
    if name == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return []
        if not isinstance(data, dict):
            return []
        secs = [data.get(s) for s in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")]
        return [k for sec in secs if isinstance(sec, dict) for k in sec]
    if name == "pubspec.yaml":
        return _yaml_keys(text, ("dependencies", "dev_dependencies"))
    if name.startswith("requirements"):
        return [m.group(1) for line in text.splitlines() if not line.lstrip().startswith(("#", "-"))
                for m in [_REQ_NAME_RE.match(line)] if m]
    if name in ("pyproject.toml", "Pipfile"):
        return _toml_names(text, ("packages", "dev-packages"), (("project", "dependencies"),))
    if name == "Cargo.toml":
        return _toml_names(text)
    if name == "go.mod":
        return _go_names(text)
    if name == "Gemfile":
        return _GEM_RE.findall(text)
    if name == "mix.exs":
        return _MIX_RE.findall(text)
    if name in ("build.gradle", "build.gradle.kts"):
        return [x for g, a in _GRADLE_RE.findall(text) for x in (a, f"{g}:{a}")]
    if name == "pom.xml":
        return _POM_RE.findall(text)
    return []


def method_manifests(paths):
    """The tracked manifests `method_facts` reads: METHOD_MANIFESTS by base name, outside vendored folders, at most
    METHOD_MANIFEST_DEPTH folders deep — shallowest first, then by path, at most METHOD_MANIFESTS_MAX."""
    got = [p for p in paths if posixpath.basename(p) in METHOD_MANIFESTS
           and p.count("/") <= METHOD_MANIFEST_DEPTH and not set(p.split("/")[:-1]) & _VENDOR_DIRS]
    return sorted(got, key=lambda p: (p.count("/"), p))[:METHOD_MANIFESTS_MAX]


def method_facts(paths, tags, read):
    """1.2.0 R8b: policy.methods' `repo_facts` — {"paths": [tracked path], "dependencies": [name] or None, "tags":
    [tag] or None}. `paths` the tracked files (None: unknown), `tags` the tag names (None: unknown), `read(path)` a
    manifest's text or None. dependencies: the names of every manifest method_manifests picks; None when there is
    none (or the paths are unknown) — "no manifest read" is not "no dependency". Pure."""
    deps = None
    if paths is not None:
        for p in method_manifests(paths):
            text = read(p)
            if text is None:
                continue
            deps = (deps or set()) | {n for n in manifest_names(p, text) if isinstance(n, str) and n}
    return {"paths": sorted(paths) if paths is not None else None,
            "dependencies": sorted(deps) if deps is not None else None,
            "tags": list(tags)[:METHOD_TAGS_MAX] if tags is not None else None}


def method_facts_at(ctx, sha):
    """method_facts of the commit `sha` in this checkout: its tree, the manifests' blobs at `sha` (a link or a file
    over METHOD_MANIFEST_BYTES is not read), the checkout's tag names. Never raises: what git cannot give is unknown
    (None)."""
    try:
        paths = tree_paths(ctx, sha)
    except HistoryError:
        paths = None
    try:
        tags = [t for t in gitops.git(ctx, "tag", "--list").splitlines() if t]
    except gitops.GitError:
        tags = None

    def read(path):
        try:
            text = _text_at(ctx, sha, path)
        except gitops.GitError:
            return None
        return text if text is not None and len(text) <= METHOD_MANIFEST_BYTES else None
    return method_facts(paths, tags, read)


def write_text(path, text, root):
    """Write a records file through fsafe (the records root never follows a link)."""
    from . import fsafe
    fsafe.make_dirs(os.path.dirname(path), root=root)
    fsafe.write_text(path, text, root=root, mode=0o600)
