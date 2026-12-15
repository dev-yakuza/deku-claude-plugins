"""1.4.0 H1-3: `engine.py health scan|show|trend` — the code health of a repository's default line, kept in the engine
home (design/guild/24-redesign/v140/h1-method-health-design.md §2.3). Read only for the repository: git reads, and the
only writes are the engine home's health folder.

    engine.py health scan  --repo O/N --git DIR [--ref REF] [--signals FILE] [--json]
    engine.py health show  --repo O/N [--sha SHA] [--top N] [--json]
    engine.py health trend --repo O/N [--json]
    engine.py health candidates --repo O/N [--github] [--state FILE] [--paths P …] [--backpressure] [--records DIR]
                                [--json]
    engine.py health propose --repo O/N --git DIR (--github | --state FILE) [--paths P …] [--backpressure]
                             [--records DIR] [--dry-run] [--json]

  scan    the commit of the default line (measure._resolve: origin/HEAD, origin/main, … — the line the engine reads the
          settings of, never the working folder) or --ref; a commit already scanned is not measured again (`cached`).
          git: the empty-tree diff (complexity's DIFF), `git log --first-parent --diff-merges=first-parent --no-renames
          --name-only --since=<commit date - window>` (the window ends at the commit, not the clock), `ls-tree`, the
          manifests (history.method_facts: the direct dependency count). --signals: an `engine.py evolve signals
          --json` file — its review-item signals counted per path (with a local-model kind, only design / naming).
          → health.snapshot, checked against schemas/health-snapshot, written to <engine home>/health/<o>/<r>/<sha>.json
          with one line in index.jsonl (the totals)
  show    one snapshot (default the newest of the index): totals, the top hotspots, the cycles, what was left out
  trend   health.trend over the index: the newest against the median of its base window (30–90 days before it)
  candidates  (1.4.0 H1-4, design §5) health.candidates over the newest snapshot: the refactor / safety-net Issue
          candidates in score order (a file the next Issues touch, --paths, gets the rule's bonus) and how many the
          caps allow now. The cap state: --github reads it (gh, read only, bounded — the guild:health Issues and the
          file of each one's `<!-- guild:health path=… -->` mark, the open issues of the device table's other rows
          (G1's guild:proposal — 1.4.0 merge 2), the files of the
          open pull requests) with the records' last started Issues; or --state FILE (the same keys, from F1 / sprint
          plan); with neither nothing is allowed (`no-state`) and the list is shown. Nothing is created
  propose (1.4.0 H1-9, design §5.4, features.health-propose — read from --git's default line, off: refused, but
          --dry-run runs with it off: the preview before a repository turns it on, `switch` says why) the first
          `allowed` candidates as deterministic Issue drafts (health.issue_draft: the guild:health mark, the evidence,
          the goal numbers; no LLM), handed to issue_device — G1's proposal-issue device (1.4.0 merge 2:
          evolveissues.make_drafts through the guild:health row of data/evolve/issues.json — its switch on the default
          branch, the ledger, duplicates, declines, one a cycle and the one open cap of every row's label together); with
          --dry-run the drafts are reported, nothing is created. --github or --state is required

Retention (rule `retention`): the newest `recent` snapshot files and the newest of each month (`monthly`) are kept, the
other <sha>.json files removed; index.jsonl keeps every line (one small line each — the trend reads it).
Exit 0, 2 bad arguments, 4 refused. Layer: apps (L4): measure (the line, git), history (manifests), health (pure), evolveissues (1.4.0 merge 2: the
proposal-issue device).
"""

import datetime
import json
import os
import re
import time

from . import evolveissues, features as featuresmod, fsafe, github as githubmod, gitops as gitopsmod, health, history, \
    measure, outbound, paths as pathsmod, repoconfig, schema

DIR = "health"
INDEX = "index.jsonl"
SHA = re.compile(r"\A[0-9a-f]{40}\Z")
SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024
SIGNALS_MAX_BYTES = 64 * 1024 * 1024
MANIFEST_MAX_BYTES = 512 * 1024
REVIEW_KINDS = ("design", "naming")
"""A review item the local model classified (llm_kind ok) counts only when it is one of these (design §2.1)."""
EXIT_OK, EXIT_REFUSED = 0, 4


class HealthScanError(measure.MeasureError):
    """The command cannot run (no repository folder, no ref, a bad file) — `refused: …`, exit 4."""


# --- the store -----------------------------------------------------------------------------------------------------------

