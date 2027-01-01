# Personal Dev Starter v1.4.0

**[使い方・注意点・おすすめの運用方法](docs/operation-guide.md)** ｜ 新規・既存アプリへの導入、スキルの選び方、コピーして使える依頼例、開発ループの停止条件、ハーネスの制約をまとめています。

個人用のアプリ開発テンプレートです。GitHub の **Use this template → Create a new repository** で公開範囲を **Private** にし、新しいリポジトリをクローンして Codex で開きます。初回セットアップは不要です。

通常は「一覧を新しい順に並べてください」のように依頼します。スキルは使いたいときに依頼文で `$名前` を明示します。普段の完了確認は [共通規約](AGENTS.md) に沿って行います。

アプリ用リポジトリをクローンし、その Git ルートを Codex で開きます。ターミナルで `git rev-parse --show-toplevel` を実行すると、生成先を確認できます。標準スキル6件はクローン直後から使えます。開発ループなど任意の9件は必要なものを選んで追加できます。

使う手順に迷ったら `$skill-selector Androidの資格試験アプリを作りたい。問題演習と復習に必要な手順を選んでください` と依頼します。選定役を除く14件から利用順、理由、導入状況と次の依頼例を提案します。選定だけでファイルや設定は変わりません。使うスキルは次の依頼で指定できます。

[スキル利用ガイド（全15件・組み合わせ例）](docs/skill-usage-guide.md) · [新規アプリの始め方](docs/getting-started.md) · [既存アプリへの追加と更新](docs/existing-project.md) · [スキル選定の根拠](docs/skill-selection.md) · [変更履歴](CHANGELOG.md)

画面を設計するときはスマホ用の `$personal-ui-design` またはPC用の `$desktop-app-design` を指定します。両方に Anthropic の frontend-design の指針を取り込み、各フォルダーに Apache 2.0 ライセンスを同梱しています。

## 修正と検査を繰り返す

PowerShell 7 で対象を指定します。先に追加予定を確認し、競合がなければ適用します。`development-loop` と終了時に使う `skill-extraction` を一緒に導入します。

```powershell
./scripts/import-skills.ps1 -TargetPath . -Skills development-loop
./scripts/import-skills.ps1 -TargetPath . -Skills development-loop -Apply
./scripts/validate.ps1 -TargetPath . -Skills development-loop
```

新しいセッションで `$development-loop 最大3回。検索条件を一覧とCSVに反映し、既存テストと追加テストを実行してください。` と依頼します。初回検査は修正0回です。上限・停滞に達したら、未完了の内容と検査結果を確認します。

機械的に回数や承認内容を確認する場合は、[Windows 用の任意ハーネスとサンプル](optional-harness/README.md)を参照してください。小さな検証用 Git で、未承認の編集の拒否、作業ツリーとステージの検査、中断後の続行を試せます。通常の導入でフックを有効にすることはありません。実データを使った無人運用は対象外です。

## 既存アプリに機能を追加する

一覧とCSV出力を一緒に変えるときなどは、任意の [feature-development](optional-skills/feature-development/SKILL.md) を使えます。PowerShell 7 でこの版のアプリのルートからプレビューし、追加予定と競合を確認してから適用します。

```powershell
./scripts/import-skills.ps1 -TargetPath . -Skills feature-development
./scripts/import-skills.ps1 -TargetPath . -Skills feature-development -Apply
```

