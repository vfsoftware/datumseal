# 02 終了コードと止・続の理由

## 終了コード

| 終了コード | 意味 | 次にすること |
| --- | --- | --- |
| 0 | 正常。続の理由が付くこともあります。 | 結果と findings を確認します。 |
| 1 | 問題・差分・該当なし・版を選べない状態・すでに見た値の印があります。 | 理由を確認して判断し、自動的な成功として渡しません。 |
| 2 | 引数・形式・読み取り・書き込みなど入力や使い方の不正です。 | 指定を直し同じ根拠で再実行します。 |
| 3 | 予期しない内部失敗です。 | 入力を保管し道具の版と命令を添えて報告します。 |

`findings` の各項目は `level`（`stop`＝止、`continue`＝続）、`code`、`reason`、`where` を持ちます。
終了コードと level は別です。report モードの問題行は続でも終了1、すでに見た値の探索も続で終了1になります。
`strict_blocked`・`blocked_value` は行の理由で、元の問題行の findings を先に確認します。

台帳ファイルの必須項目の欠け・選択肢の外の値（`invalid_record`）は、`validate`・`asof`・`last-revision` のいずれも終了コード1です。
重複・未来の改定開始・記録自体の停止は、`validate` は終了コード1、`asof`・`last-revision` は終了コード2です。
台帳ファイルが読めない・壊れた JSON・文字コードの誤りは、`validate`・`asof`・`last-revision` のいずれも終了コード2です。
照会引数の誤りは終了コード2です。`asof`・`last-revision` の該当なし・複数の候補・改定範囲の終わりが不明で版を選べない場合は終了コード1です。
記録集フォルダの検査不正は同じ台帳 code でも終了1です。seen の鎖の破損は `input_stopped`（1）、形式や指定の不正は `invalid_input`（2）です。manifest の未知の版は `unsupported_schema_version`（`verify` は2）です。


| 状況 | validate | asof・last-revision | 理由 |
| --- | --- | --- | --- |
| 同じ入力内の重複（`duplicate_record`） | 1 | 2 | 入力自体が不正です。 |
| 入力間の衝突（`source_conflict`） | 1 | 1 | 各入力はそれぞれ正しく、採る版を選べないためです。asof・last-revision は `command_error` を返します。 |

複数入力の止の `where` は `source:<i>;` で始まります。i は渡した順の0始まりです。衝突は `source:0;source:1;key:[…]` のように関わる入力を並べます。`ambiguous_release`（asof・last-revision）と `unknown_revision_end`（last-revision）の行位置は `source:<i>;line:<元の行>`（必要なら項目名が続く）です。入力1つでは従来の表記です。[出所と行番号](05-record-packs.md)も参照してください。

## 保存と CSV の失敗・終了コード

`--out` は既定で結果の JSON を保存し、`--format csv` は findings だけの写しを出します。
CSV に `exit_code` はありません。`--json` と `--format csv` は併用できません。
出力形式を変えても命令の終了コードは変わらず、保存・出力そのものの失敗は終了2です。ただし、標準出力がない場合は元の終了コードを保ち、内部の失敗（3）は表示に失敗しても3を保ちます。
終了2で標準エラーに「記録済みです」とあれば、既見ログへの更新は確定しており、結果の表示・保存に失敗しています。`seen list` は記録の確認に使います。表示内容にかかわらず、同じ更新を再実行しないでください。
後始末だけの失敗は、記録の確定状態を標準エラーに示し、処理結果の終了コードを変えません。

| 状況 | code | 終了コード | 対処 |
| --- | --- | --- | --- |
| `--out` が既存ファイル、`--force` なし | usage_error | 2 | 別の新規ファイルか、意図した置換なら --force を指定します。 |
| `--force` に `--out` がない | usage_error | 2 | 保存先を指定します。 |
| `--format csv` と `--json` の併用 | usage_error | 2 | JSON か CSV の一方を選びます。 |
| 保存先の親がない、保存先がフォルダ、入力・記録先と同じ | usage_error | 2 | 親を用意し、別のファイルを指定します。--force でも入力は置換できません。 |
| 対応しない形式などの引数不正 | usage_error | 2 | --help の選択肢を確認します。 |
| 入出力の準備中の読み取り・書き込み失敗 | invalid_input | 2 | パスと権限を確認します。 |
| 保存・出力時の書込み失敗 | code なしの場合あり | 2（内部の失敗時は3） | 標準エラーの理由と権限を確認します。結果ファイルが残らない場合があります。 |

