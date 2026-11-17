import json
from pathlib import Path
import subprocess
import sys
import unittest

from tests.helpers import ROOT, fixture_directory, make_xlsx


class A3CliTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()
        self.path = self.root / "synthetic.csv"

    def run_cli(self, *args):
        run = subprocess.run([sys.executable, "-m", "datumseal", "read", *map(str, args)], cwd=ROOT, text=True, capture_output=True, timeout=10)
        if run.stdout.startswith("{"):
            from datumseal.tables.schema import validate
            payload = json.loads(run.stdout)
            validate(payload)
            if payload["rows_read"] is not None:
                self.assertEqual(sum(payload["row_counts"].values()), payload["rows_read"])
                self.assertEqual(len(payload["accepted"]) + len(payload["rejected_rows"]), payload["rows_read"])
        return run

    def test_cli_default_strict_blocks_and_never_outputs_partial_values(self):
        self.path.write_text("年,値\n2023,12万人\n※注\n,42\nH30,9\n", encoding="utf-8")
        run = self.run_cli(self.path)
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertTrue(report["blocked"])
        self.assertEqual(report["accepted"], [])
        self.assertEqual([r["reason"] for r in report["rejected_rows"]], ["header", "strict_blocked", "note", "missing_year", "year_after_end"])
        self.assertEqual(report["rows_read"], 5)
        self.assertNotIn("Traceback", run.stderr)

    def test_cli_report_returns_values_and_reasoned_exclusions(self):
        # Retain the first-pass table; the second-pass tail contract now stops it.
        self.path.write_text("年,値\n2023,日本語の値\n※注\n,42\nH30,9\n", encoding="utf-8")
        stopped = self.run_cli(self.path, "--mode", "report", "--json")
        self.assertEqual(stopped.returncode, 1, stopped.stderr)
        stopped_report = json.loads(stopped.stdout)
        self.assertEqual(stopped_report["accepted"], [])
        self.assertEqual(stopped_report["rows_read"], 5)
        self.assertEqual([r["reason"] for r in stopped_report["rejected_rows"]], ["header", "blocked_value", "note", "missing_year", "year_after_end"])
        self.path.write_text("年,値\n2023,日本語の値\n不明,42\nH30,9\n", encoding="utf-8")
        run = self.run_cli(self.path, "--mode", "report")
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["accepted"][0]["cells"], ["2023", "日本語の値"])
        self.assertTrue(report["has_problems"])
        self.assertEqual(report["status"], "review_required")
        self.assertEqual(report["source"], "synthetic.csv")
        self.assertEqual(report["schema_version"], 3)
        self.assertEqual(len(report["accepted"]) + len(report["rejected_rows"]), report["rows_read"])
        self.assertTrue(all(row["message"] for row in report["rejected_rows"]))

    def test_cli_valid_last_unit_is_ok(self):
        self.path.write_text("年,値\n2023,12万人\n", encoding="utf-8")
        run = self.run_cli(self.path, "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["status"], "ok")
        self.assertEqual(json.loads(run.stdout)["accepted"][0]["cells"], ["2023", "12万人"])

    def test_cli_unreadable_file_is_machine_readable_in_both_modes(self):
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                run = self.run_cli(self.path, "--mode", mode)
                self.assertEqual(run.returncode, 2, run.stderr)
                report = json.loads(run.stdout)
                self.assertEqual(report["status"], "input_error")
                self.assertEqual(report["accepted"], [])
                self.assertTrue(report["blocked"])
                self.assertNotIn(str(self.root), run.stdout + run.stderr)

    def test_cli_explicit_header_end_and_encoding_reach_reader(self):
        self.path.write_text("合成表;\n年;値\n2023;x\nR5;9\n", encoding="cp932")
        run = self.run_cli(self.path, "--mode", "report", "--header-row", 2, "--end-row", 3, "--encoding", "cp932", "--delimiter", ";")
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["accepted"], [])
        self.assertEqual(report["rejected_rows"][2]["cells"], ["2023", "x"])
        self.assertEqual(report["rows_read"], 4)
        self.assertEqual(report["rejected_rows"][-1]["reason"], "year_after_end")

    def test_cli_xlsx_sheet_selection_and_symbols(self):
        path = make_xlsx(self.root / "synthetic.xlsx", [["年", "値"], ["2023", "…"]], second_sheet=True)
        run = self.run_cli(path, "--sheet", "合成表")
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["sheet"], "合成表")
        self.assertEqual(report["accepted"][0]["cells"], ["2023", "…"])

    def test_cli_argument_errors_show_usage_and_exit_two(self):
        run = self.run_cli(self.path, "--mode", "silent")
        self.assertEqual(run.returncode, 2)
        self.assertIn("usage:", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_cli_semantic_option_error_is_json(self):
        self.path.write_text("年,値\n2023,1\n", encoding="utf-8")
        run = self.run_cli(self.path, "--header-row", 0)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stdout)["status"], "input_error")

    def test_cli_help_does_not_open_input_or_start_anything(self):
        run = self.run_cli("--help")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--mode", run.stdout)
