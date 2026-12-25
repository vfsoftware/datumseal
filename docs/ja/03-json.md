# 03 JSON の形と Schema

## 結果の外枠

`--json` で `--out` を付けない場合、正常結果も処理できるエラーも標準出力に1行の JSON で出ます。`--out` も指定して保存に成功すると、標準出力には保存先が出ます。JSON は保存したファイルから読んでください。文字列は ASCII エスケープされますが、JSON を復号すると元のセルや理由を保持します。補足の診断は標準エラーに出る場合があります。
help は通常のテキストです。引数不正や処理開始前の失敗は `command_error` になることがあります。

| 項目 | 意味 |
| --- | --- |
| type | 結果の種類。Schema を選ぶための印です。 |
| schema_version | その種類の Schema の版。種類をまたぐ大小比較はしません。 |
| tool_version | 実行した道具の版。現在は 0.3.0。 |
| generated_at | JSON 生成日時。通常 UTC の ISO 8601。凍結の created_at や観察の seen_at とは別です。 |
| command | read、freeze、verify、ledger validate/asof/last-revision、seen add/check/list、markdown 等。 |
| exit_code | 0・1・2・3。プロセスの終了コードと照らします。 |
| findings | level、code、reason、where を持つ理由の配列。空配列の場合もあります。 |

外枠の抜粋です。実際には種類ごとの必須項目も含まれます。

```json
{"type":"rejected_rows","schema_version":3,"tool_version":"0.3.0","generated_at":"2026-11-11T00:00:00Z","command":"read","exit_code":0,"findings":[]}
```

## コマンドと Schema の対応

| コマンド・入力 | type と現在の版 | 主な結果 |
| --- | --- | --- |
| read | rejected_rows 3 | status、accepted、rejected_rows、rows_read、row_counts、columns、元の cells と values。 |
| freeze | manifest 6 | files、役割、sha256、manifest_sha256、created_at、無視規則、vintages。 |
| verify（compare は非推奨の別名） | verify_result 4 | content_matches、移動・変更等の5分類、judgment_code、表記差。 |
| ledger validate | ledger_result 4 | ok、records、sources、record_sources。 |
| ledger asof | asof_result 4 | query、found、selected、records、sources、record_sources、selected_source。 |
| ledger last-revision | last_revision_result 4 | asof の項目に partial、unknown_records と改定範囲の条件。 |
| seen add/check/list、seen の JSONL 各行 | seen_log 1 | kind=result / record。records、matches、exploratory、またはハッシュの鎖。 |
| markdown | markdown_result 1 | 既存 manifest の Markdown 表。 |
| schemas | schemas_result 1 | schemas に type、current、readable、files（version と path）。 |
| 命令のエラー | command_error 1 | error と findings。正常時とは type が変わり得ます。 |
| 台帳の入力各行 | revision_record 5 | 版省略時も5。旧版1.0・2・3・4も読めます。3・4は revision_end 必須、4・5は任意の verification。 |
| pack.json | record_pack 2 | 記録集の版・公表情報・記録版・統計一覧。 |

旧 record 1.0 と pack.json は共通の結果外枠を持ちません。入力 Schema とコマンドの結果 Schema を分けて読みます。
`seen_log` は kind で記録行と結果を区別します。手動取込みは完成したハッシュ行ではなく入力項目の配列または JSONL です。


`datumseal schemas --json` で現在の版・読める版・同梱ファイルの対応を確認できます。manifest 1 は読めますが同梱 Schema はなく、専用の検査で読みます。verify_result の読める版は2・3・4です。

manifest 6 の `vintages.ledger` は `kind` が `ledger`（台帳）か `pack`（記録集）です。記録集では `path` が記録集内の `records.jsonl`、`sha256` がその本文のハッシュを示し、`pack_version` は記録集の版、`pack_manifest_sha256` は記録集の `manifest.json` のハッシュです。台帳では記録集用の2項目はありません。[記録集を含めた凍結](05-record-packs.md)も参照してください。

## Datumseal に同梱する Schema 全件

版なしのファイル名も、そのファイルの schema_version を読んでください。旧版を新しい版として解釈し直しません。
台帳は JSONL 各行に記録 Schema を適用します。記録集の一致や日付・選択の意味は CLI の検査も必要です。

