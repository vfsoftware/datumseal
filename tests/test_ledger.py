"""R-01〜R-06 の架空台帳による受入試験。"""

import importlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def record(**changes):
    value = {
        "schema_version": "1.0",
        "tool_version": "0.1.0",
        "statistic": "DEMO_STATISTIC",
        "series": "DEMO_SERIES",
        "vintage_id": "DEMO_V1",
        "base": "2020年基準",
        "release_date": "2026-07-01",
        "release_kind": "年次改定",
        "revision_start": "1994Q1",
        "change_types": ["数値の更新"],
        "citation": {
            "title": "DEMO 改定のお知らせ",
            "url": "https://example.invalid/demo",
            "locator": "第1節",
            "quote": "DEMO 系列を更新した。",
            "retrieved": "2026-07-02",
        },
    }
    value.update(changes)
    return value


class LedgerAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("datumseal.ledger"), "パッケージが未実装")
        self.api = importlib.import_module("datumseal.ledger")

    def validate(self, *records, raw=None):
        with tempfile.TemporaryDirectory(prefix=".ledger-test-", dir=ROOT) as directory:
            path = Path(directory) / "demo.jsonl"
            if raw is None:
                raw = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records)
            path.write_text(raw, encoding="utf-8")
            return self.api.validate_ledger(path)

    def assertStopped(self, result, field=None, code=None, line=1):
        self.assertFalse(result.ok)
        self.assertEqual(result.records, ())
        self.assertTrue(result.errors)
        error = result.errors[0]
        self.assertEqual(error.line, line)
        self.assertTrue(error.reason)
        if field:
            self.assertEqual(error.field, field)
        if code:
            self.assertEqual(error.code, code)

    def test_valid_ledger_defaults_and_optional_fields(self):
        first = record()
        first.pop("base")
        second = record(vintage_id="DEMO_V2", release_seq=2, base="", note="DEMO 注記")
        result = self.validate(first, second)
        self.assertTrue(result.ok)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.warnings, ())
        self.assertEqual(len(result.records), 2)
        self.assertEqual(result.records[0]["release_seq"], 1)
        self.assertEqual(result.records[1]["release_seq"], 2)

    def test_schema_is_json_schema_with_versions_and_condition(self):
        schema = self.api.record_schema()
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertTrue({"schema_version", "tool_version", "citation"} <= set(schema["required"]))
        self.assertEqual(schema["properties"]["release_seq"]["default"], 1)
        self.assertEqual(schema["properties"]["change_types"]["items"]["enum"], [
            "区分の付け替え", "測り方の変更", "元データの変更", "範囲の変更", "価格だけ", "数値の更新",
        ])
        self.assertIn("allOf", schema)
        schema["properties"].clear()
        self.assertIn("citation", self.api.record_schema()["properties"])

    def test_citation_is_required(self):
        value = record()
        del value["citation"]
        self.assertStopped(self.validate(value), field="citation")

    def test_citation_fields_are_required_and_nonblank(self):
        for field in ("title", "url", "locator", "quote", "retrieved"):
            for invalid in (None, "", " \t"):
                with self.subTest(field=field, invalid=invalid):
                    value = record()
                    if invalid is None:
                        del value["citation"][field]
                    else:
                        value["citation"][field] = invalid
                    self.assertStopped(self.validate(value), field=f"citation.{field}")

    def test_all_release_kinds_are_accepted(self):
        for kind in ("速報", "年次改定", "包括改定・基準改定", "誤りの訂正", "取り下げ"):
            with self.subTest(kind=kind):
                self.assertTrue(self.validate(record(release_kind=kind)).ok)

    def test_unknown_release_kind_stops(self):
        self.assertStopped(self.validate(record(release_kind="DEMO_UNKNOWN")), field="release_kind")

    def test_unknown_change_type_stops(self):
        self.assertStopped(self.validate(record(change_types=["DEMO_UNKNOWN"])), field="change_types[0]")

    def test_empty_changes_stop_except_withdrawal(self):
        self.assertStopped(self.validate(record(change_types=[])), field="change_types")
        self.assertTrue(self.validate(record(release_kind="取り下げ", change_types=[])).ok)

    def test_group_for_all_six_values(self):
        for value, expected in (
            ("区分の付け替え", "classification"), ("価格だけ", "price"),
            ("測り方の変更", "within_classification"), ("元データの変更", "within_classification"),
            ("範囲の変更", "within_classification"), ("数値の更新", "within_classification"),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.api.group_for_change_type(value), expected)
                self.assertTrue(self.validate(record(change_types=[value])).ok)

    def test_unknown_group_value_is_not_silently_classified(self):
        with self.assertRaises(ValueError):
            self.api.group_for_change_type("DEMO_UNKNOWN")

    def test_release_dates_require_exact_and_real_calendar_dates(self):
        for date in ("2026/07/01", "2026-7-01", "2026-02-30", "2025-02-29", "0000-01-01", "2026-07-01T00:00:00"):
            with self.subTest(date=date):
                self.assertStopped(self.validate(record(release_date=date)), field="release_date")
        self.assertTrue(self.validate(record(release_date="2024-02-29")).ok)

    def test_retrieval_date_is_checked(self):
        value = record()
        value["citation"]["retrieved"] = "2026-02-30"
        self.assertStopped(self.validate(value), field="citation.retrieved")

    def test_revision_start_format_and_future(self):
        for start in ("2027", "2026Q4", "1994Q0", "1994Q5", "94", "0000", "1994-01", 1994):
            with self.subTest(start=start):
                self.assertStopped(self.validate(record(revision_start=start)), field="revision_start")

    def test_revision_start_year_and_quarter_boundaries(self):
        for start, date in (("2026", "2026-01-01"), ("2026Q3", "2026-07-01"), ("2026Q3", "2026-08-01")):
            with self.subTest(start=start, date=date):
                self.assertTrue(self.validate(record(revision_start=start, release_date=date)).ok)
        self.assertStopped(self.validate(record(revision_start="2026Q3", release_date="2026-06-30")), field="revision_start")

    def test_duplicate_stops_and_reports_second_line(self):
        self.assertStopped(self.validate(record(), record()), code="duplicate_record", line=2)

    def test_change_order_does_not_hide_duplicate(self):
        self.assertStopped(self.validate(
            record(change_types=["価格だけ", "数値の更新"]),
            record(change_types=["数値の更新", "価格だけ"]),
        ), code="duplicate_record", line=2)

    def test_separate_change_sets_series_and_vintages_are_not_duplicates(self):
        self.assertTrue(self.validate(record(), record(change_types=["価格だけ"]),
                                      record(series="DEMO_OTHER"), record(vintage_id="DEMO_V2")).ok)

    def test_repeated_change_type_stops(self):
        self.assertStopped(self.validate(record(change_types=["価格だけ", "価格だけ"])), field="change_types")

    def test_base_regression_warns_without_stopping_even_if_lines_unsorted(self):
        old = record(vintage_id="DEMO_OLD", release_date="2025-01-01", base="2020年基準")
        new = record(vintage_id="DEMO_NEW", release_date="2026-01-01", base="2015年基準")
        for values, warning_line, related_line in (((old, new), 2, 1), ((new, old), 1, 2)):
            with self.subTest(order=warning_line):
                result = self.validate(*values)
                self.assertTrue(result.ok)
                self.assertEqual(len(result.records), 2)
                self.assertEqual(len(result.warnings), 1)
                warning = result.warnings[0]
                self.assertEqual((warning.code, warning.line, warning.related_line),
                                 ("base_regression", warning_line, related_line))
                self.assertTrue(warning.reason)

    def test_base_forward_same_date_other_statistic_and_missing_do_not_warn(self):
        for second in (
            record(vintage_id="DEMO_V2", release_date="2027-01-01", base="2025年基準"),
            record(vintage_id="DEMO_V2", base="2015年基準"),
            record(statistic="DEMO_OTHER", release_date="2027-01-01", base="2015年基準"),
            record(vintage_id="DEMO_V2", release_date="2027-01-01", base=""),
        ):
            with self.subTest(second=second):
                result = self.validate(record(), second)
                self.assertTrue(result.ok)
                self.assertEqual(result.warnings, ())

    def test_base_compares_highest_earlier_base_after_missing_and_regressions(self):
        values = [record(vintage_id="DEMO_V1", release_date="2023-01-01", base="2020"),
                  record(vintage_id="DEMO_V2", release_date="2024-01-01", base=""),
                  record(vintage_id="DEMO_V3", release_date="2025-01-01", base="2010"),
                  record(vintage_id="DEMO_V4", release_date="2026-01-01", base="2015")]
        result = self.validate(*values)
        self.assertTrue(result.ok)
        self.assertEqual([w.line for w in result.warnings], [3, 4])

    def test_unorderable_base_warns_without_guessing(self):
        result = self.validate(record(base="DEMO_REFERENCE"))
        self.assertTrue(result.ok)
        self.assertEqual(result.warnings[0].code, "base_unorderable")

    def test_versions_and_required_identity_are_checked(self):
        for field in ("tool_version", "statistic", "series", "vintage_id"):
            value = record()
            del value[field]
            with self.subTest(field=field):
                self.assertStopped(self.validate(value), field=field)
        self.assertStopped(self.validate(record(schema_version="999")), field="schema_version")
        self.assertStopped(self.validate(record(tool_version="")), field="tool_version")
        self.assertTrue(self.validate(record(tool_version="0.0.1")).ok)
        value = record()
        del value["schema_version"]
        self.assertTrue(self.validate(value).ok)

    def test_wrong_types_and_unknown_properties_stop(self):
        for field, value in (("release_seq", True), ("release_seq", 1.5), ("change_types", "価格だけ"),
                             ("citation", []), ("base", None), ("note", 2), ("statistic", " \t")):
            with self.subTest(field=field, value=value):
                self.assertStopped(self.validate(record(**{field: value})), field=field)
        self.assertStopped(self.validate(record(group="区分")), field="group")

    def test_json_lines_invalid_inputs_stop_with_line_and_reason(self):
        for raw, line in (("", 1), ("\n", 1), ("{}\n{", 1), ("[]\n", 1), ("null\n", 1),
                          (json.dumps(record()) + "\n{", 2),
                          ('{"statistic":"DEMO_A","statistic":"DEMO_B"}\n', 1),
                          ('{"value":NaN}\n', 1)):
            with self.subTest(raw=raw):
                self.assertStopped(self.validate(raw=raw), line=line)

    def test_error_returns_no_partial_records_and_stops_before_later_lines(self):
        value = record()
        del value["citation"]
        raw = json.dumps(record()) + "\n" + json.dumps(value) + "\n{"
        self.assertStopped(self.validate(raw=raw), field="citation", line=2)
        self.assertEqual(len(self.validate(raw=raw).errors), 1)

    def test_missing_file_and_invalid_utf8_are_reported(self):
        with tempfile.TemporaryDirectory(prefix=".ledger-test-", dir=ROOT) as directory:
            path = Path(directory) / "demo.jsonl"
            self.assertStopped(self.api.validate_ledger(path), code="file_error")
            path.write_bytes(b"\xff")
            self.assertStopped(self.api.validate_ledger(path), code="encoding_error")

    def test_invalid_utf8_reports_its_own_line(self):
        with tempfile.TemporaryDirectory(prefix=".ledger-test-", dir=ROOT) as directory:
            path = Path(directory) / "demo.jsonl"
            path.write_bytes(json.dumps(record()).encode("utf-8") + b"\n\xff\n")
            self.assertStopped(self.api.validate_ledger(path), code="encoding_error", line=2)

    def test_later_invalid_utf8_does_not_preempt_first_record_error(self):
        with tempfile.TemporaryDirectory(prefix=".ledger-test-", dir=ROOT) as directory:
            path = Path(directory) / "demo.jsonl"
            path.write_bytes(b"{}\n\xff\n")
            self.assertStopped(self.api.validate_ledger(path), field="statistic", code="invalid_record")


class SourcePolicyTests(unittest.TestCase):
    def test_grep_code_and_tests_contain_no_personal_paths(self):
        files = (sorted(ROOT.glob("datumseal/ledger/**/*.py")) + sorted(ROOT.glob("datumseal/ledger/**/*.json"))
                 + sorted(ROOT.glob("tests/**/*.py")) + [ROOT / "pyproject.toml"])
        if (ROOT / "setup.py").exists():
            files.append(ROOT / "setup.py")
        patterns = ["/" + "Users/", "".join(map(chr, (0x30DE, 0x30A4, 0x30C9, 0x30E9, 0x30A4, 0x30D6)))]
        result = subprocess.run(["grep", "-nH", "-F", "-e", patterns[0], "-e", patterns[1],
                                 *map(str, files)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
