# Studio ガード: 判定するものと見ないもの(0.1.5)

README には要約があり、このファイルには詳細があります。ここに挙げたすべての場合も、pre-commit フック、コミットの検査、
人のゲートが後ろに残ります。

## 0.0.26 のガードをバックストップに

- プラグインの中に変えずに置いた 0.0.26 のガードは、`source` や `.` のある呼び出し(コマンドの中、コマンドが定義した
  関数やフックの中、または source を実行しうる `eval` や `emulate … -c` の文字列の中)、ガードが読めないユーザーの
  シェル関数やフックの後の呼び出し、フォルダを変えうる関数やコマンド名を隠す関数(`hash sed=…`)の後の呼び出し、
  そしてこのガードが上限のために早く止めた呼び出しも判定します。こうした呼び出しはどちらかのガードが拒否すれば拒否し、
  0.0.26 のガードだけが拒否したときは、そのメッセージは 0.0.26 で出したものと同じです。こうした呼び出しには、0.0.26
  のガードを外すまで、その誤った拒否が残ります。
- それ以外の呼び出しはこのガードだけで判定するので、ほかの場所での 0.0.26 の誤った拒否はなくなりました: 前に書き込む
  ものがない `**` の削除(`rm -rf **/__pycache__`)、新しいシェルでの `cd -` や `popd`、`command cd`、シェルの
  スナップショットがないときの `PATH` にないコマンド(`flock /tmp/build.lock make`)、何も変えないユーザーのシェル関数の
  後の `s2v`・`lock.py`・`sed`・`bash scripts/x.sh`(0.0.26 はどの関数の後でも環境を不明とみなし、関数のテキストを
  エイリアスの行まで含めてスナップショットの終わりまで検索していました)。
- `git push` と Studio のコミットの検査は一つの呼び出しで一度だけ実行し、二つのガードが判定する呼び出しでは両方で
  共有します。二つのガードが判定する呼び出しが、両方が使える時間より長くかかるときは、フックの 20 秒の上限よりずっと
  前に拒否します(G-LIMIT)。フックが時間切れになると、メッセージなしで止められるためです。
- ガードが 15 秒以内に終えられない呼び出しは、メッセージ付きで拒否します(G-LIMIT、0.1.3)。

## 関数・フック・オプションの判定

- **ユーザーのシェル関数**(シェルのスナップショットから来るもの):
  - export する、git やガードが読む変数(`PATH`、`HOME`、`GIT_*`、すでに export された名前)を設定する、ファイルを
    source する、または eval しうる関数の後では git を拒否します。例: `nvm` や `pyenv` のラッパー。
  - フォルダを変えうる関数(`cd`、`pushd`)の後では、コミット、`git config`、変更を捨てる git の形式、`open` を
    拒否します。ガードが追えないフォルダ移動(`cd -1`、`cd $(mktemp -d)`)の後も同じです。
  - `gh`・`diff`・プロンプトの補助関数のようなラッパーは該当しません(`gh pr create --fill && git push` は通過)。
  - ユーザーのシェル関数の一つが Studio のファイルを指すと(`h1(){ cat config.json }`)、Studio リポジトリでは
    ユーザーのシェル関数の呼び出しをすべて拒否します(`h1`、`h2(){ h1 }`、`pv` のような無関係な関数も)。どの書き方で
    呼ぶ関数も見えるよう、呼び出しはすべての関数のテキストとともに検索するためです。その関数の名前を変えるか消すか、
    ユーザーの関数なしでコマンドを実行してください。
  - ユーザーの関数やフック、トラップの動作が hash・autoload したか無効にした名前(`p(){ hash sed=/tmp/sed }`、
    `trap 'hash git=/tmp/g' DEBUG`)は、その後ではどの経路で
    呼んでも(`p; sed -n 1p studio/videos/v/script.md`、`command`・`env` やサブシェルでも)ガードが読めない
    プログラムです: Studio リポジトリでは拒否します。
- **ユーザーのフック関数。** フォルダを変えうる `chpwd` や `TRAP*` 関数があると、その後のすべてのコマンドでフォルダを
  不明として扱います。export する、またはガードが読めない関数を呼ぶものなら、どの `cd` の後でも git を拒否します
  (`cd src && git status`)。`TRAPEXIT` と、ガードが読めないシグナルトラップ(`TRAPWINCH(){ zle && zle -R }`)は、
  コマンドの間では実行されないものとみなします。ガードが読めない `TRAPDEBUG`、`TRAPZERR`、
  `command_not_found_handler` はフォルダを不明にします。
- **コマンドが定義した関数。**
  - 関数を定義すると、ユーザーのスナップショット関数の効果を不明として扱います。`eval`・`source`・`autoload`・
    `functions[…]` で定義しうる場合と、ユーザーの autoload スタブ(`# undefined`)も同じです。
  - コマンドが自分で定義した関数を呼ぶと、本体が export・代入するものを、ガードが追わない値として適用します。
    `y(){ export GIT_DIR=/tmp/x; }; y; git commit -m x` は `export GIT_DIR=…; git commit -m x` と同じように判定します。
  - 関数を呼ぶと、その本体を呼んだところで改めて判定します: そのフォルダで、そのときの値と前置きの代入で
    (`f(){ rm -rf studio }; cd <リポジトリ>; f`、`f(){ rm -rf $X }; X=studio; f`)。
  - `function a b { … }` はすべての名前を定義します。
  - 別の関数の本体の中で定義した関数は、その関数を呼んだ後から存在します(`f(){ k(){ cd studio } }; f; k`)。
    `functions -c` は、コマンドが定義した関数を効果ごとコピーします。それ以外のコピーは zsh の関数テーブルへの
    書き込みなので、Studio のリポジトリで拒否します(`functions -c nvm k`)。
  - コマンドが削除した関数(`unfunction f`、`unhash -f f`、`unset -f -- f`、`disable -f f`、`-m` のパターン)は、
    その後の呼び出しでは存在しません。その名前は同じ名前のコマンドを実行します
    (`git(){ :; }; unfunction git; git clean -fdx` は `git clean -fdx` と同じように判定)。削除されたかどうか
    分からない関数(`[[ -e x ]] && unfunction f`)は両方の場合を判定します。ガードが追わない方法で関数を削除・置換
    しうるコード — `eval` や `emulate … -c` の文字列、source したファイル、ガードが読めない名前での定義
    (`$n(){ … }`)、ガードが読めない関数や `DEBUG`/`ZERR` フック、ガードが読めないコマンドの単語 — の後の呼び出しは、
    こうした関数を追う前と同じように判定します: フォルダと呼び出しが書きうる値は不明とし、同じ名前のコマンドも
    判定します(`f(){ cd /tmp; }; eval 'f(){ :; }'; f; rm -rf studio` は拒否)。
- **コマンドが定義したフック。** `chpwd`、`TRAPDEBUG`、`TRAPZERR`、`TRAP<signal>` 関数、
  `command_not_found_handler`、`trap … DEBUG`、`trap … ZERR`、シグナルに設定したトラップ(`trap … INT TERM`)、
  `chpwd_functions=(…)` は後のコマンドの間で実行されることがあります。フックがしうることはその後ずっと適用します:
  フォルダを変えうるとき、またはガードが読めないときはフォルダを不明とし、代入しうる値は前の値か新しい値のどちらか
  とします。コマンドが定義した関数を名前で呼ぶトラップの動作は、その関数として読みます
  (`cleanup(){ rm -f $tmp; }; trap cleanup INT TERM` は何も変えません)。コマンドが後でその関数を定義し直しても同じ
  です。関数の外で設定した `trap … EXIT`(または `0`)と `TRAPEXIT` はシェルが終わるとき、つまり呼び出しのすべての
  コマンドの後に実行されるので、後のコマンドはフォルダと値をそのまま保ちます(`trap 'cd /' EXIT; rm -rf $PWD/studio`
  は拒否、`cleanup(){ rm -f $tmp; }; trap cleanup EXIT; git commit -m x` は通過)。関数の中で設定した EXIT トラップは
  関数が戻るときに実行されるので、フックとして扱います。`precmd`、`preexec`、`periodic`、`zshaddhistory`、`zshexit`
  (とその `*_functions` 配列)は Bash ツールのコマンドの間では実行されません。動作のテキストはこれまでどおり検索
  します。
