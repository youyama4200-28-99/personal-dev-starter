# Personal Dev Starter

個人用のアプリ開発テンプレートです。GitHub の **Use this template → Create a new repository** で公開範囲を **Private** にし、新しいリポジトリをクローンして Codex で開きます。初回セットアップは不要です。

通常は「一覧を新しい順に並べてください」のように依頼します。スキルは使いたいときに依頼文で `$名前` を明示します。普段の完了確認は [共通規約](AGENTS.md) に沿って行います。

アプリ用リポジトリをクローンし、その Git ルートを Codex で開きます。ターミナルで `git rev-parse --show-toplevel` を実行すると、生成先を確認できます。標準スキル6件はクローン直後から使えます。開発ループなど任意の8件は必要なものを選んで追加できます。

使う手順に迷ったら `$skill-selector Androidの資格試験アプリを作りたい。問題演習と復習に必要な手順を選んでください` と依頼します。選定役を除く13件から利用順、理由、導入状況と次の依頼例を提案します。選定だけでファイルや設定は変わりません。使うスキルは次の依頼で指定できます。

[スキル利用ガイド（全14件・組み合わせ例）](docs/skill-usage-guide.md) · [新規アプリの始め方](docs/getting-started.md) · [既存アプリへの追加と更新](docs/existing-project.md) · [スキル選定の根拠](docs/skill-selection.md) · [変更履歴](CHANGELOG.md)

画面を設計するときはスマホ用の `$personal-ui-design` またはPC用の `$desktop-app-design` を指定します。両方に Anthropic の frontend-design の指針を取り込み、各フォルダーに Apache 2.0 ライセンスを同梱しています。

## 既存画面の改善・操作テスト

テンプレートから作ったアプリのGitルートで、目的に合う行を一つだけ実行します。別の既存アプリに追加するときは `-TargetPath` にそのルートを指定します。`-Apply` を省くとファイルを変更せず、追加予定・同一ファイル・競合を表示します。

| 目的 | 導入コマンド（PowerShell 7） | 新しいCodexセッションでの依頼例 |
|---|---|---|
| 入力を失う、戻れないなどの使いにくさを調べる | `./scripts/import-skills.ps1 -TargetPath . -Skills ui-design-review -Apply` | `$ui-design-review 保存に失敗した後、入力を保って再試行できるかレビューしてください。` |
| 主操作を保ちながら情報の強弱や余白を整える | `./scripts/import-skills.ps1 -TargetPath . -Skills impeccable -Apply` | `$impeccable 保存ボタンが埋もれているフォームの視覚的な優先順位を整えてください。` |
| ブラウザでユーザー操作の成否を確かめる | `./scripts/import-skills.ps1 -TargetPath . -Skills webapp-testing -Apply` | `$webapp-testing 保存が反映されることと、入力エラーを直して再送信できることを確認してください。` |

`ui-design-review` は自作です。外部由来の2件は用途を絞った改変版で、各本文に固定版と改変内容を記し、ライセンスを一緒に導入します。

アプリ作成後はこの README にアプリ固有の起動・テスト手順を記載してください。派生物の出典は [配布元一覧](third-party/sources.json) と [MIT ライセンス](third-party/licenses/superpowers-MIT.txt) にあります。
