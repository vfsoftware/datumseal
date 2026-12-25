"""U-04 links: delegate selection to datumseal.ledger; retain portable ledger custody."""
from contextlib import contextmanager
import hashlib
import os
import stat
from pathlib import Path, PurePosixPath

import datumseal.ledger
from datumseal.ledger.ledger import _selected_version_lines

from .envelope import finding
from .manifest import ManifestError, _path_key, _relative, _stamp


@contextmanager
def _held_ledger(root, relative):
    """Hold the regular file through safe root-relative directory descriptors."""
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    file_descriptor = None
    try:
        parts = PurePosixPath(relative).parts
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        file_descriptor = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                  dir_fd=descriptor)
        if not stat.S_ISREG(os.fstat(file_descriptor).st_mode):
            raise ManifestError('台帳には通常ファイルが必要です')
        yield file_descriptor
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        os.close(descriptor)


def _descriptor_state(descriptor):
    before = _stamp(os.fstat(descriptor))
    os.lseek(descriptor, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    for chunk in iter(lambda: os.read(descriptor, 1024 * 1024), b''):
        digest.update(chunk)
    if _stamp(os.fstat(descriptor)) != before:
        raise ManifestError('読み取り中に台帳が変化しました。書き込みを止めて再実行してください')
    os.lseek(descriptor, 0, os.SEEK_SET)
    return digest.hexdigest(), before


def _ledger_state(root, relative):
    with _held_ledger(root, relative) as descriptor:
        return _descriptor_state(descriptor)


def inspect_vintage_pack(root, ledger):
    """Reject linked routes before scanning; let the public pack API gate A1 first."""
    relative = _relative(os.fspath(ledger))
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parts = PurePosixPath(relative).parts
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        mode = os.stat(parts[-1], dir_fd=descriptor, follow_symlinks=False).st_mode
        if stat.S_ISREG(mode):
            return None
        if not stat.S_ISDIR(mode):
            raise ManifestError('台帳にはリンクではない通常ファイルまたは記録集が必要です')
        from datumseal.ledger.pack import PackStopped, inspect_pack
        try:
            return inspect_pack(Path(root) / relative)
        except PackStopped as error:
            raise ManifestError('記録集が不正です：' + error.finding['reason']) from None
    except FileNotFoundError:
        # A missing ledger keeps the pre-pack message from freeze_vintages.
        return None
    except NotADirectoryError:
        # O_NOFOLLOW reports a symlink as ENOTDIR too: refuse linked routes, and
        # treat only a path below a regular file as "not a frozen regular file".
        walk = Path(root)
        for part in PurePosixPath(relative).parts:
            walk = walk / part
            if walk.is_symlink():
                raise ManifestError('台帳にはリンクではない通常ファイルまたは記録集が必要です') from None
        return None
    finally:
        os.close(descriptor)


def _check_frozen_pack(root, relative, pack, files):
    """Bind public inspection and selection to the outer inventory's exact hashes."""
    from .manifest import load_manifest
    inventory = {_path_key(f['path']): f for f in files}
    names = ('records.jsonl', 'PROVENANCE.md', 'pack.json', 'manifest.json')
    frozen = {}
    for name in names:
        path = relative + '/' + name
        entry = inventory.get(_path_key(path))
        if entry is None:
            raise ManifestError('記録集の全ファイルを凍結対象にしてください（無視・除外不可）')
        frozen[name] = entry
    changed = '読み取り中に記録集が変化しました。書き込みを止めて再実行してください'
    if frozen['manifest.json']['sha256'] != pack.manifest_sha256:
        raise ManifestError(changed)
    # Read the inspected manifest through a held regular file, then bind every
    # payload hash to it. PackInput's public shape and datumseal.ledger gates stay intact.
    with _held_ledger(root, frozen['manifest.json']['path']) as descriptor:
        state = _descriptor_state(descriptor)
        if state[0] != pack.manifest_sha256:
            raise ManifestError(changed)
        inner = load_manifest(Path(f'/dev/fd/{descriptor}'))
        if (_descriptor_state(descriptor) != state
                or _ledger_state(root, frozen['manifest.json']['path']) != state):
            raise ManifestError(changed)
    for entry in inner['files']:
        outer = frozen.get(entry['path'])
        if (outer is None or (outer['sha256'], outer['size']) != (entry['sha256'], entry['size'])):
            raise ManifestError(changed)
    for entry in frozen.values():
        if _ledger_state(root, entry['path'])[0] != entry['sha256']:
            raise ManifestError(changed)
    return frozen


def freeze_vintages(root, files, *, asof=None, ledger=None, series=(), base=None, pack=None):
    """Return optional metadata + continue findings; never reimplement asof rules."""
    if asof is None and ledger is None and not series and base is None:
        return None, []
    if asof is None or ledger is None:
        raise ManifestError('--asof と --ledger は併せて指定してください')
    relative = _relative(os.fspath(ledger))
    pack_root = relative
    pack_files = _check_frozen_pack(root, relative, pack, files) if pack is not None else None
    if pack is not None:
        relative += '/records.jsonl'
    key = _path_key(relative)
    frozen = next((f for f in files if _path_key(f['path']) == key), None)
    if frozen is None:
        raise ManifestError('台帳は凍結対象の通常ファイルである必要があります（無視・除外不可）')
    relative = frozen['path']
    with _held_ledger(root, relative) as descriptor:
        # On macOS /dev/fd reopens this held regular file, never the mutable input
        # path. Rewind before each public call because duplicated FDs share offsets.
        path = Path(f'/dev/fd/{descriptor}')
        state = _descriptor_state(descriptor)
        if state[0] != frozen['sha256']:
            raise ManifestError('読み取り中に台帳が変化しました。書き込みを止めて再実行してください')
        checked = datumseal.ledger.validate_ledger(path)
        if not checked.ok:
            raise ManifestError('台帳が不正です：' + checked.errors[0].reason)
        queries = {(row['statistic'], row['series']) for row in checked.records}
        for pair in series:
            if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                    or any(not isinstance(name, str) or not name.strip() for name in pair)):
                raise ManifestError('版の対象は空でない統計・系列の組で指定してください')
            queries.add(tuple(pair))
        entries, notes = [], []
        for statistic, name in sorted(queries):
            os.lseek(descriptor, 0, os.SEEK_SET)
            value = datumseal.ledger.asof(path, statistic, name, asof, base=base)
            if value['exit_code'] == 2:
                raise ManifestError('版の入力が不正です：' + value['findings'][0]['reason'])
            if (_ledger_state(root, relative) != state
                    or _stamp(os.fstat(descriptor)) != state[1]):
                raise ManifestError('読み取り中に台帳が変化しました。書き込みを止めて再実行してください')
            selected = value['selected']
            if selected is not None:
                entry = dict(statistic=statistic, series=name, status='selected', code='selected',
                             reason='asof が選択した最新版', vintage_id=selected['vintage_id'],
                             release_date=selected['release_date'], release_seq=selected['release_seq'],
                             base=selected.get('base', ''))
            else:
                issue = next(f for f in value['findings']
                             if f['level'] == 'stop' and f['code'] in ('no_match', 'ambiguous_release'))
                reason = ('版の記録なし（曖昧）' if issue['code'] == 'ambiguous_release' else '版の記録なし')
                reason += '：' + issue['reason']
                entry = dict(statistic=statistic, series=name, status='unrecorded', code=issue['code'],
                             reason=reason, vintage_id=None, release_date=None, release_seq=None,
                             base=base if base is not None else '')
                notes.append(finding('continue', 'vintage_' + issue['code'], reason,
                                     f'vintages.entries:{len(entries)}'))
            # Preserve A2 warnings with query context; explain multiplicity in
            # terms of the vintage marks retained by this manifest.
            # asof appends its own multiplicity warning last, only for 2+ rows.
            count = len(_selected_version_lines(value['records'], selected)) if selected else 0
            multiplicity = value['findings'][-1] if count > 1 else None
            for note in value['findings']:
                if note['level'] == 'continue':
                    forwarded = dict(note, where=f'vintages.entries:{len(entries)};{note["where"]}')
                    if note is multiplicity and note['code'] == 'selected_is_one_of_many':
                        forwarded['reason'] = (
                            f'この版（vintage_id: {selected["vintage_id"]}）には台帳に {count} 件の記録があります。'
                            'manifest が残すのは版の印（vintage_id・公表日・順番）で、'
                            '記録ごとの内容ではありません。')
                    notes.append(forwarded)
            entries.append(entry)
        custody = dict(kind='ledger', path=relative, sha256=frozen['sha256'])
        if pack is not None:
            _check_frozen_pack(root, pack_root, pack, files)
            custody.update(kind='pack', pack_version=pack.pack_version,
                           pack_manifest_sha256=pack_files['manifest.json']['sha256'])
        return dict(asof=asof, base=base, ledger=custody, entries=entries), notes


