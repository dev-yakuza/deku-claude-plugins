**인수 기준 (AC)**

- AC #1: The settings screen "quiz screen" section shows a "quiz type" row. [must]
- AC #2: Tapping the row opens the existing selector sheet; its sections and the select-all behaviour are the same as when opened from the review screen. [must] - detail: the sheet is not copied
- AC #3: The summary on the right reflects the current selection and updates when it changes. [must]
- AC #4: The selection survives an app restart. [should]

**미룬 요구**

리더의 `replan`(범위 축소)으로 이번 PR에서 뺀 요구입니다. AC가 없고, `create-followups`가 후속 이슈 하나로 분리합니다.

- R9: export the list

**이슈 요구 ↔ AC 대응표**

| 이슈 요구 | AC |
|---|---|
| Show the quiz type in settings | AC #1 |
| Reuse the selector sheet | AC #2, AC #3 |
| Keep the choice after restart | AC #4 |

**가정과 검토할 결정**

- 가정: The settings screen may import the review screen's selector (the layering rule is still a draft).
- 가정: The summary label for "all" is decided in design.
- 신고 없는 예외 (엔진이 변경에서 찾음): 테스트 파일 삭제 1건 — `test/old_test.dart`
- 신고 없는 예외 (엔진이 변경에서 찾음): skip·only 추가 1건 — `test/quiz_test.dart`
- 신고 없는 예외 (엔진이 변경에서 찾음): 골든(기준 이미지) 변경 2건 — `test/goldens/a.png`, `test/goldens/b.png`
- 신고된 예외: 기존 테스트 수정 1건 — `test/settings_test.dart` — 역할이 밝힌 이유: AC 2 changed the count
- 신고된 예외: 설계와 다른 구현 — the row is a switch, not a list — 이유: the design's list had one entry
- 신고했지만 변경에서 찾지 못한 예외 1건 (브랜치가 바꾼 파일에 그 경로가 없음) — golden-change `test/goldens/gone.png`
- 복잡도가 크게 늘었습니다 (엔진 측정, 이 저장소 기준값 대비): 깊은 줄 40/100줄 (선 32), 최대 중첩 14 (선 12) — 더 단순하게 쓸 수 있는지 봐 주세요
- major 지적 (review-design): `src/settings.ts:12` — the summary label is computed twice
- 불안정(flaky) 표시: `test` 시도 1 — 실패 뒤 같은 트리 재실행에서 통과했습니다. 판정은 실패 그대로입니다(I8)
- 거절된 쓰기 (implement 시도 1): Write `/wt/.claude/agents/x.md`
- 되돌리기 어려운 변경 (hard-to-revert, notify): `db/migrations/007_quiz.sql` (implement)
- 되돌리기 어려운 변경 (external-side-effect, human-decision): `deploy/app.yaml` (implement) — 사람 승인 2026-11-25T01:00:00Z
- 저장소 설정이 기본보다 낮춘 수준: human-executed 기본 notify → proceed

**신고·대조**

엔진이 브랜치 변경(merge-base..`bbbbbbbbbbbb`, `implement` 시도 2의 보고)에서 찾은 신고 대상과 역할이 신고한 예외를 맞춰 본 건수입니다. 항목은 「가정과 검토할 결정」에 있습니다.

- 신고됨 1 · 미신고 4 · 신고했지만 변경에 없음 1 (항목 5, 바뀐 파일 7)

| 종류 | 항목 | 신고됨 | 미신고 |
|---|---|---|---|
| 테스트 파일 삭제 (`test-deleted`) | 1 | 0 | 1 |
| skip·only 추가 (`skip-added`) | 1 | 0 | 1 |
| 기존 테스트 수정 (`test-modified`) | 1 | 1 | 0 |
| 골든(기준 이미지) 변경 (`golden-change`) | 2 | 0 | 2 |

- 엔진이 계산하지 않는 종류의 신고: 설계와 다른 구현 1
- 판단하지 못한 것: `owners`
- 복잡도 (제품 코드 + 100줄, 이 저장소 기준값): 깊은 줄 40/100줄 (선 32) · 최대 중첩 14 (선 12) · 가장 긴 새 함수 22줄 (선 50) · 중복 줄 0 (선 12) — 선을 넘은 지표 2개 — 크게 늘었음 (2개 이상이면 크게)

**검증 범위**

엔진이 기록한 사실(facts)로 만든 표입니다 — 역할이 쓰지 않았습니다.

