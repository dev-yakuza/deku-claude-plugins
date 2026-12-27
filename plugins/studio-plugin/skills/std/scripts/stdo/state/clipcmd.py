"""The board's clip step (0.2.9; on since 0.2.10 with the repository's consent — stdo/clips.py `consent_state`):

    state.py clip-status <video> [--lang l]                         (no evidence: each key's state, minutes, busy)
    state.py clip-pick-preview <video> <key8> [--no-build] [--lang l]
                                                                    (no evidence: the question block, h12, choices)
    state.py clip-pick <video> <key8> <keep|rN-n|redo|fallback> --expect <h12> [--lang l]
                                                                    (evidence: the label of the choice)

clip-pick checks the h12 against what s2v shows now before the person's answer is used (a new candidate or another
pick: show again), then runs the s2v command itself as a child process — `clip pick` for a candidate, `clip redo`
for another round, `clip unpick` and `clip redo --cancel` for the fallback, `clip redo --cancel` for keeping the pick
while a round is open — and records the decision in `state.clips` by pick key, bound to the clip's sha256. A direct
`s2v clip pick|unpick|redo` is never the agent's (the guard refuses it): a pick made in a terminal has no record and
is asked again."""

import os
import shlex
import sys

from .. import clips
from . import commands as C, evidence, labels, schema, store
from .collect import CollectError
from .hashes import hash_of

STUDIO_RUN_MAX = 30  # minutes: a longer build is the person's, in their own terminal (a session's end stops Studio's)
CHECK_LINE = "확인: 글자·로고·실존 인물로 보이는 얼굴이 없다, 내레이션과 맞는다"
LINES_NOT_SHOWN = "lines-not-shown"


class Refused(store.Refused):
    pass


def _consent(repo, ctx, providers):
    st, why = clips.repo_consent(repo, ctx.get("s2v_path"))
    if st == "stale":
        raise Refused("AI video clips are off: consent stale (%s) — /std config consents again" % why, C.REFUSED)
    if st != "ok":
        raise Refused("AI video clips are off: no consent (%s) — /std config (AI video clips)" % why, C.REFUSED)


def _view(repo, ctx, state, lang, providers):
    """(inspect, {key: [entries]} of the keys a current output shows)."""
    _consent(repo, ctx, providers)
    ins = providers.inspect(ctx)
    old = clips.s2v_too_old(ins)
    if old:
        raise Refused(old, C.REFUSED)
    shown = []
    for o in schema.current_outputs(state, lang):
        shown += [x for x in clips.visible(clips.entries(ins), o) if x not in shown]
    return ins, clips.by_key(shown)


def _proxy(repo):
    from .. import sandbox
    return sandbox.active(dict(os.environ), repo)


def _main_js(ctx):
    return os.path.join(ctx["s2v_path"], "packages", "cli", "dist", "main.js")


def build_command(ctx, keys):
    """The build line for the keys to make (`--only`: nothing else is made or counted)."""
    return "node %s clip build %s --only %s --no-open --no-commands" % (
        shlex.quote(_main_js(ctx)), shlex.quote(ctx["script"]), ",".join(k[:16] for k in keys))


# ---------- clip-status ----------

