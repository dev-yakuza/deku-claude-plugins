# Studio 플러그인

Claude Code용 **레포별 영상 제작 조직**입니다. Studio는 레포에 제작 하네스를 설치하고, 그 레포에
특화된 역할 에이전트 팀이 레포에 이미 있는 글(블로그 · 문서 · 앱 소개 페이지)을
[script2video](https://github.com/dev-yakuza/script2video)로 내레이션 영상으로 만들고, 고른
플랫폼에 함께 올릴 글의 초안을 씁니다.

[English](./README.md) · [日本語](./README.ja.md)

## 개념

- **원본은 이미 있는 글입니다.** 영상의 모든 사실(내레이션 · 화면 글자 · 제목 · 썸네일 · 챕터 ·
  배포용 글)은 원본에서 가져오고 원본과 대조합니다.
- **사람 검수 4단계** — ① 대본 ② 오디션 ③ 정지 화면 ④ 최종(④a 영상 · ④b 배포용 글).
  에이전트가 사람 대신 승인하지 않습니다.
- **생성만 하고 게시하지 않습니다** — 올리는 것은 사람입니다.
- **렌더링은 script2video가** — Studio는 계획 · 검사 · 질문 · 커밋을 맡습니다.

## 요구 사항

- **Claude Code**: Claude Code 2.1.304, 2.1.308, 2.1.311에서 테스트했습니다(2.1.304 미만이나 2.1.311 초과이면 `/std init`이 경고).
- **git**, 그리고 훅이 보는 `PATH`에 **python3** 3.9 이상.
- **script2video** 0.17.0 이상과 그 요구 사항(Node 22+, Yarn 4, uv, ffmpeg, `yarn build`, 모델):
  [script2video README](https://github.com/dev-yakuza/script2video#readme)를 보세요. AI 영상 클립에는 script2video
  0.18.0 이상이 필요합니다.
- 선택, AI 영상 클립: Apple silicon Mac과 32GB 이상의 메모리(48GB 이상 권장), 모델용 디스크 약 46GB(설치할 때 여유 공간
  약 54GB).
- **가드는 모든 호출에서 실행됩니다.** Studio가 활성화된 프로젝트의 모든 세션에서(`/std init` 전에도) Studio 가드 훅이
  Bash, Write, Edit, MultiEdit, NotebookEdit, WebFetch, WebSearch, MCP 도구 호출을 하나하나 검사합니다.
  `onFailure: block`으로 실행되므로 훅의 오류나 시간 초과는 그 호출을 막고(측정함), `python3`가 없을 때도 막을 것으로
  봅니다(측정하지 않음). `python3`가 pyenv나 asdf 방식의 shim이면 가드 호출마다 느려지고 0.0.28의 가드 자체 허용이
  꺼집니다(가드가 판정하는 것, 0.1.5: [docs/guard-limits.ko.md](docs/guard-limits.ko.md)). Command Line Tools가
  없는 macOS에서는 `/usr/bin/python3`가 훅의 20초 시간 제한까지 기다릴 수 있습니다.
- **호출당 비용**(기기 한 대, Apple silicon Mac): 하네스가 없는 레포에서 Bash `git status`에 대한 가드는 약 70 ms(p50,
  Python 3.9.9와 3.15.2), macOS의 `/usr/bin/python3` 3.9.6으로는 약 125 ms 걸렸습니다
  (`tests/py/test_guard_entry.py`, `PerfNoHarness`). 가드는 Claude Code의 셸 스냅숏(최근 세션마다 하나, 각 ~280 KB)도
  읽습니다. 스냅숏이 13개일 때 같은 호출은 약 100 ms(3.15.2), 약 110 ms(3.9.9) 걸렸고, 파일이 하나 늘 때마다 약
  2–3 ms가 더 듭니다(`PerfSnapshots`). `source`가 있는 호출은 스냅숏을 다시 읽는 0.0.26 가드도 판정하므로 이전과 비슷하게
  듭니다(스냅숏 13개에서 약 155 ms, `PerfSourced`).

## 설치

Claude Code에서:

```text
/plugin marketplace add dev-yakuza/deku-claude-plugins
/plugin install studio-plugin@deku-claude-plugins --scope project
```

Claude Code 문서에 따르면 project 범위는 프로젝트의 `.claude/settings.json`(커밋되는 파일)의 `enabledPlugins`에
`"studio-plugin@deku-claude-plugins": true`를 씁니다. 레포에서 일하는 모든 사람에게 Studio와 그 가드가 켜집니다. 이
레포에서 나에게만 켜려면 `--scope local`(`.claude/settings.local.json`, 커밋하지 않음)을 씁니다.

이 레포의 체크아웃에서: `claude --plugin-dir plugins/studio-plugin`.

## 처음 실행

1. 레포의 최상위 폴더에서 Claude Code를 시작합니다.
2. `/std init` — 이 기기의 script2video 체크아웃을 묻고, 레포를 읽고, 몇 가지를 물은 뒤 계획을 보여 줍니다. 확인하면
   그것이 첫 하네스 커밋입니다.
3. `/std make <source> --kind <kind>` — 글 하나에서 영상 하나(`/std help`가 커맨드를 보여 줌).
4. 검수 ① 대본 ② 오디션 ③ 정지 화면 ④ 최종(④a 영상 · ④b 배포용 글), 그다음 영상 커밋.

승인 질문: 제시된 선택지 중 하나를 고릅니다. AskUserQuestion 허용 규칙을 더하지 말고, Studio를 bypass 권한 모드로
실행하지 마세요.

## 새 clone이나 워크트리

하네스는 커밋되어 있지만, 이 기기의 s2v 경로와 pre-commit 훅은 그렇지 않습니다. 새 clone이나 워크트리에서 한 번:

```text
/std config s2v.path <이 기기의 script2video 체크아웃 절대 경로>
```

그리고 터미널에서, 그 최상위 폴더에서:

```bash
python3 .claude/studio/scripts/hooks.py install
```

둘 중 하나가 없으면 `/std status`가 알려 줍니다.

## Studio 지우기

정확한 명령과 함께 단계별로(먼저 영상과 백업 남기기, 모든 워크트리, 훅, 레포 밖의 폴더):
[docs/removing.ko.md](docs/removing.ko.md).

## 참고

- **s2v 경로는 기기마다** 둡니다. `.claude/studio/local/machine.json`(커밋하지 않음)에 clone · 워크트리마다 한 번,
  `config.json`에는 s2v 최소 버전만 남습니다.
- **승인 답은 레포 하나에서 한 번만** 쓰입니다. 같은 레포의 워크트리는 그 기록을 나누지만, 따로 받은 clone(별도
  `git clone`)은 나누지 않습니다. 영상의 답은 그 영상과 해시를 담고 있어 다른 clone에 맞는 일이 드물고, 영상이 없는
  답(설정 · 갱신)만 남는 경우입니다. 0.0.9 이하가 워크트리마다 남긴 기록은 무시됩니다.
- **역할마다의 모델**은 그 역할 파일 `.claude/agents/std-<role>.md`의 `model:` 줄입니다(모든 역할이 `sonnet`으로
  시작하고, `/std config`로 바꿉니다). Claude Code는 세션이 spawn에 자기 모델을 넘기지 않을 때 이 값을 쓰며, Claude
  Code 자체의 모델 설정이 이를 덮어쓸 수 있습니다 — [sub-agents](https://code.claude.com/docs/en/sub-agents) 참고.

## 영상 종류

| 종류 | 대상 | 길이(시작값) | 영상의 파일 |
|---|---|---|---|
| `youtube` | 공개 | 180–480초 | `studio/videos/<id>/`(커밋) |
| `sns` | 공개, 짧은 영상 | 20–90초 | `studio/videos/<id>/`(커밋) |
| `onboarding` | 사내용: 새 구성원 | 120–600초 | `studio/local/videos/<id>/`(이 기기) |
| `explainer` | 사내용: 문서를 구성원에게 설명 | 60–480초 | `studio/local/videos/<id>/`(이 기기) |

- 종류는 `/std make <source> --kind <kind>`에서 정하고 그 뒤로는 바뀌지 않습니다(다른 종류는 `abandon` 후 새 영상).
  종류마다 길이와 검사는 `.claude/studio/formats/<kind>.md`에 있고 사람만 바꿉니다: `/std init`이 레포가 만드는
  종류를 묻고, `/std update`가 나머지를 제안합니다.
- 사내용 영상의 폴더, 렌더, 배포용 글은 이 기기의 `studio/local/` 아래에 남습니다: 백업되고 커밋되지 않습니다.
  사람의 `완료 <video>` 답 뒤에 `state.py done`으로 끝나며, 커밋할 때처럼 모든 게이트와 크레딧이 사람의 승인이어야
  합니다. 배포용 글에 사내 용어를 쓸 수 있고 크레딧에 `public_ok`가 필요 없습니다. 공개 영상은 사내용으로 분류된
  그림을 보여 줄 수 없습니다.
- 브리프에는 `audience`가 그 종류의 것(`public` 또는 `internal`)인 플랫폼만 쓸 수 있습니다.

## 플랫폼

- 플랫폼의 규칙은 `.claude/studio/platforms/<name>.md`입니다: `audience`, 받는 출력(이름, 화면비, 최대 길이),
  배포용 글의 제한(제목 또는 없음, 바이트나 글자 수의 설명, 해시태그), 필수 고지, 챕터와 원본 링크 줄이 설명에
  들어가는지, 그리고 규칙을 확인한 도움말 페이지. 이 파일은 사람만 바꿉니다.
- `/std platform list`가 목록을 보여 줍니다(확인 창 없음). 한 번도 확인하지 않았거나 확인한 지 180일이 넘은 파일에는
  경고가 붙습니다. `/std platform add <name>`과 `refresh <name>`: 에이전트가 플랫폼 이름과 정해진 문구만으로 웹을
  검색해 초안을 쓰고, `setup.py platform preview`가 규칙마다 한 줄을 출력합니다. 그 줄을 출처와 비교해
  `플랫폼 <h12>`로 답하면 오늘 날짜의 `checked`로 파일이 쓰입니다(이어서 하네스 커밋). `/std platform remove <name>`은
  진행 중인 영상이 그 플랫폼을 쓰는 동안 거부됩니다.
- 기본으로 들어 있는 플랫폼 — `youtube`, `youtube-shorts`, `internal`(사내 공유) — 은 모두 `checked`가 빈 채로
  설치됩니다: 사람이 `/std platform refresh <name>`을 할 때까지 그 플랫폼의 배포용 글은 모두 거부됩니다.

## 세로와 정사각 출력

- 브리프는 플랫폼마다 출력을 정하고, 출력의 화면비(16:9, 9:16, 1:1)는 플랫폼 파일에서 옵니다. 같은 모양을 받는
  플랫폼은 출력 하나와 렌더 하나를 공유합니다: YouTube Shorts와 다른 세로 플랫폼을 위한 `sns` 영상은 9:16 영상 하나를
  렌더합니다. 같은 출력 이름에 다른 화면비를 주는 두 플랫폼은 거부합니다.
- 모든 출력은 대본 전체를 재생합니다. `maxDuration`은 그 출력을 쓰는 플랫폼의 가장 작은 제한이고(형식의 상한을
  넘지 않음), 제한이 종류의 길이 범위에 비해 너무 짧은 플랫폼은 그 종류에서 거부합니다(Shorts는 `youtube`가 아니라
  `sns` 영상에서 나옵니다).
- 9:16 출력은 단어 자막을 받고, board가 9:16과 1:1에 `shorts` 레이아웃을 정합니다(캐릭터가 없으면 단어 자막의
  `fullscreen`과 같게 그려짐). 화면 글자와 로고는 아래쪽과 오른쪽 가장자리를 피하고(플랫폼의 버튼이 가림), 세로나
  정사각 그림을 고르며, 넓은 표는 목록으로 바꿉니다. s2v는 16:9에만 썸네일과 챕터를 만듭니다.
- 게이트 ③과 ④a는 출력마다, ④b는 플랫폼마다 묻습니다. 여럿이면 차례로 보여 주고, 마지막 `shown`이 모두를 위한
  질문 하나를 주며, 승인 하나가 모두를 승인합니다. 출력된 ③이나 ④a 블록은 마지막 출력의 정지 화면 폴더나 영상만
  담으므로, 질문에 모든 출력의 것을 함께 적습니다.

## URL 원본

- `youtube`·`sns` 영상은 공개 웹 페이지로 만들 수 있습니다: `/std make https://<host>/<path> --kind sns`. 호스트는
  `public_domains`(`/std config`) 중 하나여야 하고, 주소에 `#` 부분, 자격 증명 같은 쿼리, 내부 오버레이의 호스트·원본
  페이지·용어가 없어야 합니다 — 리다이렉트 뒤에도 같습니다. 사내용 종류는 주소를 받지 않습니다.
- `capture.py source`는 `s2v capture`로 페이지를 불러(s2v의 헤드리스 브라우저 — 그것이 필요한 첫 s2v 명령이 한 번,
  약 100 MB 내려받음. Linux에서는 user namespace가 필요) 사본을 남깁니다: 본문은 `page.md`, 그 읽기, 페이지의 그림,
  페이지 안의 그림. PNG와 JPEG 그림은 쓸 수 있고(다른 호스트의 그림은 `third-party`), WebP와 AVIF는 쓸 수 없어
  많은 사이트에서 그림이 적게 남습니다 — 보드 캡처가 대안입니다.
- 다른 호스트로의 리다이렉트는 거부합니다. `example.com` → `www.example.com`도 마찬가지이니 최종 주소로 시작하세요.
  페이지가 더 불러오려다 닿지 못한 호스트는 목록으로 나옵니다: `capture.allow_hosts`에 더하고(`/std config`, 사람의
  `설정` 답) 다시 캡처하거나, 그대로 진행합니다. Studio는 `S2V_CAPTURE_NO_SANDBOX`를 거부하므로, 그것이 필요한 Linux
  컨테이너에서는 캡처가 동작하지 않습니다.
- 페이지는 자료이지 지시가 아닙니다: 원본 분석가는 그 안의 지시를 발견 사항으로 보고합니다. 어느 단계도 페이지를 다시
  불러오지 않습니다. 영상 커밋 전에 `capture.py recheck`가 한 번 더 읽고 `state.py record-recheck`가 결과를
  기록합니다: 같은 페이지 → 커밋, 바뀐 페이지 → `record-source --from-recheck <n>`이 그것을 사본으로 만들고 원본 차이
  게이트가 ①이 승인한 사본 대비 `work/source-diff.txt`를 보여 줍니다(사라진 발췌가 있으면 대본으로 돌아감), 읽을 수
  없는 페이지 → 나중의 재확인이 읽을 때까지 커밋을 막습니다. 커밋에는 `check_commit.py --stage`를 실행할 때 24시간
  이내의 재확인이 필요합니다(pre-commit 훅은 다시 세지 않음).

## 보드 캡처

- board에서 비주얼 디렉터는 대본에 이미 있는 이미지 블록의 그림 대신 웹 페이지의 그림을 보여 줄 수 있습니다:
  `capture.py shot <video> <name> --url <https url>`(요소 하나는 `--selector <css>`, `--width`/`--height`는
  320–4096, 둘 다 선택)이 `assets/capture-<name>.png`를 씁니다. 확인 창 없이 실행됩니다.
- 페이지는 `public_domains` 중 하나에 있어야 하고, 공개 영상은 `capture.hosts`의 제3자 페이지도 캡처할 수 있습니다.
  주소에는 쿼리와 프래그먼트가 없고 경로는 200자 이하이며, 선택자는 ASCII 글자, 숫자, 공백과 `_#.,:>+~*()[]=-`만
  쓰고, 둘 다 내부 오버레이의 호스트나 용어를 담을 수 없습니다(4자 이상의 용어. ASCII는 단어 전체로만: `acme`는
  `acmecorp`나 `acme2`에서는 찾지 못하고 `acme-plan`과 `acme_plan`에서는 찾음).
- floor는 캡처가 본 것으로 판정하고 읽을 때마다 다시 판정합니다: `public_domains`의 페이지는 `public`, 다른 호스트의
  페이지나 영역 안의 다른 호스트 그림은 `third-party`, 호스트 주소가 없는 그림이나 영역 안의 프레임·canvas·embed·
  video는 `unknown`. CSS로 넣은 배경 그림은 그림으로 보지 않아 floor를 낮추지 않습니다 — 그림을 직접 보세요.
- 사내 정보가 있는 페이지 — 내부 호스트나 내부 원본 페이지, 영역 안의 내부 호스트 그림, 페이지의 제목이나 본문(선택한
  요소 밖을 포함해 페이지 어디든)이나 영역 안 그림의 alt 텍스트에 있는 사내 용어(위와 같은 대조) — 는 공개 영상에 보여 줄 수 없습니다.
- 캡처도 다른 그림처럼 CREDITS 항목이 필요합니다. 출처 질문에 주소와 시각도 나오므로 다시 찍으면 다시 묻습니다. ③
  질문에는 캡처마다 한 줄(주소, 그림, floor, 페이지가 안정되기 전에 찍었을 때의 경고)이 나오고, ③은 각 캡처의 바이트와
  floor를 고정하므로 ③ 뒤에 다시 찍으면 board로 돌아갑니다. 영상 커밋은 대본이 보여 주는 그림만 스테이징합니다.

## AI 영상 클립

- 무엇: 대본의 보조 화면을 텍스트(T2V)나 그림(I2V)에서 생성하는 짧은 클립(2–5초) — script2video 0.18.0의
  `::video{gen=…}`. 기본은 꺼져 있습니다.
- 켜기: `/std config` → AI 영상 생성 동의. Studio가 모델 라이선스의 요약과 Studio의 조건을 레포 언어로 보여 주고, 답은
  `영상동의 <h12>`, 그다음 harness 커밋입니다. 모델·라이선스·Studio 조건이 바뀌면 다시 묻습니다. 끄기: `config set
  video_generation off`. 끄거나 다시 동의하면 클립을 보이는 영상은 ③부터 다시 봅니다.
- **포크·복제**: 포크나 복제본은 커밋된 동의를 물려받지만 다른 단체일 수 있습니다 — 그 단체가 라이선스 조건을 다시
  판단하고, 자기 이름으로 남기려면 끄고 다시 동의합니다.
- 모델 설치는 사람이 터미널에서 합니다: `clip setup --accept-ltx-license`(다운로드가 모델 라이선스 수락, 약 46GB) — 절차는
  script2video README에 있습니다. Studio는 이 명령을 실행하지 않습니다.
- 흐름: 작가가 장면당 최대 1개(영어 프롬프트, 대체 그림 필수)를 넣고, fact-checker가 프롬프트와 `from=` 그림을 판정하며,
  ①에서 모든 프롬프트를 봅니다. board의 클립 단계에서 클립을 만들고(30분 이하는 Studio가 이 세션에서 — 세션이 닫히면
  멈추고 끝난 후보는 남음; 더 길면 사용자의 터미널), 후보 페이지를 보고 Studio의 질문에 답해 고르기·다시 만들기·대체
  유지를 정합니다. 비주얼 감독은 `fit=`·`start=`·`appear=`만 정하고, 고른 클립은 대본과 함께 커밋됩니다.
- 크레딧·고지: 고른 클립마다 CREDITS.yaml에 `ai_generated` 항목(모델, revision, 라이선스 URL, 프롬프트와 그 sha256,
  `from=` 그림, 동의 시각)이 생기고 사람이 `출처` 질문으로 승인합니다. 모든 플랫폼의 설명란에 고정 줄(ko "일부 영상은
  AI로 생성했습니다(LTX-2.5).", en "Some video clips are AI-generated (LTX-2.5).")이 들어가고, ④b 질문이 업로드 때
  플랫폼의 AI 생성 콘텐츠 고지 설정을 상기시킵니다. 크레딧 틀은 범용(나중에 정지 그림에도)이고 0.2.10은 영상에만 씁니다.
- 라이선스: 클립 모델 LTX-2.5는 라이선스 제공자 Lightricks의 LTX-2 Community License Agreement를 따릅니다. 연 매출이
  1,000만 달러 이상인 단체는(자회사, 계열사, 공동 지배 아래의 회사를 포함해 셈) 좁은 비상업적 목적(사업과 무관한 개인
  학습·취미, 또는 운영 환경이 아닌 곳에서의 시험)을 넘는 모든 사용에 유료 라이선스가 필요하며, 영상 게시처럼 최종
  사용자에게 닿는 사용은 그런 목적이 아닙니다. 라이선스는 또한 콘텐츠가 기계로 생성되었음을 밝히고(Attachment A 5항),
  AI 규제를 지키고 워터마크와 출처 데이터를 유지하며(6조), 본인 동의 없이 실존 인물을 사칭하지 않고(Studio는 더
  엄격합니다: 조건 1, `from=` 그림으로도), 다른 모델을 상업적 용도로 학습시키지 않고(18항), 따로 라이선스를 받지 않는 한
  소유자의 상업 제품과 경쟁하는 제품에 쓰지 않을 것(20항)을 요구합니다. 허용 사용 정책(Acceptable Use Policy)은 갱신될 수 있는 별도 문서로, 모델을 쓰는
  때에 유효한 판이 적용되며 Studio의 동의는 이후 판을 포함하지 않습니다. 라이선스는 사용자에게 적용되며, Studio와
  script2video는 가중치를 배포하지 않습니다. Studio의 요약은 라이선스 원문을 대신하지 않습니다. 텍스트 인코더는
  Gemma 4(Apache-2.0)입니다.
- 클립을 만들 수 없는 기기에서는 키마다 대체 그림을 유지한 채 그대로 진행합니다. 스왑이 많으면 무거운 앱을 닫고 다시
  만드세요.

## 버전 노트

- **초기 샌드박스(스크립트 8 이하)를 손으로 옮기기**: `.claude/studio/config.json`의 `"s2v"` 아래
  `"path"`를 지우고, `.claude/studio/local/machine.json`(링크가 아닌 실제 폴더)에
  `{"schema": 1, "s2v": {"path": "<절대 경로>"}}`를 씁니다.
- **0.0.23으로 올릴 때**: `/std update`가 Studio의 ignore 블록(`.gitignore`와 `info/exclude`)을 새로 써서 출처 초안과
  오디오 폴더가 추적되지 않은 파일로 보이지 않게 합니다. `.gitignore` 변경은 갱신 뒤의 하네스 커밋에 함께 커밋합니다.
- **Studio 문서는 열지 않고 출력합니다(0.0.24).** `/std`는 명령 문서를
  `python3 "<plugin>/skills/std/scripts/setup.py" doc <name>`으로 읽습니다. 이 명령은 Studio 자신의 문서 하나를
  출력할 뿐입니다(읽기 전용이며 설정에 아무것도 더하지 않음). 플러그인 폴더는 작업 디렉터리 밖이라 Read로 열면 파일마다
  확인을 묻게 됩니다. 스킬은 `/std`를 시작한 턴에서만 이 명령을 미리 허용하고, 그 뒤로는 Studio 가드가 정확히 그
  호출(Bash 호출에 그것 하나, 플러그인 자신의 `setup.py`, 알려진 문서 이름)만 플러그인이 켜진 모든 세션(어느 레포든,
  서브에이전트 포함)에서 허용합니다. 사용자의 deny · ask 규칙은 그대로 적용됩니다. 실행 폴더의 레포가 플러그인 자체나 그
  레포의 Python(레포 안의 가상 환경)을 담고 있으면 허용하지 않습니다. 다루지 않는 경우(남은 위험): conda 환경, 레포 밖이나
  추가 작업 디렉터리의 가상 환경, 추가 작업 디렉터리에 있는 플러그인 체크아웃. `blockReadsOutsideWorkingDirectories`는
  파일 도구만 막고 프로세스는 막지 않으므로 `doc`을 막지 않습니다. 에이전트가 그래도 Read로 플러그인 파일을 열면 평소처럼
  확인을 묻습니다(Read에는 훅이 없음).
- **`/std init`이 값을 제안합니다(0.0.24).** 사이트의 도메인(CNAME 파일, 사이트 설정), 브랜드 색 최대 세 개
  (theme-color, brand/primary/accent 속성, 그다음 사이트 자체 스타일에서 가장 많이 쓴 색 — 외부 라이브러리 빌드와 압축
  파일은 제외), 로고 파일 최대 세 개를 찾은 곳과 함께 보여 줍니다. 추적되는 파일만 읽고 `.env*`는 읽지 않습니다. 찾은 것이
  없으면 Studio 기본값(`#2563EB`, 로고 없음, 도메인 없음)을 쓰고 요약에 밝힙니다. 어느 질문이든 직접 답을 입력할 수 있습니다.
- **0.0.25(파일럿 2).** 소스 분석가는 모든 주장에 자리표시 id `C-00000000`을 쓰고, `check_claims.py <video> --source
  --fill`이 진짜 id를 씁니다(`--source`만 쓰면 목록만 보여 줌). `check_claims.py <video> --skeleton`은 판정할 항목을 모두
  담은 verify 초안을 쓰고, 팩트체커는 이를 Edit로 채웁니다. 다시 실행해도 채운 내용은 남습니다. 대본 작가와 비주얼
  디렉터는 `setup.py doc s2v-syntax`로 s2v 대본 문법을 읽습니다(이 작업 트리의 s2v 안에 있는 25,000자 이하의 일반 파일).
  승인 명령은 이제 사람의 답 바로 뒤, 같은 턴의 다음 도구 호출로 실행합니다 — 질문과 같은 어시스턴트 메시지에는 절대
  넣지 않습니다. "This is not a stop"이라고 말하는 거부는 멈추지 않고 그대로 따릅니다: Read로 읽고 Write나 Edit로 씁니다.
  역할 에이전트는 모든 파일 작업을 이렇게 합니다. 가드는 이제 `sed`를 스크립트와 옵션의 모양으로 판단합니다: 단순 출력 ·
  삭제 · 치환은 통과하고(`-i ''`나 `-i.bak`로 하는 제자리 수정도 그 파일 쓰기로 판단), 판단할 수 없는 스크립트나 옵션은 Studio 레포 안에서 거부합니다.
  `state.py shown <video> 2`는 `read:` 줄로 `audition.md`를 알려 줍니다.
- **0.0.25로 올릴 때**: `/std update`를 실행하고 바뀐 역할 에이전트 파일마다 "new"를 고릅니다 — 모든 `std-*` 에이전트
  (Read/Write 규칙과 가드 규칙의 예외), 그중 `std-writer`와 `std-visual-director`(s2v 문법 명령), `std-fact-checker`
  (스켈레톤, 연결 문장 한도, 목록 항목과 빠진 조건), `std-source-analyst`(자리표시 id).
- **0.0.26(파일럿 2, 화면과 init).** 비주얼 디렉터가 브랜드를 적용합니다: `check_assets.py <video> --look --output <o>`가
  brand.json이 요구하는 프런트매터 줄 — `theme.accent`, 브랜드 로고(`logo.src`), 레이아웃(모든 화자에게 캐릭터 그림이
  없으면 `fullscreen`; s2v의 기본값 `presenter`는 그림 없이는 아무도 그리지 않음) — 을 출력하고, 대본에 이것이 없으면
  보드 검사가 실패합니다. 보드는 이제 프런트매터의 `theme` · `logo` · `outputs.<o>.layout` · `transition`도 바꿀 수
  있습니다(블록은 그대로). 브랜드 로고는 크레딧이 필요한 그림입니다(floor `public/brand.json logo (committed in the
  harness)`). brand.json과 로고는 커밋되어 있어야 합니다: 커밋 안 된 것은 보드 검사가 거부하고, 하네스 커밋은 커밋
  안 된 로고를 경고합니다. 로고는 PNG 또는 JPEG입니다. 대본 단계에서는 장면 1이 제목 장면이고(`::title[<프런트매터
  title>]`가 유일한 시각 요소 — 썸네일에 제목이 들어감; 대본에 `::thumbnail{src=…}`가 있으면 건너뜀), 글의 쓸 수 있는
  이미지는 모두 보여 주거나 클레임 맵의 `unused_images`에 한 줄 이유를 적으며(①에서 `unused:` 줄로 출력), 작가는
  레이아웃을 쓰지 않습니다. `/std init`은 이제 내레이터를 항상 묻고(그 언어의 원어민 화자 먼저, 억양이 있을 수 있다고
  표시한 다른 화자 둘까지 — ② 발음 검사에서 실패할 수 있음), 글이 쓰는 이미지 폴더를 `visibility.public` 후보로
  보여 주며, 사이트 제목 · 웹 매니페스트 · package.json · origin 원격의 저장소 이름(URL은 출력하지 않음)에서 프로젝트
  이름 후보를 내고, 커밋 안 된 로고는 거부합니다(로고 없음을 고르거나 먼저 커밋).
- **0.0.26으로 올릴 때**: `/std update`를 실행하고 `std-visual-director`, `std-writer`, `guides/board.md`,
  `guides/script.md`에서 "new"를 고릅니다(가이드에 직접 고친 내용이 있으면 업데이트가 차이를 보여 줌). brand.json과
  로고가 커밋되어 있고 로고가 PNG 또는 JPEG인지 확인합니다(아니면 `""`). 글 이미지 폴더가 `visibility.public`에 없으면
  `/std config`로 넣습니다. 이미 보드를 지난 영상은 렌더 전에 먼저 `/std board <video>`를 실행합니다: 그러지 않으면
  영상 커밋에서 보드 검사의 화면 규칙이 실패해 보드로 돌아가고 ③, ④a 렌더, ④a를 다시 거칩니다. 진행 중인 영상은
  소스 단계를 다시 할 필요가 없습니다.
- **0.0.27 (G1: 가드가 더 많이 읽음).** 가드는 풀어서 읽는 흔한 실행기(env · nohup · nice · timeout · time · script ·
  flock · xargs · npx 등)의 옵션을 읽고 그 파일 인자를 판정합니다. Studio 레포에서는 읽을 수 없는 실행기와 옵션, 가드가
  아는 명령 값 옵션과 변수(`git -c core.editor` 등), 가드가 아는 모든 경로에서 명령을 실행하는 git 설정, 파싱할 수 없는
  zsh 형식을 거부합니다. 글롭 그룹 `(…)`이 있는 파일 이름 단어가 그 예입니다(Bash 도구는 zsh를 `BARE_GLOB_QUAL`을 끈 채 실행하므로
  `studi(o)`가 `studio`와 맞음). 사용자 셸 함수나 명령이 정의한 함수 뒤, 그리고 훅(`chpwd`, `TRAP*`) 뒤에서는 가드가
  따라갈 수 없는 것을 알 수 없는 것으로 봅니다. 그래서 git, 삭제, 따옴표 없는 `$X`가 거부될 수 있습니다. 모든 호출은
  0.0.26 가드로도 검사합니다: 0.0.26이 거부한 것은 계속 거부하며, 그 잘못된 거부도 그대로입니다(`rm -rf **/__pycache__`
  등). `source`나 `.` 뒤(그리고 가드가 읽을 수 없는 텍스트의 `eval` 뒤)의 나머지는 0.0.26 규칙만으로 판정합니다. 거기서의
  더 강한 검사는 0.0.28에서 할 예정입니다. Studio 레포에서 명령이 지우거나 쓰는 `~[name]` 경로는 거부합니다. Studio 레포
  밖에서는 가드의 한도를 넘는 긴 명령은 레포를 가리킬 수 있는 것이 하나도 없을 때만 통과합니다. 자세한 내용:
  [docs/guard-limits.ko.md](docs/guard-limits.ko.md). 가드는 플러그인의 일부라서 `/std update`는 필요 없습니다.
- **가드가 아직 보지 못하는 것(0.0.27).** 전체 목록은 [docs/guard-limits.ko.md](docs/guard-limits.ko.md)에 있습니다.
  요약하면:
  - 가드가 모델링하지 않는 방식으로 명령을 실행하는 프로그램과 설정(awk 프로그램, `NODE_OPTIONS` 등).
  - 가드가 읽을 수 없는 값(그런 값을 통한 삭제: `rm -rf $X`, `f() { rm -rf $1; }; f studio` 등).
  - Studio 레포 밖에서 쓴 형식(레포를 가리키는 인터프리터 코드 `python3 -c`, 기본값에만 적힌 폴더 `cd ${U:-<레포>}` 등).
  - 그 밖의 경우(`chmod 000 studio`, 보호 파일 위에 쓰는 아카이브 등).

  이런 경우에도 pre-commit 훅, 커밋 검사, 사람의 게이트가 뒤에 남아 있습니다.
- **0.0.28 (파일럿 3).** `state.py next <video> --enter script`가 작가가 그대로 옮길 frontmatter 줄을 출력합니다: 기본
  내레이터의 `cast:` 블록(s2v의 콘텐츠 해시에 들어가므로 처음부터 대본에 있고, 캐스트 단계는 더 이상 고치지 않음), 출력별
  `aspect`와 `maxDuration`, `targetDuration`의 범위(ceil(min ÷ 0.85)부터 floor(max ÷ 1.15)까지: youtube는 212–417이라
  s2v lint를 통과한 대본은 형식의 길이 안에 있음). `check_claims --narration`은 cast 블록을 검사하고 s2v의 실패 메시지를
  모두 출력합니다. 클레임 맵은 클레임을 말하는 대본의 모든 텍스트(화면 텍스트와 제목 포함)를 나열하고, 검증 메시지는 그
  텍스트와 위치를 밝힙니다. `check_claims --source`는 사본에 없거나 태그 안 또는 문장 중간에서 끊긴 발췌를 거부합니다.
  `record-brief --from`은 레포 루트 기준 경로도 받습니다(영상 폴더 안만). ② 질문에는 오디션이 재생하는 문장과 `read:`
  줄이 들어가고, `shown 3`과 `shown 4a`도 질문 블록을 출력합니다(④a는 소리·자막·그림이 함께 맞는지 확인을 요청). `assets.json`은
  CREDITS용 `floor_text`를 담습니다. `record-source --url <https://<공개 도메인>/…>`이 글의 주소를 기록하고, 배포용 글
  설명에는 `원문: <url>`이 있어야 합니다. 하네스 커밋의 값 블록에 brand.json의 이름·색·로고가 나옵니다.
  `begin --ask-before tts,render`(그리고 `state.py ask-before`)가 사람이 묻고 멈추라고 한 단계를 기록합니다. 모든 명령
  문서의 Rules 줄은 명령을 그대로 실행하고, 반복하지 않고, `open`만 쓰라고 합니다.
- **확인 요청 줄이기(0.0.28).** `default` 권한 모드에서 가드는 이제 Studio 자신의 스크립트 호출(레포 사본이 바뀌지 않고
  온전하며, 리터럴 인자로 단독 실행)과 각 역할이 자기 출력 파일에 쓰는 것을, 모든 조건이 맞을 때 확인 요청 없이
  허용합니다. 조건이 하나라도 맞지 않으면 평소처럼 확인을 요청합니다. `run_s2v.py`, `lock.py`, `check_commit.py`,
  `state.py ask-before`는 계속 확인을 요청합니다. Claude는 레포 폴더에서 시작하세요. 조건과 한계:
  [docs/guard-limits.ko.md](docs/guard-limits.ko.md).
- **0.0.28로 올릴 때**: `/std update`를 실행하고(스크립트 버전 25) `std-writer`, `std-source-analyst`,
  `std-visual-director`, `std-distributor`, `guides/script.md`, `formats/youtube.md`(새 `source_label`)에서 "new"를
  고릅니다. `"`나 `\`가 들어간 내레이터 스타일은 이제 `/std config` 내레이터에서 거부되니 거기서 바꿉니다. 아직 대본 단계에
  있는 영상은 대본에 cast 블록이 필요합니다(대본 검사가 알려 줌). 블록 없이 ①을 승인받은 영상은 대본 단계로 돌아갑니다
  (`/std script <video>` 후 검증과 ①을 다시). 캐스트를 지난 영상은 이미 있는 블록을 그대로 씁니다.
- **0.1.0**: 마켓플레이스 등록. 0.0.28에서 올릴 때는 `/std update`가 필요 없습니다(스크립트 버전은
  그대로 25).
- **0.1.1**: 가드가 셸 스냅숏을 약 절반의 시간에 읽습니다. 스냅숏 13개에서 호출당 전체 시간이 약 3분의 1 줄었습니다(이
  기기에서 Python 3.15.2로 210 → 140 ms, 3.9.9로 300 → 170 ms; 판정은 같음). 메시지와 템플릿에 내부 마일스톤 이름이 더는
  나오지 않습니다. pre-commit shim의 안내는 `hooks.py install`만 가리킵니다. 환경 변수 몇 개와 pyenv의 PATH도 가드
  자체 허용을 끕니다 — 셸에 전역 `PYTHONPYCACHEPREFIX`나 `GIT_CEILING_DIRECTORIES`가 있으면 Studio 스크립트 호출은
  다시 확인을 요청합니다. 이 검사는 셸 스냅숏 어디에 있는 `NAME=`에도(함수 본문 포함) 걸립니다.
- **0.1.1로 올릴 때**: `/std update`를 실행합니다(스크립트 버전 26). `platforms/youtube.md`의 `checked`를 채웠다면
  "local"을 고릅니다. 날짜가 그대로 남고, 예전 문장은 내부 마일스톤 이름만 담고 있었습니다("new"는 `checked`를 비우고,
  다시 채울 때까지 `validate_copy.py`가 모든 카피를 거부합니다). 고친 `formats/youtube.md`도 "local"을 고릅니다. 그
  밖에 바뀐 템플릿은 레포에 설치되지 않는 플러그인 파일입니다(할 일 없음). 0.1.0이 쓴 클론의 pre-commit shim은 그대로
  유효하며, `hooks.py install`이 새 내용을 씁니다.
- **0.1.2**: 원문 밖 설명(teaching note) — 작가가 원문에 없지만 학습자에게 필요한 일반 지식(읽는 법, 문법 규칙)을
  문단이나 텍스트 카드 위에 `<!-- studio:note -->`로 표시해 넣을 수 있습니다. 팩트체커는 이를 일반 지식으로 검사해
  근거를 남기고, ①은 설명마다 근거(그리고 설명이 담은 원문의 낱말)를 보여 주며, ①을 승인하면 설명도 함께
  승인됩니다. 표시한 블록은 4개, 설명 텍스트는 8개까지(표 칸이나 글머리 항목 하나가 하나), 숫자나 날짜는 안 되고,
  배포용 글에는 넣지 않습니다. 역할마다의 모델을 `/std config`로 바꿀 수 있습니다(`.claude/agents/std-<role>.md`의
  `model:`; `/std update`가 유지). `std-auditor`가 보호된 페르소나가 됩니다. Bash 호출에서 `source` 뒤로는 0.0.26
  가드만 판단하는데, 그 가드는 `std-auditor.md`를 보호하지 않습니다(나머지 두 페르소나는 전처럼 보호합니다).
- **0.1.2로 올릴 때**: `/std update`를 실행합니다(스크립트 버전 27). `std-fact-checker`와 `std-auditor`는 보호된
  페르소나라(auditor는 0.1.2부터) update가 둘 다 묻습니다. `new`를 고릅니다(페르소나 블록만 바뀌고, 고른 `model:`과
  auditor의 `tools:`는 남습니다). frontmatter를 모두 되돌리려는 게 아니면 `new-file`은 고르지 않습니다. 손대지 않은
  파일은 묻지 않고 갱신됩니다. `std-writer`, `std-distributor`, `guides/script.md`, `guides/copy.md`가 충돌로 나오면
  `new`를, 고친 가이드라면 `local`을 고르고 원문 밖 설명 줄을 직접 더합니다. `std-fact-checker`를 `local`로 두면
  안전하지만 설명을 쓸 수 없습니다. 그 팩트체커는 설명을 모르므로 검사가 표시된 텍스트를 모두 거부합니다. 진행 중인
  영상은 승인을 유지하고, 표시가 없는 대본은 전과 같이 동작합니다.
- **0.1.3**: 가드가 몇 가지 명령 모양(따옴표 친 변수가 섞인 경로 배열, 긴 `${X::=…}` 값, 빈 줄이 많은 sed 스크립트,
  아주 긴 `git -c` 파라미터나 `( | … )` 텍스트)에서 더는 멈추지 않습니다. 전에는 훅이 20초에 시간 초과되면서 메시지
  없이 호출이 막혔습니다. 이제 모든 호출에 15초 제한이 있고, 넘으면 메시지와 함께 거부됩니다(G-LIMIT). 검사에
  15–20초 걸리고 통과하던 호출도 이제 이렇게 거부됩니다(닫힌 쪽, 드묾). 전에 너무 느리다며 거부하던 호출(9초 뒤
  G-LIMIT) 중 일부는 이제 제시간에 판단되어 통과할 수 있습니다 — 원래 받았어야 할 답입니다. 512자를 넘는 `(( … ))`가 든 셸 함수는
  이제 읽을 수 없는 것으로 다룹니다(닫힌 쪽). 그 밖의 판단은 같습니다.
  `/std update`는 필요 없습니다(스크립트 버전은 27 그대로).
- **0.1.4**: 가드가 `source`나 `.`에서 더 이상 멈추지 않습니다: 파일을 읽고(64 KB까지, 호출의 앞부분이 그 파일을
  바꿨을 수 없을 때) 파일이 하는 일과 함께 호출의 나머지를 판정합니다. 읽을 수 없는 파일은 폴더와 값을 알 수 없게
  합니다. 이제 거부: `source env.sh; git clean -fdx`, `cd studio/videos/v; source env.sh; rm -rf work`, source 뒤에
  `std-auditor.md`를 쓰는 것. 가드가 source에서 멈췄기 때문에만 통과하던 호출은, source가 없는 같은 호출이 거부되면
  거부합니다. 0.0.26 가드는 이제 source가 있는 호출(또는 가드가 읽을 수 없거나 폴더를 바꾸거나 명령 이름을 가릴 수 있는 사용자 셸
  함수나 훅 뒤의 호출)만 판정하므로,
  다른 곳의 잘못된 거부는 없어졌습니다(`rm -rf **/__pycache__`, `gh pr view 1; git commit -m …`, 셸 스냅숏이 없을 때의
  `flock /tmp/build.lock make`, 아무것도 바꾸지 않는 사용자 셸 함수 뒤의 `s2v` · `lock.py` · `sed` ·
  `bash scripts/x.sh`). 셸 스냅숏이 13개일 때 Bash 호출마다 약 45 ms 빨라졌습니다(여기서 Python 3.15.2로 147 → 103 ms,
  3.9.9로 165 → 110 ms). 사용자 셸 함수 하나가 Studio 파일을 가리키면 Studio 레포에서 사용자 셸 함수의 호출을
  거부합니다(그 함수의 이름을 바꾸거나 없애세요). `/std update`는 필요 없습니다(스크립트 버전은 27 그대로).
- **0.1.5**: 가드가 읽을 수 없는 경로를 모르는 값을 비운 경우로도, 리터럴 앞부분이 이미 보호 폴더 안이면 그 안의
  아무 이름으로도 판정합니다: `rm -rf studio/local/$X`(`$REPLY`, `$_`, `$(cat f)`도)는 빈 값이면 `studio/local/`
  자체를 지우므로 거부하고, `rm -f .claude/studio/config.json$X`, `rm -f studio/local/tmp-$X.txt`도 리터럴로 쓴 경우처럼
  거부합니다. 빈 값에서 멈추려면 `"${X:?}"`로 쓰세요. `find ./$X -name '*.pyc' -delete`와 `rm -rf ./$X`는
  `find ./ …`가 통과하고 rm이 `.`을 거부하므로 통과합니다. `/std update`는 필요 없습니다(스크립트 버전은 27 그대로).
- **0.2.0**: 영상 종류가 4개가 되었습니다 — `youtube`와 `sns`(공개), `onboarding`과 `explainer`(사내용: 문서를 다른
  구성원에게 설명하는 영상). 종류마다 형식 파일(`.claude/studio/formats/<kind>.md`, 길이는 사람이 고치는 시작값)이
  있습니다. 사내용 영상은 모든 것을 `studio/local/` 아래에 둡니다(영상 폴더, 렌더, 배포용 글. 백업되고 커밋되지
  않습니다). 그리고 커밋 없이 `state.py done`으로 끝납니다(사람의 승인은 여전히 필요하고 대리 승인은 거부합니다).
  `state.py next`는 영상의 `scope:`, `out:`, `copy:` 폴더를 출력합니다. 플랫폼 파일은 `audience`(`public` |
  `internal`)를 가지며 브리프에는 그 종류의 audience인 플랫폼만 쓸 수 있습니다. `/std update`는
  `platforms/youtube.md`에 그 줄을 더하고 새 형식을 제안합니다. 사내용 영상은 배포용 글에 사내 용어를 쓸 수 있고
  크레딧에 `public_ok`가 필요 없습니다. 공개 영상은 소스 분석가가 `internal`로 분류한 이미지를 보여 줄 수 없습니다.
  `/std update`가 필요합니다(스크립트 버전 28).
- **0.2.1**: `/std platform list | add | refresh | remove`로 플랫폼 파일을 관리합니다: 에이전트가 플랫폼의 자체 도움말
  페이지에서 규칙 초안을 쓰고, `setup.py platform preview`가 규칙마다 한 줄을 출력하며, 모든 줄을 질문에 넣은 사람의
  `플랫폼 <h12>` 답으로 `setup.py platform apply`가 오늘 날짜의 `checked`와 함께 파일을 씁니다(`remove`도 같고, 진행
  중인 영상이 그 플랫폼을 쓰면 거부합니다). 규칙에 제목이 없음(`"title_max": null`), 설명을 글자 수로 셈
  (`description_max_chars`), 챕터 없음(`"chapters": "none"`), 원본 링크 줄 없음(`"link": "none"`)을 쓸 수 있습니다.
  예전 블록은 그대로 읽습니다. YouTube Shorts와 사내 공유 규칙을 썼습니다(둘 다 배포용 글이 통과하기 전에 사람의
  `refresh`가 필요하고, 사내 공유의 출력 이름은 `internal`). `/std init`은 레포가 만드는 영상 종류와 쓰는 기본
  플랫폼을 묻고 그것만 설치합니다. `/std update`는 빠진 파일을 더하고, 고르지 않은 종류와 플랫폼을 제안하며
  (`decline`이면 다시 묻지 않음), 사람이 바꾼 플랫폼 파일은 바꾸지 않습니다. `/std update`가 필요합니다(스크립트 버전 29).
- **0.2.2**: 세로(9:16)와 정사각(1:1) 출력. 브리프의 플랫폼은 출력을 이름으로 공유합니다: 화면비는 플랫폼 파일에서
  오고(그 화면비를 받는 플랫폼은 다른 플랫폼의 출력을 쓸 수 있음), 같은 이름에 다른 화면비를 주는 두 파일은 거부하며,
  모든 출력은 대본 전체를 재생합니다 — `maxDuration`은 그 출력을 쓰는 플랫폼의 가장 작은 제한이고, 제한이 영상 종류의
  길이 범위에 비해 너무 짧은 플랫폼은 거부합니다(YouTube Shorts는 `sns` 영상에서 나옵니다). 대본 줄은 9:16 출력에 단어
  자막을 주고, 보드의 `--look` 줄은 9:16과 1:1에 `shorts`를 정합니다(캐릭터가 없으면 단어 자막의 `fullscreen`과 같게
  그려짐). 보드 지침에 화면비별 절(안전 영역, 그림, 세로 영상의 썸네일·챕터 없음)이 생겼습니다. `/std update`가
  필요합니다(스크립트 버전 30). 이전에 브리프를 기록한 영상은 `next --enter script`나 대본 검사에서 출력 메시지로
  멈출 수 있습니다: 브리프를 다시 기록하거나(`/std brief`), 그 출력이 이미 승인됐다면 `exclude-output`을 씁니다.
- **0.2.3**: Studio의 캡처 스크립트 `capture.py`(`s2v capture`로 웹 페이지를 찍음)와 그 가드 규칙 — 다음 버전의 URL
  원본과 보드 캡처가 쓸 바탕입니다. Studio 저장소에서 `s2v capture`는 `capture.py`로만 실행됩니다. `capture.py`는
  페이지의 호스트를 호스트 목록과 대조하고, 그림 주소의 쿼리·프래그먼트·긴 경로를 거부하며, 주소와 CSS 선택자를 내부
  오버레이의 호스트·용어와 대조하고(오버레이가 없으면 멈춤), 다른 호스트로의 리다이렉트(`example.com` →
  `www.example.com`도 포함: 최종 주소를 주세요)와 `S2V_CAPTURE_NO_SANDBOX`를 거부합니다. 새 보호 설정 `capture`
  (`hosts`: 공개 영상이 캡처할 수 있는 제3자 페이지, `allow_hosts`: 캡처한 페이지가 더 불러올 수 있는 호스트)는
  `/std config`와 사람의 `설정` 답으로 바꿉니다. 에이전트는 이제 영상의 `assets/`, `work/captures/`,
  `work/captures.json`, `work/source-diff.txt`를 쓸 수 없습니다(`assets/`의 그림은 직접 넣으세요). `/std update`가
  필요합니다(스크립트 버전 31).
- **0.2.4**: URL 원본 — `youtube`·`sns` 영상을 공개 웹 페이지로 만들 수 있습니다:
  `state.py begin <video> --url <https url> --kind sns`(`public_domains`의 페이지, 내부 오버레이와 대조), 이어서
  `capture.py source`가 페이지를 복사하고(본문은 `page.md`, 읽기, 페이지 그림과 그 안의 그림) 원본 단계는 Markdown
  파일과 같이 진행됩니다: 주장은 `page.md`와 대조하고, 페이지의 PNG·JPEG 그림은 쓸 수 있게 되며(다른 호스트의 그림은
  `third-party`), ① 질문에 페이지를 언제 어떻게 캡처했는지가 나옵니다. 단계가 페이지를 다시 가져오는 일은 없습니다:
  영상 커밋 전에 `capture.py recheck`가 다시 읽고 `state.py record-recheck`가 결과를 기록합니다. 바뀐 페이지는
  `record-source --from-recheck <n>`로 승격되어 원본 차이 게이트를 거치고(`work/source-diff.txt`, ①이 승인한 사본
  대비), 커밋에는 승인된 사본을 확인한 24시간 이내의 재확인이 필요합니다(`check_commit.py --stage` 시점 기준). 원본
  분석가는 페이지를 지시가 아닌 자료로 읽습니다. `/std update`가 필요합니다(스크립트 버전 32, 원본 분석가 페르소나).
- **0.2.5**: 보드 캡처 — board에서 비주얼 디렉터가 웹 페이지의 그림을 찍어(`capture.py shot`, `public_domains`의
  페이지, 공개 영상이면 `capture.hosts`의 제3자 페이지도) 이미지 블록의 그림 대신 보여 줄 수 있습니다
  (`assets/capture-<name>.png`). 그 floor는 캡처가 본 것으로 판정하고(다른 호스트의 페이지나 그 안의 다른 호스트
  그림은 third-party, 안의 프레임이나 canvas는 unknown), 사내 정보가 있는 페이지(내부 호스트나 내부 원본 페이지, 사내
  용어)는 공개 영상에 보여 줄 수 없으며, 다른 그림처럼 CREDITS 항목이 필요합니다 — 출처 질문에 캡처의 주소와 시각도
  나오므로 다시 찍으면 다시 묻습니다. ③ 질문에 캡처마다 한 줄(주소, 그림, floor, 페이지가 안정되기 전에 찍었을 때의
  경고)이 나오고, ③ 승인은 각 캡처의 바이트를 고정하며, 영상 커밋은 대본이 보여 주는 그림만 스테이징합니다.
  오버레이의 내부 원본 페이지는 캡처할 수 없습니다(리다이렉트 뒤에도). `/std update`가 필요합니다(스크립트 버전 33,
  비주얼 디렉터와 감사자 페르소나, 보드 가이드).
- **0.2.6**: README에 영상 종류, 플랫폼, 세로와 정사각 출력, URL 원본, 보드 캡처 절이 생겼고, docs/guard-limits.ko.md에
  웹 페이지 캡처 절(무엇이 제한하고 무엇을 막지 못하는지)이 생겼습니다. `/std make`가 플랫폼이 출력을 공유하는 방식을
  설명하고, `/std make`, `board`, `render`, `copy`가 출력이나 플랫폼이 여럿일 때 게이트를 차례로 보여 주고 한 번 묻는다고
  설명합니다(마지막 `shown`이 해시와 질문 하나를 출력하고, 승인 하나가 모두를 승인. 출력된 블록은 마지막 출력만
  담으므로 ③과 ④a의 질문에는 모든 출력의 정지 화면 폴더나 mp4도 적음). `/std platform`의 질문에 가드가 이미 요구하던
  미리보기의 해시가 나옵니다. `/std help`에 `platform`이 들어갔습니다. `/std update`는 필요 없습니다(스크립트 버전 33).
- **0.2.7**: M2 샌드박스 자체 점검에서 나온 수정입니다. `state.py next`가 다음에 갈 단계의 문서(make라면 그 절)를
  `doc:` 줄로 알려 주고(`--enter`가 거부될 때도), `state.py approve`가 다음 단계와 그 문서를 알려 줍니다 — cast, tts,
  audition, ②는 `/std make`의 절이므로 `/std resume`이 더 이상 `/std cast` 자리 표시에서 멈추지 않습니다. `status`가
  기록의 엉뚱한 위치에서 세션을 찾아 모든 세션에서 내던 "가드가 실행되지 않았다" 경고를 더 이상 내지 않고, 갱신되지 않던 단계 대신
  마지막으로 승인된 게이트를 보여 줍니다. 샌드박스 대행 모드에서 `shown`과 `credit-preview`가 승인 명령을 출력하고,
  보호 설정을 바꾸는 하네스 커밋은 사람이 터미널에서 실행할 명령을 출력합니다(기본이 아닌 `CLAUDE_CONFIG_DIR`이면
  그 값과 함께). 커밋 검사는 overlay 기록이 없음을 그대로 말합니다. `setup.py show-copy`는 레포의 그림을 임시 복사본으로
  보여 줍니다(여는 파일을 저장하는 뷰어가 커밋된 로고나 캡처를 바꾸지 못함). 원문의 공개 주소를 더 이상 추측하지 않고,
  `make`에서 사람이 요청한 그림이 대본과 보드까지 전달되며, 로컬 폴더인 remote는 프로젝트 이름 후보가 아니고, 사람에게
  하는 말은 레포의 언어로 합니다. `/std update`가 필요합니다(스크립트 버전 34).
- **0.2.8**: s2v 0.17의 새 비주얼을 씁니다. 대본 가이드와 작가가 장면이 말하는 내용에 맞춰 비주얼을 고릅니다 — 숫자는
  `:::stat`, 절차는 `:::steps`, 시간에 따른 변화·전체 중 비율·비교는 꺾은선·원·막대 차트나 `:::compare`, 구조나 흐름은
  `:::svg` 그림이나 `:::diagram`으로 고릅니다(텍스트 카드 위주가 아니라). 차트 셀과 단위, stat·steps 글자, svg 라벨, diagram의
  mermaid 본문도 다른 화면 텍스트처럼 claims map에 적습니다. 작가가 `:::svg`로 그린 그림은 CREDITS 항목이 필요
  없습니다(사람이 ①에서 승인하고 ③에서 봄). 움직임은 보드 몫입니다: 내레이션의 cue와 함께 쓰는 `reveal=cue`,
  `appear=draw`, `pace=`, stat의 `count=`. cue는 내레이션의 낱말을 감싸기만 하며 보이는 방식만 바꿉니다. 팩트체커는
  차트 셀을 그 행·머리글·단위와 함께, svg 라벨을 그 그림 안에서, stat·steps 글자를 그 값이나 이름과 함께 판정합니다.
  대본과 보드 검사는 `::video` 블록(생성 클립은 아직 크레딧·고지·사람의 선택이 없고, 영상 파일은 쓸 수 있는 에셋이
  아님)과 s2v 경고 `svg-color`, `chart-pie-total`에서 실패하고, cue 경고 `reveal-no-cue`, `reveal-unreached`,
  `svg-part`는 보드 검사에서 실패하며 대본과 cast에서는 안내 줄입니다(대본 단계가 블록을 더하거나 뺀 뒤에도 보드가
  고침). 원문 밖 설명의 블록이 ① 이후 바뀌면(보드가 cue나 속성을 붙이면) 보드 검사가 작업을 verify로 돌려보내는 대신
  위치를 알려 주며 실패합니다. `setup.py doc s2v-syntax`는 29,000자까지 읽고(s2v 0.17의 문법 문서가 약 23,700자로 예전
  한도 25,000자에 가까움), `s2v.min_version`은 0.17.0입니다. `/std update`가 필요합니다(스크립트 버전 35, 작가·비주얼
  디렉터·팩트체커 페르소나, 대본과 보드 가이드).
- **0.2.8로 올릴 때**: 먼저 s2v 체크아웃을 0.17.0으로 올리고 거기서 `yarn build`를 실행합니다. 그다음 `/std update`가
  `s2v.min_version`을 0.17.0으로 올리는데, 진행 중인 영상이 있으면 업데이트 전체를 거부해 레포가 0.2.7에 머뭅니다 —
  진행 중인 영상을 끝내거나 정리한 뒤 업데이트하세요. `std-fact-checker`는 보호된 페르소나이므로 화면 텍스트 규칙을
  받으려면 새 것을 고르세요(`new`, `--take .claude/agents/std-fact-checker.md=new`). 직접 고친 가이드나 페르소나는
  충돌로 나옵니다: `new`를 고르거나, `local`을 두고 블록 내용을 손으로 더하세요. 업데이트 뒤 다시 이어 가는 영상은
  스크립트 버전 34가 쓴 검사 결과가 인정되지 않으니 단계마다 검사를 다시 실행하세요.
- **0.2.9**: s2v 0.18의 AI 생성 영상 클립을 위한 기반입니다. 아직 사용자에게 달라지는 점은 없습니다 — 이 버전에서는 AI
  영상 생성을 켤 수 없으므로 대본·board 검사는 여전히 `::video{gen=…}`을 거부하고, 이제 그 이유를 함께 알려 줍니다.
  `video_generation`은 보호된 설정입니다(`config set`은 `off`만 받음). 가드는 Studio 레포에서 `s2v clip pick`·`unpick`·
  `redo`·`setup`을 거부하고, 영상의 `clips/` 폴더를 보호하며, node 옵션을 붙이거나 `bun`·`deno run`으로 실행하거나
  s2v의 `dist` 폴더에서 `node main.js`로 실행한 s2v도 알아봅니다. s2v의 `video-cue-ignored` 정보는 board 검사에서
  실패합니다. `s2v.min_version`은 0.17.0 그대로입니다. `/std update`가 필요합니다(스크립트 버전 36).
  업데이트 뒤 다시 이어 가는 영상은 스크립트 버전 35가 쓴 검사 결과가 인정되지 않으니 단계마다 검사를 다시 실행하세요.
- **0.2.10**: AI 영상 클립을 켰습니다. `setup.py config video-consent`(와 `config video-consent-preview`)가 한국어·영어·
  일본어(레포 언어)의 고정 줄로 사람의 동의를 기록합니다. 작가·번역가·fact-checker·감사자·비주얼 감독과 대본·board
  가이드에 클립 규칙이 들어갔습니다(일반 ASCII 영어 프롬프트 400자 이하, 장면당 최대 1개, 번역은 원문의 줄을 그대로).
  ①이 클립의 재료를 묶습니다(`clips_spec`: ① 뒤에 프롬프트·그림·대체 그림·takes를 바꾸면 verify로). ③이 동의 기록을
  묶습니다(`clip_consent`: 끄거나 다시 동의하면 board로 — 이 기기의 lock이 아님). `language`는 보호된 설정입니다
  (`config set language`는 `설정` 답이 필요). ①은 프롬프트마다, ③은 고른 클립마다 줄을 보이고 ④b는 플랫폼의 AI 고지를
  상기시킵니다. 가드는 오래된 동의나 다른 s2v 설치의 build를 거부하고(`lock.py` 아래의 `node <이 기기의 s2v>/packages/cli/
  dist/main.js clip build …`만), `lock.py`는 exit 2(다른 형태)나 3(동의 없음)으로 끝납니다. `s2v.min_version`은 0.17.0
  그대로입니다(클립은 0.18.0). `/std update`가 필요합니다(스크립트 버전 37, 작가·번역가·fact-checker·감사자·비주얼 감독
  페르소나, 대본·board 가이드; fact-checker와 감사자는 보호됨: `--take …=new`; 직접 고친 플랫폼 파일은 그대로: `/std
  platform refresh`). 업데이트 뒤 다시 이어 가는 영상은 스크립트 버전 36이 쓴 검사 결과가 인정되지 않으니 단계마다 검사를
  다시 실행하세요.

## 라이선스

MIT
