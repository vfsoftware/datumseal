"""Representative selection markers on tiny, fabricated DEMO_ inputs only."""
import json
import unittest

from datumseal import freeze
from datumseal.contracts import load_schema, validate_contract
from datumseal.manifest import validate_manifest
from datumseal.registry import REGISTRY
from tests.helpers import ROOT, fixture_directory, project_tool_version
from tests import test_u46_multi as multi
from tests.test_u46_registry import invoke
from tests.test_u46_sources import demo_row, official_validator
from tests.test_u5_jsonschema import make_format_checker


class SelectedRecordTests(unittest.TestCase):
    pack = multi.MultiSourcesTests.pack
    write_ledger = multi.MultiSourcesTests.write_ledger
    cli = multi.MultiSourcesTests.cli

    def setUp(self):
        self.work = fixture_directory()
        self.row = demo_row()
        self.other = dict(self.row, change_types=['seasonal_adjustment'])
        self.ledger = self.write_ledger('DEMO_selected.jsonl', [self.row])

    def marker(self, where, count=2):
        return dict(level='continue', code='selected_is_one_of_many',
                    reason=f'selected と同じ版の記録は {count} 件あります（statistic・series・release_date・release_seq・vintage_id・base が一致、withdrawal を除く）。'
                           'selected はそのうちの1件です。last-revision では対象期に重なる候補の先頭で、件数は対象期外も含みます。',
                    where=where)

    def markers(self, value):
        return [f for f in value['findings'] if f['code'] == 'selected_is_one_of_many']

    def manifest_marker(self, where, count=2):
        return dict(level='continue', code='selected_is_one_of_many',
                    reason=f'この版（vintage_id: DEMO_V1）には台帳に {count} 件の記録があります。'
                           'manifest が残すのは版の印（vintage_id・公表日・順番）で、'
                           '記録ごとの内容ではありません。', where=where)

    def freeze_cli(self, ledger):
        output = self.work / f'DEMO_manifest_{ledger.name}.json'
        code, value = invoke('freeze', self.work, '--output', output,
                             '--asof', '2027-02-01', '--ledger', ledger.name, '--json')
        self.assertEqual(code, 0, value)
        self.assertEqual(value['schema_version'], 6)
        self.assertEqual(REGISTRY['manifest'].current, 6)
        validate_contract(value, 'manifest')
        validate_manifest(value)
        return value

    def canonical(self, row):
        return dict(row, schema_version=5, release_seq=row.get('release_seq', 1))

    def write_pair(self, rows=None):
        self.ledger = self.write_ledger('DEMO_selected.jsonl', rows or [self.row, self.other])

    def test_new_code_fits_unchanged_v4_contracts(self):
        # Prove feasibility independently of whether selection emits the marker.
        for action, kind in (('asof', 'asof_result'), ('last-revision', 'last_revision_result')):
            with self.subTest(action=action):
                value = self.cli(action, [self.ledger])
                value['findings'].append(self.marker('line:1;line:2'))
                self.assertEqual(value['schema_version'], 4)
                self.assertEqual(REGISTRY[kind].current, 4)
                self.assertEqual(REGISTRY[kind].default, 4)
                code = load_schema(kind, 4)['$defs']['finding']['properties']['code']
                self.assertEqual(code, dict(type='string', minLength=1, pattern=r'\S'))
                validate_contract(value, kind)

    def test_new_code_fits_official_v4_validator_when_available(self):
        validator = official_validator(self)
        for action in ('asof', 'last-revision'):
            value = self.cli(action, [self.ledger])
            value['findings'].append(self.marker('line:1;line:2'))
            schema = load_schema(value['type'], 4)
            validator.check_schema(schema)
            validator(schema, format_checker=make_format_checker()).validate(value)

    def test_same_version_emits_exactly_one_marker_and_preserves_selection(self):
        for rows in ([self.row, self.other], [self.other, self.row]):
            self.write_pair(rows)
            before = self.ledger.read_bytes()
            for action in ('asof', 'last-revision'):
                with self.subTest(action=action, first=rows[0]['change_types']):
                    value = self.cli(action, [self.ledger])
                    self.assertEqual(value['findings'], [self.marker('line:1;line:2')])
                    self.assertTrue(value['found'])
                    self.assertEqual(value['selected'], self.canonical(rows[0]))
                    self.assertEqual(value['records'], list(map(self.canonical, rows)))
                    self.assertEqual(value['selected_source'], 0)
                    self.assertEqual(value['record_sources'], [0, 0])
                    self.assertEqual(value['sources'][0]['records'], 2)
                    self.assertEqual(value['schema_version'], 4)
                    if action == 'last-revision':
                        self.assertFalse(value['partial'])
                        self.assertEqual(value['unknown_records'], [])
            self.assertEqual(self.ledger.read_bytes(), before)

    def test_emitted_markers_pass_official_v4_validator_when_available(self):
        validator = official_validator(self)
        self.write_pair()
        pack = self.pack([dict(self.row, vintage_id='DEMO_OLDER', release_date='2026-06-01'),
                          dict(self.row, change_types=['price_only'])])
        for inputs in ([self.ledger], [self.ledger, pack]):
            for action in ('asof', 'last-revision'):
                value = self.cli(action, inputs)
                self.assertEqual(len(self.markers(value)), 1)
                validator(load_schema(value['type'], 4),
                          format_checker=make_format_checker()).validate(value)

    def test_single_record_has_no_marker_or_other_output_change(self):
        for action in ('asof', 'last-revision'):
            value = self.cli(action, [self.ledger])
            self.assertEqual(value['findings'], [])
            self.assertTrue(value['found'])
            self.assertEqual(value['selected'], self.canonical(self.row))
            self.assertEqual(value['records'], [self.canonical(self.row)])

    def test_mixed_ledger_and_pack_use_original_lines_in_both_input_orders(self):
        older = dict(self.row, vintage_id='DEMO_OLDER', release_date='2026-06-01')
        pack = self.pack([older, self.other])
        for inputs, where, first in (
                ([self.ledger, pack], 'source:0;line:1;source:1;line:2', self.row),
                ([pack, self.ledger], 'source:0;line:2;source:1;line:1', self.other)):
            for action in ('asof', 'last-revision'):
                value = self.cli(action, inputs)
                self.assertEqual(self.markers(value), [self.marker(where)])
                self.assertEqual(value['selected'], self.canonical(first))
                self.assertEqual(len(value['records']), 3)

    def test_count_is_records_after_identical_inputs_are_merged(self):
        self.write_pair()
        pack = self.pack([self.row, self.other])
        for action in ('asof', 'last-revision'):
            value = self.cli(action, [self.ledger, pack])
            self.assertEqual(self.markers(value),
                             [self.marker('source:0;line:1;source:0;line:2')])
            self.assertEqual([f['code'] for f in value['findings']],
                             ['duplicate_identical', 'duplicate_identical', 'selected_is_one_of_many'])

    def test_marker_counts_more_than_two_records(self):
        self.write_pair([self.row, self.other, dict(self.row, change_types=['price_only'])])
        for action in ('asof', 'last-revision'):
            value = self.cli(action, [self.ledger])
            self.assertEqual(value['findings'], [self.marker('line:1;line:2;line:3', 3)])

    def test_rank_base_statistic_and_series_limit_marker_membership(self):
        extras = [dict(self.other, release_date='2026-06-01'),
                  dict(self.other, release_seq=0),
                  dict(self.other, base='2020'),
                  dict(self.other, statistic='DEMO_OTHER'),
                  dict(self.other, series='DEMO_OTHER'),
                  dict(self.other, release_kind='withdrawal', change_types=[])]
        for extra in extras:
            with self.subTest(extra=extra):
                self.write_pair([self.row, extra])
                for action in ('asof', 'last-revision'):
                    value = self.cli(action, [self.ledger], prefer=None,
                                     expected=1 if extra.get('base') == '2020' else 0)
                    self.assertEqual(self.markers(value), [])

    def test_nonselected_version_with_many_records_has_no_marker(self):
        self.write_pair([self.row, self.other,
                         dict(self.row, vintage_id='DEMO_NEW', release_date='2026-08-01')])
        for action in ('asof', 'last-revision'):
            value = self.cli(action, [self.ledger])
            self.assertEqual(self.markers(value), [])
            self.assertEqual(value['selected']['vintage_id'], 'DEMO_NEW')

    def test_base_filter_counts_only_the_chosen_base(self):
        first = dict(self.row, base='2015')
        self.write_pair([first, dict(self.other, base='2020')])
        for action in ('asof', 'last-revision'):
            args = ['ledger', action, self.ledger, '--statistic', 'DEMO_STATISTIC',
                    '--series', 'DEMO_SERIES', '--date', '2027-02-01', '--base', '2015']
            if action == 'last-revision':
                args += ['--period', '1995']
            code, value = invoke(*args, '--json')
            self.assertEqual(code, 0)
            validate_contract(value, value['type'])
            self.assertEqual(self.markers(value), [])
            self.assertEqual(value['selected'], self.canonical(first))

    def test_no_match_and_ambiguous_release_have_no_marker(self):
        for rows in ([dict(self.row, release_date='2028-01-01')],
                     [self.row, self.other, dict(self.row, vintage_id='DEMO_TIED')]):
            self.write_pair(rows)
            for action in ('asof', 'last-revision'):
                value = self.cli(action, [self.ledger], expected=1)
                self.assertFalse(value['found'])
                self.assertIsNone(value['selected'])
                self.assertEqual(self.markers(value), [])

    def test_last_revision_counts_same_version_unknown_end_without_changing_it(self):
        unknown = dict(self.other)
        unknown.pop('revision_end')
        self.write_pair([self.row, unknown])
        value = self.cli('last-revision', [self.ledger])
        self.assertEqual(self.markers(value), [self.marker('line:1;line:2')])
        self.assertEqual([f['code'] for f in value['findings']],
                         ['unknown_revision_end', 'selected_is_one_of_many'])
        self.assertEqual(value['unknown_records'][0]['line'], 2)
        self.assertFalse(value['unknown_records'][0]['blocking'])
        self.assertEqual(value['selected'], self.canonical(self.row))
        self.assertFalse(value['partial'])

    def test_last_revision_counts_same_version_nonoverlapping_record(self):
        self.write_pair([dict(self.other, revision_start='2000'), self.row])
        value = self.cli('last-revision', [self.ledger])
        self.assertEqual(self.markers(value), [self.marker('line:1;line:2')])
        self.assertEqual(value['selected'], self.canonical(self.row))
        self.assertFalse(value['partial'])

    def test_freeze_rephrases_only_the_representative_marker_for_manifest(self):
        self.write_pair()
        value = freeze(self.work, ledger=self.ledger.name, asof='2027-02-01')
        validate_contract(value, 'manifest')
        self.assertEqual(value['schema_version'], 6)
        self.assertEqual(value['exit_code'], 0)
        self.assertEqual(self.markers(value),
                         [self.manifest_marker('vintages.entries:0;line:1;line:2')])
        entry = value['vintages']['entries'][0]
        self.assertEqual(entry['status'], 'selected')
        self.assertEqual(entry['vintage_id'], self.row['vintage_id'])

    def test_cli_freeze_single_and_multiple_records_in_ledger_and_pack(self):
        for count in (1, 2, 3):
            self.work = fixture_directory()
            rows = [self.row, self.other, dict(self.row, change_types=['price_only'])][:count]
            self.write_pair(rows)
            pack = self.pack(rows, f'DEMO_pack_{count}')
            for ledger in (self.ledger, pack):
                with self.subTest(count=count, kind=ledger.name):
                    before = (ledger / 'records.jsonl' if ledger.is_dir() else ledger).read_bytes()
                    value = self.freeze_cli(ledger)
                    expected = ([] if count == 1 else [self.manifest_marker(
                        'vintages.entries:0;' + ';'.join(f'line:{n}' for n in range(1, count + 1)), count)])
                    self.assertEqual(self.markers(value), expected)
                    for mark in self.markers(value):
                        self.assertNotIn('selected', mark['reason'])
                        self.assertNotIn('records', mark['reason'])
                    self.assertEqual((ledger / 'records.jsonl' if ledger.is_dir() else ledger).read_bytes(), before)

    def test_cli_frozen_markers_pass_official_v6_validator_when_available(self):
        validator = official_validator(self)
        self.write_pair()
        pack = self.pack([self.row, self.other])
        for ledger in (self.ledger, pack):
            value = self.freeze_cli(ledger)
            self.assertEqual(self.markers(value),
                             [self.manifest_marker('vintages.entries:0;line:1;line:2')])
            schema = load_schema('manifest', 6)
            validator.check_schema(schema)
            validator(schema, format_checker=make_format_checker()).validate(value)

    def test_freeze_count_ignores_other_ranks_series_and_withdrawals(self):
        self.write_pair([self.row, self.other,
                         dict(self.row, release_date='2026-06-01', revision_start='1980'),
                         dict(self.row, release_seq=0, revision_start='1985'),
                         dict(self.row, statistic='DEMO_OTHER'),
                         dict(self.row, series='DEMO_OTHER'),
                         dict(self.row, release_kind='withdrawal', change_types=[])])
        value = self.freeze_cli(self.ledger)
        self.assertEqual(self.markers(value),
                         [self.manifest_marker('vintages.entries:2;line:1;line:2')])

    def test_freeze_base_filter_counts_only_selected_base(self):
        self.write_pair([self.row, self.other, dict(self.row, base='2020', change_types=['price_only'])])
        code, value = invoke('freeze', self.work, '--output', self.work / 'DEMO_manifest.json',
                             '--asof', '2027-02-01', '--ledger', self.ledger.name,
                             '--base', '', '--json')
        self.assertEqual(code, 0, value)
        self.assertEqual(self.markers(value),
                         [self.manifest_marker('vintages.entries:0;line:1;line:2')])
        validate_manifest(value)

    def test_freeze_ambiguity_reason_keeps_ledger_wording(self):
        self.write_pair([self.row, self.other, dict(self.row, vintage_id='DEMO_TIED')])
        ledger = self.cli('asof', [self.ledger], expected=1)
        value = self.freeze_cli(self.ledger)
        self.assertEqual(self.markers(value), [])
        self.assertEqual(value['findings'], [dict(
            level='continue', code='vintage_ambiguous_release',
            reason='版の記録なし（曖昧）：' + ledger['findings'][0]['reason'],
            where='vintages.entries:0')])

    def test_v4_selection_examples_match_actual_output(self):
        version = project_tool_version()
        for kind in ('asof_result', 'last_revision_result'):
            for suffix in ('_v4', '_multi_v4'):
                name = f'DEMO_{kind}{suffix}.json'
                with self.subTest(example=name):
                    self.work = fixture_directory()
                    expected = json.loads((ROOT / 'datumseal/examples' / name).read_text())
                    inputs = []
                    for index, source in enumerate(expected['sources']):
                        rows = [r for r, owner in zip(expected['records'], expected['record_sources'])
                                if owner == index]
                        inputs.append(self.pack(rows, source['name']) if source['kind'] == 'pack'
                                      else self.write_ledger(source['name'], rows))
                    query = expected['query']
                    args = ['ledger', kind.removesuffix('_result').replace('_', '-'), *inputs,
                            '--statistic', query['statistic'], '--series', query['series'],
                            '--date', query['date']]
                    if query['base'] is not None:
                        args += ['--base', query['base']]
                    if 'period' in query:
                        args += ['--period', query['period']]
                    code, actual = invoke(*args, '--json')
                    self.assertEqual(code, expected['exit_code'])
                    validate_contract(actual, kind)
                    # Re-serialized fabricated inputs have new hashes; all other
                    # output fields must match the bundled examples exactly.
                    for value in (actual, expected):
                        value.pop('generated_at')
                        for source in value['sources']:
                            source.pop('sha256')
                    self.assertEqual(actual, dict(expected, tool_version=version))
