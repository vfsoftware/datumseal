"""U-02: all four exit statuses, JSON envelopes, aliases and process entry."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
import sys
import tomllib
import unittest
from unittest.mock import patch

from tests.helpers import ROOT, fixture_directory
from tests.test_ledger import record


class UnifiedCLITests(unittest.TestCase):
    def setUp(self):
        self.base = fixture_directory()
        self.study = self.base / "DEMO_study"
        self.study.mkdir()
        (self.study / "DEMO_plan.md").write_bytes(b"DEMO plan")
        self.table = self.base / "DEMO_table.csv"
        self.table.write_text("年,値\n2023,4\n", encoding="utf-8-sig")
        self.ledger = self.base / "DEMO_ledger.jsonl"
        self.ledger.write_text(json.dumps(record()) + "\n")
        self.manifest = self.base / "DEMO_manifest.json"

    def invoke(self, *args):
        from datumseal.cli import main
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(map(str, args)))
        payload = json.loads(out.getvalue())
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertEqual(payload["exit_code"], code)
        from datumseal.contracts import validate_contract
        validate_contract(payload, payload["type"])
        return code, payload, err.getvalue()

    def freeze(self):
        code, value, _ = self.invoke("freeze", self.study, "--output", self.manifest, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(value, json.loads(self.manifest.read_text()))
        return value

    def test_read_zero_one_two_and_three(self):
        self.assertEqual(self.invoke("read", self.table, "--json")[0], 0)
        self.table.write_text("年,値\n2023,4\n不明,9\n", encoding="utf-8-sig")
        for mode in ("strict", "report"):
            code, value, _ = self.invoke("read", self.table, "--mode", mode, "--json")
            self.assertEqual(code, 1)
            self.assertEqual(value["findings"][0]["level"], "stop" if mode == "strict" else "continue")
            self.assertTrue(value["rejected_rows"])
        self.assertEqual(self.invoke("read", self.base / "DEMO_missing.csv", "--json")[0], 2)
        with patch("datumseal.tables.cli.read_table", side_effect=RuntimeError("DEMO_SECRET")):
            code, value, err = self.invoke("read", self.table, "--json")
        self.assertEqual(code, 3)
        self.assertNotIn("DEMO_SECRET", json.dumps(value) + err)

    def test_freeze_zero_one_two_and_three(self):
        self.freeze()
        self.assertEqual(self.invoke("freeze", self.study, "--output", self.manifest, "--json")[0], 2)
        (self.study / "DEMO_link").symlink_to("DEMO_plan.md")
        destination = self.base / "DEMO_stopped.json"
        self.assertEqual(self.invoke("freeze", self.study, "--output", destination, "--json")[0], 1)
        self.assertFalse(destination.exists())
        with patch("datumseal.cli.freeze", side_effect=RuntimeError("DEMO_SECRET")):
            code, value, err = self.invoke("freeze", self.study, "--output", destination, "--json")
        self.assertEqual(code, 3)
        self.assertNotIn("DEMO_SECRET", json.dumps(value) + err)

    def test_verify_zero_one_two_and_three(self):
        self.freeze()
        self.assertEqual(self.invoke("verify", self.manifest, self.study, "--json")[0], 0)
        (self.study / "DEMO_plan.md").write_bytes(b"DEMO changed")
        code, value, _ = self.invoke("verify", self.manifest, self.study, "--json")
        self.assertEqual(code, 1)
        self.assertTrue(value["modified"])
        self.assertTrue(value["findings"])
        self.assertEqual(self.invoke("verify", self.base / "DEMO_missing.json", "--json")[0], 2)
        with patch("datumseal.cli.compare", side_effect=RuntimeError("DEMO_SECRET")):
            code, value, err = self.invoke("verify", self.manifest, self.study, "--json")
        self.assertEqual(code, 3)
        self.assertNotIn("DEMO_SECRET", json.dumps(value) + err)

    def test_ledger_validate_zero_one_two_and_three(self):
        self.assertEqual(self.invoke("ledger", "validate", self.ledger, "--json")[0], 0)
        self.ledger.write_text((json.dumps(record()) + "\n") * 2)
        code, value, _ = self.invoke("ledger", "validate", self.ledger, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(value["records"], [])
        self.assertIn("2", value["findings"][0]["where"])
        self.ledger.write_text("{broken\n")
        self.assertEqual(self.invoke("ledger", "validate", self.ledger, "--json")[0], 2)
        with patch("datumseal.ledger.sources.validate_ledger", side_effect=RuntimeError("DEMO_SECRET")):
            code, value, err = self.invoke("ledger", "validate", self.ledger, "--json")
        self.assertEqual(code, 3)
        self.assertNotIn("DEMO_SECRET", json.dumps(value) + err)

    def test_argparse_errors_are_json_and_exit_two_for_every_command(self):
        for args in (("read", "--mode", "bad"), ("freeze",), ("verify",),
                     ("ledger", "validate"), ("ledger", "asof"), ("seen",),
                     ("read", self.table, "--header-row", "bad"), ("unknown",)):
            with self.subTest(args=args):
                code, value, err = self.invoke(*args, "--json")
                self.assertEqual(code, 2)
                self.assertEqual(value["type"], "command_error")
                self.assertNotIn("Traceback", err)
                if args[0] in ("read", "freeze", "verify"):
                    self.assertEqual(value["command"], args[0])

    def test_internal_failures_exit_three_at_process_boundary_for_all_commands(self):
        self.freeze()
        cases = (("datumseal.tables.cli.read_table", ["read", str(self.table)]),
                 ("datumseal.cli.freeze", ["freeze", str(self.study), "--output", str(self.base / "DEMO_new.json")]),
                 ("datumseal.cli.compare", ["verify", str(self.manifest), str(self.study)]),
                 ("datumseal.ledger.sources.validate_ledger", ["ledger", "validate", str(self.ledger)]))
        script = """
