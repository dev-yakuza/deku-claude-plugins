"""`engine.py evolve issues` — the proposal issues of an evolve run (1.4.0 G1, design/guild/24-redesign/v140/
g1-goal-watch-design.md §2.5). One device for every engine proposal of new work: G1's goal proposals (`issue`
proposals, label `guild:proposal`), and H1's health proposals with their own row of data/evolve/issues.json.

    engine.py evolve issues --repo O/N --run N [--kind goal] [--dry-run] [--json]
    engine.py evolve outcomes --repo O/N [--kind goal] [--github] [--json]      (GP8: adoption, declines, 30 days)

It reads the run folder (<engine home>/evolve/<o>/<r>/run-<n>/): proposals.json — the proposals of the row's kind that
pass check-proposal with the run's signals.json, rules.json and goals.json (Phase 4 already took out what the panel
dropped) —, goals.json (the goal quotes, a draft document) and signals.json (the evidence links). Per proposal, in file
order:

    fingerprint  sha256(work kind, the title's words lower-cased and sorted, the goals sorted)[:12] — the engine's,
                 never the proposal's
    duplicate    the fingerprint open in the ledger, or closed within `closed_days` → not made
    declined     closed as not planned → not made until `declined_new_evidence` evidence ids it did not have
    caps         `run_max` new ones this run, `total_open_max` open issues of every row's label together (the one
                 open cap — 1.4.0 merge 1), `per_goal_open_max` open ones per goal id → not made, `상한`
    similar      `gh search issues` for the title's words (triage.title_words): an open issue sharing
                 TRIAGE_SHARED_WORDS_MIN words → the body says "비슷한 이슈: #n" (the panel judged it; nothing is
                 blocked)

An issue: the first body line `<!-- guild:proposal fp=<fp> run=<n> -->`, the goal quoted, effect, size, risk, the draft
acceptance criteria, the evidence (a signal's https link, an issue `#n`, a doc path, a web page; never a path of this
machine or a session's text), how to adopt it (take the label off) or decline it (close as not planned); the label and
the work kind's `type:*` label when the repository has it. A draft goal document says "초안 목표 기준".

The ledger <engine home>/evolve/<o>/<r>/proposals.jsonl (append only): one `created` line per issue (fp, run, issue,
kind, goals, evidence, title) and a `state` line whenever an issue's state is read changed — open (the label on),
adopted (open, the label off), done (closed completed), declined (closed not planned). Nothing is ever closed by the
engine (G-5). An unattended run does the same (making an issue applies nothing). `--dry-run`: no GitHub call at all —
the table of what it would make from the ledger alone. 1.4.0 G1 GP7: a row's `switch` (the goal row:
features.goal-proposals) must be on in the default branch's engine settings, else refused (exit 4) — dry-run does not
read it and says so.

1.4.0 merge 1 (coordinator decision of 12-09) — the device opened for H1's health proposals: an `issue` proposal of
work kind `refactor` (one file's behaviour-preserving refactor or safety net) needs no goal; it carries the file's
`path`. Only a row labelled guild:health (github.HEALTH_LABEL) takes it, and such a row takes nothing else; the issue's
first body line is `<!-- guild:health path=<path> -->` (one open issue per path — H1's health candidates read it
back), its fingerprint holds the path too, and the row must name its `switch` (the caller's — features.health-
propose; a name the engine does not know refuses the table). The goal row never takes a refactor proposal. 1.4.0
merge 2: the shipped table has the row `health` (switch health-propose), and make_drafts takes H1's deterministic
drafts (`engine.py health propose`) through it without a run folder — the same switch, ledger, duplicates, declines
and caps; the draft's own body (decision H-5).

1.4.0 merge 2 H1-10 (decision H-12 of 12-09): the row `method` (label guild:proposal, switch evolve-method, one a run)
takes an evolve run's `method` proposals that are `unsupported` p1-unsupported — a drop or a loosening the repository's
contract overrides cannot carry — as issues for a person (method_body: the change, its target, the prediction, the
evidence; adopting it means a person changes the plugin default or the procedure — the engine never starts it, GP6).
A `method` proposal that is an override is the PR's, never an issue. Its fingerprint reads the summary (it has no
title).
"""

import datetime
import hashlib
import json
import os
import re

from . import defaults, evolvepr, evolvesig, features as featuresmod, fsafe, github, outbound, paths as pathsmod, \
    repoconfig, triage

