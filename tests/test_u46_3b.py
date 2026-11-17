"""Round 3b diagnostics; tiny invented inputs and a fixed round-3 oracle."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
import re
import subprocess
import sys
import unittest

from datumseal.cli import main
from datumseal.contracts import load_schema
from tests import test_u46_multi as multi
from tests.helpers import ROOT, fixture_directory
from tests.test_u46_sources import demo_row, official_validator
from tests.test_a2_last_revision import revision


def capture(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(map(str, args)))
    return code, out.getvalue(), err.getvalue()


def without_generated_at(result):
    # Compare the emitted text itself, preserving every other byte and spacing.
    return [re.sub(r'("generated_at": )"[^"\n]*"', r'\1"DEMO_TIME"', part)
            if isinstance(part, str) else part for part in result]


class DiagnosticsTests(unittest.TestCase):
    pack = multi.MultiSourcesTests.pack
    write_ledger = multi.MultiSourcesTests.write_ledger
    cli = multi.MultiSourcesTests.cli

    def setUp(self):
        self.work = fixture_directory()
        self.row = demo_row()
        self.ledger = self.write_ledger('DEMO_ok.jsonl', [self.row])

    def test_second_ledger_stop_names_source_and_original_duplicate_line(self):
        duplicate = self.write_ledger('DEMO_dup.jsonl', [self.row, self.row])
        for action, code in (('validate', 1), ('asof', 2), ('last-revision', 2)):
            with self.subTest(action=action):
                value = self.cli(action, [self.ledger, duplicate], expected=code)
                issue = value['findings'][0]
                self.assertEqual(issue['code'], 'duplicate_record')
                self.assertEqual(issue['where'], 'source:1;line:2:change_types;related_line:1')
                if action != 'validate':
                    self.assertIn('source:1;', value['error'])
                self.assertFalse(value.get('records'))

    def test_bad_pack_stop_names_source_in_finding_and_error(self):
        pack = self.pack([self.row])
        (pack / 'PROVENANCE.md').write_text('DEMO_changed\n', encoding='utf-8')
        for inputs, index in (([self.ledger, pack], 1), ([pack, self.ledger], 0)):
            for action in ('validate', 'asof', 'last-revision'):
                with self.subTest(action=action, index=index):
                    value = self.cli(action, inputs, expected=1)
                    self.assertEqual(value['findings'][0]['code'], 'pack_hash_mismatch')
                    self.assertEqual(value['findings'][0]['where'], f'source:{index};PROVENANCE.md')
                    if action != 'validate':
                        self.assertIn(f'source:{index};PROVENANCE.md', value['error'])

    def test_missing_and_invalid_json_sources_keep_codes_and_input_indices(self):
        bad = self.work / 'DEMO_bad.jsonl'
        bad.write_text('{\n', encoding='utf-8')
        for path, issue in ((self.work / 'DEMO_absent.jsonl', 'file_error'), (bad, 'invalid_json')):
            for action in ('validate', 'asof', 'last-revision'):
                with self.subTest(path=path.name, action=action):
                    value = self.cli(action, [self.ledger, path], expected=2)
                    self.assertEqual(value['findings'][0]['code'], issue)
                    self.assertEqual(value['findings'][0]['where'], 'source:1;line:1')

    def test_special_file_input_stop_is_located_without_opening_fifo(self):
        path = self.work / 'DEMO_pipe'
        os.mkfifo(path)
        for action in ('validate', 'asof', 'last-revision'):
            with self.subTest(action=action):
                value = self.cli(action, [self.ledger, path], expected=2)
                self.assertEqual(value['findings'][0]['code'], 'invalid_input')
                self.assertEqual(value['type'], 'command_error')
                self.assertTrue(value['findings'][0]['where'].startswith('source:1;'))

    def test_conflict_stop_retains_key_and_identifies_both_inputs(self):
        other = dict(self.row, release_seq=2)
        pack = self.pack([other])
        for action in ('validate', 'asof', 'last-revision'):
            with self.subTest(action=action):
                value = self.cli(action, [self.ledger, pack], expected=1)
                issue = value['findings'][0]
                self.assertEqual(issue['code'], 'source_conflict')
                self.assertTrue(issue['where'].startswith('source:0;source:1;key:'))

    def test_asof_tie_reports_both_original_lines_across_inputs(self):
        pack = self.pack([dict(self.row, vintage_id='DEMO_V2')])
        value = self.cli('asof', [self.ledger, pack], expected=1)
        issue = next(f for f in value['findings'] if f['code'] == 'ambiguous_release')
        self.assertEqual(issue['where'], 'source:0;line:1;source:1;line:1')
        self.assertEqual(value['record_sources'], [0, 1])
        self.assertEqual(set(value['records'][0]), set(value['records'][1]))

    def test_asof_tie_uses_original_line_after_prefer_and_deduplication(self):
        # The preferred row first appeared on line 1 in the other input, but
        # lives on line 2 of this pack; the tie's second row is line 3 there.
        preferred = dict(self.row, release_seq=2)
        pack = self.pack([dict(self.row, vintage_id='DEMO_older', release_date='2026-06-01'),
                          preferred, dict(preferred, vintage_id='DEMO_V2')])
        value = self.cli('asof', [self.ledger, pack], prefer=pack, expected=1)
        issue = next(f for f in value['findings'] if f['code'] == 'ambiguous_release')
        self.assertEqual(issue['where'], 'source:1;line:2;source:1;line:3')
        identical = self.write_ledger('DEMO_identical.jsonl', [self.row])
        tied = self.pack([dict(self.row, vintage_id='DEMO_V2')], 'DEMO_tied_pack')
        value = self.cli('asof', [self.ledger, identical, tied], expected=1)
        issue = next(f for f in value['findings'] if f['code'] == 'ambiguous_release')
        self.assertEqual(issue['where'], 'source:0;line:1;source:2;line:1')

    def test_multi_diagnostics_pass_official_schemas_when_available(self):
        validator = official_validator(self)
        pack = self.pack([dict(self.row, vintage_id='DEMO_V2')])
        value = self.cli('asof', [self.ledger, pack], expected=1)
        validator(load_schema('asof_result', 4)).validate(value)

    def test_last_revision_tie_reports_both_original_lines_across_inputs(self):
        pack = self.pack([dict(self.row, vintage_id='DEMO_V2')])
        value = self.cli('last-revision', [self.ledger, pack], expected=1)
        issue = next(f for f in value['findings'] if f['code'] == 'ambiguous_release')
        self.assertEqual(issue['where'], 'source:0;line:1;source:1;line:1')
        # One input keeps the plain merged-line form.
        single = self.write_ledger('DEMO_single.jsonl', [self.row, dict(self.row, vintage_id='DEMO_V2')])
        value = self.cli('last-revision', [single], expected=1)
        issue = next(f for f in value['findings'] if f['code'] == 'ambiguous_release')
        self.assertEqual(issue['where'], 'line:1;line:2')

    def test_last_revision_second_input_unknown_uses_its_original_line(self):
        unknown = dict(self.row, vintage_id='DEMO_UNKNOWN')
        unknown.pop('revision_end')
        # The identical first row is collapsed; the unknown is merged row 3,
        # but remains line 2 of input 1.
        first = self.write_ledger('DEMO_first.jsonl', [
            self.row, dict(self.row, vintage_id='DEMO_OTHER', series='DEMO_OTHER')])
        second = self.write_ledger('DEMO_second.jsonl', [self.row, unknown])
        value = self.cli('last-revision', [first, second], expected=1)
        self.assertEqual([r['line'] for r in value['unknown_records']], [2])
        self.assertIs(type(value['unknown_records'][0]['line']), int)
        self.assertEqual(value['unknown_records'][0]['record']['vintage_id'], 'DEMO_UNKNOWN')
        issues = [f for f in value['findings'] if f['code'] == 'unknown_revision_end']
        self.assertEqual([f['where'] for f in issues], ['source:1;line:2:revision_end'])
        self.assertEqual([f['level'] for f in issues], ['stop'])

    def test_last_revision_both_inputs_unknown_keep_record_order_and_lines(self):
        first_unknown = dict(self.row, vintage_id='DEMO_UNKNOWN_FIRST')
        first_unknown.pop('revision_end')
        second_unknown = dict(first_unknown, vintage_id='DEMO_UNKNOWN_SECOND')
        first = self.write_ledger('DEMO_first.jsonl', [self.row, first_unknown])
        second = self.write_ledger('DEMO_second.jsonl', [second_unknown, self.row])
        value = self.cli('last-revision', [first, second], expected=1)
        self.assertEqual([(r['line'], r['record']['vintage_id']) for r in value['unknown_records']],
                         [(2, 'DEMO_UNKNOWN_FIRST'), (1, 'DEMO_UNKNOWN_SECOND')])
        self.assertTrue(all(type(r['line']) is int for r in value['unknown_records']))
        self.assertEqual([f['where'] for f in value['findings'] if f['code'] == 'unknown_revision_end'],
                         ['source:0;line:2:revision_end', 'source:1;line:1:revision_end'])

    def test_last_revision_preferred_unknown_uses_selected_source_line(self):
        unknown = dict(self.row, vintage_id='DEMO_UNKNOWN', release_date='2026-06-01')
        unknown.pop('revision_end')
        first = self.write_ledger('DEMO_first.jsonl', [unknown, self.row])
        preferred = dict(unknown, release_seq=2)
        pack = self.pack([self.row, preferred])
        value = self.cli('last-revision', [first, pack], prefer=pack)
        self.assertEqual(value['record_sources'], [1, 0])
        self.assertEqual([(r['line'], r['blocking'], r['record']['release_seq'])
                          for r in value['unknown_records']], [(2, False, 2)])
        issues = [f for f in value['findings'] if f['code'] == 'unknown_revision_end']
        self.assertEqual([f['where'] for f in issues], ['source:1;line:2:revision_end'])
        self.assertEqual([f['level'] for f in issues], ['continue'])

    def test_last_revision_single_input_unknown_keeps_legacy_location(self):
        unknown = dict(self.row, vintage_id='DEMO_UNKNOWN')
        unknown.pop('revision_end')
        path = self.write_ledger('DEMO_single.jsonl', [self.row, unknown])
        value = self.cli('last-revision', [path], expected=1)
        self.assertEqual([r['line'] for r in value['unknown_records']], [2])
        self.assertIs(type(value['unknown_records'][0]['line']), int)
        self.assertEqual([f['where'] for f in value['findings'] if f['code'] == 'unknown_revision_end'],
                         ['line:2:revision_end'])

    def test_last_revision_unknown_locations_pass_official_schema_when_available(self):
        validator = official_validator(self)
        unknown = dict(self.row, vintage_id='DEMO_UNKNOWN')
        unknown.pop('revision_end')
        second = self.write_ledger('DEMO_second.jsonl', [self.row, unknown])
        value = self.cli('last-revision', [self.ledger, second], expected=1)
        validator(load_schema('last_revision_result', 4)).validate(value)

    def test_single_input_78_outputs_match_fixed_round3(self):
        """13 inputs x 3 commands x JSON/human, excluding generated_at only."""
        v2 = revision(schema_version=2)
        v2.pop('revision_end')
        mixed = self.write_ledger('DEMO_mixed.jsonl', [
            v2, revision(vintage_id='DEMO_V3'),
            revision(schema_version=4, vintage_id='DEMO_V4'),
            dict(self.row, schema_version=5, vintage_id='DEMO_V5')])
        duplicate = self.write_ledger('DEMO_dup.jsonl', [self.row, self.row])
        broken = self.work / 'DEMO_broken.jsonl'
        broken.write_text('{\n', encoding='utf-8')
        empty = self.work / 'DEMO_empty.jsonl'
        empty.write_bytes(b'')
        encoding = self.work / 'DEMO_encoding.jsonl'
        encoding.write_bytes(b'\xff')
        future = self.write_ledger('DEMO_future.jsonl', [dict(self.row, revision_start='2099')])
        pack = self.pack([self.row])
        tampered = self.pack([self.row], 'DEMO_tampered')
        (tampered / 'PROVENANCE.md').write_text('DEMO_changed\n', encoding='utf-8')
        folder = self.work / 'DEMO_not_pack'
        folder.mkdir()
        # Include single-input ambiguity and unknown range ends without adding
        # cases: the valid ledger has two tied versions, one with no range end.
        unknown = dict(self.row, vintage_id='DEMO_UNKNOWN')
        unknown.pop('revision_end')
        self.ledger = self.write_ledger('DEMO_ok.jsonl', [self.row, unknown])
        inputs = [self.ledger, mixed, duplicate, broken, empty, encoding, future,
                  self.work / 'DEMO_missing.jsonl', pack, tampered, folder, '.', str(pack) + '/']
        jobs = []
        for path in inputs:
            for action in ('validate', 'asof', 'last-revision'):
                args = ['ledger', action, str(path)]
                if action != 'validate':
                    args += ['--statistic', 'DEMO_STATISTIC', '--series', 'DEMO_SERIES', '--date', '2027-02-01']
                if action == 'last-revision':
                    args += ['--period', '1995']
                jobs.extend([args + ['--json'], args])
        script = '''
import importlib.abc, importlib.util, io, json, sys
from contextlib import redirect_stdout, redirect_stderr
sys.path.insert(0, sys.argv[1])
payload = json.load(sys.stdin)
class Round3(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in payload['modules']:
            return importlib.util.spec_from_loader(fullname, self)
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        exec(compile(payload['modules'][module.__name__], 'DEMO_round3', 'exec'), module.__dict__)
sys.meta_path.insert(0, Round3())
from datumseal.cli import main
results = []
for args in payload['jobs']:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(args)
    results.append([code, out.getvalue(), err.getvalue()])
print(json.dumps(results))
'''
        baseline = subprocess.run([sys.executable, '-B', '-c', script, str(ROOT)], cwd=pack,
                                  input=json.dumps(dict(modules=ROUND3_MODULES, jobs=jobs)),
                                  capture_output=True, text=True, timeout=20, check=True)
        expected = json.loads(baseline.stdout)
        self.assertEqual(len(expected), 78)
        self.assertEqual(baseline.stderr, '')
        codes = ((0, 1, 1), (0, 1, 1), (1, 2, 2), (2, 2, 2), (2, 2, 2),
                 (2, 2, 2), (1, 2, 2), (2, 2, 2), (0, 0, 0), (1, 1, 1),
                 (1, 1, 1), (0, 0, 0), (0, 0, 0))
        self.assertEqual([item[0] for item in expected],
                         [code for case in codes for code in case for _ in range(2)])
        with chdir(pack):
            for args, before in zip(jobs, expected):
                with self.subTest(args=args):
                    self.assertEqual(without_generated_at(capture(args)), without_generated_at(before))


# Frozen round-3 oracle, including last_revision before the round-3b continuation.
# Keep this local so git-archive test deliveries
# need neither .git nor a network checkout to repeat the 78 comparisons.
ROUND3_MODULES = {
    'datumseal.ledger.last_revision': r'''"""Q-08: last revision of a year/quarter, preserving unknown range ends."""
import argparse
from pathlib import Path
import re

from datumseal.envelope import envelope, finding
from .asof import _issue_finding, _valid_query
from .ledger import _quarter, result_with_source


def last_revision(ledger: str | Path, statistic: str, series: str, period: str,
                  d: str, *, base: str | None = None, prefer: str | None = None) -> dict:
    """Return the latest overlapping record, or explicit uncertainty (exit 1).

    A year is Q1..Q4; any overlap counts. partial describes the combined
    known ranges of the selected version. Missing ends are never inferred.
    The complete ledger is validated before selection, without rewriting it.
    """
    def invalid(findings, code=2):
        return dict(envelope('command_error', 'ledger last-revision', code, findings),
                    error='last-revision の入力が不正です：' + findings[0]['reason'])

    if (not _valid_query(statistic, series, d, base) or not isinstance(period, str)
            or re.fullmatch(r'(?!0000)[0-9]{4}(?:Q[1-4])?', period) is None):
        return invalid([finding('stop', 'invalid_query',
            '統計・系列・日付・基準、対象期（年または年Q1〜Q4）を確認してください', 'query')])
    from .sources import read_sources
    bundle = read_sources(ledger, 'ledger last-revision', prefer=prefer)
    if isinstance(bundle, dict):
        return bundle
    validated = bundle.validated
    findings = list(bundle.findings)

    low, high = _quarter(period), _quarter(period, end=True)
    known, unknown = [], []
    for line, row in enumerate(validated.records, 1):
        if (row['statistic'] != statistic or row['series'] != series
                or row['release_date'] > d or row['release_kind'] == 'withdrawal'
                or base is not None and row.get('base', '') != base
                or _quarter(row['revision_start']) > high):
            continue
        end = row.get('revision_end')
        if end is None:
            unknown.append((line, row))
        elif end == 'open' or _quarter(end, end=True) >= low:
            known.append((line, row))

    def rank(item):
        return item[1]['release_date'], item[1]['release_seq']

    def version(item):
        return item[1]['vintage_id'], item[1].get('base', '')

    latest = max(map(rank, known)) if known else None
    leaders = [item for item in known if rank(item) == latest]
    versions = {version(item) for item in leaders}
    unknown_records = []
    for item in unknown:
        line, row = item
        blocking = latest is None or rank(item) > latest or (rank(item) == latest and version(item) not in versions)
        reason = ('決められない：' if blocking else '終端不明の記録：') + 'revision_end を書けば決まる（一次の文書で確認してください）'
        unknown_records.append({'line': line, 'record': row, 'blocking': blocking, 'reason': reason})
        findings.append(finding('stop' if blocking else 'continue', 'unknown_revision_end', reason,
                                f'line:{line}:revision_end'))

    selected = None
    partial = False
    if not any(item['blocking'] for item in unknown_records):
        if not known:
            findings.append(finding('stop', 'no_match', '該当なし：対象期を含む記録がありません', 'query'))
        elif len(versions) > 1:
            findings.append(finding('stop', 'ambiguous_release',
                '決められない：同じ公表日・release_seq の最大順位に複数の版があります',
                ';'.join(f'line:{line}' for line, _ in leaders)))
        else:
            selected = leaders[0][1]
            if 'Q' not in period:
                covered = {q for q in range(low, high + 1)
                           if any(_quarter(row['revision_start']) <= q
                                  and (row['revision_end'] == 'open'
                                       or q <= _quarter(row['revision_end'], end=True))
                                  for _, row in leaders)}
                partial = len(covered) < 4
    return result_with_source(dict(envelope('last_revision_result', 'ledger last-revision', 0 if selected else 1, findings),
        query={'statistic': statistic, 'series': series, 'period': period, 'date': d, 'base': base},
        records=list(validated.records), found=selected is not None, selected=selected,
        partial=partial, unknown_records=unknown_records,
        conditions={'release_date_lte': d, 'exclude_release_kinds': ['withdrawal'],
                    'maximize': ['release_date', 'release_seq'], 'default_release_seq': 1,
                    'range_match': 'overlap_inclusive_quarters', 'year_start': 'Q1', 'year_end': 'Q4',
                    'open_end': 'unbounded', 'unknown_end': 'stop_if_newer_or_tied_distinct_version'}), bundle)


def register_last_revision(actions):
    """Keep the shared CLI integration confined to register_ledger."""
    parser = actions.add_parser('last-revision', help='指定年・期を最後に改定した版を照会')
    parser.add_argument('ledger', nargs='+')
    parser.add_argument('--prefer')
    for option in ('statistic', 'series', 'period', 'date'):
        parser.add_argument('--' + option, required=True)
    parser.add_argument('--base', default=None)
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(handler=_cli_last_revision, canonical='ledger last-revision')


def _cli_last_revision(args):
    value = last_revision(args.ledger, args.statistic, args.series, args.period, args.date, base=args.base, prefer=args.prefer)
    lines = []
    if value.get('found'):
        row = value['selected']
        lines.append(f"最後の改定版: {row['vintage_id']}（公表日 {row['release_date']}、順番 {row['release_seq']}、partial={value['partial']}）")
    lines.extend(f"{item['where']}: {item['reason']}" for item in value['findings'])
    return value, '\n'.join(lines)
''',
    'datumseal.ledger.sources': r'''"""Ordered local ledger/pack inputs, without changing record validation rules."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from datumseal.envelope import envelope, finding