import json, sys
from unittest.mock import patch
from datumseal.cli import main
with patch(sys.argv[1], side_effect=RuntimeError('DEMO_PRIVATE')):
    raise SystemExit(main(json.loads(sys.argv[2]) + ['--json']))
"""
        for target, argv in cases:
            with self.subTest(target=target):
                run = subprocess.run([sys.executable, "-c", script, target, json.dumps(argv)],
                                     cwd=ROOT, text=True, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 3, run.stderr)
                value = json.loads(run.stdout)
                self.assertEqual(value["exit_code"], 3)
                self.assertEqual(value["findings"][0]["code"], "internal_error")
                self.assertNotIn("DEMO_PRIVATE", run.stdout + run.stderr)
                self.assertNotIn("Traceback", run.stderr)

    def test_ledger_semantic_stop_warning_and_invalid_shape(self):
        self.ledger.write_text(json.dumps(record(revision_start="2027")) + "\n")
        self.assertEqual(self.invoke("ledger", "validate", self.ledger, "--json")[0], 1)
        self.ledger.write_text(json.dumps(record(base="DEMO_BASE")) + "\n")
        code, value, _ = self.invoke("ledger", "validate", self.ledger, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(value["findings"][0]["level"], "continue")
        self.ledger.write_text('{}\n')
        self.assertEqual(self.invoke("ledger", "validate", self.ledger, "--json")[0], 1)

    def test_ledger_honors_stop_already_marked_on_v2_record(self):
        value = json.loads((ROOT / "datumseal/examples/DEMO_revision_record.json").read_text())
        value.update(exit_code=1, findings=[{"level": "stop", "code": "DEMO_STOP",
                                            "reason": "DEMO_ 記録を停止", "where": "citation"}])
        self.ledger.write_text(json.dumps(value) + "\n")
        code, result, _ = self.invoke("ledger", "validate", self.ledger, "--json")
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["records"], [])

    def test_json_option_is_accepted_before_command_and_ledger_action(self):
        self.assertEqual(self.invoke("--json", "read", self.table)[0], 0)
        self.assertEqual(self.invoke("ledger", "--json", "validate", self.ledger)[0], 0)

    def test_ledger_preserves_continue_finding_from_v2_record(self):
        value = json.loads((ROOT / "datumseal/examples/DEMO_revision_record.json").read_text())
        value["findings"] = [{"level": "continue", "code": "DEMO_NOTE",
                              "reason": "DEMO_ 注意", "where": "citation"}]
        self.ledger.write_text(json.dumps(value) + "\n")
        code, result, _ = self.invoke("ledger", "validate", self.ledger, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(result["findings"][0]["code"], "DEMO_NOTE")
        self.assertEqual(result["findings"][0]["level"], "continue")

    def test_verify_default_root_and_markdown_feature_remain_available(self):
        inside = self.study / "DEMO_record.json"
        self.invoke("freeze", self.study, "--output", inside, "--json")
        self.assertEqual(self.invoke("verify", inside, "--json")[0], 0)
        code, value, _ = self.invoke("markdown", inside, "--json")
        self.assertEqual(code, 0)
        self.assertIn("# 凍結記録", value["markdown"])

    def test_compare_alias_warns_on_stderr_without_corrupting_json(self):
        self.freeze()
        code, value, err = self.invoke("compare", self.manifest, self.study, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(value["command"], "verify")
        self.assertIn("非推奨", err)

    def test_project_has_one_console_script(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(project["project"]["scripts"], {"datumseal": "datumseal.cli:main"})

    def test_module_entry_and_extension_registration(self):
        run = subprocess.run([sys.executable, "-m", "datumseal", "read", str(self.table), "--json"],
                             cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["command"], "read")
        from datumseal.cli import COMMAND_REGISTRARS
        self.assertEqual(len(COMMAND_REGISTRARS), 4)

    def test_malformed_manifest_nesting_and_oversized_integer_are_input_errors(self):
        for raw in ("[" * 1500 + "0" + "]" * 1500, '{"schema_version":' + "9" * 5000 + "}"):
            self.manifest.write_text(raw)
            code, value, _ = self.invoke("verify", self.manifest, self.study, "--json")
            self.assertEqual(code, 2)
            self.assertEqual(value["type"], "command_error")

    def test_legacy_ledger_accepts_integral_json_number_sequence(self):
        self.ledger.write_text(json.dumps(record(release_seq=1.0)) + "\n")
        code, value, _ = self.invoke("ledger", "validate", self.ledger, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(value["records"][0]["release_seq"], 1)

    def test_ledger_unpaired_surrogate_is_input_error_at_process_boundary(self):
        modern = json.loads((ROOT / "datumseal/examples/DEMO_revision_record.json").read_text())
        for value in (record(note="DEMO_\ud800"), record(statistic="DEMO_\udfff"),
                      dict(modern, note="DEMO_\ud800"), dict(record(), **{"\ud800": "DEMO_"})):
            self.ledger.write_text(json.dumps(value, ensure_ascii=True) + "\n")
            run = subprocess.run([sys.executable, "-m", "datumseal", "ledger", "validate", str(self.ledger), "--json"],
                                 cwd=ROOT, text=True, capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 1, run.stderr)
            payload = json.loads(run.stdout)
            self.assertEqual(payload["exit_code"], 1)
            self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
