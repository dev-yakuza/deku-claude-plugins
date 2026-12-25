"""The checks shared by `--staged` (the pre-commit hook) and `--stage` (m0e-plan §5, §7)."""

import hashlib
import json
import os

from .. import SCRIPTS_VERSION, ignore, paths
from . import approvals, inprogress, okfile, spaths
from .approvals import Problem

# the same sentence in --stage and in the hook (review NIT)
GUARD_RAN = ("the Studio guard has not run in this Claude Code session (%s) — enable the Studio plugin and retry; "
             "do not remove the session markers")


class Ctx(object):
    def __init__(self, git, env, kinds):
        self.git = git
        self.env = env
        self.kinds = kinds
        self.top = git.toplevel()
        git.cwd = self.top
        self.cfg, self.cfg_error = spaths.read_config(self.top)
        self.head = git.head()
        self.roots = spaths.studio_roots(self.top, git, env, self.head)
        self.cls = spaths.Classifier(self.roots, git.ignorecase())
        self.base = self.head or git.empty_tree()

    @property
    def harness(self):
        return self.cfg is not None or self.cfg_error is not None


class Staged(object):
    """The index against HEAD, split (m0e-plan §2)."""

    def __init__(self, ctx):
        self.all = ctx.git.staged(ctx.base)
        names = [p for _s, p in self.all]
        # a leak adds or changes a local/ file; unstaging or deleting one (status D) is not a leak
        self.local = [p for st, p in self.all if st != "D" and ctx.cls.is_local(p)]
        self.links = ctx.cls.links(ctx.git, None, [p for st, p in self.all if st != "D"])
        self.gi_kind = "none"
        if spaths.GITIGNORE in names:
            old = ctx.git.show("%s:%s" % (ctx.head, spaths.GITIGNORE)) if ctx.head else None
            self.gi_kind = spaths.gitignore_kind(old, ctx.git.show(":" + spaths.GITIGNORE))
        self.husky_kind = "none"
        if spaths.HUSKY in names:
            old = ctx.git.show("%s:%s" % (ctx.head, spaths.HUSKY)) if ctx.head else None
            self.husky_kind = spaths.husky_kind(old, ctx.git.show(":" + spaths.HUSKY))
        self.studio, self.other = [], []
        # removing a local/ file from the index (a leak being cleaned up) is neither a Studio nor another change
        cleanup = set(p for st, p in self.all if st == "D" and ctx.cls.is_local(p))
        for p in names:
            if p in cleanup:
                continue
            if p == spaths.HUSKY:
                if self.husky_kind in ("studio", "broken"):
                    self.studio.append(p)
                elif self.husky_kind == "other":
                    self.other.append(p)
                elif self.husky_kind == "mixed":
                    self.studio.append(p)
                    self.other.append(p)
            elif p == spaths.GITIGNORE:
                if self.gi_kind in ("studio", "broken"):
                    self.studio.append(p)
                elif self.gi_kind == "other":
                    self.other.append(p)
                elif self.gi_kind == "mixed":
                    self.studio.append(p)
                    self.other.append(p)
            elif ctx.cls.is_studio(p):
                self.studio.append(p)
            else:
                self.other.append(p)
        self.progress, self.parents, self.three = inprogress.detect(ctx.git)
        if self.progress:
            self.studio = inprogress.new_changes(ctx.git, [p for p in self.studio], ctx.head, self.parents,
                                                 gitignore_in=spaths.GITIGNORE in self.studio, three=self.three)


def local_problems(st):
    out = [Problem(1, "%s is a machine-only Studio file (local/) staged to be added or changed — it is never "
                      "committed. Unstage it: git restore --staged -- '%s'" % (p, p), p) for p in st.local]
    out += [Problem(1, "%s is a symbolic link in Studio's folders — a checkout would make it a real link that Studio "
                       "reads through. Unstage it: git restore --staged -- '%s'" % (p, p), p)
            for p in getattr(st, "links", []) if p not in st.local]
    return out


def mixed_problem(ctx, st):
    if st.progress or not st.studio or not st.other:
        return None
    if st.gi_kind == "mixed":
        what = ".gitignore changes both the Studio block and other lines — stage them separately"
    else:
        what = "this commit mixes Studio paths (%d) with other paths (%d) — commit them separately" % (
            len(st.studio), len(st.other))
    studio = " ".join("'%s'" % p for p in st.studio[:10]) + (" …" if len(st.studio) > 10 else "")
    return Problem(1, "%s. To drop the Studio side: git restore --staged -- %s; to commit only the Studio side, "
                      "unstage the others (git restore --staged -- <path>)" % (what, studio))


def session(env):
    """(is a Claude Code session, its id)."""
    if env.get("CLAUDECODE"):
        return True, env.get("CLAUDE_CODE_SESSION_ID") or ""
    return False, None