from .ledger import ValidationResult, validate_ledger


@dataclass(frozen=True)
class Sources:
    validated: ValidationResult
    sources: tuple[dict, ...]
    record_sources: tuple[int, ...]
    findings: tuple[dict, ...]

    def attach(self, value):
        value['sources'] = [dict(source) for source in self.sources]
        value['record_sources'] = list(self.record_sources)
        if value['type'] != 'ledger_result':
            selected = value['selected']
            value['selected_source'] = (self.record_sources[value['records'].index(selected)]
                                        if selected is not None else None)
        return value


def _issue(issue, level, source=None):
    where = f'line:{issue.line}' + (f':{issue.field}' if issue.field else '')
    if issue.related_line is not None:
        where += f';related_line:{issue.related_line}'
    if source is not None:
        where = f'source:{source};' + where
    return finding(level, issue.code, issue.reason, where)


def _stopped(command, code, findings, source=None, *, error_text=None):
    if command == 'ledger validate':
        value = dict(envelope('ledger_result', command, code, findings), ok=False, records=[],
                     sources=[source] if source else [], record_sources=[])
    else:
        prefix = 'asof' if command == 'ledger asof' else 'last-revision'
        value = dict(envelope('command_error', command, code, findings),
                     error=error_text or prefix + ' の入力が不正です：' + findings[0]['reason'])
    return value


