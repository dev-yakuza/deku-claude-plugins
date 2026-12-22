"""`engine.py watch …` — the watch commands over the engine home (1.4.0 G1, design/guild/24-redesign/v140/
g1-goal-watch-design.md §3.1–§3.2). The decisions are watch.py's; this module reads the records and keeps the ledger.

    engine.py watch scan [--json OUT|-]      every input read once, the findings brought up to date; the new raised ones
    engine.py watch wait [--interval 60] [--timeout-min 720]
                                             scan when the records change; exit 0 on a new raised finding, 3 time
                                             up / another wait (W3)
    engine.py watch list [--all] [--json]    the findings (raised and handled by default)
    engine.py watch show ID [--json]         one finding with its evidence, handlings and marks
    engine.py watch mark ID --as agree|disagree|missed [--kind K] [--note TEXT]
                                             the coordinator's shadow judgment of a finding (W4)
    engine.py watch report [--json]          precision and recall per kind from the marks (W4)
    engine.py watch next ID [--json]         the allowed next step of a finding by its kind's level (W5; runs nothing)
    engine.py watch file-issue ID [--json]   a raised repo-env finding → one guild:watch issue in its repository
                                             (W6; features.watch-issues on its default line — the only GitHub write)

What it reads (all of it records that already exist; no model, no GitHub, nothing in a repository is written —
file-issue alone writes, one issue or comment in the finding's repository):

    | input                       | how                                                       | finding kind          |
    | incidents                   | <engine home>/incidents/*/incident.json — every occurrence  | engine-defect ·       |
    |                             |   with its engine's fix ids                               |   engine-suspect      |
    | stops                       | measure.scan of the records (+ the digest lines of an Issue | engine-stop ·         |
    |                             |   whose folder is gone) → measure.classify; a stop that is   |   rule-friction ·     |
    |                             |   an incident occurrence is counted there only             |   repo-env · human-   |
    |                             |                                                           |   judgment            |
    | attempts and cost           | state.json steps' latest_attempt (digest steps' attempts),  | retry-spike ·         |
    |                             |   the Issue's cost                                        |   cost-spike          |
    | a person's rerun            | evolve signals' records source (pr-review-rerun /           | human-fix             |
    |                             |   comment-rerun)                                          |                       |
    | after the merge             | evolve signals' aftermath — the repository's features.      | post-merge-fix        |
    |                             |   evolve-aftermath on its default line, its folder known    |                       |
    | knowledge                   | evolve signals' knowledge-repeat — features.knowledge on    | knowledge-lag         |
    | the engine proposals box    | <engine home>/proposals/<o>/<r>/*.md `## <id>` sections    | engine-proposal       |

Design difference (reported): the design reads the attempts and the cost through the feed snapshot; this reads the
same records directly (measure.scan, state.json, the digest) — one pass, no text at all. A person's review fix
(review-fix) needs GitHub: watch reads none, so human-fix holds the reruns only.

The repositories: <engine home>/watch/config.json {"repos": [{"repo", "dir"}]} (12-01: the list lives in the engine
home, never in a project); without it every repository of the records, with no folder — a source that needs one is
`없음(폴더 모름)`.

The ledger <engine home>/watch/findings.jsonl is append only: a `finding` line when a finding is new or changed (the
last one of an id is its state; a scan never lowers a count — pruned records do not take an occurrence back), `mark`
and `handle` lines (W4, W5). Evidence ids name repositories, Issues, times and incident slugs — never a session's
text or a path of this machine.
"""

import datetime
import json
import os
import re
import time

from . import dashboard, evolvesig, experiments as experimentsmod, feed as feedmod, fsafe, github, \
    incidents as incidentsmod, lifecycle, measure, outbound, paths as pathsmod, schema, store, watch as W

FORMAT = 1
WATCH_DIR = "watch"
FINDINGS, CONFIG, LOCK = "findings.jsonl", "config.json", "lock"
LEDGER_MAX_BYTES = 64 * 1024 * 1024
PROPOSAL_MAX_BYTES = 1024 * 1024
FOLDER_UNKNOWN = "없음(폴더 모름)"
READ, MISSING, FAILED, SKIPPED = evolvesig.READ, evolvesig.MISSING, evolvesig.FAILED, evolvesig.SKIPPED
PROPOSAL_HEAD = re.compile(r"^##\s+([a-z0-9][a-z0-9-]*)\s*$")
EXIT_OK, EXIT_NOT_FOUND, EXIT_REFUSED = 0, 1, 4
EXIT_WAIT_ENDED = 3                  # watch wait: the time is up, or another wait holds <watch>/lock
WAIT_INTERVAL_S, WAIT_TIMEOUT_MIN = 60, 720


def watch_dir(environ=None):
    return os.path.join(pathsmod.engine_home(environ), WATCH_DIR)


def _now(now=None):
    t = datetime.datetime.now(datetime.timezone.utc) if now is None else \
        datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the ledger --------------------------------------------------------------------------------------------------

def read_ledger(environ=None):
    """(lines, broken) of findings.jsonl, oldest first."""
    path = os.path.join(watch_dir(environ), FINDINGS)
    try:
        data = fsafe.read_bytes(path, root=pathsmod.engine_home(environ), max_bytes=LEDGER_MAX_BYTES)
    except FileNotFoundError:
        return [], 0
    out, broken = [], 0
    for raw in data.decode("utf-8", errors="replace").split("\n"):
        if not raw.strip():
            continue
        try:
            o = json.loads(raw)
        except ValueError:
            broken += 1
            continue
        if isinstance(o, dict) and o.get("event") in ("finding", "mark", "handle"):
            out.append(o)
        else:
            broken += 1
    return out, broken


def state(lines):
    """{id: finding} — the last `finding` line of each id, its handlings (the last line per kind + ref) and marks."""
    out = {}
    for l in lines:
        if l["event"] == "finding" and isinstance(l.get("finding"), dict) and W.ID_RE.match(str(l["finding"].get("id"))):
            f = dict(l["finding"])
            prior = out.get(f["id"]) or {}
            f["handling"], f["marks"] = prior.get("handling", []), prior.get("marks", [])
            if prior.get("raised_at") and not f.get("raised_at"):
                f["raised_at"] = prior["raised_at"]
            out[f["id"]] = f
        elif l["event"] == "mark" and l.get("id") in out:
            out[l["id"]]["marks"].append({k: l[k] for k in ("as", "at", "note") if l.get(k) is not None})
        elif l["event"] == "handle" and l.get("id") in out and isinstance(l.get("handling"), dict):
            h = l["handling"]
            hs = [x for x in out[l["id"]]["handling"] if (x["kind"], x["ref"]) != (h.get("kind"), h.get("ref"))]
            out[l["id"]]["handling"] = hs + [h]
    return out


