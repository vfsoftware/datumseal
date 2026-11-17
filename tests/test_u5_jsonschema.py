"""U-05: bundled contracts against the official, test-only Draft validator."""
import copy
from datetime import datetime
import json
from pathlib import Path
import re
import unittest

from datumseal.tables.schema import validate as limited_validate

try:
    from jsonschema import Draft202012Validator, FormatChecker
except ModuleNotFoundError as error:
    if error.name != "jsonschema":
        raise
    Draft202012Validator = FormatChecker = None


def make_format_checker():
    """jsonschema の date-time は追加部品（rfc3339-validator）が要るので、標準ライブラリで RFC 3339 を検査する。"""
    checker = FormatChecker()
    pattern = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")

    @checker.checks("date-time")
    def _date_time(value):
        if not isinstance(value, str) or not pattern.match(value):
            return False
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
        return True

    return checker


ROOT = Path(__file__).resolve().parents[1]
SKIP_REASON = "jsonschema is not installed; U-05 requires the test extra"

# Explicit artifact-to-contract table: do not infer a schema from the value
# being checked (a wrong type/version in the artifact must fail).
EXAMPLE_VERSIONS = {
    'datumseal/examples/DEMO_manifest_v6.json': ('manifest', 6),
    'datumseal/examples/DEMO_manifest_pack_v6.json': ('manifest', 6),
    'datumseal/examples/DEMO_ledger_result_multi_v4.json': ('ledger_result', 4),
    'datumseal/examples/DEMO_asof_result_multi_v4.json': ('asof_result', 4),
    'datumseal/examples/DEMO_last_revision_result_multi_v4.json': ('last_revision_result', 4),
    'datumseal/examples/DEMO_revision_record_v5.json': ('revision_record', 5),
    'datumseal/examples/DEMO_vintage_ledger_v5.jsonl': ('revision_record', 5),
    'datumseal/examples/DEMO_new_change_types_v5.jsonl': ('revision_record', 5),
    'datumseal/examples/DEMO_pack_v2.json': ('record_pack', 2),
    'datumseal/examples/DEMO_ledger_result_v3.json': ('ledger_result', 3),
    'datumseal/examples/DEMO_ledger_result_v4.json': ('ledger_result', 4),
    'datumseal/examples/DEMO_asof_result_v3.json': ('asof_result', 3),
    'datumseal/examples/DEMO_asof_result_v4.json': ('asof_result', 4),
    'datumseal/examples/DEMO_last_revision_result_v3.json': ('last_revision_result', 3),
    'datumseal/examples/DEMO_last_revision_result_v4.json': ('last_revision_result', 4),
    'datumseal/examples/DEMO_manifest_v5.json': ('manifest', 5),
    'datumseal/examples/DEMO_vintage_ledger.jsonl': ('revision_record', 3),
    'datumseal/examples/DEMO_seen_vintage_check.json': ('seen_log', 1),
    'datumseal/examples/DEMO_manifest.json': ('manifest', 4),
    'datumseal/examples/DEMO_verify_result.json': ('verify_result', 4),
    'datumseal/examples/DEMO_rejected_rows.json': ('rejected_rows', 3),
    'datumseal/examples/DEMO_revision_record.json': ('revision_record', 2),
    'datumseal/examples/DEMO_revision_record_v3.json': ('revision_record', 3),
    'datumseal/examples/DEMO_revision_record_v4.json': ('revision_record', 4),
    'datumseal/examples/DEMO_pack.json': ('record_pack', 1),
    'datumseal/examples/DEMO_ledger_result_v2.json': ('ledger_result', 2),
    'datumseal/examples/DEMO_asof_result_v2.json': ('asof_result', 2),
    'datumseal/examples/DEMO_last_revision_result_v2.json': ('last_revision_result', 2),
    'datumseal/examples/DEMO_last_revision_result.json': ('last_revision_result', 1),
    'datumseal/examples/DEMO_asof_result.json': ('asof_result', 1),
    'datumseal/examples/DEMO_asof_no_match.json': ('asof_result', 1),
    'datumseal/examples/DEMO_ledger_result.json': ('ledger_result', 1),
    'datumseal/examples/DEMO_command_error.json': ('command_error', 1),
    'datumseal/examples/DEMO_markdown_result.json': ('markdown_result', 1),
    'datumseal/examples/DEMO_seen_record.json': ('seen_log', 1),
    'datumseal/examples/DEMO_seen_add.json': ('seen_log', 1),
    'datumseal/examples/DEMO_seen_check.json': ('seen_log', 1),
    'datumseal/examples/DEMO_seen_list.json': ('seen_log', 1),
    'datumseal/examples/DEMO_seen_log.jsonl': ('seen_log', 1),
    'examples/rejected_rows.json': ('rejected_rows', 1),
    'datumseal/tables/examples/rejected_rows_v1.json': ('rejected_rows', 1),
    'datumseal/tables/examples/rejected_rows_v2.json': ('rejected_rows', 2),
    'datumseal/examples/manifest.json': ('manifest', 3),
    'datumseal/examples/verify_result.json': ('verify_result', 3),
    'datumseal/examples/DEMO_schemas_result.json': ('schemas_result', 1),
}
from datumseal.registry import schema_path
EXAMPLES = {path: schema_path(kind, version)
            for path, (kind, version) in EXAMPLE_VERSIONS.items()}
