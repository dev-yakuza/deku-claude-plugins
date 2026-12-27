# Studio 가드: 판정하는 것과 보지 못하는 것(0.1.5)

README에는 요약이 있고, 이 파일에는 자세한 내용이 있습니다. 여기 적은 모든 경우에도 pre-commit 훅, 커밋 검사, 사람의
게이트가 뒤에 남아 있습니다.

## 0.0.26 가드를 백스톱으로

- 플러그인 안에 바꾸지 않고 둔 0.0.26 가드는 `source`나 `.`가 있는 호출(명령 안, 명령이 정의한 함수나 훅 안, 또는
  source를 실행할 수 있는 `eval`이나 `emulate … -c` 문자열 안), 가드가 읽을 수 없는 사용자 셸 함수나 훅 뒤의 호출,
  폴더를 바꿀 수 있거나 명령 이름을 가리는(`hash sed=…`) 함수 뒤의 호출, 그리고 이 가드가 한도 때문에 일찍 멈춘
  호출도 판정합니다. 이런 호출은 두 가드 중 하나라도 거부하면 거부하고, 0.0.26 가드만 거부하면 그 메시지는
  0.0.26에서 보여 준 것과 같습니다. 이런 호출에는 0.0.26 가드를 없앨 때까지 그 잘못된 거부가 남습니다.
- 그 밖의 호출은 이 가드만으로 판정하므로, 다른 곳의 0.0.26의 잘못된 거부는 없어졌습니다: 앞에 쓰는 것이 없는
  `**` 삭제(`rm -rf **/__pycache__`), 새 셸의 `cd -`나 `popd`, `command cd`, 셸 스냅숏이 없을 때 `PATH`에 없는
  명령(`flock /tmp/build.lock make`), 아무것도 바꾸지 않는 사용자 셸 함수 뒤의 `s2v` · `lock.py` · `sed` ·
  `bash scripts/x.sh`(0.0.26은 어떤 함수 뒤에서든 환경을 알 수 없다고 보았고, 함수의 텍스트를 별칭 줄까지 포함해
  스냅숏 끝까지 검색했습니다).
- `git push`와 Studio 커밋의 검사는 한 호출에 한 번만 실행하며, 두 가드가 판정하는 호출에서는 두 가드가 함께 씁니다.
  두 가드가 판정하는 호출이 둘이 쓸 수 있는 시간보다 오래 걸리면 훅의 20초 한도보다 훨씬 전에 거부합니다(G-LIMIT).
  훅이 시간을 넘기면 메시지 없이 막히기 때문입니다.
- 가드가 15초 안에 끝내지 못하는 호출은 메시지와 함께 거부합니다(G-LIMIT, 0.1.3).

## 함수, 훅, 옵션을 판정하는 방식

- **사용자 셸 함수**(셸 스냅숏에서 온 것):
  - export하거나, git이나 가드가 읽는 변수(`PATH`, `HOME`, `GIT_*`, 이미 export된 이름)를 설정하거나, 파일을
    source하거나 eval할 수 있는 함수 뒤에서는 git을 거부합니다. 예: `nvm`이나 `pyenv` 래퍼.
  - 폴더를 바꿀 수 있는 함수(`cd`, `pushd`) 뒤에서는 커밋, `git config`, 변경을 버리는 git 형식, `open`을 거부합니다.
    가드가 따라갈 수 없는 폴더 이동(`cd -1`, `cd $(mktemp -d)`) 뒤에서도 마찬가지입니다.
  - `gh` · `diff` · 프롬프트 도우미 같은 래퍼는 해당하지 않습니다(`gh pr create --fill && git push`는 통과).
  - 사용자 셸 함수 하나가 Studio 파일을 가리키면(`h1(){ cat config.json }`) Studio 레포에서 사용자 셸 함수의 모든
    호출을 거부합니다(`h1`, `h2(){ h1 }`, `pv` 같은 상관없는 함수도). 어떤 표기로 부르는 함수든 보도록, 호출은 모든
    함수의 텍스트와 함께 검색하기 때문입니다. 그 함수의 이름을 바꾸거나 없애거나, 사용자 함수 없이 명령을 실행하세요.
  - 사용자 함수나 훅, 트랩 동작이 hash · autoload하거나 끈 이름(`p(){ hash sed=/tmp/sed }`,
    `trap 'hash git=/tmp/g' DEBUG`)은 그 뒤에서 어떤 경로로 부르든
    (`p; sed -n 1p studio/videos/v/script.md`, `command` · `env`나 서브셸로도) 가드가 읽을 수 없는 프로그램입니다:
    Studio 레포에서는 거부합니다.
- **사용자의 훅 함수.** 폴더를 바꿀 수 있는 `chpwd`나 `TRAP*` 함수가 있으면 그 뒤의 모든 명령에서 폴더를 알 수 없는
  것으로 봅니다. export하거나 가드가 읽을 수 없는 함수를 부르는 것이면 어떤 `cd` 뒤에서든 git을 거부합니다
  (`cd src && git status`). `TRAPEXIT`와 가드가 읽을 수 없는 시그널 트랩(`TRAPWINCH(){ zle && zle -R }`)은 명령
  사이에서 실행되지 않는 것으로 봅니다. 가드가 읽을 수 없는 `TRAPDEBUG`, `TRAPZERR`, `command_not_found_handler`는
  폴더를 알 수 없게 합니다.
- **명령이 정의한 함수.**
  - 함수를 정의하면 사용자 스냅숏 함수의 효과를 알 수 없는 것으로 봅니다. `eval` · `source` · `autoload` ·
    `functions[…]`로 정의할 수 있는 경우와 사용자의 autoload 스텁(`# undefined`)도 마찬가지입니다.
  - 명령이 자기가 정의한 함수를 부르면, 본문이 export하거나 대입하는 것을 가드가 따라가지 않는 값으로 적용합니다.
    `y(){ export GIT_DIR=/tmp/x; }; y; git commit -m x`는 `export GIT_DIR=…; git commit -m x`처럼 판정합니다.
  - 함수를 호출하면 그 본문을 호출한 곳에서 다시 판정합니다: 그 폴더에서, 그때의 값과 앞붙인 대입으로
    (`f(){ rm -rf studio }; cd <레포>; f`, `f(){ rm -rf $X }; X=studio; f`).
  - `function a b { … }`는 모든 이름을 정의합니다.
  - 다른 함수 본문 안에서 정의한 함수는 그 함수를 부른 뒤부터 있습니다(`f(){ k(){ cd studio } }; f; k`).
    `functions -c`는 명령이 정의한 함수를 효과와 함께 복사합니다. 그 밖의 복사는 zsh의 함수 테이블에 쓰는 것이므로
    Studio 레포에서 거부합니다(`functions -c nvm k`).
  - 명령이 지운 함수(`unfunction f`, `unhash -f f`, `unset -f -- f`, `disable -f f`, `-m` 패턴)는 그 뒤의 호출에서
    없습니다. 그 이름은 같은 이름의 명령을 실행합니다(`git(){ :; }; unfunction git; git clean -fdx`는
    `git clean -fdx`처럼 판정). 지워졌을 수도 아닐 수도 있는 함수(`[[ -e x ]] && unfunction f`)는 두 경우를 모두
    판정합니다. 가드가 따라가지 않는 방식으로 함수를 지우거나 바꿀 수 있는 코드 — `eval`이나 `emulate … -c` 문자열,
    source한 파일, 가드가 읽을 수 없는 이름의 정의(`$n(){ … }`), 가드가 읽을 수 없는 함수나
    `DEBUG`/`ZERR` 훅, 가드가 읽을 수 없는 명령 단어 — 뒤의 호출은 이런 함수를 따라가기 전처럼 판정합니다: 폴더와
    호출이 쓸 수 있는 값은 알 수 없는 것으로 보고, 같은 이름의 명령도 판정합니다
    (`f(){ cd /tmp; }; eval 'f(){ :; }'; f; rm -rf studio`는 거부).
- **명령이 정의한 훅.** `chpwd`, `TRAPDEBUG`, `TRAPZERR`, `TRAP<signal>` 함수, `command_not_found_handler`,
  `trap … DEBUG`, `trap … ZERR`, 시그널에 건 트랩(`trap … INT TERM`), `chpwd_functions=(…)`는 뒤의 명령 사이에서
  실행될 수 있습니다. 훅이 할 수 있는 일은 그 뒤로 계속 적용됩니다: 폴더를 바꿀 수 있거나 가드가 읽을 수 없으면 폴더를
  알 수 없는 것으로 보고, 대입할 수 있는 값은 이전 값과 새 값 중 하나로 봅니다. 명령이 정의한 함수를 이름으로 부르는
  트랩 동작은 그 함수로 읽습니다(`cleanup(){ rm -f $tmp; }; trap cleanup INT TERM`은 아무것도 바꾸지 않음). 명령이
  나중에 그 함수를 다시 정의해도 마찬가지입니다. 함수 밖에서 건 `trap … EXIT`(또는 `0`)와 `TRAPEXIT`는 셸이 끝날 때,
  즉 호출의 모든 명령 뒤에 실행되므로 뒤의 명령은 폴더와 값을 그대로 유지합니다(`trap 'cd /' EXIT; rm -rf $PWD/studio`는
  거부, `cleanup(){ rm -f $tmp; }; trap cleanup EXIT; git commit -m x`는 통과). 함수 안에서 건 EXIT 트랩은 함수가
  돌아갈 때 실행되므로 훅으로 봅니다. `precmd`, `preexec`, `periodic`, `zshaddhistory`, `zshexit`(와 그
  `*_functions` 배열)는 Bash 도구의 명령 사이에서 실행되지 않습니다. 동작의 텍스트는 이전처럼 검색합니다.