def append(environ, line):
    home = pathsmod.engine_home(environ)
    os.makedirs(home, mode=0o700, exist_ok=True)
    d = fsafe.make_dirs(watch_dir(environ), root=home)
    fsafe.append_line(os.path.join(d, FINDINGS), json.dumps(line, ensure_ascii=False, sort_keys=True), root=home)


# --- the repositories ----------------------------------------------------------------------------------------------

def read_config(environ=None):
    """[{repo, dir}] of <watch>/config.json, or None when there is none. WatchError when it is not that shape."""
    path = os.path.join(watch_dir(environ), CONFIG)
    try:
        data = fsafe.read_bytes(path, root=pathsmod.engine_home(environ), max_bytes=PROPOSAL_MAX_BYTES)
    except FileNotFoundError:
        return None
    try:
        raw = json.loads(data.decode("utf-8"))
        repos = raw["repos"]
        got = [{"repo": r["repo"], "dir": os.path.abspath(os.path.expanduser(r["dir"])) if r.get("dir") else None}
               for r in repos]
        for r in got:
            pathsmod.split_repo(r["repo"])
        return got
    except (ValueError, KeyError, TypeError) as e:
        raise W.WatchError(f"{path}: not {{\"repos\": [{{\"repo\": \"owner/name\", \"dir\": \"…\"}}]}} ({e})") from None


def repositories(environ, records):
    """[{repo, dir}] — the config's, else every repository of the records (no folder)."""
    got = read_config(environ)
    if got is not None:
        return got, "config"
    try:
        return [{"repo": r, "dir": None} for r in measure.repos_of(records)], "records"
    except OSError:
        return [], "records"


# --- the inputs ----------------------------------------------------------------------------------------------------

def incident_occurrences(home):
    """(occurrences, source) of every incident's every occurrence."""
    ip = pathsmod.IncidentPaths(home)
    occs, n, bad = [], 0, 0
    for s in incidentsmod.summaries(home, fixed=[]):
        if "problem" in s:
            bad += 1
            continue
        try:
            inc = incidentsmod._read_incident(ip, s["slug"])
        except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath):
            bad += 1
            continue
        if inc is None:
            continue
        n += 1
        kind = "engine-defect" if inc["kind"] == incidentsmod.KIND_DEFECT else "engine-suspect"
        for o in inc["occurrences"]:
            eng = o.get("engine") or {}
            occs.append({"kind": kind, "where": inc["signature"], "fix_sig": inc["signature"], "repo": o.get("repo"),
                         "at": o.get("at"), "evidence": f"incident:{s['slug']}#{o.get('n')}",
                         "fixes": eng.get("fixes") if isinstance(eng.get("fixes"), list) else None,
                         "version": eng.get("version"), "issue": o.get("issue")})
    if not n and not bad:
        return [], {"status": MISSING, "why": "사건 없음"}
    return occs, {"status": READ, "why": None, "incidents": n, "broken": bad, "occurrences": len(occs)}


def _attempts(issue_dir):
    st = measure._json(os.path.join(issue_dir, "state.json")) or {}
    return {s["id"]: s.get("latest_attempt") for s in st.get("steps") or ()
            if isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("latest_attempt"), int)}


def _stop_occ(repo, issue, step, code, cls, at, version):
    kind = W.stop_kind(cls)
    if kind is None:
        return None
    where = f"{code} @ {step or incidentsmod.START}"
    return {"kind": kind, "where": where, "fix_sig": where, "repo": repo, "at": at, "stop_class": cls,
            "version": version, "evidence": f"stop:{repo}#{issue}:{at}:{code}"}


def record_occurrences(home, records, repos, seen_incidents):
    """(occurrences, issues for the spikes, source, scanned per repository) of the records and the digest."""
    occs, per_issue, scanned = [], [], {}
    try:
        got = measure.scan(records, repos=repos)
    except (measure.MeasureError, OSError, ValueError) as e:
        return [], [], {"status": FAILED if os.path.isdir(records) else MISSING, "why": str(e)[:200]}, {}
    table = measure.load_classes()
    n_issues = n_digest = 0
    for repo, r in got.items():
        scanned[repo] = r
        have = set()
        for i in r["issues"]:
            have.add(i["issue"])
            n_issues += 1
            for s in i["stops"]:
                if (repo, i["issue"], s.get("ts")) in seen_incidents:
                    continue
                o = _stop_occ(repo, i["issue"], s.get("step"), s.get("code"), s.get("class"), s.get("ts"),
                              i.get("version"))
                if o:
                    occs.append(o)
            atts = _attempts(os.path.join(records, *pathsmod.split_repo(repo), i["folder"]))
            for step, n in atts.items():
                per_issue.append({"repo": repo, "issue": i["issue"], "step": step, "attempts": n,
                                  "at": i.get("updated_at"), "version": i.get("version"), "cost": None})
            per_issue.append({"repo": repo, "issue": i["issue"], "cost": (i.get("cost") or {}).get("total"),
                              "day": (i.get("created_at") or "")[:10] or None, "at": i.get("updated_at"),
                              "template": i.get("template"), "version": i.get("version")})
        last = {}
        for l in (r.get("digest") or ([], 0))[0]:           # measure._lines: (lines, broken)
            if l.get("kind") != "issue" or not isinstance(l.get("issue"), int) or l["issue"] in have:
                continue
            last[l["issue"]] = l
            stop = l.get("stop") if isinstance(l.get("stop"), dict) else None
            if not stop or stop.get("status") not in (measure.NEEDS_HUMAN, measure.NEEDS_LEADER):
                continue
            at = (l.get("key") or "").partition("@")[2] or l.get("at")
            if (repo, l["issue"], at) in seen_incidents:
                continue
            line = {"code": stop.get("reason"), "to": stop.get("status"), "step": stop.get("step"),
                    "data": {"recommendation": {"reason": stop.get("escalate_reason")}}}
            cls, _, _ = measure.classify(line, table, {"repo": repo, "version": l.get("plugin_version")})
            o = _stop_occ(repo, l["issue"], stop.get("step"), stop.get("reason"), cls, at, l.get("plugin_version"))
            if o:
                occs.append(o)
        for n, l in sorted(last.items()):
            n_digest += 1
            for s in l.get("steps") or ():
                if isinstance(s, dict) and isinstance(s.get("attempts"), int):
                    per_issue.append({"repo": repo, "issue": n, "step": s.get("id"), "attempts": s["attempts"],
                                      "at": l.get("at"), "version": l.get("plugin_version"), "cost": None})
            per_issue.append({"repo": repo, "issue": n, "cost": (l.get("cost") or {}).get("total"),
                              "day": (l.get("at") or "")[:10] or None, "at": l.get("at"),
                              "template": l.get("template"), "version": l.get("plugin_version")})
    spikes = W.retry_occurrences([p for p in per_issue if "step" in p]) + \
        W.cost_occurrences([p for p in per_issue if "step" not in p])
    return occs + spikes, per_issue, {"status": READ if n_issues or n_digest else MISSING,
                                      "why": None if n_issues or n_digest else "기록 없음",
                                      "issues": n_issues, "digest_only": n_digest}, scanned