def home_of(args, environ):
    return os.path.realpath(args.home) if getattr(args, "home", None) else pathsmod.engine_home(environ)


def store_dir(home, repo):
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(home, DIR, owner, name)


def snapshot_path(home, repo, sha):
    if not SHA.match(sha or ""):
        raise HealthScanError(f"not a full commit sha: {sha!r}")
    return os.path.join(store_dir(home, repo), f"{sha}.json")


def load(home, repo, sha):
    """The stored snapshot of `sha`, or None (none, or not one of schemas/health-snapshot)."""
    path = snapshot_path(home, repo, sha)
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    try:
        snap = json.loads(fsafe.read_bytes(path, root=home, max_bytes=SNAPSHOT_MAX_BYTES).decode("utf-8"))
        schema.validate(snap, health.KIND)
    except (OSError, ValueError, schema.ValidationError, fsafe.UnsafePath):
        return None
    return snap


def index_rows(home, repo):
    """The index lines (oldest first as written; a broken line is left out)."""
    path = os.path.join(store_dir(home, repo), INDEX)
    if not os.path.isfile(path) or os.path.islink(path):
        return []
    rows = []
    for raw in fsafe.read_bytes(path, root=home, max_bytes=SNAPSHOT_MAX_BYTES).decode("utf-8", "replace").split("\n"):
        try:
            r = json.loads(raw) if raw.strip() else None
        except ValueError:
            continue
        if isinstance(r, dict) and SHA.match(str(r.get("sha"))) and isinstance(r.get("totals"), dict) \
                and isinstance(r.get("date"), str):
            rows.append(r)
    return rows


def latest(home, repo):
    """The newest snapshot of the index (by commit date, then scan time) that is still stored, or None."""
    for r in sorted(index_rows(home, repo), key=lambda r: (r["date"], r.get("scanned_at") or ""), reverse=True):
        snap = load(home, repo, r["sha"])
        if snap is not None:
            return snap
    return None


def keep_set(rows, rule):
    """The shas whose snapshot files retention keeps: the newest `recent` and the newest `monthly` of each month."""
    order = sorted(rows, key=lambda r: (r["date"], r.get("scanned_at") or ""), reverse=True)
    keep = [r["sha"] for r in order[:rule["retention"]["recent"]]]
    per_month = {}
    for r in order:
        got = per_month.setdefault(r["date"][:7], [])
        if len(got) < rule["retention"]["monthly"]:
            got.append(r["sha"])
    return set(keep) | {s for v in per_month.values() for s in v}


def save(home, repo, snap, rule):
    """Write the snapshot and its index line, then prune (module text). → [removed sha]."""
    schema.validate(snap, health.KIND)
    d = store_dir(home, repo)
    os.makedirs(home, mode=0o700, exist_ok=True)
    fsafe.make_dirs(d, root=home)
    fsafe.write_json(snapshot_path(home, repo, snap["sha"]), snap, root=home)
    fsafe.append_line(os.path.join(d, INDEX), json.dumps(health.index_row(snap), ensure_ascii=False, sort_keys=True),
                      root=home)
    keep = keep_set(index_rows(home, repo), rule)
    removed = []
    for name in sorted(os.listdir(d)):
        sha = name[:-len(".json")] if name.endswith(".json") else None
        if sha and SHA.match(sha) and sha not in keep:
            target = fsafe.check_parents(os.path.join(d, name), home)
            if os.path.isfile(target) and not os.path.islink(target):
                os.unlink(target)
                removed.append(sha)
    return removed


# --- reading the repository ----------------------------------------------------------------------------------------------

def review_counts(report):
    """{path: n} of an `evolve signals --json` report's review-item signals with a path (module text)."""
    out = {}
    for s in (report or {}).get("signals") or ():
        if not isinstance(s, dict) or s.get("kind") != "review-item" or not isinstance(s.get("path"), str):
            continue
        hint = s.get("llm_kind")
        if isinstance(hint, dict) and hint.get("status") == "ok" and hint.get("kind") not in REVIEW_KINDS:
            continue
        out[s["path"]] = out.get(s["path"], 0) + 1
    return out


def _read_signals(path, git_dir):
    if measure._inside(path, git_dir):
        raise HealthScanError(f"{path} is inside the measured repository")
    try:
        with open(path, "rb") as f:
            data = f.read(SIGNALS_MAX_BYTES + 1)
        if len(data) > SIGNALS_MAX_BYTES:
            raise HealthScanError(f"{path}: larger than {SIGNALS_MAX_BYTES} bytes")
        rep = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise HealthScanError(f"--signals {path}: {type(e).__name__}: {e}") from None
    if not isinstance(rep, dict) or not isinstance(rep.get("signals"), list):
        raise HealthScanError(f"--signals {path}: not an `engine.py evolve signals --json` report")
    return rep