def local_link_problem(ctx):
    """`.claude/studio/local/` (or `<sr>/local/`) is a symbolic link: nothing there is read or written (review U1)."""
    why = paths.local_problem(ctx.top, ctx.roots[0] if ctx.roots else None)
    return Problem(1, why) if why else None


OVERLAY_NO_RECORD = ("the internal overlay has no record of its sha under %s — if Studio was set up from a session "
                     "with another CLAUDE_CONFIG_DIR, commit with that CLAUDE_CONFIG_DIR set; otherwise ask the user "
                     "to confirm the overlay (/std config) before a Studio commit")


def guard_ran_problem(ctx):
    claude, sid = session(ctx.env)
    if not claude:
        return None
    if sid and not paths.local_problem(ctx.top):
        p = os.path.join(ctx.top, ".claude", "studio", "local", "guard-ran.json")
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("sessions"), dict) and sid in data["sessions"]:
                return None
        except (OSError, ValueError):
            pass
    return Problem(7, GUARD_RAN % ((sid or "no session id")[:8]))


def overlay_problem(ctx):
    if not isinstance(ctx.cfg, dict) or ctx.cfg.get("internal_overlay") != "required":
        return None
    p = os.path.join(ctx.top, ".claude", "studio", "local", "config.internal.json")
    try:
        with open(p, "rb") as f:
            have = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return Problem(4, "the internal overlay (.claude/studio/local/config.internal.json) is missing in this "
                          "clone — ask the user to recreate it (/std config) before a Studio commit")
    try:
        sha_file = os.path.join(paths.backup_root(ctx.env), paths.repo_key(ctx.top), "overlay.sha")
        with open(sha_file, encoding="utf-8") as f:
            want = f.read().strip()
    except (OSError, RuntimeError, ValueError):
        want = None
    if want is None:  # 0.2.7 F8: the record, not the overlay, is missing (often another CLAUDE_CONFIG_DIR)
        try:
            where = paths.backup_root(ctx.env)
        except (RuntimeError, ValueError):
            where = "the Studio config folder"
        return Problem(4, OVERLAY_NO_RECORD % where)
    if want != have:
        return Problem(4, "the internal overlay does not match its recorded sha (or the record is missing) — ask "
                          "the user to confirm it (/std config) before a Studio commit")
    return None


def ignore_problems(ctx, index=True):
    out = []
    root = ctx.roots[0]
    data = ctx.git.show(":" + spaths.GITIGNORE) if index else None
    if not index:
        try:
            with open(os.path.join(ctx.top, spaths.GITIGNORE), "rb") as f:
                data = f.read()
        except OSError:
            data = None
    if not ignore.ok((data or b"").decode("utf-8", "surrogateescape"), root):
        out.append(Problem(1, ".gitignore lacks Studio's block (or its local/ lines) — restore it (/std init) before "
                              "a Studio commit", spaths.GITIGNORE))
    try:
        with open(os.path.join(ctx.git.common_dir(), "info", "exclude"), encoding="utf-8") as f:
            ex = f.read()
    except OSError:
        ex = ""
    if not ignore.ok(ex, root):
        out.append(Problem(1, "info/exclude lacks Studio's block — run \"python3 .claude/studio/scripts/hooks.py "
                              "install\" before a Studio commit"))
    return out


def videos_of(ctx, studio_paths):
    out = {}
    for p in studio_paths:
        v = ctx.cls.video_of(p)
        if v:
            out[v[1]] = approvals.video_dir(ctx.top, v[0], v[1])
    return out


def video_problems(ctx, studio_paths):
    out = []
    for video, vdir in sorted(videos_of(ctx, studio_paths).items()):
        if not os.path.exists(os.path.join(vdir, "work", "state.json")):
            out.append(Problem(1, "video %s has no state (work/state.json) on this machine — Studio commits a video "
                                  "only after its gates" % video))
            continue
        out.extend(approvals.light_check(vdir, video))
    return out


def kind_problems(ctx, kind_name, studio_paths):
    if kind_name not in ctx.kinds:
        return [Problem(1, "unknown commit kind %r" % kind_name)]
    kind = ctx.kinds[kind_name]
    if kind is None:
        return [Problem(3, "commit kind \"%s\" arrives in %s — Studio cannot make this commit yet"
                           % (kind_name, approvals_planned(kind_name)))]
    bad = [p for p in studio_paths if not kind.allowed(ctx, p)]
    out = [Problem(1, "%s is outside the allow-list of a %s commit" % (p, kind_name), p) for p in bad]
    if not bad and studio_paths and hasattr(kind, "staged_problems"):
        out += kind.staged_problems(ctx, studio_paths)  # checks on the index (M0f harness)
    return out


