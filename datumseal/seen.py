"""Append-only, hash-linked seen observations; stdlib only, no external clocks."""
from contextlib import contextmanager
from datetime import datetime, timezone
import difflib
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import stat
import sys
import secrets
import unicodedata

from ._directory import SEEN_OPS, require_directory_ops
from ._seen_access import prepare_replacement, protect_staging_directory, restore_access
from .contracts import ContractError
from .envelope import finding
from .manifest import ManifestError, ManifestStopped
from .seen_contracts import SCHEMA_VERSION, seen_envelope, validate_contract

MAX_BYTES = 64 * 1024 * 1024
_STAGED_RECORD = "record"
ZERO_HASH = "0" * 64
ENTRY_FIELDS = {"series", "period", "who", "seen_at", "read_tool", "source", "clock_uncertain", "vintage_id", "reading"}


class SeenError(ManifestError):
    """Invalid arguments, unsupported version, or unreadable input (exit 2)."""


class SeenStopped(ManifestStopped):
    """Existing evidence has lost integrity (exit 1)."""


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _time(value, *, allow_offset=False):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or (not allow_offset and parsed.utcoffset().total_seconds() != 0):
            raise ValueError()
        # datetime truncates after six digits. Compare the remaining decimal
        # digits lexically, ignoring insignificant trailing zeroes.
        fraction = re.search(r"T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}([0-9]+)", value)
        tail = fraction.group(1).rstrip("0") if fraction else ""
        return parsed.astimezone(timezone.utc), tail
    except (ValueError, TypeError, AttributeError):
        raise SeenError("時刻は UTC の日時が必要です") from None


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _digest(row):
    return hashlib.sha256(_canonical({k: v for k, v in row.items() if k != "sha256"})).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("non-finite constant")


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)


@contextmanager
def _opened(path, *, append=False):
    flags = os.O_RDWR if append else os.O_RDONLY
    flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    fd = None
    finished = False
    try:
        try:
            fd = os.open(path, flags)
        except FileNotFoundError:
            if not append:
                raise
            yield None
            return
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (append and info.st_nlink != 1):
            raise SeenError("記録先はリンクではない通常ファイルが必要です")
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if append else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SeenError("記録が使用中です。後で再実行してください") from None
        yield fd
        finished = True
    except OSError:
        raise SeenError("既見記録を読み書きできません") from None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                if append:
                    _warn_seen_cleanup(finished, "元の記録を閉じる際にエラーが発生しました")
                elif finished:
                    raise SeenError("既見記録を閉じられません") from None


def _read_bytes(fd):
    if os.fstat(fd).st_size > MAX_BYTES:
        raise SeenError("既見記録のサイズ上限を超えています")
    parts = []
    remaining = MAX_BYTES + 1
    while remaining:
        part = os.read(fd, min(1024 * 1024, remaining))
        if not part:
            break
        parts.append(part)
        remaining -= len(part)
    raw = b"".join(parts)
    if len(raw) > MAX_BYTES:
        raise SeenError("既見記録のサイズ上限を超えています")
    return raw


