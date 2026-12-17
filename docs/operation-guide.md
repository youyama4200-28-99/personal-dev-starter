# Personal Dev Starter の使い方と運用上の注意

[README](../README.md) · [全15スキルの依頼例](skill-usage-guide.md) · [既存アプリへの導入と更新](existing-project.md) · [ハーネスの実行手順](../optional-harness/README.md)

**最初の一歩は、対象アプリの Git ルートを Codex で開き、やりたいことと完成の目安を伝えることです。** 誤字や並び順の変更なら普通の文章で十分です。手順に迷ったら次のように依頼できます。

```text
$skill-selector
Android の資格試験アプリに、間違えた問題だけを復習する機能を追加したいです。
既存の学習履歴を保ちたいです。必要な手順、導入状況、次に使う依頼文を教えてください。
```

選定役は提案までを行います。使うスキルは次の依頼で `$名前` と明示します。`AGENTS.md` は共通の作業方針、スキルは作業別の手順です。開発ループは反復の進め方を定めます。編集や承認を機械的に検査するハーネスは別途導入します。

## 1. アプリに導入する

- **新規アプリ**　GitHub の **Use this template → Create a new repository** でアプリごとに Private で作成します。作成先をクローンし、`git rev-parse --show-toplevel` で表示されるフォルダーを開きます。標準6件は導入済みです。[初回の起動まで](getting-started.md)
- **既存アプリ**　配布元をアプリとは別のフォルダーに用意します。下のコマンドは配布元のルートで PowerShell 7 から実行します。`../my-app` を対象の Git ルートに置き換えてください。

```powershell
$target = '../my-app'
git -C $target rev-parse --show-toplevel
git -C $target status --short
./scripts/validate.ps1
./scripts/import-skills.ps1 -TargetPath $target
```

