# Guild Plugin

Claude Code のための**自己進化するエージェント組織**。Guild はリポジトリに作動環境（*ハーネス*）を構築し、リポジトリ専用の特化ロールエージェントチームが仕様駆動フローで GitHub Issue を開発し、実際の使用トレースから**コードベースとエージェントチームを共に成長（共進化）**させます。

> `sdd-plugin`・`skill-quality-plugin` の後継。— *"レベルアップするエージェントギルド。"*

[English](./README.md) · [한국어](./README.ko.md)

## コンセプト

- **ハーネス** — Guild がインストールする作動環境：`CLAUDE.md`、settings、ロールエージェントのロスター、⑥ ナレッジベース、standards ドラフト、決定的コミットゲート。
- **組織** — リポジトリ専用の **16 ロールエージェント**（背骨：leader · tech-lead · developer · tester · qa ＋ 条件付きスペシャリスト — designer, security, dba, i18n …）が背骨をまたいで協働し、*あなたの*プロジェクトに特化します。
- **2つのループ** — **Inner ループ**はコードを開発（`analyze → design → execute → test → qa`）、**Outer ループ**（`evolve`）は実トレースを読みエージェント・知識・ゲートを成長させます。
- **共進化** — コードベース（成果物）と Guild（開発者）が使用から共に改善。`evolve` がトレースをレビュー済み・人間承認済みの改善へ蒸留します。

## インストール

```bash
claude /plugin marketplace add dev-yakuza/deku-claude-plugins
claude /plugin install deku-claude-plugins@guild-plugin
```

## クイックスタート

```bash
/gld init            # リポジトリ分析・オンボーディング → ハーネス + 創設 Guild エージェント + standards + ⑥ ベースライン + 準備度監査 → guild:harness Issue（一度きり）
/gld dev 123         # GitHub Issue #123 をエンドツーエンド開発（feature/bug/refactor 自動選択）
/gld status 123      # 進捗確認   ·   /gld resume 123 で継続
/gld audit           # ハーネス+チーム+コードベースの読み取り専用ヘルスチェック
/gld evolve --dry-run  # Guild の成長提案（変更なし）
```

**`init`・`update` は `.claude/` をエンジン経由で書きます (1.4.2)。** Claude Code は `.claude/`・`.git/hooks/` を保護しています: そこへの Write・Edit は人に確認し、許可ルール（`permissions.allow`、`--allowedTools "Edit(.claude/**)"`）やフックで事前に許可することはできません。そのため両コマンドは自分のツールでそこに書きません: エンジン（`engine.py harness install` / `put` / `version` — `skills/gld/commands/engine/harness.md`）が閉じたリストのファイルを検査してから書きます — まずドライラン、確認後に `--apply` — そして `claude -p` でも同じコマンドが動きます。人がプロンプトに応答する必要がある書き込みは二つ残ります — フックマネージャ（lefthook、husky、pre-commit）の設定へのゲート登録と、ローカルのゲート拡張を `gates/scripts/local/` へ移すこと。応答する人がいなければ拒否されて報告され、`update` はバージョンを上げません。そのためにチェックを無効にしないでください。

## コマンド

**セットアップ** — `init [lang]`（一度きりのオンボーディング、ハーネス構築 + 準備度監査）· `onboard [area]`（人間のメンテナーのためのガイド付きコードベースツアー）· `config`（ダイヤル・オフスイッチ）· `update [--check]`（中央の改善を採用、ローカル進化を保存）

**開発**（背骨：analyze → design → execute → test → qa — `execute` は PR を開く前に開発者の diff に対して読み取り専用の**外部監査者**を常時実行します。`BLOCKER` はループバックされ、修正は `test`/`qa` で再検証されます。`review` は同じ監査者をフローの**外**で再実行し、内側の監査者が実際に機能しているかを測る独立した計測器として働きます）— `plan <doc|epic-issue> [--create]`（エピック/設計文書を依存順の Issue バックログに分解）· `dev <issue>`（フル、execute バリアント自動選択）· `review <issue|PR>`（ガイド付きペアレビュー + 敵対的プリスキャン、Issue 番号だけでなく PR 番号も直接指定可）· `resume` · `status`

**診断・成長** — `audit`（読み取り専用、evolve/refactor へルーティング）· `evolve [--dry-run]`（スキャン → 敵対的パネル → 専用ワークツリーでバックアップ/ロールバック/provenance/台帳付きで適用 → リポジトリのフックを通した PR 1 つ — マージが承認；`--dry-run` は提案のみ。開始は人が行う — 例外は `features.flow-evolve` をオンにしたリポジトリのフローのチェックポイントだけ：フローが実行し、同じく PR で終わる）· `contribute`（フロー改善をアップストリーム）

**オンデマンド・観察** — `rollback <target>`（非破壊アンドゥ）· `ask <question>`（standards+⑥ に基づく引用付き Q&A）· `monitoring [--html]`（状態スナップショット） · `dashboard [once]`（エンジンのページをブラウザで: ボード・実行中のエンジン・レビュー受信箱 — 読み取り専用） · `watch [once|report]`（1.4.0: エンジンの記録で繰り返す問題をモデルなしで見つける — Guild 自体を改善するセッション向け）

**イテレーション** — `sprint plan`（目標を 1 つ決めて容量まで埋める — 目標の Issue を先に、残りの枠は目標外の着手可能な Issue で。人がいれば答え 1 つで解ける決定質問を出し、待っている Issue を着手可能にする（`--no-ask` で無効）。過去のスプリント実績で容量を減らさない — 今回のスプリントに入れる Issue の選別 + 依存順序 + 追跡 Issue 作成 — スプリントが触るコードのリファクタリング枠を根拠付きで 1 つ予約し — そのコードのテストが不足していれば特性化テスト（VRT が動くならビジュアルケースも）を先に、変更前のコードで green にして敷き、リファクタリング候補がなければテスト不足のホットスポットに安全網だけを敷く枠として使い — 該当がなければ理由を記録して空ける。lint ルールは `evolve` が担う）· `sprint run`（依存順に無人開発 → **PR スタック**、Issue ごとの git worktree 隔離、レート制限は自動待機・再開 — その間に人間がレビュー・マージ）· `sprint daily`（何をどの順にマージするか · 人間待ち · 失敗）· `sprint sync`（squash 専用リポジトリで下段 PR をマージした後：その上に積まれた PR へデフォルトブランチをマージ・検証・push し ready にする — レビューで変わった依存は人間が追従する）· `sprint board`（スプリントを GitHub Projects のカンバンに映す — `Issues → Backlog → Ready → In progress → Blocked → In review → Done` — 設定は最初の一度だけ、以降は `plan`・`sync` と — 1.5.7 `features.board-cards` — エンジンの `sprint run`・`flow run` が自動更新）· `sprint retro`（指標 → キャパシティ較正 → evolve → スプリントのクローズ）。**フローモード（1.4.0、`features.flow`）** — `flow run` はスプリントなしで Ready の Issue（`guild:ready`）を一度に一つずつ無人で続けて処理する：マージ待ちのエンジン PR が 3 つ・人の回答待ちが 3 つたまると待ち、実行の予算を超えて使わず、完了 5 件ごとにチェックポイントを残す（`flow retro` が振り返り、時期が来れば `evolve` に渡す）· `flow status` · `flow queue` · `flow answer` · `flow stop`

**Guild 0.98.7 が計画したスプリントの継続。** エンジンはその追跡 Issue を読みます（メンバー表・plan ハッシュの形式は同じ）が、0.98.7 の作業は引き継ぎません。メンバーの完了はこのマシンのエンジン記録か「完了」でクローズされた Issue だけで判定し、0.98.7 のラベル・ブランチ・PR は読みません。`sprint run` の**前に** 0.98.7 のメンバー PR をレビューしてマージかクローズしてください。開いた PR がすでにクローズするメンバーはエンジンが拒否し（`open-closing-pr`）、二度目の開発はしません。スタックのマージで開いたまま残った Issue は手でクローズし、再開発するメンバーは `guild:done` を外し、0.98.7 の監督プロセスが動いていないことを確認し、時間枠は `--window` で指定してください — `sprint run` がこのチェックリストを表示します。エンジンがそのトラッカーを実行した後は、`sprint daily`・`sprint retro` は 0.98.7 の `.sprint-logs/<tracker>/failures.jsonl` を読みません（エンジン以前の記録）。

