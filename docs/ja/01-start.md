# 01 はじめに

Datumseal は、凍結と照合、表の読み取り、改定の台帳、見た値の記録をローカルで行います。統計を自動取得する道具ではありません。

新しく保存する凍結記録（JSON・Markdown）は所有者だけが読み書きできる権限（0600、umask でさらに制限される場合あり）で作成し、既存ファイルの権限は変えません。

## 上限と保存先の条件

- 凍結記録は JSON・Markdown 各 16 MiB、単独台帳は 32 MiB までです。記録集ごとに `pack.json` と `records.jsonl` の合計は 32 MiB までです。`PROVENANCE.md` は照合のみです。複数の台帳・記録集をまとめて読むときは合計 128 MiB までです。
- 表は1ファイル 64 MiB までです。.xlsx は展開後の合計も 64 MiB までです。既見ログは追記後も 64 MiB 以内に収めてください。
- .xlsx と .xls の真偽値は文字列 `TRUE`・`FALSE` として扱います。.xlsx の共有文字列は参照ごとに、.xls の文字列はセルごとに文字数を数えます。どちらも結合見出しをほかのセルに写した分を加え、合計 67,108,864 文字を超えると終了コード2で停止します。
- CSV は引用符内の改行を含む論理行あたり 1,048,576 文字までです。1欄には Python の `csv` の上限（既定で 131,072 文字）も適用されます。Excel（.xlsx）の ZIP 目録は 512 KiB・512 部品まで、XML は 1 部品あたり 16 MiB までです。
- Excel（.xlsx）は通常の単一ディスクの ZIP が対象で、ZIP64 は扱いません。古い形式の .xls は信頼できるファイルだけに使ってください。
- 結果や既見ログの保存には親フォルダの読み取り権限も必要です。Python の `dir_fd` が使えない環境では、これらの保存と記録集の読み取りは動作しません。

## 入れ方

Python 3.11 以上が必要です。まず版を確認します。

<!-- DEMO_EXPECT {"exit_code":0,"stdout_python_version":true} -->
```sh
python3 --version
```

成功のとき:

```text
Python 3.11.0
```

これは表示例です。末尾の番号は環境により異なります。

### PyPI から入れる場合

この版が PyPI に公開された後は、`uv tool install datumseal` で入れます。uv が無ければ仮想環境を作って入れます。`python3 -m venv .venv` のあと `.venv/bin/pip install datumseal` を実行し、`. .venv/bin/activate` で有効にしてから使います。OS の Python に直接 pip で入れると、`externally-managed-environment` で断られることがあります。

### PyPI から入れられない環境

本体の wheel と必須の `xlrd==2.0.2` を手元か別の取得先から導入できるようにしてください。手元の本体と xlrd の wheel を同じフォルダに置き、そのフォルダに移動してから、索引を使わずに
`uv tool install datumseal-0.3.1-py3-none-any.whl --no-index --find-links .` を実行します。
uv が無ければ `python3 -m venv .venv` のあと `.venv/bin/pip install datumseal-0.3.1-py3-none-any.whl --no-index --find-links .` を実行し、`. .venv/bin/activate` で有効にします。
ファイル名は手元の配布物に合わせてください。xlrd を使うのは .xls の読み取り時だけです。

### 導入の確認

次で `0.3.1` と表示されれば、導入を確認できます。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"0.3.1\n"} -->
```sh
datumseal --version
```

成功のとき:

```text
0.3.1
```

## 表を1つ読む：5分

新しい空の作業フォルダで、次の2つを順に実行します。すべて架空の例です。
最初に1列が年、もう1列が値の小さな CSV を作ります。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
printf 'DEMO_PERIOD,DEMO_SERIES\n2023,7\n' > DEMO_table.csv
```

成功のとき:

```text
（画面への表示はありません）
```

次に、この表を UTF-8 の文字コードで読みます。

<!-- DEMO_EXPECT {"exit_code":0,"status":"ok","rows_read":2,"row_counts.value":1} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"status":"ok","rows_read":2,"row_counts":{"value":1}}
```

`status: "ok"` と `row_counts.value: 1` なら値のある行を1行読めています。
`accepted`（読み取れた値）と `rejected_rows`（渡さなかった行）の双方を確認してください。元セルを保持し、見出し・注・空行も分類します。
CSV の `--header-row` はファイルの行番号、`--header-rows` は1または2です。複数の Excel シートがあれば `--sheet` が必要です。
既定の `strict` は問題行で値の受渡しを止めます。`--mode report` は一部の問題で続けますが、終了コードは1です。
注の下の値や見出し外の結合セルは report でも止まります。数式は評価しません。

