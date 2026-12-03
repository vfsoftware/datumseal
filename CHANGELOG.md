# 更新履歴 / Changelog

## 0.2.1

- 改定の台帳の保守更新です。指定日時点の版を調べるときと版を凍結するときに、同じ版に属する記録の数え方を共通化しました。 / Maintenance update for revision ledgers. As-of queries and vintage freezing now share the same implementation for counting records that belong to a vintage.
- 日英の説明書04では、固定版の Stata・R の見本を保存し、引用符で囲んだ絶対パスで実行する手順を案内します。 / The Japanese and English chapter 04 guides explain how to save the versioned Stata and R samples and run them with quoted absolute paths.
- 日英の説明書05では、記録集の見本が版を CLI から取得します。これにより、`uv tool install` で導入した CLI と普段使う Python が別環境にある場合も見本を実行できます。 / The record-pack example in both chapter 05 guides reads the version from the CLI, so it works when `uv tool install` puts the CLI in a different environment from the Python you normally use.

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