def rerun_occurrences(scanned, records):
    """human-fix: a leader rerun after a person's PR review / Issue comment (evolve signals' records source)."""
    occs = []
    for repo, r in scanned.items():
        for s in evolvesig.records_signals(r, records, repo):
            if s["kind"] in ("pr-review-rerun", "comment-rerun"):
                occs.append({"kind": "human-fix", "where": f"{s['kind']} @ {s.get('step') or '-'}", "repo": repo,
                             "at": s.get("ts"), "evidence": f"{s['id']}@{repo}"})
    return occs


def repo_occurrences(r, home, records, environ):
    """(occurrences, source) of one repository's switched sources (aftermath, knowledge) — its folder needed."""
    repo, d = r["repo"], r.get("dir")
    if not d or not os.path.isdir(d):
        return [], {"aftermath": FOLDER_UNKNOWN, "knowledge": FOLDER_UNKNOWN}
    occs, src = [], {}
    if evolvesig.switch_on(d, environ):
        got, info = evolvesig.aftermath_signals(repo, d, records, environ, use_github=False)
        src["aftermath"] = info["status"]
        occs += [{"kind": "post-merge-fix", "where": "post-merge-fix", "repo": repo, "at": s.get("ts"),
                  "evidence": f"{s['id']}@{repo}"} for s in got if s["kind"] == "post-merge-fix"]
    else:
        src["aftermath"] = "꺼짐 (features.evolve-aftermath)"
    if evolvesig.knowledge_on(d, environ):
        got, info = evolvesig.knowledge_signals(home, repo)
        src["knowledge"] = info["status"]
        for s in got:
            occs += [{"kind": "knowledge-lag", "where": s["item"], "repo": repo, "at": s.get("ts"),
                      "evidence": f"knowledge:{s['item']}:{n}@{repo}"} for n in s.get("issues") or ()]
    else:
        src["knowledge"] = "꺼짐 (features.knowledge)"
    return occs, src


def proposal_occurrences(home):
    """engine-proposal: each `## <id>` section of the engine proposals box (one finding per id, across
    repositories)."""
    root = os.path.join(home, "proposals")
    occs, files = [], 0
    if not os.path.isdir(root):
        return [], {"status": MISSING, "why": "엔진 제안함 없음"}
    for owner in sorted(os.listdir(root)):
        for name in sorted(os.listdir(os.path.join(root, owner)) if os.path.isdir(os.path.join(root, owner)) else ()):
            d = os.path.join(root, owner, name)
            if not os.path.isdir(d) or os.path.islink(d):
                continue
            for fn in sorted(os.listdir(d)):
                if not fn.endswith(".md"):
                    continue
                try:
                    text = fsafe.read_bytes(os.path.join(d, fn), root=home, max_bytes=PROPOSAL_MAX_BYTES)\
                        .decode("utf-8", errors="replace")
                except (OSError, fsafe.UnsafePath):
                    continue
                files += 1
                day = fn[:10] if re.match(r"\d{4}-\d{2}-\d{2}", fn) else None
                for line in text.split("\n"):
                    m = PROPOSAL_HEAD.match(line)
                    if m:
                        occs.append({"kind": "engine-proposal", "where": m.group(1), "repo": f"{owner}/{name}",
                                     "at": f"{day}T00:00:00Z" if day else None,
                                     "evidence": f"proposal:{owner}/{name}/{fn}#{m.group(1)}"})
    return occs, {"status": READ if files else MISSING, "why": None if files else "제안 파일 없음", "files": files}


# --- scan ----------------------------------------------------------------------------------------------------------

def _merge(prior, draft):
    """A draft over the ledger's finding: an evidence id the ledger has is not counted again, one it lacks adds to
    the counts — pruned records never take an occurrence back. When the ledger kept only part of its evidence (over
    watch.EVIDENCE_MAX), the larger of the two counts."""
    if not prior:
        return W.public(draft)
    f = W.public(draft)
    old = list(prior.get("evidence") or ())
    fresh = [e for e in draft["_all"] if e not in old]
    if len(old) == prior.get("count"):
        f["count"] = prior["count"] + len(fresh)
        f["counted"] = prior.get("counted", 0) + sum(1 for e in fresh if e in draft["_counted"])
    else:
        f["count"] = max(prior.get("count", 0), draft["count"])
        f["counted"] = max(prior.get("counted", 0), draft["counted"])
    f["repos"] = sorted(set(prior.get("repos") or ()) | set(draft["repos"]))
    ev = old + fresh
    f["evidence"] = ev if len(ev) <= W.EVIDENCE_MAX else ev[:1] + ev[-(W.EVIDENCE_MAX - 1):]
    f["stop_classes"] = sorted(set(prior.get("stop_classes") or ()) | set(draft["stop_classes"]))
    firsts = [x for x in (prior.get("first"), draft["first"]) if x]
    lasts = [x for x in (prior.get("last"), draft["last"]) if x]
    f["first"], f["last"] = (min(firsts) if firsts else None), (max(lasts) if lasts else None)
    f["class"] = W.class_of(f["kind"], f["stop_classes"])
    return f


FINDING_KEYS = ("id", "kind", "class", "where", "repos", "first", "last", "count", "counted", "evidence",
                "stop_classes", "fixes", "status", "why", "raised_at")