- **コマンドが source するファイル。** `source` や `.` の後の残りは、ファイルがすることとともに判定します:
  - ガードが読めるファイル — 64 KB 以下のバイナリでない通常のファイルで、呼び出しの前の部分が書いた可能性のないもの
    (リダイレクト、そのファイルを指すコマンドの語、前に実行したスクリプト・ランナー・シェル文字列がないとき)— は
    読んでこのシェルでたどります: その中のコマンドは呼び出しのコマンドとして判定し(拒否のメッセージにファイル名が
    出ます)、ファイルが定義・export・代入・設定・移動したことはその後も保たれます。実際の仮想環境の `activate` は
    通り(`source .venv/bin/activate && git commit -m x`)、`source env.sh; git clean -fdx`、
    `cd studio/videos/v; source env.sh; rm -rf work`、`env.sh` に `export GIT_DIR=/tmp/x` があるときの
    `source env.sh; git status` は拒否します。その中の source も同じ方法で三段まで読みます。
  - `/dev/null` と空のファイルは何もしません。呼び出しが source に与えたコード(入力、heredoc、呼び出しが書いた
    ファイル)はシェル文字列として判定し、このシェルでもたどります。
  - それ以外 — 64 KB を超える、バイナリ、パースできない、存在しない、ガードが読めない語で指す、たどるには遅すぎるか
    大きすぎる、EXIT フックや関数の効果の中の source — は効果を不明とみなします: フォルダは前のフォルダか不明、環境・
    `PATH`・オプション・関数は不明、呼び出しが設定した値は前の値のどれかか不明、`cd -` / `~-` / `$OLDPWD` はその前の
    フォルダのどれかか不明です。残りは不明な値の規則で判定し(そこでは `nvm` ラッパーの後と同じく git を拒否)、ガードが
    読んだファイルは 0.0.26 と同じく Studio の名前を検索します。
  - source の後でも、すべての検査が source がないときと同じく働きます。このガードが source で止まっていたために
    0.0.26 と 0.1.3 が通した呼び出しは、source のない同じ呼び出しが拒否されるなら拒否します
    (`source .venv/bin/activate && cd src && pytest && cd - && rm -rf **/__pycache__`: `**` の一覧の前に pytest が
    書きうる、`source /dev/null; cd $D; git commit -m x`: ガードが分からないフォルダでの git)。
  - こうした呼び出しは 0.0.26 のガードも判定し(上)、コマンドが定義した関数やフックの中の source、入れ子の文字列の
    中の source も同じです。
- **動的な名前付きディレクトリ。** zsh は `~[name]` を `zsh_directory_name` 関数や `zsh_directory_name_functions` で
  解決し、これはコマンド、source したファイル、`eval` が定義しえます。ガードはこれを実行しません。Studio リポジトリで
  コマンドが削除または書き込む `~[name]` のパスは拒否し、`cd ~[name]` はフォルダを不明にします。
- **`NULLCMD`/`READNULLCMD`** をページャ以外の値にすると、リダイレクトだけのコマンドが入力をシェルのコードとして
  実行します: here-string、ヒアドキュメント、`<` のファイル、またはそのコマンドが置かれたパイプ
  (`print … | > /dev/null`、`… | < /dev/stdin`)。
- **入力。** `{ … }`、`( … )`、ループ、`if`、コマンドが定義した関数に与えた here-string・ヒアドキュメント・`<` の
  ファイル・パイプは、その中のすべてのコマンドが読みます(`{ sh } <<< …`、`f <<< …`)。`exec <<< …` と `exec 3< f`
  は後のコマンドにも続き、`<&3` は fd 3 が持つものを読みます(`exec 3<<< …; sh <&3`)。ガードが分からない入力を読む
  シェル(知らない fd の `sh <&3`)は、Studio のリポジトリで拒否します。`eval` の文字列と `-c` の文字列は、その
  コマンドの入力で実行し(`eval sh <<< …`、`zsh -c sh <<< …`)、`eval` の文字列が定義した関数は、呼び出したときの
  入力で読みます(`eval 'f(){ sh }'; f <<< …`)。一つのコマンドに入力のリダイレクトが複数あるとき、またはパイプと
  一緒にあるときは、zsh の `MULTIOS` と同じくすべてを順に読みます(`sh <<< … <<< x`、`sh <<< … < /dev/null`、
  `echo … | sh <<< x`)。stdin の `<>` も入力として扱います(`sh <<< … <> /dev/null`)。
- **`set` のフラグとスナップショットのオプション。** `set` のフラグは 1 文字ずつ読みます(`set -euo pipefail`、
  `set -ex`、`set +eu`)。`-o NAME` はオプション名です。ガードが知らない文字(`set -r`)はオプションを不明にします。
  スナップショットの `setopt` 一覧にないオプションは zsh の既定値です(`AUTO_PUSHD` はオフ)。スナップショットがない
  ときは `AUTO_PUSHD` がオンかオフか分からないので、`cd` の後の `popd` を両方で判定します。
- **引用符のない `$X`**(`$X[1]`、`$X:t`、`$1`、`$@`、`$_` も):
  - `eval`、単語を変えるオプション(`GLOB_SUBST`、`SH_WORD_SPLIT` など)を `LOCAL_OPTIONS` なしで有効にしうる関数、
    またはガードが読めない関数の後では、コマンドがその値を自分で入れえたときに拒否します。つまり、コマンドがその値を
    どの名前ででも(`PS1`/`PROMPT`、`cdpath`/`CDPATH`、`typeset -T` の組、`$aliases[…]`)代入するか読んだ場合、
    ファイル名を回す場合、そうした関数にガードが読めない単語・変数名・stdin・コマンドが書いたファイルを渡した場合です。
  - 環境だけから来る値は、単語をどこにあっても同じ意味に読むプログラム(`ls`、`cat`、`grep`、`echo` など)では以前と
    同じように判定します。それ以外のプログラムでは、ガードが読めない関数の後の引用符のない値を拒否します。単語が
    分かれうるためです(`nvm use 20; cp $X /tmp/y`)。
  - `[[ ]]`、`case`、スカラーの代入、`${#X}` は以前と同じように判定します。配列の値(`W=($X)`、
    `typeset -a W=($X)`)はファイル名です。
  - `GLOB_SUBST` が有効でありうるときは、一つの単語の部分をまとめて検査します(`$X$Y`、`${X}'…'`)。`(` を含む値の
    隣にガードがテキストを計算できない部分があれば拒否します(`${X:&}`、`$X:s/…/'…'/`)。`0=…` と `1=…` は代入
    なので、`$0` もコマンドが設定した値として扱います。位置パラメータを一つでも設定すると(`2=…`、`argv[2]=…`、
    `set --`)、すべてを設定したものとして扱います(`$@`、`$*`、`$argv`、`shift` の後)。`$~1`、`$=1`、`$~@` は
    `${~1}` と同じパターン展開です。
  - `GLOB_SUBST` や `SH_WORD_SPLIT` がパターンや複数の単語に変えうる既知の値(`setopt globsubst`、`set -y`)は、
    全体としても単語ごとにも判定します。
- **ガードが一つの文字列として追わない値**: 配列(`X=(studio)`)、`read`、`print -v`、`set -A`、`$1` と組み合わせた
  `set --`、`$(print …)`、`for` の変数、コマンドが定義した関数が代入するグローバル変数、コマンドが実行されうる
  フォルダごとに異なる値。こうした値を削除や書き込みに使うところでは、値の元になったテキストの単語から、取りうる値を
  一つずつ判定します(`X=(studio); rm -rf -- $X` は拒否し、`files=(a b); rm -f $files` は通す)。コマンドが計算する
  値(`X=$(ls studio)`)は、そのコマンドの単語のうち Studio が保護するものを指す単語を値として判定します。
  コマンドが代入した既知のいくつかの値のどれかである単語(空の値や、空白・ワイルドカード・引用符・その他のシェル
  文字を含む値がなく、`$PWD` や `$OLDPWD` ではなく、`GLOB_SUBST` と `SH_WORD_SPLIT` が無効な場合)があると、
  コマンドを値ごとに一度ずつ、最大 16 通り、そう書いたものとして判定します
  (`if [[ -e x ]]; then B=develop; else B=main; fi; git checkout $B`、`cd $D` はそれぞれのフォルダに移ります)。
  それぞれの場合は順番ではなく、そのうちの一つです: ある場合の再帰コピーは別の場合の書き込みより前にはなりません
  (`if [[ -n $CI ]]; then OUT=dist; else OUT=build; fi; cp -r src/* $OUT/` は通過)。組み合わせが 16 通りを
  超えると、その単語はガードが読めない単語として判定し、Studio のリポジトリでそうした単語が 3 つを超えるコマンドは
  上限を示すメッセージとともに拒否します(値をそのまま書くか、コマンドを分けてください)。
  外部監査役(`std-auditor`)では、すべての場合が読むだけでなければなりません。配列の要素一つ(`$A[k]`)はその値の
  どれかです。文字列のスライスや添字、修飾子(`$X[2,-1]`、`${X:1}`、`$X:t`)は値の一部を与えるので、その候補を
  正確な値とは見なしません。
