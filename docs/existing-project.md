# 既存アプリへの追加と更新

信頼できるテンプレートのタグを別フォルダにクローンします。PowerShell 7 でそのルートを開き、対象アプリの作業差分を確認してから実行します。

```powershell
$target = '../my-app'
git -C $target status --short
./scripts/import-skills.ps1 -TargetPath $target
./scripts/import-skills.ps1 -TargetPath $target -Apply
git -C $target status --short
```

既定は一覧表示のみです。-Apply で標準5件と共通規約の不足分を追加します。既存 AGENTS.md は手動統合します。既存スキルと内容が異なる場合はそのスキル全体を保留します。出典とライセンスも一緒に追加し、内容が競合したら導入を止めます。配布元一覧の local はテンプレート上の位置です。

## 任意スキル

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Skills systematic-debugging,code-review
./scripts/import-skills.ps1 -TargetPath $target -Skills systematic-debugging,code-review -Apply
```

指定したスキルのみを対象にします。テンプレートから作ったアプリ内で任意スキルを有効にする場合は対象を `.` にします。新しいセッションで `$systematic-debugging` または `$code-review` を明示します。

開発ループは `./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Apply` で追加します。終了時に使う知見抽出も同時に導入します。候補の比較評価が必要になった段階で `-Skills skill-evaluation` を指定します。

## 更新

新しいタグのテンプレートから同じ一覧表示を再実行します。既存ファイルの差分は `git diff --no-index -- <配布元ファイル> <導入済みファイル>` で確認し、必要な変更を手動で統合します。出典の更新では導入済みの改変履歴も残します。自動同期、削除、コミット、送信は行いません。
