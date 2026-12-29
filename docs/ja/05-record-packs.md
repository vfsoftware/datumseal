# 05 ALFRED との違い・Datumseal Records の案内

## ALFRED との違い

ALFRED は米国の一部の系列の公表時点別データを扱います。この道具は利用者自身が改定の台帳を持つため、国を問わず記録できます。
各記録には改定の開始・終わりと一次資料の引用（資料名、URL、箇所、引用文、取得日）を持たせます。
台帳の網羅性と引用の正確さは作成者が確かめる必要があります。自動収集や、実際の過去の数値を復元する機能はありません。

## 台帳に書く値

`release_kind` は公表の種類、`change_types` は変更の種類の配列です。表の日本語の値も入力の別名として受け付け、出力は英語の値になります。英語と日本語を混ぜても同じ値として扱います。
`group` は台帳に書く項目ではなく、変更の種類から決まる分類です。

### release_kind

| 英語の値 | 日本語の入力別名 |
| --- | --- |
| preliminary | 速報 |
| annual | 年次改定 |
| comprehensive | 包括改定・基準改定 |
| correction | 誤りの訂正 |
| withdrawal | 取り下げ |

### change_types / group

| 英語の値 | 日本語の入力別名 | group |
| --- | --- | --- |
| reclassification | 区分の付け替え | classification |
| method | 測り方の変更 | within_classification |
| source_data | 元データの変更 | within_classification |
| coverage | 範囲の変更 | within_classification |
| price_only | 価格だけ | price |
| data_update | 数値の更新 | within_classification |
| seasonal_adjustment | 季節調整の更新 | within_classification |
| rebasing | 基準年の変更 | price |
| presentation | 表章の変更 | classification |

| group | 日本語の意味 | English meaning |
| --- | --- | --- |
| classification | 区分の変更 | Classification changes |
| within_classification | 同じ区分内の変更 | Changes within a classification |
| price | 価格の変更 | Price changes |

`seasonal_adjustment`・`rebasing`・`presentation` とその日本語の別名は、`schema_version` を省略するか整数の `5` を指定した行で使えます。旧版では使えません。
`rebasing` は価格の指数・連鎖の実質値の参照年（基準年）が変わる場合に限ります。名目も変わる再基準は `source_data` を使います。
必須項目の欠け・選択肢の外の値は `invalid_record` で止まり、終了コードは1です。

## Datumseal Records の形と読み方

Datumseal Records は改定の記録集です。直下に `records.jsonl`、`PROVENANCE.md`、`pack.json`、`manifest.json` の4つの通常ファイルを置きます。
余分なファイル・フォルダ・リンクがある場合は止まります。作業用のメモは記録集の外に置いてください。

| ファイル | 読み方 |
| --- | --- |
| records.jsonl | 改定記録。統計・系列・版、公表日・同日の順番、改定範囲、変更の種類、元の資料からの引用を確認します。 |
| PROVENANCE.md | 出典、加工した主体と内容、免責、窓口などの説明を読みます。 |
| pack.json | 記録集の版、対象年・順番、公表日、直前版の印、記録の Schema、統計の一覧を確認します。 |
| manifest.json | 本文3ファイルの凍結記録。ハッシュと場所の一致を先に検査します。 |

フォルダを `ledger validate`・`ledger asof`・`ledger last-revision` に渡せます。
最初に manifest と本文の一致を検査し、次に構成・pack の情報・台帳を確認します。不整合があれば部分的な結果も渡しません。
照合した時点の中身で検査し、その後にファイルが変わっても混ざりません。
新しい記録集は pack の `schema_version: 2` と `record_schema: "record.v5"` を使い、各行の版は省略または5にそろえます。
旧記録集 v1 の `record.v3`・`record.v4` は元の版のまま検査できます。v4・v5 の `verification` は任意ですが、付けるなら
`checked_on` と `checked_by` が必要です。`checked_by` は `independent_reviewer`、`compiler`、`automated_check` のいずれかです。
これは確認したことの記録であり、引用の真実性を自動保証する印ではありません。
`supersedes` は直前の記録集の版を示す文字列または null で、過去の記録集を自動探索しません。
記録集がなくても、自分の台帳ファイルで同じ照会ができます。