def validate_vintages(manifest):
    """Cross-field custody checks beyond the versioned structural Schema."""
    marks = manifest['vintages']
    ledger = marks['ledger']
    key = _path_key(ledger['path'])
    frozen = next((f for f in manifest['files'] if _path_key(f['path']) == key), None)
    if frozen is None or frozen['sha256'] != ledger['sha256']:
        raise ManifestError('版の台帳と凍結ファイルの SHA-256 が対応しません')
    if manifest['schema_version'] >= 6 and ledger['kind'] == 'pack':
        path = PurePosixPath(ledger['path'])
        if path.name != 'records.jsonl' or path.parent == PurePosixPath('.'):
            raise ManifestError('記録集の台帳は記録集内の records.jsonl が必要です')
        manifest_key = _path_key((path.parent / 'manifest.json').as_posix())
        pack_manifest = next((f for f in manifest['files'] if _path_key(f['path']) == manifest_key), None)
        if pack_manifest is None or pack_manifest['sha256'] != ledger['pack_manifest_sha256']:
            raise ManifestError('記録集の manifest と凍結ファイルの SHA-256 が対応しません')
    seen = set()
    for entry in marks['entries']:
        pair = entry['statistic'], entry['series']
        if pair in seen:
            raise ManifestError('版の統計・系列が重複しています')
        seen.add(pair)


