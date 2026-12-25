# 02 Exit codes and reasons

## Exit codes

| Exit code | Meaning | Next action |
| --- | --- | --- |
| 0 | Completed; continue findings may be present. | Inspect results and findings. |
| 1 | Problems, differences, no match, uncertainty, or already-seen data. | Review reasons; do not automatically forward as success. |
| 2 | Invalid arguments, input format, or input/output access. | Correct the invocation and rerun against the same source files. |
| 3 | Unexpected internal failure. | Preserve inputs and report the version and command. |

Each finding contains `level` (`stop` or `continue`), `code`, `reason`, and `where`.
The `reason` text may be in Japanese.
Exit code and level are separate: report-mode problems can continue but exit 1; exploratory already-seen data also continues with exit 1.
`strict_blocked` and `blocked_value` are row reasons; first inspect findings for the original problem rows.

Missing required fields or values outside the allowed choices (`invalid_record`) give exit code 1 for ledger files in `validate`, `asof`, and `last-revision`.
For duplicates, revision starts after release, or stopped records, `validate` gives exit code 1; `asof` and `last-revision` give exit code 2.
Unreadable ledger files, malformed JSON, or encoding errors give exit code 2 in `validate`, `asof`, and `last-revision`.
Invalid query arguments give exit code 2. In `asof` and `last-revision`, no match, ambiguity, or an unknown end blocking selection gives exit code 1.
Record-pack errors exit 1 even when reusing a ledger code. A damaged seen chain gives `input_stopped` (1); invalid formats or specifications give `invalid_input` (2). An unknown manifest version gives `unsupported_schema_version` (`verify` exits 2).


| Situation | validate | asof and last-revision | Reason |
| --- | --- | --- | --- |
| Duplicate within one input (`duplicate_record`) | 1 | 2 | The input itself is invalid. |
| Conflict across inputs (`source_conflict`) | 1 | 1 | Each input is valid on its own; the tool cannot choose a version. asof and last-revision return `command_error`. |

With multiple inputs, a stop finding's `where` starts with `source:<i>;`, where i is the zero-based argument order. Conflicts list involved inputs, such as `source:0;source:1;key:[…]`. Locations for `ambiguous_release` (asof and last-revision) and `unknown_revision_end` (last-revision) use `source:<i>;line:<original line>`, optionally followed by a field name. Single-input locations retain their earlier form. See [sources and line numbers](05-record-packs.md).

## Saving and CSV: failures and exit codes

`--out` saves result JSON by default; `--format csv` emits a copy containing only findings.
CSV has no `exit_code`. `--json` and `--format csv` cannot be combined.
Changing the output format preserves the command exit code; a failure to save or emit output exits 2. An absent stdout preserves the original status. An internal failure retains status 3 even if display fails.
If the command exits with status 2 and standard error includes `記録済みです` (“already recorded”), the log update is committed and displaying or saving the result failed. Use `seen list` to check the log. Regardless of what it shows, do not repeat the same update.
A cleanup-only failure reports the commit status on standard error and preserves the operation’s exit code.

| Situation | code | Exit code | Remedy |
| --- | --- | --- | --- |
| Existing `--out` destination without `--force` | usage_error | 2 | Choose a new file, or --force for an intentional replacement. |
| `--force` without `--out` | usage_error | 2 | Supply a destination. |
| `--format csv` combined with `--json` | usage_error | 2 | Choose JSON or CSV. |
| Missing parent, directory destination, or destination shared with an input or record | usage_error | 2 | Create the parent and choose a separate file. --force cannot replace inputs. |
| Invalid arguments such as an unsupported format | usage_error | 2 | Check the choices in --help. |
| Read/write failure while preparing input or output | invalid_input | 2 | Check paths and permissions. |
| Write failure while saving or emitting output | May have no code | 2 (3 for internal failure) | Check the reason on standard error and permissions. There may be no result file. |

`verify`, `freeze`, and record-pack checks treat `--out` as follows (protection introduced in 0.2.1, with changes in 0.2.2).

