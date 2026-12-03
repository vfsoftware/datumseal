"""U-04: fabricated ledger → freeze → verify / seen, no external services."""
import copy
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import datumseal.ledger
from datumseal import freeze, compare, load_manifest
from datumseal.cli import main
from datumseal.contracts import validate_contract, ContractError, load_schema
from datumseal.manifest import ManifestError, _digest, validate_manifest
from datumseal.seen import append_seen, load_seen
from tests.helpers import project_tool_version
from tests.test_a1_unicode import seal_fixture
from tests.test_ledger import record
from tests.test_u5_jsonschema import Draft202012Validator, make_format_checker

ROOT = Path(__file__).resolve().parents[1]


class VintageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='.u4-test-', dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.root = self.work / 'DEMO_root'
        self.root.mkdir()
        (self.root / 'DEMO_plan.md').write_text('DEMO_plan', encoding='utf-8')
        self.ledger = self.root / 'DEMO_ledger.jsonl'
        self.write(record())

    def write(self, *rows):
        self.ledger.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    def freeze(self, **kwargs):
        return freeze(self.root, asof='2026-09-01', ledger='DEMO_ledger.jsonl', **kwargs)

    def cli(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main([str(a) for a in args] + ['--json'])
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        value = json.loads(output.getvalue())
        from datumseal.seen_contracts import validate_contract as check
        check(value, value['type'])
        self.assertEqual(code, value['exit_code'])
        return code, value

    def test_freeze_calls_public_asof_and_hashes_ledger(self):
        self.write(record(), record(vintage_id='DEMO_V2', release_date='2026-08-01'))
        with patch('datumseal.ledger.asof', wraps=datumseal.ledger.asof) as api:
            value = self.freeze()
        api.assert_called_once()
        held_path = api.call_args.args[0]
        self.assertEqual(held_path.parent, Path('/dev/fd'))
        self.assertTrue(held_path.name.isdigit())
        self.assertEqual(api.call_args.args[1:], ('DEMO_STATISTIC', 'DEMO_SERIES', '2026-09-01'))
        self.assertEqual(api.call_args.kwargs, {'base': None})
        self.assertEqual(value['schema_version'], 6)
        marks = value['vintages']
        self.assertEqual(marks['asof'], '2026-09-01')
        self.assertEqual(marks['ledger']['sha256'], hashlib.sha256(self.ledger.read_bytes()).hexdigest())
        entry = marks['entries'][0]
        self.assertEqual((entry['vintage_id'], entry['release_date'], entry['release_seq'], entry['base']),
                         ('DEMO_V2', '2026-08-01', 1, '2020年基準'))
        self.assertEqual(entry['status'], 'selected')
        self.assertEqual(next(f['role'] for f in value['files'] if f['path'] == self.ledger.name), 'data')
        validate_manifest(value)

    def test_missing_future_withdrawn_and_ambiguous_continue(self):
        self.write(record(series='DEMO_FUTURE', release_date='2026-10-01'),
                   record(series='DEMO_WITHDRAWN', release_kind='取り下げ', change_types=[]),
                   record(), record(vintage_id='DEMO_TIE'))
        value = self.freeze(vintage_series=[('DEMO_STATISTIC', 'DEMO_ABSENT')])
        entries = {e['series']: e for e in value['vintages']['entries']}
        self.assertEqual(len(entries), 4)
        for entry in entries.values():
            self.assertEqual(entry['status'], 'unrecorded')
            self.assertIsNone(entry['vintage_id'])
            self.assertTrue(entry['reason'])
        self.assertEqual(entries['DEMO_SERIES']['code'], 'ambiguous_release')
        self.assertEqual(entries['DEMO_ABSENT']['code'], 'no_match')
        self.assertEqual(value['exit_code'], 0)
        self.assertTrue(all(f['level'] == 'continue' for f in value['findings']))

    def test_sequence_base_and_withdrawal_are_asof_decisions(self):
        self.write(record(base='2015年基準'), record(vintage_id='DEMO_V2', release_seq=2),
                   record(vintage_id='DEMO_WITHDRAWN', release_date='2026-08-01',
                          release_kind='取り下げ', change_types=[]))
        for base in (None, '', '2015年基準', 'DEMO_MISSING'):
            expected = datumseal.ledger.asof(self.ledger, 'DEMO_STATISTIC', 'DEMO_SERIES', '2026-09-01', base=base)
            entry = self.freeze(base=base)['vintages']['entries'][0]
            self.assertEqual(entry['vintage_id'], expected['selected']['vintage_id'] if expected['found'] else None)

    def test_cli_success_and_invalid_inputs_do_not_write_output(self):
        output = self.work / 'DEMO_manifest.json'
        code, value = self.cli('freeze', self.root, '--output', output, '--asof', '2026-09-01',
                               '--ledger', self.ledger.name, '--vintage-series', 'DEMO_STATISTIC', 'DEMO_MISSING')
        self.assertEqual(code, 0)
        self.assertEqual(load_manifest(output), value)
        for flags in (['--asof', '2026-02-30', '--ledger', self.ledger.name],
                      ['--asof', '2026-09-01'], ['--ledger', self.ledger.name],
                      ['--asof', '2026-09-01', '--ledger', 'DEMO_missing.jsonl']):
            code, value = self.cli('freeze', self.root, '--output', self.work / 'DEMO_bad.json', *flags)
            self.assertEqual(code, 2)
            self.assertFalse((self.work / 'DEMO_bad.json').exists())
        self.ledger.write_text('{broken\n', encoding='utf-8')
        code, _ = self.cli('freeze', self.root, '--output', self.work / 'DEMO_bad.json',
                           '--asof', '2026-09-01', '--ledger', self.ledger.name)
        self.assertEqual(code, 2)

    def test_empty_ledger_and_invalid_date_are_refused(self):
        self.write()
        with self.assertRaises(ManifestError):
            self.freeze()
        with self.assertRaises(ManifestError):
            freeze(self.root, asof='2026-02-30', ledger=self.ledger.name)

    def test_verify_marks_changed_missing_and_moved_ledger(self):
        value = self.freeze()
        self.assertEqual(compare(value, self.root)['exit_code'], 0)
        original = self.ledger.read_bytes()
        self.ledger.write_bytes(original + b'\n')
        result = compare(value, self.root)
        self.assertEqual(result['exit_code'], 1)
        self.assertIn('vintage_ledger_changed', [f['code'] for f in result['findings']])
        self.ledger.write_bytes(original)
        self.ledger.rename(self.root / 'DEMO_moved.jsonl')
        result = compare(value, self.root)
        self.assertEqual(result['exit_code'], 1)
        self.assertFalse(result['content_matches'])
        self.assertIn('vintage_ledger_missing', [f['code'] for f in result['findings']])

    def test_ledger_cannot_be_ignored_excluded_or_escape_root(self):
        for options in ({'ignore': ['*.jsonl']}, {'exclude': [self.ledger.name]},
                        {'ledger': '../DEMO_escape.jsonl'}):
            args = dict(asof='2026-09-01', ledger=self.ledger.name)
            args.update(options)
            with self.assertRaises(ManifestError):
                freeze(self.root, **args)
        self.assertEqual(next(f['role'] for f in self.freeze(documents=[self.ledger.name])['files']
                              if f['path'] == self.ledger.name), 'document')

    def test_manifest_corrupt_vintages_fail_schema_and_integrity_checks(self):
        value = self.freeze()
        schema = load_schema('manifest', 6)
        changes = [('vintage_id', 3), ('release_seq', True), ('release_date', '2026-02-30'),
                   ('status', 'DEMO_UNKNOWN'), ('base', None), ('reason', ''), ('vintage_id', None)]
        for field, bad_value in changes:
            bad = copy.deepcopy(value)
            bad['vintages']['entries'][0][field] = bad_value
            with self.subTest(field=field, value=bad_value):
                with self.assertRaises(ContractError):
                    validate_contract(bad, 'manifest')
                if Draft202012Validator:
                    self.assertFalse(Draft202012Validator(schema, format_checker=make_format_checker()).is_valid(bad))
        bad = copy.deepcopy(value)
        bad['vintages']['ledger']['sha256'] = '0' * 64
        bad['manifest_sha256'] = _digest(bad)
        with self.assertRaises(ManifestError):
            validate_manifest(bad)
        bad = copy.deepcopy(value)
        bad['vintages']['entries'].append(copy.deepcopy(bad['vintages']['entries'][0]))
        bad['manifest_sha256'] = _digest(bad)
        with self.assertRaises(ManifestError):
            validate_manifest(bad)

    def test_seen_mismatch_is_marked_without_rewriting_old_chain(self):
        value = self.freeze()
        manifest = self.work / 'DEMO_manifest.json'
        manifest.write_text(json.dumps(value), encoding='utf-8')
        log = self.work / 'DEMO_seen.jsonl'
        append_seen(log, [dict(series='DEMO_SERIES', period='2026', who='DEMO_READER',
                              seen_at='2026-01-01T00:00:00Z', read_tool='DEMO_TOOL', source='manual',
                              vintage_id='DEMO_OTHER'),
                          dict(series='DEMO_SERIES', period='2026', who='DEMO_READER',
                              seen_at=None, read_tool='DEMO_TOOL', source='manual')])
        original = log.read_bytes()
        _, result = self.cli('seen', 'check', log, '--manifest', manifest)
        marks = [f for f in result['findings'] if f['code'] == 'vintage_mismatch']
        self.assertEqual(len(marks), 1)
        self.assertIn('line:1', marks[0]['where'])
        self.assertEqual(log.read_bytes(), original)
        self.assertEqual(len(load_seen(log)), 2)
        old = ROOT / 'datumseal/examples/DEMO_seen_log.jsonl'
        self.assertEqual(len(load_seen(old)), 2)

    def test_legacy_manifests_remain_readable(self):
        for filename in ('manifest.json', 'DEMO_manifest.json'):
            value = load_manifest(ROOT / 'datumseal/examples' / filename)
            self.assertNotIn('vintages', value)

class VintageBoundaryTests(unittest.TestCase):
    setUp = VintageTests.setUp
    write = VintageTests.write
    freeze = VintageTests.freeze
    cli = VintageTests.cli

    def test_fifo_swap_cannot_block_public_asof(self):
        public = datumseal.ledger.asof
        def swapped(*args, **kwargs):
            self.ledger.rename(self.root / 'DEMO_original.jsonl')
            os.mkfifo(self.ledger)
            return public(*args, **kwargs)
        with patch('datumseal.ledger.asof', side_effect=swapped), self.assertRaises(ManifestError):
            self.freeze()

    def test_real_cli_process_freezes_and_verifies_vintage_links(self):
        manifest = self.work / 'DEMO_manifest.json'
        def run(*args):
            process = subprocess.run([sys.executable, '-B', '-m', 'datumseal', *map(str, args), '--json'],
                                     cwd=ROOT, capture_output=True, text=True, timeout=10,
                                     env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
            value = json.loads(process.stdout)
            self.assertEqual(len(process.stdout.splitlines()), 1)
            validate_contract(value, value['type'])
            self.assertEqual(process.returncode, value['exit_code'])
            return process.returncode, value
        code, frozen = run('freeze', self.root, '--output', manifest, '--asof', '2026-09-01',
                           '--ledger', self.ledger.name, '--vintage-series', 'DEMO_STATISTIC', 'DEMO_ABSENT')
        self.assertEqual(code, 0)
        self.assertIn('vintage_no_match', [f['code'] for f in frozen['findings']])
        self.assertEqual(run('verify', manifest, self.root)[0], 0)
        self.write(record(vintage_id='DEMO_CHANGED'))
        self.assertEqual(run('verify', manifest, self.root)[0], 1)
        self.assertEqual(run('freeze', self.root, '--output', self.work / 'DEMO_bad.json',
                             '--asof', '2026-02-30', '--ledger', self.ledger.name)[0], 2)

    def test_asof_reopen_cannot_follow_swapped_ledger_to_another_file(self):
        outside = self.work / 'DEMO_outside.jsonl'
        outside.write_text('{DEMO_invalid}\n', encoding='utf-8')
        public = datumseal.ledger.asof
        opened_outside = []
        original_open = Path.open
        def observe(path, *args, **kwargs):
            if path.resolve() == outside.resolve():
                opened_outside.append(path)
            return original_open(path, *args, **kwargs)
        def swapped(*args, **kwargs):
            self.ledger.rename(self.root / 'DEMO_original.jsonl')
            self.ledger.symlink_to(outside)
            return public(*args, **kwargs)
        with patch('datumseal.ledger.asof', side_effect=swapped), patch.object(Path, 'open', observe):
            with self.assertRaises((ManifestError, OSError)):
                self.freeze()
        self.assertEqual(opened_outside, [], 'public asof must read the held file, not the swapped path')

    def test_v5_example_reproduces_from_fabricated_ledger(self):
        examples = ROOT / 'datumseal/examples'
        self.ledger.write_bytes((examples / 'DEMO_vintage_ledger.jsonl').read_bytes())
        (self.root / 'DEMO_plan.md').write_text('DEMO_plan\n', encoding='utf-8')
        value = self.freeze(documents=['DEMO_plan.md'], vintage_series=[('DEMO_STATISTIC', 'DEMO_ABSENT')])
        version = project_tool_version()
        self.assertEqual(value['manifest_sha256'], seal_fixture(dict(value))['manifest_sha256'])
        value['created_at'] = value['generated_at'] = '2026-11-11T00:00:00Z'
        value['manifest_sha256'] = _digest(value)
        # Preserve the historical fixture; compare the new output's v5 field set.
        legacy = copy.deepcopy(value)
        legacy['schema_version'] = 5
        del legacy['vintages']['ledger']['kind']
        legacy['manifest_sha256'] = _digest(legacy)
        expected = load_manifest(examples / 'DEMO_manifest_v5.json')
        self.assertEqual(legacy, seal_fixture(dict(expected, tool_version=version)))
        from datumseal.seen import check_seen
        result = check_seen(examples / 'DEMO_seen_log.jsonl', manifest=value, now='2026-11-11T00:00:01Z')
        expected_seen = json.loads((examples / 'DEMO_seen_vintage_check.json').read_text())
        self.assertEqual(result, dict(expected_seen, tool_version=version))
    def test_changes_during_asof_are_refused(self):
        api = datumseal.ledger.asof
        def mutating(*args, **kwargs):
            value = api(*args, **kwargs)
            self.write(record(vintage_id='DEMO_CHANGED'))
            return value
        with patch('datumseal.ledger.asof', side_effect=mutating), self.assertRaises(ManifestError):
            self.freeze()

    def test_ledger_corruption_encoding_and_duplicate_records_are_input_two(self):
        for raw in (b'\xff\n', b'\n', (json.dumps(record()) + '\n') .encode() * 2):
            self.ledger.write_bytes(raw)
            code, value = self.cli('freeze', self.root, '--output', self.work / 'DEMO_bad.json',
                                   '--asof', '2026-09-01', '--ledger', self.ledger.name)
            self.assertEqual(code, 2)
            self.assertEqual(value['type'], 'command_error')

    def test_cli_unrecorded_ambiguity_and_public_query_errors(self):
        self.write(record(), record(vintage_id='DEMO_TIE'))
        code, value = self.cli('freeze', self.root, '--output', self.work / 'DEMO_frozen.json',
                               '--asof', '2026-09-01', '--ledger', self.ledger.name)
        self.assertEqual(code, 0)
        self.assertEqual(value['vintages']['entries'][0]['code'], 'ambiguous_release')
        for date in ('20260901', '2026-9-01', '2026-09-01\n', ''):
            code, _ = self.cli('freeze', self.root, '--output', self.work / 'DEMO_bad.json',
                               '--asof', date, '--ledger', self.ledger.name)
            self.assertEqual(code, 2)

    def test_cli_verify_and_compare_preserve_c0(self):
        manifest = self.work / 'DEMO_manifest.json'
        code, _ = self.cli('freeze', self.root, '--output', manifest,
                           '--asof', '2026-09-01', '--ledger', self.ledger.name)
        self.assertEqual(code, 0)
        self.assertEqual(self.cli('verify', manifest, self.root)[0], 0)
        self.write(record(vintage_id='DEMO_CHANGED'))
        for command in ('verify', 'compare'):
            code, value = self.cli(command, manifest, self.root)
            self.assertEqual(code, 1)
            self.assertIn('vintage_ledger_changed', [f['code'] for f in value['findings']])

    def test_seen_same_unknown_unrecorded_filters_and_ambiguous_series(self):
        from datumseal.seen import check_seen
        log = self.work / 'DEMO_seen.jsonl'
        append_seen(log, [dict(series='DEMO_SERIES', period='2026', who='DEMO_READER',
                              seen_at='2026-01-01T00:00:00Z', read_tool='DEMO_TOOL', source='manual',
                              vintage_id='DEMO_V1')])
        value = self.freeze()
        self.assertNotIn('vintage_mismatch', [f['code'] for f in check_seen(log, manifest=value)['findings']])
        self.write(record(vintage_id='DEMO_OTHER', release_date='2026-10-01'))
        result = check_seen(log, manifest=self.freeze())
        self.assertIn('vintage_unrecorded', [f['code'] for f in result['findings']])
        self.assertNotIn('vintage_unrecorded', [f['code'] for f in check_seen(log, manifest=self.freeze(), periods=['2025'])['findings']])
        self.write(record(), record(statistic='DEMO_SECOND', vintage_id='DEMO_OTHER'))
        result = check_seen(log, manifest=self.freeze())
        self.assertIn('vintage_match_ambiguous', [f['code'] for f in result['findings']])
        self.assertNotIn('vintage_mismatch', [f['code'] for f in result['findings']])

    def test_v3_ledger_and_absent_base_are_preserved(self):
        row = json.loads((ROOT / 'datumseal/examples/DEMO_revision_record_v3.json').read_text())
        row.pop('base', None)
        self.write(row)
        value = self.freeze()
        self.assertEqual(value['vintages']['entries'][0]['base'], '')
        self.assertEqual(value['vintages']['entries'][0]['vintage_id'], row['vintage_id'])


if __name__ == '__main__':
    unittest.main()