## 結果をファイルに保存する

`--out` は命令の結果を保存し、標準出力には保存先を1行で表示します。既定は JSON です。下の `--json --out DEMO_read.json` の例では、JSON は `DEMO_read.json` から読みます。
既存ファイルへの上書きは拒否します。意図して置き換える場合だけ `--force` を付けてください。
`--force` は `--out` が必要で、入力や凍結記録の `--output` などを上書きする許可にはなりません。
親フォルダは先に用意し、入力・記録先とは別のファイルを指定します。

途中停止時の[以前の結果の判定条件と終了コード](02-codes.md)を確認してください。結果と既見ログの保存には専用のフォルダを使ってください。他者が同時に書き込める場所では安全な置き換えや片付けを保証できません。

`--format csv` は `findings` だけを UTF-8 CSV（`level,code,reason,where`）で出します。
表の値や全結果、`exit_code` は含みません。理由がなければ見出しだけです。
`--json` とは併用できません。`--out` がなければ標準出力に CSV を出します。
以下は先の架空表を使い、JSON の保存、明示的な上書き、CSV の保存を試します。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_read.json\n","json_file":"DEMO_read.json","result":{"exit_code":0,"status":"ok","row_counts.value":1}} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json --out DEMO_read.json
```

成功のとき:

```text
DEMO_read.json
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_read.json\n","json_file":"DEMO_read.json","result":{"exit_code":0,"status":"ok"}} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json --out DEMO_read.json --force
```

成功のとき:

```text
DEMO_read.json
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_findings.csv\n","csv_file":"DEMO_findings.csv","csv_rows":[]} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --format csv --out DEMO_findings.csv
```

成功のとき:

```text
DEMO_findings.csv
```

## 後の例の準備

後の例の準備として、架空の計画書を含むフォルダを作ります。

<!-- DEMO_EXPECT {"exit_code":0,"stdout_contains":"DEMO_READY"} -->
```sh
python3 - <<'PY_DEMO'
from pathlib import Path
Path("DEMO_study").mkdir()
Path("DEMO_study/DEMO_plan.md").write_text("DEMO_PLAN\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

成功のとき:

```text
DEMO_READY
```

## 凍結と照合

計画書を含むフォルダを SHA-256 で凍結し、現在のファイルと照合します。出力先には未使用の名前を指定します。

<!-- DEMO_EXPECT {"exit_code":0,"type":"manifest","schema_version":6,"files.0.path":"DEMO_plan.md"} -->
```sh
datumseal freeze DEMO_study --output DEMO_manifest.json --document DEMO_plan.md --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"type":"manifest","schema_version":6,"files":[{"path":"DEMO_plan.md"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"content_matches":true,"modified":[]} -->
```sh
datumseal verify DEMO_manifest.json DEMO_study --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"content_matches":true,"modified":[]}
```

`unchanged`・`moved`・`modified`・`added`・`removed` を確認します。移動の候補が複数ある場合は断定しません。
`verify` のフォルダを省略すると manifest の親を使うので、この例では明示指定が必要です。
`--judgment-code` は凍結したコードのハッシュと照合するだけで、コードを実行しません。
自己ハッシュは第三者の署名や時刻証明ではありません。既定で隠しファイル等を無視するので、対象と無視規則も確認してください。

## 見た値の記録

系列・期間・版・読者を追記します。時刻を省略した例なので、凍結との照合では時刻不明として「もう見た」とみなします。

<!-- DEMO_EXPECT {"exit_code":0,"kind":"result","records.0.series":"DEMO_SERIES"} -->
```sh
datumseal seen add DEMO_seen.jsonl --series DEMO_SERIES --period 2023 --vintage-id DEMO_V1 --who DEMO_READER --read-tool DEMO_TOOL --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"kind":"result","records":[{"series":"DEMO_SERIES"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"kind":"result","records.0.period":"2023"} -->
```sh
datumseal seen list DEMO_seen.jsonl --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"kind":"result","records":[{"period":"2023"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"exploratory":null,"matches":[]} -->
```sh
datumseal seen check DEMO_seen.jsonl --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"exploratory":null,"matches":[]}
```

<!-- DEMO_EXPECT {"exit_code":1,"exploratory":true,"findings.0.code":"time_uncertain"} -->
```sh
datumseal seen check DEMO_seen.jsonl --manifest DEMO_manifest.json --series DEMO_SERIES --period 2023 --json
```

この例で確認する結果（終了1）（JSON の一部）:

```json
{"exit_code":1,"exploratory":true,"findings":[{"code":"time_uncertain"}]}
```

最後の終了1は「すでに見たデータからの探索」の印です。分析結果を否定する判定ではありません。
`seen check` の manifest 省略はハッシュの鎖の検査だけです。`seen list` は `--json` を省略すると表を表示します。
実際に表を読んだ範囲は `read` の `--record-seen`、`--seen-who`、`--seen-vintage-id` でも追記できます。
手動一覧を取り込む場合は `seen add` の `--import` に UTF-8 JSON 配列または JSONL を指定し、個別項目とは併用しません。
既存のログが0バイトなら検査も追記も終了1で止まります。新規作成には未使用の名前を指定してください。末尾が行単位で失われると、残った行だけでは欠損を判別できません。似た系列名は別系列のまま候補として表示します。

### 共有するログの更新と移行

`seen add`（`--import` を含む）と `read --record-seen` は、更新後のログ全体を親フォルダ内の隔離された準備フォルダで作り、既存ファイルを一度に置き換えます。更新担当には既存ログの読取り・書込みに加え、親フォルダで隔離された準備フォルダを作成し、既存ファイルを置き換えられる権限が必要です。元の所有者・グループ・モード・アクセス制御リスト（ACL）を新しいファイルに保持して確認できる場合だけ更新します。ログへの追記権限だけがある配置や、権限・ACLを確認できない環境では、既存ログを保持して停止します。

既存ログを更新できるのは、ログの所有者（または root）だけです。所有者でない利用者は、書込み権や親フォルダの権限があっても、元の所有者を保てないため停止します。配置を移してもこの条件は変わりません。複数人で記録する場合は、ログを所有する1つのアカウントから追記するか、利用者ごとに別のログを使ってください。

exFAT のようにハードリンクを作れないファイルシステムでは、新しい既見ログを作成できず終了2になります（`--force` なしの `--out` も同じ理由で失敗します）。新しいログは APFS などで作成してから写してください。写した既存ログへの追記はできます。

配置を移行する場合は、必要な権限を持つ管理担当が更新を一時停止し、既存ログを保護された場所にバックアップしてください。移行先には、許可された更新担当だけが一時ファイルを作成してログを置換できるフォルダを用意します。ログをバイト単位でコピーし、移行先の所有者・グループ・モード・ACLが意図したアクセス範囲になっていることを確認します。バイトの一致と `seen check` の成功を確認してから、利用者の参照・更新先を切り替えます。

結果の表示・保存に失敗した場合は終了2です。標準エラーに「記録済み」とあれば、既見ログへの更新は確定しています。この場合の終了2は結果の表示・保存の失敗を示します。`seen list` で記録を確認できます。表示内容にかかわらず、同じ更新を再実行しないでください。一時リンクが残った場合は、管理担当が更新を一時停止し、警告に示された一時リンクとログのデバイス・inodeが一致することを確認します。削除するのはその一時リンクだけです。未確定の準備物が残った場合は、管理担当が更新を止め、警告に示された場所・所有者・種類を内容を開かずに確認し、準備データはログに取り込まないでください。

## 改定の台帳

台帳は UTF-8 の JSONL（1行1記録）です。次の命令で、利用者が書く8項目だけの短い2行を保存します。`citation` の中には5項目を書きます。空行は入れません。
版の名前 `vintage_id` は利用者が付ける名前で、改定の種類 `release_kind` とは別です。この例の `DEMO_BENCHMARK` は `comprehensive`、`DEMO_ANNUAL` は `annual` です。
[台帳に書く値の対応表](05-record-packs.md#台帳に書く値)に、英語の値・日本語の入力別名と選び方をまとめています。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
cat > DEMO_ledger.jsonl <<'DEMO_LEDGER'
{"statistic":"DEMO_STATISTIC","series":"DEMO_SERIES","vintage_id":"DEMO_BENCHMARK","release_date":"2026-07-01","release_kind":"comprehensive","revision_start":"1990","change_types":["reclassification"],"citation":{"title":"DEMO_notice","url":"https://example.invalid/DEMO","locator":"DEMO_section","quote":"DEMO_1990_onward","retrieved":"2026-08-02"}}
{"statistic":"DEMO_STATISTIC","series":"DEMO_SERIES","vintage_id":"DEMO_ANNUAL","release_date":"2026-08-01","release_kind":"annual","revision_start":"2023","change_types":["data_update"],"citation":{"title":"DEMO_notice","url":"https://example.invalid/DEMO","locator":"DEMO_section","quote":"DEMO_2023_to_2025","retrieved":"2026-08-02"}}
DEMO_LEDGER
printf '%s\n' DEMO_READY
```