def status(repo, vdir, state, lang, ctx, o, providers):
    ins, keys = _view(repo, ctx, state, lang, providers)
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    proxy = _proxy(repo)
    try:
        st = providers.clip_status(ctx)
    except CollectError as e:
        raise Refused("cannot ask s2v about clips: %s" % e, C.WAIT)
    st = st if isinstance(st, dict) else {}
    states = {}
    record = clips.consent_record(clips.read_config(repo))
    for k, xs in keys.items():
        states[k] = clips.key_state(xs, recs.get(k), proxy)
        other = None
        if states[k] == "recorded" and recs[k].get("choice") == "pick":
            other = clips.model_problem(vdir, k, record)  # the video commit's comparison: not recorded
            if other:
                states[k] = "need-pick"
        x = xs[0]
        line = "clip %s %s — %s · round %s" % (k[:8], states[k], ", ".join(y.get("clip_id") or "?" for y in xs),
                                              x.get("round"))
        if other:
            line += " · %s (%s)" % (clips.OTHER_MODEL, other)
        if x.get("candidates"):
            line += " · candidates %s" % ", ".join(c.get("name") for c in x["candidates"])
        if x.get("failed"):
            line += " · failed %s" % ", ".join("%s (exit %s)" % (f.get("name"), f.get("exit")) for f in x["failed"])
        sys.stdout.write(line + "\n")
    busy = st.get("busy") if isinstance(st.get("busy"), dict) else {}
    why = clips.machine_why(st, ctx.get("s2v_path"))  # one wording (plan §6.2)
    sys.stdout.write("ready: %s%s\n" % ("yes" if st.get("ready") else "no",
                                        "" if st.get("ready") else " (%s)" % why))
    if not st.get("ready") and st.get("platform_ok") and st.get("ram_ok") and isinstance(st.get("lock"), dict) \
            and not st.get("model_set_up"):
        sys.stdout.write("setup: %s\n" % clips.setup_command(ctx.get("s2v_path")))
    sys.stdout.write("busy: tts=%s gen=%s\n" % (_busy(busy.get("tts")), _busy(busy.get("gen"))))
    build = sorted(k for k, s in states.items() if s == "need-build")
    if build:
        plan = providers.clip(ctx, ["build", ctx["script"], "--dry-run", "--json", "--only", ",".join(build)])
        if plan[0] != 0:
            raise Refused("s2v clip build --dry-run failed (exit %d): %s" % (plan[0], plan[2].strip()[-500:]), C.FAIL)
        try:
            import json
            data = json.loads(plan[1])
        except ValueError:
            raise Refused("s2v clip build --dry-run printed no JSON", C.FAIL)
        minutes = data.get("minutes") if isinstance(data, dict) else None
        n = len(data.get("candidates") or []) if isinstance(data, dict) else 0
        sys.stdout.write("build: %d clip(s), %d candidate(s), about %s minutes\n" % (len(build), n, minutes))
        sys.stdout.write("studio-run: %s\n" % ("yes" if isinstance(minutes, (int, float)) and
                                               minutes <= STUDIO_RUN_MAX else "no (longer than %d minutes: the "
                                               "person's terminal)" % STUDIO_RUN_MAX))
        sys.stdout.write("command: %s\n" % build_command(ctx, build))
    if not keys:
        sys.stdout.write("no generated video is shown\n")
        return C.OK
    if all(s == "recorded" for s in states.values()):
        sys.stdout.write("all recorded\n")
        return C.OK
    return C.FAIL


def _busy(b):
    return "free" if b is None else "busy (%s)" % (b.get("reason") if isinstance(b, dict) else b)


# ---------- clip-pick-preview ----------

def _key_of(keys, key8):
    k = clips.find_key([x for xs in keys.values() for x in xs], key8)
    if k is None:
        raise Refused("no generated video the outputs show has the key %s (the script may have changed: run "
                      "clip-status again)" % key8, C.FAIL)
    return k


def preview_h12(video, key, x, other=None):
    v = {"video": video, "key": key, "round": x.get("round"), "pick": x.get("pick"),
         "clip_sha256": x.get("clip_sha256"),
         "candidates": [[c.get("name"), c.get("sha256")] for c in x.get("candidates") or []],
         "failed": [[f.get("name"), f.get("exit")] for f in x.get("failed") or []]}
    if other:  # 0.2.10 D14: candidates made by another (or an unknown) model revision, not offered
        v["other_model"] = sorted(other.items())
    return hash_of(v)[:12]


def other_model(ctx, key, x):
    """{candidate name: its model revision or None} of the candidates not made with this machine's pinned model
    (D14 — unknown counts as other: fail closed)."""
    lock = clips.lock_from_file(ctx.get("s2v_path")) or {}
    want = lock.get("model_revision")
    vdir = os.path.dirname(ctx["script"])
    out = {}
    for c in x.get("candidates") or []:
        m = clips.candidate_model(vdir, key, c.get("name"))
        if not want or m != want:
            out[c.get("name")] = m
    return out