`verify`・`freeze`・記録集の検査では、次の扱いになります（0.2.1 からの保護と、0.2.2 の変更です）。

- 同じフォルダでは、大文字・小文字や Unicode の合成・分解だけが違う記録名と `--out` 名は、区別できる環境でも書き込み前に拒否します（終了2）。`--force` で置換直前に衝突が判明した場合は記録を残し、結果は保存しません。保存先の表示では制御文字を `\x1b` などで示します。
- 入力フォルダ（`verify`・`freeze` のルート、記録集のフォルダ）の中にある既存ファイルは、`--force` でも置き換えません（終了2）。例外は、Datumseal が `--out` に書いた結果で照合の対象から外れているもの（`freeze` が記録から除いた置き場など）です。成功した実行で置き換えます。
- 入力確認が終わる前の途中停止時、`--out --force` は入力フォルダ外で以前の結果と認識できたファイルだけを停止結果に置き換えます。通常の置換が許可された後は次の判定を行いません。
- 対象は 64 MiB 以下の通常ファイルです。JSON は結果の種類と内容が仕様に合い、`exit_code` が必要です。CSV は所定の見出しと判定区分が必要です。どちらも再出力した内容と完全に一致する必要があります。
- 途中停止時に既存ファイルを残すと、標準エラーに理由と「置き換えていません」を示します。入力フォルダ外で認識できない場合は終了1が2に変わります。入力フォルダ内で処理前の検査を通った結果の写しは、途中停止時に再判定せず終了1を保ちます。終了2と内部失敗の3は内外とも変わりません。`freeze` の記録形式は `freeze` だけが認識します。引数の誤りで入力を特定できない場合も古い結果が残ります。
- `verify` のルートを省略し、結果を manifest と同じフォルダに置くと、その場所は入力フォルダの中になります。1回目は成功しても、2回目からは `--force` でも終了2となり、照合されないまま前回の結果が残ります。データを変えた後も同じです。
- `freeze` は `--out` の場所を記録から自動で除きます。以前の凍結に含めた結果の写しを `--out --force` に指定すると、置き換わり、新しい記録からも外れます。
- 凍結記録は `--output` で保管します。`--out` の写しも、上記の条件を満たすと `freeze --force` の途中停止時に置き換わります。
- ルートや記録集の道を書き誤って存在しないフォルダを指定すると、入力フォルダが分からないため、本来のフォルダの中にある以前の結果の写しも停止の結果に置き換わることがあります。利用者が書いた台帳などは置き換えません。
- `--out` は入力フォルダの外に置き、自動処理では結果ファイルだけでなく終了コードを必ず確認してください。