FORMAT = 1
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE_FILE = os.path.join(ENGINE_DIR, "data", "evolve", "issues.json")
LEDGER = "proposals.jsonl"
GOALS = evolvepr.GOALS
MARKER = "<!-- guild:proposal fp={fp} run={run} -->"
MARKER_PREFIX = "<!-- guild:proposal fp={fp} "
HEALTH_MARKER = "<!-- guild:health path={path} -->"     # 1.4.0 merge 1: health.HEALTH_MARK (H1) reads it back
OPEN, ADOPTED, DONE, DECLINED, DUPLICATE = "open", "adopted", "done", "declined", "duplicate"
STATES = (OPEN, ADOPTED, DONE, DECLINED, DUPLICATE)
CLOSED_STATES = (DONE, DECLINED, DUPLICATE)
CREATE, SKIP = "create", "skip"
EXIT_OK, EXIT_REFUSED = 0, 4
_WORD = re.compile(r"[0-9A-Za-zㄱ-ㆎ가-힣]+")
LEDGER_MAX_BYTES = 16 * 1024 * 1024


class IssuesError(evolvesig.SignalsError):
    """evolve issues cannot run (no run folder, a bad table, a bad ledger)."""


def load_table(path=TABLE_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError) as e:
        raise IssuesError(f"{path}: {e}") from None
    ok = isinstance(t, dict) and t.get("format") == FORMAT and isinstance(t.get("kinds"), dict) and t["kinds"]
    for k in ("total_open_max", "closed_days", "declined_new_evidence", "stale_days"):
        ok = ok and isinstance(t.get(k), int) and t[k] >= 0
    for row in (t.get("kinds") or {}).values() if ok else ():
        ok = ok and isinstance(row, dict) and isinstance(row.get("label"), str) and \
            isinstance(row.get("proposal_kind"), str) and \
            isinstance(row.get("run_max"), int) and (row.get("per_goal_open_max") is None
                                                       or isinstance(row["per_goal_open_max"], int))
        # 1.4.0 merge 1: a row's switch is one the engine knows (features.enabled raises on another), and a guild:health
        # row (refactor proposals) always names one — the caller's
        ok = ok and (row.get("switch") is None or row["switch"] in featuresmod.KNOWN) and \
            (row.get("label") != github.HEALTH_LABEL or isinstance(row.get("switch"), str))
    if not ok:
        raise IssuesError(f"{path}: not a proposal issue table (format {FORMAT}, kinds with label, proposal_kind, "
                          "caps and a known switch — a guild:health row's required; total_open_max, closed_days, "
                          "declined_new_evidence, stale_days)")
    return t


def title_words(title):
    """Every word of a title, lower-cased, distinct, sorted — what a fingerprint holds."""
    return sorted({w.lower() for w in _WORD.findall(str(title or ""))})


def title_of(p):
    """The issue title of a proposal: its `title`; 1.4.0 merge 2: a `method` proposal's summary (≤ 120)."""
    t = p.get("title") or p.get("summary") or ""
    return t if len(t) <= 120 else t[:119] + "…"


def fingerprint(p):
    """sha256(work kind, the title's sorted words, the sorted goals)[:12] of a proposal — and its path for a refactor
    (1.4.0 merge 1; the others' fingerprints are those of before; 1.4.0 merge 2: a method's title is its summary)."""
    parts = [p.get("work_kind"), title_words(title_of(p)), sorted(p.get("goals") or ())]
    if p.get("work_kind") == defaults.HEALTH_WORK_KIND:
        parts.append(p.get("path"))
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def marker(fp, run):
    return MARKER.format(fp=fp, run=int(run))


def is_health_row(row):
    """1.4.0 merge 1: a row of refactor proposals (H1) — its label is guild:health."""
    return row.get("label") == github.HEALTH_LABEL


def takes(row, p):
    """1.4.0 merge 1: whether `row` makes proposal `p` — its proposal kind, and a refactor through a guild:health row
    only (a guild:health row takes nothing else)."""
    return p.get("kind") == row["proposal_kind"] and \
        (p.get("work_kind") == defaults.HEALTH_WORK_KIND) == is_health_row(row) and \
        (p.get("kind") != evolvesig.METHOD_KIND or bool(p.get("unsupported")))     # 1.4.0 merge 2: p1-unsupported


def marker_of(row, p, fp, run):
    """The first body line of `p`'s issue: `<!-- guild:health path=… -->` on a guild:health row (1.4.0 merge 1),
    else marker(fp, run)."""
    return HEALTH_MARKER.format(path=p["path"]) if is_health_row(row) else marker(fp, run)


# --- the ledger ----------------------------------------------------------------------------------------------------

def ledger_path(home, repo):
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(home, evolvesig.EVOLVE_DIR, owner, name, LEDGER)