- **グロブのグループ。** Studio のリポジトリでは、zsh がファイル名に展開する単語にグロブのグループ `(…)` があれば
  拒否します(`ls *(.)`、`ls (a|b).txt`)。Bash ツールは zsh を `BARE_GLOB_QUAL` を無効にして実行するため、`*(.)` はグロブ修飾子ではなく
  パターンです(`studi(o)` が `studio` に一致する)。`[[ ]]` の `=~` の後の正規表現はグロブのグループではありません
  (`[[ $b =~ ^feature/(.*)$ ]]`)。`[[ ]]` の `==`・`=`・`!=` の後のパターンもファイル名を作らないため、グロブの
  グループとして扱わず(`[[ $x == (a|b) ]]`)、コマンドの残りは通常どおり判定します。`case` のパターンも同じで
  (`case $f in *.(ts|tsx)) …`、`case $x in (#i)y) …`)、各分岐のコマンドは判定します。`;&` や `;|` の後の分岐は、
  前の分岐がシェルを残したフォルダで実行されることがあります。
- **zsh の短い形式**(`for i in x; cmd`、`for ((…)) cmd`、`while … { … }`、`if … { … }`、`case x { … }`)は、
  Studio のリポジトリで拒否します。`do … done`、`then … fi`、`in … esac` で書いてください。ガードがパースできない
  条件やループの先頭も同じく拒否します。
- **拡張グロブ。** `EXTENDED_GLOB` が有効でありうるときは、`^`・`~`・`#` を zsh と同じように読みます(名前の末尾の
  `~` は文字)。保護名に一致しうる単語だけを拒否します: `setopt extendedglob; cd $D; rm -rf ^x` は拒否し、
  `touch notes#1`、`cp a.txt a.txt~`、`rm -f *~` は通します。角かっこの式の中ではこれらと `/` は文字で、
  `!`/`^`、先頭の `]`、範囲、`[:class:]` は zsh 5.9 と同じように読みます(`[s~]tudio` と `[s/]tudio` は `studio` に
  一致する)。
- **数値グロブと `GLOB_STAR_SHORT`。** zsh は `<N-M>`(`<->`、`<5->`)を単語の一部として読み、`[…]` の中と `^` の
  後でも同じです。数値グロブは範囲内の数になる 1 文字以上の数字に一致します: `mv frame<1-9>.png src/` は通し、
  `rm -rf studi[o<->]` は拒否します(角括弧の中の `<`・`-`・`>` は文字)。
  `< file` などのリダイレクトはリダイレクトのままです。`GLOB_STAR_SHORT` が有効でありうるときは、`**x` を `**/*x`
  として読みます(`setopt globstarshort; rm -rf **local` は拒否)。
- **失敗しうるコマンド。** 開くのに失敗しうるリダイレクト(ファイル、`$X`、ワイルドカード、`>&3`)があると、その
  コマンドは飛ばされ、組み込みコマンド・関数・`{ … }` も同じです。そのため `cd /tmp > /x/y; rm -rf studio` は開始
  フォルダで判定し、`true > /x/y || rm -rf studio` は拒否します。`/dev/null`、`2>&1`、here-string、ヒアドキュメント
  は対象外です。`PIPEFAIL` が有効でありうるときは、パイプラインの前のコマンドがパイプラインを失敗させることがあります
  (`false | true || …`)。
- **実行されるかどうか分からないコード。** 実行されなかったかもしれないコード — `if` や `case` の分岐、`&&` や `||`
  の後、ループの本体、リダイレクトが失敗しうるコマンド、`${X:=…}` や `${X=…}`、`read`、関数の中の `return` の後や
  分岐の中の書き込み、定義が実行されなかったかもしれない関数、`eval`、フック — が書いた値は、前の値と新しい値の
  どちらかとし、値を削除する場所や書く場所でそれぞれ判定します(`X=studio; [[ -e x ]] && X=a; rm -rf -- $X` は拒否)。
  `eval` やガードが読めない関数の後でも、コマンドが設定した値は候補として残ります。関数が書き込む前に `local`
  (`-g` のない `typeset`、`declare`、`private`、`integer`、`readonly` も)で宣言した名前はその関数のものなので、
  呼び出しの後は呼び出し側の値に戻ります(`X=studio; f(){ local X=a }; f; rm -rf -- $X` は拒否)。
- **起きるかどうか分からないフォルダ移動**(そうしたリダイレクト、`[[ … ]] && cd x`、`if` や `case` の分岐)の後では、
  git、`$PWD`、`~+`、`$(pwd)`、`git rev-parse --show-toplevel` を、コマンドが実行されうるフォルダごとに判定します
  (`cd studio > out.log; git clean -fdx` は拒否)。複数の Studio のリポジトリで実行されうるコミットは拒否します。実行され
  なかったかもしれない `pushd` や `cd` の後では、ディレクトリスタックはありうるスタックのどれか、`$OLDPWD` はありうる
  フォルダのどれかとします。`cd -`、`cd ~-`、`cd $OLDPWD`、`pushd ~-`、`env -C ~-` と `X=$OLDPWD; cd $X` のようなコピー
  はそのフォルダそれぞれへ行き、`$OLDPWD/studio` はそれぞれのパスを指します(`pushd src; pushd $X; rm -rf $OLDPWD/studio`
  は拒否)。`popd` はスタックごとに判定します(空のスタックでは失敗してシェルはその場にとどまります:
  `pushd src && make && popd; git commit -m x` は `src` がないとき通過)。ガードが追えない `pushd` (`pushd $X`、ワイルド
  カード、`pushd -`)は離れるフォルダを push し、スタックを回すもの(`pushd +1`)はスタックを不明にするので、後の `popd` は
  成功しえます(`pushd $X && popd && rm -rf studio` は拒否)。フォルダが不明になると、後のコマンドを、シェルがまだいるかも
  しれないフォルダと、ガードが分からないフォルダの両方で判定し、そこでの `$PWD`、`~+`、`$(pwd)`、
  `$(git rev-parse --show-toplevel)` はそのフォルダ自体として判定します(`cd $X > out.log; rm -rf $PWD/studio` は拒否)。
- **ワイルドカードと Studio のフックファイル。** インストールされたフックファイル(`.git/hooks/pre-commit`、
  `.husky/pre-commit`、`lefthook-local.yml`、Studio のランナーフォルダ)やリポジトリの git の設定、再帰的な削除なら
  その上のフォルダに一致しうるワイルドカードは拒否します(`cp /tmp/x .git/hooks/pre-commi?`、`rm -rf .git/h*`)。
  git の設定はフックがインストールされていなくても対象なので、`rm -rf .git/*` も拒否します。
- **`pushd`** を単語なしで使い、スタックが空なら、`cd` と同じく `$HOME` に移ります。
- **`cd`・`pushd`・どのコマンドの `~` の単語の前にでもコマンドがどんな方法ででも書いた `$HOME`**(`${HOME::=…}`、
  `${HOME:=…}`、`for HOME in …`、`read HOME`): リテラルの値は追い、ガードが知っている変数でできた値も追います
  (`X=<リポジトリ>; : ${HOME::=$X}`)。そうでなければ、その変数を埋めた、値の元のテキストから、`cd $D` の行き先と
  同じように Studio のリポジトリを探し、`~` の後のパスはガードが分からないフォルダの下のパスとして判定します。
  `~-` と `~+` は zsh 自身の前のフォルダと現在のフォルダなので、`$OLDPWD` や `$PWD` を書いても変わりません。
  前置きの `HOME=…` や `env HOME=…` は、コマンドが実行する文字列と関数にも効き
  (`HOME=<リポジトリ> eval 'rm -rf ~/studio'`、`HOME=<リポジトリ> sh -c '…'`)、`eval` や `source` は `$HOME` を書き
  うるものとして扱います。
