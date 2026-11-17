# 台帳の開発・互換性の確認

この文書はソースを扱う開発者向けです。利用者の入力手順は[日本語01](../ja/01-start.md)・[英語01](../en/01-start.md)、値の対応表は[日本語05](../ja/05-record-packs.md)・[英語05](../en/05-record-packs.md)を参照してください。
`group_for_change_type()` は変更種類に対応する分類を返します。値と別名の対応表は05だけで管理します。

## 入力とソース内の見本

次の命令はソースのルートで実行します。wheelを入れた利用者の作業フォルダには、ここで使うソース内の道はありません。
ソースから実行する場合は `datumseal` を `python3 -m datumseal` に読み替えます。

台帳は UTF-8 の JSON Lines（1行1記録）です。利用者が書く必須項目は `statistic`・`series`・`vintage_id`・`release_date`・`release_kind`・`revision_start`・`change_types`・`citation`。 `citation` は `title`・`url`・`locator`・`quote`・`retrieved` の5項目が必要です。 任意項目は `base`・`release_seq`（省略時1）・`revision_end`・`verification`・`note` です。 `type`・`schema_version`・`tool_version`・`generated_at`・`command`・`exit_code`・`findings` は入力に不要です。 書く場合は型・値を検査し、停止判定のある記録は読み取りを止めます。

Each UTF-8 JSONL row requires only the eight ledger fields above and the five citation fields. Envelope fields are optional for new rows. Omitted `schema_version` means record v5. English values are canonical; Japanese aliases listed in chapter 05 remain accepted.

短い入力例（架空の DEMO のみ）：

```jsonl
{"statistic":"DEMO_STATISTIC","series":"DEMO_SERIES","vintage_id":"DEMO_PRELIMINARY","release_date":"2026-07-01","release_kind":"preliminary","revision_start":"2025","change_types":["data_update"],"citation":{"title":"DEMO_notice","url":"https://example.invalid/DEMO","locator":"DEMO_section","quote":"DEMO_update","retrieved":"2026-07-02"}}
{"statistic":"DEMO_STATISTIC","series":"DEMO_SERIES","vintage_id":"DEMO_COMPREHENSIVE","release_date":"2026-08-01","release_kind":"comprehensive","revision_start":"1990","revision_end":"open","change_types":["reclassification"],"citation":{"title":"DEMO_notice","url":"https://example.invalid/DEMO","locator":"DEMO_section","quote":"DEMO_update","retrieved":"2026-08-02"}}
```

[短い台帳の見本](../../datumseal/examples/DEMO_vintage_ledger_v5.jsonl)を使う例：

```sh
datumseal ledger validate datumseal/examples/DEMO_vintage_ledger_v5.jsonl --json
datumseal ledger asof datumseal/examples/DEMO_vintage_ledger_v5.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2026-08-01 --json
datumseal ledger last-revision datumseal/examples/DEMO_vintage_ledger_v5.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2026-08-01 --json
```

## 検査と選択

日本語と英語を混ぜても同じ値として扱い、`change_types` の配列内の重複も別名を統一して検出します。出力の `records`・`selected`・`unknown_records` と選択条件は英語です。理由の文は日本語を含むことがあります。入力ファイルは書き換えず、旧入力も検査後の出力記録は v5 になります。

台帳の全行を検査してから選びます。1件でも誤りがあれば部分的な記録は返しません。 必須項目の欠け・選択肢の外の値（invalid_record）は3命令とも終了1です。重複・未来の改定開始・記録自体の停止は validate が終了1、asof と last-revision が終了2です。読めないファイル・壊れたJSON・文字コード・照会引数の誤りは終了2です。 基準の逆行は停止しない警告です。重複の鍵は `(statistic, series, vintage_id, change_types の集合, revision_start)`。 同じ統計の厳密に前の公表日に現れた最大基準年と比較し、同日の基準同士は比較しません。 年を比較できる base は4桁の年、または `2020年基準` の形です。他の非空名は比較不能を知らせます。

asof は統計・系列・任意の base・指定日以下で絞り、withdrawal を除き `(release_date, release_seq)` 最大を選びます。 同じ最大順位に異なる版や基準が残れば「決められない」、候補がなければ「該当なし」で終了1です。 last-revision はさらに対象期と改定範囲の重なりを使います。年はQ1〜Q4、終わりの年はQ4、`open` は上限なしです。 revision_end の省略は不明のまま保持し、より新しい不明範囲が選択を妨げれば終了1です。 日付間の比較・重複・引用の正しさは Schema だけでは保証できません。

## Schema の版の規則

Schema の版は **型ごとの正の整数**。必須項目や意味の互換性を変えると +1 し、道具の版とは独立に管理します。 旧ファイルと見本を保存し、既知の旧版は宣言された版で検証、不明版は明示的に拒否します。 旧 record の文字列 `"1.0"` は旧規則のままです。既存の `envelope()` と `load_schema()` の既定版は互換性のため保持します。 新しい版は明示指定で読みます。`record_schema()` の既定3も保持し、v5 は `record_schema(5)` で取得できます。

| 型 | 現在の版 | 保持する旧版 |
| --- | --- | --- |
| revision_record | [5](../../datumseal/ledger/record.v5.schema.json) | 1.0、2、3、4 |
| ledger_result | [3](../../datumseal/schemas/ledger_result.v3.schema.json) | 1、2 |
| asof_result | [3](../../datumseal/schemas/asof_result.v3.schema.json) | 1、2 |
| last_revision_result | [3](../../datumseal/schemas/last_revision_result.v3.schema.json) | 1、2 |
| record_pack | [2](../../datumseal/ledger/record_pack.v2.schema.json) | 1 |

v5 の Schema は英語に統一した記録を検査します。日本語別名は読取り時に統一します。 Schema の `$defs/release_kind_input` と `$defs/change_type_input` に入力値・別名の対応も載せています。 明示された旧版は旧Schemaの必須項目・未知項目拒否を維持します（旧版の外枠を省く場合は新しい入力として版も省略）。 旧版の記録をその版として検査してから、英語の v5 記録を返す変換は現在の出力仕様です。 結果の版は入力の版によらず3です。旧 Schema と旧 DEMO の値は変更しません。

## 記録集の開発時の確認

フォルダを台帳の代わりに3命令へ渡せます。直下は `records.jsonl`・`PROVENANCE.md`・`pack.json`・`manifest.json` の4ファイルです。 manifest のハッシュ照合、構成、pack.json、台帳の順に検査します。壊れていれば終了1です。 [pack.json v2 の見本](../../datumseal/examples/DEMO_pack_v2.json)は `schema_version: 2`、`record_schema: "record.v5"` を使います。 records.jsonl は短い入力でよく、各行の schema_version は省略または5。統計一覧は pack.json の statistics と一致させます。 pack.json v1 の旧記録集はそのまま読み、record.v3/v4 の宣言を出力変換前の各入力行の版と照合します。 verification は任意ですが、書く場合は checked_on と checked_by（independent_reviewer / compiler / automated_check）の両方が必要です。 来歴・加工者・ライセンス・窓口等は PROVENANCE.md に記録します。外部への照会や取得は行いません。

New packs use pack schema v2 and `record.v5`; their ledger rows may omit the envelope. Existing v1 packs keep their original v3/v4 declarations and integrity checks. All three ledger commands return canonical English records under result schema v3.