MARKDOWN_EXAMPLES = {
    "datumseal/examples/DEMO_manifest.md": "datumseal/examples/DEMO_manifest.json",
    "datumseal/examples/DEMO_seen_table.md": "datumseal/examples/DEMO_seen_log.jsonl",
    "datumseal/examples/manifest.md": "datumseal/examples/manifest.json",
}
# Human-readable synthetic text with no machine contract (U-06 pack notice).
# 呼び出しの見本（V-04）の .R・.do も機械の契約を持たない文字の見本。
TEXT_EXAMPLES = {"datumseal/examples/DEMO_PROVENANCE.md",
                 "examples/stata_r/DEMO_call.R", "examples/stata_r/DEMO_call.do"}
HISTORICAL_SCHEMAS = {
    "datumseal/schemas/manifest.v2.schema.json",
    "datumseal/schemas/verify_result.v2.schema.json",
    "datumseal/ledger/record.schema.json",
}


def read_json(relative):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


def schema_paths():
    return {
        path.relative_to(ROOT).as_posix()
        for directory in ("datumseal/tables", "datumseal/schemas", "datumseal/ledger")
        for path in (ROOT / directory).rglob("*.schema.json")
    }


def samples():
    for relative, schema in EXAMPLES.items():
        if relative.endswith(".jsonl"):
            lines = (ROOT / relative).read_text(encoding="utf-8").splitlines()
            if not lines:
                raise AssertionError("empty JSONL example: " + relative)
            for number, line in enumerate(lines, 1):
                yield f"{relative}:{number}", schema, json.loads(line)
        else:
            yield relative, schema, read_json(relative)
    # Explicitly retain the older field sets; no product conversion or writes.
    manifest = read_json("datumseal/examples/manifest.json")
    for key in ("ignore_rules", "text_hashes"):
        del manifest[key]
    manifest["schema_version"] = 2
    yield "DEMO_generated_manifest_v2", "datumseal/schemas/manifest.v2.schema.json", manifest
    result = read_json("datumseal/examples/verify_result.json")
    for key in ("ignore_rules", "text_normalize", "text_normalized", "ambiguous_moves", "warnings"):
        del result[key]
    result["schema_version"] = 2
    yield "DEMO_generated_verify_v2", "datumseal/schemas/verify_result.v2.schema.json", result
    record = read_json("datumseal/examples/DEMO_revision_record.json")
    for key in ("type", "generated_at", "command", "exit_code", "findings"):
        del record[key]
    record["schema_version"] = "1.0"
    yield "DEMO_generated_revision_v1", "datumseal/ledger/record.schema.json", record


def limited_accepts(value, schema):
    try:
        limited_validate(value, schema)
    except ValueError:
        return False
    return True


def broken_samples():
    """Mutations derived from the existing U/A4 contract rejection tests."""
    for label, schema, value in samples():
        required = read_json(schema).get("required")
        if required is None:
            # Union schemas (seen record/result) keep branch-specific envelopes.
            required = ["schema_version", "tool_version"]
            if "command" in value:
                required += ["type", "generated_at", "command", "exit_code", "findings"]
        for key in required:
            bad = copy.deepcopy(value)
            del bad[key]
            yield label + "/missing/" + key, schema, bad
        changes = [("schema_version", True), ("schema_version", 999), ("tool_version", 3)]
        if "command" in value:
            changes += [
                ("generated_at", "2026-11-11T09:00:00+09:00"),
                ("generated_at", "not-a-date"), ("command", 3),
                ("exit_code", True), ("exit_code", 4), ("findings", {}),
                ("findings", [{"level": "warning", "code": "DEMO", "reason": "DEMO", "where": "DEMO"}]),
                ("findings", [{"level": "stop", "code": "DEMO", "reason": "DEMO"}]),
            ]
        for number, (key, invalid) in enumerate(changes):
            bad = copy.deepcopy(value)
            bad[key] = invalid
            yield f"{label}/wrong/{key}/{number}", schema, bad
        if "command" in value:
            for key in ("level", "code", "reason", "where"):
                for invalid in (None, 3, ""):
                    bad = copy.deepcopy(value)
                    bad["findings"] = [{"level": "stop", "code": "DEMO", "reason": "DEMO", "where": "DEMO"}]
                    if invalid is None:
                        del bad["findings"][0][key]
                    else:
                        bad["findings"][0][key] = invalid
                    yield f"{label}/finding/{key}/{invalid}", schema, bad


