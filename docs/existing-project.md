# 既存アプリへの追加と更新

信頼できるタグを指定し、スターターを対象アプリとは別のフォルダーにクローンします。PowerShell 7 でスターターのルートを開き、対象パスがアプリの Git ルートを指していることと、作業差分を確認します。

```powershell
$target = '../my-app'
git -C $target rev-parse --show-toplevel
git -C $target status --short
./scripts/validate.ps1
./scripts/import-skills.ps1 -TargetPath $target
```

追加予定と競合を確認してから適用します。

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Apply
./scripts/import-skills.ps1 -TargetPath $target
git -C $target status --short
```

既定は一覧表示のみです。`-Skills` を省略した標準導入では、選定役を含む6件と、対象に `AGENTS.md` がない場合は共通規約を追加します。内容が異なる既存スキルは一式が保留されます。出典一覧とライセンスも導入の対象で、これらが競合した場合は処理が停止します。配布元一覧の `local` はスターター内の位置です。

`validate.ps1` はスターターの構成を検査します。標準導入の結果は適用後の一覧と対象アプリの差分で確認し、新しい Codex セッションで使うスキルを明示します。

## 選定役だけを追加する

対象にスクリプトがない場合も、対応する配布版のルートから実行します。既存案件への自動配信はありません。

```powershell
$target = '../my-app'
./scripts/validate.ps1
./scripts/import-skills.ps1 -TargetPath $target -Skills skill-selector
./scripts/import-skills.ps1 -TargetPath $target -Skills skill-selector -Apply
./scripts/import-skills.ps1 -TargetPath $target -Skills skill-selector
git -C $target status --short
```

再表示で本文・設定・カタログが同一と確認できたら、対象で新しいセッションを開き `$skill-selector 現在のプロジェクトを調査し、次の作業に使うスキルを提案してください` と依頼します。配布版の検査だけでは別フォルダへの導入は確認できません。既存の規約や個別スキルの設定は保持されます。

## 任意スキル

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Skills systematic-debugging,code-review
./scripts/import-skills.ps1 -TargetPath $target -Skills systematic-debugging,code-review -Apply
```

指定したスキルのみを対象にします。テンプレートから作ったアプリ内で任意スキルを有効にする場合は対象を `.` にします。新しいセッションで `$systematic-debugging` または `$code-review` を明示します。

開発ループは `./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Apply` で追加します。終了時に使う知見抽出も同時に導入します。候補の比較評価が必要になった段階で `-Skills skill-evaluation` を指定します。

## 更新

更新に使うスターターのルートから、上と同じプレビューを実行します。既存ファイルに競合があれば、アプリ固有の変更を保って必要な差分を手動で取り込みます。以下の `git diff --no-index` では、アプリ側の行が `-`、スターター側の行が `+` です。終了コード1は差分あり、0は差分なしを示します。出典を更新する場合は、既存の固定版、ライセンス、改変履歴も確認してください。

### 判断規則と承認例の手順を取り込む

v1.2.0 から更新するときは、次の3件のうち導入済みの本文を比較します。スターターのルートで `$target` にアプリのGitルートを指定して実行してください。読み取りだけで変更は加えません。

```powershell
foreach ($name in 'requirements', 'verification', 'code-review') {
    $installed = Join-Path $target ".agents/skills/$name/SKILL.md"
    if (Test-Path -LiteralPath $installed -PathType Leaf) {
        $source = if ($name -eq 'code-review') { 'optional-skills' } else { '.agents/skills' }
        git diff --no-index -- $installed "$source/$name/SKILL.md"
    }
}
```

競合したスキルは `-Apply` でも一式が保留されます。アプリ固有の変更を残し、同等の記載がない箇所だけを手動で統合します。

| 導入済みのスキル | 取り込む内容 |
| --- | --- |
| `requirements` | 重要な判断では規則と承認例を並べ、未承認の提案や適用範囲を区別する。 |
| `verification` | 承認例に加えて別の境界入力を確認し、有効な検査結果を再利用する。 |
| `code-review` | 実装とテストが同じ誤読を共有していないか点検する。未導入なら更新不要。 |

この更新で `AGENTS.md` や起動設定の変更は不要です。比較を再実行して意図した差分だけが残ることを確認し、新しいCodexセッションで[利用例](skill-usage-guide.md#重要な判断を具体例で確かめる)を試します。以下は以前の版から更新する場合の手順です。

### 共通規約を手動で統合する

既存の `AGENTS.md` がある場合、スターターのルートで次の差分を確認します。

```powershell
git diff --no-index -- (Join-Path $target 'AGENTS.md') ./AGENTS.md
```

必要なら [低コストモデルで実装するとき](../AGENTS.md#低コストモデルで実装するとき) の節を対象側へ取り込みます。既存の実装、検証、委譲、承認の規約を読み、重複や食い違いがあれば統合先の文言を調整してください。指針を特定の依頼にだけ適用する方法は [利用例](skill-usage-guide.md#低コストモデルに既存データを扱う実装を頼む)を参照してください。

### 導入済みの verification を手動で更新する

`$verification` を導入済みの場合は、本文と Codex 設定の差分を確認します。

```powershell
$verification = '.agents/skills/verification'
git diff --no-index -- (Join-Path $target "$verification/SKILL.md") "$verification/SKILL.md"
git diff --no-index -- (Join-Path $target "$verification/agents/openai.yaml") "$verification/agents/openai.yaml"
```

対象アプリの `SKILL.md` の「実施と判定」で、条件ごとの結果報告を定める箇所に次の一文を加えます。同等の記載があればその記載を利用します。

> 複数の受入条件がある場合は、各条件を検査結果と対応付け、既存検査で確認できない条件を明示する。

配布版と同じ明示指定にするには、`agents/openai.yaml` の `policy` 配下で `allow_implicit_invocation` を `false` にします。既存の表示設定なども確認してください。アプリ独自の変更を残すと再実行時も競合が表示されます。意図した差分だけが残っていることを確認し、新しい Codex セッションで [受入条件の再確認例](skill-usage-guide.md#標準6件)を試します。

`$verification` をまだ導入していない場合は、スターターのルートで `./scripts/import-skills.ps1 -TargetPath $target -Skills verification` をプレビューし、内容を確認して `-Apply` を付けて適用します。
