**리뷰어가 볼 것**

1. 분석의 가정 8개 — 틀리면 알려 주세요: 이 이슈는 테스트만 추가하는 안전망 작업이다. `lib/` 의 운영 코드는 바꾸지 않는다(`safety_net: only`). 외 7개
2. 바뀐 검증 경로: `test/features/kanji_detail_modal/widgets/kanji_strokes_section_probe_safety_net_test.dart`

**무엇을 바꿨나**

리더 요약이 없어 엔진이 기록한 사실로 만든 요약입니다.

- 바뀐 파일 5개 — 검증 경로 1개, 그 밖 4개
- 실행 단계 9개 통과, 건너뜀 0개 (최종 HEAD `ef3059a87337`)
- AC 10개 모두 충족 (리더 판정)

**사람이 확인할 것 (Manual Test Checklist)**

- 이 절차에는 qa 단계가 없습니다(수동 확인 항목 없음).

**범위 밖 발견**

G = 이번 실행에서 역할이 찾은 범위 밖 발견 (Guild 발견 번호 — 이슈나 다른 PR의 번호와 무관)

- [후속 이슈 — dry-run, 만들지 않음] G1 · test-gap · `test/features/kanji_detail_modal/controller/related_words_query_test.dart:374 (그룹 '조회 속도')` — 벽시계 시간 20ms 단언이라 전체 스위트를 동시 12개로 돌릴 때 부하로 흔들립니다. safety-net-proof에서는 麟의 warm-max가 23.6ms로 나와 `--fail-fast`가 나머지 테스트를 `did not complete`로 중단시켰습니다. 한자 모달 폴더만 돌렸을 때는 4~10ms였습니다. 이 이슈의 AC와는 무관해서 고치지 않았습니다.

**분리한 후속 이슈**

- dry-run — 만들지 않음: 후속 이슈 1건 · 중복 댓글 0건 (만들었을 내용은 엔진 로컬 기록)

작업 기록(인수 기준 판정 상세, 요구 ↔ AC 대응표, 검증 범위, 리더 결정 전부, 단계 이력·재시도·비용)은 이 PR 의 첫 댓글에 있습니다 — 엔진이 회차마다 같은 댓글을 고칩니다.