- **명령이 source하는 파일.** `source`나 `.` 뒤의 나머지는 파일이 하는 일과 함께 판정합니다:
  - 가드가 읽을 수 있는 파일 — 64 KB 이하의 바이너리가 아닌 일반 파일로, 호출에서 앞의 어떤 것도 쓰지 않았을 수
    있는 파일(리다이렉션, 그 파일을 가리키는 명령의 단어, 앞에서 실행한 스크립트 · 러너 · 셸 문자열이 없을 때) —
    은 읽어서 이 셸에서 따라갑니다: 그 명령은 호출의 명령으로 판정하고(거부 메시지에 파일 이름이 나옵니다), 파일이
    정의 · export · 대입 · 설정 · 이동한 것은 그 뒤에도 유지됩니다. 실제 가상 환경의 `activate`는 통과하고
    (`source .venv/bin/activate && git commit -m x`), `source env.sh; git clean -fdx`,
    `cd studio/videos/v; source env.sh; rm -rf work`, `env.sh`에 `export GIT_DIR=/tmp/x`가 있을 때
    `source env.sh; git status`는 거부합니다. 그 안의 source도 같은 방식으로 세 단계까지 읽습니다.
  - `/dev/null`과 빈 파일은 아무 일도 하지 않습니다. 호출이 source에 준 코드(입력, heredoc, 호출이 쓴 파일)는 셸
    문자열로 판정하고 이 셸에서도 따라갑니다.
  - 그 밖의 경우 — 64 KB를 넘거나 바이너리이거나 파싱할 수 없거나 없거나, 가드가 읽을 수 없는 단어로 가리키거나,
    따라가기에 너무 느리거나 크거나, EXIT 훅이나 함수의 효과 안의 source — 는 효과를 알 수 없는 것으로 봅니다: 폴더는
    이전 폴더이거나 알 수 없고, 환경 · `PATH` · 옵션 · 함수는 알 수 없으며, 호출이 설정한 값은 이전 값 중 하나이거나
    알 수 없고, `cd -` / `~-` / `$OLDPWD`는 그 전의 폴더 중 하나이거나 알 수 없습니다. 나머지는 알 수 없는 값의
    규칙으로 판정하고(거기서는 `nvm` 래퍼 뒤처럼 git을 거부), 가드가 읽은 파일은 0.0.26처럼 Studio 이름을 검색합니다.
  - source 뒤에도 모든 검사가 source가 없을 때처럼 적용됩니다. 이 가드가 source에서 멈췄기 때문에만 0.0.26과
    0.1.3이 통과시킨 호출은, source가 없는 같은 호출이 거부되면 거부합니다
    (`source .venv/bin/activate && cd src && pytest && cd - && rm -rf **/__pycache__`: `**` 목록 전에 pytest가 쓸 수
    있음, `source /dev/null; cd $D; git commit -m x`: 가드가 알 수 없는 폴더의 git).
  - 이런 호출은 0.0.26 가드도 판정하며(위), 명령이 정의한 함수나 훅 안의 source, 중첩 문자열 안의 source도
    마찬가지입니다.
- **동적 이름 디렉터리.** zsh는 `~[name]`을 `zsh_directory_name` 함수나 `zsh_directory_name_functions`로 풀며, 이는
  명령이나 source한 파일, `eval`이 정의할 수 있습니다. 가드는 이를 실행하지 않습니다. Studio 레포에서 명령이 지우거나
  쓰는 `~[name]` 경로는 거부하고, `cd ~[name]`은 폴더를 알 수 없게 합니다.
- **`NULLCMD`/`READNULLCMD`**를 페이저가 아닌 값으로 설정하면 리다이렉션만 있는 명령이 입력을 셸 코드로 실행합니다:
  here-string, heredoc, `<` 파일, 또는 그 명령이 놓인 파이프(`print … | > /dev/null`, `… | < /dev/stdin`).
- **입력.** `{ … }`, `( … )`, 루프, `if`, 명령이 정의한 함수에 준 here-string · heredoc · `<` 파일 · 파이프는 그 안의
  모든 명령이 읽습니다(`{ sh } <<< …`, `f <<< …`). `exec <<< …`와 `exec 3< f`는 뒤의 명령에도 이어지고, `<&3`은
  fd 3이 가진 것을 읽습니다(`exec 3<<< …; sh <&3`). 가드가 알 수 없는 입력을 읽는 셸(모르는 fd의 `sh <&3`)은
  Studio 레포에서 거부합니다. `eval` 문자열과 `-c` 문자열은 그 명령의 입력으로 실행되고(`eval sh <<< …`,
  `zsh -c sh <<< …`), `eval` 문자열이 정의한 함수는 호출할 때 받은 입력으로 읽습니다(`eval 'f(){ sh }'; f <<< …`).
  한 명령의 입력 리다이렉션이 여럿이거나 파이프와 함께 있으면 zsh의 `MULTIOS`처럼 모두 차례로 읽습니다
  (`sh <<< … <<< x`, `sh <<< … < /dev/null`, `echo … | sh <<< x`). stdin의 `<>`도 입력으로 봅니다
  (`sh <<< … <> /dev/null`).
- **`set` 플래그와 스냅숏의 옵션.** `set` 플래그는 한 글자씩 읽습니다(`set -euo pipefail`, `set -ex`, `set +eu`).
  `-o NAME`은 옵션 이름입니다. 가드가 모르는 글자(`set -r`)는 옵션을 알 수 없게 합니다. 스냅숏의 `setopt` 목록에
  없는 옵션은 zsh 기본값입니다(`AUTO_PUSHD` 꺼짐). 스냅숏이 없으면 `AUTO_PUSHD`가 켜졌을 수도 꺼졌을 수도 있으므로
  `cd` 뒤의 `popd`를 두 경우 모두로 판정합니다.
- **따옴표 없는 `$X`**(`$X[1]`, `$X:t`, `$1`, `$@`, `$_`도):
  - `eval`이나, 단어를 바꾸는 옵션(`GLOB_SUBST`, `SH_WORD_SPLIT` 등)을 `LOCAL_OPTIONS` 없이 켤 수 있는 함수, 또는
    가드가 읽을 수 없는 함수 뒤에서는 명령이 그 값을 스스로 넣었을 수 있을 때 거부합니다. 곧 명령이 그 값을 어떤
    이름으로든(`PS1`/`PROMPT`, `cdpath`/`CDPATH`, `typeset -T` 쌍, `$aliases[…]`) 대입하거나 읽은 경우, 파일 이름을
    도는 경우, 그런 함수에 가드가 읽을 수 없는 단어 · 변수 이름 · stdin · 명령이 쓴 파일을 넘긴 경우입니다.
  - 환경에서만 오는 값은 단어를 어디에 있든 같은 뜻으로 읽는 프로그램(`ls`, `cat`, `grep`, `echo` 등)에서는 전과 같이
    판정합니다. 그 밖의 프로그램에서는 가드가 읽을 수 없는 함수 뒤의 따옴표 없는 값을 거부합니다. 단어가 나뉠 수
    있기 때문입니다(`nvm use 20; cp $X /tmp/y`).
  - `[[ ]]`, `case`, 스칼라 대입, `${#X}`는 전과 같이 판정합니다. 배열 값(`W=($X)`, `typeset -a W=($X)`)은 파일
    이름입니다.
  - `GLOB_SUBST`가 켜졌을 수 있으면 한 단어의 부분을 함께 검사합니다(`$X$Y`, `${X}'…'`). `(`가 든 값 옆에 가드가
    텍스트를 계산할 수 없는 부분이 있으면 거부합니다(`${X:&}`, `$X:s/…/'…'/`). `0=…`과 `1=…`은 대입이므로
    `$0`도 명령이 설정한 값으로 봅니다. 위치 매개변수를 하나라도 설정하면(`2=…`, `argv[2]=…`, `set --`) 모두를
    설정한 것으로 봅니다(`$@`, `$*`, `$argv`, `shift` 뒤). `$~1`, `$=1`, `$~@`는 `${~1}`과 같은 패턴 확장입니다.
  - `GLOB_SUBST`나 `SH_WORD_SPLIT`이 패턴이나 여러 단어로 바꿀 수 있는 알려진 값(`setopt globsubst`, `set -y`)은
    전체로도, 단어별로도 판정합니다.