def read_ledger(home, repo):
    """{issue: entry} — every created line with the last state line of its issue folded in (entry.state)."""
    path = ledger_path(home, repo)
    try:
        data = fsafe.read_bytes(path, root=home, max_bytes=LEDGER_MAX_BYTES)
    except FileNotFoundError:
        return {}
    out = {}
    for raw in data.decode("utf-8", errors="replace").split("\n"):
        try:
            l = json.loads(raw) if raw.strip() else None
        except ValueError:
            continue
        if not isinstance(l, dict) or not isinstance(l.get("issue"), int):
            continue
        if l.get("event") == "created":
            out[l["issue"]] = dict(l, state=l.get("state") or OPEN)
        elif l.get("event") == "state" and l["issue"] in out and l.get("state") in STATES:
            e = out[l["issue"]]
            if l["state"] in (ADOPTED, DONE) and not e.get("adopted_at"):
                e["adopted_at"] = l.get("at")
            e.update(state=l["state"], state_at=l.get("at"), closed_at=l.get("closed_at"),
                     state_reason=l.get("state_reason"))
    return out


def append(home, repo, line):
    path = ledger_path(home, repo)
    os.makedirs(home, mode=0o700, exist_ok=True)
    fsafe.make_dirs(os.path.dirname(path), root=home)
    fsafe.append_line(path, json.dumps(dict(line, format=FORMAT), ensure_ascii=False, sort_keys=True), root=home)


def state_of(status, label):
    """open / adopted / done / declined / duplicate of an issue_status read (GP8: a close as duplicate)."""
    if status["state"] == "closed":
        return {"not_planned": DECLINED, "duplicate": DUPLICATE}.get(status.get("state_reason"), DONE)
    return OPEN if label in status["labels"] else ADOPTED


def refresh(gh, home, repo, ledger, label, now, kind=None):
    """Read the state of every ledger issue not yet done / declined; a changed one gets a `state` line. 1.4.0 merge 1:
    `kind` — only that row's issues (another row's label is not `label`: read with it, its issues would look
    adopted)."""
    for n, e in sorted(ledger.items()):
        if e["state"] in CLOSED_STATES or (kind is not None and e.get("kind", "goal") != kind):
            continue
        st = github.issue_status(gh, n)
        new = state_of(st, label)
        if new != e["state"]:
            append(home, repo, {"event": "state", "issue": n, "state": new, "at": now, "closed_at": st.get("closed_at"),
                                "state_reason": st.get("state_reason")})
            if new in (ADOPTED, DONE) and not e.get("adopted_at"):
                e["adopted_at"] = now
            e.update(state=new, state_at=now, closed_at=st.get("closed_at"), state_reason=st.get("state_reason"))
    return ledger


# --- the plan (pure) -----------------------------------------------------------------------------------------------

def _days_since(ts, now_day):
    try:
        d = datetime.date.fromisoformat(str(ts)[:10])
    except ValueError:
        return None
    return (now_day - d).days


def plan(props, row, table, ledger, open_numbers, total_open, now_day):
    """[{id, fp, action create|skip, why}] of a run's proposals of one row — duplicates, declines and caps (pure).
    `open_numbers` = the open issues carrying the row's label (their goals count for per_goal_open_max);
    `total_open` = every row's label together (total_open_max — the one open cap)."""
    by_fp = {}
    for n, e in ledger.items():
        by_fp.setdefault(e.get("fp"), []).append(dict(e, issue=n))
    goal_open = {}
    for n in open_numbers:
        for g in (ledger.get(n) or {}).get("goals") or ():
            goal_open[g] = goal_open.get(g, 0) + 1
    out, made = [], 0
    for p in props:
        fp = fingerprint(p)
        r = {"id": p.get("id"), "fp": fp, "action": SKIP, "why": None, "title": title_of(p)}
        out.append(r)
        prior = sorted(by_fp.get(fp, []), key=lambda e: e["issue"])
        live = [e for e in prior if e["state"] in (OPEN, ADOPTED)]
        recent = [e for e in prior if e["state"] in (DONE, DUPLICATE) and (_days_since(e.get("closed_at") or e.get("at"), now_day)
                                                              or 0) <= table["closed_days"]]
        declined = [e for e in prior if e["state"] == DECLINED]
        if live:
            r["why"] = f"중복 — 같은 제안이 열려 있음 #{live[0]['issue']}"
            continue
        if recent:
            r["why"] = f"중복 — 같은 제안이 {table['closed_days']}일 안에 닫힘 #{recent[-1]['issue']}"
            continue
        if declined:
            seen = set().union(*(set(e.get("evidence") or ()) for e in declined))
            fresh = [x for x in p.get("evidence") or () if x not in seen]
            if len(fresh) < table["declined_new_evidence"]:
                r["why"] = (f"거절됨 #{declined[-1]['issue']} — 새 근거 {len(fresh)}개 "
                            f"(<{table['declined_new_evidence']})")
                continue
        if made >= row["run_max"]:
            r["why"] = f"상한 — 실행당 {row['run_max']}건"
            continue
        if total_open >= table["total_open_max"]:
            r["why"] = f"상한 — 엔진 제안 이슈 합계 {total_open}/{table['total_open_max']}"
            continue
        cap = row.get("per_goal_open_max")
        full = [g for g in p.get("goals") or () if cap is not None and goal_open.get(g, 0) >= cap]
        if full:
            r["why"] = f"상한 — 같은 목표의 열린 제안 ({', '.join(full)})"
            continue
        r["action"], r["why"] = CREATE, "만듦"
        made += 1
        total_open += 1
        for g in p.get("goals") or ():
            goal_open[g] = goal_open.get(g, 0) + 1
    return out


