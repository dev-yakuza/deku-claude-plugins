title: deps: 의존성 갱신 묶음 (patch·minor)
labels: guild:maintenance, type:feature, guild:ready

엔진의 유지보수 수집기(`engine.py maintenance`, features.maintenance)가 모은 의존성 갱신입니다 — patch·minor 만(major·엔진 밖은 사람 판단 목록). 인수 기준은 이 이슈의 analyze 가 아래 초안에서 다듬습니다.

**갱신할 것**

| 패키지 | 생태계 | 현재 | 목표 | 출처 |
|---|---|---|---|---|
| `path` | pub | 1.8.3 | 1.9.0 | GHSA-cccc-cccc-cccc · PR 2191 · moderate |
| `shared_preferences` | pub | 2.2.2 | 2.3.0 | PR 2194 |

**인수 기준 초안**

- 표의 각 패키지가 목표 버전이다(manifest·lockfile).
- 목표 버전은 정확히 표의 값이다 — 그 뒤에 나온 patch·minor 는 넣지 않는다(`^목표` 같은 범위 제약이 더 높게 풀리면 lockfile 을 표의 버전에 맞춘다; 더 새 버전은 다음 묶음의 몫).
- 기존 테스트·lint·build 가 초록이다.
- lockfile·manifest 만 바뀌고, 코드 변경은 깨진 API 를 고치는 것뿐이다.
- iOS 네이티브 플러그인이 있는 패키지면 `ios/Podfile.lock` 갱신(`pod install`)은 사람이 한다 — CocoaPods 는 샌드박스에서 레지스트리에 닿지 않는다(직접 DNS). 필요하면 PR 체크리스트에 남긴다.

**Dependabot**

엔진은 Dependabot 의 PR 에 쓰지 않습니다(댓글·닫기·리베이스 0). 이 이슈의 PR 이 머지되면 Dependabot 이 같은 버전을 보고 자기 PR 을 스스로 닫습니다.
---tail---
Dependabot: #2191, #2194
