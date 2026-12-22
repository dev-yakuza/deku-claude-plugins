"""watch — repeated problems of the engine found in records that already exist, with no model (1.4.0 G1,
design/guild/24-redesign/v140/g1-goal-watch-design.md §3; decision of 12-01: watch = the engine's own improvement).

An occurrence is one thing a record shows — an incident's occurrence, a classified stop, a step's many attempts, an
Issue's cost, a person's fix of the engine's result, a follow-up fix after a merge, a knowledge item that keeps
coming back, an engine proposal. Occurrences of the same kind at the same place make one finding:

    signature = sha256(kind, where[, repository])[:12]      finding id = w:<signature>

`where` is the normalized place (a step id, a stop code @ step, an incident's own signature `code @ where`) — the
incidents' rule; a kind data/watch/classes.json marks `per_repo` keeps the repository in the signature (the same
environment problem in two repositories is two problems), every other kind is one finding across repositories.

The class of a finding (classes.json `kinds`): guild — a Guild defect; repo-env — the repository's environment;
human-judgment — a person's rightful decision (counted, never raised); unknown — an engine-stop with unclassified
stops in it.

A finding is raised (§3.1) when all hold: its kind may be raised; at least `min_count` occurrences count — after the
last fix of its signature (data/fixed-defects.json): an occurrence counts when its engine had every fix of the
signature (an incident occurrence's `fixes`), or its engine version is not older than every fix's `fixed_in.version`;
with no fix entry every occurrence counts; and no handling of it is open (an experiment, an issue).

Pure: the scan (W2) gives the occurrences and the ledger, this module only decides.
"""

import datetime
import hashlib
import json
import os
import re

FORMAT = 1
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLASSES_FILE = os.path.join(ENGINE_DIR, "data", "watch", "classes.json")
ID_RE = re.compile(r"^w:[0-9a-f]{12}$")
WATCHING, RAISED, HANDLED, COUNT_ONLY = "watching", "raised", "handled", "count-only"
STATUSES = (WATCHING, RAISED, HANDLED, COUNT_ONLY)
CLASSES = ("guild", "repo-env", "human-judgment", "unknown")
EVIDENCE_MAX = 50                    # the first and the last 49 evidence ids of a finding; `count` stays exact
OPEN_HANDLING = ("open",)
_TABLE = []


class WatchError(Exception):
    """The watch table cannot be read, or a watch command cannot run."""


def load_table(path=CLASSES_FILE):
    if path == CLASSES_FILE and _TABLE:
        return _TABLE[0]
    try:
        with open(path, encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError) as e:
        raise WatchError(f"{path}: {e}") from None
    if not isinstance(t, dict) or t.get("format") != FORMAT or not isinstance(t.get("kinds"), dict) \
            or not isinstance(t.get("stop_kinds"), dict) or not isinstance(t.get("thresholds"), dict):
        raise WatchError(f"{path}: not a watch table (format {FORMAT}, kinds, stop_kinds, thresholds)")
    for k, row in t["kinds"].items():
        if row.get("class") not in CLASSES:
            raise WatchError(f"{path}: kind {k}: class {row.get('class')!r} not one of {', '.join(CLASSES)}")
    for c, k in t["stop_kinds"].items():
        if k is not None and k not in t["kinds"]:
            raise WatchError(f"{path}: stop class {c}: unknown kind {k!r}")
    if path == CLASSES_FILE:
        _TABLE.append(t)
    return t


def normalize_where(where):
    """A place as a signature holds it: single spaces, no blank at either end."""
    return " ".join(str(where or "-").split())


def signature(kind, where, repo=None, table=None):
    """sha12 of the kind, the place and — for a `per_repo` kind — the repository (case folded)."""
    table = table or load_table()
    per_repo = bool((table["kinds"].get(kind) or {}).get("per_repo"))
    parts = [kind, normalize_where(where)] + ([str(repo or "").lower()] if per_repo else [])
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def finding_id(sig):
    return "w:" + sig


def stop_kind(stop_class, table=None):
    """The finding kind of a stop's metrics class, or None (a gate, an old record, a class the table lacks)."""
    return (table or load_table())["stop_kinds"].get(stop_class)