## 1.2.0 で変わったこと

1.2.0 は短い絶対線だけを残し、残りは役割とリーダーに決めさせたうえで、結果を確認して PR に示す。下の変化はほぼすべて[機能スイッチ](#機能スイッチ)の後ろにあり、そのうち 8 つは既定でオン（表の `on`）— スイッチがオフならその部分は 1.1.x と同じに動く。

| 領域 | 1.1.x | 1.2.0 | スイッチ |
|---|---|---|---|
| 誰が決めるか | 誰が何に答えるかがコードの各所に散っていた | 判断等級の表一つ: エンジン（機械的チェック）・リーダー（判断）・人（データ移行、外部公開、セキュリティの弱化、公開 API の破壊） | —（答えは同じ、表が一つ） |
| 絶対線 | — | どのスイッチもリーダーも外せない: シークレットのコミット、エンジン制御ファイルの編集、`.only` などテストの一部だけの実行、セーフティネット段階での本番コード変更、絶対コスト上限、上記の人の分 | — |
| 許可して確認 | ルール外で変わったテスト・CI/設定/ゴールデン・他ステップのファイルは拒否 | 開発者が変更して理由を申告。エンジンが申告とブランチを照合し、申告のない変更は一度差し戻し、次は done ゲートのリーダーへ。PR に申告したもの・しなかったものが出る | `disclosure` + `allow-test-change` / `allow-config-change` / `allow-foreign-file` |
| リスク | 分割・前提作業を求めた分析はリーダーの答えを狭め、再現しなかったバグは人のところで停止 | それらはリーダーがすべての答えで判断。人の分と取り消せない変更は今も人のところで停止 | `risk-to-leader` |
| ステップ | テンプレートのステップがすべて走り、リーダーはカタログのステップを足せた | `review-design` は中・大の作業か構造の決定があるとき、`qa` は UI・ユーザーフローがあるとき。リーダーが plan ゲートで `design`・`review-design`・`qa` を外せ、変更に必要になれば戻る。作業日誌に選んだものが出る | `stage-select` |
| 文書・設定のみ | 全手順 | 文書だけ・設定だけを変える Issue はテストケース・design/diagnose・review-design のステップと `qa` を飛ばす（テストが変わらなければテストレビューも）。変更がコードに触れれば戻る | `stage-select` |
| 上限到達 | 上限に達するとリーダーはもう rerun できず人へ | 上限・回ごとにリーダーがもう一度判断 — もう一回（`once-more`）か残りをフォローアップ Issue に（`split`）。その後で人 | `leader-limits` |
| ソフト予算 | 実行モードごとの金額一つ | テンプレート・サイズごと（旧金額を超えない）。停止は今もリーダーが、絶対予算は今も人が | `leader-limits` |
| 役割指示 | チェックリスト | 目標・完了条件・文脈・禁止 + 役割の後のエンジン点検。設計レビューは単純性・一貫性を見る（設計より良い違いは指摘ではない） | `role-text-v2` |
| 設計文書 | 自由形式 | 決まった構成（仕様・方向・決定・ファイルと境界・構造への適合）をエンジンが点検、設計を 2 回まで差し戻す | `role-text-v2` + `stage-select` |
| コード問い合わせ | 判定の役割は渡されたものだけを読む | 判定の役割がエンジンのゲート（`gldq`）を通してコードを読み取り専用で問い合わせる | `code-mode` |
| 作業ノート | セッションごとに入力から始める | セッションが `path:line` の根拠付きで残した事実を HEAD で確認し次のセッションへ | `work-notes` |
| 方法論 | — | 分析が作業の種類ごとのやり方を選び、リーダーが plan ゲートで確認、作業日誌に理由 | `methods` |
| 再レビュー | もう一度走るレビューがブランチ全体を読み直す | 最後の合格以降の変更だけを読む（done ゲートは今も diff 全体） | `delta-review` |
| レビュー diff | レビュー役の diff に Issue の作業文書が入っていた | 除いて先頭に一覧（入力としてはそのまま受け取る） | `slim-review-diff` |
| PR 本文・作業日誌 | 短い PR 本文 + PR 最初のコメントの作業日誌（1.1.6） | 作業日誌にセッションごとのモデル・effort と理由。`disclosure` をオンにすると申告、大きな複雑度の増加、リーダーの大きな決定が一行ずつ | モデル・effort: — · 残り: `disclosure` |
| `evolve` | 提案を一つずつ承認し、チェックアウト中のブランチに適用 | 専用の worktree で適用し、リポジトリのフックを通してコミット、PR 一つで開く — マージが承認 | — |
| `rollback` | エンジンの Issue・コミット・マージ済み PR | 同じ。`evolve` の PR は閉じる（オープン）かその回を取り消す（マージ済み） | — |

## 1.1.x からの移行

1. マーケットプレイスから `guild-plugin` を更新する（`/plugin`）。
2. リポジトリごとに `/gld update` を実行する。ハーネス（ゲートスクリプト・フック・設定・役割ペルソナの中央部分）を作業ツリーの変更として更新し、プラグインの新しい手順テンプレートの版を `.claude/guild/procedures/` にマージする — リポジトリが直したステップ・行はそのまま、衝突は何も書かずに人に残す。リーダー文のコピーのプラグイン領域も更新する（1.5.14） — 確認して PR でマージする。1.1.x のエンジン設定（`.claude/guild/config.json`）・エンジン記録（`~/.gld/records`）・役割プロファイルのないリポジトリはそのまま読まれる — 移すものはない。
3. スイッチ: 1.2.0 のすべてのスイッチと既定は[機能スイッチ](#機能スイッチ)にある。すでに `"features"` を書いたリポジトリは書いたとおりに動く。一つをオフのままにするには、エンジン設定（`.claude/guild/config.json`）に `false` を書いて PR でマージする。
4. 1.1.x で停止した Issue はこれまでどおり `/gld resume <N>` で答える。停止は元の答えをそのまま持つ。すべての答えと使う場面: [`commands/engine/resume.md`](skills/gld/commands/engine/resume.md#answers)。

## 安全性（不変条件）

Guild は自己修正システムなので、安全性は助言ではなく決定的です：

- **INV1 — 適用は常に人間の承認が必要。** トリガーは自動、変更は無人適用されない（evolve の変更は人間がマージする PR 1 つで届き、HR・全ゲートは人間ゲート）。
- **INV2 — 検証を弱めない。** テスト/ゲートを削除・弱体化する変更はハードブロック（コミットゲート + evolve 検証）。
- **INV3 — すべて可逆**（git · `/gld rollback` · evolve 検証失敗時の自動ロールバック）。
- **INV4 — 加算的、ローカル進化を上書きしない**（エージェント・知識・standards・overlay）。
- **INV5 — サニタイズなしにマシン外へ出ない**（`contribute` はサニタイズ + 重複検査 + 人間レビュー後に送信）。
- **INV6 — draft→confirm→enforce。** 自動生成されたゲートルール（例：構造/境界ルール）は `status: draft`（WARN のみ）で始まり、人間が確認（`status: confirmed`）して初めてブロックへ昇格します。シークレット・検証ゲートの2つは幻覚の余地がない普遍的ルールなので、`init` は最初から confirmed 状態でインストールします。
- **オフスイッチ** — `/gld config` で自動化・ゲートブロックを一時停止。

**決定的コミットゲート**がシークレットのコミットや検証の弱体化をブロックします。`.git/hooks/pre-commit`
（権威ある層 — git がインデックス確定後に実行するため、1行の複合「作成＋コミット」コマンドも捕捉）と、
エージェントがターンを浪費する前に具体的な理由を返す `PreToolUse` の早期警告層に二重配線されています。

**限界も正直に示します** — 実態より大きく語るゲートは本当の隙間を隠すからです。
`git commit --no-verify` は他のすべての git フックと同様、このゲートも飛ばします。`.git/hooks/` は
追跡されないため、新しいクローンでは `/gld update` での再インストールが必要です（1.5.14: フックが無ければ `/gld status` と `/gld dev`・
`/gld resume`・`/gld flow run` の開始チェックが知らせ、ハーネスがプラグインより古ければ `/gld update` を、新しければ
新しいプラグインがあることを知らせます — 自動ではインストールしません）。リポジトリが
`core.hooksPath` を設定している場合はそもそも発火しません。既に書かれた履歴は検査しません。ゲート自身の
オフスイッチやルールファイルを編集しようとすると、ブロックではなく人間の確認を求めます — ゲートを切るのは
正当な行為ですが、副作用として起きてはならないからです。このゲートは間違いのコストを上げる仕組みであり、
本気の回避を防ぐ境界ではありません。

**独自のゲートスイートを持つリポジトリ。** このゲートを自分でテストするリポジトリがあります — スイートが `$TMPDIR`
の下に使い捨てリポジトリを作ってゲートを走らせます。こうしたスイートを Claude Code セッション内で走らせると、
セッションの `CLAUDE_PROJECT_DIR` を引き継ぎ、早期警告パスはそのフォルダ外のリポジトリのコミットを意図的に
見逃します（`outside_project()` — ロールがフック経由で別リポジトリに触れないため）。使い捨てリポジトリはすべて外なので、
ブロックを期待するケースがすべて失敗します（omc: セッション内で 294 件中 188 件失敗、ターミナルでは 294/294）。
スイートが子プロセスの環境から `CLAUDE_PROJECT_DIR` を外せば（または使い捨てリポジトリを指せば）よく、
エンジンとゲートはこのために変わりません。

**ビジュアル回帰（golden / VRT）。** リポジトリに golden テストやスクリーンショット VRT が既にあれば、
Guild はそれをレビューの証拠として使います。UI の Issue では tester が振る舞いケースと並べて
*ビジュアルケース*（画面・状態・テーマ・サイズ）を書き、developer が基準画像にし、test ステージが
`commands.vrt` を実行し、designer が QA で画像を直接開いて確認し、PR には GitHub の画像比較へ案内する
**ビジュアル変更**セクションが付きます。既存の基準画像の書き換えは期待値を変えることなので PR に根拠を
残す必要があり、コミットゲートはこれを**警告**します（ブロックはしない — `visual` ブロックの `visual.baselines` で設定しますが、
この版はそのブロックを書きません（`harness.json`・エンジン設定のどちらにもない）。エンジンは自分のパス規則で基準画像を知り、書き換えた画像を PR 本文にすべて載せます）。`visual.tests` のファイルはテストとして扱われ、削除・skip はブロック、
スクリーンショット/golden マッチャー呼び出しの純減は警告します（この警告は全リポジトリで）。Guild がビジュアルテストのツールを導入することはなく、UI リポジトリに
なければ `audit` が指摘します。

## リファレンス

この節は `SKILL.md` から移されました — ランタイムには読み込まれない参考資料です。

### Guild とは
Guild は対象リポジトリに**ハーネス**を導入し、コードベースを開発する役割エージェント組織 — **Guild** — をリポジトリごとに育てます。コードベース（**成果物**）と Guild（**開発者**）は共に進化します。ハーネスは**助言**層（標準・知識・エージェントロスター）と**決定的な強制層**を組み合わせます。`init` はコミットゲートを導入します。正本は `.git/hooks/pre-commit` で、そこに `PreToolUse` の早期警告パスが加わります — シークレットと検証の弱体化については初日から confirmed = ブロックです（それ以外のスタック固有ルールは、人間が確認するまで `status: draft` = WARN のみで始まります — INV6 draft→confirm→enforce）。6 つの不変条件は一箇所に定義されています: `<<SKILL_DIR>>/commands/atoms/_invariants.md` — このファイルはゲートの正直な限界も併記します（`--no-verify` で迂回でき、`.git/hooks/` はクローンに残りません）。`evolve` 成長ループはトレースを読み、Guild がどう育つべきかを提案します。変更は人間がレビューしてマージする PR 1 つで届き、自動適用はありません（INV1）。完全な無人自律実行（`sprint`）は実装済みで、**準備度によるゲートはかけません**（上の注記を参照）。`run` のプリフライトはフロー自体を無意味にするもの — テストを*実行する*手段が無いリポジトリ — でのみブロックし、それ以外は警告します。PR のレビューとマージは依然すべて人間が行います（INV1）。

### Guild（リポジトリごとのエージェント組織）
- **リーダー**は別途スポーンされるサブエージェントではありません — メインセッションがリーダー役を**体現**します（`.claude/agents/leader.md` から読み込み）。課題に応じてチームを編成し、役割に委譲し、調停し、完了を判定します。
- 役割はステージごとに 1 役割を割り当てるパイプラインではなく、ステージをまたいで**協働**します。tech-lead が技術方針を定めてスケルトンを起草し、後に整合性を確認します。tester は実装前に受け入れ基準からテストケースを書き、developer がスケルトンを埋めます。

### スパイン（不変）
```
analyze → design → execute → test → qa
                    └ 作業種別による execute の分岐: implement（機能） | debug（バグ） | refactor（リファクタ）
```
- `test` = 自動の正しさ検証（tester、verify ゲート）。`qa` = 総体的な品質（qa 役割、探索的・E2E・ユーザーフロー、リスクベース）。`guild:done` を付けるのは `qa` です。
- **execute** ステージは PR を開く前に、必ず developer の diff に対してペルソナ無しの**外部監査者**を走らせます（`commands/atoms/_execute_spine.md` Step 3.5a）。読み取り専用で重大度タグ付きの指摘であり、`BLOCKER` はブロックして差し戻すため、修正分も `test`/`qa` の検証を再度受けます。`/gld review` は同じ監査者を `dev` の*外*でもう一度走らせます — 意図的な重複であり、スパイン内の監査者が実際に機能しているかを測る独立した尺度です。
- 条件付き参加者と、リーダーがリスクに応じて進行前に差し込む**ゲートレビュー**: designer（UI → デザイン + UI/UX レビューゲート）、security（→ セキュリティレビューゲート）、infra（CI/CD・デプロイ・env・IaC → execute レビューゲート。**レビュー専用 — 自分の diff は決して書きません**）。*トリガーで*ステージをブロックできるのはこの 3 つのゲート役割で、そこに常時稼働の上記外部監査者の `BLOCKER` が同じ形で加わります。残りのスペシャリストはゲート無しで参加します。全ロスターとトリガー: `commands/atoms/_handoff.md` Section G。
- 作業種別は Issue の `type:` ラベル由来で、`analyze` が再分類することがあります。execute の分岐はそれに従って選ばれます — `implement`（機能）/ `debug`（バグ）/ `refactor`（リファクタ）。上のスパイン図を参照してください。
- `/gld dev <issue>` はスパイン全体を走らせ、execute の分岐を自動選択します。1.2.0 にはステージ別のコマンドはありません（0.98.7 の `analyze`·`design`·`implement`·`debug`·`refactor`·`test`·`qa` と `batch` は削除、複数 Issue は `sprint run`）。

### Guild が管理するリポジトリ構成
```
CLAUDE.md                      # 助言: リポジトリマップ + 検証コマンド + 知識ルーティング
.claude/settings.json          # パーミッション許可リスト + PreToolUse コミットゲートフック
.claude/agents/                # 役割エージェント（= Guild）
.claude/guild/
  harness.json                 # Guild コマンド設定（/gld config が管理）
  config.json                  # エンジン設定 — /gld init（P2.9）が作る。手で編集せず、harness.json のキーを入れないこと
  knowledge/                   # ⑥ コードベースの事実: index.md（常に読み込み）+ facts/（関連するものだけ取得）。init が基準を播き、evolve が育てる
  memory/                      # ④ エピソード的な作業層（gitignore → クローンごとにローカル、低信頼）: ground-truth.jsonl（捕捉したシグナル。プリフライト Item 8 が実行時に読む）+ consolidated.jsonl（evolve が ③/⑥ に育てた項目の保管庫）+ gate-firings.jsonl（evolve のルール・スコアカードに入るゲート発火ログ）+ review-nudge-state.json（review の evolve 促しクールダウン。最後に促した時点のリポジトリ全体の {count, runs} 一つだけを持つ — 充分な状態が毎回の review で促さないよう、あえて PR 単位のキーにしていない。1 Issue に 1 PR が通常の流れなので、PR 単位キーではほぼ全ての review が「初回」になり結局促してしまった。代わりに、近い時点でレビューされた 2 つの PR 間の稀な競合を受け入れる。自己回復する）
  gates/                       # 強制層: scripts/gate_precommit.py — コミットゲート。3 経路で実行される（.git/hooks/pre-commit = 正本 · PreToolUse(Bash) = 早期警告 · PreToolUse(Edit|Write) --guard-config = ゲート自身のオフスイッチ・ルール編集の前に確認を求める）。+ rules/secrets.md, rules/verification.md（ゲートが何を強制するかの人間可読な宣言 — 検査自体はハードコードである。普遍的で、幻覚されてはならないため）+ rules/boundaries.md（唯一のデータ駆動ルールファイル: `- forbid:` 行。フロントマター status: draft → 人間が確認するまで WARN のみ — INV6）+ dismissed.md（受容したリスクの登録簿）+ findings.json（未解決の違反）
  overlay/                     # フローポリシーの上書き面（既定では空。/gld contribute がここの diff を上流に送る）
  evolution-log.md             # 進化台帳 — evolve が直近の実行をここに置く
  evolution-log.archive.md     # 古い実行 — evolve が移す（ledger.py で読み、丸ごとは読まない）
  contracts/                   # 1.4.0, features.repo-contracts: overrides.json + text/ — エンジンのステップ契約にこのリポジトリが加えたもの（evolve PR のみ。/gld update は書かない）
docs/standards/                # charter, architecture, conventions, quality-bar, verification（init が起草。status: draft|confirmed）
docs/adr/ , docs/specs/
```

## 状態の保存場所

| 何を | どこに |
|---|---|
| 開発状態（ステージ・出力） | GitHub Issue/PR + `guild:*` ラベル |
| ロールエージェント（習慣） | `.claude/agents/*.md` |
| コードベースの事実（⑥、関連分のみ検索） | `.claude/guild/knowledge/` |
| 生のエピソード記憶 | `.claude/guild/memory/`（gitignore） |
| 進化台帳 + ゲート + 設定 | `.claude/guild/` |
| キュレーション標準（charter・architecture…） | `docs/standards/` |

### 機能スイッチ

大きな新機能はオフのまま出荷される。リポジトリがエンジン設定（`.claude/guild/config.json`、コミット — エンジンは基準コミットのファイルを読む）でオンにする: `"features": {"epics": true}`。確認が済めば後の版で既定をオンにし、`false` を書いたリポジトリはオフのまま。*requires* のあるスイッチは、そのスイッチのどれかがオフの間は効果がない（設定は拒否されず、`status` が示す）。版が知らない名前は無視する。`engine.py init doctor` と `status` がすべてのスイッチのオン/オフと理由を示す。

| スイッチ | 既定 | requires | オンにすると |
|---|---|---|---|
| `epics` | `off` | — | 1.1.0 — `/gld dev <エピック>` が子を順に実行しマージを待ち、統合チェック後に親を閉じる。オフならエピックは拒否、子を一つずつ開発 |
| `triage` | `off` | — | エンジンが作ったフォローアップ Issue が triage 会議（`guild:triage`、`engine.py triage`）を待ち、会議がいつやるかを決める |
| `disclosure` | `on` | — | 開発者がルール・設計から外れた点を申告し、エンジンがブランチと照合して PR に両方を示す |
| `slim-review-diff` | `on` | — | レビュー役の diff から Issue の作業文書（`docs/specs/<N>/`）を除く（入力としてはそのまま受け取る） |
| `allow-test-change` | `on` | `disclosure` | 理由を申告したテストの変更・削除・弱化・skip を拒否せず確認する |
| `allow-config-change` | `off` | `disclosure` | 理由を申告した CI・設定・ゴールデンの変更。緩める変更はリーダーが判断 |
| `allow-foreign-file` | `on` | `disclosure` | 他のステップが持つファイルを理由を申告して変更。done ゲートでリーダーが判断 |
| `risk-to-leader` | `on` | `disclosure` | 人が決めることではないリスクは、人ではなくリーダーへ |
| `role-text-v2` | `on` | `disclosure` | 役割指示の第 2 版（目標・完了条件・文脈・禁止）+ 役割の後のエンジン点検 + 設計レビューの単純性・一貫性チェック |
| `code-mode` | `off` | — | 判定の役割がエンジンのゲート（`gldq`）を通してコードを読み取り専用で問い合わせる |
| `work-notes` | `off` | — | セッションが `path:line` の根拠付きで残した事実を確認して次のセッションへ渡す |
| `methods` | `off` | — | 分析が作業の種類ごとのやり方を選び、リーダーが plan ゲートで確認、作業日誌に理由 |
| `leader-limits` | `on` | — | レビュー回ごとの上限。上限に達するとリーダーがもう一度判断（もう一回 / フォローアップ Issue に）。ソフト予算をテンプレート・サイズごとに |
| `stage-select` | `off` | `disclosure` + `role-text-v2` | 任意のステップを分析結果から選ぶ（文書のみ・設定のみの変更は短い経路）、リーダーがステップを外せる |
| `delta-review` | `on` | — | 合格の後にもう一度走るレビューは、その合格以降の変更だけを読む |
| `code-comments` | `on` | `disclosure` + `role-text-v2` | 1.3.0 — コメントはコードで言えないことだけに: developer の指示のルール、設計レビューの `code-comments` チェック、エンジンが数えたコメントの事実（追跡情報・コメントアウトされたコード）をレビュー・リーダー・PR に示す。何も止めない |
| `test-files-not-irreversible` | `on` | — | 1.3.0 — hard-to-revert・human-executed の種類の元に戻しにくいパスルールにかかるテストファイルは、元に戻しにくい変更とみなさない（`guild:irreversible` ラベルなし、記録は残す）。ルールがそのテスト自体を指す場合は除く |
| `dashboard` | `off` | — | 1.3.0 — `dev`・`resume`・`sprint run` の開始時にダッシュボードの watcher がなければ起動し、ページの場所を知らせる（`engine.py dashboard`） |
| `review-feed` | `off` | — | 1.3.0 — `/gld review` がウォークスルーの前に、エンジンが検証したもの（証拠実行・ミューテーション・レビュー判定・done ゲート — `engine.py feed review`）を先に見せる |
| `evidence-facts` | `on` | — | 1.3.0 — このマシンで証拠が走る場所（test ランナー、`e2e` コマンドがここで走るかローカル未確認か）を plan-gate リーダー・diagnose・reproduce に伝える。何も止めない |
| `e2e-evidence` | `off` | `evidence-facts` | 1.3.0 — `commands.e2e.collects` 内の再現を `e2e` コマンド（Playwright、Cypress、flutter integration_test）で走らせる。既定オフ: macOS ではサンドボックス内でブラウザが起動しない — 1.4.2: `browser` 例外が `e2e` コマンドにブラウザを渡す（下の「サンドボックスの例外」） |
| `evolve-aftermath` | `off` | — | 1.3.0 — `/gld evolve` のシグナルに、エンジンの PR がマージされた後のこと（その行を直した後続の fix、リバート — `engine.py metrics aftermath`）も入れる |
| `local-llm` | `off` | — | 1.3.0 — このマシンのローカルモデル（Ollama、ループバックのみ。マシン側も `engine.py llm setup` で有効にする）が、このリポジトリの記録のテキストをダッシュボード向けに要約・分類する — Issue の経緯、赤い実行の失敗の種類。判定・GitHub への書き込み・ロールの指示文には使わない（`commands/engine/llm.md`） |
| `knowledge` | `off` | — | 1.3.0 — 作成ステップとリーダーの plan ゲートが `in/knowledge.md` を受け取る: 以前の Issue の決定・発見とキュレーション知識を、エンジンがトークン予算内で照合して渡す（`engine.py knowledge`。収集はスイッチなしでローカルに） |
| `human-evidence` | `off` | `evidence-facts` | 1.3.0 — `outside_checks[].collects` 内の再現を人がエンジンの証拠ヘルパーでサンドボックスの外で走らせる（ターミナルで `engine.py evidence run`：修正前は赤、修正後は緑）、判定はエンジンがログで行う。既定オフ: 実際の Issue ではまだ走らせていない |
| `repo-contracts` | `off` | — | 1.4.0 — エンジンが Issue の base でリポジトリの `.claude/guild/contracts/overrides.json` を適用: プラグインの許可リスト内の追加・強化のみ（タスク文の追記、check・読み取りの追加、常に残すステップ、上限の引き下げ、方法の追加）、evolve PR でのみ入る。不正なファイルなら開始を拒否（`engine.py contracts check`） |
| `goal-proposals` | `off` | — | 1.4.0 — `/gld evolve` がリポジトリの目標（`.claude/guild/goals.md`、なければ charter。`engine.py goals show`）を読み、目標に欠けている仕事を `guild:proposal` Issue として提案（`engine.py evolve issues`、1 回 3 件・エンジンの提案 Issue はオープン合計 4 件まで）。人がラベルを外すと採用 — エンジンはその Issue を開始も close もしない。`/gld evolve --goals-only` はこの段階だけ |
| `watch-issues` | `off` | — | 1.4.0 — watch が見つけたこのリポジトリの繰り返す環境の問題（デフォルトブランチの赤・不安定なテスト・ツール）を `engine.py watch file-issue` が `guild:watch` Issue 1 件として開く — オープンのものがあれば回数コメント 1 件。オープン 3 件・週 2 件まで、close 後 30 日以内は作り直さない |
| `flow` | `off` | — | 1.4.0 — `/gld flow`：Ready の Issue（`guild:ready`）を一度に一つずつ無人で続けて処理する — 開いているエンジンの PR や人の回答待ちが上限に達すると待ち、実行の予算を超えて使わない（`engine.py flow run`）。オンでも開始は人が行う |
| `flow-evolve` | `off` | `flow` | 1.4.0 — フローのチェックポイントで evolve の時期が来ると（`--retro` の会話が担わなければ）、エンジンが `/gld evolve` をヘッドレスセッションで自ら実行し PR まで開く（`GLD_UNATTENDED=1`、権限の迂回なし、独自の上限 $20 を実行の予算に計上）— マージは人が行う。オフではチェックポイントは「evolve の時期」を表示するだけ |
| `health-facts` | `off` | — | 1.4.0 — コード健全性の事実（停止・質問なし）: plan-gate リーダーにリポジトリの推移と Issue が指すパスのホットスポット（`plan_gate.health`）、設計作成ロールに `in/health.md`、done-gate リーダーに変更前後（`done_gate.health`）、作業ログに「코드 건강」の折りたたみ。スナップショットのない基準コミットは一度測る（`engine.py health scan`、数秒）。二つのリポジトリで試すまで既定オフ |
| `health-propose` | `off` | `health-facts` | 1.4.0 — コード健全性のホットスポット（1.4.1: と見直し条件のない `shortcut:` コメント）からリファクタ・安全網 Issue を上限内で提案（オープン 2・サイクルごと 1・30 日 4・開始した Issue の 20%・同じフォルダの冷却 60/90 日）: `engine.py health propose` が決定的な Issue 草案を作り（モデルセッションなし）、`engine.py evolve issues` の提案 Issue の仕組みで `guild:health` Issue を開く（台帳・重複・却下、goal-proposals と合わせてエンジンの提案 Issue はオープン 4 件まで）。スプリントの refactor slot は git を直接読む代わりに `health candidates` から草案。マージされずに閉じた割合を見るまで既定オフ |
| `evolve-method` | `off` | `repo-contracts` | 1.4.0 — `/gld evolve` が方法論の統計（`engine.py metrics methods`）・コード健全性の推移・却下された健全性 Issue をシグナルとして読み、`method` の変更を提案: このリポジトリのより厳しいステップ契約を契約上書き 1 項目として（PR — マージは人）、削除・緩和は人に問う提案としてのみ（上書きは緩和を持たない）。二つのリポジトリで同じく出た統計はエンジンのもの — このリポジトリの提案ではない |
| `review-lean` | `off` | — | 1.4.1 — `/gld review` とエンジンの audit ステップの独立監査者が 3 つ目の軸 `lean` を見る: 死んだコード・使われないオプション、このリポジトリに既にあるヘルパー（パスを明示）、標準・導入済みの依存で足りる新しい依存、一緒に変える必要がある似たコピー — この diff が加えたものだけ、根拠があるときだけ。MINOR、配布される新しい依存は MAJOR。`shortcut: <限界>, <見直す条件>` コメントは判断であって指摘ではない |
| `knowledge-triggers` | `off` | `knowledge` | 1.4.1 — 試行が差し戻されると（テスト・チェックの失敗、出力形式の再試行）、⑥ の事実のうち `- **Applies**:` 行にその失敗のエラー文字列・コマンドがあるものを `in/failure-summary.md` の末尾に付ける（最大 3 件、1,500 バイト；一致なしなら従来どおり）。evolve の ⑥ 事実の提案はこの行を埋める（`check-proposal --repo-dir` が検査） |
| `knowledge-usage` | `off` | `knowledge` | 1.4.1 — 知識を受け取ったロールのセッション（`in/knowledge.md`、または `in/failure-summary.md` 末尾の知識）が、作業を変えた項目を結果に明示（`knowledge_used`、項目ごとに 1 行）。エンジンが記録（`knowledge-used`）し、項目ごとに付与数・使用数を数える（`engine.py knowledge usage`）。`/gld evolve` は最後に使われてから 10 回付与された ⑥ 事実を整理候補として見る（削除は人のマージ） |
| `maintenance` | `off` | `flow` | 1.5.0 — フローのメンテナンス枠：フロー開始時とチェックポイントごとに `engine.py maintenance file` が、修正版のある high・critical のセキュリティ警告（GitHub の Dependabot alerts、または `commands.audit`）をキュー先頭の `guild:maintenance` Issue に、開いている Dependabot PR と `commands.outdated` を 1 つのローリング依存関係 Issue（patch・minor）にまとめ、開始 10 件中 2 件の枠内で入れる。major とサンドボックスが届かないエコシステムは人の判断リストへ。Dependabot の PR には書き込まない — エンジンの PR がそれらを置き換えると書き、マージ後 Dependabot が自分の PR を閉じる |
| `retro-tune` | `off` | `flow` | 1.5.0 — チェックポイントごとに、フローが自分の上限（`--max-open-prs`・`--max-human-waits`・`--every`）のうち多くても 1 つを、その区間の待ち時間の記録が示すときだけ 1 段階変え、次のチェックポイントで測って悪化していれば元に戻す（2 回戻したら以後は触らない）。`flow run` に渡したフラグが常に優先され、既定値から 2 より離れた値は適用せず、費用と安全の上限には触れない。変わるのはこのマシンのフロー記録だけ。変更はチェックポイントのコメント・`/gld flow status`・`/gld flow retro` にすべて表示され、`/gld flow tune revert` で戻せる。有効にする前に何を変えたはずかを見る: `engine.py flow tune --dry-run` |
| `delete-orphan-goldens` | `off` | `disclosure` + `allow-test-change` | 1.5.0 — この Issue が削除・変更するテストだけが名前を書いていたゴールデン（category `golden` の `verification` ルール配下のファイル、基準画像など）を、そのテストと一緒に削除できる: 開発者が `golden-orphaned` として申告し、ブランチのどの追跡ファイルもその名前（ファイル名。テストが計算する名前なら最後の `_`・`-` までの語幹 — エンジンの作業文書 `docs/specs/` は除く）を含まず、base ではそのテストファイルだけが含んでいたことをエンジンが確かめると、`verification-frozen` は失敗ではなく削除を記録する。PR の申告行に削除したゴールデンの一覧とその根拠が出て、done-gate のリーダーが根拠を判定する。ほかでまだ名前が使われているゴールデン、内容を変えたゴールデン、CI・runner・比較設定は従来どおり（それらは `allow-config-change` の範囲） |
| `flow-aftercare` | `off` | `flow` | 1.5.6 — フローの PR を開いた後の後始末: `flow run` が動いている間、10 分ごとにその PR を読む（1 回に GitHub の読み取り 40 回まで）。マージされたのに GitHub が Issue を閉じなかった場合（PR の対象がデフォルトブランチでない、`Closes` 行が消された）は completed で閉じ、理由のコメントを 1 つ — 人が開き直した Issue には触れず、2 度は閉じない。閉じた Issue の `guild:ready`・`guild:needs-human`・ステップのラベルを外す。マージ・変更要求のレビュー・新しいレビューコメント・CI の失敗・人の回答待ち・（1.5.13）先行を 7 日以上待っている Issue（`prerequisite-wait` — 期限切れも自動解除もない）を、フローのトラッカーへのコメント 1 つと macOS の通知 1 つで知らせる。push・マージ・PR の対象変更・ブランチ削除はしない、sprint は変わらない。`engine.py flow facts`・ダッシュボードのフローのページで見る |
| `board-cards` | `on` | — | 1.5.7 — スプリントボードが設定されていれば（`/gld sprint board --setup`。なければ何もしない）`sprint run` と `flow run` がそのボードの Issue カードを動かす: 開始で `In progress`、人を待って止まるか失敗すると `Blocked` と `Needs human` のトークン、PR が開くと `In review`、PR がマージされる（10 分に 1 回まで、1 回に PR 10 件）か Issue が閉じると `Done`。書くのはボードの列フィールドと `Needs human` だけ（Guild が作ったプロジェクト）。ボードにないカードは追加し、2 枚は作らない。書き込みが失敗しても実行は止めず、記録して（`engine.py sprint status`・`flow facts`）次の機会に再試行（3 回まで）。ボードがあっても `false` で切る |
| `triage-auto` | `off` | `triage` | 1.5.7 — 新しいフォローアップ Issue が待っているとき、トリアージ会議が自分で開く: `sprint run` の 2 つのメンバーの間（R1、次のメンバーの開始前、時間帯の中）、スプリント実行の終わり（R2 — 完了・時間帯の終わり・halt。`sprint stop` の後は開かない）、スプリント・フローの外の `/gld dev`・`/gld resume` の終わり（R3、Issue のロックを解いた後）、`flow run` のアイテムの後・次のアイテムの開始前（フローの終わりにも。`flow stop` の後は開かない）。その作業が新しいフォローアップ Issue を作ったときだけ開く — 新しいものがなければ会議もセッションもない。会議ごとにセッションの費用がかかり、上限は `triage_meeting_max_usd`（既定 $3。超えるなら会議は開かず、キューは待つ）。会議が開けなくても実行の結果は変わらない。`this-sprint` はまだ選べない（実行中のスプリントにメンバーを足さない）。無人なので書くのは決定コメントと guild ラベルだけ: `close`・`duplicate` の決定はコメントだけ残し、Issue は開いたまま人が閉じる。PR 本文も直さない（それぞれ会議の記録に withheld として残る）。オンにするには両方: `"features": {"triage": true, "triage-auto": true}`。オフなら `engine.py triage` で開く |
| `transient-infra-stop` | `on` | — | 1.5.7 — 自然に回復しうるエンジン外の障害をそのまま報告: エンジンの再試行の後も GitHub が応答しない（実行開始時の障害も）、負荷でサンドボックス（srt）がコマンドを 3 回起動できない、git のリモートが応答しない — Issue は `engine-error` ではなく `infra-stop` で止まり、何が失敗したかが書かれる。それで終わったスプリント・フローは `infra-stop` で halt（エンジンのインシデント記録なし）。答え方は同じ: 応答が戻ったら `/gld resume N`（rerun）。`false` なら `engine-error` に戻る |
| `prerequisite-wait` | `off` | — | 1.5.7 — 分析が `prerequisite: open — #N` と書いた（または Issue 本文の `Depends on` 行が #N を指す）うえ、名前の挙がったこのリポジトリの Issue・PR がすべてまだ開いていて plan gate が止まるとき、誰にも聞かずに `prerequisite-wait` として待つ（`guild:needs-human` ラベルなし、人の待ち行列に入らない。`engine.py status`・feed の `stop.prerequisites`・ダッシュボードの表に出る）。誰も答えなくてよい: 答えなしの `/gld resume N`、次の `sprint run`・`flow run`・エピックのメンバーがもう一度見る（それぞれ GitHub の読み取り 1 回）— すべてマージ済み（PR がマージ、Issue が completed で閉じた）ならマージ済みの base の上で analyze からやり直す。1 つでも not planned で閉じた・PR がマージなしで閉じた・番号がないなら、これまでどおり plan gate は人へ。人はこれまでどおり plan gate として答えてもよい（`plan`、`rerun`、`close-as-decided`、`escalate`）。オフならこれまでどおり plan gate がリーダー・人に聞く |
| `plan-decision-reuse` | `off` | — | 1.5.7 — plan-gate で決めたことを二度聞かない: 人が plan-gate に `plan` で答えた後、同じ Issue で plan-gate がまた来て（`analyze` の再実行、PR レビュー、`/gld rollback` の後の新しい `/gld dev`）、新しい分析の type が同じで risk の種類と受け入れ基準がそのとき決めたものと同じかその一部なら（基準は文面で比べる — 変わった・増えた基準、新しい risk の種類、別の type ならもう一度聞く）、risk-high の停止を人に送らず、その決定（note・テンプレート・`--add` のステップ — リーダーは守る）を渡してリーダーを呼ぶ。リーダーは `rerun analyze`・escalate はできるが Issue を閉じることはできない。エンジンログに `human-decision-reused` |
| `plan-notes-to-done-gate` | `off` | — | 1.5.7 — plan-gate で決めた先送りを done-gate で二度聞かない: 人が plan-gate に `plan` で答え、note に受け入れ基準を書くと（`AC #2 は後続 Issue へ`）、エンジンはその AC 番号を基準の文面と一緒に記録する。done-gate のリーダーはその note を見て、note が先送りした基準なら `unmet` のまま approve できる — note が名前を挙げた AC で、その後文面が変わっていないものだけ、ほかの AC は不可。エンジンはそれらの基準で後続 Issue を一つ開き、PR の AC 節にこの PR には含まれないと書く。オフなら未達の基準は従来どおり rerun か人への質問 |
| `bug-route` | `on` | `disclosure` + `risk-to-leader` | 1.5.7 — プロダクションコードを変えないバグ修正は `bug` ではなく `repro-red` のないテンプレートで計画する: `changes: tests-only`（既存のテストだけが変わる — テスト自身の待ち・分離・順序、古い期待値）は既存のテストを安全網とする `refactor`、`docs-only`・`config-only`（`stage-select` と併用）は `feature`。欠陥がテストファイルそのものなら、bug テンプレートの再現ファイルが修正するファイルそのもので、`repro-red` は修正の後に赤になりえない（以前は人の `rerun analyze` で終わっていた）。developer は `fix-without-repro`（と変えたテスト）を申告し、PR がそれを示す。リポジトリでその列のテンプレートを動かせなければ以前どおり `bug`。`false` で `bug` のまま |
| `additive-schema` | `off` | — | 1.5.7 — 追加だけのスキーマ変更（新しいテーブル・カラム。既存のものは変えず、消さず、名前も変えない。マイグレーションのテストがある）は `data-migration` のように人で止まらず、リーダーが計画する: 分析が `risk_kinds: additive-schema` と `## Schema change` 節（マイグレーションファイル、追加するもの、マイグレーションのテスト — 期待するマイグレーション diff についての分析の根拠）を書き、リーダーの計画は `data-design`・`data-review` を加えなければならない（なければエンジンが拒否。カタログで両方使えなければリスクは人のまま）。PR はレビュー一覧の先頭にスキーマ変更を置く。エンジンは分析の言葉を確かめる: ブランチの diff がテーブル・カラムを消す・名前を変える・変更する、名前の挙がったマイグレーションで行を書き換える、テーブル定義を消すときは、戻しにくい変更（`destructive-migration`、ファイルと行）として人で止まる — 誤検出は `continue` で答える。バイナリの DB ファイルは読まない。有効化: `"features": {"additive-schema": true}` |
| `test-change-reuse` | `off` | — | 1.5.8 — `/gld rollback` の後に `--allow-test-change` を聞き直しません: 同じ Issue の新しい `/gld dev` が base の検証ファイルを再び変え、`verification-frozen` チェックに引っかかるファイルがすべてロールバック前にあなたが許可したファイルで、base のファイル内容もそのときと同じなら（同じファイルか減った場合）、エンジンが許可を引き継ぎます — ログに `human-decision-reused`（kind `test-change`）が残り、PR が誰の決定を引き継いだかを書きます。許可していないファイル、削除・名前の変更、その後 base で変わったファイルは従来どおり止まります。スイッチが on のときに出した許可だけが対象です（エンジンがそのとき各ファイルの base 内容を一緒に残す） |
| `done-approval-reuse` | `off` | — | 1.5.8 — PR レビューの後に done-gate の `approve` を聞き直しません: done gate であなたが承認し `--pr-review` を回した後に done gate が再び来たとき、分析（種別・リスク・リスクの種類・すべての受け入れ基準の文言）が同じで、新しい plan も不可逆変更の検出もなければ、done-gate リーダーがあなたの承認（note と承認した HEAD）とその後に変わったファイルを受け取り、あなたの根拠で承認できます — `unmet` のまま残せるのは、そのときあなたが見送った基準だけです。ログに `human-decision-reused`（kind `done-gate-approve`）が残り、PR の AC 節がその基準を書きます。レビューを超える変更はリーダーが別に判断します（rerun、またはその新しい点だけを質問）。スイッチが on のときに出した承認だけが対象です |
| `worktree-cleanup` | `on` | — | 1.5.9 — エンジンの Issue ワークツリー（チェックアウトの隣の `.gld-<repo>-<N>`）を作業が終わったら削除し、溜まり続けないようにします: `flow-aftercare` が on なら、flow はマージされた、またはマージなしで閉じられたのを見た PR のワークツリーを削除し、retro の `records prune` は整理するメンバーのワークツリーを削除します。git が失うものがなく（未コミットの変更・未追跡ファイルなし — 無視ファイルは問題なし）、その Issue でエンジンが動いておらず、エンジン自身のパスとブランチ `gld/<N>` で、GitHub にないコミットがないワークツリーだけが対象です（そういうワークツリーは残し、flow が知らせます） — あなたが作ったワークツリーには決して触れません。消えるのはフォルダーと git の登録だけで、ブランチ `gld/<N>` は常に残るため `git worktree add ../.gld-<repo>-<N> gld/<N>` で戻せます。`engine.py records worktrees --checkout .` がエンジンのワークツリーごとにどうなるか（14 日以上動きがなく開いた PR がないものも）を示し、`--apply` と `--pick` で選んだものだけを削除します。`false` なら以前どおりすべての Issue ワークツリーを残します |
| `local-test-cases` | `off` | — | 1.5.11 — エンジンの test-cases セッションを、このマシンのローカルモデル（Ollama、ループバック。`engine.py llm setup --review --steps …,test-cases` のスモークを num_ctx 64k 前後で通過していること）がまず担当します: 推定入力が `review.size_ratio` × num_ctx 以内で、マシンの heavy-run ロックがすぐ取れるときだけ — そうでなければ、サーバーがなければ、すぐ Claude のセッション。context overflow・runaway・自身の 15 分上限・無出力・結果なし・文書なし・`ac-coverage` チェック失敗なら、ローカルが書いたものを元に戻し、同じ試行の中で Claude のセッションが動きます — 質問なし、試行数は増えない。`/gld status`・digest 台帳・`metrics` がローカルの成功・代替の数と理由を数えます（`commands/engine/llm.md`）。レビューの席は Claude のまま |

**オフにするには。** 1.2.0 は表で `code-comments` より上の `on` の 8 つを、1.3.0 は `code-comments`・`test-files-not-irreversible`・`evidence-facts` も既定でオンにする。設定に書かないスイッチは既定に従う。`.claude/guild/config.json` に `false` を書いて PR でコミットする: `"features": {"delta-review": false}`。エンジンは既定ブランチのファイルを読むので、マージ後の次の実行から効く。

### サンドボックスの例外

エンジンの実行（リポジトリの名前付きコマンド）はサンドボックス内で走る。リポジトリはコマンドに必要なものを `.claude/guild/config.json` の `sandbox_exceptions` で開く — 人が書き、人がマージする。エンジンはベースコミットのファイルだけを読むので、ブランチが自分で開くことはできない。なければ閉じたまま。判定ロールには渡さない。

| 例外 | 開くもの | 対象 |
|---|---|---|
| `allow_hosts` | `registry_hosts` 以外のこれらのネットワークホスト | 実行、developer |
| `allow_write` | これらのフォルダーへの書き込み（`{user_tmp}` = macOS のユーザー一時フォルダー） | 実行、developer |
| `allow_local_binding` | ローカルポートのサーバーと、このマシンへの接続 | 実行、developer |
| `weaker_network_isolation` | macOS の信頼サービス（一部ツールの TLS） | 実行、developer |
| `browser` | 1.4.2、macOS — `e2e` コマンド用の Chromium: `playwright-chromium@<バージョン>`、リポジトリが使う Playwright の正確なバージョン。`allow_local_binding` が必要 | `commands.e2e` の実行のみ |

**e2e ブラウザ（1.4.2）。** macOS ではサンドボックス内で Chromium が起動しない。`browser` を書くと、エンジンが `e2e` コマンドを走らせるたびに横で Chromium を起動し、実行とともに終わらせる。コマンド自体はほかのコマンドと同じサンドボックス内のままで、Playwright のテストランナーがそのブラウザに接続する（`PW_TEST_CONNECT_WS_ENDPOINT` — リポジトリのファイルは変わらない）。ブラウザは専用の境界を持つ: 外部ホストなし、書ける一時フォルダーは一つだけのサンドボックスプロファイルに、Chromium が登録する Mach 名のための固定ルール二行。ブラウザを起動する Playwright は**人が**マシンとバージョンごとに一度インストールしたもので、ロールが変えられるリポジトリの `node_modules` は使わない:

```bash
npm install --prefix ~/.gld/playwright/1.59.1 --ignore-scripts playwright-core@1.59.1
node ~/.gld/playwright/1.59.1/node_modules/playwright-core/cli.js install chromium-headless-shell
```

```json
"commands": {"e2e": {"cmd": "pnpm build:e2e && pnpm test:e2e", "collects": ["e2e/**/*.spec.ts"]}},
"sandbox_exceptions": {"allow_local_binding": true, "browser": "playwright-chromium@1.59.1"}
```

- これで `e2e` はローカルで確認される: `not_checked_locally` からその項目を外し、`.claude/guild/procedures/*.yaml` に `e2e` ステップを置き（なければ足し）、先にデフォルトブランチでそのコマンドを緑にする — ベースチェックが走らせる（`engine.py base-check`）。`e2e-evidence` をオンにすると `collects` 内の再現もエンジンが走らせる。
- ページは外部ホスト（Web フォント、解析）に届かない。「コンソールエラー 0」を確かめるテストは、その要求を止めるか置き換える。外部ホストに左右される失敗（Web フォントの到着でレイアウトが動く場合）はここでは現れない — そのときの緑は証明にならない。
- Chromium のみ。Playwright 設定の `launchOptions`（引数、channel、headed）はすでに動いているブラウザには効かない。環境変数を捨てるコマンド（turbo の strict モード）はこの変数を渡す必要がある。
- リポジトリが Playwright を上げるときは、同じ PR でこのバージョンも変える。1.4.2 より前のエンジンはこのキーを拒否する。

**サンドボックスにまだできないこと（1.4.3）。** ロールのセッションではブラウザが起動しない: Chrome・Playwright を動かすリポジトリのスクリプト（SVG のラスター化、スクリーンショット、OG 画像）はそこでは走らない。plan-gate のリーダーがこの事実を受け取り、ロールがその作業に出会う前にその部分の行き先を決める — エンジンが走らせる e2e テスト（上の `browser` があるとき）、登録済みの `outside_checks`、または人が行う手動チェックリスト。またレビューはすべての変更ファイルを開けるわけではない: git がバイナリと見なすファイル（画像・フォント）は監査の `reviewed` 必須リストから外れ、開けなかったものは PR 本文の「엔진 밖에서 사람이 확인할 것」に人のチェックボックスとして残る — エンジンはそのために止まらない。

### リポジトリごとの契約上書き（1.4.0、`repo-contracts`）

リポジトリがエンジンのステップの動かし方を変えるのは **差分一枚** だけ — `.claude/guild/contracts/overrides.json` と
それが指すテキスト: あるステップのタスク文に足す一文、ステップに加える check・読む文書、ステージ選択が常に残すステップ、
引き下げる上限、リポジトリ独自の方法。プラグインの許可リスト内での追加・強化のみで、削除・置換・引き上げはない（緩める
のはプラグインの既定値、人の判断）。ファイルは人がマージする `/gld evolve` の PR（提案の種類 `override`）でのみ入り、
スイッチが on ならエンジンが Issue ごとに base で読み、不正なファイルなら開始を拒否し、Issue・セッションが何で動いたかを
残す（state、brief、digest `ov`、作業ログ、`feed issue`）。`engine.py contracts check` がファイルの状態 — `current`、
プラグイン更新後の `stale`（適用は続く）、`redundant`、`unknown-target`、`invalid` — とプラグインからずれた手順・
ロールプロファイルのコピーを示し、`/gld update` がそれを報告し、`engine.py contracts report` が項目ごとの到達範囲を示す。
リプレイ（`--variant override --override FILE`）と評価セット（`--override FILE`）で提案前に試せる。詳細:
`skills/gld/commands/engine/contracts.md`。

### Feed v1（ツール向け）とダッシュボード

`engine.py feed snapshot | issue | review | sprint | watch` はエンジンの記録を約束された一つの形 **feed v1**
（`skills/gld/engine/data/feed/v1-fields.json`、`schemas/feed-v1-*.schema.json`）の JSON で出力する。読み取り専用、
ネットワーク・セッションなし。`engine.py dashboard build | watch | path` はそれから `~/.gld/dashboard/` に静的 HTML を
描く（サーバー・JavaScript なし）— `/gld dashboard` が開く。`status --json` は約束の**外**。外部ツールは feed を読む
（`commands/engine/feed.md`）。

- **約束**（1.3.0 の公開から。1.3.0-dev の間はフィールドが変わりうる）: エンベロープ（`schema` "gld-feed"、`version`、
  `minor`、`kind`、`generated_at`、`engine`、`cursor`、`text`、`problems`、`data`）、全フィールドの名前と型、閉じた値の
  リスト（`kind`、ボード `column`、試行 `state`、レビュー受信箱 `why`）、コマンド・引数名、終了コード（0 · 2 引数
  エラー · 4 拒否）。フィールド・kind の追加は `minor` だけを上げる — 知らないフィールドは無視し、開いた値リスト
  （ステップ id・reason コード・ロール・イベント・テンプレート）の知らない値はそのまま表示する。壊れる変更は
  `version` を上げ、1 minor の間 `--schema 1` で古い形も出す。約束外: テキストフィールドの内容、`problems[].detail` の
  文、配列の順序（Issue は新しい順・ステップは state の順のみ約束）。
- **記録の外に出ないもの:** 絶対パス（`$GLD`・`$RECORDS`・`~` に置換）、remote URL、セッション・コメント id、ロールの
  指示文、settings・サンドボックスのファイル、stop・リーダーのノート、人の回答本文、セキュリティ発見の本文（件数のみ）。
  テキストは秘匿化し長さを切る。
- **private リポジトリ:** feed は印を付ける（`repos[].private`）がタイトル・ノートはテキストフィールドに残る。**feed の
  出力がこのマシンを離れるときは必ず `--no-text`**（テキストフィールドはすべて null）、ダッシュボードのフォルダは共有しない。
- **ポーリング:** `feed snapshot --changed-since <cursor>` はその出力以降に変わったものだけ、`feed watch` は JSON 行
  （スナップショット、次に変更分）を出す。

### ローカルモデル（任意、1.3.0）

このマシンのローカルモデル（Ollama、ループバックのみ — 既定 `qwen4:35b-a3b-q4_K_M`。プラグインはどちらもインストールしない
ので `ollama pull …` は自分で）が、**エンジン記録のテキストフィールド**を人向けに要約・分類する: ダッシュボードの Issue
ページの経緯、赤い実行の失敗の種類（`lint`、`doc-lint` … — ルールが先、モデルはルールが `unknown` のものだけ）、`metrics`
の未分類停止の分類ヒント、`evolve signals` の人のレビュー指摘の種類、スプリントの経緯。判定・ルーティング・GitHub への
書き込み・ロールの指示文には**決して**使わない: エンジンの実行はモデルを待たず、呼ばず、読まない。モデルが止まっていても
間違っていても、エンジンの動作はバイト単位で同じ。

- **スイッチは両方オン:** リポジトリの `features.local-llm`（既定オフ）と、このマシンの `~/.gld/llm.json`（`engine.py
  llm setup` がモデルを確かめてから書く。ファイルなし = オフ）。`GLD_LLM=off` で一度にすべてオフ。オフなら画面も出力も従来どおり。
- **検査を通ったものだけ表示:** 答えは閉じた値か、検査を通った短い文（数字・`#N` は入力にあるものだけ、結末の語は禁止 —
  状態は記録のヘッド行が示す、引用行は一字一句そのまま）。失敗は代替経路（ヘッド行、ルールの種類、ヒントなし）— 即時の
  再試行も Claude による代替もない。
- **重い作業:** 一度に一束、エンジン・スプリントが動いていないときだけ（mode `idle`）、ほかのモデルが載っていればしない、
  重い作業のロックは一度だけ試して最大 90 秒・6 回まで保持し、終わればモデルを下ろす。`engine.py llm worker` が続けて処理する
  （ダッシュボードの watcher が起動）。答えは `~/.gld/llm/`（0600）にだけ置き、記録には書かない。
- `engine.py llm status | setup | run | worker | eval | eval-set` — `skills/gld/commands/engine/llm.md`。

### watch — エンジン自身の繰り返す問題（1.4.0）

`/gld watch` は Guild 自体を改善するセッション向けです。`engine.py watch scan` はエンジンがすでに持つ記録 — インシデント、
Issue ごとの停止・試行・コスト、人の再実行、エンジン提案箱 — を**モデルなしで**読み、同じ場所の同じ問題を 1 つの発見に
まとめ（`w:<sha12>`、`~/.gld/watch/findings.jsonl`）、その場所の最後の修正の後に 2 回起きると上げます。`watch wait` は
バックグラウンドで動き、新しい発見が上がったときだけ終わるので、待つ間セッションは何も使いません。`watch next` は発見の
種類ごとに許された次の行動を計算します — L0 調整役のシャドー判定（`watch mark`、`watch report`: 精度・再現率）、L1
提案書、L2 エンジン開発リポジトリでの実験草案 — 段階は成功率でのみ上がり、evolve を始めたりエンジンを変えたりしません。
リポジトリの環境の問題（デフォルトブランチの赤、不安定なテスト）はそのリポジトリのもの: `features.watch-issues` を
オンにすると `watch file-issue` がそこに `guild:watch` Issue を 1 件開きます。呼び出し: `skills/gld/commands/engine/watch.md`。

### コード健全性と方法論の統計 (1.4.0)

エンジンがリポジトリの**コード健全性**を自分で測る — 外部ツール・モデルセッションなし — そしてリポジトリではなく
エンジンホームに置く（`skills/gld/commands/engine/health.md`）:

- `engine.py health scan --repo O/N --git DIR` — 既定ラインのコミットを一度測る（数秒）: 製品ファイルごとに長い関数・
  ネスト・重複行、90 日の変更・fix 頻度、テストとのつながり、import グラフと循環、ホットスポットのスコア。
  `health show` · `health trend`（最新と 30〜90 日前の中央値の比較）は残したものを読む。
- `engine.py health candidates --repo O/N --github` — リファクタ・安全網 Issue の候補をスコア順に、今の上限で許される
  数と共に（オープン 2・サイクルごと 1・30 日 4・直近に開始した 10 件中 2・同じフォルダの冷却 60/90 日）。読み取りのみ。
- `engine.py metrics methods` — エンジン記録からテンプレート × ステップごとの再試行率・差し戻し・コスト比・指摘→変更・
  漏れと、削除・追加の候補。二つのリポジトリで同じ印が出ればリポジトリではなくエンジンの問題とみなす。
- スイッチ二つ、どちらもオフ: `health-facts` はリーダー（計画・完了ゲート）と設計作成ロールに事実を渡す — 停止・質問
  なし。`health-propose` は健全性 Issue の草案を作り、スプリントの refactor slot が候補から草案を書けるようにする
  （Issue は `evolve issues` の仕組みで開く、`--dry-run` は報告のみ）。健全性 PR のマージは常に人が行い、マージせずに閉じた健全性 Issue の
  フォルダは 90 日冷却される。
- **運用:** マージがいくつか溜まったら（スプリントの retro、フローの N 件ごと）`health scan`、その場で `health trend`、
  `/gld evolve` の前に `metrics methods` を見る。`health-facts` は一つのリポジトリで 5 Issue 試してから次へ。記録された
  計画・完了ゲートを事実入りで再実行: `engine.py replay run --variant health`（有料、そのセッション時点の事実のみ —
  それ以降のものはない）。

## ライセンス

MIT