def _decode_log(raw):
    if not raw:
        raise SeenStopped("既見記録が空です。元の記録を確認してください")
    rows = []
    for number, line in enumerate(raw.splitlines(keepends=True), 1):
        try:
            row = _json(line.decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            raise SeenStopped(f"既見記録の行が壊れています（line:{number}）") from None
        if isinstance(row, dict) and (type(row.get("schema_version")) is not int or row.get("schema_version") != SCHEMA_VERSION):
            raise SeenError(f"未対応の seen_log 契約版です（line:{number}）")
        try:
            validate_contract(row, "seen_log")
            if row.get("kind") != "record":
                raise ValueError()
        except ValueError:
            raise SeenStopped(f"既見記録の形が壊れています（line:{number}）") from None
        expected_previous = rows[-1]["sha256"] if rows else ZERO_HASH
        if (line != _canonical(row) + b"\n" or row["sequence"] != number
                or row["previous_sha256"] != expected_previous or row["sha256"] != _digest(row)):
            raise SeenStopped(f"既見記録のハッシュのつながりが切れています（line:{number}）")
        rows.append(row)
    return rows


def load_seen(path):
    with _opened(path) as fd:
        return _decode_log(_read_bytes(fd))


def _record(entry, sequence, previous, generated_at, command):
    if not isinstance(entry, dict) or set(entry) - ENTRY_FIELDS:
        raise SeenError("既見記録の入力項目が不正です")
    row = dict(seen_envelope(command, generated_at=generated_at), kind="record", sequence=sequence,
               previous_sha256=previous, sha256=ZERO_HASH,
               who="unspecified", read_tool="manual", source="manual", seen_at=None,
               clock_uncertain=False, reading=None)
    row.update(entry)
    try:
        validate_contract(row, "seen_log")
    except ContractError:
        raise SeenError("既見記録の入力が Schema に合いません") from None
    if row["reading"] and row["reading"]["columns_read"] > row["reading"]["header_columns"]:
        row["findings"].append(finding("continue", "unmapped_columns",
            "見出しを超える列も読みましたが系列名は未確定です。実際の列数を出所に残します", f"row:{row['reading']['row']}"))
    row["sha256"] = _digest(row)
    return row


def _warn_seen(message):
    try:
        print("警告: " + message, file=sys.stderr)
    except (OSError, ValueError):
        # A diagnostic failure must not change the operation result.
        pass


def _warn_seen_cleanup(published, message):
    status = "記録済みです。同じ操作を再実行しないでください。" if published else "今回の既見記録は未確定です。"
    _warn_seen(status + message)


def _remove_staged_file(stage_fd, attempts=1):
    for _ in range(attempts):
        try:
            os.unlink(_STAGED_RECORD, dir_fd=stage_fd)
        except FileNotFoundError:
            return True
        except OSError:
            continue
        return True
    return False


def _cleanup_stage(parent, directory, stage_fd, stage_info, staged_file, published):
    file_remains = staged_file and (published or not _remove_staged_file(stage_fd))
    if stage_fd is not None:
        try:
            os.close(stage_fd)
        except OSError:
            _warn_seen_cleanup(published, "準備フォルダを閉じる際にエラーが発生しました")
    if directory is None:
        return
    directory_unverified = stage_info is None
    if stage_info is not None:
        try:
            named_directory = os.stat(directory, dir_fd=parent, follow_symlinks=False)
            if (named_directory.st_dev, named_directory.st_ino) == (stage_info.st_dev, stage_info.st_ino):
                os.rmdir(directory, dir_fd=parent)
            else:
                directory_unverified = True
        except FileNotFoundError:
            pass
        except OSError:
            directory_unverified = True

    if file_remains or directory_unverified:
        location = directory + (f"/{_STAGED_RECORD}" if file_remains else "")
        instructions = (
            "管理担当は更新を止め、名前・所有者・種類を内容を開かずに確認してください。"
            "記録済みの一時リンクはログとデバイス・inodeが一致することを確認してください。"
            if published else
            "管理担当は更新を止め、名前・所有者・種類を内容を開かずに確認し、準備データをログに取り込まないでください。"
        )
        _warn_seen_cleanup(published, f"記録先の親フォルダ内に今回の準備物 {location} が残っている可能性があります。{instructions}")


def _publish_seen(path, fd, info, raw, payload):
    require_directory_ops(SEEN_OPS)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    published = False
    try:
        _publish_in_parent(parent, path.name, fd, info, raw, payload)
        published = True
    finally:
        try:
            os.close(parent)
        except OSError:
            _warn_seen_cleanup(published, "親フォルダを閉じる際にエラーが発生しました")


def _publish_in_parent(parent, name, fd, info, raw, payload):
    directory = None
    stage_fd = None
    stage_info = None
    staged_file = False
    published = False
    try:
        device = os.fstat(parent).st_dev
        candidate = ".datumseal-" + secrets.token_hex(16)
        os.mkdir(candidate, 0o700, dir_fd=parent)
        directory = candidate
        stage_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        stage_info = os.fstat(stage_fd)
        try:
            protect_staging_directory(stage_fd, device)
        except OSError:
            raise SeenError("既見記録を保護して準備できないため、更新を停止しました") from None
        temp_fd = os.open(_STAGED_RECORD, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=stage_fd)
        staged_file = True
        with os.fdopen(temp_fd, "wb") as stream:
            # Readers and writers opening the new pathname must not enter
            # until publication and staged-link cleanup complete.
            try:
                fcntl.flock(temp_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SeenError("記録が使用中です。後で再実行してください") from None
            if info is not None:
                try:
                    access = prepare_replacement(fd, temp_fd)
                except OSError:
                    raise SeenError("既見記録のアクセス制御を確認できないため、更新を停止しました") from None
            stream.write(raw)
            stream.write(payload)
            stream.flush()
            if info is not None:
                try:
                    restore_access(temp_fd, info, access)
                except OSError:
                    raise SeenError("既見記録のアクセス制御を保持・確認できないため、更新を停止しました") from None
            os.fsync(temp_fd)
            staged = os.fstat(temp_fd)
            named_stage = os.stat(_STAGED_RECORD, dir_fd=stage_fd, follow_symlinks=False)
            if (named_stage.st_dev, named_stage.st_ino) != (staged.st_dev, staged.st_ino):
                staged_file = False
                raise SeenStopped("検査中に既見記録の一時ファイルが変化しました")
            if staged.st_nlink != 1:
                raise SeenStopped("検査中に既見記録の一時ファイルのリンク数が変化しました")
            if fd is None:
                os.link(_STAGED_RECORD, name, src_dir_fd=stage_fd, dst_dir_fd=parent, follow_symlinks=False)
                published = True
                staged_file = not _remove_staged_file(stage_fd, attempts=2)
            else:
                current = os.fstat(fd)
                try:
                    named = os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    raise SeenStopped("検査中に既見記録が変化しました") from None
                if ((current.st_size, current.st_mtime_ns, current.st_ctime_ns, current.st_nlink)
                        != (info.st_size, info.st_mtime_ns, info.st_ctime_ns, 1)
                        or (named.st_dev, named.st_ino) != (current.st_dev, current.st_ino)):
                    raise SeenStopped("検査中に既見記録が変化しました")
                os.replace(_STAGED_RECORD, name, src_dir_fd=stage_fd, dst_dir_fd=parent)
                published = True
                staged_file = False
    except OSError as error:
        if not published:
            if isinstance(error, PermissionError):
                raise SeenError("既見記録の原子更新に必要なファイル・親フォルダの権限を確認してください") from None
            raise
        _warn_seen_cleanup(True, "一時ファイルを閉じる際にエラーが発生しました")
    finally:
        _cleanup_stage(parent, directory, stage_fd, stage_info, staged_file, published)


def append_seen(path, entries, *, generated_at=None, command="seen add", include_history=False):
    """Validate a batch and publish the complete log under nonblocking locks."""
    generated_at = generated_at or utc_now()
    _time(generated_at)
    entries = list(entries)
    # Reject invalid batches before even creating an output file.
    for entry in entries:
        _record(entry, 1, ZERO_HASH, generated_at, command)
    if not entries:
        return ([], []) if include_history else []
    path = Path(path)
    with _opened(path, append=True) as fd:
        info = os.fstat(fd) if fd is not None else None
        raw = _read_bytes(fd) if fd is not None else b""
        rows = _decode_log(raw) if fd is not None else []
        added = []
        previous = rows[-1]["sha256"] if rows else ZERO_HASH
        for index, entry in enumerate(entries, len(rows) + 1):
            row = _record(entry, index, previous, generated_at, command)
            added.append(row)
            previous = row["sha256"]
        payload = b"".join(_canonical(row) + b"\n" for row in added)
        if len(raw) + len(payload) > MAX_BYTES:
            raise SeenError("既見記録のサイズ上限を超えています")
        committed = (rows + added, added) if include_history else added
        _publish_seen(path, fd, info, raw, payload)
    return committed


def import_manual(path, source, *, generated_at=None, include_history=False):
    try:
        with Path(source).open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError()
        text = raw.decode("utf-8")
        entries = _json(text) if text.lstrip().startswith("[") else [_json(line) for line in text.splitlines()]
        if not isinstance(entries, list) or not entries:
            raise ValueError()
        clean = []
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("source", "manual") != "manual" or "reading" in entry:
                raise ValueError()
            clean.append(dict(entry, source="manual"))
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise SeenError("手動一覧は UTF-8 JSON 配列または JSON Lines の既見項目が必要です") from None
    return append_seen(path, clean, generated_at=generated_at, include_history=include_history)


def similar_series(rows, extra=()):
    names = sorted({r["series"] for r in rows} | set(extra))
    def key(name):
        return "".join(c for c in unicodedata.normalize("NFKC", name).casefold() if c.isalnum())
    pairs = []
    for index, left in enumerate(names):
        for right in names[index + 1:]:
            if difflib.SequenceMatcher(None, key(left), key(right), autojunk=False).ratio() >= 0.8:
                pairs.append([left, right])
    return pairs


def result(command, rows, *, exploratory=None, matches=(), findings=(), extra_series=(), generated_at=None):
    pairs = similar_series(rows, extra_series)
    notes = list(findings)
    if pairs:
        notes.append(finding("continue", "similar_series", "似た系列名があります。別系列として扱います", "series"))
    value = dict(seen_envelope(command, int(exploratory is True), notes, generated_at=generated_at),
                 kind="result", records=list(rows), matches=list(matches), exploratory=exploratory,
                 label="既見データからの探索" if exploratory else None, similar_series=pairs)
    validate_contract(value, "seen_log")
    return value


def check_seen(path, *, frozen_at=None, series=(), periods=(), vintage_id=None, now=None, rows=None,
               manifest=None):
    if manifest is not None:
        from .manifest import validate_manifest
        validate_manifest(manifest)
        frozen_at = manifest["created_at"]
    rows = load_seen(path) if rows is None else rows
    now = now or utc_now()
    current = _time(now)
    frozen = _time(frozen_at, allow_offset=True) if frozen_at is not None else None
    matches, notes = [], []
    generated_times = [_time(row["generated_at"]) for row in rows]
    # A rollback undermines either side of the discontinuity, including another
    # series recorded before it. Do not let a series filter hide that evidence.
    clock_reversed = any(later < earlier for earlier, later in zip(generated_times, generated_times[1:]))
    for row, generated in zip(rows, generated_times):
        seen = _time(row["seen_at"]) if row["seen_at"] is not None else None
        uncertain = (clock_reversed or row["clock_uncertain"] or seen is None or generated > current
                     or (seen is not None and (seen > current or seen > generated))
                     or (frozen is not None and frozen > current))
        if uncertain:
            notes.append(finding("continue", "time_uncertain", "時刻が不明または時計に疑いがあるため既見とみなします", f"line:{row['sequence']}"))
        selected = ((not series or row["series"] in series)
                    and (not periods or row["period"] is None or row["period"] in periods)
                    and (vintage_id is None or "vintage_id" not in row or row["vintage_id"] == vintage_id))
        if frozen is not None and selected and (uncertain or seen <= frozen):
            matches.append(row)
    if matches:
        notes.append(finding("continue", "seen_before_freeze", "既見データからの探索", "analysis"))
    if manifest is not None:
        from .vintages import seen_vintage_findings
        notes.extend(seen_vintage_findings(manifest, rows, series=series, periods=periods))
    return result("seen check", rows, exploratory=bool(matches) if frozen else None,
                  matches=matches, findings=notes, extra_series=series, generated_at=now)


def seen_table(rows):
    def cell(value):
        if value is None:
            return "不明"
        # JSON string quoting also escapes tabs/newlines/control characters.
        return (json.dumps(value, ensure_ascii=False).replace("|", "\\|")
                .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    lines = ["| 系列 | 期間 | 版 | だれ | 見た時刻 (UTC) | 道具 | source |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        lines.append("| " + " | ".join(cell(row.get(k)) for k in
                     ("series", "period", "vintage_id", "who", "seen_at", "read_tool", "source")) + " |")
    pairs = similar_series(rows)
    if pairs:
        lines.append("似た系列名（別系列）: " + json.dumps(pairs, ensure_ascii=False)
                     .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    return "\n".join(lines)
