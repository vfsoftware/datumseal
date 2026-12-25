# 03 JSON format and schemas

## Result envelope

With `--json` and no `--out`, normal results and reportable errors appear as one JSON line on standard output. If you also specify `--out` and the save succeeds, standard output shows the destination. Read the JSON from the saved file. Strings are ASCII-escaped. Decoding JSON preserves original cells and reasons. Extra diagnostics may appear on standard error.
Help is ordinary text. Invalid arguments or failures before processing may produce `command_error`.

| Field | Meaning |
| --- | --- |
| type | Result kind, used to select a schema. |
| schema_version | Schema version for this kind; do not compare numbers across kinds. |
| tool_version | Executed tool version, currently 0.3.0. |
| generated_at | JSON generation time, normally ISO 8601 UTC; distinct from freeze created_at and observation seen_at. |
| command | read, freeze, verify, ledger validate/asof/last-revision, seen add/check/list, markdown, etc. |
| exit_code | 0, 1, 2, or 3; check against the process exit status. |
| findings | Array of level, code, reason, and where objects; may be empty. |

This is an envelope excerpt. Actual results also require kind-specific fields.

```json
{"type":"rejected_rows","schema_version":3,"tool_version":"0.3.0","generated_at":"2026-11-11T00:00:00Z","command":"read","exit_code":0,"findings":[]}
```

## Command-to-schema mapping

| Command or input | Type and current version | Main fields |
| --- | --- | --- |
| read | rejected_rows 3 | status, accepted, rejected_rows, rows_read, row_counts, columns, original cells, and values. |
| freeze | manifest 6 | files, roles, sha256, manifest_sha256, created_at, ignore rules, and vintages. |
| verify (compare is a deprecated alias) | verify_result 4 | content_matches, five difference categories, judgment_code, and spelling differences. |
| ledger validate | ledger_result 4 | ok, records, sources, and record_sources. |
| ledger asof | asof_result 4 | query, found, selected, records, sources, record_sources, and selected_source. |
| ledger last-revision | last_revision_result 4 | The asof fields plus partial, unknown_records, and range conditions. |
| seen add/check/list and each seen JSONL row | seen_log 1 | kind=result / record; records, matches, exploratory, or hash-chain fields. |
| markdown | markdown_result 1 | Markdown rendering of an existing manifest. |
| schemas | schemas_result 1 | schemas entries contain type, current, readable, and files (version and path). |
| Command errors | command_error 1 | error and findings; type may differ from a normal result. |
| Each input ledger row | revision_record 5 | Omitted versions also mean 5. Legacy 1.0, 2, 3, and 4 remain readable; 3 and 4 require revision_end; 4 and 5 allow verification. |
| pack.json | record_pack 2 | Pack version, publication metadata, record schema, and statistic inventory. |

Legacy record 1.0 and pack.json do not carry the common result envelope. Distinguish input schemas from command-result schemas.
`seen_log` uses kind to distinguish records and results. Manual import takes input-field objects in an array or JSONL, not completed hash-chain rows.


Use `datumseal schemas --json` to list current and readable versions and their bundled files. Manifest 1 is readable through dedicated checks but has no bundled schema. Readable verify_result versions are 2, 3, and 4.

In manifest 6, `vintages.ledger.kind` is `ledger` or `pack`. For a pack, `path` identifies its `records.jsonl` and `sha256` hashes that payload; `pack_version` identifies the pack version and `pack_manifest_sha256` hashes its `manifest.json`. A ledger has neither pack-specific field. See [freezing with a record pack](05-record-packs.md).

## All schemas bundled with Datumseal

For unversioned filenames, read schema_version inside the file. Preserved formats are never reinterpreted as newer ones.
Apply a record schema to every JSONL row. Pack integrity, dates, and selection semantics also require CLI checks.