- In the same folder, record and `--out` names differing only in case or Unicode composition are rejected before writing (exit 2), even on case-sensitive volumes. If a conflict is detected just before replacement with `--force`, the record is kept and the result is not saved. The displayed path escapes control characters such as `\x1b`.
- An existing file inside an input folder (the `verify` or `freeze` root, or a record-pack folder) is not replaced, even with `--force` (exit 2). The exception is a result that Datumseal wrote with `--out` and that is outside the comparison, such as a path `freeze` left out of its record; a successful run replaces it.
- If processing stops before input checks finish, `--out --force` replaces only recognized prior results outside input folders with the stop result. Once normal replacement is allowed, the following checks do not apply.
- Only regular files up to 64 MiB qualify. JSON must match a supported result contract and include `exit_code`. CSV must have the expected header and finding levels. Both must match the bytes Datumseal would write.
- If an early stop leaves the file in place, standard error gives the reason and says it was not replaced. Outside input folders, an unrecognized file changes exit 1 to 2. Inside input folders, a result copy that passed the initial check is not checked again on an early stop, and exit 1 stays 1. Exit 2 and internal failure 3 stay unchanged in either location. Only `freeze` recognizes a freeze record. Invalid arguments that leave inputs unknown also leave the old result in place.
- If you omit the `verify` root and keep the result in the manifest’s folder, the result is inside an input folder. The first run succeeds, but later runs exit 2 even with `--force`: nothing is verified and the previous result stays, including after the data has changed.
- `freeze` leaves the `--out` path out of its record. If `--out --force` names a result copy that an earlier freeze included, it is replaced and is also missing from the new record.
- Keep the `--output` file as your freeze record. An `--out` copy meeting the conditions above can be replaced on an early stop with `freeze --force`.
- If a mistyped root or record-pack path names a folder that does not exist, the input folder is unknown, so an earlier result copy inside the intended folder can be replaced with a result that shows the stop. Files you write, such as ledgers, are not replaced.
- Keep `--out` outside the input folders, and have automation check the exit code as well as the result file.

An unusable destination may prevent saving even error JSON, leaving only standard error.
Refusing an existing file leaves the old result in place. Do not treat its `exit_code` as success for the current call.
Check the process exit code, displayed reason, result `command` and `generated_at`, and whether a new file was created.
Run the following examples in a separate empty directory. After overwrite refusal, the retained JSON is the old exit-0 result;
after `--force`, it becomes an `input_error`, exit-2 result for the missing input.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
from pathlib import Path
Path("DEMO_table.csv").write_text("year,DEMO_value\n2023,4\n", encoding="utf-8")
Path("DEMO_problem.csv").write_text("year,DEMO_value\nDEMO_unknown,4\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

On success:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_result.json\n","json_file":"DEMO_result.json","result":{"exit_code":0,"status":"ok"}} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json --out DEMO_result.json
```

On success:

```text
DEMO_result.json
```

<!-- DEMO_EXPECT {"exit_code":2,"stdout":"","stderr_contains":"出力先が既に存在します","json_file":"DEMO_result.json","result":{"exit_code":0,"status":"ok"}} -->
```sh
datumseal read DEMO_missing.csv --json --out DEMO_result.json
```

Expected result in this example (exit 2):

```text
(no output)
```

<!-- DEMO_EXPECT {"exit_code":2,"stdout":"DEMO_result.json\n","json_file":"DEMO_result.json","result":{"exit_code":2,"findings.0.code":"input_error"}} -->
```sh
datumseal read DEMO_missing.csv --json --out DEMO_result.json --force
```

Expected result in this example (exit 2):

```text
DEMO_result.json
```

<!-- DEMO_EXPECT {"exit_code":2,"findings.0.code":"usage_error"} -->
```sh
datumseal read DEMO_table.csv --json --format csv
```

Expected result in this example (exit 2) (JSON excerpt):

```json
{"exit_code":2,"findings":[{"code":"usage_error"}]}
```

<!-- DEMO_EXPECT {"exit_code":2,"findings.0.code":"usage_error"} -->
```sh
datumseal read DEMO_table.csv --json --force
```

Expected result in this example (exit 2) (JSON excerpt):

```json
{"exit_code":2,"findings":[{"code":"usage_error"}]}
```

<!-- DEMO_EXPECT {"exit_code":2,"stdout":"","stderr_contains":"出力先の親フォルダがありません","absent_files":["DEMO_absent/DEMO_result.json"]} -->
```sh
datumseal read DEMO_table.csv --json --out DEMO_absent/DEMO_result.json
```

Expected result in this example (exit 2):

```text
(no output)
```

<!-- DEMO_EXPECT {"exit_code":1,"stdout":"DEMO_findings.csv\n","csv_file":"DEMO_findings.csv","csv_rows":[{"level":"stop","code":"unrecognized_row","where":"row:2"}]} -->
```sh
datumseal read DEMO_problem.csv --encoding utf-8 --format csv --out DEMO_findings.csv
```

Expected result in this example (exit 1):

```text
DEMO_findings.csv
```

<!-- DEMO_EXPECT {"exit_code":1,"csv_rows":[{"level":"stop","code":"unrecognized_row","where":"row:2"}]} -->
```sh
datumseal read DEMO_problem.csv --encoding utf-8 --format csv
```

Expected result in this example (exit 1):

```text
level,code,reason,where
stop,unrecognized_row,第1列が対応する年でも注の形でもありません。,row:2
```

## Retry a CSV with an explicit encoding

Japanese government CSV files often use Shift_JIS. If the reason reports an encoding problem, try `--encoding cp932`.
This fabricated table lets you try that option in a separate empty working directory.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
from pathlib import Path
Path("DEMO_cp932.csv").write_bytes("DEMO_期,DEMO_値\n2023,7\n".encode("cp932"))
print("DEMO_READY")
PY_DEMO
```

On success:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"status":"ok","rows_read":2,"row_counts.value":1} -->
```sh
datumseal read DEMO_cp932.csv --encoding cp932 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"status":"ok","rows_read":2,"row_counts":{"value":1}}
```

