"""Tiny invented BIFF8/OLE fixtures; no writer library or downloaded data."""
import builtins
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from io import StringIO
import importlib.util
import json
import struct
import subprocess
import sys
import unittest
from unittest.mock import patch

from datumseal.tables import AuditError, read_table
from datumseal.tables.readers import InputError
from datumseal.tables.schema import validate
from tests.helpers import ROOT, assert_conserved, fixture_directory, make_xlsx, sheet_xml


def record(code, data=b''):
    return struct.pack('<HH', code, len(data)) + data


def bof(kind):
    return record(0x0809, struct.pack('<HHHHII', 0x0600, kind, 0x0DBB, 1997, 0x41, 6))


def compound(stream):
    """One directory, one FAT, one regular Workbook stream (no mini stream)."""
    end, free = 0xFFFFFFFE, 0xFFFFFFFF
    stream = stream.ljust(max(4096, (len(stream) + 511) // 512 * 512), b'\0')
    sectors = len(stream) // 512
    assert sectors + 2 <= 128
    header = bytearray(512)
    header[:8] = bytes.fromhex('D0CF11E0A1B11AE1')
    struct.pack_into('<HHHHH', header, 24, 0x003E, 3, 0xFFFE, 9, 6)
    struct.pack_into('<IIIIIIIII', header, 40, 0, 1, 0, 0, 4096, end, 0, end, 0)
    struct.pack_into('<109I', header, 76, 1, *([free] * 108))

    def directory(name, kind, start, size, child=free):
        entry = bytearray(128)
        name_bytes = (name + '\0').encode('utf-16le')
        entry[:len(name_bytes)] = name_bytes
        struct.pack_into('<HBBIII', entry, 64, len(name_bytes), kind, 1, free, free, child)
        struct.pack_into('<IQ', entry, 116, start, size)
        return entry

    entries = directory('Root Entry', 5, end, 0, 1) + directory('Workbook', 2, 2, len(stream))
    fat = [end, 0xFFFFFFFD] + list(range(3, sectors + 2)) + [end]
    return bytes(header) + entries.ljust(512, b'\0') + struct.pack('<128I', *(fat + [free] * (128 - len(fat)))) + stream


def make_xls(path, rows, *, merges=(), hidden_rows=(), visibility=0,
             second_rows=None, cells=None, tail=b'', password=False):
    """Build BIFF8 records; cells maps (zero-based row, col) to (kind, value)."""
    def worksheet(table, extra):
        parts = [bof(0x0010), record(0x0200, struct.pack('<IIHHH', 0, len(table), 0, max(map(len, table), default=0), 0))]
        for r, row in enumerate(table):
            parts.append(record(0x0208, struct.pack('<HHHHHHI', r, 0, len(row), 255, 0, 0, 0x20 if r in hidden_rows else 0)))
            for c, text in enumerate(row):
                kind, value = (cells or {}).get((r, c), ('text', text)) if extra else ('text', text)
                prefix = struct.pack('<HHH', r, c, 1 if kind == 'date' else 0)
                if kind in {'number', 'date'}:
                    parts.append(record(0x0203, prefix + struct.pack('<d', value)))
                elif kind == 'error':
                    parts.append(record(0x0205, prefix + bytes((value, 1))))
                elif kind == 'bool':
                    parts.append(record(0x0205, prefix + bytes((value, 0))))
                elif kind == 'blank':
                    parts.append(record(0x0201, prefix))
                elif kind == 'formula':
                    # ptgInt 2; cached result can be numeric or absent (special empty).
                    cached = struct.pack('<d', value) if value is not None else b'\x03\0\0\0\0\0\xff\xff'
                    parts.append(record(0x0006, prefix + cached + struct.pack('<HIH', 0, 0, 3) + b'\x1e\x02\0'))
                elif kind != 'omit':
                    data = str(value).encode('utf-16le')
                    parts.append(record(0x0204, prefix + struct.pack('<HB', len(data) // 2, 1) + data))
        if extra and merges:
            parts.append(record(0x00E5, struct.pack('<H', len(merges)) + b''.join(struct.pack('<HHHH', r1, r2, c1, c2) for r1, r2, c1, c2 in merges)))
        return b''.join(parts) + (tail if extra else b'') + record(0x000A)

    tables = [worksheet(rows, True)]
    if second_rows is not None:
        tables.append(worksheet(second_rows, False))
    names = ['DEMO_表', 'DEMO_別表'][:len(tables)]
    globals_start = bof(0x0005) + record(0x0042, struct.pack('<H', 1200))
    globals_start += record(0x00E0, b'\0' * 20) + record(0x00E0, struct.pack('<HH', 0, 14) + b'\0' * 16)
    if password:
        globals_start += record(0x002F, struct.pack('<HHH', 0, 0, 0))

    def bound(name, offset, state):
        return record(0x0085, struct.pack('<IBBBB', offset, state, 0, len(name), 1) + name.encode('utf-16le'))

    offset = len(globals_start) + sum(len(bound(n, 0, 0)) for n in names) + 4
    bounds = []
    for index, (name, table) in enumerate(zip(names, tables)):
        bounds.append(bound(name, offset, visibility if index == 0 else 0))
        offset += len(table)
    path.write_bytes(compound(globals_start + b''.join(bounds) + record(0x000A) + b''.join(tables)))
    return path


class A3XlsTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()
        self.rows = [['年', 'DEMO_値'], ['2023', '12'], ['2024', '…']]

    def xls(self, rows=None, **options):
        return make_xls(self.root / 'DEMO_table.xls', self.rows if rows is None else rows, **options)

    def cli(self, path, *args):
        run = subprocess.run([sys.executable, '-B', '-m', 'datumseal', 'read', str(path), '--json', *args], cwd=ROOT, capture_output=True, text=True, timeout=10)
        payload = json.loads(run.stdout)
        self.assertEqual(len(run.stdout.splitlines()), 1)
        self.assertNotIn('Traceback', run.stderr)
        validate(payload)
        # Independent general validator as well as the product's subset validator.
        # （jsonschema は試験だけの依存。無い環境ではこの追加の検査だけを省く）
        if importlib.util.find_spec('jsonschema') is not None:
            from jsonschema import Draft202012Validator
            from datumseal.tables.schema import load_schema
            Draft202012Validator(load_schema()).validate(payload)
        self.assertEqual(payload['schema_version'], 3)
        self.assertEqual(payload['type'], 'rejected_rows')
        self.assertEqual(payload['exit_code'], run.returncode)
        return run.returncode, payload

    def test_fixture_is_real_biff8_compound_read_by_pinned_xlrd(self):
        import xlrd
        self.assertEqual(xlrd.__version__, '2.0.2')
        with xlrd.open_workbook(self.xls(), formatting_info=True) as book:
            self.assertEqual(book.biff_version, 80)
            self.assertEqual(book.sheet_names(), ['DEMO_表'])
            self.assertEqual(book.sheet_by_index(0).row_values(1), ['2023', '12'])

    def test_xls_matches_xlsx_rows_values_counts_and_schema(self):
        rows = [['年', 'DEMO_値'], ['2023', '12'], ['2024', '…'], ['2025', '-'], ['2026', 'x'], ['2027', '***'], ['2028', '△'], ['合計', '12'], ['', ''], ['※DEMO_注', '']]
        xls, xlsx = self.xls(rows), make_xlsx(self.root / 'DEMO_table.xlsx', rows)
        for mode in ('strict', 'report'):
            reports = [read_table(p, mode=mode) for p in (xls, xlsx)]
            self.assertEqual(asdict(reports[0]), asdict(reports[1]))
            for report in reports:
                assert_conserved(report, len(rows))
            code, payload = self.cli(xls, '--mode', mode)
            self.assertEqual(code, 0)
            self.assertEqual(payload['rows_read'], len(rows))

    def test_numbers_blank_and_omitted_tail_match_xlsx(self):
        rows = [['年', 'DEMO_値'], ['2023', '12'], ['2024', '0.125'], ['2025', ''], ['2026', '']]
        xls = self.xls(rows, cells={(1, 0): ('number', 2023), (1, 1): ('number', 12), (2, 1): ('number', 0.125), (3, 1): ('blank', ''), (4, 1): ('omit', '')})
        reports = [read_table(xls), read_table(make_xlsx(self.root / 'DEMO_numbers.xlsx', rows))]
        self.assertEqual(asdict(reports[0]), asdict(reports[1]))
        assert_conserved(reports[0], 5)

    def test_note_tail_blocks_both_modes_and_conserves_every_row(self):
        rows = [['年', 'DEMO_値'], ['2023', '12'], ['※DEMO_注', ''], ['', '42'], ['2024', '9']]
        for mode in ('strict', 'report'):
            with self.assertRaises(AuditError) as caught:
                read_table(self.xls(rows), mode=mode)
            report = caught.exception.report
            assert_conserved(report, 5)
            self.assertEqual(report.accepted, ())
            self.assertEqual([r.reason for r in report.excluded][-3:], ['note', 'missing_year', 'year_after_end'])

    def test_two_headers_and_merges_match_xlsx_without_changing_raw(self):
        rows = [['年', 'DEMO_人口', ''], ['', '男', '女'], ['2023', '2', '3']]
        xls = self.xls(rows, merges=((0, 1, 0, 0), (0, 0, 1, 2)))
        xlsx = make_xlsx(self.root / 'DEMO_merge.xlsx', xml=sheet_xml(rows, extra='<mergeCells><mergeCell ref="A1:A2"/><mergeCell ref="B1:C1"/></mergeCells>'))
        reports = [read_table(p, header_rows=2) for p in (xls, xlsx)]
        self.assertEqual(asdict(reports[0]), asdict(reports[1]))
        assert_conserved(reports[0], 3)

    def test_ambiguous_merges_stop_in_both_modes(self):
        cases = (
            (self.rows, ((1, 2, 1, 1),), 1),
            (self.rows, ((0, 1, 0, 0),), 1),
            ([['年', 'DEMO_人口', '衝突'], ['', '男', '女'], ['2023', '2', '3']], ((0, 0, 1, 2),), 2),
            (self.rows, ((0, 0, 0, 1), (0, 0, 0, 1)), 1),
        )
        for rows, merges, count in cases:
            for mode in ('strict', 'report'):
                with self.subTest(merges=merges, mode=mode), self.assertRaises(ValueError):
                    read_table(self.xls(rows, merges=merges), header_rows=count, mode=mode)

    def test_hidden_rows_and_hidden_or_very_hidden_sheets(self):
        rows = self.rows + [['不明', 'DEMO_値'], ['', '']]
        for state in (0, 1, 2):
            report = read_table(self.xls(rows, hidden_rows=(1, 3, 4), visibility=state), mode='report')
            assert_conserved(report, 5)
            self.assertEqual(report.hidden, state != 0)
            actual = {r.number: r.hidden for r in (*report.accepted, *report.excluded)}
            self.assertEqual(actual, {n: state != 0 or n in {2, 4, 5} for n in range(1, 6)})

    def test_multiple_sheets_require_selection_and_selected_only_is_read(self):
        path = self.xls(second_rows=[['年', 'DEMO_別値'], ['2022', '9']])
        with self.assertRaisesRegex(InputError, '複数シート'):
            read_table(path)
        report = read_table(path, sheet='DEMO_別表')
        assert_conserved(report, 2)
        self.assertEqual(report.accepted[0].cells, ('2022', '9'))
        with self.assertRaisesRegex(InputError, '指定したシート'):
            read_table(path, sheet='DEMO_不存在')

    def test_formulas_with_or_without_cached_values_stop_both_modes(self):
        for cached in (2, None):
            path = self.xls(cells={(1, 1): ('formula', cached)})
            for mode in ('strict', 'report'):
                with self.subTest(cached=cached, mode=mode):
                    with self.assertRaisesRegex(InputError, '数式'):
                        read_table(path, mode=mode)
                    code, payload = self.cli(path, '--mode', mode)
                    self.assertEqual(code, 2)
                    self.assertIsNone(payload['rows_read'])
                    self.assertEqual(payload['accepted'], [])

    def test_dates_are_rejected_instead_of_becoming_serial_numbers(self):
        for mode in ('strict', 'report'):
            with self.assertRaisesRegex(InputError, '日付'):
                read_table(self.xls(cells={(1, 1): ('date', 45000)}), mode=mode)

    def test_errors_are_problem_rows_and_boolean_is_not_a_number(self):
        path = self.xls(cells={(1, 1): ('error', 0x2A), (2, 1): ('bool', 1)})
        report = read_table(path, mode='report')
        assert_conserved(report, 3)
        self.assertEqual(report.excluded[-1].reason, 'excel_error')
        self.assertEqual(report.excluded[-1].cells[1], '#N/A')
        self.assertEqual(report.accepted[0].values[1].kind, 'text')
        self.assertEqual(report.accepted[0].cells[1], 'TRUE')
        with self.assertRaises(AuditError):
            read_table(path)
        code, _ = self.cli(path, '--mode', 'report')
        self.assertEqual(code, 1)

    def test_password_corruption_and_extension_mismatch_are_input_errors(self):
        good = self.xls().read_bytes()
        paths = [self.xls(password=True)]
        for name, data in [('DEMO_broken.xls', good[:100]), ('DEMO_bad.xlsx', good), ('DEMO_bad.xls', b'DEMO_not_an_excel_file')]:
            path = self.root / name
            path.write_bytes(data)
            paths.append(path)
        disguised = make_xlsx(self.root / 'DEMO_disguised.xls', self.rows)
        paths.append(disguised)
        for path in paths:
            for mode in ('strict', 'report'):
                with self.subTest(path=path.name, mode=mode):
                    code, payload = self.cli(path, '--mode', mode)
                    self.assertEqual(code, 2)
                    self.assertIsNone(payload['row_counts'])
                    self.assertIsNone(payload['hidden'])
                    self.assertEqual(payload['accepted'], [])
                    self.assertTrue(payload['error'])
        with self.assertRaisesRegex(InputError, 'xlsx|拡張子'):
            read_table(disguised)

    def test_missing_xlrd_is_lazy_and_only_blocks_xls_with_code_two(self):
        original = builtins.__import__
        calls = []
        def no_xlrd(name, *args, **kwargs):
            if name == 'xlrd' or name.startswith('xlrd.'):
                calls.append(name)
                raise ModuleNotFoundError('DEMO_blocked_import')
            return original(name, *args, **kwargs)
        csv = self.root / 'DEMO_table.csv'
        csv.write_text('年,DEMO_値\n2023,12\n', encoding='utf-8-sig')
        xlsx = make_xlsx(self.root / 'DEMO_lazy.xlsx', self.rows)
        xls = self.xls()
        from datumseal.cli import main
        with patch('builtins.__import__', side_effect=no_xlrd):
            read_table(csv)
            read_table(xlsx)
            self.assertEqual(calls, [])
            with self.assertRaisesRegex(InputError, 'xlrd.*無い'):
                read_table(xls)
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()):
                code = main(['read', str(xls), '--json'])
        payload = json.loads(out.getvalue())
        self.assertEqual(code, 2)
        self.assertIn('xlrd', payload['error'])
        validate(payload)

    def test_fresh_csv_xlsx_import_does_not_load_xlrd(self):
        xlsx = make_xlsx(self.root / 'DEMO_fresh.xlsx', self.rows)
        script = "import sys; from datumseal.tables import read_table; read_table(sys.argv[1]); assert 'xlrd' not in sys.modules"
        run = subprocess.run([sys.executable, '-B', '-c', script, str(xlsx)], cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_limits_do_not_return_a_truncated_prefix(self):
        path = self.xls()
        for name, limit in [('MAX_BYTES', 20), ('MAX_ROWS', 2), ('MAX_COLUMNS', 1), ('MAX_CELLS', 5)]:
            with self.subTest(limit=name), patch('datumseal.tables.readers.' + name, limit):
                with self.assertRaises(InputError):
                    read_table(path)

    def test_duplicate_biff_cell_cannot_silently_overwrite_input(self):
        duplicate = record(0x0203, struct.pack('<HHHd', 1, 1, 0, 99))
        with self.assertRaisesRegex(InputError, '重複'):
            read_table(self.xls(tail=duplicate))

    def test_older_biff_is_explicitly_rejected(self):
        # Minimal BIFF5 globals. It is valid enough for xlrd's on-demand open;
        # the worksheet is intentionally not read by the product.
        start = record(0x0809, struct.pack('<HHHH', 0x0500, 5, 0x096C, 1993))
        start += record(0x0042, struct.pack('<H', 1252))
        name = b'DEMO_old'
        offset = len(start) + 4 + 7 + len(name) + 4
        bounds = record(0x0085, struct.pack('<IBBB', offset, 0, 0, len(name)) + name)
        path = self.root / 'DEMO_old.xls'
        path.write_bytes(compound(start + bounds + record(0x000A) + bof(0x0010) + record(0x000A)))
        for mode in ('strict', 'report'):
            with self.assertRaisesRegex(InputError, 'BIFF8'):
                read_table(path, mode=mode)

    def test_formula_bytes_inside_text_are_not_a_formula_record(self):
        text = 'DEMO_\u0006\u0000\u0003\u0000'
        report = read_table(self.xls([['年', 'DEMO_値'], ['2023', text]]))
        self.assertEqual(report.accepted[0].cells[1], text)

    def test_unselected_formula_sheet_does_not_block_selected_sheet(self):
        path = self.xls(cells={(1, 1): ('formula', 2)}, second_rows=self.rows)
        report = read_table(path, sheet='DEMO_別表')
        assert_conserved(report, 3)
        self.assertEqual(report.accepted[0].cells, ('2023', '12'))

    def test_explicit_blank_rows_gaps_and_preamble_keep_positions(self):
        rows = [['DEMO_表題', ''], ['年', 'DEMO_値'], ['2023', '12'], ['', ''], ['', '']]
        path = self.xls(rows, cells={(3, 0): ('omit', ''), (3, 1): ('omit', ''),
                                   (4, 0): ('omit', ''), (4, 1): ('omit', '')}, hidden_rows=(4,))
        report = read_table(path, header_row=2)
        assert_conserved(report, 5)
        self.assertEqual([r.reason for r in report.excluded], ['preamble', 'header', 'blank', 'blank'])
        self.assertTrue(report.excluded[-1].hidden)
        self.assertEqual(report.accepted[0].number, 3)

    def test_extra_columns_are_not_truncated_and_end_row_still_checks_tail(self):
        path = self.xls([['年', 'DEMO_値'], ['2023', '12'], ['2024', '…', 'DEMO_extra']])
        report = read_table(path, mode='report')
        assert_conserved(report, 3)
        self.assertEqual(report.excluded[-1].reason, 'column_count')
        self.assertEqual(report.excluded[-1].cells[-1], 'DEMO_extra')
        with self.assertRaises(AuditError) as caught:
            read_table(path, mode='report', end_row=2)
        assert_conserved(caught.exception.report, 3)
        self.assertEqual(caught.exception.report.excluded[-1].reason, 'year_after_end')

    def test_date_and_hidden_input_preserve_common_cli_envelope(self):
        code, payload = self.cli(self.xls(cells={(1, 1): ('date', 45000)}))
        self.assertEqual(code, 2)
        self.assertIn('日付', payload['error'])
        self.assertIsNone(payload['rows_read'])
        code, payload = self.cli(self.xls(visibility=2, hidden_rows=(1,)))
        self.assertEqual(code, 0)
        self.assertTrue(payload['hidden'])
        self.assertTrue(all(r['hidden'] for r in payload['accepted'] + payload['rejected_rows']))

    def test_malformed_biff_record_and_missing_sheet_eof_stop(self):
        for tail in (b'\x03\x02\xff\xff', b'\0\0\0\0' * 1000):
            # Truncated NUMBER, or no EOF before the end of the Workbook stream.
            path = self.xls(tail=tail)
            if len(tail) > 10:
                raw = path.read_bytes()
                eof = raw.rfind(record(0x000A))
                path.write_bytes(raw[:eof] + b'\0' * 4 + raw[eof + 4:])
            code, payload = self.cli(path)
            self.assertEqual(code, 2)
            self.assertEqual(payload['accepted'], [])

    def test_biff_eof_with_payload_is_corrupt_not_success(self):
        with self.assertRaisesRegex(InputError, '終端'):
            read_table(self.xls(tail=record(0x000A, b'\0')))


# xlrd（製品の依存）が無い環境では、xlrd が要る試験は理由つきで skip にする。
# xlrd が無いときの製品のふるまいは、import を妨げる次の2試験で別に確かめる。
_XLRD_FREE = {"test_missing_xlrd_is_lazy_and_only_blocks_xls_with_code_two",
              "test_fresh_csv_xlsx_import_does_not_load_xlrd"}
_NEEDS_XLRD = unittest.skipUnless(importlib.util.find_spec("xlrd") is not None,
                                  "xlrd が入っていない環境（製品の依存。xlrd==2.0.2）")
for _name in [n for n in dir(A3XlsTests) if n.startswith("test_") and n not in _XLRD_FREE]:
    setattr(A3XlsTests, _name, _NEEDS_XLRD(getattr(A3XlsTests, _name)))
