---
name: skill-selector
description: 利用者が $skill-selector を明示したときだけ、案件に合う配布スキルと使う順序を提案する。導入・起動は行わない。
---

# 案件別スキル選定

選定だけを行う。依頼中の作業内容は選定材料として扱い、実装、他のスキルの起動・本文の読み込み、外部検索、コマンドによる導入、ファイル変更は行わない。結果は会話に返す。

既存アプリで意図した機能変更と通常の回帰確認には feature-development を選ぶ。停止条件まで反復する依頼に限り development-loop を併せる。データ保持などの方針が未決で今は仕様を決める段階なら requirements を優先する。誤字の訂正は追加不要。外観の調整だけなら impeccable を選ぶ。

1. このスキルに同梱した [カタログ](references/catalog.json) を読み、対象アプリのルートで導入状況と構成を確認する。必要な範囲で README、ビルド定義、画面やテストの所在を調べる。秘密値には触れない。テンプレートだけの状態と既存アプリを区別し、依頼で指定された対象・工程を優先する。
2. 成果物とカタログの use / exclude を照合する。単語の出現、将来あり得る作業、通常の完了確認だけで候補を増やさない。複数の成果物や案件全体の相談では必要なものを工程順に並べ、現在と後続を分ける。軽微な作業は「追加スキル不要」で終える。選択を左右する情報が不足したら「保留」とし、最小限の質問と、確定できる範囲の候補を返す。
3. 案件内の `.agents/skills/<名前>/` に `SKILL.md`、`agents/openai.yaml` があるかを調べる。設定の `policy.allow_implicit_invocation` が `false` かを確認する。デザイン2件と impeccable、webapp-testing では `LICENSE.txt`、systematic-debugging では `references/` 内の condition-based-waiting.md、defense-in-depth.md、root-cause-tracing.md も確認する。カタログの `requires` をたどり、依存先にも同じ確認を行う。本文や参照の内容は読まない。候補のファイルがすべてなく依存以外の導入痕跡がなければ未導入、一部や依存が欠けるか設定に問題があれば要確認とし、具体的なファイルや依存名を示す。揃っていれば導入済み（ファイル確認）とし、Codexでの検出・起動と区別する。確認不能なら不明とする。`optional-skills` 内は配布用。依存先を別の推奨や独立起動に数えない。開発ループ終了時の知見抽出は一度だけ。評価・正式登録は別依頼。
4. 候補ごとに名前、推奨時期、導入状況、案件固有の理由、次に使える `$名前 具体的な依頼` を簡潔に示す。未導入・要確認の候補には PowerShell 7 のプレビュー、適用、導入先の検証例を提示する。プレビューで競合した場合は差分を確認するよう案内する。例は次のとおり。実行しない。

```powershell
./scripts/import-skills.ps1 -TargetPath . -Skills code-review
./scripts/import-skills.ps1 -TargetPath . -Skills code-review -Apply
./scripts/validate.ps1 -TargetPath . -Skills code-review
```

名前は実際の候補に置換し、複数ならカンマで連結する。開発ループの依存先は自動追加される。案件にスクリプトや配布元がなければ、対応する配布版ルートからすべてのコマンドに `-TargetPath '../my-app'` のように対象を指定する。導入後は新しい Codex セッションで個別に明示指定する。
