"""Append-only, hash-linked seen observations; stdlib only, no external clocks."""
from contextlib import contextmanager
from datetime import datetime, timezone
import difflib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import unicodedata

from .contracts import ContractError
from .envelope import finding
from .manifest import ManifestError, ManifestStopped
from .seen_contracts import SCHEMA_VERSION, seen_envelope, validate_contract

MAX_BYTES = 64 * 1024 * 1024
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
        return parsed.astimezone(timezone.utc)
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
    flags = (os.O_RDWR | os.O_APPEND | os.O_CREAT) if append else os.O_RDONLY
    flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    fd = None
    try:
        fd = os.open(path, flags, 0o600)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (append and info.st_nlink != 1):
            raise SeenError("記録先はリンクではない通常ファイルが必要です")
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if append else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SeenError("記録が使用中です。後で再実行してください") from None
        yield fd
    except OSError:
        raise SeenError("既見記録を読み書きできません") from None
    finally:
        if fd is not None:
            os.close(fd)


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


def append_seen(path, entries, *, generated_at=None, command="seen add"):
    """Validate a whole batch, then append under a nonblocking advisory file lock."""
    generated_at = generated_at or utc_now()
    _time(generated_at)
    entries = list(entries)
    # Reject invalid batches before even creating an output file.
    for entry in entries:
        _record(entry, 1, ZERO_HASH, generated_at, command)
    if not entries:
        return []
    with _opened(path, append=True) as fd:
        info = os.fstat(fd)
        raw = _read_bytes(fd)
        rows = _decode_log(raw)
        added = []
        previous = rows[-1]["sha256"] if rows else ZERO_HASH
        for index, entry in enumerate(entries, len(rows) + 1):
            row = _record(entry, index, previous, generated_at, command)
            added.append(row)
            previous = row["sha256"]
        payload = b"".join(_canonical(row) + b"\n" for row in added)
        if len(raw) + len(payload) > MAX_BYTES:
            raise SeenError("既見記録のサイズ上限を超えています")
        current = os.fstat(fd)
        named = os.stat(path, follow_symlinks=False)
        if (current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (info.st_size, info.st_mtime_ns, info.st_ctime_ns) or (named.st_dev, named.st_ino) != (current.st_dev, current.st_ino):
            raise SeenStopped("検査中に既見記録が変化しました")
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise OSError()
            view = view[written:]
        os.fsync(fd)
    return added


def import_manual(path, source, *, generated_at=None):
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
    return append_seen(path, clean, generated_at=generated_at)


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