def scan(environ, records=None, now=None):
    """Read every input once, bring the findings up to date (ledger lines for the new and changed ones) and return the
    report {format, kind, generated_at, sources, repos, findings (every one, the ledger's view), new (ids raised by this
    scan)}."""
    home = pathsmod.engine_home(environ)
    records = records or os.path.join(home, "records")
    at = _now(now)
    sources = {}
    repos, repos_from = repositories(environ, records)
    occs, sources["incidents"] = incident_occurrences(home)
    seen = {(o["repo"], o.get("issue"), o["at"]) for o in occs}
    got, _, sources["records"], scanned = record_occurrences(home, records, [r["repo"] for r in repos] or None, seen)
    occs += got
    occs += rerun_occurrences(scanned, records)
    per_repo = {}
    for r in repos:
        got, per_repo[r["repo"]] = repo_occurrences(r, home, records, environ)
        occs += got
    got, sources["proposals"] = proposal_occurrences(home)
    occs += got
    lines, broken = read_ledger(environ)
    old = state(lines)
    sync_experiments(environ, old, at)                                     # W5: experiment new --evidence w:<id>
    fixed = incidentsmod.load_fixed()
    drafts = W.group(occs, fixed)
    new, now_state = [], dict(old)
    for fid, draft in sorted(drafts.items()):
        prior = old.get(fid)
        f = _merge(prior, draft)
        handling = (prior or {}).get("handling", [])
        f["status"], f["why"] = W.status_of(f, handling)
        f["raised_at"] = (prior or {}).get("raised_at") or (at if f["status"] == W.RAISED else None)
        row = {k: f.get(k) for k in FINDING_KEYS}
        if prior is None or any(prior.get(k) != row[k] for k in FINDING_KEYS):
            schema.validate(row, "watch-finding")
            append(environ, {"format": FORMAT, "event": "finding", "at": at, "finding": row})
        if f["status"] == W.RAISED and (prior is None or prior.get("status") != W.RAISED):
            new.append(fid)
        now_state[fid] = dict(row, handling=handling, marks=(prior or {}).get("marks", []))
    return {"format": FORMAT, "kind": "watch-scan", "generated_at": at, "repos_from": repos_from,
            "repos": [{"repo": r["repo"], "dir": bool(r.get("dir")), **per_repo.get(r["repo"], {})} for r in repos],
            "sources": sources, "ledger_broken": broken, "findings": sorted(now_state.values(), key=_order),
            "new": new}


def _order(f):
    rank = {W.RAISED: 0, W.HANDLED: 1, W.WATCHING: 2, W.COUNT_ONLY: 3}
    return (rank.get(f.get("status"), 9), -(f.get("counted") or 0), f["id"])


# --- output --------------------------------------------------------------------------------------------------------

def finding_line(f):
    return (f"{f['id']} {f['status']} {f['kind']} ({f['class']}) {f['where']} — {f['count']}회"
            + (f", 셈 {f['counted']}" if f["counted"] != f["count"] else "") + f" · {', '.join(f['repos']) or '-'}")


def scan_text(rep):
    by = {}
    for f in rep["findings"]:
        by[f["status"]] = by.get(f["status"], 0) + 1
    lines = [f"watch scan {rep['generated_at']}: 발견 {len(rep['findings'])} (" +
             ", ".join(f"{s} {by.get(s, 0)}" for s in W.STATUSES) + f") · 새로 띄움 {len(rep['new'])}"]
    ids = set(rep["new"])
    lines += ["  NEW " + finding_line(f) for f in rep["findings"] if f["id"] in ids]
    lines.append("  sources: " + " · ".join(f"{k} {v['status']}" + (f" ({v['why']})" if v.get("why") else "")
                                            for k, v in rep["sources"].items()))
    for r in rep["repos"]:
        if not r["dir"]:
            lines.append(f"  {r['repo']}: aftermath · knowledge {FOLDER_UNKNOWN}")
    return "\n".join(lines) + "\n"


# --- W3: watch wait ------------------------------------------------------------------------------------------------

def _stat(path):
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def fingerprint(home):
    """What `watch wait` compares each tick — stat only, nothing read: the dashboard watcher's records fingerprint
    (dashboard.home_fingerprint: every Issue folder's state / log / lock, sprints, digests, incidents) and the
    engine proposals box's files and the watch settings."""
    out = list(dashboard.home_fingerprint(home))
    root = os.path.join(home, "proposals")
    for d, dirs, files in os.walk(root) if os.path.isdir(root) else ():
        dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
        out += [("proposal", os.path.relpath(os.path.join(d, f), root), _stat(os.path.join(d, f)))
                for f in sorted(files) if f.endswith(".md")]
    out.append(("watch", CONFIG, _stat(os.path.join(home, WATCH_DIR, CONFIG))))
    return out


def wait(environ, out, interval=WAIT_INTERVAL_S, timeout_min=WAIT_TIMEOUT_MIN, records=None, sleep=time.sleep,
         clock=time.time):
    """Scan only when the records changed (the first tick always); end as soon as a scan raises a new finding (exit
    0, its lines printed) — the session waiting on it wakes then, and spends nothing while it waits. Time up → exit 3;
    another wait holding <watch>/lock (a live process) → exit 3 at once. The lock is released on the way out."""
    home = pathsmod.engine_home(environ)
    os.makedirs(home, mode=0o700, exist_ok=True)
    d = fsafe.make_dirs(watch_dir(environ), root=home)
    try:
        pid = dashboard.take_lock(d)
    except lifecycle.LockHeld as e:
        out.write(f"watch wait: 다른 wait 가 돌고 있음 (pid {e.pid}) — 끝\n")
        return EXIT_WAIT_ENDED
    try:
        start, last, scans = clock(), None, 0
        while True:
            fp = fingerprint(home)
            if fp != last:
                rep = scan(environ, records)
                scans += 1
                last = fp
                if rep["new"]:
                    out.write(scan_text(rep))
                    return EXIT_OK
            if clock() - start >= timeout_min * 60:
                out.write(f"watch wait: {timeout_min}분 동안 새 발견 없음 (scan {scans}번) — 끝\n")
                return EXIT_WAIT_ENDED
            sleep(interval)
    finally:
        lifecycle._drop(os.path.join(d, dashboard.LOCK), pid)


# --- W5: the experiments ledger written back, the levels, watch next ------------------------------------------------

EXPERIMENT_STATES = {None: "open", "adopt": "adopted", "adopt-cost": "adopted", "discard": "discarded",
                     "inconclusive": "inconclusive"}
PROPOSALS_DIR = "proposals"