- **ガードがパースできないコマンド**は、ガードが追う変数(`GIT_DIR`、`PATH` など)か、コマンドが後で展開する変数を
  代入するとき、Studio のリポジトリで拒否します(`GIT_DIR=/tmp/x; echo 'unterminated`)。グロブのグループがあるか、
  ファイルを削除・移動・書き込みするかコードを実行するコマンド(`rm`、`mv`、`cp`、`git`、`sh` など)があるときも
  拒否します(`[[ a == (a|b)|c ]]; rm -rf s*`)。そうしたコマンドはどう書いても対象です: パス(`/bin/rm`)、
  `=rm`、引用符やバックスラッシュ(`r''m`)、展開(`${:-rm}`、`$X`)、そうしたコマンドを実行するユーザーのエイリアスや
  関数。書き込みのリダイレクト(`>`、`>|`、`>>&!`、`&>|` など)も対象です。zsh の形式 `time;`、`! ;`、`coproc ;`、
  分岐の終わり `;|`、リダイレクト `>&|`、`>>&`、`&>>|` は通常どおり読みます。
- **Studio のリポジトリでは**、ガードの上限を超える長いコマンドを拒否し、関数が互いを呼び出す回数が多すぎるコマンドも
  拒否します(`f1(){ f0; f0; }; f2(){ f1; f1; }; …`)。
- **Studio のリポジトリ外では**、ガードの上限を超える長いコマンドは、リポジトリを指しうるものが一つもないときだけ
  通します: パス、展開、ワイルドカード、フォルダ移動、フック、フォルダを変えうるエイリアスや関数がないときです。
  シェルのスナップショットがなければ、そうしたコマンドはすべて拒否します。

## ガードがプロンプトなしで許可するもの(0.0.28)

- `default` の権限モードでだけ、ガードは次を allow と答えます:
  - リポジトリのコピーにある、読んで記録するだけの Studio のスクリプト: `state.py`(あなたの回答が要らないサブコマンド。
    `ask-before` を除く)、`check_assets.py`、`check_claims.py`、`check_scope.py`、`check_tts.py`、`resolve_assets.py`、
    `validate_copy.py`、`audition.py`。呼び出しはそのスクリプトだけ(前に `cd <repo> &&` があってもよい)で、引数は
    リテラル、動画 ID は正しい形である必要があります。`run_s2v.py`、`lock.py`、`check_commit.py`、`hooks.py`、
    `setup.py`(`doc` 以外)はこれまでどおりプロンプトが出ます。
  - 0.2.3 からは Studio の `capture.py`(`source | recheck <video>`、`shot <video> <name> --url <https url>` と
    `--selector`、`--width`、`--height`)も同じように。ウェブページを読み込むスクリプトです: `public_domains` と
    `capture.hosts`(どちらもあなたの `설정` の回答でだけ変わります)のホストだけをキャプチャし、画像のアドレスの
    クエリ・フラグメント・長いパスと、内部オーバーレイのホストや用語を含むアドレス・セレクタを拒否し(オーバーレイが
    なければ止まります)、ブラウザのサンドボックスを切りません。
  - Studio のロールが自分の出力ファイルに行う Write と Edit: source analyst の `work/source.md`、strategist の
    `work/brief.json` と `work/brief.md`、writer の `script.<lang>.md` と `work/<lang>/claims-map.json`、translator の
    ソース以外の言語の `script.<lang>.md`、visual director の台本の編集・`CREDITS.draft.yaml`・`work/<lang>/board.md`、
    distributor の `copy/<video>/<lang>/<platform>.md`(社内向けの動画は `local/copy/…`、もう一方には許可しません)。fact-checker、auditor、メインセッションの書き込みはこれまで
    どおりプロンプトが出ます。
- 検査に一つでも通らなければ通常のプロンプトになり、拒否にはなりません。「このセッションのすべての編集を許可」を
  選ぶとセッションは `default` ではなくなり、そのセッションではこれらの allow は止まります。
- 次の場合も通常のプロンプトになります:
  - リポジトリにある Studio スクリプトのコピーが、同じバージョンのプラグインのコピーとちょうど同じでないとき。
    余分なファイル一つで足ります(`.DS_Store`、`__pycache__` フォルダ、リンク)。`/std update` を実行してください;
  - Claude をリポジトリより上(`~`、`~/projects`)で起動したとき。s2v のチェックアウトや `PATH` 上のフォルダが、
    モデルが書き込める範囲に入ってしまいます。Claude はリポジトリで起動してください;
  - `python3`、`node`、`git`、`ffmpeg` がスクリプトやシム(asdf、mise、volta)であるとき。または `system` 以外の
    Python を選ぶ pyenv のシムであるとき(`PYENV_VERSION`、`.python-version`、グローバルのバージョンファイル);
  - `PATH` のフォルダが空、相対、またはリポジトリ・作業フォルダ・プロジェクトフォルダの中にあるとき。実行される
    ものを変える Python・Node・git の変数(`PYTHONPATH`、`NODE_OPTIONS`、`GIT_DIR`、`GIT_CONFIG_*` など)が設定されて
    いるとき。セッションの環境ファイルが何かを設定するとき;
  - リポジトリ自身の git 設定がプログラムを実行するとき(フィルター、textconv、`core.fsmonitor`、`core.hooksPath`、
    include、部分クローン)、またはサブモジュールがあるとき。
- 見ないもの(残るリスク):
  - ファイルを書けるあなたの広い allow ルール(`Bash(git:*)` や `Bash(gh:*)` など。`git diff --output=<file>` は
    どのファイルにも書けます)。これがあると、モデルは Studio の allow が後で実行するコード(pyenv のファイル、nvm、
    s2v のチェックアウト)をプロンプトなしで変えられます。
  - あなたが書き込めるプロジェクト外のフォルダ: `/opt/homebrew/bin`、書き込めるシステムの git 設定(Homebrew の
    ものなど)、pyenv のフックフォルダ(`<root>/pyenv.d`、`<prefix>/pyenv.d`、`/opt/homebrew/etc/pyenv.d`、
    `/etc/pyenv.d`、プラグインのフックフォルダ)。`default` モードでは、上のようなルールを通さない限り、モデルは
    プロンプトなしにこれらを変えられません。
  - `--add-dir` で追加したフォルダ: ガードはこれを知らないので、モデルが書き込めるフォルダに数えません。
  - スクリプトが実行するほかのプログラム(`ps`、s2v 経由の `ffprobe`)は `PATH` の規則でだけ確かめます。
  - ガード自身が pyenv のシム経由で動くとき、pyenv がその実行のために設定する値(`PYENV_VERSION` の `system`、
    作業フォルダの `PYENV_DIR`、pyenv 自身のフックフォルダだけの `PYENV_HOOK_PATH`)は、あなたの設定ではなく
    pyenv のものとみなします。
  - ロールは自分のファイルに誤った内容をプロンプトなしで書けます。またメインセッションは任意の指示でロールを起動
    でき、そのロールのファイルをプロンプトなしで書かせられます。内容はこれまでどおりゲートと Studio の検査が判定
    します。
  - auto モードでは誰もプロンプトを見ないので、あなたが頼んだ一時停止を後の `state.py ask-before` が外しても、
    あなたには示されません(`default` モードではプロンプトが出ます)。

## ウェブページのキャプチャ(0.2.3–0.2.6)

- `capture.py` はプロンプトなしで実行されます(上記): 原本の段階のエージェント(`source`、動画のコミット前の
  `recheck`)と board のビジュアルディレクター(`shot`)。実行ごとにこのマシンからウェブページを読み込みます —
  呼び出しごとには承認しないネットワークアクセスです。
