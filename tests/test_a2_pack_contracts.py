"""New U-06 contracts and examples; historical contract files stay unchanged."""
import json
import unittest

from datumseal.contracts import check_schema, validate_contract
from tests.test_ledger import ROOT

SCHEMAS = ["datumseal/ledger/record.v4.schema.json", "datumseal/ledger/record_pack.v1.schema.json"] + [
    f"datumseal/schemas/{name}.v2.schema.json"
    for name in ("ledger_result", "asof_result", "last_revision_result")]
EXAMPLES = [("DEMO_pack.json", "record_pack"), ("DEMO_revision_record_v4.json", "revision_record")]


class PackContractTests(unittest.TestCase):
    def test_new_schemas_are_supported_by_bundled_validator(self):
        for path in SCHEMAS:
            with self.subTest(path=path):
                check_schema(json.loads((ROOT / path).read_text(encoding="utf-8")))

    def test_new_demo_examples_match_their_declared_contracts(self):
        for filename, kind in EXAMPLES:
            with self.subTest(filename=filename):
                validate_contract(json.loads((ROOT / "datumseal/examples" / filename).read_text(encoding="utf-8")), kind)

    def test_new_schemas_against_official_meta_schema_when_available(self):
        try:
            from jsonschema import Draft202012Validator
        except ModuleNotFoundError as error:
            if error.name != "jsonschema":
                raise
            self.skipTest("jsonschema is not installed; no download or installation permitted")
        for path in SCHEMAS:
            with self.subTest(path=path):
                Draft202012Validator.check_schema(json.loads((ROOT / path).read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