def sync_experiments(environ, cur, now):
    """Every experiment of <engine home>/evolve/engine/experiments.jsonl whose evidence names a finding (w:<id>)
    becomes that finding's `experiment` handling — open until its verdict (adopt / adopt-cost → adopted, discard →
    discarded, inconclusive); a new or changed one gets a `handle` line. `cur` (state()) is updated in place."""
    lines, _ = experimentsmod.read(environ)
    for e in sorted(experimentsmod.merged(lines).values(), key=lambda e: e["id"]):
        for fid in [x for x in e.get("evidence") or () if isinstance(x, str) and W.ID_RE.match(x) and x in cur]:
            h = {"kind": "experiment", "ref": e["id"], "state": EXPERIMENT_STATES.get(e.get("verdict"), "open"),
                 "at": e.get("at") or now}
            old = next((x for x in cur[fid]["handling"] if (x["kind"], x["ref"]) == ("experiment", e["id"])), None)
            if old is not None and old.get("state") == h["state"]:
                continue
            append(environ, {"format": FORMAT, "event": "handle", "at": now, "id": fid, "handling": h})
            cur[fid]["handling"] = [x for x in cur[fid]["handling"] if x is not old] + [h]


def proposal_ids(environ):
    """The finding ids with an L1 proposal file <engine home>/watch/proposals/<sha12>.md."""
    d = os.path.join(watch_dir(environ), PROPOSALS_DIR)
    try:
        names = os.listdir(d)
    except OSError:
        return set()
    return {"w:" + n[:-3] for n in names if n.endswith(".md") and W.ID_RE.match("w:" + n[:-3])}


PER_REPO_HARNESS = ("knowledge-lag", "post-merge-fix")


def next_step(environ, ident, now=None):
    """The allowed next step of a finding (§3.3) — deterministic, nothing run: {id, kind, class, status, level, why,
    stop, actions, heavy_run}."""
    lines, _ = read_ledger(environ)
    cur = state(lines)
    sync_experiments(environ, cur, _now(now))
    f = cur.get(ident)
    if f is None:
        raise W.WatchError(f"{ident}: not in the findings ledger (engine.py watch scan)")
    levels = W.load_levels()
    props = proposal_ids(environ)
    stats = W.kind_stats(cur.values(), props).get(f["kind"], {})
    level, why = W.level_of(stats, levels)
    stop = W.stopped(f, levels)
    if stop and stop[0] == "freeze":
        level = "L0"
    held = feedmod.heavy_run(pathsmod.engine_home(environ)).get("held")
    actions = []
    if f["status"] == W.COUNT_ONLY:
        actions.append("없음 — 정당한 사람 판단(3등급)은 셈만")
    elif f["status"] == W.WATCHING:
        actions.append(f"없음 — 아직 띄우지 않음 ({f['why']}); 조율자가 손으로 찾은 문제면 `watch mark {ident} --as missed`")
    elif f["status"] == W.HANDLED:
        actions.append(f"기다림 — {f['why']}")
        grown = issue_behind(f)
        if grown:                                                       # 1.5.6 E13: the count rose since the issue said it
            actions.append(f"`watch file-issue {ident}` — 열린 이슈 {grown['ref']} 에 횟수 댓글 (이슈가 말한 뒤 "
                           f"{grown['since']} → 지금 {f['count']}번)")
    elif stop and stop[0] == "stop":
        actions.append(f"없음 — {stop[1]} (12-01: 같은 문제 2회 실패 시 중단)")
    elif f["class"] == "repo-env":
        actions.append("저장소 환경 — 엔진 실험이 아님: 그 저장소의 문제로 둔다")
        d = repo_dir(environ, (f.get("repos") or [None])[0])
        if d and f.get("raised_at") and evolvesig.switch_on(d, environ, SWITCH_ISSUES):            # W6
            actions.append(f"`watch file-issue {ident}` — 그 저장소에 {github.WATCH_LABEL} 이슈 하나 (열린 것이 있으면 횟수 "
                           f"댓글; features.{SWITCH_ISSUES} 켜짐)")
    elif f["kind"] in PER_REPO_HARNESS:
        actions.append(f"{', '.join(f['repos'])} 의 evolve 할 때 표시만 — watch 는 evolve 를 시작하지 않음 (INV1)")
    else:
        actions.append(f"`watch mark {ident} --as agree|disagree` — 그림자 판정 (L0, 모든 단계에서)")
        if level in ("L1", "L2"):
            actions.append(f"제안서 {os.path.join('~', '.gld', WATCH_DIR, PROPOSALS_DIR, ident[2:] + '.md')} — 근거·추정 "
                           "원인·바꿀 곳 후보 (조율자 세션이 씀)" + (" — 이미 있음" if ident in props else ""))
        if level == "L2":
            if held:
                actions.append("실험 초안 — 지금은 시작 안 함: heavy-run.lock 을 다른 실행이 잡고 있음 (한 번에 하나)")
            else:
                actions.append(f"실험 초안 — 엔진 개발 저장소 exp/{ident[2:]} 에 패치 → `engine.py experiment new "
                               f"--evidence {ident} …` → 1차 재생(--max-total-usd 필수, 주간 예산 안); 채택은 조율자·사용자. "
                               "엔진 개발 저장소가 없으면 contribute 후보 한 줄로")
    return {"id": ident, "kind": f["kind"], "class": f["class"], "status": f["status"], "level": level, "why": why,
            "stop": stop[1] if stop else None, "actions": actions, "heavy_run": held}


def next_text(rep):
    return "\n".join([f"{rep['id']} {rep['kind']} ({rep['class']}) {rep['status']} — {rep['level']}: {rep['why']}"]
                     + ([f"  멈춤: {rep['stop']}"] if rep["stop"] else []) + [f"  다음: {a}" for a in rep["actions"]]) \
        + "\n"


# --- W6: watch file-issue (features.watch-issues) -------------------------------------------------------------------

SWITCH_ISSUES = "watch-issues"
ISSUE_MARKER = "<!-- guild:watch sig={sha} -->"
COUNT_MARKER = "<!-- guild:watch sig={sha} count={count} -->"
ISSUE_TITLE = "Guild watch: 반복되는 저장소 환경 문제 — {where}"
STOP_EVIDENCE = re.compile(r"^stop:(?P<repo>[^#\s]+)#(?P<issue>[0-9]+):(?P<at>[0-9T:-]+Z?):(?P<code>[a-z0-9_-]+)$")
TYPE_BUG = "type:bug"
EVIDENCE_SHOWN = 20


def _days(a, b):
    try:
        return (datetime.date.fromisoformat(str(b)[:10]) - datetime.date.fromisoformat(str(a)[:10])).days
    except ValueError:
        return None


