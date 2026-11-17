# DEMO_ の架空入力だけを作る。既存の空でない作業場所とは分けて実行する。
# Rscript DEMO_call.R <datumseal の絶対パス> <既存の DEMO 作業フォルダ>
# R 本体は本体製品に不要。jsonlite がなければ UTF-8 CSV を読む。
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2L) stop("CLI の絶対パスと DEMO 作業フォルダを指定してください")
cli <- normalizePath(args[1], mustWork = TRUE)
folder <- normalizePath(args[2], mustWork = TRUE)
input <- file.path(folder, "DEMO_table.csv")
json_out <- file.path(folder, "DEMO_result.json")
csv_out <- file.path(folder, "DEMO_findings.csv")
if (any(file.exists(c(input, json_out, csv_out)))) {
  stop("DEMO の入出力が既にあります。新しい作業フォルダを指定してください")
}
writeLines(c("year,DEMO_value", "2023,4"), input, useBytes = TRUE)

# この2つの文字列を試験が抽出し、実際の /bin/sh で実行する。
DEMO_JSON_COMMAND <- '"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --json --out "$DEMO_JSON"'
DEMO_CSV_COMMAND <- '"$DEMO_CLI" read "$DEMO_INPUT" --encoding utf-8 --format csv --out "$DEMO_CSV"'
child_env <- c(paste0("DEMO_CLI=", shQuote(cli)),
               paste0("DEMO_INPUT=", shQuote(input)),
               paste0("DEMO_JSON=", shQuote(json_out)),
               paste0("DEMO_CSV=", shQuote(csv_out)))

if (requireNamespace("jsonlite", quietly = TRUE)) {
  status <- system2("/bin/sh", c("-c", shQuote(DEMO_JSON_COMMAND)), env = child_env)
  if (!file.exists(json_out)) stop("JSON を保存できませんでした。端末の理由を確認してください")
  result <- jsonlite::fromJSON(json_out)
  if (result$exit_code != status) stop("結果ファイルと終了コードが一致しません")
  print(result$findings)
} else {
  status <- system2("/bin/sh", c("-c", shQuote(DEMO_CSV_COMMAND)), env = child_env)
  if (!file.exists(csv_out)) stop("CSV を保存できませんでした。端末の理由を確認してください")
  # CSV は findings の写し。JSON の exit_code などは含まない。
  findings <- read.csv(csv_out, fileEncoding = "UTF-8", stringsAsFactors = FALSE,
                       check.names = FALSE)
  print(findings)
}
message("CLI 終了コード: ", status)
if (status != 0L) stop("CLI が停止または要確認を返しました。理由を確認してください")
