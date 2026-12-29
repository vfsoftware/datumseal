# 01 Getting started

Datumseal provides local freezing and verification, table reading, revision ledgers, and records of values seen. It does not fetch statistics automatically.

Datumseal creates new JSON and Markdown freeze records with owner-only read and write permissions (0600, which the umask may restrict further) and leaves existing file permissions unchanged.

## Limits and folder permissions

- Each JSON or Markdown freeze record is limited to 16 MiB. A single ledger can be up to 32 MiB. In each pack, `pack.json` and `records.jsonl` together can total up to 32 MiB. `PROVENANCE.md` is checked for integrity only. Ledgers and record packs read together are limited to 128 MiB in total.
- Each table file is limited to 64 MiB. For .xlsx files, the uncompressed entries must also total at most 64 MiB. Keep each seen log within 64 MiB after each update.
- Datumseal reads Boolean values in .xlsx and .xls files as the strings `TRUE` and `FALSE`. It counts characters once per shared string reference in .xlsx files and once per text cell in .xls files. In both formats, each copy of a merged header in another cell counts toward the total. If the total exceeds 67,108,864 characters, Datumseal exits with code 2.
- A CSV logical row can contain up to 1,048,576 characters, including quoted line breaks. Each field is also subject to the Python `csv` limit (131,072 characters by default). For Excel (.xlsx), the ZIP central directory is limited to 512 KiB and 512 entries, and each XML part to 16 MiB.
- Excel (.xlsx) files must use standard single-disk ZIP archives. ZIP64 is unsupported. Only open legacy .xls files from trusted sources.
- Saving results and seen logs also requires read access to the parent directory. These operations and reading packs require Python support for `dir_fd`.

## Installation

Python 3.11 or later is required. First check its version.

<!-- DEMO_EXPECT {"exit_code":0,"stdout_python_version":true} -->
```sh
python3 --version
```

On success:

```text
Python 3.11.0
```

This is an example; the final version numbers depend on your environment.

### Installing from PyPI

Once this version is published on PyPI, run `uv tool install datumseal`. If uv is unavailable, use a virtual environment: run `python3 -m venv .venv`, then `.venv/bin/pip install datumseal`, and activate it with `. .venv/bin/activate` before use. Installing directly into the system Python with pip may be refused with `externally-managed-environment`.

### Environments without access to PyPI

Make both the Datumseal wheel and the required `xlrd==2.0.2` available locally or from another package source. Place both wheels in the same folder and change to that folder. To install without consulting a package index, run
`uv tool install datumseal-0.3.1-py3-none-any.whl --no-index --find-links .`.
If uv is unavailable, run `python3 -m venv .venv`, then `.venv/bin/pip install datumseal-0.3.1-py3-none-any.whl --no-index --find-links .`, and activate it with `. .venv/bin/activate`.
Use the filename of your distribution. Only .xls reading uses xlrd.

### Checking the installation

The following should display `0.3.1` to confirm installation.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"0.3.1\n"} -->
```sh
datumseal --version
```

On success:

```text
0.3.1
```

## Read one table: five minutes

Run the next two commands in a new empty working directory. All examples are fabricated.
First create a tiny CSV with one year column and one value column.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
printf 'DEMO_PERIOD,DEMO_SERIES\n2023,7\n' > DEMO_table.csv
```

On success:

```text
(no output)
```

Next read this table using UTF-8 encoding.

<!-- DEMO_EXPECT {"exit_code":0,"status":"ok","rows_read":2,"row_counts.value":1} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"status":"ok","rows_read":2,"row_counts":{"value":1}}
```

`status: "ok"` and `row_counts.value: 1` show that one value row was read.
Inspect both `accepted` (values read) and `rejected_rows` (rows withheld). Original cells are retained, and headers, notes, and blank rows are classified too.
For CSV, `--header-row` counts lines in the file; `--header-rows` is 1 or 2. Select `--sheet` if an Excel file has multiple sheets.
The default `strict` mode blocks value delivery on problem rows. `--mode report` continues for some problems but still exits 1.
Values below notes and merges outside the header block delivery even in report mode. Formulas are not evaluated.

## Save results to a file

