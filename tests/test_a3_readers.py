import unittest
from unittest.mock import patch

from datumseal.tables import AuditError
from datumseal.tables.readers import InputError
from tests.helpers import fixture_directory, make_xlsx, sheet_xml, read_table


class A3ReaderTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()

    def csv(self, text, *, encoding="utf-8-sig"):
        path = self.root / "synthetic.csv"
        path.write_text(text, encoding=encoding)
        return path

    def test_csv_preserves_bom_quoted_separators_fullwidth_and_japanese(self):
        report = read_table(self.csv('年,値\n2022,"1,234"\n２０２３,日本語１２万人\n'))
        self.assertEqual([r.cells for r in report.accepted], [("2022", "1,234"), ("２０２３", "日本語１２万人")])

    def test_csv_multiline_values_keep_physical_line_numbers(self):
        report = read_table(self.csv('年,値\n2023,"合成\nの値"\n,42\n'), mode="report")
        self.assertEqual(report.accepted[0].cells[1], "合成\nの値")
        self.assertEqual((report.accepted[0].number, report.accepted[0].line_end), (2, 3))
        self.assertEqual(report.excluded[-1].number, 4)

    def test_csv_explicit_cp932_and_delimiter(self):
        report = read_table(self.csv("年;値\nH30;…\n", encoding="cp932"), encoding="cp932", delimiter=";")
        self.assertEqual(report.accepted[0].cells, ("H30", "…"))

    def test_csv_bad_quotes_or_encoding_stops_both_modes(self):
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                with self.assertRaises(InputError):
                    read_table(self.csv('年,値\n2023,"未終了\n'), mode=mode)
                path = self.root / "invalid.csv"
                path.write_bytes(b"\xff\xfe\xff")
                with self.assertRaises(InputError):
                    read_table(path, mode=mode)

    def test_csv_shape_and_tail_failures_are_not_trimmed(self):
        with self.assertRaises(AuditError) as caught:
            read_table(self.csv("年,値\n2023,x\n※注\nR5,4\n,42\n2024,1,2\n"), mode="report")
        report = caught.exception.report
        self.assertEqual(report.accepted, ())
        self.assertEqual([r.reason for r in report.excluded], ["header", "blocked_value", "note", "year_after_end", "missing_year", "year_after_end"])

    def test_xlsx_all_four_regressions_use_real_zip_xml_input(self):
        for value in ("日本語の値", "…", "-", "x", "12万人"):
            path = make_xlsx(self.root / "synthetic.xlsx", [["年", "値"], ["2023", value], ["（注）合成注"], ["", "42"], ["H30", "9"]])
            with self.subTest(value=value):
                with self.assertRaises(AuditError) as caught:
                    read_table(path, mode="report")
                report = caught.exception.report
                self.assertEqual(report.accepted, ())
                self.assertEqual(report.excluded[1].cells, ("2023", value))
                self.assertEqual([r.reason for r in report.excluded], ["header", "blocked_value", "note", "missing_year", "year_after_end"])
                with self.assertRaises(AuditError):
                    read_table(path)

    def test_xlsx_shared_strings_numeric_cells_and_rich_text(self):
        xml = '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row><row r="2"><c r="A2"><v>2023</v></c><c r="B2" t="s"><v>2</v></c></row></sheetData></worksheet>'
        shared = '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>年</t></si><si><t>値</t></si><si><r><t>12</t></r><r><t>万人</t></r></si></sst>'
        report = read_table(make_xlsx(self.root / "shared.xlsx", xml=xml, shared_strings=shared))
        self.assertEqual(report.accepted[0].cells, ("2023", "12万人"))

    def test_xlsx_sparse_missing_first_cell_is_detected(self):
        xml = sheet_xml([["年", "値"], ["2023", "…"]]).replace('</sheetData>', '<row r="5"><c r="B5"><v>123</v></c></row></sheetData>')
        report = read_table(make_xlsx(self.root / "sparse.xlsx", xml=xml), mode="report")
        self.assertEqual(report.excluded[-1].number, 5)
        self.assertEqual(report.excluded[-1].cells, ("", "123"))
        self.assertEqual(report.excluded[-1].reason, "missing_year")
        self.assertEqual([r.reason for r in report.excluded], ["header", "blank", "blank", "missing_year"])

    def test_xlsx_omitted_trailing_cell_is_kept_as_empty_value(self):
        xml = sheet_xml([["年", "値"], ["2023"]])
        report = read_table(make_xlsx(self.root / "empty-value.xlsx", xml=xml))
        self.assertEqual(report.accepted[0].cells, ("2023", ""))

    def test_xlsx_formula_and_error_cells_are_never_silent_cached_values(self):
        for cell, reason in (('<c r="B2"><f>1+1</f><v>2</v></c>', "formula"), ('<c r="B2" t="e"><v>#N/A</v></c>', "excel_error")):
            xml = sheet_xml([["年", "値"], ["2023"]]).replace('</row></sheetData>', cell + '</row></sheetData>')
            with self.subTest(reason=reason):
                report = read_table(make_xlsx(self.root / "unsupported.xlsx", xml=xml), mode="report")
                self.assertEqual(report.accepted, ())
                self.assertEqual(report.excluded[-1].reason, reason)
                self.assertTrue(report.excluded[-1].problem)
                self.assertIn("=1+1" if reason == "formula" else "#N/A", report.excluded[-1].cells)

    def test_xlsx_merged_rows_are_explicitly_excluded(self):
        xml = sheet_xml([["年", "値"], ["2023", "1"], ["2024", "2"]], extra='<mergeCells count="1"><mergeCell ref="A2:A3"/></mergeCells>')
        with self.assertRaises(AuditError) as caught:
            read_table(make_xlsx(self.root / "merged.xlsx", xml=xml), mode="report")
        report = caught.exception.report
        self.assertEqual(report.accepted, ())
        self.assertEqual([r.reason for r in report.excluded], ["header", "merged_cells", "merged_cells"])

    def test_xlsx_extra_columns_are_not_truncated_to_header_width(self):
        report = read_table(make_xlsx(self.root / "wide.xlsx", [["年", "値"], ["2023", "1", "lost?"]]), mode="report")
        self.assertEqual(report.excluded[-1].reason, "column_count")
        self.assertEqual(report.excluded[-1].cells, ("2023", "1", "lost?"))

    def test_xlsx_multiple_sheets_require_selection(self):
        path = make_xlsx(self.root / "multi.xlsx", [["年", "値"], ["2023", "1"]], second_sheet=True)
        with self.assertRaises(InputError):
            read_table(path)
        report = read_table(path, sheet="別表")
        self.assertEqual(report.accepted[0].cells, ("H30", "9"))
        with self.assertRaises(InputError):
            read_table(path, sheet="不存在")

    def test_xlsx_duplicate_or_inconsistent_coordinates_stop(self):
        base = sheet_xml([["年", "値"], ["2023", "1"]])
        for bad in (base.replace('r="B2"', 'r="A2"'), base.replace('r="B2"', 'r="B3"'), base.replace('r="2"', 'r="1"')):
            with self.subTest(xml=bad):
                with self.assertRaises(InputError):
                    read_table(make_xlsx(self.root / "bad.xlsx", xml=bad), mode="report")

    def test_xlsx_invalid_shared_string_cannot_become_blank(self):
        xml = sheet_xml([["年", "値"], ["2023"]]).replace('</row></sheetData>', '<c r="B2" t="s"><v>99</v></c></row></sheetData>')
        with self.assertRaises(InputError):
            read_table(make_xlsx(self.root / "bad-string.xlsx", xml=xml), mode="report")

    def test_xlsx_dtd_and_corrupt_archives_stop(self):
        for xml in ('<!DOCTYPE worksheet [<!ENTITY x "value">]>' + sheet_xml([["年", "値"], ["2023", "1"]]), '<broken>'):
            with self.subTest(xml=xml):
                with self.assertRaises(InputError):
                    read_table(make_xlsx(self.root / "unsafe.xlsx", xml=xml))
        path = self.root / "corrupt.xlsx"
        path.write_bytes(b"not a ZIP")
        with self.assertRaises(InputError):
            read_table(path)

    def test_unsupported_extension_missing_file_or_invalid_csv_options_stop(self):
        for path in (self.root / "missing.csv", self.root / "legacy.xls"):
            with self.subTest(path=path.name):
                with self.assertRaises(InputError):
                    read_table(path)
        path = self.csv("年,値\n2023,1\n")
        for options in ({"delimiter": "xx"}, {"encoding": "nonexistent-codec"}, {"sheet": "合成表"}):
            with self.subTest(options=options):
                with self.assertRaises(InputError):
                    read_table(path, **options)

    def test_xlsx_duplicate_sheet_data_cannot_hide_tail_rows(self):
        xml = sheet_xml([["年", "値"], ["2023", "1"]]).replace('</worksheet>', '<sheetData><row r="3"><c r="B3"><v>42</v></c></row></sheetData></worksheet>')
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                with self.assertRaises(InputError):
                    read_table(make_xlsx(self.root / "two-tables.xlsx", xml=xml), mode=mode)

    def test_xlsx_conflicting_or_unknown_cell_payloads_cannot_turn_into_blanks(self):
        bad_cells = (
            '<c r="B2" t="inlineStr"><v>42</v></c>',
            '<c r="B2"><v>1</v><v>42</v></c>',
            '<c r="B2"><is><t>42</t></is></c>',
            '<c r="B2"><unknown>42</unknown></c>',
            '<c r="B2"><v><t>42</t></v></c>',
            '<c r="B2" t="inlineStr"><is><unknown>42</unknown></is></c>',
            '<c r="B2" t="inlineStr"><is><r><unknown>42</unknown></r></is></c>',
        )
        for cell in bad_cells:
            xml = sheet_xml([["年", "値"], ["2023"]]).replace('</row></sheetData>', cell + '</row></sheetData>')
            with self.subTest(cell=cell):
                with self.assertRaises(InputError):
                    read_table(make_xlsx(self.root / "bad-payload.xlsx", xml=xml), mode="report")

    def test_xlsx_phonetic_guides_are_not_appended_to_cell_values(self):
        cell = '<c r="B2" t="inlineStr"><is><r><t>東京</t></r><r><t>都</t></r><rPh sb="0" eb="2"><t>トウキョウ</t></rPh></is></c>'
        xml = sheet_xml([["年", "値"], ["2023"]]).replace('</row></sheetData>', cell + '</row></sheetData>')
        report = read_table(make_xlsx(self.root / "phonetic.xlsx", xml=xml))
        self.assertEqual(report.accepted[0].cells, ("2023", "東京都"))

    def test_xlsx_hidden_rows_are_still_read(self):
        xml = sheet_xml([["年", "値"], ["2023", "x"]]).replace('<row r="2">', '<row r="2" hidden="1">')
        report = read_table(make_xlsx(self.root / "hidden.xlsx", xml=xml))
        self.assertEqual(report.accepted[0].cells, ("2023", "x"))

    def test_xlsx_merged_header_stops_both_modes(self):
        xml = sheet_xml([["年", "値"], ["2023", "1"]], extra='<mergeCells><mergeCell ref="A1:B1"/></mergeCells>')
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    read_table(make_xlsx(self.root / "merged-header.xlsx", xml=xml), mode=mode)

    def test_limits_stop_instead_of_returning_a_valid_prefix(self):
        path = self.csv("年,値\n2022,1\n2023,2\n")
        excel = make_xlsx(self.root / "limited.xlsx", [["年", "値"], ["2022", "1"], ["2023", "2"]])
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                with patch("datumseal.tables.readers.MAX_ROWS", 2):
                    with self.assertRaises(InputError):
                        read_table(path, mode=mode)
                    with self.assertRaises(InputError):
                        read_table(excel, mode=mode)
                with patch("datumseal.tables.readers.MAX_CELLS", 4):
                    with self.assertRaises(InputError):
                        read_table(path, mode=mode)
                    with self.assertRaises(InputError):
                        read_table(excel, mode=mode)

    def test_problem_note_still_closes_table_in_report_mode(self):
        for kind in ("formula", "excel_error", "merged_cells"):
            base = sheet_xml([["年", "値"], ["2023", "1"], ["※注"], ["H30", "9"]])
            if kind == "merged_cells":
                xml = base.replace('</worksheet>', '<mergeCells><mergeCell ref="A3:B3"/></mergeCells></worksheet>')
            else:
                cell = '<c r="B3"><f>1+1</f><v>2</v></c>' if kind == "formula" else '<c r="B3" t="e"><v>#N/A</v></c>'
                xml = base.replace('</row><row r="4">', cell + '</row><row r="4">')
            with self.subTest(kind=kind):
                with self.assertRaises(AuditError) as caught:
                    read_table(make_xlsx(self.root / "problem-note.xlsx", xml=xml), mode="report")
                report = caught.exception.report
                self.assertEqual(report.accepted, ())
                self.assertEqual([r.reason for r in report.excluded], ["header", "blocked_value", kind, "year_after_end"])

    def test_xlsx_unstructured_text_is_not_silently_erased(self):
        for cell in (
            '<c r="B2" t="inlineStr"><is>42</is></c>',
            '<c r="B2" t="inlineStr"><is><t>4</t>2</is></c>',
            '<c r="B2" t="inlineStr"><is><r>4<t>2</t></r></is></c>',
            '<c r="B2" t="inlineStr"><is><r><t>4</t>2</r></is></c>',
            '<c r="B2">42</c>',
            '<c r="B2"><v>4</v>2</c>',
        ):
            for mode in ("strict", "report"):
                xml = sheet_xml([["年", "値"], ["2023"]]).replace('</row></sheetData>', cell + '</row></sheetData>')
                with self.subTest(cell=cell, mode=mode):
                    with self.assertRaises(InputError):
                        read_table(make_xlsx(self.root / "unstructured.xlsx", xml=xml), mode=mode)

    def test_xlsx_numeric_exponent_below_note_stops_report_mode(self):
        xml = sheet_xml([["年", "値"], ["2023", "5"], ["※注"], ["1.25E+04", "9"]])
        xml = xml.replace('<c r="A4" t="inlineStr"><is><t xml:space="preserve">1.25E+04</t></is></c>', '<c r="A4"><v>1.25E+04</v></c>')
        with self.assertRaises(AuditError) as caught:
            read_table(make_xlsx(self.root / "exponent.xlsx", xml=xml), mode="report")
        self.assertEqual(caught.exception.report.accepted, ())
        self.assertEqual(caught.exception.report.excluded[-1].reason, "numeric_after_end")
        self.assertEqual(caught.exception.report.excluded[-1].cells, ("1.25E+04", "9"))