def _direct_deps(rp, sha, tree):
    def read(path):
        try:
            text = measure._git_text(rp, "cat-file", "blob", f"{sha}:{path}")
        except gitopsmod.GitError:
            return None
        return text if len(text) <= MANIFEST_MAX_BYTES else None
    deps = history.method_facts(sorted(tree), None, read)["dependencies"]
    return len(deps) if deps is not None else None


def scan(git_dir, repo, home, environ=None, ref=None, signals=None, rule=None, now=None, force=False):
    """(snapshot, cached) of the default line's commit (module text). Writes the engine home only."""
    rule = rule or health.load_rule()
    path = os.path.abspath(os.path.expanduser(git_dir))
    if not os.path.isdir(path):
        raise HealthScanError(f"no repository folder: {path}")
    rp = measure._Repo(path, environ)
    ref_name, sha = measure._resolve(rp, ref)
    if not force:
        got = load(home, repo, sha)
        if got is not None:
            return got, True
    review = review_counts(_read_signals(signals, path)) if signals else {}
    snap = measure_commit(path, repo, sha, environ, rule, review=review, ref_name=ref_name, now=now)
    save(home, repo, snap, rule)
    return snap, False


def measure_commit(git_dir, repo, sha, environ=None, rule=None, review=None, ref_name=None, now=None):
    """The snapshot of one commit, not stored (scan stores the default line's; 1.4.0 H1-8: the done gate measures the
    branch's head with it). Read only."""
    rule = rule or health.load_rule()
    rp = measure._Repo(os.path.abspath(git_dir), environ)
    start = time.monotonic()
    try:
        date = measure._git_text(rp, "show", "-s", "--format=%cs", sha).strip()
        since = (datetime.date.fromisoformat(date) - datetime.timedelta(days=rule["window_days"])).isoformat()
        diff = measure._git_text(rp, *measure.DIFF, health.EMPTY_TREE, sha)
        log = measure._git_text(rp, "log", "--first-parent", "--diff-merges=first-parent", "--no-renames",
                                "--no-color", "--format=%x1e%H%x1f%s", "--name-only", f"--since={since}", sha)
        tree = {p for p in measure._git_text(rp, "ls-tree", "-r", "-z", "--name-only", sha).split("\0") if p}
    except gitopsmod.GitError as e:
        raise HealthScanError(f"{rp.path}: {e}") from None
    changes = health.churn(log, rule["churn_files_max"], health.fix_subject())
    meta = {"repo": repo, "ref": ref_name or sha, "sha": sha, "date": date,
            "scanned_at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    snap = health.snapshot(diff, rule=rule, meta=meta, changes=changes, review=review or {},
                           direct_deps=_direct_deps(rp, sha, tree), tree=tree)
    snap["seconds"] = round(time.monotonic() - start, 2)
    return snap


def changed_paths(git_dir, base, head, environ=None):
    """The paths `git diff --name-only --no-renames base head` names (1.4.0 H1-8: the done gate's change)."""
    rp = measure._Repo(os.path.abspath(git_dir), environ)
    try:
        return [p for p in measure._git_text(rp, "diff", "--name-only", "--no-renames", "-z", base, head).split("\0")
                if p]
    except gitopsmod.GitError as e:
        raise HealthScanError(f"{rp.path}: {e}") from None


# --- 1.4.0 H1-4: candidates ---------------------------------------------------------------------------------------------

GH_CALLS_MAX = 10
GH_TIME_S = 120
LIST_LIMIT = "100"
PR_LIMIT = "50"
STATE_MAX_BYTES = 4 * 1024 * 1024


def started_issues(records, repo, limit):
    """The Issue numbers of `repo` the engine started, newest first (records/<o>/<r>/<N>/state.json created_at)."""
    owner, name = pathsmod.split_repo(repo)
    d = os.path.join(records, owner, name)
    rows = []
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        path = os.path.join(d, n, "state.json")
        if not n.isdigit() or not os.path.isfile(path) or os.path.islink(path):
            continue
        try:
            with open(path, "rb") as f:
                created = json.loads(f.read(SNAPSHOT_MAX_BYTES).decode("utf-8")).get("created_at")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(created, str):
            rows.append((created, int(n)))
    return [n for _, n in sorted(rows, reverse=True)[:limit]]


