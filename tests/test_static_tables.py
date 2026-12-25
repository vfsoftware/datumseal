import argparse
import unittest
from unittest.mock import patch

from datumseal.tables.cli import add_read_arguments, build_report
from tests.helpers import fixture_directory, make_xlsx


MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


class SharedStringTests(unittest.TestCase):
    def read_shared(self, shared, references=(1,)):
        rows = ''.join(
            f'<row r="{i}"><c r="A{i}"><v>{2021 + i}</v></c>'
            f'<c r="B{i}" t="s"><v>{ref}</v></c></row>'
            for i, ref in enumerate(references, 2)
        )
        xml = (
            f'<worksheet xmlns="{MAIN}"><sheetData><row r="1">'
            '<c r="A1" t="inlineStr"><is><t>年</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>値</t></is></c></row>'
            f'{rows}</sheetData></worksheet>'
        )
        path = make_xlsx(fixture_directory() / "shared.xlsx", xml=xml, shared_strings=shared)
        parser = argparse.ArgumentParser()
        add_read_arguments(parser)
        return build_report(parser.parse_args([str(path)]))

    def assert_input_error(self, report, code):
        self.assertEqual(code, 2)
        self.assertEqual(report["status"], "input_error")
        self.assertEqual(report["accepted"], [])
        self.assertIsNone(report["rows_read"])

    def test_invalid_middle_item_must_not_shift_index(self):
        for middle in ('<si xmlns="urn:wrong"><t>20</t></si>', '<unknown/>', '20', '<extLst/>'):
            with self.subTest(middle=middle):
                self.assert_input_error(*self.read_shared(
                    f'<sst xmlns="{MAIN}"><si><t>10</t></si>{middle}<si><t>30</t></si></sst>'
                ))

    def test_invalid_root_with_valid_items(self):
        self.assert_input_error(*self.read_shared(
            f'<bad:sst xmlns:bad="urn:wrong" xmlns="{MAIN}">'
            '<si><t>10</t></si><si><t>20</t></si></bad:sst>'
        ))

    def test_trailing_extension_preserves_index(self):
        report, code = self.read_shared(
            f'<sst xmlns="{MAIN}"><si><t>10</t></si><si><t>20</t></si><extLst/></sst>'
        )
        self.assertEqual(code, 0)
        self.assertEqual(report["accepted"][0]["cells"], ["2023", "20"])

    def test_shared_limit_counts_each_reference_across_rows(self):
        shared = f'<sst xmlns="{MAIN}"><si><t>12万人</t></si></sst>'
        with patch("datumseal.tables.readers.MAX_SHARED_CHARS", 8, create=True):
            report, code = self.read_shared(shared, (0, 0))
            self.assertEqual(code, 0)
            self.assertEqual(len(report["accepted"]), 2)
        with patch("datumseal.tables.readers.MAX_SHARED_CHARS", 7, create=True):
            report, code = self.read_shared(shared, (0, 0))
            self.assert_input_error(report, code)
            self.assertIn("Excelの文字列の", report["error"])
            self.assertIn("7文字", report["error"])
