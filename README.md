計画書・コード・データの凍結と照合、表の読み取り、改定の台帳、見た値の記録を行う CLI です。 / A CLI for file freezing and comparison, table reading, revision ledgers, and records of values seen.
入力や判断の理由を手元に残す分析担当者向けです。 / For analysts keeping local records of their inputs and decisions.
まず [日本語のはじめに](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/01-start.md)・[English getting started](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/01-start.md)へ進んでください。

# Datumseal

- **凍結と照合**：計画書・コード・データをハッシュで凍結し、移動・変更・追加・欠落を照合します。
- **表の読み取り**：CSV・xlsx・xls の行を理由つきで分類し、問題行と元のセルを残します。
- **改定の台帳**：改定範囲と一次の引用を持つ台帳を検査し、指定日の版や対象期の最後の改定を調べます。複数の台帳・記録集を混ぜて読み、衝突時は `--prefer` で採る入力を指定できます。
- **見た値の記録**：系列・期間・版を追記し、凍結前に見た範囲を確認します。

統計の自動取得は行いません。自己ハッシュは第三者署名や時刻証明ではありません。

- **Freeze and compare** plans, code and data by hash to detect moved, changed, added or missing files.
- **Read tables** in CSV, .xlsx and .xls formats. Inspect row classifications, reasons and original cells.
- **Check revision ledgers** with revision ranges and source citations. Find the vintage as of a date or the last revision for a period. Combine ledgers and record packs and use `--prefer` to resolve conflicts.
- **Log values seen** by series, period and vintage to review what you saw before freezing.

Datumseal does not fetch statistics automatically. A self-hash provides neither a third-party signature nor proof of when a file existed.

## 用語 / Terms

- **凍結（freeze）**：フォルダ内のファイルのハッシュなどを記録に書き出すことです。ファイルを書き換え禁止にはしません。 / **Freeze:** write hashes and other details of the files in a folder to a record. It does not lock the files.
- **照合（verify）**：凍結記録と今のファイルを比べることです。 / **Verify:** compare a freeze record with the current files.
- **台帳（ledger）**：統計の改定を1行に1件ずつ書いたファイルです。 / **Ledger:** a file that lists statistical revisions, one per line.
- **記録集（record pack）**：改定の記録と出典の説明などを4つのファイルにまとめたフォルダです。 / **Record pack:** a folder of four files holding revision records, their sources and related details.
- **版（vintage と version）**：統計の版（vintage）はある時点で公表された数値の版、ソフトの版（version）は 0.3.1 のような Datumseal の番号です。 / **Vintage and version:** a data vintage is the figures as published at a point in time. A software version is a Datumseal release number such as 0.3.1.
- **既見ログ（seen log）**：どの系列・期間・版を誰が見たかを追記するファイルです。 / **Seen log:** a file where you record who saw which series, period and vintage.

## 対応する OS / Supported systems

macOS で確かめています。Linux と Windows では確かめていません。Windows の Python ではフォルダを開いたまま扱う仕組み（`dir_fd`）が使えないため、凍結（`freeze`）と照合（`verify`）、結果の保存、既見ログ、記録集の読み取りは動かない見込みです。
Tested on macOS. Not tested on Linux or Windows. Python on Windows does not support `dir_fd`, so `freeze`, `verify`, saving results, seen logs and reading record packs are not expected to work there.

## 入れ方 / Installation

Python 3.11 以上を `python3 --version` で確かめます。この版が PyPI に公開された後は、`uv tool install datumseal` で入れます。
uv が無ければ仮想環境を作って入れます。`python3 -m venv .venv` のあと `.venv/bin/pip install datumseal` を実行し、`. .venv/bin/activate` で有効にします。OS の Python に直接 pip で入れると、`externally-managed-environment` で断られることがあります。
`datumseal --version` で確認してください。PyPI に接続できない場合は、本体の wheel と必須の `xlrd==2.0.2` を手元か別の取得先から導入できるようにしてください。両方の wheel があるフォルダで `uv tool install datumseal --no-index --find-links .` を実行するか、仮想環境を作って `.venv/bin/pip install datumseal --no-index --find-links .` を実行します。xlrd を使うのは .xls の読み取り時だけです。