def _place(where):
    """`code @ step` as `code (step)` — GitHub reads `@step` as a mention (outbound neutralises it)."""
    code, _, step = str(where).partition(" @ ")
    return f"{code} ({step})" if step else code


def issue_body(f, repo):
    """(text, tail) of the issue (no marker — the engine's first line): the count and the place, neutralised; the
    tail — engine lines added after neutralising, so `#n` stays a link — the evidence as `#n · code · day` of this
    repository only and how to close it. Never a path of this machine or a session's text."""
    ev = []
    for e in f.get("evidence") or ():
        m = STOP_EVIDENCE.match(str(e))
        if m and m.group("repo") == repo:
            ev.append(f"- #{m.group('issue')} · `{m.group('code')}` · {m.group('at')[:10]}")
    more = len(ev) - EVIDENCE_SHOWN
    lines = [f"Guild 엔진이 이 저장소의 실행 기록에서 같은 환경 문제를 {f['count']}번 보았습니다 "
             f"(처음 {str(f.get('first') or '-')[:10]} · 마지막 {str(f.get('last') or '-')[:10]}).",
             "엔진의 결함이 아니라 이 저장소의 환경(기본 브랜치의 테스트, 흔들리는 테스트, 도구·권한 등)으로 분류되었습니다.",
             "", f"- 멈춘 곳: `{_place(f['where'])}`"]
    tail = ["- 근거 (이슈 · 정지 코드 · 날짜):"] + ["  " + x for x in ev[:EVIDENCE_SHOWN]] + \
        ([f"  - … 그 밖에 {more}건"] if more > 0 else [])
    tail += ["", "고쳐지면 이 이슈를 닫아 주세요. 저장소의 문제가 아니면 not planned 로 닫아 주세요 — 같은 문제는 닫힌 뒤 "
             f"{W.load_issue_caps()['closed_days']}일 동안 다시 만들지 않습니다."]
    return "\n".join(lines) + "\n", "\n".join(tail) + "\n"


def _issue_refs(lines, repo):
    """{ref: the first `at` of its issue handling} of every watch issue in `repo` — when each one was made."""
    out = {}
    for l in lines:
        h = l.get("handling") if l.get("event") == "handle" else None
        if isinstance(h, dict) and h.get("kind") == "issue" and str(h.get("ref", "")).startswith(repo + "#"):
            out.setdefault(h["ref"], h.get("at") or l.get("at"))
    return out


def issue_behind(f):
    """1.5.6 E13: the open watch issue of a repo-env finding whose count rose since that issue last said it — {ref,
    since} (since = the count its body or last count comment gave; a handling line of before 1.5.6 has none: the
    finding's last occurrence after the issue was filed counts as risen) — else None. `watch file-issue` then adds
    the count comment (the documented "run it again when the count rises")."""
    if f.get("class") != "repo-env":
        return None
    for h in f.get("handling") or ():
        if h.get("kind") != "issue" or h.get("state") != "open":
            continue
        said = h.get("count")
        if isinstance(said, int) and said < int(f["count"]):
            return {"ref": h["ref"], "since": said}
        if not isinstance(said, int) and f.get("last") and h.get("at") and str(f["last"]) > str(h["at"]):
            return {"ref": h["ref"], "since": "?"}
    return None


def _handle(environ, f, ref, st, at, now, count=None):
    """One `handle` line of a watch issue — none when its state and the count it said are what the ledger has."""
    h = {"kind": "issue", "ref": ref, "state": st, "at": at, **({"count": int(count)} if count is not None else {})}
    old = next((x for x in f["handling"] if (x["kind"], x["ref"]) == ("issue", ref)), None)
    if old is not None and old.get("state") == st and (count is None or old.get("count") == int(count)):
        return
    append(environ, {"format": FORMAT, "event": "handle", "at": now, "id": f["id"], "handling": h})
    f["handling"] = [x for x in f["handling"] if x is not old] + [h]


def repo_dir(environ, repo):
    """The folder <watch>/config.json names for `repo` when it exists, else None."""
    d = next((r.get("dir") for r in read_config(environ) or () if r["repo"] == repo), None)
    return d if d and os.path.isdir(d) else None


def file_issue(environ, ident, make_gh=None, now=None, plugin_root=None):
    """A raised repo-env finding → one guild:watch issue in its repository, or one count comment on its open one
    (design §3.4). Refused (WatchError) before any GitHub call: not a raised repo-env finding, its folder unknown,
    features.watch-issues off on the repository's default line. {format, kind, id, repo, action, issue, why}."""
    at = _now(now)
    caps = W.load_issue_caps()                                   # data/watch/issues.json (1.5.6 E14)
    lines, _ = read_ledger(environ)
    cur = state(lines)
    f = cur.get(ident)
    if f is None:
        raise W.WatchError(f"{ident}: not in the findings ledger (engine.py watch scan)")
    if f["kind"] != "repo-env" or f["class"] != "repo-env":
        raise W.WatchError(f"{ident}: a {f['kind']} ({f['class']}) finding — only a repository environment finding "
                           "(repo-env) becomes an issue in its repository; the engine's own are watch next's")
    if not f.get("raised_at"):
        raise W.WatchError(f"{ident}: watch has not raised it ({f['status']}: {f['why']})")
    repo = (f.get("repos") or [None])[0]
    d = repo_dir(environ, repo)
    if not repo or not d:
        raise W.WatchError(f"{repo}: {FOLDER_UNKNOWN} — name its folder in {os.path.join(watch_dir(environ), CONFIG)} "
                           f"(features.{SWITCH_ISSUES} is read on its default line)")
    if not evolvesig.switch_on(d, environ, SWITCH_ISSUES):
        raise W.WatchError(f"features.{SWITCH_ISSUES} is off on {repo}'s default line (.claude/guild/config.json) — "
                           "no issue is made")
    gh = (make_gh or (lambda r: github.Gh(r, env=environ, plugin_root=plugin_root)))(repo)
    sha = ident[2:]
    rep = {"format": FORMAT, "kind": "watch-file-issue", "id": ident, "repo": repo, "issue": None}
    for h in [h for h in f["handling"] if h["kind"] == "issue" and h["state"] == "open"]:
        st = github.issue_status(gh, int(h["ref"].rsplit("#", 1)[1]))
        if st["state"] == "closed":
            _handle(environ, f, h["ref"], "closed", st.get("closed_at") or at, at)
    found = github.find_marked(gh, github.WATCH_LABEL, ISSUE_MARKER.format(sha=sha))
    if found is not None:
        _handle(environ, f, f"{repo}#{found}", "open", at, at)
        github.comment_once(gh, found, f"같은 문제를 다시 보았습니다 — 모두 {f['count']}번 (마지막 "
                                       f"{str(f.get('last') or '-')[:10]}).",
                            COUNT_MARKER.format(sha=sha, count=int(f["count"])))
        _handle(environ, f, f"{repo}#{found}", "open", at, at, f["count"])
        return dict(rep, action="commented", issue=found, why=f"열린 이슈에 횟수 댓글 ({f['count']}번)")
    recent = [h for h in f["handling"] if h["kind"] == "issue" and h["state"] == "closed"
              and (_days(h.get("at"), at) or 0) < caps["closed_days"]]
    if recent:
        return dict(rep, action="skipped", issue=int(recent[-1]["ref"].rsplit("#", 1)[1]),
                    why=f"닫힌 지 {caps['closed_days']}일 안 — 다시 만들지 않음")
    n_open = len(github.open_labelled(gh, github.WATCH_LABEL))
    if n_open >= caps["open_max"]:
        return dict(rep, action="skipped", why=f"상한 — 열린 {github.WATCH_LABEL} {n_open}개 (≤{caps['open_max']})")
    week = [r for r, t in _issue_refs(lines, repo).items() if (_days(t, at) if t else None) is not None
            and _days(t, at) < 7]
    if len(week) >= caps["week_max"]:
        return dict(rep, action="skipped", why=f"상한 — 이번 주 새로 {len(week)}개 (≤{caps['week_max']})")
    known = github.label_names(gh)
    github.ensure_label(gh, github.WATCH_LABEL, known)
    names = [github.WATCH_LABEL] + ([TYPE_BUG] if TYPE_BUG in known else [])
    text, tail = issue_body(f, repo)
    got = github.create_marked_issue(gh, ISSUE_TITLE.format(where=_place(f["where"])), text, names,
                                     ISSUE_MARKER.format(sha=sha), tail=tail)
    _handle(environ, f, f"{repo}#{got['number']}", "open", at, at, None if not got["created"] else f["count"])
    return dict(rep, action="created" if got["created"] else "found", issue=got["number"],
                why="만듦" if got["created"] else "이미 있음")


