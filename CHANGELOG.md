# 更新履歴 / Changelog

## 0.3.1

- 凍結時に `--ledger` で記録集を指定した場合、`verify` は記録集の4ファイルを元の場所で照合します。本文が同じ別の版との入れ替えや、付属ファイルだけの移動を見逃すことがありました。該当する場合は終了コード1になります。
- 既見ログが0バイトのとき、以前は既見の記録がないものとして扱っていました。検査、一覧表示、追記は終了コード1で止まります。元のログを確認してください。新しいログには未使用のファイル名を指定します。
- 研究フォルダや凍結記録、結果の保存先のパスにシンボリックリンクと `..` を組み合わせたとき、凍結から入力が漏れたり、照合時に追加ファイルを見逃したりすることがありました。実際のパスで照合し直してください。古い記録の `files` と `excluded_paths` を原本一覧と比べ、入力が漏れていた場合は原本を確認して別名で凍結し直してください。更新後も記録済みの除外は残ります。
- 大文字小文字を区別しない環境で、研究フォルダ内の記録やその親フォルダの名前を別の大文字小文字で指定すると、記録自身が追加ファイルに数えられることがありました。同じファイルを指す場合は実際の表記を使って除外します。

- When you freeze a record pack with `--ledger`, `verify` checks all four files at their original locations. It now exits with code 1 if a different edition with identical records takes the pack’s place or if a supporting file moves. Earlier checks could miss these changes.
- An existing zero-byte seen log could appear to contain no prior observations. Checking, listing or appending now stops with exit code 1. Check the original log. To start a new log, use an unused filename.
- A symbolic link combined with `..` in a study, manifest or output path could leave an input out of a freeze or hide an added file during verification. Verify again using the actual paths. Compare `files` and `excluded_paths` in older manifests with your original inventory. If a file was omitted, check the originals and freeze again under a new name. Upgrading preserves recorded exclusions.
- On case-insensitive file systems, using different capitalization for a manifest inside the study folder or its parent could cause the manifest itself to appear as an added file. Datumseal now uses the stored spelling to exclude the same file.

## 0.3.0

### 以前の版と結果が変わる点 / Changes in results from earlier versions

特に次の5点は、以前の版と出力・終了コード・ファイルの権限が変わります。このほか、壊れた入力や上限を超える入力、保存や表示の失敗では、以前と違う終了コードで止まることがあります（「そのほかの変更」を見てください）。 / In particular, the five changes below make output, exit codes or file permissions differ from earlier versions. In addition, corrupt or oversized input and failures to save or display results may now stop with a different exit code than before (see Other changes).

- .xlsx の真偽値を文字列 `TRUE`・`FALSE` として読みます。以前の版は数値の `1`・`0` を出していたので、同じ表でも `read` の出力の値と型（数値から文字列）が変わります。.xls の真偽値は以前と同じく `TRUE`・`FALSE` です。比べ方と R・Stata で 1・0 に戻す例は、README の「0.2.2 から上げるとき」にあります。 / Boolean values in .xlsx files are now read as the strings `TRUE` and `FALSE`. Earlier versions output the numbers `1` and `0`, so for the same table the values and types (number to text) in `read` output differ from earlier versions. Boolean values in .xls files are read as `TRUE` and `FALSE`, as before. See "Upgrading from 0.2.2" in the README for how to compare output and convert back to 1 and 0 in R or Stata.
- `--prefer` で採用した記録と同じ内容が複数の入力にある場合、その内容が最初に現れた入力を出所とします。以前の版と出力が変わり、`record_sources`・`selected_source`・`sources[].records` の値が変わることがあります。 / When multiple inputs contain the record chosen by `--prefer`, Datumseal now credits the first input containing that record. Output can differ from earlier versions in the values of `record_sources`, `selected_source` and `sources[].records`.
- 処理が終了コード1で途中停止し、入力フォルダ外の既存ファイルを以前の結果と判定できず `--out --force` で保持した場合、終了コードは従来の1から2に変わります。 / When a command stops early with code 1 and `--out --force` keeps a file outside the input folders because it cannot identify it as a previous result, Datumseal now exits with code 2 instead of 1.
- 凍結記録・台帳・記録集の読み取りに上限を設けました（凍結記録は JSON・Markdown 各 16 MiB、単独台帳は 32 MiB、まとめて読むときは合計 128 MiB など）。以前の版で照合できた大きい記録や台帳が、この版では終了コード2で止まります。 / Datumseal now limits reads of freeze records, ledgers and record packs (16 MiB each for JSON and Markdown freeze records, 32 MiB for a single ledger, 128 MiB in total when reading several, among others). Large records and ledgers that earlier versions could verify now stop with exit code 2.
- 新規の凍結 JSON と Markdown は所有者だけが読み書きできる権限（0600）で作成します。共有フォルダでほかの人に読ませるときは、権限を変えてください。同じグループの人には `chmod 640 <記録>`、ほかの人にも読ませるなら `chmod 644 <記録>` です。 / New JSON and Markdown freeze records use owner-only permissions (0600). To let others read them in a shared folder, change the permissions. Use `chmod 640 <record>` for members of the same group, or `chmod 644 <record>` to let others read it too.