Check Python 3.11+ with `python3 --version`. Once this version is published on PyPI, install it with `uv tool install datumseal`. If uv is unavailable, use a virtual environment: run `python3 -m venv .venv`, then `.venv/bin/pip install datumseal`, and activate it with `. .venv/bin/activate`. Installing directly into the system Python with pip may be refused with `externally-managed-environment`.
Confirm with `datumseal --version`. Without PyPI access, make both the Datumseal wheel and the required `xlrd==2.0.2` available locally or from another package source. From the folder containing both wheels, run `uv tool install datumseal --no-index --find-links .`, or create a virtual environment and run `.venv/bin/pip install datumseal --no-index --find-links .`. Only .xls reading uses xlrd.

## 最短の例 / Shortest example

空のフォルダで順に実行します。架空の例です。 / Run these in order in an empty folder. All data is fabricated.

```sh
mkdir DEMO_study
printf 'DEMO_PLAN\n' > DEMO_study/DEMO_plan.md
datumseal freeze DEMO_study --output DEMO_manifest.json --document DEMO_plan.md --json
datumseal verify DEMO_manifest.json DEMO_study --json
```

出力の例（JSON の一部。上が freeze、下が verify） / Output excerpts (freeze first, then verify):

```text
{"exit_code":0,"type":"manifest","files":[{"path":"DEMO_plan.md"}]}
{"exit_code":0,"content_matches":true,"modified":[]}
```

## 0.2.2 から上げるとき / Upgrading from 0.2.2

上げる命令は、uv なら `uv tool upgrade datumseal`、仮想環境なら `.venv/bin/pip install -U datumseal` です。 / To upgrade, run `uv tool upgrade datumseal` with uv, or `.venv/bin/pip install -U datumseal` in a virtual environment.

### 0.2.2 で作った記録と結果 / Records and results created with 0.2.2

0.2.2 で作った凍結記録・台帳・記録集・既見ログ・`--out` の結果は、この版でもそのまま照合・追記・置き換えができ、この版で作った物も 0.2.2 で使えます（0.3.0 と 0.2.2 で両方向を試した範囲：`freeze` と `verify`、版の情報入りの凍結、`--out` の結果の置き換え、既見ログ、記録集 record.v3〜v5 の `ledger validate`・`asof`・`last-revision`）。ただし、16 MiB を超える凍結記録と 32 MiB を超える単独台帳は、この版では終了コード2で止まり読めません。その記録は 0.2.2 で照合してください（上限は入門ガイドにあります）。
Freeze records, ledgers, record packs, seen logs and `--out` results created with 0.2.2 can be verified, appended to and replaced with this version, and files created with this version work with 0.2.2 (tested both ways between 0.3.0 and 0.2.2: `freeze` and `verify`, freezes with version information, replacing `--out` results, seen logs, and `ledger validate`, `asof` and `last-revision` on record.v3 to v5 record packs). However, freeze records over 16 MiB and single ledgers over 32 MiB stop with exit code 2 in this version and cannot be read. Verify those records with 0.2.2 (the limits are listed in the getting started guide).

### .xlsx の真偽値 / Boolean values in .xlsx files

0.2.2 と新しい版で同じ表を読み、比べます。`DEMO_table.xlsx` はお手元の表に置き換え、`--sheet` などの指定は両方で同じにします。
Read the same table with 0.2.2 and the new version, then compare. Replace `DEMO_table.xlsx` with your table and use the same options, such as `--sheet`, for both.

```sh
python3 -m venv .venv-old
.venv-old/bin/pip install "datumseal==0.2.2"
.venv-old/bin/datumseal read DEMO_table.xlsx --json --out DEMO_old.json
datumseal read DEMO_table.xlsx --json --out DEMO_new.json
python3 -c 'import json; a, b = (json.load(open(p, encoding="utf-8")) for p in ("DEMO_old.json", "DEMO_new.json")); print([k for k in ("columns", "accepted", "rejected_rows") if a[k] != b[k]])'
```

最後の命令は、違いがある欄の名前を表示します（なければ `[]`）。真偽値は `accepted` と `rejected_rows` の `cells`（`1`→`TRUE`、`0`→`FALSE`）と `values` に出ます。`values` の `raw`・`value` が変わり、`kind` が `number` だったものは `text` になります。`tool_version` と `generated_at` は必ず違うので、ファイル全体は比べません。
The last command prints the names of the fields that differ, or `[]` if none do. Boolean values appear in `cells` (`1` becomes `TRUE`, `0` becomes `FALSE`) and `values` under `accepted` and `rejected_rows`. In `values`, `raw` and `value` change, and a `kind` of `number` becomes `text`. `tool_version` and `generated_at` always differ, so do not compare whole files.