`status: "ok"` and `row_counts.value: 1` show that the explicit encoding read one value row.

## Code inventory

Look under the command you used. Shared reasons appear first; row classifications and vintage selections are in the final non-error marker table.
Treatment can depend on context: inspect the actual level and exit code together.
For `input_stopped` or `invalid_input` in seen or freeze/verify, see the common table. Record packs also use the ledger reasons.

### Common reasons (all commands)

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `input_stopped` | Stop | Unsafe freeze inventory or a damaged seen log. | Inspect the inventory and original log. Use intact originals instead of manually repairing the log. |
| `internal_error` | Stop | Unexpected internal failure. | Preserve inputs and report the command, tool version, and diagnostic. |
| `invalid_input` | Stop | Invalid or inaccessible input/output, manifest, or seen arguments or format. | Inspect reason; use supported input, suitable permissions, and a new output path. |
| `old_schema_version` | Continue | A manifest or result in an older but readable version was read. Its content is read as is. This marker alone does not change the exit code. | Verification can proceed. To regenerate in the current version, check it with `datumseal schemas`. |
| `unsupported_schema_version` | Stop | The manifest or result is in a version this tool cannot read (`verify` exits 2). The reason lists the readable versions. No conversion tool is provided. | Use input created in a listed version, or verify with the tool version that created it. Check readable versions with `datumseal schemas`. |
| `usage_error` | Stop | Invalid arguments. | Use `datumseal <command> --help` to check required arguments and their positions, then follow the displayed usage. |

### read: table reading

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `blocked_value` | Stop | A fatal issue withholds this value too. | Resolve the original boundary or merged-cell issue first. |
| `column_count` | Stop or continue | Row width differs from the header. | Check delimiters, quoting, and missing columns. |
| `excel_error` | Stop or continue | A row contains an Excel error value. | Investigate and correct the source error using the source. |
| `formula` | Stop or continue | Excel formulas and cached results are not accepted as values. | Open in Excel, paste values only into another sheet, and save under a new name. Check values against the original source before reading again. |
| `input_error` | Stop | The table encoding, format, sheet, or header cannot be read. | For an encoding problem, retry with `--encoding cp932`: Japanese government CSV files often use Shift_JIS. For other causes, inspect error and reason, then correct `--sheet`, `--header-row`, or the file format. |
| `invalid_number` | Stop or continue | A numeric candidate cannot become a finite value without precision loss. | Inspect original separators, exponent, and precision. |
| `merged_cells` | Stop | Merges outside or across the header prevent column identification. | Unmerge cells and arrange one or two header rows; save under a new name. For two header rows, read again with `--header-rows 2`. |
| `missing_year` | Stop or continue | The first column is empty but other columns have values. | Verify the year/period in the source and repair the omission. |
| `numeric_after_end` | Stop | A numeric row appears below the table end. | Establish which table owns it and correct the scope. |
| `strict_blocked` | Stop | Strict mode withholds this value because of another problem row. | Fix rows with problem=true first. |
| `subtotal_after_end` | Stop | A subtotal or total appears below the end. | Verify which table owns it and correct the scope. |
| `unrecognized_row` | Stop or continue | The first column is neither a supported year nor a note. | Check the label and header; prepare a supported table layout. |
| `year_after_end` | Stop | A year row appears below the table end. | Check notes and boundaries; split a separate table if appropriate. |

