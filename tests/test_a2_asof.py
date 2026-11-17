"""A2 Q-01〜Q-07/Q-09: fabricated ledgers, API and shared CLI boundary."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from datumseal.contracts import validate_contract
from datumseal.envelope import envelope
from datumseal.version import TOOL_VERSION
from tests.test_ledger import ROOT, record


class _AsOfFixture:
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix=".a2-asof-test-", dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "DEMO_ledger.jsonl"
        self.write(record())

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def query(self, d="2026-07-01", **options):
        import datumseal.ledger
        self.assertTrue(callable(getattr(datumseal.ledger, "asof", None)), "asof API が未実装")
        value = datumseal.ledger.asof(self.path, options.pop("statistic", "DEMO_STATISTIC"),
                               options.pop("series", "DEMO_SERIES"), d, **options)
        validate_contract(value, value["type"])
        self.assertEqual(value["command"], "ledger asof")
        self.assertEqual(value["tool_version"], TOOL_VERSION)
        return value

    def assertSelected(self, value, vintage):
        self.assertEqual(value["exit_code"], 0)
        self.assertTrue(value["found"])
        self.assertEqual(value["selected"]["vintage_id"], vintage)

    def assertStopped(self, value, code):
        self.assertEqual(value["exit_code"], 1)
        self.assertFalse(value["found"])
        self.assertIsNone(value["selected"])
        self.assertIn(code, [item["code"] for item in value["findings"]])
        self.assertTrue(all(item["reason"] for item in value["findings"]))


class AsOfTests(_AsOfFixture, unittest.TestCase):
    def test_release_day_is_inclusive(self):
        self.assertSelected(self.query(), "DEMO_V1")

    def test_before_first_release_is_explicit_no_match(self):
        self.assertStopped(self.query("2026-06-30"), "no_match")

    def test_same_day_larger_sequence_wins_in_either_row_order(self):
        rows = [record(release_seq=1), record(vintage_id="DEMO_V2", release_seq=2)]
        for order in (rows, rows[::-1]):
            self.write(*order)
            self.assertSelected(self.query(), "DEMO_V2")

    def test_missing_sequences_on_same_day_stop_in_either_row_order(self):
        rows = [record(), record(vintage_id="DEMO_V2")]
        for order in (rows, rows[::-1]):
            self.write(*order)
            value = self.query()
            self.assertStopped(value, "ambiguous_release")
            self.assertIn("line:", value["findings"][-1]["where"])

    def test_equal_explicit_sequences_do_not_use_file_order(self):
        self.write(record(release_seq=2), record(vintage_id="DEMO_V2", release_seq=2))
        self.assertStopped(self.query(), "ambiguous_release")

    def test_missing_sequence_defaults_to_one_like_existing_demo(self):
        self.write(record(), record(vintage_id="DEMO_V2", release_seq=2))
        self.assertSelected(self.query(), "DEMO_V2")

    def test_preliminary_then_revision_at_its_release_day(self):
        self.write(record(release_kind="速報"),
                   record(vintage_id="DEMO_REVISED", release_date="2026-08-01"))
        self.assertSelected(self.query("2026-07-31"), "DEMO_V1")
        self.assertSelected(self.query("2026-08-01"), "DEMO_REVISED")
        self.assertSelected(self.query("2026-08-02"), "DEMO_REVISED")

    def test_error_correction_applies_from_release_day(self):
        self.write(record(), record(vintage_id="DEMO_FIXED", release_kind="誤りの訂正",
                                    release_date="2026-07-02"))
        self.assertSelected(self.query(), "DEMO_V1")
        self.assertSelected(self.query("2026-07-02"), "DEMO_FIXED")

    def test_withdrawal_is_excluded_and_previous_version_returned(self):
        self.write(record(), record(vintage_id="DEMO_WITHDRAWN", release_date="2026-07-02",
                                    release_kind="取り下げ", change_types=[]))
        self.assertSelected(self.query("2026-07-02"), "DEMO_V1")

    def test_only_withdrawals_is_explicit_no_match(self):
        self.write(record(release_kind="取り下げ", change_types=[]))
        self.assertStopped(self.query(), "no_match")

    def test_base_filter_can_retrieve_old_base_after_transition(self):
        self.write(record(base="2015年基準"), record(vintage_id="DEMO_NEW_BASE",
                   release_date="2026-08-01", base="2020年基準", release_kind="包括改定・基準改定"))
        self.assertSelected(self.query("2026-09-01", base="2015年基準"), "DEMO_V1")
        self.assertSelected(self.query("2026-09-01"), "DEMO_NEW_BASE")
        self.assertStopped(self.query("2026-09-01", base="DEMO_MISSING"), "no_match")

    def test_empty_base_matches_absent_or_empty_only(self):
        row = record()
        del row["base"]
        self.write(row, record(vintage_id="DEMO_WITH_BASE", release_date="2026-08-01"))
        self.assertSelected(self.query("2026-09-01", base=""), "DEMO_V1")
        row["base"] = ""
        self.write(row)
        self.assertSelected(self.query(base=""), "DEMO_V1")

    def test_statistic_and_series_are_both_filtered(self):
        self.write(record(), record(statistic="DEMO_OTHER", release_date="2026-07-02"),
                   record(series="DEMO_OTHER", release_date="2026-07-03"))
        self.assertSelected(self.query("2026-08-01"), "DEMO_V1")
        self.assertStopped(self.query(statistic="DEMO_ABSENT"), "no_match")
        self.assertStopped(self.query(series="DEMO_ABSENT"), "no_match")

    def test_recorded_calendar_date_is_used_without_timezone_conversion(self):
        self.write(record(note="DEMO_ 公表地 UTC+14:00"),
                   record(vintage_id="DEMO_NEXT", release_date="2026-07-02",
                          note="DEMO_ 公表地 UTC-12:00"))
        self.assertSelected(self.query(), "DEMO_V1")
        self.assertSelected(self.query("2026-07-02"), "DEMO_NEXT")

    def test_older_ambiguity_does_not_prevent_later_unambiguous_version(self):
        self.write(record(), record(vintage_id="DEMO_V2"),
                   record(vintage_id="DEMO_LATEST", release_date="2026-07-02"))
        self.assertSelected(self.query("2026-07-02"), "DEMO_LATEST")

    def test_same_version_with_separate_change_types_is_not_two_releases(self):
        self.write(record(), record(change_types=["価格だけ"]))
        value = self.query()
        self.assertSelected(value, "DEMO_V1")
        self.assertEqual(len(value["records"]), 2)

    def test_same_rank_different_bases_is_ambiguous_without_filter(self):
        self.write(record(), record(vintage_id="DEMO_V2", base="2015年基準"))
        self.assertStopped(self.query(), "ambiguous_release")
        self.assertSelected(self.query(base="2020年基準"), "DEMO_V1")

    def test_invalid_query_dates_are_input_errors(self):
        for d in ("2026-02-30", "2026-7-01", "2026-07-01T00:00:00Z", "2026-07-01\n", "0000-01-01", None):
            with self.subTest(d=d):
                value = self.query(d)
                self.assertEqual(value["exit_code"], 2)
                self.assertEqual(value["type"], "command_error")

    def test_blank_names_and_nonstring_base_are_input_errors(self):
        for options in ({"statistic": " "}, {"series": ""}, {"base": 1}, {"series": None}):
            with self.subTest(options=options):
                self.assertEqual(self.query(**options)["exit_code"], 2)

    def test_invalid_ledger_is_checked_before_selecting_and_has_no_partial_records(self):
        self.path.write_text(json.dumps(record()) + "\n{broken\n", encoding="utf-8")
        value = self.query()
        self.assertEqual(value["exit_code"], 2)
        self.assertNotIn("records", value)
        self.assertIn("line:2", value["findings"][0]["where"])

    def test_duplicate_ledger_records_are_input_errors(self):
        self.write(record(), record())
        self.assertEqual(self.query()["exit_code"], 2)

    def test_unreadable_and_empty_ledgers_are_input_errors(self):
        self.path.write_bytes(b"")
        self.assertEqual(self.query()["exit_code"], 2)
        self.path = self.path.parent / "DEMO_missing.jsonl"
        self.assertEqual(self.query()["exit_code"], 2)

    def test_warnings_are_preserved_without_stopping(self):
        self.write(record(base="DEMO_BASE"))
        value = self.query()
        self.assertSelected(value, "DEMO_V1")
        self.assertEqual(value["findings"][0]["level"], "continue")

    def test_both_record_schema_generations_are_supported_without_rewriting_input(self):
        modern = dict(record(vintage_id="DEMO_MODERN", release_date="2026-07-02"),
                      **envelope("revision_record", "ledger validate"))
        self.write(record(), modern)
        before = self.path.read_bytes()
        value = self.query("2026-07-02")
        self.assertSelected(value, "DEMO_MODERN")
        self.assertEqual([row["schema_version"] for row in value["records"]], [5, 5])
        self.assertEqual(self.path.read_bytes(), before)

    def test_existing_demo_examples_match_real_selection(self):
        for name in ("DEMO_asof_result.json", "DEMO_asof_no_match.json"):
            demo = json.loads((ROOT / "datumseal/examples" / name).read_text())
            self.write(*demo["records"])
            value = self.query(demo["query"]["date"])
            self.assertEqual(value["found"], demo["found"])
            self.assertEqual(value["conditions"], dict(demo["conditions"], exclude_release_kinds=["withdrawal"]))
            self.assertEqual(value["selected"] and value["selected"]["vintage_id"],
                             demo["selected"] and demo["selected"]["vintage_id"])


class AsOfCLITests(_AsOfFixture, unittest.TestCase):
    def invoke(self, *extra, json_output=True, prefix=()):
        from datumseal.cli import main
        argv = [*prefix, "ledger", "asof", str(self.path), "--statistic", "DEMO_STATISTIC",
                "--series", "DEMO_SERIES", "--date", "2026-07-01", *extra]
        if json_output:
            argv.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        if not json_output:
            return code, out.getvalue(), err.getvalue()
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        value = json.loads(out.getvalue())
        validate_contract(value, value["type"])
        self.assertEqual(code, value["exit_code"])
        self.assertEqual(value["command"], "ledger asof")
        return code, value, err.getvalue()

    def test_cli_success_no_match_and_ambiguous(self):
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--date", "2026-06-30")[0], 1)
        self.write(record(), record(vintage_id="DEMO_V2"))
        self.assertStopped(self.invoke()[1], "ambiguous_release")

    def test_cli_base_option_and_json_before_command(self):
        self.assertEqual(self.invoke("--base", "DEMO_ABSENT")[0], 1)
        self.assertEqual(self.invoke(prefix=("--json",))[0], 0)

    def test_cli_invalid_shape_is_one_query_and_unknown_option_are_two(self):
        self.assertEqual(self.invoke("--date", "2026-02-30")[0], 2)
        self.path.write_text("{}\n", encoding="utf-8")
        self.assertEqual(self.invoke()[0], 1)
        self.assertEqual(self.invoke("--DEMO-unknown")[0], 2)

    def test_cli_missing_arguments_keep_canonical_command_and_exit_two(self):
        from datumseal.cli import main
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["ledger", "asof", "--json"])
        self.assertEqual(code, 2)
        value = json.loads(out.getvalue())
        self.assertEqual(value["command"], "ledger asof")
        validate_contract(value, "command_error")

    def test_cli_internal_failure_is_sanitized_exit_three(self):
        with patch("datumseal.cli.asof", side_effect=RuntimeError("DEMO_PRIVATE"), create=True):
            code, value, err = self.invoke()
        self.assertEqual(code, 3)
        self.assertEqual(value["findings"][0]["code"], "internal_error")
        self.assertNotIn("DEMO_PRIVATE", json.dumps(value) + err)

    def test_cli_human_output_explicitly_reports_selection_no_match_and_ambiguity(self):
        code, out, _ = self.invoke(json_output=False)
        self.assertEqual(code, 0)
        self.assertIn("DEMO_V1", out)
        code, out, _ = self.invoke("--date", "2026-06-30", json_output=False)
        self.assertEqual(code, 1)
        self.assertIn("該当なし", out)
        self.write(record(), record(vintage_id="DEMO_V2"))
        code, out, _ = self.invoke(json_output=False)
        self.assertEqual(code, 1)
        self.assertIn("決められない", out)

    def test_module_process_returns_zero_one_two(self):
        argv = [sys.executable, "-B", "-m", "datumseal", "ledger", "asof", str(self.path),
                "--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES", "--json"]
        for d, expected in (("2026-07-01", 0), ("2026-06-30", 1), ("DEMO_BAD_DATE", 2)):
            run = subprocess.run([*argv, "--date", d], cwd=ROOT, capture_output=True,
                                 text=True, timeout=10)
            self.assertEqual(run.returncode, expected, run.stderr)
            value = json.loads(run.stdout)
            validate_contract(value, value["type"])
            self.assertEqual(value["command"], "ledger asof")


if __name__ == "__main__":
    unittest.main()