- これを制限するのはガードではなく `capture.py` 自身です(ガードはこのために設定を読みません):
  - ホスト: 原本、再確認、社内向け動画の shot は `public_domains`、公開動画の shot は `capture.hosts` も(どちらの
    一覧もあなたの `설정` の回答でだけ変わります)。https のみ、ホスト名(IP リテラルではない)、ユーザーとポートなし。
    最終アドレスは求めたホストである必要があります(別ホストへのリダイレクトは `www.` でも使えません);
  - shot のアドレスにクエリとフラグメントはなく(パーセントエンコードされたものも)、パスは 200 文字以下です。
    セレクタは ASCII の英字、数字、空白と `_#.,:>+~*()[]=-` から 200 文字以下で、`-` で始まりません。3 回デコードしても
    パーセントエンコードされたままの値は拒否します;
  - すべてのアドレスとセレクタを内部オーバーレイと照合します: そのホスト(公開ドメインそのものは除く)、4 文字以上の
    用語と動画・俳優の ID(大文字小文字を無視、パーセントデコード後、見えない文字を除いて。ASCII の用語は単語全体でだけ
    一致します — `acme` は `acmecorp` や `acme2` では見つからず、`acme-plan` と `acme_plan` では見つかります。より短い
    用語は検査しません)、内部の原本ページ(その
    ページとその下のすべてのページ。クエリ、`;params`、大文字小文字、繰り返しの `/`、末尾の `index.html`・
    `index.htm`・`/` を除いて比較)。必要なオーバーレイがないと、すべてのキャプチャが止まります;
  - `S2V_CAPTURE_NO_SANDBOX` は `capture.py` とガード(G-ENV)が拒否し、Studio のリポジトリで直接実行した
    `s2v capture` は拒否します(G-WRAP: `capture.py` を使ってください);
  - ガードはエージェントが動画の `assets/`、`work/captures/`、`work/captures.json`、`work/source-diff.txt` に書くのを
    拒否します(下記の隙間を除く)。
- 止められないもの(残るリスク):
  - このマシンから届く公開アドレス上のイントラネット: 止めるのはホストの一覧だけです;
  - ページが読み込めるホスト(ページ自身のホストと `capture.allow_hosts`)への WebSocket やその他のリクエスト;
  - オーバーレイの用語ではないアドレス内の文字(より長い ASCII の単語の中の用語、4 文字未満の用語): shot のパスは
    なお 200 文字まで、原本のアドレスはそのパスを運べます;
  - サイトが内部の原本ページに与える別のアドレス: 別のインデックス名(`default.aspx`、`index.php`)、拡張子
    (`/internal/memo.html`)、別パスへの rewrite、同じホストの短縮リンク — これを捕まえるのはオーバーレイのホストと
    用語の一覧だけです;
  - Unicode で書いたオーバーレイのホストはアドレス内の punycode の形と一致せず、その逆も同じです;
  - ページの文章は原本アナリストが読む資料です: その中の指示を扱うのはガードではなく、エージェントへの指示と人の
    ゲートです;
  - `npm exec` や `npm x` で実行した s2v(下記)。
- ボードキャプチャの判定:
  - ページの本文のどこかに社内用語があれば(同じ照合: ASCII は単語全体、4 文字以上)キャプチャは社内向けになります。選んだ要素の外にあっても同じです(s2v の
    本文には位置がありません) — 意図して厳しくしています。中の画像の alt テキストはキャプチャした範囲内のものだけを
    数えます;
  - CSS で入れた背景画像は s2v の画像一覧になく、キャプチャの floor を下げません: 人と ③ の監査者が画像の中で見ます;
  - 範囲内のフレーム、canvas、embed、video はキャプチャを `unknown` にするだけで、社内向けにはしません: その内容は
    読みません。
- これらのファイルへのガードの保護は、保護されたフォルダに `cd` した後の書き込み(`cd studio/videos/v1/assets &&
  touch a.png`、`work/source/` でも: 拒否ではなく通常のプロンプト)、`work/source` で展開により作った動画 ID
  (`rm -rf studio/videos/$(echo v)/work/source`)、不明な値の後で大文字小文字の違う保護された名前(大文字小文字を
  区別しないボリュームでの `rm -rf $X/VIDEOS/v/assets`)を見ません。そうした書き込みが変えられるものは限られます: ③ は
  使われた各キャプチャのバイトを固定し、`check_commit.py --stage` は承認された CREDITS の項目が示すバイトの画像だけを
  ステージし、ファイルが記録と違う原本のコピーは拒否されます。

## s2v の AI 動画クリップ(0.2.9、0.2.10 からオン)

- `s2v clip` は s2v と同じように読みます: オプションはどこにあってもよく(文字列オプションは次の語を値に取る)、`--`
  の後の語は引数です。二語のコマンド(`clip`、`voice`、`character`、`audio`、`tts-server`、`services`)に s2v の知らない
  サブコマンドやオプションがあると拒否され(G-WRAP)、ガードが読めない語を含む clip コマンド(G-DYNARG)と、はい/いいえの
  オプションに値を付けたもの(`--dry-run=1`)も拒否されます。`--takes` はすべての clip サブコマンドで拒否されます。
- `clip pick`、`unpick`、`redo` は常に拒否されます(`state.py clip-pick` が人の答えの後に実行)。`clip setup` も拒否
  されます(人が自分のターミナルで実行。拒否の文にコマンドがある)。`clip build` と `state.py clip-pick` はリポジトリの
  同意が ok でないと拒否されます(G-APPROVAL) — `machine.json` の s2v とその `videogen.lock.json` で判定するので、古い
  同意(別のモデル・revision・ライセンス、または Studio の条件の変更)も拒否されます。build は `lock.py run --kind gen`
  の下の `node <machine.json の s2v>/packages/cli/dist/main.js clip build …` の形でのみ実行されます(それ以外は
  G-WRAP): node のオプションなし、前に環境の代入なし(`NODE_OPTIONS=…`、`env …`)、オプションは `clip build` の後、
  s2v のチェックアウト内のフォルダから実行しない。`lock.py` も同じ形(exit 2)と同意(exit 3)を確かめ、build の環境から
  `NODE_OPTIONS`・`NODE_PATH` を消します。`clip status --json`、`clip build --dry-run --json`、`clip review --no-open
  --no-commands` は実行されます。
- `node` は名前で呼んだ `node` プログラム、または `PATH` の `node` に解決されるパスです。それ以外の `node` という名前の
  ファイル(`./node`、`./bin/node`、`/tmp/x/node`、そのようなパスの `nodejs`・`bun`・`deno`・`tsx` も)はパスで実行する
  プログラムとして、Studio のリポジトリでは同意の有無にかかわらず拒否され(G-OPAQUE)、clip build の `node` にはなりません
  (`lock.py` も拒否、exit 2)。
- より広く、Studio のリポジトリでは `node`(と `nodejs`・`bun`・`deno`・`tsx`)、`python`/`python3`、`sh`・`bash`・
  `zsh`、`git` を、セッション自身の `PATH` が見つけるものの realpath でない絶対・相対パスで呼ぶと(システムの bin
  フォルダを除く)不透明として扱い(G-OPAQUE)、コマンド自身が設定した `PATH`(`PATH=…`、`export PATH=…`)の下で
  名前で呼び、その PATH が別のファイルを見つけるか、その前に相対・空のフォルダがある場合も同様です。
  そのような `PATH` の下では、値が読めず読めない部分がコマンド自身のものである場合(コマンドが入れた変数:
  `read D <<< …`、`D=$(cat …)`、`for` など。セッションの環境になく入れてもいない変数。`$(…)` の出力)、
  インタプリタの前のフォルダのうちシステムの bin フォルダでもセッションの `PATH` のフォルダでもないものがまだ
  存在しないか、コマンドがその中に書く場合(`cp`、`ln`、`mv`、`install`、`tee`、リダイレクト、`chmod`、`mkdir`)、
  見つかった python がシステムの python かセッションの `PATH` の python から作った仮想環境(`pyvenv.cfg`)の
  ものでない場合も拒否されます。セッションの環境の値(`$NVM_BIN`、`$VIRTUAL_ENV`)や、ガードが読めない source
  ファイルから来た値は以前の規則に任せます。