def other_labels():
    """1.4.0 merge 2: the labels of the proposal-issue device's other rows (data/evolve/issues.json — G1's
    guild:proposal), whose open issues count with the health ones against the one open cap (total_open_max)."""
    return sorted({r["label"] for r in evolveissues.load_table()["kinds"].values()} - {health.HEALTH_LABEL})


def github_state(gh, repo):
    """The cap state read from GitHub (gh, read only, at most GH_CALLS_MAX calls): (state, problems)."""
    budget = measure.GhBudget(calls=GH_CALLS_MAX, seconds=GH_TIME_S)
    state, problems = {"health_issues": [], "proposals_open": None, "held_paths": []}, []

    def read(what, *args):
        try:
            return json.loads(budget.call(gh, what, *args) or "[]")
        except (measure.QualitySkip, ValueError, OSError, Exception) as e:   # noqa: BLE001 — a part GitHub did not
            problems.append(f"{what}: {type(e).__name__}")                    # answer is unknown, never a guess
            return None
    rows = read("health issues", "issue", "list", "--repo", repo, "--label", health.HEALTH_LABEL, "--state", "all",
                "--limit", LIST_LIMIT, "--json", "number,state,stateReason,createdAt,closedAt,body")
    if rows is None:
        return None, problems
    for r in rows:
        m = health.HEALTH_MARK.search((r.get("body") or "").split("\n", 1)[0])
        state["health_issues"].append({
            "number": r.get("number"), "state": (r.get("state") or "").lower(),
            "reason": (r.get("stateReason") or "").lower() or None, "created_at": (r.get("createdAt") or "")[:10],
            "closed_at": (r.get("closedAt") or "")[:10] or None, "path": m.group(1) if m else None})
    others, seen = 0, set()
    for label in other_labels():                      # 1.4.0 merge 2: every other row of the proposal-issue device
        got = read("proposal issues", "issue", "list", "--repo", repo, "--label", label, "--state", "open",
                   "--limit", LIST_LIMIT, "--json", "number")
        if not isinstance(got, list):
            others = None
            break
        seen |= {r.get("number") for r in got}
    state["proposals_open"] = len(seen) if others is not None else None
    prs = read("open pull requests", "pr", "list", "--repo", repo, "--state", "open", "--limit", PR_LIMIT, "--json",
               "number,files")
    if prs is None:
        return None, problems                                     # the held files unknown: nothing may be made
    state["held_paths"] = sorted({f.get("path") for p in prs for f in p.get("files") or () if f.get("path")})
    return state, problems


def read_state(path):
    try:
        with open(path, "rb") as f:
            data = f.read(STATE_MAX_BYTES + 1)
        if len(data) > STATE_MAX_BYTES:
            raise HealthScanError(f"--state {path}: larger than {STATE_MAX_BYTES} bytes")
        st = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise HealthScanError(f"--state {path}: {type(e).__name__}: {e}") from None
    if not isinstance(st, dict) or set(st) - set(health.STATE_KEYS):
        raise HealthScanError(f"--state {path}: an object of {', '.join(health.STATE_KEYS)}")
    return st


def candidates_report(home, repo, environ, *, github=False, state_file=None, paths=(), backpressure=False,
                      records=None, today=None, make_gh=None):
    """health.candidates over the newest snapshot with the cap state (module text)."""
    snap = latest(home, repo)
    if snap is None:
        raise HealthScanError(f"no health snapshot of {repo} (engine.py health scan)")
    rule = health.load_rule()
    problems = []
    if state_file:
        state = read_state(state_file)
    elif github:
        gh = (make_gh or (lambda r: githubmod.Gh(r, env=environ)))(repo)
        state, problems = github_state(gh, repo)
        if state is not None:
            state["started"] = started_issues(records or measure.default_records(environ), repo,
                                              rule["caps"]["share_last"])
    else:
        state = None
    if state is not None:
        state = dict(state)
        state["next_paths"] = sorted(set(state.get("next_paths") or ()) | set(paths))
        state["backpressure"] = bool(state.get("backpressure")) or backpressure
    today = today or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    rep = health.candidates(snap, rule, state, today)
    rep["repo"], rep["problems"] = repo, problems
    return rep


BLOCKED_LABEL = {"no-state": "상한 상태 모름(--github 또는 --state 없음)", "snapshot-stale": "스냅숏이 오래됨",
                 "open": "열린 건강 이슈 상한", "per-30-days": "30일 상한", "share": "용량 몫(최근 시작 이슈 중 건강)",
                 "shared-open": "엔진 제안 이슈 공용 상한(G1+H1)", "backpressure": "흐름 역압(머지 대기 상한)"}
