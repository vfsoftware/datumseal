"""A4 C0 v1, with offline schema checks and deliberately broken samples."""
import copy
import json
import unittest
from tests.helpers import ROOT


class SeenContractTests(unittest.TestCase):
    def test_schema_and_every_demo_with_bad_envelopes(self):
        from datumseal.seen_contracts import load_schema, validate_contract
        from datumseal.contracts import check_schema
        schema = load_schema()
        check_schema(schema)
        paths = list((ROOT / "datumseal/examples").glob("DEMO_seen_*.json"))
        self.assertTrue(paths)
        rows = [json.loads(line) for line in (ROOT / "datumseal/examples/DEMO_seen_log.jsonl").read_text().splitlines()]
        samples = rows + [json.loads(p.read_text()) for p in paths]
        for value in samples:
            validate_contract(value, "seen_log")
            for key in ("type", "schema_version", "tool_version", "generated_at", "command", "exit_code", "findings"):
                bad = copy.deepcopy(value)
                del bad[key]
                with self.subTest(missing=key), self.assertRaises(ValueError):
                    validate_contract(bad, "seen_log")
            for field, invalid in (("schema_version", True), ("schema_version", 99), ("tool_version", ""),
                                   ("generated_at", "2026-02-30T00:00:00Z"),
                                   ("generated_at", "2026-01-01T09:00:00+09:00"),
                                   ("command", " "), ("exit_code", True), ("exit_code", 4),
                                   ("findings", [{"level": "warning", "code": "x", "reason": "x", "where": "x"}])):
                bad = dict(value, **{field: invalid})
                with self.subTest(field=field, invalid=invalid), self.assertRaises(ValueError):
                    validate_contract(bad, "seen_log")
        for version in (None, 2, True, "1"):
            if version is not None:
                with self.assertRaises(ValueError):
                    load_schema(version)

    def test_record_nested_shape_is_strict_and_optional_vintage_uses_a2_spelling(self):
        from datumseal.seen_contracts import validate_contract
        row = json.loads((ROOT / "datumseal/examples/DEMO_seen_log.jsonl").read_text().splitlines()[0])
        for field, value in (("series", " "), ("period", ""), ("who", ""), ("read_tool", ""),
                             ("source", "unknown"), ("vintage_id", ""), ("seen_at", "broken"),
                             ("sha256", "a" * 63), ("previous_sha256", "a" * 64 + "\n"),
                             ("sequence", 0), ("clock_uncertain", "yes"), ("unexpected", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_contract(dict(row, **{field: value}), "seen_log")
        for field in ("seen_at", "previous_sha256", "sha256", "series", "period", "reading"):
            bad = dict(row)
            del bad[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                validate_contract(bad, "seen_log")
        validate_contract(dict(row, vintage_id="DEMO_VINTAGE"), "seen_log")


if __name__ == "__main__":
    unittest.main()
