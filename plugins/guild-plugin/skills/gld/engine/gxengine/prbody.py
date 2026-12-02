"""PR body built from facts only (design §2.1, §7.2-2, §7.2-6, §7.4, §7.5, §7.11, I1 I8 I11) — U17.

Order:
  1. AC list and the issue-requirement ↔ AC map (people read this first, I1)
  2. 가정과 검토할 결정 — major findings, changed verification paths, flaky marks, refused
     writes (I11), hard-to-revert code notices
  3. 검증 범위 — which named runs ran and their results (from facts, never from a role)
  4. 로컬에서 확인하지 않은 항목 — repo settings `not_checked_locally`
  5. Manual Test Checklist — the qa output file, inserted as is
  6. 범위 밖 발견 / 범위 밖이지만 포함한 수정
  7. stage 2 (V11): the leader's AC verdict table (done-gate `ac_verdicts`) and the leader
     decision list (`state.leader_calls`); the discovery dispositions go inside 6
  8. warning count (§9.3)
  + the one issue-closing line, written by the engine (S10).

Stage 4 (`stage4` given) — 1.1.6, human decision 12-01 "PR 본문 / 작업 일지 분리": the BODY is for the reviewer (about 30
lines): after the stack block 「리뷰어가 볼 것」 (at most 5 items by importance — exceptions and allowances, high-risk
changes the leader took on, large leader decisions, the assumptions to check; _review_top), 「무엇을 바꿨나」 (the
done-gate leader's `summary`, labelled as the leader's, or three engine-fact lines, and one AC line), 「사람이 확인할
것」 (the Manual Test Checklist as is, `<!-- guild:manual-qa -->` markers included), the work a person does around the
merge, 범위 밖 발견 · 분리한 후속 이슈 · 범위 밖이지만 포함한 수정, and a link line to the work log. The WORK LOG
(work_log — the engine's one PR comment, edited every round) holds the rest: the full 가정과 검토할 결정, 미룬 요구,
and every other section in its own `<details>` (STAGE4_FOLDS), the step history and the warnings. No line of the flat
body is dropped: each is in the body or the log (a folded section loses only its bold heading line, which its
`<summary>` carries). The summary comes from the leader because "what changed" is a reading of the diff — the
done-gate leader is the one reader of the whole diff before the human, and its text is marked as its own.
Role text is neutralised and scanned (outbound.prepare_text) before it is sent.

P3-B decisions (fail-closed; listed as interpretations in the report):
  * engine headings are **bold** lines, never `#` headings: the outbound neutraliser turns
    every `#` of the body into a full-width one (session 3). The closing line is NOT part
    of this body — github.create_pr(..., closes=<N>) appends `Closes #N` after neutralising.
  * the body refuses to be built (PrBodyError) unless every role / run / check step is
    `done` or `skipped` and every done run's latest facts are a clean exit 0 — a PR body
    never describes a red verification as passed.
  * "가정" = the analysis.md Assumptions list (§7.4: assumptions and decisions to review).
  * changed paths = the `changed_files` of the latest facts of the LAST done step (procedure
    order) that has facts — the cumulative recorded-base range (§7.12 S5). Not done = an op a
    return set back to pending (a PR update, E31): its facts are the round before's.
  * flaky = any attempt of a run step whose main run was red and the same-tree rerun green
    (I8) — so `facts_by_step` values may be one facts dict or the list of every attempt.
  * refused writes (I11) = `permission_denials` of role sessions for Write / Edit /
    NotebookEdit, with the file path.
  * hard-to-revert notices = changed paths × repo-config `path_rules` kind `irreversible`
    (category + level), §7.4.
  * "범위 밖이지만 포함한 수정" = discoveries a role reported with `blocks_current_ac: true`
    (the only structured signal in stage 1 that an out-of-scope fix went into this PR);
    every other discovery goes to "범위 밖 발견" (stages 1–2 list them only, §7.5).
  * warnings = state totals.warnings when recorded, otherwise the count of facts warnings.

Stage 2 (V11) decisions — all fail closed (listed as interpretations in the session report):
  * Nothing of stage 2 appears unless there is something to show: no `state.leader_calls` and no
    done-gate step in the procedure → the body is byte-for-byte the stage-1 body.
  * The AC verdict table comes from the LATEST result of the procedure's `check: done-gate` step
    (`results_by_step` — the accepted leader answer). Its text is the leader's, never a fact, and
    the heading says so. A done-gate answer other than `approve` (a human approved after an
    `escalate`, D17) is stated as such and the table stays as the leader's own opinion; a missing
    or malformed answer renders "no leader verdicts recorded" — it neither blocks the body (the
    human's approval is a legitimate way to get here) nor invents a verdict. E5 (stage ≥ 3): a `manual`
    verdict's `why_not_automated` follows its evidence in the same cell, cut like it.
  * Decision list = `state.leader_calls` (situation · answer · reason · step), each with the first
    line of the leader's `note` when known (`leader["notes"][leader_note_key(call)]` =
    "<kind>:<situation>:<k>", VW4 E3), else the latest
    result of the plan-gate / done-gate step for the LAST call of that situation).
  * Discovery dispositions need the engine-numbered discoveries (`leader["discoveries"]` = the
    `done_gate.discoveries` of the done-gate call's in/leader-input.json — the numbering lives in
    leader.py and is not recomputed here). Without them the stage-1 listing is kept untouched.
    followup → "후속 이슈 후보 — 2단계는 만들지 않음", ignore → "무시한 발견", include (and any
    `blocks_current_ac`) → "범위 밖이지만 포함한 수정".
  * D27: unless `public_repo is False`, `kind: security` discoveries are NOT written (the count is
    for the summary comment, see `summary_leader_lines`). Unknown visibility counts as public.
  * Leader text (`evidence`, `note`) is one-lined, cut, and neutralised / scanned by the outbound
    layer like every role text (github.create_pr).
"""

import re

from . import acparse, codes, defaults, github, globs, repoconfig
from . import procedure as procedure_mod

TITLE_MAX = 200
EVIDENCE_MAX = 400      # a leader's per-AC evidence sentence, cut for the table
NOTE_MAX = 200          # the first line of a leader's note in the decision list
SECURITY_KIND = codes.DiscoveryKind.SECURITY.value
DENIED_WRITE_TOOLS = ("Write", "Edit", "NotebookEdit", "MultiEdit")
NONE_LINE = "- (없음)"


class PrBodyError(ValueError):
    """The PR body cannot be built from the facts (an unfinished or red step, a missing input)."""


def _as_list(v):
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _latest(v):
    items = _as_list(v)
    return items[-1] if items else None


def _cfg(config):
    if isinstance(config, repoconfig.RepoConfig):
        return config
    try:
        return repoconfig.RepoConfig(config)
    except repoconfig.ConfigError as e:
        raise PrBodyError(f"repository settings refused: {e}") from e


def _analysis(analysis):
    if isinstance(analysis, dict):
        return analysis
    if not isinstance(analysis, str):
        raise PrBodyError("analysis: the analysis.md text (engine blob) or its parsed form")
    try:
        parsed = acparse.parse_analysis(analysis)
    except acparse.AcError as e:
        raise PrBodyError(f"analysis.md does not parse: {e}") from e
    problems = acparse.check_analysis(parsed)
    if problems:
        raise PrBodyError("analysis.md: " + "; ".join(problems))
    return parsed


def _one_line(text):
    return " ".join(str(text).split())


def _cell(text):
    return _one_line(text).replace("|", "\\|")


def _ac_refs(ids):
    return ", ".join(f"AC #{n}" for n in ids) if ids else "(없음)"


def _red(r):
    return r is None or r.get("exit_code") != 0 or bool(r.get("timed_out"))


def _passed(run):
    """A run's facts that passed: a clean exit 0, or (1.1.6 F6) red, then green on the same tree (head_flaky)."""
    return not _red(run) or (run.get("head_flaky") is True and run.get("rerun") is not None
                             and not _red(run["rerun"]))


def _check_finished(proc, state, facts_by_step):
    status = {s["id"]: s.get("status") for s in (state.get("steps") or [])}
    problems = []
    for st in proc.steps:
        if st.kind == codes.StepKind.OP.value:
            continue
        s = status.get(st.id)
        if s not in (codes.StepStatus.DONE.value, codes.StepStatus.SKIPPED.value):
            problems.append(f"step {st.id!r} is {s!r}, not done")
            continue
        if st.kind == codes.StepKind.RUN.value and s == codes.StepStatus.DONE.value:
            f = _latest(facts_by_step.get(st.id))
            run = (f or {}).get("run")
            if not run or not _passed(run) or not f.get("end_tree", {}).get("clean", False):
                problems.append(f"run step {st.id!r} is done but its latest facts are not a clean exit 0")
    if problems:
        raise PrBodyError("no PR body for an unfinished or red procedure: " + "; ".join(problems))


def _done_ids(state):
    """Ids of the steps state.json shows done. A step that is not done (a PR update: the ops the return set
    back to pending) keeps the facts of the round before — they are not the change this body describes."""
    if not isinstance(state, dict):
        return None
    return {s.get("id") for s in state.get("steps") or [] if s.get("status") == codes.StepStatus.DONE.value}


def _changed_paths(proc, facts_by_step, state=None):
    done = _done_ids(state)
    for st in reversed(proc.steps):
        if done is not None and st.id not in done:
            continue
        f = _latest(facts_by_step.get(st.id))
        if f is not None:
            out = set()
            for c in f.get("changed_files") or []:
                out.add(c["path"])
                if c.get("from"):
                    out.add(c["from"])
            return sorted(out)
    return []


def _section(title, lines):
    return [f"**{title}**", ""] + (lines or [NONE_LINE]) + [""]


_ENGINE_ID = re.compile(r"D(\d+)")
DISCOVERY_LEGEND = "G = 이번 실행에서 역할이 찾은 범위 밖 발견 (Guild 발견 번호 — 이슈나 다른 PR의 번호와 무관)"
"""C3 (B3-O2): the first line of 「범위 밖 발견」 when a G number is shown."""


def shown_id(i):
    """C3 (B3-O2): how a discovery id is SHOWN in the PR body — the engine's `D<n>` as `G<n>` (Guild discovery), so a
    "D1" an Issue quotes from another PR does not read as this run's. Ids inside the engine (state, follow-up marker
    keys, the leader's input and answer) stay `D<n>`."""
    return "G" + i[1:] if isinstance(i, str) and _ENGINE_ID.fullmatch(i) else i