EXCLUDED_LABEL = {"unknown-language": "언어 표 없음", "open-issue": "열린 건강 이슈 있음", "held": "열린 PR 이 쥔 파일",
                  "cooling": "냉각 중 영역"}


def candidates_markdown(rep):
    u, c = rep["used"], rep["caps"]
    lines = [f"# 건강 이슈 후보 — {rep['repo']} ({rep['today']}, 스냅숏 `{rep['snapshot']['sha'][:12]}` "
             f"{rep['snapshot']['age_days']}일 전)", "",
             f"지금 만들 수 있는 수: **{rep['allowed']}**"
             + (" — 막힘: " + ", ".join(BLOCKED_LABEL.get(b, b) for b in rep["blocked_by"]) if rep["blocked_by"] else ""),
             "", f"열린 건강 이슈 {u['open']}/{c['open']} · 30일 {u['per_30_days']}/{c['per_30_days']} · 최근 시작 "
             f"{u['started_counted']}건 중 건강 {u['share']}/{c['share_max']} · 공용 열린 제안 "
             f"{_v(u['shared_open'])}/{c['shared_open_max']} · 주기당 {c['per_cycle']}", ""]
    if rep["candidates"]:
        lines += ["| # | 파일 | 종류 | 순위 점수 | 다음 이슈와 겹침 | 목표 |", "|---|---|---|---|---|---|"]
        for i, r in enumerate(rep["candidates"], 1):
            lines.append(f"| {i} | `{r['path']}` | {r['kind']} | {r['rank_score']} | {'예' if r['next_overlap'] else ''} "
                         f"| {'; '.join(r['targets'])} |")
    else:
        lines.append("후보 없음.")
    if rep["excluded"]:
        lines += ["", "빠진 것: " + ", ".join(f"`{e['path']}` ({EXCLUDED_LABEL.get(e['why'], e['why'])})"
                                            for e in rep["excluded"])]
    if rep["problems"]:
        lines += ["", "GitHub 이 답하지 않음: " + ", ".join(rep["problems"])]
    lines += ["", "읽기 전용 — 이슈는 만들지 않는다 (만들기는 features.health-propose).", ""]
    return "\n".join(lines)


# --- 1.4.0 H1-9: propose (features.health-propose) ----------------------------------------------------------------------

SWITCH = "health-propose"
DEVICE_ROW = "health"
"""1.4.0 merge 2: the row of data/evolve/issues.json the health drafts go through (label guild:health)."""


def switch_of(git_dir, environ):
    """(on, reason) — features.health-propose of the settings committed on the repository's default line (the line
    the engine reads, never the working folder; unreadable settings: off)."""
    rp = measure._Repo(os.path.abspath(git_dir), environ)
    try:
        _ref, sha = measure._resolve(rp, None)
        raw = json.loads(measure._git_text(rp, "show", f"{sha}:{repoconfig.CONFIG_PATH}"))
    except (measure.MeasureError, gitopsmod.GitError, ValueError, OSError):
        raw = None
    raw = raw if isinstance(raw, dict) else None
    return featuresmod.enabled(raw, SWITCH), featuresmod.off_reason(raw, SWITCH)


def issue_device(make_gh=None, plugin_root=None):
    """The proposal-issue device that creates the drafts: callable(repo, drafts, environ, snapshot) -> [{path, number
    or None, status, why}] — 1.4.0 merge 2: G1's `evolve issues` device, evolveissues.make_drafts through the
    DEVICE_ROW row (its switch on the default branch, the ledger, the one open cap of every row's label together).
    `make_gh(repo)` (tests): the gh it writes with; `plugin_root`: the secret scanner every write goes through."""
    def device(repo, drafts, environ, snapshot):
        return evolveissues.make_drafts(repo, drafts, snapshot, environ, kind=DEVICE_ROW, make_gh=make_gh,
                                        plugin_root=plugin_root)
    return device


