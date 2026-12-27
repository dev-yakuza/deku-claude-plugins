"""`state.py credit-preview <video> <path>` and `state.py credit <video> <path> --expect <h12>` (m1-plan §9).

credit-preview (no evidence): the draft entry of <path> normalized — its eight `key=value` lines and the label
`출처 <video> <h12>` (and "이전 승인 <v>" when another video approved the same entry: it is asked again anyway).
credit: the person's answer to that question (the guard's evidence) — and the question text must show all eight lines
exactly (else `fields-not-shown`, exit 6) — then the entry goes into CREDITS.yaml and its hash into the state
(`credits.<path>`). The draft must still give the same h12 (else 1: preview and ask again).

0.2.9: a generated clip (`clips/<16 hex>.mp4`) is credited the same way, but its entry is Studio's (credits.ai_item:
the pick record, s2v's lock and inspect — the draft is not read), and only with the repository's consent.
`state.py credit-prune <video>` (no evidence) removes the entries of clips no longer shown (clips.prune_targets) from
CREDITS.yaml and the state in one write."""

import os
import sys

from .. import credits, writes
from ..commit.summary import first_missing, missing_text
from ..source import assets as assets_mod
from . import commands as C, evidence, labels, schema, store

FIELDS_NOT_SHOWN = "fields-not-shown"


def _ai_entry(repo, vdir, path, clip_ctx):
    """A generated clip's entry, built from the pick record, s2v's lock and inspect (never the draft)."""
    from .. import clips
    if clip_ctx is None:
        raise store.Refused("%s is a generated clip: its credit is Studio's (state.py credit-preview)" % path, C.USAGE)
    ctx, providers = clip_ctx
    lock = clips.lock_from_file(ctx.get("s2v_path"))  # machine.json's s2v, its videogen.lock.json (D6)
    cfg = clips.read_config(repo)
    st, why = clips.consent_state(cfg, lock)
    if st != "ok":
        raise store.Refused("AI video clips are off: %s" % why, C.REFUSED)
    key = credits.ai_key(path)
    made = clips.picked_model(vdir, key)  # D14: the clip's model revision is this lock's, or no credit (fail closed)
    if made is None or made != lock.get("model_revision"):
        raise store.Refused("%s was made with %s, this machine's s2v pins %s — redo the clip or keep the fallback "
                            "(board's clip step)" % (path, "an unknown model revision" if made is None else
                                                     "model revision %s" % made[:12],
                                                     str(lock.get("model_revision"))[:12]), C.FAIL)
    ins = providers.inspect(ctx)
    xs = clips.by_key(clips.entries(ins)).get(key)
    if not xs or xs[0].get("state") != "picked":
        raise store.Refused("%s is not a clip s2v shows picked now" % path, C.FAIL)
    state = store.read_state(vdir)
    rec = (state.get("clips") or {}).get(key) if isinstance(state.get("clips"), dict) else None
    item = credits.ai_item(path, ctx.get("lang") or state.get("source_lang"), lock, xs[0], ins.get("s2v_version"),
                           (clips.consent_record(cfg) or {}).get("at"))
    try:
        return credits.normalize(item, os.path.join(vdir, path), None, clip=rec)
    except credits.CreditError as e:
        raise store.Refused(str(e), C.FAIL)