def _source(path, kind, digest, pack_version=None):
    name = path.name if path.name not in ('', '..') else path.resolve().name
    return dict(kind=kind, name=name, sha256=digest, pack_version=pack_version, records=0)


def _key(row):
    # Exactly the existing within-ledger duplicate key. base is deliberately
    # absent: changing it is a separate design decision.
    return (row['statistic'], row['series'], row['vintage_id'],
            frozenset(row['change_types']), row['revision_start'])


def _key_text(key):
    return json.dumps([key[0], key[1], key[2], sorted(key[3]), key[4]], ensure_ascii=True)


def read_sources(inputs, command, *, prefer=None):
    """Return a verified bundle or a stopped result, without partial records.

    Original argument spellings are retained for --prefer; paths are only used
    for reading. Each input's existing validation gates run in argument order.
    """
    if isinstance(inputs, Sources):
        return inputs
    names = [str(inputs)] if isinstance(inputs, (str, Path)) else list(map(str, inputs))
    if not names or (prefer is not None and str(prefer) not in names):
        reason = '--prefer は位置引数として渡した入力と完全に同じ文字列で指定してください' if names else '入力を1つ以上指定してください'
        value = dict(envelope('command_error', command, 2,
                             [finding('stop', 'usage_error', reason, command)]), error=reason)
        return value
    from .pack import PackStopped, inspect_pack
    sources, groups, notes = [], {}, []
    preferred = names.index(str(prefer)) if prefer is not None else None
    for index, name in enumerate(names):
        path = Path(name)
        if path.is_dir():
            try:
                pack = inspect_pack(path)
            except PackStopped as error:
                return _stopped(command, 1, [error.finding],
                                error_text=error.finding['where'] + ': ' + error.finding['reason'])
            validated = pack.validated
            source = _source(path, 'pack', pack.manifest_sha256, pack.pack_version)
        else:
            if path.exists() and not path.is_file():
                from datumseal import ManifestError
                raise ManifestError('入力には台帳ファイルまたは記録集フォルダを指定してください')
            try:
                content = path.read_bytes()
            except OSError:
                # Do not retry after the first read failed: a later read could
                # silently validate a different snapshot. Keep ledger's existing
                # file_error code, reason, location and exit status.
                return _stopped(command, 2, [finding('stop', 'file_error',
                                '台帳ファイルを読み取れません', 'line:1')])
            else:
                validated = validate_ledger(path, content=content)
                source = _source(path, 'ledger', hashlib.sha256(content).hexdigest())
            if not validated.ok:
                if command == 'ledger validate':
                    stopped_codes = {'duplicate_record', 'revision_after_release', 'record_stopped', 'invalid_record'}
                    code = 1 if all(e.code in stopped_codes for e in validated.errors) else 2
                else:
                    code = 1 if validated.errors[0].code == 'invalid_record' else 2
                return _stopped(command, code, [_issue(issue, 'stop') for issue in validated.errors],
                                source if len(names) == 1 else None)
        sources.append(source)
        notes.extend(_issue(issue, 'continue', index if len(names) > 1 else None)
                     for issue in validated.warnings)
        for row in validated.records:
            groups.setdefault(_key(row), []).append((index, row))

    records, owners = [], []
    for key, entries in groups.items():
        first_index, first = entries[0]
        identical = all(row == first for _, row in entries)
        if not identical:
            choices = [(index, row) for index, row in entries if index == preferred]
            key_text = _key_text(key)
            if not choices:
                return _stopped(command, 1, [finding('stop', 'source_conflict',
                                '入力間で同じ鍵の記録が異なります：' + key_text, 'key:' + key_text)])
            owner, row = choices[0]
            notes.append(finding('continue', 'source_preferred',
                                 '指定した入力の記録を採用しました：' + key_text,
                                 f'source:{owner};key:' + key_text))
        else:
            owner, row = first_index, first
        if len(entries) > 1:
            # Report identical copies separately, without changing first ownership.
            unique = []
            for index, candidate in entries:
                if any(candidate == prior for prior in unique):
                    notes.append(finding('continue', 'duplicate_identical',
                                         '中身も同じ記録を1件にまとめました：' + _key_text(key),
                                         f'source:{index};key:' + _key_text(key)))
                else:
                    unique.append(candidate)
        records.append(row)
        owners.append(owner)
        sources[owner]['records'] += 1
    return Sources(ValidationResult(records=tuple(records)), tuple(sources), tuple(owners), tuple(notes))


