# 04 Calling from Stata and R

## Prepare an absolute path and a fresh workspace

[DEMO_call.R](../../examples/stata_r/DEMO_call.R) and [DEMO_call.do](../../examples/stata_r/DEMO_call.do) create a fabricated `DEMO_table.csv`, call the CLI, and read result files.

Open the sample you need in [`examples/stata_r/` at v0.2.0](https://github.com/vfsoftware/datumseal/tree/v0.2.0/examples/stata_r). Select the file, open `Raw`, and save it as `DEMO_call.R` for R or `DEMO_call.do` for Stata. Note the absolute path of the saved file.

Apps launched from the graphical interface do not inherit the terminal's PATH, so use the **absolute path** returned by `which datumseal` in a terminal.
If it is not found, check the installation location. Set `DEMO_CLI` to that value and `DEMO_DIR` to the absolute path of an existing, new empty directory.
Keep paths quoted, including spaces and Japanese characters. The samples stop if `DEMO_table.csv`, `DEMO_result.json`, or `DEMO_findings.csv` already exists.
Use another empty directory to run them again.

## R sample

Run the following command in a terminal. Replace the first argument with the absolute path of the saved `DEMO_call.R` and keep the quotes. `DEMO_CLI` and `DEMO_DIR` contain the values prepared above.

```text
Rscript "/absolute/path/to/DEMO_call.R" "$DEMO_CLI" "$DEMO_DIR"
```

The sample uses these two commands and environment variables, calling `/bin/sh` through `system2()`. These are excerpts from the actual sample.

```r
DEMO_JSON_COMMAND <- '"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --json --out "$DEMO_JSON"'
DEMO_CSV_COMMAND <- '"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --format csv --out "$DEMO_CSV"'
child_env <- c(paste0("DEMO_CLI=", shQuote(cli)),
               paste0("DEMO_INPUT=", shQuote(input)),
               paste0("DEMO_JSON=", shQuote(json_out)),
               paste0("DEMO_CSV=", shQuote(csv_out)))
```

With `jsonlite` available, it saves and reads JSON, comparing the `system2()` return value `status` with the file's `exit_code`.
In this invocation, `system2()` returns the CLI exit code. Inspect reasons for exits 1, 2, and 3 rather than passing them on as success.

```r
  status <- system2("/bin/sh", c("-c", shQuote(DEMO_JSON_COMMAND)), env = child_env)
  if (!file.exists(json_out)) stop("JSON を保存できませんでした。端末の理由を確認してください")
  result <- jsonlite::fromJSON(json_out)
  if (result$exit_code != status) stop("結果ファイルと終了コードが一致しません")
  print(result$findings)
```

Without `jsonlite`, the sample selects the CSV route. No additional component is needed: it reads the file with R's `read.csv()`.
CSV contains only findings, so use `status` for the exit code. A header-only CSV means zero findings.

```r
  status <- system2("/bin/sh", c("-c", shQuote(DEMO_CSV_COMMAND)), env = child_env)
  if (!file.exists(csv_out)) stop("CSV を保存できませんでした。端末の理由を確認してください")
  # CSV は findings の写し。JSON の exit_code などは含まない。
  findings <- read.csv(csv_out, fileEncoding = "UTF-8", stringsAsFactors = FALSE,
                       check.names = FALSE)
  print(findings)
```

## Stata sample

Run the following command in Stata 14 or later with Unicode support.
Keep the quotes and replace the three paths, in order, with the absolute path of the saved `DEMO_call.do`, the absolute path returned by `which datumseal`, and the absolute path of a fresh empty directory.

```text
do "/absolute/path/to/DEMO_call.do" "DEMO_CLI_ABSOLUTE_PATH" "DEMO_DIR_ABSOLUTE_PATH"
```

The sample builds shell-quoted local variables for paths and executes the following. Use the linked sample, including its quoting setup.

```stata
local DEMO_JSON_COMMAND `"`DEMO_CLI_SH' read `DEMO_INPUT_SH' --encoding utf-8 --json --out `DEMO_JSON_SH'"'
local DEMO_CSV_COMMAND `"`DEMO_CLI_SH' read `DEMO_INPUT_SH' --encoding utf-8 --format csv --out `DEMO_CSV_SH'"'
shell `DEMO_JSON_COMMAND'
```

Stata's `shell` does not return the CLI exit code. Instead of `_rc`, read `exit_code` from the new JSON saved with `--json --out`.
If the file is missing or unreadable, stop and inspect the displayed reason.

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

It then reads the same fabricated input again, saves findings as CSV, and displays them. JSON is the authoritative result.
CSV has no exit code: its existence alone is not success. Check the JSON and displayed reasons.

```stata
shell `DEMO_CSV_COMMAND'
confirm file `"$DEMO_CSV"'
preserve
import delimited using `"$DEMO_CSV"', varnames(1) encoding("utf-8") stringcols(_all) clear
list level code reason where, noobs
restore
```

## Try the same CLI commands in a terminal

Run this section alone, from top to bottom, in a new empty directory. It does not start R or Stata.
The last command demonstrates intentional `--force`. The sample files themselves require a fresh directory instead of overwriting results.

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

On success:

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

On success:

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

On success:

```text
DEMO_findings.csv
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout_contains":"DEMO_result.json","json_file":"DEMO_result.json","result":{"exit_code":0,"command":"read","status":"ok"}} -->
```sh
DEMO_CLI=$(cat DEMO_cli.txt)
"$DEMO_CLI" read "$PWD/DEMO_table.csv" --encoding utf-8 --json --out "$PWD/DEMO_result.json" --force
```

On success:

```text
DEMO_result.json
```

## Scope of verification

- The CSV route (`--format csv --out`) has been run and checked in actual R 4.6.2.
- The JSON route requires `jsonlite` and has not yet been checked in actual R.
- Stata has not been checked in the actual application. Verification covers the command strings in the sample through `/bin/sh` tests only.

These checks cover the stated scope and do not guarantee operation in every user environment.
[JSON format](03-json.md) / [Exit codes and save failures](02-codes.md)
