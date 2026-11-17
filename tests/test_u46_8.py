"""Bundled schema IDs must not collide or misidentify an A3 version."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SchemaIdentityTests(unittest.TestCase):
    def test_bundled_ids_are_unique_and_a3_id_versions_match(self):
        schemas = {}
        for directory in ("datumseal/schemas", "datumseal/ledger", "datumseal/tables"):
            paths = sorted((ROOT / directory).rglob("*.schema.json"))
            self.assertTrue(paths, directory)
            for path in paths:
                relative = path.relative_to(ROOT).as_posix()
                schemas[relative] = json.loads(path.read_text(encoding="utf-8"))

        owners = {}
        for relative, schema in schemas.items():
            # An absent optional ID cannot collide; A3 IDs are required below.
            if "$id" not in schema:
                continue
            with self.subTest(schema=relative, check="unique_id"):
                schema_id = schema["$id"]
                self.assertIsInstance(schema_id, str)
                self.assertTrue(schema_id)
                self.assertNotIn(schema_id, owners,
                                 f"duplicate $id in {owners.get(schema_id)} and {relative}")
                owners[schema_id] = relative

        a3_paths = sorted((ROOT / "datumseal/tables").glob("rejected_rows*.schema.json"))
        self.assertTrue(a3_paths)
        for path in a3_paths:
            relative = path.relative_to(ROOT).as_posix()
            with self.subTest(schema=relative, check="a3_version"):
                schema = schemas[relative]
                schema_id = schema["$id"]
                version = schema["properties"]["schema_version"]["const"]
                self.assertIs(type(version), int)
                self.assertRegex(schema_id, r":[0-9]+$")
                self.assertEqual(schema_id.rsplit(":", 1)[1], str(version))


if __name__ == "__main__":
    unittest.main()