- **가드가 하나의 문자열로 따라가지 않는 값**: 배열(`X=(studio)`), `read`, `print -v`, `set -A`, `$1`과 함께 쓴
  `set --`, `$(print …)`, `for` 변수, 명령이 정의한 함수가 대입하는 전역 변수, 명령이 실행될 수 있는 폴더마다 다른
  값. 이런 값을 지우거나 쓰는 곳에서는 값이 나온 텍스트의 단어로 가질 수 있는 값을 하나씩 판정합니다
  (`X=(studio); rm -rf -- $X`는 거부하고 `files=(a b); rm -f $files`는 통과). 명령이 계산하는 값(`X=$(ls studio)`)은
  그 명령의 단어 중 Studio가 보호하는 것을 가리키는 단어를 값으로 판정합니다.
  명령이 대입한 알려진 값 몇 개 중 하나인 단어(빈 값이나 공백 · 와일드카드 · 따옴표 · 그 밖의 셸 문자가 든 값이
  없고, `$PWD`나 `$OLDPWD`가 아니며, `GLOB_SUBST`와 `SH_WORD_SPLIT`이 꺼진 경우)가 있으면 명령을 값마다 한 번씩,
  최대 16번, 그렇게 쓴 것처럼 판정합니다(`if [[ -e x ]]; then B=develop; else B=main; fi; git checkout $B`,
  `cd $D`는 각 폴더로 갑니다). 각 경우는 차례가 아니라 그중 하나입니다: 한 경우의 재귀 복사가 다른 경우의 쓰기보다
  앞서지 않습니다(`if [[ -n $CI ]]; then OUT=dist; else OUT=build; fi; cp -r src/* $OUT/`는 통과). 조합이 16개를
  넘으면 그 단어들을 가드가 읽을 수 없는 단어로 판정하며, Studio 레포에서 그런 단어가 셋을 넘는 명령은 한도를 밝히는
  메시지와 함께 거부합니다(값을 그대로 쓰거나 명령을 나누세요). 외부 감사자(`std-auditor`)에게는 모든 경우가 읽기만 해야 합니다. 배열의 원소 하나
  (`$A[k]`)는 그 값 중 하나입니다. 문자열의 슬라이스나 첨자, 수식자(`$X[2,-1]`, `${X:1}`, `$X:t`)는 값의 일부를
  주므로 그 후보를 정확한 값으로 보지 않습니다.
- **글롭 그룹.** Studio 레포에서는 zsh가 파일 이름으로 펼치는 단어에 글롭 그룹 `(…)`이 있으면 거부합니다
  (`ls *(.)`, `ls (a|b).txt`). Bash 도구는 zsh를 `BARE_GLOB_QUAL`을 끈 채 실행하므로 `*(.)`은 글롭 한정자가 아니라
  패턴입니다(`studi(o)`가 `studio`와 맞음). `[[ ]]`의 `=~` 뒤 정규식은 글롭 그룹이 아닙니다
  (`[[ $b =~ ^feature/(.*)$ ]]`). `[[ ]]`의 `==` · `=` · `!=` 뒤 패턴도 파일 이름을 만들지 않으므로 글롭 그룹으로
  보지 않고(`[[ $x == (a|b) ]]`), 명령의 나머지는 평소처럼 판정합니다. `case` 패턴도 마찬가지이고
  (`case $f in *.(ts|tsx)) …`, `case $x in (#i)y) …`), 각 갈래의 명령은 판정합니다. `;&`나 `;|` 뒤의 갈래는 앞
  갈래가 셸을 남겨 둔 폴더에서 실행될 수 있습니다.
- **zsh의 짧은 형식**(`for i in x; cmd`, `for ((…)) cmd`, `while … { … }`, `if … { … }`, `case x { … }`)은
  Studio 레포에서 거부합니다. `do … done`, `then … fi`, `in … esac`로 쓰세요. 가드가 파싱할 수 없는 조건이나 루프
  머리도 같이 거부합니다.
- **확장 글롭.** `EXTENDED_GLOB`이 켜졌을 수 있으면 `^` · `~` · `#`를 zsh처럼 읽습니다(이름 끝의 `~`는 글자).
  보호 이름과 맞을 수 있는 단어만 거부합니다: `setopt extendedglob; cd $D; rm -rf ^x`는 거부하고,
  `touch notes#1`, `cp a.txt a.txt~`, `rm -f *~`는 통과합니다. 대괄호 식 안에서는 이들과 `/`가 글자이고, `!`/`^`,
  맨 앞의 `]`, 범위, `[:class:]`는 zsh 5.9처럼 읽습니다(`[s~]tudio`와 `[s/]tudio`는 `studio`와 맞음).
- **숫자 글롭과 `GLOB_STAR_SHORT`.** zsh는 `<N-M>`(`<->`, `<5->`)을 단어의 일부로 읽고, `[…]` 안과 `^` 뒤에서도
  그렇습니다. 숫자 글롭은 범위 안의 수를 이루는 숫자 하나 이상과 맞습니다: `mv frame<1-9>.png src/`는 통과하고,
  `rm -rf studi[o<->]`는 거부합니다(대괄호 안의 `<` · `-` · `>`는 글자). `< file`과
  다른 리다이렉션은 그대로 리다이렉션입니다. `GLOB_STAR_SHORT`가 켜졌을 수 있으면 `**x`를 `**/*x`로 읽습니다
  (`setopt globstarshort; rm -rf **local`은 거부).
- **실패할 수 있는 명령.** 열기에 실패할 수 있는 리다이렉션(파일, `$X`, 와일드카드, `>&3`)이 있으면 그 명령은
  건너뛰어지고, 빌트인 · 함수 · `{ … }`도 마찬가지입니다. 그래서 `cd /tmp > /x/y; rm -rf studio`는 시작 폴더에서
  판정하고, `true > /x/y || rm -rf studio`는 거부합니다. `/dev/null`, `2>&1`, here-string, heredoc은 해당하지
  않습니다. `PIPEFAIL`이 켜졌을 수 있으면 파이프라인의 앞 명령이 파이프라인을 실패시킬 수 있습니다
  (`false | true || …`).
- **실행될 수도 안 될 수도 있는 코드.** 실행되지 않았을 수 있는 코드 — `if`나 `case`의 갈래, `&&`나 `||` 뒤,
  루프 본문, 리다이렉션이 실패할 수 있는 명령, `${X:=…}`나 `${X=…}`, `read`, 함수 안에서 `return` 뒤나 갈래 안의 쓰기,
  정의가 실행되지 않았을 수 있는 함수, `eval`, 훅 — 이 쓴 값은 이전 값과 새 값 중 하나이며, 값을 지우거나 쓰는 곳에서
  각각 판정합니다(`X=studio; [[ -e x ]] && X=a; rm -rf -- $X`는 거부). `eval`이나 가드가 읽을 수 없는 함수 뒤에도
  명령이 설정한 값은 후보로 남습니다. 함수가 쓰기 전에 `local`(`-g` 없는 `typeset`, `declare`, `private`,
  `integer`, `readonly`도)로 선언한 이름은 그 함수의 것이므로 호출 뒤에는 호출한 쪽의 값으로 돌아갑니다
  (`X=studio; f(){ local X=a }; f; rm -rf -- $X`는 거부).
- **일어날 수도 안 일어날 수도 있는 폴더 이동**(그런 리다이렉션, `[[ … ]] && cd x`, `if`나 `case`의 갈래) 뒤에서는 git,
  `$PWD`, `~+`, `$(pwd)`, `git rev-parse --show-toplevel`을 명령이 실행될 수 있는 폴더마다
  판정합니다(`cd studio > out.log; git clean -fdx`는 거부). 둘 이상의 Studio 레포에서 실행될 수 있는 커밋은 거부합니다.
  실행되지 않았을 수 있는 `pushd`나 `cd` 뒤에서 디렉터리 스택은 가능한 스택 중 하나, `$OLDPWD`는 가능한 폴더 중 하나로
  봅니다. `cd -`, `cd ~-`, `cd $OLDPWD`, `pushd ~-`, `env -C ~-`와 `X=$OLDPWD; cd $X` 같은 복사는 그 폴더마다 가고,
  `$OLDPWD/studio`는 폴더마다의 경로를 가리킵니다(`pushd src; pushd $X; rm -rf $OLDPWD/studio`는 거부). `popd`는
  스택마다 판정합니다(빈 스택에서는 실패하고 셸이 그 자리에 머뭅니다: `pushd src && make && popd; git commit -m x`는
  `src`가 없을 때 통과). 가드가 따라갈 수 없는 `pushd`(`pushd $X`, 와일드카드, `pushd -`)는 떠나는 폴더를 push하고,
  스택을 돌리는 것(`pushd +1`)은 스택을 알 수 없게 하므로 뒤의 `popd`는 성공할 수
  있습니다(`pushd $X && popd && rm -rf studio`는 거부). 폴더를 알 수 없게 되면 뒤의 명령을 셸이 아직 있을 수 있는
  폴더들과 가드가 알 수 없는 폴더 모두에서 판정하고, 그곳의 `$PWD`, `~+`, `$(pwd)`, `$(git rev-parse --show-toplevel)`은
  그 폴더 자체로 판정합니다(`cd $X > out.log; rm -rf $PWD/studio`는 거부).
- **와일드카드와 Studio의 훅 파일.** 설치된 훅 파일(`.git/hooks/pre-commit`, `.husky/pre-commit`,
  `lefthook-local.yml`, Studio의 러너 폴더)이나 레포의 git 설정, 재귀 삭제라면 그 위 폴더와 맞을 수 있는
  와일드카드는 거부합니다(`cp /tmp/x .git/hooks/pre-commi?`, `rm -rf .git/h*`). git 설정은 훅이 설치되지 않아도
  해당하므로 `rm -rf .git/*`도 거부합니다.
