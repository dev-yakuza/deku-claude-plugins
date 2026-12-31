"""`engine.py metrics` — the 1.2.0 baseline metrics from the engine records (1.2.0 M1, design/guild/24-redesign/
v120/plan-1-2.md §5). Read only: it opens files for reading and writes nothing but the --md / --json files it is
given (never under the records folder). It changes no engine result and no engine module imports it.

The unit is one Issue records folder <records>/<owner>/<repo>/<N>/. A rolled-back folder (<N>.rolled-back-<stamp>) is
only counted; a folder with a `lock` file is an engine still running (its values move) — listed as running, left out.
state.json (totals, steps, procedure) and log.jsonl are the source of an Issue's values; digest.jsonl gets one line
per stop with a growing cost, so it is only compared (`digest_check`), never added up.

Metrics (definitions: DEFINITIONS; stop classes: data/measure/stop-classes.json):
  human-questions   stop lines to=needs_human (by code, by codes.stop_cause) · answer lines who=human
  rule-stops        needs_human and needs_leader stop lines by class (the classes file; the line first, then the
                    stop's own attempt files — result.json blocked_by, facts.json run; what they cannot tell is
                    listed as unclassified, never guessed; 1.3.0 L7: with features.local-llm and the machine's
                    local model on, the list shows the local model's class hint beside it — stop_hints)
  cost              state.totals cost_usd / cost_role_usd / cost_leader_usd per Issue (canary runs are outside an
                    Issue's total — summed apart from the `canary` log lines)
  reruns            leader answer rerun by situation · back-to lines · reverify lines · Σ steps[].on_fail_count ·
                    done-gate sessions answering rerun / done-gate sessions with an answer
  time              Σ attempt facts.duration_s · human wait (first needs_human stop → the next human answer) ·
                    elapsed (state.created_at → state.updated_at)
  review-effect     review-design / qa findings whose file is in the next developer attempt's attempt_files ·
                    block / (pass + block) per review step
  prediction        template × size → cost and elapsed (done Issues)
  turns             facts.session.num_turns of every session
  pr-review-fix     needs GitHub — "M5" unless --github (1.2.0 M5): each engine PR (the records' pr-created numbers)
                    read from GitHub (gh, read only, at most QUALITY_CALLS_MAX calls and QUALITY_TIME_S seconds per
                    run — ghfacts' way; what GitHub did not answer is 없음): the commits after the PR by who asked
                    (engine after a pr-review stop / after a human answer / engine / outside / merge — the records'
                    engine shas and people's ranges), review items (github.pr_review_items), CHANGES_REQUESTED, human
                    review threads (metrics.md §1), time to merge; the PR review fix ratio (QUALITY_DEFINITION)

`engine.py metrics complexity --git DIR …` (1.2.0 M6) reads git repositories instead (read only, no GitHub): every PR
commit of the first-parent line, whose it is by git alone (WHO_RULE: engine / outside / unknown / bot) and its
complexity numbers (gxengine/complexity.py) — the baseline of engine PRs against the PRs outside the engine.

1.4.0 H1-5: `metrics fitness --health FILE …` (`engine.py health show --json` files, one per repository) gives the
code health rows health-long-per-kloc · health-deep-per-100 · health-dup-per-100 · health-untested-hotspots ·
health-import-cycles their current values (the snapshot's totals), target null.
1.3.0 V12: `metrics fitness --aftermath FILE …` (`engine.py metrics aftermath --json` files, one per repository) gives
the post-merge-revert and post-merge-fix rows their current values (the engine group's reverted / fixed over its PRs).

`engine.py metrics fitness` (1.2.0 M7) puts the fitness definition (schemas/fitness.schema.json: a repository's
.claude/guild/fitness.json read from git at the base line with --git, else data/fitness.default.json) beside the
current values: per criterion and repository its baseline (with source), the value of the window (FITNESS_METRICS —
the records; --github, --replay FILE, --git for the metrics that need them), the change and the target ('미정' when
null — a person's decision). Measurement only: no engine judgment reads the file.
"""

import calendar
import json
import os
import re
import statistics
import time

from . import codes, complexity as complexitymod, defaults, digest as digestmod, github, gitops as gitopsmod, \
    health as healthmod, localprovider, paths as pathsmod, runner as runnermod, schema as schemamod
from .policy import paths as policypaths

FORMAT = 1
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLASSES_FILE = os.path.join(ENGINE_DIR, "data", "measure", "stop-classes.json")
ROLLED_BACK = re.compile(r"\A(\d+)\.rolled-back-")
NARROWED = re.compile(r"Narrowed for the leader: (.*)\Z", re.S)
NARROW_TOKEN = re.compile(r"([a-z][a-z0-9-]*) \(([^)]*)\)")
DATE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
NEW_ENGINE = (1, 1, 6)
"""1.1.6: the first engine after the 1.2.0 direction (plan-1-2 §5 '기간 묶음')."""
REVIEW_EFFECT_STEPS = ("review-design", "qa")
NONE = "없음"
M5 = "M5"
NEEDS_HUMAN = codes.StepStatus.NEEDS_HUMAN.value
NEEDS_LEADER = codes.StepStatus.NEEDS_LEADER.value
MAX_FILE_BYTES = 64 * 1024 * 1024
CATEGORY_MAX = 60                  # 1.2.0 R9: an `other` blocker's category in a stop key, as the role wrote it

DEFINITIONS = {
    "human-questions": ("사람 질문 수", "stop 줄 to=needs_human 수(코드별·codes.stop_cause 별; 1.5.7 P5: codes.WAITING_STOPS — "
                        "prerequisite-wait 는 아무에게도 묻지 않으므로 빼고 셈; 1.5.10 M: 다음 answer 줄이 감독 자리"
                        "(who=sprint — sprint·flow·epic 의 quota 자동 rerun)인 정지도 빼고 셈, codes.person_questions — 아직 답이 "
                        "없는 quota 정지는 감독 아래라도 그 답이 올 때까지 질문으로 셈) "
                        "+ answer 줄 who=human 수",
                        "log.jsonl"),
    "rule-stops": ("규칙 멈춤", "needs_human·needs_leader stop 줄을 data/measure/stop-classes.json 으로 분류 "
                   "(관문/절대 선/3등급/3등급(리더 주장)/3등급(역할 주장)/환경/규칙 후보/기계/엔진 결함/옛 기록/미분류(base-red)/"
                   "미분류). 줄로 모르면 그 시도의 result.json blocked_by·facts.json run 으로",
                   "log.jsonl + stop-classes.json + runs/<step>/<attempt>/{result,facts}.json"),
    "cost": ("이슈당 비용", "state.totals.cost_usd (role = cost_role_usd, leader = cost_leader_usd; 없으면 "
             "leader = Σ state.leader_calls[].cost_usd). 카나리는 이슈 밖 — canary 줄 data.cost_usd 합을 따로",
             "state.json, log.jsonl(canary)"),
    "reruns": ("rerun 수", "answer who=leader data.answer=rerun (상황=code 별) · back-to 줄 · reverify 줄 · "
               "Σ state.steps[].on_fail_count · done-gate 세션 중 result.answer=rerun 비율",
               "log.jsonl, state.json, runs/done-gate/*/result.json"),
    "time": ("시간", "시도 시간 = Σ facts.duration_s (runs·leader 전부) · 사람 대기 = 첫 needs_human stop(사람 질문과 같은 "
             "기준 — codes.asks_person) → 다음 answer who=human · 경과 = state.created_at → state.updated_at", "facts.json, log.jsonl, state.json"),
    "review-effect": ("review-design·qa 지적 → 실제 변경", "지적(findings[].file 있는 것)의 file 이 그 리뷰 시도가 끝난 뒤 "
                      "처음 시작한 developer 시도의 facts.attempt_files 에 있는 비율 · 리뷰 단계별 block/(pass+block)",
                      "runs/*/result.json, facts.json, brief.json"),
    "prediction": ("예측 기준", "완료(done) 이슈의 템플릿(state.procedure.template, 없으면 마지막 procedure-written "
                   "origin.template) × 규모(마지막 plan 시도 in/leader-input.json plan_gate.analysis.size) → 비용·경과 "
                   "사분위", "state.json, log.jsonl, runs/plan/*/in/leader-input.json"),
    "turns": ("세션 num_turns", "facts.session.num_turns 중앙 (종류별: role 의 role_class, check, leader)", "facts.json"),
    "pr-review-fix": ("PR 리뷰 수정 비율", "GitHub 이 필요 — M5", "—"),
}


class MeasureError(Exception):
    """The command cannot run (no records folder, a bad date, an output under the records)."""


# --- reading (read only) ---------------------------------------------------------------------------------------------

def _read_bytes(path):
    if os.path.islink(path) or not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, "rb") as f:
        data = f.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{path}: larger than {MAX_FILE_BYTES} bytes")
    return data