| 단계 | 명령 | 결과 | 시도 | 검증한 HEAD |
|---|---|---|---|---|
| `ac-format` | `ac-format` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |
| `ac-coverage` | `ac-coverage` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |
| `setup` | `setup` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |
| `repro-red` | `repro-red` | 통과 (엔진 판정 — 조건 충족) | 2 | `cccccccccccc` |
| `lint` | `lint` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |
| `typecheck` | `typecheck` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |
| `test` | `test` | 통과 (종료 코드 0) | 2 | `cccccccccccc` |
| `build` | `build` | 건너뜀 (not checked locally (Xcode in srt)) | — | — |
| `e2e` | `e2e` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |
| `verify-gate` | `verify-gate` | 통과 (종료 코드 0) | 1 | `cccccccccccc` |

**로컬에서 확인하지 않은 항목**

- e2e_test/e2e_test — needs an Android emulator
- build: flutter build windows — other platform

**Manual Test Checklist**

<!-- guild:manual-qa -->
## Manual Test Checklist
Only what automated tests cannot verify:
- [ ] Open settings on a phone → the quiz type row is shown (AC #3)
<!-- /guild:manual-qa -->

**범위 밖 발견**

G = 이번 실행에서 역할이 찾은 범위 밖 발견 (Guild 발견 번호 — 이슈나 다른 PR의 번호와 무관)

- [후속 이슈] G1 · bug · `lib/review_screen.dart` — select-all ignores #12 @alice
- [무시한 발견] G2 · debt · `lib/settings.dart` — old layout helper
- [중복] G4 · test-gap · `test/sheet_test.dart` — the sheet had no test
- 보안 발견 1건 — 내용은 PR 본문에 쓰지 않습니다(E21). 비공개 저장소면 후속 이슈, 아니면 엔진 로컬 기록(`/gld status`)

**범위 밖이지만 포함한 수정**

- F1 · bug · `lib/sheet.dart` — blocks AC 2 @bob (발견 tech-lead/design, 처리 implement, 리더 판정 keep)
- F2 · security — 내용은 쓰지 않습니다(E21) (발견 auditor/review-audit, 처리 fix-discovery, 리더 판정 keep)

**인수 기준 판정 (리더)**

리더(LLM)가 쓴 판정입니다 — 엔진이 확인한 사실이 아닙니다. 엔진은 모든 AC의 판정 유무, `unmet` 없음, `manual` AC의 체크리스트 참조만 확인했습니다.

| AC | 판정 | 근거 (리더) |
|---|---|---|
| AC #1 | met | settings.ts adds the row; test/settings_test.dart covers it |
| AC #2 | met | same sheet \| reused @alice |
| AC #3 | manual (수동 확인) | visual check, see the checklist |
| AC #4 | met | restart test |

**리더 결정**

- check#1 `plan-gate`: `plan` · 이유 `fits-template`
- leader#1 `blocked`: `rerun` → `implement` · 이유 `real-defect` — Rerun implement: the sheet is copied, not reused.
- check#1 `done-gate`: `approve` · 이유 `acceptance-met` — Ship it.

**분리한 후속 이슈**

- 이 PR 뒤 `create-followups` 단계가 처리합니다: 후속 이슈 2건 · 중복 댓글 1건 · 미룬 요구 묶음 1건

**사람이 기각한 지적**

- `review` 시도 2 (HEAD `cccccccccccc`, 2026-11-25T01:00:00Z) — 이유: not this Issue
  - x is slow

**재현 증거 (버그)**

엔진이 기록한 사실(facts)로 만든 표입니다. 판정 트리 = 기록 base의 새 worktree + `reproduce`가 바꾼 테스트 파일(HEAD blob).

| 사실 | 값 |
|---|---|
| 범위 (`reproduce` 시도 1의 변경이 test-code glob 안) | 통과 |
| 판정 트리에 올린 파일 | `test/settings_test.dart` |
| 판정 트리 `test` 1회 (빨강이어야 함) | 종료 코드 1 |
| 판정 트리 `test` 2회 (빨강이어야 함) | 종료 코드 1 |
| 기록 base `test` (녹색이어야 함) | 종료 코드 0 |
| 최종 `test` (수정 뒤 HEAD `cccccccccccc`) | 종료 코드 0 |

**새 템플릿 후보**: 예 — 리더가 표시했거나 plan이 카탈로그 단계를 2개 이상 더했습니다(evolve 입력)

**측정용 사실 경고**: 1건