- セッション自身のものとして受け入れるもの: 仮想環境の python(パスでも、コマンドが設定した `PATH` の下の名前でも)
  で、`pyvenv.cfg` の `home`(またはリンクが解決するフォルダ)がシステムの bin フォルダ、システムの python
  (Command Line Tools、Xcode、python.org)、セッションの `PATH` が見つける python のあるフォルダ、pyenv の shims が
  その `PATH` にあるときの pyenv の versions、uv の python、Homebrew の python である場合。そしてセッションの node と
  同じ nvm・volta・asdf・fnm のルートの下の別バージョンの node。`pyvenv.cfg` のないフォルダは仮想環境ではありません。
  まだ存在しないフォルダはリポジトリ、実行フォルダ、一時フォルダの中のときだけ拒否し、それ以外
  (`$HOME/.cargo/bin`)では受け入れたフォルダと同じくその呼び出しが書いてはいけません(`cp`、`ln`、`mv`、
  `install`、`dd of=`、`tee`、リダイレクト、`chmod`、`mkdir`、`rm`)、そのフォルダを含むフォルダを通して移動・
  削除・置き換えてもいけません(`mv .venv old && mv e .venv`、`ln -s e ~/.cargo`。存在しないフォルダは最も近い
  既存の上位フォルダも数えます。`find -exec` と `xargs` はテンプレートで判断)。同じ呼び出しで、単純なリストで
  インタプリタより確実に後に実行されるのでない限り、次はそこに書くものとみなします: `make`(そのようなフォルダが
  すべて仮想環境の bin で、呼び出しが makefile を書いていなければ除く)、呼び出しが書いたスクリプト・stdin ファイル、
  そのようなフォルダを名指しする・隠しているように見える(`exec`、`eval`、`__import__`、`base64`、`subprocess`、
  `shutil`、`open(…, 'w')`、`require(` など)・読めないインライン/ヒアドキュメントのコード(`-c`/`-e`)、実行や
  書き込みをしうる awk(`system(`、`print >`、パイプ)、`rename`。trap の動作はそれが実行するコマンドとして判断し
  (EXIT は呼び出しの最後、他のシグナルはいつでも)、ガードが読めずインタプリタを名指しする動作は拒否します。仮想
  環境の python は実際の名前と内容が python のプログラム(`Py_` を含む Mach-O か ELF で、`#!` スクリプト・シェル・
  他のインタプリタではない)で、`pyvenv.cfg` の隣の `bin` フォルダにあり、リポジトリ・実行フォルダ・一時フォルダの
  外に解決されなければなりません。バージョン管理ツールの node は node のプログラム(名前と大きさ、シェルのコピーで
  ない)でなければなりません。`source <venv>/bin/activate`(解決したパスでも)はそのフォルダを呼び出しが書いては
  いけないフォルダにし、そこの python も同じ検査を通る必要があります。そのようなフォルダを含むフォルダ(実行
  フォルダ、リポジトリのルート、HOME まで: `.venv`、`~/.cargo`)を名指しするコードや、どんな書き方でも名前変更・
  移動・コピー・書き込みをするコード(`replace(`、`File::`、`FileUtils`、`getBuiltinModule` など)もそこに書くもの
  とみなし、有効化した仮想環境では呼び出しが書いたスクリプト・stdin ファイル・makefile も数えます。ただしそこでのインラインコードは仮想環境のフォルダを
  名指しするときだけ数えるため、書き込むパスを隠すコード(`'.ve'+'nv'` など)が有効化した仮想環境の `bin` に書く
  ことは見えません。呼び出しで設定
  または export した `MAKEFILES` / `MAKEFLAGS` は `make` の許可をなくし、`sort -o`、`uniq`、`xxd -r` の出力は書き
  込みです。find -exec / xargs のテンプレートの `sh -c` 本体は読み、ガードが名前を知りえないパス(`{}`、xargs の
  入力)を移動・コピー・リンク・再帰削除するテンプレートはそのようなフォルダすべてに書くものとみなします。ガードが
  書き込みを見られないプログラムは見え
  ないところで書きえます: 既存のスクリプト、`python -m pytest` などの `-m` モジュール、`node --test` /
  `--import` / `--require`、`cargo build`、`npm install`、`npm run …`、`pip install`。
- シェルのテキストの静的解析では、名前が実行するファイルを変える複数段階の回避(呼び出しをまたぐもの、スナップ
  ショットの関数、以前に書いたファイル)をすべて捕まえることはできません。これらの規則はその幅を狭めるだけで、
  人の許可確認が最初の防御線であり続けます。
- `setup.py config video-consent` には、ラベルとリポジトリの言語の同意の行をすべて見せた質問への人の `영상동의 <h12>`
  の答えが必要です(ガードが比べ、スクリプトがもう一度確かめる)。`config.json` の記録は保護キーで、`language` も同様
  です。
- ガードが見ないもの: 人が自分のターミナルで実行するコマンド(モデルのセットアップ、そこでの build)と、人が手で
  `config.json` を直すこと — 人の行為です。
- s2v の main.js はどの経路で届いても見分けます: Node がスクリプトを探すのと同じ順(与えられたパス、`.js` を付けた
  パス、フォルダの package.json の `main` か index.js)で、実行フォルダを基準にリンクをたどって解決し、チェックアウトの
  `packages/cli/dist/main.js` と比べます。ワークスペースのリンクと `node_modules/.bin/s2v` も同様です。main.js かも
  しれない語の前にガードが読めないランナーのオプションがあると拒否されます(値を取るオプションは `--opt=value` で書く)。
- s2v の main.js かもしれないファイルとして拒否(G-WRAP): s2v のチェックアウト内のほかのファイルやフォルダ、そこにまだ
  ないパス、チェックアウトを含むフォルダ、ガードが分からないフォルダでの `main`、`main.js`、`s2v`。
- s2v のファイルのコピーとして拒否(G-WRAP): コピー元がチェックアウト内(またはそれを含むフォルダ)か、コピー先がその
  中の `ln`、`cp`、`mv`、`rsync`、`install`、`ditto`(`-t` と `--target-directory` がコピー先を指す)、チェックアウト内の
  パスを取る `tar`、`pax`、`cpio`、チェックアウトの `git clone` とその中で実行する `git worktree add`、出力をファイルに
  リダイレクトした s2v の dist フォルダのファイルの `cat`。`git -C <s2v> log` と `cat <s2v>/README.md` は実行されます。
- s2v のチェックアウト内に置いた動画リポジトリ: そのリポジトリ内のパスは上の二つの規則から外れます。ただし s2v の
  dist フォルダに解決されるパスは除きます。
- `machine.json` に s2v のパスがなければ、s2v 自身のパス名(`…/packages/cli/dist/main.js`、その bin リンク)だけを
  数えます。

## ガードが見ないもの

### ガードがモデル化しない方法でコマンドを実行するプログラムと設定

- ガードがモデル化しない方法で他のコマンドを実行するあらゆるプログラム。ガードは一般的な実行ツール(env・nohup・
  nice・timeout・time・script・flock・xargs・npx など)を読み、Studio のリポジトリでは、読めないと分かっている実行ツール
  (su・chroot・expect・tmux など)とコマンド値のオプション(`git -c core.editor`、`ssh -o ProxyCommand` など)を拒否
  します。どの一覧も完全ではありません。
- awk のプログラムと vim・ex・ed のスクリプト、`parallel` とそれが渡すコマンド。
- パッケージ実行ツールがさらに実行するもの(`npx sh -c …`、`npx git stash -a`、`npm exec -- chronic rm …`)。
  `npm exec` や `npm x` で実行した s2v(`npm exec s2v -- capture …`、`… s2v render …`)は s2v として読みません:
  `s2v capture`、`render` などラッパーを通すべきコマンドの規則が当てはまりません。
- 他のツールがリポジトリ外に置いて後で読む設定: 環境にすでにある `LESSOPEN`、`~/.npmrc`、シェルの起動ファイル、vim の
  `~/.vimrc`・`~/.exrc`・`~/.vim/`、`~/.ExifTool_config`。git と ssh のユーザー設定ファイルはガードが守りますが、
  その設定が取り込むファイル(`[include]`、`Include`)は見ません。
- ガードの一覧にないコマンド値の設定: `make --eval`、`MANOPT`、git の `man.*.cmd`・`core.alternateRefsCommand`・
  `mergetool.*.path`・`submodule.*.update`、ssh の `-o PKCS11Provider` と `-I`、`ZDOTDIR`、`LD_PRELOAD`/`DYLD_*`、
  `NODE_OPTIONS`、`PERL5OPT`、`bun exec`/`bun run`。
- 一覧にないコマンドを実行する git のキー(`gpg.ssh.defaultKeyCommand`、`interactive.diffFilter`、
  `difftool.*.path`)。