def _entry(repo, vdir, path, clip_ctx=None):
    if credits.ai_key(path):
        return _ai_entry(repo, vdir, path, clip_ctx)
    draft, why = credits.read(os.path.join(vdir, credits.DRAFT))
    if why:
        raise store.Refused(why, C.FAIL)
    item = draft.get(path)
    if item is None:
        raise store.Refused("%s has no entry for %s" % (credits.DRAFT, path), C.FAIL)
    from .. import look
    from ..capture import shots
    bl = look.brand_logo(repo, vdir)
    asset = credits.assets_by_src(assets_mod.read(vdir), bl).get(path)
    if asset is None and look.logo_reason(bl, path):  # the brand logo, not usable: say why (0.0.26)
        raise store.Refused("%s: %s" % (path, look.logo_reason(bl, path)), C.FAIL)
    cap = shots.for_repo(repo, vdir, store.read_state(vdir)).get(path) if asset is None else None
    if cap is not None:  # a board capture: its floor judged now, its source and time from its record
        if cap["status"] != "ok":
            raise store.Refused("%s: the board capture %s is not usable (%s) — run capture.py shot again"
                                % (path, cap["capture"], cap["reason"]), C.FAIL)
        asset = cap
    try:
        e = credits.normalize(item, os.path.normpath(os.path.join(vdir, path)), asset)
    except credits.CreditError as e:
        raise store.Refused(str(e), C.FAIL)
    if cap is not None:
        for k, v in sorted(shots.credit_fields(cap).items()):
            if k in item and item[k] != v:
                raise store.Refused("%s: %s is the capture's own (%s) — copy it exactly or leave it out of the draft"
                                    % (path, k, v), C.FAIL)
            e[k] = v
        if e["sha256"] != cap["sha256"]:
            raise store.Refused("%s is not the picture capture.py recorded — run capture.py shot again" % path, C.FAIL)
    return e


def entry_lines(e):
    """The `key=value` lines the question shows: the eight fields, then a capture's source and captured_at."""
    from ..capture import shots
    from .hashes import canonical
    return credits.lines(e) + ["%s=%s" % (k, canonical(e[k]).decode("utf-8")) for k in shots.CREDIT_KEYS if k in e]


def _others(repo, root, video, hashv):
    out = []
    for base in (os.path.join(repo, root, "videos"), os.path.join(repo, root, "local", "videos")):
        if not os.path.isdir(base):
            continue
        for v in sorted(os.listdir(base)):
            if v == video:
                continue
            try:
                st = store.read_state(os.path.join(base, v))
            except schema.SchemaError:
                continue
            if any(isinstance(r, dict) and r.get("hash") == hashv for r in (st.get("credits") or {}).values()):
                out.append(v)
    return out


def preview(repo, root, vdir, state, o, clip_ctx=None):
    if len(o["_"]) != 2:
        raise store.Refused("credit-preview <video> <path> (the image's script_src)", C.USAGE)
    e = _entry(repo, vdir, o["_"][1], clip_ctx)
    h = credits.h12(e)
    for line in entry_lines(e):
        sys.stdout.write("%s\n" % line)
    for v in _others(repo, root, state["video"], credits.entry_hash(e)):
        sys.stdout.write("이전 승인 %s (ask again: every video records its own)\n" % v)
    u = credits.unsupported(e, "ok" if credits.ai_key(o["_"][1]) else None)  # a clip's: consent checked above
    if u:
        sys.stdout.write("warning: %s — check_assets will refuse it\n" % u)
    sys.stdout.write("label 출처 %s %s\n" % (state["video"], h))
    from .gates import proxy_line
    import shlex
    pl = proxy_line(repo, "credit %s %s --expect %s" % (state["video"], shlex.quote(o["_"][1]), h))
    for line in labels.question_block("[%s] 출처 — %s · hash %s" % (state["video"], o["_"][1], h), entry_lines(e)):
        sys.stdout.write("%s\n" % line)  # the block to paste unchanged (pilot-1 P4)
    if pl:
        sys.stdout.write(pl + "\n")
    return C.OK


