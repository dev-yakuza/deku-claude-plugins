"""Bringing a plugin's new procedure template into a repository's copy without losing the repository's own changes
(1.5.14 U — D2; ops/v1514-u-report.md §1). Pure: no file, no git, no other engine module.

A repository's procedure copy (`.claude/guild/procedures/<name>.yaml`, JSON text) is what `init write` made from the
plugin template of some edition — the copy keeps that template's `version` — and whatever the repository changed
since (a run step a pull request added, an input an evolve proposal added). `merge` is a three-way merge by step id:

  base    the plugin template of the copy's `version` (data/template-history), run steps the settings lack left out
  ours    the copy
  theirs  the plugin template of now, run steps the settings lack left out (`runnable` — init's removal rule)

A value of the copy is replaced or removed only when it is exactly the base's — so a line the repository changed is
never lost. A step (or top-level key) changed on both sides to different values, a step the plugin removed that the
repository changed, a change of the plugin's step order the copy does not share, or a new plugin step with no place
(or running a command a step of the copy already runs) is a conflict: `merge` then gives no result at all, and a
person merges that file. A step the copy does not have stays out, also when the plugin changed it (named in the
changes): the copy may lack it because init left it out for a command the settings did not have then.

`region` / `with_region` are the same rule for a plugin role text copy (`.claude/guild/roles/<role>.md`): only the
part between the persona markers, and only when it is one the plugin shipped.
"""

import copy
import hashlib
import json

MISSING = object()
STEPS = "steps"
VERSION = "version"