def validate_sources(inputs, *, prefer=None):
    bundle = read_sources(inputs, 'ledger validate', prefer=prefer)
    if isinstance(bundle, dict):
        return bundle
    return bundle.attach(dict(envelope('ledger_result', 'ledger validate', 0, bundle.findings),
                              ok=True, records=list(bundle.validated.records)))
''',
    'datumseal.ledger.asof': r'''"""検査済みのローカル台帳から、指定暦日の時点で最新の版を選ぶ。"""
from datetime import date
from pathlib import Path
import re

from datumseal.envelope import envelope, finding

from .ledger import result_with_source


def _issue_finding(level, issue):
    where = f"line:{issue.line}" + (f":{issue.field}" if issue.field else "")
    if issue.related_line is not None:
        where += f";related_line:{issue.related_line}"
    return finding(level, issue.code, issue.reason, where)


def _invalid_input(findings, code=2):
    return dict(envelope("command_error", "ledger asof", code, findings),
                error="asof の入力が不正です：" + findings[0]["reason"])


def _valid_query(statistic, series, d, base):
    if any(not isinstance(name, str) or not name.strip() for name in (statistic, series)):
        return False
    if base is not None and not isinstance(base, str):
        return False
    if not isinstance(d, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d) is None:
        return False
    try:
        date.fromisoformat(d)
        for name in (statistic, series, base):
            if name is not None:
                name.encode("utf-8")
    except (ValueError, UnicodeError):
        return False
    return True