@unittest.skipIf(Draft202012Validator is None, SKIP_REASON)
class OfficialSchemaTests(unittest.TestCase):
    maxDiff = None

    def validator(self, relative):
        return Draft202012Validator(read_json(relative), format_checker=make_format_checker())

    def test_every_current_and_historical_schema_matches_official_meta_schema(self):
        paths = schema_paths()
        self.assertTrue(paths)
        self.assertEqual(paths, set(EXAMPLES.values()) | HISTORICAL_SCHEMAS)
        for relative in sorted(paths):
            with self.subTest(schema=relative):
                schema = read_json(relative)
                self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
                Draft202012Validator.check_schema(schema)

    def test_example_table_covers_every_demo_and_preserved_example(self):
        paths = {
            p.relative_to(ROOT).as_posix()
            for directory in ("datumseal", "datumseal/tables", "datumseal/ledger", "examples")
            for p in (ROOT / directory).rglob("*")
            if p.is_file() and ("examples" in p.parts or p.name.startswith("DEMO_"))
        }
        self.assertEqual(paths, set(EXAMPLES) | set(MARKDOWN_EXAMPLES) | TEXT_EXAMPLES)
        self.assertEqual({schema for _, schema, _ in samples()}, schema_paths())

    def test_all_json_examples_and_each_jsonl_line_pass_both_validators(self):
        for label, relative, value in samples():
            with self.subTest(example=label):
                self.validator(relative).validate(value)
                limited_validate(value, read_json(relative))

    def test_markdown_examples_match_the_validated_json(self):
        from datumseal.markdown import manifest_markdown
        from datumseal.seen import seen_table
        for relative, source in MARKDOWN_EXAMPLES.items():
            with self.subTest(example=relative):
                if source.endswith(".jsonl"):
                    values = [value for label, _, value in samples() if label.startswith(source + ":")]
                    expected = seen_table(values) + "\n"
                else:
                    expected = manifest_markdown(read_json(source))
                self.assertEqual((ROOT / relative).read_text(encoding="utf-8"), expected)
        value = read_json("datumseal/examples/DEMO_markdown_result.json")
        self.assertEqual(value["markdown"], (ROOT / "datumseal/examples/DEMO_manifest.md").read_text(encoding="utf-8"))

    def test_missing_fields_wrong_types_and_invalid_levels_are_rejected_by_both(self):
        disagreements = []
        for label, relative, value in broken_samples():
            schema = read_json(relative)
            local = limited_accepts(value, schema)
            official = self.validator(relative).is_valid(value)
            if local or official:
                disagreements.append((label, local, official))
        self.assertEqual(disagreements, [], "Expected rejection (label, limited, jsonschema)")

    def test_format_checker_really_checks_dates_and_datetimes(self):
        checker = make_format_checker()
        self.assertIn("date", checker.checkers)
        self.assertIn("date-time", sorted(checker.checkers),
                      "date-time format checker is not registered")
        self.assertTrue(checker.conforms("2026-11-11T00:00:00Z", "date-time"))
        self.assertFalse(checker.conforms("2026-02-30T00:00:00Z", "date-time"))

    def test_impossible_dates_are_rejected_even_when_the_pattern_matches(self):
        accepted = []
        for label, relative, value in samples():
            for field in ("generated_at", "created_at", "seen_at", "release_date"):
                if field not in value:
                    continue
                bad = copy.deepcopy(value)
                bad[field] = "2026-02-30" if field == "release_date" else "2026-02-30T00:00:00Z"
                self.assertFalse(limited_accepts(bad, read_json(relative)), label + "/" + field)
                if self.validator(relative).is_valid(bad):
                    accepted.append(label + "/" + field)
        self.assertEqual(accepted, [], "jsonschema accepted impossible dates; verify optional format support")

    def test_known_limited_validator_disagreements_are_explicit(self):
        # Keep these visible until a separately scoped product fix is agreed.
        # Tuple order: limited acceptance, official acceptance.
        cases = []
        surrogate = read_json("datumseal/examples/DEMO_command_error.json")
        surrogate["findings"][0]["reason"] = "DEMO_" + chr(0xD800)
        cases.append(("DEMO_surrogate_reason", "datumseal/schemas/command_error.v1.schema.json",
                      surrogate, (False, True)))
        numeric_duplicates = read_json("datumseal/examples/DEMO_manifest.json")
        duplicate = copy.deepcopy(numeric_duplicates["files"][0])
        duplicate["size"] = float(duplicate["size"])
        numeric_duplicates["files"].append(duplicate)
        cases.append(("DEMO_numeric_unique_items", "datumseal/schemas/manifest.v4.schema.json",
                      numeric_duplicates, (True, False)))
        for label, relative, value, expected in cases:
            with self.subTest(case=label):
                actual = (limited_accepts(value, read_json(relative)), self.validator(relative).is_valid(value))
                self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
