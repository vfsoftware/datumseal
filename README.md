計画書・コード・データの凍結と照合、表の読み取り、改定の台帳、見た値の記録を行う CLI です。 / A CLI for file freezing and comparison, table reading, revision ledgers, and records of values seen.
入力や判断の理由を手元に残す分析担当者向けです。 / For analysts keeping local records of their inputs and decisions.
まず [日本語のはじめに](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/01-start.md)・[English getting started](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/01-start.md)へ進んでください。

# Datumseal

- **凍結と照合**：計画書・コード・データをハッシュで凍結し、移動・変更・追加・欠落を照合します。
- **表の読み取り**：CSV・xlsx・xls の行を理由つきで分類し、問題行と元のセルを残します。
- **改定の台帳**：改定範囲と一次の引用を持つ台帳を検査し、指定日の版や対象期の最後の改定を調べます。複数の台帳・記録集を混ぜて読み、衝突時は `--prefer` で採る入力を指定できます。
- **見た値の記録**：系列・期間・版を追記し、凍結前に見た範囲を確認します。

統計の自動取得は行いません。自己ハッシュは第三者署名や時刻証明ではありません。

## 入れ方 / Installation

Python 3.11 以上を `python3 --version` で確かめ、PyPI から
`uv tool install datumseal` で入れます。
uv が無ければ `python3 -m pip install --user datumseal` を使います。
`datumseal --version` で確認してください。xlrd は自動で入り、.xls の読み取りだけに使います。

Check Python 3.11+ with `python3 --version`, install from PyPI using `uv tool install datumseal` or `python3 -m pip install --user datumseal`,
and confirm with `datumseal --version`. pip and uv install xlrd automatically for .xls reading.
Follow the first example in the manual below.

## 説明書 / Manuals

| 内容 / Topic | 日本語 | English |
| --- | --- | --- |
| 入れ方・5分の例 / Getting started | [01 はじめに](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/01-start.md) | [01 Getting started](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/01-start.md) |
| 終了コード・直し方 / Exit codes and remedies | [02 終了コードと理由](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/02-codes.md) | [02 Exit codes and reasons](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/02-codes.md) |
| JSON と Schema / JSON and schemas | [03 JSON の形](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/03-json.md) | [03 JSON format](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/03-json.md) |
| Stata・R / Stata and R | [04 Stata・R](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/04-stata-r.md) | [04 Stata and R](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/04-stata-r.md) |
| 過去の版・記録集 / Past vintages and record packs | [05 記録集](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/05-record-packs.md) | [05 Record packs](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/05-record-packs.md) |

公開版の変化 / User-visible changes: [CHANGELOG](https://github.com/vfsoftware/datumseal/blob/v0.2.2/CHANGELOG.md)

## 改定の台帳 / Revision ledger

台帳の書き方と試し方は[日本語01](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/01-start.md)、値の対応表と記録集の使い方は[日本語05](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/ja/05-record-packs.md)へ進んでください。
See [English 01](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/01-start.md) to write and try a ledger, and [English 05](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/en/05-record-packs.md) for allowed values and record packs.

開発者向け / For developers: [台帳の開発・互換性の確認](https://github.com/vfsoftware/datumseal/blob/v0.2.2/docs/dev/ledger-development.md)