使えない保存先にはエラー JSON も保存できず、標準エラーだけになる場合があります。
既存ファイルを拒否した場合は古い結果が残ります。その `exit_code` を今回の成功と扱わず、
プロセスの終了コード・画面の理由、結果の `command`・`generated_at` と新規作成の有無を確認してください。
次の例は独立した空の作業場所で実行します。上書き拒否後に残る JSON は終了0の古い結果で、
`--force` 後は存在しない入力による `input_error`・終了2の結果に変わります。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
from pathlib import Path
Path("DEMO_table.csv").write_text("year,DEMO_value\n2023,4\n", encoding="utf-8")
Path("DEMO_problem.csv").write_text("year,DEMO_value\nDEMO_unknown,4\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

成功のとき:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_result.json\n","json_file":"DEMO_result.json","result":{"exit_code":0,"status":"ok"}} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json --out DEMO_result.json
```

成功のとき:

```text
DEMO_result.json
```

<!-- DEMO_EXPECT {"exit_code":2,"stdout":"","stderr_contains":"出力先が既に存在します","json_file":"DEMO_result.json","result":{"exit_code":0,"status":"ok"}} -->
```sh
datumseal read DEMO_missing.csv --json --out DEMO_result.json
```

この例で確認する結果（終了2）:

```text
（画面への表示はありません）
```

<!-- DEMO_EXPECT {"exit_code":2,"stdout":"DEMO_result.json\n","json_file":"DEMO_result.json","result":{"exit_code":2,"findings.0.code":"input_error"}} -->
```sh
datumseal read DEMO_missing.csv --json --out DEMO_result.json --force
```

この例で確認する結果（終了2）:

```text
DEMO_result.json
```

<!-- DEMO_EXPECT {"exit_code":2,"findings.0.code":"usage_error"} -->
```sh
datumseal read DEMO_table.csv --json --format csv
```

この例で確認する結果（終了2）（JSON の一部）:

```json
{"exit_code":2,"findings":[{"code":"usage_error"}]}
```

<!-- DEMO_EXPECT {"exit_code":2,"findings.0.code":"usage_error"} -->
```sh
datumseal read DEMO_table.csv --json --force
```

この例で確認する結果（終了2）（JSON の一部）:

```json
{"exit_code":2,"findings":[{"code":"usage_error"}]}
```

<!-- DEMO_EXPECT {"exit_code":2,"stdout":"","stderr_contains":"出力先の親フォルダがありません","absent_files":["DEMO_absent/DEMO_result.json"]} -->
```sh
datumseal read DEMO_table.csv --json --out DEMO_absent/DEMO_result.json
```

この例で確認する結果（終了2）:

```text
（画面への表示はありません）
```

<!-- DEMO_EXPECT {"exit_code":1,"stdout":"DEMO_findings.csv\n","csv_file":"DEMO_findings.csv","csv_rows":[{"level":"stop","code":"unrecognized_row","where":"row:2"}]} -->
```sh
datumseal read DEMO_problem.csv --encoding utf-8 --format csv --out DEMO_findings.csv
```

この例で確認する結果（終了1）:

```text
DEMO_findings.csv
```

<!-- DEMO_EXPECT {"exit_code":1,"csv_rows":[{"level":"stop","code":"unrecognized_row","where":"row:2"}]} -->
```sh
datumseal read DEMO_problem.csv --encoding utf-8 --format csv
```

この例で確認する結果（終了1）:

```text
level,code,reason,where
stop,unrecognized_row,第1列が対応する年でも注の形でもありません。,row:2
```

## CSV の文字コードを直して読み直す

政府統計の CSV は Shift_JIS が多いため、文字コードの理由で止まったときは `--encoding cp932` を試します。
次は説明用の架空の表です。この節だけを空の作業フォルダで実行できます。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
from pathlib import Path
Path("DEMO_cp932.csv").write_bytes("DEMO_期,DEMO_値\n2023,7\n".encode("cp932"))
print("DEMO_READY")
PY_DEMO
```

成功のとき:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"status":"ok","rows_read":2,"row_counts.value":1} -->
```sh
datumseal read DEMO_cp932.csv --encoding cp932 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"status":"ok","rows_read":2,"row_counts":{"value":1}}
```

`status` が `ok`、`row_counts.value` が1なら、文字コードを指定して値の行を1行読めています。

## code 一覧

命令ごとに探してください。複数の命令で使う理由は「共通の理由」、行の分類や版の選択は末尾の「エラーではない印」にまとめています。
止・続が文脈で変わる場合は実際の level と終了コードを合わせて読みます。
`seen` と `freeze・verify` の `input_stopped`・`invalid_input`、記録集の台帳理由は、共通・ledger の表も参照してください。