`--out` saves the command result and prints the destination on one line of standard output. JSON is the default. In the `--json --out DEMO_read.json` example below, read the JSON from `DEMO_read.json`.
Existing files are refused. Add `--force` only when you intend to replace that result file.
`--force` requires `--out`; it does not authorize overwriting inputs or artifacts such as the freeze `--output`.
Create the parent directory first and choose a file separate from inputs and record destinations.

See [prior result checks and exit codes on early stops](02-codes.md). Use a private folder for results and seen logs. Safe replacement and cleanup are not guaranteed where others can write concurrently.

`--format csv` emits only `findings` as UTF-8 CSV (`level,code,reason,where`).
It excludes table values, the full result, and `exit_code`. With no findings, it contains only the header.
It cannot be combined with `--json`. Without `--out`, CSV goes to standard output.
The following examples use the fabricated table above to save JSON, explicitly replace it, and save CSV.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_read.json\n","json_file":"DEMO_read.json","result":{"exit_code":0,"status":"ok","row_counts.value":1}} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json --out DEMO_read.json
```

On success:

```text
DEMO_read.json
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_read.json\n","json_file":"DEMO_read.json","result":{"exit_code":0,"status":"ok"}} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --json --out DEMO_read.json --force
```

On success:

```text
DEMO_read.json
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_findings.csv\n","csv_file":"DEMO_findings.csv","csv_rows":[]} -->
```sh
datumseal read DEMO_table.csv --encoding utf-8 --format csv --out DEMO_findings.csv
```

On success:

```text
DEMO_findings.csv
```

## Prepare the remaining examples

For the remaining examples, create a folder with a fabricated plan.

