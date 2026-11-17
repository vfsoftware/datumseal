"""Round 3c: inspect the exact payload bytes hashed by A1, offline only."""
import hashlib
import json
import os
from pathlib import Path
import unicodedata
import unittest
from unittest.mock import patch

import datumseal
from datumseal import freeze, write_manifest
from datumseal.contracts import validate_contract
from datumseal.version import TOOL_VERSION
from datumseal.ledger.ledger import validate_ledger
from datumseal.ledger.pack import PackStopped, inspect_pack, validate_pack
from tests.helpers import fixture_directory
from tests.test_u46_3b import capture, without_generated_at
from tests.test_u46_sources import demo_row, official_validator


class PackSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.work = fixture_directory()
        self.root = self.work / 'DEMO_pack'
        self.root.mkdir()
        self.records = self.root / 'records.jsonl'
        self.metadata = self.root / 'pack.json'
        self.records.write_text(json.dumps(demo_row()) + '\n', encoding='utf-8')
        self.metadata.write_text(json.dumps(dict(
            schema_version=2, tool_version=TOOL_VERSION, pack_version='2027-1',
            pack_year=2027, pack_seq=1, published_on='2027-01-15', supersedes=None,
            record_schema='record.v5', statistics=['DEMO_STATISTIC'])), encoding='utf-8')
        (self.root / 'PROVENANCE.md').write_text('DEMO_notice\n', encoding='utf-8')
        self.manifest = freeze(self.root, exclude=['manifest.json'])
        write_manifest(self.manifest, self.root / 'manifest.json')
        self.manifest_hash = hashlib.sha256((self.root / 'manifest.json').read_bytes()).hexdigest()

    def inspect_after_change(self, change):
        original_compare = datumseal.compare

        def compare_then_replace(*args, **kwargs):
            report = original_compare(*args, **kwargs)
            change()
            return report

        with patch('datumseal.compare', compare_then_replace):
            return inspect_pack(self.root)

    def test_records_validation_and_hash_use_snapshot_after_valid_replacement(self):
        before = self.records.read_bytes()
        expected = validate_ledger(self.records, content=before)
        result = self.inspect_after_change(lambda: self.records.write_text(
            json.dumps(dict(demo_row(), vintage_id='DEMO_V2')) + '\n', encoding='utf-8'))
        self.assertEqual(result.validated, expected)
        self.assertEqual(result.validated.records[0]['vintage_id'], 'DEMO_V1')
        frozen = next(f for f in self.manifest['files'] if f['path'] == 'records.jsonl')
        self.assertEqual(hashlib.sha256(before).hexdigest(), frozen['sha256'])
        self.assertNotEqual(hashlib.sha256(self.records.read_bytes()).hexdigest(), frozen['sha256'])
        self.assertEqual(result.manifest_sha256, self.manifest_hash)
        self.assertEqual(result.pack_version, '2027-1')

    def test_metadata_version_uses_snapshot_after_valid_replacement(self):
        replacement = json.loads(self.metadata.read_bytes())
        replacement.update(pack_version='2027-2', pack_seq=2, supersedes='2027-1')
        result = self.inspect_after_change(lambda: self.metadata.write_text(
            json.dumps(replacement), encoding='utf-8'))
        self.assertEqual(result.pack_version, '2027-1')
        self.assertEqual(result.manifest_sha256, self.manifest_hash)
        self.assertTrue(result.validated.ok)

    def test_invalid_replacements_after_comparison_do_not_replace_validated_bytes(self):
        expected = validate_ledger(self.records)

        def replace_both():
            self.records.write_bytes(b'DEMO_invalid_records\n')
            self.metadata.write_bytes(b'DEMO_invalid_metadata')

        result = self.inspect_after_change(replace_both)
        self.assertEqual(result.validated, expected)
        self.assertEqual(result.pack_version, '2027-1')
        self.assertEqual(result.manifest_sha256, self.manifest_hash)

    def test_payloads_are_never_reopened_after_comparison(self):
        original_compare = datumseal.compare
        original_open = Path.open
        compared = False

        def compare_then_guard(*args, **kwargs):
            nonlocal compared
            report = original_compare(*args, **kwargs)
            compared = True
            return report

        def guarded_open(path, *args, **kwargs):
            if compared and path in (self.records, self.metadata):
                raise AssertionError('DEMO_payload_reopened_after_comparison')
            return original_open(path, *args, **kwargs)

        with patch('datumseal.compare', compare_then_guard), patch.object(Path, 'open', guarded_open):
            self.assertEqual(validate_pack(self.root), self.records)

    def test_frozen_invalid_records_still_stop_after_replacement_with_valid_records(self):
        # A snapshot must retain failures too; a later valid file cannot repair it.
        self.records.write_bytes(b'DEMO_invalid_records\n')
        self.manifest = freeze(self.root, exclude=['manifest.json'])
        (self.root / 'manifest.json').write_text(json.dumps(self.manifest), encoding='utf-8')
        expected = validate_ledger(self.records).errors[0]
        with self.assertRaises(PackStopped) as stopped:
            self.inspect_after_change(lambda: self.records.write_text(
                json.dumps(demo_row()) + '\n', encoding='utf-8'))
        self.assertEqual(stopped.exception.finding['code'], expected.code)

    def test_frozen_invalid_metadata_still_stops_after_replacement_with_valid_metadata(self):
        valid = self.metadata.read_bytes()
        self.metadata.write_bytes(b'{"schema_version":2,"schema_version":2}')
        manifest = freeze(self.root, exclude=['manifest.json'])
        (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaises(PackStopped) as stopped:
            self.inspect_after_change(lambda: self.metadata.write_bytes(valid))
        self.assertEqual(stopped.exception.finding['code'], 'pack_metadata')

    def test_single_and_multi_cli_outputs_keep_verified_snapshot_for_all_commands(self):
        other = self.work / 'DEMO_other.jsonl'
        other.write_text(json.dumps(dict(demo_row(), vintage_id='DEMO_other',
                                        release_date='2026-01-01')) + '\n', encoding='utf-8')
        originals = {path: path.read_bytes() for path in (self.records, self.metadata)}
        original_compare = datumseal.compare

        def compare_then_replace(*args, **kwargs):
            report = original_compare(*args, **kwargs)
            self.records.write_text(json.dumps(dict(demo_row(), vintage_id='DEMO_changed')) + '\n',
                                    encoding='utf-8')
            changed = json.loads(originals[self.metadata])
            changed.update(pack_version='2027-2', pack_seq=2, supersedes='2027-1')
            self.metadata.write_text(json.dumps(changed), encoding='utf-8')
            return report

        for inputs in ([self.root], [other, self.root]):
            for action in ('validate', 'asof', 'last-revision'):
                for flags in ([], ['--json']):
                    with self.subTest(inputs=len(inputs), action=action, flags=flags):
                        for path, content in originals.items():
                            path.write_bytes(content)
                        args = ['ledger', action, *map(str, inputs)]
                        if action != 'validate':
                            args += ['--statistic', 'DEMO_STATISTIC', '--series', 'DEMO_SERIES',
                                     '--date', '2027-02-01']
                        if action == 'last-revision':
                            args += ['--period', '1995']
                        args += flags
                        expected = capture(args)
                        self.assertEqual(expected[0], 0)
                        with patch('datumseal.compare', compare_then_replace):
                            actual = capture(args)
                        self.assertEqual(without_generated_at(actual), without_generated_at(expected))


class CompareCaptureTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()

    def test_only_requested_bytes_are_captured_without_changing_report(self):
        payloads = {'DEMO_empty': b'', 'DEMO_binary': b'\xff\0\r\n' * (300 * 1024),
                    'DEMO_notice': b'DEMO_not_requested\n'}
        for name, content in payloads.items():
            (self.root / name).write_bytes(content)
        manifest = freeze(self.root)
        expected = datumseal.compare(manifest, self.root)
        captured = {}
        actual = datumseal.compare(manifest, self.root,
            capture_paths=['DEMO_empty', 'DEMO_binary'], captured_bytes=captured)
        self.assertEqual(captured, {key: payloads[key] for key in ('DEMO_empty', 'DEMO_binary')})
        for report in (expected, actual):
            validate_contract(report, 'verify_result')
            json.dumps(report)  # Raw bytes must not leak into the serialized result.
            report.pop('created_at')
            report.pop('generated_at')
        self.assertEqual(actual, expected)
        for entry in actual['unchanged']:
            if entry['path'] in captured:
                self.assertEqual(hashlib.sha256(captured[entry['path']]).hexdigest(), entry['sha256'])
                self.assertEqual(len(captured[entry['path']]), entry['size'])

    def test_changed_file_captures_current_raw_bytes_even_with_text_normalization(self):
        path = self.root / 'DEMO_text'
        path.write_bytes(b'DEMO_line\n')
        manifest = freeze(self.root)
        path.write_bytes(b'DEMO_line\r\n')
        captured = {}
        report = datumseal.compare(manifest, self.root, text_normalize=True,
            capture_paths=['DEMO_text'], captured_bytes=captured)
        self.assertEqual(captured, {'DEMO_text': b'DEMO_line\r\n'})
        entry = report['text_normalized'][0]['after']
        self.assertEqual(hashlib.sha256(captured['DEMO_text']).hexdigest(), entry['sha256'])
        self.assertEqual(report['exit_code'], 1)

    def test_capture_respects_unicode_keys_exclusions_and_ignores(self):
        raw_name = unicodedata.normalize('NFD', 'DEMO_版é')
        (self.root / raw_name).write_bytes(b'DEMO_selected')
        for name in ('DEMO_excluded', 'DEMO_ignored'):
            (self.root / name).write_bytes(b'DEMO_hidden')
        manifest = freeze(self.root, exclude=['DEMO_excluded'], ignore=['DEMO_ignored'])
        captured = {}
        report = datumseal.compare(manifest, self.root,
            capture_paths=[unicodedata.normalize('NFC', raw_name), 'DEMO_excluded', 'DEMO_ignored', 'DEMO_missing'],
            captured_bytes=captured)
        self.assertEqual(captured, {report['unchanged'][0]['path']: b'DEMO_selected'})
        self.assertEqual(report['exit_code'], 0)

    def test_file_changed_during_hashing_is_still_rejected_without_captured_bytes(self):
        path = self.root / 'DEMO_changing'
        path.write_bytes(b'DEMO_before')
        manifest = freeze(self.root)
        captured = {}
        original_fstat = os.fstat
        calls = 0

        def change_before_second_stat(fd):
            nonlocal calls
            calls += 1
            if calls == 2:
                path.write_bytes(b'DEMO_changed_during_read')
            return original_fstat(fd)

        with patch('datumseal.manifest.os.fstat', change_before_second_stat):
            with self.assertRaises(datumseal.ManifestError):
                datumseal.compare(manifest, self.root,
                    capture_paths=['DEMO_changing'], captured_bytes=captured)
        self.assertEqual(captured, {})

    def test_capture_report_passes_official_schema_when_available(self):
        validator = official_validator(self)
        from datumseal.contracts import load_schema
        (self.root / 'DEMO_file').write_bytes(b'DEMO_content')
        manifest = freeze(self.root)
        report = datumseal.compare(manifest, self.root,
            capture_paths=['DEMO_file'], captured_bytes={})
        validator(load_schema('verify_result', report['schema_version'])).validate(report)


if __name__ == '__main__':
    unittest.main()
