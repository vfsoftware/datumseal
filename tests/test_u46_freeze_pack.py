"""Round 4: synthetic pack custody, manifest v6, and legacy readback."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from datumseal import freeze, load_manifest, write_manifest
from datumseal.contracts import ContractError, load_schema, validate_contract
from datumseal.manifest import ManifestError, _digest, scan, validate_manifest
from datumseal.registry import REGISTRY
from datumseal.seen import append_seen
from datumseal.version import TOOL_VERSION
from datumseal.ledger.pack import inspect_pack
from tests.helpers import ROOT, fixture_directory
from tests.test_u46_registry import invoke
from tests.test_u46_sources import demo_row, official_validator
from tests.test_u5_jsonschema import make_format_checker


class FreezePackTests(unittest.TestCase):
    def setUp(self):
        self.work = fixture_directory()
        self.study = self.work / 'DEMO_study'
        self.study.mkdir()
        (self.study / 'DEMO_plan.md').write_text('DEMO_plan\n', encoding='utf-8')
        self.pack = self.make_pack(self.study / 'DEMO_pack')
        self.output = self.work / 'DEMO_manifest.json'

    def make_pack(self, root, *, version='2027-1'):
        root.mkdir(parents=True)
        (root / 'records.jsonl').write_text(json.dumps(demo_row()) + '\n', encoding='utf-8')
        (root / 'PROVENANCE.md').write_text('DEMO_notice\n', encoding='utf-8')
        metadata = dict(schema_version=2, tool_version=TOOL_VERSION, pack_version=version,
                        pack_year=2027, pack_seq=1, published_on='2027-01-15', supersedes=None,
                        record_schema='record.v5', statistics=['DEMO_STATISTIC'])
        (root / 'pack.json').write_text(json.dumps(metadata), encoding='utf-8')
        write_manifest(freeze(root, exclude=['manifest.json']), root / 'manifest.json')
        return root

    def frozen(self, **kwargs):
        return freeze(self.study, ledger='DEMO_pack', asof='2027-02-01', **kwargs)

    def cli_freeze(self, ledger='DEMO_pack', **kwargs):
        args = ['freeze', self.study, '--output', self.output, '--ledger', ledger,
                '--asof', '2027-02-01', '--json']
        return invoke(*args, *kwargs.get('flags', []))

    def assert_portable(self, value):
        raw = json.dumps(value)
        self.assertNotIn(str(self.work), raw)
        self.assertNotIn('/' + 'Users/', raw)
        def visit(item):
            if isinstance(item, dict):
                for v in item.values():
                    visit(v)
            elif isinstance(item, list):
                for v in item:
                    visit(v)
            elif isinstance(item, str):
                self.assertFalse(item.startswith('/'), item)
        visit(value)

    def test_cli_freezes_pack_with_v6_and_inventory_hashes(self):
        with patch('datumseal.ledger.pack.inspect_pack', wraps=inspect_pack) as public:
            code, value = self.cli_freeze()
        self.assertEqual(code, 0, value)
        self.assertEqual(public.call_count, 1)
        self.assertEqual(value['schema_version'], 6)
        mark = value['vintages']['ledger']
        self.assertEqual(mark, dict(kind='pack', path='DEMO_pack/records.jsonl',
                         sha256=hashlib.sha256((self.pack / 'records.jsonl').read_bytes()).hexdigest(),
                         pack_version='2027-1',
                         pack_manifest_sha256=hashlib.sha256((self.pack / 'manifest.json').read_bytes()).hexdigest()))
        self.assertEqual(value['vintages']['entries'][0]['vintage_id'], 'DEMO_V1')
        self.assertEqual(value['vintages']['entries'][0]['status'], 'selected')
        self.assertEqual({f['path'] for f in value['files']}, {'DEMO_plan.md'} |
                         {'DEMO_pack/' + p.name for p in self.pack.iterdir()})
        self.assertEqual(load_manifest(self.output), value)
        self.assert_portable(value)

    def test_single_ledger_limit_before_parsing(self):
        from datumseal.ledger import ledger
        with patch('datumseal.ledger.sources.MAX_LEDGER_BYTES', 2), \
                patch.object(ledger, '_object_without_duplicates',
                             wraps=ledger._object_without_duplicates) as parsed:
            code, value = self.cli_freeze('DEMO_pack/records.jsonl')
        self.assertEqual(code, 2)
        parsed.assert_not_called()
        self.assertIn('上限', value['error'])
        self.assertFalse(self.output.exists())

    def test_default_without_vintages_and_file_ledger_are_v6(self):
        self.assertEqual(freeze(self.study)['schema_version'], 6)
        value = freeze(self.study, ledger='DEMO_pack/records.jsonl', asof='2027-02-01')
        self.assertEqual(value['schema_version'], 6)
        self.assertEqual(set(value['vintages']['ledger']), {'kind', 'path', 'sha256'})
        self.assertEqual(value['vintages']['ledger']['kind'], 'ledger')
        self.assertEqual(REGISTRY['manifest'].current, 6)
        self.assertEqual(REGISTRY['manifest'].readable, (1, 2, 3, 4, 5, 6))
        self.assertEqual(REGISTRY['verify_result'].current, 4)

    def test_pack_version_preserves_public_pack_contract(self):
        pack = self.make_pack(self.study / 'DEMO_named_pack', version='DEMO_edition')
        code, value = self.cli_freeze(pack.name)
        self.assertEqual(code, 0, value)
        self.assertEqual(value['vintages']['ledger']['pack_version'], 'DEMO_edition')

    def test_outside_and_symlink_routes_exit_two_without_output(self):
        outside = self.make_pack(self.work / 'DEMO_outside')
        (self.study / 'DEMO_link').symlink_to(outside, target_is_directory=True)
        (self.study / 'DEMO_parent').symlink_to(self.work, target_is_directory=True)
        for ledger in (str(outside), '../DEMO_outside', 'DEMO_link', 'DEMO_parent/DEMO_outside'):
            with self.subTest(ledger=Path(ledger).name):
                code, value = self.cli_freeze(ledger)
                self.assertEqual(code, 2, value)
                self.assertFalse(self.output.exists())
                self.assert_portable(value)

    def test_missing_ledger_keeps_the_ledger_must_be_frozen_regular_file_reason(self):
        (self.study / 'DEMO_data.csv').write_text('x\n1\n', encoding='utf-8')
        for ledger in ('DEMO_missing.jsonl', 'DEMO_nodir/DEMO_missing.jsonl', 'DEMO_data.csv/DEMO_x'):
            with self.subTest(ledger=ledger):
                code, value = self.cli_freeze(ledger)
                self.assertEqual(code, 2, value)
                self.assertEqual(value['findings'][0]['code'], 'invalid_input')
                self.assertIn('台帳は凍結対象の通常ファイル', value['findings'][0]['reason'])
                self.assertFalse(self.output.exists())

    def test_incomplete_tampered_invalid_packs_exit_two_before_scan(self):
        for case in ('missing', 'bad_manifest', 'bad_payload', 'link_payload', 'extra', 'bad_metadata', 'bad_record'):
            root = self.make_pack(self.study / ('DEMO_' + case))
            if case == 'missing':
                (root / 'PROVENANCE.md').rename(self.work / 'DEMO_removed.md')
            elif case == 'bad_manifest':
                (root / 'manifest.json').write_text('{}')
            elif case == 'bad_payload':
                (root / 'records.jsonl').write_text('DEMO_changed')
            elif case == 'link_payload':
                (root / 'records.jsonl').rename(self.work / 'DEMO_original.jsonl')
                (root / 'records.jsonl').symlink_to(self.work / 'DEMO_original.jsonl')
            elif case == 'extra':
                (root / 'DEMO_extra').write_text('DEMO_extra')
            else:
                target = root / ('pack.json' if case == 'bad_metadata' else 'records.jsonl')
                target.write_text('{}\n')
                (root / 'manifest.json').rename(self.work / ('DEMO_old_' + case + '.json'))
                write_manifest(freeze(root, exclude=['manifest.json']), root / 'manifest.json')
            with self.subTest(case=case), patch('datumseal.manifest.scan', wraps=scan) as scanning:
                code, value = self.cli_freeze(root.name)
                self.assertEqual(code, 2, value)
                self.assertFalse(self.output.exists())
                # Only the public pack's A1 comparison may scan this pack.
                self.assertFalse(any(Path(call.args[0]) == self.study for call in scanning.call_args_list))

    def test_all_four_pack_files_cannot_be_excluded_or_ignored(self):
        for name in ('records.jsonl', 'manifest.json', 'pack.json', 'PROVENANCE.md'):
            for kwargs in ({'exclude': ['DEMO_pack/' + name]}, {'ignore': [name]}):
                with self.subTest(name=name, kwargs=kwargs), self.assertRaises(ManifestError):
                    self.frozen(**kwargs)
        for pattern in ('DEMO_pack', '*.json', 'DEMO_*'):
            with self.subTest(pattern=pattern), self.assertRaises(ManifestError):
                self.frozen(ignore=[pattern])

    def test_verify_keeps_pack_edition_at_its_frozen_path(self):
        other = self.make_pack(self.study / 'DEMO_other', version='2027-2')
        write_manifest(self.frozen(), self.output)
        (self.study / 'DEMO_plan.md').rename(self.study / 'DEMO_moved.md')
        self.assertEqual(invoke('verify', self.output, self.study, '--json')[0], 0)
        temporary = self.study / 'DEMO_temp'
        self.pack.rename(temporary)
        other.rename(self.pack)
        temporary.rename(other)
        self.assertEqual(inspect_pack(self.pack).pack_version, '2027-2')
        code, report = invoke('verify', self.output, self.study, '--json')
        self.assertEqual((code, report['content_matches']), (1, False))

    def test_verify_rejects_moved_pack_payloads(self):
        write_manifest(self.frozen(), self.output)
        for name in ('pack.json', 'PROVENANCE.md', 'manifest.json'):
            with self.subTest(name=name):
                target = self.pack / name
                moved = target.rename(self.study / name)
                try:
                    code, report = invoke('verify', self.output, self.study, '--json')
                    self.assertEqual((code, report['content_matches']), (1, False))
                finally:
                    moved.rename(target)

    def test_verify_unchanged_records_changed_and_manifest_only_changed(self):
        value = self.frozen()
        write_manifest(value, self.output)
        self.assertEqual(invoke('verify', self.output, self.study, '--json')[0], 0)
        records = self.pack / 'records.jsonl'
        before = records.read_bytes()
        records.write_bytes(before.replace(b'DEMO_V1', b'DEMO_V2'))
        code, report = invoke('verify', self.output, self.study, '--json')
        self.assertEqual(code, 1)
        self.assertTrue({'vintage_ledger_changed', 'content_difference'} <= {f['code'] for f in report['findings']})
        self.assertEqual(report['schema_version'], 4)
        self.assert_portable(report)
        records.write_bytes(before)
        with (self.pack / 'manifest.json').open('a') as stream:
            stream.write(' ')
        code, report = invoke('verify', self.output, self.study, '--json')
        self.assertEqual(code, 1)
        self.assertEqual({f['code'] for f in report['findings']}, {'content_difference'})

    def test_mutation_after_public_inspection_is_refused(self):
        for name in ('manifest.json', 'records.jsonl', 'pack.json'):
            before = (self.pack / name).read_bytes()
            def inspect_then_change(root):
                result = inspect_pack(root)
                (self.pack / name).write_bytes(before + b' ')
                return result
            with self.subTest(name=name), patch('datumseal.ledger.pack.inspect_pack', side_effect=inspect_then_change):
                code, value = self.cli_freeze()
                self.assertEqual(code, 2, value)
                self.assertIn('読み取り中に', value['error'])
                self.assertFalse(self.output.exists())
            (self.pack / name).write_bytes(before)

    def test_mutation_after_scan_is_refused(self):
        def scan_then_change(root, *args, **kwargs):
            result = scan(root, *args, **kwargs)
            if Path(root) == self.study:
                with (self.pack / 'manifest.json').open('a') as stream:
                    stream.write(' ')
            return result
        with patch('datumseal.manifest.scan', side_effect=scan_then_change):
            code, value = self.cli_freeze()
        self.assertEqual(code, 2, value)
        self.assertIn('読み取り中に', value['error'])
        self.assertFalse(self.output.exists())

    def test_v6_custody_cross_checks_reject_resealed_bad_links(self):
        original = self.frozen()
        for change in ('record_hash', 'manifest_hash', 'missing_manifest', 'missing_record', 'wrong_name'):
            bad = copy.deepcopy(original)
            ledger = bad['vintages']['ledger']
            if change == 'record_hash':
                ledger['sha256'] = '0' * 64
            elif change == 'manifest_hash':
                ledger['pack_manifest_sha256'] = '0' * 64
            elif change.startswith('missing_'):
                name = 'manifest.json' if change == 'missing_manifest' else 'records.jsonl'
                bad['files'] = [f for f in bad['files'] if f['path'] != 'DEMO_pack/' + name]
                bad['text_hashes'] = [f for f in bad['text_hashes'] if f['path'] != 'DEMO_pack/' + name]
            else:
                ledger['path'] = 'DEMO_plan.md'
                ledger['sha256'] = next(f['sha256'] for f in bad['files'] if f['path'] == 'DEMO_plan.md')
            bad['manifest_sha256'] = _digest(bad)
            with self.subTest(change=change), self.assertRaises(ManifestError):
                validate_manifest(bad)

    def test_seen_check_reads_v6_without_changing_chain(self):
        write_manifest(self.frozen(), self.output)
        log = self.work / 'DEMO_seen.jsonl'
        append_seen(log, [dict(series='DEMO_SERIES', period='2026', who='DEMO_READER',
                              seen_at='2026-01-01T00:00:00Z', read_tool='DEMO_TOOL',
                              source='manual', vintage_id='DEMO_V1')])
        before = log.read_bytes()
        code, value = invoke('seen', 'check', log, '--manifest', self.output, '--json')
        self.assertEqual(code, 1, value)  # A4 still marks data seen before freeze.
        self.assertTrue(value['exploratory'])
        self.assertEqual([f['code'] for f in value['findings']], ['seen_before_freeze'])
        self.assertEqual(log.read_bytes(), before)
        self.assert_portable(value)

    def test_v5_verify_and_v2_to_v5_examples_stay_old(self):
        root = self.work / 'DEMO_legacy'
        root.mkdir()
        (root / 'DEMO_plan.md').write_text('DEMO_plan\n')
        value = freeze(root)
        value['schema_version'] = 5
        value['manifest_sha256'] = _digest(value)
        write_manifest(value, self.output)
        code, result = invoke('verify', self.output, root, '--json')
        self.assertEqual(code, 0, result)
        self.assertEqual([f['level'] for f in result['findings'] if f['code'] == 'old_schema_version'], ['continue'])
        for name, version in (('manifest.json', 3), ('DEMO_manifest.json', 4), ('DEMO_manifest_v5.json', 5)):
            path = ROOT / 'datumseal/examples' / name
            before = path.read_bytes()
            old = load_manifest(path)
            self.assertEqual(old['schema_version'], version)
            self.assertEqual(path.read_bytes(), before)
        v2 = load_manifest(ROOT / 'datumseal/examples/manifest.json')
        v2['schema_version'] = 2
        for key in ('ignore_rules', 'text_hashes'):
            del v2[key]
        v2['manifest_sha256'] = _digest(v2)
        validate_manifest(v2)

    def bad_structures(self, value):
        for change in ('kind', 'missing_version', 'ledger_pack_hash', 'extra'):
            bad = copy.deepcopy(value)
            ledger = bad['vintages']['ledger']
            if change == 'kind':
                ledger['kind'] = 'DEMO_unknown'
            elif change == 'missing_version':
                del ledger['pack_version']
            elif change == 'ledger_pack_hash':
                ledger['kind'] = 'ledger'
                del ledger['pack_version']
            else:
                ledger['DEMO_extra'] = True
            bad['manifest_sha256'] = _digest(bad)
            yield bad

    def test_pack_structure_is_closed_in_product_validator(self):
        for bad in self.bad_structures(self.frozen()):
            with self.assertRaises(ContractError):
                validate_contract(bad, 'manifest')

    def test_pack_structure_and_examples_with_official_validator(self):
        validator = official_validator(self)(load_schema('manifest', 6), format_checker=make_format_checker())
        value = self.frozen()
        validator.validate(value)
        for bad in self.bad_structures(value):
            self.assertFalse(validator.is_valid(bad))
        for name in ('DEMO_manifest_v6.json', 'DEMO_manifest_pack_v6.json'):
            example = load_manifest(ROOT / 'datumseal/examples' / name)
            validator.validate(example)
            self.assert_portable(example)


if __name__ == '__main__':
    unittest.main()
