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
changes the leader took on, large leader decisions, the assumptions to check; _review_top picks them by rank from
the one Disclosure list _disclosures builds, 1.2.0 S6), 「무엇을 바꿨나」 (the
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
import typing

from . import acparse, codes, defaults, features, github, globs, repoconfig
from . import procedure as procedure_mod
from .policy import disclosure, judgment
from .policy import limits as limitsmod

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


def _test_file_exempt(cfg):
    """1.3.0 C2: (rule, path) → the stage-1/2 「머지 뒤 되돌리기 어려운 변경」 line leaves out a test file the rule exempts
    (policy.judgment.test_file_exempt, policy.disclosure.is_test) — with features.test-files-not-irreversible, as
    driver._detect_paths does from stage 3. Off: nothing is left out."""
    sw = (judgment.TEST_FILES_NOT_IRREVERSIBLE,)
    if not features.enabled(cfg, sw[0]):
        return lambda rule, path: False
    ctx = disclosure.Context(settings=cfg)
    return lambda rule, path: judgment.test_file_exempt(rule, path, lambda p: disclosure.is_test(p, ctx), sw)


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


def _verdict_lines(proc, results_by_step, an, approved=None):
    """The AC verdict table lines, or None when the procedure has no done-gate. 1.5.8 A: `approved` = the done-gate
    input's human_approval (done-approval-reuse) — an unmet AC of its `unmet` is one a person approved over before the PR
    review, said so (no follow-up); None: the lines of before."""
    st = _check_step(proc, codes.CheckKind.DONE_GATE.value)
    if st is None:
        return None
    res = _leader_answer(_latest(results_by_step.get(st.id)))
    reasons = res is not None and isinstance(res.get("ac_verdicts"), list) and any(
        isinstance(v, dict) and _why_not_automated(v) for v in res["ac_verdicts"])
    unmet = sorted(v["ac"] for v in (res or {}).get("ac_verdicts") or () if isinstance(v, dict)
                   and isinstance(v.get("ac"), int) and v.get("status") == codes.AcVerdict.UNMET.value) \
        if res is not None and res.get("answer") == codes.LeaderAnswer.APPROVE.value \
        and isinstance(res.get("ac_verdicts"), list) else []
    # 1.5.7 A P2 (plan-notes-to-done-gate): an approve with unmet ACs exists only for ACs a person's plan-gate note
    # deferred (leader.check_answer) — the sentence says what the engine checked then. 1.5.8 A (done-approval-reuse):
    # or ACs a person approved over before the PR review
    over = sorted(set(unmet) & set((approved or {}).get("unmet") or ())) if isinstance(approved, dict) else []
    unmet = [n for n in unmet if n not in over]
    checked = ("`unmet` AC가 사람이 plan gate note 로 미룬 AC이거나 PR 리뷰 전 done gate 에서 사람이 승인하며 넘긴 AC뿐임"
               if over and unmet else "`unmet` AC가 PR 리뷰 전 done gate 에서 사람이 승인하며 넘긴 AC뿐임" if over
               else "`unmet` AC가 사람이 plan gate note 로 미룬 AC뿐임" if unmet else "`unmet` 없음")
    lines = ["리더(LLM)가 쓴 판정입니다 — 엔진이 확인한 사실이 아닙니다. 엔진은 모든 AC의 판정 유무, "
             + checked
             + ", `manual` AC의 체크리스트 참조" + (", `manual` AC의 자동화하지 않은 이유 유무" if reasons else "")
             + "만 확인했습니다."]
    if res is None or not isinstance(res.get("ac_verdicts"), list):
        return lines + ["", "- 리더의 AC 판정이 기록되지 않았습니다(사람이 승인했거나 기록을 읽지 못했습니다)."]
    if res["answer"] != codes.LeaderAnswer.APPROVE.value:
        lines += ["", f"- 이 판정은 리더가 `{res['answer']}`(이유 `{res.get('reason')}`)로 답한 것이며 `approve`가 "
                      "아닙니다. 이 PR은 사람이 승인해 진행했습니다."]
    if unmet:
        lines += ["", "- " + ", ".join(f"AC #{n}" for n in unmet) + " 은(는) 이 PR 에 없습니다 — plan gate 에서 사람이 "
                      "note 로 미룬 인수 기준이며, 엔진이 후속 이슈 하나로 남깁니다."]
    if over:
        lines += ["", "- " + ", ".join(f"AC #{n}" for n in over) + f" 은(는) PR 리뷰 전 done gate 에서 사람이 `unmet` 인 채로 "
                      f"승인한 인수 기준입니다({_one_line(str(approved.get('at') or '?'))}) — 그 뒤 분석(유형·위험·기준 문구)이 "
                      "그대로임은 엔진이 확인했고, 리뷰 변경이 사람의 승인 근거를 바꾸지 않는다는 것은 리더 판단입니다."]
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


def _finding_answers(proc, results_by_step):
    """1.2.0 L8: {O id: the latest done-gate answer's `findings` entry} ({} when none)."""
    res = _done_gate_answer(proc, results_by_step)
    return {x["id"]: x for x in (res or {}).get("findings") or [] if isinstance(x, dict) and isinstance(x.get("id"), str)}


def _finding_made(followups):
    """1.2.0 L8: {O id: state.followups row} of the open findings create-followups made an Issue of."""
    return {r["key"].split(":", 1)[0]: r for r in followups or () if isinstance(r, dict)
            and isinstance(r.get("key"), str) and r["key"].startswith("O")}


def finding_disposition_text(ans, made=None):
    """1.2.0 L8: the leader's disposition of an open review finding as the pull request shows it (L10's place)."""
    F = codes.FindingDisposition
    d = (ans or {}).get("disposition")
    if d == F.FIXED.value:
        return f"처분(리더): 고쳤음 — `{_one_line(ans.get('fixed_at') or '')}`"
    if d == F.ACCEPT.value:
        return f"처분(리더): 그대로 수용 — 이유: {_cut(_one_line(ans.get('reason') or ''), NOTE_MAX)}"
    if d == F.FOLLOWUP.value:
        if made and made.get("dry_run"):
            return "처분(리더): 후속 이슈 — dry-run, 만들지 않음"
        return "처분(리더): 후속 이슈" + (f" #{made['number']}" if made and made.get("number") else "")
    if d == F.INCLUDE.value:
        return "처분(리더): 이번 PR에서 고침(재실행)"
    return "처분 없음"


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


def _followup_lines(index, disp, followups, dry_run, is_private=None, deferred=0, findings=0, splits=0):
    """"분리한 후속 이슈" (E20, E21, A4): what create-followups made — or, before it ran (the PR is made
    first), what it will make. Security follow-ups by number only; dry run = counts only. 1.2.0 L8: `findings` = the
    open review findings the leader made `followup` (counted with the discoveries' before the op ran). 1.2.0 TS1:
    `splits` = state.limit_splits entries (L2), one follow-up each, named as the split's."""
    D = codes.DiscoveryDisposition
    by_id = {d.get("id"): d for d in index if isinstance(d, dict)}
    if followups is None:
        planned = [(i, w) for i, w in disp.items() if w in (D.FOLLOWUP.value, D.DUPLICATE.value) and i in by_id]
        local = [i for i, _ in planned if is_private is not True and by_id[i].get("kind") == SECURITY_KIND]
        planned = [(i, w) for i, w in planned if i not in local]
        if not planned and not local and not deferred and not findings and not splits:
            return []
        n_new = sum(1 for _, w in planned if w == D.FOLLOWUP.value) + findings
        n_dup = len(planned) + findings - n_new
        tail = " (dry-run — 만들지 않음)" if dry_run else ""
        more = " · 미룬 요구 묶음 1건" if deferred else ""
        more += f" · 상한에서 나눈 단계 {splits}건" if splits else ""                    # 1.2.0 TS1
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
        elif sid == "split":                                        # 1.2.0 TS1: a limit-reached split (L2)
            lines.append(f"- 상한에서 나눈 단계 → 후속 이슈 #{r['number']}")
        elif sid.startswith("O"):                                   # 1.2.0 L8: an open review finding
            lines.append(f"- 리뷰 지적 {sid} → 후속 이슈 #{r['number']}")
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
    rows += _human_rows(run)                    # 1.3.0 E2: a person's run (features.human-evidence) — else nothing
    for t in proc.steps:
        if t.kind == codes.StepKind.RUN.value and t.name == "test":
            tf = _latest(facts_by_step.get(t.id))
            head = ((tf or {}).get("end_head") or "")[:12]
            rows.append(f"| 최종 `{t.id}` (수정 뒤 HEAD `{head}`) | {_exit((tf or {}).get('run'))} |")
            rc = ((tf or {}).get("run") or {}).get("repro_check")
            if isinstance(rc, dict):
                rows.append(f"| 최종 `{t.id}` 뒤 재현 파일만 (녹색이어야 함) | {_exit(rc)}"
                            + _human_note((tf or {}).get("run")) + " |")
                rows += _human_rows((tf or {}).get("run"), envelope_only=True)
    return rows


def _human_when(h):
    t = str(h.get("finished_at") or "")
    return f"{t[:10]} {t[11:16]}Z" if len(t) >= 16 else (t or "?")


def _human_note(run):
    """1.3.0 E2: " (사람, <machine>, <time>, 요청 <id>)" of a person's run, else ""."""
    if not isinstance(run, dict) or run.get("source") != "human" or not isinstance(run.get("human"), dict):
        return ""
    h = run["human"]
    return f" (사람, {_cell(h.get('machine') or '?')}, {_human_when(h)}, 요청 {_cell(h.get('request') or '?')})"


def _human_rows(run, envelope_only=False):
    """1.3.0 E2 (design §4.3): the rows of a person's run — the source (outside the sandbox, the machine, the time,
    the request; the engine judged the logs again), the failing line that names a run file, and the envelope (its
    sha256, each run's times and exit). [] for an engine run."""
    if not isinstance(run, dict) or run.get("source") != "human" or not isinstance(run.get("human"), dict):
        return []
    h = run["human"]
    rows = [] if envelope_only else [
        f"| 증거 출처 | 사람(샌드박스 밖, {_cell(h.get('machine') or '?')}, {_human_when(h)}, 요청 "
        f"{_cell(h.get('request') or '?')}) — 엔진이 로그를 다시 판정 |"]
    if h.get("failing_line") and not envelope_only:
        rows.append(f"| 파일을 가리킨 실패 줄 | `{_cell(h['failing_line']).replace('`', chr(39))}` |")
    runs = ", ".join(f"{_cell(r.get('name') or '?')} {str(r.get('started_at') or '')[11:19]}–"
                     f"{str(r.get('finished_at') or '')[11:19]}Z " + ("시간 초과" if r.get("timed_out")
                                                                      else f"종료 코드 {r.get('exit_code')}")
                     for r in h.get("runs") or () if isinstance(r, dict))
    rows.append(f"| 사람 실행 봉투 ({_cell(h.get('request') or '?')}) | sha256 `{str(h.get('envelope_sha256') or '?')[:16]}…`"
                + (f" · {runs}" if runs else "") + " |")
    return rows


def _irreversible_lines(state):
    """E22–E24: one line per detected (category, code | path) at notify / human-decision, and the lowered
    levels. A human-decision entry is shown with its approval (the engine stopped for it)."""
    return [line for line, _ in _irreversible_rows(state)]


def _irreversible_rows(state):
    """_irreversible_lines with the path each line names (None: a code, or a lowered level) — 1.2.0 D4."""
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
        if d.get("code") and d.get("path"):                 # 1.5.7 D2 P1b: the engine's additive-schema check
            what += f" `{_one_line(d['path'])}`" + (f" — {_one_line(d['note'])}" if d.get("note") else "")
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
        lines.append((f"- 되돌리기 어려운 변경 ({d.get('category')}, {d.get('level')}): {what} ({d.get('step')}){tail}",
                      d.get("path")))
    for cat, (default, level) in lowered.items():
        lines.append((f"{LOWERED_PREFIX}: {cat} 기본 {default} → {level}", None))
    return lines


LOWERED_PREFIX = "- 저장소 설정이 기본보다 낮춘 수준"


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


def binary_lines(state):
    """1.4.3 (jli #331): the changed binary files no review opened (state.binary_unreviewed) — one checkbox each: the
    path and the review step that left it out. [] when none. 1.5.1 RA-D1: a row's `change` (deleted, moved, moved-here,
    mode — gitops.binary_changes) says what to check instead of opening a file with no new content."""
    out, seen = [], set()
    for r in state.get("binary_unreviewed") or []:
        if not isinstance(r, dict) or not r.get("path") or r["path"] in seen:
            continue
        seen.add(r["path"])
        out.append(f"- [ ] `{_one_line(r['path'])}` — " + _BINARY_TEXT.get(r.get("change"), _BINARY_TEXT[None])
                   .format(other=_one_line(str(r.get("other") or "?"))) + f" ({r.get('step')})")
    return out


_BINARY_TEXT = {
    None: "역할이 열 수 없는 바이너리 파일(git 판정)입니다. 파일을 열어 내용이 의도와 맞는지 확인해 주세요",
    # 1.5.1 RA-D1 (word_app #2335): a change with no new content has nothing to open (gitops.binary_changes)
    "deleted": "이 브랜치가 지운 바이너리 파일(git 판정)입니다. 열어 볼 내용은 없습니다 — 지운 것이 의도와 맞는지, 이 파일을 "
               "가리키는 참조가 남지 않았는지 확인해 주세요",
    "moved": "이 브랜치가 `{other}` 로 옮긴 바이너리 파일의 옛 경로(git 판정)입니다. 열어 볼 내용은 없습니다 — 옛 경로를 "
             "가리키는 참조가 남지 않았는지 확인해 주세요",
    "moved-here": "`{other}` 에서 내용 그대로 옮겨 온 바이너리 파일(git 판정)입니다. 내용은 바뀌지 않았습니다 — 옮긴 위치가 "
                  "의도와 맞는지 확인해 주세요",
    "mode": "내용은 그대로이고 파일 모드만 바뀐 바이너리 파일(git 판정, {other})입니다 — 모드 변경이 의도와 맞는지 확인해 주세요",
}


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


def deferred_acs_body(issue, pr_number, acs):
    """1.5.7 A P2 (plan-notes-to-done-gate): the follow-up Issue of the acceptance criteria a person deferred at the plan
    gate and the done gate left unmet — one Issue for all of them; `acs` [{ac, text, at, note}]."""
    lines = ["**Guild (gld) 후속 이슈 — 사람이 미룬 인수 기준**", "",
             f"- 원래 이슈: #{issue}", f"- PR: #{pr_number}" if pr_number else "- PR: (없음)", "",
             "원래 이슈의 plan gate 에서 사람이 `plan` 으로 답하며 note 로 미룬 인수 기준입니다. 리더가 done gate 에서 "
             "`unmet` 으로 판정했고, 이번 PR 에는 들어 있지 않습니다:", ""]
    lines += [f"- AC #{a.get('ac')}: {_one_line(a.get('text') or '')}" for a in acs]
    notes = []
    for a in acs:
        line = f"> {a.get('at') or ''} — {_cut(_one_line(a.get('note') or ''), EVIDENCE_MAX)}"
        if line not in notes:
            notes.append(line)
    return "\n".join(lines + ["", "사람의 note:", ""] + notes + [""])


def finding_discovery(o):
    """1.2.0 L8: an open review finding (done_gate.open_findings entry) in the shape followup_body reads — the finder role,
    kind defaults.REVIEW_FINDING_KIND, where = file:line, note = the finding's text with its step and attempt."""
    where = str(o.get("file") or "") + (f":{o['line']}" if isinstance(o.get("line"), int) else "")
    return {"id": o.get("id"), "role": o.get("role"), "kind": defaults.REVIEW_FINDING_KIND, "where": where,
            "note": f"[{o.get('severity')} — {o.get('step')} attempt {o.get('attempt')}] {str(o.get('text') or '').strip()}"}


def followup_items(issue, pr_number, index, answer, *, is_private, deferred_rows=None, findings=None, deferred_acs=None):
    """The `create-followups` work list (E19–E21) from the engine-numbered discoveries and the
    accepted done-gate answer — pure; github.apply_followups runs it.

    index       the done-gate call's in/leader-input.json `done_gate.discoveries`
    answer      the accepted done-gate answer (its `discoveries[{id, disposition, title,
                duplicate_of}]` and `note`); None → no items
    is_private  state.github.is_private — only True opens the security follow-up (E21)
    deferred_rows  [P2] state.deferred_rows — one more item (kind deferred-requirement, E30), not counted
                against the `followups` cap (it is the engine's, not a leader disposition)
    findings    1.2.0 L8: the done-gate call's `done_gate.open_findings` (O1…On) — each answer `findings` entry with
                disposition followup is one more item (kind review-finding, finding_discovery), counted with the
                discoveries' follow-ups against the `followups` cap
    deferred_acs  1.5.7 A P2 (plan-notes-to-done-gate): [{ac, text, at, note}] — the ACs a person's plan-gate note
                deferred that the approving answer left `unmet` (driver._human_deferred_acs); one more item like
                deferred_rows (kind deferred-requirement, source `deferred`, its own key), not counted against the cap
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
    by_o = {o.get("id"): o for o in findings or () if isinstance(o, dict)}
    for a in answer.get("findings") or []:
        if not isinstance(a, dict) or a.get("disposition") != codes.FindingDisposition.FOLLOWUP.value:
            continue
        o = by_o.get(a.get("id"))
        if o is None:
            raise PrBodyError(f"done-gate answer names unknown open finding {a.get('id')!r}")
        if not isinstance(a.get("title"), str) or not a["title"].strip():
            raise PrBodyError(f"{o['id']}: followup without a title")
        d = finding_discovery(o)
        n_followups += 1
        items.append({"key": github.followup_key(o["id"], {k: o.get(k) for k in ("step", "file", "line", "text")}),
                      "source": o["id"], "kind": d["kind"], "disposition": D.FOLLOWUP.value, "title": a["title"],
                      "body": followup_body(issue, pr_number, d, answer.get("note")), "labels": [github.FOLLOWUP_LABEL],
                      "type_label": defaults.FOLLOWUP_TYPE_LABELS.get(d["kind"]), "target": None, "private_path": False})
    if n_followups > limitsmod.value("followups"):
        raise PrBodyError(f"{n_followups} follow-ups exceed the followups cap {limitsmod.value('followups')}")
    rows = [r for r in deferred_rows or () if isinstance(r, dict) and r.get("row")]
    if rows:
        kind = defaults.DEFERRED_REQUIREMENT_KIND
        items.append({"key": github.followup_key("deferred", [[r["row"], r.get("text")] for r in rows]),
                      "source": "deferred", "kind": kind, "disposition": D.FOLLOWUP.value,
                      "title": f"미룬 요구 — Issue {issue} ({', '.join(r['row'] for r in rows)})",
                      "body": deferred_body(issue, pr_number, rows), "labels": [github.FOLLOWUP_LABEL],
                      "type_label": defaults.FOLLOWUP_TYPE_LABELS.get(kind), "target": None, "private_path": False})
    acs = [a for a in deferred_acs or () if isinstance(a, dict) and isinstance(a.get("ac"), int)]
    if acs:                                          # 1.5.7 A P2
        kind, named = defaults.DEFERRED_REQUIREMENT_KIND, ", ".join(f"AC #{a['ac']}" for a in acs)
        items.append({"key": github.followup_key("deferred", {"human_deferred_acs": [[a["ac"], a.get("text")]
                                                                                   for a in acs]}),
                      "source": "deferred", "kind": kind, "disposition": D.FOLLOWUP.value,
                      "title": f"사람이 미룬 인수 기준 — Issue {issue} ({named})",
                      "body": deferred_acs_body(issue, pr_number, acs), "labels": [github.FOLLOWUP_LABEL],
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
    if stack.get("pr"):                          # 1.5.11 S: a person's `dev --base PR` (basepr.stack_of)
        branch = str(stack.get("branch") or "").replace("`", "'")
        into = str(stack.get("merged_into") or "").replace("`", "'")
        if into:                                 # P merged before this PR opened: the PR targets `into`
            lines = [defaults.SPRINT_STACK_MARKER, "**스택 PR** (사람이 고른 base)", "",
                     f"- 스택: 이 PR이 올라 있던 PR #{stack['pr']} (`{branch}`)은 `{into}`에 머지됐다 — 이 PR은 "
                     f"`{into}`을 향한다"]
            if stack.get("draft") and into == stack.get("default"):
                lines.append(f"- draft — `/gld sprint sync --issue {stack.get('sync')}`가 `{into}`을 머지·검증하고 "
                             f"ready로 바꿉니다 (그 전까지 diff에 PR #{stack['pr']}의 변경이 보일 수 있다)")
            elif stack.get("draft"):
                lines.append(f"- draft — PR #{stack['pr']}이 기본 브랜치가 아닌 곳에 머지됐다: 사람이 확인하고 ready로")
            return lines + [defaults.SPRINT_STACK_MARKER_END, ""]
        lines = [defaults.SPRINT_STACK_MARKER, "**스택 PR** (사람이 고른 base)", "",
                 f"- 스택: 이 PR은 PR #{stack['pr']} 위에 있다 — 먼저 머지할 것",
                 f"- 이 diff는 `{branch}` 위의 변경만 담습니다"]
        if stack.get("draft"):
            lines.append(f"- draft — PR #{stack['pr']}이 머지되면 `/gld sprint sync --issue {stack.get('sync')}`가 기본 "
                         "브랜치를 머지·검증하고 base를 옮기고 ready로 바꿉니다")
        return lines + [defaults.SPRINT_STACK_MARKER_END, ""]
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


class Disclosure(typing.NamedTuple):
    """1.2.0 S6: one thing the PR discloses to its reviewer. `kind` (DISCLOSURE_RANK's keys), `rank` (importance in
    「리뷰어가 볼 것」, 0 first — ties keep the list order), `line` (the markdown line as written), `source` (what the
    engine read it from), `listed` (True = a line of 「가정과 검토할 결정」; False = a 「리뷰어가 볼 것」 candidate only,
    whose own section is elsewhere: 미룬 요구, 단계 이력, 사람이 기각한 지적), `paths` (1.2.0 D4: the repository
    paths the line names — the overlap with the disclosure lines, OVERLAP)."""
    kind: str
    rank: int
    line: str
    source: str
    listed: bool = True
    paths: tuple = ()


DISCLOSURE_RANK = {
    "additive-schema": 0,
    "test-change-human": 0, "test-change-leader": 0, "golden-config": 0, "denied-write": 0, "flaky": 0,
    "dismissed": 0,
    "risk-high": 1, "irreversible-path-rule": 1, "security-followup": 1,
    "deferred-row": 2, "leader-skip": 2,
    "assumption": 3,
    "major-finding": 4, "verification-changed": 4, "irreversible": 4, "irreversible-lowered": 4,
    "disclosure-undeclared": 0, "disclosure-declared-high": 1, "disclosure-declared": 4, "disclosure-not-found": 4,
    "disclosure-not-computed": 5, "disclosure-not-found-by-engine": 5,
    "complexity-increase": 2,
    "leader-large": 2, "major-accepted": 2,
    "test-only-code": 2, "single-use": 4,
    "comment-trace": 2,
}
"""1.2.0 S6: the rank of each kind — the order 1.1.6 gave 「리뷰어가 볼 것」 (1.2.0 방향 6단계 A), reproduced: 0
exceptions and allowances, 1 high-risk changes the leader took on, 2 large leader decisions, 3 the analysis's
assumptions (one item), 4 the rest. 1.1.6 ranked by the line's words: its "머지 뒤 되돌리기 어려운 변경" (rank 1) is the
path-rule line only, so the engine's recorded detection (stage ≥ 3, "되돌리기 어려운 변경 …", and its lowered levels)
stays 4 here — S6 changes no byte; D4 decides.

1.2.0 D4 (features.disclosure on — the disclosure summary given): the comparison of the developer's declared exceptions
with what the engine found, one line per kind and status — undeclared 0 (first of all: listed right after the
assumptions, so it leads the ties), declared of a high kind (policy.disclosure.HIGH_KINDS) 1, any other declared kind
and the declared paths the change does not have 4. The rank of an existing kind is unchanged: off, no byte moves.
DC1 (jli #279): a declaration no rule of its kind covers (the summary's `not_computed` — a path the change has, or an
Issue-level kind the engine did not compute) 5, below all: nothing is wrong with it, the engine only did not compare
it — a line of 「가정과 검토할 결정」, in 「리뷰어가 볼 것」 only when fewer than five others are. DC1b (word_app #2184): one
line per reason (policy.disclosure.not_computed_reason) — `no-rule` keeps DC1's words (the engine did not compare it),
`not-found-by-engine` is its own kind, same rank 5: the engine computed the kind there and found no such change (it
counted the assertions and they did not fall) — "did not compare" would be false. DC2 (EV2 poc-service #274): an
entry with a `basis` (policy.disclosure.not_computed_basis) says why in its own parentheses (BASIS_KO — the removed /
moved / added assertions of a test moved to another file, a new file, no rule of the kind …) and 「신고·대조」 says the
rule once (NOT_COMPUTED_RULE_KO): "해당 변경을 찾지 못함" alone read as "nothing was removed". An
exempt item (test-extended — policy.disclosure.EXEMPT_KINDS) has no line and no rank: the 「신고·대조」 counts only;
its path still drops a `verification-changed` line (shown once, there).

1.2.0 D5: a large complexity increase (the summary's `complexity`, complexity.judge) 2 — under the exceptions and
allowances (0) and the high-risk changes (1): it is how hard the change is to read, not a weakened check or a risk,
and the leader already judged it at the done-gate (simplified, or kept with a reason) like the large leader decisions
of rank 2; above the assumptions and the rest (3, 4) because nothing else in the PR shows it — a reviewer reading
line by line does not see a whole change's nesting or length against the repository's own code.

1.2.0 L10 (features.disclosure on — the disclosure summary given, whatever its status): the leader decisions of large
effect (policy.judgment `large`, direction 4-E) are rank 2 — the PR body's 「리뷰어가 볼 것」 names them, every decision
stays in the work log's 「리더 결정」. A kind another line already names keeps that line (judgment.large_shown_by:
leader-skip and deferred-row are 2 already, risk-high stays 1); an open major finding the done gate accepted as it is
is `major-accepted` (2, its line unchanged); the others — requested steps declined at the add limit, once more past a
limit, the soft budget passed — get a `leader-large` line of their own from state.leader_calls (stage 4: a 「리뷰어가
볼 것」-only candidate, like leader-skip). Off: no byte moves.

1.2.0 D5 extension (the summary's complexity row with a `reach`, complexity.reach — only with features.disclosure on):
new production code only the tests refer to (`test-only-code`) 2, as the large complexity increase — nothing else in
the PR shows that a function exists for its tests; new functions and classes used in one place (`single-use`) 4 —
common and often right (a helper named for what it does), a line for the reviewer who looks for a needless
abstraction, not one of the five.

1.3.0 C1 (the summary's `comments` — only with features.code-comments in effect, comments.row): comments with
task-tracking metadata or commented-out code (`comment-trace`, both counts expected 0) 2, as the large complexity
increase — the review and the done-gate leader have judged them, and a reviewer reading the diff line by line does not
see that the engine counted them. Off (no `comments` in the summary): no byte moves."""

DISCLOSURE_KIND_KO = {
    "fix-without-repro": "재현 없는 버그 수정", "test-deleted": "테스트 파일 삭제", "assertion-decrease": "단언 감소",
    "skip-added": "skip·only 추가", "test-modified": "기존 테스트 수정",
    "test-extended": "기존 테스트에 추가만", "golden-change": "골든(기준 이미지) 변경",
    "golden-orphaned": "고아 골든 삭제",
    "ci-change": "CI 설정 변경", "config-change": "테스트·비교 설정 변경", "config-loosening": "검증을 느슨하게 하는 설정 변경",
    "verification-change": "검증 경로 변경",
    "other-role-file": "다른 단계 소유 파일 수정", "rule-doc": "규칙·지시 문서 변경", "exception-comment": "예외 표지 주석",
    "high-risk": "위험 경로 변경", "irreversible": "되돌리기 어려운 경로 변경", "soft-cost-cap": "소프트 비용 상한 도달",
    "design-deviation": "설계와 다른 구현", "other": "기타 예외",
    "complexity-increase": "복잡도 증가",
}
"""1.2.0 D4: the reader's word for each disclosure kind (policy.disclosure.DECLARABLE)."""
DISCLOSURE_PATHS_SHOWN = 3
OVERLAP_KEEP = ("test-change-human", "test-change-leader", "golden-config", "irreversible", "irreversible-path-rule")
"""1.2.0 D4 — one fact shown once. A line of these kinds says more than a disclosure line about its path (who allowed
it and why, the comparison-config row, the irreversible category and level): it stays, takes the more important rank
of the two (min), and the disclosure lines leave its paths out. A `verification-changed` line names a path only: the
disclosure line carries it and that line goes. The work log's 「신고·대조」 counts every item all the same."""
OVERLAP_DROP = ("verification-changed",)
NOT_COMPUTED_WHY_KO = {disclosure.NO_RULE: "엔진이 대조하지 않음",
                       disclosure.NOT_FOUND_BY_ENGINE: "엔진이 그 종류를 계산했고 해당 변경을 찾지 못함"}
NOT_COMPUTED_WHY_BASIS_KO = {disclosure.NO_RULE: "엔진이 대조하지 않음 — 이유는 항목마다",
                             disclosure.NOT_FOUND_BY_ENGINE: "엔진이 그 종류를 계산했고 규칙에 해당하지 않음 — 근거는 "
                                                             "항목마다"}
"""DC2: the line's parenthesis when its entries carry a basis (policy.disclosure.not_computed_basis) — each entry then
says why in its own parentheses (BASIS_KO); "해당 변경을 찾지 못함" read as "nothing was removed" where a test moved."""
NOT_COMPUTED_LINES = (
    (disclosure.NO_RULE, "disclosure-not-computed", "신고됐지만 엔진 규칙 범주 밖인 예외"),
    (disclosure.NOT_FOUND_BY_ENGINE, "disclosure-not-found-by-engine", "신고됐지만 엔진 계산으로는 해당하지 않는 예외"))
"""DC1b: the `not_computed` entries by reason (policy.disclosure.not_computed_reason) → the Disclosure kind and the
words of its line; NOT_COMPUTED_LABEL_KO the counts' words. DC1's line is the no-rule one, byte for byte."""
NOT_COMPUTED_LABEL_KO = {disclosure.NO_RULE: "규칙 범주 밖 신고", disclosure.NOT_FOUND_BY_ENGINE: "엔진 계산상 해당 없는 신고"}
BASIS_KO = {
    "net-assertions": "이 파일에서 지운 단언 {removed}개 · 그중 다른 테스트 파일에 같은 줄로 더해진 것(이동) {moved}개 · 이 "
                      "파일에 더한 단언 {added}개 → 순감소 0",
    "new-file": "base 에 없던 새 파일 — 원래 있던 테스트가 없음",
    "deleted-file": "파일 삭제 — 「테스트 파일 삭제」로 셈",
    "not-deleted": "파일이 삭제되지 않음(변경: {change})",
    "no-skip-line": "추가된 줄에 skip·only 없음",
    "no-marker": "추가된 줄에 예외 표지 주석 없음",
    "no-loosening-line": "검증을 느슨하게 하는 줄 없음",
    "not-bugfix": "이슈가 버그 수정이 아님",
    "reproduced": "재현이 통과함",
    "under-soft-cap": "이번 회차 비용 ${spent} < 소프트 상한 ${soft}",
    "no-item": "엔진 계산에 그 종류의 항목 없음",
    "no-path-rule": "이 저장소 설정에 그 경로를 이 종류로 보는 규칙 없음",
    "test-file-exempt": "되돌리기 어려운 경로 규칙에 걸리지만 그 규칙이 가리키지 않는 테스트 파일이라 보지 않음"
                        "(test-files-not-irreversible)",
    "settings-unknown": "저장소 설정 없음",
    "no-owner": "다른 단계의 산출물이 아님",
    "owners-unknown": "단계별 소유를 모름",
    "not-test-file": "테스트 파일이 아님",
    "lines-unread": "변경 줄을 읽지 못함",
    "not-code": "문서·규칙 문서·이슈 specs 라 줄을 읽지 않음",
    "loosening-off": "allow-config-change 가 꺼져 계산하지 않음",
    "not-loosening-file": "느슨함을 보는 설정 파일이 아님",
    "not-orphaned": "엔진이 고아 골든인지 보았고 아님 — 아직 그 이름을 담은 파일이 있거나 base 에서 담던 파일이 이 Issue 가 "
                    "지우거나 고친 테스트만이 아님(delete-orphan-goldens)",
    "path-unknown": "경로를 판정하지 못함",
    "fact-unknown": "엔진이 그 사실(재현 여부·비용)을 모름",
}
"""DC2 (EV2 poc-service #274): the reader's words of a not_computed entry's basis (policy.disclosure.BASIS_RULES) —
the rule the engine computed and its numbers, or why it did not compare. An entry without one (a report written
before DC2) is shown as before."""
NOT_COMPUTED_RULE_KO = {disclosure.ASSERTION_DECREASE: (
    "단언 감소는 원래 테스트 파일마다 「지운 단언 − 다른 테스트 파일에 같은 줄로 더해진 단언(이동) > 그 파일에 더한 단언」"
    "일 때만 해당합니다. 옮긴 단언은 원래 파일에서 지워졌어도 줄어든 것으로 세지 않고, 새 파일은 줄어들 원래 단언이 "
    "없습니다.")}
"""DC2: the rule of a computed kind, said once in 「신고·대조」 when an entry of that kind is not-found-by-engine — the
line's numbers are read against it."""


def _basis_ko(entry):
    """DC2: the words of a not_computed entry's basis, '' without one (a report written before DC2)."""
    b = entry.get("basis") if isinstance(entry.get("basis"), dict) else None
    if not b or not b.get("rule"):
        return ""
    words = BASIS_KO.get(b["rule"])
    try:
        return words.format(**b) if words else str(b["rule"])
    except (KeyError, IndexError, ValueError):
        return str(b["rule"])


def _not_computed_entry(entry):
    """A not_computed entry in its line: "kind `path` (basis)" / "kind (이슈 단위 — basis)" — DC2's basis in the
    parentheses; without one, DC1b's words."""
    why = _basis_ko(entry)
    if entry.get("path"):
        return f"{entry['kind']} `{_one_line(entry['path'])}`" + (f" ({why})" if why else "")
    return f"{entry['kind']} (이슈 단위" + (f" — {why})" if why else ")")


def _item_rank(it):
    if it["status"] == disclosure.UNDECLARED:
        return DISCLOSURE_RANK["disclosure-undeclared"]
    return DISCLOSURE_RANK["disclosure-declared-high" if it["kind"] in disclosure.HIGH_KINDS else "disclosure-declared"]


ORPHANS_SHOWN = 20
"""1.5.0: the deleted goldens a golden-orphaned line names (every one, up to this many) — the PR keeps the list."""
ORPHAN_CHANGE_KO = {"deleted": "삭제", "modified": "수정", "unchanged": "그대로"}


def _orphan_evidence(rows):
    """1.5.0 (features.delete-orphan-goldens): the golden-orphaned line's evidence from the summary items' `orphan` —
    the names looked up and the base files that held them (the same file once). "" when no item carries it."""
    names, refs = [], {}
    for it in rows:
        o = it.get("orphan") if isinstance(it.get("orphan"), dict) else {}
        names += [n for n in o.get("names") or () if isinstance(n, str) and n not in names]
        for r in o.get("base_refs") or ():
            if isinstance(r, dict) and isinstance(r.get("path"), str):
                refs.setdefault(r["path"], r.get("change"))
    if not names and not refs:
        return ""
    shown = ", ".join(f"`{_one_line(p)}`({ORPHAN_CHANGE_KO.get(c, c)})" for p, c in list(refs.items())[:ORPHANS_SHOWN])
    return (" — 고아 판별: HEAD 의 어떤 추적 파일도 이름(" + ", ".join(f"`{_one_line(n)}`" for n in names[:ORPHANS_SHOWN])
            + ")을 담지 않음(엔진 작업 문서 docs/specs/ 제외), base 에서 담던 파일은 이 Issue 가 지우거나 고친 테스트뿐: "
            + shown + (f" 외 {len(refs) - ORPHANS_SHOWN}개" if len(refs) > ORPHANS_SHOWN else ""))


def _disclosure_items(summ, taken=frozenset()):
    """1.2.0 D4: the Disclosures of the disclosure summary (policy.disclosure.summary, status ok) — one per (status,
    kind): undeclared, declared of a high kind, other declared (with the role's reason), then the declared entries of
    a kind nothing computes, then the declared paths the change does not have. An item whose path is in `taken` (a
    line of OVERLAP_KEEP shows it) is left out, so is an exempt one (policy.disclosure.EXEMPT_KINDS — no line: no
    「리뷰어가 볼 것」 candidate, the 「신고·대조」 counts only). Each line names its paths (all in `paths`, the first
    DISCLOSURE_PATHS_SHOWN in the text). Pure."""
    groups = {}
    for it in summ.get("items") or ():
        if it["status"] == disclosure.EXEMPT:            # nothing to declare: the 「신고·대조」 counts only
            continue
        if not set(disclosure.item_paths(it)) & set(taken):
            groups.setdefault((it["status"], it["kind"]), []).append(it)
    why = {}
    for d in summ.get("declared") or ():
        why.setdefault(d["kind"], d.get("why") or "")
    order = {k: i for i, k in enumerate(disclosure.DECLARABLE)}
    out = []
    for status, kind in sorted(groups, key=lambda k: (_item_rank(groups[k][0]), k[0] != disclosure.UNDECLARED,
                                                      order.get(k[1], len(order)))):
        rows = groups[(status, kind)]
        shown = [it["path"] for it in rows if it["path"]]
        what = f"{DISCLOSURE_KIND_KO.get(kind, kind)} {len(rows)}건"
        cap = ORPHANS_SHOWN if kind == disclosure.GOLDEN_ORPHANED else DISCLOSURE_PATHS_SHOWN
        if shown:
            what += " — " + ", ".join(f"`{_one_line(p)}`" for p in shown[:cap])
            what += f" 외 {len(shown) - cap}개" if len(shown) > cap else ""
        if kind == disclosure.GOLDEN_ORPHANED:                       # 1.5.0: why the engine took them for orphans
            what += _orphan_evidence(rows)
        paths = tuple(p for it in rows for p in disclosure.item_paths(it))
        if status == disclosure.UNDECLARED:
            line = f"- 신고 없는 예외 (엔진이 변경에서 찾음): {what}"
            k = "disclosure-undeclared"
        else:
            reason = f" — 역할이 밝힌 이유: {_cut(_one_line(why[kind]), NOTE_MAX)}" if why.get(kind) else ""
            line = f"- 신고된 예외: {what}{reason}"
            k = "disclosure-declared-high" if kind in disclosure.HIGH_KINDS else "disclosure-declared"
        out.append(Disclosure(k, DISCLOSURE_RANK[k], line, "disclosure:items", True, paths))
    for d in summ.get("declared") or ():
        if d["kind"] not in disclosure.KINDS:            # nothing computes it (design-deviation, other): as declared
            out.append(Disclosure("disclosure-declared", DISCLOSURE_RANK["disclosure-declared"],
                                  f"- 신고된 예외: {DISCLOSURE_KIND_KO.get(d['kind'], d['kind'])} — "
                                  f"{_cut(_one_line(d.get('what') or ''), NOTE_MAX)} — 이유: "
                                  f"{_cut(_one_line(d.get('why') or ''), NOTE_MAX)}", "disclosure:declared"))
    nf = summ.get("not_found") or ()
    if nf:
        out.append(Disclosure("disclosure-not-found", DISCLOSURE_RANK["disclosure-not-found"],
                              f"- 신고했지만 변경에서 찾지 못한 예외 {len(nf)}건 (브랜치가 바꾼 파일에 그 경로가 없음) — "
                              + ", ".join(f"{r['kind']} `{_one_line(r['path'])}`" for r in nf[:DISCLOSURE_PATHS_SHOWN])
                              + (f" 외 {len(nf) - DISCLOSURE_PATHS_SHOWN}개" if len(nf) > DISCLOSURE_PATHS_SHOWN else ""),
                              "disclosure:not_found"))
    for reason, k, head in NOT_COMPUTED_LINES:               # DC1 / DC1b: declared, in the change, no item of the kind
        nc = [r for r in summ.get("not_computed") or () if disclosure.not_computed_reason(r) == reason]
        if nc:
            why = (NOT_COMPUTED_WHY_BASIS_KO if any(r.get("basis") for r in nc) else NOT_COMPUTED_WHY_KO)[reason]
            out.append(Disclosure(k, DISCLOSURE_RANK[k], f"- {head} {len(nc)}건 ({why}) — "
                                  + ", ".join(_not_computed_entry(r) for r in nc[:DISCLOSURE_PATHS_SHOWN])
                                  + (f" 외 {len(nc) - DISCLOSURE_PATHS_SHOWN}개" if len(nc) > DISCLOSURE_PATHS_SHOWN
                                     else ""), "disclosure:not_computed"))
    cx = summ.get("complexity")
    if cx and cx.get("status") == "ok" and cx.get("large"):          # 1.2.0 D5
        out.append(Disclosure("complexity-increase", DISCLOSURE_RANK["complexity-increase"],
                              f"- 복잡도가 크게 늘었습니다 (엔진 측정, {COMPLEXITY_BASIS_KO[cx['basis']]} 대비): "
                              + ", ".join(_complexity_metric(cx, m) for m in cx["over"])
                              + " — 더 단순하게 쓸 수 있는지 봐 주세요", "disclosure:complexity"))
    rc = (cx or {}).get("reach") if (cx or {}).get("status") == "ok" else None
    if rc and rc.get("status") == "ok":                                # 1.2.0 D5 extension
        for key, kind, text, ask in (
                ("test_only", "test-only-code", "테스트에서만 쓰는 새 제품 코드", "테스트를 위해서만 있는 코드인지 봐 주세요"),
                ("single", "single-use", "한 곳에서만 쓰는 새 함수·클래스", "따로 둘 이유가 있는지 봐 주세요")):
            rows, n = rc[key], rc[f"{key}_count"]
            if not rows:
                continue
            out.append(Disclosure(kind, DISCLOSURE_RANK[kind],
                                  f"- {text} {n}개 (엔진 근사): " + ", ".join(_reach_name(r) for r in rows[:REACH_NAMES_SHOWN])
                                  + (f" 외 {n - REACH_NAMES_SHOWN}개" if n > REACH_NAMES_SHOWN else "") + f" — {ask}",
                                  "disclosure:complexity", True, tuple(dict.fromkeys(r["path"] for r in rows))))
    cm = summ.get("comments")
    if cm and cm.get("status") == "ok":                                # 1.3.0 C1
        trace = [e for k in ("tracking_strong", "commented_out") for e in cm["shown"].get(k) or ()]
        n, m = _comment_count(cm, "tracking"), _comment_count(cm, "commented_out")
        if n + m:
            out.append(Disclosure("comment-trace", DISCLOSURE_RANK["comment-trace"],
                                  f"- 주석에 추적 정보 {n} · 주석 처리된 코드 {m} (엔진 근사): "
                                  + ", ".join(f"`{_one_line(e['path'])}:{e['line']}`"
                                              for e in trace[:DISCLOSURE_PATHS_SHOWN])
                                  + (f" 외 {len(trace) - DISCLOSURE_PATHS_SHOWN}개" if len(trace) > DISCLOSURE_PATHS_SHOWN
                                     else "") + " — 지워야 할 주석인지 봐 주세요",
                                  "disclosure:comments", True, tuple(dict.fromkeys(e["path"] for e in trace))))
    return out


def _comment_count(cm, key):
    """1.3.0 C1: production + test count of a comments row — `tracking` (strong) or `commented_out`."""
    return sum((cm[part]["tracking"]["strong"] if key == "tracking" else cm[part][key]) for part in ("prod", "test"))


def _comments_line(cm):
    """1.3.0 C1: the 「신고·대조」 line of the summary's comments row — the production numbers, the expected-0 counts of
    production and tests."""
    if cm.get("status") != "ok":
        return f"- 주석: 세지 못함 — {_one_line(cm.get('error') or '')}"
    p = cm["prod"]
    pct = f"{100 * p['ratio']:.1f}%" if p["ratio"] is not None else "—"
    return (f"- 주석 (엔진 근사): 제품 코드에 문서 {p['doc']}·구현 {p['impl']}줄 추가(추가한 코드·주석 줄의 {pct}) · 지운 주석 "
            f"{p['removed_doc'] + p['removed_impl']}줄 · 추적 정보 {_comment_count(cm, 'tracking')} · 주석 처리된 코드 "
            f"{_comment_count(cm, 'commented_out')}")


REACH_NAMES_SHOWN = 3
"""1.2.0 D5 extension: the names one reach line shows (the count says how many there are)."""


def _reach_name(r):
    return f"`{_one_line(r['name'])}` (`{_one_line(r['path'])}:{r['line']}`)"


def _reach_line(rc):
    """1.2.0 D5 extension: the 「신고·대조」 line of the complexity row's `reach`."""
    if rc.get("status") != "ok":
        return f"- 새 함수·클래스 쓰임: 찾지 못함 — {_one_line(rc.get('error') or '')}"
    langs = "·".join(REACH_LANGS_KO.get(x, x) for x in rc["langs"])
    return (f"- 새 함수·클래스 쓰임 (엔진 근사, {langs}): 찾아본 이름 {rc['names']}"
            + (" (앞의 것만 — 더 있음)" if rc["truncated"] else "")
            + f" · 한 곳에서만 {rc['single_count']} · 테스트에서만 {rc['test_only_count']}"
            + (f" · 프레임워크 표지·생성자 등 뺀 것 {rc['skipped']}" if rc["skipped"] else "")
            + (f" · 다른 언어 파일 {rc['unknown']}개는 판단하지 않음" if rc["unknown"] else ""))


REACH_LANGS_KO = {"dart": "Dart", "ts": "TS/JS", "python": "Python"}


COMPLEXITY_METRIC_KO = {"deep_per_100": ("깊은 줄", "/100줄"), "max_depth": ("최대 중첩", ""),
                        "function_len_max": ("가장 긴 새 함수", "줄"), "dup_lines": ("중복 줄", "")}
"""1.2.0 D5: the reader's words for complexity.METRICS (label, unit)."""
COMPLEXITY_BASIS_KO = {"baseline": "이 저장소 기준값", "absolute": "기준값이 없어 절대값"}


def _complexity_metric(cx, name):
    label, unit = COMPLEXITY_METRIC_KO.get(name, (name, ""))
    value = cx["metrics"].get(name)
    shown = "—" if value is None else f"{value:g}{unit}"
    return f"{label} {shown} (선 {cx['lines'][name]:g})"


def _complexity_line(cx):
    """1.2.0 D5: the 「신고·대조」 line of the summary's complexity row."""
    if cx.get("status") != "ok":
        return f"- 복잡도: 재지 못함 — {_one_line(cx.get('error') or '')}"
    verdict = (f"선을 넘은 지표 {len(cx['over'])}개 — "
               + ("크게 늘었음" if cx["large"] else "크게 늘지 않음") + f" ({cx['min_over']}개 이상이면 크게)")
    return (f"- 복잡도 (제품 코드 + {cx['prod_added']}줄, {COMPLEXITY_BASIS_KO[cx['basis']]}): "
            + " · ".join(_complexity_metric(cx, m) for m in cx["metrics"]) + f" — {verdict}")


def _merge_overlap(out, summ):
    """1.2.0 D4 — OVERLAP_KEEP / OVERLAP_DROP: the S6 list `out` with the disclosure summary's paths shown once →
    (out rewritten, the paths its kept lines took)."""
    ranks, named = {}, set()
    for it in summ.get("items") or ():
        for p in disclosure.item_paths(it):
            named.add(p)
            if it["status"] != disclosure.EXEMPT:      # an exempt item has no line: it raises no rank
                ranks[p] = min(ranks.get(p, _item_rank(it)), _item_rank(it))
    kept, taken = [], set()
    for d in out:
        hit = [p for p in d.paths if p in named]
        if hit and d.kind in OVERLAP_DROP:
            continue
        if hit and d.kind in OVERLAP_KEEP:
            taken.update(hit)
            d = d._replace(rank=min([d.rank] + [ranks[p] for p in hit if p in ranks]))
        kept.append(d)
    return kept, taken


def _disclosures(proc, state, facts_by_step, results_by_step, cfg, analysis, an, changed, verification, golden,
                 s3, s4, stage4, summ=None, findings=None, notes=None):
    """1.2.0 S6: every Disclosure of the PR in the order 「가정과 검토할 결정」 lists them (then, from stage 4, the
    「리뷰어가 볼 것」-only candidates). The one place a disclosure device writes its line; build renders the listed
    ones as the section, _review_top picks from all of them. 1.2.0 D4: `summ` (the disclosure summary, status ok) adds
    its lines right after the assumptions, the overlap merged (_merge_overlap). 1.2.0 L8: `findings` (stage 3+: the
    done-gate input's open findings O1…On) — each major line ends with the leader's disposition of its open finding,
    and an earlier attempt's open finding (superseded — the latest attempt does not report it) gets a line of its own
    after its step's; None keeps the lines byte for byte. 1.2.0 L10: with `summ` given (features.disclosure on) the
    leader decisions of large effect rank 2 (DISCLOSURE_RANK's text) — `notes` = build's leader["notes"]. Pure."""
    out = []

    def add(kind, line, source, listed=True, paths=()):
        out.append(Disclosure(kind, DISCLOSURE_RANK[kind], line, source, listed, tuple(paths)))

    if stage4 is not None:
        line = additive_schema_line(an)                        # 1.5.7 D2 P1b: the schema change first of all
        if line:
            add("additive-schema", line, "analysis")
    for a in an.get("assumptions") or []:
        add("assumption", f"- 가정: {_one_line(a)}", "analysis")
    lead = len(out)
    opened = [o for o in findings or () if isinstance(o, dict)]
    answers = _finding_answers(proc, results_by_step) if findings is not None else {}
    made = _finding_made((s3 or {}).get("followups"))

    def disposed(o):
        return " — " + finding_disposition_text(answers.get(o.get("id")), made.get(o.get("id"))) if o else ""

    def major(o):            # 1.2.0 L10: an open major the done gate accepted as it is is a large leader decision
        accepted = (summ is not None and o is not None
                    and (answers.get(o.get("id")) or {}).get("disposition") == codes.FindingDisposition.ACCEPT.value)
        return "major-accepted" if accepted else "major-finding"

    for st in proc.steps:
        res = _latest(results_by_step.get(st.id))
        for o in [o for o in opened if o.get("step") == st.id and o.get("superseded")]:
            where = (o.get("file") or "?") + (f":{o['line']}" if o.get("line") is not None else "")
            add(major(o), f"- {o.get('severity')} 지적 ({st.id} 시도 {o.get('attempt')} — 뒤 시도에서 다시 나오지 "
                                 f"않음): `{where}` — {_one_line(o.get('text', ''))}{disposed(o)}", f"results:{st.id}")
        for fd in (res or {}).get("findings") or []:
            if fd.get("severity") == codes.Severity.MAJOR.value:
                where = fd.get("file") or "?"
                if fd.get("line") is not None:
                    where += f":{fd['line']}"
                o = next((o for o in opened if o.get("step") == st.id and not o.get("superseded")
                          and o.get("file") == str(fd.get("file") or "") and o.get("line") == fd.get("line")
                          and _one_line(fd.get("text", "")).startswith(_one_line(o.get("text", ""))[:200])), None)
                add(major(o), f"- major 지적 ({st.id}): `{where}` — {_one_line(fd.get('text', ''))}"
                    + (disposed(o) if findings is not None else ""), f"results:{st.id}")
    for p in verification:
        add("verification-changed", f"- 바뀐 검증 경로: `{p}`", "facts:changed_files", paths=(p,))
    if stage4 is not None and an.get("risk") == codes.Risk.HIGH.value:
        # 1.1.6 (F1): from stage 4 the leader plans a high risk outside codes.HUMAN_RISK_KINDS — the PR names it
        kinds = acparse.machine_field(analysis, "risk_kinds") if isinstance(analysis, str) else an.get("risk_kinds")
        if not (kinds and set(kinds) == {codes.RiskKind.ADDITIVE_SCHEMA.value}):   # 1.5.7 D2 P1b: additive_schema_line
            add("risk-high", "- 위험 high: " + (", ".join(f"`{k}`" for k in kinds) if kinds else "종류 미기재")
                + " — 분석이 높은 위험으로 표시한 변경입니다. 이 부분을 검토해 주세요.", "analysis")
    grants = {g.get("path"): g for g in s4.get("test_change_grants") or () if isinstance(g, dict)}
    carried = s4.get("test_change_reused") if isinstance(s4.get("test_change_reused"), dict) else {}
    for p in s4.get("allowed_test_changes") or ():              # H21 (E9-2)
        here = "이 PR에서 바뀌었습니다" if p in changed else "이 PR에서 바뀌지 않았습니다"
        g = grants.get(p)
        if g is None:
            r = carried.get(p)
            # 1.5.8 A (features.test-change-reuse): the person's allowance of a rolled-back run, taken again
            again = (f" — 롤백 전 실행({_one_line(str(r.get('at') or '?'))})에서 사람이 준 허락을 엔진이 이어 썼습니다"
                     "(검사에 걸린 파일이 모두 그때 허락한 파일이고 base 의 파일 내용이 그때와 같음)") if r else ""
            add("test-change-human", f"- 사람이 허용한 기존 테스트 수정(내용만): `{_one_line(p)}` — {here}{again}",
                "stage4:allowed_test_changes", paths=(p,))
            continue
        # 1.1.3 (jli #274): the leader's allowance, with what the engine checked
        basis = ("이동 — 지운 단언이 모두 다른 테스트 파일에 있음(엔진이 커밋 게이트 규칙으로 확인)"
                 if g.get("basis") == codes.TestChangeBasis.MOVED.value
                 else f"Issue 요구 — 수용 기준 #{g.get('ac')} (엔진은 기준 번호만 확인, 뜻은 리더 판단)")
        add("test-change-leader", f"- 리더가 허용한 기존 테스트 단언 삭제: `{_one_line(p)}` — 근거: {basis}; 사유: "
                                  f"{_one_line(g.get('reason') or '')} — {here}", "stage4:test_change_grants",
            paths=(p,))
    for st in proc.steps:
        if st.kind != codes.StepKind.RUN.value:
            continue
        for f in _as_list(facts_by_step.get(st.id)):
            run = f.get("run") or {}
            rr = run.get("rerun")
            if rr and _red(run) and not _red(rr):
                if run.get("head_flaky") is True:        # 1.1.6 (F6): passed like an evidence run (K8-2)
                    add("flaky", f"- 불안정(flaky) 표시: `{st.id}` 시도 {f.get('attempt')} — 실패 뒤 같은 트리 재실행에서 "
                                 f"통과해 통과로 판정했습니다(K8-2와 같은 규칙). 첫 실행 로그 "
                                 f"`{_one_line(run.get('log_file') or '?')}` — 이 Issue가 바꾼 테스트의 실패라면 확인해 주세요",
                        f"facts:{st.id}")
                else:
                    add("flaky", f"- 불안정(flaky) 표시: `{st.id}` 시도 {f.get('attempt')} — 실패 뒤 같은 트리 재실행에서 "
                                 "통과했습니다. 판정은 실패 그대로입니다(I8)", f"facts:{st.id}")
            elif run.get("head_flaky") is True:          # VW4 O1
                first = run.get("head") or {}
                add("flaky", f"- 불안정(flaky) 표시: `{st.id}` 시도 {f.get('attempt')} — 판정 트리 `test`가 "
                             f"{_exit(first)}로 통과하지 못한 뒤 같은 트리 재실행에서 통과해 통과로 판정했습니다"
                             f"(K8-2와 같은 규칙). 첫 실행 로그 `{_one_line(first.get('log_file') or '?')}` — 그 실패가 "
                             "안전망 테스트 자신의 것이면 그 테스트가 흔들립니다", f"facts:{st.id}")
    for st in proc.steps:
        for f in _as_list(facts_by_step.get(st.id)):
            for d in ((f.get("session") or {}).get("permission_denials") or []):
                if d.get("tool_name") in DENIED_WRITE_TOOLS:
                    path = (d.get("tool_input") or {}).get("file_path") or (d.get("tool_input") or {}).get("path") or "?"
                    add("denied-write", f"- 거절된 쓰기 ({st.id} 시도 {f.get('attempt')}): {d['tool_name']} `{path}`",
                        f"facts:{st.id}")
    for g in golden:
        if g.get("row") == codes.GoldenRow.CONFIG.value:     # [P2] E33: a comparison-config change is a decision
            add("golden-config", f"- 비교 설정 변경 (C): `{_one_line(g.get('path') or '?')}` — 완화인지는 "
                                 "`test-change-review`가 봅니다", "facts:golden", paths=[g["path"]] if g.get("path") else ())
    if s3 is not None and isinstance(state.get("irreversible"), dict):
        for line, path in _irreversible_rows(state):            # stage 3 (E22–E24): the engine's detection
            add("irreversible-lowered" if line.startswith(LOWERED_PREFIX) else "irreversible", line,
                "state:irreversible", paths=[path] if path else ())
    else:
        exempt = _test_file_exempt(cfg)
        for rule in cfg.path_rules(codes.PathRuleKind.IRREVERSIBLE.value):
            hits = [p for p in changed if globs.match_any(rule["globs"], p) is not None and not exempt(rule, p)]
            level = rule.get("level") or codes.IrreversibleLevel.NOTIFY.value
            for p in hits:
                add("irreversible-path-rule", f"- 머지 뒤 되돌리기 어려운 변경 ({rule['category']}, {level}): `{p}`",
                    "config:path_rules", paths=(p,))
    if s3 is not None:
        for row in s3.get("followups") or ():
            if (isinstance(row, dict) and row.get("kind") == SECURITY_KIND and row.get("number")
                    and not row.get("dry_run") and not row.get("private_path")):
                add("security-followup", f"- 보안 후속 이슈 #{row['number']} — 내용은 이슈에서",     # E21 (private)
                    "stage3:followups")
    if stage4 is None:
        return _with_summary(out, lead, summ)
    # stage 4 (1.1.6): the 「리뷰어가 볼 것」 candidates whose own section is elsewhere
    for r in [x for x in state.get("deferred_rows") or () if isinstance(x, dict)]:
        add("deferred-row", f"- 리더가 미룬 요구 {r.get('row')}: {_one_line(r.get('text') or '')} — 후속 이슈로 분리",
            "state:deferred_rows", listed=False)
    for s in state.get("steps") or ():
        if s.get("status") == codes.StepStatus.SKIPPED.value and s.get("reason") == codes.LEADER_SKIP_REASON:
            add("leader-skip", f"- 리더가 건너뛴 단계: `{s.get('id')}` ({s.get('detail') or '이유 코드 없음'})",
                "state:steps", listed=False)
    back = {p.get("step") for p in (state.get("stage_select") or {}).get("put_back") or () if not p.get("behind")}
    for d in (state.get("stage_select") or {}).get("dropped") or ():          # 1.2.0 L6: the leader's plan.drop
        if d.get("by") == STAGE_SELECT_BY_LEADER and d.get("step") not in back:
            add("leader-skip", f"- 리더가 뺀 단계: `{d['step']}` — {_cut(_one_line(d.get('why') or '이유 없음'), NOTE_MAX)}",
                "state:stage_select", listed=False)
    if summ is not None:                                          # 1.2.0 L10
        for line in _large_decision_lines(state, notes):
            add("leader-large", line, "state:leader_calls", listed=False)
    for d in [x for x in state.get("dismissed") or () if isinstance(x, dict)]:
        add("dismissed", f"- 사람이 기각한 리뷰 지적: `{d.get('step')}` 시도 {d.get('attempt')} — "
                         f"{_one_line(d.get('reason') or '')}", "state:dismissed", listed=False)
    return _with_summary(out, lead, summ)


LARGE_KIND_KO = {"step-skipped": "단계 제외", "steps-declined": "요청 단계 거절(추가 상한)",
                 "past-limit": "상한 뒤 한 번 더", "split": "쪼개기", "soft-budget-continue": "소프트 예산을 넘어 계속",
                 "risk-accepted": "3등급 아닌 위험 수용", "major-accepted": "열린 major 수용"}
"""1.2.0 L10: the reader's words for each policy.judgment large kind."""


def _large_decision_lines(state, notes):
    """1.2.0 L10: one line per answered leader call of a large kind no other line names (judgment.large_shown_by)."""
    lines = []
    for c in state.get("leader_calls") or ():
        if not isinstance(c, dict) or c.get("answer") is None:
            continue
        kind = judgment.large(c.get("situation"), c.get("answer"))
        if kind is None or judgment.large_shown_by(kind) is not None:
            continue
        what = f"`{c['situation']}` → `{c['answer']}`" + (f" `{c['step']}`" if c.get("step") else "")
        note = _first_line((notes or {}).get(leader_note_key(c)))
        lines.append(f"- 리더 판단 ({LARGE_KIND_KO.get(kind, kind)}): {what} · 이유 `{c.get('reason') or '?'}`"
                     + (f" — {note}" if note else ""))
    return lines


def _with_summary(out, lead, summ):
    """1.2.0 D4: `out` as it is without an ok disclosure summary; with one, the overlap merged and the disclosure
    lines placed after the first `lead` lines (the assumptions)."""
    if not summ or summ.get("status") != "ok":
        return out
    out, taken = _merge_overlap(out, summ)
    return out[:lead] + _disclosure_items(summ, taken) + out[lead:]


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
          leader=None, public_repo=None, stage3=None, stage4=None, disclosure_summary=None, _part="body"):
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
                     state.leader_calls entry}. Both optional. 1.2.0 L8 (stage 3+): "open_findings" = the
                     call's `done_gate.open_findings` (O1…On) — each major line shows the leader's disposition.
    public_repo      False only when the repository is known private (D27); None / True = security
                     discoveries stay out of the stage-2 body.
    stage3           stage 3 only (V8, V16), optional dict — None keeps the stage-2 body byte for byte:
                     "is_private" (state.github.is_private), "dry_run" (repo-config followups_dry_run),
                     "followups" (state.followups once create-followups ran; None before — the PR is
                     made first). `public_repo` is not read: E21 keeps every security discovery out.
    stage4           stage 4 only (VB8), optional dict — None keeps the stage-3 body byte for byte; a dict (even {})
                     gives the stage-4 layout (summary · checklist · assumptions open, the rest folded):
                     "stack" = None or {"issue": D, "tracker": T or None, "draft": bool} (the stack block with
                     defaults.SPRINT_STACK_MARKER … END; 1.5.11 S, a person's `--base`: {"pr": P, "branch", "sync":
                     the Issue, "draft", "issue": D or None} — basepr.stack_of), "allowed_test_changes" = [path] (H21: "allowed by a
                     human"), 1.1.3 "test_change_grants" = [{path, basis, ac, reason}] of the paths the LEADER allowed
                     (testchange.leader_grants; optional — such a path is shown with its basis), 1.5.8 A
                     "test_change_reused" = {path: {records, at}} (testchange.reused; optional — a person's allowance
                     of a rolled-back run the engine took again, said on its line), "mutations" = the HEAD's mutation-record dict or None (VB9); 1.1.0 E4: "epic" = the
                     parent Issue of a child the epic supervisor started (state.epic), or None.
    disclosure_summary  1.2.0 D4, stage 3+ with features.disclosure on: policy.disclosure.summary of the branch's
                     report — None keeps the body (and the work log) byte for byte. Given: its lines join
                     「가정과 검토할 결정」 (_disclosures; the overlap merged) and so 「리뷰어가 볼 것」, and the
                     「신고·대조」 section (counts by kind) follows it — the work log's fold from stage 4.
                     1.2.0 R8b: stage4["methods"] = leader.method_rows (features.methods on) → the work log's
                     「방법」 fold after 「모델·effort」; absent (off) — the work log of before. 1.4.0 H1:
                     stage4["health"] = the done gate's health facts (features.health-facts) → 「코드 건강」 after it.
                     1.5.0 item 2: stage4["maintenance"] = {kind, supersedes} (a guild:maintenance Issue with the
                     engine's marker, M2b-D1: the switch on or off) → the maintenance head line and the Supersedes line on top of the body; absent: as before.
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

    # 2. assumptions and decisions to review — 1.2.0 S6: one list (_disclosures), rendered here and by _review_top
    verification = [p for p in changed if cfg.matches(codes.PathRuleKind.VERIFICATION.value, p)]
    golden = _golden_rows(proc, facts_by_step, state) if s3 is not None else []
    items = _disclosures(proc, state, facts_by_step, results_by_step, cfg, analysis, an, changed, verification,
                         golden, s3, s4, stage4, disclosure_summary,
                         leader.get("open_findings") if s3 is not None and has_gate else None, leader.get("notes"))
    review = [d.line for d in items if d.listed]
    add(P_REVIEW, _section("가정과 검토할 결정", review))
    if disclosure_summary is not None:           # 1.2.0 D4: the comparison by counts (B2)
        add(P_DISCLOSURE, _section(DISCLOSURE_TITLE, _disclosure_section(disclosure_summary)))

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
        outside, binary = outside_check_lines(state), binary_lines(state)
        if outside or binary:
            body = (["저장소 설정(`outside_checks`)에 사람이 등록한 확인입니다. 샌드박스에서 돌릴 수 없어 엔진은 증거 없이 "
                     "멈추지 않고 여기에 남겼습니다. 명령을 돌려 확인해 주세요.", ""] + outside) if outside else []
            if binary:                                     # 1.4.3: the binary files no review opened
                body += ([""] if outside else []) + [
                    "리뷰 역할이 열지 못한 변경 파일입니다(이미지·폰트 등 바이너리). 엔진은 이것 때문에 멈추지 않았습니다.",
                    ""] + binary
            add(P_OUTSIDE, _section("엔진 밖에서 사람이 확인할 것", body))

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
    verdict = _verdict_lines(proc, results_by_step, an, approved=leader.get("human_approval"))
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
                                is_private=s3.get("is_private"), deferred=len(state.get("deferred_rows") or []),
                                splits=len(state.get("limit_splits") or []),
                                findings=sum(1 for x in _finding_answers(proc, results_by_step).values()
                                             if x.get("disposition") == codes.FindingDisposition.FOLLOWUP.value
                                             and isinstance(leader.get("open_findings"), list)))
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
        if disclosure_summary is not None:
            labels[P_DISCLOSURE] = _disclosure_label(disclosure_summary)
        if _part == "log":
            return "\n".join(_work_log_layout(parts, labels, _history_lines(proc, state, facts_by_step),
                                              _model_lines(proc, facts_by_step),
                                              _method_lines(s4.get("methods")),
                                              _health_lines(s4.get("health")))) + "\n"
        out += _maintenance_lines(s4.get("maintenance"))                                 # 1.5.0 item 2
        out += _stage4_body(parts, _summary_lines(res, an, changed, verification, proc, state, facts_by_step),
                            _review_top(items), _ac_line(res, an))
    return "\n".join(out) + "\n"


# --- stage 4: the PR body a reviewer reads top down (R2 6단계) ------------------------------------------------

P_AC, P_DEFERRED, P_MAP, P_REVIEW, P_SCOPE, P_LOCAL, P_CHECKLIST = (
    "ac", "deferred", "map", "review", "scope", "local", "checklist")
P_FOUND, P_INCLUDED, P_VERDICTS, P_DECISIONS, P_FOLLOWUPS, P_DISMISSED = (
    "found", "included", "verdicts", "decisions", "followups", "dismissed")
P_GOLDEN, P_MUTATIONS, P_REPRO, P_CANDIDATE, P_WARNINGS = ("golden", "mutations", "repro", "candidate", "warnings")
P_DISCLOSURE = "disclosure"                              # 1.2.0 D4: 「신고·대조」 (features.disclosure on)
DISCLOSURE_TITLE = "신고·대조"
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
STAGE4_FOLDS = (P_AC, P_VERDICTS, P_MAP, P_SCOPE, P_DISCLOSURE, P_REPRO, P_MUTATIONS, P_GOLDEN, P_LOCAL,
                P_DECISIONS, P_DISMISSED, P_CANDIDATE, P_WARNINGS)
"""Each one `<details>`, in this order. A part in neither list is folded at the end (never dropped)."""
FOLD_TITLES = {P_AC: "인수 기준 (AC)", P_VERDICTS: "인수 기준 판정 (리더)", P_MAP: "이슈 요구 ↔ AC 대응표",
               P_SCOPE: "검증 범위", P_REPRO: "재현 증거 (버그)", P_MUTATIONS: "뮤테이션 실행", P_GOLDEN: "시각 변경",
               P_LOCAL: "로컬에서 확인하지 않은 항목", P_DECISIONS: "리더 결정",
               P_DISMISSED: "사람이 기각한 지적", P_CANDIDATE: "새 템플릿 후보", P_WARNINGS: "엔진 기록",
               P_DISCLOSURE: DISCLOSURE_TITLE}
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


def _disclosure_label(summ):
    c = summ.get("counts")
    if summ.get("status") != "ok" or not c:
        return "대조 결과 없음"
    return (f"신고됨 {c['declared']} · 미신고 {c['undeclared']} · 신고했지만 없음 {c['not_found']}"
            + (f" · 신고 불필요 {c['exempt']}" if c.get("exempt") else "")
            + "".join(f" · {NOT_COMPUTED_LABEL_KO[r]} {n}" for r, n in _not_computed_counts(summ).items()))


def _not_computed_counts(summ):
    """DC1b: {reason: count} of the summary's not_computed (none: {}) — its counts.not_computed is their sum."""
    return disclosure.not_computed_counts(summ.get("not_computed") or ())


def _disclosure_section(summ):
    """1.2.0 D4: 「신고·대조」 — the comparison of the developer's declared exceptions with the branch's change, by
    counts (1.2.0 방향 B2: 범위를 건수로): the totals, one row per kind; the items themselves are lines of
    「가정과 검토할 결정」."""
    who = f"`{summ.get('step')}`" + (f" 시도 {summ['attempt']}" if summ.get("attempt") else "")
    if summ.get("status") != "ok":
        why = {"missing": "보고 없음", "unreadable": "보고를 읽지 못함", "failed": "엔진이 계산하지 못함"}
        return [f"- 대조 결과 없음 — {why.get(summ.get('status'), summ.get('status'))} ({who})"
                + (f": {_one_line(summ['error'])}" if summ.get("error") else "")]
    c = summ["counts"]
    lines = [f"엔진이 브랜치 변경(merge-base..`{summ['head'][:12]}`, {who}의 보고)에서 찾은 신고 대상과 역할이 신고한 "
             "예외를 맞춰 본 건수입니다. 항목은 「가정과 검토할 결정」에 있습니다.", "",
             f"- 신고됨 {c['declared']} · 미신고 {c['undeclared']} · 신고했지만 변경에 없음 {c['not_found']} "
             + (f"· 신고 불필요 {c['exempt']} " if c.get("exempt") else "")
             + "".join(f"· {NOT_COMPUTED_LABEL_KO[r]} {n} " for r, n in _not_computed_counts(summ).items())
             + f"(항목 {c['items']}, 바뀐 파일 {summ['files']})"]
    if summ.get("kinds"):
        lines += ["", "| 종류 | 항목 | 신고됨 | 미신고 |", "|---|---|---|---|"]
        lines += [f"| {DISCLOSURE_KIND_KO.get(k['kind'], k['kind'])} (`{k['kind']}`) | {k['items']} | {k['declared']} | "
                  f"{k['undeclared']} |" for k in summ["kinds"]]
    if c.get("exempt"):
        lines.append("- 신고 불필요: 기존 테스트 파일에 줄을 더하기만 한 변경(지운 줄 0 — 단언도 줄지 않음)은 검증을 "
                     "약하게 하지 않아 건수만 셉니다.")
    nc = _not_computed_counts(summ)
    if nc.get(disclosure.NO_RULE):                                     # DC1
        lines.append("- 규칙 범주 밖 신고: 역할이 신고했고 변경에도 있지만, 이 저장소 설정에 그 종류를 계산할 규칙이 없는 "
                     "경로(또는 엔진이 계산하지 않은 이슈 단위 종류)입니다. 엔진은 대조하지 않았고 신고는 그대로 둡니다.")
    found = [e for e in summ.get("not_computed") or ()
             if disclosure.not_computed_reason(e) == disclosure.NOT_FOUND_BY_ENGINE]
    if found and any(e.get("basis") for e in found):                   # DC2: each entry says what the engine saw
        lines.append("- 엔진 계산상 해당 없는 신고: 역할이 신고했고 변경에도 있지만, 엔진이 그 경로(또는 이슈)에서 그 "
                     "종류를 계산해 규칙에 해당하는 변경을 찾지 못했습니다. 엔진이 센 수와 근거는 「가정과 검토할 결정」의 "
                     "항목마다 괄호에 있습니다. 신고는 그대로 둡니다.")
        for kind in dict.fromkeys(e["kind"] for e in found):
            if kind in NOT_COMPUTED_RULE_KO:
                lines.append(f"  - {NOT_COMPUTED_RULE_KO[kind]}")
    elif found:                                                        # DC1b
        lines.append("- 엔진 계산상 해당 없는 신고: 역할이 신고했고 변경에도 있지만, 엔진이 그 경로(또는 이슈)에서 그 "
                     "종류를 계산해 해당하는 변경을 찾지 못했습니다(예: 단언 수를 셌고 줄지 않음). 신고는 그대로 둡니다.")
    other = {}
    for d in summ.get("declared") or ():
        if d["kind"] not in disclosure.KINDS:
            other[d["kind"]] = other.get(d["kind"], 0) + 1
    if other:
        lines += ["", "- 엔진이 계산하지 않는 종류의 신고: "
                  + ", ".join(f"{DISCLOSURE_KIND_KO.get(k, k)} {n}" for k, n in sorted(other.items()))]
    if summ.get("unknown"):
        lines.append("- 판단하지 못한 것: " + ", ".join(f"`{_one_line(u)}`" for u in summ["unknown"]))
    if summ.get("complexity"):                                         # 1.2.0 D5
        lines.append(_complexity_line(summ["complexity"]))
        if summ["complexity"].get("reach"):                            # 1.2.0 D5 extension
            lines.append(_reach_line(summ["complexity"]["reach"]))
    if summ.get("comments"):                                           # 1.3.0 C1
        lines.append(_comments_line(summ["comments"]))
    if summ.get("truncated"):
        lines.append(f"- 항목이 많아 앞의 {disclosure.SUMMARY_ITEMS_MAX}개만 줄로 보였습니다(건수는 전부).")
    return lines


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


def additive_schema_line(an):
    """1.5.7 D2 P1b: the 「리뷰어가 볼 것」 line of a schema change that only adds (the analysis's risk_kinds names
    additive-schema, its `## Schema change` section — acparse) — listed before everything else (rank 0, first in the
    list), so a reviewer reads it first. None when the analysis names no such change."""
    if codes.RiskKind.ADDITIVE_SCHEMA.value not in (an.get("risk_kinds") or ()):
        return None
    sc = an.get("schema_change") or {}

    def ticks(xs):
        return ", ".join(f"`{_one_line(x)}`" for x in xs) or "미기재"
    return (f"- 스키마 변경(추가만, `additive-schema`): {'; '.join(_one_line(a) for a in sc.get('adds') or ()) or '미기재'}"
            f" — 마이그레이션 {ticks(sc.get('migrations') or ())}, 마이그레이션 테스트 {ticks(sc.get('tests') or ())}. "
            "분석은 기존 테이블·컬럼·행을 바꾸지 않는다고 밝혔습니다 — features.additive-schema 가 켜져 있으면 엔진이 구현 "
            "diff 에서 삭제·이름 변경·기존 정의 수정·행 재작성을 찾아 사람에게 묻습니다(되돌리기 어려운 변경 줄). "
            "이 변경을 먼저 검토해 주세요.")


def _review_top(items):
    """1.1.6: at most REVIEW_TOP_MAX items of 「리뷰어가 볼 것」 by importance, then one line naming how many more are in
    the work log. Never empty: says so when nothing needs a look. 1.2.0 S6: picks from the Disclosure list
    (_disclosures) by its `rank` — the assumptions are one item; ties keep 1.1.6's order: a listed line by its place
    in 「가정과 검토할 결정」 (assumptions counted), a stage-4-only candidate after them numbered from the count of the
    listed lines that are not assumptions (so an equal-rank candidate may come before a later listed line)."""
    ranked, assumptions = [], []
    for i, d in enumerate([d for d in items if d.listed]):
        if d.kind == "assumption":
            assumptions.append(d.line[len("- 가정: "):])
            continue
        ranked.append((d.rank, i, d.line))
    n = len(ranked)
    for d in items:
        if not d.listed:
            ranked.append((d.rank, n, d.line))
            n += 1
    if assumptions:
        more = f" 외 {len(assumptions) - 1}개" if len(assumptions) > 1 else ""
        ranked.append((DISCLOSURE_RANK["assumption"], n,
                       f"- 분석의 가정 {len(assumptions)}개 — 틀리면 알려 주세요: {assumptions[0]}{more}"))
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


def _maintenance_lines(m):
    """1.5.0 item 2 (a guild:maintenance Issue with the engine's marker — driver gives stage4["maintenance"] = {kind,
    supersedes}; M2b-D1: not behind features.maintenance): the head line of a dependency / security pull request and the Dependabot pull requests it supersedes
    (Dependabot closes its own once the default branch has the version — the engine writes nothing on them, MT-8).
    1.5.0 (user decision 12-12): `dependabot_hint` — the line on how a person turns Dependabot on, given when the
    collector's last scan found no Dependabot configuration or could not read its alerts (the driver's text,
    maintenance.DEPENDABOT_HINT_KO) → that line.
    None / absent: nothing (every other pull request's body as before)."""
    if not m:
        return []
    what = "보안 경고 수정" if m.get("kind") == codes.MaintKind.SECURITY.value else "의존성 갱신"
    lines = [f"**유지보수 PR — {what}** (guild:maintenance, features.maintenance): manifest·lockfile 변경과 그에 "
             "따른 `human-executed` 경로 알림은 예상된 것입니다 — 설치·배포는 사람이 실행합니다."]
    sup = [n for n in m.get("supersedes") or () if isinstance(n, int) and not isinstance(n, bool)]
    if sup:
        lines.append("Supersedes: Dependabot " + ", ".join(f"#{n}" for n in sup)
                     + " — 이 PR 이 머지되면 Dependabot 이 같은 버전을 보고 자기 PR 을 스스로 닫습니다.")
    if isinstance(m.get("dependabot_hint"), str) and m["dependabot_hint"].strip():      # 1.5.0 (12-12)
        lines.append(_one_line(m["dependabot_hint"]))
    return lines + [""]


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


def leader_count_text(state):
    """1.5.0 M2b (word_app #2320: 「리더 호출 0」 under three gate calls, $2.14): the work log's leader count — every
    leader call of state.leader_calls (the plan / done gates' checks and the needs_leader calls), and when they differ
    the counted ones (totals.leader_calls: the situations of codes.LEADER_CALL_COUNTED, the `leader-calls` cap's
    counter — a gate is never counted)."""
    calls = sum(1 for c in state.get("leader_calls") or () if isinstance(c, dict))
    counted = (state.get("totals") or {}).get("leader_calls", 0)
    counted = counted if isinstance(counted, int) and not isinstance(counted, bool) else 0
    calls = max(calls, counted)                     # a record of before the list: its counter
    return f"리더 호출 {calls}" + (f" (상한에 셈 {counted})" if counted != calls else "")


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
    rows += ["", f"- 합계: 시도 {t.get('attempts', 0)} · {leader_count_text(state)}"
             + (f" · 비용 ${float(cost):.2f}" if isinstance(cost, (int, float)) and not isinstance(cost, bool) else "")
             + (f" · PR 리뷰 회차 {(state.get('pr_review') or {}).get('rounds')}"
                if (state.get("pr_review") or {}).get("rounds") else "")]
    return rows + _stage_select_lines(state.get("stage_select")) + _override_lines(state.get("overrides"))


STAGE_SELECT_BY_LEADER = "plan-drop"
"""1.2.0 L6: state.stage_select.dropped[].by of the plan-gate leader's `plan.drop` (policy.stages.BY_LEADER)."""


def _stage_select_lines(sel):
    """1.2.0 L6 (features.stage-select): 「단계 이력」's lines on the steps the plan left out — who (the engine's rule
    or the leader's plan.drop) and why — and the ones the developer's change put back. No state.stage_select (off,
    or nothing left out): none — the work log of before."""
    if not isinstance(sel, dict) or not sel.get("dropped"):
        return []
    out = ["", f"단계 선택 (`{sel.get('template')}` 템플릿, 분석과 변경으로 엔진이 고름):", ""]
    for d in sel["dropped"]:
        who = ("리더 `plan.drop`" if d.get("by") == STAGE_SELECT_BY_LEADER
               else "엔진 규칙 " + ", ".join(f"`{r}`" for r in d.get("rules") or ()) if d.get("rules") else "엔진")
        out.append(f"- `{d['step']}` 뺌 — {who}" + (f": {_cut(_one_line(d['why']), NOTE_MAX)}" if d.get("why") else ""))
    for p in sel.get("put_back") or ():
        out.append(f"- `{p['step']}` " + ("되돌릴 수 없음 (이미 지난 자리)" if p.get("behind") else "다시 넣음")
                   + f" — `{p.get('after')}` 시도 {p.get('attempt')} 의 변경: "
                   + ", ".join(f"`{r}`" for r in p.get("rules") or ()))
    return out


OVERRIDES_TITLE = "계약서 덮어쓰기"


def _override_lines(rec):
    """1.4.0 P9 (features.repo-contracts): 「단계 이력」's line on the repository contract overrides the Issue ran with —
    the applied ids (how many stale: the plugin's contract changed since) and the skipped ones with why. No
    state.overrides (off) or no overrides file: none — the work log of before."""
    if not isinstance(rec, dict) or not rec.get("manifest_blob"):
        return []
    applied, stale = list(rec.get("applied") or ()), list(rec.get("stale") or ())
    line = (f"- {OVERRIDES_TITLE} (`.claude/guild/contracts/overrides.json` {str(rec['manifest_blob'])[:12]}): 적용 "
            + (", ".join(f"`{i}`" for i in applied) if applied else "없음")
            + (f" (그중 플러그인 계약이 바뀐 뒤 stale {len(stale)})" if stale else ""))
    skipped = [x for x in rec.get("skipped") or () if isinstance(x, dict)]
    if skipped:
        line += " · 건너뜀 " + ", ".join(f"`{x.get('id')}` ({x.get('reason')})" for x in skipped)
    return ["", line]


MODEL_LAYER_WHY = {codes.ModelLayer.PLUGIN_DEFAULT.value: "기본",
                   codes.ModelLayer.PLAN.value: "plan-gate 의 `plan.models`",
                   codes.ModelLayer.LEADER.value: "rerun 답의 `session`"}
"""1.2.0 M8 (B7): where a session's base model / effort came from (facts.session.escalation.base.layer)."""
MODEL_TITLE = "모델·effort"


def _model_why(esc):
    """1.2.0 M8: (raise cell, reason cell, not default?) of one session's escalation (None: a session with no
    ladder — the leader, or stage ≤ 2 — is the plugin default)."""
    if not isinstance(esc, dict):
        return "—", "기본", False
    base = esc.get("base") if isinstance(esc.get("base"), dict) else {}
    layer = base.get("layer") or codes.ModelLayer.PLUGIN_DEFAULT.value
    why = [MODEL_LAYER_WHY.get(layer, f"`{layer}`")]
    if layer != codes.ModelLayer.PLUGIN_DEFAULT.value:
        why[0] += f" · 이유 `{_cell(base['reason'])}`" if base.get("reason") else " · 이유 기록 없음 (이전 엔진)"
    raised = esc.get("raised") if isinstance(esc.get("raised"), dict) else {}
    moves = [f"{part} {v[0]}→{v[1]}" for part in ("effort", "model")
             for v in [raised.get(part)] if isinstance(v, list) and len(v) == 2]
    capped = bool(esc.get("capped"))
    n = esc.get("returns") if isinstance(esc.get("returns"), int) else 0
    tops = [f"{part} 상한" for part, at in (("effort", defaults.RAISE_EFFORT_AT), ("model", defaults.RAISE_MODEL_AT))
            if capped and n >= at and not raised.get(part)] or (["상한"] if capped else [])
    if moves or capped:
        why.append(f"되돌아옴 {esc.get('returns')}회 — 재시도 상향" + (" (더 올릴 단이 없음)" if capped else ""))
    cell = " · ".join(moves + tops) or "없음"
    return cell, " · ".join(why), layer != codes.ModelLayer.PLUGIN_DEFAULT.value or bool(moves) or capped


def _model_lines(proc, facts_by_step):
    """1.2.0 M8 (B7, human decision 12-01 "단계별 [모델·effort] 이유를 작업 일지에"): 「모델·effort」 of the work log —
    one row per session attempt (role and leader steps, in procedure order, oldest attempt first): the model and
    effort the session ran with (facts.session), the raise and why (facts.session.escalation: the base's layer and
    the override's reason, the returns that raised it). ([], "") with no session. The PR body never has it."""
    rows, odd = [], 0
    for st in proc.steps:
        for f in _as_list(facts_by_step.get(st.id)):
            sess = (f or {}).get("session")
            if not isinstance(sess, dict):
                continue
            cell, why, other = _model_why(sess.get("escalation"))
            odd += other
            rows.append(f"| `{st.id}` | {(f or {}).get('attempt') or '?'} | {_cell(sess.get('model') or '—')} | "
                        f"{_cell(sess.get('effort') or '—')} | {cell} | {why} |")
    if not rows:
        return [], ""
    head = [f"**{MODEL_TITLE}**", "",
            "엔진이 기록한 사실(facts)로 만든 표입니다. 상향은 되돌아옴 횟수 규칙(effort "
            f"{defaults.RAISE_EFFORT_AT}회·model {defaults.RAISE_MODEL_AT}회부터 한 단)이고, 「—」은 올리지 않는 세션(리더 등)입니다.",
            "",
            "| 단계 | 시도 | 모델 | effort | 상향 | 이유 |", "|---|---|---|---|---|---|"]
    return head + rows, f"세션 {len(rows)}개 · 기본 아님 {odd}개"


METHODS_TITLE = "방법"
METHOD_STATUS = {"default": "기본", "picked": "고름", "not-offered": "후보 아님 → 기본",
                 "kind-not-applying": "이 이슈에 없는 종류의 일 → 쓰지 않음"}
"""DC2: kind-not-applying says why nothing is used (leader.method_rows: the analysis picked a method for a kind of
work policy.methods says this Issue does not have) — "해당 없음" alone gave the conclusion only."""


def _method_lines(rows):
    """1.2.0 R8b (features.methods): 「방법」 of the work log — one row per kind of work (leader.method_rows of the
    committed analysis, stage4["methods"]): the method used, the default, what the analysis picked and why. ([], "")
    without rows (off). The PR body never has it."""
    if not rows:
        return [], ""
    out = [f"**{METHODS_TITLE}**", "",
           "엔진이 저장소 사실로 좁힌 후보에서 analysis.md 의 `## Methods` 가 고르고 plan-gate 리더가 확인한 방법입니다"
           "(features.methods). 기본이 아닌 방법은 그 절차가 뒤 단계에 주어졌습니다.", "",
           "| 종류 | 쓴 방법 | 기본 | 고른 것 | 이유 |", "|---|---|---|---|---|"]
    for r in rows:
        used = f"`{r['used']}`" if r.get("used") else "—"
        picked = f"`{r['picked']}` ({METHOD_STATUS.get(r.get('status'), r.get('status'))})" if r.get("picked") \
            else METHOD_STATUS["default"]
        out.append(f"| {_cell(r.get('kind') or '?')} | {used} | {_cell(r.get('default') or '—')} | {picked} | "
                   f"{_cell(_one_line(r.get('why') or '—'))} |")
    other = sum(1 for r in rows if r.get("used") and r.get("used") != r.get("default"))
    return out, f"{len(rows)}종 · 기본 아님 {other}개"


HEALTH_TITLE = "코드 건강"
HEALTH_KIND = {"function-grew": "함수가 길어짐", "nesting-up": "중첩이 깊어짐", "new-untested": "새 제품 파일 — 테스트 연결 없음"}


def _health_lines(rec):
    """1.4.0 H1 (features.health-facts, decision H-4): 「코드 건강」 of the work log — the done gate's health facts
    (driver's health-done.json: the changed production files against the base snapshot). ([], "") without it (off).
    The PR body never has it (the disclosure ranking is unchanged)."""
    if not isinstance(rec, dict) or not isinstance(rec.get("items"), list):
        return [], ""
    out = [f"**{HEALTH_TITLE}**", "",
           f"엔진이 기준 커밋 `{str(rec.get('base'))[:12]}` 의 건강 스냅숏과 HEAD `{str(rec.get('head'))[:12]}` 를 비교한 "
           f"사실입니다(features.health-facts). 바뀐 제품 파일 {rec.get('changed_prod', 0)}개 — 판정이 아니며 아무것도 막지 "
           "않습니다.", ""]
    rows = [r for r in rec["items"] if isinstance(r, dict)]
    cycles = [c for c in rec.get("new_cycles") or () if isinstance(c, list)]
    if rows:
        out += ["| 파일 | 무엇 | 전 → 후 |", "|---|---|---|"]
        for r in rows:
            moved = f"{r['from']} → {r['to']}" if "from" in r and "to" in r else "—"
            out.append(f"| `{_cell(r.get('path') or '?')}` | {HEALTH_KIND.get(r.get('kind'), r.get('kind'))} | {moved} |")
    for c in cycles:
        out.append(f"- 새 import 순환: {' ↔ '.join(f'`{_cell(p)}`' for p in c)}")
    if not rows and not cycles:
        out.append("나빠진 것 없음.")
    return out, f"{len(rows) + len(cycles)}건"


def _work_log_layout(parts, labels, history, models=((), ""), methods=((), ""), health=((), "")):
    """1.1.6: the work log — the full review list and deferred requirements open, then every other part folded (the
    order of STAGE4_FOLDS; a part not named there at the end), the step history and the warnings last. 1.2.0 M8:
    「모델·effort」 (`models` = _model_lines) folded right after the step history, when there is a session."""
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
    if models[0]:
        out += _fold(MODEL_TITLE, models[1], list(models[0]))
    if methods[0]:                                       # 1.2.0 R8b: features.methods on
        out += _fold(METHODS_TITLE, methods[1], list(methods[0]))
    if health[0]:                                        # 1.4.0 H1: features.health-facts on
        out += _fold(HEALTH_TITLE, health[1], list(health[0]))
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