def propose_report(home, repo, git_dir, environ, *, dry_run=False, plugin_root=None, **state_args):
    """`health propose`: the switch, candidates_report, the drafts of what the caps allow, handed to issue_device —
    or, with --dry-run, listed with status dry-run. Raises HealthScanError when switched off — except --dry-run (1.5.0
    M2m-D1's kind: the preview a repository reads before it turns the switch on writes nothing; `switch` says why)."""
    on, why = switch_of(git_dir, environ)
    if not on and not dry_run:
        raise HealthScanError(f"switched off — {why}")
    rep = candidates_report(home, repo, environ, **state_args)
    made = health.drafts(rep)
    device = None if dry_run else issue_device(make_gh=state_args.get("make_gh"), plugin_root=plugin_root)
    if device is None:
        created = [{"path": d["path"], "number": None, "status": "dry-run"} for d in made]
    else:
        created = device(repo, made, environ, rep["snapshot"]) if made else []
    return {"repo": repo, "dry_run": device is None,
            "why_dry": "--dry-run" if device is None else None, "switch": {"on": on, "why": why},
            "allowed": rep["allowed"], "blocked_by": rep["blocked_by"], "problems": rep["problems"],
            "snapshot": rep["snapshot"], "drafts": made, "created": created}


def propose_markdown(rep):
    lines = [f"# 건강 이슈 만들기 — {rep['repo']} (스냅숏 `{rep['snapshot']['sha'][:12]}`)", ""]
    if rep["dry_run"]:
        lines += ["**dry-run** (--dry-run) — 만들지 않고 보고만 한다.", ""]
    if not (rep.get("switch") or {}).get("on", True):
        lines += [f"스위치 꺼짐 — {rep['switch']['why']}. 켜기 전 미리보기다(켜야 만들 수 있음).", ""]
    if not rep["drafts"]:
        lines.append("만들 것 없음" + (" — 막힘: " + ", ".join(BLOCKED_LABEL.get(b, b) for b in rep["blocked_by"])
                                    if rep["blocked_by"] else " — 후보 없음") + ".")
    for d, c in zip(rep["drafts"], rep["created"]):
        lines += [f"## {d['title']}", "", f"라벨: {', '.join(d['labels'])} · 결과: "
                  + (f"#{c['number']}" + (" (이미 있음)" if c["status"] == "exists" else "") if c.get("number")
                     else c["status"] + (f" — {c['why']}" if c.get("why") else "")), "", d["body"], ""]
    if rep["problems"]:
        lines += ["GitHub 이 답하지 않음: " + ", ".join(rep["problems"]), ""]
    return "\n".join(lines)


# --- output --------------------------------------------------------------------------------------------------------------

NONE = measure.NONE
TOTAL_LABEL = (("prod_files", "제품 파일"), ("prod_lines", "제품 줄"), ("test_files", "테스트 파일"),
               ("long_functions", "긴 함수"), ("long_per_kloc", "긴 함수/천 줄"), ("deep_per_100", "깊은 줄/100"),
               ("dup_per_100", "중복 줄/100"), ("untested_files", "테스트 없는 파일"),
               ("unknown_files", "테스트 연결 모름"), ("untested_hotspots", "테스트 없는 핫스폿"),
               ("import_cycles", "import 순환"), ("unknown_edges", "읽지 못한 import"), ("direct_deps", "직접 의존성"))


def _v(x):
    return NONE if x is None else x


