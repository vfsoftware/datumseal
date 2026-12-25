"""Ordered local ledger/pack inputs, without changing record validation rules."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from datumseal.envelope import envelope, finding
from .ledger import ValidationResult, validate_ledger


MAX_LEDGER_BYTES = 32 * 1024 * 1024
MAX_TOTAL_LEDGER_BYTES = 128 * 1024 * 1024
_TOTAL_LIMIT_ERROR = '入力の合計サイズの上限（128 MiB）を超えました'


def _read_ledger(path, limit=None):
    from datumseal.manifest import InputTooLarge
    if limit is None:
        limit = MAX_LEDGER_BYTES
    with Path(path).open('rb') as stream:
        content = stream.read(limit + 1)
    if len(content) > limit:
        if limit < MAX_LEDGER_BYTES:
            raise InputTooLarge(_TOTAL_LIMIT_ERROR)
        raise InputTooLarge(f'台帳のサイズ上限（{MAX_LEDGER_BYTES} バイト）を超えました')
    return content


@dataclass(frozen=True)
class Sources:
    validated: ValidationResult
    sources: tuple[dict, ...]
    record_sources: tuple[int, ...]
    findings: tuple[dict, ...]
    # Parallel to records; never add provenance fields to canonical records.
    record_locations: tuple[tuple[int, int], ...]

    def location(self, line):
        if len(self.sources) == 1:
            return f'line:{line}'
        source, original_line = self.record_locations[line - 1]
        return f'source:{source};line:{original_line}'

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


def _stopped(command, code, findings, source=None, *, error_text=None, source_index=None):
    if source_index is not None:
        findings = [dict(item, where=f'source:{source_index};' + item['where']) for item in findings]
        error_text = findings[0]['where'] + ': ' + findings[0]['reason']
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
    remaining = MAX_TOTAL_LEDGER_BYTES
    preferred = names.index(str(prefer)) if prefer is not None else None
    for index, name in enumerate(names):
        path = Path(name)
        source_index = index if len(names) > 1 else None
        if path.is_dir():
            try:
                pack = inspect_pack(path)
            except PackStopped as error:
                return _stopped(command, 1, [error.finding],
                                error_text=error.finding['where'] + ': ' + error.finding['reason'],
                                source_index=source_index)
            remaining -= pack.payload_size
            if remaining < 0:
                return _stopped(command, 2, [finding('stop', 'file_error', _TOTAL_LIMIT_ERROR, 'line:1')],
                                source_index=source_index)
            validated = pack.validated
            source = _source(path, 'pack', pack.manifest_sha256, pack.pack_version)
        else:
            if path.exists() and not path.is_file():
                from datumseal import ManifestError
                reason = '入力には台帳ファイルまたは記録集フォルダを指定してください'
                if source_index is None:
                    raise ManifestError(reason)
                where = f'source:{source_index};' + command
                return dict(envelope('command_error', command, 2,
                                     [finding('stop', 'invalid_input', reason, where)]),
                            error=where + ': ' + reason)
            from datumseal.manifest import InputTooLarge
            try:
                content = _read_ledger(path, min(remaining, MAX_LEDGER_BYTES))
                remaining -= len(content)
            except InputTooLarge as error:
                return _stopped(command, 2, [finding('stop', 'file_error', str(error), 'line:1')],
                                source_index=source_index)
            except OSError:
                # Do not retry after the first read failed: a later read could
                # silently validate a different snapshot. Keep ledger's existing
                # file_error code, reason, location and exit status.
                return _stopped(command, 2, [finding('stop', 'file_error',
                                '台帳ファイルを読み取れません', 'line:1')], source_index=source_index)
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
                                source if len(names) == 1 else None, source_index=source_index)
        sources.append(source)
        notes.extend(_issue(issue, 'continue', index if len(names) > 1 else None)
                     for issue in validated.warnings)
        for line, row in enumerate(validated.records, 1):
            groups.setdefault(_key(row), []).append((index, line, row))

    records, owners, locations = [], [], []
    for key, entries in groups.items():
        first_index, first_line, first = entries[0]
        identical = all(row == first for _, _, row in entries)
        if not identical:
            choices = [(index, line, row) for index, line, row in entries if index == preferred]
            key_text = _key_text(key)
            if not choices:
                where = ''.join(f'source:{index};' for index, _, _ in entries[1:]) + 'key:' + key_text
                return _stopped(command, 1, [finding('stop', 'source_conflict',
                                '入力間で同じ鍵の記録が異なります：' + key_text, where)],
                                source_index=first_index)
            _, _, row = choices[0]
            notes.append(finding('continue', 'source_preferred',
                                 '指定した入力の記録を採用しました：' + key_text,
                                 f'source:{preferred};key:' + key_text))
            owner, original_line, row = next(entry for entry in entries if entry[2] == row)
        else:
            owner, original_line, row = first_index, first_line, first
        if len(entries) > 1:
            # Report identical copies separately, without changing first ownership.
            unique = []
            for index, _, candidate in entries:
                if any(candidate == prior for prior in unique):
                    notes.append(finding('continue', 'duplicate_identical',
                                         '中身も同じ記録を1件にまとめました：' + _key_text(key),
                                         f'source:{index};key:' + _key_text(key)))
                else:
                    unique.append(candidate)
        records.append(row)
        owners.append(owner)
        locations.append((owner, original_line))
        sources[owner]['records'] += 1
    return Sources(ValidationResult(records=tuple(records)), tuple(sources), tuple(owners), tuple(notes),
                   tuple(locations))


def validate_sources(inputs, *, prefer=None):
    bundle = read_sources(inputs, 'ledger validate', prefer=prefer)
    if isinstance(bundle, dict):
        return bundle
    return bundle.attach(dict(envelope('ledger_result', 'ledger validate', 0, bundle.findings),
                              ok=True, records=list(bundle.validated.records)))