対象と追加予定を確認し、競合がなく検査が成功していれば、同じ PowerShell で標準6件を適用します。

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Apply
./scripts/validate.ps1 -TargetPath $target
git -C $target status --short
```

### 継続的に開発する場合のおすすめ構成

標準6件に、機能変更、原因調査、レビュー、反復、知見抽出の5件を加えた計11件が目安です。必要なものだけでも使えます。新規テンプレート内で実行する場合は `$target = '.'` とし、既存アプリの場合は上で設定した対象を使います。

```powershell
$skills = 'feature-development','systematic-debugging','code-review','development-loop'
./scripts/import-skills.ps1 -TargetPath $target -Skills $skills
```

`development-loop` と一緒に `skill-extraction` も追加されます。プレビューで対象を確認してから適用します。

```powershell
./scripts/import-skills.ps1 -TargetPath $target -Skills $skills -Apply
./scripts/validate.ps1 -TargetPath $target -Skills $skills
git -C $target status --short
```

- `Planned` は追加予定、`Applied` は適用済み、`Present` は配布版と一致です。導入後はアプリ側で新しい Codex セッションを開いてください。
- `Missing`、`Conflict`、`Error` があれば表示内容と差分を確認します。独立した別のスキルだけが適用されている場合があります。既存の規約や独自設定は保ち、必要な変更を手動で統合します。
- `validate.ps1` が検査するのは配布・導入ファイルです。実際のスキル起動、アプリのビルド、動作は別に確かめます。配布元の更新は既存アプリへ自動反映されません。

## 2. 作業に合わせて選ぶ

| 目的 | スキル | 導入 |
|---|---|---|
| 作業の順序や不足スキルを調べる | `$skill-selector` | 標準 |
| 仕様と完成条件を決める | `$requirements` | 標準 |
| 新規プロジェクトを構築し起動する | `$project-bootstrap` | 標準 |
| スマホ・PC の画面を設計する | `$personal-ui-design`・`$desktop-app-design` | 標準 |
| 受入条件と検査結果を対応付ける | `$verification` | 標準 |
| 既存機能を拡張し、関連機能を検査する | `$feature-development` | 任意 |
| 不具合を再現して原因を調べる | `$systematic-debugging` | 任意 |
| 変更差分の欠陥や回帰を点検する | `$code-review` | 任意 |
| 実装、検証、修正を繰り返す | `$development-loop` | 任意 |
| 再利用できる知見を抽出する | `$skill-extraction` | ループに同梱して導入 |
| 改善候補の効果を比較する | `$skill-evaluation` | 任意 |
| 操作性を調べる・見た目を改善する | `$ui-design-review`・`$impeccable` | 任意 |
| ブラウザで操作を検証する | `$webapp-testing` | 任意 |

### 資格試験アプリでの依頼例

工程ごとに次の例から選びます。仕様が決まっている場合は、その段階から始めてください。

1. `$requirements 初版は問題演習と復習に絞ります。画面、保存する情報、受入条件、未決事項を整理してください。まだ実装しないでください。`
2. `$project-bootstrap 確定した要件で Android アプリを構築し、ビルドと初回起動を確認して手順を README に残してください。`
3. `$feature-development 間違えた問題だけを復習できるようにしてください。過去の履歴を維持し、対象が0件の場合も確認してください。`
4. `$systematic-debugging 復習画面から戻ると進捗が消えます。再現条件と原因を特定し、修正後も同じ手順で確認してください。`
5. `$code-review 今回の差分を、履歴消失、境界条件、検査漏れの観点でレビューしてください。修正せず重要度順に報告してください。`
6. `$verification 受入条件ごとに合格・不合格・未確認を分け、実機で確認すべき操作を示してください。`

## 3. 複数回の修正が見込まれるとき

反復には検査時間とモデル利用量がかかります。小さな修正は通常依頼、単発の機能拡張は `$feature-development` から始めます。停止条件や各回の記録が必要なら次のように依頼します。

```text
$feature-development $development-loop
学習履歴を日付と正誤で絞り込めるようにしてください。
両方の条件を併用でき、解除すると元の一覧に戻り、保存済み履歴が変わらないことが完了条件です。
編集前に既存テストを実行し、最終版で既存テスト、追加テスト、ビルドを確認してください。
既存テストを弱めず、実データには触れないでください。
修正は最大5回。同じ原因で進展がない変更が3回続いたら停止してください。
修正回数、検査結果、未確認の操作、残件を報告してください。
終了時に $skill-extraction も1回読み、知見の候補または見送り理由を報告してください。
```

初回検査は修正0回です。変更と検証で1回と数えます。同じ状態の再検査は加算せず、以前の版に戻す変更は加算します。既定の上限は修正5回で、最終回に全条件を満たせば成功です。同じ原因で改善も新しい証拠もない変更が3回続けば停滞として止めます。判断や権限が足りない作業は保留します。

利用スキルを限定する依頼では、終了時の `$skill-extraction` も明記すると読み飛ばしを防ぎやすくなります。終了記録は `research/loop-results/`、知見の候補は `research/skill-candidates/` を確認します。書き込み制限があれば回答内で確認します。秘密値や個人データは記録から除いてください。

候補を採用する前に、必要なら別途 `$skill-evaluation` を導入し、次のように依頼します。

> $skill-evaluation 同じ課題で候補の有無を比較し、見落とし、修正回数、検査の質、時間、利用量を示してください。採否の提案までとし、登録は行わないでください。

## 4. ハーネスを試すとき

**最初は [simple サンプルの手順](../optional-harness/README.md#最初の一回) に沿って、秘密や実データを含まない使い捨ての Git で試してください。** スキルの導入だけではフックは有効になりません。

- 検証環境は Windows、PowerShell 7、npm 版 Codex CLI 0.177.4 と MXC、Python 3.13、Node.js 24、Git 2.54 です。Desktop、他 OS、他の CLI 版は未検証です。
- 既存の Codex 設定やフック、Git worktree との併用、外部依存を伴う任意のビルドには対応していません。Android ではスキルを使い、対象アプリの Gradle ビルド、テスト、Lint、画面操作を完了条件に含めます。
- 導入予定を確認してから適用し、対象プロジェクトで `/hooks` の7件と権限を確認します。移行・復元の例では、保持・削除するデータと検査内容を人が確認して承認します。実データの無人移行には使用しません。
- 対象ルートで指定検査を1本ずつ実行します。フックの `PASS` は隔離検査の結果です。直接実行の証拠も必要なら、単一ターンの CLI の未加工 JSONL をプロジェクト外に保存します。差分を確認して対象だけをステージし、pre-commit、`receipts.py`、作業ツリーとステージの再検査を行います。ログには依頼や出力が含まれるため共有しません。

### 中断と再開

同じ作業を再開する場合は、次のように冒頭の1行を独立させます。

```text
前回の作業を続行
履歴の検索機能について、未完了の条件解除テストと必要な修正を続けてください。
```

旧プロセスの終了と作業内容の一致などを確認できたときに、残り回数を引き継ぎます。別の新規依頼では回数が初期化されます。

- `STALLED`、`LIMIT_REACHED`、`ERROR` では修正を止め、残件と検査結果を確認します。
- `CONFLICT`、`UNKNOWN`、`QUARANTINED` ではロックを削除せず、旧プロセス、差分、`.git/guardrails/events.jsonl` を確認します。[撤去手順](../optional-harness/README.md#反復中断撤去)もプレビューから始めます。

## 5. 完了前の確認

- [ ] 要件ごとに、最終版で合格した検査と未確認事項を区別した。
- [ ] 実際の画面操作や再起動後の保存など、テストで判断できない動作を確認した。
- [ ] 既存データの保持、境界値、条件解除、既存機能への影響を確認した。
- [ ] Git の変更差分と新規ファイルを確認し、秘密値、ログ、不要な変更を除いた。
- [ ] 上限や停滞で止まった場合は、未達の条件と次に試すことを記録した。