### freeze / verify: freezing and comparison

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `content_difference` | Stop | Current content differs from the freeze. | Inspect modified, added, and removed entries; use the intended version and retain the original manifest. |
| `duplicate_content` | Continue | Duplicate content makes move correspondence ambiguous. | Review candidate paths; do not treat correspondence as settled. |
| `judgment_code_mismatch` | Stop | Judgment code differs from frozen code. | Check selected paths, hashes, and code version. |
| `judgment_code_no_frozen_code` | Stop | The manifest has no files assigned the code role. | Keep the original; if needed create a separate freeze with --code. |
| `vintage_ambiguous_release` | Continue | The freeze-time vintage query has a top-rank tie. | Verify vintage and order; do not treat an unselected entry as selected. |
| `vintage_ledger_changed` | Stop | The vintage ledger changed since freezing. | Check its hash/version and use the frozen original. |
| `vintage_ledger_missing` | Stop | The freeze-time vintage ledger is missing. | Check the original at the manifest's relative path. |
| `vintage_no_match` | Continue | The freeze-time vintage query has no match. | Check series, base, date, and coverage; disclose unrecorded status. |

### seen: records of values seen

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `seen_before_freeze` | Continue, exit 1 | Matching earlier or uncertain observations mark exploration. | Inspect matches and history; disclose exploratory status. |
| `similar_series` | Continue | Similar series names exist but remain distinct. | Review candidate names; do not merge automatically. |
| `time_uncertain` | Continue | Missing, future, reversed, or doubtful times are treated conservatively as seen. | Check times and clock information; retain unsupported times as unknown. |
| `unmapped_columns` | Continue | Columns beyond the header were read without a mapped series. | Inspect reading column counts/positions and repair the header against the original. |
| `vintage_match_ambiguous` | Continue | A seen series cannot map uniquely to manifest vintage entries. | Check statistic, series, and base mapping; avoid conflating namesakes. |
| `vintage_mismatch` | Continue | The seen vintage differs from the frozen vintage. | Compare vintage_id values and state which was analyzed. |
| `vintage_unrecorded` | Continue | The corresponding frozen vintage is unselected, preventing comparison with the seen vintage. | Inspect the manifest's unselected reason and ledger sources; do not infer agreement. |

