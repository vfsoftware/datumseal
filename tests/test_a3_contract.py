"""Second-pass contracts, using only invented in-memory tables."""
import unittest

from datumseal.tables import AuditError
from tests.helpers import audit_rows


class A3BoundaryTests(unittest.TestCase):
    def test_a_and_b_survive_both_modes(self):
        for mode in ("strict", "report"):
            for value in ("日本語の値", "12万人", "…", "-", "x", "***", "△"):
                with self.subTest(mode=mode, value=value):
                    report = audit_rows([["年", "値"], ["2023", value]], mode=mode)
                    self.assertEqual(report.accepted[0].cells, ("2023", value))

    def test_c_and_d_tail_values_stop_both_modes(self):
        for mode in ("strict", "report"):
            for tail in (["", "42"], ["2024", "9"], ["H30", "9"], ["令和元年度", "9"], ["42", "9"]):
                for explicit_end in (False, True):
                    with self.subTest(mode=mode, tail=tail, explicit_end=explicit_end):
                        rows = [["年", "値"], ["2023", "5"]]
                        if not explicit_end:
                            rows.append(["※注"])
                        rows.append(tail)
                        with self.assertRaises(AuditError) as caught:
                            audit_rows(rows, mode=mode, end_row=2 if explicit_end else None)
                        report = caught.exception.report
                        self.assertTrue(report.blocked)
                        self.assertEqual(report.accepted, ())
                        self.assertEqual(sorted(r.number for r in report.excluded), list(range(1, len(rows) + 1)))
                        self.assertTrue(report.excluded[-1].problem)

    def test_source_note_shape_closes_table(self):
        report = audit_rows([["年", "値"], ["2023", "5"], ["出所：合成"]])
        self.assertEqual(report.excluded[-1].reason, "note")

    def test_report_still_continues_for_unknown_rows_inside_table(self):
        report = audit_rows([["年", "値"], ["2023", "5"], ["不明", "7"]], mode="report")
        self.assertFalse(report.blocked)
        self.assertEqual(report.accepted[0].number, 2)
        self.assertEqual(report.excluded[-1].reason, "unrecognized_row")


class A3ConservationTests(unittest.TestCase):
    def test_all_five_kinds_and_four_term_total(self):
        rows = [["合成表"], ["年", "値"], ["2023", "5"], [], ["不明", "7"], ["※注"]]
        report = audit_rows(rows, mode="report", header_row=2)
        self.assertEqual(report.rows_read, 6)
        self.assertEqual(report.row_counts, {"value": 1, "header": 2, "note": 1, "blank": 1, "rejected": 1})
        self.assertEqual([r.kind for r in report.accepted + report.excluded], ["value", "header", "header", "blank", "rejected", "note"])
        report.validate_conservation()

    def test_lost_duplicate_or_altered_row_fails_even_if_total_matches(self):
        from dataclasses import replace
        report = audit_rows([["年", "値"], ["2022", "1"], ["2023", "2"]])
        corruptions = (
            replace(report, accepted=report.accepted[:-1]),
            replace(report, accepted=(report.accepted[0], report.accepted[0])),
            replace(report, accepted=(report.accepted[0], replace(report.accepted[1], cells=("2023", "999")))),
        )
        for corrupted in corruptions:
            with self.subTest(corrupted=corrupted):
                with self.assertRaisesRegex(ValueError, "保存"):
                    corrupted.validate_conservation()

    def test_strict_blocked_rows_still_conserve_every_input(self):
        with self.assertRaises(AuditError) as caught:
            audit_rows([["年", "値"], ["2023", "5"], ["不明", "7"], []])
        report = caught.exception.report
        self.assertEqual(report.row_counts, {"value": 0, "header": 1, "note": 0, "blank": 1, "rejected": 2})
        self.assertEqual(report.rows_read, 4)
        report.validate_conservation()

    def test_each_missing_symbol_is_explicit_and_original_is_preserved(self):
        for mode in ("strict", "report"):
            for marker in ("…", "-", "x", "***", "△"):
                with self.subTest(mode=mode, marker=marker):
                    report = audit_rows([["年", "値"], ["2023", marker]], mode=mode)
                    cell = report.accepted[0].values[1]
                    self.assertEqual((cell.kind, cell.value, cell.marker, cell.raw), ("missing", None, marker, marker))
                    self.assertEqual(report.accepted[0].cells, ("2023", marker))
                    self.assertFalse(report.has_problems)

    def test_symbol_substrings_and_empty_text_are_not_coerced(self):
        for text in ("x社", "***注", "", " … "):
            with self.subTest(text=text):
                row = audit_rows([["年", "値"], ["2023", text]]).accepted[0]
                self.assertEqual((row.values[1].kind, row.values[1].value, row.values[1].marker), ("text", text, None))
        for text, value in (("△12", -12), ("-12", -12), ("0", 0)):
            with self.subTest(text=text):
                row = audit_rows([["年", "値"], ["2023", text]]).accepted[0]
                self.assertEqual((row.values[1].kind, row.values[1].value, row.values[1].raw), ("number", value, text))


class A3ExponentBoundaryTests(unittest.TestCase):
    def test_exponent_numbers_below_end_stop_both_modes(self):
        for mode in ("strict", "report"):
            for number in ("1.25E+04", "-2e-3", ".5E2", "１．２５Ｅ＋０４"):
                for note in (True, False):
                    rows = [["年", "値"], ["2023", "5"]]
                    if note:
                        rows.append(["※注"])
                    rows.append([number, "9"])
                    with self.subTest(mode=mode, number=number, note=note):
                        with self.assertRaises(AuditError) as caught:
                            audit_rows(rows, mode=mode, end_row=None if note else 2)
                        self.assertEqual(caught.exception.report.accepted, ())
                        self.assertEqual(caught.exception.report.excluded[-1].reason, "numeric_after_end")