## 空の場所で記録集を試す

すべて架空の内容です。この章だけを新しい空の作業場所で実行します。Python の準備と導入は[はじめに](01-start.md)を参照してください。

<!-- DEMO_EXPECT {"exit_code":0,"json_lines":[{"exit_code":0,"type":"manifest","schema_version":6},{"exit_code":0,"ok":true},{"exit_code":0,"selected.vintage_id":"DEMO_V1"},{"exit_code":0,"selected.vintage_id":"DEMO_V1","partial":false}]} -->
<!-- DEMO_PACK_BEGIN -->
```sh
mkdir DEMO_pack
tool_version=$(datumseal --version)
python3 - "$tool_version" <<'PY_DEMO'
import json
from pathlib import Path
import sys
root = Path("DEMO_pack")
row = dict(
    statistic="DEMO_STATISTIC", series="DEMO_SERIES", vintage_id="DEMO_V1",
    release_date="2026-07-01", release_kind="annual", revision_start="1990",
    revision_end="open", change_types=["data_update"],
    citation=dict(title="DEMO_source", url="https://example.invalid/demo",
        locator="DEMO_section", quote="DEMO_update", retrieved="2026-07-02"),
    verification=dict(checked_on="2027-01-10", checked_by="independent_reviewer"))
(root / "records.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
(root / "PROVENANCE.md").write_text(
    "Source: DEMO_source. Transformation by: DEMO_compiler, fabricated rows.\n"
    "Disclaimer: DEMO_example only. Contact: DEMO_contact (fictional).\n", encoding="utf-8")
pack = dict(schema_version=2, tool_version=sys.argv[1], pack_version="2027-1",
    pack_year=2027, pack_seq=1, published_on="2027-01-15", supersedes=None,
    record_schema="record.v5", statistics=["DEMO_STATISTIC"])
(root / "pack.json").write_text(json.dumps(pack, ensure_ascii=False) + "\n", encoding="utf-8")
PY_DEMO
datumseal freeze DEMO_pack --output DEMO_pack/manifest.json --json
datumseal ledger validate DEMO_pack --json
datumseal ledger asof DEMO_pack --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2027-02-01 --json
datumseal ledger last-revision DEMO_pack --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2027-02-01 --json
```

成功のとき（JSON の一部）:

```jsonl
{"exit_code":0,"type":"manifest","schema_version":6}
{"exit_code":0,"ok":true}
{"exit_code":0,"selected":{"vintage_id":"DEMO_V1"}}
{"exit_code":0,"selected":{"vintage_id":"DEMO_V1"},"partial":false}
```
<!-- DEMO_PACK_END -->

配布された記録集は作り直して凍結し直さず、まずそのまま検査してください。自分が内容を更新するときは根拠を確かめ、別の版として保存します。
見本の入力値は日英の説明書で同じ英語の値です。日本語の入力別名は上の対応表を参照してください。
[終了コードと直し方](02-codes.md)・[入力と結果の Schema](03-json.md)も参照してください。


## 複数の台帳・記録集を読む

3つの台帳命令は入力を1つ以上受け取り、台帳ファイルと記録集フォルダを混ぜて渡せます。入力順に検査し、最初に止まった入力の理由と終了コードを返します。1つでも不正なら、他の入力の記録も部分的には渡しません。

同じ鍵（`statistic`・`series`・`vintage_id`・`change_types`・`revision_start`）を持つ記録を比べます。比較する中身は、版や省略した値を揃えた後の記録です。`change_types` が違えば別の鍵です。`base` は鍵に含まれないため、基準だけが違うと衝突します。

| code | 読み方 |
| --- | --- |
| source_conflict | 同じ鍵で中身が違い、採る入力を決められません。3命令とも終了1、部分的な記録も返しません。asof・last-revision は command_error です。 |
| source_preferred | 衝突した記録には `--prefer` の入力を採りました。続の印で、この印だけでは終了コードは変わりません。 |
| duplicate_identical | 同じ鍵で中身まで同じなので1件にまとめ、最初の入力を出所にしました。続の印で、この印だけでは終了コードは変わりません。 |