### 共通の理由（各命令）

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `input_stopped` | 止 | 凍結対象のリンク・特殊ファイル・名前衝突、seen の破損等で止まりました。 | 対象一覧とログの原本を確認します。壊れた証拠を手で修復せず正しい原本を使います。 |
| `internal_error` | 止 | 予期しない内部失敗です。 | 入力を保管し、命令・道具の版・理由を添えて報告します。 |
| `invalid_input` | 止 | 入力・出力・manifest（凍結記録）・seen（見た値の記録）の形式や指定が合わないか、読み取り・書き込みができません。 | reason を確認し、対応形式・権限・未使用の出力先を指定します。 |
| `old_schema_version` | 続 | 読める古い版の manifest や結果を読みました。内容はそのまま読めます。この印だけでは終了コードは変わりません。 | 照合は続けられます。新しい版で作り直す必要があれば、`datumseal schemas` で現在の版を確認します。 |
| `unsupported_schema_version` | 止 | この道具が読めない版の manifest や結果です（`verify` は終了コード 2）。理由に読める版の一覧が出ます。変換の道具は未提供です。 | 理由の一覧にある版で作られた入力を使うか、その入力を作った版の道具で照合します。`datumseal schemas` で読める版を確認します。 |
| `usage_error` | 止 | 引数が不正です。 | `datumseal <命令> --help` で必須引数と位置を確認し、表示された使い方に直します。 |

### read：表の読み取り

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `blocked_value` | 止 | 重大な問題によりこの値も渡しません。 | 終わりや結合セルなど最初の問題を直します。 |
| `column_count` | 止・続 | 列数が見出しと一致しません。 | 区切り文字・引用符・欠落列を確認します。 |
| `excel_error` | 止・続 | Excel のエラー値を含む行です。 | 元セルのエラーと根拠を確認して直します。 |
| `formula` | 止・続 | Excel の数式です。数式やキャッシュ値は採用しません。 | Excel で開き、値だけを別シートに貼り付けて別名で保存します。元の資料と値を照合してから読み直します。 |
| `input_error` | 止 | 表の文字コード・形式・シート・見出し等を読めません。 | 文字コードの問題なら、政府統計の CSV は Shift_JIS が多いので `--encoding cp932` を付けて再実行します。その他は error・reason を見て `--sheet`・`--header-row` や形式を直します。 |
| `invalid_number` | 止・続 | 精度を保った有限数へ変換できない等の問題です。 | 元セルの桁区切り・指数・精度を確認します。 |
| `merged_cells` | 止 | 見出し外や見出しをまたぐ結合で列を決められません。 | 結合を解除し、見出しを1〜2段に整えて別名で保存します。2段なら `--header-rows 2` で読み直します。 |
| `missing_year` | 止・続 | 第1列が空で他列に値があります。 | 原資料で年・期間を確認して欠落を直します。 |
| `numeric_after_end` | 止 | 終わりの下に数の行があります。 | 数値の所属を確認し範囲を直します。 |
| `strict_blocked` | 止 | 他の問題行により strict でこの値も渡しません。 | 先に problem が真の行の原因を直します。 |
| `subtotal_after_end` | 止 | 終わりの下に小計・合計があります。 | 小計の所属を確認し範囲を直します。 |
| `unrecognized_row` | 止・続 | 第1列が対応する年でも注でもありません。 | ラベルと見出し位置を確認し対応する表の形にします。 |
| `year_after_end` | 止 | 終わりの下に年の行があります。 | 注・終わりを確認し、別の表なら分けます。 |

### freeze・verify：凍結と照合

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `content_difference` | 止 | 現在の中身が凍結と一致しません。 | modified・added・removed 等と版を確認し、元の凍結記録を残します。 |
| `duplicate_content` | 続 | 同じ中身が複数あり移動を一意に決められません。 | 候補パスを確認し、自動対応を確定と扱いません。 |
| `judgment_code_mismatch` | 止 | 指定した判定用コードが凍結コードと違います。 | 指定パス・ハッシュ・版を確認します。 |
| `judgment_code_no_frozen_code` | 止 | 凍結時にコードの役割を指定していません。 | 原本を保持し必要なら --code を指定した別の凍結記録を作ります。 |
| `vintage_ambiguous_release` | 続 | 凍結時の版が同順位で曖昧です。 | 一次資料で版と順番を確認し未選択を選択済みと扱いません。 |
| `vintage_ledger_changed` | 止 | 版の台帳が凍結時から変わりました。 | ハッシュと使用版を確認し凍結時の原本を指定します。 |
| `vintage_ledger_missing` | 止 | 凍結時に使った版の台帳がありません。 | manifest の相対パスにある原本を確認します。 |
| `vintage_no_match` | 続 | 凍結時の照会で版が見つかりません。 | 対象系列・基準・日付と台帳を確認し未記録を明示します。 |