def class_of(kind, stop_classes=(), table=None):
    """The finding's class; an engine-stop with an unclassified stop in it is `unknown`."""
    table = table or load_table()
    cls = table["kinds"][kind]["class"]
    if kind == "engine-stop" and set(stop_classes) & set(table.get("unknown_stop_classes") or ()):
        return "unknown"
    return cls


def version_key(v):
    """A plugin version for comparing: (major, minor, patch, release?, pre-release parts) — 1.0.0-exp.3 < 1.0.0."""
    m = re.match(r"\A(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?", v or "") if isinstance(v, str) else None
    if not m:
        return None
    pre = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in (m.group(4) or "").split(".") if p)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre)


def fixes_of(sig_text, fixed):
    """The fixed-defects entries of an incident-style signature (`code @ where`), silent ones out."""
    return [e for e in fixed or () if e.get("signature") == sig_text and e.get("kind") != "silent"]


def after_fixes(occ, fixes):
    """Does an occurrence count — its engine had every fix (its `fixes` ids), or is not older than each fix's
    version? With no fix every occurrence counts; an occurrence that says neither does not."""
    if not fixes:
        return True
    ids = {e["id"] for e in fixes}
    if isinstance(occ.get("fixes"), list):
        return ids <= set(occ["fixes"])
    have = version_key(occ.get("version"))
    if have is None:
        return False
    for e in fixes:
        need = version_key((e.get("fixed_in") or {}).get("version"))
        if need is None or have < need:
            return False
    return True


def group(occurrences, fixed=(), table=None):
    """{id: finding draft} of occurrences [{kind, where, repo, at, evidence, stop_class?, fixes?, version?,
    fix_sig?}] — the ledger-free part of a finding: kind, class, where, repos, first, last, count, counted (after
    the fixes), evidence ids (the first and the last 49), fixes (the fix ids of its signature); `_all` / `_counted`
    hold every evidence id and the counted ones for the ledger merge (public() takes them out)."""
    table = table or load_table()
    out = {}
    for o in sorted(occurrences, key=lambda o: (o.get("at") or "", str(o.get("evidence")))):
        kind = o["kind"]
        if kind not in table["kinds"]:
            continue
        sig = signature(kind, o.get("where"), o.get("repo"), table)
        fid = finding_id(sig)
        fixes = fixes_of(o.get("fix_sig") or o.get("where"), fixed)
        f = out.get(fid)
        if f is None:
            f = out[fid] = {"id": fid, "kind": kind, "where": normalize_where(o.get("where")), "repos": [],
                            "first": o.get("at"), "last": o.get("at"), "count": 0, "counted": 0, "evidence": [],
                            "stop_classes": [], "fixes": sorted(e["id"] for e in fixes), "_all": [], "_counted": []}
        f["count"] += 1
        if after_fixes(o, fixes):
            f["counted"] += 1
            if o.get("evidence"):
                f["_counted"].append(o["evidence"])
        if o.get("repo") and o["repo"] not in f["repos"]:
            f["repos"].append(o["repo"])
        at = o.get("at")
        if at:
            f["first"] = min(f["first"] or at, at)
            f["last"] = max(f["last"] or at, at)
        if o.get("evidence") and o["evidence"] not in f["evidence"]:
            f["evidence"].append(o["evidence"])
            f["_all"].append(o["evidence"])
        if o.get("stop_class") and o["stop_class"] not in f["stop_classes"]:
            f["stop_classes"].append(o["stop_class"])
    for f in out.values():
        f["class"] = class_of(f["kind"], f["stop_classes"], table)
        f["repos"].sort()
        f["stop_classes"].sort()
        if len(f["evidence"]) > EVIDENCE_MAX:
            f["evidence"] = f["evidence"][:1] + f["evidence"][-(EVIDENCE_MAX - 1):]
    return out


def public(f):
    """A finding without the scan's working keys (`_all` — every evidence id, `_counted` — the counted ones)."""
    return {k: v for k, v in f.items() if not k.startswith("_")}


def open_handling(handling):
    """The handlings of a finding still open ({kind, ref, state})."""
    return [h for h in handling or () if h.get("state") in OPEN_HANDLING]


