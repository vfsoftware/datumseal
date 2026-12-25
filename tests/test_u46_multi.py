"""Round 3: ordered mixed sources, explicit conflict choice, and provenance."""
import copy
from contextlib import chdir
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from datumseal import freeze, write_manifest
from datumseal.contracts import ContractError, load_schema, validate_contract
from datumseal.version import TOOL_VERSION
from tests.helpers import ROOT, fixture_directory
from tests.test_u46_registry import invoke
from tests.test_u46_sources import demo_row, official_validator


class MultiSourcesTests(unittest.TestCase):
    def setUp(self):
        self.work = fixture_directory()
        self.row = demo_row()
        self.ledger = self.write_ledger('DEMO_user.jsonl', [self.row])

    def write_ledger(self, name, rows):
        path = self.work / name
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        return path

    def pack(self, rows, name='DEMO_pack'):
        root = self.work / name
        root.mkdir()
        (root / 'records.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        (root / 'PROVENANCE.md').write_text('DEMO_notice\n', encoding='utf-8')
        metadata = dict(schema_version=2, tool_version=TOOL_VERSION, pack_version='2027-1',
                        pack_year=2027, pack_seq=1, published_on='2027-01-15', supersedes=None,
                        record_schema='record.v5', statistics=['DEMO_STATISTIC'])
        (root / 'pack.json').write_text(json.dumps(metadata), encoding='utf-8')
        write_manifest(freeze(root, exclude=['manifest.json']), root / 'manifest.json')
        return root

    def cli(self, action, inputs, *, prefer=None, expected=0):
        args = ['ledger', action, *inputs]
        if action != 'validate':
            args += ['--statistic', 'DEMO_STATISTIC', '--series', 'DEMO_SERIES', '--date', '2027-02-01']
        if action == 'last-revision':
            args += ['--period', '1995']
        if prefer is not None:
            args += ['--prefer', prefer]
        code, value = invoke(*args, '--json')
        self.assertEqual(code, expected, value)
        validate_contract(value, value['type'])
        serialized = json.dumps(value)
        self.assertNotIn(str(self.work), serialized)
        self.assertNotIn('/' + 'Users/', serialized)
        return value

    def conflict_pack(self):
        changed = copy.deepcopy(self.row)
        changed['citation']['quote'] = 'DEMO_different'
        return self.pack([changed])

    def test_conflict_stops_all_commands_without_partial_records(self):
        pack = self.conflict_pack()
        for action in ('validate', 'asof', 'last-revision'):
            with self.subTest(action=action):
                value = self.cli(action, [self.ledger, pack], expected=1)
                issue = next(f for f in value['findings'] if f['code'] == 'source_conflict')
                self.assertEqual(issue['level'], 'stop')
                for field in ('where', 'reason'):
                    for key in ('DEMO_STATISTIC', 'DEMO_SERIES', 'DEMO_V1', 'data_update', '1990'):
                        self.assertIn(key, issue[field])
                if action == 'validate':
                    self.assertEqual(value['type'], 'ledger_result')
                    self.assertFalse(value['ok'])
                    self.assertEqual(value['records'], [])
                    self.assertEqual(value['sources'], [])
                else:
                    self.assertEqual(value['type'], 'command_error')
                    self.assertNotIn('records', value)

    def test_prefer_each_input_selects_its_row_and_source_for_all_commands(self):
        pack = self.conflict_pack()
        for action in ('validate', 'asof', 'last-revision'):
            for preferred, index, quote in ((self.ledger, 0, 'DEMO_update'), (pack, 1, 'DEMO_different')):
                with self.subTest(action=action, index=index):
                    value = self.cli(action, [self.ledger, pack], prefer=preferred)
                    self.assertEqual(len(value['records']), 1)
                    self.assertEqual(value['records'][0]['citation']['quote'], quote)
                    self.assertEqual(value['record_sources'], [index])
                    self.assertEqual([s['records'] for s in value['sources']], [int(index == 0), int(index == 1)])
                    self.assertEqual([s['name'] for s in value['sources']], ['DEMO_user.jsonl', 'DEMO_pack'])
                    self.assertEqual([s['kind'] for s in value['sources']], ['ledger', 'pack'])
                    self.assertIn(dict(level='continue', code='source_preferred'),
                                  [dict(level=f['level'], code=f['code']) for f in value['findings']])
                    if action != 'validate':
                        self.assertEqual(value['selected_source'], index)

    def test_prefer_matches_original_argument_spelling_only(self):
        self.conflict_pack()
        with chdir(self.work):
            for preferred in ('./DEMO_pack', 'DEMO_pack/', 'DEMO_other'):
                for action in ('validate', 'asof', 'last-revision'):
                    value = self.cli(action, ['DEMO_user.jsonl', 'DEMO_pack'], prefer=preferred, expected=2)
                    self.assertEqual(value['type'], 'command_error')
                    self.assertEqual(value['findings'][0]['code'], 'usage_error')
            self.cli('validate', ['DEMO_user.jsonl', './DEMO_pack'], prefer='./DEMO_pack')
            self.cli('validate', ['DEMO_user.jsonl', 'DEMO_pack/'], prefer='DEMO_pack/')

    def test_duplicate_identical_keeps_first_source_even_when_other_is_preferred(self):
        # Explicit v5 and implicit release_seq normalize to exactly the same row.
        pack = self.pack([dict(self.row, schema_version=5, release_seq=1)])
        for inputs in ([self.ledger, pack], [pack, self.ledger]):
            for action in ('validate', 'asof', 'last-revision'):
                value = self.cli(action, inputs, prefer=inputs[1])
                self.assertEqual(len(value['records']), 1)
                self.assertEqual(value['record_sources'], [0])
                self.assertEqual([s['records'] for s in value['sources']], [1, 0])
                self.assertEqual([f['code'] for f in value['findings']], ['duplicate_identical'])
                self.assertEqual(value['findings'][0]['level'], 'continue')

    def test_same_vintage_different_change_types_are_distinct_keys(self):
        other = dict(self.row, change_types=['seasonal_adjustment'])
        pack = self.pack([other])
        for action in ('validate', 'asof', 'last-revision'):
            value = self.cli(action, [self.ledger, pack])
            self.assertEqual(len(value['records']), 2)
            self.assertEqual(value['record_sources'], [0, 1])
            expected = [] if action == 'validate' else [dict(
                level='continue', code='selected_is_one_of_many',
                reason='selected と同じ版の記録は 2 件あります（statistic・series・release_date・release_seq・vintage_id・base が一致、withdrawal を除く）。'
                       'selected はそのうちの1件です。last-revision では対象期に重なる候補の先頭で、件数は対象期外も含みます。',
                where='source:0;line:1;source:1;line:1')]
            self.assertEqual(value['findings'], expected)

    def test_both_inputs_can_contain_two_change_types_for_the_same_vintage(self):
        other = dict(self.row, change_types=['seasonal_adjustment'])
        self.ledger.write_text(''.join(json.dumps(row) + '\n' for row in (self.row, other)))
        pack = self.pack([self.row, other])
        for action in ('validate', 'asof', 'last-revision'):
            value = self.cli(action, [self.ledger, pack])
            self.assertEqual(len(value['records']), 2)
            self.assertEqual(value['record_sources'], [0, 0])
            self.assertEqual([s['records'] for s in value['sources']], [2, 0])
            expected = ['duplicate_identical', 'duplicate_identical']
            if action != 'validate':
                expected.append('selected_is_one_of_many')
            self.assertEqual([f['code'] for f in value['findings']], expected)

    def test_base_only_difference_remains_a_conflict(self):
        first = dict(self.row, base='2020')
        self.ledger.write_text(json.dumps(first) + '\n')
        pack = self.pack([dict(self.row, base='2015')])
        value = self.cli('validate', [self.ledger, pack], expected=1)
        self.assertEqual(value['findings'][0]['code'], 'source_conflict')

    def test_prefer_without_conflict_does_not_change_result(self):
        pack = self.pack([dict(self.row, vintage_id='DEMO_V2', release_date='2026-08-01')])
        for action in ('validate', 'asof', 'last-revision'):
            plain = self.cli(action, [self.ledger, pack])
            preferred = self.cli(action, [self.ledger, pack], prefer=pack)
            for value in (plain, preferred):
                value.pop('generated_at')
            self.assertEqual(plain, preferred)
            if action != 'validate':
                self.assertEqual(plain['selected_source'], 1)

    def test_bad_pack_withholds_already_validated_ledger(self):
        pack = self.pack([self.row])
        # Corrupt one frozen SHA digit while keeping JSON and the inventory intact.
        path = pack / 'manifest.json'
        manifest = json.loads(path.read_text())
        manifest['files'][0]['sha256'] = '0' * 64
        from datumseal.manifest import _digest
        manifest['manifest_sha256'] = _digest(manifest)
        path.write_text(json.dumps(manifest))
        for inputs in ([self.ledger, pack], [pack, self.ledger]):
            value = self.cli('validate', inputs, expected=1)
            self.assertEqual(value['findings'][0]['code'], 'pack_hash_mismatch')
            self.assertTrue(value['findings'][0]['where'].startswith(f'source:{inputs.index(pack)};'))
            self.assertEqual(value['records'], [])
            self.assertEqual(value['sources'], [])

    def test_one_character_manifest_tamper_stops_all_commands(self):
        pack = self.pack([self.row])
        path = pack / 'manifest.json'
        text = path.read_text()
        manifest = json.loads(text)
        digest = manifest['manifest_sha256']
        changed = ('1' if digest[0] == '0' else '0') + digest[1:]
        path.write_text(text.replace(digest, changed, 1))
        for action in ('validate', 'asof', 'last-revision'):
            value = self.cli(action, [self.ledger, pack], expected=1)
            self.assertEqual(value['findings'][0]['code'], 'pack_manifest')
            self.assertFalse(value.get('records'))

    def test_pack_only_inputs_and_no_selection_keep_all_source_indices(self):
        first = self.pack([self.row])
        second = self.pack([dict(self.row, vintage_id='DEMO_V2', release_date='2026-08-01')], 'DEMO_pack2')
        value = self.cli('asof', [first, second])
        self.assertEqual([s['kind'] for s in value['sources']], ['pack', 'pack'])
        self.assertEqual(value['record_sources'], [0, 1])
        self.assertEqual(value['selected_source'], 1)
        code, missing = invoke('ledger', 'asof', first, second, '--statistic', 'DEMO_STATISTIC',
                               '--series', 'DEMO_absent', '--date', '2027-02-01', '--json')
        self.assertEqual(code, 1)
        self.assertIsNone(missing['selected_source'])
        self.assertEqual(missing['record_sources'], [0, 1])
        validate_contract(missing, 'asof_result')

    def test_public_pack_validator_still_returns_records_path(self):
        from datumseal.ledger.pack import validate_pack
        pack = self.pack([self.row])
        self.assertEqual(validate_pack(pack), pack / 'records.jsonl')

    def test_asof_returns_first_invalid_input_code_and_never_reads_later_input(self):
        duplicate = self.write_ledger('DEMO_duplicate.jsonl', [self.row, self.row])
        pack = self.pack([self.row])
        (pack / 'PROVENANCE.md').write_text('DEMO_changed\n')
        for inputs, code, issue in (([duplicate, pack], 2, 'duplicate_record'),
                                     ([pack, duplicate], 1, 'pack_hash_mismatch')):
            later = inputs[1]
            original_open = Path.open
            original_iterdir = Path.iterdir
            def guarded_open(path, *args, **kwargs):
                if path == later or later in path.parents:
                    raise AssertionError('DEMO_later_input_was_read')
                return original_open(path, *args, **kwargs)
            def guarded_iterdir(path):
                if path == later:
                    raise AssertionError('DEMO_later_input_was_inspected')
                return original_iterdir(path)
            with patch.object(Path, 'open', guarded_open), patch.object(Path, 'iterdir', guarded_iterdir):
                value = self.cli('asof', inputs, expected=code)
            self.assertEqual(value['type'], 'command_error')
            self.assertEqual(value['findings'][0]['code'], issue)
            self.assertTrue(value['findings'][0]['where'].startswith('source:0;'))
            self.assertIn('source:0;', value['error'])

    def test_three_sources_can_prefer_last_and_keep_nonconflicting_rows(self):
        pack = self.conflict_pack()
        last = self.write_ledger('DEMO_last.jsonl', [dict(self.row, release_seq=2),
                                  dict(self.row, vintage_id='DEMO_extra', release_date='2026-08-01')])
        value = self.cli('validate', [self.ledger, pack, last], prefer=last)
        self.assertEqual(value['record_sources'], [2, 2])
        self.assertEqual([s['records'] for s in value['sources']], [0, 0, 2])
        self.assertEqual(value['records'][0]['release_seq'], 2)
        unrelated = self.write_ledger('DEMO_unrelated.jsonl', [dict(self.row, vintage_id='DEMO_other')])
        stopped = self.cli('validate', [self.ledger, pack, unrelated], prefer=unrelated, expected=1)
        self.assertEqual(stopped['findings'][0]['code'], 'source_conflict')

    def test_identical_arguments_are_valid_sources_with_first_ownership(self):
        value = self.cli('validate', [self.ledger, self.ledger], prefer=self.ledger)
        self.assertEqual(len(value['sources']), 2)
        self.assertEqual(value['record_sources'], [0])
        self.assertEqual([s['records'] for s in value['sources']], [1, 0])

    def test_failed_initial_read_stops_without_retrying_a_changed_input(self):
        original = Path.open
        attempts = 0

        def fail_first_read(path, *args, **kwargs):
            nonlocal attempts
            if path == self.ledger:
                attempts += 1
                if attempts == 1:
                    raise OSError('DEMO_initial_read_failed')
            return original(path, *args, **kwargs)
        # The real file remains readable: retrying validation would read another
        # snapshot instead of respecting the failure at the input boundary.
        with patch.object(Path, 'open', fail_first_read):
            value = self.cli('validate', [self.ledger], expected=2)
        self.assertEqual(attempts, 1)
        self.assertEqual(value['findings'][0]['code'], 'file_error')
        self.assertEqual(value['sources'], [])

    def test_ledger_hash_uses_validated_snapshot_if_file_changes_during_validation(self):
        expected_hash = hashlib.sha256(self.ledger.read_bytes()).hexdigest()
        from datumseal.ledger.ledger import validate_ledger
        def validate_then_replace(*args, **kwargs):
            result = validate_ledger(*args, **kwargs)
            self.ledger.write_text('DEMO_changed_after_validation')
            return result
        with patch('datumseal.ledger.sources.validate_ledger', validate_then_replace):
            value = self.cli('validate', [self.ledger])
        self.assertEqual(value['sources'][0]['sha256'], expected_hash)
        self.assertEqual(value['records'][0]['vintage_id'], 'DEMO_V1')

    def test_pack_hash_and_version_are_from_verified_bytes_without_reopening(self):
        pack = self.pack([self.row])
        manifest_path, metadata_path = pack / 'manifest.json', pack / 'pack.json'
        expected_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        import datumseal
        original_compare = datumseal.compare
        def compare_then_replace(*args, **kwargs):
            report = original_compare(*args, **kwargs)
            manifest_path.write_text('DEMO_changed_after_comparison')
            return report
        original_validate = validate_contract
        def validate_then_replace(value, kind):
            original_validate(value, kind)
            if kind == 'record_pack':
                metadata_path.write_text('DEMO_changed_after_validation')
        with patch('datumseal.compare', compare_then_replace), \
             patch('datumseal.ledger.pack.validate_contract', validate_then_replace):
            value = self.cli('validate', [self.ledger, pack])
        self.assertEqual(value['sources'][1]['sha256'], expected_hash)
        self.assertEqual(value['sources'][1]['pack_version'], '2027-1')


class MultiContractTests(unittest.TestCase):
    def value(self, kind):
        value = json.loads((ROOT / 'datumseal/examples' / f'DEMO_{kind}_v4.json').read_text())
        value['records'] = value['records'][:1]
        value['sources'] = [dict(value['sources'][0], records=0), dict(value['sources'][0], records=1)]
        value['record_sources'] = [1]
        if kind != 'ledger_result':
            value['selected_source'] = 1
        return value

    def test_single_source_count_mismatch_is_rejected_by_product(self):
        for kind in ('ledger_result', 'asof_result', 'last_revision_result'):
            bad = json.loads((ROOT / 'datumseal/examples' / f'DEMO_{kind}_v4.json').read_text())
            bad['sources'][0]['records'] = 99
            with self.subTest(kind=kind), self.assertRaises(ContractError):
                validate_contract(bad, kind)

    def test_multi_v4_passes_product_validator(self):
        for kind in ('ledger_result', 'asof_result', 'last_revision_result'):
            validate_contract(self.value(kind), kind)

    def test_multi_v4_passes_official_validator_when_available(self):
        validator = official_validator(self)
        for kind in ('ledger_result', 'asof_result', 'last_revision_result'):
            validator(load_schema(kind, 4)).validate(self.value(kind))

    def test_out_of_range_indices_are_rejected_by_product(self):
        for kind in ('ledger_result', 'asof_result', 'last_revision_result'):
            for field in ('record_sources', 'selected_source') if kind != 'ledger_result' else ('record_sources',):
                bad = self.value(kind)
                bad[field] = [2] if field == 'record_sources' else 2
                with self.subTest(kind=kind, field=field), self.assertRaises(ContractError):
                    validate_contract(bad, kind)

    def test_source_counts_are_rejected_by_product(self):
        for kind in ('ledger_result', 'asof_result', 'last_revision_result'):
            for index in (0, 1):
                bad = self.value(kind)
                bad['sources'][index]['records'] += 1
                with self.subTest(kind=kind, index=index), self.assertRaises(ContractError):
                    validate_contract(bad, kind)

    def test_official_schema_cannot_reject_cross_array_ranges_or_counts(self):
        # Standard JSON Schema checks structure, not index bounds relative to
        # another array or per-source counts. validate_contract owns those gates.
        validator = official_validator(self)
        for kind in ('ledger_result', 'asof_result', 'last_revision_result'):
            for field in ('record_sources', 'selected_source', 'counts'):
                if kind == 'ledger_result' and field == 'selected_source':
                    continue
                bad = self.value(kind)
                if field == 'counts':
                    bad['sources'][0]['records'] = 99
                else:
                    bad[field] = [2] if field == 'record_sources' else 2
                self.assertTrue(validator(load_schema(kind, 4)).is_valid(bad))

    def test_stopped_empty_sources_remain_structurally_valid(self):
        value = self.value('ledger_result')
        value.update(ok=False, exit_code=1, records=[], sources=[], record_sources=[])
        validate_contract(value, 'ledger_result')
