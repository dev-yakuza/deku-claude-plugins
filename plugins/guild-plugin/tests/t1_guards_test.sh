#!/usr/bin/env bash
# Readiness T1 (first promotion — entry guards): the command documents say what the engine guards do.
# Fixed-string checks over the prompts, like prompt_structure_test.sh (design/guild/24-redesign/readiness/promote/t1-guards.md).
#   P3  epics are refused by dev/resume — the documents send the human to the children
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
GLD="${1:-$HERE/../skills/gld}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  PASS  %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL  %s\n' "$1"; }
has()   { if grep -qF -- "$3" "$2"; then ok "$1"; else bad "$1 — missing in ${2#"$GLD"/}: $3"; fi; }
lacks() { if grep -qF -- "$3" "$2"; then bad "$1 — still in ${2#"$GLD"/}: $3"; else ok "$1"; fi; }

C="$GLD/commands"

echo "== P3 epic guard"
has   "plan: 에픽 생성 뒤 안내 — 스위치 켬은 부모 dev, 꺼짐은 자식을 하나씩" "$C/plan.md" '꺼져 있으면 자식을 의존성 순서대로 하나씩 `/gld dev <자식>` 으로 개발하세요'
has   "plan: roster 안내 — 꺼짐이면 부모를 거부" "$C/plan.md" 'off, develop the children one by one (`/gld dev <child>`) — `/gld dev $1` refuses the parent (`unsupported-epic`)'
lacks "plan: 'dev 가 자식을 돌린다' 문구 없음" "$C/plan.md" 'This routes `/gld dev $1` into child orchestration'
lacks "plan: Phase 2b 오케스트레이션 안내 없음" "$C/plan.md" '자식들을 의존성 순서로 오케스트레이션합니다'
has   "design: 분할 반환 — 꺼짐이면 자식 개별 안내" "$C/design.md" 'Off: `/gld dev` and `/gld resume` refuse the parent (`unsupported-epic`)'
lacks "design: 'dev 가 자식을 돌린다' 문구 없음" "$C/design.md" 'This routes `/gld dev` into child orchestration'
for f in analyze.md design.md test.md qa.md atoms/_execute_spine.md; do
  has   "$f: 분할 부모 FAIL — 스위치 꺼짐이면 자식을 개별로" "$C/$f" 'otherwise develop them one by one (`/gld dev <child>`).'
  lacks "$f: 분할 부모 FAIL 이 dev 로 보내지 않는다" "$C/$f" '`) to drive the children'
done
has   "engine/dev: exit 4 의 unsupported-epic 안내" "$C/engine/dev.md" '이 저장소는 에픽 기능이 꺼져 있음(`features.epics`) — 자식을 하나씩 `/gld dev <자식>`'
has   "engine/dev: 에픽 절 (1.1.0)" "$C/engine/dev.md" '## 4. An epic (1.1.0 — `features.epics` on)'
has   "engine/dev: 자식 notice 줄을 전한다" "$C/engine/dev.md" 'A `- notice:` line (stage 4: the Issue is a child of an'

echo "== P2 open closing pull request · R4-12 own stage labels without records"
has   "engine/dev: exit 4 의 open-closing-pr 안내" "$C/engine/dev.md" '`open-closing-pr`: an open pull request on any branch already closes the Issue'
has   "engine/dev: exit 4 의 done-unconfirmed 안내" "$C/engine/dev.md" '`done-unconfirmed`: the Issue carries `guild:done`, is open, and no open pull request closes it'
has   "engine/dev: 기록 없는 단계 라벨은 analyze 부터" "$C/engine/dev.md" 'records here are taken off and the work starts from analyze'

echo "== P5 stage commands refuse an engine Issue"
PF="$C/atoms/_preflight.md"
has   "_preflight: Section 0 엔진 가드" "$PF" '## Section 0 — Engine guard (every stage command, FIRST — before any tier item)'
has   "_preflight: 엔진 질의는 owned" "$PF" 'python3 -I <<SKILL_DIR>>/engine/engine.py owned --repo <owner>/<repo> --issue <N>'
has   "_preflight: 세 표시 — 기록·원격 gld/N·요약 댓글" "$PF" 'engine records on this machine (`engine.py status --json`'
has   "_preflight: 요약 댓글 표식" "$PF" '(`<!-- guild:summary -->`) on the Issue.'
has   "_preflight: 거부 문구는 resume 안내" "$PF" 'REFUSED: #<N> is run by the engine (<the marks the line names>) — continue it with /gld resume <N> (state: /gld status <N>).'
has   "_preflight: 판정 못 하면 통과 아님" "$PF" 'guard could not judge, so it never passes.'
has   "_preflight: 무인도 같은 거부" "$PF" '**Unattended** (`GLD_UNATTENDED=1`): the same — the stage returns `FAIL: engine Issue` and touches nothing.'
for f in analyze.md design.md test.md qa.md atoms/_execute_spine.md; do
  has "$f: Step 0 이 엔진 가드를 먼저 돈다" "$C/$f" '**First, the engine guard** — `_preflight.md` **Section 0**'
done
for f in implement.md debug.md refactor.md; do
  has "$f: 실행 단계는 spine Step 0(엔진 가드 포함)을 돈다" "$C/$f" 'Steps 0–6 of'
