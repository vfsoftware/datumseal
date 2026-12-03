"""A2-5 user-authored rows, canonical values and preserved input versions."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
import hashlib
from pathlib import Path
import re
import shlex
import tempfile
import unittest

from datumseal import freeze, write_manifest
from datumseal.cli import main
from datumseal.contracts import load_schema, validate_contract
from datumseal.ledger import asof, last_revision, validate_ledger, group_for_change_type
from tests.helpers import project_tool_version
from tests.test_ledger import ROOT, record


KINDS = dict(zip(
    ("速報", "年次改定", "包括改定・基準改定", "誤りの訂正", "取り下げ"),
    ("preliminary", "annual", "comprehensive", "correction", "withdrawal")))
CHANGES = dict(zip(
    ("区分の付け替え", "測り方の変更", "元データの変更", "範囲の変更", "価格だけ", "数値の更新",
     "季節調整の更新", "基準年の変更", "表章の変更"),
    ("reclassification", "method", "source_data", "coverage", "price_only", "data_update",
     "seasonal_adjustment", "rebasing", "presentation")))
REQUIRED = {"statistic", "series", "vintage_id", "release_date", "release_kind",
            "revision_start", "change_types", "citation"}


def short_row(**changes):
    row = {k: v for k, v in record().items() if k in REQUIRED}
    row.update(release_kind="annual", change_types=["data_update"])
    row.update(changes)
    return row


class UserInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".a2-input-test-", dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "DEMO_ledger.jsonl"

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    def cli(self, action="validate", path=None):
        args = ["ledger", action, str(path or self.path), "--json"]
        if action != "validate":
            args += ["--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES", "--date", "2027-01-01"]
        if action == "last-revision":
            args += ["--period", "1995"]
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()):
            code = main(args)
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        value = json.loads(output.getvalue())
        self.assertEqual(code, value["exit_code"])
        validate_contract(value, value["type"])
        # Alias spelling changes input bytes, while normalized records agree.
        source_path = path or self.path
        if value.get("sources"):
            hashed = source_path / "manifest.json" if source_path.is_dir() else source_path
            self.assertEqual(value["sources"][0].pop("sha256"), hashlib.sha256(hashed.read_bytes()).hexdigest())
        value.pop("generated_at")
        return value

    def test_minimal_rows_all_commands_and_unknown_end(self):
        self.write(short_row())
        self.assertTrue(validate_ledger(self.path).ok)
        self.assertEqual(self.cli()["exit_code"], 0)
        self.assertEqual(self.cli("asof")["selected"]["release_kind"], "annual")
        value = self.cli("last-revision")
        self.assertEqual(value["exit_code"], 1)
        self.assertEqual(value["findings"][0]["code"], "unknown_revision_end")
        self.assertNotIn("revision_end", value["records"][0])
        self.write(short_row(revision_end="open"))
        self.assertEqual(self.cli("last-revision")["exit_code"], 0)

    def test_alias_and_english_ledgers_produce_identical_results(self):
        for alias, canonical in KINDS.items():
            for change_alias, change in CHANGES.items():
                with self.subTest(kind=canonical, change=change):
                    row = short_row(release_kind=canonical, change_types=[change], revision_end="open")
                    self.write(row)
                    english = [self.cli(a) for a in ("validate", "asof", "last-revision")]
                    row.update(release_kind=alias, change_types=[change_alias])
                    self.write(row)
                    self.assertEqual(english, [self.cli(a) for a in ("validate", "asof", "last-revision")])

    def test_old_versions_read_and_normalize_without_mutating_input(self):
        for version, name in (("1.0", None), (2, "DEMO_revision_record.json"),
                              (3, "DEMO_revision_record_v3.json"), (4, "DEMO_revision_record_v4.json")):
            row = record() if name is None else json.loads((ROOT / "datumseal/examples" / name).read_text())
            self.write(row)
            before = self.path.read_bytes()
            for action in ("validate", "asof", "last-revision"):
                value = self.cli(action)
                self.assertEqual(value["schema_version"], 4)
                self.assertEqual(value["records"][0]["schema_version"], 5)
                self.assertEqual(value["records"][0]["release_kind"], "annual")
                self.assertEqual(value["records"][0]["change_types"], ["data_update"])
            self.assertEqual(self.path.read_bytes(), before)

    def test_missing_required_fields_and_invalid_values_stop_at_one(self):
        rows = []
        for field in REQUIRED:
            row = short_row()
            del row[field]
            rows.append(row)
        for field in ("title", "url", "locator", "quote", "retrieved"):
            row = short_row()
            del row["citation"][field]
            rows.append(row)
        rows += [short_row(release_kind=v) for v in ("DEMO_UNKNOWN", [], None, True)]
        rows += [short_row(change_types=v) for v in (["DEMO_UNKNOWN"], [[]], [], None)]
        for row in rows:
            self.write(row)
            for action in ("validate", "asof", "last-revision"):
                with self.subTest(row=row, action=action):
                    value = self.cli(action)
                    self.assertEqual(value["exit_code"], 1)
                    self.assertFalse(value.get("records"))

    def test_alias_duplicates_inside_and_between_rows(self):
        self.write(short_row(change_types=["価格だけ", "price_only"]))
        self.assertFalse(validate_ledger(self.path).ok)
        self.write(short_row(), short_row(release_kind="年次改定", change_types=["数値の更新"]))
        result = validate_ledger(self.path)
        self.assertEqual(result.errors[0].code, "duplicate_record")
        self.assertEqual((result.errors[0].line, result.errors[0].related_line), (2, 1))

    def test_alias_base_warnings_and_withdrawal_filter_match(self):
        older = short_row(base="2020", revision_end="open")
        newer = short_row(vintage_id="DEMO_NEW", base="2015", release_date="2026-08-01",
                          release_kind="withdrawal", change_types=[], revision_end="open")
        self.write(older, newer)
        expected = [self.cli(a) for a in ("validate", "asof", "last-revision")]
        older.update(release_kind="年次改定", change_types=["数値の更新"])
        newer["release_kind"] = "取り下げ"
        self.write(older, newer)
        actual = [self.cli(a) for a in ("validate", "asof", "last-revision")]
        self.assertEqual(expected, actual)
        self.assertEqual(actual[0]["findings"][0]["code"], "base_regression")
        for value in actual[1:]:
            self.assertEqual(value["selected"]["vintage_id"], "DEMO_V1")
            self.assertEqual(value["conditions"]["exclude_release_kinds"], ["withdrawal"])

    def test_new_schema_code_readme_values_and_groups_agree(self):
        from datumseal.ledger.ledger import RELEASE_KIND_ALIASES, CHANGE_TYPE_ALIASES
        schema = load_schema("revision_record", 5)
        self.assertEqual(set(schema["required"]), REQUIRED)
        self.assertEqual(schema["properties"]["release_kind"]["enum"], list(KINDS.values()))
        self.assertEqual(schema["properties"]["change_types"]["items"]["enum"], list(CHANGES.values()))
        self.assertEqual(RELEASE_KIND_ALIASES, KINDS)
        self.assertEqual(CHANGE_TYPE_ALIASES, CHANGES)
        self.assertEqual(schema["$defs"]["group"]["enum"], ["classification", "within_classification", "price"])
        value_guides = [(ROOT / "docs" / lang / "05-record-packs.md").read_text(encoding="utf-8")
                        for lang in ("ja", "en")]
        for field, aliases in (("release_kind", KINDS), ("change_type", CHANGES)):
            self.assertEqual(schema["$defs"][field + "_input"]["enum"], list(aliases.values()) + list(aliases))
            for alias, canonical in aliases.items():
                self.assertIn(f"{alias} -> {canonical}", schema["$defs"][field + "_input"]["description"])
                for guide in value_guides:
                    self.assertIn(f"| {canonical} | {alias} |", guide)
        for alias, canonical in CHANGES.items():
            expected = {"reclassification": "classification", "presentation": "classification",
                        "price_only": "price", "rebasing": "price"}.get(canonical, "within_classification")
            self.assertEqual(group_for_change_type(alias), expected)
            self.assertEqual(group_for_change_type(canonical), expected)
            for guide in value_guides:
                self.assertIn(f"| {canonical} | {alias} | {expected} |", guide)

    def test_new_change_types_groups_aliases_and_demo_ledger(self):
        expected = {"seasonal_adjustment": "within_classification", "rebasing": "price", "presentation": "classification"}
        aliases = {"seasonal_adjustment": "季節調整の更新", "rebasing": "基準年の変更", "presentation": "表章の変更"}
        for english, group in expected.items():
            self.assertEqual(group_for_change_type(english), group)
            self.assertEqual(group_for_change_type(aliases[english]), group)
            self.write(short_row(change_types=[aliases[english]]))
            alias_value = validate_ledger(self.path)
            self.write(short_row(change_types=[english]))
            english_value = validate_ledger(self.path)
            self.assertTrue(alias_value.ok and english_value.ok)
            self.assertEqual(alias_value.records, english_value.records)
            self.assertEqual(english_value.records[0]["change_types"], [english])
        demo = ROOT / "datumseal/examples/DEMO_new_change_types_v5.jsonl"
        result = validate_ledger(demo)
        self.assertTrue(result.ok)
        self.assertEqual([r["change_types"][0] for r in result.records], list(expected))
        self.write(short_row(change_types=["rebasing", "基準年の変更"]))
        self.assertFalse(validate_ledger(self.path).ok)
        self.write(short_row(schema_version=4, change_types=["rebasing"]))
        self.assertFalse(validate_ledger(self.path).ok)

    def test_old_english_and_alias_inputs_produce_identical_results(self):
        for name in (None, "DEMO_revision_record.json", "DEMO_revision_record_v3.json", "DEMO_revision_record_v4.json"):
            row = record() if name is None else json.loads((ROOT / "datumseal/examples" / name).read_text())
            self.write(row)
            expected = [self.cli(a) for a in ("validate", "asof", "last-revision")]
            english = deepcopy(row)
            english["release_kind"] = KINDS[row["release_kind"]]
            english["change_types"] = [CHANGES[c] for c in row["change_types"]]
            self.write(english)
            self.assertEqual(expected, [self.cli(a) for a in ("validate", "asof", "last-revision")])

    def test_readme_short_ledger_and_commands_match_current_demos(self):
        readme = (ROOT / "docs/dev/ledger-development.md").read_text(encoding="utf-8")
        ledger = re.search(r"```jsonl\n(.*?)```", readme, re.S)[1]
        self.assertEqual(ledger, (ROOT / "datumseal/examples/DEMO_vintage_ledger_v5.jsonl").read_text(encoding="utf-8"))
        commands = [line for line in readme.splitlines() if line.startswith("datumseal ledger ")]
        self.assertEqual(len(commands), 3)
        version = project_tool_version()
        for line, kind in zip(commands, ("ledger", "asof", "last_revision")):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = main(shlex.split(line)[1:])
            self.assertEqual(code, 0)
            value = json.loads(out.getvalue())
            demo = json.loads((ROOT / f"datumseal/examples/DEMO_{kind}_result_v4.json").read_text())
            value.pop("generated_at")
            demo.pop("generated_at")
            self.assertEqual(value, dict(demo, tool_version=version))

    def test_optional_envelope_is_validated_when_present(self):
        self.write(short_row(schema_version=5, type="revision_record", command="ledger validate", findings=[], exit_code=0))
        self.assertTrue(validate_ledger(self.path).ok)
        for changes in ({"schema_version": 999}, {"schema_version": True}, {"schema_version": None},
                        {"type": "DEMO_BAD"}, {"exit_code": 1}, {"tool_version": []},
                        {"findings": [{"level": "stop", "code": "DEMO", "where": "DEMO", "reason": "DEMO"}]}):
            self.write(short_row(**changes))
            self.assertFalse(validate_ledger(self.path).ok, changes)

    def test_legacy_free_form_tool_version_remains_readable_in_result_schema(self):
        self.write(record(tool_version="DEMO_legacy"))
        value = self.cli()
        self.assertEqual(value["exit_code"], 0)
        self.assertEqual(value["records"][0]["tool_version"], "DEMO_legacy")

    def test_new_pack_short_rows_all_commands_and_version_mismatch(self):
        from tests.test_a2_pack import pack_metadata
        pack = self.root / "DEMO_pack"
        pack.mkdir()
        metadata = pack_metadata()
        metadata.update(schema_version=2, record_schema="record.v5")
        (pack / "pack.json").write_text(json.dumps(metadata), encoding="utf-8")
        (pack / "PROVENANCE.md").write_text("DEMO_provenance\n", encoding="utf-8")
        for changes in ({}, {"schema_version": 5}, {"release_kind": "年次改定", "change_types": ["数値の更新"]},
                        {"schema_version": 4}):
            row = short_row(revision_end="open", **changes)
            if changes.get("schema_version") == 4:
                row = json.loads((ROOT / "datumseal/examples/DEMO_revision_record_v4.json").read_text())
            (pack / "records.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            manifest = pack / "manifest.json"
            if manifest.exists():
                manifest.rename(self.root / f"DEMO_saved_manifest_{len(list(self.root.glob('DEMO_saved*')))}.json")
            write_manifest(freeze(pack, exclude=["manifest.json"]), manifest)
            for action in ("validate", "asof", "last-revision"):
                value = self.cli(action, pack)
                self.assertEqual(value["exit_code"], 1 if changes.get("schema_version") == 4 else 0)
                if changes.get("schema_version") == 4:
                    self.assertEqual(value["findings"][0]["code"], "pack_record_schema")


if __name__ == "__main__":
    unittest.main()