0.2.2 で作った記録や結果をこの版で使えるか：凍結記録・台帳・記録集・既見ログ・結果はそのまま使えます。ただし、16 MiB を超える凍結記録と 32 MiB を超える単独台帳は読めず、終了コード2で止まります（README の「0.2.2 から上げるとき」）。 / Using records and results created with 0.2.2 with this version: freeze records, ledgers, record packs, seen logs and results work as they are. However, freeze records over 16 MiB and single ledgers over 32 MiB cannot be read and stop with exit code 2 (see "Upgrading from 0.2.2" in the README).

前の版に戻すには、uv なら `uv tool install "datumseal==0.2.2"`、仮想環境なら `.venv/bin/pip install "datumseal==0.2.2"` です。 / To go back, run `uv tool install "datumseal==0.2.2"` with uv, or `.venv/bin/pip install "datumseal==0.2.2"` in a virtual environment.

### そのほかの変更 / Other changes

- `asof` と `last-revision` で、選んだ版の記録件数に関する注意文を改めました。 / Revised the notice about the number of records for the selected version in `asof` and `last-revision`.
- 標準エラーを閉じても案内が標準出力に混ざりません。 / Diagnostics stay out of standard output even when standard error is closed.

- .xlsx の展開中に圧縮データの破損を検出した場合や、標準出力への書き込みに失敗した場合は終了コード2を返します。内部の失敗は終了3を保ちます。 / Datumseal exits with code 2 if it detects corrupt compressed data while unpacking an .xlsx file or cannot write to standard output. Internal failures retain code 3.
- CSV の1欄の文字数上限を論理行の上限と分けて案内します。 / CSV diagnostics distinguish the character limit per field from the limit per logical row.
- 既見時刻と凍結時刻の比較に小数秒の7桁目以降も使います。 / Comparisons of seen and freeze times now include fractional seconds beyond the sixth digit.
- 凍結時に Markdown の保存だけが失敗すると、JSON は保存済みと案内します。 / If only the Markdown export fails during a freeze, Datumseal reports that the JSON file was saved.
- 凍結記録の書き込みに失敗したとき、途中のファイルの削除を試みます。削除できずに残る場合があります。 / If writing a freeze record fails, Datumseal tries to remove the partial file. It may remain if cleanup fails.

- .xlsx の共有文字列の破損を検出すると終了コード2で停止します。.xlsx の共有文字列は参照ごとに、.xls の文字列はセルごとに数えます。どちらも結合見出しをほかのセルに写した分を加え、合計 67,108,864 文字を超えると終了コード2で停止します。 / Datumseal stops with exit code 2 if it detects corrupt shared strings in an .xlsx file. Datumseal counts shared strings per reference in .xlsx and strings per cell in .xls. Both counts include copies of merged headers. Exceeding 67,108,864 characters stops processing with exit code 2.