もともと真偽値だった列 `x` を 1・0 に戻すには、R では `as.integer(x == "TRUE")`、Stata では `gen y = (x == "TRUE")` を使います。空欄が空の文字列なら0になりますが、R で `NA` になっている空欄は `NA` のままです。空の文字列も欠損にするなら、R は `ifelse(x == "", NA, as.integer(x == "TRUE"))`、Stata は `gen y = (x == "TRUE") if x != ""` です。
To turn a column `x` that held Boolean values back into 1 and 0, use `as.integer(x == "TRUE")` in R or `gen y = (x == "TRUE")` in Stata. Both turn a blank held as an empty string into 0, but in R a blank read as `NA` stays `NA`. To make empty strings missing too, use `ifelse(x == "", NA, as.integer(x == "TRUE"))` in R or `gen y = (x == "TRUE") if x != ""` in Stata.

### 前の版に戻す / Going back to 0.2.2

入れたときと同じ方法で戻し、`datumseal --version` で確かめます。 / Use the same method you installed with, then check with `datumseal --version`.

- uv：`uv tool install "datumseal==0.2.2"`
- 仮想環境 / Virtual environment：`.venv/bin/pip install "datumseal==0.2.2"`
- 以前 `--user` を付けた pip で入れた場合 / Installed earlier with pip and `--user`：`python3 -m pip install --user "datumseal==0.2.2"`

### 共有フォルダで凍結記録を読ませる / Letting others read a freeze record in a shared folder

記録の所有者が `chmod 640 DEMO_manifest.json` を実行すると、ファイルのグループに入っている人が読めます。グループは `ls -l DEMO_manifest.json` で確かめます。ほかの人にも読ませるなら `chmod 644 DEMO_manifest.json` です。どちらも、読む人にはフォルダに入る権限も必要です。Markdown の記録も保存した場合は、同じようにします。`--out` の結果と既見ログは 0.2.2 でも所有者だけ（0600）で、0.2.2 から権限が変わったのは凍結の JSON・Markdown だけです。
The owner of the record can run `chmod 640 DEMO_manifest.json` to let members of the file's group read it. Check the group with `ls -l DEMO_manifest.json`. To let everyone else read it too, use `chmod 644 DEMO_manifest.json`. Readers also need permission to enter the folder. Do the same for a Markdown record if you saved one. `--out` results and seen logs were already owner-only (0600) in 0.2.2. Only the permissions of JSON and Markdown freeze records changed.

## 説明書 / Manuals

| 内容 / Topic | 日本語 | English |
| --- | --- | --- |
| 入れ方・5分の例 / Getting started | [01 はじめに](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/01-start.md) | [01 Getting started](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/01-start.md) |
| 終了コード・直し方 / Exit codes and remedies | [02 終了コードと理由](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/02-codes.md) | [02 Exit codes and reasons](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/02-codes.md) |
| JSON と Schema / JSON and schemas | [03 JSON の形](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/03-json.md) | [03 JSON format](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/03-json.md) |
| Stata・R / Stata and R | [04 Stata・R](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/04-stata-r.md) | [04 Stata and R](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/04-stata-r.md) |
| 過去の版・記録集 / Past vintages and record packs | [05 記録集](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/05-record-packs.md) | [05 Record packs](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/05-record-packs.md) |

公開版の変化 / User-visible changes: [CHANGELOG](https://github.com/vfsoftware/datumseal/blob/v0.3.1/CHANGELOG.md)

## 改定の台帳 / Revision ledger

台帳の書き方と試し方は[日本語01](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/01-start.md)、値の対応表と記録集の使い方は[日本語05](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/ja/05-record-packs.md)へ進んでください。
See [English 01](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/01-start.md) to write and try a ledger, and [English 05](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/en/05-record-packs.md) for allowed values and record packs.

開発者向け / For developers: [台帳の開発・互換性の確認](https://github.com/vfsoftware/datumseal/blob/v0.3.1/docs/dev/ledger-development.md)
