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
./scripts/validate.ps1 -TargetPath $target
git -C $target status --short
```

既定は一覧表示のみです。`-Skills` を省略した標準導入では、選定役を含む6件と、対象に `AGENTS.md` がない場合は共通規約を追加します。内容が異なる既存スキルは一式が保留されます。出典一覧とライセンスも導入の対象で、これらが競合した場合は処理が停止します。配布元一覧の `local` はスターター内の位置です。

## 導入結果の読み方

`validate.ps1` は配布元の構成を検査します。`-TargetPath` を付けると、指定した導入先も読み取り専用で照合します。`-Skills` の省略時は標準6件、出典、既存または新規の `AGENTS.md` の存在を確認します。個別導入の確認には、導入時と同じ `-Skills` を付けます。

| 表示 | 対応 |
| --- | --- |
| `Planned` | プレビューで追加予定のファイルを確認する |
| `Applied`・`Present` | 追加とコピー後の照合に成功、または配布版と一致。新しいセッションで使用する |
| `Missing` | 必要なファイルが不足。プレビュー後、同じ指定で再適用する |
| `Conflict` | 既存の内容が異なる。上書きせず、差分を確認して統合する |
| `Error` | エラーの対象・権限・ファイル形式を確認する |

未達が1件でもあればコマンドは失敗します。開発ループと知見抽出は組として事前検査し、どちらかに競合があれば両方を保留します。同時指定した独立のスキルは適用され得るため、失敗時にも一覧を確認してください。`-Json` は要求名ごとに `skill`、`status`、`dependencies`、`files`、`details` を返します。`-Verify` は取り込みスクリプトの読み取り専用モードです。

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Json
./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Apply -Json
./scripts/validate.ps1 -TargetPath $target -Skills development-loop -Json
```

設定は配布版の6行形式（表示名・説明・起動例と明示起動設定）を検証し、追加キー、コメント、複数文書や不正な末尾は受け付けません。独自設定を残した案件は内容が正しくても配布版との競合を表示します。改行コードだけの違いは許容します。検証で Codex の実際の起動までは確認できないため、導入後は新しいセッションで試してください。

## 選定役だけを追加する

対象にスクリプトがない場合も、対応する配布版のルートから実行します。既存案件への自動配信はありません。

```powershell
$target = '../my-app'
./scripts/validate.ps1
./scripts/import-skills.ps1 -TargetPath $target -Skills skill-selector
./scripts/import-skills.ps1 -TargetPath $target -Skills skill-selector -Apply
./scripts/validate.ps1 -TargetPath $target -Skills skill-selector
git -C $target status --short
```

本文・設定・カタログが一致したら、対象で新しいセッションを開き `$skill-selector 現在のプロジェクトを調査し、次の作業に使うスキルを提案してください` と依頼します。既存の規約や個別スキルの設定は保持されます。

## 任意スキル

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Skills systematic-debugging,code-review
./scripts/import-skills.ps1 -TargetPath $target -Skills systematic-debugging,code-review -Apply
```

指定したスキルのみを対象にします。テンプレートから作ったアプリ内で任意スキルを有効にする場合は対象を `.` にします。新しいセッションで `$systematic-debugging` または `$code-review` を明示します。

開発ループは `./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Apply` で追加します。終了時に使う知見抽出も同時に導入します。候補の比較評価が必要になった段階で `-Skills skill-evaluation` を指定します。

### 機能追加と選定役の更新

旧版の取り込みスクリプトは新しい名前を受け付けません。**新しいスターター側**で `$target` をアプリのルートに設定して実行します。選定役を使わず単独で導入できます。

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Skills feature-development
# 追加予定と競合を確認してから適用
./scripts/import-skills.ps1 -TargetPath $target -Skills feature-development -Apply
./scripts/validate.ps1 -TargetPath $target -Skills feature-development
git -C $target status --short
```

再表示で本体の `SKILL.md` と `agents/openai.yaml` が同一か確認します。既存内容が異なるとスキル全体が保留されます。アプリ固有の変更を残し、差分を確認して手動で統合してください。反復も必要なら上のスキル指定を `-Skills feature-development,development-loop` に置き換えます。

旧版の `$skill-selector` からも選べるようにする場合は、次の2ファイルを比較します。既存の選定役は自動更新されません。

```powershell
$selector = '.agents/skills/skill-selector'
git diff --no-index -- (Join-Path $target "$selector/SKILL.md") "$selector/SKILL.md"
git diff --no-index -- (Join-Path $target "$selector/references/catalog.json") "$selector/references/catalog.json"
```

アプリ固有の選定条件を保って機能変更の選定規則とカタログの1項目を一緒に取り込みます。選定役がなければ `-Skills skill-selector` でプレビュー後に適用します。テンプレート自体を更新して使う場合は、任意スキルの配布元と `scripts/import-skills.ps1`、`scripts/validate.ps1` も同じ版に揃えます。アプリ側で新しいセッションを開き、[依頼例](skill-usage-guide.md#既存アプリの機能を変える)を試します。

## 更新

v1.4.0 では `scripts/import-skills.ps1`、`scripts/validate.ps1` と `scripts/skill-format.ps1` を同じ版で使用してください。以前の開発ループを導入済みなら、`optional-skills/development-loop/SKILL.md` と対象の `.agents/skills/development-loop/SKILL.md` を比較し、初回0回・停滞の数え方・検査の証拠に関する変更を反映します。任意ハーネスはスキル導入時に有効化されません。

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