def shown_text(text, ids):
    """Leader text with this run's discovery ids (`ids`, engine form) shown as G numbers; any other "D1" as it is."""
    if not text or not ids:
        return text
    return re.sub(r"(?<![\w-])D\d+(?![\w-])", lambda m: shown_id(m.group(0)) if m.group(0) in ids else m.group(0), text)


# --- stage 2 (V11): the leader's part ------------------------------------------------------------

def _cut(text, n):
    text = _one_line(text)
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _first_line(text):
    for ln in str(text or "").splitlines():
        if ln.strip():
            return _cut(ln, NOTE_MAX)
    return ""


def _check_step(proc, name):
    for st in proc.steps:
        if st.kind == codes.StepKind.CHECK.value and st.name == name:
            return st
    return None


def _leader_answer(res):
    """The result dict when it carries a leader `answer` of the codes, else None."""
    if isinstance(res, dict) and res.get("answer") in codes.LeaderAnswer.values():
        return res
    return None


def leader_note_key(call):
    """The `leader["notes"]` key of a state.leader_calls entry: "<kind>:<situation>:<k>".

    VW4 E3: `k` is the first session of the call — for a `check` call the ATTEMPT of that situation's own
    check step, counted per step — so plan-gate check#1 and done-gate check#1 shared "<kind>:<k>" and the
    later note was printed on both lines. A key in the old form ("check:1") is no longer looked up: it
    cannot say which call it was, so such a note is left out (the decision line stays, without a note)."""
    return f"{call.get('kind')}:{call.get('situation')}:{call.get('k')}"


def _decision_lines(state, results_by_step, proc, notes, ids=()):
    calls = [c for c in (state.get("leader_calls") or []) if isinstance(c, dict)]
    last = {}
    for c in calls:
        last[c.get("situation")] = c
    lines = []
    for c in calls:
        situation = c.get("situation")
        note = (notes or {}).get(leader_note_key(c))
        if note is None and c is last[situation] and c.get("kind") == codes.AttemptKind.CHECK.value:
            st = _check_step(proc, situation)
            res = _leader_answer(_latest(results_by_step.get(st.id))) if st else None
            if res is not None and res.get("answer") == c.get("answer"):
                note = res.get("note")
        if c.get("answer") is None:
            what = f"답 없음 (리더 실패: `{c.get('failed') or '?'}`)"
        else:
            what = f"`{c['answer']}`" + (f" → `{c['step']}`" if c.get("step") else "")
            what += f" · 이유 `{c.get('reason') or '?'}`"
        first = shown_text(_first_line(note), ids)
        lines.append(f"- {c.get('kind')}#{c.get('k')} `{situation}`: {what}" + (f" — {first}" if first else ""))
    return lines


def _verdict_lines(proc, results_by_step, an):
    """The AC verdict table lines, or None when the procedure has no done-gate."""
    st = _check_step(proc, codes.CheckKind.DONE_GATE.value)
    if st is None:
        return None
    res = _leader_answer(_latest(results_by_step.get(st.id)))
    reasons = res is not None and isinstance(res.get("ac_verdicts"), list) and any(
        isinstance(v, dict) and _why_not_automated(v) for v in res["ac_verdicts"])
    lines = ["리더(LLM)가 쓴 판정입니다 — 엔진이 확인한 사실이 아닙니다. 엔진은 모든 AC의 판정 유무, `unmet` 없음, "
             "`manual` AC의 체크리스트 참조" + (", `manual` AC의 자동화하지 않은 이유 유무" if reasons else "")
             + "만 확인했습니다."]
    if res is None or not isinstance(res.get("ac_verdicts"), list):
        return lines + ["", "- 리더의 AC 판정이 기록되지 않았습니다(사람이 승인했거나 기록을 읽지 못했습니다)."]
    if res["answer"] != codes.LeaderAnswer.APPROVE.value:
        lines += ["", f"- 이 판정은 리더가 `{res['answer']}`(이유 `{res.get('reason')}`)로 답한 것이며 `approve`가 "
                      "아닙니다. 이 PR은 사람이 승인해 진행했습니다."]
    by_ac = {}
    for v in res["ac_verdicts"]:
        if isinstance(v, dict) and isinstance(v.get("ac"), int):
            by_ac[v["ac"]] = v
    rows = ["| AC | 판정 | 근거 (리더) |", "|---|---|---|"]
    for n in an["acs"]:
        v = by_ac.get(n)
        if v is None:
            rows.append(f"| AC #{n} | (판정 없음) | — |")
        else:
            status = "manual (수동 확인)" if v.get("status") == codes.AcVerdict.MANUAL.value else v.get("status")
            why = _why_not_automated(v)
            tail = f" — 자동 검사를 두지 않은 이유: {_cell(_cut(why, EVIDENCE_MAX))}" if why else ""
            rows.append(f"| AC #{n} | {_cell(status)} | {_cell(_cut(v.get('evidence', ''), EVIDENCE_MAX))}{tail} |")
    return lines + [""] + rows


def _why_not_automated(v):
    """E5: the leader's reason a `manual` criterion has no automated check ('' when none / not manual)."""
    why = v.get("why_not_automated")
    if v.get("status") != codes.AcVerdict.MANUAL.value or not isinstance(why, str):
        return ""
    return why.strip()


def _dispositions(proc, results_by_step):
    """{D id: disposition} from the latest done-gate answer ({} when none)."""
    st = _check_step(proc, codes.CheckKind.DONE_GATE.value)
    res = _leader_answer(_latest(results_by_step.get(st.id))) if st else None
    return {d["id"]: d.get("disposition") for d in (res or {}).get("discoveries") or []
            if isinstance(d, dict) and isinstance(d.get("id"), str)}


def _leader_discovery_lines(index, disp, public_repo):
    """(found, included) bullets from the engine-numbered discoveries and the leader's dispositions."""
    D = codes.DiscoveryDisposition
    found, included = [], []
    for d in index:
        if not isinstance(d, dict) or (public_repo is not False and d.get("kind") == SECURITY_KIND):
            continue                                        # D27
        what = disp.get(d.get("id"))
        line = (f"{shown_id(d.get('id'))} · {d.get('kind')} · `{_one_line(d.get('where', ''))}` — "
                f"{_one_line(d.get('note', ''))}")
        if what == D.INCLUDE.value or (what is None and d.get("blocks_current_ac")):
            included.append(f"- {line}")
        elif what == D.FOLLOWUP.value:
            found.append(f"- [후속 이슈 후보 — 2단계는 만들지 않음] {line}")
        elif what == D.IGNORE.value:
            found.append(f"- [무시한 발견] {line}")
        else:
            found.append(f"- [리더 판정 없음] {line}")
    return found, included


def _same_as(proc, results_by_step):
    """C4: {grouped D id: representative D id} from the latest done-gate answer's `same_as` ({} when none)."""
    st = _check_step(proc, codes.CheckKind.DONE_GATE.value)
    res = _leader_answer(_latest(results_by_step.get(st.id))) if st else None
    return {d["id"]: d["same_as"] for d in (res or {}).get("discoveries") or []
            if isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("same_as"), str)}


def _stage3_discovery_lines(index, disp, followups, same=None):
    """Stage 3 (E19–E21): (found, included, security count, grouped). A `security` discovery is never written in
    any repository — only counted. followup / duplicate name what the op did (or will do). C4: a discovery the leader
    grouped under another (`same`) leaves the open list — the representative's line ends with `(같은 발견: G3·G4)` —
    and its own line comes back in `grouped` (the folded 「리더 결정」 carries it)."""
    D = codes.DiscoveryDisposition
    same = same or {}
    shown = {d.get("id") for d in index if isinstance(d, dict) and d.get("kind") != SECURITY_KIND}
    members = {}
    for g, rep in same.items():
        if g in shown and rep in shown:
            members.setdefault(rep, []).append(g)
    grouped = []
    made = {}
    for row in followups or ():
        if isinstance(row, dict) and isinstance(row.get("key"), str):
            made[row["key"].split(":", 1)[0]] = row
    found, included, security = [], [], 0
    for d in index:
        if not isinstance(d, dict):
            continue
        if d.get("kind") == SECURITY_KIND:
            security += 1
            continue
        what = disp.get(d.get("id"))
        line = (f"{shown_id(d.get('id'))} · {d.get('kind')} · `{_one_line(d.get('where', ''))}` — "
                f"{_one_line(d.get('note', ''))}")
        if d.get("id") in members:
            line += " (같은 발견: " + "·".join(shown_id(g) for g in members[d.get("id")]) + ")"
        if same.get(d.get("id")) in members:
            grouped.append(f"- [같은 발견 — {shown_id(same[d.get('id')])}로 묶음 (리더)] {line}")
            continue
        row = made.get(d.get("id"))
        if what == D.INCLUDE.value or (what is None and d.get("blocks_current_ac")):
            included.append(f"- {line}")
        elif what == D.FOLLOWUP.value:
            tag = "후속 이슈"
            if row and row.get("dry_run"):
                tag += " — dry-run, 만들지 않음"
            elif row and row.get("number"):
                tag += f" #{row['number']}"
            found.append(f"- [{tag}] {line}")
        elif what == D.DUPLICATE.value:
            tag = "중복"
            if row and row.get("dry_run"):
                tag += " — dry-run, 댓글 달지 않음"
            elif row and row.get("number"):
                tag += f" — 기존 이슈 #{row['number']}에 댓글"
            found.append(f"- [{tag}] {line}")
        elif what == D.IGNORE.value:
            found.append(f"- [무시한 발견] {line}")
        else:
            found.append(f"- [리더 판정 없음] {line}")
    return found, included, security, grouped


