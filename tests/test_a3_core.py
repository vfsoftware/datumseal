"""Synthetic regressions: dropping a row must change these observable results."""
import unittest

from datumseal.tables import AuditError
from tests.helpers import audit_rows


class A3CoreTests(unittest.TestCase):
    def test_a_japanese_value_is_not_a_footnote(self):
        report = audit_rows([["年", "値"], ["2023", "東京都の値"]])
        self.assertEqual([r.cells for r in report.accepted], [("2023", "東京都の値")])
        self.assertEqual([r.reason for r in report.excluded], ["header"])

    def test_b_last_symbol_or_unit_value_survives_in_both_modes(self):
        for mode in ("strict", "report"):
            for value in ("…", "-", "x", "×", "12万人", "１，２３４", "3.5%", ""):
                with self.subTest(mode=mode, value=value):
                    report = audit_rows([["年", "値"], ["2022", "1"], ["2023", value]], mode=mode)
                    self.assertEqual([r.cells for r in report.accepted], [("2022", "1"), ("2023", value)])

    def test_footnote_shapes_are_reported_with_positions(self):
        for note in ("1) 合成の注", "（注）合成の注", "※合成の注", "資料：合成", "１） 合成の注"):
            with self.subTest(note=note):
                report = audit_rows([["年", "値"], ["2023", "5"], [note]])
                self.assertEqual(report.excluded[-1].reason, "note")
                self.assertEqual(report.excluded[-1].number, 3)
                self.assertEqual(report.excluded[-1].cells, (note,))

    def test_note_shape_in_value_column_does_not_discard_year_row(self):
        report = audit_rows([["年", "値"], ["2023", "※参考値"]])
        self.assertEqual(len(report.accepted), 1)

    def test_c_unlabelled_numeric_row_is_not_silently_trimmed(self):
        for middle in ([], [["（注）合成の注"]], [[]]):
            with self.subTest(middle=middle):
                rows = [["年", "値"], ["2023", "5"]] + middle + [["", "1,234"]]
                with self.assertRaises(AuditError) as caught:
                    audit_rows(rows)
                report = caught.exception.report
                self.assertTrue(report.blocked)
                self.assertEqual(report.accepted, ())
                self.assertEqual(report.excluded[-1].reason, "missing_year")
                self.assertEqual(report.excluded[-1].number, len(rows))

    def test_c_non_note_text_below_last_year_is_also_reviewed(self):
        report = audit_rows([["年", "値"], ["2023", "5"], ["未分類", "日本語"]], mode="report")
        self.assertEqual(report.excluded[-1].reason, "unrecognized_row")
        self.assertTrue(report.excluded[-1].problem)

    def test_d_year_below_note_or_explicit_end_stops(self):
        for year in ("2024", "H30", "R5", "平成30年", "令和元年度", "２０２４"):
            for note in (True, False):
                with self.subTest(year=year, note=note):
                    rows = [["年", "値"], ["2023", "5"]]
                    if note:
                        rows.append(["※注"])
                    rows.append([year, "9"])
                    with self.assertRaises(AuditError) as caught:
                        audit_rows(rows, end_row=None if note else 2)
                    self.assertEqual(caught.exception.report.accepted, ())
                    self.assertEqual(caught.exception.report.excluded[-1].reason, "year_after_end")

    def test_report_mode_accounts_for_every_row_and_stops_on_tail_values(self):
        rows = [["年", "値"], ["2022", "1"], [], ["小計", "2"], ["2023", "…"], ["※注"], ["H30", "3"], ["", "4"]]
        with self.assertRaises(AuditError) as caught:
            audit_rows(rows, mode="report")
        report = caught.exception.report
        self.assertEqual(report.accepted, ())
        self.assertEqual([r.reason for r in report.excluded], ["header", "blocked_value", "blank", "blocked_value", "blocked_value", "note", "year_after_end", "missing_year"])
        self.assertEqual(report.excluded[3].kind, "subtotal")
        self.assertEqual(sorted(r.number for r in (*report.accepted, *report.excluded)), list(range(1, 9)))
        self.assertTrue(all(r.message for r in report.excluded))
        self.assertTrue(report.blocked)
        self.assertTrue(report.has_problems)

    def test_width_mismatch_is_retained_with_original_cells(self):
        for cells in (["2023"], ["2023", "1", "2"]):
            with self.subTest(cells=cells):
                report = audit_rows([["年", "値"], cells], mode="report")
                self.assertEqual(report.accepted, ())
                self.assertEqual(report.excluded[-1].reason, "column_count")
                self.assertEqual(report.excluded[-1].cells, tuple(cells))

    def test_strict_report_has_no_partial_values_and_accounts_for_all_rows(self):
        with self.assertRaises(AuditError) as caught:
            audit_rows([["年", "値"], ["2023", "1"], ["", "2"], ["2024", "3"]])
        report = caught.exception.report
        self.assertEqual(report.accepted, ())
        self.assertEqual([r.number for r in report.excluded], [1, 2, 3, 4])
        self.assertEqual([r.reason for r in report.excluded], ["header", "strict_blocked", "missing_year", "strict_blocked"])

    def test_multiple_header_rows_are_explicitly_accounted(self):
        report = audit_rows([["合成表"], ["年", "値"], ["H30", "0"]], header_row=2)
        self.assertEqual([r.reason for r in report.excluded], ["preamble", "header"])
        self.assertEqual(report.accepted[0].cells, ("H30", "0"))

    def test_invalid_options_or_missing_header_do_not_return_success(self):
        for options in ({"mode": "silent"}, {"header_row": 0}, {"end_row": 1}, {"header_row": 3}):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    audit_rows([["年", "値"], ["2023", "1"]], **options)

    def test_no_year_rows_is_an_error_even_in_report_mode(self):
        with self.assertRaises(ValueError):
            audit_rows([["年", "値"], ["※注"]], mode="report")