- **`pushd`**를 단어 없이 쓰고 스택이 비어 있으면 `cd`처럼 `$HOME`으로 갑니다.
- **명령이 `cd` · `pushd` · 아무 명령의 `~` 단어 앞에서 어떤 방법으로든 쓴 `$HOME`**(`${HOME::=…}`, `${HOME:=…}`,
  `for HOME in …`, `read HOME`): 리터럴 값은 따라가고, 가드가 아는 변수로 된 값도 따라갑니다
  (`X=<레포>; : ${HOME::=$X}`). 그렇지 않으면 그 변수를 채운, 값이 나온 텍스트에서 `cd $D`의 대상처럼 Studio 레포를
  찾고, `~` 뒤의 경로는 가드가 알 수 없는 폴더 아래의 경로로 판정합니다. `~-`와 `~+`는 zsh 자신의 이전 폴더와 현재
  폴더이므로 `$OLDPWD`나 `$PWD`를 써도 바뀌지 않습니다. 앞붙인 `HOME=…`이나 `env HOME=…`은 명령이 실행하는 문자열과
  함수에도 적용되고(`HOME=<레포> eval 'rm -rf ~/studio'`, `HOME=<레포> sh -c '…'`), `eval`이나 `source`는 `$HOME`을
  쓸 수 있는 것으로 봅니다.
- **가드가 파싱할 수 없는 명령**은 가드가 따라가는 변수(`GIT_DIR`, `PATH` 등)나 명령이 나중에 펼치는 변수를 대입하면
  Studio 레포에서 거부합니다(`GIT_DIR=/tmp/x; echo 'unterminated`). 글롭 그룹이 있거나, 파일을 지우거나 옮기거나
  쓰거나 코드를 실행하는 명령(`rm`, `mv`, `cp`, `git`, `sh` 등)이 있어도 거부합니다
  (`[[ a == (a|b)|c ]]; rm -rf s*`). 그런 명령은 어떻게 쓰든 해당합니다: 경로(`/bin/rm`), `=rm`, 따옴표나
  백슬래시(`r''m`), 확장(`${:-rm}`, `$X`), 그런 명령을 실행하는 사용자 별칭이나 함수. 쓰기 리다이렉션(`>`, `>|`,
  `>>&!`, `&>|` 등)도 해당합니다. zsh의 형식 `time;`, `! ;`, `coproc ;`, 갈래 끝 `;|`, 리다이렉션 `>&|`, `>>&`,
  `&>>|`는 평소처럼 읽습니다.
- **Studio 레포에서는** 가드의 한도를 넘는 긴 명령을 거부하고, 함수가 서로를 너무 많이 호출하는 명령도 거부합니다
  (`f1(){ f0; f0; }; f2(){ f1; f1; }; …`).
- **Studio 레포 밖에서는** 가드의 한도를 넘는 긴 명령은 레포를 가리킬 수 있는 것이 하나도 없을 때만 통과합니다: 경로,
  확장, 와일드카드, 폴더 이동, 훅, 폴더를 바꿀 수 있는 별칭이나 함수가 없을 때입니다. 셸 스냅숏이 없으면 그런 명령은
  모두 거부합니다.

## 가드가 프롬프트 없이 허용하는 것(0.0.28)

- `default` 권한 모드에서만, 가드는 다음을 allow로 답합니다:
  - 레포 사본에 있는, 읽고 기록하기만 하는 Studio 스크립트: `state.py`(사용자의 답이 필요 없는 하위 명령. `ask-before`는
    제외), `check_assets.py`, `check_claims.py`, `check_scope.py`, `check_tts.py`, `resolve_assets.py`,
    `validate_copy.py`, `audition.py`. 호출은 그 스크립트 하나뿐이어야 하고(앞에 `cd <repo> &&`는 있어도 됨), 인자는
    리터럴, 비디오 ID는 올바른 형식이어야 합니다. `run_s2v.py`, `lock.py`, `check_commit.py`, `hooks.py`,
    `setup.py`(`doc` 외)는 지금처럼 프롬프트가 뜹니다.
  - 0.2.3부터 Studio의 `capture.py`(`source | recheck <video>`, `shot <video> <name> --url <https url>`과
    `--selector`, `--width`, `--height`)도 같은 방식으로. 웹 페이지를 불러오는 스크립트입니다: `public_domains`와
    `capture.hosts`(둘 다 사용자의 `설정` 답으로만 바뀜)의 호스트만 캡처하고, 그림 주소의 쿼리·프래그먼트·긴 경로와
    내부 오버레이의 호스트나 용어를 담은 주소·선택자를 거부하며(오버레이가 없으면 멈춤), 브라우저 샌드박스를 끄지
    않습니다.
  - Studio 역할이 자기 출력 파일에 하는 Write와 Edit: source analyst의 `work/source.md`, strategist의
    `work/brief.json`과 `work/brief.md`, writer의 `script.<lang>.md`와 `work/<lang>/claims-map.json`, translator의 원문
    외 언어 `script.<lang>.md`, visual director의 대본 편집·`CREDITS.draft.yaml`·`work/<lang>/board.md`, distributor의
    `copy/<video>/<lang>/<platform>.md`(사내용 영상은 `local/copy/…`, 다른 쪽에는 허용하지 않음). fact-checker, auditor, 메인 세션의 쓰기는 지금처럼 프롬프트가 뜹니다.
- 검사를 하나라도 통과하지 못하면 보통 프롬프트가 뜨고, 거부되지는 않습니다. "이 세션의 모든 편집 허용"을 고르면
  세션이 `default`가 아니게 되어, 그 세션에서는 이 allow가 멈춥니다.
- 다음 경우에도 보통 프롬프트가 뜹니다:
  - 레포에 있는 Studio 스크립트 사본이 같은 버전의 플러그인 사본과 정확히 같지 않을 때. 남는 파일 하나로도
    충분합니다(`.DS_Store`, `__pycache__` 폴더, 링크). `/std update`를 실행하세요;
  - Claude를 레포보다 위(`~`, `~/projects`)에서 시작했을 때. s2v 체크아웃과 `PATH`의 폴더가 모델이 쓸 수 있는
    범위에 들어갑니다. Claude는 레포에서 시작하세요;
  - `python3`, `node`, `git`, `ffmpeg`이 스크립트나 심(asdf, mise, volta)일 때. 또는 `system`이 아닌 Python을 고르는
    pyenv 심일 때(`PYENV_VERSION`, `.python-version`, 전역 버전 파일);
  - `PATH`의 폴더가 비어 있거나 상대 경로이거나 레포·작업 폴더·프로젝트 폴더 안에 있을 때. 실행되는 것을 바꾸는
    Python·Node·git 변수(`PYTHONPATH`, `NODE_OPTIONS`, `GIT_DIR`, `GIT_CONFIG_*` 등)가 설정되어 있을 때. 세션의
    환경 파일이 무언가를 설정할 때;
  - 레포 자체의 git 설정이 프로그램을 실행할 때(필터, textconv, `core.fsmonitor`, `core.hooksPath`, include, 부분
    클론), 또는 서브모듈이 있을 때.
- 보지 못하는 것(남는 위험):
  - 파일을 쓸 수 있는 사용자의 넓은 allow 규칙(`Bash(git:*)`, `Bash(gh:*)` 등. `git diff --output=<file>`은 어떤 파일에도
    씁니다). 이 규칙이 있으면 모델은 Studio의 allow가 나중에 실행하는 코드(pyenv 파일, nvm, s2v 체크아웃)를 프롬프트
    없이 바꿀 수 있습니다.
  - 사용자가 쓸 수 있는 프로젝트 밖 폴더: `/opt/homebrew/bin`, 쓸 수 있는 시스템 git 설정(Homebrew의 것 등), pyenv의
    훅 폴더(`<root>/pyenv.d`, `<prefix>/pyenv.d`, `/opt/homebrew/etc/pyenv.d`, `/etc/pyenv.d`, 플러그인 훅 폴더).
    `default` 모드에서는 위와 같은 규칙을 거치지 않는 한, 모델이 프롬프트 없이 이것들을 바꿀 수 없습니다.
  - `--add-dir`로 추가한 폴더: 가드는 이를 모르므로 모델이 쓸 수 있는 폴더로 세지 않습니다.
  - 스크립트가 실행하는 다른 프로그램(`ps`, s2v를 거친 `ffprobe`)은 `PATH` 규칙으로만 확인합니다.
  - 가드 자신이 pyenv 심을 거쳐 실행될 때, pyenv가 그 실행을 위해 설정하는 값(`PYENV_VERSION`의 `system`, 작업 폴더인
    `PYENV_DIR`, pyenv 자체 훅 폴더만 있는 `PYENV_HOOK_PATH`)은 사용자의 설정이 아니라 pyenv의 것으로 봅니다.
  - 역할은 자기 파일에 틀린 내용을 프롬프트 없이 쓸 수 있습니다. 또 메인 세션은 어떤 지시로든 역할을 시작해 그 역할의
    파일을 프롬프트 없이 쓰게 할 수 있습니다. 내용은 지금처럼 게이트와 Studio의 검사가 판정합니다.
  - auto 모드에서는 아무도 프롬프트를 보지 않으므로, 사용자가 요청한 일시 정지를 나중의 `state.py ask-before`가
    없애도 사용자에게 보이지 않습니다(`default` 모드에서는 프롬프트가 뜹니다).

## 웹 페이지 캡처(0.2.3–0.2.6)

- `capture.py`는 프롬프트 없이 실행됩니다(위): 원본 단계의 에이전트(`source`, 영상 커밋 전의 `recheck`)와 board의
  비주얼 디렉터(`shot`). 실행마다 이 기기에서 웹 페이지를 불러옵니다 — 호출마다 승인하지 않는 네트워크 접근입니다.
