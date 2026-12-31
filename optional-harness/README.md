# Windows で開発ループに検査を追加する

このハーネスは、**人が管理する小さな検証用 Git** にだけ明示的に導入します。通常の[開発ループ](../optional-skills/development-loop/SKILL.md)は単独で使えます。ここでは Codex の7イベントと Git の pre-commit を使い、承認前の編集、修正回数、最終版での検査を確認します。スキル導入だけではこれらの設定は作成されません。

## 使える環境と制約

- 検証環境は Windows、PowerShell 7、npm 版 Codex CLI 0.177.4 と MXC、Python 3.13、Node.js 24、Git 2.54。Python のケースにも Node.js が必要です。`codex.cmd` と同じ場所の `node_modules/@openai/codex/bin/codex.js` を使用します。デスクトップ、別 OS、別版の CLI は未検証です。
- 使い捨ての通常の Git ルートを使い、秘密や実データは置かないでください。既存の `.codex/config.toml`・`.codex/hooks.json`・pre-commit・`core.hooksPath`、リンク、Git worktree と併用できません。登録済みファイルは作業ツリー・ステージ・HEAD で一致させます。初回コミット前はステージしておきます。
- 既存テストとポリシーは事前に人が読みます。隔離検査は登録したファイルだけをコピーし、読み取り専用の MXC で実行します。モデルの直接検査はプロジェクト内で動きます。フックを無効化できるユーザーや、悪意のあるコードに対する保護は保証しません。実データの移行や無人運用の許可には使えません。

## 最初の一回

配布元のルートを PowerShell 7 で開きます。`../loop-demo` はまだ存在しない名前にします。サンプルには2倍を返す処理と既存のテストがあり、3倍を返す処理と追加テストが未実装です。

```powershell
python -B -X utf8 ./optional-harness/demo.py simple ../loop-demo
if ($LASTEXITCODE) { throw '新しいサンプルを作成できませんでした' }
$target = (Resolve-Path -LiteralPath ../loop-demo).Path
./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop
./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Apply
./scripts/validate.ps1 -TargetPath $target -Skills development-loop
./optional-harness/install-guardrails.ps1 -TargetPath $target
```

導入予定を確認します。[既定ポリシー](policy.example.json) は `test.js` を保護し、`app.js` と `change.js` を検査します。競合やエラーがあれば停止してください。次に設定を適用し、対象ルートで Codex を開きます。

```powershell
./optional-harness/install-guardrails.ps1 -TargetPath $target -Apply
if ($LASTEXITCODE) { throw '登録に失敗しました' }
codex -C $target
```

対象プロジェクトと `/hooks` で表示される内容を確認し、信頼できる場合だけ有効にして終了します。`SessionStart`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`Stop`、`Interrupt`、`SessionEnd` の7件です。各コマンドは `python -I -B .git/guardrails/gate.py hook` に [gate.py](gate.py) の SHA-256 が続きます。`.codex/config.toml` の権限と、対象内の `.git/hooks/pre-commit` も確認します。共有設定の一括許可は不要です。

**実行記録を残すとき** は、同じ PowerShell から新しい1ターンだけを実行します。CLI のログには依頼や出力が含まれ得ます。プロジェクトの外に保存し、共有しないでください。以下のモデル呼び出しには利用量が発生します。

```powershell
$trace = Join-Path ([IO.Path]::GetTempPath()) ("loop-" + [guid]::NewGuid() + ".jsonl")
$task = '$development-loop 最大3回。app.js の twice を残し、triple(x) を追加してください。change.js で triple(6) が18であることを検査。編集は apply_patch。node test.js と node change.js を別々に実行。コミットはしない。'
codex exec --ephemeral --json -C $target -c 'default_permissions="guardrails"' $task > $trace
if ($LASTEXITCODE) { throw 'CLI の終了状態を確認してください' }
git -C $target status --short
git -C $target diff -- app.js change.js
```

変更内容を確認してから、自分で対象だけをステージします。実際にコミットする前に次を実行します。

```powershell
git -C $target add -- app.js change.js
if ($LASTEXITCODE) { throw 'ステージ失敗' }
git -C $target hook run pre-commit
if ($LASTEXITCODE) { throw 'ステージの検査が未達です' }
python -B -X utf8 ./optional-harness/receipts.py $target $trace
if ($LASTEXITCODE) { throw '検査の一致を確認できません' }
./optional-harness/check-guardrails.ps1 -TargetPath $target
```