| Schema | 種類 | 宣言している版 |
| --- | --- | --- |
| [datumseal/schemas/asof_result.v1.schema.json](../../datumseal/schemas/asof_result.v1.schema.json) | asof_result | 1 |
| [datumseal/schemas/asof_result.v2.schema.json](../../datumseal/schemas/asof_result.v2.schema.json) | asof_result | 2 |
| [datumseal/schemas/asof_result.v3.schema.json](../../datumseal/schemas/asof_result.v3.schema.json) | asof_result | 3 |
| [datumseal/schemas/asof_result.v4.schema.json](../../datumseal/schemas/asof_result.v4.schema.json) | asof_result | 4 |
| [datumseal/schemas/command_error.v1.schema.json](../../datumseal/schemas/command_error.v1.schema.json) | command_error | 1 |
| [datumseal/schemas/last_revision_result.v1.schema.json](../../datumseal/schemas/last_revision_result.v1.schema.json) | last_revision_result | 1 |
| [datumseal/schemas/last_revision_result.v2.schema.json](../../datumseal/schemas/last_revision_result.v2.schema.json) | last_revision_result | 2 |
| [datumseal/schemas/last_revision_result.v3.schema.json](../../datumseal/schemas/last_revision_result.v3.schema.json) | last_revision_result | 3 |
| [datumseal/schemas/last_revision_result.v4.schema.json](../../datumseal/schemas/last_revision_result.v4.schema.json) | last_revision_result | 4 |
| [datumseal/schemas/ledger_result.v1.schema.json](../../datumseal/schemas/ledger_result.v1.schema.json) | ledger_result | 1 |
| [datumseal/schemas/ledger_result.v2.schema.json](../../datumseal/schemas/ledger_result.v2.schema.json) | ledger_result | 2 |
| [datumseal/schemas/ledger_result.v3.schema.json](../../datumseal/schemas/ledger_result.v3.schema.json) | ledger_result | 3 |
| [datumseal/schemas/ledger_result.v4.schema.json](../../datumseal/schemas/ledger_result.v4.schema.json) | ledger_result | 4 |
| [datumseal/schemas/manifest.schema.json](../../datumseal/schemas/manifest.schema.json) | manifest | 3 |
| [datumseal/schemas/manifest.v2.schema.json](../../datumseal/schemas/manifest.v2.schema.json) | manifest | 2 |
| [datumseal/schemas/manifest.v4.schema.json](../../datumseal/schemas/manifest.v4.schema.json) | manifest | 4 |
| [datumseal/schemas/manifest.v5.schema.json](../../datumseal/schemas/manifest.v5.schema.json) | manifest | 5 |
| [datumseal/schemas/manifest.v6.schema.json](../../datumseal/schemas/manifest.v6.schema.json) | manifest | 6 |
| [datumseal/schemas/markdown_result.v1.schema.json](../../datumseal/schemas/markdown_result.v1.schema.json) | markdown_result | 1 |
| [datumseal/schemas/schemas_result.v1.schema.json](../../datumseal/schemas/schemas_result.v1.schema.json) | schemas_result | 1 |
| [datumseal/schemas/seen_log.v1.schema.json](../../datumseal/schemas/seen_log.v1.schema.json) | seen_log | 1 |
| [datumseal/schemas/verify_result.schema.json](../../datumseal/schemas/verify_result.schema.json) | verify_result | 3 |
| [datumseal/schemas/verify_result.v2.schema.json](../../datumseal/schemas/verify_result.v2.schema.json) | verify_result | 2 |
| [datumseal/schemas/verify_result.v4.schema.json](../../datumseal/schemas/verify_result.v4.schema.json) | verify_result | 4 |
| [datumseal/ledger/record.schema.json](../../datumseal/ledger/record.schema.json) | revision_record | 1.0 |
| [datumseal/ledger/record.v2.schema.json](../../datumseal/ledger/record.v2.schema.json) | revision_record | 2 |
| [datumseal/ledger/record.v3.schema.json](../../datumseal/ledger/record.v3.schema.json) | revision_record | 3 |
| [datumseal/ledger/record.v4.schema.json](../../datumseal/ledger/record.v4.schema.json) | revision_record | 4 |
| [datumseal/ledger/record_pack.v1.schema.json](../../datumseal/ledger/record_pack.v1.schema.json) | record_pack | 1 |
| [datumseal/ledger/record.v5.schema.json](../../datumseal/ledger/record.v5.schema.json) | revision_record | 5 |
| [datumseal/ledger/record_pack.v2.schema.json](../../datumseal/ledger/record_pack.v2.schema.json) | record_pack | 2 |
| [datumseal/tables/rejected_rows.schema.json](../../datumseal/tables/rejected_rows.schema.json) | rejected_rows | 2 |
| [datumseal/tables/rejected_rows_v1.schema.json](../../datumseal/tables/rejected_rows_v1.schema.json) | rejected_rows | 1 |
| [datumseal/tables/rejected_rows_v3.schema.json](../../datumseal/tables/rejected_rows_v3.schema.json) | rejected_rows | 3 |


Schema は同梱ファイルを使い、参照 URL を取得しません。本体の検証器は同梱 Schema の語彙に限定し、未知の版・非ローカル参照・未知の語彙を拒否します。
Schema に合うだけで引用の正確さ、時計の真実性、台帳の網羅性や選択の意味の全てが保証されるわけではありません。
[終了理由と直し方](02-codes.md) / [記録集の読み方](05-record-packs.md)