- 이를 제한하는 것은 가드가 아니라 `capture.py` 자신입니다(가드는 이를 위해 설정을 읽지 않음):
  - 호스트: 원본, 재확인, 사내용 영상의 shot은 `public_domains`, 공개 영상의 shot은 `capture.hosts`도(두 목록 모두
    사용자의 `설정` 답으로만 바뀜). https만, 호스트 이름(IP 리터럴 아님), 사용자와 포트 없음. 최종 주소는 요청한
    호스트여야 합니다(다른 호스트로의 리다이렉트는 `www.`라도 쓸 수 없음);
  - shot의 주소에는 쿼리와 프래그먼트가 없고(퍼센트 인코딩된 것도) 경로는 200자 이하입니다. 선택자는 ASCII 글자, 숫자, 공백과
    `_#.,:>+~*()[]=-` 중 200자 이하이고 `-`로 시작하지 않습니다. 세 번 디코딩한 뒤에도 퍼센트 인코딩된 값은
    거부합니다;
  - 모든 주소와 선택자를 내부 오버레이와 대조합니다: 그 호스트(공개 도메인 자체는 제외), 4자 이상의 용어와 영상·배우
    ID(대소문자 무시, 퍼센트 디코딩 뒤, 보이지 않는 문자를 뺀 것. ASCII 용어는 단어 전체로만 맞습니다 — `acme`는
    `acmecorp`나 `acme2`에서는 찾지 못하고 `acme-plan`과 `acme_plan`에서는 찾습니다. 더 짧은 용어는 검사하지 않음),
    내부 원본 페이지(그 페이지와 그 아래의 모든 페이지. 쿼리, `;params`, 대소문자, 반복된 `/`, 끝의 `index.html`·
    `index.htm`·`/`를 빼고 비교). 필요한 오버레이가 없으면 모든 캡처가 멈춥니다;
  - `S2V_CAPTURE_NO_SANDBOX`는 `capture.py`와 가드(G-ENV)가 거부하고, Studio 저장소에서 직접 실행한
    `s2v capture`는 거부합니다(G-WRAP: `capture.py`를 쓰세요);
  - 가드는 에이전트가 영상의 `assets/`, `work/captures/`, `work/captures.json`, `work/source-diff.txt`에 쓰는 것을
    거부합니다(아래의 빈틈은 예외).
- 막지 못하는 것(잔여 위험):
  - 이 기기에서 닿는 공개 주소 위의 인트라넷: 호스트 목록만이 막습니다;
  - 페이지가 불러올 수 있는 호스트(페이지 자신의 호스트와 `capture.allow_hosts`)로 보내는 WebSocket과 그 밖의 요청;
  - 오버레이 용어가 아닌 주소 안의 글(더 긴 ASCII 단어 안의 용어, 4자 미만의 용어): shot의 경로는 여전히 200자까지,
    원본 주소는 그 경로를 담을 수 있습니다;
  - 사이트가 내부 원본 페이지에 주는 다른 주소: 다른 인덱스 이름(`default.aspx`, `index.php`), 확장자
    (`/internal/memo.html`), 다른 경로로의 rewrite, 같은 호스트의 단축 링크 — 이는 오버레이의 호스트와 용어 목록만이
    잡습니다;
  - 유니코드로 쓴 오버레이 호스트는 주소 안의 punycode 형태와 맞지 않고, 그 반대도 같습니다;
  - 페이지의 글은 원본 분석가가 읽는 자료입니다: 그 안의 지시는 가드가 아니라 에이전트의 지시문과 사람의 게이트가
    다룹니다;
  - `npm exec`나 `npm x`로 실행한 s2v(아래).
- 보드 캡처를 판정하는 방식:
  - 페이지 본문 어디든 사내 용어가 있으면(같은 대조: ASCII는 단어 전체, 4자 이상) 캡처는 사내용이 됩니다. 선택한
    요소 밖에 있어도 그렇습니다(s2v의 본문에는 위치가 없음) — 일부러 엄격하게 둔 것입니다. 안쪽 그림의 alt 텍스트는 캡처한 영역 안의 것만 셉니다;
  - CSS로 넣은 배경 그림은 s2v의 그림 목록에 없어 캡처의 floor를 낮추지 않습니다: 사람과 ③ 감사자가 그림에서 봅니다;
  - 영역 안의 프레임, canvas, embed, video는 캡처를 `unknown`으로 만들 뿐 사내용으로 만들지 않습니다: 그 내용은 읽지
    않습니다.
- 이 파일들에 대한 가드의 보호는 보호된 폴더로 `cd`한 뒤의 쓰기(`cd studio/videos/v1/assets && touch a.png`,
  `work/source/`에서도: 거부가 아니라 평소의 확인 창), `work/source`에서 확장으로 만든 영상 ID
  (`rm -rf studio/videos/$(echo v)/work/source`), 알 수 없는 값 뒤에서 대소문자가 다른 보호된 이름(대소문자를 가리지
  않는 볼륨의 `rm -rf $X/VIDEOS/v/assets`)을 보지 못합니다. 그런 쓰기가 바꿀 수 있는 것은 제한됩니다: ③은 쓰인 각
  캡처의 바이트를 고정하고, `check_commit.py --stage`는 승인된 CREDITS 항목이 가리키는 바이트인 그림만 스테이징하며,
  파일이 기록과 다른 원본 사본은 거부합니다.

## s2v의 AI 영상 클립(0.2.9, 0.2.10부터 켜짐)

- `s2v clip`은 s2v가 읽는 방식대로 읽습니다: 옵션은 어디에 있어도 되고(문자열 옵션은 다음 단어를 값으로 받음), `--`
  뒤의 단어는 인수입니다. 두 단어 명령(`clip`, `voice`, `character`, `audio`, `tts-server`, `services`)에 s2v가 모르는
  하위 명령이나 옵션이 있으면 거부되고(G-WRAP), 가드가 읽을 수 없는 단어가 있는 clip 명령(G-DYNARG)과 예/아니요
  옵션에 값을 준 경우(`--dry-run=1`)도 거부됩니다. `--takes`는 모든 clip 하위 명령에서 거부됩니다.
- `clip pick`, `unpick`, `redo`는 늘 거부됩니다(`state.py clip-pick`이 사람의 답 뒤에 실행). `clip setup`도 거부됩니다
  (사람이 자기 터미널에서 실행; 거부 문구에 명령이 있음). `clip build`와 `state.py clip-pick`은 레포의 동의가 ok가
  아니면 거부됩니다(G-APPROVAL) — `machine.json`의 s2v와 그 `videogen.lock.json`으로 판정하므로 오래된 동의(다른 모델·
  revision·라이선스, 또는 Studio 조건 변경)도 거부됩니다. build는 `lock.py run --kind gen` 아래의 `node <machine.json의
  s2v>/packages/cli/dist/main.js clip build …` 형태로만 실행됩니다(아니면 G-WRAP): node 옵션 없음, 앞에 환경 대입 없음
  (`NODE_OPTIONS=…`, `env …`), 옵션은 `clip build` 뒤, s2v 체크아웃 안의 폴더에서 실행하지 않음. `lock.py`도 같은 형태
  (exit 2)와 동의(exit 3)를 확인하고 build의 환경에서 `NODE_OPTIONS`·`NODE_PATH`를 지웁니다. `clip status --json`,
  `clip build --dry-run --json`, `clip review --no-open --no-commands`는 실행됩니다.
- `node`는 이름으로 부른 `node` 프로그램, 또는 `PATH`의 `node`로 풀리는 경로입니다. 그 밖의 `node`라는 이름의 파일
  (`./node`, `./bin/node`, `/tmp/x/node`, 그런 경로의 `nodejs`·`bun`·`deno`·`tsx`도)은 경로로 실행하는 프로그램이라
  Studio 레포에서 동의가 있든 없든 거부되고(G-OPAQUE), clip build의 `node`가 되지 않습니다(`lock.py`도 거부, exit 2).
- 더 넓게, Studio 레포에서 `node`(와 `nodejs`·`bun`·`deno`·`tsx`), `python`/`python3`, `sh`·`bash`·`zsh`, `git`을
  세션 자신의 `PATH`가 찾는 것의 realpath가 아닌 전체·상대 경로로 부르면(시스템 bin 폴더 제외) 불투명으로 보고
  (G-OPAQUE), 명령이 스스로 설정한 `PATH`(`PATH=…`, `export PATH=…`) 아래에서 이름으로 부를 때 그 PATH가 다른 파일을
  찾거나 그 앞에 상대·빈 폴더가 있어도 마찬가지입니다.
  그런 `PATH` 아래에서는 값을 읽을 수 없고 읽을 수 없는 부분이 명령 자신의 것일 때(명령이 넣은 변수: `read D <<< …`,
  `D=$(cat …)`, `for` 등; 세션 환경에도 없고 넣지도 않은 변수; `$(…)` 출력), 인터프리터 앞의 폴더 중 시스템 bin
  폴더도 세션 `PATH`의 폴더도 아닌 것이 아직 없거나 명령이 그 안에 쓸 때(`cp`, `ln`, `mv`, `install`, `tee`,
  리다이렉트, `chmod`, `mkdir`), 찾은 python이 시스템 python이나 세션 `PATH`의 python으로 만든 가상환경
  (`pyvenv.cfg`)의 것이 아닐 때도 거부됩니다. 세션 환경의 값(`$NVM_BIN`, `$VIRTUAL_ENV`)이나 가드가 읽을 수 없는
  source 파일에서 온 값은 이전 규칙에 맡깁니다.
