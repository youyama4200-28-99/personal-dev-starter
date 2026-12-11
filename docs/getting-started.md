# 新しいアプリを作る

1. [GitHub のテンプレート作成手順](https://docs.github.com/ja/repositories/creating-and-managing-repositories/creating-a-repository-from-a-template) に沿い、テンプレートの既定ブランチからアプリごとに非公開リポジトリを作ります。
2. GitHub で作成先の Private 表示を確認し、アプリ側の Code から URL をコピーしてクローンします。ローカルで git remote -v を確認します。
3. アプリ用クローン内で `git rev-parse --show-toplevel` を実行し、表示されたフォルダを Codex で開きます。上の階層を開いた場合は作成先をクローン内に合わせます。新しいセッションで目的・利用端末・最初の機能を伝えます。
4. 初回起動後に必要なバージョン、起動コマンド、テスト方法を README に記録します。秘密値はコミットせず、設定例にはダミー値だけを使います。

共通規約は [AGENTS.md](../AGENTS.md) にあります。端末のグローバル設定は変更しません。配布構成の検査は PowerShell 7 で `./scripts/validate.ps1` を実行します。アプリのビルドや動作試験は別途行ってください。

## 最初の依頼

- 仕様が曖昧なら `$requirements 読書記録アプリの初版の範囲と受入条件を整理してください`
- 仕様が決まったら `$project-bootstrap Python 標準ライブラリで読書記録を登録・一覧表示する CLI を作って起動してください`
- 通常の変更は「一覧を新しい順に並べてください」のように依頼します。
- 追加確認には `$verification 登録後に再起動しても記録が残るか確認してください`