- 複数の台帳・記録集をまとめて読むときは合計 128 MiB までです。 / Ledgers and record packs read together are limited to 128 MiB in total.

- Excel（.xlsx）は通常の単一ディスクの ZIP のみが対象（ZIP64 非対応）で、古い形式の .xls は信頼できるファイルだけに使ってください。 / Use standard single-disk ZIP archives for .xlsx (ZIP64 is unsupported) and open legacy .xls files only from trusted sources.
- 凍結記録は保存前にサイズを確認し、日英の入門ガイドに各上限と親フォルダの読み取り権限・`dir_fd` の要件を明記しました。 / Datumseal now checks freeze record sizes before saving. Both getting started guides describe the limits, parent folder read permissions and `dir_fd` requirements.
- 途中停止時の既存結果の判定に JSON の仕様検査と 64 MiB の上限を加え、結果と既見ログの保存時に親フォルダを固定します。 / On early stops, prior result detection now checks JSON contracts and applies a 64 MiB limit. Result and seen-log publication now uses directory descriptors.
- 凍結記録・台帳・記録集・表の読み取り量を制限し、記録集の manifest は開いたファイルを検査してから読みます。 / Datumseal limits reads of freeze records, ledgers, record packs and tables. It checks the opened pack manifest before reading it.
- 結果の保存後に後処理が失敗した場合、保存済みと明示して終了2を返します。 / If post-processing fails after saving a result, Datumseal reports that the result was saved and exits with code 2.

## 0.2.2

- `--out` が新しい記録と同じ保存先になる場合は書き込み前に停止し、保存先の表示では制御文字をエスケープします。 / Datumseal now rejects conflicting result and record names before writing and escapes control characters in the displayed result path.
- 照合や凍結が途中で止まった場合、入力フォルダの外にある以前の結果ファイル（`--out --force`）を、止まったことを示す結果で置き換えます。止まった理由は標準エラーにも出します。 / When verification or freezing stops early, an earlier result file outside the input folders (`--out --force`) is now replaced with a result that shows the stop. The reason is also printed to standard error.
- 古い結果のファイルを置き換えなかった場合は、その旨を標準エラーに出します。 / When an old result file is kept, standard error now says it was not replaced.
- `--force` を付けても、入力フォルダの中の既存ファイルは結果で上書きできません（Datumseal が書いた結果を除く）。 / `--force` can no longer overwrite an existing file inside an input folder with a result, except a result written by Datumseal.

## 0.2.1

- 改定の台帳の保守更新です。指定日時点の版を調べるときと版を凍結するときに、同じ版に属する記録の数え方を共通化しました。 / Maintenance update for revision ledgers. As-of queries and vintage freezing now share the same implementation for counting records that belong to a vintage.
- 日英の説明書04では、固定版の Stata・R の見本を保存し、引用符で囲んだ絶対パスで実行する手順を案内します。 / The Japanese and English chapter 04 guides explain how to save the versioned Stata and R samples and run them with quoted absolute paths.
- 日英の説明書05では、記録集の見本が版を CLI から取得します。これにより、`uv tool install` で導入した CLI と普段使う Python が別環境にある場合も見本を実行できます。 / The record-pack example in both chapter 05 guides reads the version from the CLI, so it works when `uv tool install` puts the CLI in a different environment from the Python you normally use.
- 既見ログの更新は、追記ではなくファイル全体の置き換えになりました。所有者・グループ・モード・アクセス制御リストを保てる場合だけ更新します。共有ログを更新できるのは所有者（または root）です。exFAT などでは新しいログを作成できません。 / Seen logs are now updated by replacing the whole file instead of appending. An update proceeds only when the owner, group, mode, and access control list can be preserved, so only the owner (or root) can update a shared log. A new log cannot be created on file systems such as exFAT.
- `verify`・`freeze`・記録集の検査の `--out --force` は、入力を上書きしないよう保護されます。途中で止まった場合は既存の結果ファイルが残るため、終了コードを確認してください。 / `--out --force` in `verify`, `freeze`, and record-pack checks protects inputs. An existing result file is kept when a run stops early, so check the exit code.
- 既見記録の確定後に結果の表示・保存が失敗した場合は、終了2と「記録済み」の警告になります。 / If displaying or saving the result fails after a seen entry is committed, the command exits 2 and warns that the entry was recorded.
- xlsx の結合セルの検査方法を改めました。誤りが複数ある場合のエラー文が変わることがあります。 / The check of merged cells in xlsx files was reworked. With several errors, the reported message may differ.
- LICENSE の著作権表示を BETA-15 に改めました。 / The copyright notice in LICENSE now names BETA-15.

