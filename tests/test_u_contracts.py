"""U-01 contracts; only fabricated DEMO_ inputs, offline stdlib validation."""
import copy
import importlib
from importlib import metadata, resources
import json
import tomllib
import unittest
from unittest.mock import patch

from tests.helpers import ROOT, fixture_directory
from tests.test_ledger import record


class UnifiedContractTests(unittest.TestCase):
    def test_one_tool_version_with_uninstalled_fallback(self):
        version = importlib.import_module("datumseal.version")
        expected = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        with patch.object(version.metadata, "version", side_effect=metadata.PackageNotFoundError):
            self.assertEqual(version.get_version(), expected)
        with patch.object(version.metadata, "version", return_value="9.8.7"):
            self.assertEqual(version.get_version(), "9.8.7")
        import datumseal.tables
        import datumseal
        import datumseal.ledger
        from datumseal.contracts import TOOL_VERSION
        self.assertEqual({datumseal.tables.__version__, datumseal.__version__,
                          datumseal.ledger.__version__, TOOL_VERSION}, {expected})

    def test_all_latest_examples_and_broken_envelopes(self):
        from datumseal.contracts import load_schema, validate_contract
        names = ("rejected_rows", "manifest", "verify_result", "revision_record", "asof_result",
                 "ledger_result", "command_error", "markdown_result")
        required = ("schema_version", "tool_version", "generated_at", "command", "exit_code", "findings")
        for name in names:
            sample = json.loads(resources.files("datumseal").joinpath(
                "examples", ("DEMO_manifest_v6.json" if name == "manifest" else
                             f"DEMO_{name}_v4.json" if name in ("ledger_result", "asof_result") else
                             f"DEMO_{name}.json")).read_text(encoding="utf-8"))
            with self.subTest(name=name):
                self.assertEqual(type(sample["schema_version"]), int)
                self.assertEqual(sample["schema_version"], load_schema(name)["properties"]["schema_version"]["const"])
                validate_contract(sample, name)
            for field in required:
                bad = copy.deepcopy(sample)
                del bad[field]
                with self.subTest(name=name, missing=field), self.assertRaises(ValueError):
                    validate_contract(bad, name)
            for field, value in (("schema_version", True), ("schema_version", 999),
                                 ("tool_version", 3), ("tool_version", ""),
                                 ("generated_at", "2026-02-30T00:00:00Z"),
                                 ("generated_at", "2026-11-11T09:00:00+09:00"),
                                 ("command", 3), ("command", ""), ("exit_code", True),
                                 ("exit_code", 4), ("findings", {}),
                                 ("findings", [{"level": "warn", "code": "DEMO", "reason": "DEMO", "where": "DEMO"}]),
                                 ("findings", [{"level": "stop", "code": "DEMO", "reason": "DEMO"}])):
                bad = copy.deepcopy(sample)
                bad[field] = value
                with self.subTest(name=name, field=field, value=value), self.assertRaises(ValueError):
                    validate_contract(bad, name)
            for field in ("level", "code", "reason", "where"):
                for invalid in (None, 3, ""):
                    bad = copy.deepcopy(sample)
                    bad["findings"] = [{"level": "stop", "code": "DEMO", "reason": "DEMO", "where": "DEMO"}]
                    if invalid is None:
                        del bad["findings"][0][field]
                    else:
                        bad["findings"][0][field] = invalid
                    with self.subTest(name=name, field=field, invalid=invalid), self.assertRaises(ValueError):
                        validate_contract(bad, name)

    def test_known_old_outputs_remain_readable_and_files_unchanged(self):
        from datumseal.contracts import validate_contract
        from datumseal import load_manifest, compare
        from datumseal.tables.schema import load_schema, validate
        validate(json.loads((ROOT / "examples/rejected_rows.json").read_text()), load_schema(1))
        validate(json.loads((ROOT / "datumseal/tables/examples/rejected_rows_v2.json").read_text()), load_schema(2))
        root = fixture_directory()
        (root / "plan.md").write_bytes(b"abc")
        original = ROOT / "datumseal/examples/manifest.json"
        before = original.read_bytes()
        frozen = load_manifest(original)
        self.assertEqual(frozen["schema_version"], 3)
        validate_contract(frozen, "manifest")
        validate_contract(json.loads((ROOT / "datumseal/examples/verify_result.json").read_text()), "verify_result")
        self.assertTrue(compare(frozen, root)["content_matches"])
        self.assertEqual(original.read_bytes(), before)
        import datumseal.ledger
        path = root / "DEMO_ledger.jsonl"
        path.write_text(json.dumps(record()) + "\n")
        self.assertTrue(datumseal.ledger.validate_ledger(path).ok)
        validate_contract(record(), "revision_record")

    def test_new_revision_record_is_accepted_by_existing_ledger_api(self):
        from datumseal.contracts import validate_contract
        from datumseal.ledger import validate_ledger
        value = json.loads((ROOT / "datumseal/examples/DEMO_revision_record.json").read_text())
        validate_contract(value, "revision_record")
        root = fixture_directory()
        path = root / "DEMO_ledger.jsonl"
        path.write_text(json.dumps(value, ensure_ascii=False) + "\n")
        result = validate_ledger(path)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.records[0]["schema_version"], 5)
        for field in ("generated_at", "command", "findings"):
            bad = copy.deepcopy(value)
            del bad[field]
            path.write_text(json.dumps(bad) + "\n")
            self.assertFalse(validate_ledger(path).ok)

    def test_asof_contract_declares_query_inputs_selection_and_no_match(self):
        from datumseal.contracts import validate_contract
        value = json.loads((ROOT / "datumseal/examples/DEMO_asof_result.json").read_text())
        self.assertTrue(value["found"])
        self.assertTrue(value["records"])
        self.assertEqual(value["selected"]["statistic"], "DEMO_STATISTIC")
        self.assertEqual(value["conditions"], {
            "release_date_lte": value["query"]["date"], "exclude_release_kinds": ["取り下げ"],
            "maximize": ["release_date", "release_seq"], "default_release_seq": 1,
        })
        validate_contract(value, "asof_result")
        absent = json.loads((ROOT / "datumseal/examples/DEMO_asof_no_match.json").read_text())
        self.assertFalse(absent["found"])
        self.assertIsNone(absent["selected"])
        self.assertEqual(absent["exit_code"], 1)
        self.assertTrue(absent["findings"])
        validate_contract(absent, "asof_result")
        for update in ({"selected": None}, {"found": False}, {"records": {}},
                       {"conditions": {}}, {"query": {}}, {"exit_code": 1}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate_contract(dict(value, **update), "asof_result")


if __name__ == "__main__":
    unittest.main()
