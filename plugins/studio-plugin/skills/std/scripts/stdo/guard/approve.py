"""Approval commands with a person's answer (m0d2-plan §3): the guard checks the transcript, writes
`.claude/studio/local/pending-approval.json` (m0b2-plan §1 contract) for state.py to consume, and offers
`allow` (judge decides whether the call is that one command alone, §4.4).

Read-only towards the state: the consumption record is read here (state.py checks it again under its lock);
nothing of state.py's writers is imported (structure rule)."""

import datetime
import json
import os

from .. import paths
from ..state import labels
from . import messages, proxy, transcript
from .repos import has_exclude_block


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_dir(worktree):
    return os.path.join(worktree, ".claude", "studio", "local")


def consumed(ri, key):
    """Whether the answer `key` (session, tool_use_id, question index) was used anywhere in the repository: the record
    is in the git common dir, shared by every worktree (m1-plan §3.2). transcript.NoEvidence("record-unreadable")
    when the record cannot be read (closed; the guard runs no git to find the folder)."""
    if not ri.common_dir:
        raise transcript.NoEvidence("record-unreadable", "the repository's git folder is unknown")
    try:
        f = open(paths.consumed_log(ri.worktree, ri.common_dir), encoding="utf-8")
    except FileNotFoundError:
        return False
    except OSError as e:
        raise transcript.NoEvidence("record-unreadable", str(e))
    try:
        with f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and (e.get("session_id"), e.get("tool_use_id"), e.get("question_index")) == key:
                    return True
    except OSError as e:
        raise transcript.NoEvidence("record-unreadable", str(e))
    return False