成功のとき:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"ok":true} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"ok":true}
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_BENCHMARK"} -->
```sh
datumseal ledger asof DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2026-07-01 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_BENCHMARK"}}
```

`validate` は全行の項目・重複・改定範囲などを検査します。`asof` は指定日以下で最新の公表日・順番を選び、取り下げを除きます。
必須項目の欠け・選択肢の外の値は `invalid_record` で止まり、終了コードは1です。
`revision_end` は任意ですが、省略した終わりは不明のままです。次の `last-revision` は、対象期に重なる範囲を決められず終了1になります。

<!-- DEMO_EXPECT {"exit_code":1,"found":false,"selected":null,"findings.0.code":"unknown_revision_end"} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2026-09-01 --json
```

この例で確認する結果（終了1）（JSON の一部）:

```json
{"exit_code":1,"found":false,"selected":null,"findings":[{"code":"unknown_revision_end"}]}
```

成功する照会も試すため、この架空の引用の箇所で確認した範囲の終わりを追記します。`DEMO_1990_onward` は終わりなし（`open`）、`DEMO_2023_to_2025` は2025年までを意味する見本です。
実際の台帳では `unknown_records` の行番号と元の資料を確かめ、根拠がある場合だけ追記してください。省略から終わりを推測しません。
基準を絞る例のため、任意の `base` に英語の見本名も付けます。次の命令は、この節で作った `DEMO_ledger.jsonl` を更新します。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
import json
from pathlib import Path
path = Path("DEMO_ledger.jsonl")
rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
for row, end, base in zip(rows, ("open", "2025"), ("DEMO_BASE_2015", "DEMO_BASE_2020")):
    row.update(revision_end=end, base=base)
path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

成功のとき:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_BENCHMARK"} -->
```sh
datumseal ledger asof DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2026-09-01 --base DEMO_BASE_2015 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_BENCHMARK"}}
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_BENCHMARK","partial":false} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2026-09-01 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_BENCHMARK"},"partial":false}
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_ANNUAL","partial":false} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 2024 --date 2026-09-01 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_ANNUAL"},"partial":false}
```

<!-- DEMO_EXPECT {"exit_code":1,"found":false,"selected":null} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1980 --date 2026-09-01 --json
```