def hotspot_rows(files, top):
    """The markdown table lines of the first `top` scored files."""
    lines = ["| # | 파일 | 점수 | 가장 긴 함수 | 깊은 줄 | 중복 줄 | 변경 | fix | 지적 | 테스트 | fan-in |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, f in enumerate(files[:top], 1):
        lines.append(f"| {i} | `{f['path']}` | {f['score']} | {_v(f['function_len_max'])} | {f['deep_lines']} | "
                     f"{f['dup_lines']} | {f['changes']} | {f['fixes']} | {f['review_items']} | {f['tested']} | "
                     f"{_v(f['fan_in'])} |")
    return lines


def show_markdown(snap, top=10):
    t = snap["totals"]
    ex = snap["excluded"]
    lines = [f"# 코드 건강 — {snap['repo']} `{snap['sha'][:12]}` ({snap['date']}, {snap['ref']})", "",
             "| 지표 | 값 |", "|---|---|"] + [f"| {label} | {_v(t[k])} |" for k, label in TOTAL_LABEL]
    lines += ["", f"## 핫스폿 상위 {min(top, len(snap['files']))}", ""] + hotspot_rows(snap["files"], top)
    if snap["cycles"]:
        lines += ["", "## import 순환", ""] + [f"- {' ↔ '.join(f'`{p}`' for p in c)}" for c in snap["cycles"]]
    sc = snap.get("shortcuts")                       # 1.4.1 lean ②: a 1.4.0 snapshot has none
    if sc and sc["count"]:
        lines += ["", f"## 지름길(`shortcut:` 주석) {sc['count']}개 — 다시 볼 조건 없음 {sc['no_trigger']}개", ""]
        lines += [f"- `{i['path']}:{i['line']}` {i['limit']}" + (f" — 다시 볼 때: {i['revisit']}" if i["revisit"]
                                                                  else " — **조건 없음**")
                  for i in sorted(sc["items"], key=lambda i: i["revisit"] is not None)[:top]]
    lines += ["", f"빼고 잰 것: 바이너리 {ex['binary']} · 생성 {ex['generated']} · 코드 아님 {ex['text']} · 데이터 "
              f"{len(ex['data_like'])} · 규칙 제외 {len(ex['rule'])} · 배럴 {len(ex['barrel'])}. 창 {snap['window_days']}일, "
              f"측정 {snap['seconds']}초. 모름(`unknown`)은 점수에서 빠짐.", ""]
    return "\n".join(lines)


def trend_markdown(repo, got):
    if got["latest"] is None:
        return f"# 코드 건강 추세 — {repo}\n\n스냅숏 없음 (`engine.py health scan` 먼저).\n"
    lines = [f"# 코드 건강 추세 — {repo}", "",
             f"최신 `{got['latest']['sha'][:12]}` ({got['latest']['date']})"]
    if got["base"] is None:
        lines += ["", "기준 없음 — 30~90일 전 스냅숏이 없음 (비교하지 않음).", ""]
        return "\n".join(lines)
    b = got["base"]
    lines[-1] += f" · 기준 {b['n']}개 ({b['from']} ~ {b['to']}) 중앙값"
    lines += ["", "| 지표 | 기준 | 지금 |", "|---|---|---|"]
    for m in health.TREND_METRICS:
        lines.append(f"| {health.TREND_LABEL[m]} | {_v(b['values'][m])} | {_v(got['latest']['totals'].get(m))} |")
    worse = ", ".join(w["label"] for w in got["worse"]) or NONE
    better = ", ".join(w["label"] for w in got["better"]) or NONE
    lines += ["", f"나빠짐: {worse} · 좋아짐: {better} (상대 5% 이상이고 지표별 최소폭 이상)", ""]
    return "\n".join(lines)


def trend_line(got):
    """One line for a retro / flow report: the worse metrics, or that none is."""
    if got["latest"] is None:
        return "code health: no snapshot"
    if got["base"] is None:
        return "code health: no base snapshot 30–90 days before the newest"
    return "code health: worse " + (", ".join(w["metric"] for w in got["worse"]) or "none")


# --- the command ---------------------------------------------------------------------------------------------------------

def add_parsers(sub, repo_type, parser_class):
    """engine.py health … (cli registers; the parsing stays with the command)."""
    import argparse
    h = sub.add_parser("health", help="1.4.0 H1: the code health of a repository's default line (read only for the "
                                      "repository; snapshots in the engine home; exit 0, 2 bad arguments, 4 refused)")\
        .add_subparsers(dest="action", required=True, parser_class=parser_class)

    def common(x):
        x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
        x.add_argument("--home", help=argparse.SUPPRESS)                    # instead of GLD_ENGINE_HOME (tests)
        x.add_argument("--json", action="store_true", help="JSON instead of markdown")
        return x
    x = common(h.add_parser("scan", allow_abbrev=False,
                            help="measure the default line's commit (or --ref) once and keep its snapshot"))
    x.add_argument("--git", required=True, metavar="DIR", help="a local clone of the repository (read with git only)")
    x.add_argument("--ref", help="the line to read (default origin/HEAD, origin/main, origin/master, main, master, HEAD)")
    x.add_argument("--signals", metavar="FILE", help="an `engine.py evolve signals --json` file: review items per path")
    x.add_argument("--force", action="store_true", help="measure again a commit already scanned")
    x = common(h.add_parser("show", allow_abbrev=False, help="one snapshot: totals, hotspots, cycles"))
    x.add_argument("--sha", help="the commit (default: the newest snapshot)")
    x.add_argument("--top", type=int, default=10, help="hotspots shown (default 10)")
    common(h.add_parser("trend", allow_abbrev=False, help="the newest snapshot against its base window"))
    x = common(h.add_parser("candidates", allow_abbrev=False,
                            help="1.4.0 H1-4: the refactor / safety-net Issue candidates and what the caps allow now "
                                 "(read only — nothing is created)"))
    g = x.add_mutually_exclusive_group()
    g.add_argument("--github", action="store_true", help="read the cap state from GitHub (gh, read only, bounded)")
    g.add_argument("--state", metavar="FILE", help="the cap state as JSON (F1 / sprint plan)")
    x.add_argument("--paths", nargs="+", default=[], metavar="P", help="files the next Issues will touch (a bonus)")
    x.add_argument("--backpressure", action="store_true", help="the flow's merge queue is full: nothing is allowed")
    x.add_argument("--records", metavar="DIR", help="the records folder (default <engine home>/records)")
    x.add_argument("--today", help=argparse.SUPPRESS)                       # YYYY-MM-DD (tests)
    x = common(h.add_parser("propose", allow_abbrev=False,
                            help="1.4.0 H1-9 (features.health-propose): the Issues the caps allow now, made by the "
                                 "proposal-issue device (evolve issues' guild:health row; --dry-run: a report)"))
    x.add_argument("--git", required=True, metavar="DIR", help="a local clone: the switch of its default line")
    g = x.add_mutually_exclusive_group(required=True)
    g.add_argument("--github", action="store_true", help="read the cap state from GitHub (gh, read only, bounded)")
    g.add_argument("--state", metavar="FILE", help="the cap state as JSON (F1 / sprint plan)")
    x.add_argument("--paths", nargs="+", default=[], metavar="P", help="files the next Issues will touch (a bonus)")
    x.add_argument("--backpressure", action="store_true", help="the flow's merge queue is full: nothing is allowed")
    x.add_argument("--records", metavar="DIR", help="the records folder (default <engine home>/records)")
    x.add_argument("--dry-run", action="store_true", help="report only: no GitHub write")
    x.add_argument("--today", help=argparse.SUPPRESS)                       # YYYY-MM-DD (tests)
    return h


def run_cli(args, environ, out, make_gh=None, plugin_root=None):
    """engine.py health …: exit 0, or 4 refused (`refused: …`). `make_gh(repo)` (tests): the gh of --github and of the
    proposal-issue device; `plugin_root`: the plugin install path whose secret scanner every write goes through."""
    try:
        home = home_of(args, environ)
        if args.action == "scan":
            snap, cached = scan(args.git, args.repo, home, environ, ref=args.ref, signals=args.signals,
                                force=args.force)
            if args.json:
                out.write(json.dumps(snap, ensure_ascii=False, indent=1) + "\n")
            else:
                t = snap["totals"]
                out.write(f"health scan {args.repo}: {snap['sha'][:12]} ({snap['ref']}, {snap['date']}) "
                          f"{'cached' if cached else 'measured in %ss' % snap['seconds']} — {t['prod_files']} files, "
                          f"long functions {t['long_functions']}, untested {t['untested_files']}, import cycles "
                          f"{t['import_cycles']}\n")
            return EXIT_OK
        if args.action == "show":
            if args.top < 1:
                raise HealthScanError("--top: 1 or more")
            snap = load(home, args.repo, args.sha) if args.sha else latest(home, args.repo)
            if snap is None:
                raise HealthScanError(f"no health snapshot of {args.repo}" + (f" at {args.sha}" if args.sha else "")
                                      + " (engine.py health scan)")
            out.write(json.dumps(snap, ensure_ascii=False, indent=1) + "\n" if args.json
                      else show_markdown(snap, args.top))
            return EXIT_OK
        if args.action == "candidates":
            rep = candidates_report(home, args.repo, environ, github=args.github, state_file=args.state,
                                    paths=args.paths, backpressure=args.backpressure, records=args.records,
                                    today=args.today, make_gh=make_gh)
            out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else candidates_markdown(rep))
            return EXIT_OK
        if args.action == "propose":
            rep = propose_report(home, args.repo, args.git, environ, dry_run=args.dry_run, plugin_root=plugin_root,
                                 github=args.github,
                                 state_file=args.state, paths=args.paths, backpressure=args.backpressure,
                                 records=args.records, today=args.today, make_gh=make_gh)
            out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else propose_markdown(rep))
            return EXIT_OK
        if args.action == "trend":
            got = health.trend(index_rows(home, args.repo), health.load_rule())
            out.write(json.dumps(got, ensure_ascii=False, indent=1) + "\n" if args.json
                      else trend_markdown(args.repo, got))
            return EXIT_OK
    except (HealthScanError, health.HealthError, fsafe.UnsafePath, OSError, ValueError, evolveissues.IssuesError,
            githubmod.GhError, outbound.SecretDetected, outbound.ScanError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    return 2
