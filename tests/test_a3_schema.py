"""C0: validate both schema structure and actual command output."""
import copy
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from unittest.mock import patch

from datumseal.cli import main
from tests.helpers import ROOT, fixture_directory


class A3SchemaTests(unittest.TestCase):
    def schema(self):
        from datumseal.tables.schema import load_schema
        return load_schema()

    def validate(self, payload):
        from datumseal.tables.schema import validate
        validate(payload, self.schema())

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["read", *map(str, args)])
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        return code, json.loads(out.getvalue())

    def test_schema_checks_itself_and_rejects_broken_schemas(self):
        from datumseal.tables.schema import check_schema
        schema = self.schema()
        check_schema(schema)
        mutations = [dict(schema, type="typo"), dict(schema, requird=["type"]), dict(schema, required="type"), dict(schema, pattern="["), dict(schema, **{"$ref": "#/$defs/absent"})]
        for broken in mutations:
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    check_schema(broken)

    def test_frozen_example_passes_and_corrupt_examples_fail(self):
        from datumseal.tables.schema import load_schema, validate
        example = json.loads((ROOT / "examples" / "rejected_rows.json").read_text())
        # Keep the original artifact, and validate it against its original v1.
        validate(example, load_schema(1))
        example = json.loads((ROOT / "datumseal/tables" / "examples" / "rejected_rows_v2.json").read_text())
        validate(example, load_schema(2))
        example = json.loads((ROOT / "datumseal/examples/DEMO_rejected_rows.json").read_text())
        self.validate(example)
        variants = []
        for key in ("type", "schema_version", "tool_version", "generated_at", "rejected_rows", "row_counts"):
            broken = copy.deepcopy(example)
            del broken[key]
            variants.append(broken)
        for key, value in (("schema_version", True), ("schema_version", 9), ("tool_version", ""), ("generated_at", "2026-02-30T01:00:00Z"), ("generated_at", "2026-11-11T01:00:00+09:00"), ("type", "manifest"), ("rows_read", -1)):
            broken = copy.deepcopy(example)
            broken[key] = value
            variants.append(broken)
        for mutate in (
            lambda p: p["rejected_rows"][0].pop("reason"),
            lambda p: p["rejected_rows"][0].update(kind="value"),
            lambda p: p["accepted"][0]["values"][1].update(kind="missing", marker=None),
            lambda p: p.update(blocked=True),
        ):
            broken = copy.deepcopy(example)
            mutate(broken)
            variants.append(broken)
        for broken in variants:
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    self.validate(broken)

    def test_cli_all_statuses_are_c0_and_both_modes_use_rejected_rows(self):
        root = fixture_directory()
        for text, mode, status, code in (
            ("年,値\n2023,…\n", "strict", "ok", 0),
            ("年,値\n2023,…\n不明,7\n", "report", "review_required", 1),
            ("年,値\n2023,…\n不明,7\n", "strict", "blocked", 1),
            ("年,値\n2023,…\n※注\nH30,7\n", "report", "blocked", 1),
        ):
            with self.subTest(mode=mode, status=status):
                path = root / "synthetic.csv"
                path.write_text(text, encoding="utf-8-sig")
                actual_code, payload = self.invoke(path, "--mode", mode, "--json")
                self.assertEqual(actual_code, code)
                self.assertEqual(payload["type"], "rejected_rows")
                self.assertEqual(payload["status"], status)
                self.assertEqual(payload["rows_read"], len(text.splitlines()))
                self.assertEqual(sum(payload["row_counts"].values()), payload["rows_read"])
                self.validate(payload)
        for mode in ("strict", "report"):
            code, payload = self.invoke(root / "missing.csv", "--mode", mode, "--json")
            self.assertEqual(code, 2)
            self.assertEqual(payload["status"], "input_error")
            self.validate(payload)

    def test_cli_lost_row_fault_stops_nonzero_with_no_partial_values(self):
        from datumseal.tables import audit_rows
        report = audit_rows([["年", "値"], ["2022", "1"], ["2023", "2"]])
        broken = replace(report, accepted=report.accepted[:-1])
        with patch("datumseal.tables.cli.read_table", return_value=broken):
            code, payload = self.invoke("invented.csv")
        self.assertNotEqual(code, 0)
        self.assertEqual(payload["accepted"], [])
        self.assertTrue(payload["blocked"])
        self.assertIn("保存", payload["error"])
        self.validate(payload)
        # Exercise the actual process exit boundary too, in both modes.
        script = '''
import sys
from dataclasses import replace
from unittest.mock import patch
from datumseal.tables import audit_rows
from datumseal.cli import main
report = audit_rows([["year", "value"], ["2022", "1"], ["2023", "2"]])
broken = replace(report, accepted=report.accepted[:-1])
with patch("datumseal.tables.cli.read_table", return_value=broken):
    raise SystemExit(main(["read", "synthetic.csv", "--json", "--mode", sys.argv[1]]))
'''
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                run = subprocess.run([sys.executable, "-c", script, mode], cwd=ROOT, text=True, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 2, run.stderr)
                payload = json.loads(run.stdout)
                self.assertEqual(payload["accepted"], [])
                self.assertIn("保存", payload["error"])
                self.validate(payload)