def file_issue_text(rep):
    return f"{rep['id']} {rep['repo']}: {rep['action']}" + (f" #{rep['issue']}" if rep.get("issue") else "") + \
        f" — {rep['why']}\n"


# --- W4: mark / report (the shadow comparison) ----------------------------------------------------------------------

MARKS = ("agree", "disagree", "missed")
NOTE_MAX = 1000


def missed_marks(lines):
    """The `missed` marks that name no finding: [{kind, evidence, at, note}] — what the coordinator found by hand
    and watch has no finding for."""
    return [l for l in lines if l["event"] == "mark" and l.get("as") == "missed" and not l.get("id")
            and isinstance(l.get("kind"), str)]


def mark(environ, ident, as_, kind=None, note=None, now=None):
    """Append one mark line; returns the line. agree / disagree: a finding watch raised (raised_at). missed: a finding
    watch has but did not raise, or — an evidence id watch has no finding for — with `kind`."""
    if as_ not in MARKS:
        raise W.WatchError(f"--as is one of {', '.join(MARKS)}")
    note = " ".join(str(note).split())[:NOTE_MAX] if note else None
    cur = _current(environ)
    f = cur.get(ident)
    line = {"format": FORMAT, "event": "mark", "at": _now(now), "as": as_}
    if f is not None:
        if as_ in ("agree", "disagree") and not f.get("raised_at"):
            raise W.WatchError(f"{ident}: watch has not raised it ({f['status']}) — a finding it missed is "
                               "`--as missed`")
        if as_ == "missed" and f.get("raised_at"):
            raise W.WatchError(f"{ident}: watch raised it — agree or disagree")
        line.update(id=ident, kind=f["kind"])
    else:
        if as_ != "missed" or W.ID_RE.match(ident):
            raise W.WatchError(f"{ident}: not in the findings ledger — only `--as missed --kind K` takes an "
                               "evidence id watch has no finding for")
        if kind not in W.load_table()["kinds"]:
            raise W.WatchError("--as missed with an evidence id needs --kind (a kind of data/watch/classes.json)")
        line.update(id=None, kind=kind, evidence=ident)
    if note:
        line["note"] = note
    append(environ, line)
    return line


def report(environ):
    """Per kind: raised (ever), marked, agree, disagree, missed, precision = agree / (agree + disagree), recall =
    agree / (agree + missed) — the last mark of a finding counts."""
    lines, _ = read_ledger(environ)
    cur = state(lines)
    rows = {k: {"kind": k, "raised": 0, "marked": 0, "agree": 0, "disagree": 0, "missed": 0}
            for k in W.load_table()["kinds"]}
    for f in cur.values():
        r = rows[f["kind"]]
        r["raised"] += 1 if f.get("raised_at") else 0
        if f.get("marks"):
            r["marked"] += 1
            r[f["marks"][-1]["as"]] += 1
    for m in missed_marks(lines):
        if m["kind"] in rows:
            rows[m["kind"]]["missed"] += 1
    for r in rows.values():
        r["precision"] = round(r["agree"] / (r["agree"] + r["disagree"]), 3) if r["agree"] + r["disagree"] else None
        r["recall"] = round(r["agree"] / (r["agree"] + r["missed"]), 3) if r["agree"] + r["missed"] else None
    stats = W.kind_stats(cur.values(), proposal_ids(environ))             # W5: the level each kind is at
    for k, r in rows.items():
        r["level"] = W.level_of(stats.get(k, {}))[0]
    return {"format": FORMAT, "kind": "watch-report", "kinds": [rows[k] for k in sorted(rows)]}