### seen：見た値の記録

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `seen_before_freeze` | 続・終了1 | 凍結前に見た値や時刻不明の対象があり、探索の印を付けます。 | matches と履歴を確認し探索であることを明示します。 |
| `similar_series` | 続 | 似た系列名がありますが別系列のままです。 | 候補表記を確認し自動的に同じ系列にしません。 |
| `time_uncertain` | 続 | 時刻欠落・未来・逆行・時計の疑いで「もう見た」とみなします。 | 観察時刻と時計の根拠を確認し不明なら不明のまま残します。 |
| `unmapped_columns` | 続 | 見出しを超える列も見ましたが系列名が未確定です。 | reading の列数・位置と元表を確認し見出しを整備します。 |
| `vintage_match_ambiguous` | 続 | seen の系列を版の記録へ一意に対応できません。 | 統計・系列・基準の対応を確認し同名系列を混同しません。 |
| `vintage_mismatch` | 続 | 見た版と凍結時の版が違います。 | 両方の vintage_id と分析に用いた版を明示します。 |
| `vintage_unrecorded` | 続 | 対応する凍結側の版が未選択で、seen の版と照合できません。 | manifest の未選択理由と台帳の根拠を確認し、一致を推測しません。 |

### ledger：台帳

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `ambiguous_release` | 止 | 最大の公表日・順番で複数の異なる版が並びます。 | 一次資料で順番と版・基準を確認し推測で選びません。 |
| `selected_is_one_of_many` | 続・終了コードは変わらない（正常時0） | 同じ版に複数の記録があります。`last-revision` の `selected` はその版で対象期に重なると確認できた候補の先頭です。通知は対象期外も含めて数えます。凍結した manifest の findings にも同じ code が出て、版の印（vintage_id・公表日・順番）だけを残し、記録ごとの内容は残さないことを示します。 | 台帳の `records` から `release_kind` が `withdrawal` の行を除き、`statistic`・`series`・`release_date`・`release_seq`・`vintage_id`・`base` が `selected` と一致する全行を確認します（`base` の省略は空文字）。selected.change_types は版の改定の中身のすべてではありません。 |
| `base_regression` | 続 | 以前の公表日に現れた基準より古い基準です。 | 正当な旧基準の公表か記録の誤りか一次資料で確認します。 |
| `base_unorderable` | 続 | 基準名から比較可能な年を読めません。 | 順序を推測せず、必要なら --base で完全一致指定します。 |
| `duplicate_record` | 止 | 統計・系列・版・変更種類・開始が重複しています。 | related_line と比較し根拠に従って重複を整理します。 |
| `source_conflict` | 止・終了1 | 入力間で同じ鍵の記録の中身が違い、採る入力を決められません。部分的な記録も返しません。 | 元の資料を確認し、採る入力を位置引数と完全に同じ文字列で `--prefer` に指定してください。 |
| `source_preferred` | 続・この印だけでは終了コードを変えない（正常時0） | 衝突した記録について `--prefer` で指定した入力を採りました。 | 採用された記録と `record_sources` を確認してください。 |
| `duplicate_identical` | 続・この印だけでは終了コードを変えない（正常時0） | 入力間で中身も同じ記録を1件にまとめ、最初の入力を出所としました。 | 記録と最初の入力を確認してください。 |
| `empty_ledger` | 止 | 台帳に記録がありません。 | 検証可能な記録を1行以上用意します。 |
| `encoding_error` | 止 | 台帳が UTF-8 ではありません。 | 原本を残し、テキストエディタで UTF-8 を選んで別名で保存し直します。 |
| `file_error` | 止 | 台帳を読み取れません（終了2）。 | 存在・パス・読み取り権限と[容量上限](01-start.md)を確認します。単独台帳は各 32 MiB までです。複数入力では単独台帳と各記録集の `pack.json`・`records.jsonl` を合わせて 128 MiB 以下にします。 |
| `invalid_json` | 止 | 台帳行が不正 JSON、空行、重複キー、非有限数等です。 | 指定行を1件の通常 JSON オブジェクトに直します。 |
| `invalid_query` | 止 | 統計・系列・日付・基準・対象期の指定が不正です。 | 日付は実在する YYYY-MM-DD、対象期は年か年Q1〜Q4で指定します。 |
| `invalid_record` | 止・終了コード1 | Schema や日付・改定範囲の条件に合いません。 | 行・field と Schema を確認し、必須項目・型・範囲を根拠に沿って直します。 |
| `no_match` | 止 | 条件に合う版や改定範囲がありません。 | 系列・日付・基準・対象期と台帳の網羅性を確認します。 |
| `record_stopped` | 止 | 記録自体に停止の判定があります。 | 記録の findings と原資料・作成手順を確認します。 |
| `revision_after_release` | 止 | 改定開始が公表日より未来です。 | 公表日と開始年・期を一次資料で確認します。 |
| `unknown_revision_end` | 止・続 | 古い記録には改定範囲の終わりがなく、版を選べない場合があります。 | unknown_records の blocking を見て一次資料で revision_end を確認します。 |