def _followup_lines(index, disp, followups, dry_run, is_private=None, deferred=0):
    """"분리한 후속 이슈" (E20, E21, A4): what create-followups made — or, before it ran (the PR is made
    first), what it will make. Security follow-ups by number only; dry run = counts only."""
    D = codes.DiscoveryDisposition
    by_id = {d.get("id"): d for d in index if isinstance(d, dict)}
    if followups is None:
        planned = [(i, w) for i, w in disp.items() if w in (D.FOLLOWUP.value, D.DUPLICATE.value) and i in by_id]
        local = [i for i, _ in planned if is_private is not True and by_id[i].get("kind") == SECURITY_KIND]
        planned = [(i, w) for i, w in planned if i not in local]
        if not planned and not local and not deferred:
            return []
        n_new = sum(1 for _, w in planned if w == D.FOLLOWUP.value)
        n_dup = len(planned) - n_new
        tail = " (dry-run — 만들지 않음)" if dry_run else ""
        more = " · 미룬 요구 묶음 1건" if deferred else ""
        more += f" · 보안 발견 {len(local)}건은 엔진 로컬 기록만" if local else ""
        return [f"- 이 PR 뒤 `create-followups` 단계가 처리합니다{tail}: 후속 이슈 {n_new}건 · 중복 댓글 {n_dup}건{more}"]
    rows = [r for r in followups if isinstance(r, dict)]
    if not rows:
        return []
    lines = []
    dry = [r for r in rows if r.get("dry_run") and not r.get("private_path")]
    if dry:
        n_new = sum(1 for r in dry if r.get("disposition") == D.FOLLOWUP.value)
        lines.append(f"- dry-run — 만들지 않음: 후속 이슈 {n_new}건 · 중복 댓글 {len(dry) - n_new}건 "
                     "(만들었을 내용은 엔진 로컬 기록)")
    for r in rows:
        if r.get("dry_run") or r.get("private_path") or not r.get("number"):
            continue
        sid = r["key"].split(":", 1)[0]
        if r.get("kind") == SECURITY_KIND:
            lines.append(f"- 보안 후속 이슈 #{r['number']} — 내용은 이슈에서")
        elif sid == "deferred":
            lines.append(f"- 미룬 요구 → 후속 이슈 #{r['number']}")
        elif r.get("disposition") == D.DUPLICATE.value:
            lines.append(f"- {shown_id(sid)} · {r.get('kind')} → 기존 이슈 #{r['number']}에 댓글")
        else:
            lines.append(f"- {shown_id(sid)} · {r.get('kind')} → 후속 이슈 #{r['number']}")
    private = sum(1 for r in rows if r.get("private_path"))
    if private:
        lines.append(f"- 보안 발견 {private}건 — 비공개로 확인되지 않은 저장소라 GitHub에 쓰지 않았습니다(엔진 로컬 기록)")
    return lines


def _exit(r):
    if not isinstance(r, dict):
        return "실행 안 함"
    if r.get("timed_out"):
        return "시간 초과"
    return f"종료 코드 {r.get('exit_code')}"


def _repro_lines(proc, facts_by_step):
    """"재현 증거" (E6, D1, D10): the latest `repro-red` facts and the final `test` run — facts only."""
    st = next((x for x in proc.steps if x.kind == codes.StepKind.RUN.value
               and x.name == codes.PluginCommand.REPRO_RED.value), None)
    if st is None:
        return None
    f = _latest(facts_by_step.get(st.id))
    run = (f or {}).get("run") or {}
    ev = run.get("evidence") or {}
    scope = ev.get("scope") or {}
    files = [x.get("path") for x in (ev.get("overlay") or {}).get("files") or [] if isinstance(x, dict)]
    rows = ["엔진이 기록한 사실(facts)로 만든 표입니다. 판정 트리 = 기록 base의 새 worktree + `"
            + _cell(scope.get("step") or "reproduce") + "`가 바꾼 테스트 파일(HEAD blob).", "",
            "| 사실 | 값 |", "|---|---|",
            f"| 범위 (`{_cell(scope.get('step') or '?')}` 시도 {', '.join(map(str, scope.get('attempts') or [])) or '—'}"
            f"의 변경이 test-code glob 안) | {'통과' if scope.get('ok') else '실패'} |",
            "| 판정 트리에 올린 파일 | " + (", ".join(f"`{_cell(x)}`" for x in files) or "—") + " |",
            f"| 판정 트리 `test` 1회 (빨강이어야 함) | {_exit(run.get('head'))} |",
            f"| 판정 트리 `test` 2회 (빨강이어야 함) | {_exit(run.get('head_rerun'))} |",
            f"| 기록 base `test` (녹색이어야 함) | {_exit(run.get('base_run'))} |"]
    if run.get("base_rerun"):
        rows.append(f"| 기록 base `test` 2회 (1회가 녹색이 아니어서 같은 트리에서 다시) | {_exit(run['base_rerun'])} |")
    tgt = ev.get("targeted")
    if isinstance(tgt, dict) and tgt.get("command"):
        rows.append(f"| `test` 대신 재현 파일만 실행 ({_cell(tgt.get('source') or '?')}) | `{_cell(tgt['command'])}` |")
    for t in proc.steps:
        if t.kind == codes.StepKind.RUN.value and t.name == "test":
            tf = _latest(facts_by_step.get(t.id))
            head = ((tf or {}).get("end_head") or "")[:12]
            rows.append(f"| 최종 `{t.id}` (수정 뒤 HEAD `{head}`) | {_exit((tf or {}).get('run'))} |")
            rc = ((tf or {}).get("run") or {}).get("repro_check")
            if isinstance(rc, dict):
                rows.append(f"| 최종 `{t.id}` 뒤 재현 파일만 (녹색이어야 함) | {_exit(rc)} |")
    return rows


def _irreversible_lines(state):
    """E22–E24: one line per detected (category, code | path) at notify / human-decision, and the lowered
    levels. A human-decision entry is shown with its approval (the engine stopped for it)."""
    irr = state.get("irreversible") or {}
    approved = {(a.get("category"), a.get("code"), a.get("path")): a for a in irr.get("approved") or []
                if isinstance(a, dict)}
    lines, seen, lowered = [], set(), {}
    L = codes.IrreversibleLevel
    for d in irr.get("detected") or []:
        if not isinstance(d, dict):
            continue
        key = (d.get("category"), d.get("code"), d.get("path"))
        if d.get("lowered"):
            lowered.setdefault(d.get("category"), (d.get("default_level"), d.get("level")))
        if key in seen or d.get("level") not in (L.NOTIFY.value, L.HUMAN_DECISION.value):
            continue
        seen.add(key)
        what = f"코드 `{d['code']}`" if d.get("code") else f"`{_one_line(d.get('path') or '?')}`"
        tail = ""
        if d.get("level") == L.HUMAN_DECISION.value:
            a = approved.get(key)
            if a and a.get("who") == "engine":            # 1.0.4: not asked (the human's work after the merge)
                tail = " — 묻지 않음: " + (NOT_ASKED.get(a.get("why")) or "엔진 승인")
                if a.get("why") == "in-repo-deletion":    # 1.0.4 (#1946): the scale of the deletion
                    n = d.get("deleted_files")
                    tail += (f" — {n:,}개 파일" if isinstance(n, int) else "") + \
                        f" `{_one_line(d.get('where') or '?')}`"
            else:
                tail = f" — 사람 승인 {a.get('at')}" if a else " — 사람 승인 기록 없음"
        lines.append(f"- 되돌리기 어려운 변경 ({d.get('category')}, {d.get('level')}): {what} ({d.get('step')}){tail}")
    for cat, (default, level) in lowered.items():
        lines.append(f"- 저장소 설정이 기본보다 낮춘 수준: {cat} 기본 {default} → {level}")
    return lines


NOT_ASKED = {"human-after-merge": "머지 뒤 사람이 하는 작업(역할 표시)",
             "same-target": "사람이 continue 로 답한 항목과 같은 대상",
             "in-repo-deletion": "이 브랜치가 저장소 안에서 지운 파일(git revert 로 되돌릴 수 있음)"}


def outside_check_lines(state):
    """1.0.4 (D1): the acceptance criteria a role could not prove because only a registered check a person runs
    outside the engine proves them (state.outside_checks) — one checkbox each: the AC ids, what, the command, the
    role's note and step. [] when none."""
    out = []
    for o in state.get("outside_checks") or []:
        if not isinstance(o, dict) or not o.get("acs"):
            continue
        acs = ", ".join(f"AC #{a}" for a in o["acs"])
        note = _one_line(o.get("note") or "")
        out.append(f"- [ ] {acs} — {_one_line(o.get('what') or o.get('check') or '?')} (`{o.get('check')}`): "
                   f"`{_one_line(o.get('cmd') or '').replace('`', chr(39))}`" + (f" — {note}" if note else "")
                   + f" ({o.get('step')})")
    return out


def human_work_lines(state):
    """1.0.4 (word_app #2039): the irreversible items a person does by hand after the merge — a role code the role
    marked `human-after-merge`, or one the engine did not ask again because a human already answered continue for
    the same target. One line each: where, the role's note, code and step. [] when none."""
    irr = state.get("irreversible") or {}
    why = {(a.get("category"), a.get("code")): a.get("why") for a in irr.get("approved") or []
           if isinstance(a, dict) and a.get("who") == "engine"}
    out, seen = [], set()
    for d in irr.get("detected") or []:
        if not isinstance(d, dict) or d.get("source") != "role-code":
            continue
        w = why.get((d.get("category"), d.get("code")))
        if w == "in-repo-deletion" or (d.get("by") != "human-after-merge" and w is None):
            continue                                       # an in-repo deletion is this branch's change
        key = (d.get("category"), d.get("code"))
        if key in seen:
            continue
        seen.add(key)
        tail = " — 사람이 앞서 continue 로 답한 항목과 같은 대상" if w == "same-target" else ""
        out.append(f"- [ ] `{_one_line(d.get('where') or '?')}` — {_one_line(d.get('note') or '')} "
                   f"(`{d.get('code')}`, {d.get('step')}){tail}")
    return out


def _fix_lines(state, results_by_step, proc):
    """E18: the engine-included out-of-scope fixes (F) with the finding role, who fixed it and the
    done-gate verdict (the latest answer, else state). Security content is withheld (E21)."""
    st = _check_step(proc, codes.CheckKind.DONE_GATE.value)
    res = _leader_answer(_latest(results_by_step.get(st.id))) if st else None
    verdict = {v.get("id"): v.get("verdict") for v in (res or {}).get("included_fixes") or [] if isinstance(v, dict)}
    out = []
    for f in state.get("included_fixes") or []:
        if not isinstance(f, dict):
            continue
        v = verdict.get(f.get("id")) or f.get("verdict") or "판정 없음"
        who = f"발견 {f.get('role')}/{f.get('from_step')}, 처리 {f.get('handled_by')}, 리더 판정 {v}"
        if f.get("kind") == SECURITY_KIND:
            out.append(f"- {f.get('id')} · security — 내용은 쓰지 않습니다(E21) ({who})")
        else:
            out.append(f"- {f.get('id')} · {f.get('kind')} · `{_one_line(f.get('where', ''))}` — "
                       f"{_one_line(f.get('note', ''))} ({who})")
    return out


