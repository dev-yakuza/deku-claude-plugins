"""The engine dashboard: static HTML pages drawn from the feed (`engine.py dashboard …`) — 1.3.0 D1
(v130/d1-dashboard-design.md §2, decision D-2).

The pages live in <engine home>/dashboard/ (outside every repository; folder 0700, files 0600). No server, no port,
no JavaScript: Python draws the data into the HTML, a Content-Security-Policy meta allows nothing but inline style,
and the only links are `<a href>` to GitHub (nothing is loaded from anywhere). The board, the running engines and
a running Issue's page refresh themselves every REFRESH_S seconds (meta refresh); a finished Issue's page, the
engine page and the review pages do not (reading them, the page does not jump).

`render` is pure — feed documents in, {relative path: page text} out — so a golden feed gives golden pages.
Times are the records' UTC shown in the local time zone (`offset` seconds east of UTC, None = this machine's).
"""

import argparse
import html
import json
import os
import re
import time

from . import codes, feed as feedmod, fsafe, gitops, lifecycle, llmtasks, paths as pathsmod

REFRESH_S = 10
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
DIR_NAME = "dashboard"
INDEX, ACTIVE, ENGINE, SPRINTS, FEED_JSON = "index.html", "active.html", "engine.html", "sprints.html", "feed.json"
FLOW = "flow.html"                                   # 1.4.0 F1-9: drawn only when a repository has a flow
STYLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "dashboard",
                          "style.css")
COLUMN_WORDS = {"running": "실행 중", "needs-leader": "리더 대기", "needs-human": "사람 대기", "crashed": "엔진 중단",
                "closed": "닫힘", "rolled-back": "되돌림", "in-review": "리뷰 중", "done": "끝남", "stopped": "멈춤",
                "idle": "대기"}
INBOX_WORDS = {"needs-human": "사람 판단", "needs-leader": "리더 판단", "irreversible-waiting": "비가역 변경 승인",
               "pr-open": "PR 리뷰"}
_URL = re.compile(r"https?://[^\s<>\"'`]+")
_style = None


def style():
    global _style
    if _style is None:
        with open(STYLE_FILE, encoding="utf-8") as f:
            _style = f.read()
    return _style


# --- small pieces ----------------------------------------------------------------------------------------------------

def esc(x):
    return "" if x is None else html.escape(str(x), quote=True)


def text(x):
    """A text field: escaped; an http(s) URL in it becomes a link (the only place a URL shows)."""
    if x is None:
        return ""
    out, last = [], 0
    for m in _URL.finditer(x):
        out.append(esc(x[last:m.start()]))
        out.append(f'<a href="{esc(m.group(0))}">{esc(m.group(0))}</a>')
        last = m.end()
    out.append(esc(x[last:]))
    return "".join(out)


def link(url, label):
    """`<a href>` for an https / http URL; the label alone for anything else."""
    if isinstance(url, str) and _URL.fullmatch(url):
        return f'<a href="{esc(url)}">{esc(label)}</a>'
    return esc(label)


def when(ts, offset=None):
    """A record time (UTC `…Z`) in the local time zone, `YYYY-MM-DD HH:MM`; '' for none."""
    t = feedmod.digestmod._ts_epoch(ts) if ts else None
    if t is None:
        return ""
    off = time.localtime(t).tm_gmtoff if offset is None else offset
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(t + off))


def since(ts, now_ts):
    """`3h 05m` from `ts` to `now_ts` (both UTC record times), '' when either is missing."""
    a, b = (feedmod.digestmod._ts_epoch(x) if x else None for x in (ts, now_ts))
    if a is None or b is None or b < a:
        return ""
    m = int(b - a) // 60
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def usd(x):
    return "" if x is None else f"${x:,.2f}"


def status(word, label=None):
    """A status mark: the colour bar beside its word (never colour alone)."""
    return f'<span class="st st-{esc(word)}">{esc(label or word)}</span>'