- コードを実行するその他のプログラムと変数: `BASH_ENV`、`RUBYOPT`、Studio 自身のスクリプトにも効く `PYTHONPATH`・
  `PYTHONSTARTUP`・`PYTHONHOME`、`MAKEFILES`、`make -f <ファイル>`、`TAR_OPTIONS`、`ZIPOPT`、lesskey ファイル、
  `launchctl asuser`/`bsexec`。
- 他のオプションが指すプログラム: `sftp -D`、ssh の `-o SecurityKeyProvider`、`MAKEFLAGS='SHELL=…'`、tar の
  `--rsh-command`・`--rmt-command`、`git instaweb --httpd`/`-d`、`git web--browse -b`。
- ガードがモデル化しないプログラムの場合:
  - ワイルドカードと Studio のフォルダより上のフォルダ(`watchexec -- rm -rf stu*`、`.claude`、`.`);
  - `--オプション=コマンド` の単語(`foo --exec='rm -rf studio'`);
  - 文字列の中で引用符やバックスラッシュで分けた、または波括弧・`$PWD`・変数で作る保護名
    (`watchexec "rm -rf stu''dio"`、`watchexec 'X=studio; rm -rf $X'`)。
- オプションや環境で Studio のフォルダに置いた git の作業ツリーやファイル(`git --work-tree=studio clean -fd`、
  `GIT_WORK_TREE`、`GIT_TRACE=<ファイル>`、`GIT_INDEX_FILE`、`GIT_COMMON_DIR`)。
- 文書の種類の既定アプリが変わり、`open` がそのアプリを起動する場合。
- 書き込み可能な PATH のフォルダ(例: `/opt/homebrew/bin`、またはコマンドが `PATH` に入れたフォルダ)にコマンド名で
  置いたプログラムや、エージェントが自分でビルドして実行するプログラム。

### ガードが読めない値

- ガードが読めないパスの削除(`rm -rf $X`)。リテラルの末尾が studio ルートの下の保護フォルダを指すとき
  (`$X/studio/local`)、分からない値を空にしたパスが保護対象のとき、リテラルの先頭がすでに保護フォルダの中のときは
  拒否します。0.1.5 から `rm -rf studio/local/$X`(`$X` が空なら `studio/local/`)、`rm -f .claude/studio/config.json$X`、
  `./$X/studio`、`<リポジトリ>$X/studio`、`rm -rf studio/$X*`(`studio/*` として読む)、`rm -f studio/local/tmp-$X.txt`
  (`studio/local/` の中の任意の名前)を拒否し、書き込みも同じ規則に従います。値は `${X:?}`、名前のある既定値
  (`${X:-tmp}`)、数値でなければ空になりうるものとみなします。`setopt shwordsplit` の後は引用符で囲んでください
  (`"${X:?}"`)。拒否しないもの: `$X/studio`、`$ROOT/studio/videos/v/work/$X`(リテラルの先頭がなく、末尾が保護名で
  ない)、値そのものが `/`・`.`・`..` の場合。
- 保護名の後ろや周りの展開を通した削除(`$(ls)studio`、`${:-studio}`、`${X:a}`、`${~X}`、`$X:s/…/'…'/`)。
- `cp -t DIR`、`install -t DIR`、`--target-directory=DIR` の対象フォルダ(リテラルでもそうでなくても、
  `cp -t studio/local a.txt`)。
- 関数の引数(`f() { rm -rf $1; }; f studio`、`() { … } studio`)。
- 保護対象を指さないテキストからコマンドが計算する値(`X=$(echo c3R1ZGlv | base64 -d)`、`X=$(ls)`)、展開が変える
  値(`${X/a/b}`、`${(U)X}`)、元のテキストがガードの読めない展開で書いた値、16 単語を超える値。
- 文字列の値のスライスや添字が保護対象の名前になる場合(`X=studiox; rm -rf $X[1,6]`、`${X[2,-1]}`)。
- rm・rmdir・unlink・touch・mkdir・chmod・trash で、ガードが知っている値を zsh が保護名に変える場合
  のうち `$~X` を通したもの(`X='s*o'; rm -rf $~X`)。ガードが分からないフォルダの下でも同じです
  (`cd $D; X='loca#l'; rm -rf $~X`)。
- シェル全体で `GLOB_SUBST` を有効にするユーザー関数と、コードを実行するグロブ修飾子を含む環境の値や前の呼び出しで
  作ったファイル名の組み合わせ。
- ガードが解決しない値を通したフォルダ移動(`setopt cdablevars`、`pushd` や `popd` の前の `dirstack=(…)`、
  `cd ~1`、`rm -rf ~1/studio`、`cdpath`)。
- Studio のリポジトリ内で stdin から受け取る xargs(`xargs rm -rf <<< studio`)。here-string が複数のときも同じです
  (`xargs rm -rf <<< studio <<< x`)。
- コマンドの出力をそのまま単語に使う場合(`rm -rf $(print studio)`、`rm -rf $(echo stu)dio`)と、展開が別の名前や
  既定値から取る値(X が設定されているときの `${X:-x}`、`${(P)Y}`、`typeset -n R=X`)。
- ループの本体が使った後に変える値: 次の回はループの前の値で判定します
  (`X=a; for i in 1 2; do rm -rf $X; X=studio; done`)。
- プロセス置換や、here-string が複数あるコマンドのパイプを通ってシェルに届く入力
  (`print 'rm -rf studio' > >(sh)`、`cat <<< x <<< 'rm -rf studio' | sh`)。
- ガードが読めないユーザーのシグナルトラップがあり、コマンドがそのシグナルをシェルに送る場合
  (`TRAPWINCH(){ zle -R }` の後の `kill -WINCH $$`)。
- 起きるかどうか分からないフォルダ移動の後で、ループの一覧、`[[ ]]` の単語、`{ … }` のリダイレクトに書いた `$PWD`
  (`[[ -e x ]] && cd studio; for f in $PWD/*; do rm -rf $f; done`)。コマンドの中で `CDABLE_VARS` を有効にした後、
  存在しないフォルダへの `cd NAME` が `$NAME` に移る場合(`setopt cdablevars; D=<リポジトリ>; cd D && rm -rf studio`)。
- パラメータの値を通して代入するユーザー関数の算術式(`x='GIT_DIR=1'` のときの `(( x ))`)。
- `EXTENDED_GLOB` が有効なときの、配列の代入の中でコードを実行するグロブ修飾子(`(#qe:…:)`、`(#q+f)`)
  (`setopt extendedglob; x=(*(#qe:'rm -rf studio':))`)。
- コマンド自身の単語の中のユーザーのグローバルエイリアス(`alias -g`)(`alias -g UP='..'` のときの
  `cd UP; rm -rf studio`)。
- `argv[N]=`、`N=`、`argv=(…)` で書いた位置パラメータと `$*[N]`/`$@[N]`
  (`set -- build; argv[1]=studio; rm -rf $1`)。
- 前に付けた代入を、その後の `eval` や `sh -c` の文字列が読む場合(`a=studio eval 'rm -rf $a'`)。
- zsh が自分で書く値(`REPLY`、`reply`、`MATCH`、`match`、`OPTARG`)と、結び付けた組の配列側から書いたスカラー側の値
  (`read <<< studio; rm -rf $REPLY`、`path[1]=studio; rm -rf $PATH`)。
- X が設定されているときの `${X:+word}`(`rm -rf ${a:+studio}`)と、代入の後で付けた大文字小文字の属性
  (`a=STUDIO; typeset -l a; git checkout $a`)。
- zsh が受け付けないオプションを付けた削除コマンドを、関数を削除したものとみなす場合(`unfunction -a f`、
  `unhash -dfm f`)。
- 既知の値の組み合わせが 16 通りを超えると、値から作った git のサブコマンドは従来どおり判定します
  (`git $a -fdx $b $c $d $e`)。
- ガードが読まないファイル(64 KB 超、パース不能、呼び出しの前の部分で変わったもの)を `source` や `.` した後の残りは、
  不明な値の規則で判定します: ファイルが決めたフォルダや環境は、そのフォルダや値としては見えず、不明としてだけ
  扱います。ガードの検査とシェルの読み込みの間にほかのプロセスが変えたファイルは見えません(呼び出しが実行する
  スクリプトと同じです)。
- ガードが内容を読めない `eval` の後の残りは、効果を不明とみなしてたどります(フォルダは前のフォルダか不明、値は
  前の値のどれかか不明): `eval "$(pyenv init -)"; X=<repo>/studio; rm -rf $X/videos/v/work` はリポジトリの外で
  実行しても拒否します。
