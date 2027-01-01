# Guild Plugin

Claude Code를 위한 **자기진화 에이전트 조직**. Guild는 레포에 작동 환경(*하네스*)을 구축하고, 레포 전용 특화 역할 에이전트 팀이 스펙 기반 흐름으로 GitHub 이슈를 개발하며, 실제 사용 흔적에서 **코드베이스와 에이전트 팀을 함께 성장(공진화)**시킵니다.

> `sdd-plugin`·`skill-quality-plugin`의 후계자. — *"레벨업하는 에이전트 길드."*

[English](./README.md) · [日本語](./README.ja.md)

## 개념

- **하네스** — Guild가 설치하는 작동 환경: `CLAUDE.md`, settings, 역할 에이전트 로스터, ⑥ 지식 베이스, standards 초안, 결정적 커밋 게이트.
- **조직** — 레포 전용 **16 역할 에이전트**(척추: leader · tech-lead · developer · tester · qa + 조건부 스페셜리스트 — designer, security, dba, i18n …)가 척추를 넘나들며 협업하고 *당신의* 프로젝트에 특화됩니다.
- **두 루프** — **Inner 루프**는 코드를 개발(`analyze → design → execute → test → qa`), **Outer 루프**(`evolve`)는 실제 흔적을 읽어 에이전트·지식·게이트를 성장시킵니다.
- **공진화** — 코드베이스(결과물)와 Guild(개발자)가 사용에서 함께 개선됩니다. `evolve`가 흔적을 리뷰·사람 승인된 개선으로 증류합니다.

## 설치

```bash
claude /plugin marketplace add dev-yakuza/deku-claude-plugins
claude /plugin install deku-claude-plugins@guild-plugin
```

## 빠른 시작

```bash
/gld init            # 레포 분석·온보딩 → 하네스 + 창립 Guild 에이전트 + standards + ⑥ 베이스라인 + 준비도 감사 → guild:harness 이슈 (일회성)
/gld dev 123         # GitHub 이슈 #123 전체 개발 (feature/bug/refactor 자동 선택)
/gld status 123      # 진행 확인   ·   /gld resume 123 이어하기
/gld audit           # 하네스+팀+코드베이스 read-only 건강검진
/gld evolve --dry-run  # Guild 성장 제안 (변경 없음)
```

**`init`·`update` 는 `.claude/` 를 엔진으로 씁니다 (1.4.2).** Claude Code 는 `.claude/`·`.git/hooks/` 를 보호합니다: 그곳의 Write·Edit 는 사람에게 묻고, 허용 규칙(`permissions.allow`, `--allowedTools "Edit(.claude/**)"`)이나 훅으로 미리 허용할 수 없습니다. 그래서 두 명령은 자기 도구로 그곳에 쓰지 않습니다: 엔진(`engine.py harness install` / `put` / `version` — `skills/gld/commands/engine/harness.md`)이 닫힌 목록의 파일을 검사한 뒤 씁니다 — 먼저 드라이런, 확인 뒤 `--apply` — 그리고 `claude -p` 에서도 같은 명령이 돕니다. 사람이 프롬프트에 답해야 하는 쓰기는 둘 남습니다 — 훅 관리자(lefthook, husky, pre-commit) 설정에 게이트를 등록하는 것과 로컬 게이트 확장을 `gates/scripts/local/` 로 옮기는 것. 답할 사람이 없으면 거부되어 보고되고, `update` 는 버전을 올리지 않습니다. 이를 위해 검사를 끄지 마세요.

## 커맨드

**설정** — `init [lang]`(일회성 온보딩, 하네스 구축 + 준비도 감사) · `onboard [area]`(사람 유지보수자를 위한 가이드 코드베이스 투어) · `config`(다이얼·오프스위치) · `update [--check]`(중앙 개선 채택, 로컬 진화 보존)

**개발** (척추: analyze → design → execute → test → qa — `execute` 는 PR 이 열리기 전 개발자 diff 에 대해 읽기 전용 **외부 감사자**를 상시 실행합니다. `BLOCKER` 는 루프백되어 수정이 `test`/`qa` 로 재검증되고, `review` 는 같은 감사자를 흐름 **바깥**에서 다시 돌려 안쪽 감사자가 실제로 작동하는지를 재는 독립 계측기 역할을 합니다) — `plan <doc|epic-issue> [--create]`(에픽/설계 문서를 의존성 순서의 이슈 백로그로 분해) · `dev <issue>`(전체 흐름, execute 변종 자동 선택) · `review <issue|PR>`(가이드 페어리뷰 + 적대적 프리스캔, 이슈 번호뿐 아니라 PR 번호도 직접 지원) · `resume` · `status`

**진단·성장** — `audit`(read-only, evolve/refactor로 라우팅) · `evolve [--dry-run]`(스캔 → 적대적 패널 → 자기 워크트리에서 백업/롤백/provenance/ledger로 적용 → 저장소 훅을 거친 PR 하나 — 머지가 승인; `--dry-run` 은 제안만. 시작은 사람이 한다 — 예외는 `features.flow-evolve` 를 켠 저장소의 흐름 체크포인트 하나: 흐름이 실행하고, 똑같이 PR 에서 끝난다) · `contribute`(흐름 개선 업스트림)

**온디맨드·관찰** — `rollback <target>`(비파괴 되돌림) · `ask <question>`(standards+⑥ 기반 인용 Q&A) · `monitoring [--html]`(상태 스냅샷) · `dashboard [once]`(엔진 페이지를 브라우저로: 보드·실행 중 엔진·리뷰 대기함 — 읽기 전용) · `watch [once|report]`(1.4.0: 엔진 기록에서 반복되는 문제를 모델 없이 찾음 — Guild 자체를 개선하는 세션용)

**반복 구간** — `sprint plan`(목표 하나를 정하고 용량까지 채운다 — 목표 이슈 먼저, 남는 자리는 목표 외 착수 가능 이슈로; 사람이 있으면 답 하나로 풀리는 결정 질문을 던져 대기 중인 이슈를 착수 가능하게 만든다(`--no-ask` 로 끔); 지난 스프린트 실적으로 용량을 줄이지 않는다 — 이번 스프린트에 담을 이슈 선별 + 의존성 순서 + 추적 이슈 생성 — 스프린트가 건드릴 코드의 리팩토링 한 자리를 근거와 함께 예약하고 — 그 코드에 테스트가 부족하면 특성화 테스트(VRT 가 돌면 시각 케이스도)를 먼저, 바뀌기 전 코드에서 green 으로 깔며, 리팩토링감이 없으면 테스트가 부족한 핫스팟의 안전망만 까는 자리로 쓰고 — 마땅한 것이 없으면 이유를 남기고 비운다. 린트 룰은 `evolve` 가 맡는다) · `sprint run`(의존성 순서대로 무인 개발 → **PR 스택**, 이슈별 git 워크트리 격리, rate limit 은 리셋이 4시간 이내면 기다려 재개하고, 더 멀면 그 멤버만 차단해 재실행이 이어받는다 — 사장님은 그 사이에 리뷰·머지) · `sprint daily`(무엇을 어떤 순서로 머지할지 · 사람 대기 · 실패) · `sprint sync`(squash 전용 레포에서 하단 PR을 머지한 뒤: 그 위에 쌓인 PR에 기본 브랜치를 머지·검증·push하고 ready로 바꾼다 — 리뷰로 바뀐 의존은 사람이 따라잡는다) · `sprint board`(스프린트를 GitHub Projects 칸반에 비춘다 — `Issues → Backlog → Ready → In progress → Blocked → In review → Done` — 처음 한 번만 설정하면 이후 `plan`·`sync` 와 — 1.5.7 `features.board-cards` — 엔진의 `sprint run`·`flow run` 이 자동으로 갱신) · `sprint retro`(지표 → 용량 보정 → evolve → 스프린트 종료). **흐름 모드(1.4.0, `features.flow`)** — `flow run` 은 스프린트 없이 Ready 이슈(`guild:ready`)를 한 번에 하나씩 무인으로 이어서 처리한다: 머지 대기 엔진 PR 3개·사람 답 대기 3개가 쌓이면 기다리고, 실행 예산을 넘겨 쓰지 않으며, 완료 5건마다 체크포인트를 남긴다(`flow retro` 가 돌아보고 때가 되면 `evolve` 로 넘김) · `flow status` · `flow queue` · `flow answer` · `flow stop`

**Guild 0.98.7 이 계획한 스프린트 이어가기.** 엔진은 그 추적 Issue 를 읽지만(멤버 표·plan 해시 형식이 같음) 0.98.7 이 한 일을 이어받지는 않습니다. 멤버 완료는 이 기계의 엔진 기록이나 '완료'로 닫힌 Issue 로만 인정하고, 0.98.7 라벨·브랜치·PR 은 읽지 않습니다. `sprint run` **전에** 0.98.7 멤버 PR 을 리뷰해 머지하거나 닫으세요. 열린 PR 이 이미 닫는 멤버는 엔진이 거부하고(`open-closing-pr`) 두 번째로 개발하지 않습니다. 스택 머지로 열려 남은 Issue 는 직접 닫고, 다시 개발할 멤버는 `guild:done` 을 떼고, 0.98.7 감독이 돌고 있지 않은지 확인하고, 시간 창은 `--window` 로 주세요 — `sprint run` 이 이 체크리스트를 보여 줍니다. 엔진이 그 트래커를 돌린 뒤에는 `sprint daily`·`sprint retro` 가 0.98.7 의 `.sprint-logs/<tracker>/failures.jsonl` 을 읽지 않습니다(엔진 이전 기록).

