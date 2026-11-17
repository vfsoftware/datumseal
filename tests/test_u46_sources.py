"""Round 2: single-input provenance, preserved rows, and fixed implicit v5."""
import copy
from contextlib import chdir
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from datumseal import freeze, write_manifest
from datumseal.contracts import ContractError, load_schema, validate_contract
from datumseal.registry import REGISTRY, read_document
from datumseal.version import TOOL_VERSION
from datumseal.ledger import asof, last_revision, validate_ledger
from tests.helpers import ROOT, fixture_directory
from tests.test_u46_registry import invoke
from tests.test_u5_jsonschema import make_format_checker


def official_validator(test):
    try:
        from jsonschema import Draft202012Validator
    except ModuleNotFoundError as error:
        if error.name != "jsonschema":
            raise
        test.skipTest("jsonschema is not installed; no download or installation permitted")
    return Draft202012Validator


KINDS = ('ledger_result', 'asof_result', 'last_revision_result')


def demo_row():
    # The invented, unversioned row used by manual 05.
    return dict(statistic='DEMO_STATISTIC', series='DEMO_SERIES', vintage_id='DEMO_V1',
                release_date='2026-07-01', release_kind='annual', revision_start='1990',
                revision_end='open', change_types=['data_update'],
                citation=dict(title='DEMO_source', url='https://example.invalid/demo',
                              locator='DEMO_section', quote='DEMO_update', retrieved='2026-07-02'),
                verification=dict(checked_on='2027-01-10', checked_by='independent_reviewer'))