## 0.2.0

Datumseal の最初の公開版 / First public release of Datumseal.

- 台帳と記録集を複数まとめて読み、衝突時は `--prefer` で採る入力を指定できます。結果には出所を残し、記録集を含めた凍結と変更の照合にも対応します。読める旧形式はそのまま扱い、未知の形式は理由を示して止めます。 / Combine ledgers and record packs, resolve conflicts with `--prefer`, and retain source information in results. Freeze with record packs and detect later changes; readable older formats remain supported and unknown formats stop with a reason.

- 凍結と照合：SHA-256 の凍結記録を作成し、中身の一致、移動、変更、追加、欠落を区別。改行・Unicode の表記差や曖昧な移動も表示します。判定用コードは実行せず照合します。
- 表の読み取り：CSV・xlsx・xls に対応。元のセル、見出し、注、空行、問題行を記録し、数式・結合セル・表の終わりより下の値などは理由つきで止めます。
- 改定の台帳：元の資料からの引用と改定範囲を検査し、指定日の最新版と対象期の最後の改定版を選択。同じ版の複数記録、重複、曖昧な公表順、範囲の終わりが不明な場合は理由を返します。4ファイルの記録集は凍結との一致を確認してから読みます。
- 見た値の記録：系列・期間・版・読者・時刻をハッシュの鎖で追記。表を読んだ範囲も記録でき、凍結前に見た値や時刻の不確実さを示します。
- 共通の CLI と JSON：結果に Schema の版、道具の版、生成日時、命令、終了コード、理由を付けます。終了コードは 0・1・2・3 で、旧形式も読み込めます。
- 日本語・英語の利用者向け説明書に、ローカルで試せる架空の例、終了理由と直し方、JSON Schema の案内を用意しています。
- 結果の保存：`--out` で JSON または CSV を保存できます。既存ファイルは既定で保護し、明示した `--force` で結果を置き換えます。 / Save JSON or CSV with `--out`; existing files are protected unless `--force` explicitly replaces the result.
- 理由の CSV：`--format csv` で findings だけを UTF-8 CSV として出せます。`--json` とは併用できません。 / Export only findings as UTF-8 CSV with `--format csv`; it cannot be combined with `--json`.
- Stata・R の見本と日英の手順：絶対パスでの CLI 呼出し、結果ファイルの読取り、終了コードの扱い、確認済みの範囲を案内します。 / Stata and R samples and bilingual instructions cover absolute CLI paths, reading result files, exit codes, and the scope of verification.
- 台帳の必須項目の欠け・選択肢の外の値（`invalid_record`）は終了コード1で止まります。 / Missing required ledger fields or values outside the allowed choices (`invalid_record`) stop with exit code 1.
- 台帳には英語の値が使え、日本語の値は入力の別名として受け付けます。出力は英語です。変更の種類には季節調整の更新・基準年の変更・表章の変更があります。 / Ledgers accept English values and Japanese input aliases and return English values; change types include seasonal adjustment, reference-year changes, and presentation changes.