- `git stash pop` の後でもう一度実行するシェル文字列の中の破棄する git コマンドは、呼び出し前の作業ツリーで検査します
  (クリーンなツリーで `zsh -c 'git restore .'; git stash pop; zsh -c 'git restore .'`)。
- ガードが読めないパラメータ(環境変数など)で始まり Studio の名前で終わるオペランド(`rm -rf $Y/studio`)。
- コマンドが定義した `zsh_directory_name` 関数や `zsh_directory_name_functions`: zsh は `~[name]` の語ごとにこれを
  実行し、ガードはその動作を追わず(`src` からの `zsh_directory_name(){ cd ..; reply=(.); }; : ~[x]; rm -rf studio`)、
  代入の `=` の後で返すフォルダも追いません(`zsh_directory_name(){ reply=(..); }; X=~[x]; rm -rf $X/studio`)。

### Studio のリポジトリ外で使う形式

- ガードが読めない単語でのフォルダ移動と、そうしたフォルダの下に書くファイルのうち、パスが Studio の守るものを一つも
  指さないもの。
- リテラルでなく、リテラルの部分に Studio のパスがないシェル文字列。
- リポジトリを指すインタプリタのコード: `python3 -c`、`node -e`、`perl -e`、`osascript`、awk、
  `sh -c "$(printf …)"`、リテラルでない値で `functions[…]` に入れた関数の本体。
- そこで実行した `sed` の場合: スクリプト内の単純なパスでないファイル名、`e` とシェルを実行するコマンド、動的または
  展開されない変数。
- 既定値か置換にだけ書いたフォルダ(`cd ${U:-<リポジトリ>}`、`env -C ${U:-<リポジトリ>}`、`cd` か `~` の前の
  `HOME=${HOME/x/<リポジトリ>}`・`HOME=${:-<リポジトリ>}`)。
- xargs と find のテンプレート(`xargs sh -c '…' < /dev/null`、`find … -exec sh -c '…' \;`)。
- `eval`、`emulate … -c`、入力の `source` の後で、パイプや here-string から入力を受けるシェル
  (`eval true; echo 'rm -rf ~/proj/studio' | sh`)。
- 別のプログラムかコプロセスを通った入力を読むシェル(`{ cat | sh } <<< 'rm -rf <リポジトリ>/studio'`、
  `coproc sh; print -p …`)。
- リポジトリを指す文字列を zsh が後で実行する場合: trap の動作(`trap 'rm -rf <リポジトリ>/studio' EXIT`)、
  `PROMPT_SUBST` が有効なプロンプト文字列(`print -P '$(…)'`、`set -x` と組み合わせた `PS4='$(…)'`)。
- `hash -d` を実行しうるユーザー関数の後の `~名前`(`f <リポジトリ>; rm -rf ~w/studio`)。
- リポジトリのフォルダ名そのものに書いたグロブのグループ(`rm -rf <rep(o)>/studio`)。
- 関数や source ファイルが戻るときに実行されるトラップが、シェルを開始フォルダの外へ移す場合
  (別のフォルダから実行した `f(){ trap 'cd ~/proj' EXIT; }; f; rm -rf studio`)。
- ガードが解析できないテキストは、リポジトリをリテラルで指すときだけ拒否します。別の方法でリポジトリに届くテキストは
  拒否しません(パーサが拒否する形式と組み合わせた `HOME=<parent>; rm -rf ~/<name>/studio`)。
- 名前に空白か `;&|()<>=:,` のいずれかを含むリポジトリのフォルダ(コマンドがガードの上限を超えるとき)。

### その他

- ほかの方法で作った s2v の main.js のコピーを新しい名前で実行すること: パイプ(`cat <dist>/main.js | tee x`)、入力から
  名前を読む `cpio`(`find <s2v> | cpio -pd x`)、`dd`、ガードがモデル化しないプログラムを経た `install`、ファイルを
  書くエディタやスクリプト。後ろには動画のコミットとその記録、人のゲートが残ります: そうして作ったクリップには選択と
  結び付く記録がありません。
- `chmod 000 studio`。
- 開始パスの前の find のオプション(`find -L studio -delete`、`find -f studio -delete`)。
- 保護ファイルの上に書くアーカイブや展開したファイル(`tar -cf <state.json> …`、`gunzip -f <state.json>.gz`)。
- 大文字小文字を変えて書いた Studio のスクリプト名(大文字小文字を区別しないボリュームでの `STATE.py approve`)。
- 大文字小文字を区別するボリュームでの `unsetopt caseglob`、またはワイルドカードの前の部分の `(#i)` の後に続く
  リテラルの部分: ガードはボリュームと同じように名前を比べます(`unsetopt caseglob; rm -rf s*/LOCAL`)。
- 存在するフォルダへの `cd` は成功するものとみなします。`||` の後のコマンドは、失敗しうるときだけ判定します
  (`cd src 2>/dev/null || cd studio; rm -rf local`)。
- X が存在しないときの `cd X || exit`(`return`、`logout` も)はシェルが続くものとして判定するので、zsh は `exit`
  で終わるのに後の `git commit -m x` をフォルダの分からないコミットとして拒否することがあります(`src` のない
  フォルダからの `cd src || exit 1; …; git commit -m x` で、間の行が `pushd` と `popd` でシェルを移動させるとき)。
- EXIT 以外の `trap` の動作が変数を含む文字列なら、その後ではその変数の引用符のない値を拒否します
  (`trap "rm -rf $TMPD" INT; echo hi > $TMPD/x`)。引用符で囲んでください(`"$TMPD/x"`)。
- 実行されなかったかもしれない `pushd` の後の `popd` は、残るフォルダとは別にスタックごとに判定するので、
  `[[ -e x ]] && pushd studio; popd; rm -rf local` は zsh が何も削除しないのに拒否します。
- 列挙した項目が 500 を超える `**` ワイルドカードは列挙せずに判断します。大きなツリーでは、保護対象に一致しない
  書き込みや削除も拒否することがあります(`touch **/*.ts`)。
- 外部監査役(`std-auditor`)の読み取りプログラムの一覧には、オプションや 2 つ目のオペランドでファイルを書ける
  プログラムがあります(`less -o`、`less -O`、`LESS=…`、`tree -o`、ファイルを 2 つ与えた `xxd`)。値から作った
  オプションの省略形(`sort -$v`)も同じです。
- `eval` の後では、何も変えないリテラルの文字列でも git を拒否します(`eval "echo hello"; git status`)。
- ガードが分からないフォルダでは、`-n` と `list` を含むすべての `git clean` と `git worktree` の形式を、変更を捨てる
  ものと数えます(`take build && cd .. && git clean -n` は拒否)。
- コマンドが定義した関数が `"$@"` をプログラムに渡すと、呼び出しの引数がリテラルでも拒否します
  (`mygit(){ git "$@"; }; mygit status`)。コマンドを直接書いてください。
- コミットされていない Studio の変更は呼び出しの実行前に読みます: 同じ呼び出しで前にある `git stash pop` や
  `git stash apply` が Studio の変更を戻しても、後の `git checkout .` や `git reset --hard` はそれを見ません
  (`git reset --hard; git stash pop; git reset --hard`)。
- 実行されなかったかもしれないフォルダ移動が長く続き、その間に `cd ~-` や `cd $OLDPWD` があると、パスの引数が多すぎると
  して拒否されることがあります(G-LIMIT): 各単語をシェルがいるかもしれないすべてのフォルダで判定するためです。
- フォルダへ `cd` してから `cd -` するまでの間に失敗しうるコマンドがあると、`**` の削除はリテラル部分で判定します
  (`cd src && pytest && cd - && rm -rf **/__pycache__` は拒否)。
- ガードが読めない値を含むパスは、その値を空にした場合としても、保護フォルダの中なら中の任意の名前としても判定するため
  (0.1.5)、次は拒否されます: `mkdir -p x; rm -rf studio/local/$_`(ガードは `$_` を追わない)、`rm -rf ~/$X`(`$X` が
  空ならホームフォルダ)、フォルダを変えうるシェル関数(`nvm use 20`)の後の `rm -rf studio/videos/v/out/$F` や
  `…/work/"${X:?}"`(同じパスをリテラルで書いても拒否)。