def write_pending(ri, data):
    """Atomic write; raises OSError (also when local/ or a folder above it is a symbolic link)."""
    why = paths.local_problem(ri.worktree)
    if why:
        raise OSError(why)
    local = local_dir(ri.worktree)
    if not os.path.isdir(local):
        if not has_exclude_block(ri):
            raise OSError("%s does not exist and git does not ignore it yet" % local)
        os.makedirs(local, exist_ok=True)
    p = os.path.join(local, "pending-approval.json")
    tmp = "%s.tmp.%d" % (p, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    why = paths.local_problem(ri.worktree)
    if why:  # the folder was swapped for a link while writing (review V4)
        raise OSError(why)


def in_subagent(hook):
    return bool(hook.get("agent_id") or hook.get("agent_type"))


class Verdict(object):
    """deny (rule, text) or an evidence record + effect. `code`: the NoEvidence code of a G-EVIDENCE deny (it picks
    the message's closing line, evidence_suffix)."""

    def __init__(self, rule=None, text=None, pending=None, ri=None, reason=None, code=None):
        self.rule, self.text, self.pending, self.ri, self.reason = rule, text, pending, ri, reason
        self.code = code


def state_py(hook, env, ri, argv):
    """Verdict for `state.py <argv>` (a subcommand that needs a person's answer) in repository `ri`."""
    sub = argv[0] if argv else ""
    if in_subagent(hook):
        return Verdict("G-MAIN", "state.py %s runs only in the main session (a subagent cannot ask the person or "
                                 "carry their answer)." % sub)
    flag = any(a == "--proxy" or a.startswith("--proxy=") for a in argv)
    sandbox = proxy.active(env, ri.worktree)
    if flag and not sandbox:
        return Verdict("G-PROXY", "--proxy is accepted only in the sandbox proxy mode started by the person "
                                  "(STUDIO_SANDBOX).")
    try:
        label, h12, video = labels.expected(argv, ri.worktree, ri.studio_root)
    except labels.NoLabel as e:
        return Verdict("G-APPROVAL", "%s. Ask the user what to do." % e)
    sid = hook.get("session_id")
    base = {"schema": 1, "argv_sha": labels_argv_sha(argv), "session_id": sid, "written_at": _now()}
    if flag:
        tid = hook.get("tool_use_id")
        if not sid or not tid:
            return Verdict("G-EVIDENCE", "state.py %s: the hook gave no session or call id." % sub)
        base.update({"tool_use_id": tid, "question_index": 0, "question": "proxy", "answer": label, "mode": "proxy"})
        return Verdict(pending=base, ri=ri, reason="proxy approval %s" % label)
    miss = None
    try:
        ans = transcript.find(hook, env)
        idx, text, note = transcript.choose(ans, label, h12, video=video)
        key = (sid, ans.tool_use_id, idx)
        if consumed(ri, key):
            raise transcript.NoEvidence("consumed")
        try:
            lines = _gate_lines(ri, argv)
        except Exception as e:  # noqa: BLE001 — closed: lines that cannot be computed are never skipped (pilot-1 P4)
            raise transcript.NoEvidence("gate-lines-unknown", "%s: %s" % (type(e).__name__, e))
        if lines:
            from ..commit.summary import first_missing
            miss = first_missing(lines, text)
            if miss:
                raise transcript.NoEvidence("gate-lines-not-shown")
    except transcript.NoEvidence as e:
        extra = ""
        if miss:
            from ..commit.summary import missing_text
            extra = " " + missing_text(miss, "`shown`" if _gate_of(argv) != "1" else "`shown` (and record-source)")
        return Verdict("G-EVIDENCE", evidence_text("state.py %s" % sub, label, e) + extra, code=e.code)
    base.update({"tool_use_id": ans.tool_use_id, "question_index": idx, "question": text, "answer": label,
                 "mode": "human"})
    if note:
        base["reason"] = note
    return Verdict(pending=base, ri=ri, reason="answer %s#%d (%s)" % (ans.tool_use_id, idx, label))


def _gate_of(argv):
    from ..state.argv import canonical
    c = canonical(argv)
    return c["pos"][1] if c["cmd"] == "approve" and len(c["pos"]) >= 2 else None


def _gate_lines(ri, argv):
    """The lines a gate question must show besides the label: for ①, every commit to the source after begin (M1e
    review S5) and every teaching note `shown 1` recorded; for ②, what `shown 2` recorded (M1f review V1); for ④b, what `shown 4b` recorded for every current
    platform — whatever --platform says (pilot-1 P4). Read from the video's state.json: no readable state shows
    nothing here (state.py refuses it); a state the lines cannot be computed from raises (the caller denies)."""
    from ..state.argv import canonical
    c = canonical(argv)
    if c["cmd"] != "approve" or len(c["pos"]) < 2 or c["pos"][1] not in ("1", "2", "4b"):
        return []
    vdir = labels.video_dir(ri.worktree, ri.studio_root, c["pos"][0])
    st = labels.read_state(vdir) if vdir else None
    if st is None:
        return []
    if c["pos"][1] == "1":  # and the teaching notes `shown 1` recorded (0.1.2)
        return labels.source_commit_lines(st) + labels.gate2_lines(st, c["opt"].get("--lang"), "1")
    if c["pos"][1] == "4b":  # ④b: the copy's facts and their excerpts (M1h review Y2)
        return labels.gate4b_lines(st, c["opt"].get("--lang"))
    return labels.gate2_lines(st, c["opt"].get("--lang"))  # ②: exemptions, readings, conflicts (V1)


def setup_py(hook, env, ri, argv):
    """Verdict for the plugin's `setup.py <argv>` approval commands (m1-plan §5.1, D-M1-5): `config set` of a protected
    key or s2v.path and `narrator set` (설정 <h12>), `update apply` (갱신 <h12>), `platform apply|remove` (플랫폼 <h12>,
    0.2.1), `config video-consent` (영상동의 <h12>, 0.2.10: the question shows the consent's header and its ten lines
    in the repository's language, computed here from machine.json's s2v and its videogen.lock.json). Never in the proxy
    mode. A config or narrator question must also show the change as a line `설정 <key>:
    <old> → <new>` — the old value is read here (config.json, machine.json, the narrator's status.json), the new one
    from the command line; a platform question every line `platform preview` prints, computed here from the draft (or,
    for remove, the platform file)."""
    from ..setup import labels as sl
    what = "setup.py %s" % " ".join(argv[:2])
    if in_subagent(hook):
        return Verdict("G-MAIN", "%s runs only in the main session." % what)
    if any(a == "--proxy" or a.startswith("--proxy=") for a in argv):
        return Verdict("G-PROXY", "%s records the person's own settings — the proxy mode cannot approve it." % what)
    try:
        label, h12 = sl.expected(argv)
    except labels.NoLabel as e:
        return Verdict("G-APPROVAL", "%s. Run the preview (setup.py config preview / narrator preview / agent-model "
                                     "preview / platform preview / config video-consent-preview / update plan) and "
                                     "ask the person first." % e)
    line = None
    try:
        line = _setup_line(ri, argv, sl)
    except ValueError as e:
        return Verdict("G-APPROVAL", "%s: %s" % (what, e))
    lines = line if isinstance(line, list) else [line] if line is not None else []
    sid = hook.get("session_id")
    base = {"schema": 1, "argv_sha": labels_argv_sha(argv), "session_id": sid, "written_at": _now()}
    try:
        ans = transcript.find(hook, env)
        idx, text, note = transcript.choose(ans, label, h12, video=None)
        if consumed(ri, (sid, ans.tool_use_id, idx)):
            raise transcript.NoEvidence("consumed")
        if lines:
            from ..commit.summary import first_missing
            if first_missing(lines, text):
                raise transcript.NoEvidence("values-not-shown")
    except transcript.NoEvidence as e:
        extra = " The question shows: %s" % " / ".join(lines) if lines else ""
        if e.code == "values-not-shown":
            from ..commit.summary import first_missing, missing_text
            extra = " " + missing_text(first_missing(lines, text), "the preview")
        return Verdict("G-EVIDENCE", evidence_text(what, label, e) + extra, code=e.code)
    base.update({"tool_use_id": ans.tool_use_id, "question_index": idx, "question": text, "answer": label,
                 "mode": "human"})
    if note:
        base["reason"] = note
    return Verdict(pending=base, ri=ri, reason="answer %s#%d (%s)" % (ans.tool_use_id, idx, label))


def _setup_line(ri, argv, sl):
    """The change line a config/narrator/agent-model question must show (None for update apply); the lines of a
    platform or video-consent question."""
    from ..state.argv import canonical
    c = canonical(argv)
    words = [c["cmd"]] + c["pos"]
    if words[:2] == ["config", "set"]:
        if len(words) != 4:
            raise ValueError("config set <key> <value>")
        key, new = words[2], sl.parse_value(words[3])
        if key == "s2v.path":
            from .. import machine
            try:
                old = machine.s2v_path(ri.worktree)
            except paths.UnsafeLocal as e:
                raise ValueError(str(e))
            if isinstance(new, str):
                new = os.path.normpath(new)
            return sl.config_line(key, old, new, old is not None)
        present, old = sl.lookup(ri.config if isinstance(ri.config, dict) else {}, key)
        return sl.config_line(key, old, new, present)
    if words[:2] == ["config", "video-consent"]:  # 0.2.10: the header and the ten lines in the repository's language
        if len(words) != 2:
            raise ValueError("config video-consent --expect <h12>")
        from .. import clips, machine
        try:
            s2v = machine.s2v_path(ri.worktree)
        except paths.UnsafeLocal as e:
            raise ValueError(str(e))
        if s2v is None:
            raise ValueError("this machine's s2v path is not set (machine.json)")
        lock = clips.lock_from_file(s2v)
        # `language` is a protected key (D21): the agent cannot switch the lines' language without the person
        lang = (ri.config if isinstance(ri.config, dict) else {}).get("language")
        lines = clips.consent_lines(lock, lang)  # UnknownLicense is a ValueError: no lock, an unknown license
        return [clips.consent_header(clips.consent_h12(lock), lang)] + lines
    if words[:2] == ["narrator", "set"]:
        if len(words) != 3:
            raise ValueError("narrator set <lang> --engine … --style …")
        nid = c["opt"].get("--id") or "narrator"
        engine, style = c["opt"].get("--engine"), c["opt"].get("--style")
        if not isinstance(engine, str) or not isinstance(style, str):
            raise ValueError("narrator set needs --engine and --style")
        from .. import narrator as nar
        st = None
        p = os.path.join(ri.worktree, ri.studio_root, "cast", nid, "status.json")
        try:
            with open(p, "rb") as f:
                st = nar.parse(f.read())
        except OSError:
            st = None
        return sl.narrator_line(nid, words[2], nar._voice(st, words[2]) if st else None, (engine, style))
    if words[:2] == ["agent-model", "set"]:  # 0.1.2: the role first (no path is built from another value)
        if len(words) != 4:
            raise ValueError("agent-model set <role> <model>")
        from ..setup import render
        if words[2] not in render.AGENTS:
            raise ValueError("%r is not a Studio role (%s)" % (words[2], ", ".join(render.AGENTS)))
        from ..commit.values import read_model
        rel = ".claude/agents/%s.md" % words[2]
        try:
            with open(os.path.join(ri.worktree, rel), encoding="utf-8") as f:
                old = read_model(f.read())
        except (OSError, UnicodeDecodeError):
            raise ValueError("%s is missing" % rel)
        return sl.agent_model_line(words[2], old, words[3])
    if words[:2] in (["platform", "apply"], ["platform", "remove"]):  # 0.2.1: the name first, then one file
        from ..setup import platform as pf
        from ..state.schema import NAME
        if len(words) != 3 or not NAME.match(words[2]):
            raise ValueError("platform %s <name>" % words[1])
        rel = pf.draft_rel(words[2]) if words[1] == "apply" else pf.file_rel(words[2])
        try:
            with open(os.path.join(ri.worktree, rel), encoding="utf-8") as f:
                text = f.read(pf.MAX_CHARS + 1)
        except (OSError, UnicodeDecodeError):
            raise ValueError("%s is missing" % rel)
        if len(text) > pf.MAX_CHARS:
            raise ValueError("%s is longer than %d characters" % (rel, pf.MAX_CHARS))
        if words[1] == "remove":
            return pf.remove_lines(words[2], text)
        try:
            return pf.preview_lines(words[2], text)
        except pf.PlatformProblem as e:
            raise ValueError("the draft %s: %s" % (rel, e))
    return None


def labels_argv_sha(argv):
    from ..state.argv import argv_sha
    return argv_sha(argv)


def evidence_text(what, label, e):
    return ("%s records a person's decision, and the guard found no answer \"%s\" in this turn: %s. Ask with "
            "AskUserQuestion — show the artifact and its hash, start a video's question with [<video>], and offer the "
            "fixed option \"%s\" (each question text unique) — then run it alone as your next tool call, in the same "
            "turn, right after the answer — do not wait for the person; never in the same assistant message as the "
            "question." % (what, label, e.sentence(), label))


# fix-0025 §2.2 (pilot-2 P15): the closing line of a G-EVIDENCE deny by its NoEvidence code. Every code of
# transcript.REASONS is in exactly one class (tested); an unknown code or none keeps INV9.
REASK_CODES = frozenset(("hash-not-shown", "video-not-shown", "values-not-shown", "summary-not-shown",
                         "gate-lines-not-shown", "questions-differ", "duplicate-questions", "no-question", "consumed",
                         "too-old", "other-turn", "unflushed", "ambiguous", "transcript-too-large"))
LABEL_CODES = frozenset(("label-not-chosen",))
INV9_CODES = frozenset(("cancelled", "not-a-person", "non-interactive", "sidechain", "other-session", "format",
                        "no-transcript", "transcript-path", "no-turn", "current-call-not-found", "record-unreadable",
                        "gate-lines-unknown"))


def evidence_suffix(code):
    """messages.REASK, messages.LABEL, or None (INV9)."""
    if code in REASK_CODES:
        return messages.REASK
    if code in LABEL_CODES:
        return messages.LABEL
    return None


def s2v(hook, env, ri, words):
    """s2v approval commands: allowed only in the sandbox proxy mode until actors arrive (a later version)."""
    what = "s2v " + " ".join(words)
    if in_subagent(hook):
        return Verdict("G-MAIN", "%s runs only in the main session." % what)
    if ri is not None and proxy.active(env, ri.worktree):
        return Verdict(reason="proxy mode: %s" % what)
    return Verdict("G-APPROVAL", "%s records a person's decision: actor approvals arrive with actors in a later "
                                 "version. Ask the user; do not run it another way." % what)