def approvals_planned(name):
    from .kinds import PLANNED
    return PLANNED.get(name, "a later version")


def ok_problems(ctx, st, ok):
    out = []
    tree = ctx.git.write_tree()
    if ok.get("tree") != tree:
        out.append(Problem(1, "the staged tree (%s) is not the one Studio prepared (%s) — run \"python3 "
                              ".claude/studio/scripts/check_commit.py --stage …\" and ask the user again"
                              % (tree[:12], str(ok.get("tree"))[:12])))
    if ok.get("head") != ctx.head:
        out.append(Problem(1, "HEAD moved since Studio prepared this commit — stage it again and ask again"))
    if ok.get("studio_root") != ctx.roots[0]:
        out.append(Problem(1, "studio_root changed since Studio prepared this commit — stage it again"))
    if sorted(ok.get("paths") or []) != sorted(st.studio):
        out.append(Problem(1, "the staged Studio paths are not the ones Studio prepared — stage them again"))
    if (ok.get("in_progress") or None) != (st.progress or None):
        out.append(Problem(1, "commit-ok.json was prepared for a different situation (%s) — stage again"
                              % (ok.get("in_progress") or "no merge/rebase")))
    claude, sid = session(ctx.env)
    if claude and ok.get("session_id") != sid:
        out.append(Problem(1, "commit-ok.json was prepared in another Claude Code session — stage again in this one"))
    if claude:
        a = approval_problem(ctx, ok, sid, tree)
        if a:
            out.append(a)
    v = values_problem(ctx, st, ok)
    if v:
        out.append(v)
    for video, want in sorted((ok.get("states") or {}).items()):
        have = approvals.state_seq(approvals.video_dir(ctx.top, ctx.roots[0], video))
        if not isinstance(want, dict) or want.get("last_seq") != have:
            out.append(Problem(1, "video %s changed since Studio prepared this commit (state seq) — stage again"
                                  % video))
    return out


def values_problem(ctx, st, ok):
    """The value block (m1-plan §5.1): its settings part is recomputed here from HEAD and the index; the lines the
    question showed follow from it (and from the machine part --stage computed — never recomputed here: no s2v run in
    the hook, v4 R6), or from the overflow file."""
    from . import summary, values
    if ok.get("kind") not in ("harness",) and not ok.get("values_settings") and not ok.get("values_shown"):
        return None  # kinds that change no settings carry an empty block
    want = summary.settings_lines(ctx, sorted(st.studio))
    have = ok.get("values_settings")
    if have != want:
        return Problem(1, "the protected values in the commit are not the ones Studio showed (the value block "
                          "differs) — stage again and ask the person again")
    mach = ok.get("values_machine") or []
    full = want + mach
    longest = max([len(l) for l in full] or [0])
    ov = ok.get("overflow")
    expect_overflow = values.overflows(full, longest) if full else False
    if bool(ov) != expect_overflow:
        return Problem(1, "the value block's overflow mode is not what its size says — stage again")
    if ov:
        why = values.summary_problem(ctx.top, ok)
        if why:
            return Problem(1, why)
        shown = ok.get("values_shown") or []
        if not shown or shown[0] != values.file_line(ov.get("file"), ov.get("sha12")):
            return Problem(1, "the value block file is not the one the question named — stage again")
    elif (ok.get("values_shown") or []) != full:
        return Problem(1, "the lines the question had to show are not the value block — stage again")
    return None


NOT_SEEN = ("the Studio guard did not see this commit being approved — commit with a plain \"git commit -m …\" "
            "right after the person chose \"%s\", so the guard can check the answer")


def approval_problem(ctx, ok, sid, tree):
    """A Claude Code session's Studio commit carries the answer the guard checked (m0d2-plan §5.7, M0e Q12)."""
    ap = ok.get("approval")
    label = ok.get("label")
    if not isinstance(ap, dict):
        return Problem(1, NOT_SEEN % label)
    if ap.get("session_id") != sid or ap.get("tree") != tree or ap.get("head") != ctx.head:
        return Problem(1, NOT_SEEN % label)
    mode = ap.get("mode")
    if mode == "human":
        if ap.get("answer") != label:
            return Problem(1, NOT_SEEN % label)
        if ok.get("summary") and ap.get("summary") != ok.get("summary"):
            return Problem(1, "the guard did not see the commit's summary line in the person's question — ask again "
                              "with the line --stage printed")
        if (ok.get("values_shown") or []) and ap.get("values") != ok.get("values_shown"):
            return Problem(1, "the guard did not see the value block in the person's question — ask again with the "
                              "lines --stage printed")
        return None
    if mode == "proxy":
        kind = ctx.kinds.get(ok.get("kind"))
        if kind is None or not getattr(kind, "proxy_commit", False):
            return Problem(4, "this commit was approved in the sandbox proxy mode, which commit kind %s does not "
                              "accept — a person must approve it" % ok.get("kind"))
        if ok.get("protected_changes"):
            return Problem(4, "this commit changes protected settings (%s) — only a person approves that, not the "
                              "proxy mode" % ", ".join(c.get("key", "?") for c in ok["protected_changes"]))
        return None
    return Problem(1, NOT_SEEN % label)