class SourcesTests(unittest.TestCase):
    def setUp(self):
        self.work = fixture_directory()
        self.path = self.work / 'DEMO_ledger.jsonl'
        self.row = demo_row()
        self.path.write_text(json.dumps(self.row) + '\n', encoding='utf-8')

    def pack(self):
        root = self.work / 'DEMO_pack'
        root.mkdir()
        (root / 'records.jsonl').write_bytes(self.path.read_bytes())
        (root / 'PROVENANCE.md').write_text('DEMO_source; DEMO_compiler; DEMO_disclaimer; DEMO_contact.\n')
        metadata = dict(schema_version=2, tool_version=TOOL_VERSION, pack_version='2027-1',
                        pack_year=2027, pack_seq=1, published_on='2027-01-15', supersedes=None,
                        record_schema='record.v5', statistics=['DEMO_STATISTIC'])
        (root / 'pack.json').write_text(json.dumps(metadata), encoding='utf-8')
        write_manifest(freeze(root, exclude=['manifest.json']), root / 'manifest.json')
        return root

    def cli(self, action, path=None, *, series='DEMO_SERIES', expected=0):
        args = ['ledger', action, path or self.path]
        if action != 'validate':
            args += ['--statistic', 'DEMO_STATISTIC', '--series', series, '--date', '2027-02-01']
        if action == 'last-revision':
            args += ['--period', '1995']
        code, value = invoke(*args, '--json')
        self.assertEqual(code, expected, value)
        return value

    def assert_source(self, value, path, kind):
        self.assertEqual(value['schema_version'], 4)
        hashed = path / 'manifest.json' if kind == 'pack' else path
        self.assertEqual(value['sources'], [dict(kind=kind, name=path.name,
                         sha256=hashlib.sha256(hashed.read_bytes()).hexdigest(),
                         pack_version='2027-1' if kind == 'pack' else None, records=1)])
        self.assertEqual(value['record_sources'], [0] * len(value['records']))
        if value['type'] != 'ledger_result':
            self.assertEqual(value['selected_source'], 0 if value['found'] else None)
        serialized = json.dumps(value)
        self.assertNotIn(str(self.work), serialized)
        self.assertNotIn('/' + 'Users/', serialized)
        self.assertNotIn(self.work.name, serialized)
        validate_contract(value, value['type'])
        official_validator(self)(load_schema(value['type'], 4), format_checker=make_format_checker()).validate(value)

    def test_ledger_all_commands_hash_input_bytes_and_keep_basename(self):
        before = self.path.read_bytes()
        for action in ('validate', 'asof', 'last-revision'):
            with self.subTest(action=action):
                self.assert_source(self.cli(action), self.path, 'ledger')
        self.assertEqual(self.path.read_bytes(), before)

    def test_manual_05_pack_all_commands_hash_manifest_not_payload(self):
        root = self.pack()
        before = {p.name: p.read_bytes() for p in root.iterdir()}
        for action in ('validate', 'asof', 'last-revision'):
            with self.subTest(action=action):
                self.assert_source(self.cli(action, root), root, 'pack')
        self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)

    def test_dot_pack_input_still_reports_only_the_folder_basename(self):
        root = self.pack()
        with chdir(root):
            value = self.cli('asof', path=Path('.'))
        self.assert_source(value, root, 'pack')

    def test_direct_selection_apis_also_return_sources(self):
        for value in (asof(self.path, 'DEMO_STATISTIC', 'DEMO_SERIES', '2027-02-01'),
                      last_revision(self.path, 'DEMO_STATISTIC', 'DEMO_SERIES', '1995', '2027-02-01')):
            self.assert_source(value, self.path, 'ledger')

    def test_no_selection_has_null_source_but_preserves_record_sources(self):
        for path in (self.path, self.pack()):
            for action in ('asof', 'last-revision'):
                value = self.cli(action, path, series='DEMO_ABSENT', expected=1)
                self.assert_source(value, path, 'pack' if path.is_dir() else 'ledger')
                self.assertIsNone(value['selected_source'])

    def test_result_rows_can_be_written_back_to_a_ledger(self):
        for action in ('validate', 'asof', 'last-revision'):
            value = self.cli(action)
            target = self.work / ('DEMO_' + action + '.jsonl')
            target.write_text(''.join(json.dumps(row) + '\n' for row in value['records']))
            result = validate_ledger(target)
            self.assertTrue(result.ok, result.errors)
            self.assertEqual(list(result.records), value['records'])

    def test_pack_tampering_preserves_stop_findings_and_exposes_no_partial_result(self):
        root = self.pack()
        with (root / 'PROVENANCE.md').open('a') as stream:
            stream.write('DEMO_tampered')
        for action in ('validate', 'asof', 'last-revision'):
            value = self.cli(action, root, expected=1)
            self.assertEqual(value['findings'][0]['code'], 'pack_hash_mismatch')
            self.assertEqual(value.get('records', []), [])
            if action == 'validate':
                self.assertEqual(value['sources'], [])
                self.assertEqual(value['record_sources'], [])
            else:
                self.assertEqual(value['type'], 'command_error')
                self.assertNotIn('sources', value)

    def test_missing_ledger_keeps_input_error_without_fabricated_hash(self):
        value = self.cli('validate', self.work / 'DEMO_absent.jsonl', expected=2)
        self.assertEqual(value['findings'][0]['code'], 'file_error')
        self.assertEqual(value['sources'], [])
        self.assertEqual(value['record_sources'], [])

    def test_existing_single_input_fields_match_round_one(self):
        canonical = dict(self.row, schema_version=5, release_seq=1)
        for path in (self.path, self.pack()):
            for action, kind in zip(('validate', 'asof', 'last-revision'), KINDS):
                value = self.cli(action, path)
                for key in ('schema_version', 'generated_at', 'sources', 'record_sources', 'selected_source'):
                    value.pop(key, None)
                expected = dict(type=kind, tool_version=TOOL_VERSION, command='ledger ' + action,
                                exit_code=0, findings=[], records=[canonical])
                if action == 'validate':
                    expected['ok'] = True
                else:
                    expected.update(found=True, selected=canonical,
                        query=dict(statistic='DEMO_STATISTIC', series='DEMO_SERIES', date='2027-02-01', base=None),
                        conditions=dict(release_date_lte='2027-02-01', exclude_release_kinds=['withdrawal'],
                                        maximize=['release_date', 'release_seq'], default_release_seq=1))
                    if action == 'last-revision':
                        expected['query']['period'] = '1995'
                        expected.update(partial=False, unknown_records=[])
                        expected['conditions'].update(range_match='overlap_inclusive_quarters', year_start='Q1',
                            year_end='Q4', open_end='unbounded', unknown_end='stop_if_newer_or_tied_distinct_version')
                self.assertEqual(value, expected)

        # Manual 01's two short rows also retain the pre-sources result body.
        rows = []
        for vintage, release, kind, start, change, quote in (
                ('DEMO_BENCHMARK', '2026-07-01', 'comprehensive', '1990',
                 'reclassification', 'DEMO_1990_onward'),
                ('DEMO_ANNUAL', '2026-08-01', 'annual', '2023',
                 'data_update', 'DEMO_2023_to_2025')):
            rows.append(dict(statistic='DEMO_STATISTIC', series='DEMO_SERIES', vintage_id=vintage,
                             release_date=release, release_kind=kind, revision_start=start,
                             change_types=[change], citation=dict(title='DEMO_notice',
                             url='https://example.invalid/DEMO', locator='DEMO_section',
                             quote=quote, retrieved='2026-08-02')))
        self.path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        canonical_rows = [dict(row, schema_version=5, release_seq=1) for row in rows]
        for action, date, code in (('validate', None, 0), ('asof', '2026-07-01', 0),
                                   ('last-revision', '2026-09-01', 1)):
            args = ['ledger', action, self.path]
            expected = dict(type=action.replace('-', '_') + '_result' if action != 'validate' else 'ledger_result',
                            tool_version=TOOL_VERSION, command='ledger ' + action, exit_code=code,
                            findings=[], records=canonical_rows)
            if action == 'validate':
                expected['ok'] = True
            else:
                args += ['--statistic', 'DEMO_STATISTIC', '--series', 'DEMO_SERIES', '--date', date]
                expected.update(query=dict(statistic='DEMO_STATISTIC', series='DEMO_SERIES', date=date, base=None),
                    found=action == 'asof', selected=canonical_rows[0] if action == 'asof' else None,
                    conditions=dict(release_date_lte=date, exclude_release_kinds=['withdrawal'],
                                    maximize=['release_date', 'release_seq'], default_release_seq=1))
                if action == 'last-revision':
                    args += ['--period', '1995']
                    expected['query']['period'] = '1995'
                    reason = '決められない：revision_end を書けば決まる（一次の文書で確認してください）'
                    expected.update(partial=False, unknown_records=[dict(line=1, record=canonical_rows[0],
                                    blocking=True, reason=reason)])
                    expected['findings'] = [dict(level='stop', code='unknown_revision_end',
                                                reason=reason, where='line:1:revision_end')]
                    expected['conditions'].update(range_match='overlap_inclusive_quarters', year_start='Q1',
                        year_end='Q4', open_end='unbounded', unknown_end='stop_if_newer_or_tied_distinct_version')
            actual_code, value = invoke(*args, '--json')
            self.assertEqual(actual_code, code, value)
            for key in ('schema_version', 'generated_at', 'sources', 'record_sources', 'selected_source'):
                value.pop(key, None)
            self.assertEqual(value, expected)

    def test_implicit_and_canonical_record_version_stay_five_when_current_becomes_six(self):
        registry = dict(REGISTRY)
        registry['revision_record'] = replace(REGISTRY['revision_record'], current=6)
        with patch('datumseal.registry.REGISTRY', registry):
            for version in (None, 3, 5):
                row = copy.deepcopy(self.row)
                if version is not None:
                    row['schema_version'] = version
                if version == 3:
                    row.update(type='revision_record', tool_version=TOOL_VERSION,
                               generated_at='2026-11-15T00:00:00Z', command='ledger validate',
                               exit_code=0, findings=[])
                    row['release_kind'] = '年次改定'
                    row['change_types'] = ['数値の更新']
                    row.pop('verification')
                self.path.write_text(json.dumps(row) + '\n')
                result = validate_ledger(self.path)
                self.assertTrue(result.ok, result.errors)
                self.assertEqual(result.input_versions, (version or 5,))
                self.assertEqual(result.records[0]['schema_version'], 5)

    def test_implicit_v5_schema_diagnostic_does_not_follow_current_six(self):
        registry = dict(REGISTRY)
        registry['revision_record'] = replace(REGISTRY['revision_record'], current=6)
        row = dict(self.row, findings=[dict(level='DEMO_bad', code='DEMO_code',
                                           reason='DEMO_reason', where='DEMO_field')])
        self.path.write_text(json.dumps(row) + '\n')
        with patch('datumseal.registry.REGISTRY', registry):
            result = validate_ledger(self.path)
        self.assertEqual(result.errors[0].code, 'invalid_record')
        self.assertIn('v5', result.errors[0].reason)