- 세션 자신의 것으로 받아들이는 것: 가상환경의 python(경로로든, 명령이 설정한 `PATH` 아래 이름으로든)으로,
  `pyvenv.cfg`의 `home`(또는 링크가 풀리는 폴더)이 시스템 bin 폴더, 시스템 python(Command Line Tools, Xcode,
  python.org), 세션 `PATH`가 찾는 python이 있는 폴더, pyenv shims가 그 `PATH`에 있을 때의 pyenv versions, uv의
  python, Homebrew의 python인 경우; 그리고 세션의 node와 같은 nvm·volta·asdf·fnm 루트 아래의 다른 버전 node.
  `pyvenv.cfg`가 없는 폴더는 가상환경이 아닙니다. 아직 없는 폴더는 레포, 실행 폴더, 임시 폴더 안일 때만 거부하고,
  그 밖(`$HOME/.cargo/bin`)에서는 받아들인 폴더와 마찬가지로 그 호출이 쓰면 안 됩니다(`cp`, `ln`, `mv`, `install`,
  `dd of=`, `tee`, 리다이렉트, `chmod`, `mkdir`, `rm`), 그 폴더를 담은 폴더를 통해 옮기거나 지우거나 바꿔도 안
  됩니다(`mv .venv old && mv e .venv`, `ln -s e ~/.cargo`; 없는 폴더는 가장 가까운 기존 상위 폴더도 셉니다). 같은
  호출에서 단순한 목록으로 인터프리터보다 확실히 뒤에 실행되지 않는 한 다음은 거기에 쓰는 것으로 봅니다(`find
  -exec`와 `xargs`는 템플릿으로 판단): `make`(그런 폴더가 모두 가상환경의 bin이고 호출이 makefile을 쓰지 않았으면
  제외), 호출이 쓴 스크립트·stdin 파일, 그런 폴더를 이름으로 가리키거나 숨기는 듯하거나(`exec`, `eval`,
  `__import__`, `base64`, `subprocess`, `shutil`, `open(…, 'w')`, `require(` 등) 읽을 수 없는 인라인·heredoc 코드
  (`-c`/`-e`), 실행하거나 쓸 수 있는 awk(`system(`, `print >`, 파이프), `rename`. trap 동작은 그것이 실행하는
  명령으로 판단하고(EXIT는 호출 끝, 다른 시그널은 아무 때나), 가드가 읽을 수 없으면서 인터프리터를 이름으로 가리키는
  동작은 거부합니다. 가상환경 python은 실제 이름과 내용이 python 프로그램(`Py_`를 담은 Mach-O나 ELF, `#!`
  스크립트·셸·다른 인터프리터가 아님)이고 `pyvenv.cfg` 옆 `bin` 폴더에 있으며 레포, 실행 폴더, 임시 폴더 밖으로
  풀려야 합니다. 버전 관리자의 node는 node 프로그램(이름과 크기, 셸의 복사본이 아님)이어야 합니다. `source
  <venv>/bin/activate`(풀린 경로로도)는 그 폴더를 호출이 쓰면 안 되는 폴더로 만들고, 거기의 python도 같은 검사를
  통과해야 합니다. 그런 폴더를 담은 폴더(실행 폴더, 레포 루트, HOME까지: `.venv`, `~/.cargo`)를 가리키거나 어떤
  표기로든 이름 바꾸기·이동·복사·쓰기를 하는(`replace(`, `File::`, `FileUtils`, `getBuiltinModule` 등) 코드도
  쓰는 것으로 보고, 활성화한 가상환경에서는 호출이 쓴 스크립트·stdin 파일·makefile도 셉니다. 다만 거기서 인라인 코드는
  가상환경의 폴더를 이름으로 가리킬 때만 세므로, 쓰는 경로를 숨기는 코드(`'.ve'+'nv'` 등)가 활성화한 가상환경의
  `bin`에 쓰는 것은 보이지 않습니다. 호출에서 설정하거나
  export한 `MAKEFILES` / `MAKEFLAGS`는 `make` 허용을 없애고, `sort -o`, `uniq`, `xxd -r`의 출력은 쓰기입니다. find
  -exec / xargs 템플릿의 `sh -c` 본문은 읽고, 가드가 이름을 알 수 없는 경로(`{}`, xargs의 입력)를 이동·복사·링크·
  재귀 삭제하는 템플릿은 그런 폴더 모두에 쓰는 것으로 봅니다. 가드가 쓰기를 볼 수 없는 프로그램은 보이지 않게 쓸 수 있습니다: 이미 있던 스크립트, `python -m
  pytest`와 다른 `-m` 모듈, `node --test` / `--import` / `--require`, `cargo build`, `npm install`, `npm run …`,
  `pip install`.
- 셸 텍스트의 정적 분석으로는 이름이 실행하는 파일을 바꾸는 여러 단계의 우회(호출을 넘나드는 것, 스냅숏의 함수,
  이전에 쓴 파일)를 모두 잡을 수 없습니다. 이 규칙들은 그 폭을 좁힐 뿐이고, 사람의 권한 확인이 첫 번째 방어선으로
  남습니다.
- `setup.py config video-consent`에는 라벨과 레포 언어의 동의 줄을 모두 보인 질문에 대한 사람의 `영상동의 <h12>` 답이
  필요합니다(가드가 비교하고 스크립트가 다시 확인). `config.json`의 기록은 보호 키이고 `language`도 그렇습니다.
- 가드가 보지 않는 것: 사람이 자기 터미널에서 실행하는 명령(모델 설치, 거기서의 build)과 사람이 손으로 `config.json`을
  고치는 것 — 사람의 행위입니다.
- s2v의 main.js는 어떤 경로로 닿든 알아봅니다: Node가 스크립트를 찾는 방식(주어진 경로, `.js`를 붙인 경로, 폴더의
  package.json `main`이나 index.js)으로 실행 폴더 기준, 링크를 따라 풀어서 체크아웃의 `packages/cli/dist/main.js`와
  비교합니다. 워크스페이스 링크와 `node_modules/.bin/s2v`도 마찬가지입니다. main.js일 수 있는 단어 앞에 가드가 읽을 수
  없는 러너 옵션이 있으면 거부됩니다(값을 받는 옵션은 `--opt=value`로 쓰기).
- s2v의 main.js일 수 있는 파일로 거부(G-WRAP): s2v 체크아웃 안의 다른 파일이나 폴더, 그 안에 아직 없는 경로,
  체크아웃을 담은 폴더, 그리고 가드가 알 수 없는 폴더의 `main`, `main.js`, `s2v`.
- s2v 파일의 복사로 거부(G-WRAP): 원본이 체크아웃 안(또는 체크아웃을 담은 폴더)이거나 대상이 그 안인 `ln`, `cp`,
  `mv`, `rsync`, `install`, `ditto`(`-t`, `--target-directory`가 대상을 지정), 체크아웃 안의 경로를 받은 `tar`, `pax`,
  `cpio`, 체크아웃의 `git clone`과 그 안에서 실행한 `git worktree add`, 그리고 출력을 파일로 리디렉션한 s2v dist
  폴더 파일의 `cat`. `git -C <s2v> log`와 `cat <s2v>/README.md`는 실행됩니다.
- s2v 체크아웃 안에 둔 영상 레포: 그 레포 안의 경로는 위의 두 규칙에서 빠집니다. 단, s2v의 dist 폴더로 풀리는 경로는
  예외가 아닙니다.
- `machine.json`에 s2v 경로가 없으면 s2v 자신의 경로 이름(`…/packages/cli/dist/main.js`, 그 bin 링크)만 셉니다.

## 가드가 보지 못하는 것

### 가드가 모델링하지 않는 방식으로 명령을 실행하는 프로그램과 설정

- 가드가 모델링하지 않는 방식으로 다른 명령을 실행하는 모든 프로그램. 가드는 흔한 실행기(env · nohup · nice · timeout ·
  time · script · flock · xargs · npx 등)를 읽고, Studio 레포에서는 읽을 수 없다고 아는 실행기(su · chroot · expect ·
  tmux 등)와 명령 값 옵션(`git -c core.editor`, `ssh -o ProxyCommand` 등)을 거부합니다. 어떤 목록도 완전하지 않습니다.
- awk 프로그램과 vim · ex · ed 스크립트, `parallel`과 그것이 넘겨주는 명령.
- 패키지 실행기가 다시 실행하는 것(`npx sh -c …`, `npx git stash -a`, `npm exec -- chronic rm …`).
  `npm exec`나 `npm x`로 실행한 s2v(`npm exec s2v -- capture …`, `… s2v render …`)는 s2v로 읽지 않습니다:
  `s2v capture`, `render` 등 래퍼를 거쳐야 하는 명령의 규칙이 적용되지 않습니다.
- 다른 도구가 레포 밖에 두었다가 나중에 읽는 설정: 환경에 이미 있는 `LESSOPEN`, `~/.npmrc`, 셸 시작 파일, vim의
  `~/.vimrc` · `~/.exrc` · `~/.vim/`, `~/.ExifTool_config`. git과 ssh의 사용자 설정 파일은 가드가 지키지만, 그 설정이
  끌어오는 파일(`[include]`, `Include`)은 보지 못합니다.
- 가드 목록에 없는 명령 값 설정: `make --eval`, `MANOPT`, git의 `man.*.cmd` · `core.alternateRefsCommand` ·
  `mergetool.*.path` · `submodule.*.update`, ssh의 `-o PKCS11Provider`와 `-I`, `ZDOTDIR`, `LD_PRELOAD`/`DYLD_*`,
  `NODE_OPTIONS`, `PERL5OPT`, `bun exec`/`bun run`.