def answer_key(ap):
    return (ap.get("session_id"), ap.get("tool_use_id"), ap.get("question_index"))


def used_answers(ctx):
    """The repository-wide used-answer keys (m1-plan §3.2: `<git common dir>/studio/consumed-answers.jsonl`)."""
    from ..state import evidence
    try:
        return evidence.consumed_keys(ctx.top, log=paths.consumed_log(ctx.top))
    except RuntimeError:
        return set()


def consume_answer(ctx, ok):
    """Record the person's commit answer as used once the hook passed (Problem when it cannot be recorded): the same
    answer never approves another commit, in this worktree or another (m1-plan §3.2)."""
    claude, _sid = session(ctx.env)
    ap = ok.get("approval") if isinstance(ok, dict) else None
    if not claude or not isinstance(ap, dict) or ap.get("mode") != "human":
        return None
    from ..state import evidence, store
    try:
        with evidence.ConsumptionLock(ctx.top):
            if answer_key(ap) in used_answers(ctx):
                return Problem(1, "the person's answer \"%s\" was used already (in this or another worktree — an "
                                  "earlier commit that the hook passed but that did not finish also uses it up) — "
                                  "stage again and ask the person again" % ok.get("label"))
            evidence.consume(ctx.top, {"session_id": ap.get("session_id"), "tool_use_id": ap.get("tool_use_id"),
                                       "question_index": ap.get("question_index")}, ok.get("target"),
                             "commit %s" % ok.get("kind"), log=paths.consumed_log(ctx.top))
    except (store.Busy, store.Unsupported, OSError, RuntimeError) as e:
        return Problem(1, "cannot record the person's commit answer as used (%s) — retry the commit" % e)
    return None


def staged_check(ctx):
    """(code, problems) of the pre-commit hook."""
    problems = []
    st = Staged(ctx)
    problems += local_problems(st)
    m = mixed_problem(ctx, st)
    if m:
        problems.append(m)
    if st.gi_kind == "broken":
        problems.append(Problem(1, ".gitignore's Studio block markers are unpaired or repeated", spaths.GITIGNORE))
    if not st.studio:
        return code_of(problems), problems
    if ctx.cfg_error:
        problems.append(Problem(2, ctx.cfg_error))
        return code_of(problems), problems
    if not ctx.harness:
        if ctx.head and ctx.git.show("%s:%s" % (ctx.head, spaths.CONFIG)) is not None:
            # HEAD has the harness and this commit removes its config: not a Studio commit (m0f-plan §2.5)
            problems.append(Problem(1, "this commit removes Studio's config.json — taking Studio out of the "
                                       "repository is the person's removal procedure (in a terminal)", spaths.CONFIG))
        # a branch without the harness: only the local check applies (00-plan §3.4)
        return code_of(problems), problems
    lp = local_link_problem(ctx)
    if lp:
        problems.append(lp)
    g = guard_ran_problem(ctx)
    if g:
        problems.append(g)
    ok, why = okfile.read(ctx.top)
    kind = ctx.kinds.get(ok.get("kind")) if ok else None
    if not (ok and ok.get("kind") in ctx.kinds and kind is not None and not getattr(kind, "needs_overlay", True)):
        o = overlay_problem(ctx)
        if o:
            problems.append(o)
    problems += ignore_problems(ctx, index=True)
    if ok is None:
        problems.append(Problem(1, "Studio files are staged but Studio did not prepare this commit (commit-ok.json "
                                   "%s) — run \"python3 .claude/studio/scripts/check_commit.py --stage …\" and ask "
                                   "the user" % why))
    else:
        problems += ok_problems(ctx, st, ok)
        problems += kind_problems(ctx, ok.get("kind"), st.studio)
    problems += video_problems(ctx, st.studio)
    if not problems:
        c = consume_answer(ctx, ok)
        if c:
            problems.append(c)
        elif isinstance(ok, dict) and ok.get("kind") == "video" and ctx.roots:
            try:
                okfile.keep_for_video(ctx.top, ctx.roots[0], ok)  # for state.py done (M1b review Y3)
            except (OSError, RuntimeError) as e:
                problems.append(Problem(1, "cannot keep the video's commit record (%s) — retry the commit" % e))
    return code_of(problems), problems


def code_of(problems):
    return problems[0].code if problems else 0


def scripts_version():
    return SCRIPTS_VERSION