done
has   "rollback: 엔진 가드 — stage·PR(gld/ 브랜치)·SHA" "$C/rollback.md" '**Then the engine guard** (`_preflight.md` **Section 0**), before step 1 reads anything else'
has   "rollback: gld/<M> 머리 PR — 머지됐으면 revert 흐름" "$C/rollback.md" 'a head `gld/<M>` is the engine'"'"'s branch of Issue `<M>`: `state` `MERGED` → the merged-PR flow of steps 1–4 below'
has   "rollback: gld/<M> 머리 PR — 안 됐으면 엔진 rollback" "$C/rollback.md" '`OPEN` or `CLOSED` → **section E** for Issue `<M>`'
has   "rollback: 엔진 이슈 번호는 엔진 rollback" "$C/rollback.md" 'exit 4 (an engine Issue) → **section E** (the engine'"'"'s rollback) instead of steps 1–4'
has   "rollback: 엔진 이슈의 stage 는 거부·안내" "$C/rollback.md" 'a stopped run goes back with /gld resume $2 --answer rerun --step <an earlier step>; to undo the run, /gld rollback $2.'
has   "rollback: 엔진 rollback 은 드라이런 먼저" "$C/rollback.md" 'engine.py rollback --repo <owner>/<repo> --issue <N> --json'
has   "rollback: 되돌린 머지 PR 은 digest 한 줄" "$C/rollback.md" '--mark-reverted <revert PR>'
has   "rollback: 후속 이슈는 사람이 고를 때만 닫는다" "$C/rollback.md" '(QR2: they stay unless the human says so'
has   "rollback: PR 없는 실행의 원격 브랜치는 남긴다" "$C/rollback.md" '+ `--delete-remote` only when the human asked to delete a PR-less branch'

echo "== R4-14 ended (single name, 11-28): no channel guard, no channel command, no other-channel label refusal"
SK="$GLD/SKILL.md"
lacks "SKILL: 라우팅 앞 채널 가드 없음" "$SK" 'Channel guard'
lacks "SKILL: engine.py channel 호출 없음" "$SK" 'engine.py channel'
if sed -n 's/^- Valid commands: //p' "$SK" | grep -qF '`channel`'; then bad "SKILL: channel 이 아직 명령 목록에 있다"; else ok "SKILL: channel 명령 없음"; fi
[ ! -e "$C/channel.md" ] && ok "channel.md 없음" || bad "channel.md 가 아직 있다"
lacks "init: 채널 파일을 쓰지 않는다" "$C/init.md" 'channel set'
lacks "help: channel 명령 없음" "$C/help.md" '/gld channel'
for f in dev.md resume.md; do
  lacks "$f: 상대 채널 라벨 거부 없음" "$C/$f" "Refuse the other Guild channel's Issue"
done

echo "== P7 sprint plan leaves out epics, children and taken Issues"
SP="$C/sprint/plan.md"
has   "sprint/plan: 스위치 꺼짐이면 에픽은 후보에서 뺀다" "$SP" 'switch `features.epics` is off: `taken --json` below'
has   "sprint/plan: 자식은 멤버가 아니다" "$SP" '`guild:child` (a child of an epic — never a member'
lacks "sprint/plan: '에픽을 빼지 말라' 모순 문장 없음" "$SP" 'Do **not** exclude a `guild:children` parent'
has   "sprint/plan: taken 질의 한 번" "$SP" 'python3 -I <<SKILL_DIR>>/engine/engine.py taken --repo OWNER/REPO --json'
has   "sprint/plan: 열린 PR 이 닫는 이슈 제외" "$SP" '제외: #n (열린 PR #p 가 이미 닫음'
has   "sprint/plan: 원격 엔진 브랜치 남은 이슈 제외" "$SP" '제외: #n (원격 엔진 브랜치 gld/n 남음'
has   "sprint/plan: taken 실패면 계획을 멈춘다" "$SP" 'stop the plan here and report the line'
has   "sprint/plan: 에픽 호출은 스위치 켬일 때만" "$SP" '⚠ **Only when `features.epics` is on**'
has   "sprint/run: check 의 blocked 멤버면 다시 plan" "$C/sprint/run.md" 'a `blocked:` member (an epic, an open pull request that closes it'
has   "engine/sprint: check 가 blocked/note 를 말한다" "$C/engine/sprint.md" 'the members `run` would not start (`blocked:` an epic'

echo "== 1.0.1 T10 no repository lock (repo-lock §5)"
E="$GLD/engine"
has   "engine/dev: exit 3 = 이 이슈만 (스프린트 멤버 포함)" "$C/engine/dev.md" 'Exit 3 = another engine holds this Issue (a sprint member included) — other'
lacks "engine/dev: 저장소당 하나 문장 없음" "$C/engine/dev.md" 'per repository at a time'
has   "engine/sprint: skipped-locked 는 옛 실행만" "$C/engine/sprint.md" '`skipped-locked` (older runs only)'
has   "engine/sprint: repo-busy = 사람 엔진이 멤버 이슈를 4시간" "$C/engine/sprint.md" "\`repo-busy\` (a human's engine held the member Issue for four hours"
has   "sprint/run: skipped-locked 는 옛 실행만" "$C/sprint/run.md" '`skipped-locked` (older runs only)'
has   "엔진: exit 3 문구" "$E/gxengine/lifecycle.py" 'locked: another engine is developing #{paths.issue} (pid {pid})'
has   "엔진: 스프린트가 돌리는 멤버면 그 스프린트" "$E/gxengine/lifecycle.py" 'sprint #{sprint} is running it (/gld sprint status {sprint})'
has   "엔진: 감독 대기 줄" "$E/gxengine/memberrun.py" "another engine is developing #{issue} (a human's dev/resume) — waiting"
has   "스키마: skipped-locked 값 유지" "$E/schemas/sprint-state.schema.json" '"skipped-locked"'
has   "스키마: repo-busy 값 유지" "$E/schemas/sprint-state.schema.json" '"repo-busy"'
lacks "README: repo.lock 경로 없음" "$E/README.md" 'repo.lock          repository lock'

echo "결과: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
