"""A3-08..12: invented tables, with independent row conservation checks."""
import copy
from dataclasses import replace
import json
import subprocess
import sys
import unittest
from zipfile import ZipFile

from datumseal.tables import AuditError, InputError
from datumseal.tables.schema import validate
from tests.helpers import ROOT, audit_rows, read_table, fixture_directory, make_xlsx, sheet_xml


class A3Round3Tests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()

    def invoke(self, path, *args):
        run = subprocess.run([sys.executable, '-m', 'datumseal', 'read', str(path), '--json', *args],
                             cwd=ROOT, capture_output=True, text=True, timeout=10)
        payload = json.loads(run.stdout)
        validate(payload)
        if payload['rows_read'] is not None:
            self.assertEqual(sum(payload['row_counts'].values()), payload['rows_read'])
            self.assertEqual(len(payload['accepted']) + len(payload['rejected_rows']), payload['rows_read'])
        return run.returncode, payload

    def test_numeric_correspondence_preserves_every_raw_cell(self):
        cases = {'１２３４': 1234, '１，２３４．５': 1234.5, '1,234,567': 1234567,
                 '(1,234)': -1234, '（１２．５）': -12.5, '△1,234': -1234,
                 '△１２．５': -12.5, '-12': -12, '+0': 0, '.5': .5, '1.25E+04': 12500,
                 ' １，２３４ ': 1234}
        for mode in ('strict', 'report'):
            for raw, expected in cases.items():
                with self.subTest(raw=raw, mode=mode):
                    row = audit_rows([['年', '値'], ['2023', raw]], mode=mode).accepted[0]
                    cell = row.values[1]
                    self.assertEqual((cell.kind, cell.value, cell.raw, cell.marker), ('number', expected, raw, None))
                    self.assertEqual(row.cells, ('2023', raw))

    def test_bad_numeric_candidates_are_retained_with_reason(self):
        for raw in ('1,2a', '1,23', '12,34,567', '(12', '△-12', '1e9999', '0.123456789012345678901'):
            with self.subTest(raw=raw):
                report = audit_rows([['年', '値'], ['2022', '5'], ['2023', raw]], mode='report')
                self.assertTrue(report.has_problems)
                self.assertEqual(report.excluded[-1].reason, 'invalid_number')
                self.assertEqual(report.excluded[-1].cells, ('2023', raw))
                with self.assertRaises(AuditError):
                    audit_rows([['年', '値'], ['2023', raw]])

    def test_subtotals_survive_without_recalculation_or_closing_table(self):
        rows = [['年', '値'], ['2022', '10'], ['小計', '999'], ['2023', '2'], ['合計', '1,234'], ['総計', '△5']]
        for mode in ('strict', 'report'):
            report = audit_rows(rows, mode=mode)
            self.assertEqual([r.kind for r in report.accepted], ['value', 'subtotal', 'value', 'subtotal', 'subtotal'])
            self.assertEqual([r.cells for r in report.accepted], list(map(tuple, rows[1:])))
            self.assertEqual([r.values[1].value for r in report.accepted], [10, 999, 2, 1234, -5])
            self.assertEqual(report.row_counts['value'], 5)

    def test_two_explicit_header_rows_join_columns_and_preserve_raw(self):
        rows = [['年', '人口', '人口'], ['年', '男', '女'], ['2023', '2', '3']]
        report = audit_rows(rows, header_rows=2)
        self.assertEqual(report.columns, ('年', '人口 / 男', '人口 / 女'))
        self.assertEqual([r.cells for r in report.excluded], list(map(tuple, rows[:2])))
        self.assertEqual(report.row_counts['header'], 2)

    def test_csv_two_headers_keep_multiline_positions(self):
        path = self.root / 'two.csv'
        path.write_text('年,"合成\n人口",合成人口\n年,男,女\n2023,2,3\n', encoding='utf-8-sig')
        report = read_table(path, header_rows=2)
        self.assertEqual(report.columns, ('年', '合成\n人口 / 男', '合成人口 / 女'))
        self.assertEqual(report.accepted[0].number, 4)
        self.assertEqual(report.excluded[0].line_end, 2)
        code, payload = self.invoke(path, '--header-rows', '2')
        self.assertEqual(code, 0)
        self.assertEqual(payload['schema_version'], 3)
        self.assertEqual(payload['columns'], list(report.columns))

    def test_horizontal_and_vertical_header_merges_resolve_only_column_names(self):
        rows = [['年', '人口', ''], ['', '男', '女'], ['2023', '2', '3']]
        xml = sheet_xml(rows, extra='<mergeCells><mergeCell ref="A1:A2"/><mergeCell ref="B1:C1"/></mergeCells>')
        path = make_xlsx(self.root / 'headers.xlsx', xml=xml)
        report = read_table(path, header_rows=2)
        self.assertEqual(report.columns, ('年', '人口 / 男', '人口 / 女'))
        self.assertEqual([r.cells for r in report.excluded], list(map(tuple, rows[:2])))
        self.assertEqual(report.rows_read, 3)
        code, payload = self.invoke(path, '--header-rows', '2')
        self.assertEqual(code, 0)
        self.assertEqual(payload['accepted'][0]['values'][1]['value'], 2)

    def test_ambiguous_merges_stop_both_modes(self):
        cases = (
            ([['年', '値'], ['2023', '1'], ['2024', '2']], 'A2:A3', 1),
            ([['年', '人口', '重複値'], ['', '男', '女'], ['2023', '2', '3']], 'B1:C1', 2),
            ([['年', '人口', ''], ['', '男', '女'], ['2023', '2', '3']], 'B1:C2', 2),
            ([['年', '値'], ['2023', '1']], 'A1:B2', 1),
        )
        for rows, merge, count in cases:
            path = make_xlsx(self.root / 'ambiguous.xlsx', xml=sheet_xml(rows, extra=f'<mergeCells><mergeCell ref="{merge}"/></mergeCells>'))
            for mode in ('strict', 'report'):
                with self.subTest(merge=merge, mode=mode):
                    with self.assertRaises(ValueError):
                        read_table(path, header_rows=count, mode=mode)

    def test_hidden_row_and_sheet_flags_include_rejected_rows(self):
        for state in ('visible', 'hidden', 'veryHidden'):
            for hidden in ('0', '1', 'true', 'false'):
                with self.subTest(state=state, hidden=hidden):
                    xml = sheet_xml([['年', '値'], ['2023', '1'], ['不明', '2']]).replace('<row r="2">', f'<row r="2" hidden="{hidden}">')
                    path = make_xlsx(self.root / 'hidden.xlsx', xml=xml, second_sheet=True)
                    # Rebuild only this invented ZIP; never alter a real workbook.
                    with ZipFile(path) as archive:
                        parts = {name: archive.read(name) for name in archive.namelist()}
                    parts['xl/workbook.xml'] = parts['xl/workbook.xml'].replace(b'name="\xe5\x90\x88\xe6\x88\x90\xe8\xa1\xa8"', f'name="合成表" state="{state}"'.encode())
                    with ZipFile(path, 'w') as archive:
                        for name, data in parts.items():
                            archive.writestr(name, data)
                    report = read_table(path, sheet='合成表', mode='report')
                    self.assertEqual(getattr(report.accepted[0], 'hidden', None), state != 'visible' or hidden in ('1', 'true'))
                    self.assertEqual(getattr(report.excluded[-1], 'hidden', None), state != 'visible')
                    code, payload = self.invoke(path, '--sheet', '合成表', '--mode', 'report')
                    self.assertEqual(code, 1)
                    self.assertEqual(payload['hidden'], state != 'visible')

    def test_corrupt_xls_stops_with_actionable_reason_in_both_modes(self):
        path = self.root / 'old.xls'
        path.write_bytes(b'invented old-format placeholder')
        for mode in ('strict', 'report'):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(InputError, '拡張子.*破損'):
                    read_table(path, mode=mode)
                code, payload = self.invoke(path, '--mode', mode)
                self.assertEqual(code, 2)
                self.assertIn('OLE', payload['error'])
                self.assertIn('破損', payload['error'])

    def test_new_layouts_detect_lost_changed_and_duplicated_rows(self):
        rows = [['年', '値'], ['年', '合成'], ['2023', '１２'], ['合計', '99']]
        report = audit_rows(rows, header_rows=2)
        for broken in (replace(report, accepted=report.accepted[:-1]),
                       replace(report, accepted=(report.accepted[0], report.accepted[0])),
                       replace(report, accepted=(replace(report.accepted[0], cells=('2023', '88')), report.accepted[1]))):
            with self.assertRaisesRegex(ValueError, '保存'):
                broken.validate_conservation()

    def test_new_example_and_broken_v2_shapes(self):
        path = ROOT / 'datumseal/tables' / 'examples' / 'rejected_rows_v2.json'
        self.assertTrue(path.exists(), 'v2 sample must accompany the new Schema')
        payload = json.loads(path.read_text())
        validate(payload)
        for key, value in (('hidden', 'true'), ('columns', [1]), ('header_rows', 3)):
            broken = copy.deepcopy(payload)
            broken[key] = value
            with self.assertRaises(ValueError):
                validate(broken)

    def test_csv_and_xlsx_numeric_and_subtotal_results_match(self):
        rows = [['年', '値'], ['2022', '１，２３４'], ['2023', '（５．５）'], ['合計', '△９']]
        csv = self.root / 'equivalent.csv'
        csv.write_text('年,値\n2022,"１，２３４"\n2023,（５．５）\n合計,△９\n', encoding='utf-8-sig')
        xlsx = make_xlsx(self.root / 'equivalent.xlsx', rows)
        for mode in ('strict', 'report'):
            reports = [read_table(path, mode=mode) for path in (csv, xlsx)]
            self.assertEqual(reports[0].accepted, tuple(replace(r, line_end=r.number) for r in reports[1].accepted))
            self.assertEqual([r.values[1].value for r in reports[0].accepted], [1234, -5.5, -9])
            for path in (csv, xlsx):
                code, payload = self.invoke(path, '--mode', mode)
                self.assertEqual(code, 0)
                self.assertEqual(payload['accepted'][-1]['kind'], 'subtotal')

    def test_blocked_subtotals_keep_kind_and_all_hidden_rows(self):
        for mode in ('strict', 'report'):
            for tail in (['※注'], ['※注', '合計']):
                rows = [['年', '値'], ['2023', '1'], ['小計', '9'], ['※注'], ['2024', '2']]
                if len(tail) == 2:
                    rows.append(['合計', '99'])
                xml = sheet_xml(rows).replace('<row r="3">', '<row r="3" hidden="1">')
                path = make_xlsx(self.root / 'blocked.xlsx', xml=xml)
                with self.assertRaises(AuditError) as caught:
                    read_table(path, mode=mode)
                report = caught.exception.report
                self.assertEqual(report.excluded[2].kind, 'subtotal')
                self.assertTrue(report.excluded[2].hidden)
                self.assertEqual(report.row_counts['value'], 0)
                if len(tail) == 2:
                    self.assertEqual(report.excluded[-1].reason, 'subtotal_after_end')
                code, payload = self.invoke(path, '--mode', mode)
                self.assertEqual(code, 1)
                self.assertEqual(payload['accepted'], [])
                self.assertEqual(payload['rows_read'], len(rows))

    def test_hidden_metadata_tampering_violates_conservation(self):
        xml = sheet_xml([['年', '値'], ['2023', '1']]).replace('<row r="2">', '<row r="2" hidden="1">')
        report = read_table(make_xlsx(self.root / 'metadata.xlsx', xml=xml))
        broken = replace(report, accepted=(replace(report.accepted[0], hidden=False),))
        with self.assertRaisesRegex(ValueError, '保存'):
            broken.validate_conservation()

    def test_overlapping_empty_and_unresolved_headers_stop(self):
        for extra in ('<mergeCell ref="A1:A2"/><mergeCell ref="A1:B1"/>',
                      '<mergeCell ref="C1:C2"/>', '<mergeCell ref="B2:B1"/>'):
            xml = sheet_xml([['年', '人口', ''], ['', '男', '女'], ['2023', '2', '3']],
                            extra=f'<mergeCells>{extra}</mergeCells>')
            path = make_xlsx(self.root / 'bad-header.xlsx', xml=xml)
            for mode in ('strict', 'report'):
                with self.assertRaises(ValueError):
                    read_table(path, header_rows=2, mode=mode)
        for rows in ([['年', '値'], ['年', ''], ['2023', '1']],
                     [['年', '値', '値'], ['年', '同じ', '同じ'], ['2023', '1', '2']]):
            with self.assertRaises(ValueError):
                audit_rows(rows, header_rows=2)

    def test_bad_options_are_schema_valid_input_errors(self):
        path = self.root / 'options.csv'
        path.write_text('年,値\n2023,1\n', encoding='utf-8-sig')
        for option in ('0', '3', '-1'):
            code, payload = self.invoke(path, '--header-rows', option)
            self.assertEqual(code, 2)
            self.assertEqual(payload['status'], 'input_error')
            self.assertIsNone(payload['rows_read'])
        with self.assertRaises(ValueError):
            audit_rows([['年', '値'], ['年', '合成'], ['2023', '1']], header_rows=2, end_row=2)

    def test_numeric_schema_rejects_boolean_nonfinite_and_bad_hidden(self):
        payload = json.loads((ROOT / 'datumseal/tables' / 'examples' / 'rejected_rows_v2.json').read_text())
        for value in (True, None, '1234', float('inf'), float('nan')):
            broken = copy.deepcopy(payload)
            broken['accepted'][0]['values'][1]['value'] = value
            with self.assertRaises(ValueError):
                validate(broken)
        broken = copy.deepcopy(payload)
        broken['accepted'][0]['hidden'] = 1
        with self.assertRaises(ValueError):
            validate(broken)