def table(head, rows, nums=()):
    th = "".join(f'<th class="num">{esc(h)}</th>' if i in nums else f"<th>{esc(h)}</th>" for i, h in enumerate(head))
    body = "".join("<tr>" + "".join(f'<td class="num">{c}</td>' if i in nums else f"<td>{c}</td>"
                                    for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>" if rows else '<p class="muted">없음</p>'


def issue_page(repo, issue):
    return f"{repo}/{issue}.html"


def review_page(repo, issue):
    return f"{repo}/{issue}-review.html"


def sprint_page(repo, tracker):
    return f"{repo}/sprint-{tracker}.html"


def gh_issue(repo, n):
    return f"https://github.com/{repo}/issues/{n}"


def page(title, body, rel, refresh, generated, offset):
    """A whole page. `rel` = the page's path below the dashboard (its links are relative to it)."""
    up = "../" * rel.count("/")
    meta = f'<meta http-equiv="refresh" content="{REFRESH_S}">\n' if refresh else ""
    nav = " ".join(f'<a href="{up}{p}">{esc(w)}</a>' for p, w in ((INDEX, "보드"), (ACTIVE, "진행 중"),
                                                                   (SPRINTS, "스프린트"), (ENGINE, "엔진")))
    return (f'<!DOCTYPE html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n{meta}'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{esc(title)}</title>\n'
            f"<style>\n{style()}</style>\n</head>\n<body>\n"
            f'<header><h1>Guild — {esc(title)}</h1><nav>{nav}</nav>'
            f'<span class="when">{esc(when(generated, offset))} 기준'
            + (f" · {REFRESH_S}초마다 새로고침" if refresh else "") + "</span></header>\n"
            f"<main>\n{body}\n</main>\n</body>\n</html>\n")


# --- the pages ---------------------------------------------------------------------------------------------------------

def _card(i, up):
    title = f"#{i['issue']} {i['title'] or ''}".strip()
    head = (f'<a href="{up}{esc(issue_page(i["repo"], i["issue"]))}">{esc(title)}</a>' if i["archived"] is None
            else esc(title) + f' <span class="muted">(되돌린 기록 {esc(i["archived"])})</span>')
    meta = [esc(i["step"] or ""), usd(i["cost"]["total"]) + (" (진행 중)" if i["cost"]["partial"] else "")]
    if i["pr"]:
        meta.append(link(i["pr"]["url"], f"PR #{i['pr']['number']}"))
    if i["stop"]:
        meta.append(esc(i["stop"]["reason"]) + (" " + esc(_nums(i["stop"].get("prerequisites")))
                                                 if i["stop"].get("prerequisites") else ""))
    tip = f' title="{esc(i["llm_story"])}"' if i.get("llm_story") else ""     # 1.3.0 L5: the story on hover
    return (f'<div class="card"{tip}><div class="t">{head}</div>'
            f'<div class="m">{" · ".join(m for m in meta if m)}</div></div>')


def index(snap, offset):
    d, gen = snap["data"], snap["generated_at"]
    days = d["engine"]["usage"]["days"]
    today = days.get(gen[:10], {}).get("total", 0.0)
    tiles = [(len(d["active"]), "실행 중 엔진"), (len(d["review_inbox"]), "리뷰 대기함"),
             (usd(today + d["engine"]["usage"]["running_partial"]), "오늘 비용 (추정, 진행 중 포함)")]
    body = ['<div class="tiles">' + "".join(f'<div class="tile"><div class="v">{esc(v)}</div>'
                                            f'<div class="k">{esc(k)}</div></div>' for v, k in tiles) + "</div>"]
    body.append("<h2>리뷰 대기함</h2>")
    body.append(table(["이슈", "이유", "PR"], [
        [f'<a href="{esc(issue_page(x["repo"], x["issue"]))}">{esc(x["repo"])}#{x["issue"]}</a>',
         status(x["why"], INBOX_WORDS.get(x["why"], x["why"])),
         (link(x["pr"]["url"], f"#{x['pr']['number']}") + f' · <a href="{esc(review_page(x["repo"], x["issue"]))}">'
          "검증 결과</a>") if x["pr"] else ""] for x in d["review_inbox"]]))
    body.append("<h2>진행 중</h2>")
    body.append(_active_table(d["active"], gen, offset, ""))
    waits = prerequisite_waits(d["issues"])
    if waits:                       # 1.5.7 P5: the Issues that wait for a prerequisite — asked nobody, not forgotten
        body.append("<h2>선행 머지 대기</h2>")
        body.append(table(["이슈", "기다리는 선행", "멈춘 뒤 갱신"], [
            [f'<a href="{esc(issue_page(i["repo"], i["issue"]))}">{esc(i["repo"])}#{i["issue"]}</a>',
             esc(_nums(i["stop"]["prerequisites"])), esc(when(i["updated_at"], offset))] for i in waits]))
    for repo in d["repos"]:
        r = repo["repo"]
        mine = [i for i in d["issues"] if i["repo"] == r]
        body.append(f'<h2 id="{esc(r)}">{esc(r)}' + (' <span class="muted">(private)</span>' if repo["private"] else "")
                    + f' <span class="muted">· 이슈 {repo["issues"]} · 실행 {repo["active"]}</span></h2>')
        lanes = []
        for col in COLUMNS:
            cards = [i for i in mine if i["column"] == col]
            if cards:
                lanes.append(f'<div class="lane"><h3>{status(col, COLUMN_WORDS[col])} {len(cards)}</h3>'
                             + "".join(_card(i, "") for i in cards) + "</div>")
        body.append('<div class="board">' + "".join(lanes) + "</div>" if lanes else '<p class="muted">이슈 없음</p>')
    if d.get("flows"):                                                  # 1.4.0 F1-9
        body.append(f'<h2>흐름 <a href="{FLOW}">(자세히)</a></h2>' + _flow_rows(d["flows"]))
    if snap["problems"]:
        body.append("<h2>읽지 못한 파일</h2>" + _problems(snap))
    if d["since"]:
        body.append(f'<p class="muted">{esc(d["since"])} 이후 바뀐 이슈와 실행 중 이슈만 보입니다.</p>')
    return page("보드", "\n".join(body), INDEX, True, gen, offset)


def _nums(nums):
    return ", ".join(f"#{n}" for n in nums or ())


def prerequisite_waits(issues):
    """1.5.7 P5: the snapshot's Issues whose stop is prerequisite-wait (feed Stop.prerequisites), the oldest update
    first."""
    got = [i for i in issues or () if (i.get("stop") or {}).get("reason") == codes.StopReason.PREREQUISITE_WAIT.value]
    return sorted(got, key=lambda i: (str(i.get("updated_at") or ""), i["repo"], i["issue"]))


COLUMNS = ("running", "needs-leader", "needs-human", "crashed", "in-review", "stopped", "idle", "done", "closed",
           "rolled-back")
"""The board's lanes, left to right (what needs a look first; every value of feed v1's closed `column` list)."""


def _problems(doc):
    return table(["어디", "무엇", "자세히"], [[esc(p["where"]), esc(p["code"]), esc(p["detail"] or "")]
                                         for p in doc["problems"]])


def _active_table(active, gen, offset, up):
    return table(["이슈", "단계", "시도", "역할", "시작", "경과", "마지막 사건"], [
        [f'<a href="{up}{esc(issue_page(a["repo"], a["issue"]))}">{esc(a["repo"])}#{a["issue"]}</a>', esc(a["step"]),
         esc(a["attempt"]), esc(a["role"]), esc(when(a["since"], offset)), esc(since(a["since"], gen)),
         esc(((a["last_event"] or {}).get("event") or "") + (" " + when(a["last_event"]["ts"], offset)
                                                             if a["last_event"] else ""))] for a in active])


def active(snap, issues, offset):
    d, gen = snap["data"], snap["generated_at"]
    body = [_active_table(d["active"], gen, offset, "")]
    for a in d["active"]:
        doc = issues.get((a["repo"], a["issue"]))
        if not doc:
            continue
        body.append(f'<h2><a href="{esc(issue_page(a["repo"], a["issue"]))}">{esc(a["repo"])}#{a["issue"]}</a> '
                    f'{esc(doc["data"]["title"] or "")}</h2>')
        body.append(_steps(doc["data"]["steps"], offset, compact=True))
    return page("진행 중", "\n".join(body), ACTIVE, True, gen, offset)


def _attempt_cells(a, offset):
    if not a:
        return ["", "", "", "", ""]
    agent = " · ".join(x for x in (a["role"], a["model"], a["effort"]) if x)
    line = a["last_line"] or {}
    last = (esc(line.get("tool") or line.get("type") or "") + (": " if line.get("text") else "")
            + text(line.get("text"))) if a["last_line"] else ""
    fk = a.get("failure_kind") or {}
    badge = ""
    if fk.get("kind") and fk["kind"] != "unknown":                     # 1.3.0 L5: why a red run failed
        badge = " " + status("fail", f"실패: {fk['kind']}" + (" (추정)" if fk.get("source") == "llm" else ""))
    if (a.get("run") or {}).get("source") == "human":                      # 1.5.0: a person ran it (1.3.0 E2)
        badge += " " + status("human", "사람 실행")
    return [status(a["state"]) + f" #{a['attempt']}" + badge, esc(agent), usd(a["cost_usd"]),
            f'<pre class="line">{last}</pre>' if last else "", f'<div class="note">{text(a["note"])}</div>']


def _overrides(o):
    """1.5.6 (E5 kind): IssueDetail.overrides (1.4.0 minor 2) — the repository contract overrides the Issue runs with."""
    parts = [f'적용 {esc(", ".join(o["applied"]) or "없음")}']
    if o["stale"]:
        parts.append(f'낡음 {esc(", ".join(o["stale"]))}')
    if o["skipped"]:
        parts.append("건너뜀 " + esc(", ".join(f'{x["id"]} ({x["reason"]})' for x in o["skipped"])))
    return (f'<p>저장소 계약 덮어쓰기: {" · ".join(parts)}'
            + (f' <span class="muted">@ {esc(o["manifest_blob"][:12])}</span>' if o["manifest_blob"] else "") + "</p>")


def _steps(steps, offset, compact=False):
    rows = []
    for s in steps:
        cells = [esc(s["id"]), status(s["status"]), esc(s["kind"] or ""), esc(s["on_fail_count"] or "")]
        cells += _attempt_cells(s["latest"], offset)[: 4 if compact else 5]
        rows.append(cells)
    head = ["단계", "상태", "종류", "on_fail", "최근 시도", "에이전트", "비용", "마지막 줄", "노트"]
    return table(head[: 8 if compact else 9], rows, nums=(6,))


def issue(doc, offset):
    d, gen = doc["data"], doc["generated_at"]
    rel = issue_page(d["repo"], d["issue"])
    up = "../" * rel.count("/")
    pr = link(d["pr"]["url"], f"PR #{d['pr']['number']}") if d["pr"] else "PR 없음"
    body = [f'<p>{status(d["column"], COLUMN_WORDS.get(d["column"], d["column"]))} · '
            f'{link(gh_issue(d["repo"], d["issue"]), "GitHub 이슈")} · {pr} · '
            f'<a href="{up}{esc(review_page(d["repo"], d["issue"]))}">검증 결과</a></p>']
    if d.get("head"):                                                   # 1.3.0 L5: deterministic, always
        body.append(f'<p class="head">{esc(d["head"])}</p>')
    story = ((d.get("llm") or {}).get("story") or {}).get("text")
    if story:
        body.append(f'<h2>경위 <span class="muted">(로컬 모델 요약 · 검사 통과)</span></h2><p class="story">{esc(story)}</p>')
    c = d["cost"]
    body.append('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="v">{esc(v)}</div><div class="k">{esc(k)}</div></div>' for v, k in (
            (usd(c["total"]) + (" …" if c["partial"] else ""), "비용 (추정)"), (usd(c["role"]), "역할"),
            (usd(c["leader"]), "리더"), (d["attempts"], "시도"), (c["warnings"], "측정 경고"))) + "</div>")
    if d["stop"]:
        q = d["question"] or {}
        body.append(f'<p>멈춤: {status(d["stop"]["status"])} {esc(d["stop"]["reason"])} @ {esc(d["stop"]["step"] or "—")}'
                    + (f' · 가능한 답: {esc(", ".join(q.get("allowed_answers") or []))}' if q.get("allowed_answers") else "")
                    + "</p>")
    p = d["procedure"] or {}
    body.append(f'<p class="muted">절차 {esc(p.get("template") or "")} {esc(p.get("template_version") or "")} · revision '
                f'{esc(p.get("revision"))} · {esc(p.get("path") or "")} @ {esc((p.get("commit") or "")[:12])} · '
                f'{esc(d["mode"] or "")} · 시작 {esc(when(d["created_at"], offset))} · 갱신 {esc(when(d["updated_at"], offset))}'
                + (f' · 스프린트 #{d["sprint"]}' if d["sprint"] else "") + "</p>")
    if d.get("human_runs"):                                               # 1.5.0 minor 3 (1.3.0 E2)
        body.append(f'<p>{status("human", "사람 실행")} 사람이 돌린 증거 실행 {esc(d["human_runs"])}번</p>')
    if d.get("overrides"):                                                # 1.4.0 minor 2 (P9, features.repo-contracts)
        body.append(_overrides(d["overrides"]))
    body.append("<h2>단계</h2>" + _steps(d["steps"], offset))
    body.append("<h2>리더 결정</h2>" + table(["상황", "답", "이유", "단계", "비용"], [
        [esc(x["situation"]), esc(x["answer"] or (f"답 없음 ({x['failed']})" if x["failed"] else "")), esc(x["reason"]),
         esc(x["step"] or ""), usd(x["cost_usd"])] for x in d["leader_calls"]], nums=(4,)))
    irr = d["irreversible"]
    if irr:
        waiting = [json.dumps(w, sort_keys=True) for w in irr["waiting"]]
        body.append("<h2>비가역 변경</h2>" + table(["종류", "수준", "코드·경로", "단계", ""], [
            [esc(x["category"]), esc(x["level"]), esc(x["code"] or x["path"]), esc(x["step"]),
             status("needs-human", "사람 승인 대기") if json.dumps(x, sort_keys=True) in waiting else ""]
            for x in irr["detected"]]))
    if d["included_fixes"]:
        body.append("<h2>포함한 고침</h2>" + table(["id", "종류", "찾은 단계", "고친 단계", "판정"], [
            [esc(x["id"]), esc(x["kind"]), esc(x["from_step"]), esc(x["handled_by"]), esc(x["verdict"] or "")]
            for x in d["included_fixes"]]))
    if d["followups"]:
        body.append("<h2>후속 이슈</h2>" + table(["key", "종류", "처리", "이슈"], [
            [esc(x["key"]), esc(x["kind"]), esc(x["disposition"]),
             link(gh_issue(d["repo"], x["number"]), f"#{x['number']}") if x["number"] else ("dry run" if x["dry_run"] else "")]
            for x in d["followups"]]))
    if d["requests"]:
        body.append("<h2>단계 요청</h2>" + table(["요청한 단계", "op", "단계", "계기", "결과", "이유"], [
            [esc(x["from_step"]), esc(x["op"]), esc(x["step"]), esc(x["trigger"]), esc(x["outcome"]), esc(x["reason"] or "")]
            for x in d["requests"]]))
    if d["security_findings"]:
        body.append(f'<p>보안 발견 {d["security_findings"]["count"]}줄 — 본문은 <code>/gld status {d["issue"]}</code> 로만 봅니다.</p>')
    body.append(f"<h2>최근 사건 {len(d['events'])}</h2>" + table(["시각", "사건", "누가", "단계", "시도", "변화", "코드"], [
        [esc(when(e["ts"], offset)), esc(e["event"]), esc(e["who"] or ""), esc(e["step"] or ""), esc(e["attempt"] or ""),
         esc(f"{e['from']} → {e['to']}" if e["from"] or e["to"] else ""), esc(e["code"] or "")]
        for e in reversed(d["events"])]))
    if d["features"]:
        on = [k for k, v in d["features"].items() if v["on"]]
        body.append(f'<p class="muted">켜진 스위치 (base 커밋): {esc(", ".join(on) or "없음")}</p>')
    if doc["problems"]:
        body.append("<h2>읽지 못한 파일</h2>" + _problems(doc))
    title = f"{d['repo']}#{d['issue']} {d['title'] or ''}".strip()
    return page(title, "\n".join(body), rel, d["running"], gen, offset)


NO_VERDICT = (codes.CheckFailedReason.EVIDENCE_ENV_FAILED.value, codes.CheckFailedReason.EVIDENCE_NOT_COLLECTED.value)
"""The Evidence.outcome values that judge nothing: the environment did not start, the files were not collected."""


def _evidence_mark(e):
    """1.5.0: the exit cell of an evidence row from its `outcome` — pass, fail, or the neutral `env` for a run that gave
    no verdict (it was drawn as a failure); the engine's own reason stands beside the exit code. No outcome: the exit
    code alone, as before. 1.5.6: no exit code (no facts yet — the run has not ended or wrote none) is `—`, and with no
    outcome either it is the neutral `no-facts` (it was a red `None`)."""
    o, rc = e["outcome"], e["exit_code"]
    label = "—" if rc is None else str(rc)
    if o is None:
        return status("no-facts" if rc is None else "pass" if rc == 0 else "fail", label)
    if o not in ("green", "red", "timed-out"):
        label += f" · {o}"
    return status("pass" if o == "green" else "env" if o in NO_VERDICT else "fail", label)


def _gate_mark(answer):
    """The done gate's answer: approve passes, any other answer fails; no answer (a result without one) is the neutral
    `—` (1.5.6: it was a red `fail`, the E4 kind — a value the records do not have drawn as a failure)."""
    return status("no-facts", "—") if answer is None else status("pass" if answer == "approve" else "fail", answer)


COMMENT_WORDS = (("tracking_strong", "이슈·티켓 참조"), ("tracking_weak", "약한 참조"), ("commented_out", "주석 처리한 코드"),
                 ("suppressions", "검사 끄기"), ("suppressions_without_reason", "이유 없는 검사 끄기"), ("todo", "TODO"),
                 ("todo_unlinked", "링크 없는 TODO"))


def _comments(c):
    """1.5.6 (E5 kind): Disclosure.comments (1.5.0 minor 3) — the comments the branch adds, counted per part (code /
    test), never which lines; a failed measurement says so."""
    if c["status"] != "ok" or not (c["prod"] or c["test"]):
        return f'<p>더한 주석: <span class="muted">세지 못함 ({esc(c["status"])})</span></p>'
    return "<h3>더한 주석</h3>" + table(["", "코드", "테스트"], [
        [esc(w), esc((c["prod"] or {}).get(k, "")), esc((c["test"] or {}).get(k, ""))] for k, w in COMMENT_WORDS],
        nums=(1, 2))


def review(doc, offset):
    d, gen = doc["data"], doc["generated_at"]
    rel = review_page(d["repo"], d["issue"])
    up = "../" * rel.count("/")
    body = [f'<p><a href="{up}{esc(issue_page(d["repo"], d["issue"]))}">이슈 상세</a> · '
            + (link(d["pr"]["url"], f"PR #{d['pr']['number']}") if d["pr"] else "PR 없음")
            + f' · 결과 {esc(d["outcome"] or "진행 중")} · 비용 {usd(d["cost"]["total"])} (추정)</p>']
    body.append("<h2>증거 실행</h2>" + table(["단계", "시도", "명령", "명령줄", "exit", "시간 초과"], [
        [esc(e["step"]), esc(e["attempt"]), esc(e["command"]), f"<code>{text(e['cmd'])}</code>" if e["cmd"] else "",
         _evidence_mark(e), "예" if e["timed_out"] else ""]
        for e in d["evidence"]]))
    m = d["mutations"]
    body.append("<h2>뮤테이션</h2>" + (table(["HEAD", "죽음", "살아남음", "그 밖"], [
        [esc(m["head"][:12]), esc(m["killed"]), esc(m["survived"]), esc(m["other"])]], nums=(1, 2, 3)) if m
        else '<p class="muted">기록 없음</p>'))
    body.append("<h2>리뷰 판정</h2>" + table(["단계", "역할", "판정", "점검", "노트"], [
        [esc(v["step"]), esc(v["role"] or ""), status(v["verdict"] or v["status"] or "—"),
         esc(", ".join(f"{c['id']} {c['result']}" for c in v["checks"])), f'<div class="note">{text(v["note"])}</div>']
        for v in d["reviews"]]))
    g = d["done_gate"]
    body.append("<h2>완료 관문</h2>" + (f'<p>{_gate_mark(g["answer"])} '
                                    f'{esc(g["reason"])}</p><div class="note">{text(g["note"])}</div>' if g
                                    else '<p class="muted">아직 없음</p>'))
    disc = d["disclosure"]
    body.append(f'<p>예외 신고: {"신고 " + str(disc["declared"]) + " · 미신고 " + str(disc["undeclared"]) if disc else "기록 없음"}'
                f' · 허락된 테스트 변경 {d["tests_changed_allowed"]}'
                + (f' · 보안 발견 {d["security_findings"]["count"]}줄' if d["security_findings"] else "") + "</p>")
    if disc and disc.get("comments"):                                     # 1.5.0 minor 3 (1.3.0 C1)
        body.append(_comments(disc["comments"]))
    body.append(f"<h2>바뀐 파일 {len(d['changed_files'])}</h2>" + table(["경로", "변경"], [
        [f"<code>{esc(c['path'])}</code>", esc(c["change"] or "")] for c in d["changed_files"]]))
    if doc["problems"]:
        body.append("<h2>읽지 못한 파일</h2>" + _problems(doc))
    title = f"검증 결과 {d['repo']}#{d['issue']} {d['title'] or ''}".strip()
    return page(title, "\n".join(body), rel, False, gen, offset)


def engine(snap, offset):
    d, gen = snap["data"], snap["generated_at"]
    e = d["engine"]
    days = e["usage"]["days"]
    t = feedmod.digestmod._ts_epoch(gen) or 0
    def total(n):
        return sum(v["total"] for k, v in days.items() if k >= time.strftime("%Y-%m-%d", time.gmtime(t - (n - 1) * 86400)))
    body = ['<div class="tiles">' + "".join(
        f'<div class="tile"><div class="v">{esc(v)}</div><div class="k">{esc(k)}</div></div>' for v, k in (
            (usd(total(1)), "오늘 (끝난·멈춘 이슈)"), (usd(total(7)), "7일"), (usd(total(30)), "30일"),
            (usd(e["usage"]["running_partial"]), "실행 중 이슈 (부분)"))) + "</div>"]
    body.append('<p class="muted">비용은 CLI 가 낸 API 환산 추정입니다(구독 청구와 다름). 날짜는 UTC.</p>')
    peak = max([v["total"] for v in days.values()] or [0]) or 1
    order = [time.strftime("%Y-%m-%d", time.gmtime(t - k * 86400)) for k in range(feedmod.USAGE_DAYS - 1, -1, -1)]
    body.append('<div class="bars" role="img" aria-label="최근 30일 하루 비용">' + "".join(
        f'<span style="height:{round(100 * days.get(day, {}).get("total", 0) / peak)}%" '
        f'title="{esc(day)} {esc(usd(days.get(day, {}).get("total", 0)))}"></span>' for day in order) + "</div>")
    body.append(table(["날짜", "합계", "역할", "리더"], [[esc(k), usd(v["total"]), usd(v["role"]), usd(v["leader"])]
                                                  for k, v in sorted(days.items(), reverse=True)], nums=(1, 2, 3)))
    q = e["usage"]["quota"]
    body.append(f'<p>할당량 대기: {esc(when(q["until"], offset)) + " 까지 (" + esc(q["source"]) + ")" if q else "없음"} · '
                f'무거운 작업 잠금: {"잡힘" if e["heavy_run"]["held"] else "없음" if e["heavy_run"]["held"] is False else "모름"}</p>')
    body.append(f"<p>{local_llm_line(e.get('local_llm'))}</p>")
    body.append("<h2>요약 장부 (digest)</h2>" + table(["저장소", "이슈", "결과별", "자동", "사람 실행", "멈춤 이유 상위", "비용", "깨진 줄"], [
        [esc(r), esc(s["issues"]["count"]), esc(", ".join(f"{k} {v}" for k, v in sorted(s["issues"]["by_outcome"].items()))),
         esc(s["issues"]["automated"]), esc(s["issues"]["human_runs"]), esc(", ".join(f"{a} {b}" for a, b in s["issues"]["stop_reasons"])),
         usd(s["issues"]["cost"]["total"]), esc(s["broken"])] for r, s in sorted(e["digest"].items())], nums=(1, 3, 4, 6, 7)))
    body.append("<h2>엔진 사고 (incidents)</h2>" + table(["서명", "종류", "횟수", "마지막", "어디", "고침"], [
        [esc(i["signature"]), esc(i["kind"]), esc(i["count"]), esc(when(i["last_seen"], offset)),
         esc(f"{i['last']['repo'] or ''}#{i['last']['issue'] or i['last']['tracker'] or ''} {i['last']['step'] or ''}"),
         status("fail" if i["fix_status"] == "recurred" else "pass" if i["fix_status"] == "fixed" else "waiting",
                i["fix_status"])] for i in e["incidents"]], nums=(2,)))
    rows = []
    for repo in d["repos"]:
        feats = repo["features"]
        rows.append([esc(repo["repo"]),
                     esc(", ".join(k for k, v in (feats or {}).items() if v["on"])) if feats is not None else "읽지 못함",
                     esc(", ".join(f"{k} ({v['reason']})" for k, v in (feats or {}).items() if v["reason"].startswith(("needs", "not")))),
                     esc(", ".join(repo["features_unknown"])),
                     esc(f"#{repo['features_from']['issue']} @ {repo['features_from']['base_sha'][:12]}")
                     if repo["features_from"] else ""])
    body.append("<h2>스위치</h2>" + table(["저장소", "켜짐", "효과 없음", "모르는 이름", "어디서"], rows))
    return page("엔진", "\n".join(body), ENGINE, False, gen, offset)


def local_llm_line(x):
    """The engine page's 「로컬 모델」 line (1.3.0 L5): on / off, the model, today's calls, the fallback share, the last
    failure code — from the feed (llm.json and calls.jsonl; the server is never asked)."""
    if not x or not x.get("enabled"):
        return "로컬 모델: 꺼짐"
    parts = ["로컬 모델: 켜짐", esc(x.get("model") or ""), f"오늘 호출 {esc(x.get('calls_today', 0))}"]
    if x.get("fallback_rate") is not None:
        parts.append(f"대체 {round(100 * x['fallback_rate'])}%")
    if x.get("last_code"):
        parts.append(f"마지막 오류 {esc(x['last_code'])}")
    return " · ".join(p for p in parts if p)


def sprints(snap, offset):
    d, gen = snap["data"], snap["generated_at"]
    body = [table(["스프린트", "run", "상태", "멤버", "비용", "할당량 대기"], [
        [f'<a href="{esc(sprint_page(s["repo"], s["tracker"]))}">{esc(s["repo"])}#{s["tracker"]}</a>', esc(s["run"]),
         status("running" if s["running"] else s["state"] or "—", (s["state"] or "—") + (" · 감독 실행 중" if s["running"] else "")),
         esc(" · ".join(f"{k} {v}" for k, v in s["members"].items() if v)), usd(s["cost_usd"]),
         esc(when(s["quota_reset_at"], offset))] for s in d["sprints"]], nums=(4,))]
    return page("스프린트", "\n".join(body), SPRINTS, any(s["running"] for s in d["sprints"]), gen, offset)


def sprint(doc, offset):
    d, gen = doc["data"], doc["generated_at"]
    rel = sprint_page(d["repo"], d["tracker"])
    up = "../" * rel.count("/")
    s = d["sprint"] or {}
    bc = s.get("base_check") or {}
    body = [f'<p>{link(gh_issue(d["repo"], d["tracker"]), "트래커 이슈")} · run {esc(s.get("run"))} · '
            f'{status("running" if d["running"] else s.get("state") or "—", s.get("state") or "기록 없음")}'
            + (f' ({esc(s.get("halt"))})' if s.get("halt") else "")
            + (" · 감독 실행 중" if d["running"] else "")
            + f' · 시작 {esc(when(s.get("started"), offset))}' + (f' · 끝 {esc(when(s.get("ended"), offset))}' if s.get("ended") else "")
            + (f' · base {esc((bc.get("sha") or "")[:12])} {"녹색" if bc.get("ok") else "빨강"}' if bc else "") + "</p>"]
    if d.get("head"):                                                   # 1.3.0 L9: deterministic, always
        body.append(f'<p class="head">{esc(d["head"])}</p>')
    story = ((d.get("llm") or {}).get("story") or {}).get("text")
    if story:
        body.append(f'<h2>경위 <span class="muted">(로컬 모델 요약 · 검사 통과)</span></h2><p class="story">{esc(story)}</p>')
    body.append(table(["멤버", "결과", "막힘", "멈춤", "단계", "PR", "비용"], [
        [f'<a href="{up}{esc(issue_page(d["repo"], m["issue"]))}">#{m["issue"]}</a>',
         status(m["outcome"] or ("running" if (m["engine"] or {}).get("running") else "waiting"),
                m["outcome"] or ("실행 중" if (m["engine"] or {}).get("running") else "기다림")),
         esc((m["block"] or "") + (f" (#{m['cause']})" if m["cause"] else "")),
         esc(m["stop_reason"] or ((m["engine"] or {}).get("stop") or {}).get("reason") or ""),
         esc((m["engine"] or {}).get("step") or ""),
         link(f"https://github.com/{d['repo']}/pull/{m['pr']}", f"#{m['pr']}") + (" (draft)" if m["draft"] else "")
         if m["pr"] else "", usd(m["cost_usd"])] for m in d["members"]], nums=(6,)))
    if doc["problems"]:
        body.append("<h2>읽지 못한 파일</h2>" + _problems(doc))
    return page(f"스프린트 {d['repo']}#{d['tracker']}", "\n".join(body), rel, d["running"], gen, offset)


FLOW_WAIT_WORDS = {"window": "창 밖", "quota": "할당량", "base": "base 빨강", "merge": "머지 대기", "human": "사람 답",
                   "idle": "빈 줄"}


def _flow_state(f):
    word = f["state"] or "—"
    label = word + (f":{f['halt']}" if f["halt"] else "") + (f":{f['finish']}" if f["finish"] else "")
    if f["waiting_for"]:
        label += f" ({FLOW_WAIT_WORDS.get(f['waiting_for'], f['waiting_for'])})"
    return status("running" if f["running"] and not f["waiting_for"] else
                  "waiting" if f["waiting_for"] else word, label + (" · 감독 실행 중" if f["running"] else ""))


def _flow_rows(flows):
    return table(["저장소", "run", "상태", "실행 중", "완료", "멈춤", "비용"], [
        [esc(f["repo"]) + f' <span class="muted">#{esc(f["tracker"])}</span>', esc(f["run"]), _flow_state(f),
         esc(f"#{f['current']['issue']}" + (f" {f['current']['step']}" if f["current"]["step"] else ""))
         if f["current"] else "", esc(f["counts"]["done"] + f["counts"]["closed"]), esc(f["counts"]["stopped"]),
         usd(f["spent_usd"])] for f in flows], nums=(6,))


ADJUST_WORDS = {"applied": "적용 (재는 중)", "kept": "유지", "inconclusive": "유지 (판단 못 함)", "reverted": "되돌림",
                "pinned": "사람이 정한 값으로", "suggested": "제안만"}
KNOB_WORDS = {"max_open_prs": "머지 대기 PR 상한", "max_human_waits": "사람 답 대기 상한", "every": "체크포인트 간격",
              "maintenance_share": "유지보수 몫"}


def _auto(f, knob):
    """1.5.0 item 1: " 자동" beside a cap whose value now is a checkpoint's adjustment."""
    last = next((a for a in reversed(f["adjustments"]) if a["knob"] == knob and a["state"] != "suggested"), None)
    return " · 자동" if last and last["state"] in ("applied", "kept", "inconclusive") else ""


def _gauge(label, n, cap, fmt=str):
    """One cap as a bar beside its numbers (never colour alone): n / cap."""
    if n is None or not cap:
        return f'<div class="gauge"><span class="k">{esc(label)}</span> {esc(fmt(n) if n is not None else "?")}</div>'
    pct = max(0, min(100, round(100 * n / cap)))
    word = "fail" if n >= cap else "waiting" if pct >= 67 else "pass"
    return (f'<div class="gauge"><span class="k">{esc(label)}</span> {status(word, f"{fmt(n)} / {fmt(cap)}")}'
            f' <span class="muted">{pct}%</span></div>')


def _maintenance(f):
    """1.5.6 E5: FlowSummary.maintenance (1.5.0 item 2) — the dependency share as a gauge, the security Issues open and
    the rolling dependency Issue, as the queue and the collector last wrote them in flow.json."""
    m = f["maintenance"]
    rest = [f'보안 열린 이슈 {esc(m["security_open"])}' if m["security_open"] is not None else "",
            "의존성 묶음 " + link(gh_issue(f["repo"], m["deps_issue"]), f"#{m['deps_issue']}") if m["deps_issue"] else ""]
    return (f'<h3>유지보수</h3><div class="tiles">{_gauge("유지보수 몫" + _auto(f, "maintenance_share"), m["share_used"], m["share_max"])}'
            f'</div><p>{" · ".join(x for x in rest if x) or "보안 열린 이슈·의존성 묶음 기록 없음"}</p>')


AFTERCARE_WORDS = {"merged": "머지됨", "changes-requested": "변경 요청", "review-comment": "리뷰 댓글",
                   "ci-failed": "CI 실패", "human-wait": "사람 대기", "write-failed": "쓰기 실패",
                   "long-prerequisite-wait": "선행 대기 7일+"}


def _aftercare(repo, a, offset):
    """1.5.6 G7: the flow's work after its pull requests (FlowSummary.aftercare) — one line and the last notifications."""
    line = (f"감시 중 PR {esc(a['watched'])} · 머지 {esc(a['merged'])} · 흐름이 닫은 이슈 {esc(a['issues_closed'])}"
            f" · GitHub 가 닫음 {esc(a['github_closed'])} · 다시 열려 둠 {esc(a['reopened_left'])}"
            f" · 뗀 라벨 {esc(a['labels_removed'])}"
            + (f" · 못 보낸 알림 {esc(a['pending'])}" if a["pending"] else "")
            + (f" · 오류 {esc(a['errors'])}" if a["errors"] else "")
            + f' · <span class="muted">마지막 확인 {esc(when(a["last_tick"], offset))}</span>')
    rows = [[esc(AFTERCARE_WORDS.get(e["kind"], e["kind"])),
             link(gh_issue(repo, e["issue"]), f"#{e['issue']}") if e["issue"] else "",
             link(f"https://github.com/{repo}/pull/{e['pr']}", f"#{e['pr']}") if e["pr"] else "",
             esc(when(e["at"], offset))] for e in reversed(a["recent"])]
    return "<h3>PR 뒤 뒷정리</h3>\n<p>" + line + "</p>" + ("\n" + table(["알림", "이슈", "PR", "언제"], rows) if rows else "")


def flow(snap, extras, offset):
    """1.4.0 F1-9 (§6): flow.html — per repository the state line, the three caps (open engine PRs, stops waiting for a
    person, the budget), the queue, the recent items, the checkpoints and the waits by reason."""
    d, gen = snap["data"], snap["generated_at"]
    body = []
    for f in d.get("flows") or ():
        x = extras.get(f["repo"]) or {"items": [], "checkpoints": []}
        body.append(f'<h2 id="{esc(f["repo"])}">{esc(f["repo"])} · {link(gh_issue(f["repo"], f["tracker"]), "트래커")}'
                    f' · run {esc(f["run"])}</h2>')
        body.append(f"<p>{_flow_state(f)}"
                    + (f' · 실행 중 #{esc(f["current"]["issue"])} {esc(f["current"]["step"] or "")}' if f["current"] else "")
                    + f' · 체크포인트 {esc(f["segment"])} (남은 {esc(f["until_checkpoint"])})'
                    + (" · evolve 할 때 됨" if f["evolve_due"] else "")
                    + (f' · 할당량 리셋 {esc(when(f["quota_reset_at"], offset))}' if f["quota_reset_at"] else "") + "</p>")
        body.append('<div class="tiles">' + _gauge("머지 대기 PR" + _auto(f, "max_open_prs"), f["open_prs"], f["max_open_prs"])
                    + _gauge("사람 답 대기" + _auto(f, "max_human_waits"), f["human_waits"], f["max_human_waits"])
                    + _gauge("예산", f["spent_usd"], f["max_usd"], usd) + "</div>")
        if f.get("maintenance"):                                            # 1.5.0 item 2 (features.maintenance)
            body.append(_maintenance(f))
        body.append(f"<h3>줄 ({esc(when(f['queue_at'], offset))})</h3>")
        body.append(table(["순서", "이슈", "순위", "할 일"], [
            [esc(i), link(gh_issue(f["repo"], q["issue"]), f"#{q['issue']}"), esc(q["rank"]), esc(q["action"])]
            for i, q in enumerate(f["queue"], 1)], nums=(0,)))
        if f["skipped"]:
            body.append(table(["건너뜀", "이유", "언제까지"], [
                [link(gh_issue(f["repo"], q["issue"]), f"#{q['issue']}"), esc(q["reason"]), esc(when(q["until"], offset))]
                for q in f["skipped"]]))
        body.append("<h3>최근 항목</h3>")
        body.append(table(["이슈", "run", "할 일", "결과", "멈춤", "PR", "비용", "끝"], [
            [f'<a href="{esc(issue_page(f["repo"], i["issue"]))}">#{esc(i["issue"])}</a>', esc(i["run"]),
             esc(i["action"]), status(i["outcome"] or "running", (i["outcome"] or "—")
                                      + (f" ({i['block']})" if i["block"] else "")),
             esc(i["stop_reason"] or ""),
             link(f"https://github.com/{f['repo']}/pull/{i['pr']}", f"#{i['pr']}") if i["pr"] else "",
             usd(i["cost_usd"]), esc(when(i["ended"], offset))] for i in reversed(x["items"])], nums=(6,)))
        body.append("<h3>체크포인트</h3>")
        body.append(table(["구간", "닫힘", "결과", "비용", "evolve"], [
            [esc(c["segment"]), esc(when(c["closed_at"], offset)),
             esc(" · ".join(f"{k} {v}" for k, v in c["counts"].items())), usd(c["cost_usd"]),
             "할 때 됨" if c["evolve_due"] else ""] for c in x["checkpoints"]], nums=(3,)))
        if f["adjustments"]:                                                # 1.5.0 item 1 (features.retro-tune)
            body.append("<h3>엔진이 바꾼 상한</h3>")
            body.append(table(["무엇", "바꿈", "지금", "언제"], [
                [esc(KNOB_WORDS.get(a["knob"], a["knob"])), esc(f"{a['from']} → {a['to']}"),
                 esc(ADJUST_WORDS.get(a["state"], a["state"])), esc(when(a["at"], offset))]
                for a in reversed(f["adjustments"])]))
        if f.get("aftercare"):                                              # 1.5.6 G7 (features.flow-aftercare)
            body.append(_aftercare(f["repo"], f["aftercare"], offset))
        body.append("<h3>대기 사유별 시간</h3>")
        body.append(table(["사유", "분"], [[esc(FLOW_WAIT_WORDS.get(k, k)), esc(int(v // 60))]
                                         for k, v in f["waits"].items()], nums=(1,)))
    return page("흐름", "\n".join(body) or '<p class="muted">흐름 없음</p>', FLOW,
                any(f["running"] for f in d.get("flows") or ()), gen, offset)


def render(snap, issues=None, reviews=None, sprint_docs=None, offset=None, only=None, flow_extras=None):
    """{relative path: page text} of the feed documents: `snap` (feed snapshot), `issues` / `reviews` {(repo, N):
    feed issue / review}, `sprint_docs` {(repo, T): feed sprint}. `only` = the Issue keys whose pages to draw
    (None: every one given); the board, active, engine and sprint pages are always drawn."""
    issues, reviews, sprint_docs = issues or {}, reviews or {}, sprint_docs or {}
    out = {INDEX: index(snap, offset), ACTIVE: active(snap, issues, offset), ENGINE: engine(snap, offset),
           SPRINTS: sprints(snap, offset)}
    for key, doc in issues.items():
        if only is None or key in only:
            out[issue_page(*key)] = issue(doc, offset)
    for key, doc in reviews.items():
        if only is None or key in only:
            out[review_page(*key)] = review(doc, offset)
    for key, doc in sprint_docs.items():
        out[sprint_page(*key)] = sprint(doc, offset)
    if snap["data"].get("flows"):                                       # 1.4.0 F1-9
        out[FLOW] = flow(snap, flow_extras or {}, offset)
    return out


# --- writing ---------------------------------------------------------------------------------------------------------

EXIT_OK, EXIT_USAGE, EXIT_REFUSED = feedmod.EXIT_OK, feedmod.EXIT_USAGE, feedmod.EXIT_REFUSED
LOCK, WATCH_LOG, WATCH_RC = "lock", "watch.log", "watch.rc"


def default_out(home):
    return os.path.join(home, DIR_NAME)


def out_dir(home, out=None):
    """The dashboard folder: --out (resolved) or <home>/dashboard. Refused inside the records."""
    path = os.path.realpath(os.path.abspath(os.path.expanduser(out))) if out else default_out(home)
    records = os.path.realpath(os.path.join(home, "records"))
    if path == records or path.startswith(records + os.sep):
        raise feedmod.Refused(f"the dashboard is not written inside the engine records: {path}")
    return path


class Builder:
    """Draws and writes the pages of one dashboard folder. It keeps a feed Snapshot (an Issue is read again only
    when its files changed) and what it wrote (a page is written again only when its text changed)."""

    def __init__(self, home, out, environ=None, repos_only=None, plugin_root=None, offset=None, stage=None):
        self.home, self.out, self.environ = home, out, dict(environ or {})
        self.plugin_root, self.offset, self.stage, self.repos_only = plugin_root, offset, stage, repos_only
        self.snap = feedmod.Snapshot(home, environ, True, repos_only, None, plugin_root, stage)
        self.written = {}                                    # relative path → the bytes last written
        self.drawn = set()                                   # the Issue keys whose pages exist
        self.llm_seen = {}                                   # 1.3.0 L5: cache entry → stat at the last round
        self.spawn = None                                    # 1.3.0 L6: tests replace lifecycle.spawn_detached
        self.live = True                                     # an engine or a sprint ran at the last round

    def root(self):
        return self.home if self.out.startswith(self.home + os.sep) else None

    def build(self, now=None):
        """One round: the snapshot, the pages of the Issues that changed (all on the first round) and the board,
        active, engine and sprint pages; writes what differs. Returns (snapshot document, [written paths])."""
        doc, details = self.snap.build(now)
        touched = llm_touched(self.home, self.llm_seen) if doc["data"]["engine"]["local_llm"]["enabled"] else set()
        keys = {(d["summary"]["repo"], d["summary"]["issue"]) for d in details.values()
                if d["summary"]["archived"] is None and (d["changed"] or
                                                         (d["summary"]["repo"], d["summary"]["issue"]) not in self.drawn
                                                         or (d["summary"]["repo"], d["summary"]["issue"]) in touched)}
        issues, reviews = {}, {}
        for repo, n in sorted(keys):
            issues[(repo, n)] = feedmod.issue_doc(self.home, repo, n, self.environ, True, "latest", now,
                                                  self.plugin_root, self.stage)
            reviews[(repo, n)] = feedmod.review_doc(self.home, repo, n, self.environ, True, now, self.plugin_root,
                                                    self.stage)
        for a in doc["data"]["active"]:                     # active.html shows every running Issue's steps
            key = (a["repo"], a["issue"])
            if key not in issues:
                issues[key] = feedmod.issue_doc(self.home, *key, self.environ, True, "latest", now, self.plugin_root,
                                                self.stage)
        switches = {row["repo"]: feedmod.llm_switch(row["features"]) for row in doc["data"]["repos"]}
        sprint_docs = {(s["repo"], s["tracker"]): feedmod.sprint_doc(self.home, s["repo"], s["tracker"], self.environ,
                                                                     now, self.plugin_root, switches.get(s["repo"]))
                       for s in doc["data"]["sprints"]}
        flow_extras = {f["repo"]: feedmod.flow_extra(self.home, f["repo"], self.environ)
                       for f in doc["data"].get("flows") or ()}
        pages = render(doc, issues, reviews, sprint_docs, self.offset, flow_extras=flow_extras)
        pages[FEED_JSON] = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
        self.drawn |= keys
        return doc, self.write(pages)

    def write(self, pages):
        root = self.root()
        fsafe.make_dirs(self.out, root=root)
        if self.out == default_out(self.home):
            os.chmod(self.out, 0o700)
        done = []
        for rel, txt in sorted(pages.items()):
            data = txt.encode("utf-8")
            path = os.path.join(self.out, *rel.split("/"))
            if self.written.get(rel) == data and os.path.exists(path):
                continue
            fsafe.make_dirs(os.path.dirname(path), root=root)
            fsafe.write_bytes(path, data, root=root, mode=0o600)
            self.written[rel] = data
            done.append(rel)
        return done


def watcher(out):
    """The live dashboard watcher {pid, started, path} of a dashboard folder, or None."""
    try:
        return lifecycle._live_holder((os.path.join(out, LOCK),))
    except (fsafe.UnsafePath, OSError):
        return None


# --- watch -------------------------------------------------------------------------------------------------------------

WATCH_INTERVAL_S = 5
IDLE_EXIT_MIN = 30
EXIT_LOCKED = 3
"""dashboard watch: another watcher keeps this folder (its lock is held by a live process)."""


def home_fingerprint(home, repos_only=None):
    """What a watcher compares every tick — stat only, nothing read: every Issue folder's state.json, log.jsonl and
    lock, each sprint's sprint.json and lock, each digest.jsonl and the incidents."""
    out = []
    for repo in feedmod.repos(home, set(repos_only) if repos_only else None):
        for folder, n, archived in feedmod.issue_folders(home, repo):
            out.append((repo, n, archived, feedmod.folder_fingerprint(folder)))
        root = pathsmod.repo_records(home, repo)
        out.append((repo, "digest", feedmod._stat(os.path.join(root, pathsmod.DIGEST_FILE))))
        sprints = os.path.join(root, "sprints")
        for t in sorted(os.listdir(sprints)) if os.path.isdir(sprints) else ():
            out.append((repo, "sprint", t, feedmod._stat(os.path.join(sprints, t, "sprint.json")),
                        feedmod._stat(os.path.join(sprints, t, "lock"))))
    inc = os.path.join(home, pathsmod.INCIDENTS_DIR)
    for slug in sorted(os.listdir(inc)) if os.path.isdir(inc) else ():
        out.append(("incident", slug, feedmod._stat(os.path.join(inc, slug, pathsmod.INCIDENT_FILE))))
    return out + llm_fingerprint(home)


def llm_fingerprint(home):
    """1.3.0 L5: the local model's files a page shows — llm.json, calls.jsonl and each cache folder (its mtime moves
    when the worker writes an entry); nothing when there is no llm.json (stat only)."""
    if not os.path.exists(llmtasks.config_path(home)):
        return []
    out = [("llm", "config", feedmod._stat(llmtasks.config_path(home))),
           ("llm", "calls", feedmod._stat(os.path.join(llmtasks.llm_dir(home), llmtasks.CALLS_FILE)))]
    for d in cache_dirs(home):
        out.append(("llm", d, feedmod._stat(d)))
    return out


def cache_dirs(home):
    """<home>/llm/cache/<task>/<owner>/<repo> folders (no link followed)."""
    root = os.path.join(llmtasks.llm_dir(home), llmtasks.CACHE_DIR)
    out = []
    for task in sorted(os.listdir(root)) if os.path.isdir(root) else ():
        for owner in _subdirs(os.path.join(root, task)):
            for name in _subdirs(os.path.join(root, task, owner)):
                out.append(os.path.join(root, task, owner, name))
    return out


def _subdirs(d):
    try:
        return sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))
                      and not os.path.islink(os.path.join(d, n)))
    except OSError:
        return []


def llm_touched(home, seen):
    """The (repo, issue) of the cache entries written since `seen` ({path: (mtime_ns, size)}, updated) — their pages
    are drawn again (a story or a failure kind the worker wrote)."""
    out = set()
    for d in cache_dirs(home):
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            st = feedmod._stat(p)
            if not f.endswith(".json") or st is None or seen.get(p) == st:
                continue
            seen[p] = st
            try:
                e = json.loads(fsafe.read_bytes(p, root=home, max_bytes=1 << 20))
            except (OSError, fsafe.UnsafePath, ValueError, UnicodeDecodeError):
                continue
            if isinstance(e, dict) and isinstance(e.get("repo"), str) and isinstance(e.get("issue"), int):
                out.add((e["repo"], e["issue"]))
    return out


def take_lock(out):
    """Hold <folder>/lock for this process (pid + start time, like an engine's Issue lock); lifecycle.LockHeld when a
    live watcher holds it (a dead one's lock is taken over)."""
    pid = os.getpid()
    info = {"format": lifecycle.LOCK_FORMAT, "pid": pid, "started": lifecycle.process_start(pid), "issue": None,
            "at": feedmod.store.now_ts()}
    fsafe.make_dirs(out)
    lifecycle._take(os.path.join(out, LOCK), info, out, [])
    return pid


def watch(builder, interval=WATCH_INTERVAL_S, idle_exit_s=IDLE_EXIT_MIN * 60, out=None, sleep=time.sleep,
          clock=time.time, max_ticks=None):
    """Keep `builder`'s folder fresh: every `interval` seconds stat the records (home_fingerprint); draw again when
    something changed or an engine / sprint runs (its page moves). Ends when nothing ran and nothing changed for
    `idle_exit_s` (0: never), or after `max_ticks` (tests). Returns the exit code; the lock is released."""
    pid = take_lock(builder.out)
    try:
        last, idle_since, ticks = None, None, 0
        while True:
            now = clock()
            fp = home_fingerprint(builder.home, builder.repos_only)
            if fp != last or builder.live:
                doc, wrote = builder.build(now)
                builder.live = bool(doc["data"]["active"]) or any(x["running"] for x in doc["data"]["sprints"])
                started = ensure_llm_worker(builder.home, builder.environ, builder.plugin_root, doc, builder.spawn)
                if out is not None and started:
                    out.write(f"{feedmod.store.now_ts(now)} local model worker started (pid {started})\n")
                if out is not None and wrote:
                    out.write(f"{feedmod.store.now_ts(now)} wrote {len(wrote)}\n")
                    out.flush()
            if fp != last or builder.live:
                idle_since = None
            elif idle_since is None:
                idle_since = now
            last = fp
            if idle_exit_s and idle_since is not None and now - idle_since >= idle_exit_s:
                if out is not None:
                    out.write(f"{feedmod.store.now_ts(now)} idle for {int((now - idle_since) // 60)} minutes — stopped\n")
                return EXIT_OK
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                return EXIT_OK
            sleep(interval)
    finally:
        lifecycle._drop(os.path.join(builder.out, LOCK), pid)


def ensure_llm_worker(home, environ, plugin_root, doc, spawn=None):
    """1.3.0 L6 (R8): with this machine's local model on and a repository whose features.local-llm is on, a watcher
    makes sure a local model worker runs — `engine.py llm worker`, detached, nothing when one lives. The watcher
    itself never calls the model or waits for it. Returns the new worker's pid, or None."""
    d = doc["data"]
    if not d["engine"]["local_llm"]["enabled"] or not any(feedmod.llm_switch(r["features"]) for r in d["repos"]):
        return None
    if llmtasks.lock_holder(llmtasks.worker_pid_path(home)):
        return None
    args, log, rc, cwd = llmtasks.worker_start(home)
    try:
        fsafe.make_dirs(cwd, root=home)
        return (spawn or lifecycle.spawn_detached)(lifecycle.engine_argv(plugin_root, args), log, rc,
                                                   env=dict(environ, **{pathsmod.ENV_ENGINE_HOME: home}), cwd=cwd)
    except (OSError, ValueError, TypeError, fsafe.UnsafePath):
        return None


def ensure_watcher(home, out, environ, plugin_root, interval=WATCH_INTERVAL_S, idle_exit=IDLE_EXIT_MIN, spawn=None):
    """A live watcher of the folder `out`, or a detached new one (lifecycle.spawn_detached). Returns (pid, started)."""
    w = watcher(out)
    if w:
        return w.get("pid"), False
    fsafe.make_dirs(out, root=home if out.startswith(home + os.sep) else None)
    if out == default_out(home):
        os.chmod(out, 0o700)
    argv = lifecycle.engine_argv(plugin_root, ["dashboard", "watch", "--interval", str(interval), "--idle-exit",
                                               str(idle_exit), "--home", home, "--out", out])
    env = dict(environ, **{pathsmod.ENV_ENGINE_HOME: home})
    pid = (spawn or lifecycle.spawn_detached)(argv, os.path.join(out, WATCH_LOG), os.path.join(out, WATCH_RC),
                                              env=env, cwd=out)
    return pid, True


def feed_watch(home, environ, text, repos_only, interval, out, plugin_root=None, sleep=time.sleep, clock=time.time,
               max_ticks=None):
    """`feed watch`: the snapshot as one JSON line, then a `snapshot-delta` line whenever an Issue summary, a sprint,
    the running engines or the review inbox differ from what was last written (stat-driven, like dashboard watch).
    Ends on a closed pipe (exit 0) or after `max_ticks`."""
    snap = feedmod.Snapshot(home, environ, text, repos_only, None, plugin_root)
    seen, ticks, cursor, last_fp, live = {}, 0, None, None, True
    try:
        while True:
            now = clock()
            fp = home_fingerprint(home, repos_only)
            if cursor is None or fp != last_fp or live:
                doc, _ = snap.build(now, changed_since=cursor)
                d = doc["data"]
                fresh = [i for i in d["issues"] if seen.get((i["repo"], i["issue"], i["archived"])) != i]
                moved = [x for x in d["sprints"] if seen.get((x["repo"], "sprint", x["tracker"])) != x]
                for i in d["issues"]:
                    seen[(i["repo"], i["issue"], i["archived"])] = i
                for x in d["sprints"]:
                    seen[(x["repo"], "sprint", x["tracker"])] = x
                key = json.dumps([d["active"], d["review_inbox"]], sort_keys=True)
                if cursor is None or fresh or moved or d["delta"]["removed"] or key != seen.get("_rest"):
                    if cursor is not None:
                        d["issues"], d["sprints"] = fresh, moved
                    out.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
                    out.flush()
                seen["_rest"] = key
                cursor, live = doc["cursor"], bool(d["active"]) or any(x["running"] for x in d["sprints"])
            last_fp = fp
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                return EXIT_OK
            sleep(interval)
    except BrokenPipeError:
        return EXIT_OK


# --- features.dashboard: a watcher with the engine (1.3.0 D1 F8) ------------------------------------------------------

SWITCH = "dashboard"


def switch_on(checkout, environ=None):
    """features.dashboard of the settings committed on the checkout's default line (gitops.default_line_switch — the
    line every engine reader of the settings uses; 1.5.6 E6: it was the checkout's HEAD, so a person on a branch that
    turned it on or off saw the branch's value) — False when it cannot be read (no checkout, no git, no file: off)."""
    if not checkout or not os.path.isdir(checkout):
        return False
    return gitops.default_line_switch(checkout, SWITCH, environ)


def after_start(home, environ, out, plugin_root, checkout=None, paths=None, spawn=None):
    """What `dev` / `resume` / `sprint run` do after their engine started detached: with features.dashboard on, make
    sure a watcher keeps <home>/dashboard fresh and say `dashboard: <index.html>`; off, nothing (not a byte). It
    never changes the command's result — a failure is one `dashboard: not started (…)` line. `checkout` = the
    repository (resume: the state's main checkout, through `paths`)."""
    if checkout is None and paths is not None:
        try:
            checkout = (((feedmod.store.load_state(paths) or {}).get("git") or {}).get("main_checkout"))
        except (feedmod.store.CorruptFile, feedmod.store.FormatMismatch, fsafe.UnsafePath, ValueError, OSError):
            checkout = None
    if not switch_on(checkout, environ):
        return None
    folder = default_out(home)
    try:
        pid, started = ensure_watcher(home, folder, environ, plugin_root, spawn=spawn)
    except (OSError, ValueError, fsafe.UnsafePath) as e:
        out.write(f"dashboard: not started ({type(e).__name__}: {e})\n")
        return None
    out.write(f"dashboard: {os.path.join(folder, INDEX)}" + (f" (watcher started, pid {pid})" if started else "")
              + "\n")
    return pid


# --- the command -------------------------------------------------------------------------------------------------------

def add_parsers(sub, repo_type, parser_class):
    """engine.py dashboard … (cli registers; the parsing stays here with the command)."""
    db = sub.add_parser("dashboard", help="1.3.0 D1: the engine dashboard — static HTML pages of the records in "
                                          "<engine home>/dashboard (no server, no network, no session)").add_subparsers(
        dest="action", required=True, parser_class=parser_class)
    x = db.add_parser("build", allow_abbrev=False, help="draw every page once")
    x.add_argument("--out", metavar="DIR", help="the folder (default: <engine home>/dashboard)")
    x.add_argument("--repo", action="append", type=repo_type, help="owner/name (one each; default: every repository) — "
                                                                   "give a narrowed build its own --out")
    x.add_argument("--home", help=argparse.SUPPRESS)
    x.add_argument("--now", type=feedmod._now, help=argparse.SUPPRESS)
    x = db.add_parser("watch", allow_abbrev=False,
                      help="keep the pages fresh: stat the records every --interval seconds, draw what changed; one "
                           "watcher per folder (<folder>/lock); ends after --idle-exit minutes with nothing running "
                           "and nothing changed")
    x.add_argument("--interval", type=float, default=WATCH_INTERVAL_S, help=f"seconds (default {WATCH_INTERVAL_S})")
    x.add_argument("--idle-exit", type=float, default=IDLE_EXIT_MIN,
                   help=f"minutes (default {IDLE_EXIT_MIN}; 0 = never)")
    x.add_argument("--detach", action="store_true", help="run in the background (watch.log, watch.rc in the folder); "
                                                         "nothing when a watcher already runs")
    x.add_argument("--out", metavar="DIR", help=argparse.SUPPRESS)
    x.add_argument("--home", help=argparse.SUPPRESS)
    x = db.add_parser("path", allow_abbrev=False, help="the index page's path and whether a watcher keeps it fresh")
    x.add_argument("--out", metavar="DIR", help=argparse.SUPPRESS)
    x.add_argument("--home", help=argparse.SUPPRESS)
    return db


def run_cli(args, environ, out, plugin_root=None):
    """engine.py dashboard …: exit 0, or 4 refused."""
    try:
        home = feedmod.home_of(args, environ)
        folder = out_dir(home, args.out)
        if args.action == "path":
            index_path = os.path.join(folder, INDEX)
            w = watcher(folder)
            out.write(f"dashboard: {index_path}" + ("" if os.path.exists(index_path) else
                                                    " (not built yet — engine.py dashboard build)") + "\n")
            out.write(f"watcher: running (pid {w.get('pid')})\n" if w else "watcher: not running\n")
            return EXIT_OK
        if args.action == "watch":
            if args.interval <= 0 or args.idle_exit < 0:
                raise feedmod.Refused("--interval must be above 0 and --idle-exit 0 or more")
            if args.detach:
                pid, started = ensure_watcher(home, folder, environ, plugin_root, args.interval, args.idle_exit)
                out.write(f"dashboard watcher {'started' if started else 'already running'} (pid {pid})\n"
                          f"dashboard: {os.path.join(folder, INDEX)}\n")
                return EXIT_OK
            try:
                return watch(Builder(home, folder, environ, None, plugin_root), args.interval, args.idle_exit * 60, out)
            except lifecycle.LockHeld as e:
                out.write(f"locked: a dashboard watcher (pid {e.pid}) keeps {folder}\n")
                return EXIT_LOCKED
        if args.action == "build":
            b = Builder(home, folder, environ, args.repo, plugin_root)
            _, wrote = b.build(args.now)
            out.write(f"dashboard: {os.path.join(folder, INDEX)} ({len(wrote)} files written)\n")
            return EXIT_OK
    except (feedmod.Refused, fsafe.UnsafePath, ValueError, OSError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    return EXIT_USAGE