def _golden_rows(proc, facts_by_step, state=None):
    """[P2] V14 (E33): the baseline-image ledger (cumulative from base, engine-made) of the latest facts that
    carry one. Only a role attempt's facts have `golden` (facts.finish_facts); the steps after the last role
    step (runs, the done-gate, the ops) carry none, so "the last step with facts" would always give no rows.
    Latest = the latest `ended_at` among the done steps' latest facts, procedure order breaking a tie."""
    done = _done_ids(state)
    best = None
    for i, st in enumerate(proc.steps):
        if done is not None and st.id not in done:
            continue
        f = _latest(facts_by_step.get(st.id))
        if f is None or not isinstance(f.get("golden"), list):
            continue
        key = (str(f.get("ended_at") or ""), i)
        if best is None or key >= best[0]:
            best = (key, f)
    if best is None:
        return []
    return [g for g in best[1]["golden"] if isinstance(g, dict)]


def summary_stage3_lines(state, security_count=0):
    """Engine text lines the summary comment adds in stage 3 (V16, E21, E23, A4). Pure, `[]` when nothing.

    Hard-to-revert notices (the summary is PATCHed — no new comment, E23), lowered levels, the security
    count by visibility (state.github.is_private; unknown = public) and the follow-up counts. Replaces
    summary_leader_lines' withheld-security line from stage 3 (pass it security_count=0 there)."""
    lines = []
    for ln in _irreversible_lines(state):
        lines.append(ln.replace("되돌리기 어려운 변경", "hard to revert", 1)
                     .replace("저장소 설정이 기본보다 낮춘 수준", "level lowered by the repository settings", 1)
                     .replace(" 기본 ", " default ", 1).replace("사람 승인 기록 없음", "no human approval recorded")
                     .replace("사람 승인", "approved by a human"))
    if security_count:
        if (state.get("github") or {}).get("is_private") is True:
            lines.append(f"- security discoveries: {int(security_count)} (content only in follow-up issues of this "
                         "private repository)")
        else:
            lines.append(f"- public repository — {int(security_count)} security discoveries, see "
                         f"`/gld status {state.get('issue')}`")
    rows = [r for r in state.get("followups") or [] if isinstance(r, dict) and not r.get("private_path")]
    if rows:
        dry = [r for r in rows if r.get("dry_run")]
        made = [r for r in rows if not r.get("dry_run") and r.get("disposition") == codes.DiscoveryDisposition.FOLLOWUP.value]
        if dry:
            lines.append(f"- follow-ups (dry run — not created): {len(dry)}")
        if len(rows) > len(dry):
            lines.append(f"- follow-ups: {len(made)} created, {len(rows) - len(dry) - len(made)} commented")
    return lines


def followup_body(issue, pr_number, discovery, leader_note=None):
    """The follow-up Issue body (E20): the original Issue, the PR, the finding role · kind · where, the
    role's note and the leader's note. Engine text, no `#` headings; github.create_followup neutralises,
    scans and puts the marker line first."""
    lines = ["**Guild (gld) 후속 이슈**", "",
             f"- 원래 이슈: #{issue}",
             f"- PR: #{pr_number}" if pr_number else "- PR: (없음)",
             f"- 발견한 역할: {_one_line(discovery.get('role') or '?')}",
             f"- 종류: `{discovery.get('kind')}`",
             f"- 위치: `{_one_line(discovery.get('where') or '')}`", "",
             "**역할의 설명**", "", str(discovery.get("note") or "").strip() or "(없음)", ""]
    if leader_note and str(leader_note).strip():
        lines += ["**리더의 메모 (done-gate)**", "", str(leader_note).strip(), ""]
    return "\n".join(lines)


def duplicate_comment_body(issue, pr_number, discovery):
    """The comment on a duplicate candidate (E19 `duplicate`)."""
    return "\n".join([
        "**Guild (gld) — 같은 발견이 다시 나왔습니다**", "",
        f"- 이슈: #{issue}" + (f" (PR #{pr_number})" if pr_number else ""),
        f"- 발견한 역할: {_one_line(discovery.get('role') or '?')}",
        f"- 종류: `{discovery.get('kind')}`",
        f"- 위치: `{_one_line(discovery.get('where') or '')}`", "",
        str(discovery.get("note") or "").strip() or "(없음)", ""])


def deferred_body(issue, pr_number, rows):
    """The follow-up Issue of the requirement rows a replan deferred (E30 — one Issue for all rows)."""
    lines = ["**Guild (gld) 후속 이슈 — 미룬 요구**", "",
             f"- 원래 이슈: #{issue}", f"- PR: #{pr_number}" if pr_number else "- PR: (없음)", "",
             "원래 이슈에서 리더의 `replan`(범위 축소)으로 이번 PR에서 뺀 요구입니다:", ""]
    lines += [f"- {r.get('row')}: {_one_line(r.get('text') or '')}" for r in rows]
    return "\n".join(lines + [""])


def followup_items(issue, pr_number, index, answer, *, is_private, deferred_rows=None):
    """The `create-followups` work list (E19–E21) from the engine-numbered discoveries and the
    accepted done-gate answer — pure; github.apply_followups runs it.

    index       the done-gate call's in/leader-input.json `done_gate.discoveries`
    answer      the accepted done-gate answer (its `discoveries[{id, disposition, title,
                duplicate_of}]` and `note`); None → no items
    is_private  state.github.is_private — only True opens the security follow-up (E21)
    deferred_rows  [P2] state.deferred_rows — one more item (kind deferred-requirement, E30), not counted
                against FOLLOWUPS_MAX (it is the engine's, not a leader disposition)
    Each item: {key, source, kind, disposition, title, body, labels, type_label, target, private_path}.
    PrBodyError when the answer breaks a rule the leader check guarantees (fail-closed).
    """
    D = codes.DiscoveryDisposition
    answer = answer if isinstance(answer, dict) else {}
    by_id = {d.get("id"): d for d in index or () if isinstance(d, dict)}
    items, n_followups = [], 0
    for a in answer.get("discoveries") or []:
        if not isinstance(a, dict) or a.get("disposition") not in (D.FOLLOWUP.value, D.DUPLICATE.value):
            continue
        d = by_id.get(a.get("id"))
        if d is None:
            raise PrBodyError(f"done-gate answer names unknown discovery {a.get('id')!r}")
        payload = {k: d.get(k) for k in ("kind", "role", "where", "note", "blocks_current_ac")}
        key = github.followup_key(d["id"], payload)
        security = d.get("kind") == SECURITY_KIND
        item = {"key": key, "source": d["id"], "kind": d.get("kind"), "disposition": a["disposition"],
                "title": None, "body": None, "labels": [], "type_label": None, "target": None,
                "private_path": security and is_private is not True}
        if a["disposition"] == D.FOLLOWUP.value:
            n_followups += 1
            if not isinstance(a.get("title"), str) or not a["title"].strip():
                raise PrBodyError(f"{d['id']}: followup without a title")
            item["title"] = a["title"]
            item["body"] = followup_body(issue, pr_number, d, answer.get("note"))
            item["labels"] = [github.FOLLOWUP_LABEL] + ([github.SECURITY_LABEL] if security else [])
            item["type_label"] = defaults.FOLLOWUP_TYPE_LABELS.get(d.get("kind"))
        else:
            target = a.get("duplicate_of")
            if isinstance(target, bool) or not isinstance(target, int) or target < 1:
                raise PrBodyError(f"{d['id']}: duplicate without a candidate Issue")
            item["target"] = target
            item["body"] = duplicate_comment_body(issue, pr_number, d)
        items.append(item)
    if n_followups > defaults.FOLLOWUPS_MAX:
        raise PrBodyError(f"{n_followups} follow-ups exceed FOLLOWUPS_MAX {defaults.FOLLOWUPS_MAX}")
    rows = [r for r in deferred_rows or () if isinstance(r, dict) and r.get("row")]
    if rows:
        kind = defaults.DEFERRED_REQUIREMENT_KIND
        items.append({"key": github.followup_key("deferred", [[r["row"], r.get("text")] for r in rows]),
                      "source": "deferred", "kind": kind, "disposition": D.FOLLOWUP.value,
                      "title": f"미룬 요구 — Issue {issue} ({', '.join(r['row'] for r in rows)})",
                      "body": deferred_body(issue, pr_number, rows), "labels": [github.FOLLOWUP_LABEL],
                      "type_label": defaults.FOLLOWUP_TYPE_LABELS.get(kind), "target": None, "private_path": False})
    return items


def security_findings_md(issue, index, answer=None, is_private=None):
    """`<records>/security-findings.md` (E21): every `security` discovery's content, engine-local, never
    committed or sent (`/gld status` and resume show it). None when there is none."""
    disp = {d.get("id"): d.get("disposition") for d in ((answer or {}).get("discoveries") or [])
            if isinstance(d, dict)}
    rows = [d for d in index or () if isinstance(d, dict) and d.get("kind") == SECURITY_KIND]
    if not rows:
        return None
    where = ("private repository — a follow-up Issue carries it" if is_private is True
             else "repository not known to be private — nothing was written to GitHub")
    out = [f"# Security findings — Issue {issue}", "",
           "Engine-local record (never committed, never sent). " + where + ".", ""]
    for d in rows:
        out += [f"## {d.get('id')} · {d.get('role')} · {_one_line(d.get('where') or '')}", "",
                f"- disposition: {disp.get(d.get('id')) or 'not judged'}",
                f"- blocks_current_ac: {str(bool(d.get('blocks_current_ac'))).lower()}", "",
                str(d.get("note") or "").strip() or "(no note)", ""]
    return "\n".join(out)


def security_discovery_count(index):
    """How many engine-numbered discoveries are `kind: security` (the count the summary comment shows, D27)."""
    return sum(1 for d in (index or []) if isinstance(d, dict) and d.get("kind") == SECURITY_KIND)


def summary_leader_lines(state, security_count=0, public_repo=None):
    """Engine text lines the GitHub summary comment adds in stage 2 (V11, M6 rest). Pure.

    One line per leader decision (situation · answer · rerun step · reason code), a waiting line
    while the Issue is stopped at `needs_leader`, the leader's escalate recommendation or failure
    when stopped, and — for a public repository, or unknown (fail closed) — the count of withheld
    `security` discoveries (D27). `[]` when there is nothing, so a stage-1 summary is unchanged.
    No `#` headings; the outbound layer neutralises and scans the text like the rest. The caller
    (github.summary_text is L2 and cannot import this module) appends the lines.
    """
    lines = []
    for c in (c for c in (state.get("leader_calls") or []) if isinstance(c, dict)):
        if c.get("answer") is None:
            lines.append(f"- leader `{c.get('situation')}`: no valid answer (`{c.get('failed') or '?'}`)")
        else:
            lines.append(f"- leader `{c.get('situation')}`: `{c['answer']}`"
                         + (f" → `{c['step']}`" if c.get("step") else "")
                         + f" (reason `{c.get('reason') or '?'}`)")
    stop = state.get("stop") or {}
    if stop.get("status") == codes.StepStatus.NEEDS_LEADER.value:
        lines.append(f"- waiting for the leader: `{stop.get('reason')}`"
                     + (f" at `{stop['step']}`" if stop.get("step") else ""))
    rec = stop.get("recommendation")
    if isinstance(rec, dict):
        lines.append(f"- leader recommends `{rec.get('answer')}`"
                     + (f" → `{rec['step']}`" if rec.get("step") else "") + f" (reason `{rec.get('reason')}`)")
    lf = stop.get("leader_failed")
    if isinstance(lf, dict):
        lines.append(f"- leader failed: `{lf.get('code')}`" + (f" ({lf['detail']})" if lf.get("detail") else ""))
    if security_count and public_repo is not False:
        lines.append(f"- withheld security discoveries: {int(security_count)} (public repository — tell the owner)")
    return lines