def _picked_from(ctx, key):
    import json
    try:
        with open(os.path.join(os.path.dirname(ctx["script"]), "clips", "clips.json"), encoding="utf-8") as f:
            data = json.load(f)
        e = data["clips"][key]
        return e.get("picked_from", {}).get("clipId")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _frozen(ins, ids):
    """s2v's `clip-frozen` information on these clips (inspect's diagnostics; the message starts with the clip id)."""
    ds = ins.get("diagnostics") if isinstance(ins, dict) and isinstance(ins.get("diagnostics"), list) else []
    return [d.get("message") or "" for d in ds if isinstance(d, dict) and d.get("code") == "clip-frozen" and
            any(str(d.get("message") or "").startswith(i + " ") for i in ids)]


def question(ins, state, ctx, key, xs, rec):
    """(header, lines, h12) of a key's pick question."""
    x = xs[0]
    video = state["video"]
    other = other_model(ctx, key, x)
    h = preview_h12(video, key, x, other)
    ids = [y.get("clip_id") or "?" for y in xs]
    lines = ["장면: %s" % ", ".join(sorted(set(y.get("scene") or "?" for y in xs))),
             "프롬프트: %s" % (x.get("prompt") or ""),
             "round: %s%s" % (x.get("round"), " (closed)" if x.get("closed") is not None else "")]
    if x.get("state") == "picked":
        lines.append("현재 pick: %s · %s" % (x.get("pick"), (x.get("clip_sha256") or "")[:12]))
        by = rec.get("approved_by") if isinstance(rec, dict) and rec.get("choice") == "pick" else None
        lines.append("pick 출처: %s · Studio 기록: %s" % (
            _picked_from(ctx, key) or "?", {"human": "있음(사람)", "proxy": "있음(proxy)"}.get(
                by, "없음 — 터미널에서 고른 것일 수 있음") if by in ("human", "proxy") else
            "없음 — 터미널에서 고른 것일 수 있음"))
    else:
        lines.append("현재 pick: 없음 (대체 화면: %s)" % (x.get("fallback") or "배경만"))
    for c in x.get("candidates") or []:
        lines.append("후보 %s · %s" % (c.get("name"), (c.get("sha256") or "")[:12]))
    for name, m in sorted(other.items()):
        lines.append("후보 %s: 다른 모델 revision(%s)으로 만듦 — 고를 수 없음(다시 만들기 또는 대체 유지)" % (
            name, m[:12] if m else "모름"))
    for f in x.get("failed") or []:
        lines.append("실패 %s · exit %s%s" % (f.get("name"), f.get("exit"),
                                            " · %s" % str(f.get("error"))[:120] if f.get("error") else ""))
    for m in _frozen(ins, ids):
        lines.append("clip-frozen: %s" % m[:200])
    lines.append(CHECK_LINE)
    return "[%s] 클립 %s — %s · hash %s" % (video, key[:8], ", ".join(ids), h), lines, h


def choices(video, x, h, can_build, other=(), keep_ok=True):
    """(first question's labels, second question's labels or []) — from what is there: the current pick (not when it
    was made with another model revision than the consent names: `keep_ok` False), the candidates of an open round
    (not one made by another model revision, D14), whether a build can run, whether a fallback or from= picture
    exists."""
    a = []
    if x.get("state") == "picked" and x.get("pick") and keep_ok:
        a.append(labels.clip_keep(video, x["pick"], h))
    if x.get("closed") is None or x.get("closed") != x.get("round"):  # a closed round's candidates were let go
        a += [labels.clip_pick(video, c.get("name"), h) for c in x.get("candidates") or []
              if c.get("name") not in other]
    b = []
    if can_build:
        b.append(labels.clip_redo(video, h))
    if x.get("fallback") or x.get("from"):
        b.append(labels.clip_fallback(video, h))
    if len(a) + len(b) <= 4:
        return a + b, []
    return a + [labels.clip_other(video, h)], b


def _kept_other(repo, vdir, key):
    """The current pick made with another model revision than the consent record names (clips.model_problem, the
    video commit's comparison), or None — it is not offered or taken as `keep`."""
    data = clips._json_file(os.path.join(vdir, "clips", "clips.json"))
    e = (data.get("clips") or {}).get(key) if isinstance(data, dict) and isinstance(data.get("clips"), dict) else None
    if not (isinstance(e, dict) and e.get("pick")):
        return None
    return clips.model_problem(vdir, key, clips.consent_record(clips.read_config(repo)))