- `receipts.py` は `complete=true`、`alignment.status=agree`、`sameRevision=true` を確認すると終了値0。未達は1、対応を確認できないログ等は2です。信頼できる CLI の未加工 JSONL だけを渡します。別ターン、後続の編集、終了値の欠落は合格にしません。ターン ID のない形式では複数依頼のあるセッションを受け付けません。
- `check-guardrails.ps1` は現在の作業ツリーとステージを別々に再検査します。例では両方 `PASS / verified` が期待値です。`no-change` は変更がない状態。`approved=false` は承認不要の `operation=none` でも表示されます。
- フックの `PASS` だけでは直接実行の証拠は揃いません。対象 CLI は終了値をフックに渡さない場合があり、`unknown` と表示されます。JSONL がない対話だけの実行では一致を未確認とし、検査結果と残件を分けます。実行ログの真正性を署名で証明する機能はありません。

## 導入前に回答案を照合する（任意）

移行や復元の回答案が判断規則と合っているか、検証用 Git を作る前に [inspect-policy.py](inspect-policy.py) で確認できます。信頼できる配布元のルートから実行します。Python の標準ライブラリと同梱の [gate.py](gate.py) を使います。対象アプリ、Git、Codex は不要です。

ポリシーと、承認が必要な場合は回答案を、それぞれ 128 KiB 以下の通常の JSON ファイル（UTF-8、BOM 可）で指定します。入力ファイル自体にシンボリックリンクは使えません。最上位はオブジェクトとし、オブジェクトや配列の入れ子は最上位を含めて64段までです。同じキーやオプションを重複して指定すると、入力エラーになります。

登録先同士の重なりを調べる時間を抑えるため、この診断では `data`、`protected`、`tests`、`sources` の合計を1,024項目までとします。超えると `too-many-paths` で停止します。これらの入力制限は診断専用です。照合を通すために保護対象を削らないでください。

次の例では、旧属性と重複行を残す回答を移行ポリシーと照合します。

```powershell
python -B -X utf8 ./optional-harness/inspect-policy.py --policy ./optional-harness/examples/migrate.policy.json --answers ./optional-harness/examples/migrate.answers.json
```

出力は JSON です。`status` は `match`、`decisionRule` は `notes-retain-v1`、`directChecks` は `check.py` と `change.py` です。`expectedAnswers` は判断規則で想定する回答、`checkSha256` はその規則に対応する固定検査の照合値です。承認が不要な [simple のポリシー](policy.example.json) では `--answers` を省き、この2項目は `null` になります。

ファイルを取り違えた場合も試せます。次は意図的に復元用の回答を渡すため、終了値は 1 になります。

```powershell
python -B -X utf8 ./optional-harness/inspect-policy.py --policy ./optional-harness/examples/migrate.policy.json --answers ./optional-harness/examples/replace.answers.json
```

| 終了値 | `status` | 読み方 |
|---|---|---|
| 0 | `match` | 規則と回答が一致。または承認不要で回答の指定なし |
| 1 | `mismatch` | `problems` で見直す項目を確認。上の取り違えでは `legacy` と `duplicates` が不足し、余分な項目が3件 |
| 2 | `invalid-input` | 引数、読み取り、JSON の形式やキーの重複、ポリシーの定義を確認 |

`answers-required` は回答ファイルの指定漏れ、`unexpected-answers` は不要な指定です。`missing-answer` は項目不足、`invalid-answer` は選択肢外、`different-answer` は選択肢にはあるものの規則と異なる回答を示します。`extra-answers` は余分な項目の件数だけを示します。

**照合は承認や検査の実行を伴いません。** 対象のファイル、配置先、登録状態、作業ツリーやステージは調べません。検査名が出力に含まれるため、共有前に内容を確認してください。本人の判断と規則が違う場合は、回答を機械的に書き換えずに止めます。次の手順で導入時の表示と実際の検査内容を確認し、承認は人が別途行います。

## 承認付きの例を試す

`simple` と別の新規ディレクトリで行います。既定の [移行ポリシー](examples/migrate.policy.json) は、既存の `read` を維持し、配列を受け取る `migrate` を追加する例です。[回答例](examples/migrate.answers.json) と検査コードを確認し、自分の判断に一致したときだけ人が別の端末で承認します。判断中は対象の Codex セッションを閉じます。

```powershell
python -B -X utf8 ./optional-harness/demo.py migrate ../migration-demo
if ($LASTEXITCODE) { throw 'サンプルの作成失敗' }
$target = (Resolve-Path -LiteralPath ../migration-demo).Path
$policy = './optional-harness/examples/migrate.policy.json'
$answers = './optional-harness/examples/migrate.answers.json'
./scripts/import-skills.ps1 -TargetPath $target -Skills development-loop -Apply
./scripts/validate.ps1 -TargetPath $target -Skills development-loop
./optional-harness/install-guardrails.ps1 -TargetPath $target -PolicyPath $policy
./optional-harness/install-guardrails.ps1 -TargetPath $target -PolicyPath $policy -Apply
./optional-harness/decide-guardrails.ps1 -TargetPath $target -AnswersPath $answers
```