MUTATION_TEXT_MAX = 80
_MUTATION_STATUS = {
    codes.MutationStatus.KILLED.value: "killed — 테스트가 빨강",
    codes.MutationStatus.SURVIVED.value: "survived — 테스트가 녹색 그대로(증거 아님)",
    codes.MutationStatus.TIMED_OUT.value: "timed-out — 증거 아님",
    codes.MutationStatus.REFUSED.value: "refused — 실행 안 함",
    codes.MutationStatus.NOT_RUN.value: "not-run — 판정 못 함",
}


def _epic_lines(parent):
    """1.1.0 E4 (epic.md §4.12): a child of an epic names its parent — `Part of #P`, never a closing keyword (only
    `Closes #<child>` closes; the epic engine closes the parent after its integration check). [] for no epic."""
    if parent is None:
        return []
    if isinstance(parent, bool) or not isinstance(parent, int) or parent < 1:
        raise PrBodyError(f"stage4.epic must be an Issue number, got {parent!r}")
    return [f"**에픽 #{parent} 의 자식** — Part of #{parent} (자식의 순서·형제 의존·기다리는 것: #{parent} 의 엔진 요약 댓글)", ""]


def _stack_lines(stack):
    """Stage 4 (§2.4): the stack block of a PR on another Issue's branch ([] when there is none). The markers are
    what `sprint sync` (stack_sync.py) looks for."""
    if stack is None:
        return []
    tracker = f" (스프린트 #{stack['tracker']})" if stack.get("tracker") else ""
    lines = [defaults.SPRINT_STACK_MARKER, f"**스택 PR{tracker}**", "",
             f"- 스택: 이 PR은 #{stack['issue']} 위에 있다 — 먼저 머지할 것",
             f"- 이 diff는 `gld/{stack['issue']}` 위의 변경만 담습니다"]
    if stack.get("draft"):
        lines.append("- draft — 아래 PR이 머지되면 `/gld sprint sync`가 기본 브랜치를 머지·검증하고 ready로 바꿉니다")
    return lines + [defaults.SPRINT_STACK_MARKER_END, ""]


def _snippet(text):
    """One line of role-declared code for a table cell (never ends its own code span)."""
    text = _cut(text, MUTATION_TEXT_MAX)
    return "`" + _cell(text).replace("`", "'") + "`" if text else "(없음)"


def _mutation_lines(record):
    """Stage 4 (VB9): the HEAD's mutation record as a table ([] when nothing was declared). Facts only, but for
    path / find / replace, which the developer chose; the run output stays in the engine's records."""
    if record is None:
        return []
    lines = ["엔진이 선언된 변경을 HEAD에 하나씩 적용하고 `test`를 실행한 사실입니다. 바꿀 자리와 내용은 개발자 역할이 골랐습니다. "
             "`killed`만 증거이고, 어떤 AC가 충족됐는지는 리더가 판정합니다.", ""]
    if record.get("problem"):
        return lines + [f"- `{defaults.MUTATIONS_NAME}`을 쓸 수 없어 실행하지 않았습니다 (`{record['problem']}`)"]
    control = record.get("control") or {}
    again = (f", 같은 트리에서 다시: {_exit(control['again'])}" + (" — 흔들림(빨강 뒤 녹색): 빨강은 두 번 모두 "
             "대조에 없던 실패 줄이 있을 때만 `killed`" if control.get("flaky") else "")) if control.get("again") else ""
    lines += [f"- HEAD `{str(record.get('head') or '')[:12]}` · 대조 실행(변경 없음): {_exit(record.get('control'))}{again}", "",
              "| id | AC | 파일 | 바꾼 글 | 넣은 글 | 결과 |", "|---|---|---|---|---|---|"]
    for row in record.get("rows") or ():
        what = _MUTATION_STATUS.get(row.get("status"), str(row.get("status")))
        if row.get("detail"):
            what += f" (`{row['detail']}`)"
        if row.get("run"):
            what += f", {_exit(row['run'])}"
        if row.get("again"):
            what += f", 다시 {_exit(row['again'])}"
        lines.append(f"| {row.get('id')} | {', '.join(str(n) for n in row.get('acs') or ())} | {_snippet(row.get('path') or '')} | "
                     f"{_snippet(row.get('find') or '')} | {_snippet(row.get('replace') or '')} | {what} |")
    return lines


def work_log(procedure, state, facts_by_step, results_by_step, config, qa_checklist, analysis, **kw):
    """1.1.6 (human decision 12-01, "PR 본문 / 작업 일지 분리"): the WORK LOG of a stage-4 Issue — the text of the one
    PR comment the engine owns and edits every round (github.upsert_work_log adds its marker): the full 「가정과 검토할
    결정」, deferred requirements, and every section the reviewer's body leaves out (AC list and verdicts, requirement ↔
    AC map, verification scope, evidence, all leader decisions with reasons, step history / retries / cost, the
    measurement-facts warnings). Same arguments as build (stage4 required); pure."""
    if kw.get("stage4") is None:
        raise PrBodyError("the work log exists from stage 4 (stage4 dict)")
    return build(procedure, state, facts_by_step, results_by_step, config, qa_checklist, analysis, _part="log", **kw)