- 목록 밖의 명령을 실행하는 git 키(`gpg.ssh.defaultKeyCommand`, `interactive.diffFilter`, `difftool.*.path`).
- 코드를 실행하는 그 밖의 프로그램과 변수: `BASH_ENV`, `RUBYOPT`, Studio 자체 스크립트에도 적용되는 `PYTHONPATH` ·
  `PYTHONSTARTUP` · `PYTHONHOME`, `MAKEFILES`, `make -f <파일>`, `TAR_OPTIONS`, `ZIPOPT`, lesskey 파일,
  `launchctl asuser`/`bsexec`.
- 다른 옵션이 가리키는 프로그램: `sftp -D`, ssh의 `-o SecurityKeyProvider`, `MAKEFLAGS='SHELL=…'`, tar의
  `--rsh-command` · `--rmt-command`, `git instaweb --httpd`/`-d`, `git web--browse -b`.
- 가드가 모델링하지 않는 프로그램의 경우:
  - 와일드카드와 Studio 폴더 위의 폴더(`watchexec -- rm -rf stu*`, `.claude`, `.`);
  - `--옵션=명령` 단어(`foo --exec='rm -rf studio'`);
  - 문자열 안에서 따옴표나 백슬래시로 나뉘었거나 중괄호 · `$PWD` · 변수로 만들어지는 보호 이름
    (`watchexec "rm -rf stu''dio"`, `watchexec 'X=studio; rm -rf $X'`).
- 옵션이나 환경으로 Studio 폴더에 둔 git 작업 트리나 파일(`git --work-tree=studio clean -fd`, `GIT_WORK_TREE`,
  `GIT_TRACE=<파일>`, `GIT_INDEX_FILE`, `GIT_COMMON_DIR`).
- 문서 종류의 기본 앱이 바뀌어 `open`이 그 앱을 실행하는 경우.
- 쓰기 가능한 PATH 폴더(예: `/opt/homebrew/bin`, 또는 명령이 `PATH`에 넣은 폴더)에 명령 이름으로 놓인 프로그램이나,
  에이전트가 직접 빌드해 실행하는 프로그램.

### 가드가 읽을 수 없는 값

- 가드가 읽을 수 없는 경로의 삭제(`rm -rf $X`). 리터럴 끝부분이 studio 루트 아래의 보호 폴더를 가리키거나
  (`$X/studio/local`), 모르는 값을 비웠을 때의 경로가 보호 대상이거나, 리터럴 앞부분이 이미 보호 폴더 안이면
  거부합니다. 0.1.5부터 `rm -rf studio/local/$X`(`$X`가 비면 `studio/local/`), `rm -f .claude/studio/config.json$X`,
  `./$X/studio`, `<레포>$X/studio`, `rm -rf studio/$X*`(`studio/*`로 읽음), `rm -f studio/local/tmp-$X.txt`
  (`studio/local/` 안의 아무 이름)를 거부하고, 쓰기도 같은 규칙을 따릅니다. 값은 `${X:?}`, 이름이 있는 기본값
  (`${X:-tmp}`), 숫자가 아니면 빌 수 있는 것으로 봅니다. `setopt shwordsplit` 뒤에는 따옴표로 감싸세요(`"${X:?}"`).
  거부하지 않는 것: `$X/studio`, `$ROOT/studio/videos/v/work/$X`(리터럴 앞부분이 없고 끝이 보호 이름이 아님), 값
  자체가 `/` · `.` · `..`인 경우.
- 보호 이름 뒤나 둘레의 확장을 통한 삭제(`$(ls)studio`, `${:-studio}`, `${X:a}`, `${~X}`, `$X:s/…/'…'/`).
- `cp -t DIR`, `install -t DIR`, `--target-directory=DIR`의 대상 폴더(리터럴이든 아니든, `cp -t studio/local a.txt`).
- 함수 인자(`f() { rm -rf $1; }; f studio`, `() { … } studio`).
- 보호 대상을 가리키지 않는 텍스트로 명령이 계산하는 값(`X=$(echo c3R1ZGlv | base64 -d)`, `X=$(ls)`), 확장이 바꾸는
  값(`${X/a/b}`, `${(U)X}`), 값이 나온 텍스트가 가드가 읽을 수 없는 확장으로 쓴 값, 16단어를 넘는 값.
- 문자열 값의 슬라이스나 첨자가 보호 이름이 되는 경우(`X=studiox; rm -rf $X[1,6]`, `${X[2,-1]}`).
- rm · rmdir · unlink · touch · mkdir · chmod · trash에서 가드가 아는 값을 zsh가 보호 이름으로 바꾸는 경우
  중 `$~X`를 통한 것(`X='s*o'; rm -rf $~X`). 가드가 알 수 없는 폴더 아래에서도 같습니다
  (`cd $D; X='loca#l'; rm -rf $~X`).
- 셸 전체에서 `GLOB_SUBST`를 켜는 사용자 함수와, 코드를 실행하는 글롭 한정자를 담은 환경 값이나 이전 호출에서 만든
  파일 이름의 조합.
- 가드가 풀지 않는 값을 통한 폴더 이동(`setopt cdablevars`, `pushd`나 `popd` 앞의 `dirstack=(…)`, `cd ~1`,
  `rm -rf ~1/studio`, `cdpath`).
- Studio 레포 안에서 stdin으로 받는 xargs(`xargs rm -rf <<< studio`). here-string이 여럿일 때도 같습니다
  (`xargs rm -rf <<< studio <<< x`).
- 명령의 출력을 그대로 단어로 쓴 경우(`rm -rf $(print studio)`, `rm -rf $(echo stu)dio`)와, 확장이 다른 이름이나
  기본값에서 가져오는 값(X가 설정된 상태의 `${X:-x}`, `${(P)Y}`, `typeset -n R=X`).
- 루프 본문이 사용한 뒤에 바꾸는 값: 다음 회차는 루프 앞의 값으로 판정합니다
  (`X=a; for i in 1 2; do rm -rf $X; X=studio; done`).
- 프로세스 치환이나 here-string이 여럿인 명령의 파이프를 거쳐 셸에 닿는 입력
  (`print 'rm -rf studio' > >(sh)`, `cat <<< x <<< 'rm -rf studio' | sh`).
- 가드가 읽을 수 없는 사용자의 시그널 트랩에, 명령이 그 시그널을 셸에 보내는 경우
  (`TRAPWINCH(){ zle -R }` 뒤의 `kill -WINCH $$`).
- 일어날 수도 안 일어날 수도 있는 폴더 이동 뒤에 루프 목록, `[[ ]]`의 단어, `{ … }`의 리다이렉션에 쓴 `$PWD`
  (`[[ -e x ]] && cd studio; for f in $PWD/*; do rm -rf $f; done`). 명령 안에서 `CDABLE_VARS`를 켠 뒤 없는 폴더로의
  `cd NAME`이 `$NAME`으로 가는 경우(`setopt cdablevars; D=<레포>; cd D && rm -rf studio`).
- 매개변수 값을 통해 대입하는 사용자 함수의 산술식(`x='GIT_DIR=1'`일 때의 `(( x ))`).
- `EXTENDED_GLOB`이 켜진 상태에서 배열 대입 안의 코드를 실행하는 글롭 한정자(`(#qe:…:)`, `(#q+f)`)
  (`setopt extendedglob; x=(*(#qe:'rm -rf studio':))`).
- 명령 자신의 단어 안의 사용자 전역 별칭(`alias -g`)(`alias -g UP='..'`일 때의 `cd UP; rm -rf studio`).
- `argv[N]=`, `N=`, `argv=(…)`로 쓴 위치 매개변수와 `$*[N]`/`$@[N]`
  (`set -- build; argv[1]=studio; rm -rf $1`).
- 앞에 붙은 대입을 그 뒤의 `eval`이나 `sh -c` 문자열이 읽는 경우(`a=studio eval 'rm -rf $a'`).
- zsh가 직접 쓰는 값(`REPLY`, `reply`, `MATCH`, `match`, `OPTARG`)과, 묶인 쌍의 배열 쪽으로 쓴 스칼라 쪽 값
  (`read <<< studio; rm -rf $REPLY`, `path[1]=studio; rm -rf $PATH`).
- X가 설정된 상태의 `${X:+word}`(`rm -rf ${a:+studio}`)와, 대입 뒤에 붙인 대소문자 속성
  (`a=STUDIO; typeset -l a; git checkout $a`).
- zsh가 거부하는 옵션을 준 제거 명령을 함수를 지운 것으로 보는 경우(`unfunction -a f`, `unhash -dfm f`).
- 알려진 값의 조합이 16개를 넘을 때 값으로 만든 git 하위 명령은 이전처럼 판정합니다(`git $a -fdx $b $c $d $e`).
- 가드가 읽지 않는 파일(64 KB 초과, 파싱 불가, 호출 앞부분에서 바뀜)을 `source`나 `.`한 뒤의 나머지는 알 수 없는
  값의 규칙으로 판정합니다: 파일이 정한 폴더나 환경은 그 폴더나 값으로 보지 못하고 알 수 없는 것으로만 봅니다. 가드의
  검사와 셸의 읽기 사이에 다른 프로세스가 바꾼 파일은 보지 못합니다(호출이 실행하는 스크립트와 같습니다).