# --- the body ------------------------------------------------------------------------------------------------------

def _evidence_line(e, repo, links):
    if e.startswith(evolvesig.ISSUE_PREFIX):
        return f"#{e.split(':', 1)[1]}"
    if e.startswith(evolvesig.WEB_PREFIX):
        return e.split(":", 1)[1]
    if e.startswith("doc:"):
        return f"`{e[4:]}`"
    link = links.get(e)
    return f"[{e}]({link})" if isinstance(link, str) and link.startswith("https://") else f"`{e}`"


def health_body(p, n, links, repo, similar=()):
    """1.4.0 merge 1: (text, tail) of a refactor proposal's guild:health issue — the file, the effect, size, risk and
    draft criteria, the behaviour-preserving line; the evidence and how to decline it after them."""
    out = [f"**코드 건강 제안** (evolve #{n}) — {p['summary']}", "", f"**대상 파일** `{p['path']}`", "",
           f"**기대 효과** {p['effect']}", "",
           f"**크기** {p['size']}" + (" — 나누어야 함 (L)" if p["size"] == "L" else ""), "",
           f"**위험** {p['risk']}", "", "**인수 기준 초안**"]
    out += [f"- [ ] {a}" for a in p["ac"]]
    out += ["", "**동작 불변** — 기존 테스트는 고치지 않고 그대로 초록."]
    tail = ["", "**근거**"] + [f"- {_evidence_line(e, repo, links)}" for e in p["evidence"]]
    if similar:
        tail += ["", "비슷한 이슈: " + ", ".join(f"#{s}" for s in similar)]
    tail += ["", f"`{github.HEALTH_LABEL}` 이슈는 리더가 흐름·스프린트의 몫 안에서 시작할 수 있고, 머지는 사람이 합니다. "
             "원하지 않으면 not planned 로 닫으세요: 같은 제안은 새 근거가 생길 때까지 다시 나오지 않습니다."]
    return "\n".join(out), "\n" + "\n".join(tail) + "\n"


CHANGE_WORDS = {"drop-step": "단계 빼기", "loosen": "완화", "new-template": "새 템플릿", "other": "그 밖의 변경"}


def method_body(p, n, links, repo, similar=()):
    """1.4.0 merge 2 H1-10: (text, tail) of a p1-unsupported `method` proposal's issue — the change and its target, why
    the repository's overrides cannot carry it, the prediction; the evidence and how to adopt / decline after them."""
    un, pr = p["unsupported"], p.get("prediction") or {}
    out = [f"**방법론 제안 — 사람 판단** (evolve #{n}) — {p['summary']}", "",
           f"**변경** {CHANGE_WORDS.get(un['change'], un['change'])} — {un['target']}", "",
           "**왜 PR 이 아닌가** 저장소 계약서 덮어쓰기는 더하거나 조이기만 담는다(p1-unsupported, 결정 H-12). 빼기·완화는 "
           "플러그인 기본값(엔진 진화) 또는 저장소 절차를 사람이 바꾸는 일이다.", "", f"**예상** {pr.get('text') or '—'}"]
    if pr.get("saved_cost_share") is not None:
        out.append(f"(템플릿 비용 몫 {pr['saved_cost_share']:.0%} 절약 예상)")
    tail = ["", "**근거**"] + [f"- {_evidence_line(e, repo, links)}" for e in p["evidence"]]
    if similar:
        tail += ["", "비슷한 이슈: " + ", ".join(f"#{s}" for s in similar)]
    tail += ["", f"`{github.PROPOSAL_LABEL}` 이 붙어 있는 동안 엔진은 이 이슈를 시작하지 않습니다. 하기로 하면 라벨을 떼고 사람이 "
             "적용하세요(첫 3건은 조율자가 사용자 보고에 적습니다 — H-8). 원하지 않으면 not planned 로 닫으세요."]
    return "\n".join(out), "\n" + "\n".join(tail) + "\n"