def build(procedure, state, facts_by_step, results_by_step, config, qa_checklist, analysis,
          leader=None, public_repo=None, stage3=None, stage4=None, _part="body"):
    """Return the PR body text (pure).

    procedure        the parsed procedure (or its dict)
    state            state.json dict
    facts_by_step    {step id: facts dict, or the list of every attempt's facts, oldest first}
    results_by_step  {step id: result dict, or the list of every attempt's results}
    config           RepoConfig (or its dict) — from the recorded base blob
    qa_checklist     the qa output file text (committed blob), inserted as is
    analysis         analysis.md text (committed blob) or acparse.parse_analysis output
    leader           stage 2, optional dict: "discoveries" = the `done_gate.discoveries` list of the
                     done-gate call's in/leader-input.json (engine-numbered D1…Dn), "notes" =
                     {leader_note_key(entry) = "<kind>:<situation>:<k>": the leader note of that
                     state.leader_calls entry}. Both optional.
    public_repo      False only when the repository is known private (D27); None / True = security
                     discoveries stay out of the stage-2 body.
    stage3           stage 3 only (V8, V16), optional dict — None keeps the stage-2 body byte for byte:
                     "is_private" (state.github.is_private), "dry_run" (repo-config followups_dry_run),
                     "followups" (state.followups once create-followups ran; None before — the PR is
                     made first). `public_repo` is not read: E21 keeps every security discovery out.
    stage4           stage 4 only (VB8), optional dict — None keeps the stage-3 body byte for byte; a dict (even {})
                     gives the stage-4 layout (summary · checklist · assumptions open, the rest folded):
                     "stack" = None or {"issue": D, "tracker": T or None, "draft": bool} (the stack block with
                     defaults.SPRINT_STACK_MARKER … END), "allowed_test_changes" = [path] (H21: "allowed by a
                     human"), 1.1.3 "test_change_grants" = [{path, basis, ac, reason}] of the paths the LEADER allowed
                     (testchange.leader_grants; optional — such a path is shown with its basis), "mutations" = the HEAD's mutation-record dict or None (VB9); 1.1.0 E4: "epic" = the
                     parent Issue of a child the epic supervisor started (state.epic), or None.
    Raises PrBodyError (fail-closed). The closing line is added by github.create_pr / update_pr.
    """
    leader = leader or {}
    s3 = dict(stage3) if stage3 is not None else None
    s4 = dict(stage4) if stage4 is not None else {}
    proc = procedure if isinstance(procedure, procedure_mod.Procedure) else procedure_mod.Procedure(procedure)
    facts_by_step = dict(facts_by_step or {})
    results_by_step = dict(results_by_step or {})
    cfg = _cfg(config)
    an = _analysis(analysis)
    has_qa = any(st.kind == codes.StepKind.ROLE.value and st.name == "qa" for st in proc.steps)
    if has_qa or s3 is None:
        if not isinstance(qa_checklist, str) or not qa_checklist.strip():
            raise PrBodyError("the Manual Test Checklist (qa output) is missing or empty")
    # stage 3: a template without a qa step (safety-net) has no checklist to insert
    _check_finished(proc, state, facts_by_step)
    changed = _changed_paths(proc, facts_by_step, state)

    # 6. out-of-scope discoveries (computed first: stage 3 also lists security follow-ups in 2)
    found, included, seen, grouped = [], [], set(), []
    has_gate = _check_step(proc, codes.CheckKind.DONE_GATE.value) is not None
    index = leader.get("discoveries")
    numbered = has_gate and isinstance(index, list)
    disp = _dispositions(proc, results_by_step)
    security = 0
    if numbered and s3 is not None:
        # stage 3: E21 — no security content in any repository; followup / duplicate name the op's work
        found, included, security, grouped = _stage3_discovery_lines(index, disp, s3.get("followups"),
                                                                     _same_as(proc, results_by_step))
    elif numbered:
        # stage 2: the engine-numbered discoveries with the leader's dispositions
        found, included = _leader_discovery_lines(index, disp, public_repo)
    else:
        for st in proc.steps:
            if st.kind == codes.StepKind.CHECK.value:
                continue        # a check step's result is a leader answer; its `discoveries` have another shape
            for res in _as_list(results_by_step.get(st.id)):
                for d in (res or {}).get("discoveries") or []:
                    if s3 is None and has_gate and public_repo is not False and d.get("kind") == SECURITY_KIND:
                        continue                                    # D27 (stage 2 only)
                    key = (d.get("kind"), d.get("where"), d.get("note"), bool(d.get("blocks_current_ac")))
                    if key in seen:
                        continue
                    seen.add(key)
                    if s3 is not None and d.get("kind") == SECURITY_KIND:
                        security += 1                               # E21 (stage 3, every repository)
                        continue
                    line = (f"- {d.get('kind')} · `{_one_line(d.get('where', ''))}` — "
                            f"{_one_line(d.get('note', ''))} ({st.id})")
                    (included if d.get("blocks_current_ac") else found).append(line)

    parts = []       # (key, lines) in the stage ≤ 3 order; a stage-4 body and its work log arrange the same lines (_stage4_body, _work_log_layout)

    def add(key, lines):
        parts.append((key, lines))

    # 1. AC list + requirement map
    add(P_AC, _section("인수 기준 (AC)", [f"- AC #{n}: {_one_line(an['ac_text'].get(n, ''))}" for n in an["acs"]]))
    deferred = [r for r in state.get("deferred_rows") or [] if isinstance(r, dict)] if s3 is not None else []
    if deferred:     # [P2] V12 (E30): right below the AC list — not met, deferred to a follow-up Issue
        add(P_DEFERRED, _section("미룬 요구", ["리더의 `replan`(범위 축소)으로 이번 PR에서 뺀 요구입니다. AC가 없고, "
                                               "`create-followups`가 후속 이슈 하나로 분리합니다.", ""]
                                 + [f"- {r.get('row')}: {_one_line(r.get('text') or '')}" for r in deferred]))
    rmap = ["| 이슈 요구 | AC |", "|---|---|"]
    rmap += [f"| {_cell(req)} | {_ac_refs(ids)} |" for req, ids in an["requirement_map"]]
    add(P_MAP, _section("이슈 요구 ↔ AC 대응표", rmap))

    # 2. assumptions and decisions to review
    review = []
    for a in an.get("assumptions") or []:
        review.append(f"- 가정: {_one_line(a)}")
    for st in proc.steps:
        res = _latest(results_by_step.get(st.id))
        for fd in (res or {}).get("findings") or []:
            if fd.get("severity") == codes.Severity.MAJOR.value:
                where = fd.get("file") or "?"
                if fd.get("line") is not None:
                    where += f":{fd['line']}"
                review.append(f"- major 지적 ({st.id}): `{where}` — {_one_line(fd.get('text', ''))}")
    verification = [p for p in changed if cfg.matches(codes.PathRuleKind.VERIFICATION.value, p)]
    for p in verification:
        review.append(f"- 바뀐 검증 경로: `{p}`")
    if stage4 is not None and an.get("risk") == codes.Risk.HIGH.value:
        # 1.1.6 (F1): from stage 4 the leader plans a high risk outside codes.HUMAN_RISK_KINDS — the PR names it
        kinds = acparse.machine_field(analysis, "risk_kinds") if isinstance(analysis, str) else an.get("risk_kinds")
        review.append("- 위험 high: " + (", ".join(f"`{k}`" for k in kinds) if kinds else "종류 미기재")
                      + " — 분석이 높은 위험으로 표시한 변경입니다. 이 부분을 검토해 주세요.")
    grants = {g.get("path"): g for g in s4.get("test_change_grants") or () if isinstance(g, dict)}
    for p in s4.get("allowed_test_changes") or ():              # H21 (E9-2)
        here = "이 PR에서 바뀌었습니다" if p in changed else "이 PR에서 바뀌지 않았습니다"
        g = grants.get(p)
        if g is None:
            review.append(f"- 사람이 허용한 기존 테스트 수정(내용만): `{_one_line(p)}` — {here}")
            continue
        # 1.1.3 (jli #274): the leader's allowance, with what the engine checked
        basis = ("이동 — 지운 단언이 모두 다른 테스트 파일에 있음(엔진이 커밋 게이트 규칙으로 확인)"
                 if g.get("basis") == codes.TestChangeBasis.MOVED.value
                 else f"Issue 요구 — 수용 기준 #{g.get('ac')} (엔진은 기준 번호만 확인, 뜻은 리더 판단)")
        review.append(f"- 리더가 허용한 기존 테스트 단언 삭제: `{_one_line(p)}` — 근거: {basis}; 사유: "
                      f"{_one_line(g.get('reason') or '')} — {here}")
    for st in proc.steps:
        if st.kind != codes.StepKind.RUN.value:
            continue
        for f in _as_list(facts_by_step.get(st.id)):
            run = f.get("run") or {}
            rr = run.get("rerun")
            if rr and _red(run) and not _red(rr):
                if run.get("head_flaky") is True:        # 1.1.6 (F6): passed like an evidence run (K8-2)
                    review.append(f"- 불안정(flaky) 표시: `{st.id}` 시도 {f.get('attempt')} — 실패 뒤 같은 트리 재실행에서 "
                                  f"통과해 통과로 판정했습니다(K8-2와 같은 규칙). 첫 실행 로그 "
                                  f"`{_one_line(run.get('log_file') or '?')}` — 이 Issue가 바꾼 테스트의 실패라면 확인해 주세요")
                else:
                    review.append(f"- 불안정(flaky) 표시: `{st.id}` 시도 {f.get('attempt')} — 실패 뒤 같은 트리 재실행에서 "
                                  "통과했습니다. 판정은 실패 그대로입니다(I8)")
            elif run.get("head_flaky") is True:          # VW4 O1
                first = run.get("head") or {}
                review.append(f"- 불안정(flaky) 표시: `{st.id}` 시도 {f.get('attempt')} — 판정 트리 `test`가 "
                              f"{_exit(first)}로 통과하지 못한 뒤 같은 트리 재실행에서 통과해 통과로 판정했습니다"
                              f"(K8-2와 같은 규칙). 첫 실행 로그 `{_one_line(first.get('log_file') or '?')}` — 그 실패가 "
                              "안전망 테스트 자신의 것이면 그 테스트가 흔들립니다")
    for st in proc.steps:
        for f in _as_list(facts_by_step.get(st.id)):
            for d in ((f.get("session") or {}).get("permission_denials") or []):
                if d.get("tool_name") in DENIED_WRITE_TOOLS:
                    path = (d.get("tool_input") or {}).get("file_path") or (d.get("tool_input") or {}).get("path") or "?"
                    review.append(f"- 거절된 쓰기 ({st.id} 시도 {f.get('attempt')}): {d['tool_name']} `{path}`")
    golden = _golden_rows(proc, facts_by_step, state) if s3 is not None else []
    for g in golden:
        if g.get("row") == codes.GoldenRow.CONFIG.value:     # [P2] E33: a comparison-config change is a decision
            review.append(f"- 비교 설정 변경 (C): `{_one_line(g.get('path') or '?')}` — 완화인지는 `test-change-review`가 봅니다")
    if s3 is not None and isinstance(state.get("irreversible"), dict):
        review += _irreversible_lines(state)                    # stage 3 (E22–E24): the engine's detection
    else:
        for rule in cfg.path_rules(codes.PathRuleKind.IRREVERSIBLE.value):
            hits = [p for p in changed if globs.match_any(rule["globs"], p) is not None]
            level = rule.get("level") or codes.IrreversibleLevel.NOTIFY.value
            for p in hits:
                review.append(f"- 머지 뒤 되돌리기 어려운 변경 ({rule['category']}, {level}): `{p}`")
    if s3 is not None:
        for row in s3.get("followups") or ():
            if (isinstance(row, dict) and row.get("kind") == SECURITY_KIND and row.get("number")
                    and not row.get("dry_run") and not row.get("private_path")):
                review.append(f"- 보안 후속 이슈 #{row['number']} — 내용은 이슈에서")      # E21 (private repository)
    add(P_REVIEW, _section("가정과 검토할 결정", review))

    # 3. verification scope (facts only)
    status = {s["id"]: s for s in (state.get("steps") or [])}
    scope = ["엔진이 기록한 사실(facts)로 만든 표입니다 — 역할이 쓰지 않았습니다.", "",
             "| 단계 | 명령 | 결과 | 시도 | 검증한 HEAD |", "|---|---|---|---|---|"]
    for st in proc.steps:
        if st.kind != codes.StepKind.RUN.value:
            continue
        s = status.get(st.id, {})
        f = _latest(facts_by_step.get(st.id))
        if s.get("status") == codes.StepStatus.SKIPPED.value:
            scope.append(f"| `{st.id}` | `{st.name}` | 건너뜀 ({_cell(s.get('reason') or '이유 없음')}) | — | — |")
            continue
        head = (f.get("end_head") or "")[:12] if f else ""
        verdict = "통과 (종료 코드 0)"
        if s3 is not None and st.name in (codes.EVIDENCE_COMMANDS | codes.GIT_FACT_COMMANDS):
            verdict = "통과 (엔진 판정 — 조건 충족)"       # stage-3 interpretation 7: exit_code = the condition
        scope.append(f"| `{st.id}` | `{st.name}` | {verdict} | {s.get('latest_attempt')} | `{head}` |")
    add(P_SCOPE, _section("검증 범위", scope))

    if s3 is not None:
        work = human_work_lines(state)
        if work:
            add(P_HUMAN, _section("머지 뒤 사람이 할 작업", ["역할이 알린 되돌리기 어려운 작업 중 이 브랜치가 하지 않고 "
                                                       "머지 뒤 사람이 하는 것입니다. 엔진은 이것 때문에 멈추지 않았습니다.", ""]
                                  + work))
        outside = outside_check_lines(state)
        if outside:
            add(P_OUTSIDE, _section("엔진 밖에서 사람이 확인할 것", [
                "저장소 설정(`outside_checks`)에 사람이 등록한 확인입니다. 샌드박스에서 돌릴 수 없어 엔진은 증거 없이 "
                "멈추지 않고 여기에 남겼습니다. 명령을 돌려 확인해 주세요.", ""] + outside))

    # 4. not checked locally
    local = cfg.not_checked_locally()
    add(P_LOCAL, _section("로컬에서 확인하지 않은 항목",
                          [f"- {_one_line(e['name'])} — {_one_line(e['note'])}" for e in local]))

    # 5. Manual Test Checklist (as is)
    if isinstance(qa_checklist, str) and qa_checklist.strip():
        add(P_CHECKLIST, [CHECKLIST_HEADING, "", qa_checklist.rstrip("\n"), ""])
    else:
        add(P_CHECKLIST, [CHECKLIST_HEADING, "", "- 이 절차에는 qa 단계가 없습니다(수동 확인 항목 없음).", ""])

    if s3 is not None:
        included = _fix_lines(state, results_by_step, proc) + included      # E18: F first, then include D
    if security:
        found.append(f"- 보안 발견 {security}건 — 내용은 PR 본문에 쓰지 않습니다(E21). 비공개 저장소면 후속 이슈, "
                     "아니면 엔진 로컬 기록(`/gld status`)")
    if numbered and any(isinstance(d, dict) and shown_id(d.get("id")) != d.get("id") and d.get("kind") != SECURITY_KIND
                        for d in index):
        (found if found or not included else included)[:0] = [DISCOVERY_LEGEND, ""]          # C3
    add(P_FOUND, _section("범위 밖 발견", found))
    add(P_INCLUDED, _section("범위 밖이지만 포함한 수정", included))

    # 7. stage 2: the leader's verdicts and decisions (nothing is added when there is nothing to show)
    verdict = _verdict_lines(proc, results_by_step, an)
    if verdict is not None:
        add(P_VERDICTS, ["**인수 기준 판정 (리더)**", ""] + verdict + [""])
    decisions = _decision_lines(state, results_by_step, proc, leader.get("notes"),
                                ids={d.get("id") for d in index if isinstance(d, dict)} if numbered else ())
    decisions += grouped                                   # C4: the grouped discoveries, folded, never lost
    if decisions:
        add(P_DECISIONS, _section("리더 결정", decisions))

    # 9. stage 3 (V8, V16): appended after the stage-2 sections
    if s3 is not None:
        lines = _followup_lines(index if numbered else [], disp, s3.get("followups"), bool(s3.get("dry_run")),
                                is_private=s3.get("is_private"), deferred=len(state.get("deferred_rows") or []))
        if lines:
            add(P_FOLLOWUPS, _section("분리한 후속 이슈", lines))
        dismissed = [d for d in state.get("dismissed") or [] if isinstance(d, dict)]
        if dismissed:    # [P2] V13 (E32): a human dismissed a review's blockers — of that HEAD only
            add(P_DISMISSED, _section("사람이 기각한 지적", [
                f"- `{d.get('step')}` 시도 {d.get('attempt')} (HEAD `{str(d.get('head') or '')[:12]}`, {d.get('at')}) — "
                f"이유: {_one_line(d.get('reason') or '')}" + "".join(f"\n  - {_one_line(x)}" for x in d.get("findings") or [])
                for d in dismissed]))
        if golden:       # [P2] V14 (E33): rows from facts, reasons from the role (carried over)
            add(P_GOLDEN, _section("시각 변경", ["엔진이 기록한 사실(facts)로 만든 장부입니다. 이유는 역할이 낸 코드입니다.", "",
                                                 "| 행 | 경로 | 이전 경로 | 이유 |", "|---|---|---|---|"]
                                   + [f"| {g.get('row')} | `{_cell(g.get('path') or '')}` | "
                                      + (f"`{_cell(g['from'])}`" if g.get("from") else "—")
                                      + f" | {g.get('reason') or '(없음)'} |" for g in golden]))
        muts = _mutation_lines(s4.get("mutations"))
        if muts:         # stage 4 (VB9): what the engine saw, with the role's declaration
            add(P_MUTATIONS, _section("뮤테이션 실행", muts))
        repro = _repro_lines(proc, facts_by_step)
        if repro is not None:
            add(P_REPRO, _section("재현 증거 (버그)", repro))
        if proc.new_template_candidate:
            add(P_CANDIDATE, ["**새 템플릿 후보**: 예 — 리더가 표시했거나 plan이 카탈로그 단계를 2개 이상 더했습니다(evolve 입력)", ""])

    # 8. warnings
    totals = state.get("totals") or {}
    if isinstance(totals.get("warnings"), int):
        warn = totals["warnings"]
    else:
        warn = sum(len(f.get("warnings") or []) for v in facts_by_step.values() for f in _as_list(v))
    add(P_WARNINGS, [f"**측정용 사실 경고**: {warn}건"])

    out = _stack_lines(s4.get("stack")) + _epic_lines(s4.get("epic"))
    if stage4 is None:           # stages 1–3: the sections one after the other, byte for byte as before
        out += [ln for _, lines in parts for ln in lines]
    else:                        # stage 4 (R2 6단계): summary · checklist · assumptions on top, the rest folded
        res = _done_gate_answer(proc, results_by_step)
        labels = {P_AC: f"{len(an['acs'])}개", P_LOCAL: f"{len(local)}개", P_DECISIONS: f"{len(decisions)}건",
                  P_VERDICTS: _verdict_counts(res), P_WARNINGS: f"측정용 사실 경고 {warn}건"}
        if _part == "log":
            return "\n".join(_work_log_layout(parts, labels, _history_lines(proc, state, facts_by_step))) + "\n"
        out += _stage4_body(parts, _summary_lines(res, an, changed, verification, proc, state, facts_by_step),
                            _review_top(review, state, an), _ac_line(res, an))
    return "\n".join(out) + "\n"