def compare_ledger(manifest, current):
    """Require the recorded ledger path and bytes, even after a content-only move."""
    if 'vintages' not in manifest:
        return []
    ledger = manifest['vintages']['ledger']
    actual = next((f for f in current if _path_key(f['path']) == _path_key(ledger['path'])), None)
    if actual is None:
        return [finding('stop', 'vintage_ledger_missing', '凍結時の版の台帳がありません', ledger['path'])]
    if actual['sha256'] != ledger['sha256']:
        return [finding('stop', 'vintage_ledger_changed', '凍結時の版の台帳から変更されています', ledger['path'])]
    return []


def seen_vintage_findings(manifest, rows, *, series=(), periods=()):
    """Add observations to results only; never modify a row or its hash chain."""
    if 'vintages' not in manifest:
        return []
    grouped = {}
    for entry in manifest['vintages']['entries']:
        grouped.setdefault(entry['series'], []).append(entry)
    notes = []
    for row in rows:
        if ('vintage_id' not in row or series and row['series'] not in series
                or periods and row['period'] is not None and row['period'] not in periods):
            continue
        candidates = grouped.get(row['series'], [])
        where = f'line:{row["sequence"]}'
        if len(candidates) > 1:
            notes.append(finding('continue', 'vintage_match_ambiguous',
                                 '複数の統計に同じ系列名があり、凍結版との対応を決められません', where))
        elif candidates:
            entry = candidates[0]
            if entry['status'] == 'unrecorded':
                notes.append(finding('continue', 'vintage_unrecorded',
                                     '版の記録なし：凍結版と既見の版を照合できません', where))
            elif row['vintage_id'] != entry['vintage_id']:
                notes.append(finding('continue', 'vintage_mismatch',
                                     '既見の vintage_id が凍結時の版と異なります', where))
    return notes