def _json(path):
    """The object of a JSON file, or None (missing, unreadable, not JSON)."""
    try:
        return json.loads(_read_bytes(path).decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _lines(path):
    """(objects, bad): every JSON object line of a .jsonl file; a line that is not one is counted, never guessed."""
    try:
        data = _read_bytes(path).decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return [], 0
    out, bad = [], 0
    for raw in data.split("\n"):
        if not raw.strip():
            continue
        try:
            o = json.loads(raw)
        except ValueError:
            bad += 1
            continue
        if isinstance(o, dict):
            out.append(o)
        else:
            bad += 1
    return out, bad


def _dirs(path):
    try:
        names = sorted(os.listdir(path))
    except OSError:
        return []
    return [n for n in names if os.path.isdir(os.path.join(path, n)) and not os.path.islink(os.path.join(path, n))]


def _epoch(ts):
    try:
        return float(calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError):
        return None


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def version_key(v):
    """(major, minor, patch) of a plugin version ("1.1.13", "1.2.0-dev.1"), or None."""
    m = re.match(r"\A(\d+)\.(\d+)\.(\d+)", v or "") if isinstance(v, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


# --- stop classes ----------------------------------------------------------------------------------------------------

def load_classes(path=CLASSES_FILE):
    with open(path, encoding="utf-8") as f:
        table = json.load(f)
    if table.get("format") != FORMAT:
        raise MeasureError(f"{path}: format {table.get('format')!r}")
    return table


def narrowings_of(note):
    """[(reason, removed answers)] a D9 stop note names (driver._d9_note: "reason (a, b), …"), [] when it names none."""
    m = NARROWED.search(note or "") if isinstance(note, str) else None
    if not m:
        return []
    return [(r, frozenset(a.strip() for a in answers.split(",") if a.strip() and a.strip() != "-"))
            for r, answers in NARROW_TOKEN.findall(m.group(1))]


def decisive_narrowings(narrowed):
    """The narrowings that alone remove every answer the line's narrowings remove (the others only repeat part of
    it): those decide the D9 stop. None alone → all of them."""
    union = frozenset().union(*(a for _, a in narrowed)) if narrowed else frozenset()
    alone = [r for r, a in narrowed if union and a == union]
    return alone or [r for r, _ in narrowed]


STEP_DIR = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")


def _attempt_json(issue_dir, stop, name):
    """runs/<step>/<attempt>/<name> of a stop line's attempt (read only), None when the line or the file has none."""
    step, n = stop.get("step"), stop.get("attempt")
    if not issue_dir or not isinstance(step, str) or not STEP_DIR.match(step) or type(n) is not int or n < 1:
        return None
    return _json(os.path.join(issue_dir, "runs", step, str(n), name))


def _case(table, stop, repo):
    """The `cases` row naming this very stop (an audit read it — table basis), else None."""
    for c in table.get("cases") or ():
        if (c["repo"], c["issue"], c["step"], c["attempt"], c["code"]) == \
                (repo, stop.get("issue"), stop.get("step"), stop.get("attempt"), stop.get("code")):
            return c
    return None


def _old_d9(table, note, version):
    """The `old_d9` row when a D9 note without a narrowings list comes from an engine before the row's `before`."""
    row = table.get("old_d9")
    v, before = version_key(version), version_key((row or {}).get("before"))
    if row and row["match"] in note and v is not None and before is not None and v < before:
        return row
    return None


def _attempt_evidence(row, code, stop, issue_dir):
    """(class, basis, key) from the stop's attempt files: `blocked_by` = result.json blocked_by.kind (the role's own
    word; an `other` with its `category` keys as `other/<category>` — 1.2.0 R9), `flaky` = facts.json run red then green on the same tree (runner.is_flaky). None when they say nothing."""
    by = row.get("blocked_by")
    if by:
        res = _attempt_json(issue_dir, stop, "result.json")
        bb = res.get("blocked_by") if isinstance(res, dict) else None
        kind = bb.get("kind") if isinstance(bb, dict) else None
        if isinstance(kind, str):
            cat = bb.get("category") if kind == codes.BlockedKind.OTHER.value else None    # 1.2.0 R9
            cat = " ".join(cat.split())[:CATEGORY_MAX] if isinstance(cat, str) and cat.strip() else None
            r, key = by.get(kind), f"{code} · blocked_by:{kind}" + (f"/{cat}" if cat else "")
            return (r["class"], r["basis"], key) if r else ("unclassified", "분류표에 없는 blocked_by", key)
    fl = row.get("flaky")
    if fl:
        facts = _attempt_json(issue_dir, stop, "facts.json")
        run = facts.get("run") if isinstance(facts, dict) else None
        if isinstance(run, dict) and runnermod.is_flaky(run):
            return fl["class"], fl["basis"], f"{code} · flaky"
    return None


def classify(stop, table, ctx=None):
    """(class, basis, key) of one stop line. `key` says what decided it (code, and the note / narrowing / reason).
    `ctx` ({repo, version, dir} of the Issue) lets the `cases`, `old_d9` and attempt-file rows read beyond the line."""
    ctx = ctx or {}
    code, to = stop.get("code"), stop.get("to")
    note = stop.get("note") if isinstance(stop.get("note"), str) else ""
    data = stop.get("data") if isinstance(stop.get("data"), dict) else {}
    for n in table.get("notes") or ():
        if n["match"] in note:
            return n["class"], n["basis"], f"{code} · note:{n['match']}"
    case = _case(table, stop, ctx.get("repo"))
    if case:
        return case["class"], case["basis"], f"{code} · case"
    row = (table.get("codes") or {}).get(code)
    if row is None:
        return "unclassified", "분류표에 없는 정지 코드", f"{code} · unknown-code"
    if to == NEEDS_LEADER and row.get("needs_leader"):
        return row["needs_leader"]["class"], row["needs_leader"]["basis"], f"{code} · {to}"
    narrowed = narrowings_of(note)
    if narrowed:
        names, decisive = [r for r, _ in narrowed], decisive_narrowings(narrowed)
        rows = [(table.get("narrowings") or {}).get(r) for r in decisive]
        classes = {r["class"] for r in rows if r}
        key = f"{code} · narrowed:{','.join(names)}" + (f" → {','.join(decisive)}" if decisive != names else "")
        if None not in rows and len(classes) == 1:
            return classes.pop(), " + ".join(sorted({r["basis"] for r in rows})), key
        return "unclassified", "좁히기 이유들의 분류가 하나가 아니거나 분류표에 없음", key
    old = _old_d9(table, note, ctx.get("version"))
    if old:
        return old["class"], old["basis"], f"{code} · old-d9"
    reason = (data.get("recommendation") or {}).get("reason") if isinstance(data.get("recommendation"), dict) else None
    reason = codes.leader_reason(reason)                       # 1.2.0 R6a: an old name counts under today's
    if reason:
        r = (table.get("recommendation_reasons") or {}).get(reason)
        key = f"{code} · escalate:{reason}"
        return (r["class"], r["basis"], key) if r else ("unclassified", "분류표에 없는 리더 이유", key)
    got = _attempt_evidence(row, code, stop, ctx.get("dir"))
    if got:
        return got
    return row["default"]["class"], row["default"]["basis"], f"{code} · {to}"


# --- one Issue -------------------------------------------------------------------------------------------------------

def _attempts(issue_dir):
    """[{where, step, n, kind, facts, brief, result}] of runs/<step>/<n>/ and leader/<k>/."""
    out = []
    runs = os.path.join(issue_dir, "runs")
    for step in _dirs(runs):
        for n in _dirs(os.path.join(runs, step)):
            if n.isdigit():
                d = os.path.join(runs, step, n)
                out.append({"where": "runs", "step": step, "n": int(n), "dir": d,
                            "facts": _json(os.path.join(d, "facts.json")), "brief": _json(os.path.join(d, "brief.json")),
                            "result": _json(os.path.join(d, "result.json"))})
    lead = os.path.join(issue_dir, pathsmod.LEADER_DIR)
    for k in _dirs(lead):
        if k.isdigit():
            d = os.path.join(lead, k)
            out.append({"where": "leader", "step": None, "n": int(k), "dir": d,
                        "facts": _json(os.path.join(d, "facts.json")), "brief": _json(os.path.join(d, "brief.json")),
                        "result": _json(os.path.join(d, "result.json"))})
    return out


def _template(state, log):
    p = state.get("procedure") or {}
    if isinstance(p, dict) and p.get("template"):
        return p["template"]
    name = None
    for l in log:
        if l.get("event") == codes.LogEvent.PROCEDURE_WRITTEN.value:
            origin = (l.get("data") or {}).get("origin") or {}
            if isinstance(origin, dict) and origin.get("template") and origin["template"] != "start":
                name = origin["template"]
    return name


def _plan_analyses(attempts):
    """The plan_gate.analysis of each plan attempt's in/leader-input.json, the last attempt first (None where there is
    none). 1.2.0 L4: `stages simulate` takes the first dict."""
    plans = sorted((a for a in attempts if a["where"] == "runs" and a["step"] == "plan"), key=lambda a: a["n"])
    for a in reversed(plans):
        inp = _json(os.path.join(a["dir"], "in", "leader-input.json"))
        got = ((inp or {}).get("plan_gate") or {}).get("analysis") if isinstance(inp, dict) else None
        yield got if isinstance(got, dict) else None


def _size(attempts):
    for analysis in _plan_analyses(attempts):
        size = (analysis or {}).get("size")
        if isinstance(size, str):
            return size
    return None


def _cost(state):
    t = state.get("totals") or {}
    total = _num(t.get("cost_usd"))
    if total is None:
        return {"total": None, "role": None, "leader": None, "split": None}
    role, leader = _num(t.get("cost_role_usd")), _num(t.get("cost_leader_usd"))
    if role is not None and leader is not None:
        return {"total": total, "role": role, "leader": leader, "split": "totals"}
    leader = sum(_num(c.get("cost_usd")) or 0.0 for c in state.get("leader_calls") or () if isinstance(c, dict))
    leader = min(leader, total)
    return {"total": total, "role": max(total - leader, 0.0), "leader": leader, "split": "leader_calls"}


def _is_developer(a):
    b = a["brief"] or {}
    return a["where"] == "runs" and (b.get("role") == "developer" or b.get("role_class") == codes.RoleClass.WORK.value) \
        and b.get("kind") == codes.StepKind.ROLE.value


def _same_file(finding, path):
    f = finding.strip()
    f = f[2:] if f.startswith("./") else f
    return f == path or f.endswith("/" + path)


def _review_effect(attempts, steps=REVIEW_EFFECT_STEPS):
    """{step: {findings, no_file, no_next, in_next, matched, by_severity: {sev: [in_next, matched]}}} of the review
    steps `steps` (1.2.0 L4: `stages simulate` asks it for the steps a rule would drop)."""
    devs = []
    for a in attempts:
        if _is_developer(a) and a["facts"]:
            start = _epoch(a["facts"].get("started_at"))
            files = [x.get("path") for x in a["facts"].get("attempt_files") or () if isinstance(x, dict)]
            if start is not None:
                devs.append((start, [p for p in files if isinstance(p, str)]))
    devs.sort(key=lambda d: d[0])
    out = {}
    for a in attempts:
        if a["where"] != "runs" or a["step"] not in steps or not isinstance(a["result"], dict):
            continue
        findings = [f for f in a["result"].get("findings") or () if isinstance(f, dict)]
        if not findings:
            continue
        r = out.setdefault(a["step"], {"findings": 0, "no_file": 0, "no_next": 0, "in_next": 0, "matched": 0,
                                       "by_severity": {}})
        end = _epoch((a["facts"] or {}).get("ended_at") or (a["facts"] or {}).get("started_at"))
        nxt = next((files for start, files in devs if end is not None and start >= end), None)
        for f in findings:
            r["findings"] += 1
            path = f.get("file")
            if not isinstance(path, str) or not path.strip():
                r["no_file"] += 1
                continue
            if nxt is None:
                r["no_next"] += 1
                continue
            sev = r["by_severity"].setdefault(str(f.get("severity")), [0, 0])
            r["in_next"] += 1
            sev[0] += 1
            if any(_same_file(path, p) for p in nxt):
                r["matched"] += 1
                sev[1] += 1
    return out


def _human_wait(log):
    """(waits_s, open): each first needs_human stop → the next human answer; open = a stop no human answered yet.
    1.5.10 M: a stop a supervisor answered (codes.answer_seats — the sprint / flow / epic quota rerun) opens none."""
    waits, pending = [], None
    seats = codes.answer_seats(log)
    for i, l in enumerate(log):
        ev = l.get("event")
        if ev == codes.LogEvent.STOP.value and codes.asks_person(l, seats.get(i)) and pending is None:  # 1.5.10 M
            pending = _epoch(l.get("ts"))
        elif codes.is_human_answer(l) and pending is not None:
            at = _epoch(l.get("ts"))
            if at is not None:
                waits.append(max(at - pending, 0.0))
            pending = None
    return waits, pending is not None


def issue_facts(issue_dir, repo, number, table):
    """Every per-Issue value the metrics use (one records folder)."""
    state = _json(os.path.join(issue_dir, "state.json"))
    if not isinstance(state, dict):
        return None
    log, bad = _lines(os.path.join(issue_dir, "log.jsonl"))
    attempts = _attempts(issue_dir)
    ctx = {"repo": repo, "dir": issue_dir,
           "version": state.get("plugin_version") if isinstance(state.get("plugin_version"), str) else None}
    stops = []
    seats = codes.answer_seats(log)                     # 1.5.10 M: who answered each stop (codes.asks_person reads it)
    for i, l in enumerate(log):
        if l.get("event") == codes.LogEvent.STOP.value and l.get("to") in (NEEDS_HUMAN, NEEDS_LEADER):
            cls, basis, key = classify(l, table, ctx)
            try:
                cause = codes.stop_cause(l.get("code"))
            except ValueError:
                cause = "unknown"
            stops.append({"ts": l.get("ts"), "to": l.get("to"), "code": l.get("code"), "step": l.get("step"),
                          "cause": cause, "class": cls, "basis": basis, "key": key, "answered_by": seats.get(i)})
    answers = [l for l in log if l.get("event") == codes.LogEvent.ANSWER.value]
    leader_reruns = {}
    for l in answers:
        if l.get("who") == codes.Actor.LEADER.value and (l.get("data") or {}).get("answer") == "rerun":
            leader_reruns[str(l.get("code"))] = leader_reruns.get(str(l.get("code")), 0) + 1
    back_by = {}
    for l in log:
        if l.get("event") == codes.LogEvent.BACK_TO.value:
            c = str((l.get("data") or {}).get("cause"))
            back_by[c] = back_by.get(c, 0) + 1
    done_gate = {}
    for a in attempts:
        if a["where"] == "runs" and a["step"] == codes.StopReason.DONE_GATE.value and isinstance(a["result"], dict):
            ans = a["result"].get("answer")
            if isinstance(ans, str):
                done_gate[ans] = done_gate.get(ans, 0) + 1
    verdicts = {}
    for a in attempts:
        v = (a["result"] or {}).get("verdict") if a["where"] == "runs" and isinstance(a["result"], dict) else None
        if v in (codes.Verdict.PASS.value, codes.Verdict.BLOCK.value):
            r = verdicts.setdefault(a["step"], {"pass": 0, "block": 0})
            r[v] += 1
    turns = []
    durations = None
    for a in attempts:
        f = a["facts"] or {}
        d = _num(f.get("duration_s"))
        if d is not None and d >= 0:
            durations = (durations or 0.0) + d
        s = f.get("session") if isinstance(f.get("session"), dict) else None
        if s and _num(s.get("num_turns")) is not None:
            kind = f.get("kind")
            if kind == codes.StepKind.ROLE.value:
                kind = f"role:{(a['brief'] or {}).get('role_class') or '?'}"
            turns.append((str(kind), int(s["num_turns"])))
    waits, waiting = _human_wait(log)
    canary = [l.get("data") or {} for l in log if l.get("event") == codes.LogEvent.CANARY.value]
    created, updated = _epoch(state.get("created_at")), _epoch(state.get("updated_at"))
    steps = [s for s in state.get("steps") or () if isinstance(s, dict)]
    return {
        "repo": repo, "issue": number, "folder": os.path.basename(issue_dir),
        "version": state.get("plugin_version") if isinstance(state.get("plugin_version"), str) else None,
        "mode": state.get("mode"), "created_at": state.get("created_at"), "updated_at": state.get("updated_at"),
        "outcome": digestmod.outcome_of(state), "template": _template(state, log), "size": _size(attempts),
        "cost": _cost(state), "log_bad_lines": bad,
        "stops": stops,
        "human_answers": sum(1 for l in answers if codes.is_human_answer(l)),
        "test_change_allowed": sum(1 for l in log if l.get("event") == codes.LogEvent.TEST_CHANGE_ALLOWED.value),
        "leader_reruns": leader_reruns,
        "back_to": sum(back_by.values()), "back_to_by_cause": back_by,
        "reverify": sum(1 for l in log if l.get("event") == codes.LogEvent.REVERIFY.value),
        "on_fail_sum": sum(int(_num(s.get("on_fail_count")) or 0) for s in steps),
        "done_gate_answers": done_gate, "verdicts": verdicts, "review_effect": _review_effect(attempts),
        "attempt_duration_s": round(durations, 3) if durations is not None else None, "human_waits_s": [round(w, 3) for w in waits],
        "waiting_for_human": waiting,
        "elapsed_s": round(updated - created, 3) if created is not None and updated is not None else None,
        "turns": turns,
        "canary": {"runs": len(canary), "cost_usd": round(sum(_num(c.get("cost_usd")) or 0.0 for c in canary), 6)},
        "prs": engine_prs(log, state),
        **_local_of(steps),
    }


def _local_of(steps):
    """1.5.11 R2: {"local": localprovider.seat_summary} of an Issue whose local seat tried or skipped; {} otherwise
    (the facts of before)."""
    got = localprovider.seat_summary(steps)
    return {"local": got} if got is not None else {}


# --- the records -----------------------------------------------------------------------------------------------------

def _in_window(created, since, until):
    day = created[:10] if isinstance(created, str) else None
    if since and (day is None or day < since):
        return False
    if until and (day is None or day > until):
        return False
    return True


def repos_of(records):
    return [f"{o}/{n}" for o in _dirs(records) for n in _dirs(os.path.join(records, o))]


def scan(records, repos=None, since=None, until=None, table=None):
    """{repo: {issues: [facts], rolled_back: [folder], running: [N], skipped: [{folder, why}], digest: [lines]}}."""
    for d in (since, until):
        if d is not None and not DATE.match(d):
            raise MeasureError(f"bad date {d!r} (YYYY-MM-DD)")
    if not os.path.isdir(records):
        raise MeasureError(f"no records folder: {records}")
    table = table or load_classes()
    out = {}
    for repo in repos or repos_of(records):
        owner, name = pathsmod.split_repo(repo)
        root = os.path.join(records, owner, name)
        r = out.setdefault(repo, {"issues": [], "rolled_back": [], "running": [], "skipped": [],
                                  "digest": _lines(os.path.join(root, pathsmod.DIGEST_FILE))})
        for folder in _dirs(root):
            d = os.path.join(root, folder)
            rb = ROLLED_BACK.match(folder)
            if rb:
                st = _json(os.path.join(d, "state.json")) or {}
                if _in_window(st.get("created_at"), since, until):
                    r["rolled_back"].append(folder)
                continue
            if not (folder.isdigit() and folder == str(int(folder))):
                continue
            if os.path.lexists(os.path.join(d, "lock")):
                r["running"].append(int(folder))
                continue
            f = issue_facts(d, repo, int(folder), table)
            if f is None:
                epic = os.path.isfile(os.path.join(d, "epic.json"))
                r["skipped"].append({"folder": folder, "why": "an epic parent (epic.json, no state.json)" if epic
                                     else "no readable state.json"})
            elif _in_window(f["created_at"], since, until):
                r["issues"].append(f)
    return out


# --- aggregation -----------------------------------------------------------------------------------------------------

def quartiles(xs):
    """{n, q1, median, q3, sum} (statistics.quantiles inclusive), None values when there is nothing."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return {"n": 0, "q1": None, "median": None, "q3": None, "sum": None}
    if len(xs) == 1:
        q1 = q3 = xs[0]
    else:
        q1, _, q3 = statistics.quantiles(xs, n=4, method="inclusive")
    return {"n": len(xs), "q1": round(q1, 4), "median": round(statistics.median(xs), 4), "q3": round(q3, 4),
            "sum": round(sum(xs), 4)}


def _add(d, k, n=1):
    d[k] = d.get(k, 0) + n


LOCAL_FALLBACK_DEFINITION = (" · 1.5.11 R2 로컬 대체 = Σ state.steps[].local.fallbacks (같은 시도 안에서 Claude 가 다시 "
                             "맡은 수, 코드별 · 그 Claude 비용 fallback_usd) / 로컬이 시도한 수 tried")
"""Added to the reruns definition, and the column 로컬 대체(코드별) to its table, only when an Issue of the report has a
local seat (features.local-test-cases) — the report of before otherwise."""


def _local_fallback(lf):
    """1.5.11 R2: `k/n (코드 a, …; $x)` — fallbacks of the local tries, their codes and the Claude cost; NONE when none
    was tried."""
    if not lf or not lf.get("tried"):
        return NONE
    return (f"{lf['count']}/{lf['tried']}" + (f" ({_counts(lf['codes'])}; ${lf['usd']:.2f})" if lf["count"] else ""))


def metrics(issues):
    """Every metric of a group of Issue facts (one repository, one version range…)."""
    hq = {"stops": 0, "by_code": {}, "by_cause": {}, "human_answers": 0, "test_change_allowed": 0}
    rs = {"stops": 0, "by_class": {}, "by_class_to": {NEEDS_HUMAN: {}, NEEDS_LEADER: {}}, "unclassified": []}
    rr = {"leader_rerun": {}, "back_to": 0, "back_to_by_cause": {}, "reverify": 0, "on_fail_sum": 0,
          "done_gate": {"sessions": 0, "rerun": 0, "ratio": None, "answers": {}}}
    waits, open_waits = [], 0
    eff = {s: {"findings": 0, "no_file": 0, "no_next": 0, "in_next": 0, "matched": 0, "ratio": None}
           for s in REVIEW_EFFECT_STEPS}
    block = {}
    turns = {}
    canary = {"runs": 0, "cost_usd": 0.0}
    outcomes = {}
    for i in issues:
        _add(outcomes, str(i["outcome"]))
        for s in i["stops"]:
            rs["stops"] += 1
            _add(rs["by_class"], s["class"])
            _add(rs["by_class_to"].setdefault(s["to"], {}), s["class"])
            if s["class"] == "unclassified":
                rs["unclassified"].append({"issue": i["issue"], "folder": i["folder"], "ts": s["ts"], "to": s["to"],
                                           "code": s["code"], "step": s["step"], "key": s["key"], "why": s["basis"]})
            if codes.asks_person(s):                    # 1.5.7 P5: a prerequisite-wait asks nobody (1.5.8 D: one rule)
                hq["stops"] += 1
                _add(hq["by_code"], str(s["code"]))
                _add(hq["by_cause"], s["cause"])
        hq["human_answers"] += i["human_answers"]
        hq["test_change_allowed"] += i["test_change_allowed"]
        for k, v in i["leader_reruns"].items():
            _add(rr["leader_rerun"], k, v)
        rr["back_to"] += i["back_to"]
        for k, v in i["back_to_by_cause"].items():
            _add(rr["back_to_by_cause"], k, v)
        rr["reverify"] += i["reverify"]
        rr["on_fail_sum"] += i["on_fail_sum"]
        lo = i.get("local")                             # 1.5.11 R2: the local seat's fallbacks (facts of before: none)
        if lo:                                          # the key only when an Issue of the group has a local seat
            lf = rr.setdefault("local_fallback", {"count": 0, "codes": {}, "usd": 0.0, "tried": 0, "answered": 0})
            lf["count"] += lo["fallbacks"]
            lf["tried"] += lo["tried"]
            lf["answered"] += lo["answered"]
            lf["usd"] = round(lf["usd"] + lo["fallback_usd"], 6)
            for k, v in lo["fallback_codes"].items():
                _add(lf["codes"], k, v)
        for k, v in i["done_gate_answers"].items():
            _add(rr["done_gate"]["answers"], k, v)
        waits += i["human_waits_s"]
        open_waits += 1 if i["waiting_for_human"] else 0
        for step, r in i["review_effect"].items():
            for k in ("findings", "no_file", "no_next", "in_next", "matched"):
                eff[step][k] += r[k]
        for step, v in i["verdicts"].items():
            b = block.setdefault(step, {"pass": 0, "block": 0, "ratio": None})
            b["pass"] += v["pass"]
            b["block"] += v["block"]
        for kind, n in i["turns"]:
            turns.setdefault(kind, []).append(n)
        canary["runs"] += i["canary"]["runs"]
        canary["cost_usd"] = round(canary["cost_usd"] + i["canary"]["cost_usd"], 6)
    dg = rr["done_gate"]
    dg["sessions"] = sum(dg["answers"].values())
    dg["rerun"] = dg["answers"].get("rerun", 0)
    dg["ratio"] = round(dg["rerun"] / dg["sessions"], 4) if dg["sessions"] else None
    for r in eff.values():
        r["ratio"] = round(r["matched"] / r["in_next"], 4) if r["in_next"] else None
    for b in block.values():
        b["ratio"] = round(b["block"] / (b["pass"] + b["block"]), 4) if b["pass"] + b["block"] else None
    done = [i for i in issues if i["outcome"] == digestmod.OUTCOME_DONE]
    all_turns = [n for v in turns.values() for n in v]
    return {
        "issues": len(issues), "outcomes": outcomes,
        "human-questions": hq,
        "rule-stops": rs,
        "cost": {"total": quartiles([i["cost"]["total"] for i in issues]),
                 "role": quartiles([i["cost"]["role"] for i in issues]),
                 "leader": quartiles([i["cost"]["leader"] for i in issues]),
                 "done_total": quartiles([i["cost"]["total"] for i in done]),
                 "split_from_leader_calls": sum(1 for i in issues if i["cost"]["split"] == "leader_calls"),
                 "canary": canary},
        "reruns": rr,
        "time": {"attempt_duration_s": quartiles([i["attempt_duration_s"] for i in issues]),
                 "human_wait_s": quartiles(waits), "human_wait_open": open_waits,
                 "elapsed_s": quartiles([i["elapsed_s"] for i in issues]),
                 "done_elapsed_s": quartiles([i["elapsed_s"] for i in done])},
        "review-effect": {"findings_to_change": eff, "block_ratio": dict(sorted(block.items()))},
        "turns": {"all": quartiles(all_turns), "by_kind": {k: quartiles(v) for k, v in sorted(turns.items())}},
        "pr-review-fix": M5,
    }


def prediction(issues):
    """template × size → cost and elapsed quartiles of the done Issues (None names stay 'None')."""
    cells = {}
    for i in issues:
        if i["outcome"] != digestmod.OUTCOME_DONE:
            continue
        cells.setdefault((str(i["template"]), str(i["size"])), []).append(i)
    return [{"template": t, "size": s, "issues": len(v),
             "cost": quartiles([i["cost"]["total"] for i in v]),
             "elapsed_s": quartiles([i["elapsed_s"] for i in v]),
             "attempt_duration_s": quartiles([i["attempt_duration_s"] for i in v])}
            for (t, s), v in sorted(cells.items())]


def digest_check(issues, digest_lines):
    """The ledger against the canonical values for `issues` (the window's): their lines, the latest line's cost vs
    state.totals, human answers (digest.human_answers_of — 1.5.8 D: a line of before also held its test-change-allowed
    lines, which are left out; log_test_change_allowed still names them), Issues with no line."""
    lines, broken = digest_lines
    by = {}
    for l in lines:
        if l.get("kind") == digestmod.KIND_ISSUE and isinstance(l.get("issue"), int):
            by.setdefault(l["issue"], []).append(l)
    out = {"lines": sum(len(by.get(i["issue"]) or ()) for i in issues), "broken": broken, "issues_with_lines": 0,
           "issues_multi_line": 0, "no_line": [], "cost_mismatch": [], "human_answer_mismatch": []}
    for i in issues:
        ls = by.get(i["issue"])
        if not ls:
            out["no_line"].append(i["issue"])
            continue
        out["issues_with_lines"] += 1
        out["issues_multi_line"] += 1 if len(ls) > 1 else 0
        last = ls[-1]
        dc = _num((last.get("cost") or {}).get("total"))
        sc = i["cost"]["total"]
        if dc is None or sc is None or abs(dc - sc) > 0.01:
            out["cost_mismatch"].append({"issue": i["issue"], "digest_latest": dc, "state": sc,
                                         "digest_lines": len(ls), "digest_sum": round(sum(
                                             _num((l.get("cost") or {}).get("total")) or 0.0 for l in ls), 4)})
        dh = len(digestmod.human_answers_of(last))
        if dh != i["human_answers"]:
            out["human_answer_mismatch"].append({"issue": i["issue"], "digest_latest": dh,
                                                 "log_answer_human": i["human_answers"],
                                                 "log_test_change_allowed": i["test_change_allowed"]})
    return out


def report(scanned, *, records, since=None, until=None, now=None, quality=None):
    """The whole report object (what --json writes). `quality` = quality_scan's answer (engine.py metrics --github):
    the M5 cell of every group and version becomes quality_metrics of its Issues' PRs; without it the cell stays M5."""
    out = {"format": FORMAT, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
           "records": records, "since": since, "until": until, "window": "state.created_at 날짜 (since·until 포함)",
           "definitions": {k: {"name": v[0], "definition": v[1], "source": v[2]} for k, v in DEFINITIONS.items()},
           "repos": {}}
    if quality is not None:
        q, run = quality
        out["definitions"]["pr-review-fix"] = dict(zip(("name", "definition", "source"), QUALITY_DEFINITION))
        out["github"] = run
    for repo, r in scanned.items():
        iss = sorted(r["issues"], key=lambda i: i["issue"])
        old = [i for i in iss if (version_key(i["version"]) or (0,)) < NEW_ENGINE]
        new = [i for i in iss if (version_key(i["version"]) or (0,)) >= NEW_ENGINE]
        versions = sorted({i["version"] for i in iss}, key=lambda v: version_key(v) or (0,))
        groups = {"전체": iss, "<1.1.6": old, "≥1.1.6": new}
        by_version = {str(v): [i for i in iss if i["version"] == v] for v in versions}
        out["repos"][repo] = {
            "issues": [i["issue"] for i in iss], "rolled_back": r["rolled_back"], "running": r["running"],
            "skipped": r["skipped"],
            "groups": {g: metrics(v) for g, v in groups.items()},
            "by_version": {g: metrics(v) for g, v in by_version.items()},
            "prediction": prediction(iss),
            "digest_check": digest_check(iss, r["digest"]),
            "per_issue": [{k: i[k] for k in ("issue", "version", "outcome", "template", "size", "cost",
                                             "human_answers", "attempt_duration_s", "elapsed_s")}
                          | {"stops_needs_human": sum(1 for s in i["stops"] if codes.asks_person(s))}   # 1.5.7 P5
                          for i in iss],
        }
        if quality is not None:
            rows = q.get(repo, {}).get("rows") or []
            mine = out["repos"][repo]
            for key, sets in (("groups", groups), ("by_version", by_version)):
                for g, v in sets.items():
                    nums = {i["issue"] for i in v}
                    mine[key][g]["pr-review-fix"] = quality_metrics([x for x in rows if x["issue"] in nums])
            mine["github"] = {"error": q.get(repo, {}).get("error"), "prs": rows}
    return out


# --- markdown --------------------------------------------------------------------------------------------------------

def _v(x, unit=""):
    if x is None:
        return NONE
    if isinstance(x, float):
        return f"{x:,.2f}{unit}"
    return f"{x}{unit}"


def _q(q, money=False, hours=False):
    if not q or not q["n"]:
        return NONE
    f = (lambda x: f"${x:,.2f}") if money else (lambda x: f"{x / 3600:,.2f}h") if hours else (lambda x: f"{x:g}")
    return f"{f(q['median'])} ({f(q['q1'])}–{f(q['q3'])}, n={q['n']})"


def _counts(d):
    return " · ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))) if d else NONE


def _ratio(a, b):
    return f"{a}/{b} ({a / b:.0%})" if b else NONE


def _rows(rep):
    for repo, r in rep["repos"].items():
        for g, m in r["groups"].items():
            yield repo, g, m


def _section(lines, key, header, cells, rep, definition=None):
    name, definition, source = definition or DEFINITIONS[key]
    lines += [f"## {name}", "", f"- 정의: {definition}", f"- 원천: {source}", "",
              "| 저장소 | 구간 | 이슈 | " + " | ".join(header) + " |", "|---|---|---|" + "---|" * len(header)]
    for repo, g, m in _rows(rep):
        row = cells(m) if m["issues"] else [NONE] * len(header)
        lines.append(f"| {repo} | {g} | {m['issues']} | " + " | ".join(row) + " |")
    lines.append("")


def _buckets(d):
    return " · ".join(f"{BUCKET_LABEL[b]} {d[b]}" for b in BUCKETS if d.get(b)) or "0" if d is not None else NONE


QUALITY_HEADER = ["PR", "상태", "PR 리뷰 수정 비율", "(머지된 PR)", "(참고) 엔진 밖 코드 커밋만", "사람 리뷰 항목 (PR 수)",
                  "CHANGES_REQUESTED (PR 수)", "사람 스레드 / 전체", "PR 생성 뒤 커밋", "첫 사람 항목 뒤 커밋",
                  "pr-review 회차 · 엔진이 안 읽은 사람 항목", "히스토리 다시 씀", "머지까지"]


def _quality_cells(q):
    if not isinstance(q, dict) or not q["prs"]:
        return [str(q["prs"]) if isinstance(q, dict) else M5] + [NONE] * (len(QUALITY_HEADER) - 1)
    rf, rm, ro = q["review_fix"], q["review_fix_merged"], q["review_fix_outside_only"]
    return [str(q["prs"]), _counts(q["states"]), _ratio(rf["fixed"], rf["known"]), _ratio(rm["fixed"], rm["known"]),
            _ratio(ro["fixed"], ro["known"]),
            f"{q['human_items']} ({q['prs_with_human_items']})" if q["human_items"] is not None else NONE,
            f"{q['changes_requested']} ({q['prs_with_changes_requested']})" if q["changes_requested"] is not None
            else NONE,
            f"{q['human_threads']} / {q['threads']}" if q["threads"] is not None else NONE,
            _buckets(q["added"]), _buckets(q["after_review"]),
            f"{q['pr_review_rounds']} · {_v(q['items_engine_did_not_read'])}", str(q["rewritten"]),
            _q(q["merge_s"], hours=True)]


def _quality_markdown(lines, rep):
    _section(lines, "pr-review-fix", QUALITY_HEADER, lambda m: _quality_cells(m["pr-review-fix"]), rep,
             definition=QUALITY_DEFINITION)
    g = rep["github"]
    lines += [f"- gh 호출 {g['calls']}회 (상한 {g['calls_max']}회·{g['time_s']}초)"
              + (f" · 상한으로 읽지 않음: {', '.join(g['skipped'][:20])}" + (" …" if len(g["skipped"]) > 20 else "")
                 if g["skipped"] else ""), ""]
    lines += ["### PR 리뷰 수정 비율 — 엔진 버전별", "", "| 저장소 | 버전 | " + " | ".join(QUALITY_HEADER) + " |",
              "|---|---|" + "---|" * len(QUALITY_HEADER)]
    for repo, r in rep["repos"].items():
        for v, m in r["by_version"].items():
            lines.append(f"| {repo} | {v} | " + " | ".join(_quality_cells(m["pr-review-fix"])) + " |")
    lines += ["", "### 엔진 PR 하나씩", "",
              "| 저장소 | 이슈 | PR | 버전 | 상태 | 머지까지 | 사람 항목 | CR | 사람 스레드 | PR 생성 뒤 커밋 | 첫 사람 항목 뒤 | "
              "엔진 밖 코드/문서만 | pr-review 회차·답 | 엔진이 안 읽은 항목 | 리뷰 수정 | 없음 이유 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for repo, r in rep["repos"].items():
        if r["github"]["error"]:
            lines.append(f"| {repo} | {r['github']['error']} |" + " |" * 14)
        for x in r["github"]["prs"]:
            why = "; ".join(x["why_none"] + [f"{k}: {v}" for k, v in sorted(x["errors"].items())]) or ""
            lines.append(
                f"| {repo} | #{x['issue']} | #{x['number']} | {x['version']} | {x['state'] or NONE} | "
                f"{_v(round(x['merge_s'] / 3600, 2)) + 'h' if x['merge_s'] is not None else NONE} | "
                f"{_v(x['human_items'])} | {_v(x['changes_requested'])} | "
                f"{_v(x['human_threads'])}{'+' if x['threads_more'] else ''} | {_buckets(x['added'])} | "
                f"{_buckets(x['after_review'])} | {_v(x['outside_code'])}/{_v(x['outside_docs_only'])} | "
                f"{x['pr_review_rounds']} {_counts(x['pr_review_answers']) if x['pr_review_answers'] else ''} | "
                f"{_v(x['items_engine_did_not_read'])} | "
                f"{NONE if x['review_fix'] is None else ('예' if x['review_fix'] else '아니오')}"
                f"{' (다시 씀)' if x['rewritten'] else ''} | {why} |")
    lines.append("")


def to_markdown(rep, classes=None):
    names = dict((classes or load_classes())["classes"])
    lines = [f"# engine.py metrics — {rep['generated_at']}", "",
             f"- 기록: `{rep['records']}` · 기간: {rep['since'] or '처음'} ~ {rep['until'] or '끝'} ({rep['window']})",
             "- 값이 없으면 \"없음\" (0 이 아님). 사분위 표기: 중앙 (q1–q3, n). 진행 중(lock) 폴더는 뺌.", ""]
    for repo, r in rep["repos"].items():
        lines.append(f"- {repo}: 이슈 {len(r['issues'])} · rolled-back 폴더 {len(r['rolled_back'])} · 진행 중 "
                     f"{', '.join('#%d' % n for n in r['running']) or NONE} · 읽지 못함 {len(r['skipped'])}")
    lines.append("")
    _section(lines, "human-questions", ["needs_human 정지", "코드별", "원인별(A13)", "사람 답", "(참고) test-change-allowed"],
             lambda m: [str(m["human-questions"]["stops"]), _counts(m["human-questions"]["by_code"]),
                        _counts(m["human-questions"]["by_cause"]), str(m["human-questions"]["human_answers"]),
                        str(m["human-questions"]["test_change_allowed"])], rep)
    _section(lines, "rule-stops", ["정지(전체)", "분류(전체)", "needs_human", "needs_leader", "미분류"],
             lambda m: [str(m["rule-stops"]["stops"]),
                        _counts({names.get(k, k): v for k, v in m["rule-stops"]["by_class"].items()}),
                        _counts({names.get(k, k): v for k, v in m["rule-stops"]["by_class_to"].get(NEEDS_HUMAN, {}).items()}),
                        _counts({names.get(k, k): v for k, v in m["rule-stops"]["by_class_to"].get(NEEDS_LEADER, {}).items()}),
                        str(len(m["rule-stops"]["unclassified"]))], rep)
    _section(lines, "cost", ["전체 이슈 total", "role", "leader", "완료 이슈 total", "split 을 leader_calls 로", "카나리(이슈 밖)"],
             lambda m: [_q(m["cost"]["total"], money=True), _q(m["cost"]["role"], money=True),
                        _q(m["cost"]["leader"], money=True), _q(m["cost"]["done_total"], money=True),
                        str(m["cost"]["split_from_leader_calls"]),
                        f"{m['cost']['canary']['runs']}회 ${m['cost']['canary']['cost_usd']:.2f}"
                        if m["cost"]["canary"]["runs"] else NONE], rep)
    local = any("local_fallback" in m["reruns"] for _, _, m in _rows(rep) if m["issues"])       # 1.5.11 R2
    name, definition, source = DEFINITIONS["reruns"]
    _section(lines, "reruns", ["리더 rerun(상황별)", "back-to", "back-to 원인", "reverify", "Σ on_fail_count",
                               "done-gate rerun"] + (["로컬 대체(코드별)"] if local else []),
             lambda m: [_counts(m["reruns"]["leader_rerun"]), str(m["reruns"]["back_to"]),
                        _counts(m["reruns"]["back_to_by_cause"]), str(m["reruns"]["reverify"]),
                        str(m["reruns"]["on_fail_sum"]),
                        _ratio(m["reruns"]["done_gate"]["rerun"], m["reruns"]["done_gate"]["sessions"])]
             + ([_local_fallback(m["reruns"].get("local_fallback"))] if local else []), rep,
             definition=(name, definition + LOCAL_FALLBACK_DEFINITION, source) if local else None)
    _section(lines, "time", ["이슈당 시도 시간 합", "사람 대기(회당)", "답 없는 대기", "경과(전체)", "경과(완료)"],
             lambda m: [_q(m["time"]["attempt_duration_s"], hours=True), _q(m["time"]["human_wait_s"], hours=True),
                        str(m["time"]["human_wait_open"]), _q(m["time"]["elapsed_s"], hours=True),
                        _q(m["time"]["done_elapsed_s"], hours=True)], rep)

    def eff(m):
        out = []
        for s in REVIEW_EFFECT_STEPS:
            e = m["review-effect"]["findings_to_change"][s]
            out.append(f"{_ratio(e['matched'], e['in_next'])} (지적 {e['findings']}, file 없음 {e['no_file']}, "
                       f"다음 시도 없음 {e['no_next']})" if e["findings"] else NONE)
        out.append(" · ".join(f"{k} {_ratio(v['block'], v['pass'] + v['block'])}"
                              for k, v in m["review-effect"]["block_ratio"].items()) or NONE)
        return out
    _section(lines, "review-effect", ["review-design", "qa", "단계별 block"], eff, rep)
    _section(lines, "turns", ["전체", "종류별"],
             lambda m: [_q(m["turns"]["all"]),
                        " · ".join(f"{k} {_q(v)}" for k, v in m["turns"]["by_kind"].items()) or NONE], rep)
    if "github" in rep:
        _quality_markdown(lines, rep)
    else:
        _section(lines, "pr-review-fix", ["값"], lambda m: [M5], rep)

    name, definition, source = DEFINITIONS["prediction"]
    lines += [f"## {name}", "", f"- 정의: {definition}", f"- 원천: {source}", "",
              "| 저장소 | 템플릿 | 규모 | 이슈 | 비용 | 경과 | 시도 시간 합 |", "|---|---|---|---|---|---|---|"]
    for repo, r in rep["repos"].items():
        for p in r["prediction"]:
            lines.append(f"| {repo} | {p['template']} | {p['size']} | {p['issues']} | {_q(p['cost'], money=True)} | "
                         f"{_q(p['elapsed_s'], hours=True)} | {_q(p['attempt_duration_s'], hours=True)} |")
        if not r["prediction"]:
            lines.append(f"| {repo} | {NONE} | | | | | |")
    lines += ["", "## 엔진 버전별", "",
              "| 저장소 | 버전 | 이슈 | 결말 | needs_human 정지 | 사람 답 | 규칙 후보 | 미분류 | 비용 중앙 | 리더 rerun | "
              "back-to | 경과 중앙 |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for repo, r in rep["repos"].items():
        for v, m in r["by_version"].items():
            lines.append(f"| {repo} | {v} | {m['issues']} | {_counts(m['outcomes'])} | {m['human-questions']['stops']} | "
                         f"{m['human-questions']['human_answers']} | {m['rule-stops']['by_class'].get('rule-candidate', 0)} | "
                         f"{len(m['rule-stops']['unclassified'])} | {_v(m['cost']['total']['median'])} | "
                         f"{sum(m['reruns']['leader_rerun'].values())} | {m['reruns']['back_to']} | "
                         f"{_q(m['time']['elapsed_s'], hours=True)} |")
    hinted = any("hint" in u for r in rep["repos"].values() for u in r["groups"]["전체"]["rule-stops"]["unclassified"])
    lines += ["", "## 미분류 정지 목록", "", "| 저장소 | 폴더 | 시각 | to | code | step | 무엇으로 갈랐나 | 왜 미분류 |"
              + (" 추정 |" if hinted else ""), "|---|---|---|---|---|---|---|---|" + ("---|" if hinted else "")]
    for repo, r in rep["repos"].items():
        for u in r["groups"]["전체"]["rule-stops"]["unclassified"]:
            lines.append(f"| {repo} | {u['folder']} | {u['ts']} | {u['to']} | {u['code']} | {u['step']} | "
                         f"`{u['key']}` | {u['why']} |" + (f" {hint_cell(u.get('hint'), names)} |" if hinted else ""))
    lines += ["", "## digest 대조 (정본 = state.json·log.jsonl)", "",
              "| 저장소 | digest 이슈 줄 | 읽지 못한 줄 | 줄 있는 이슈 | 줄 2개 이상 | 줄 없는 이슈 | 비용 다름(마지막 줄 vs state) | "
              "사람 답 수 다름 |", "|---|---|---|---|---|---|---|---|"]
    for repo, r in rep["repos"].items():
        d = r["digest_check"]
        cm = "; ".join(f"#{c['issue']} {_v(c['digest_latest'])} vs {_v(c['state'])} (줄 {c['digest_lines']}, 줄 합 "
                       f"{_v(c['digest_sum'])})" for c in d["cost_mismatch"]) or NONE
        hm = "; ".join(f"#{c['issue']} digest {c['digest_latest']} vs log {c['log_answer_human']}"
                       f"(+test-change {c['log_test_change_allowed']})" for c in d["human_answer_mismatch"]) or NONE
        lines.append(f"| {repo} | {d['lines']} | {d['broken']} | {d['issues_with_lines']} | {d['issues_multi_line']} | "
                     f"{', '.join('#%d' % n for n in d['no_line']) or NONE} | {cm} | {hm} |")
    return "\n".join(lines) + "\n"


# --- 1.2.0 M5: GitHub quality of the engine PRs (the records side and the pure computation) --------------------------

SHA = re.compile(r"\A[0-9a-f]{40}\Z")
BY_ENGINE, BY_ENGINE_REVIEW, BY_ENGINE_ANSWER = "engine", "engine-pr-review", "engine-human-answer"
BY_OUTSIDE, BY_MERGE = "outside", "merge"
BUCKETS = (BY_ENGINE_REVIEW, BY_ENGINE_ANSWER, BY_ENGINE, BY_OUTSIDE, BY_MERGE)
BUCKET_LABEL = {BY_ENGINE_REVIEW: "엔진(pr-review 뒤)", BY_ENGINE_ANSWER: "엔진(사람 답 뒤)", BY_ENGINE: "엔진(그 밖)",
                BY_OUTSIDE: "엔진 밖", BY_MERGE: "머지 커밋"}
REQUESTED = (BY_ENGINE_REVIEW, BY_ENGINE_ANSWER)
"""Engine changes a human asked for after the PR existed: a pr-review resume, or a human answer."""
HUMAN_MARKERS = ("<!-- guild:", "<!-- gx:")  # old-channel: comments the engine wrote before the rename
"""metrics/metrics.md §1 '사람': a Guild marker anywhere in the body is not a person's (# old-channel: <!-- gx:)."""


def _sha(x):
    return x if isinstance(x, str) and SHA.match(x) else None


def _ranges(state, log):
    """[(from, to)] the engine recorded as people's commits: state.human_commits, remote-fast-forward lines, the
    fast-forward of pr-review stops (driver._record_human_commits keeps the same ranges)."""
    out = []
    for r in (state or {}).get("human_commits") or ():
        if isinstance(r, dict) and _sha(r.get("from")) and _sha(r.get("to")):
            out.append((r["from"], r["to"]))
    for l in log:
        d = l.get("data") if isinstance(l.get("data"), dict) else {}
        ff = d if l.get("event") == codes.LogEvent.REMOTE_FAST_FORWARD.value else \
            d.get("fast_forward") if l.get("event") == codes.LogEvent.STOP.value and \
            l.get("code") == codes.StopReason.PR_REVIEW.value else None
        if isinstance(ff, dict) and _sha(ff.get("from")) and _sha(ff.get("to")) and (ff["from"], ff["to"]) not in out:
            out.append((ff["from"], ff["to"]))
    return out


def engine_prs(log, state):
    """[{number, created_at, creation_head, heads, human_ranges, pr_review, engine_comment_ids}] — what an Issue's
    records say of each pull request the engine created (`pr-created` lines; read only, no GitHub):
      creation_head   the last `push` sha at or before the pr-created line (the PR's first head)
      heads           [(ts, sha, cause)] of every sha the engine made or pushed (commit · push · pr-updated lines);
                      cause = engine-pr-review when a pr-review stop came after the PR and before it, else
                      engine-human-answer when a human answer did, else engine
      pr_review       pr-review stops after the PR (ts, item ids, fast-forward) and the answers to them
    """
    created = [(l.get("ts"), (l.get("data") or {}).get("number")) for l in log
               if l.get("event") == codes.LogEvent.PR_CREATED.value and isinstance(l.get("data"), dict)]
    created = [(ts, n) for ts, n in created if isinstance(ts, str) and type(n) is int and n > 0]
    out, seen = [], set()
    for ts, n in created:
        if n in seen:
            continue
        seen.add(n)
        pushes = [l for l in log if l.get("event") == codes.LogEvent.PUSH.value and isinstance(l.get("ts"), str)
                  and l["ts"] <= ts and _sha((l.get("data") or {}).get("sha"))]
        reviews = [l for l in log if l.get("event") == codes.LogEvent.STOP.value
                   and l.get("code") == codes.StopReason.PR_REVIEW.value and str(l.get("ts") or "") >= ts]
        answers = [l for l in log if codes.is_human_answer(l) and str(l.get("ts") or "") > ts]
        heads = []
        for l in log:
            ev, d = l.get("event"), l.get("data") if isinstance(l.get("data"), dict) else {}
            sha = _sha(d.get("sha")) if ev in (codes.LogEvent.COMMIT.value, codes.LogEvent.PUSH.value) else \
                _sha(d.get("head")) if ev == codes.LogEvent.PR_UPDATED.value else None
            at = l.get("ts")
            if not sha or not isinstance(at, str):
                continue
            cause = BY_ENGINE
            if at > ts and any(ts <= str(r.get("ts")) <= at for r in reviews):
                cause = BY_ENGINE_REVIEW
            elif at > ts and any(ts < str(a.get("ts")) <= at for a in answers):
                cause = BY_ENGINE_ANSWER
            heads.append((at, sha, cause))
        heads.sort(key=lambda h: h[0])
        rounds = []
        for r in reviews:
            d = r.get("data") if isinstance(r.get("data"), dict) else {}
            rounds.append({"ts": r.get("ts"), "items": [i.get("id") for i in d.get("items") or ()
                                                        if isinstance(i, dict) and isinstance(i.get("id"), str)],
                           "fast_forward": d.get("fast_forward") if isinstance(d.get("fast_forward"), dict) else None})
        ans = {}
        for l in log:
            if l.get("event") == codes.LogEvent.ANSWER.value and l.get("code") == codes.StopReason.PR_REVIEW.value \
                    and str(l.get("ts") or "") >= ts:
                _add(ans, f"{l.get('who')}:{(l.get('data') or {}).get('answer') or l.get('answer') or '?'}")
        gs = (state or {}).get("github") if isinstance((state or {}).get("github"), dict) else {}
        out.append({"number": n, "created_at": ts,
                    "creation_head": (_sha((pushes[-1].get("data") or {}).get("sha")) if pushes else None),
                    "heads": heads, "human_ranges": _ranges(state, log),
                    "pr_review": {"rounds": rounds, "answers": ans},
                    "engine_comment_ids": [i for i in gs.get("engine_comment_ids") or () if type(i) is int]})
    return out


def _reach(starts, parents):
    """The commits of `parents` ({sha: [parent sha]}) reachable from `starts` (themselves included)."""
    seen, stack = set(), [s for s in starts if s in parents]
    while stack:
        c = stack.pop()
        if c in seen:
            continue
        seen.add(c)
        stack += [p for p in parents.get(c) or () if p in parents and p not in seen]
    return seen


def added_commits(rec, commits, creation_authored=None):
    """(rows, why, rewritten): the PR's commits (GitHub, [{sha, parents, date, authored}]) that came after the PR was
    created — each in a bucket: merge (two parents: a base merge, GitHub "Update branch"), outside (in a range the
    engine recorded as people's, or reached by no engine sha), else the cause of the first engine head that reaches
    it. When the PR's first head is not among its commits the branch was rewritten after the PR (a force-push keeps
    each commit's author date): with `creation_authored` (that head's author date) the commits authored at or before
    it are the PR's first ones (rewritten = True); without it rows = None and `why`."""
    parents = {c["sha"]: list(c["parents"]) for c in commits}
    rewritten = False
    if rec.get("creation_head") and rec["creation_head"] in parents:
        before = _reach([rec["creation_head"]], parents)
    elif rec.get("creation_head") and isinstance(creation_authored, str) and \
            all(isinstance(c.get("authored"), str) for c in commits):
        before, rewritten = {c["sha"] for c in commits if c["authored"] <= creation_authored}, True
    else:
        return None, "PR 을 만들 때의 head 가 GitHub 의 PR 커밋 목록에 없음 (그 뒤 히스토리를 다시 씀)", False
    human = set()
    for f, t in rec.get("human_ranges") or ():
        if t in parents:
            human |= _reach([t], parents) - _reach([f], parents)
    first = {}
    for _, sha, cause in rec.get("heads") or ():
        for c in _reach([sha], parents):
            first.setdefault(c, cause)
    rows = []
    for c in commits:
        if c["sha"] in before:
            continue
        if len(c["parents"]) >= 2:
            b = BY_MERGE
        elif c["sha"] in human or c["sha"] not in first:
            b = BY_OUTSIDE
        else:
            b = first[c["sha"]]
        rows.append({"sha": c["sha"], "date": c.get("date"), "bucket": b})
    return rows, None, rewritten


def _human_thread(first):
    a = (first or {}).get("author") or {}
    body = (first or {}).get("body") or ""
    bot = not a or a.get("__typename") == "Bot" or str(a.get("login") or "").endswith("[bot]")
    return not bot and not any(m in body for m in HUMAN_MARKERS)


def _seconds(a, b):
    x, y = _epoch(a), _epoch(b)
    return round(y - x, 3) if x is not None and y is not None else None


def pr_quality(issue, version, rec, gh):
    """One engine PR's quality row from its record (`engine_prs`) and what GitHub answered (`gh`: {pr, items,
    threads, commits, files} — each a value or {"error": text}). A part GitHub did not answer is None ("없음")."""
    def ok(k):
        v = gh.get(k)
        return None if v is None or (isinstance(v, dict) and "error" in v) else v
    pr, items, threads, commits, files = ok("pr"), ok("items"), ok("threads"), ok("commits"), ok("files") or {}
    creation = ok("creation") or {}
    errors = {k: v["error"] for k, v in gh.items() if isinstance(v, dict) and "error" in v}
    row = {"issue": issue, "number": rec["number"], "version": version, "created_at": rec["created_at"],
           "state": None, "merged_at": None, "merge_s": None, "human_items": None, "changes_requested": None,
           "threads": None, "human_threads": None, "threads_more": None, "first_human_item": None, "added": None,
           "after_review": None, "outside_docs_only": None, "outside_code": None, "review_fix": None,
           "pr_review_rounds": len(rec["pr_review"]["rounds"]), "pr_review_answers": rec["pr_review"]["answers"],
           "items_engine_did_not_read": None, "rewritten": None, "errors": errors, "why_none": []}
    if pr:
        row["state"] = "merged" if pr.get("merged_at") else str(pr.get("state") or "?")
        row["merged_at"] = pr.get("merged_at")
        row["merge_s"] = _seconds(pr.get("created_at"), pr.get("merged_at")) if pr.get("merged_at") else None
    if items is not None:
        row["human_items"] = len(items)
        row["changes_requested"] = sum(1 for i in items if i.get("state") == "CHANGES_REQUESTED")
        row["first_human_item"] = min((str(i.get("created_at")) for i in items if i.get("created_at")), default=None)
        read = {x for r in rec["pr_review"]["rounds"] for x in r["items"]}
        row["items_engine_did_not_read"] = sum(1 for i in items if i.get("id") not in read)
    if threads is not None:
        row["threads"], row["human_threads"], row["threads_more"] = threads["total"], threads["human"], threads["more"]
    if commits is None:
        row["why_none"].append("PR 커밋을 읽지 못함")
        return row
    rows, why, row["rewritten"] = added_commits(rec, commits, creation.get("authored"))
    if rows is None:
        row["why_none"].append(why)
        return row
    row["added"] = {b: sum(1 for r in rows if r["bucket"] == b) for b in BUCKETS}
    if row["first_human_item"] is not None:
        row["after_review"] = {b: sum(1 for r in rows if r["bucket"] == b and str(r["date"] or "") >= row["first_human_item"])
                               for b in BUCKETS}
    outside = [r["sha"] for r in rows if r["bucket"] == BY_OUTSIDE]
    code, docs, unknown = 0, 0, 0
    for sha in outside:
        paths = files.get(sha)
        if not isinstance(paths, list):
            unknown += 1
        elif paths and all(SPECS_PATH.match(p) for p in paths):
            docs += 1
        else:
            code += 1
    row["outside_docs_only"], row["outside_code"] = docs, code
    if row["added"][BY_ENGINE_REVIEW] or row["added"][BY_ENGINE_ANSWER] or code:
        row["review_fix"] = True
    elif unknown:
        row["why_none"].append(f"엔진 밖 커밋 {unknown}개의 파일을 읽지 못함")
    else:
        row["review_fix"] = False
    return row


def _ratio_of(rows):
    known = [r for r in rows if r["review_fix"] is not None]
    fixed = sum(1 for r in known if r["review_fix"])
    return {"fixed": fixed, "known": len(known), "ratio": round(fixed / len(known), 4) if known else None}


def quality_metrics(rows):
    """The M5 cell of a group of PR quality rows (`pr_quality`); a count over no answered PR is None, not 0."""
    def total(k, rs):
        rs = [r for r in rs if r[k] is not None]
        return sum(r[k] for r in rs) if rs else None

    def prs_with(k, rs):
        rs = [r for r in rs if r[k] is not None]
        return sum(1 for r in rs if r[k]) if rs else None
    states = {}
    for r in rows:
        _add(states, str(r["state"]) if r["state"] else NONE)
    with_added = [r for r in rows if r["added"] is not None]
    merged = [r for r in rows if r["state"] == "merged"]
    return {
        "prs": len(rows), "states": states,
        "review_fix": _ratio_of(rows), "review_fix_merged": _ratio_of(merged),
        "review_fix_outside_only": {"fixed": sum(1 for r in with_added if r.get("outside_code")),
                                    "known": len(with_added)},
        "human_items": total("human_items", rows), "prs_with_human_items": prs_with("human_items", rows),
        "changes_requested": total("changes_requested", rows),
        "prs_with_changes_requested": prs_with("changes_requested", rows),
        "human_threads": total("human_threads", rows), "threads": total("threads", rows),
        "added": {b: sum(r["added"][b] for r in with_added) for b in BUCKETS} if with_added else None,
        "after_review": {b: sum(r["after_review"][b] for r in rows if r["after_review"]) for b in BUCKETS}
        if any(r["after_review"] for r in rows) else None,
        "pr_review_rounds": sum(r["pr_review_rounds"] for r in rows),
        "items_engine_did_not_read": total("items_engine_did_not_read", rows),
        "merge_s": quartiles([r["merge_s"] for r in merged]),
        "rewritten": sum(1 for r in rows if r["rewritten"]),
        "errors": sum(1 for r in rows if r["errors"]),
    }


# --- 1.2.0 M5: reading GitHub (engine.py metrics --github; read only, bounded like ghfacts) --------------------------

QUALITY_CALLS_MAX = 600            # gh calls per run (about 6 per PR + one per people's commit)
QUALITY_TIME_S = 900               # seconds per run: no call starts after that
QUALITY_CALL_TIMEOUT_S = defaults.GITHUB_FACTS_CALL_TIMEOUT_S
QUALITY_FILES_MAX = 10             # people's commits per PR whose files are read
THREADS_QUERY = ("query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){"
                 "reviewThreads(first:100){pageInfo{hasNextPage} nodes{comments(first:1){nodes{author{__typename "
                 "login} body}}}}}}}")
"""metrics/metrics.md §1 / collect.review_threads: a thread is a person's when its first comment is (one page)."""
QUALITY_DEFINITION = (
    "PR 리뷰 수정 비율",
    "엔진 PR(기록의 pr-created 번호) 중, PR 을 만든 뒤 사람이 요청한 코드 변경이 더해진 PR / 커밋을 판정할 수 있는 PR. "
    "PR 을 만든 뒤의 커밋(GitHub PR 커밋 중 첫 head = pr-created 직전 push 에서 닿지 않는 것)을 나눔: 머지 커밋(부모 2, "
    "base 맞춤·Update branch — 제외) / 엔진 밖(state.human_commits·fast-forward 범위, 또는 엔진 sha 어디서도 닿지 않음; "
    "docs/specs/N/ 만 바꾼 것은 제외) / 엔진(pr-review 정지 뒤 push = pr-review 재개, 사람 답 뒤 push, 그 밖). 수정 = 엔진 밖 "
    "코드 커밋 또는 엔진(pr-review 뒤·사람 답 뒤) 커밋이 하나라도. 사람 리뷰 항목·CHANGES_REQUESTED = github.pr_review_items "
    "(엔진 pr-review 와 같은 필터: collaborator, 엔진 표지·엔진 댓글 id 제외). PR 뒤 히스토리를 다시 쓴 PR(첫 head 가 목록에 "
    "없음)은 그 head 의 author date 이하로 쓴 커밋을 PR 전 커밋으로 (히스토리 다시 씀 칸). 사람 스레드 = reviewThreads 첫 댓글이 봇·Guild "
    "표지가 아닌 것(metrics.md §1). 머지까지 = GitHub createdAt → mergedAt. GitHub 이 답하지 않은 칸은 없음",
    "log.jsonl·state.json + gh 읽기(pulls/N, pr_review_items, graphql reviewThreads, pulls/N/commits, commits/SHA)")


class QualitySkip(Exception):
    """A gh call was not made: the call or time limit of the run was reached."""


class GhBudget:
    """At most `calls` gh calls and `seconds` in all for one run (ghfacts._Budget's way): no call starts after
    that, each call's timeout ends with the time left."""

    def __init__(self, calls=QUALITY_CALLS_MAX, seconds=QUALITY_TIME_S, clock=time.monotonic):
        self.left, self.clock, self.calls_max, self.seconds = calls, clock, calls, seconds
        self.deadline = clock() + seconds
        self.used, self.skipped = 0, []

    def call(self, gh, what, *args, input=None):
        if self.left <= 0 or self.clock() >= self.deadline:
            self.skipped.append(what)
            raise QualitySkip(what)
        self.left -= 1
        self.used += 1
        timeout = max(1, min(QUALITY_CALL_TIMEOUT_S, int(self.deadline - self.clock()) + 1))
        return gh.call(*args, input=input, timeout=timeout)


class BoundedGh:
    """A github.Gh look-alike whose every call goes through a GhBudget — github.Gh.api / path and
    github.pr_review_items run on it unchanged (read calls only: metrics never writes)."""
    path = github.Gh.path
    api = github.Gh.api

    def __init__(self, gh, budget):
        self.repo, self.owner = gh.repo, gh.repo.split("/", 1)[0]
        self._gh, self._budget, self.what = gh, budget, "?"

    def call(self, *args, input=None, timeout=None):
        return self._budget.call(self._gh, self.what, *args, input=input)


def _part(bgh, what, fn):
    bgh.what = what
    try:
        return fn()
    except QualitySkip:
        return {"error": "읽지 않음 (이번 실행의 gh 호출·시간 상한)"}
    except (github.GhError, ValueError, TypeError, KeyError, AttributeError, OSError) as e:
        return {"error": f"읽기 실패 ({str(e)[:200]})"}


def _read_pr(bgh, n):
    row = bgh.api("GET", bgh.path("pulls", n))
    if not isinstance(row, dict) or row.get("number") != n:
        raise github.GhError(f"PR {n}: unexpected answer")
    return {k: row.get(k) for k in ("state", "created_at", "merged_at", "closed_at")}


def _read_threads(bgh, n):
    owner, name = bgh.repo.split("/", 1)
    out = json.loads(bgh.call("api", "graphql", "-f", "query=" + THREADS_QUERY, "-f", f"o={owner}", "-f",
                              f"n={name}", "-F", f"p={n}"))
    rt = out["data"]["repository"]["pullRequest"]["reviewThreads"]
    nodes = [t for t in rt["nodes"] if isinstance(t, dict)]
    firsts = [((t.get("comments") or {}).get("nodes") or [None])[0] for t in nodes]
    return {"total": len(nodes), "human": sum(1 for f in firsts if _human_thread(f)),
            "more": bool((rt.get("pageInfo") or {}).get("hasNextPage"))}


def _read_commits(bgh, n):
    rows = bgh.api("GET", bgh.path("pulls", n, "commits"), paginate=True) or []
    if not isinstance(rows, list):
        raise github.GhError("commits: not a list")
    out = []
    for c in rows:
        s = _sha(c.get("sha"))
        if not s:
            raise github.GhError("a commit without a sha")
        out.append({"sha": s, "parents": [p.get("sha") for p in c.get("parents") or () if isinstance(p, dict)],
                    "date": ((c.get("commit") or {}).get("committer") or {}).get("date"),
                    "authored": ((c.get("commit") or {}).get("author") or {}).get("date")})
    return out


def _read_creation(bgh, rec):
    """{"authored"} of the PR's first head (GET commits/SHA) — read only when the branch was rewritten after it."""
    row = bgh.api("GET", bgh.path("commits", rec["creation_head"]))
    if not isinstance(row, dict) or row.get("sha") != rec["creation_head"]:
        raise github.GhError("commit: unexpected answer")
    return {"authored": ((row.get("commit") or {}).get("author") or {}).get("date")}


def _read_files(bgh, rec, commits, creation):
    """{sha: [paths]} of the PR's people's commits (at most QUALITY_FILES_MAX); a commit not read is left out."""
    rows, _, _ = added_commits(rec, commits, creation.get("authored") if isinstance(creation, dict) else None)
    out = {}
    for r in [r for r in rows or () if r["bucket"] == BY_OUTSIDE][:QUALITY_FILES_MAX]:
        got = _part(bgh, f"commit {r['sha'][:12]}", lambda: bgh.api("GET", bgh.path("commits", r["sha"])))
        if isinstance(got, dict) and "error" not in got:
            out[r["sha"]] = [f.get("filename") for f in got.get("files") or () if isinstance(f, dict)]
    return out


def read_github(bgh, rec):
    """{pr, items, threads, commits, creation, files} of one engine PR (read only; a part that failed is
    {"error": …}; `creation` only when the PR's first head is not among its commits)."""
    n = rec["number"]
    got = {"pr": _part(bgh, f"PR #{n}", lambda: _read_pr(bgh, n)),
           "items": _part(bgh, f"PR #{n} reviews", lambda: github.pr_review_items(bgh, n, {}, rec["engine_comment_ids"])),
           "threads": _part(bgh, f"PR #{n} threads", lambda: _read_threads(bgh, n)),
           "commits": _part(bgh, f"PR #{n} commits", lambda: _read_commits(bgh, n))}
    got["creation"] = None
    if isinstance(got["commits"], list) and rec.get("creation_head") and \
            rec["creation_head"] not in {c["sha"] for c in got["commits"]}:
        got["creation"] = _part(bgh, f"PR #{n} first head", lambda: _read_creation(bgh, rec))
    got["files"] = _read_files(bgh, rec, got["commits"], got["creation"]) if isinstance(got["commits"], list) else {}
    return got


def quality_scan(scanned, make_gh, budget=None):
    """{repo: {rows, error}} — every engine PR of the scanned Issues read from GitHub (one budget for the run).
    `make_gh(repo)` = a github.Gh (read calls only); when it fails every PR of the repository is unanswered."""
    budget = budget or GhBudget()
    out = {}
    for repo, r in scanned.items():
        try:
            bgh, err = BoundedGh(make_gh(repo), budget), None
        except (github.GhError, ValueError, OSError) as e:
            bgh, err = None, f"gh 를 쓸 수 없음 ({str(e)[:200]})"
        rows = []
        for i in sorted(r["issues"], key=lambda i: i["issue"]):
            for rec in i["prs"]:
                got = read_github(bgh, rec) if bgh else {k: {"error": err} for k in ("pr", "items", "threads",
                                                                                         "commits")}
                rows.append(pr_quality(i["issue"], i["version"], rec, got))
        out[repo] = {"rows": rows, "error": err}
    return out, {"calls": budget.used, "calls_max": budget.calls_max, "time_s": budget.seconds,
                 "skipped": list(budget.skipped)}


# --- 1.2.0 M6: complexity baseline (engine.py metrics complexity) -----------------------------------------------------

ENGINE_BRANCH = re.compile(r"(?:\A|/)(?:gld|gx)/(\d+)\Z")
"""An engine Issue branch (driver.BRANCH_PREFIX gld/, the old channel's gx/ (# old-channel: engine PRs before the rename)), local or remote-tracking."""
PR_SUBJECT = re.compile(r"\(#(\d+)\)\s*\Z")
MERGE_PR = re.compile(r"\AMerge pull request #(\d+) from (\S+)")
SYNC_MERGE = re.compile(r"\AMerge (?:branch|remote-tracking branch|commit)\b")
BOT_BRANCH = re.compile(r"(?:\A|/)(?:dependabot|renovate)/")
BOT_SUBJECT = re.compile(r"\A(?:Bump |build\(deps|chore\(deps)")
SPECS_PATH = re.compile(r"\Adocs/specs/\d+/")
PROCEDURE_PATH = re.compile(r"\Adocs/specs/\d+/procedure\.yaml\Z")
DIFF_MAX_BYTES = 32 * 1024 * 1024
REFS = gitopsmod.DEFAULT_LINE_REFS
"""--ref default: the first that resolves (1.5.6 E6: gitops.default_line, the one resolver)."""
ENGINE, OUTSIDE, UNKNOWN, BOT = "engine", "outside", "unknown", "bot"
WHO = (ENGINE, OUTSIDE, UNKNOWN, BOT)
WHO_LABEL = {ENGINE: "엔진 PR", OUTSIDE: "엔진 밖 PR", UNKNOWN: "구분 불가", BOT: "봇 PR"}
WHO_RULE = {
    ENGINE: "머지 커밋의 브랜치 이름이 gld/N·gx/N, 또는 squash 커밋이 docs/specs/N/procedure.yaml 을 바꿈(엔진만 씀), "  # old-channel: engine PRs before the rename used gx/N
            "또는 squash 커밋의 patch-id 가 로컬·원격 추적 gld/N·gx/N 브랜치(merge-base..끝)의 patch-id 와 같음",  # old-channel: same
    OUTSIDE: "PR 번호(제목 끝 (#N) 또는 Merge pull request)가 있고 위 셋도 docs/specs/N/ 도 아님 — 사람 또는 대화 세션. "
             "git 작성자는 모두 같은 사람이라 사람이 직접 썼는지는 가르지 못함",
    UNKNOWN: "docs/specs/N/ 은 바꾸지만 procedure.yaml 도 엔진 브랜치 일치도 없음 — 엔진 이전 에이전트 흐름(옛 Guild·SDD "
             "스킬) 또는 브랜치가 지워진 엔진 PR. git 만으로는 못 가름",
    BOT: "브랜치 dependabot/·renovate/ 또는 제목 'Bump '·'build(deps'·'chore(deps'",
}
"""Which PR is whose (git only — no GitHub call; what git cannot tell is UNKNOWN, never guessed)."""
COMPLEXITY_SCALARS = (
    ("files", "바뀐 파일"), ("files_new", "새 파일"), ("prod_added", "제품 코드 + 줄"), ("prod_removed", "제품 코드 - 줄"),
    ("functions", "새 함수"), ("classes", "새 클래스류"), ("function_len_median", "새 함수 길이 중앙"),
    ("function_len_max", "새 함수 길이 최대"), ("long_functions", "긴 함수(≥%d줄)" % complexitymod.LONG_FUNCTION),
    ("max_depth", "최대 중첩"), ("mean_depth", "평균 중첩"), ("deep_lines", "깊은 줄(≥%d)" % complexitymod.DEEP_DEPTH),
    ("dup_lines", "중복 줄"), ("test_added", "테스트 + 줄"), ("text_added", "문서·설정 + 줄"),
    ("files_binary", "이진 파일"), ("files_generated", "생성 파일"),
)
COMPLEXITY_DEFINITIONS = {
    "diff": "PR 하나 = 첫 부모 줄의 커밋 하나, diff = 첫 부모..그 커밋 (`git diff -M`, 3줄 문맥). 지표 정의는 "
            "gxengine/complexity.py 머리말",
    "parts": "제품 코드 / 테스트 = dart·ts(js)·python·기타 소스 확장자 파일을 policy.paths 이름 규칙(name_test)으로 나눔. "
             "문서·설정은 줄만, 이진·생성 파일은 개수만",
    "pooled": "묶음 합: 새 함수 길이는 그 묶음 모든 새 함수의 분포, 비율은 Σ분자/Σ제품 + 줄 ×100",
    "window": "커밋 날짜(%cs, since·until 포함). since 기본 = docs/specs/N/procedure.yaml 을 처음 바꾼 커밋 날짜",
}


class _Repo:
    """A repository read by metrics complexity: its folder and the environment its git calls start from."""

    def __init__(self, path, env=None):
        self.path, self.env = path, env


def _git(repo, *args, input=None):
    return gitopsmod.read_only(repo.path, ["-c", "log.showSignature=false", *args], input=input, base_env=repo.env)


DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--src-prefix=a/", "--dst-prefix=b/")


def _git_text(repo, *args, input=None):
    return _git(repo, *args, input=input).decode("utf-8", errors="replace")


def _resolve(repo, ref):
    """(ref, sha) of `ref`, else the default line (gitops.default_line) — MeasureError when none resolves."""
    try:
        return gitopsmod.default_line(repo.path, ref, repo.env)
    except gitopsmod.GitError:
        raise MeasureError(f"{repo.path}: no ref {ref or ' / '.join(REFS)} resolves") from None


def _first_parent(repo, head):
    """[(sha, [parents], date, subject)] of the first-parent line of `head`, newest first."""
    out = []
    for rec in _git_text(repo, "log", "--first-parent", "--no-color", "--format=%H%x1f%P%x1f%cs%x1f%s%x1e",
                         head).split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        sha, parents, date, subject = (rec.split("\x1f") + ["", "", ""])[:4]
        out.append((sha, parents.split(), date, subject))
    return out


def _specs_touch(repo, head):
    """{sha: [paths under docs/specs/<N>/]} of the first-parent commits that change something there."""
    out, cur = {}, None
    for line in _git_text(repo, "log", "--first-parent", "--no-color", "--no-renames", "--format=%x1e%H",
                          "--name-only", head, "--", "docs/specs").split("\n"):
        if line.startswith("\x1e"):
            cur = line[1:].strip()
            continue
        if cur and SPECS_PATH.match(line):
            out.setdefault(cur, []).append(line)
    return out


def _patch_id(repo, old, new):
    diff = _git(repo, *DIFF, "--no-renames", old, new)
    if not diff.strip():
        return None
    got = _git_text(repo, "patch-id", "--stable", input=diff).split()
    return got[0] if got else None


def engine_branches(repo, head):
    """({patch-id: [issue]}, {tip sha: issue}) of the gld/N · gx/N branches (# old-channel: gx/N before the rename) (local and remote-tracking) — the change
    each brings over its merge-base with `head`. A tip already in `head` (merged with a merge commit) has no
    patch-id; its sha is enough."""
    tips = {}
    for line in _git_text(repo, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads",
                          "refs/remotes").splitlines():
        sha, _, ref = line.partition(" ")
        m = ENGINE_BRANCH.search(ref)
        if m:
            tips.setdefault(sha, int(m.group(1)))
    ids = {}
    for sha, issue in sorted(tips.items()):
        try:
            mb = _git_text(repo, "merge-base", head, sha).strip()
            pid = None if mb == sha else _patch_id(repo, mb, sha)
        except gitopsmod.GitError:
            continue
        if pid:
            ids.setdefault(pid, []).append(issue)
    return ids, tips


def who_of(commit, specs, ids, tips, repo):
    """(who or "direct" / "sync", pr number or None, why) of one first-parent commit (WHO_RULE)."""
    sha, parents, _, subject = commit
    if len(parents) >= 2:
        m = MERGE_PR.match(subject)
        if not m:
            return ("sync" if SYNC_MERGE.match(subject) else "direct"), None, "PR 이 아닌 머지"
        branch = m.group(2)
        if ENGINE_BRANCH.search(branch) or parents[1] in tips:
            return ENGINE, int(m.group(1)), f"머지 브랜치 {branch}"
        if BOT_BRANCH.search(branch):
            return BOT, int(m.group(1)), f"머지 브랜치 {branch}"
        return OUTSIDE, int(m.group(1)), f"머지 브랜치 {branch}"
    m = PR_SUBJECT.search(subject)
    if not m:
        return "direct", None, "제목에 PR 번호 없음"
    pr = int(m.group(1))
    touched = specs.get(sha, [])
    proc = [p for p in touched if PROCEDURE_PATH.match(p)]
    if proc:
        return ENGINE, pr, proc[0]
    if ids and parents:
        try:
            pid = _patch_id(repo, parents[0], sha)
        except gitopsmod.GitError:
            pid = None
        if pid in ids:
            return ENGINE, pr, "patch-id = " + ", ".join(f"gld/{n}" for n in sorted(ids[pid]))
    if BOT_SUBJECT.match(subject):
        return BOT, pr, "제목"
    if touched:
        return UNKNOWN, pr, "/".join(touched[0].split("/")[:3]) + "/ 만"
    return OUTSIDE, pr, "엔진 표지 없음"


def _first_engine_date(commits, specs):
    dates = [c[2] for c in commits if any(PROCEDURE_PATH.match(p) for p in specs.get(c[0], ()))]
    return min(dates) if dates else None


def complexity_scan(repo, ref=None, since=None, until=None, environ=None):
    """One repository (read only): every PR commit of the first-parent line in the window, whose it is (who_of) and
    its complexity summary (complexity.summary). `environ` = the environment git starts from (None: os.environ)."""
    for d in (since, until):
        if d is not None and not DATE.match(d):
            raise MeasureError(f"bad date {d!r} (YYYY-MM-DD)")
    repo = os.path.abspath(os.path.expanduser(repo))
    if not os.path.isdir(repo):
        raise MeasureError(f"no repository folder: {repo}")
    rp = _Repo(repo, environ)
    try:
        ref, head = _resolve(rp, ref)
        commits = _first_parent(rp, head)
        specs = _specs_touch(rp, head)
        first = _first_engine_date(commits, specs)
        since = since or first
        if since is None:
            raise MeasureError(f"{repo}: no commit changes docs/specs/<N>/procedure.yaml — give --since")
        window = [c for c in commits if since <= c[2] and (until is None or c[2] <= until) and c[1]]
        ids, tips = engine_branches(rp, head)
        is_test = (lambda p: policypaths.classify(p).name_test)
        rows, counts = [], {}
        for c in reversed(window):
            who, pr, why = who_of(c, specs, ids, tips, rp)
            _add(counts, who)
            if who not in WHO:
                continue
            row = {"sha": c[0], "date": c[2], "pr": pr, "who": who, "why": why, "subject": c[3][:200]}
            diff = _git(rp, *DIFF, "-M", c[1][0], c[0])
            if len(diff) > DIFF_MAX_BYTES:
                row["skipped"] = f"diff larger than {DIFF_MAX_BYTES} bytes"
            else:
                m = complexitymod.measure(diff.decode("utf-8", errors="replace"), is_test)
                row.update(complexitymod.summary(m))
                row["function_lengths"] = list(m["prod"]["function_lengths"])
            rows.append(row)
    except gitopsmod.GitError as e:
        raise MeasureError(f"{repo}: {e}") from None
    return {"repo": repo, "name": os.path.basename(repo.rstrip(os.sep)), "ref": ref, "head": head, "since": since,
            "until": until, "first_engine_date": first, "engine_branches": len(set(tips.values())),
            "counts": counts, "prs": rows}


def _pooled(rows):
    lengths, added = [], 0
    sums = {"dup_lines": 0, "deep_lines": 0, "test_added": 0, "long_functions": 0, "functions": 0}
    for r in rows:
        if "skipped" in r:
            continue
        added += r["prod_added"]
        for k in sums:
            sums[k] += r[k]
        lengths += r["function_lengths"]

    def per100(k):
        return round(100 * sums[k] / added, 2) if added else None
    return {"prod_added": added, "function_len": quartiles(lengths), "function_len_max": max(lengths, default=None),
            "dup_per_100": per100("dup_lines"), "deep_per_100": per100("deep_lines"),
            "functions_per_100": per100("functions"),
            "test_per_prod": round(sums["test_added"] / added, 2) if added else None,
            "long_functions": sums["long_functions"]}


def complexity_report(scans, now=None):
    """The --json object of engine.py metrics complexity."""
    out = {"format": FORMAT, "kind": "complexity", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                                   time.gmtime(now)),
           "definitions": dict(COMPLEXITY_DEFINITIONS, who=WHO_RULE),
           "thresholds": {"DEEP_DEPTH": complexitymod.DEEP_DEPTH, "DUP_WINDOW": complexitymod.DUP_WINDOW,
                          "LONG_FUNCTION": complexitymod.LONG_FUNCTION, "INDENT": complexitymod.INDENT},
           "function_table": complexitymod.FUNCTION_TABLE, "class_table": complexitymod.CLASS_TABLE, "repos": {}}
    for s in scans:
        groups = {}
        for who in WHO:
            rows = [r for r in s["prs"] if r["who"] == who and "skipped" not in r]
            groups[who] = {"prs": len(rows), "pr_numbers": [r["pr"] for r in rows],
                           "metrics": {k: quartiles([r.get(k) for r in rows]) for k, _ in COMPLEXITY_SCALARS},
                           "pooled": _pooled(rows)}
        name = s["name"] if s["name"] not in out["repos"] else f"{s['name']} ({s['repo']})"
        out["repos"][name] = {k: s[k] for k in ("repo", "ref", "head", "since", "until", "first_engine_date",
                                                      "engine_branches", "counts")} | {
            "groups": groups, "skipped": [r for r in s["prs"] if "skipped" in r], "prs": s["prs"]}
    return out


def _cell(q):
    if not q or not q["n"]:
        return "—"
    if q["q1"] == q["q3"]:
        return f"{_v(q['median'])}"
    return f"{_v(q['median'])} ({_v(q['q1'])}–{_v(q['q3'])})"


def complexity_markdown(rep):
    lines = [f"# 복잡도 기준값 — 엔진 PR vs 엔진 밖 PR (1.2.0 M6)", "",
             f"만든 때 {rep['generated_at']} · `engine.py metrics complexity` (git 읽기만, GitHub 호출 없음)", "",
             "## 정의", "", "| 항목 | 정의 |", "|---|---|"]
    for k, v in COMPLEXITY_DEFINITIONS.items():
        lines.append(f"| {k} | {v} |")
    for who in WHO:
        lines.append(f"| {WHO_LABEL[who]} | {WHO_RULE[who]} |")
    t = rep["thresholds"]
    lines.append(f"| 기준 | 깊은 줄 = 중첩 ≥ {t['DEEP_DEPTH']}, 중복 창 = 연속 {t['DUP_WINDOW']}줄, 긴 함수 ≥ "
                 f"{t['LONG_FUNCTION']}줄, 들여쓰기 단위 {t['INDENT']} (그 밖 소스는 파일마다 2 또는 4) |")
    for name, r in rep["repos"].items():
        c = r["counts"]
        lines += ["", f"## {name}", "",
                  f"ref `{r['ref']}` = `{r['head'][:12]}` · 기간 {r['since']} ~ {r['until'] or '끝'} "
                  f"(첫 엔진 PR {r['first_engine_date'] or '없음'}) · 엔진 브랜치 {r['engine_branches']}개", "",
                  "| 첫 부모 커밋 | " + " | ".join(WHO_LABEL[w] for w in WHO) + " | PR 아님(직접) | 동기화 머지 |",
                  "|---|" + "---|" * (len(WHO) + 2),
                  "| 개수 | " + " | ".join(str(c.get(w, 0)) for w in WHO) + f" | {c.get('direct', 0)} | "
                  f"{c.get('sync', 0)} |", "",
                  "PR 하나당 값 — 중앙 (사분위 q1–q3)", "",
                  "| 지표 | " + " | ".join(f"{WHO_LABEL[w]} (n={r['groups'][w]['prs']})" for w in WHO) + " |",
                  "|---|" + "---|" * len(WHO)]
        for k, label in COMPLEXITY_SCALARS:
            lines.append(f"| {label} | " + " | ".join(_cell(r["groups"][w]["metrics"][k]) for w in WHO) + " |")
        lines += ["", "묶음 합 (제품 코드 + 줄 기준)", "",
                  "| 지표 | " + " | ".join(WHO_LABEL[w] for w in WHO) + " |", "|---|" + "---|" * len(WHO)]
        lines.append("| 새 함수 길이 (모든 새 함수) | " + " | ".join(
            _cell(r['groups'][w]['pooled']['function_len']) + (
                f", 최대 {r['groups'][w]['pooled']['function_len_max']}"
                if r['groups'][w]['pooled']['function_len_max'] is not None else "") for w in WHO) + " |")
        for k, label in (("prod_added", "제품 코드 + 줄 합"), ("functions_per_100", "새 함수 / 100줄"),
                         ("dup_per_100", "중복 줄 / 100줄"), ("deep_per_100", "깊은 줄 / 100줄"),
                         ("test_per_prod", "테스트 + 줄 ÷ 제품 + 줄"), ("long_functions", "긴 함수 합")):
            lines.append(f"| {label} | " + " | ".join(_v(r["groups"][w]["pooled"][k]) for w in WHO) + " |")
        lines += ["", "| 묶음 | PR |", "|---|---|"]
        for w in WHO:
            nums = r["groups"][w]["pr_numbers"]
            lines.append(f"| {WHO_LABEL[w]} | {', '.join('#%d' % n for n in nums) or NONE} |")
        if r["skipped"]:
            lines.append("")
            lines.append("건너뜀: " + "; ".join(f"#{x['pr']} {x['skipped']}" for x in r["skipped"]))
    return "\n".join(lines) + "\n"


def run_complexity(args, environ, out):
    """engine.py metrics complexity: exit 0, 4 refused."""
    if args.records or args.repo:
        raise MeasureError("metrics complexity reads git repositories (--git), not the records (--records / --repo)")
    if not args.git:
        raise MeasureError("metrics complexity needs --git DIR (a local repository, one each)")
    scans = [complexity_scan(g, ref=args.ref, since=args.since, until=args.until, environ=environ) for g in args.git]
    rep = complexity_report(scans)
    md = complexity_markdown(rep)
    roots = [s["repo"] for s in scans]
    for path, text in ((args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n"), (args.md, md)):
        if path:
            if any(_inside(path, r) for r in roots):
                raise MeasureError(f"refused: {path} is inside a measured repository (metrics is read only)")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    if not args.md and not args.json:
        out.write(md)
    else:
        for name, r in rep["repos"].items():
            out.write(f"{name}: " + ", ".join(f"{WHO_LABEL[w]} {r['groups'][w]['prs']}" for w in WHO) + "\n")
    return 0


# --- 1.2.0 M7: the fitness definition against the current values ----------------------------------------------------

FITNESS_FILE = os.path.join(ENGINE_DIR, "data", "fitness.default.json")
FITNESS_PATH = ".claude/guild/fitness.json"
FITNESS_PARTS = (("success", "성공 기준"), ("code_health", "코드 건강"))
ALL_REPOS = "*"
UNDECIDED = "미정"
DIRECTION_LABEL = {"decrease": "감소", "increase": "증가", "no-increase": "비증가", "no-decrease": "비감소"}
REPLAY_GROUP = "run-vs-original"
FITNESS_METRICS = {
    "human-questions": ("이슈당 needs_human 정지", "records"),
    "rule-stops": ("이슈당 '규칙 후보' 정지 (needs_human + needs_leader)", "records"),
    "cost-per-issue": ("끝난 이슈 state.totals.cost_usd 중앙 (USD)", "records"),
    "pr-review-fix": ("PR 리뷰 수정 비율 (M5)", "--github"),
    "replay-agreement": ("재생 verdict·answer 일치 비율 (run-vs-original)", "--replay"),
    "complexity-large": ("complexity-rule 로 '크게'인 엔진 PR 비율", "--git"),
    "post-merge-revert": ("머지 뒤 되돌려진 엔진 PR 비율 (metrics aftermath)", "--aftermath"),       # 1.3.0 V12
    "post-merge-fix": ("머지 뒤 창 안에 후속 fix 가 연결된 엔진 PR 비율 (metrics aftermath)", "--aftermath"),
    "goal-proposal-adoption": ("목표 제안 이슈 채택률 (evolve outcomes)", "--outcomes"),             # 1.4.0 G1 GP8
    # 1.4.0 H1-5: the code health totals of a `health show --json` snapshot (metrics fitness --health FILE)
    "health-long-per-kloc": ("제품 코드 천 줄당 긴 함수 (≥50줄, health scan)", "--health"),
    "health-deep-per-100": ("제품 코드 100줄당 깊은 줄 (health scan)", "--health"),
    "health-dup-per-100": ("제품 코드 100줄당 중복 줄 (health scan)", "--health"),
    "health-untested-hotspots": ("핫스폿 상위 20 중 테스트 없는 파일 (health scan)", "--health"),
    "health-import-cycles": ("import 순환 (강연결요소 2파일 이상, health scan)", "--health"),
}
HEALTH_TOTAL = {"health-long-per-kloc": "long_per_kloc", "health-deep-per-100": "deep_per_100",
                "health-dup-per-100": "dup_per_100", "health-untested-hotspots": "untested_hotspots",
                "health-import-cycles": "import_cycles"}
"""1.4.0 H1-5: the fitness metric → the snapshot's `totals` key (health.TREND_METRICS)."""
"""The metrics a fitness criterion may name (schemas/fitness.schema.json `metric`): what the current value is and
where it comes from — the records window (scan → report group 전체), `--github` (the M5 cell), `--replay` (an
`engine.py replay compare --json` file) or `--git` (metrics complexity's scan of the window, judged by the rule)."""


def _ratio_value(a, b):
    return {"value": round(a / b, 4), "n": b, "raw": f"{a}/{b}"} if b else None


def current_of(metric, m=None, replay=None, cx=None, aftermath=None, outcomes=None, health=None):
    """{value, n, raw} of `metric` now, or None (no Issue, no source given). `m` = a report group (metrics()),
    `replay` = a replay compare object, `cx` = (large, engine PRs) of the window, `aftermath` = an `engine.py metrics
    aftermath --json` object of the repository (1.3.0 V12: its engine group's reverted / fixed over its PRs),
    `outcomes` an `engine.py evolve outcomes --json` object of the repository (1.4.0 G1: adopted / made), `health` = a
    health snapshot of the repository (1.4.0 H1-5: its totals; n = production files)."""
    if metric in ("human-questions", "rule-stops", "cost-per-issue", "pr-review-fix") and (not m or not m["issues"]):
        return None
    if metric == "human-questions":
        return _ratio_value(m["human-questions"]["stops"], m["issues"])
    if metric == "rule-stops":
        return _ratio_value(m["rule-stops"]["by_class"].get("rule-candidate", 0), m["issues"])
    if metric == "cost-per-issue":
        q = m["cost"]["done_total"]
        return {"value": q["median"], "n": q["n"], "raw": f"q1 {_v(q['q1'])} · q3 {_v(q['q3'])}"} if q["n"] else None
    if metric == "pr-review-fix":
        q = m["pr-review-fix"]
        return _ratio_value(q["review_fix"]["fixed"], q["review_fix"]["known"]) if isinstance(q, dict) else None
    if metric == "replay-agreement":
        same = ((((replay or {}).get("groups") or {}).get(REPLAY_GROUP) or {}).get("aggregate") or {}).get("same")
        return _ratio_value(*same) if isinstance(same, list) and len(same) == 2 else None
    if metric == "complexity-large":
        return _ratio_value(*cx) if cx else None
    if metric in ("post-merge-revert", "post-merge-fix"):
        g = (((aftermath or {}).get("groups") or {}).get(ENGINE)) or {}
        n = g.get("reverted" if metric == "post-merge-revert" else "fixed")
        return _ratio_value(n, g["prs"]) if isinstance(n, int) and isinstance(g.get("prs"), int) else None
    if metric == "goal-proposal-adoption":
        o = outcomes or {}
        made, adopted = o.get("made"), (o.get("adopted"), o.get("done"))
        ok = isinstance(made, int) and all(isinstance(x, int) for x in adopted)
        return _ratio_value(sum(adopted), made) if ok else None
    if metric in HEALTH_TOTAL:
        t = (health or {}).get("totals") or {}
        v = t.get(HEALTH_TOTAL[metric])
        return {"value": v, "n": t.get("prod_files") or 0, "raw": f"{(health or {}).get('sha', '')[:12]} "
                f"({(health or {}).get('date')})"} if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    raise MeasureError(f"unknown fitness metric {metric!r}")


def check_fitness(fit, where=FITNESS_FILE):
    """`fit` when it is a fitness definition measure can read (schema, metrics, rule files), else MeasureError."""
    errs = schemamod.errors(fit, schemamod.load_schema("fitness"))
    if errs:
        raise MeasureError(f"{where}: not a fitness definition: {'; '.join(errs[:3])}")
    ids = [c["id"] for part, _ in FITNESS_PARTS for c in fit[part]]
    if len(ids) != len(set(ids)):
        raise MeasureError(f"{where}: a criterion id twice")
    for part, _ in FITNESS_PARTS:
        for c in fit[part]:
            if c["metric"] not in FITNESS_METRICS:
                raise MeasureError(f"{where}: {c['id']}: unknown metric {c['metric']!r}")
            if "rule" in c:
                try:
                    load = healthmod.load_rule if c["rule"].startswith("data/health/") else complexitymod.load_rule
                    load(os.path.join(ENGINE_DIR, *c["rule"].split("/")))
                except (OSError, ValueError) as e:
                    raise MeasureError(f"{where}: {c['id']}: rule {c['rule']}: {e}") from None
    return fit


def load_fitness(path=FITNESS_FILE):
    with open(path, encoding="utf-8") as f:
        return check_fitness(json.load(f), path)


def fitness_at(git_dir, ref=None, environ=None):
    """(the fitness definition, where it came from): the repository's FITNESS_PATH at `ref` (default: the base line —
    origin/HEAD, origin/main, …), else the plugin default. Read only (git ls-tree / cat-file)."""
    rp = _Repo(os.path.abspath(os.path.expanduser(git_dir)), environ)
    if not os.path.isdir(rp.path):
        raise MeasureError(f"no repository folder: {rp.path}")
    try:
        ref, sha = _resolve(rp, ref)
        listed = _git_text(rp, "ls-tree", "-z", "--full-tree", sha, "--", FITNESS_PATH).strip("\0")
        if not listed:
            return load_fitness(), f"플러그인 기본 (`{ref}` = {sha[:12]} 에 {FITNESS_PATH} 없음)"
        mode, kind, rest = listed.split(" ", 2)
        if kind != "blob" or not gitopsmod.is_regular_mode(mode):
            raise MeasureError(f"{FITNESS_PATH} at {sha[:12]} is not a regular file")
        text = _git_text(rp, "cat-file", "blob", rest.split("\t", 1)[0])
    except gitopsmod.GitError as e:
        raise MeasureError(f"{rp.path}: {e}") from None
    where = f"{FITNESS_PATH} @ {sha[:12]}"
    try:
        fit = json.loads(text)
    except ValueError as e:
        raise MeasureError(f"{where}: not JSON: {e}") from None
    return check_fitness(fit, where), f"저장소 `{where}` (`{ref}`)"


def _baseline_for(c, repo):
    vals = c["baseline"]["repos"]
    for k, v in vals.items():
        if k != ALL_REPOS and k.lower() == repo.lower():
            return v
    return vals.get(ALL_REPOS)


def _change(base, cur):
    if not base or not cur or base["value"] in (None, 0) or cur["value"] is None:
        return None
    return round((cur["value"] - base["value"]) / base["value"], 4)


def fitness_rows(fit, groups, replay=None, cx=None, aftermath=None, outcomes=None, health=None):
    """One row per criterion × repository: baseline, current, change, direction, target (UNDECIDED when null).
    `groups` = {repo: report group 전체 of the window}; `cx` = {repo: (large, engine PRs)}; `aftermath` = {repo: a
    metrics aftermath object} (1.3.0 V12); `outcomes` = {repo: an evolve outcomes object} (1.4.0 G1); `health` = {repo:
    a health snapshot} (1.4.0 H1-5)."""
    rows = []
    for repo, m in groups.items():
        for part, part_label in FITNESS_PARTS:
            for c in fit[part]:
                label, needs = FITNESS_METRICS[c["metric"]]
                given = {"--github": isinstance((m or {}).get("pr-review-fix"), dict), "--replay": replay is not None,
                         "--git": repo in (cx or {}), "--aftermath": repo in (aftermath or {}),
                         "--outcomes": repo in (outcomes or {}),
                         "--health": repo in (health or {})}.get(needs, True)
                base = _baseline_for(c, repo)
                cur = current_of(c["metric"], m, replay, (cx or {}).get(repo), (aftermath or {}).get(repo),
                                 (outcomes or {}).get(repo), (health or {}).get(repo)) \
                    if given else None
                rows.append({"repo": repo, "part": part, "part_label": part_label, "id": c["id"],
                             "label": c.get("label") or label, "metric": c["metric"], "direction": c["direction"],
                             "decided": c["decided"], "rule": c.get("rule"), "baseline": base,
                             "baseline_source": c["baseline"]["source"], "current": cur,
                             "needs": None if given else needs, "change": _change(base, cur),
                             "target": c["target"]})
    return rows


def _fv(x):
    if not x or x.get("value") is None:
        return NONE
    return _v(x["value"]) + (f" ({x['raw']})" if x.get("raw") else "") + f" n={x['n']}"


def fitness_markdown(rep):
    lines = ["# 적합도 대비 현재값 (1.2.0 M7)", "",
             f"- 만든 때 {rep['generated_at']} · 적합도 정의: {rep['fitness_from']}",
             f"- 현재값: 기록 `{rep['records']}` · 기간 {rep['since'] or '처음'} ~ {rep['until'] or '끝'} "
             f"(state.created_at 날짜) · 엔진 판정은 이 파일을 읽지 않음 (측정만)",
             "- 목표가 '미정'인 칸은 사람이 정함 (1.2.0-direction '진화 대상 표': 적합도 정의 = 제안만)", "",
             "| 저장소 | 칸 | 지표 | 방향 | 기준값 | 현재 | 기준 대비 | 목표 |", "|---|---|---|---|---|---|---|---|"]
    for r in rep["rows"]:
        cur = _fv(r["current"]) if r["current"] else (f"없음 ({r['needs']} 필요)" if r["needs"] else NONE)
        ch = NONE if r["change"] is None else f"{r['change']:+.0%}"
        lines.append(f"| {r['repo']} | {r['part_label']} | {r['label']} | {DIRECTION_LABEL[r['direction']]} | "
                     f"{_fv(r['baseline'])} | {cur} | {ch} | "
                     f"{UNDECIDED if r['target'] is None else _v(r['target'])} |")
    lines += ["", "## 기준 (결정 문구·출처)", "", "| id | 지표 | 결정 | 기준값 출처 | 규칙 |", "|---|---|---|---|---|"]
    seen = set()
    for r in rep["rows"]:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        lines.append(f"| {r['id']} | `{r['metric']}` — {FITNESS_METRICS[r['metric']][0]} | {r['decided']} | "
                     f"{r['baseline_source']} | {('`' + r['rule'] + '`') if r['rule'] else '—'} |")
    lines += ["", "## 목표 문서 성공 지표", ""]
    if not rep["goals"]:
        lines.append(NONE)
    for g in rep["goals"]:
        lines.append(f"- {g['text']}" + (f" (기준 {_v(g.get('baseline'))}, 목표 "
                                         f"{UNDECIDED if g.get('target') is None else _v(g['target'])})"
                                         if "baseline" in g or "target" in g else "")
                     + (f" · 현재 {_v(g['current'])}" + (f" ({g['at']} 사람 기록)" if g.get("at") else " (사람 기록)")
                        if "current" in g else ""))                    # 1.4.0 G1 GP3: a person's value, as written
    return "\n".join(lines) + "\n"


def _complexity_large(git_dir, repo, ref, since, until, environ):
    """(large, engine PRs) of the window: metrics complexity's scan, each engine PR judged by the rule."""
    s = complexity_scan(git_dir, ref=ref, since=since, until=until, environ=environ)
    rows = [r for r in s["prs"] if r["who"] == ENGINE and "skipped" not in r]
    return sum(1 for r in rows if complexitymod.judge(r, repo)["large"]), len(rows)


def run_fitness(args, environ, out, make_gh=None):
    """engine.py metrics fitness: exit 0, 4 refused."""
    if args.git and (len(args.git) != 1 or not args.repo or len(args.repo) != 1):
        raise MeasureError("metrics fitness --git DIR reads one repository: give one --git and its --repo owner/name")
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else default_records(environ)
    if args.git:
        fit, origin = fitness_at(args.git[0], args.ref, environ)
    else:
        if args.ref:
            raise MeasureError("--ref needs --git")
        fit, origin = load_fitness(), "플러그인 기본 (data/fitness.default.json)"
    replay = None
    if args.replay:
        replay = _json(os.path.abspath(os.path.expanduser(args.replay)))
        if not isinstance(replay, dict) or REPLAY_GROUP not in (replay.get("groups") or {}):
            raise MeasureError(f"{args.replay}: not a replay compare file (engine.py replay compare --json)")
    after = {}
    for f in getattr(args, "aftermath", None) or ():                    # 1.3.0 V12: metrics aftermath --json files
        got = _json(os.path.abspath(os.path.expanduser(f)))
        if not isinstance(got, dict) or got.get("kind") != "aftermath" or not got.get("repo"):
            raise MeasureError(f"{f}: not a `metrics aftermath --json` file of one repository (--repo given)")
        after[got["repo"]] = got
    outs = {}
    for f in getattr(args, "outcomes", None) or ():                     # 1.4.0 G1 GP8: evolve outcomes --json files
        got = _json(os.path.abspath(os.path.expanduser(f)))
        if not isinstance(got, dict) or got.get("kind") != "evolve-outcomes" or not got.get("repo"):
            raise MeasureError(f"{f}: not an `engine.py evolve outcomes --json` file")
        outs[got["repo"]] = got
    health = {}
    for f in getattr(args, "health", None) or ():                       # 1.4.0 H1-5: health show --json files
        got = _json(os.path.abspath(os.path.expanduser(f)))
        if not isinstance(got, dict) or got.get("kind") != "health-snapshot" or not got.get("repo"):
            raise MeasureError(f"{f}: not a health snapshot of one repository (engine.py health show --json)")
        health[got["repo"]] = got
    table = load_classes()
    scanned = scan(records, repos=args.repo, since=args.since, until=args.until, table=table)
    quality = None
    if getattr(args, "github", False):
        quality = quality_scan(scanned, make_gh or (lambda repo: github.Gh(repo, env=environ)))
    rep = report(scanned, records=records, since=args.since, until=args.until, quality=quality)
    cx = {args.repo[0]: _complexity_large(args.git[0], args.repo[0], args.ref, args.since, args.until, environ)} \
        if args.git else None
    out_rep = {"format": FORMAT, "kind": "fitness", "generated_at": rep["generated_at"], "fitness_from": origin,
               "records": records, "since": args.since, "until": args.until,
               "rows": fitness_rows(fit, {repo: r["groups"]["전체"] for repo, r in rep["repos"].items()}, replay, cx,
                                    after, outs, health),
               "goals": fit["goals"]}
    md = fitness_markdown(out_rep)
    for path in (args.json, args.md):
        if path and args.git and _inside(path, args.git[0]):
            raise MeasureError(f"refused: {path} is inside the measured repository (metrics is read only)")
    if args.json:
        _write(args.json, json.dumps(out_rep, ensure_ascii=False, indent=1) + "\n", records)
    if args.md:
        _write(args.md, md, records)
    if not args.md and not args.json:
        out.write(md)
    else:
        out.write(f"{len(out_rep['rows'])} row(s) from {origin}\n")
    return 0


# --- the command -----------------------------------------------------------------------------------------------------

# --- 1.3.0 L7 (C2): the local model's class hint of an unclassified stop ---------------------------------------------

HINT_QUOTE_SHOWN = 80


def stop_note(records, repo, folder, ts, code):
    """The note of the stop line (ts, code) of an Issue folder's log.jsonl, or ''."""
    owner, name = repo.split("/", 1)
    lines, _ = _lines(os.path.join(records, owner, name, folder, "log.jsonl"))
    for l in lines:
        if l.get("event") == codes.LogEvent.STOP.value and l.get("ts") == ts and l.get("code") == code:
            return l.get("note") if isinstance(l.get("note"), str) else ""
    return ""


def stop_hints(rep, records, environ, table):
    """features.local-llm (and the machine's local model) on: each unclassified stop of a repository's whole group
    gets `hint` — the local model's checked class and the part of the note it rests on, `fallback`, or `requested`
    (asked for, the worker answers it later — this command never waits). The class itself stays unclassified. Off:
    nothing is added (the report as before)."""
    from . import incidents, llmtasks, llmwork             # the local model's work: loaded only for this
    try:
        home = pathsmod.engine_home(environ)
    except ValueError:
        return
    if llmwork.machine(home, environ)[0] is None:
        return
    now = time.time()
    switches = llmwork.repo_switches(home, environ, now)
    classes = table.get("classes") or {}
    rows, items = [], []
    for repo, r in rep["repos"].items():
        for u in r["groups"]["전체"]["rule-stops"]["unclassified"]:
            note = incidents.redact_text(stop_note(records, repo, u["folder"], u["ts"], u["code"]), environ)[0]
            note = llmtasks.mask_paths(note, ((os.path.join(home, "records"), "$RECORDS"), (records, "$RECORDS"),
                                              (home, "$GLD"), ((environ or {}).get("HOME"), "~")))
            rows.append(u)
            items.append({"repo": repo, "issue": u["issue"],
                          "input": llmtasks.stop_hint_input(u["code"], u["to"], u["step"], note, classes)})
    got = llmwork.hints(home, environ, "stop-class-hint", items, lambda repo: switches.get(repo, False), now)
    for u, h in zip(rows, got or ()):
        if h is not None:
            u["hint"] = h


def hint_cell(h, classes):
    """The 「추정」 cell: `class (label) — "quote"`, 대체(code), 요청함 (the next turn of the worker), or empty."""
    if not h:
        return ""
    if h["status"] == "ok":
        c, q = h["output"].get("class"), " ".join(str(h["output"].get("quote") or "").split())
        q = q if len(q) <= HINT_QUOTE_SHOWN else q[: HINT_QUOTE_SHOWN - 1] + "…"
        return f"{c} ({(classes or {}).get(c, c)}) — “{q.replace('|', '/')}”"
    if h["status"] == "fallback":
        return f"대체({h.get('code')})"
    return "요청함"


def default_records(environ=None):
    return os.path.join(pathsmod.engine_home(environ), "records")


def _inside(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _write(path, text, records):
    if _inside(path, records):
        raise MeasureError(f"refused: {path} is under the records folder (metrics is read only)")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def run(args, environ, out, make_gh=None):
    """engine.py metrics: exit 0, 4 refused (cli maps MeasureError / ValueError). `--github` (1.2.0 M5) reads the
    engine PRs from GitHub (read only, bounded) with `make_gh(repo)` (default github.Gh with this environment)."""
    if getattr(args, "window_days", None) is not None:
        raise MeasureError("--window-days belongs to `metrics aftermath`")
    if getattr(args, "followup", False):                                 # 1.4.0 merge 2 H1-11
        raise MeasureError("--followup belongs to `metrics methods`")
    if getattr(args, "what", None) == "fitness":
        return run_fitness(args, environ, out, make_gh)
    if getattr(args, "replay", None):
        raise MeasureError("--replay belongs to `metrics fitness`")
    if getattr(args, "aftermath", None):
        raise MeasureError("--aftermath belongs to `metrics fitness`")
    if getattr(args, "outcomes", None):
        raise MeasureError("--outcomes belongs to `metrics fitness`")
    if getattr(args, "health", None):
        raise MeasureError("--health belongs to `metrics fitness`")
    if getattr(args, "what", None) == "complexity":
        if getattr(args, "github", False):
            raise MeasureError("--github belongs to `metrics` (the records), not `metrics complexity`")
        return run_complexity(args, environ, out)
    if getattr(args, "git", None) or getattr(args, "ref", None):
        raise MeasureError("--git / --ref belong to `metrics complexity` and `metrics fitness`")
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else default_records(environ)
    table = load_classes()
    scanned = scan(records, repos=args.repo, since=args.since, until=args.until, table=table)
    quality = None
    if getattr(args, "github", False):
        quality = quality_scan(scanned, make_gh or (lambda repo: github.Gh(repo, env=environ)))
    rep = report(scanned, records=records, since=args.since, until=args.until, quality=quality)
    stop_hints(rep, records, environ, table)
    md = to_markdown(rep, table)
    if args.json:
        _write(args.json, json.dumps(rep, ensure_ascii=False, indent=1) + "\n", records)
    if args.md:
        _write(args.md, md, records)
    if not args.md and not args.json:
        out.write(md)
    else:
        for repo, r in rep["repos"].items():
            m = r["groups"]["전체"]
            out.write(f"{repo}: {m['issues']} Issue(s), needs_human stops {m['human-questions']['stops']}, "
                      f"unclassified {len(m['rule-stops']['unclassified'])}"
                      + (f", engine PRs {m['pr-review-fix']['prs']}, review fix "
                         f"{m['pr-review-fix']['review_fix']['fixed']}/{m['pr-review-fix']['review_fix']['known']}"
                         if quality is not None else "") + "\n")
    return 0
