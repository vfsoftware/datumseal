# 05 ALFRED and Datumseal Records

## How this differs from ALFRED

ALFRED provides vintage data for some US series. This tool lets users maintain their own revision ledger, so records can cover any country.
Each record holds the revision start and end plus a primary-source citation: title, URL, locator, quotation, and retrieval date.
The compiler must check completeness and quotation accuracy. The tool does not automatically collect sources or reconstruct historical numerical values.

## Values to write in the ledger

`release_kind` describes the release, and `change_types` is an array of change types. The Japanese values in the tables are accepted as input aliases; output values are English. Mixed English and Japanese aliases mean the same values.
`group` is derived from the change type; it is not a field to write in a ledger row.

### release_kind

| English value | Japanese input alias |
| --- | --- |
| preliminary | 速報 |
| annual | 年次改定 |
| comprehensive | 包括改定・基準改定 |
| correction | 誤りの訂正 |
| withdrawal | 取り下げ |

### change_types / group

| English value | Japanese input alias | group |
| --- | --- | --- |
| reclassification | 区分の付け替え | classification |
| method | 測り方の変更 | within_classification |
| source_data | 元データの変更 | within_classification |
| coverage | 範囲の変更 | within_classification |
| price_only | 価格だけ | price |
| data_update | 数値の更新 | within_classification |
| seasonal_adjustment | 季節調整の更新 | within_classification |
| rebasing | 基準年の変更 | price |
| presentation | 表章の変更 | classification |

| group | Japanese meaning | English meaning |
| --- | --- | --- |
| classification | 区分の変更 | Classification changes |
| within_classification | 同じ区分内の変更 | Changes within a classification |
| price | 価格の変更 | Price changes |

You can use `seasonal_adjustment`, `rebasing`, `presentation` and their Japanese aliases in rows that omit `schema_version` or set it to the integer `5`. Earlier versions do not support these terms.
`rebasing` is limited to a reference-year change for a price index or chain-linked real values. Use `source_data` for a rebasing that also changes nominal values.
Missing required fields or values outside the allowed choices stop with `invalid_record` and exit code 1.

## Datumseal Records layout and reading order

Datumseal Records is a collection of revision records. The root contains exactly four regular files: `records.jsonl`, `PROVENANCE.md`, `pack.json`, and `manifest.json`.
Extra files, directories, and links cause a stop. Keep working notes outside the pack.

| File | What to read |
| --- | --- |
| records.jsonl | Check statistic, series, vintage, release date and within-date sequence, revision range, change types, and primary citation. |
| PROVENANCE.md | Read sources, who transformed them and how, disclaimers, and contact information. |
| pack.json | Check pack version, year and sequence, publication date, predecessor marker, record schema, and statistic inventory. |
| manifest.json | The frozen inventory of the three payload files; hashes and paths are checked first. |

Pass the folder to `ledger validate`, `ledger asof`, or `ledger last-revision`.
The tool checks manifest-to-payload agreement first, then inventory, pack metadata, and ledger validity. Inconsistency blocks even partial records.
Validation uses the contents captured at comparison time; later file changes do not enter that validation.
New packs use pack `schema_version: 2` and `record_schema: "record.v5"`; each row's version must be omitted or 5.
Existing v1 packs with `record.v3` or `record.v4` remain checked as originally declared. In v4 and v5, `verification` is optional; when present it requires
both `checked_on` and `checked_by`. The latter is one of `independent_reviewer`, `compiler`, or `automated_check`.
This records a check; it does not automatically certify a quotation's truth.
`supersedes` is the preceding pack version string or null. Previous packs are not searched automatically.
You can make the same queries against your own ledger file without any record pack.

## Try a record pack in an empty directory

All contents are fabricated. Run this chapter separately in a new empty working directory, after installation as described in [getting started](01-start.md).