| Schema | Kind | Declared version |
| --- | --- | --- |
| [datumseal/schemas/asof_result.v1.schema.json](../../datumseal/schemas/asof_result.v1.schema.json) | asof_result | 1 |
| [datumseal/schemas/asof_result.v2.schema.json](../../datumseal/schemas/asof_result.v2.schema.json) | asof_result | 2 |
| [datumseal/schemas/asof_result.v3.schema.json](../../datumseal/schemas/asof_result.v3.schema.json) | asof_result | 3 |
| [datumseal/schemas/asof_result.v4.schema.json](../../datumseal/schemas/asof_result.v4.schema.json) | asof_result | 4 |
| [datumseal/schemas/command_error.v1.schema.json](../../datumseal/schemas/command_error.v1.schema.json) | command_error | 1 |
| [datumseal/schemas/last_revision_result.v1.schema.json](../../datumseal/schemas/last_revision_result.v1.schema.json) | last_revision_result | 1 |
| [datumseal/schemas/last_revision_result.v2.schema.json](../../datumseal/schemas/last_revision_result.v2.schema.json) | last_revision_result | 2 |
| [datumseal/schemas/last_revision_result.v3.schema.json](../../datumseal/schemas/last_revision_result.v3.schema.json) | last_revision_result | 3 |
| [datumseal/schemas/last_revision_result.v4.schema.json](../../datumseal/schemas/last_revision_result.v4.schema.json) | last_revision_result | 4 |
| [datumseal/schemas/ledger_result.v1.schema.json](../../datumseal/schemas/ledger_result.v1.schema.json) | ledger_result | 1 |
| [datumseal/schemas/ledger_result.v2.schema.json](../../datumseal/schemas/ledger_result.v2.schema.json) | ledger_result | 2 |
| [datumseal/schemas/ledger_result.v3.schema.json](../../datumseal/schemas/ledger_result.v3.schema.json) | ledger_result | 3 |
| [datumseal/schemas/ledger_result.v4.schema.json](../../datumseal/schemas/ledger_result.v4.schema.json) | ledger_result | 4 |
| [datumseal/schemas/manifest.schema.json](../../datumseal/schemas/manifest.schema.json) | manifest | 3 |
| [datumseal/schemas/manifest.v2.schema.json](../../datumseal/schemas/manifest.v2.schema.json) | manifest | 2 |
| [datumseal/schemas/manifest.v4.schema.json](../../datumseal/schemas/manifest.v4.schema.json) | manifest | 4 |
| [datumseal/schemas/manifest.v5.schema.json](../../datumseal/schemas/manifest.v5.schema.json) | manifest | 5 |
| [datumseal/schemas/manifest.v6.schema.json](../../datumseal/schemas/manifest.v6.schema.json) | manifest | 6 |
| [datumseal/schemas/markdown_result.v1.schema.json](../../datumseal/schemas/markdown_result.v1.schema.json) | markdown_result | 1 |
| [datumseal/schemas/schemas_result.v1.schema.json](../../datumseal/schemas/schemas_result.v1.schema.json) | schemas_result | 1 |
| [datumseal/schemas/seen_log.v1.schema.json](../../datumseal/schemas/seen_log.v1.schema.json) | seen_log | 1 |
| [datumseal/schemas/verify_result.schema.json](../../datumseal/schemas/verify_result.schema.json) | verify_result | 3 |
| [datumseal/schemas/verify_result.v2.schema.json](../../datumseal/schemas/verify_result.v2.schema.json) | verify_result | 2 |
| [datumseal/schemas/verify_result.v4.schema.json](../../datumseal/schemas/verify_result.v4.schema.json) | verify_result | 4 |
| [datumseal/ledger/record.schema.json](../../datumseal/ledger/record.schema.json) | revision_record | 1.0 |
| [datumseal/ledger/record.v2.schema.json](../../datumseal/ledger/record.v2.schema.json) | revision_record | 2 |
| [datumseal/ledger/record.v3.schema.json](../../datumseal/ledger/record.v3.schema.json) | revision_record | 3 |
| [datumseal/ledger/record.v4.schema.json](../../datumseal/ledger/record.v4.schema.json) | revision_record | 4 |
| [datumseal/ledger/record_pack.v1.schema.json](../../datumseal/ledger/record_pack.v1.schema.json) | record_pack | 1 |
| [datumseal/ledger/record.v5.schema.json](../../datumseal/ledger/record.v5.schema.json) | revision_record | 5 |
| [datumseal/ledger/record_pack.v2.schema.json](../../datumseal/ledger/record_pack.v2.schema.json) | record_pack | 2 |
| [datumseal/tables/rejected_rows.schema.json](../../datumseal/tables/rejected_rows.schema.json) | rejected_rows | 2 |
| [datumseal/tables/rejected_rows_v1.schema.json](../../datumseal/tables/rejected_rows_v1.schema.json) | rejected_rows | 1 |
| [datumseal/tables/rejected_rows_v3.schema.json](../../datumseal/tables/rejected_rows_v3.schema.json) | rejected_rows | 3 |


Schemas are bundled local files; reference URLs are not fetched. The built-in validator supports the bundled vocabulary and rejects unknown versions, nonlocal references, and unknown vocabulary.
Schema validity alone does not establish quotation accuracy, clock truthfulness, ledger completeness, or every selection rule.
[Exit reasons and remedies](02-codes.md) / [Reading record packs](05-record-packs.md)