def _can_build(ctx, providers, o):
    if o.get("--no-build"):
        return False
    try:
        st = providers.clip_status(ctx)
    except CollectError:
        return False
    return isinstance(st, dict) and st.get("ready") is True


def pick_preview(repo, vdir, state, lang, ctx, o, providers):
    if len(o["_"]) != 2:
        raise Refused("clip-pick-preview <video> <key8>", C.USAGE)
    ins, keys = _view(repo, ctx, state, lang, providers)
    key = _key_of(keys, o["_"][1])
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    header, lines, h = question(ins, state, ctx, key, keys[key], recs.get(key))
    first, second = choices(state["video"], keys[key][0], h, _can_build(ctx, providers, o),
                            other_model(ctx, key, keys[key][0]), keep_ok=not _kept_other(repo, vdir, key))
    sys.stdout.write("state: %s\n" % clips.key_state(keys[key], recs.get(key), _proxy(repo)))
    sys.stdout.write("hash12 %s\n" % h)
    for line in labels.question_block(header, lines):
        sys.stdout.write("%s\n" % line)
    sys.stdout.write("options: %s\n" % " | ".join(first))
    if second:
        sys.stdout.write("then, after %s (no command for it): the same question block again, options: %s\n"
                         % (labels.clip_other(state["video"], h), " | ".join(second)))
    return C.OK


# ---------- clip-pick ----------

def _inspect_locked(ctx, providers):
    return getattr(providers, "clip_inspect", providers.inspect)(ctx)


def _run(ctx, providers, args):
    code, out, err = providers.clip(ctx, args)
    if code != 0:
        raise Refused("s2v clip %s failed (exit %d): %s" % (args[0], code, err.strip()[-500:]), C.FAIL)
    return out