def digest(obj):
    """sha256 of the canonical JSON of `obj` (sorted keys, no spaces) — a template edition's identity, whatever the
    file's layout."""
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_digest(text):
    """sha256 of a text with its line ends made `\\n` (a role text region's identity)."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def runnable(template, command_names):
    """A copy of `template` without the `run` steps whose command the repository's settings do not name — what
    `init write` leaves out of a copy (tools/convert_config.adapt_template's removal rule)."""
    doc = copy.deepcopy(template)
    names = set(command_names)
    doc[STEPS] = [s for s in doc.get(STEPS) or [] if not (isinstance(s, dict) and "run" in s and s["run"] not in names)]
    return doc


def _step_map(doc, side, problems):
    out, order = {}, []
    for s in doc.get(STEPS) or []:
        sid = s.get("id") if isinstance(s, dict) else None
        if not isinstance(sid, str) or not sid:
            problems.append(f"{side}: a step without an id")
            continue
        if sid in out:
            problems.append(f"{side}: step {sid!r} twice")
            continue
        out[sid] = s
        order.append(sid)
    return out, order


def _three(b, o, t):
    """(value, change, conflict) of one key / step: MISSING = absent on that side."""
    if o == t:
        return o, None, False
    if o == b:
        return t, ("removed" if t is MISSING else "added" if b is MISSING else "changed"), False
    if t == b:
        return o, None, False
    return o, None, True


def merge(base, ours, theirs):
    """{"result": the merged copy | None, "changes": ["step X: changed" …], "conflicts": [why …]}. `result` is None
    exactly when there is a conflict; otherwise its `version` is theirs and its step order ours, with the plugin's new
    steps put after the step they follow in theirs."""
    problems = []
    if not all(isinstance(d, dict) for d in (base, ours, theirs)):
        return {"result": None, "changes": [], "conflicts": ["a side is not a JSON object"]}
    bm, border = _step_map(base, "the base", problems)
    om, oorder = _step_map(ours, "the copy", problems)
    tm, torder = _step_map(theirs, "the plugin", problems)
    if problems:
        return {"result": None, "changes": [], "conflicts": problems}
    changes, conflicts = [], []

    result = {}
    for k in list(ours) + [k for k in theirs if k not in ours]:
        if k in (STEPS, VERSION):
            result[k] = None                                  # keeps the key order; filled below
            continue
        v, ch, bad = _three(base.get(k, MISSING), ours.get(k, MISSING), theirs.get(k, MISSING))
        if bad:
            conflicts.append(f"`{k}`: changed in the copy and in the plugin")
        elif ch:
            changes.append(f"`{k}`: {ch}")
        if v is not MISSING:
            result[k] = v

    common_b = [i for i in border if i in tm]
    common_t = [i for i in torder if i in bm]
    common_o = [i for i in oorder if i in bm and i in tm]
    if common_b != common_t and common_o != [i for i in common_t if i in om]:
        conflicts.append("the plugin changed the order of steps " + ", ".join(
            i for i, j in zip(common_b, common_t) if i != j))

    steps = []
    for sid in oorder:
        v, ch, bad = _three(bm.get(sid, MISSING), om[sid], tm.get(sid, MISSING))
        if bad:
            conflicts.append(f"step {sid}: " + ("changed in the copy, removed by the plugin" if sid not in tm else
                                                "added in the copy and in the plugin, different" if sid not in bm else
                                                "changed in the copy and in the plugin"))
        elif ch:
            changes.append(f"step {sid}: {ch}")
        if v is not MISSING:
            steps.append((sid, v))
    for sid in torder:
        if sid in om:
            continue
        if sid in bm:                                         # not in the copy: it stays out
            if tm[sid] != bm[sid]:                            # (the copy's side is kept — nothing of it is lost)
                changes.append(f"step {sid}: not in the copy, changed by the plugin — left out (add it by hand if "
                               "wanted)")
            continue
        ids = [i for i, _ in steps]
        runs = [i for i, v in steps if i not in tm and isinstance(v, dict) and "run" in tm[sid]
                and v.get("run") == tm[sid]["run"]]                  # the copy's own step runs it already
        if runs:
            conflicts.append(f"step {sid}: added by the plugin, runs `{tm[sid]['run']}` as the copy's step "
                             f"{runs[0]} already does")
            continue
        at = torder.index(sid)
        before = next((i for i in reversed(torder[:at]) if i in ids), None)
        after = next((i for i in torder[at + 1:] if i in ids), None)
        pos = ids.index(before) + 1 if before is not None else ids.index(after) if after is not None else None
        if pos is None or (before is not None and after is not None and ids.index(after) < pos):
            conflicts.append(f"step {sid}: added by the plugin, no place for it in the copy's order")
            continue
        steps.insert(pos, (sid, copy.deepcopy(tm[sid])))
        changes.append(f"step {sid}: added")
    if conflicts:
        return {"result": None, "changes": changes, "conflicts": conflicts}
    result[STEPS] = [v for _, v in steps]
    result[VERSION] = theirs.get(VERSION)
    if ours.get(VERSION) != theirs.get(VERSION):
        changes.append(f"`version`: {ours.get(VERSION)} → {theirs.get(VERSION)}")
    return {"result": result, "changes": changes, "conflicts": []}


def region(text, start, end):
    """(before, the region from the `start` marker line through the `end` marker line, after) of a role text, or
    None when the markers are not there exactly once each, in that order."""
    if text.count(start) != 1 or text.count(end) != 1:
        return None
    i, j = text.index(start), text.index(end)
    if j < i:
        return None
    i = text.rfind("\n", 0, i) + 1                            # the marker's line
    j = text.find("\n", j)
    j = len(text) if j < 0 else j + 1
    return text[:i], text[i:j], text[j:]


def with_region(text, plugin_text, start, end):
    """`text` with its marker region replaced by `plugin_text`'s, in the line ends of `text`'s region — None when
    either has no well-formed region."""
    mine, theirs = region(text, start, end), region(plugin_text, start, end)
    if mine is None or theirs is None:
        return None
    body = theirs[1].replace("\r\n", "\n")
    if "\r\n" in mine[1]:
        body = body.replace("\n", "\r\n")
    return mine[0] + body + mine[2]