<!-- DEMO_EXPECT {"exit_code":0,"json_lines":[{"exit_code":0,"type":"manifest","schema_version":6},{"exit_code":0,"ok":true},{"exit_code":0,"selected.vintage_id":"DEMO_V1"},{"exit_code":0,"selected.vintage_id":"DEMO_V1","partial":false}]} -->
<!-- DEMO_PACK_BEGIN -->
```sh
mkdir DEMO_pack
tool_version=$(datumseal --version)
python3 - "$tool_version" <<'PY_DEMO'
import json
from pathlib import Path
import sys
root = Path("DEMO_pack")
row = dict(
    statistic="DEMO_STATISTIC", series="DEMO_SERIES", vintage_id="DEMO_V1",
    release_date="2026-07-01", release_kind="annual", revision_start="1990",
    revision_end="open", change_types=["data_update"],
    citation=dict(title="DEMO_source", url="https://example.invalid/demo",
        locator="DEMO_section", quote="DEMO_update", retrieved="2026-07-02"),
    verification=dict(checked_on="2027-01-10", checked_by="independent_reviewer"))
(root / "records.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
(root / "PROVENANCE.md").write_text(
    "Source: DEMO_source. Transformation by: DEMO_compiler, fabricated rows.\n"
    "Disclaimer: DEMO_example only. Contact: DEMO_contact (fictional).\n", encoding="utf-8")
pack = dict(schema_version=2, tool_version=sys.argv[1], pack_version="2027-1",
    pack_year=2027, pack_seq=1, published_on="2027-01-15", supersedes=None,
    record_schema="record.v5", statistics=["DEMO_STATISTIC"])
(root / "pack.json").write_text(json.dumps(pack, ensure_ascii=False) + "\n", encoding="utf-8")
PY_DEMO
datumseal freeze DEMO_pack --output DEMO_pack/manifest.json --json
datumseal ledger validate DEMO_pack --json
datumseal ledger asof DEMO_pack --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2027-02-01 --json
datumseal ledger last-revision DEMO_pack --statistic DEMO_STATISTIC --series DEMO_SERIES --period 1995 --date 2027-02-01 --json
```

On success (JSON excerpt):

```jsonl
{"exit_code":0,"type":"manifest","schema_version":6}
{"exit_code":0,"ok":true}
{"exit_code":0,"selected":{"vintage_id":"DEMO_V1"}}
{"exit_code":0,"selected":{"vintage_id":"DEMO_V1"},"partial":false}
```
<!-- DEMO_PACK_END -->

Validate a distributed pack as received before recreating or freezing it. When updating your own content, check the original sources and save it as a separate version.
The examples use the same English input values in both manuals. See the tables above for Japanese input aliases.
See [exit codes and remedies](02-codes.md) and [input and output schemas](03-json.md).


## Read multiple ledgers and record packs

All three ledger commands accept one or more inputs, mixing ledger files and pack folders. They check inputs in argument order and return the first stopped input's reason and exit code. An invalid input blocks partial records from every input.

Records share a key when `statistic`, `series`, `vintage_id`, `change_types`, and `revision_start` match. Contents are compared after normalizing versions and omitted values. Different `change_types` make different keys. `base` is absent from the key, so a difference in base alone is a conflict.

| code | Meaning |
| --- | --- |
| source_conflict | Contents differ for the same key and no input is chosen. All three commands exit 1 without partial records. asof and last-revision return command_error. |
| source_preferred | A conflicting record came from the input named by --prefer. This continue marker alone does not change the exit code. |
| duplicate_identical | Identical contents for the same key were merged into one record owned by the first input. This continue marker alone does not change the exit code. |

`--prefer` must exactly match the text of a positional input argument. `DEMO_pack`, `./DEMO_pack`, and `DEMO_pack/` are different strings; a mismatch exits 2. Nonconflicting records remain, and identical records belong to the first input even with `--prefer`.

### Sources and line numbers