class SourceSchemaTests(unittest.TestCase):
    def example(self, kind, version=4):
        return json.loads((ROOT / 'datumseal/examples' / f'DEMO_{kind}_v{version}.json').read_text())

    def test_current_defaults_and_readable_v1_to_v4(self):
        from datumseal.envelope import envelope
        for kind in KINDS:
            self.assertEqual(REGISTRY[kind].current, 4)
            self.assertEqual(REGISTRY[kind].readable, (1, 2, 3, 4))
            self.assertEqual(envelope(kind, 'DEMO_command')['schema_version'], 4)

    def test_v4_examples_pass_both_validators(self):
        for kind in KINDS:
            value = self.example(kind)
            validate_contract(value, kind)
            official_validator(self)(load_schema(kind, 4), format_checker=make_format_checker()).validate(value)

    def test_v3_document_entry_remains_readable_and_unchanged(self):
        for kind in KINDS:
            path = ROOT / 'datumseal/examples' / f'DEMO_{kind}_v3.json'
            before = path.read_bytes()
            value, notes = read_document(path, kind)
            self.assertEqual(value, json.loads(before))
            self.assertEqual(notes[0]['code'], 'old_schema_version')
            self.assertEqual(path.read_bytes(), before)

    def test_bad_sources_and_indices_rejected_by_both_validators(self):
        for kind in KINDS:
            original = self.example(kind)
            bad_values = []
            missing = copy.deepcopy(original)
            del missing['sources']
            bad_values.append(missing)
            for field, invalid in (('kind', 'DEMO_unknown'), ('name', '/DEMO_parent/DEMO_ledger.jsonl'),
                                   ('name', 'DEMO_parent\\DEMO_ledger.jsonl'), ('sha256', 'DEMO_invalid'),
                                   ('records', -1), ('records', True), ('pack_version', 'DEMO_not_for_ledger')):
                bad = copy.deepcopy(original)
                bad['sources'][0][field] = invalid
                bad_values.append(bad)
            for invalid in (-1, True):
                bad = copy.deepcopy(original)
                bad['record_sources'][0] = invalid
                bad_values.append(bad)
                if kind != 'ledger_result':
                    bad = copy.deepcopy(original)
                    bad['selected_source'] = invalid
                    bad_values.append(bad)
            for bad in bad_values:
                with self.subTest(kind=kind, bad=bad):
                    with self.assertRaises(ContractError):
                        validate_contract(bad, kind)
                    self.assertFalse(official_validator(self)(load_schema(kind, 4)).is_valid(bad))

    def test_positive_out_of_range_indices_rejected_by_product_validator(self):
        # Cross-array bounds are not expressible in standard JSON Schema.
        for kind in KINDS:
            for field in ('record_sources', 'selected_source') if kind != 'ledger_result' else ('record_sources',):
                bad = self.example(kind)
                bad[field] = [1] * len(bad['records']) if field == 'record_sources' else 1
                with self.subTest(kind=kind, field=field), self.assertRaises(ContractError):
                    validate_contract(bad, kind)
                self.assertTrue(official_validator(self)(load_schema(kind, 4)).is_valid(bad))

    def test_record_sources_length_mismatch_rejected_by_product_validator(self):
        # JSON Schema cannot compare the lengths of two arrays, so the length
        # equality is a product-side check (validate_contract); the official
        # validator only checks structure and is not expected to reject this.
        for kind in KINDS:
            for change in (-1, 1):
                bad = self.example(kind)
                if change < 0:
                    bad['record_sources'].pop()
                else:
                    bad['record_sources'].append(0)
                with self.subTest(kind=kind, change=change):
                    with self.assertRaises(ContractError):
                        validate_contract(bad, kind)