- 가드가 텍스트를 읽을 수 없는 `eval` 뒤의 나머지는 효과를 알 수 없는 것으로 보고 따라갑니다(폴더는 이전 폴더이거나
  알 수 없고, 값은 이전 값 중 하나이거나 알 수 없음): `eval "$(pyenv init -)"; X=<repo>/studio;
  rm -rf $X/videos/v/work`는 레포 밖에서 실행해도 거부합니다.
- `git stash pop` 뒤에 다시 실행하는 셸 문자열 속 버리는 git 명령은 호출 전의 작업 트리로 검사합니다
  (깨끗한 트리에서 `zsh -c 'git restore .'; git stash pop; zsh -c 'git restore .'`).
- 가드가 읽을 수 없는 매개변수(환경 변수 등)로 시작해 Studio 이름으로 끝나는 피연산자(`rm -rf $Y/studio`).
- 명령이 정의한 `zsh_directory_name` 함수나 `zsh_directory_name_functions`: zsh는 `~[name]` 단어마다 이를 실행하며,
  가드는 그 동작을 따라가지 않고(`src`에서 `zsh_directory_name(){ cd ..; reply=(.); }; : ~[x]; rm -rf studio`),
  대입의 `=` 뒤에서 주는 폴더도 따라가지 않습니다(`zsh_directory_name(){ reply=(..); }; X=~[x]; rm -rf $X/studio`).

### Studio 레포 밖에서 쓴 형식

- 가드가 읽을 수 없는 단어로 한 폴더 이동과, 그런 폴더 아래에 쓴 파일 중 경로가 Studio가 지키는 것을 하나도
  가리키지 않는 것.
- 리터럴이 아니고 리터럴 부분에 Studio 경로가 없는 셸 문자열.
- 레포를 가리키는 인터프리터 코드: `python3 -c`, `node -e`, `perl -e`, `osascript`, awk, `sh -c "$(printf …)"`,
  리터럴이 아닌 값으로 `functions[…]`에 넣은 함수 본문.
- 거기서 실행한 `sed`의 경우: 스크립트 안의 단순 경로가 아닌 파일 이름, `e`와 셸을 실행하는 명령, 동적이거나
  펼쳐지지 않은 변수.
- 기본값이나 치환에만 적힌 폴더(`cd ${U:-<레포>}`, `env -C ${U:-<레포>}`, `cd`나 `~` 앞의
  `HOME=${HOME/x/<레포>}` · `HOME=${:-<레포>}`).
- xargs와 find 템플릿(`xargs sh -c '…' < /dev/null`, `find … -exec sh -c '…' \;`).
- `eval`, `emulate … -c`, 입력의 `source` 뒤에 파이프나 here-string으로 입력을 받는 셸
  (`eval true; echo 'rm -rf ~/proj/studio' | sh`).
- 다른 프로그램이나 코프로세스를 거친 입력을 읽는 셸(`{ cat | sh } <<< 'rm -rf <레포>/studio'`,
  `coproc sh; print -p …`).
- 레포를 가리키는 문자열을 zsh가 나중에 실행하는 경우: trap 동작(`trap 'rm -rf <레포>/studio' EXIT`),
  `PROMPT_SUBST`가 켜진 프롬프트 문자열(`print -P '$(…)'`, `set -x`와 함께 쓴 `PS4='$(…)'`).
- `hash -d`를 실행할 수 있는 사용자 함수 뒤의 `~이름`(`f <레포>; rm -rf ~w/studio`).
- 레포 폴더 이름 자체에 쓴 글롭 그룹(`rm -rf <rep(o)>/studio`).
- 함수나 source 파일이 돌아갈 때 실행되는 트랩이 셸을 시작 폴더 밖의 폴더로 옮기는 경우
  (다른 폴더에서 실행한 `f(){ trap 'cd ~/proj' EXIT; }; f; rm -rf studio`).
- 가드가 파싱할 수 없는 텍스트는 레포를 리터럴로 가리킬 때만 거부합니다. 다른 방법으로 레포에 닿는 텍스트는
  거부하지 않습니다(파서가 거부하는 형식과 함께 쓴 `HOME=<parent>; rm -rf ~/<name>/studio`).
- 이름에 공백이나 `;&|()<>=:,` 중 하나가 있는 레포 폴더(명령이 가드의 한도를 넘을 때).

### 그 밖의 경우

- 다른 방법으로 만든 s2v main.js의 복사본을 새 이름으로 실행하는 경우: 파이프(`cat <dist>/main.js | tee x`), 입력에서
  이름을 읽는 `cpio`(`find <s2v> | cpio -pd x`), `dd`, 가드가 모델링하지 않는 프로그램을 거친 `install`, 파일을 쓰는
  편집기나 스크립트. 뒤에는 영상 커밋과 그 기록, 사람의 게이트가 남습니다: 그렇게 만든 클립에는 선택과 묶인 기록이
  없습니다.
- `chmod 000 studio`.
- 시작 경로 앞의 find 옵션(`find -L studio -delete`, `find -f studio -delete`).
- 보호 파일 위에 쓰는 아카이브나 압축 해제 파일(`tar -cf <state.json> …`, `gunzip -f <state.json>.gz`).
- 대소문자를 바꿔 쓴 Studio 스크립트 이름(대소문자를 구분하지 않는 볼륨의 `STATE.py approve`).
- 대소문자를 구분하는 볼륨에서 `unsetopt caseglob` 또는 와일드카드 앞부분의 `(#i)` 뒤에 오는 리터럴 부분: 가드는
  볼륨처럼 이름을 비교합니다(`unsetopt caseglob; rm -rf s*/LOCAL`).
- 존재하는 폴더로의 `cd`는 성공한다고 봅니다. `||` 뒤의 명령은 실패할 수 있을 때만 판정합니다
  (`cd src 2>/dev/null || cd studio; rm -rf local`).
- X가 없을 때의 `cd X || exit`(`return`, `logout`도)는 셸이 계속되는 것으로 판정하므로, zsh는 `exit`에서 끝나는데도
  뒤의 `git commit -m x`를 폴더를 알 수 없는 커밋으로 거부할 수 있습니다(`src`가 없는 폴더에서
  `cd src || exit 1; …; git commit -m x`, 사이의 줄이 `pushd`와 `popd`로 셸을 옮길 때).
- EXIT가 아닌 `trap`의 동작이 변수를 담은 문자열이면 그 뒤에서 그 변수의 따옴표 없는 값을 거부합니다
  (`trap "rm -rf $TMPD" INT; echo hi > $TMPD/x`). 따옴표로 감싸세요(`"$TMPD/x"`).
- 실행되지 않았을 수 있는 `pushd` 뒤의 `popd`는 남는 폴더와 따로 스택마다 판정하므로,
  `[[ -e x ]] && pushd studio; popd; rm -rf local`은 zsh가 아무것도 지우지 않는데도 거부합니다.
- 나열한 항목이 500개를 넘는 `**` 와일드카드는 나열 없이 판단합니다. 큰 트리에서는 보호 대상과 맞지 않는 쓰기나
  삭제도 거부할 수 있습니다(`touch **/*.ts`).
- 외부 감사자(`std-auditor`)의 읽기 프로그램 목록에는 옵션이나 두 번째 피연산자로 파일을 쓸 수 있는 프로그램이
  있습니다(`less -o`, `less -O`, `LESS=…`, `tree -o`, 파일 두 개를 준 `xxd`). 값으로 만든 옵션 약어(`sort -$v`)도
  같습니다.
- `eval` 뒤에는 아무것도 바꾸지 않는 리터럴 문자열이라도 git을 거부합니다(`eval "echo hello"; git status`).
- 가드가 알 수 없는 폴더에서는 `-n`과 `list`를 포함해 모든 `git clean`과 `git worktree` 형식을 변경을 버리는 것으로
  칩니다(`take build && cd .. && git clean -n`는 거부).
- 명령이 정의한 함수가 `"$@"`를 프로그램에 넘기면 호출 인자가 리터럴이어도
  거부합니다(`mygit(){ git "$@"; }; mygit status`). 명령을 직접 쓰세요.
- 커밋되지 않은 Studio 변경은 호출이 실행되기 전에 읽습니다: 같은 호출에서 앞선 `git stash pop`이나 `git stash apply`가
  Studio 변경을 되돌려 놓아도 뒤의 `git checkout .`나 `git reset --hard`는 이를 보지
  못합니다(`git reset --hard; git stash pop; git reset --hard`).
- 실행되지 않았을 수 있는 폴더 이동이 길게 이어지고 그 사이에 `cd ~-`나 `cd $OLDPWD`가 있으면 경로 인자가 너무 많다고
  거부될 수 있습니다(G-LIMIT): 각 단어를 셸이 있을 수 있는 모든 폴더에서 판정하기 때문입니다.
- 폴더로 `cd`한 뒤 `cd -`하는 사이에 실패할 수 있는 명령이 있으면 `**` 삭제는 리터럴 부분으로
  판정합니다(`cd src && pytest && cd - && rm -rf **/__pycache__`는 거부).
- 가드가 읽을 수 없는 값이 든 경로는 그 값을 비운 경우로도, 보호 폴더 안이면 그 안의 아무 이름으로도 판정하므로(0.1.5)
  다음은 거부됩니다: `mkdir -p x; rm -rf studio/local/$_`(가드는 `$_`를 따라가지 않음), `rm -rf ~/$X`(`$X`가 비면 홈
  폴더), 폴더를 바꿀 수 있는 셸 함수(`nvm use 20`) 뒤의 `rm -rf studio/videos/v/out/$F`나 `…/work/"${X:?}"`(같은
  경로를 리터럴로 써도 거부).