### 記録集

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `pack_hash_mismatch` | 止 | 本文ハッシュか場所が manifest と違います。 | 変更・欠落・移動を確認し同じ版の原本一式を使います。 |
| `pack_inventory` | 止 | 4ファイルの構成や本文3ファイルの凍結対象が違います。 | 一覧と manifest を照合し、作業メモは別の場所へ保存します。 |
| `pack_manifest` | 止 | manifest が無い・壊れている・通常ファイルでない等です。 | 完全な原本を確認し、配布物を勝手に再凍結しません。 |
| `pack_metadata` | 止 | pack.json の JSON や必須項目・型・版情報が不正です。 | record_pack Schema と where を照らし原本の情報を確認します。 |
| `pack_record_schema` | 止 | 宣言した記録版と台帳の記録版が違います。 | 全行の schema_version と record_schema を照合します。 |
| `pack_statistics` | 止 | 宣言した統計一覧と台帳の統計集合が違います。 | statistics と各行の statistic を照合します。 |

### エラーではない印

| code | 扱い | 意味 | 直し方・確認すること |
| --- | --- | --- | --- |
| `blank` | 分類 | 空行です。表の終わりにはしません。 | 除外一覧を確認し、必要なら終わりを明示します。 |
| `header` | 分類 | 指定した見出し行です。 | 列名が意図どおりか確認します。 |
| `note` | 分類 | 注の開始形です。以後は表の終わりです。 | 位置を確認し、後続の値を別の表として整備します。 |
| `preamble` | 分類 | 指定した見出しより前の行です。 | 範囲を確認し、必要なら --header-row を直します。 |
| `selected` | 選択 | manifest の版の記録で版が選択されています。 | vintage_id・日付・順番・引用を確認します。エラーではありません。 |

利用者が記録の `findings` に付けた任意の code は台帳結果に引き継がれます。この表は道具自身が定義する code の一覧です。
任意の code は記録内の `reason`・`where` と作成者の説明を確認し、未知だからといって成功扱いにはしません。

## 命令に入る前の失敗

- Python が3.11未満なら対応版を用意します。CLI の JSON が出る前に停止する場合があります。
- 命令が見つからなければ導入先と PATH を確認します。Stata/R では端末と異なる場合があります。
- 文字化けするパスは元のファイルを取り違えないよう文字コードを確認します。
- Schema が無い、不要なファイルが混じる、依存と許可表示が違う配布物は使わず提供元に確認します。
- 凍結出力は上書きしません。未使用の名前を指定し command と generated_at で新旧を確認します。

[はじめに](01-start.md) / [JSON の形](03-json.md)