def asof(ledger: str | Path, statistic: str, series: str, d: str, *, base: str | None = None, prefer: str | None = None) -> dict:
    """指定条件の最大 (release_date, release_seq) を共通外枠で返す。

    日付は厳密な YYYY-MM-DD、基準は完全一致。省略の順番は既存契約どおり1。
    異なる版が最大順位で並ぶと終了1。同一版の別 change_types は残し、
    selected に代表1行、records に検査済みの全行を返す。入力は書き換えない。
    """
    if not _valid_query(statistic, series, d, base):
        return _invalid_input([finding("stop", "invalid_query",
            "統計・系列は空白以外の文字列、日付は実在する YYYY-MM-DD、基準は文字列で指定してください",
            "query")])
    from .sources import read_sources
    bundle = read_sources(ledger, 'ledger asof', prefer=prefer)
    if isinstance(bundle, dict):
        return bundle
    validated = bundle.validated
    findings = list(bundle.findings)

    candidates = [(line, row) for line, row in enumerate(validated.records, 1)
                  if row["statistic"] == statistic and row["series"] == series
                  and row["release_date"] <= d and row["release_kind"] != "withdrawal"
                  and (base is None or row.get("base", "") == base)]
    selected = None
    if not candidates:
        findings.append(finding("stop", "no_match", "該当なし：条件に合う版がありません", "query"))
    else:
        rank = lambda item: (item[1]["release_date"], item[1]["release_seq"])
        latest = max(map(rank, candidates))
        leaders = [(line, row) for line, row in candidates if rank((line, row)) == latest]
        versions = {(row["vintage_id"], row.get("base", "")) for _, row in leaders}
        if len(versions) > 1:
            findings.append(finding("stop", "ambiguous_release",
                "決められない：同じ公表日・release_seq の最大順位に複数の版があります",
                ";".join(f"line:{line}" for line, _ in leaders)))
        else:
            selected = leaders[0][1]
    return result_with_source(dict(envelope("asof_result", "ledger asof", 0 if selected is not None else 1, findings),
                query={"statistic": statistic, "series": series, "date": d, "base": base},
                records=list(validated.records), found=selected is not None, selected=selected,
                conditions={"release_date_lte": d, "exclude_release_kinds": ["withdrawal"],
                            "maximize": ["release_date", "release_seq"], "default_release_seq": 1}), bundle)
''',
}


if __name__ == '__main__':
    unittest.main()