| Field | Meaning |
| --- | --- |
| sources | Inputs in argument order, with zero-based indexes. |
| sources[i].kind | ledger for a ledger file; pack for a record pack. |
| sources[i].name | Final input name. For `.` or `..`, the resolved input folder's name is retained in the result. |
| sources[i].sha256 | SHA-256 of the ledger file's bytes or the pack's manifest.json bytes. |
| sources[i].pack_version | Pack version; null for a ledger. |
| sources[i].records | Number of records still owned by this input after merging. Later inputs with identical contents and inputs discarded by --prefer can have zero. |
| record_sources | Same length as records. record_sources[j] indexes sources for records[j]. |
| selected_source | Source index of the selected record, present in asof and last-revision; null when none is selected. |

For `asof`, `selected` is the first record in the chosen vintage. For `last-revision`, it is the first record in that vintage known to overlap the requested period. Exclude rows with `release_kind` set to `withdrawal` from `records`. Check all rows matching `selected` on `statistic`, `series`, `release_date`, `release_seq`, `vintage_id` and `base` (treat a missing `base` as an empty string). If multiple rows match, `selected_is_one_of_many` reports their count and locations, including rows outside the requested period, without changing the exit code. `selected.change_types` describes only the representative row.

With multiple inputs, a stop finding's `where` starts with `source:<i>;` (zero-based argument order). A conflict lists involved inputs, such as `source:0;source:1;key:[…]`.
`ambiguous_release` and `selected_is_one_of_many` in asof and last-revision, and `unknown_revision_end` in last-revision, use `source:<i>;line:<original line in that input>`, optionally followed by a field name. Multiple locations repeat this pair, separated by `;`.
`unknown_records[].line` is an integer identifying the original line within its input, not an index into merged records. Check the corresponding finding's `where` for the input. Single-input commands retain their earlier line-number form.

Base regression (`base_regression`) is checked separately within each input. It is not checked across inputs; absence of this marker does not establish base ordering between inputs.

### Try conflicts and source selection

Continue after creating DEMO_pack above. Copy its record into a ledger, try identical contents, then change only the fabricated quotation to create a conflict.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
cp DEMO_pack/records.jsonl DEMO_ledger.jsonl
```

On success:

```text
(no output)
```

<!-- DEMO_EXPECT {"exit_code":0,"schema_version":4,"sources.0.records":1,"sources.1.records":0,"record_sources":[0],"findings.0.code":"duplicate_identical"} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl DEMO_pack --json
```

On success:

```json
{"exit_code":0,"schema_version":4,"sources":[{"records":1},{"records":0}],"record_sources":[0],"findings":[{"code":"duplicate_identical"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"stdout":"DEMO_READY\n"} -->
```sh
python3 - <<'PY_DEMO'
import json
from pathlib import Path
path = Path("DEMO_ledger.jsonl")
row = json.loads(path.read_text(encoding="utf-8"))
row["citation"]["quote"] = "DEMO_alternative_quote"
path.write_text(json.dumps(row) + "\n", encoding="utf-8")
print("DEMO_READY")
PY_DEMO
```

On success:

```text
DEMO_READY
```

<!-- DEMO_EXPECT {"exit_code":1,"ok":false,"records":[],"findings.0.code":"source_conflict"} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl DEMO_pack --json
```

Expected result (exit 1):

```json
{"exit_code":1,"ok":false,"records":[],"findings":[{"code":"source_conflict"}]}
```

<!-- DEMO_EXPECT {"exit_code":0,"sources.0.records":0,"sources.1.records":1,"record_sources":[1],"selected_source":1,"findings.0.code":"source_preferred"} -->
```sh
datumseal ledger asof DEMO_ledger.jsonl DEMO_pack --prefer DEMO_pack --statistic DEMO_STATISTIC --series DEMO_SERIES --date 2027-02-01 --json
```

On success:

```json
{"exit_code":0,"sources":[{"records":0},{"records":1}],"record_sources":[1],"selected_source":1,"findings":[{"code":"source_preferred"}]}
```

<!-- DEMO_EXPECT {"exit_code":2,"findings.0.code":"usage_error"} -->
```sh
datumseal ledger validate DEMO_ledger.jsonl DEMO_pack --prefer ./DEMO_pack --json
```

Expected result (exit 2):

```json
{"exit_code":2,"findings":[{"code":"usage_error"}]}
```

## Freeze with a record pack

Place the pack inside the folder being frozen. Pass its path relative to that root to `--ledger`, together with `--asof`. A trailing `/` on either a pack folder or a ledger file causes a stop with exit code 2. Passing `DEMO_pack/records.jsonl` treats it as an ordinary ledger (kind: ledger), without pack-level verification.
All four pack files must be included. An outside or invalid pack, or ignore/exclude rules omitting any pack file, exits 2.
This fabricated example copies the original pack.

<!-- DEMO_EXPECT {"exit_code":0,"stdout":""} -->
```sh
mkdir DEMO_study
cp -R DEMO_pack DEMO_study/DEMO_pack
```

On success:

```text
(no output)
```

<!-- DEMO_EXPECT {"exit_code":0,"schema_version":6,"vintages.ledger.kind":"pack","vintages.ledger.pack_version":"2027-1","vintages.ledger.path":"DEMO_pack/records.jsonl","vintages.entries.0.vintage_id":"DEMO_V1"} -->
```sh
datumseal freeze DEMO_study --output DEMO_manifest_pack.json --ledger DEMO_pack --asof 2027-02-01 --json
```

On success:

```json
{"exit_code":0,"schema_version":6,"vintages":{"ledger":{"kind":"pack","pack_version":"2027-1","path":"DEMO_pack/records.jsonl"},"entries":[{"vintage_id":"DEMO_V1"}]}}
```

In manifest 6, `vintages.ledger.sha256` hashes records.jsonl and `pack_manifest_sha256` hashes the pack's manifest.json. `kind: "pack"` and `pack_version` are retained too. An ordinary ledger has `kind: "ledger"` without the two pack-specific fields.

`verify` checks the four files of the specified record pack at their original locations. Moving another file into the pack may still pass verification as a move within the study. An added file covered by an ignore rule may also go unnoticed. Before using the pack, check the entire folder separately with `datumseal ledger validate DEMO_study/DEMO_pack --json`. Extra files cause the pack check to stop.

<!-- DEMO_EXPECT {"exit_code":0,"content_matches":true} -->
```sh
datumseal verify DEMO_manifest_pack.json DEMO_study --json
```

On success:

```json
{"exit_code":0,"content_matches":true}
```
Adding one space to records.jsonl in the frozen copy produces a content difference.

<!-- DEMO_EXPECT {"exit_code":1,"content_matches":false,"findings.0.code":"vintage_ledger_changed","findings.1.code":"content_difference"} -->
```sh
printf ' ' >> DEMO_study/DEMO_pack/records.jsonl
datumseal verify DEMO_manifest_pack.json DEMO_study --json
```

Expected result (exit 1):

```json
{"exit_code":1,"content_matches":false,"findings":[{"code":"vintage_ledger_changed"},{"code":"content_difference"}]}
```
Restore the record bytes, then add a space only to the pack manifest.json. This is also reported as a difference.

<!-- DEMO_EXPECT {"exit_code":1,"content_matches":false,"findings.0.code":"content_difference"} -->
```sh
cp DEMO_pack/records.jsonl DEMO_study/DEMO_pack/records.jsonl
printf ' ' >> DEMO_study/DEMO_pack/manifest.json
datumseal verify DEMO_manifest_pack.json DEMO_study --json
```

Expected result (exit 1):

```json
{"exit_code":1,"content_matches":false,"findings":[{"code":"content_difference"}]}
```
