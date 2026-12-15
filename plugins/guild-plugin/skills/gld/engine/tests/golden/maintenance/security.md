title: fix(deps): http 1.2.2 — high 보안 경고
labels: guild:maintenance, type:bug, guild:ready

엔진의 유지보수 수집기(features.maintenance)가 찾은 보안 경고입니다 — 심각도 high, 고친 버전 있음. 흐름은 이 이슈를 줄 맨 앞에서 시작합니다(이어하기·답한 것 다음).

**경고**

| 패키지 | 생태계 | 경고 | 심각도 | 고친 버전 | 출처 |
|---|---|---|---|---|---|
| `http` | pub | GHSA-aaaa-aaaa-aaaa | high | 1.2.2 | GHSA-aaaa-aaaa-aaaa · PR 2188 |

**재현**

- Dependabot alert 또는 `commands.audit` 출력이 이 패키지의 경고를 보여 준다.

**인수 기준 초안**

- `http` 가 1.2.2 이상이다(manifest·lockfile).
- 기존 테스트·lint·build 가 초록이다.
- 경고가 더는 나오지 않는다(`commands.audit` 이 있으면 그 출력, 머지 뒤 Dependabot alert).
---tail---
Dependabot: #2188
