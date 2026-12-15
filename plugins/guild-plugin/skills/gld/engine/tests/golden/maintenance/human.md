title: deps: 의존성·보안 — 사람 판단 목록
labels: guild:maintenance, type:feature

엔진의 유지보수 수집기(features.maintenance)가 흐름에 넣지 않은 의존성·보안 항목입니다 — 사람 판단. 이 중 하나를 엔진에 맡기려면 이 이슈를 그 범위로 고치고 `guild:ready` 를 붙이세요(의존성 몫 안에서 시작합니다).

**사람 판단**

| 패키지 | 생태계 | 현재 | 목표 | 왜 | 출처 |
|---|---|---|---|---|---|
| `intl` | pub | 0.18.1 | 0.19.0 | major — 깨는 변경일 수 있음(major-dependency-upgrade) | PR 2191 |
| `actions/checkout` | actions | 4 | 5 | 엔진 밖 — 샌드박스가 이 레지스트리에 닿지 않음 | PR 2190 |
| `fastlane` | rubygems | 2.220.0 | 2.225.0 | 엔진 밖 — 샌드박스가 이 레지스트리에 닿지 않음 | PR 2192 |
| `lodash` | npm | — | — | 고친 버전 없음 | GHSA-bbbb-bbbb-bbbb · critical |
| `odd` | pub | — | — | 버전을 읽지 못함 | PR 2193 |
---tail---
Dependabot: #2190, #2191, #2192, #2193