<!-- DEMO_EXPECT {"exit_code":0,"stdout_contains":"DEMO_READY"} -->
```sh
python3 - <<'PY_DEMO'
from pathlib import Path
Path("DEMO_study").mkdir()
Path("DEMO_study/DEMO_plan.md").write_text("DEMO_PLAN\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

On success:

```text
DEMO_READY
```

## Freezing and verification

Freeze the folder containing a plan using SHA-256, then compare its current files. Choose a new output filename.

<!-- DEMO_EXPECT {"exit_code":0,"type":"manifest","schema_version":6,"files.0.path":"DEMO_plan.md"} -->
```sh
datumseal freeze DEMO_study --output DEMO_manifest.json --document DEMO_plan.md --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"type":"manifest","schema_version":6,"files":[{"path":"DEMO_plan.md"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"content_matches":true,"modified":[]} -->
```sh
datumseal verify DEMO_manifest.json DEMO_study --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"content_matches":true,"modified":[]}
```

Inspect `unchanged`, `moved`, `modified`, `added`, and `removed`. Multiple possible moves remain ambiguous.
Omitting the folder for `verify` uses the manifest's parent, so this example must specify its folder.
`--judgment-code` only compares hashes of frozen code; it never executes the code.
The self-hash is not a third-party signature or timestamp. Hidden files and other defaults are ignored, so inspect the scope and ignore rules too.

## Records of values seen

Append a series, period, vintage, and reader. This example omits the observation time, so comparison with a freeze conservatively treats it as already seen.

<!-- DEMO_EXPECT {"exit_code":0,"kind":"result","records.0.series":"DEMO_SERIES"} -->
```sh
datumseal seen add DEMO_seen.jsonl --series DEMO_SERIES --period 2023 --vintage-id DEMO_V1 --who DEMO_READER --read-tool DEMO_TOOL --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"kind":"result","records":[{"series":"DEMO_SERIES"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"kind":"result","records.0.period":"2023"} -->
```sh
datumseal seen list DEMO_seen.jsonl --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"kind":"result","records":[{"period":"2023"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"exploratory":null,"matches":[]} -->
```sh
datumseal seen check DEMO_seen.jsonl --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"exploratory":null,"matches":[]}
```

<!-- DEMO_EXPECT {"exit_code":1,"exploratory":true,"findings.0.code":"time_uncertain"} -->
```sh
datumseal seen check DEMO_seen.jsonl --manifest DEMO_manifest.json --series DEMO_SERIES --period 2023 --json
```

Expected result in this example (exit 1) (JSON excerpt):

```json
{"exit_code":1,"exploratory":true,"findings":[{"code":"time_uncertain"}]}
```

The last exit 1 marks exploration using already-seen data. It does not invalidate an analysis result.
Without a manifest, `seen check` only checks the hash chain. Without `--json`, `seen list` displays a table.
You can also append the range actually read using `read` with `--record-seen`, `--seen-who`, and `--seen-vintage-id`.
For manual import, supply a UTF-8 JSON array or JSONL file to `seen add --import`; do not combine it with individual entry fields.
Checking or appending to an existing zero-byte log stops with exit code 1. Use a new filename to start a log. The remaining rows alone cannot reveal the loss of complete rows at the end. Similar series names remain separate and are shown as candidates.

### Updating and migrating a shared log

`seen add` (including `--import`) and `read --record-seen` write the complete updated log in a private staging directory under the log’s parent and replace the existing file in one atomic operation. The writer needs read and write access to the log and permission to create the private staging directory and replace the log in its parent directory. An update proceeds only when Datumseal can preserve and verify the original owner, group, mode, and access control list (ACL). If the writer has only append access, or if the required permissions or ACL cannot be verified, the existing log stays intact and the update stops.

Only the log’s owner (or root) can update an existing log. If another user tries to update the log, Datumseal stops because it cannot preserve the original owner, even if that user can write to both the log and its parent directory. Moving the log does not change this condition. To record from several people, append from the one account that owns the log, or give each person a separate log.

On a file system without hard links, such as exFAT, a new seen log cannot be created and the command exits 2 (`--out` without `--force` fails for the same reason). Create the log on APFS or a similar file system and then copy it. Appending to the copied log works.

To migrate a shared log, an administrator with the required permissions should pause writes and back up the existing log in a protected location. Prepare a destination directory that lets only authorized writers create temporary files and replace the log. Copy the log byte for byte and check that its owner, group, mode, and ACL grant the intended access. Verify that the bytes match and that `seen check` passes before switching readers and writers to the new location.

A failure to display or save the result exits 2. If standard error reports that the update was recorded, the log update is committed. Exit 2 in this case indicates a failure to display or save the result. Use `seen list` to check the log. Regardless of what it shows, do not repeat the same update. If a temporary link remains, an administrator should pause updates, verify that the named link and the log share the same device and inode, and remove only the temporary link. If uncommitted staging items remain, an administrator should pause updates and check the reported location, owner, and file type without opening the contents. Leave the staged data out of the log.

## Revision ledger

A ledger is UTF-8 JSONL, one record per line. This command saves two short rows with only the eight fields users write. The `citation` object has five required fields. Do not insert blank lines.
The user-chosen `vintage_id` names a version; `release_kind` describes its release. Here `DEMO_BENCHMARK` is `comprehensive`, and `DEMO_ANNUAL` is `annual`.
See [values to write in the ledger](05-record-packs.md#values-to-write-in-the-ledger) for English values, Japanese input aliases, and how to choose them.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
cat > DEMO_ledger.jsonl <<'DEMO_LEDGER'
{"statistic":"DEMO_STATISTIC","series":"DEMO_SERIES","vintage_id":"DEMO_BENCHMARK","release_date":"2026-07-01","release_kind":"comprehensive","revision_start":"1990","change_types":["reclassification"],"citation":{"title":"DEMO_notice","url":"https://example.invalid/DEMO","locator":"DEMO_section","quote":"DEMO_1990_onward","retrieved":"2026-08-02"}}
{"statistic":"DEMO_STATISTIC","series":"DEMO_SERIES","vintage_id":"DEMO_ANNUAL","release_date":"2026-08-01","release_kind":"annual","revision_start":"2023","change_types":["data_update"],"citation":{"title":"DEMO_notice","url":"https://example.invalid/DEMO","locator":"DEMO_section","quote":"DEMO_2023_to_2025","retrieved":"2026-08-02"}}
DEMO_LEDGER
printf '%s\n' DEMO_READY
```

On success:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"ok":true} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"ok":true}
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_BENCHMARK"} -->
```sh
datumseal ledger asof DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2026-07-01 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_BENCHMARK"}}
```

`validate` checks every row for required fields, duplicates, and revision ranges. `asof` selects the latest release date and sequence up to the requested date, excluding withdrawals.
Missing required fields or values outside the allowed choices stop with `invalid_record` and exit code 1.
`revision_end` is optional, but omission leaves the end unknown. This `last-revision` query exits 1 because the overlapping range cannot be determined.

<!-- DEMO_EXPECT {"exit_code":1,"found":false,"selected":null,"findings.0.code":"unknown_revision_end"} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2026-09-01 --json
```

Expected result (exit 1) (JSON excerpt):

```json
{"exit_code":1,"found":false,"selected":null,"findings":[{"code":"unknown_revision_end"}]}
```

To try successful queries, add the range ends confirmed at the fabricated citation locations: `DEMO_1990_onward` denotes no upper limit (`open`), and `DEMO_2023_to_2025` denotes an end in 2025.
For a real ledger, check the line numbers in `unknown_records` and the original source, and add an end only when the source supports it. Never infer the end from omission.
Also add English sample names in the optional `base` field to try a base filter. This command updates `DEMO_ledger.jsonl` created in this section.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
import json
from pathlib import Path
path = Path("DEMO_ledger.jsonl")
rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
for row, end, base in zip(rows, ("open", "2025"), ("DEMO_BASE_2015", "DEMO_BASE_2020")):
    row.update(revision_end=end, base=base)
path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

On success:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_BENCHMARK"} -->
```sh
datumseal ledger asof DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2026-09-01 --base DEMO_BASE_2015 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_BENCHMARK"}}
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_BENCHMARK","partial":false} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2026-09-01 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_BENCHMARK"},"partial":false}
```

<!-- DEMO_EXPECT {"exit_code":0,"selected.vintage_id":"DEMO_ANNUAL","partial":false} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 2024 --date 2026-09-01 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"selected":{"vintage_id":"DEMO_ANNUAL"},"partial":false}
```

<!-- DEMO_EXPECT {"exit_code":1,"found":false,"selected":null} -->
```sh
datumseal ledger last-revision DEMO_ledger.jsonl --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1980 --date 2026-09-01 --json
```

Expected result (exit 1) (JSON excerpt):

```json
{"exit_code":1,"found":false,"selected":null}
```

`--base` filters by exact name; it does not infer a base year.
`last-revision` selects the last version whose revision range overlaps a year or a yearQ1–Q4 period. Coverage of only part of a year gives `partial: true`.
The final command has no matching version and exits 1.


## Connecting the ledger to a freeze

To record vintages at a date, put the ledger inside the frozen folder, pass its relative path to `--ledger`, and pair it with `--asof`.
Every series in the ledger is included. Use `--vintage-series` for additional series or `--base` for an exact base filter.
This copies the ledger and creates a separate manifest, preserving the earlier manifest.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
cp DEMO_ledger.jsonl DEMO_study/DEMO_ledger.jsonl
```

On success:

```text
(no output)
```

<!-- DEMO_EXPECT {"exit_code":0,"vintages.entries.0.code":"selected","vintages.entries.0.vintage_id":"DEMO_ANNUAL"} -->
```sh
datumseal freeze DEMO_study --output DEMO_manifest_vintages.json --document DEMO_plan.md --ledger DEMO_ledger.jsonl --asof 2026-09-01 --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"vintages":{"entries":[{"code":"selected","vintage_id":"DEMO_ANNUAL"}]}}
```

<!-- DEMO_EXPECT {"exit_code":0,"content_matches":true} -->
```sh
datumseal verify DEMO_manifest_vintages.json DEMO_study --json
```

On success (JSON excerpt):

```json
{"exit_code":0,"content_matches":true}
```

## Record-pack folder

Continue with the [record-pack guide and executable example](05-record-packs.md). In an empty directory it creates a fabricated four-file pack, freezes it, validates it, and queries it.
See [exit codes and reasons](02-codes.md) for diagnostics and [JSON and schemas](03-json.md) for automation.


## Appendix: running from source

At the source root, use `python3 -m datumseal --help`.
For this route, replace `datumseal` in the examples with `python3 -m datumseal`.