def body(p, n, goals, links, repo, similar=()):
    """(text, tail) — the proposal's own words (neutralised and scanned by github) and the engine's lines after them
    (real `#n` links, the adoption line)."""
    items = {it["id"]: it for it in (goals or {}).get("items") or ()}
    out = [f"**목표 기반 제안** (evolve #{n}) — {p['summary']}"]
    if (goals or {}).get("status") == "draft":
        out += ["", "_초안 목표 기준 — 목표 문서가 아직 draft 입니다._"]
    out += ["", "**목표**"]
    for g in p["goals"]:
        it = items.get(g) or {}
        out.append(f"> {it.get('text') or g} (`{g}`" + (f", {it['at']}" if it.get("at") else "") + ")")
    out += ["", f"**기대 효과** {p['effect']}", "",
            f"**크기** {p['size']}" + (" — 나누어야 함 (L)" if p["size"] == "L" else ""), "",
            f"**위험** {p['risk']}", "", "**인수 기준 초안**"]
    out += [f"- [ ] {a}" for a in p["ac"]]
    out += ["", f"**대조한 논스코프** {len(p['nongoals_checked'])}개"]
    tail = ["", "**근거**"] + [f"- {_evidence_line(e, repo, links)}" for e in p["evidence"]]
    if similar:
        tail += ["", "비슷한 이슈: " + ", ".join(f"#{s}" for s in similar)]
    tail += ["", f"채택하려면 이 이슈의 `{github.PROPOSAL_LABEL}` 라벨을 떼세요 — 라벨이 붙어 있는 동안 엔진은 이 이슈를 "
             "시작하지 않습니다. 원하지 않으면 not planned 로 닫으세요: 같은 제안은 새 근거가 생길 때까지 다시 나오지 "
             "않습니다."]
    return "\n".join(out), "\n" + "\n".join(tail) + "\n"


def similar_open(gh, title, own=()):
    """Open issues sharing TRIAGE_SHARED_WORDS_MIN title words (triage's clue words), by `gh search issues`."""
    words = triage.title_words(title)
    if len(words) < defaults.TRIAGE_SHARED_WORDS_MIN:
        return []
    hits = github.search_issues(gh, words)
    mine = set(words)
    return sorted(h["number"] for h in hits if h.get("state", "").lower() == "open" and h["number"] not in own
                  and len(mine & set(triage.title_words(h.get("title")))) >= defaults.TRIAGE_SHARED_WORDS_MIN)


# --- the command ---------------------------------------------------------------------------------------------------

def switch_off(gh, name):
    """1.4.0 G1 GP7: IssuesError unless features.<name> is on in the engine settings of the default branch (read
    through GitHub — what a run starting now reads); GitHub not answering is a refusal too."""
    try:
        text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
    except github.GhError as e:
        raise IssuesError(f"features.{name} could not be read on the default branch: {e}") from None
    try:
        raw = json.loads(text) if text is not None else None
    except ValueError:
        raw = None
    if not featuresmod.enabled(raw if isinstance(raw, dict) else None, name):
        raise IssuesError(f"features.{name} is off on the default branch (.claude/guild/config.json) — no proposal "
                          "issue is made")


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _live(gh, home, repo, table, row, kind, ledger, now):
    """(ledger, the open issues of the row's label, every row's open issues together) read on GitHub — after the row's
    switch (refused when off) and the refresh of the row's ledger issues."""
    if row.get("switch"):
        switch_off(gh, row["switch"])
    ledger = refresh(gh, home, repo, ledger, row["label"], now, kind=kind)
    open_numbers = [r["number"] for r in github.open_labelled(gh, row["label"])]
    every = set(open_numbers)
    for lab in sorted({r["label"] for r in table["kinds"].values()} - {row["label"]}):
        every |= {r["number"] for r in github.open_labelled(gh, lab)}
    return ledger, open_numbers, len(every)


def _create(gh, row, p, known, text, tail, mark):
    """One issue of the row: its label and the work kind's type label when the repository has it."""
    names = [row["label"]]
    tl = (row.get("type_labels") or {}).get(p.get("work_kind"))
    if tl and tl in known:
        names.append(tl)
    github.ensure_label(gh, row["label"], known)
    return github.create_marked_issue(gh, title_of(p), text, names, mark, tail=tail)