def report_text(rep):
    out = ["| 종류 | 띄움 | 판정 | agree | disagree | missed | 정밀도 | 재현율 | 단계 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in rep["kinds"]:
        if not (r["raised"] or r["marked"] or r["missed"]):
            continue
        out.append(f"| {r['kind']} | {r['raised']} | {r['marked']} | {r['agree']} | {r['disagree']} | {r['missed']} | "
                   f"{'—' if r['precision'] is None else r['precision']} | "
                   f"{'—' if r['recall'] is None else r['recall']} | {r['level']} |")
    return "\n".join(out) + "\n"


def _write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def add_parsers(sub, parser_class):
    """engine.py watch … (cli registers)."""
    w = sub.add_parser("watch", help="1.4.0 G1: the engine's repeated problems in existing records, no model "
                                     "(engine home only)").add_subparsers(dest="action", required=True,
                                                                          parser_class=parser_class)
    x = w.add_parser("scan", allow_abbrev=False, help="read every input once and bring the findings up to date")
    x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    x.add_argument("--json", metavar="OUT", help="write the JSON report here (`-` = standard output)")
    x = w.add_parser("wait", allow_abbrev=False,
                     help="scan when the records change; exit 0 when a new finding is raised, 3 when the time is up or "
                          "another wait runs (for a session's background call)")
    x.add_argument("--interval", type=int, default=WAIT_INTERVAL_S, metavar="S",
                   help=f"seconds between two stat passes (default {WAIT_INTERVAL_S})")
    x.add_argument("--timeout-min", type=int, default=WAIT_TIMEOUT_MIN, metavar="M",
                   help=f"minutes before it ends without a finding (default {WAIT_TIMEOUT_MIN})")
    x.add_argument("--records", metavar="DIR", help="the records folder (default: <engine home>/records)")
    x = w.add_parser("list", allow_abbrev=False, help="the findings (raised and handled; --all every one)")
    x.add_argument("--all", action="store_true", help="every finding, watching and count-only too")
    x.add_argument("--json", action="store_true", help="JSON")
    x = w.add_parser("show", allow_abbrev=False, help="one finding: evidence, handlings, marks")
    x.add_argument("id", metavar="ID", help="w:<sha12>")
    x.add_argument("--json", action="store_true", help="JSON")
    x = w.add_parser("mark", allow_abbrev=False,
                     help="the coordinator's shadow judgment: agree / disagree with a raised finding, or missed")
    x.add_argument("id", metavar="ID", help="w:<sha12>, or (with --as missed --kind K) the evidence id of a problem "
                                            "watch has no finding for")
    x.add_argument("--as", dest="as_", required=True, choices=MARKS, help="agree · disagree · missed")
    x.add_argument("--kind", metavar="K", help="missed with an evidence id: the kind it should have been")
    x.add_argument("--note", metavar="TEXT", help=f"one line (at most {NOTE_MAX} characters)")
    x = w.add_parser("report", allow_abbrev=False, help="precision and recall per kind from the marks")
    x.add_argument("--json", action="store_true", help="JSON")
    x = w.add_parser("next", allow_abbrev=False,
                     help="the allowed next step of a finding by its kind's level (L0 shadow · L1 proposal · L2 "
                          "experiment draft) and the stop rules — runs nothing")
    x.add_argument("id", metavar="ID", help="w:<sha12>")
    x.add_argument("--json", action="store_true", help="JSON")
    x = w.add_parser("file-issue", allow_abbrev=False,
                     help="a raised repository-environment finding → one guild:watch issue in its repository "
                          f"(features.{SWITCH_ISSUES} on its default line)")
    x.add_argument("id", metavar="ID", help="w:<sha12>")
    x.add_argument("--json", action="store_true", help="JSON")
    return w


def _current(environ):
    lines, _ = read_ledger(environ)
    return state(lines)


def run_cli(args, environ, out, plugin_root=None, make_gh=None):
    """engine.py watch scan | list | show: exit 0; show of an unknown id 1; WatchError (cli: refused, exit 4).
    file-issue: GhError or a secret in what would be sent → refused (exit 4). `plugin_root` = the plugin install path
    whose secret scanner every write goes through."""
    if args.action == "file-issue":
        try:
            rep = file_issue(environ, args.id, make_gh, plugin_root=plugin_root)
        except (github.GhError, outbound.SecretDetected, outbound.ScanError) as e:
            out.write(f"refused: {str(e)[:500]}\n")
            return EXIT_REFUSED
        out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else file_issue_text(rep))
        return EXIT_OK
    if args.action == "scan":
        records = os.path.abspath(os.path.expanduser(args.records)) if args.records else None
        rep = scan(environ, records)
        text = json.dumps(rep, ensure_ascii=False, indent=1) + "\n"
        if args.json == "-":
            out.write(text)
            return EXIT_OK
        if args.json:
            _write(args.json, text)
        out.write(scan_text(rep))
        return EXIT_OK
    if args.action == "wait":
        if args.interval < 1 or args.timeout_min < 1:
            raise W.WatchError("--interval and --timeout-min are at least 1")
        records = os.path.abspath(os.path.expanduser(args.records)) if args.records else None
        return wait(environ, out, args.interval, args.timeout_min, records)
    if args.action == "mark":
        line = mark(environ, args.id, args.as_, args.kind, args.note)
        out.write(f"{line.get('id') or line.get('evidence')}: {line['as']} ({line['kind']})\n")
        return EXIT_OK
    if args.action == "next":
        rep = next_step(environ, args.id)
        out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else next_text(rep))
        return EXIT_OK
    if args.action == "report":
        rep = report(environ)
        out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else report_text(rep))
        return EXIT_OK
    cur = _current(environ)
    if args.action == "list":
        rows = sorted((f for f in cur.values() if args.all or f["status"] in (W.RAISED, W.HANDLED)), key=_order)
        if args.json:
            out.write(json.dumps(rows, ensure_ascii=False, indent=1) + "\n")
        else:
            out.write("".join(finding_line(f) + "\n" for f in rows) or "발견 없음\n")
        return EXIT_OK
    if args.action == "show":
        f = cur.get(args.id)
        if f is None:
            out.write(f"{args.id}: 발견 장부에 없음\n")
            return EXIT_NOT_FOUND
        if args.json:
            out.write(json.dumps(f, ensure_ascii=False, indent=1) + "\n")
            return EXIT_OK
        lines = [finding_line(f), f"  왜: {f['why']}", f"  처음 {f['first']} · 마지막 {f['last']}"
                 + (f" · 띄운 때 {f['raised_at']}" if f.get("raised_at") else ""),
                 "  고친 판: " + (", ".join(f["fixes"]) or "없음")]
        lines += [f"  근거 {e}" for e in f["evidence"]]
        lines += [f"  처리 {h['kind']} {h['ref']} {h['state']} ({h['at']})" for h in f.get("handling") or ()]
        lines += [f"  판정 {m['as']} {m['at']}" + (f" — {m['note']}" if m.get("note") else "")
                  for m in f.get("marks") or ()]
        out.write("\n".join(lines) + "\n")
        return EXIT_OK
    raise W.WatchError(f"unknown watch action {args.action}")
