"""No statistical guess is permitted at the CSV byte boundary."""
import unittest

from datumseal.tables.readers import InputError
from tests.helpers import fixture_directory, read_table


class A3EncodingTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()

    def test_three_encodings_produce_identical_values(self):
        text = '年,値\n2022,日本語の値\n2023,"1,234"\n2024,…\n'
        for encoding in ("utf-8", "utf-8-sig", "cp932"):
            with self.subTest(encoding=encoding):
                path = self.root / (encoding + ".csv")
                path.write_bytes(text.encode(encoding))
                report = read_table(path)
                self.assertEqual(report.encoding, encoding)
                self.assertEqual([r.cells for r in report.accepted], [("2022", "日本語の値"), ("2023", "1,234"), ("2024", "…")])
                self.assertEqual(report.rows_read, 4)

    def test_ambiguous_decodings_stop_both_modes_until_explicitly_selected(self):
        path = self.root / "ambiguous.csv"
        path.write_bytes('year,value\n2023,é\n'.encode('utf-8'))
        for mode in ("strict", "report"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(InputError, "文字コード.*曖昧"):
                    read_table(path, mode=mode)
        report = read_table(path, encoding="utf-8")
        self.assertEqual(report.accepted[0].cells, ("2023", "é"))

    def test_ascii_is_equivalent_and_recorded_as_utf8(self):
        path = self.root / "ascii.csv"
        path.write_bytes(b'year,value\n2023,12\n')
        self.assertEqual(read_table(path).encoding, "utf-8")

    def test_unknown_bytes_controls_or_broken_bom_stop_both_modes(self):
        for data in (b'\xff\xfe\xff', b'year,value\n2023,\x00\n', b'\xef\xbb\xbfyear,value\n2023,\xff', b'year,value\n2023,\x81'):
            path = self.root / "unknown.csv"
            path.write_bytes(data)
            for mode in ("strict", "report"):
                with self.subTest(data=data, mode=mode):
                    with self.assertRaises(InputError):
                        read_table(path, mode=mode)

    def test_explicit_unsupported_codec_is_rejected(self):
        path = self.root / "other.csv"
        path.write_bytes('年,値\n2023,1\n'.encode('utf-16'))
        with self.assertRaises(InputError):
            read_table(path, encoding="utf-16")