def pick(repo, vdir, state, lang, ctx, o, providers, hooks, argv, with_evidence):
    if len(o["_"]) != 3 or not o.get("--expect"):
        raise Refused("clip-pick <video> <key8> <keep|rN-n|redo|fallback> --expect <h12>", C.USAGE)
    choice, expect = o["_"][2], o["--expect"]
    if choice not in ("keep", "redo", "fallback") and not clips.PICK_RE.match(choice):
        raise Refused("the choice is keep, rN-n (a candidate), redo or fallback — not %s" % choice, C.USAGE)
    ins, keys = _view(repo, ctx, state, lang, providers)
    key = _key_of(keys, o["_"][1])
    xs = keys[key]
    x = xs[0]
    video = state["video"]
    other = other_model(ctx, key, x)
    h = preview_h12(video, key, x, other)
    if h != expect:  # before the answer is used: the script or the clips changed since the question
        raise Refused("clip %s is not what the question showed (its hash is now %s): run clip-pick-preview and ask "
                      "again" % (key[:8], h), C.FAIL)
    if choice == "keep" and not (x.get("state") == "picked" and x.get("pick")):
        raise Refused("clip %s has no picked clip to keep" % key[:8], C.FAIL)
    why = _kept_other(repo, vdir, key) if choice == "keep" else None
    if why:
        raise Refused("clip %s: the picked clip was %s — redo it or keep the fallback" % (key[:8], why), C.FAIL)
    if clips.PICK_RE.match(choice) and (choice not in [c.get("name") for c in x.get("candidates") or []] or
                                        (x.get("closed") is not None and x.get("closed") == x.get("round"))):
        raise Refused("%s is not a candidate of clip %s now" % (choice, key[:8]), C.FAIL)
    if clips.PICK_RE.match(choice) and choice in other:
        raise Refused("%s of clip %s was made with another model revision (%s) — redo it or keep the fallback" % (
            choice, key[:8], (other[choice] or "unknown")[:12]), C.FAIL)
    if choice == "redo" and not _can_build(ctx, providers, {}):
        raise Refused("clip %s cannot be made again on this machine now (s2v clip status: not ready)" % key[:8],
                      C.FAIL)
    if choice == "fallback" and not (x.get("fallback") or x.get("from")):
        raise Refused("clip %s has no fallback or from= picture to keep" % key[:8], C.FAIL)
    label = labels.clip_label(video, choice, x.get("pick"), h)
    _header, lines, _h = question(ins, state, ctx, key, xs, (state.get("clips") or {}).get(key))
    clip_id = x.get("clip_id")
    box = {}

    def check_state(s):
        pass

    def ev_check(ev):
        if ev.get("mode") == "proxy":
            return
        from ..commit.summary import first_missing, missing_text
        miss = first_missing(lines, ev.get("question") or "")
        if miss:
            raise store.Refused("%s: %s" % (LINES_NOT_SHOWN, missing_text(miss, "clip-pick-preview")), C.NO_EVIDENCE)

    def act():
        """The s2v side (its own clips.lock), then what s2v shows now."""
        k8 = key[:8]
        if choice == "keep":
            if not clips.round_over(x):  # a redo's round is open: close it, or build lists it again
                _run(ctx, providers, ["redo", ctx["script"], clip_id, "--key", k8, "--cancel"])
        elif choice == "redo":
            _run(ctx, providers, ["redo", ctx["script"], clip_id, "--key", k8])
        elif choice == "fallback":
            if x.get("pick"):
                _run(ctx, providers, ["unpick", ctx["script"], clip_id, "--key", k8])
            now = clips.by_key(clips.entries(_inspect_locked(ctx, providers))).get(key)
            if now and not clips.round_over(now[0]):
                _run(ctx, providers, ["redo", ctx["script"], clip_id, "--key", k8, "--cancel"])
        else:
            _run(ctx, providers, ["pick", ctx["script"], clip_id, choice, "--key", k8])
        now = clips.by_key(clips.entries(_inspect_locked(ctx, providers))).get(key)
        if not now:
            raise store.Refused("s2v no longer shows clip %s after the change" % k8, C.FAIL)
        return now[0]

    def change(s, ev):
        y = act()
        rec = {"clip_ids": [z.get("clip_id") for z in xs], "round": y.get("round"), "h12": h,
               "answer": evidence.answer_of(ev), "approved_by": ev.get("mode"), "at": schema.now()}
        if choice == "redo":
            rec.update(choice="pending", pick=y.get("pick"), clip_sha256=y.get("clip_sha256"))
        elif choice == "fallback":
            if y.get("state") != "fallback":
                raise store.Refused("s2v does not show the fallback for clip %s" % key[:8], C.FAIL)
            rec.update(choice="fallback", pick=None, clip_sha256=None)
        else:
            want = x.get("pick") if choice == "keep" else choice
            sha = x.get("clip_sha256") if choice == "keep" else \
                [c.get("sha256") for c in x.get("candidates") or [] if c.get("name") == choice][0]
            if y.get("state") != "picked" or y.get("pick") != want or y.get("clip_sha256") != sha:
                raise store.Refused("s2v does not show the clip the person chose for %s (shows %s %s) — show it "
                                    "again" % (key[:8], y.get("pick"), (y.get("clip_sha256") or "")[:12]), C.FAIL)
            rec.update(choice="pick", pick=want, clip_sha256=sha)
        s.setdefault("clips", {})[key] = rec
        box["rec"] = rec

    def events(s, ev):
        return [{"event": "clip-pick", "key": key, "choice": choice, "h12": h, "answer": evidence.answer_of(ev)}]

    with_evidence(repo, vdir, video, argv, "clip-pick", lambda s: label, check_state, change, events,
                  bool(o.get("--proxy")), hooks, ev_check=ev_check)
    r = box.get("rec") or {}
    if r.get("choice") == "fallback":  # the clip is no longer shown: its AI credit goes (credits.py 0.2.9)
        from .credit import prune_now
        try:
            gone, _old = prune_now(vdir, clips.inspect_of(vdir, dict(ctx, lang=lang), providers), hooks)
        except store.Refused as e:
            sys.stdout.write("warning: %s\n" % e)
            gone = []
        for p in gone:
            sys.stdout.write("removed the credit of %s\n" % p)
    sys.stdout.write("clip %s: %s%s\n" % (key[:8], r.get("choice"), " %s" % r.get("pick") if r.get("pick") and
                                         r.get("choice") == "pick" else ""))
    if r.get("choice") == "pending":
        sys.stdout.write("next: clip-status %s (a new round to build)\n" % video)
    return C.OK
