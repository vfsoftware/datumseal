* DEMO_ の架空入力だけ。Unicode を扱える Stata 14 以上で使う見本。
* do DEMO_call.do "datumseal の絶対パス" "既存の DEMO 作業フォルダ"
* Stata 本体は未実行。中のコマンド文字列だけ /bin/sh で検証している。
version 14.0
args DEMO_cli DEMO_dir
if `"`DEMO_cli'"' == "" | `"`DEMO_dir'"' == "" {
    display as error "CLI の絶対パスと DEMO 作業フォルダを指定してください"
    exit 198
}
global DEMO_CLI `"`DEMO_cli'"'
global DEMO_INPUT `"`DEMO_dir'/DEMO_table.csv"'
global DEMO_JSON `"`DEMO_dir'/DEMO_result.json"'
global DEMO_CSV `"`DEMO_dir'/DEMO_findings.csv"'
confirm new file `"$DEMO_INPUT"'
confirm new file `"$DEMO_JSON"'
confirm new file `"$DEMO_CSV"'
tempname DEMO_input_handle
file open `DEMO_input_handle' using `"$DEMO_INPUT"', write text
file write `DEMO_input_handle' "year,DEMO_value" _n "2023,4" _n
file close `DEMO_input_handle'

* POSIX shell の単一引用。名前の単一引用符は '"'"' に置換する。
* シェルに渡る前のマクロ展開でも、引用符・$・逆引用符を文字として保つ。
local DEMO_QUOTE = char(39) + char(34) + char(39) + char(34) + char(39)
local DEMO_CLI_SH = char(39) + subinstr(`"$DEMO_CLI"', char(39), `"`DEMO_QUOTE'"', .) + char(39)
local DEMO_INPUT_SH = char(39) + subinstr(`"$DEMO_INPUT"', char(39), `"`DEMO_QUOTE'"', .) + char(39)
local DEMO_JSON_SH = char(39) + subinstr(`"$DEMO_JSON"', char(39), `"`DEMO_QUOTE'"', .) + char(39)
local DEMO_CSV_SH = char(39) + subinstr(`"$DEMO_CSV"', char(39), `"`DEMO_QUOTE'"', .) + char(39)
* この文字列自体を試験が抽出して /bin/sh で実行する。
local DEMO_JSON_COMMAND `"`DEMO_CLI_SH' read `DEMO_INPUT_SH' --encoding utf-8 --json --out `DEMO_JSON_SH'"'
local DEMO_CSV_COMMAND `"`DEMO_CLI_SH' read `DEMO_INPUT_SH' --encoding utf-8 --format csv --out `DEMO_CSV_SH'"'
shell `DEMO_JSON_COMMAND'
* shell の _rc は CLI の終了コードではない。新規 JSON の exit_code を読む。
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

* 同じ架空入力を再検査して CSV の写しを保存。JSON が正本。
shell `DEMO_CSV_COMMAND'
confirm file `"$DEMO_CSV"'
preserve
import delimited using `"$DEMO_CSV"', varnames(1) encoding("utf-8") stringcols(_all) clear
list level code reason where, noobs
restore
if `DEMO_exit' != 0 {
    display as error "CLI が停止または要確認を返しました。理由を確認してください"
    exit `DEMO_exit'
}