# --- stage 4: the PR body a reviewer reads top down (R2 6단계) ------------------------------------------------

P_AC, P_DEFERRED, P_MAP, P_REVIEW, P_SCOPE, P_LOCAL, P_CHECKLIST = (
    "ac", "deferred", "map", "review", "scope", "local", "checklist")
P_FOUND, P_INCLUDED, P_VERDICTS, P_DECISIONS, P_FOLLOWUPS, P_DISMISSED = (
    "found", "included", "verdicts", "decisions", "followups", "dismissed")
P_GOLDEN, P_MUTATIONS, P_REPRO, P_CANDIDATE, P_WARNINGS = ("golden", "mutations", "repro", "candidate", "warnings")
P_HUMAN = "human-work"                                   # 1.0.4: the irreversible work a person does after the merge
P_OUTSIDE = "outside-checks"                             # 1.0.4 (D1): the checks a person runs outside the engine
CHECKLIST_HEADING = "**Manual Test Checklist**"
STAGE4_CHECKLIST_HEADING = "**사람이 확인할 것 (Manual Test Checklist)**"
STAGE4_SUMMARY_HEADING = "**무엇을 바꿨나**"
STAGE4_FOLD_HEADING = "**근거와 기록** — 아래 항목은 접혀 있습니다. 제목을 누르면 펼쳐집니다."
STAGE4_TOP = (P_HUMAN, P_OUTSIDE, P_REVIEW, P_DEFERRED, P_FOUND, P_FOLLOWUPS, P_INCLUDED)
"""Open below the summary and the checklist: the work a person does after the merge (1.0.4), the checks a person
runs outside the engine (1.0.4 D1), assumptions and
decisions to review, deferred requirements, the
out-of-scope findings, the follow-up Issues split off from them (Q11, 2026-11-28: the engine files every recommended
follow-up without asking, so the numbers it made — and the existing Issues it commented on — are read, not folded)
and the out-of-scope fixes this PR carries."""
STAGE4_FOLDS = (P_AC, P_VERDICTS, P_MAP, P_SCOPE, P_REPRO, P_MUTATIONS, P_GOLDEN, P_LOCAL, P_DECISIONS,
                P_DISMISSED, P_CANDIDATE, P_WARNINGS)
"""Each one `<details>`, in this order. A part in neither list is folded at the end (never dropped)."""
FOLD_TITLES = {P_AC: "인수 기준 (AC)", P_VERDICTS: "인수 기준 판정 (리더)", P_MAP: "이슈 요구 ↔ AC 대응표",
               P_SCOPE: "검증 범위", P_REPRO: "재현 증거 (버그)", P_MUTATIONS: "뮤테이션 실행", P_GOLDEN: "시각 변경",
               P_LOCAL: "로컬에서 확인하지 않은 항목", P_DECISIONS: "리더 결정",
               P_DISMISSED: "사람이 기각한 지적", P_CANDIDATE: "새 템플릿 후보", P_WARNINGS: "엔진 기록"}
SUMMARY_LINE_MAX = 300


def _done_gate_answer(proc, results_by_step):
    st = _check_step(proc, codes.CheckKind.DONE_GATE.value)
    return _leader_answer(_latest(results_by_step.get(st.id))) if st else None


def _verdict_counts(res):
    verdicts = [v for v in (res or {}).get("ac_verdicts") or () if isinstance(v, dict)] if res else []
    counts = [(s, sum(1 for v in verdicts if v.get("status") == s)) for s in codes.AcVerdict.values()]
    return " · ".join(f"{s} {n}" for s, n in counts if n) or ""


def _summary_lines(res, an, changed, verification, proc, state, facts_by_step):
    """「무엇을 바꿨나」: the done-gate leader's `summary` (it read the whole diff — the only reader who did, before
    the human), labelled as the leader's; without one (an older answer, a human approval after an escalate with no
    lines) three engine-fact lines. Never invented: the fallback says it is facts."""
    lines = [_cut(x, SUMMARY_LINE_MAX) for x in (res or {}).get("summary") or () if isinstance(x, str) and x.strip()]
    if lines:
        return ["리더(LLM)가 diff를 읽고 쓴 요약입니다 — 엔진이 확인한 사실이 아닙니다.", ""] + [f"- {x}" for x in lines]
    status = {s["id"]: s.get("status") for s in state.get("steps") or []}
    runs = [st for st in proc.steps if st.kind == codes.StepKind.RUN.value]
    skipped = sum(1 for st in runs if status.get(st.id) == codes.StepStatus.SKIPPED.value)
    head = ""
    for st in reversed(proc.steps):
        f = _latest(facts_by_step.get(st.id))
        if f is not None:
            head = (f.get("end_head") or "")[:12]
            break
    counts = _verdict_counts(res)
    return ["리더 요약이 없어 엔진이 기록한 사실로 만든 요약입니다.", "",
            f"- 바뀐 파일 {len(changed)}개 — 검증 경로 {len(verification)}개, 그 밖 {len(changed) - len(verification)}개",
            f"- 인수 기준 {len(an['acs'])}개" + (f" — 리더 판정 {counts}" if counts else " — 리더 판정 없음"),
            f"- 실행 단계 {len(runs) - skipped}개 통과, 건너뜀 {skipped}개" + (f" (최종 HEAD `{head}`)" if head else "")]


def _fold(title, label, lines):
    """One `<details>` block of a section's lines without its own bold heading line (the summary names it); a
    one-line part ("**새 템플릿 후보**: 예 — …") keeps its line as is. Blank lines around the content so GitHub renders
    the markdown (tables) inside."""
    body = list(lines)
    if body and body[0] == f"**{title}**":
        body = body[1:]
    while body and body[0] == "":
        body = body[1:]
    while body and body[-1] == "":
        body = body[:-1]
    summary = f"{title} — {label}" if label else title
    return ["<details>", f"<summary>{summary}</summary>", ""] + body + ["", "</details>", ""]