def credit(repo, vdir, state, o, hooks, argv, with_evidence, clip_ctx=None):
    if len(o["_"]) != 2 or not o.get("--expect"):
        raise store.Refused("credit <video> <path> --expect <h12>", C.USAGE)
    path, expect = o["_"][1], o["--expect"]
    e = _entry(repo, vdir, path, clip_ctx)
    hv = credits.entry_hash(e)
    if hv[:12] != expect:
        raise store.Refused("the entry of %s is not the one shown (its h12 is now %s): run credit-preview and ask "
                            "again" % (path, hv[:12]), C.FAIL)

    box = {}

    def check_state(s):  # before the evidence is consumed: a broken CREDITS.yaml refuses here, not after
        cur, why = credits.read(os.path.join(vdir, credits.FILE))
        if why:
            raise store.Refused(why, C.FAIL)
        box["cur"] = cur

    def ev_check(ev):
        if ev.get("mode") == "proxy":
            return  # the proxy mode asks no one (as at the gates); the video commit waits for a person's credit (J131)
        miss = first_missing(entry_lines(e), ev.get("question") or "")
        if miss:
            raise store.Refused("%s: %s" % (FIELDS_NOT_SHOWN, missing_text(miss, "credit-preview")), C.NO_EVIDENCE)

    def events(s, ev):
        return [{"event": "credit", "path": path, "hash": hv, "answer": evidence.answer_of(ev)}]

    def change(s, ev):
        s.setdefault("credits", {})[path] = {"hash": hv, "answer": evidence.answer_of(ev),
                                             "approved_by": ev.get("mode"), "at": schema.now()}
        cur = dict(box["cur"])
        cur[path] = e
        writes.check(credits.FILE)
        p = os.path.join(vdir, credits.FILE)
        tmp = "%s.tmp.%d" % (p, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(credits.dumps(cur))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)

    with_evidence(repo, vdir, state["video"], argv, "credit", lambda s: "출처 %s %s" % (s["video"], expect),
                  check_state, change, events, bool(o.get("--proxy")), hooks, ev_check=ev_check)
    sys.stdout.write("credited %s (%s)\n" % (path, expect))
    return C.OK


# ---------- credit-prune (0.2.9) ----------

def prune_now(vdir, ins_of, hooks=None):
    """Remove, in one write under the video's lock, the CREDITS entries of generated clips no active language shows
    picked any more, with their state records, and the pick records of keys no language shows at all (a prompt edit
    changed the key). What is shown is the union over every active language's inspect and outputs (`ins_of`: lang →
    inspect); refused (exit 3) when a language's inspect cannot tell. Returns (paths, keys) removed."""
    from .. import clips
    try:
        picked, present = clips.view(store.read_state(vdir), ins_of)
    except clips.ViewUnknown as e:
        raise store.Refused("credit-prune: cannot tell which clips the languages show (%s) — nothing removed; "
                            "update s2v to 0.18.0 or later" % e, C.REFUSED)
    cur0, why = credits.read(os.path.join(vdir, credits.FILE))
    if why:
        raise store.Refused(why, C.FAIL)
    if not clips.prune_targets(cur0 or {}, picked) and not clips.stale_records(store.read_state(vdir), present):
        return [], []  # nothing to remove: no write
    box = {}

    def check(s):
        cur, why = credits.read(os.path.join(vdir, credits.FILE))
        if why:
            raise store.Refused(why, C.FAIL)
        box["cur"] = cur or {}
        box["gone"] = clips.prune_targets(box["cur"], picked)
        box["old"] = clips.stale_records(s, present)

    def events(s):
        if not box.get("gone") and not box.get("old"):
            return []
        return [{"event": "credit-prune", "paths": box["gone"], "clip_records": box["old"]}]

    def change(s):
        for k in box["old"]:
            (s.get("clips") or {}).pop(k, None)
        gone = box["gone"]
        if not gone:
            return
        for p in gone:
            (s.get("credits") or {}).pop(p, None)
        cur = {k: v for k, v in box["cur"].items() if k not in gone}
        writes.check(credits.FILE)
        p = os.path.join(vdir, credits.FILE)
        tmp = "%s.tmp.%d" % (p, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(credits.dumps(cur))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)

    store.write(vdir, events, change, hooks=hooks, check=check)
    return box.get("gone") or [], box.get("old") or []


def prune(vdir, state, lang, ctx, o, providers, hooks):
    if len(o["_"]) != 1:
        raise store.Refused("credit-prune <video>", C.USAGE)
    from .. import clips
    gone, old = prune_now(vdir, clips.inspect_of(vdir, dict(ctx, lang=lang), providers), hooks)
    for p in gone:
        sys.stdout.write("removed %s\n" % p)
    for k in old:
        sys.stdout.write("removed the pick record of clip %s (no longer in the script)\n" % k[:8])
    if not gone and not old:
        sys.stdout.write("nothing to remove\n")
    return C.OK