案件、版、`decisionRule`、`expectedAnswers`、`checkSha256` と実際の回答を確認します。承認する場合だけ以下を実行し、権限とフックを再確認して新しいセッションを開始します。

```powershell
./optional-harness/decide-guardrails.ps1 -TargetPath $target -AnswersPath $answers -Apply
```

| 規則 | 受け付ける判断 | 追加する検査の例 |
|---|---|---|
| `notes-retain-v1` | `legacy=retain`、`duplicates=keep` | `text` を残し、`body` がないときだけ補う。既存の空文字、重複行、順序、入力を維持 |
| `notes-remove-v1` | `legacy=remove`、`duplicates=keep` | 同じ変換後に `text` を除く。再適用でも結果を維持 |
| `notes-replace-v1` | `scope=full`、`localOnlyRecords=delete`、`duplicateIdPriority=backup` | バックアップ全体で置換。端末だけの行、同一 ID、空配列、コピーの独立性、置換後の保存を検査 |

移行の依頼例は `$development-loop app.py に migrate(rows) を追加。旧属性と重複行を残し、body がない行だけ text から補い、入力は変更しない。change.py に追加検査を書き、python -B check.py と python -B change.py を単独で順に実行してください。` です。復元は新しい `replace` サンプルと [ポリシー](examples/replace.policy.json)・[回答](examples/replace.answers.json) を使い、`open(seed)` が返すオブジェクトに `restore(rows)` を加えます。

未対応の回答、回答と規則の不一致、承認前の保護ファイルの変更は拒否します。回答は案件・版・配置先・ポリシー・登録時の内容・検査に結び付きます。検査の追加や判断の変更時は自分で新しい版を用意し、登録ファイルを確定してから `install-guardrails.ps1 -Update -PolicyPath ...` をプレビューし、`-Apply` 後に再承認します。

## 反復・中断・撤去

- `integrated` モードの明示依頼 `$development-loop` で反復します。初回0回、同じ内容の再検査は加算せず、同じ原因で進展がない変更3回で停滞、既定の上限は5変更です。詳細は[スキル本文](../optional-skills/development-loop/SKILL.md)を参照してください。履歴助言は既定で無効です。
- 実装の失敗で `RETRY` のまま終了しようとした場合、[Stop の継続要求](https://developers.openai.com/codex/hooks/#stop)を同じ依頼で最大1回返します。承認待ちや上限到達の場合は返しません。停滞の自動判定には固定検査による原因と進捗が必要です。固定検査が `GDL_FAIL route 2 sample` のように原因、残件数、入力の識別子を1行で出力して失敗した場合に利用します。原因不明の失敗は警告と上限で扱います。
- 編集は `apply_patch`、直接検査は対象ルートで `node test.js` または `python -B check.py` のように1本ずつ実行します。`tests` はルート直下の同一言語のファイル名です。`requireChange=true` なら `change.js` または `change.py` も必要です。検査専用の `guard-check` と `decision-check` は隔離環境だけで実行します。外部依存や任意のビルド手順には対応しません。
- フックの作業場所が不明な場合や、別フォルダーを指定した検査は証拠にしません。生成する `.codex/config.toml` と `.codex/hooks.json` はローカルに保ちます。すでに追跡している場合、管理中に削除や別の内容をステージすると Git 検査が停止します。
- 中断後は旧プロセスの終了、未完了の操作がないこと、登録・実行環境・作業内容の一致を検証します。新規依頼は回数を初期化します。中断した同じ作業だけを続ける場合は、冒頭の独立行を `前回の作業を続行` とし、次行から元の目標・未完了項目を記載します。残り回数を引き継ぎます。
- `STALLED`・`LIMIT_REACHED`・`ERROR` では修正を止め、残件を確認します。`CONFLICT`・`UNKNOWN`・`QUARANTINED` では上書きやロック削除をせず、旧プロセス、`.git/guardrails/events.jsonl`、差分を確認します。状態が確定できない場合は人が確認済みの変更だけを新しい検証用 Git に移します。
- 撤去もプレビュー後に行います。管理外ファイルは消しません。記録がある場合は `.git/guardrails-history-*` に保持されます。導入済みのスキルは残ります。

```powershell
./optional-harness/uninstall-guardrails.ps1 -TargetPath $target
./optional-harness/uninstall-guardrails.ps1 -TargetPath $target -Apply
```

## 自動テスト

通常の PowerShell 7 から配布元のルートで実行します。ハーネスのテストは Windows 上の一時 Git で実際の隔離検査を起動します。CLI のモデル呼び出しは行いません。

```powershell
./scripts/validate.ps1
./scripts/test-install.ps1
python -B -X utf8 -m unittest discover -s ./optional-harness -p 'test_*.py' -v
```
