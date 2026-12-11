# Personal Dev Starter

個人用のアプリ開発テンプレートです。GitHub の **Use this template → Create a new repository** で公開範囲を **Private** にし、新しいリポジトリをクローンして Codex で開きます。初回セットアップは不要です。

通常は「一覧を新しい順に並べてください」のように依頼します。追加の手順は利用者が依頼文で明示した場合だけ使います。

アプリ用リポジトリをクローンし、その Git ルートを Codex で開きます。ターミナルで `git rev-parse --show-toplevel` を実行すると、生成先を確認できます。標準スキル5件はクローン直後から使えます。開発ループなど任意の5件は必要なものを選んで追加できます。

[新規アプリの始め方](docs/getting-started.md) · [既存アプリへの追加と更新](docs/existing-project.md) · [スキル選定の根拠](docs/skill-selection.md) · [変更履歴](CHANGELOG.md)

画面を設計するときはスマホ用の `$personal-ui-design` またはPC用の `$desktop-app-design` を指定します。両方に Anthropic の frontend-design の指針を取り込み、各フォルダーに Apache 2.0 ライセンスを同梱しています。

アプリ作成後はこの README にアプリ固有の起動・テスト手順を記載してください。派生物の出典は [配布元一覧](third-party/sources.json) と [MIT ライセンス](third-party/licenses/superpowers-MIT.txt) にあります。