新しいセッションで `$feature-development 検索に分類フィルターを追加し、一覧とCSVに同じ条件を反映してください。解除後は従来の検索結果に戻ることも確認してください。` と依頼します。[反復や仕様確認が必要な場合](docs/skill-usage-guide.md#既存アプリの機能を変える)と[旧版からの追加方法](docs/existing-project.md#機能追加と選定役の更新)も参照してください。

## 既存画面の改善・操作テスト

テンプレートから作ったアプリのGitルートで、目的に合う行を一つだけ実行します。別の既存アプリに追加するときは `-TargetPath` にそのルートを指定します。`-Apply` を省くとファイルを変更せず、追加予定・同一ファイル・競合を表示します。

| 目的 | 導入コマンド（PowerShell 7） | 新しいCodexセッションでの依頼例 |
|---|---|---|
| 入力を失う、戻れないなどの使いにくさを調べる | `./scripts/import-skills.ps1 -TargetPath . -Skills ui-design-review -Apply` | `$ui-design-review 保存に失敗した後、入力を保って再試行できるかレビューしてください。` |
| 主操作を保ちながら情報の強弱や余白を整える | `./scripts/import-skills.ps1 -TargetPath . -Skills impeccable -Apply` | `$impeccable 保存ボタンが埋もれているフォームの視覚的な優先順位を整えてください。` |
| ブラウザでユーザー操作の成否を確かめる | `./scripts/import-skills.ps1 -TargetPath . -Skills webapp-testing -Apply` | `$webapp-testing 保存が反映されることと、入力エラーを直して再送信できることを確認してください。` |

`ui-design-review` は自作です。外部由来の2件は用途を絞った改変版で、各本文に固定版と改変内容を記し、ライセンスを一緒に導入します。

アプリ作成後はこの README にアプリ固有の起動・テスト手順を記載してください。派生物の出典は [配布元一覧](third-party/sources.json) と [MIT ライセンス](third-party/licenses/superpowers-MIT.txt) にあります。

## 配布時の内容を確認する

アプリの作成や追加導入の前に、信頼できる v1.4.0 のクリーンな取得先で実行します。[配布ファイル一覧](release-manifest.json) に記録した SHA-256 と比較し、改行の CRLF は LF に揃えます。追加ファイル、欠落、内容の差を検出します。これは署名の検証ではありません。

```powershell
python -B -X utf8 ./scripts/verify-release.py
./scripts/validate.ps1
```

後日の照合用に、同じタグを持つ配布元の Git から ZIP を保存できます。`--zip` では保存した ZIP 内のファイルを照合します。下の例は `v1.4.0` タグをチェックアウトした配布元で実行してください。運用ガイドを追加した main と公開時のタグではファイル一覧が異なります。既存アプリのスキル導入状態には [導入先の検査](docs/existing-project.md#導入結果の読み方)を使います。

```powershell
git archive --format=zip --output=../starter-v1.4.0.zip v1.4.0
python -B -X utf8 ./scripts/verify-release.py --zip ../starter-v1.4.0.zip
```

### 更新前後の配布一覧を比較する

同じ版名でも登録内容が変わることがあります。新旧の `release-manifest.json` があれば、導入の前に変更範囲を確認できます。旧版の一覧が `../starter-v1.4.0/release-manifest.json` にある場合、新版のルートで Python 3.9 以降を使って実行します。

```powershell
python -B -X utf8 ./scripts/compare-manifests.py ../starter-v1.4.0/release-manifest.json ./release-manifest.json
```

JSON の `beforeVersion` と `afterVersion` に版名、`added`・`removed`・`changed` に追加・削除・登録ハッシュが変化したパス、`unchangedCount` に変化のない登録数を出します。各配列はパス順です。改名は削除と追加に分かれます。版名と登録内容が同一なら終了値 `0`、どちらかに差があれば `1`、引数や一覧に問題があれば `2` です。

入力はそれぞれ 2 MiB 以下の UTF-8（BOM 可）の通常ファイルです。`sha256-lf` 形式の小文字 16 進ハッシュを受け付けます。版名は表示可能な文字で構成し、前後に空白があると無効です。`scripts/verify-release.py` の登録が必要で、一覧自身は登録できません。登録パスは `/` 区切りの相対パスです。Windows の予約名や、大文字と小文字の違いだけで同じパスになる登録は無効です。入力が無効な場合、JSON には比較範囲 `manifest-only` と状態 `invalid-input` を出します。

この比較は一覧に登録された情報を読み取ります。取得したファイルの内容を一覧と照合する場合は `verify-release.py` を使ってください。