## 1.2.0 에서 바뀐 것

1.2.0 은 짧은 절대 선만 남기고 나머지는 역할과 리더가 정하게 한 뒤, 결과를 확인해 PR 에 보여 준다. 아래 변화는 거의 모두 [기능 스위치](#기능-스위치) 뒤에 있고, 그중 8개는 기본으로 켜져 있다(표의 `on`) — 스위치가 꺼져 있으면 그 부분은 1.1.x 와 같이 돈다.

| 영역 | 1.1.x | 1.2.0 | 스위치 |
|---|---|---|---|
| 누가 정하나 | 누가 무엇에 답하는지가 코드 여러 곳에 흩어져 있음 | 판단 등급 표 하나: 엔진(기계적 점검)·리더(판단)·사람(데이터 이전, 외부 공개, 보안 약화, 공개 API 파괴) | —(답은 같고 표가 하나) |
| 절대 선 | — | 어떤 스위치도 리더도 풀지 못함: 비밀값 커밋, 엔진 제어 파일 수정, `.only` 같은 테스트 일부 실행, 안전망 단계의 운영 코드 수정, 절대 비용 상한, 위의 사람 몫 | — |
| 허용 후 확인 | 규칙 밖에서 바뀐 테스트·CI/설정/골든·다른 단계 파일은 거부 | 개발자가 바꾸고 이유를 신고. 엔진이 신고와 브랜치를 대조, 신고 없는 변경은 한 번 돌려보내고 그다음은 done 게이트의 리더에게. PR 에 신고한 것·안 한 것이 나옴 | `disclosure` + `allow-test-change` / `allow-config-change` / `allow-foreign-file` |
| 위험 | 쪼개기·선행 작업을 요청한 분석은 리더의 답을 좁혔고, 재현되지 않은 버그는 사람에게 멈춤 | 그런 것은 리더가 모든 답으로 판단. 사람 몫과 되돌릴 수 없는 변경은 여전히 사람에게 멈춤 | `risk-to-leader` |
| 단계 | 템플릿 단계가 모두 돌았고, 리더는 카탈로그 단계를 더할 수 있었음 | `review-design` 은 중·대 작업이나 구조 결정이 있을 때, `qa` 는 UI·사용자 흐름이 있을 때. 리더가 plan 게이트에서 `design`·`review-design`·`qa` 를 뺄 수 있고, 변경에 필요해지면 다시 들어감. 작업 일지에 고른 것이 나옴 | `stage-select` |
| 문서·설정만 | 전체 절차 | 문서만·설정만 바꾸는 이슈는 테스트 케이스·design/diagnose·review-design 단계와 `qa` 를 건너뜀(테스트가 안 바뀌었으면 테스트 리뷰도). 변경이 코드에 닿으면 다시 들어감 | `stage-select` |
| 상한 도달 | 상한에 닿으면 리더가 더 rerun 할 수 없어 사람에게 감 | 상한·회차마다 리더가 한 번 더 판단 — 한 번 더(`once-more`) 또는 나머지를 후속 이슈로(`split`). 그다음에야 사람 | `leader-limits` |
| 소프트 예산 | 실행 모드별 금액 하나 | 템플릿·크기별(옛 금액을 넘지 않음). 멈춤은 여전히 리더가, 절대 예산은 여전히 사람이 | `leader-limits` |
| 역할 지시문 | 체크리스트 | 목표·완료 조건·맥락·금지 + 역할 뒤 엔진 점검. 설계 리뷰는 단순성·일관성을 봄(설계보다 나은 차이는 지적 아님) | `role-text-v2` |
| 설계 문서 | 자유 형식 | 정해진 개요(명세·방향·결정·파일과 경계·구조 적합)를 엔진이 점검, 설계를 두 번까지 돌려보냄 | `role-text-v2` + `stage-select` |
| 코드 질의 | 판정 역할은 받은 것만 읽음 | 판정 역할이 엔진 게이트(`gldq`)를 거쳐 코드를 읽기 전용으로 질의 | `code-mode` |
| 작업 노트 | 세션마다 입력에서 새로 시작 | 세션이 `path:line` 근거와 함께 남긴 사실을 HEAD 에서 확인해 다음 세션에 넘김 | `work-notes` |
| 방법론 | — | 분석이 작업 종류별 방법을 고르고, 리더가 plan 게이트에서 확인, 작업 일지에 이유 | `methods` |
| 재리뷰 | 다시 도는 리뷰가 브랜치 전체를 다시 읽음 | 마지막 통과 이후의 변경만 읽음(done 게이트는 여전히 전체 diff) | `delta-review` |
| 리뷰 diff | 리뷰 역할의 diff 에 이슈 작업 문서가 들어 있었음 | 빼고 맨 위에 목록(입력으로는 그대로 받음) | `slim-review-diff` |
| PR 본문·작업 일지 | 짧은 PR 본문 + PR 첫 댓글의 작업 일지(1.1.6) | 작업 일지에 세션별 모델·effort 와 이유. `disclosure` 를 켜면 신고, 큰 복잡도 증가, 리더의 큰 결정이 한 줄씩 | 모델·effort: — · 나머지: `disclosure` |
| `evolve` | 제안을 하나씩 승인하고 체크아웃된 브랜치에 적용 | 자기 worktree 에서 적용, 저장소 훅을 거쳐 커밋, PR 하나로 엶 — 머지가 승인 | — |
| `rollback` | 엔진 이슈·커밋·머지된 PR | 같음. `evolve` PR 은 닫거나(열림) 그 회차를 되돌림(머지됨) | — |

## 1.1.x 에서 올리기

1. 마켓플레이스에서 `guild-plugin` 을 갱신한다(`/plugin`).
2. 저장소마다 `/gld update` 를 돌린다. 하네스(게이트 스크립트·훅·설정·역할 페르소나의 중앙 부분)를 작업 트리 변경으로 갱신하고, 플러그인의 새 절차 템플릿 판을 `.claude/guild/procedures/` 에 병합한다 — 저장소가 고친 단계·줄은 그대로, 충돌은 아무것도 쓰지 않고 사람에게 남긴다. 리더 글 사본의 플러그인 영역도 갱신한다(1.5.14) — 검토하고 PR 로 머지한다. 1.1.x 엔진 설정(`.claude/guild/config.json`)·엔진 기록(`~/.gld/records`)·역할 프로필 없는 저장소는 그대로 읽힌다 — 옮길 것 없음.
3. 스위치: 1.2.0 의 모든 스위치와 기본값은 [기능 스위치](#기능-스위치) 에 있다. 이미 `"features"` 를 적은 저장소는 적은 대로 간다. 하나를 끈 채 두려면 엔진 설정(`.claude/guild/config.json`)에 `false` 를 적어 PR 로 머지한다.
4. 1.1.x 에서 멈춘 이슈는 전처럼 `/gld resume <N>` 으로 답한다. 멈춤은 원래 답을 그대로 갖는다. 모든 답과 쓰는 곳: [`commands/engine/resume.md`](skills/gld/commands/engine/resume.md#answers).

## 안전 (불변식)

Guild는 자기수정 시스템이므로 안전은 권고가 아니라 결정적입니다:

- **INV1 — 적용은 항상 사람 승인.** 트리거는 자동, 변경은 무인 적용 안 됨(evolve 변경은 사람이 머지하는 PR 하나로 오고, HR·모든 게이트는 사람 게이트).
- **INV2 — 검증을 약화시키지 않음.** 테스트/게이트를 삭제·약화하는 변경은 하드 차단(커밋 게이트 + evolve 검증).
- **INV3 — 모든 것은 가역**(git · `/gld rollback` · evolve 검증 실패 시 자동 롤백).
- **INV4 — additive, 로컬 진화를 덮지 않음**(에이전트·지식·standards·overlay).
- **INV5 — sanitize 없이 기기 밖으로 안 나감**(`contribute`는 sanitize + dedup + 사람 리뷰 후 전송).
- **INV6 — draft→confirm→enforce.** 자동 생성된 게이트 규칙(예: 구조/경계 규칙)은 `status: draft`(WARN만)로 시작하며 사람이 확인(`status: confirmed`)해야 비로소 차단으로 승격됩니다. 시크릿·검증 게이트 둘은 hallucination 여지가 없는 보편 규칙이라 `init`이 처음부터 confirmed 상태로 설치합니다.
- **오프스위치** — `/gld config`로 자동화·게이트 차단 일시 정지.

**결정적 커밋 게이트**가 시크릿 커밋·검증 약화를 차단합니다. `.git/hooks/pre-commit`(권위 있는 층 —
git이 인덱스가 확정된 뒤 실행하므로, 한 줄짜리 복합 `생성+커밋` 명령도 잡힙니다)과, 에이전트가 턴을
낭비하기 전에 구체적인 이유를 주는 `PreToolUse` 조기 경고 층으로 이중 배선됩니다.

**한계도 정직하게 밝힙니다** — 실제보다 크게 말하는 게이트는 진짜 빈틈을 가리기 때문입니다.
`git commit --no-verify`는 모든 git 훅과 마찬가지로 이 게이트도 건너뜁니다. `.git/hooks/`는 추적되지
않으므로 새 클론에서는 `/gld update`로 재설치해야 합니다(1.5.14: 훅이 없으면 `/gld status`와 `/gld dev`·`/gld resume`·
`/gld flow run` 시작 점검이 알려 주고, 하네스가 플러그인보다 낡았으면 `/gld update`를, 더 새로우면 새 플러그인이
있다고 알려 줍니다 — 저절로 설치하지는 않습니다). 저장소가 `core.hooksPath`를 설정했다면 아예
동작하지 않습니다. 이미 기록된 히스토리는 검사하지 않습니다. 게이트 자신의 오프 스위치나 규칙 파일을
수정하려 하면 차단이 아니라 사람 확인을 요구합니다 — 게이트를 끄는 것은 정당한 행위이되, 부수 효과로
일어나서는 안 되기 때문입니다. 이 게이트는 실수의 비용을 높이는 장치이지, 작정한 우회를 막는 경계가
아닙니다.

**자체 게이트 스위트가 있는 저장소.** 이 게이트를 직접 시험하는 저장소가 있습니다 — 스위트가 `$TMPDIR` 아래
임시 저장소를 만들어 게이트를 돌립니다. 이런 스위트를 Claude Code 세션 안에서 돌리면 세션의 `CLAUDE_PROJECT_DIR`
를 물려받고, 조기 경고 층은 그 폴더 밖 저장소의 커밋을 일부러 건드리지 않습니다(`outside_project()` — 역할이 훅을
통해 다른 저장소에 닿지 못하게). 임시 저장소는 모두 밖이므로 차단을 기대하는 케이스가 모두 실패합니다(omc: 세션
안 294건 중 188건 실패, 터미널 294/294). 스위트가 자식 프로세스 환경에서 `CLAUDE_PROJECT_DIR` 를 빼거나(또는 임시
저장소로 지정하면) 됩니다 — 엔진과 게이트는 이 때문에 바뀌지 않습니다.

**시각 회귀 (golden / VRT).** 레포에 golden 테스트나 스크린샷 VRT가 이미 있으면 Guild는 그것을
리뷰 증거로 씁니다. UI 이슈라면 tester가 동작 케이스와 함께 *시각 케이스*(화면·상태·테마·크기)를 쓰고,
developer가 기준 이미지로 만들고, test 단계가 `commands.vrt`를 실행하고, designer가 QA에서 이미지를 직접
열어 보고, PR에는 GitHub 이미지 비교로 안내하는 **시각 변경** 섹션이 붙습니다. 기존 기준 이미지를 다시
쓰는 것은 기대값을 바꾸는 일이라 PR에 근거를 남겨야 하고, 커밋 게이트는 이를 **경고**합니다(차단하지
않음 — `visual` 블록의 `visual.baselines` 로 설정하는데, 이 판은 그 블록을 쓰지 않습니다(`harness.json`·엔진 설정 어디에도
없음). 엔진은 자기 경로 규칙으로 기준 이미지를 알고, 다시 쓴 이미지를 PR 본문에 모두 적습니다). `visual.tests`의 파일은 테스트로 취급되어 삭제·skip은
차단되고, 스크린샷/golden 매처 호출이 순감소하면 경고합니다(이 경고는 모든 레포에서). Guild가 시각 테스트 도구를 설치하지는 않으며, UI
레포에 없으면 `audit`이 지적합니다.

## 레퍼런스

이 절은 `SKILL.md`에서 옮겨왔습니다 — 런타임에는 로드되지 않는 참고 자료입니다.

### Guild란
Guild는 대상 레포에 **하니스**를 설치하고, 코드베이스를 개발하는 역할 에이전트 조직 — **Guild** — 을 레포마다 길러냅니다. 코드베이스(**결과물**)와 Guild(**개발자**)는 함께 진화합니다. 하니스는 **권고** 층(표준·지식·에이전트 로스터)과 **결정적 강제층**을 결합합니다. `init`은 커밋 게이트를 설치하는데, 정본은 `.git/hooks/pre-commit`이고 여기에 `PreToolUse` 조기 경고 패스가 더해집니다 — 시크릿과 검증 약화에 대해서는 첫날부터 confirmed = 차단입니다(그 밖의 스택별 규칙은 사람이 확인하기 전까지 `status: draft` = WARN 전용으로 시작합니다 — INV6 draft→confirm→enforce). 여섯 개 불변조건은 한 곳에 정의돼 있습니다: `<<SKILL_DIR>>/commands/atoms/_invariants.md` — 이 파일은 게이트의 정직한 한계도 함께 밝힙니다(`--no-verify`가 우회하며, `.git/hooks/`는 클론에 남지 않습니다). `evolve` 성장 루프는 트레이스를 읽고 Guild가 어떻게 자라야 하는지 제안하며, 변경은 사람이 검토하고 머지하는 PR 하나로 올라옵니다 — 자동 적용은 없습니다(INV1). 완전 무인 자율 실행(`sprint`)은 구현돼 있고 **준비도 게이트를 걸지 않습니다**(위 주의 참조): `run`의 프리플라이트는 흐름 자체를 무의미하게 만드는 것 — 테스트를 *실행할* 방법이 없는 레포 — 에서만 차단하고 나머지는 경고합니다. PR의 검토와 머지는 여전히 전부 사람의 몫입니다(INV1).

### Guild(레포별 에이전트 조직)
- **리더**는 따로 스폰되는 서브에이전트가 아닙니다 — 메인 세션이 리더 역할을 **체현**합니다(`.claude/agents/leader.md`에서 로드). 과제에 맞춰 팀을 구성하고, 역할에 위임하고, 조정하고, 완료를 판정합니다.
- 역할들은 스테이지당 한 역할씩 배정되는 파이프라인이 아니라 스테이지를 가로질러 **협업**합니다. tech-lead가 기술 방향을 정하고 스켈레톤을 초안한 뒤 나중에 정합성을 확인하고, tester는 구현 전에 인수 기준으로부터 테스트 케이스를 쓰며, developer가 스켈레톤을 채웁니다.

### 스파인(불변)
```
analyze → design → execute → test → qa
                    └ 작업 유형에 따른 execute 변형: implement(기능) | debug(버그) | refactor(리팩터)
```
- `test` = 자동 정확성 검증(tester, verify 게이트). `qa` = 총체적 품질(qa 역할, 탐색적·E2E·사용자 흐름, 위험 기반). `guild:done`을 붙이는 것은 `qa`입니다.
- **execute** 스테이지는 PR을 열기 전에 항상 developer의 diff에 대해 페르소나 없는 **외부 감사자**를 돌립니다(`commands/atoms/_execute_spine.md` Step 3.5a). 읽기 전용에 심각도 태그가 붙은 지적이며, `BLOCKER`는 차단하고 되돌려 보내므로 수정분도 `test`/`qa`의 검증을 다시 받습니다. `/gld review`는 같은 감사자를 `dev` *바깥*에서 한 번 더 돌립니다 — 의도적인 중복이며, 스파인 안의 감사자가 실제로 작동하는지를 재는 독립 척도입니다.
- 조건부 참여자와, 리더가 위험도에 맞춰 진행 전에 끼워 넣는 **게이트 리뷰**: designer(UI → 디자인 + UI/UX 리뷰 게이트), security(→ 보안 리뷰 게이트), infra(CI/CD·배포·env·IaC → execute 리뷰 게이트, **리뷰 전용 — 자기 diff를 절대 작성하지 않습니다**). *트리거로* 스테이지를 막을 수 있는 것은 이 세 게이트 역할이며, 여기에 항상 켜져 있는 위 외부 감사자의 `BLOCKER`가 같은 방식으로 더해집니다. 나머지 전문가들은 게이트 없이 참여합니다. 전체 로스터와 트리거: `commands/atoms/_handoff.md` Section G.
- 작업 유형은 이슈의 `type:` 라벨에서 오고, `analyze`가 재분류할 수 있습니다. execute 변형은 그에 따라 고릅니다 — `implement`(기능) / `debug`(버그) / `refactor`(리팩터). 위 스파인 도식을 보십시오.
- `/gld dev <issue>`는 스파인 전체를 돌리며 execute 변형을 자동 선택합니다. 1.2.0 에는 스테이지별 명령이 없습니다(0.98.7 의 `analyze`·`design`·`implement`·`debug`·`refactor`·`test`·`qa` 와 `batch` 는 삭제됨, 여러 이슈는 `sprint run`).

### Guild가 관리하는 레포 레이아웃
```
CLAUDE.md                      # 권고: 레포 지도 + 검증 명령 + 지식 라우팅
.claude/settings.json          # 퍼미션 허용목록 + PreToolUse 커밋 게이트 훅
.claude/agents/                # 역할 에이전트 (= Guild)
.claude/guild/
  harness.json                 # Guild 명령 설정 (/gld config 가 관리)
  config.json                  # 엔진 설정 — /gld init(P2.9)이 만든다. 손으로 고치지 말고 harness.json 키를 넣지 말 것
  knowledge/                   # ⑥ 코드베이스 사실: index.md(항상 로드) + facts/(관련된 것만 검색해 로드). init 이 기준선을 심고 evolve 가 키운다
  memory/                      # ④ 일화적 작업 계층 (gitignore → 클론마다 로컬, 저신뢰): ground-truth.jsonl(포착된 신호, 프리플라이트 Item 8 이 런타임에 읽음) + consolidated.jsonl(evolve 가 ③/⑥ 으로 키운 항목의 보관소) + gate-firings.jsonl(evolve 규칙 스코어카드에 들어가는 게이트 발화 로그) + review-nudge-state.json(review 의 evolve 유도 쿨다운. 마지막 유도 시점의 저장소 전역 {count, runs} 하나만 둔다 — 충분 상태가 매 review 마다 유도하지 않도록 일부러 PR 별 키를 쓰지 않는다. 이슈 하나에 PR 하나가 통상 흐름이라 PR 별 키로는 거의 모든 review 가 "처음"이 되어 결국 유도했다. 대신 가까운 시점에 검토된 두 PR 사이의 드문 경합을 받아들인다. 스스로 복구된다)
  gates/                       # 강제층: scripts/gate_precommit.py — 커밋 게이트. 세 경로로 실행된다(.git/hooks/pre-commit = 정본 · PreToolUse(Bash) = 조기 경고 · PreToolUse(Edit|Write) --guard-config = 게이트 자신의 오프 스위치·규칙 편집 전에 확인을 요구). + rules/secrets.md, rules/verification.md(게이트가 무엇을 강제하는지에 대한 사람이 읽는 선언 — 검사 자체는 하드코딩이다. 보편적이고 환각되지 않아야 하므로) + rules/boundaries.md(유일한 데이터 주도 규칙 파일: `- forbid:` 줄들. 프런트매터 status: draft → 사람이 확인하기 전까지 WARN 전용 — INV6) + dismissed.md(수용된 위험 등록부) + findings.json(미해결 위반)
  overlay/                     # 흐름 정책 오버라이드 면 (기본은 비어 있음. /gld contribute 가 여기의 diff 를 업스트림한다)
  evolution-log.md             # 진화 원장 — evolve 가 최근 실행을 여기 둔다
  evolution-log.archive.md     # 오래된 실행 — evolve 가 옮긴다 (ledger.py 로 읽고 통째로 읽지 않음)
  contracts/                   # 1.4.0, features.repo-contracts: overrides.json + text/ — 엔진 단계 계약에 이 저장소가 더한 것 (evolve PR 로만; /gld update 는 쓰지 않음)
docs/standards/                # charter, architecture, conventions, quality-bar, verification (init 이 초안. status: draft|confirmed)
docs/adr/ , docs/specs/
```

## 상태 저장 위치

| 무엇 | 어디 |
|---|---|
| 개발 상태(스테이지·산출물) | GitHub 이슈/PR + `guild:*` 라벨 |
| 역할 에이전트(습관) | `.claude/agents/*.md` |
| 코드베이스 사실(⑥, 관련분만 검색) | `.claude/guild/knowledge/` |
| 날것 경험 기억 | `.claude/guild/memory/`(gitignore) |
| 진화 원장 + 게이트 + 설정 | `.claude/guild/` |
| 큐레이션 표준(charter·architecture…) | `docs/standards/` |

### 기능 스위치

큰 새 기능은 꺼진 채로 나온다. 저장소가 엔진 설정(`.claude/guild/config.json`, 커밋 — 엔진은 기준 커밋의 파일을 읽음)에서 켠다: `"features": {"epics": true}`. 확인이 끝나면 이후 판이 기본값을 켬으로 바꾸고, `false` 를 적은 저장소는 꺼진 채로 남는다. *requires* 가 있는 스위치는 그 스위치 중 하나라도 꺼져 있으면 효과가 없다(설정은 거부되지 않고 `status` 가 알려 줌). 판이 모르는 이름은 무시한다. `engine.py init doctor` 와 `status` 가 모든 스위치의 켬/끔과 이유를 보여 준다.

| 스위치 | 기본 | requires | 켜면 |
|---|---|---|---|
| `epics` | `off` | — | 1.1.0 — `/gld dev <에픽>` 이 자식을 순서대로 돌리고 머지를 기다린 뒤 통합 점검으로 부모를 닫음. 꺼짐이면 에픽은 거부, 자식을 하나씩 개발 |
| `triage` | `off` | — | 엔진이 만든 후속 이슈가 triage 회의(`guild:triage`, `engine.py triage`)를 기다리고, 회의가 언제 할지 정함 |
| `disclosure` | `on` | — | 개발자가 규칙·설계에서 벗어난 점을 신고하고, 엔진이 브랜치와 대조해 PR 에 둘 다 보여 줌 |
| `slim-review-diff` | `on` | — | 리뷰 역할의 diff 에서 이슈의 작업 문서(`docs/specs/<N>/`)를 뺌(입력으로는 그대로 받음) |
| `allow-test-change` | `on` | `disclosure` | 이유를 신고한 테스트 변경·삭제·약화·skip 을 거부하지 않고 확인함 |
| `allow-config-change` | `off` | `disclosure` | 이유를 신고한 CI·설정·골든 변경. 느슨해지는 변경은 리더가 판단 |
| `allow-foreign-file` | `on` | `disclosure` | 다른 단계 소유 파일을 이유를 신고하고 바꿈. done 게이트에서 리더가 판단 |
| `risk-to-leader` | `on` | `disclosure` | 사람이 결정할 일이 아닌 위험은 사람 대신 리더에게 감 |
| `role-text-v2` | `on` | `disclosure` | 역할 지시문 2판(목표·완료 조건·맥락·금지) + 역할 뒤 엔진 점검 + 설계 리뷰의 단순성·일관성 점검 |
| `code-mode` | `off` | — | 판정 역할이 엔진 게이트(`gldq`)를 거쳐 코드를 읽기 전용으로 질의 |
| `work-notes` | `off` | — | 세션이 `path:line` 근거와 함께 남긴 사실을 확인해 다음 세션에 넘김 |
| `methods` | `off` | — | 분석이 작업 종류별 방법을 고르고, 리더가 plan 게이트에서 확인, 작업 일지에 이유 |
| `leader-limits` | `on` | — | 리뷰 회차별 상한. 상한에 닿으면 리더가 한 번 더 판단(한 번 더 / 후속 이슈로). 소프트 예산을 템플릿·크기별로 |
| `stage-select` | `off` | `disclosure` + `role-text-v2` | 선택 단계를 분석 결과로 고름(문서만·설정만 변경은 짧은 경로), 리더가 단계를 뺄 수 있음 |
| `delta-review` | `on` | — | 통과 뒤 다시 도는 리뷰는 그 통과 이후의 변경만 읽음 |
| `code-comments` | `on` | `disclosure` + `role-text-v2` | 1.3.0 — 주석은 코드로 말할 수 없는 것에만: developer 지시문의 규칙, 설계 리뷰의 `code-comments` 체크, 엔진이 센 주석 사실(추적 정보·주석 처리된 코드)을 리뷰·리더·PR 에 보여 줌. 아무것도 막지 않음 |
| `test-files-not-irreversible` | `on` | — | 1.3.0 — hard-to-revert·human-executed 종류의 되돌리기 어려운 경로 규칙에 걸린 테스트 파일은 되돌리기 어려운 변경으로 보지 않음(`guild:irreversible` 라벨 없음, 기록은 남김). 규칙이 그 테스트를 직접 가리키면 예외 |
| `dashboard` | `off` | — | 1.3.0 — `dev`·`resume`·`sprint run` 이 시작할 때 대시보드 watcher 가 없으면 띄우고 페이지 위치를 알림(`engine.py dashboard`) |
| `review-feed` | `off` | — | 1.3.0 — `/gld review` 가 워크스루 전에 엔진이 검증한 것(증거 실행·뮤테이션·리뷰 판정·done 게이트 — `engine.py feed review`)을 먼저 보여 줌 |
| `evidence-facts` | `on` | — | 1.3.0 — 이 기계에서 증거가 도는 곳(test 러너, `e2e` 명령이 여기서 도는지·로컬 미확인인지)을 plan-gate 리더·diagnose·reproduce 에 알림. 아무것도 막지 않음 |
| `e2e-evidence` | `off` | `evidence-facts` | 1.3.0 — `commands.e2e.collects` 안의 재현을 `e2e` 명령(Playwright, Cypress, flutter integration_test)으로 돌림. 기본 꺼짐: macOS 에서는 샌드박스 안에서 브라우저가 뜨지 않음 — 1.4.2: `browser` 예외가 `e2e` 명령에 브라우저를 줌(아래 「샌드박스 예외」) |
| `evolve-aftermath` | `off` | — | 1.3.0 — `/gld evolve` 의 신호에 엔진 PR 이 머지된 뒤 일(그 줄을 고친 후속 fix, 되돌림 — `engine.py metrics aftermath`)도 넣음 |
| `local-llm` | `off` | — | 1.3.0 — 이 기계의 로컬 모델(Ollama, 루프백만. 기계 쪽도 `engine.py llm setup` 으로 켜야 함)이 이 저장소 기록의 글을 대시보드용으로 요약·분류 — 이슈 경위, 빨간 실행의 실패 종류. 판정·GitHub 쓰기·역할 지시문에는 쓰지 않음(`commands/engine/llm.md`) |
| `knowledge` | `off` | — | 1.3.0 — 작성 단계와 리더의 plan 게이트가 `in/knowledge.md` 를 받음: 앞선 이슈의 결정·발견과 큐레이션 지식을 엔진이 토큰 예산 안에서 맞춰 줌(`engine.py knowledge`; 수집은 스위치 없이 로컬에서) |
| `human-evidence` | `off` | `evidence-facts` | 1.3.0 — `outside_checks[].collects` 안의 재현을 사람이 엔진의 증거 도우미로 샌드박스 밖에서 돌림(터미널에서 `engine.py evidence run`: 고치기 전 빨강, 고친 뒤 초록), 판정은 엔진이 로그로 함. 기본 꺼짐: 실제 이슈에서 아직 돌려 보지 않음 |
| `repo-contracts` | `off` | — | 1.4.0 — 엔진이 이슈의 base 에서 저장소의 `.claude/guild/contracts/overrides.json` 을 적용: 플러그인 허용 목록 안의 더하기·조이기만(과제 글 덧붙임, check·읽기 추가, 항상 남길 단계, 상한 낮춤, 방법 추가), evolve PR 로만 들어옴. 잘못된 파일이면 시작 거부(`engine.py contracts check`) |
| `goal-proposals` | `off` | — | 1.4.0 — `/gld evolve` 가 저장소 목표(`.claude/guild/goals.md`, 없으면 charter; `engine.py goals show`)를 읽고 목표에 비어 있는 일을 `guild:proposal` 이슈로 제안(`engine.py evolve issues`, 실행당 3건·엔진 제안 이슈 열린 것 합계 4건까지). 사람이 라벨을 떼면 채택 — 엔진은 그 이슈를 시작하지도 닫지도 않음. `/gld evolve --goals-only` 는 이 단계만 |
| `watch-issues` | `off` | — | 1.4.0 — watch 가 찾은 이 저장소의 반복되는 환경 문제(기본 브랜치 빨강·흔들리는 테스트·도구)를 `engine.py watch file-issue` 가 `guild:watch` 이슈 하나로 엶 — 열린 것이 있으면 횟수 댓글 하나. 열린 것 3건·주 2건까지, 닫힌 뒤 30일 안에는 다시 안 만듦 |
| `flow` | `off` | — | 1.4.0 — `/gld flow`: Ready 이슈(`guild:ready`)를 한 번에 하나씩 무인으로 이어서 처리 — 열린 엔진 PR·사람 답 대기가 상한에 닿으면 기다리고, 실행 예산을 넘겨 쓰지 않음(`engine.py flow run`). 켜도 시작은 사람이 함 |
| `flow-evolve` | `off` | `flow` | 1.4.0 — 흐름 체크포인트에서 evolve 할 때가 되면(그리고 `--retro` 대화가 맡지 않으면) 엔진이 `/gld evolve` 를 헤드리스 세션으로 직접 실행해 PR 까지 연다(`GLD_UNATTENDED=1`, 권한 우회 없음, 자체 상한 $20 을 실행 예산에 셈) — 머지는 사람. 꺼져 있으면 체크포인트는 'evolve 할 때 됨'만 표시 |
| `health-facts` | `off` | — | 1.4.0 — 코드 건강 사실(멈춤·질문 없음): plan-gate 리더에게 저장소 추세와 이슈가 가리키는 경로의 핫스폿(`plan_gate.health`), 설계 작성 역할에게 `in/health.md`, done-gate 리더에게 변경 전/후(`done_gate.health`), 작업 일지에 「코드 건강」 접힘. 스냅숏 없는 기준 커밋은 한 번 잼(`engine.py health scan`, 몇 초). 두 저장소에서 써 볼 때까지 기본 꺼짐 |
| `health-propose` | `off` | `health-facts` | 1.4.0 — 코드 건강 핫스폿(1.4.1: 그리고 다시 볼 조건 없는 `shortcut:` 주석)으로 리팩터·안전망 이슈를 상한 안에서 제안(열린 2·주기당 1·30일 4·시작한 이슈의 20%·같은 폴더 냉각 60/90일): `engine.py health propose` 가 결정적 이슈 초안을 만들고(모델 세션 없음) `engine.py evolve issues` 의 제안 이슈 장치로 `guild:health` 이슈를 연다(장부·중복·거절, goal-proposals 와 합쳐 엔진 제안 이슈 열린 것 4건까지). 스프린트 refactor slot 은 git 을 직접 읽는 대신 `health candidates` 로 초안. 머지 없이 닫힌 비율을 볼 때까지 기본 꺼짐 |
| `evolve-method` | `off` | `repo-contracts` | 1.4.0 — `/gld evolve` 가 방법론 통계(`engine.py metrics methods`)·코드 건강 추세·거절된 건강 이슈를 신호로 읽고 `method` 변경을 제안: 이 저장소의 더 엄격한 단계 계약을 계약서 덮어쓰기 한 항목으로(PR — 머지는 사람), 빼기·완화는 사람에게 묻는 제안으로만(덮어쓰기는 완화를 담지 않음). 두 저장소에서 같이 걸린 통계는 엔진의 것 — 이 저장소 제안이 아님 |
| `review-lean` | `off` | — | 1.4.1 — `/gld review` 와 엔진 audit 단계의 독립 감사자가 세 번째 축 `lean` 을 봄: 죽은 코드·안 쓰는 옵션, 이 저장소에 이미 있는 헬퍼(경로 명시), 표준·설치된 의존성으로 되는 새 의존성, 함께 바뀌어야 하는 거의 같은 사본 — 이번 diff 가 더한 것만, 근거가 있을 때만. MINOR, 배포되는 새 의존성은 MAJOR. `shortcut: <한계>, <다시 볼 조건>` 주석은 결정이지 지적이 아님 |
| `knowledge-triggers` | `off` | `knowledge` | 1.4.1 — 시도가 되돌려지면(테스트·검사 실패, 출력 형식 재시도) ⑥ 사실 중 `- **Applies**:` 줄에 그 실패의 오류 문자열·명령이 있는 것을 `in/failure-summary.md` 끝에 붙임(최대 3개, 1,500 바이트; 없으면 전과 같음). evolve 의 ⑥ 사실 제안은 그 줄을 채움(`check-proposal --repo-dir` 이 검사) |
| `knowledge-usage` | `off` | `knowledge` | 1.4.1 — 지식을 받은 역할 세션(`in/knowledge.md`, 또는 `in/failure-summary.md` 끝의 지식)이 하는 일을 바꾼 항목을 결과에 밝힘(`knowledge_used`, 항목마다 한 줄). 엔진이 기록(`knowledge-used`)하고 항목마다 붙은 수·쓴 수를 셈(`engine.py knowledge usage`). `/gld evolve` 는 마지막으로 쓰인 뒤 10번 붙은 ⑥ 사실을 정리 후보로 봄(지우기는 사람의 머지) |
| `maintenance` | `off` | `flow` | 1.5.0 — 흐름의 유지보수 칸: 흐름 시작과 체크포인트마다 `engine.py maintenance file` 이 고친 버전이 있는 high·critical 보안 경고(GitHub Dependabot alerts, 또는 `commands.audit`)를 줄 맨 앞의 `guild:maintenance` 이슈로, 열린 Dependabot PR 과 `commands.outdated` 를 롤링 의존성 이슈 하나(patch·minor)로 만들어 시작 10건 중 2건 몫 안에서 넣음. major 와 샌드박스가 닿지 않는 생태계는 사람 판단 목록에. Dependabot PR 에는 쓰지 않음 — 엔진 PR 이 그 PR 들을 대신한다고 적고, 머지 뒤 Dependabot 이 자기 PR 을 닫음 |
| `retro-tune` | `off` | `flow` | 1.5.0 — 체크포인트마다 흐름이 자기 상한(`--max-open-prs`·`--max-human-waits`·`--every`) 중 많아야 하나를, 그 구간의 대기 기록이 말할 때만 한 칸 바꾸고, 다음 체크포인트에서 재어 나빠졌으면 되돌림(두 번 되돌리면 더 손대지 않음). `flow run` 에 준 플래그가 언제나 이기고, 기본값에서 둘 넘게 먼 값은 적용하지 않으며, 돈과 안전 한도는 건드리지 않음. 바뀌는 것은 이 컴퓨터의 흐름 기록뿐. 바꾼 것은 체크포인트 댓글·`/gld flow status`·`/gld flow retro` 에 모두 보이고 `/gld flow tune revert` 로 되돌림. 켜기 전에 무엇을 바꿨을지 보기: `engine.py flow tune --dry-run` |
| `delete-orphan-goldens` | `off` | `disclosure` + `allow-test-change` | 1.5.0 — 이 Issue 가 지우거나 고친 테스트만 이름을 담던 골든(category `golden` 인 `verification` 규칙 아래 파일, 기준 이미지 등)을 그 테스트와 함께 지울 수 있음: 개발자가 `golden-orphaned` 로 신고하고, 엔진이 브랜치의 어떤 추적 파일도 그 이름(파일 이름, 테스트가 계산하는 이름이면 마지막 `_`·`-` 앞까지의 줄기 — 엔진 작업 문서 `docs/specs/` 는 빼고)을 담지 않으며 base 에서는 그 테스트 파일들만 담았음을 확인하면 `verification-frozen` 이 실패 대신 삭제를 기록함. PR 의 신고 줄에 지운 골든 목록과 그 근거가 나오고 done-gate 리더가 근거를 판정. 다른 곳이 아직 이름을 담은 골든·내용을 바꾼 골든·CI·runner·비교 설정은 전과 같음(그것은 `allow-config-change` 몫) |
| `flow-aftercare` | `off` | `flow` | 1.5.6 — 흐름의 PR 연 뒤 뒷정리: `flow run` 이 도는 동안 10분마다 그 PR 들을 읽음(한 번에 GitHub 읽기 40번까지). 머지됐는데 GitHub 가 이슈를 안 닫았으면(PR 대상이 기본 브랜치가 아니었거나 `Closes` 줄이 지워짐) completed 로 닫고 이유 댓글 하나 — 사람이 다시 연 이슈는 건드리지 않고, 두 번 닫지 않음. 닫힌 이슈의 `guild:ready`·`guild:needs-human`·단계 라벨을 뗌. 머지·변경 요청 리뷰·새 리뷰 댓글·CI 실패·사람 대기·(1.5.13) 선행을 7일 넘게 기다리는 이슈(`prerequisite-wait` — 만료·자동 해제 없음)를 흐름 트래커 댓글 하나와 macOS 알림 하나로 알림. push·머지·PR 대상 바꾸기·브랜치 삭제는 하지 않음, sprint 는 그대로. `engine.py flow facts`·대시보드 흐름 쪽에서 봄 |
| `board-cards` | `on` | — | 1.5.7 — 스프린트 보드가 설정돼 있으면(`/gld sprint board --setup`; 없으면 아무것도 안 함) `sprint run` 과 `flow run` 이 그 보드의 이슈 카드를 옮김: 시작하면 `In progress`, 사람을 기다리며 멈추거나 실패하면 `Blocked` + `Needs human` 토큰, PR 이 열리면 `In review`, PR 이 머지되면(10분에 한 번까지, 한 번에 PR 10개) 또는 이슈가 닫히면 `Done`. 보드의 열 필드와 `Needs human` 만 씀(Guild 가 만든 프로젝트). 보드에 없는 카드는 추가하되 두 장 만들지 않음. 쓰기가 실패해도 실행은 멈추지 않고 기록(`engine.py sprint status`·`flow facts`)한 뒤 다음 기회에 다시 시도(세 번까지). 보드가 있어도 `false` 면 끔 |
| `triage-auto` | `off` | `triage` | 1.5.7 — 새 후속 이슈가 기다리면 트리아지 회의가 스스로 열림: `sprint run` 의 두 멤버 사이(R1, 다음 멤버 시작 전, 시간대 안), 스프린트 실행 끝(R2 — 완료·시간대 끝·halt, `sprint stop` 뒤는 아님), 스프린트·흐름 밖 `/gld dev`·`/gld resume` 끝(R3, 이슈 잠금을 푼 뒤), `flow run` 의 아이템 뒤 다음 아이템 시작 전(흐름 끝에도, `flow stop` 뒤는 아님). 그 작업이 새 후속 이슈를 만들었을 때만 열림 — 새 것이 없으면 회의도 세션도 없음. 회의마다 세션 비용이 들며 상한은 `triage_meeting_max_usd`(기본 $3; 넘으면 회의를 열지 않고 대기 유지). 회의를 못 열어도 실행 결과는 그대로. `this-sprint` 는 아직 고를 수 없음(진행 중 스프린트에 멤버를 넣지 않음). 무인이라 결정 코멘트와 guild 라벨만 씀: `close`·`duplicate` 결정은 코멘트만 남기고 이슈는 열어 둔 채 사람이 닫음, PR 본문도 고치지 않음(각각 회의 기록에 withheld 로 남음). 켜는 법: 둘 다 — `"features": {"triage": true, "triage-auto": true}`. 끄면 `engine.py triage` 로 직접 엶 |
| `transient-infra-stop` | `on` | — | 1.5.7 — 저절로 지나갈 수 있는 엔진 밖 장애를 그대로 보고: 엔진의 재시도 뒤에도 GitHub 가 응답하지 않음(실행 시작 때 장애 포함), 부하로 샌드박스(srt)가 명령을 3회 시작하지 못함, git 원격이 응답하지 않음 — 이슈는 `engine-error` 가 아니라 `infra-stop` 으로 멈추고 무엇이 실패했는지 적힘, 그 때문에 끝난 스프린트·흐름은 `infra-stop` 으로 halt(엔진 사고 기록 없음). 답은 같음: 응답이 돌아오면 `/gld resume N`(rerun). `false` 면 `engine-error` 로 돌아감 |
| `prerequisite-wait` | `off` | — | 1.5.7 — 분석이 `prerequisite: open — #N` 이라 적었거나(또는 이슈 본문 `Depends on` 줄이 #N 을 가리킴) 이름 붙은 이 저장소의 이슈·PR 이 모두 아직 열려 있어 plan gate 가 멈출 때, 아무에게도 묻지 않고 `prerequisite-wait` 로 기다림(`guild:needs-human` 라벨 없음, 사람의 대기열에 안 들어감; `engine.py status`·feed 의 `stop.prerequisites`·대시보드 표에 보임). 아무도 답하지 않아도 됨: 답 없는 `/gld resume N`, 다음 `sprint run`·`flow run`·에픽 멤버가 다시 확인(각각 GitHub 읽기 한 번) — 모두 머지(PR 머지, 이슈가 completed 로 닫힘)면 머지된 base 위에서 analyze 부터 다시 시작, 하나라도 not planned 로 닫히거나 PR 이 머지 없이 닫히거나 번호가 없으면 예전처럼 plan gate 가 사람에게. 사람은 여전히 plan gate 처럼 답할 수 있음(`plan`, `rerun`, `close-as-decided`, `escalate`). 끄면 예전처럼 plan gate 가 리더·사람에게 물음 |
| `plan-decision-reuse` | `off` | — | 1.5.7 — plan-gate 에서 한 결정을 다시 묻지 않음: 사람이 plan-gate 에 `plan` 으로 답한 뒤 같은 Issue 에서 plan-gate 가 다시 오고(`analyze` 재실행, PR 리뷰, `/gld rollback` 뒤 새 `/gld dev`) 새 분석의 type 이 같고 risk 종류와 인수 기준이 그때 결정한 것과 같거나 그 일부이면(기준은 문구로 비교 — 바뀌거나 새로 생긴 기준, 새 risk 종류, 다른 type 이면 다시 물음), risk-high 정지를 사람에게 보내지 않고 그 결정(note·템플릿·`--add` 단계 — 리더가 지켜야 함)을 넘겨 리더를 부름. 리더는 `rerun analyze`·escalate 는 할 수 있고 Issue 를 닫지는 못함. 엔진 로그에 `human-decision-reused` |
| `plan-notes-to-done-gate` | `off` | — | 1.5.7 — plan-gate 에서 정한 미루기를 done-gate 에서 다시 묻지 않음: 사람이 plan-gate 에 `plan` 으로 답하며 note 에 인수 기준을 적으면(`AC #2 는 후속 이슈로`), 엔진이 그 AC 번호를 기준 문구와 함께 기록. done-gate 리더는 그 note 를 보고, note 가 미룬 기준이면 `unmet` 으로 둔 채 approve 할 수 있음 — note 가 이름을 댄 AC 이고 그 뒤 문구가 바뀌지 않은 것만, 다른 AC 는 안 됨. 엔진이 그 기준들로 후속 Issue 하나를 열고 PR 의 AC 절에 이 PR 에 없다고 적음. 끄면 미충족 기준은 예전처럼 rerun 이나 사람에게 묻기 |
| `bug-route` | `on` | `disclosure` + `risk-to-leader` | 1.5.7 — 프로덕션 코드를 바꾸지 않는 버그 수정은 `bug` 대신 `repro-red` 없는 템플릿으로 계획: `changes: tests-only`(기존 테스트만 바뀜 — 테스트 자신의 대기·격리·순서, 낡은 기대값)는 기존 테스트를 안전망 삼는 `refactor`, `docs-only`·`config-only`(`stage-select` 와 함께)는 `feature`. 결함이 테스트 파일 자체면 bug 템플릿의 재현 파일이 곧 수정 파일이라 `repro-red` 가 수정 뒤 빨강일 수 없음(예전에는 사람의 `rerun analyze` 로 끝났음). developer 가 `fix-without-repro`(와 바꾼 테스트)를 신고하고 PR 이 보여 줌. 저장소에서 그 줄의 템플릿을 돌릴 수 없으면 전처럼 `bug`. `false` 면 `bug` 유지 |
| `additive-schema` | `off` | — | 1.5.7 — 추가만 하는 스키마 변경(새 테이블·컬럼, 기존 것은 바꾸거나 지우거나 이름을 바꾸지 않음, 마이그레이션 테스트 있음)은 `data-migration` 처럼 사람에게 멈추지 않고 리더가 계획: 분석이 `risk_kinds: additive-schema` 와 `## Schema change` 절(마이그레이션 파일, 추가하는 것, 마이그레이션 테스트 — 예상 마이그레이션 diff 에 대한 분석의 근거)을 쓰고, 리더의 계획은 `data-design`·`data-review` 를 더해야 함(없으면 엔진이 거절, 카탈로그에서 둘 다 쓸 수 없으면 위험은 여전히 사람 몫). PR 은 리뷰 목록 맨 앞에 스키마 변경을 둠. 엔진이 분석의 말을 확인: 브랜치 diff 가 테이블·컬럼을 지우거나 이름을 바꾸거나 고치면, 이름 붙은 마이그레이션에서 행을 다시 쓰거나 테이블 정의를 지우면 되돌리기 어려운 변경(`destructive-migration`, 파일과 줄)으로 사람에게 멈춤 — 잘못 걸린 것은 `continue` 로 답함. 바이너리 DB 파일은 읽지 않음. 켜기: `"features": {"additive-schema": true}` |
| `test-change-reuse` | `off` | — | 1.5.8 — `/gld rollback` 뒤에 `--allow-test-change` 를 다시 묻지 않습니다: 같은 Issue 의 새 `/gld dev` 가 base 의 검증 파일을 다시 바꾸고, `verification-frozen` 검사에 걸릴 파일이 모두 롤백 전에 당신이 허락한 파일이며 base 의 파일 내용도 그때와 같으면(같은 파일이거나 줄어든 경우) 엔진이 다시 허락합니다 — 로그에 `human-decision-reused`(kind `test-change`)가 남고 PR 이 누구의 결정을 이어 썼는지 적습니다. 허락하지 않은 파일, 삭제·이름 바꿈, 그 뒤 base 에서 바뀐 파일은 예전처럼 멈춥니다. 스위치가 켜져 있을 때 준 허락만 셉니다(엔진이 그때 각 파일의 base 내용을 함께 남김) |
| `done-approval-reuse` | `off` | — | 1.5.8 — PR 리뷰 뒤에 done-gate `approve` 를 다시 묻지 않습니다: done gate 에서 당신이 승인하고 `--pr-review` 를 돌린 뒤 done gate 가 다시 올 때, 분석(유형·위험·위험 종류·모든 인수 기준 문구)이 그대로이고 새 plan 도 비가역 변경 감지도 없으면, done-gate 리더가 당신의 승인(note 와 승인한 HEAD)과 그 뒤 바뀐 파일을 받아 당신의 근거로 승인할 수 있습니다 — `unmet` 으로 남길 수 있는 것은 그때 당신이 넘긴 기준뿐입니다. 로그에 `human-decision-reused`(kind `done-gate-approve`)가 남고 PR 의 AC 절이 그 기준을 적습니다. 리뷰를 넘어서는 변경은 리더가 따로 판단합니다(rerun, 또는 그 새 일만 질문). 스위치가 켜져 있을 때 준 승인만 셉니다 |
| `worktree-cleanup` | `on` | — | 1.5.9 — 엔진의 이슈 워크트리(체크아웃 옆의 `.gld-<repo>-<N>`)를 일이 끝나면 지워서 계속 쌓이지 않게 합니다: `flow-aftercare` 가 켜져 있으면 flow 가 머지되었거나 머지 없이 닫힌 것을 본 PR 의 워크트리를 지우고, retro 의 `records prune` 은 정리하는 멤버의 워크트리를 지웁니다. git 이 잃을 것이 없고(커밋 안 한 변경·추적 안 된 파일 없음 — 무시 파일은 괜찮음), 그 이슈에 엔진이 돌고 있지 않고, 엔진 자신의 경로와 브랜치 `gld/<N>` 이며, GitHub 에 없는 커밋이 없는 워크트리만 지웁니다(그런 워크트리는 남기고 flow 가 알립니다) — 당신이 만든 워크트리는 절대 건드리지 않습니다. 폴더와 git 의 등록만 지우고 브랜치 `gld/<N>` 은 항상 남으므로 `git worktree add ../.gld-<repo>-<N> gld/<N>` 로 되살릴 수 있습니다. `engine.py records worktrees --checkout .` 이 엔진 워크트리마다 어떻게 될지(14일 넘게 활동 없고 열린 PR 없는 것 포함)를 보여 주고, `--apply` 와 함께 `--pick` 으로 고른 것만 지웁니다. `false` 면 예전처럼 모든 이슈 워크트리를 남깁니다 |
| `local-test-cases` | `off` | — | 1.5.11 — 엔진의 test-cases 세션을 이 기계의 로컬 모델(Ollama, 루프백. `engine.py llm setup --review --steps …,test-cases` 의 스모크를 num_ctx 64k 대로 통과해 있어야 함)이 먼저 맡습니다: 추정 입력이 `review.size_ratio` × num_ctx 안이고 기계의 heavy-run 잠금이 바로 비어 있을 때만 — 아니면, 서버가 없으면 바로 Claude 세션. context overflow·runaway·자체 15분 상한·무출력·결과 없음·문서 없음·`ac-coverage` 검사 실패면 로컬이 쓴 것을 되돌리고 같은 시도 안에서 Claude 세션이 돕니다 — 질문 없음, 시도 수 그대로. `/gld status`·digest 장부·`metrics` 가 로컬 성공·대체 수와 이유를 셉니다(`commands/engine/llm.md`). 리뷰 좌석은 Claude 그대로 |

**끄는 법.** 1.2.0 은 표에서 `code-comments` 위의 `on` 8개를, 1.3.0 은 `code-comments`·`test-files-not-irreversible`·`evidence-facts` 도 기본으로 켠다. 설정에 적지 않은 스위치는 기본값을 따른다. `.claude/guild/config.json` 에 `false` 를 적어 PR 로 커밋한다: `"features": {"delta-review": false}`. 엔진은 기본 브랜치의 파일을 읽으므로 머지 뒤 다음 실행부터 적용된다.

### 샌드박스 예외

엔진의 실행(저장소의 이름 있는 명령)은 샌드박스 안에서 돈다. 저장소는 명령에 필요한 것을 `.claude/guild/config.json` 의 `sandbox_exceptions` 로 연다 — 사람이 쓰고 사람이 머지한다. 엔진은 베이스 커밋의 파일만 읽으므로 브랜치가 스스로 열 수 없다. 없으면 닫힘. 판정 역할에는 주지 않는다.

| 예외 | 여는 것 | 대상 |
|---|---|---|
| `allow_hosts` | `registry_hosts` 외에 이 네트워크 호스트들 | 실행, developer |
| `allow_write` | 이 폴더들에 쓰기(`{user_tmp}` = macOS 사용자 임시 폴더) | 실행, developer |
| `allow_local_binding` | 로컬 포트의 서버와 이 기계로의 연결 | 실행, developer |
| `weaker_network_isolation` | macOS 신뢰 서비스(일부 도구의 TLS) | 실행, developer |
| `browser` | 1.4.2, macOS — `e2e` 명령용 Chromium: `playwright-chromium@<버전>`, 저장소가 쓰는 Playwright 의 정확한 버전. `allow_local_binding` 필요 | `commands.e2e` 실행만 |

**e2e 브라우저(1.4.2).** macOS 에서는 샌드박스 안에서 Chromium 이 뜨지 않는다. `browser` 를 쓰면 엔진이 `e2e` 명령을 돌릴 때마다 옆에 Chromium 을 띄우고 실행과 함께 끝낸다. 명령 자체는 다른 명령과 똑같은 샌드박스 안에 있고, Playwright 테스트 러너가 그 브라우저에 연결한다(`PW_TEST_CONNECT_WS_ENDPOINT` — 저장소 파일 변경 없음). 브라우저는 자기만의 경계를 가진다: 외부 호스트가 없고 쓸 수 있는 임시 폴더가 하나뿐인 샌드박스 프로필에, Chromium 이 등록하는 Mach 이름용 고정 규칙 두 줄. 브라우저를 띄우는 Playwright 는 **사람이** 기계·버전마다 한 번 설치한 것이고, 역할이 바꿀 수 있는 저장소의 `node_modules` 는 쓰지 않는다:

```bash
npm install --prefix ~/.gld/playwright/1.59.1 --ignore-scripts playwright-core@1.59.1
node ~/.gld/playwright/1.59.1/node_modules/playwright-core/cli.js install chromium-headless-shell
```

```json
"commands": {"e2e": {"cmd": "pnpm build:e2e && pnpm test:e2e", "collects": ["e2e/**/*.spec.ts"]}},
"sandbox_exceptions": {"allow_local_binding": true, "browser": "playwright-chromium@1.59.1"}
```

- 이제 `e2e` 는 로컬에서 확인된다: `not_checked_locally` 에서 그 항목을 빼고, `.claude/guild/procedures/*.yaml` 에 `e2e` 단계를 두고(없으면 더하고), 먼저 기본 브랜치에서 그 명령이 초록이게 한다 — 베이스 점검이 돌린다(`engine.py base-check`). `e2e-evidence` 를 켜면 `collects` 안의 재현도 엔진이 돌린다.
- 페이지는 외부 호스트(웹 폰트, 분석)에 닿지 못한다. "콘솔 오류 0"을 확인하는 테스트는 그 요청을 막거나 대체해야 하고, 외부 호스트에 달린 실패(웹 폰트가 도착하며 레이아웃이 움직이는 경우)는 여기서 나타나지 않는다 — 그때의 초록은 증명이 아니다.
- Chromium 만 된다. Playwright 설정의 `launchOptions`(인자, channel, headed)는 이미 떠 있는 브라우저에 먹지 않는다. 환경 변수를 버리는 명령(turbo strict 모드)은 이 변수를 넘겨야 한다.
- 저장소가 Playwright 를 올리면 같은 PR 에서 이 버전도 바꾼다. 1.4.2 전 엔진은 이 키를 거부한다.

**샌드박스가 여전히 못 하는 일 (1.4.3).** 역할 세션에서는 브라우저가 뜨지 않는다: Chrome·Playwright 를 모는 저장소 스크립트(svg 래스터화, 스크린샷, og 이미지)는 거기서 돌지 않는다. plan-gate 리더가 이 사실을 받고, 역할이 그 일을 만나기 전에 그 몫을 어디로 보낼지 정한다 — 엔진이 돌리는 e2e 테스트(위 `browser` 가 있을 때), 등록된 `outside_checks`, 또는 사람이 하는 수동 체크리스트. 또 리뷰는 모든 변경 파일을 열 수 없다: git 이 바이너리로 보는 파일(이미지·폰트)은 감사의 `reviewed` 필수 목록에서 빠지고, 열지 못한 것은 PR 본문 「엔진 밖에서 사람이 확인할 것」에 사람 체크박스로 남는다 — 엔진은 그것 때문에 멈추지 않는다.

### 저장소별 계약서 덮어쓰기 (1.4.0, `repo-contracts`)

저장소는 엔진이 단계를 돌리는 방식을 **차이 한 장**으로만 바꾼다 — `.claude/guild/contracts/overrides.json` 과 그
파일이 가리키는 글: 한 단계의 과제 글에 덧붙일 문장, 단계에 더할 check·읽을 문서, 단계 선택이 늘 남길 단계, 낮출
상한, 저장소 자신의 방법. 플러그인 허용 목록 안에서 더하기·조이기만 되고 빼기·바꾸기·올리기는 없다(느슨하게 하는 것은
플러그인 기본값, 사람의 결정). 파일은 사람이 머지하는 `/gld evolve` PR(제안 종류 `override`)로만 들어오고, 스위치가
켜져 있으면 엔진이 이슈마다 base 에서 읽고, 잘못된 파일이면 시작을 거부하며, 이슈·세션이 무엇으로 돌았는지 남긴다(state,
brief, digest `ov`, 작업 일지, `feed issue`). `engine.py contracts check` 가 파일의 상태 — `current`, 플러그인을 올린
뒤의 `stale`(계속 적용), `redundant`, `unknown-target`, `invalid` — 와 플러그인과 어긋난 절차·역할 프로필 사본을 보이고,
`/gld update` 가 이를 보고하며, `engine.py contracts report` 가 항목마다 닿은 범위를 보인다. 재생(`--variant override
--override FILE`)과 평가 세트(`--override FILE`)로 제안 전에 시험할 수 있다. 자세히: `skills/gld/commands/engine/contracts.md`.

### Feed v1(도구용)와 대시보드

`engine.py feed snapshot | issue | review | sprint | watch` 는 엔진 기록을 약속된 한 가지 모양 **feed v1**
(`skills/gld/engine/data/feed/v1-fields.json`, `schemas/feed-v1-*.schema.json`)의 JSON 으로 출력합니다. 읽기 전용,
네트워크·세션 없음. `engine.py dashboard build | watch | path` 는 그것으로 `~/.gld/dashboard/` 에 정적 HTML 을
그립니다(서버·JavaScript 없음) — `/gld dashboard` 가 열어 줍니다. `status --json` 은 약속 **밖**입니다. 바깥 도구는
feed 를 읽습니다(`commands/engine/feed.md`).

- **약속**(1.3.0 공개부터. 1.3.0-dev 동안은 필드가 바뀔 수 있음): 봉투(`schema` "gld-feed", `version`, `minor`,
  `kind`, `generated_at`, `engine`, `cursor`, `text`, `problems`, `data`), 모든 필드의 이름과 형, 닫힌 값 목록(`kind`,
  보드 `column`, 시도 `state`, 리뷰 대기함 `why`), 명령·인자 이름, 종료 코드(0 · 2 인자 오류 · 4 거부). 필드·kind
  추가는 `minor` 만 올립니다 — 모르는 필드는 무시하고, 열린 값 목록(단계 id·reason 코드·역할·사건·템플릿)의 모르는
  값은 그대로 보여 주세요. 깨지는 변경은 `version` 을 올리고, 한 minor 동안 `--schema 1` 로 옛 모양도 냅니다.
  약속 밖: 글 필드의 내용, `problems[].detail` 문장, 배열 순서(이슈는 최신순·단계는 state 순서만 약속).
- **기록 밖으로 나가지 않는 것:** 절대경로(`$GLD`·`$RECORDS`·`~` 로 바꿈), remote URL, 세션·댓글 id, 역할 지시문,
  settings·샌드박스 파일, stop·리더 노트, 사람 답 본문, 보안 발견 본문(개수만). 글은 가리고 길이를 자릅니다.
- **private 저장소:** feed 가 표시하지만(`repos[].private`) 제목·노트는 글 필드에 남습니다. **feed 출력이 이 기계를
  떠날 때는 항상 `--no-text`**(글 필드 전부 null), 대시보드 폴더는 공유하지 마세요.
- **폴링:** `feed snapshot --changed-since <cursor>` 는 그 출력 이후 바뀐 것만, `feed watch` 는 JSON 줄(스냅숏, 그다음
  변경분)을 냅니다.

### 로컬 모델 (선택, 1.3.0)

이 기계의 로컬 모델(Ollama, 루프백만 — 기본 `qwen4:35b-a3b-q4_K_M`. 플러그인은 둘 다 설치하지 않으니 `ollama pull …`
은 직접)이 **엔진 기록의 글 필드**를 사람용으로 압축·분류합니다: 대시보드 이슈 페이지의 경위, 빨간 실행의 실패 종류
(`lint`, `doc-lint` … — 규칙이 먼저, 모델은 규칙이 `unknown` 인 것만), `metrics` 미분류 멈춤의 분류 힌트, `evolve signals`
사람 리뷰 지적의 종류, 스프린트 경위. 판정·라우팅·GitHub 쓰기·역할 지시문에는 **절대** 쓰지 않습니다: 엔진 실행은
모델을 기다리지도 부르지도 읽지도 않고, 모델이 꺼져 있거나 틀려도 엔진 동작은 바이트 그대로입니다.

- **스위치 둘 다 켜야:** 저장소의 `features.local-llm`(기본 꺼짐)과 이 기계의 `~/.gld/llm.json`(`engine.py llm setup`
  이 모델을 확인한 뒤 씀. 파일 없음 = 꺼짐). `GLD_LLM=off` 는 한 번에 모두 끕니다. 꺼지면 모든 화면·출력이 예전 그대로.
- **검사 통과한 것만 보임:** 답은 닫힌 값이거나 검사를 통과한 짧은 글(숫자·`#N` 은 입력에 있는 것만, 결말 낱말 금지 —
  상태는 기록의 머리줄이 말함, 인용 줄은 글자 그대로). 실패는 대체 경로(머리줄, 규칙 종류, 힌트 없음) — 곧바로 재시도도,
  Claude 대체도 없음.
- **무거운 작업:** 한 번에 한 묶음, 엔진·스프린트가 안 돌 때만(mode `idle`), 다른 모델이 올라와 있으면 안 함, 무거운 작업
  잠금은 한 번만 시도하고 최대 90초·6회 쥐고, 끝나면 모델을 내림. `engine.py llm worker` 가 이어서 처리(대시보드 watcher
  가 띄움). 답은 `~/.gld/llm/`(0600)에만, 기록에는 쓰지 않음.
- `engine.py llm status | setup | run | worker | eval | eval-set` — `skills/gld/commands/engine/llm.md`.

### watch — 엔진 자신의 반복 문제 (1.4.0)

`/gld watch` 는 Guild 자체를 개선하는 세션용입니다. `engine.py watch scan` 은 엔진이 이미 가진 기록 — 사건,
이슈마다의 정지·시도·비용, 사람의 재실행, 엔진 제안함 — 을 **모델 없이** 읽고, 같은 곳의 같은 문제를 발견 하나로
묶어(`w:<sha12>`, `~/.gld/watch/findings.jsonl`) 그곳을 마지막으로 고친 뒤 2번 나면 띄웁니다. `watch wait` 는
백그라운드로 돌다가 새 발견이 뜰 때만 끝나므로, 기다리는 동안 세션은 아무것도 쓰지 않습니다. `watch next` 는 발견
종류마다 허용된 다음 행동을 계산합니다 — L0 조율자의 그림자 판정(`watch mark`, `watch report`: 정밀도·재현율),
L1 제안서, L2 엔진 개발 저장소의 실험 초안 — 단계는 성공률로만 오르고, evolve 를 시작하거나 엔진을 고치지
않습니다. 저장소 환경 문제(기본 브랜치 빨강, 흔들리는 테스트)는 그 저장소의 것: `features.watch-issues` 를 켜면
`watch file-issue` 가 그 저장소에 `guild:watch` 이슈 하나를 엽니다. 호출: `skills/gld/commands/engine/watch.md`.

### 코드 건강과 방법론 통계 (1.4.0)

엔진이 저장소의 **코드 건강**을 직접 잰다 — 외부 도구·모델 세션 없음 — 그리고 저장소가 아닌 엔진 홈에 둔다
(`skills/gld/commands/engine/health.md`):

- `engine.py health scan --repo O/N --git DIR` — 기본 줄 커밋을 한 번 잰다(몇 초): 제품 파일마다 긴 함수·중첩·중복 줄,
  90일 변경·fix 빈도, 테스트 연결, import 그래프와 순환, 핫스폿 점수. `health show` · `health trend`(최신 대 30~90일
  전 중앙값)는 남긴 것을 읽는다.
- `engine.py health candidates --repo O/N --github` — 리팩터·안전망 이슈 후보를 점수 순으로, 지금 상한이 허락하는 수와
  함께(열린 2·주기당 1·30일 4·최근 시작 10건 중 2·같은 폴더 냉각 60/90일). 읽기 전용.
- `engine.py metrics methods` — 엔진 기록에서 템플릿 × 단계별 재시도 비율·되돌아감·비용 몫·지적→변경·탈출과 빼기·더하기
  후보. 두 저장소에서 같은 표시가 나오면 저장소가 아닌 엔진의 문제로 본다.
- 스위치 두 개, 둘 다 꺼짐: `health-facts` 는 리더(플랜·완료 게이트)와 설계 작성 역할에게 사실을 준다 — 멈춤·질문 없음.
  `health-propose` 는 건강 이슈 초안을 만들고 스프린트 refactor slot 이 후보로 초안을 쓰게 한다(이슈는
  `evolve issues` 의 장치로 열림, `--dry-run` 은 보고만). 건강 PR 머지는 늘 사람이 하고, 머지 없이 닫은 건강 이슈의 폴더는 90일 냉각된다.
- **운영:** 머지가 몇 건 쌓이면(스프린트 retro, 흐름의 N건마다) `health scan`, 그 자리에서 `health trend`, `/gld
  evolve` 전에 `metrics methods` 를 본다. `health-facts` 는 한 저장소에서 5이슈 써 본 뒤 다음 저장소로. 기록된 플랜·완료
  게이트를 사실을 넣어 다시 돌리기: `engine.py replay run --variant health`(유료, 그 세션 시점의 사실만 — 그 뒤의 것은
  없음).

## 라이선스

MIT