def run(repo, n, environ, kind="goal", dry_run=False, make_gh=None, now=None, table=None, plugin_root=None):
    """The rows of one run: [{id, fp, action, why, issue?, created?}] and the counts. Proposals that do not pass
    check-proposal are listed as skipped with their codes (the run should not have them)."""
    table = table or load_table()
    if kind not in table["kinds"]:
        raise IssuesError(f"--kind {kind}: not a row of {TABLE_FILE} ({', '.join(table['kinds'])})")
    row = table["kinds"][kind]
    home = pathsmod.engine_home(environ)
    rd = evolvepr.run_dir(home, repo, n)
    if not os.path.isdir(rd):
        raise IssuesError(f"no run folder {rd} (evolve Phase 0)")
    props, checked = evolvepr.load_proposals(home, repo, n)
    bad = {r["id"]: r["problems"] for r in checked if r["problems"]}
    mine = [p for p in props if takes(row, p)]
    goals = evolvepr._read_json(os.path.join(rd, GOALS), "goals.json", required=False)
    links = evolvepr.signal_links(home, repo, n)
    now = now or _now()
    now_day = datetime.date.fromisoformat(now[:10])
    ledger = read_ledger(home, repo)
    gh = None
    if dry_run:
        open_numbers = [i for i, e in ledger.items() if e["state"] == OPEN and e.get("kind", kind) == kind]
        total = sum(1 for e in ledger.values() if e["state"] == OPEN)
    else:
        gh = (make_gh or (lambda r: github.Gh(r, env=environ, plugin_root=plugin_root)))(repo)
        ledger, open_numbers, total = _live(gh, home, repo, table, row, kind, ledger, now)
    passing = [p for p in mine if p.get("id") not in bad]
    rows = plan(passing, row, table, ledger, open_numbers, total, now_day)
    rows += [{"id": p.get("id"), "fp": fingerprint(p), "action": SKIP, "title": title_of(p),
              "why": "검사 거부 — " + ", ".join(sorted({c for c, _ in bad[p.get("id")]}))}
             for p in mine if p.get("id") in bad]
    if not dry_run and any(r["action"] == CREATE for r in rows):
        known = github.label_names(gh)
        by_id = {p.get("id"): p for p in passing}
        for r in rows:
            if r["action"] != CREATE:
                continue
            p = by_id[r["id"]]
            similar = similar_open(gh, title_of(p))
            text, tail = (health_body(p, n, links, repo, similar) if is_health_row(row)
                          else method_body(p, n, links, repo, similar) if p.get("kind") == evolvesig.METHOD_KIND
                          else body(p, n, goals, links, repo, similar))
            got = _create(gh, row, p, known, text, tail, marker_of(row, p, r["fp"], n))
            r.update(issue=got["number"], created=got["created"])
            if got["number"] not in ledger:
                line = {"event": "created", "issue": got["number"], "fp": r["fp"], "run": int(n), "kind": kind,
                        "goals": list(p.get("goals") or ()), "evidence": list(p.get("evidence") or ()),
                        "title": title_of(p), "at": now, "state": OPEN}
                if is_health_row(row):
                    line["path"] = p["path"]                    # 1.4.0 merge 1
                append(home, repo, line)
                ledger[got["number"]] = line
    return {"format": FORMAT, "kind": "evolve-issues", "repo": repo, "run": int(n), "row": kind,
            "dry_run": bool(dry_run), "switch": row.get("switch"), "rows": rows, "open": len(open_numbers),
            "made": sum(1 for r in rows if r["action"] == CREATE)}


# --- 1.4.0 merge 2: H1's health drafts (engine.py health propose) --------------------------------------------------

HEALTH_EVIDENCE = "health:{sha}:{path}"
"""The evidence id of a drafted health issue — the snapshot and the file (a declined one comes back only with new ids:
a later snapshot of the same file)."""


def draft_proposal(d, snapshot, row_kind):
    """The `issue` proposal of one H1 draft (health.issue_draft: {path, kind, title, labels, body}) — work kind
    refactor (a safety net too: both keep the behaviour), no goal, its file's path."""
    return {"id": f"{row_kind}:{d['path']}", "kind": "issue", "work_kind": defaults.HEALTH_WORK_KIND, "path": d["path"],
            "title": d["title"], "goals": [], "evidence": [HEALTH_EVIDENCE.format(sha=str(snapshot.get("sha"))[:12],
                                                                                path=d["path"])]}