def status_of(f, handling=(), table=None):
    """(status, why) of a finding draft and its handlings (§3.1)."""
    table = table or load_table()
    row, th = table["kinds"][f["kind"]], table["thresholds"]
    if not row.get("raise"):
        return COUNT_ONLY, "사람 판단 — 셈만"
    if open_handling(handling):
        return HANDLED, "열린 처리 " + ", ".join(f"{h['kind']} {h['ref']}" for h in open_handling(handling))
    if f["counted"] < th["min_count"]:
        if f["count"] >= th["min_count"]:
            return WATCHING, f"고친 판({', '.join(f['fixes'])}) 뒤 {f['counted']}회 — {th['min_count']}회 미만"
        return WATCHING, f"{f['count']}회 — {th['min_count']}회 미만"
    return RAISED, f"{f['counted']}회" + (f" (고친 판 {', '.join(f['fixes'])} 뒤)" if f["fixes"] else "")


def retry_occurrences(issues, table=None):
    """retry-spike occurrences: [{repo, issue, step, attempts, at}] → one occurrence per (Issue, step) at the
    threshold or above, when the step reaches it in `retry_issues` Issues or more (else none for that step)."""
    th = (table or load_table())["thresholds"]
    hits = [i for i in issues if (i.get("attempts") or 0) >= th["retry_attempts"]]
    by_step = {}
    for i in hits:
        by_step.setdefault(i["step"], set()).add((i["repo"], i["issue"]))
    return [{"kind": "retry-spike", "where": i["step"], "repo": i["repo"], "at": i.get("at"),
             "evidence": f"issue:{i['repo']}#{i['issue']}:{i['step']}:{i['attempts']}", "version": i.get("version")}
            for i in hits if len(by_step[i["step"]]) >= th["retry_issues"]]


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return None if not n else (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


def cost_occurrences(issues, table=None):
    """cost-spike occurrences: [{repo, issue, cost, day, at, template?}] → an Issue whose cost is `cost_ratio` times
    the median of its repository's Issues of the `cost_window_days` before it (at least `cost_min_issues` of them).
    `day` is the Issue's day (YYYY-MM-DD); the place is its template (one finding across repositories)."""
    th = (table or load_table())["thresholds"]
    out = []
    for i in issues:
        if not isinstance(i.get("cost"), (int, float)) or not i.get("day"):
            continue
        d = datetime.date.fromisoformat(i["day"])
        lo = (d - datetime.timedelta(days=th["cost_window_days"])).isoformat()
        window = [j["cost"] for j in issues if j is not i and j["repo"] == i["repo"]
                  and isinstance(j.get("cost"), (int, float)) and j.get("day") and lo <= j["day"] <= i["day"]]
        if len(window) < th["cost_min_issues"]:
            continue
        med = _median(window)
        if med and i["cost"] >= th["cost_ratio"] * med:
            out.append({"kind": "cost-spike", "where": i.get("template") or "-", "repo": i["repo"],
                        "at": i.get("at"), "version": i.get("version"),
                        "evidence": f"issue:{i['repo']}#{i['issue']}:cost:{round(i['cost'], 2)}/{round(med, 2)}"})
    return out


# --- W6: the caps of watch file-issue (data/watch/issues.json) — pure --------------------------------------------------

ISSUES_FILE = os.path.join(ENGINE_DIR, "data", "watch", "issues.json")
ISSUE_CAPS = ("open_max", "week_max", "closed_days")
_ISSUES = []


def load_issue_caps(path=ISSUES_FILE):
    """{open_max, week_max, closed_days} of the watch issue table (1.5.6 E14 — the numbers were watchrun constants);
    WatchError when it is not that table (each a whole number, open_max and week_max at least 1)."""
    if path == ISSUES_FILE and _ISSUES:
        return _ISSUES[0]
    try:
        with open(path, encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError) as e:
        raise WatchError(f"{path}: {e}") from None
    ok = isinstance(t, dict) and t.get("format") == FORMAT and all(
        isinstance(t.get(k), int) and not isinstance(t.get(k), bool) and t[k] >= (0 if k == "closed_days" else 1)
        for k in ISSUE_CAPS)
    if not ok:
        raise WatchError(f"{path}: not a watch issue table (format {FORMAT}, {', '.join(ISSUE_CAPS)}: whole numbers)")
    caps = {k: t[k] for k in ISSUE_CAPS}
    if path == ISSUES_FILE:
        _ISSUES.append(caps)
    return caps


# --- W5: levels per kind (data/watch/levels.json) — pure ----------------------------------------------------------

LEVELS_FILE = os.path.join(ENGINE_DIR, "data", "watch", "levels.json")
FAILED_VERDICTS = ("discarded", "inconclusive")
_LEVELS = []


def load_levels(path=LEVELS_FILE):
    if path == LEVELS_FILE and _LEVELS:
        return _LEVELS[0]
    try:
        with open(path, encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError) as e:
        raise WatchError(f"{path}: {e}") from None
    names = [l.get("level") for l in t.get("levels") or ()] if isinstance(t, dict) else []
    if not isinstance(t, dict) or t.get("format") != FORMAT or names[:3] != ["L0", "L1", "L2"] \
            or not isinstance(t.get("stop"), dict):
        raise WatchError(f"{path}: not a watch levels table (format {FORMAT}, levels L0 L1 L2 …, stop)")
    if path == LEVELS_FILE:
        _LEVELS.append(t)
    return t


def kind_stats(findings, proposals=()):
    """{kind: {marks, agree, disagree, precision, proposals, moved, moved_ratio}} — a finding's last mark counts;
    `proposals` = the finding ids that have an L1 proposal file; moved = those with an experiment handling."""
    out = {}
    props = set(proposals)
    for f in findings:
        s = out.setdefault(f["kind"], {"marks": 0, "agree": 0, "disagree": 0, "proposals": 0, "moved": 0})
        marks = [m for m in f.get("marks") or () if m.get("as") in ("agree", "disagree")]
        if marks:
            s["marks"] += 1
            s[marks[-1]["as"]] += 1
        if f["id"] in props:
            s["proposals"] += 1
            if any(h.get("kind") == "experiment" for h in f.get("handling") or ()):
                s["moved"] += 1
    for s in out.values():
        s["precision"] = round(s["agree"] / (s["agree"] + s["disagree"]), 3) if s["agree"] + s["disagree"] else None
        s["moved_ratio"] = round(s["moved"] / s["proposals"], 3) if s["proposals"] else None
    return out


def level_of(stats, levels=None):
    """(level, why) of a kind from its stats (§3.3): L2 needs L1's condition too; below the down line it is L0."""
    levels = levels or load_levels()
    l1, l2 = levels["levels"][1], levels["levels"][2]
    p, m = stats.get("precision"), stats.get("marks", 0)
    if p is None or m < l1["up"]["marks_min"] or p < l1["up"]["precision_min"]:
        why = (f"정밀도 {p if p is not None else '—'} · 판정 {m} — L1 은 정밀도 ≥{l1['up']['precision_min']} 그리고 "
               f"판정 ≥{l1['up']['marks_min']}")
        if p is not None and p < l1["down"]["precision_below"]:
            why += f" (정밀도 <{l1['down']['precision_below']}: L0)"
        return "L0", why
    n, r = stats.get("proposals", 0), stats.get("moved_ratio")
    if n >= l2["up"]["proposals_min"] and r is not None and r >= l2["up"]["moved_ratio_min"]:
        return "L2", f"제안서 {n} 중 실험으로 옮긴 비율 {r}"
    return "L1", (f"정밀도 {p} · 판정 {m}; L2 는 제안서 ≥{l2['up']['proposals_min']} 그리고 실험 비율 "
                  f"≥{l2['up']['moved_ratio_min']} (지금 {n}, {r if r is not None else '—'})")


def stopped(f, levels=None):
    """Why a finding goes no further (§3.3, §5), or None: experiments discarded / inconclusive `failed_experiments`
    times; `disagree_freeze` disagree marks (it stays at L0)."""
    st = (levels or load_levels())["stop"]
    failed = [h for h in f.get("handling") or () if h.get("kind") == "experiment" and h.get("state") in FAILED_VERDICTS]
    if len(failed) >= st["failed_experiments"]:
        return "stop", f"같은 서명 실험 {len(failed)}회 실패 ({', '.join(h['ref'] for h in failed)}) — 중단"
    dis = sum(1 for m in f.get("marks") or () if m.get("as") == "disagree")
    if dis >= st["disagree_freeze"]:
        return "freeze", f"disagree {dis}회 — 이 서명은 L0 고정"
    return None