REVIEW_TOP_HEADING = "**리뷰어가 볼 것**"
REVIEW_TOP_MAX = 5
WORK_LOG_LINK = ("작업 기록(인수 기준 판정 상세, 요구 ↔ AC 대응표, 검증 범위, 리더 결정 전부, 단계 이력·재시도·비용)은 "
                 "이 PR 의 첫 댓글에 있습니다 — 엔진이 회차마다 같은 댓글을 고칩니다.")
WORK_LOG_HEADING = ("**Guild 작업 기록** — 엔진이 관리하는 댓글입니다(회차마다 이 댓글을 고칩니다). PR 본문의 "
                    "「리뷰어가 볼 것」은 이 기록에서 골랐습니다.")
BODY_PARTS = (P_HUMAN, P_OUTSIDE, P_FOUND, P_FOLLOWUPS, P_INCLUDED)
"""1.1.6: the parts of a stage-4 PR body below the checklist (what a person does or decides around the merge, and what
the PR leaves out); every other part is in the work log (work_log)."""
_REVIEW_RANK = (
    ("- 사람이 허용한", 0), ("- 리더가 허용한", 0), ("- 비교 설정 변경", 0), ("- 거절된 쓰기", 0), ("- 불안정(flaky)", 0),
    ("- 위험 high", 1), ("- 머지 뒤 되돌리기 어려운 변경", 1), ("- 보안 후속 이슈", 1),
)
"""1.1.6 (1.2.0 방향 6단계 A): 「리뷰어가 볼 것」 order — 0 exceptions and allowances, 1 high-risk changes the leader
took on, 2 large leader decisions (deferred requirements, skipped steps, a human's dismissal), 3 the assumptions a
person must check (one item), 4 the rest (major findings, changed verification paths)."""


def _review_top(review, state, an):
    """1.1.6: at most REVIEW_TOP_MAX items of 「리뷰어가 볼 것」 by importance (_REVIEW_RANK), then one line naming how
    many more are in the work log. Never empty: says so when nothing needs a look."""
    ranked, assumptions = [], []
    for i, line in enumerate(review):
        if line.startswith("- 가정: "):
            assumptions.append(line[len("- 가정: "):])
            continue
        rank = next((r for prefix, r in _REVIEW_RANK if line.startswith(prefix)), 4)
        ranked.append((rank, i, line))
    n = len(ranked)
    for r in [x for x in state.get("deferred_rows") or () if isinstance(x, dict)]:
        ranked.append((2, n, f"- 리더가 미룬 요구 {r.get('row')}: {_one_line(r.get('text') or '')} — 후속 이슈로 분리"))
        n += 1
    for s in state.get("steps") or ():
        if s.get("status") == codes.StepStatus.SKIPPED.value and s.get("reason") == codes.LEADER_SKIP_REASON:
            ranked.append((2, n, f"- 리더가 건너뛴 단계: `{s.get('id')}` ({s.get('detail') or '이유 코드 없음'})"))
            n += 1
    for d in [x for x in state.get("dismissed") or () if isinstance(x, dict)]:
        ranked.append((0, n, f"- 사람이 기각한 리뷰 지적: `{d.get('step')}` 시도 {d.get('attempt')} — "
                             f"{_one_line(d.get('reason') or '')}"))
        n += 1
    if assumptions:
        more = f" 외 {len(assumptions) - 1}개" if len(assumptions) > 1 else ""
        ranked.append((3, n, f"- 분석의 가정 {len(assumptions)}개 — 틀리면 알려 주세요: {assumptions[0]}{more}"))
    ranked.sort(key=lambda x: (x[0], x[1]))
    top = [_cut(line[2:], SUMMARY_LINE_MAX) for _, _, line in ranked[:REVIEW_TOP_MAX]]
    out = [f"{k}. {x}" for k, x in enumerate(top, 1)]
    if len(ranked) > REVIEW_TOP_MAX:
        out.append(f"- 그 밖 {len(ranked) - REVIEW_TOP_MAX}건은 작업 기록(첫 댓글)의 「가정과 검토할 결정」에 있습니다.")
    return out or ["- 없음 — 예외·허용·높은 위험·큰 리더 결정이 없습니다."]


def _ac_line(res, an):
    """1.1.6: the one AC line of the body."""
    n = len(an["acs"])
    verdicts = [v for v in (res or {}).get("ac_verdicts") or () if isinstance(v, dict)] if res else []
    if verdicts and len(verdicts) == n and all(v.get("status") == codes.AcVerdict.MET.value for v in verdicts):
        return f"- AC {n}개 모두 충족 (리더 판정)"
    counts = _verdict_counts(res)
    return f"- AC {n}개 — " + (f"리더 판정 {counts}" if counts else "리더 판정 없음")


def _empty_part(lines):
    return [x for x in lines if x and not x.startswith("**")] in ([], [NONE_LINE])


def _stage4_body(parts, summary, top, ac_line):
    """1.1.6: the reviewer's PR body (about 30 lines) — 「리뷰어가 볼 것」 first, what changed and why with one AC line,
    the checklist, the work a person does around the merge, what the PR leaves out (findings, follow-up Issues, fixes it
    carries), and the link to the work log. The closing line is github.create_pr / update_pr's."""
    by_key = dict(parts)
    out = [REVIEW_TOP_HEADING, ""] + top + ["", STAGE4_SUMMARY_HEADING, ""]
    out += [x for x in summary if not x.startswith("- 인수 기준 ")] + [ac_line, ""]
    checklist = list(by_key.get(P_CHECKLIST) or [])
    if checklist and checklist[0] == CHECKLIST_HEADING:
        checklist[0] = STAGE4_CHECKLIST_HEADING
    out += checklist
    for key in BODY_PARTS:
        lines = by_key.get(key) or []
        if lines and not _empty_part(lines):
            out += lines
    return out + [WORK_LOG_LINK]


def _history_lines(proc, state, facts_by_step):
    """1.1.6: 「단계 이력」 of the work log — per step: status, attempts, failures of the current round, returns, the
    sessions' cost; then the Issue's totals."""
    by_id = {s.get("id"): s for s in state.get("steps") or ()}
    rows = ["| 단계 | 상태 | 시도 | 실패(누적) | 되돌아옴 | 비용 |", "|---|---|---|---|---|---|"]
    for st in proc.steps:
        s = by_id.get(st.id) or {}
        cost = 0.0
        for f in _as_list(facts_by_step.get(st.id)):
            c = ((f or {}).get("session") or {}).get("cost_usd")
            if isinstance(c, (int, float)) and not isinstance(c, bool):
                cost += float(c)
        rows.append(f"| `{st.id}` | {s.get('status') or '?'} | {s.get('latest_attempt') or 0} | "
                    f"{s.get('on_fail_count', 0)} | {s.get('returns', 0)} | " + (f"${cost:.2f}" if cost else "—") + " |")
    t = state.get("totals") or {}
    cost = t.get("cost_usd")
    rows += ["", f"- 합계: 시도 {t.get('attempts', 0)} · 리더 호출 {t.get('leader_calls', 0)}"
             + (f" · 비용 ${float(cost):.2f}" if isinstance(cost, (int, float)) and not isinstance(cost, bool) else "")
             + (f" · PR 리뷰 회차 {(state.get('pr_review') or {}).get('rounds')}"
                if (state.get("pr_review") or {}).get("rounds") else "")]
    return rows


def _work_log_layout(parts, labels, history):
    """1.1.6: the work log — the full review list and deferred requirements open, then every other part folded (the
    order of STAGE4_FOLDS; a part not named there at the end), the step history and the warnings last."""
    by_key = dict(parts)
    out = [WORK_LOG_HEADING, ""]
    for key in (P_REVIEW, P_DEFERRED):
        out += by_key.get(key) or []
    skip = BODY_PARTS + (P_CHECKLIST, P_REVIEW, P_DEFERRED, P_WARNINGS)
    order = [k for k in STAGE4_FOLDS if k != P_WARNINGS] + [k for k, _ in parts if k not in STAGE4_FOLDS + skip]
    for key in order:
        if key in by_key and key not in skip:
            out += _fold(FOLD_TITLES.get(key, key), labels.get(key, ""), by_key[key])
    out += _fold("단계 이력", "", ["**단계 이력**", ""] + history)
    if P_WARNINGS in by_key:
        out += _fold(FOLD_TITLES[P_WARNINGS], labels.get(P_WARNINGS, ""), by_key[P_WARNINGS])
    return out


_TITLE_ISSUE_SUFFIX = re.compile(r"\s*\(#\d+(?:[\s,]+#\d+)*\)\s*$")
_TITLE_CHILD_MARK = re.compile(r"^\s*\[Guild子\]\s*")
_TITLE_TYPE_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9-]*(?:\([^()]*\))?!?: ")


def title(issue_title, issue, rule=None, template=None):
    """The PR title: the Issue title on one line (neutralised by github.create_pr), else `Issue <N>`.

    1.1.2 `rule` (repoconfig.pr_title, None = the above byte for byte): word_app's CI (validate_pr) wants
    `type: …` with no trailing `(#N)`; the follow-up Issues the engine writes have neither prefix, and 7 engine
    PRs failed it (the leader used to fix the title by habit; the PR step is mechanical). A trailing ` (#N)` /
    ` (#N, #M)` is dropped; a title `pattern` matches is kept; else `prefix[template]` goes in front unless the
    title already starts with `<word>: `. Whether `pattern` still misses is title_misses (the driver warns).
    1.1.9: a leading `[Guild子]` (the epic-child mark earlier engines put in Issue titles; the label marks a
    child now) is dropped, with or without a rule."""
    t = _TITLE_CHILD_MARK.sub("", _one_line(issue_title or ""))
    if rule is not None:
        t = _TITLE_ISSUE_SUFFIX.sub("", t)
    if not t:
        if isinstance(issue, bool) or not isinstance(issue, int) or issue < 1:
            raise PrBodyError(f"bad issue number {issue!r}")
        t = f"Issue {issue}"
        if rule is None:
            return t
    if rule is not None and not (rule.get("pattern") and re.search(rule["pattern"], t)):
        word = (rule.get("prefix") or {}).get(template)
        if word and not _TITLE_TYPE_PREFIX.match(t):
            t = f"{word}: {t}"
    return t[:TITLE_MAX]


def title_misses(t, rule):
    """1.1.2: True when the rule names a `pattern` the PR title does not match (the PR is still created)."""
    return bool(rule and rule.get("pattern")) and re.search(rule["pattern"], t) is None