def make_drafts(repo, drafts, snapshot, environ, kind="health", make_gh=None, now=None, table=None,
                plugin_root=None):
    """1.4.0 merge 2 (decision H-5, h1 §5.3–§5.4): the issues of H1's deterministic drafts through the `kind` row (a
    guild:health row) — the same device as an evolve run's: the row's switch on the default branch (off: IssuesError),
    the ledger refreshed, the duplicates, declines, `run_max` and the one open cap of every row's label together
    (total_open_max), the path's mark `<!-- guild:health path=… -->`, the row's label and type label, a `created` ledger
    line (run null, source health-propose, the snapshot). The body is the draft's own (H-5: the deterministic frame;
    the issue's analyze writes the AC). [{path, number or None, status created / exists / skipped, why}]."""
    table = table or load_table()
    if kind not in table["kinds"] or not is_health_row(table["kinds"][kind]):
        raise IssuesError(f"--kind {kind}: not a {github.HEALTH_LABEL} row of {TABLE_FILE}")
    row = table["kinds"][kind]
    home = pathsmod.engine_home(environ)
    now = now or _now()
    gh = (make_gh or (lambda r: github.Gh(r, env=environ, plugin_root=plugin_root)))(repo)
    ledger, open_numbers, total = _live(gh, home, repo, table, row, kind, read_ledger(home, repo), now)
    props = [draft_proposal(d, snapshot, kind) for d in drafts]
    rows = plan(props, row, table, ledger, open_numbers, total, datetime.date.fromisoformat(now[:10]))
    known = github.label_names(gh) if any(r["action"] == CREATE for r in rows) else set()
    out = []
    for d, p, r in zip(drafts, props, rows):
        if r["action"] != CREATE:
            out.append({"path": d["path"], "number": None, "status": "skipped", "why": r["why"]})
            continue
        first, _, rest = d["body"].partition("\n")
        mark = HEALTH_MARKER.format(path=d["path"])
        text = rest if first.strip() == mark else d["body"]          # the device writes the mark itself
        got = _create(gh, row, p, known, text, "", mark)
        if got["number"] not in ledger:
            line = {"event": "created", "issue": got["number"], "fp": r["fp"], "run": None, "kind": kind, "goals": [],
                    "evidence": p["evidence"], "title": p["title"], "at": now, "state": OPEN, "path": d["path"],
                    "source": "health-propose", "snapshot": snapshot.get("sha")}
            append(home, repo, line)
            ledger[got["number"]] = line
        out.append({"path": d["path"], "number": got["number"], "status": "created" if got["created"] else "exists",
                    "why": r["why"]})
    return out


def to_text(rep):
    lines = [f"evolve issues {rep['repo']} #{rep['run']} ({rep['row']}){' — dry-run' if rep['dry_run'] else ''}: "
             f"만듦 {rep['made']} · 건너뜀 {len(rep['rows']) - rep['made']} · 열린 제안 {rep['open']}"
             + (f" · features.{rep['switch']} 확인 안 함 (dry-run)" if rep["dry_run"] and rep.get("switch") else ""),
             "",
             "| 제안 | fingerprint | 결과 | 이슈 |", "|---|---|---|---|"]
    for r in rep["rows"]:
        issue = f"#{r['issue']}" + ("" if r.get("created", True) else " (이미 있음)") if r.get("issue") else "—"
        what = ("만들 것" if rep["dry_run"] else "만듦") if r["action"] == CREATE else r["why"]
        lines.append(f"| {evolvesig._cell(r['id'])} | `{r['fp']}` | {evolvesig._cell(what)} | {issue} |")
    return "\n".join(lines) + "\n"


# --- 1.4.0 G1 GP8: evolve outcomes ---------------------------------------------------------------------------------

