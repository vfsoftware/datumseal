"""U-04/U-06 round 1: fabricated documents and offline schema custody."""
from contextlib import redirect_stdout, redirect_stderr
import copy
from dataclasses import replace
import io
import json
import unittest
from unittest.mock import patch

from tests.helpers import ROOT, fixture_directory


def invoke(*args):
    from datumseal.cli import main
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(map(str, args)))
    return code, json.loads(out.getvalue())


def assert_inventory(test, registry, paths):
    registered = {path for entry in registry.values() for path in entry.files.values()}
    test.assertEqual(registered, set(paths))
    for entry in registry.values():
        test.assertEqual(set(entry.readable), set(entry.files) | set(entry.without_schema))
        test.assertFalse(set(entry.files) & set(entry.without_schema))
        for path in entry.files.values():
            test.assertTrue((ROOT / path).is_file(), path)


class RegistryTests(unittest.TestCase):
    def test_inventory_and_missing_registration_negative_control(self):
        from datumseal.registry import REGISTRY
        from tests.test_u5_jsonschema import schema_paths
        assert_inventory(self, REGISTRY, schema_paths())
        missing = dict(REGISTRY)
        paths = dict(REGISTRY['manifest'].files)
        del paths[3]
        missing['manifest'] = replace(REGISTRY['manifest'], files=paths)
        with self.assertRaises(AssertionError):
            assert_inventory(self, missing, schema_paths())
        with self.assertRaises(AssertionError):
            assert_inventory(self, REGISTRY, schema_paths() | {'DEMO_unregistered.schema.json'})

    def test_load_every_registered_schema_and_legacy_exceptions(self):
        from datumseal.registry import REGISTRY
        from datumseal.contracts import load_schema
        for kind, entry in REGISTRY.items():
            for version, path in entry.files.items():
                with self.subTest(kind=kind, version=version):
                    self.assertEqual(load_schema(kind, version), json.loads((ROOT / path).read_text()))
        self.assertIn(1, REGISTRY['manifest'].without_schema)
        self.assertEqual(REGISTRY['manifest'].files[3], 'datumseal/schemas/manifest.schema.json')
        self.assertEqual(REGISTRY['revision_record'].files['1.0'], 'datumseal/ledger/record.schema.json')
        self.assertEqual(REGISTRY['revision_record'].load_schema_only, (4,))

    def test_schemas_current_and_preserved_construction_defaults(self):
        from datumseal.registry import REGISTRY
        from datumseal.envelope import VERSIONS, LATEST_RECORD_VERSIONS
        code, value = invoke('schemas', '--json')
        self.assertEqual(code, 0)
        from datumseal.contracts import validate_contract
        validate_contract(value, 'schemas_result')
        self.assertEqual(value['type'], 'schemas_result')
        self.assertEqual({e['type']: e['current'] for e in value['schemas']},
                         {**VERSIONS, **LATEST_RECORD_VERSIONS})
        self.assertEqual(VERSIONS['ledger_result'], 4)
        self.assertEqual(REGISTRY['manifest'].current, 6)
        self.assertEqual(value['tool_version'], '0.3.1')
        self.assertEqual(set(REGISTRY), {e['type'] for e in value['schemas']})
        for row in value['schemas']:
            entry = REGISTRY[row['type']]
            self.assertEqual(row['readable'], list(entry.readable))
            self.assertEqual({f['version']: f['path'] for f in row['files']}, dict(entry.files))

    def test_schemas_example_matches_current_output_except_timestamp(self):
        code, actual = invoke('schemas', '--json')
        self.assertEqual(code, 0)
        example = json.loads((ROOT / 'datumseal/examples/DEMO_schemas_result.json').read_text())
        self.assertIn('generated_at', actual)
        self.assertIn('generated_at', example)
        actual.pop('generated_at')
        example.pop('generated_at')
        self.assertEqual(actual, example)

    def test_unknown_manifest_all_document_entries_exit_two(self):
        base = fixture_directory()
        path = base / 'DEMO_manifest.json'
        row = json.loads((ROOT / 'datumseal/examples/DEMO_manifest.json').read_text())
        row['schema_version'] = 99
        path.write_text(json.dumps(row))
        for args in [('verify', path, base), ('markdown', path),
                     ('seen', 'check', base / 'DEMO_log.jsonl', '--manifest', path)]:
            with self.subTest(command=args[0]):
                code, value = invoke(*args, '--json')
                self.assertEqual(code, 2)
                self.assertEqual(value['findings'][0]['code'], 'unsupported_schema_version')
                reason = value['findings'][0]['reason']
                self.assertIn('この道具が読める版', reason)
                self.assertIn('1, 2, 3, 4, 5, 6', reason)
                self.assertIn('変換の道具は未提供', reason)

    def test_old_manifest_notes_once_without_rewriting(self):
        base = fixture_directory()
        (base / 'plan.md').write_bytes(b'abc')
        source = ROOT / 'datumseal/examples/DEMO_manifest.json'
        path = base / 'DEMO_manifest.json'
        path.write_bytes(source.read_bytes())
        before = path.read_bytes()
        for args in [('verify', path, base), ('markdown', path),
                     ('seen', 'check', base / 'DEMO_log.jsonl', '--manifest', path)]:
            with self.subTest(command=args[0]):
                if args[0] == 'seen':
                    # A valid log with no matching series keeps the old-manifest check independent.
                    sample = ROOT / 'datumseal/examples/DEMO_seen_log.jsonl'
                    (base / 'DEMO_log.jsonl').write_bytes(sample.read_bytes())
                    args = (*args, '--series', 'DEMO_unseen')
                code, value = invoke(*args, '--json')
                self.assertEqual(code, 0, value)
                notes = [f for f in value['findings'] if f['code'] == 'old_schema_version']
                self.assertEqual(len(notes), 1)
                self.assertEqual(notes[0]['level'], 'continue')
        self.assertEqual(path.read_bytes(), before)

    def test_current_manifest_and_chain_stops_unchanged(self):
        base = fixture_directory()
        study = base / 'DEMO_study'
        study.mkdir()
        (study / 'DEMO_plan.md').write_text('DEMO_plan')
        path = base / 'DEMO_manifest.json'
        self.assertEqual(invoke('freeze', study, '--output', path, '--json')[0], 0)
        code, value = invoke('verify', path, study, '--json')
        self.assertEqual(code, 0)
        self.assertFalse(any(f['code'] == 'old_schema_version' for f in value['findings']))
        log = base / 'DEMO_log.jsonl'
        log.write_text('DEMO_not_json\n')
        code, value = invoke('seen', 'check', log, '--manifest', path, '--json')
        self.assertEqual(code, 1)
        self.assertNotEqual(value['findings'][0]['code'], 'unsupported_schema_version')

    def test_result_document_reader_and_contract_validation_are_separate(self):
        from datumseal.registry import read_document, UnsupportedSchemaVersion
        from datumseal.contracts import validate_contract
        base = fixture_directory()
        path = base / 'DEMO_result.json'
        value = json.loads((ROOT / 'datumseal/examples/DEMO_ledger_result.json').read_text())
        path.write_text(json.dumps(value))
        before = copy.deepcopy(value)
        row, notes = read_document(path, 'ledger_result')
        self.assertEqual(row, before)
        self.assertEqual(notes[0]['code'], 'old_schema_version')
        self.assertIsNone(validate_contract(row, 'ledger_result'))
        value['schema_version'] = 99
        path.write_text(json.dumps(value))
        with self.assertRaises(UnsupportedSchemaVersion):
            read_document(path, 'ledger_result')
        with self.assertRaises(UnsupportedSchemaVersion):
            validate_contract(value, 'ledger_result')

    def test_mixed_records_and_unknown_record_keep_existing_policy(self):
        base = fixture_directory()
        path = base / 'DEMO_ledger.jsonl'
        rows = []
        for version in (2, 3, 4, 5):
            name = 'DEMO_revision_record' + ('' if version == 2 else f'_v{version}') + '.json'
            row = json.loads((ROOT / 'datumseal/examples' / name).read_text())
            row['vintage_id'] = f'DEMO_V{version}'
            rows.append(row)
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        code, value = invoke('ledger', 'validate', path, '--json')
        self.assertEqual(code, 0, value)
        self.assertFalse(any(f['code'] == 'old_schema_version' for f in value['findings']))
        rows[0]['schema_version'] = 99
        path.write_text(json.dumps(rows[0]) + '\n')
        code, value = invoke('ledger', 'validate', path, '--json')
        self.assertEqual(code, 1)
        self.assertEqual(value['findings'][0]['code'], 'invalid_record')

    def test_schemas_common_output_and_no_clobber(self):
        from datumseal.cli import main
        base = fixture_directory()
        path = base / 'DEMO_schemas.json'
        def run(*args):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                return main(list(map(str, args)))
        self.assertEqual(run('schemas', '--out', path), 0)
        self.assertEqual(json.loads(path.read_text())['type'], 'schemas_result')
        before = path.read_bytes()
        self.assertEqual(run('schemas', '--out', path), 2)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(run('schemas', '--out', path, '--force'), 0)
        csv = base / 'DEMO_findings.csv'
        self.assertEqual(run('schemas', '--format', 'csv', '--out', csv), 0)
        self.assertEqual(csv.read_text(), 'level,code,reason,where\n')
        code, value = invoke('schemas', '--json', '--format', 'csv')
        self.assertEqual(code, 2)
        self.assertEqual(value['findings'][0]['code'], 'usage_error')

    def test_seen_argument_refusal_precedes_any_manifest_read(self):
        base = fixture_directory()
        with patch('pathlib.Path.read_text', side_effect=AssertionError('DEMO_unexpected_read')):
            code, value = invoke('seen', 'check', base / 'DEMO_log.jsonl',
                                 '--manifest', base / 'DEMO_manifest.json', '--series', '', '--json')
        self.assertEqual(code, 2)
        self.assertEqual(value['findings'][0]['code'], 'invalid_input')

    def test_schema_less_manifest_v1_still_uses_integrity_validation(self):
        from datumseal.registry import read_document
        from datumseal.manifest import _digest
        from datumseal.contracts import validate_contract
        base = fixture_directory()
        path = base / 'DEMO_manifest_v1.json'
        source = json.loads((ROOT / 'datumseal/examples/manifest.json').read_text())
        legacy = {key: source[key] for key in ('hash_algorithm', 'created_at', 'files',
                                               'excluded_paths', 'manifest_sha256')}
        legacy['schema_version'] = 1
        legacy['manifest_sha256'] = _digest(legacy)
        path.write_text(json.dumps(legacy))
        read, notes = read_document(path, 'manifest')
        self.assertEqual(read, legacy)
        self.assertEqual([n['code'] for n in notes], ['old_schema_version'])
        self.assertIsNone(validate_contract(read, 'manifest'))
        legacy['manifest_sha256'] = '0' * 64
        path.write_text(json.dumps(legacy))
        with self.assertRaises(ValueError):
            read_document(path, 'manifest')

    def test_existing_demo_ledger_receives_no_compatibility_finding(self):
        code, value = invoke('ledger', 'validate',
                             ROOT / 'datumseal/examples/DEMO_vintage_ledger.jsonl', '--json')
        self.assertEqual(code, 0)
        self.assertFalse(any(n['code'] == 'old_schema_version' for n in value['findings']))