### ledger: revision ledgers

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `ambiguous_release` | Stop | Different vintages tie at the greatest release date and sequence. | Verify within-date order, vintage, and base from the original source; do not guess. |
| `selected_is_one_of_many` | Continue; exit code unchanged (normally 0) | The vintage has multiple records. For `last-revision`, `selected` is the first record in that vintage known to overlap the requested period. The count includes records outside that period. The same code appears in a frozen manifest's findings, meaning that it retains only vintage marks (vintage_id, release date, sequence), not individual record contents. | Exclude rows with `release_kind` set to `withdrawal` from `records`. Check all rows matching `selected` on `statistic`, `series`, `release_date`, `release_seq`, `vintage_id` and `base` (treat a missing `base` as an empty string). selected.change_types does not describe all revisions in that vintage. |
| `base_regression` | Continue | The base is older than one from an earlier release. | Check the original source for a legitimate older-base release or recording error. |
| `base_unorderable` | Continue | A comparable year cannot be extracted from the base name. | Do not infer order; use --base for an exact filter if needed. |
| `duplicate_record` | Stop | Statistic, series, vintage, change types, and start are duplicated. | Compare related_line and resolve duplicates using the source. |
| `source_conflict` | Stop, exit 1 | Records with the same key differ across inputs and no source can be chosen. No partial records are returned. | Check the original sources and pass the chosen input to `--prefer` using exactly its positional argument spelling. |
| `source_preferred` | Continue; this marker alone does not change the exit code (normally 0) | The input named by `--prefer` supplied the conflicting record. | Check the chosen record and `record_sources`. |
| `duplicate_identical` | Continue; this marker alone does not change the exit code (normally 0) | Identical records across inputs were merged into one, owned by the first input. | Check the record and its first input. |
| `empty_ledger` | Stop | The ledger has no records. | Provide at least one verifiable record. |
| `encoding_error` | Stop | The ledger is not UTF-8. | Keep the original. In a text editor, select UTF-8 and save the ledger under a new name. |
| `file_error` | Stop | Cannot read the ledger (exit 2). | Check existence, path, read permissions and [size limits](01-start.md). Each standalone ledger must be at most 32 MiB. For multiple inputs, keep all standalone ledgers plus `pack.json` and `records.jsonl` from each pack within 128 MiB in total. |
| `invalid_json` | Stop | Malformed JSON, blank lines, duplicate keys, or non-finite values in a ledger. | Correct the indicated line to one ordinary JSON object. |
| `invalid_query` | Stop | Invalid statistic, series, date, base, or period query. | Use an actual YYYY-MM-DD date and a year or yearQ1–Q4 period. |
| `invalid_record` | Stop, exit code 1 | The record violates its schema, dates, or revision-range rules. | Inspect line, field, and schema; correct required fields, types, and ranges using the source. |
| `no_match` | Stop | No vintage or revision range matches. | Check series, date, base, period, and ledger completeness. |
| `record_stopped` | Stop | The record itself carries a stop finding or stopped exit status. | Inspect its findings, sources, and preparation steps. |
| `revision_after_release` | Stop | Revision start is after the release date. | Verify release date and starting year/quarter in the primary source. |
| `unknown_revision_end` | Stop or continue | An older record lacks a range end and may block selection. | Inspect blocking in unknown_records and establish revision_end from the original source. |

### Record packs

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `pack_hash_mismatch` | Stop | Payload hashes or paths differ from the manifest. | Check changes, missing files, and moves; use intact files of the same version. |
| `pack_inventory` | Stop | The four-file inventory or frozen payload scope is wrong. | Check inventory against manifest; keep working notes elsewhere. |
| `pack_manifest` | Stop | The pack manifest is missing, damaged, nonregular, or unusable. | Check the complete intact original; do not silently refreeze a distribution. |
| `pack_metadata` | Stop | pack.json has invalid JSON or metadata, types, or version fields. | Compare where with the record_pack schema and verify original metadata. |
| `pack_record_schema` | Stop | Record versions disagree with the pack declaration. | Compare every schema_version with record_schema. |
| `pack_statistics` | Stop | Declared statistics differ from the ledger statistic set. | Compare statistics with statistic values in records.jsonl. |

### Markers that are not errors

| code | Treatment | Meaning | Remedy or check |
| --- | --- | --- | --- |
| `blank` | Classification | Blank row; it does not end the table. | Review excluded rows and explicitly set the end if needed. |
| `header` | Classification | Selected header row. | Check the intended column names. |
| `note` | Classification | A note marker closes the table. | Check its position and prepare later values as a separate table. |
| `preamble` | Classification | Row preceding the selected header. | Check the scope and adjust --header-row if needed. |
| `selected` | Selected | A vintage was selected for a manifest entry. | Check vintage_id, date, sequence, and citation. This is not an error. |

Arbitrary user-supplied record finding codes are forwarded to ledger results. This table inventories codes defined by the tool itself.
For other codes inspect the record's `reason` and `where` and consult its compiler. Never silently interpret an unknown code as success.

## Failures before a command runs

- With Python older than 3.11, provision a supported version; failure may precede CLI JSON.
- If the command is missing, check installation and PATH. Stata/R may have a different PATH from the terminal.
- For garbled paths, establish encoding first to avoid selecting a different file.
- Stop using distributions with missing schemas, unintended files, or mismatched dependencies and license notices; contact the provider.
- Freeze outputs are never overwritten. Use a new name and inspect command and generated_at to distinguish old and new results.

[Getting started](01-start.md) / [JSON format](03-json.md)