def outcomes(ledger, kind, now_day, stale_days=None):
    """The adoption of a row's proposal issues from the ledger (pure): made, open (the label on), adopted (the label
    off, open), done (closed completed — adopted), declined (not planned), duplicate; adoption = (adopted + done) /
    made, decline = declined / made, the median days from the issue to the read that found it adopted, and the open
    ones nobody answered for `stale_days` days (default: the table's stale_days; G-5: the engine never closes them)."""
    stale_days = load_table()["stale_days"] if stale_days is None else stale_days
    rows = [dict(e, issue=n) for n, e in sorted(ledger.items()) if e.get("kind", "goal") == kind]
    c = {s: sum(1 for e in rows if e["state"] == s) for s in STATES}
    made = len(rows)
    days = sorted(d for d in (_days_between(e.get("at"), e.get("adopted_at")) for e in rows) if d is not None)
    stale = [e["issue"] for e in rows if e["state"] == OPEN and (_days_since(e.get("at"), now_day) or 0) >= stale_days]
    adopted = c[ADOPTED] + c[DONE]
    return {"made": made, **c, "adoption": round(adopted / made, 4) if made else None,
            "adoption_raw": f"{adopted}/{made}", "decline": round(c[DECLINED] / made, 4) if made else None,
            "days_to_adopt_median": days[len(days) // 2] if days else None, "stale": stale, "stale_days": stale_days}


def _days_between(a, b):
    try:
        return (datetime.date.fromisoformat(str(b)[:10]) - datetime.date.fromisoformat(str(a)[:10])).days
    except ValueError:
        return None


def run_outcomes(repo, environ, kind="goal", github_read=False, make_gh=None, now=None, table=None,
                 plugin_root=None):
    table = table or load_table()
    if kind not in table["kinds"]:
        raise IssuesError(f"--kind {kind}: not a row of {TABLE_FILE} ({', '.join(table['kinds'])})")
    home = pathsmod.engine_home(environ)
    now = now or _now()
    ledger = read_ledger(home, repo)
    if github_read and ledger:
        gh = (make_gh or (lambda r: github.Gh(r, env=environ, plugin_root=plugin_root)))(repo)
        ledger = refresh(gh, home, repo, ledger, table["kinds"][kind]["label"], now, kind=kind)
    got = outcomes(ledger, kind, datetime.date.fromisoformat(now[:10]), table["stale_days"])
    return {"format": FORMAT, "kind": "evolve-outcomes", "repo": repo, "row": kind, "generated_at": now,
            "github": bool(github_read), **got}


def outcomes_text(rep):
    a = "—" if rep["adoption"] is None else f"{rep['adoption']:.0%}"
    d = "—" if rep["decline"] is None else f"{rep['decline']:.0%}"
    lines = [f"evolve outcomes {rep['repo']} ({rep['row']}){'' if rep['github'] else ' — 장부만 (--github 없음)'}: "
             f"만든 이슈 {rep['made']} · 채택률 {a} ({rep['adoption_raw']}) · 거절률 {d}",
             f"  열림 {rep['open']} · 채택(열림) {rep['adopted']} · 완료 {rep['done']} · 거절 {rep['declined']} · "
             f"중복 {rep['duplicate']} · 채택까지 중앙 {rep['days_to_adopt_median'] if rep['days_to_adopt_median'] is not None else '—'}일"]
    if rep["stale"]:
        lines.append(f"  {rep['stale_days']}일+ 미응답: " + ", ".join(f"#{n}" for n in rep["stale"]))
    return "\n".join(lines) + "\n"


def add_parsers(ev, repo_type):
    x = ev.add_parser("issues", allow_abbrev=False,
                      help="1.4.0 G1: the run's proposal issues (guild:proposal) — duplicates, declines, caps, the "
                           "ledger; --dry-run makes no GitHub call")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--run", required=True, type=int, metavar="N", help="the evolve run number (its run folder)")
    x.add_argument("--kind", default="goal", metavar="K", help="the row of data/evolve/issues.json (default goal)")
    x.add_argument("--dry-run", action="store_true", help="the table only, from the ledger: no GitHub call")
    x.add_argument("--json", action="store_true", help="JSON")
    o = ev.add_parser("outcomes", allow_abbrev=False,
                      help="1.4.0 G1: what became of the proposal issues — adoption, declines, days to adoption, the "
                           "ones nobody answered (the ledger; --github reads their states first)")
    o.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    o.add_argument("--kind", default="goal", metavar="K", help="the row of data/evolve/issues.json (default goal)")
    o.add_argument("--github", action="store_true", help="read each live issue's state on GitHub first (reads only)")
    o.add_argument("--json", action="store_true", help="JSON (metrics fitness --outcomes reads it)")
    return ev


def run_cli(args, environ, out, make_gh=None, plugin_root=None):
    """engine.py evolve issues: exit 0; IssuesError (cli), GhError, a secret in what would be sent → refused (4).
    `plugin_root` = the plugin install path whose secret scanner every write goes through."""
    try:
        if args.action == "outcomes":
            rep = run_outcomes(args.repo, environ, args.kind, args.github, make_gh, plugin_root=plugin_root)
            out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else outcomes_text(rep))
            return EXIT_OK
        rep = run(args.repo, args.run, environ, args.kind, args.dry_run, make_gh, plugin_root=plugin_root)
    except (github.GhError, outbound.SecretDetected, outbound.ScanError) as e:
        out.write(f"refused: {str(e)[:500]}\n")
        return EXIT_REFUSED
    out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else to_text(rep))
    return EXIT_OK