`--prefer` は渡した位置引数と文字列が完全に一致する入力だけを指します。`DEMO_pack`・`./DEMO_pack`・`DEMO_pack/` は別の文字列です。一致しなければ終了2です。衝突のない記録はそのまま残り、同じ中身の記録の出所は `--prefer` があっても最初の入力です。

### 出所と行番号

| 項目 | 読み方 |
| --- | --- |
| sources | 入力順の一覧。添字は0始まりです。 |
| sources[i].kind | 台帳は ledger、記録集は pack。 |
| sources[i].name | 入力の末尾の名前。`.`・`..` は解決された入力フォルダ名になり、付けたフォルダ名が結果に残ります。 |
| sources[i].sha256 | 台帳ファイルの本文、または記録集の manifest.json の SHA-256。 |
| sources[i].pack_version | 記録集の版。台帳では null。 |
| sources[i].records | 束ねた後に、その入力のものとして残った記録の数。同じ中身で後に回った入力や、--prefer で捨てた入力は0になります。 |
| record_sources | records と同じ長さ。record_sources[j] は records[j] の出所の sources 添字です。 |
| selected_source | 選択された記録の sources 添字。asof・last-revision の項目で、未選択なら null。 |

選ばれた版の先頭の1件を `asof` は `selected` に返します。`last-revision` では、その版で対象期に重なると確認できた候補の先頭を返します。台帳の `records` から `release_kind` が `withdrawal` の行を除き、`statistic`・`series`・`release_date`・`release_seq`・`vintage_id`・`base` が `selected` と一致する全行を確認します（`base` の省略は空文字）。複数行あれば、`selected_is_one_of_many` は対象期外も含む全行の件数と場所を示します（終了コードは変わりません）。`selected.change_types` は代表行だけの情報です。

入力が複数のとき、止の `where` は `source:<i>;`（渡した順の0始まり）で始まります。衝突は関わる入力を並べ、例えば `source:0;source:1;key:[…]` になります。
asof と last-revision の `ambiguous_release`・`selected_is_one_of_many`、last-revision の `unknown_revision_end` は `source:<i>;line:<その入力の元の行>` を使い、必要なら項目名が続きます。複数の行はこの組を `;` で区切って並べます。
`unknown_records[].line` は整数で、その入力の元の行です。束ねた records の添字ではありません。対応する finding の `where` で入力も確認してください。入力が1つのときは従来の行番号表記です。

基準の後退（`base_regression`）は入力ごとにだけ調べます。入力をまたぐ基準の後退は調べないので、この印が無くても入力間の基準の順序を保証しません。

### 衝突と採用を試す

次の例は、この章で作った DEMO_pack に続けて実行します。同じ記録を台帳にコピーし、中身が同じ場合と、架空の引用文だけを変えて衝突する場合を試します。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
cp DEMO_pack/records.jsonl DEMO_ledger.jsonl
```

成功のとき:

```text
（画面への表示はありません）
```

<!-- DEMO_EXPECT {"exit_code":0,"schema_version":4,"sources.0.records":1,"sources.1.records":0,"record_sources":[0],"findings.0.code":"duplicate_identical"} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl DEMO_pack --json
```

成功のとき:

```json
{"exit_code":0,"schema_version":4,"sources":[{"records":1},{"records":0}],"record_sources":[0],"findings":[{"code":"duplicate_identical"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
import json
from pathlib import Path
path = Path("DEMO_ledger.jsonl")
row = json.loads(path.read_text(encoding="utf-8"))
row["citation"]["quote"] = "DEMO_alternative_quote"
path.write_text(json.dumps(row) + "\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

成功のとき:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":1,"ok":false,"records":[],"findings.0.code":"source_conflict"} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl DEMO_pack --json
```

この例で確認する結果（終了1）:

```json
{"exit_code":1,"ok":false,"records":[],"findings":[{"code":"source_conflict"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"sources.0.records":0,"sources.1.records":1,"record_sources":[1],"selected_source":1,"findings.0.code":"source_preferred"} -->
```sh
datumseal ledger asof DEMO_ledger.jsonl DEMO_pack --prefer DEMO_pack --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2027-02-01 --json
```

成功のとき:

```json
{"exit_code":0,"sources":[{"records":0},{"records":1}],"record_sources":[1],"selected_source":1,"findings":[{"code":"source_preferred"}]}
```

<!-- DEMO_EXPECT {"exit_code":2,"findings.0.code":"usage_error"} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl DEMO_pack --prefer ./DEMO_pack --json
```

この例で確認する結果（終了2）:

```json
{"exit_code":2,"findings":[{"code":"usage_error"}]}
```

## 記録集を含めて凍結する

記録集を凍結するフォルダの中に置き、`--ledger` にルートからの相対パスを `--asof` と一緒に指定します。記録集のフォルダでも台帳ファイルでも、末尾に `/` を付けると終了2で止まります。`DEMO_pack/records.jsonl` を渡すと通常の台帳（kind: ledger）になり、記録集としての照合を通しません。
凍結には記録集の4ファイルすべてを含めます。フォルダの外の記録集、不正な記録集、無視や除外で一部が欠ける指定は終了2です。
次は元の記録集をコピーして使う架空の例です。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
mkdir DEMO_study
cp -R DEMO_pack DEMO_study/DEMO_pack
```

成功のとき:

```text
（画面への表示はありません）
```

<!-- DEMO_EXPECT {"exit_code":0,"schema_version":6,"vintages.ledger.kind":"pack","vintages.ledger.pack_version":"2027-1","vintages.ledger.path":"DEMO_pack/records.jsonl","vintages.entries.0.vintage_id":"DEMO_V1"} -->
```sh
datumseal freeze DEMO_study --output DEMO_manifest_pack.json --ledger DEMO_pack --asof 2027-02-01 --json
```

成功のとき:

```json
{"exit_code":0,"schema_version":6,"vintages":{"ledger":{"kind":"pack","pack_version":"2027-1","path":"DEMO_pack/records.jsonl"},"entries":[{"vintage_id":"DEMO_V1"}]}}
```

manifest 6 の `vintages.ledger.sha256` は records.jsonl の本文、`pack_manifest_sha256` は記録集の manifest.json のハッシュです。`kind: "pack"` と `pack_version` も残ります。通常の台帳では `kind: "ledger"` で記録集用の2項目はありません。

`verify` は凍結時に指定した記録集の4点を元の場所で照合します。別のファイルを記録集に移し入れても、研究フォルダ内での移動として照合が通る場合があります。無視されるファイルの追加も照合に出ないことがあります。記録集を使う前に、フォルダ全体を `datumseal ledger validate DEMO_study/DEMO_pack --json` で別途検査してください。余分なファイルがあれば記録集の検査は止まります。

<!-- DEMO_EXPECT {"exit_code":0,"content_matches":true} -->
```sh
datumseal verify DEMO_manifest_pack.json DEMO_study --json
```

成功のとき:

```json
{"exit_code":0,"content_matches":true}
```
凍結したコピーの records.jsonl に空白を1文字足すと、内容の差になります。

<!-- DEMO_EXPECT {"exit_code":1,"content_matches":false,"findings.0.code":"vintage_ledger_changed","findings.1.code":"content_difference"} -->
```sh
printf ' ' >> DEMO_study/DEMO_pack/records.jsonl
datumseal verify DEMO_manifest_pack.json DEMO_study --json
```

この例で確認する結果（終了1）:

```json
{"exit_code":1,"content_matches":false,"findings":[{"code":"vintage_ledger_changed"},{"code":"content_difference"}]}
```
本文を元に戻し、今度は記録集の manifest.json だけに空白を足します。これも差として報告されます。

<!-- DEMO_EXPECT {"exit_code":1,"content_matches":false,"findings.0.code":"content_difference"} -->
```sh
cp DEMO_pack/records.jsonl DEMO_study/DEMO_pack/records.jsonl
printf ' ' >> DEMO_study/DEMO_pack/manifest.json
datumseal verify DEMO_manifest_pack.json DEMO_study --json
```

この例で確認する結果（終了1）:

```json
{"exit_code":1,"content_matches":false,"findings":[{"code":"content_difference"}]}
```