この例で確認する結果（終了1）（JSON の一部）:

```json
{"exit_code":1,"found":false,"selected":null}
```

`--base` は名前の完全一致で絞ります。基準年からの推測ではありません。
`last-revision` は年または年Q1〜Q4の対象期と改定範囲が重なる最後の版を選びます。年の一部だけなら `partial: true` です。
最後の命令は該当する版がない場合で、終了1です。

## 台帳と凍結をつなぐ

凍結時に指定日の版も記録する場合は、台帳を凍結フォルダ内に置き、`--ledger` にその相対パスを指定して `--asof` と併用します。
台帳の全系列が対象です。追加の系列は `--vintage-series`、基準の絞込みは `--base` で指定できます。
次の例は台帳をコピーして別の凍結記録を作ります。先の manifest は保持します。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
cp DEMO_ledger.jsonl DEMO_study/DEMO_ledger.jsonl
```

成功のとき:

```text
（画面への表示はありません）
```

<!-- DEMO_EXPECT {"exit_code":0,"vintages.entries.0.code":"selected","vintages.entries.0.vintage_id":"DEMO_ANNUAL"} -->
```sh
datumseal freeze DEMO_study --output DEMO_manifest_vintages.json --document DEMO_plan.md --ledger DEMO_ledger.jsonl --asof 2026-09-01 --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"vintages":{"entries":[{"code":"selected","vintage_id":"DEMO_ANNUAL"}]}}
```

<!-- DEMO_EXPECT {"exit_code":0,"content_matches":true} -->
```sh
datumseal verify DEMO_manifest_vintages.json DEMO_study --json
```

成功のとき（JSON の一部）:

```json
{"exit_code":0,"content_matches":true}
```

## 記録集フォルダ

[記録集の案内と実行例](05-record-packs.md)へ進んでください。空の作業場所で4ファイルの架空の記録集を作り、凍結・検査・照会まで実行できます。
理由が出たら[終了コードと理由](02-codes.md)、機械処理には[JSON と Schema](03-json.md)を参照してください。


## 付記：ソースから使う場合

ソースのルートで `python3 -m datumseal --help` を使えます。
この方法を使う場合は、例の `datumseal` を `python3 -m datumseal` に読み替えます。
