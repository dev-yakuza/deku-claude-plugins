<!-- guild:sprint:stack -->
**스택 PR (스프린트 #700)**

- 스택: 이 PR은 #101 위에 있다 — 먼저 머지할 것
- 이 diff는 `gld/101` 위의 변경만 담습니다
- draft — 아래 PR이 머지되면 `/gld sprint sync`가 기본 브랜치를 머지·검증하고 ready로 바꿉니다
<!-- /guild:sprint:stack -->

**리뷰어가 볼 것**

1. 신고 없는 예외 (엔진이 변경에서 찾음): 테스트 파일 삭제 1건 — `test/old_test.dart`
2. 신고 없는 예외 (엔진이 변경에서 찾음): skip·only 추가 1건 — `test/quiz_test.dart`
3. 신고 없는 예외 (엔진이 변경에서 찾음): 골든(기준 이미지) 변경 2건 — `test/goldens/a.png`, `test/goldens/b.png`
4. 사람이 허용한 기존 테스트 수정(내용만): `test/settings_test.dart` — 이 PR에서 바뀌었습니다
5. 불안정(flaky) 표시: `test` 시도 1 — 실패 뒤 같은 트리 재실행에서 통과했습니다. 판정은 실패 그대로입니다(I8)
- 그 밖 11건은 작업 기록(첫 댓글)의 「가정과 검토할 결정」에 있습니다.

**무엇을 바꿨나**

리더 요약이 없어 엔진이 기록한 사실로 만든 요약입니다.

- 바뀐 파일 6개 — 검증 경로 1개, 그 밖 5개
- 실행 단계 9개 통과, 건너뜀 1개 (최종 HEAD `cccccccccccc`)
- AC 4개 — 리더 판정 met 3 · manual 1

**사람이 확인할 것 (Manual Test Checklist)**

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

**분리한 후속 이슈**

- 이 PR 뒤 `create-followups` 단계가 처리합니다: 후속 이슈 2건 · 중복 댓글 1건 · 미룬 요구 묶음 1건

**범위 밖이지만 포함한 수정**

- F1 · bug · `lib/sheet.dart` — blocks AC 2 @bob (발견 tech-lead/design, 처리 implement, 리더 판정 keep)
- F2 · security — 내용은 쓰지 않습니다(E21) (발견 auditor/review-audit, 처리 fix-discovery, 리더 판정 keep)

작업 기록(인수 기준 판정 상세, 요구 ↔ AC 대응표, 검증 범위, 리더 결정 전부, 단계 이력·재시도·비용)은 이 PR 의 첫 댓글에 있습니다 — 엔진이 회차마다 같은 댓글을 고칩니다.
