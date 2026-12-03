# 04 Stata・R からの使い方

## 絶対パスと新しい作業場所を用意する

[DEMO_call.R](../../examples/stata_r/DEMO_call.R) と [DEMO_call.do](../../examples/stata_r/DEMO_call.do) は、架空の `DEMO_table.csv` を作り、CLI を呼んで結果ファイルを読みます。

使う見本を [v0.2.0 の `examples/stata_r/`](https://github.com/vfsoftware/datumseal/tree/v0.2.0/examples/stata_r) で開きます。ファイルを選んで `Raw` を開き、R なら `DEMO_call.R`、Stata なら `DEMO_call.do` の名前で手元に保存します。保存先の絶対パスを控えてください。

画面から起動したアプリは端末の PATH を受け継がないため、端末の `which datumseal` が返す**絶対パス**を使います。
見つからなければ導入先を確認してください。以下の `DEMO_CLI` にその値を、`DEMO_DIR` に既存の新しい空フォルダの絶対パスを指定します。
空白・日本語を含むパスも引用したまま渡します。見本は既存の `DEMO_table.csv`・`DEMO_result.json`・`DEMO_findings.csv` があると止まります。
再実行には別の空フォルダを使ってください。

## R の見本

端末で次の命令を実行します。第1引数は保存した `DEMO_call.R` の絶対パスに置き換え、引用符は残します。`DEMO_CLI` と `DEMO_DIR` は上で用意した値です。

```text
Rscript "/absolute/path/to/DEMO_call.R" "$DEMO_CLI" "$DEMO_DIR"
```

見本は次の2命令と環境変数を用い、`system2()` から `/bin/sh` を呼びます。抜粋は見本そのものです。

```r
DEMO_JSON_COMMAND <- '"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --json --out "$DEMO_JSON"'
DEMO_CSV_COMMAND <- '"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --format csv --out "$DEMO_CSV"'
child_env <- c(paste0("DEMO_CLI=", shQuote(cli)),
               paste0("DEMO_INPUT=", shQuote(input)),
               paste0("DEMO_JSON=", shQuote(json_out)),
               paste0("DEMO_CSV=", shQuote(csv_out)))
```

`jsonlite` がある場合は JSON を保存して読み、`system2()` の戻り値 `status` とファイルの `exit_code` を照合します。
この呼び方では `system2()` が CLI の終了コードを返します。終了1・2・3も理由を確認し、成功として渡しません。

```r
  status <- system2("/bin/sh", c("-c", shQuote(DEMO_JSON_COMMAND)), env = child_env)
  if (!file.exists(json_out)) stop("JSON を保存できませんでした。端末の理由を確認してください")
  result <- jsonlite::fromJSON(json_out)
  if (result$exit_code != status) stop("結果ファイルと終了コードが一致しません")
  print(result$findings)
```

`jsonlite` がなければ CSV の経路を選びます。外の部品の追加は不要で、R の `read.csv()` で読みます。
CSV は findings だけなので、終了コードには `status` を使います。見出しだけなら理由は0件です。

```r
  status <- system2("/bin/sh", c("-c", shQuote(DEMO_CSV_COMMAND)), env = child_env)
  if (!file.exists(csv_out)) stop("CSV を保存できませんでした。端末の理由を確認してください")
  # CSV は findings の写し。JSON の exit_code などは含まない。
  findings <- read.csv(csv_out, fileEncoding = "UTF-8", stringsAsFactors = FALSE,
                       check.names = FALSE)
  print(findings)
```

## Stata の見本

Unicode を扱える Stata 14 以上で、次の命令を実行します。
引用符を残したまま、3つのパスを順に、保存した `DEMO_call.do` の絶対パス、`which datumseal` が返した絶対パス、新しい空フォルダの絶対パスに置き換えます。

```text
do "/absolute/path/to/DEMO_call.do" "DEMO_CLI_ABSOLUTE_PATH" "DEMO_DIR_ABSOLUTE_PATH"
```

見本はパスを引用したローカル変数を組み立て、次を実行します。引用の組立ても含めてリンク先の見本を使ってください。

```stata
local DEMO_JSON_COMMAND `"`DEMO_CLI_SH' read `DEMO_INPUT_SH' --encoding utf-8 --json --out `DEMO_JSON_SH'"'
local DEMO_CSV_COMMAND `"`DEMO_CLI_SH' read `DEMO_INPUT_SH' --encoding utf-8 --format csv --out `DEMO_CSV_SH'"'
shell `DEMO_JSON_COMMAND'
```

Stata の `shell` は CLI の終了コードを返しません。`_rc` を使わず、`--json --out` で保存した新規 JSON の `exit_code` を読みます。
ファイルがない・読めない場合は画面の理由を確認して止めます。

```stata
confirm file `"$DEMO_JSON"'
tempname DEMO_result_handle
file open `DEMO_result_handle' using `"$DEMO_JSON"', read text
file read `DEMO_result_handle' DEMO_json_line
file close `DEMO_result_handle'
if !regexm(`"`DEMO_json_line'"', `""exit_code"[ ]*:[ ]*([0-3])"') {
    display as error "JSON の exit_code を読めません"
    exit 198
}
local DEMO_exit = real(regexs(1))
display "CLI 終了コード: `DEMO_exit'"
```

次に同じ架空入力をもう一度読み、findings の CSV を保存して表示します。JSON が結果の正本です。
CSV には終了コードがないため、CSV の存在だけを成功と見なさず、JSON と画面の理由を確認します。

```stata
shell `DEMO_CSV_COMMAND'
confirm file `"$DEMO_CSV"'
preserve
import delimited using `"$DEMO_CSV"', varnames(1) encoding("utf-8") stringcols(_all) clear
list level code reason where, noobs
restore
```

## 同じ CLI 命令を端末で試す

この節だけを新しい空の作業場所で上から実行できます。R・Stata は起動しません。
最後の命令は意図した `--force` の例です。見本ファイル自身は上書きせず、新しいフォルダを要求します。

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
which datumseal > DEMO_cli.txt
python3 - <<'PY_DEMO'
from pathlib import Path
cli = Path(Path("DEMO_cli.txt").read_text().strip())
assert cli.is_absolute() and cli.is_file()
Path("DEMO_table.csv").write_text("year,DEMO_value\n2023,4\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

成功のとき:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout_contains":"DEMO_result.json","json_file":"DEMO_result.json","result":{"exit_code":0,"command":"read","status":"ok"}} -->
```sh
DEMO_CLI=$(cat DEMO_cli.txt)
DEMO_INPUT="$PWD/DEMO_table.csv"
DEMO_JSON="$PWD/DEMO_result.json"
"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --json --out "$DEMO_JSON"
```

成功のとき:

```text
DEMO_result.json
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout_contains":"DEMO_findings.csv","csv_file":"DEMO_findings.csv","csv_rows":[]} -->
```sh
DEMO_CLI=$(cat DEMO_cli.txt)
DEMO_INPUT="$PWD/DEMO_table.csv"
DEMO_CSV="$PWD/DEMO_findings.csv"
"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --format csv --out "$DEMO_CSV"
```

成功のとき:

```text
DEMO_findings.csv
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout_contains":"DEMO_result.json","json_file":"DEMO_result.json","result":{"exit_code":0,"command":"read","status":"ok"}} -->
```sh
DEMO_CLI=$(cat DEMO_cli.txt)
"$DEMO_CLI" read "$PWD/DEMO_table.csv" --encoding utf-8 --json --out "$PWD/DEMO_result.json" --force
```

成功のとき:

```text
DEMO_result.json
```

## 確かめた範囲

- R 4.6.2 で CSV の経路（`--format csv --out`）は実物で動かして確認済みです。
- JSON の経路は `jsonlite` が必要で、実物の R ではまだ確認していません。
- Stata は実物では確認していません。見本内のコマンド文字列を `/bin/sh` 経由の試験で確認した範囲です。

これらは上記の範囲の確認であり、各利用環境での動作を保証するものではありません。
[JSON の形](03-json.md) / [終了コードと保存失敗](02-codes.md)
