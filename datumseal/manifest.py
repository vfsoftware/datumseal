"""Versioned, portable SHA-256 manifests; no research content is serialized."""
from datetime import datetime, timezone
import codecs
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata

from .contracts import ContractError, SCHEMA_VERSION, validate_contract
from .ignores import DEFAULT_IGNORES, ignored, rules
from .envelope import envelope


class ManifestError(ValueError):
    """Invalid inventory, unsafe input, or unsupported/corrupt manifest."""


MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_CAPTURE_BYTES = 32 * 1024 * 1024


class InputTooLarge(ManifestError):
    """A bounded input exceeded its byte budget."""


def _json_bytes(stream):
    data = stream.read(MAX_JSON_BYTES + 1)
    if len(data) > MAX_JSON_BYTES:
        raise InputTooLarge(f"JSON のサイズ上限（{MAX_JSON_BYTES} バイト）を超えました")
    return data


def _json_text(path):
    with Path(path).open("rb") as stream:
        return _json_bytes(stream).decode("utf-8")


def _check_record_size(text):
    if len(text.encode("utf-8")) > MAX_JSON_BYTES:
        raise InputTooLarge(f"凍結記録のサイズ上限（{MAX_JSON_BYTES} バイト）を超えました")


def _write_record(path, text):
    _check_record_size(text)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    created = None
    try:
        try:
            created = os.fstat(fd)
            # Keep sole ownership even if constructing the text stream fails.
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n", closefd=False) as stream:
                stream.write(text)
                stream.flush()
                os.fsync(fd)
        except BaseException:
            try:
                created = os.fstat(fd)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        try:
            created = os.fstat(fd)
        except OSError:
            pass
        os.close(fd)
    except BaseException:
        try:
            if created is not None and os.path.samestat(created, os.lstat(path)):
                os.unlink(path)
        except OSError:
            pass
        raise


class ManifestStopped(ManifestError):
    """Readable input was stopped by a safety check (C1 exit 1)."""


def _relative(value):
    if (not isinstance(value, str) or not value or "\\" in value
            or "\0" in value or ":" in value):
        raise ManifestError("パスは POSIX 形式の相対パスで指定してください")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise ManifestError("パスは UTF-8 で表現できる文字列が必要です") from None
    p = PurePosixPath(value)
    if p.is_absolute() or ".." in p.parts or p.as_posix() != value or value == ".":
        raise ManifestError("正規化された相対パスが必要です")
    return value


def _path_key(value):
    """Validate a raw path and return its canonical comparison key only."""
    return unicodedata.normalize("NFC", _relative(value))


def _unique_paths(values):
    paths = {}
    for value in values:
        paths.setdefault(_path_key(value), value)
    return [paths[key] for key in sorted(paths)]


def _digest(manifest):
    payload = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    try:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ManifestError("凍結記録を UTF-8 JSON に正規化できません") from None
    return hashlib.sha256(raw).hexdigest()


def validate_manifest(manifest):
    """Reject unsupported schema, unsafe paths, duplicates, and digest mismatch."""
    keys = {"schema_version", "hash_algorithm", "created_at", "files",
            "excluded_paths", "manifest_sha256"}
    version = manifest.get("schema_version") if isinstance(manifest, dict) else None
    if type(version) is int and version in (2, 3, 4, 5, SCHEMA_VERSION):
        try:
            validate_contract(manifest, "manifest")
        except ContractError as error:
            raise ManifestError(str(error)) from None
        keys.add("tool_version")
        if version >= 3:
            keys.update(("ignore_rules", "text_hashes"))
        if version >= 4:
            keys.update(("type", "generated_at", "command", "exit_code", "findings"))
        if version >= 5 and "vintages" in manifest:
            keys.add("vintages")
    if not isinstance(manifest, dict) or set(manifest) != keys:
        raise ManifestError("凍結記録のフィールドが不正です")
    if (type(manifest["schema_version"]) is not int
            or manifest["schema_version"] not in (1, 2, 3, 4, 5, SCHEMA_VERSION)):
        raise ManifestError("未対応の凍結形式です")
    if manifest["hash_algorithm"] != "sha256":
        raise ManifestError("未対応のハッシュ方式です")
    try:
        created = datetime.fromisoformat(manifest["created_at"])
        if created.tzinfo is None:
            raise ValueError
    except (TypeError, ValueError):
        raise ManifestError("created_at はタイムゾーン付き日時が必要です") from None
    if not isinstance(manifest["excluded_paths"], list):
        raise ManifestError("excluded_paths が不正です")
    excluded = [_path_key(p) for p in manifest["excluded_paths"]]
    if len(excluded) != len(set(excluded)):
        raise ManifestError("除外パスが重複しています")
    if not isinstance(manifest["files"], list) or not manifest["files"]:
        raise ManifestError("凍結対象が空です")
    paths = set()
    for entry in manifest["files"]:
        if not isinstance(entry, dict) or set(entry) != {"path", "role", "size", "sha256"}:
            raise ManifestError("ファイル記録が不正です")
        path = _path_key(entry["path"])
        if path in paths or path in excluded:
            raise ManifestError("Unicode 正規化後のファイルパスが重複しているか除外パスと衝突しています")
        paths.add(path)
        if entry["role"] not in ("document", "code", "data", "other"):
            raise ManifestError("未対応の役割です")
        if type(entry["size"]) is not int or entry["size"] < 0:
            raise ManifestError("ファイルサイズが不正です")
        if not isinstance(entry["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", entry["sha256"]):
            raise ManifestError("SHA-256 が不正です")
    if manifest["manifest_sha256"] != _digest(manifest):
        raise ManifestError("凍結記録のダイジェストが一致しません")
    if "vintages" in manifest:
        from .vintages import validate_vintages
        validate_vintages(manifest)
    if version >= 3:
        rules(manifest["ignore_rules"])
        text_paths = [_path_key(entry["path"]) for entry in manifest["text_hashes"]]
        if len(text_paths) != len(set(text_paths)) or not set(text_paths) <= paths:
            raise ManifestError("改行照合用ハッシュのパスが重複または対象外です")


def _stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _hash_file(name, directory_fd, *, capture_limit=None):
    # O_NONBLOCK prevents a replaced FIFO from hanging before fstat rejects it.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ManifestError("通常ファイル以外は凍結できません")
        digest = hashlib.sha256()
        normalized = hashlib.sha256()
        decoder = codecs.getincrementaldecoder("utf-8")("strict")
        is_text = True
        carry = b""
        chunks = [] if capture_limit is not None else None
        while True:
            size = 1024 * 1024
            if capture_limit is not None:
                size = min(size, capture_limit + 1)
            chunk = stream.read(size)
            if not chunk:
                break
            digest.update(chunk)
            if chunks is not None:
                capture_limit -= len(chunk)
                if capture_limit < 0:
                    raise InputTooLarge(f"記録集本文の合計が上限（{MAX_CAPTURE_BYTES} バイト）を超えました")
                chunks.append(chunk)
            if is_text:
                try:
                    decoder.decode(chunk)
                    if b"\0" in chunk:
                        is_text = False
                except UnicodeDecodeError:
                    is_text = False
            combined = carry + chunk
            carry = b"\r" if combined.endswith(b"\r") else b""
            normalized.update((combined[:-1] if carry else combined).replace(b"\r\n", b"\n"))
        normalized.update(carry)
        if is_text:
            try:
                decoder.decode(b"", final=True)
            except UnicodeDecodeError:
                is_text = False
        after = os.fstat(stream.fileno())
    final = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    if _stamp(before) != _stamp(after) or _stamp(after) != _stamp(final):
        raise ManifestError("読み取り中にファイルが変化しました。書き込みを止めて再実行してください")
    result = {"sha256": digest.hexdigest(), "size": after.st_size}
    if is_text:
        result["text_sha256"] = normalized.hexdigest()
    if chunks is not None:
        result["content"] = b"".join(chunks)
    return result


def scan(root, exclude=(), *, ignore=(), text_hashes=None,
         capture_paths=(), captured_bytes=None, _protect_file=None):
    """Read every regular file, never silently skipping unreadable entries.

    If a ``captured_bytes`` mapping is supplied, store the raw hashed bytes
    of ``capture_paths`` there, keyed by scanned root-relative POSIX paths.
    Selection uses the same Unicode keys as exclusions; ignored, excluded and
    absent paths are not captured. Inventory entries never contain raw bytes.
    """
    root = Path(root)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ManifestError("ルートにはリンクではないディレクトリを指定してください")
    excluded = {_path_key(p) for p in exclude}
    patterns = rules(ignore)
    capture_keys = {_path_key(p) for p in capture_paths} if captured_bytes is not None else set()
    files = []
    seen = set()

    def visit(directory_fd, prefix=""):
        # All descendants are accessed relative to held directory descriptors.
        # A parent renamed/replaced by a link cannot redirect these reads.
        with os.scandir(directory_fd) as entries:
            for item in sorted(entries, key=lambda e: e.name):
                rel = prefix + item.name
                key = _path_key(rel)
                if ignored(key, patterns):
                    continue
                if key in seen:
                    raise ManifestStopped("Unicode 正規化後のパスが衝突しています")
                seen.add(key)
                mode = os.stat(item.name, dir_fd=directory_fd, follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode):
                    child = os.open(item.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                    dir_fd=directory_fd)
                    try:
                        visit(child, rel + "/")
                    finally:
                        os.close(child)
                elif stat.S_ISREG(mode):
                    if key not in excluded:
                        if _protect_file is not None:
                            _protect_file(root / rel)
                        if key in capture_keys:
                            remaining = MAX_CAPTURE_BYTES - sum(map(len, captured_bytes.values()))
                            hashes = _hash_file(item.name, directory_fd, capture_limit=max(0, remaining))
                            captured_bytes[rel] = hashes.pop("content")
                        else:
                            hashes = _hash_file(item.name, directory_fd)
                        text_digest = hashes.pop("text_sha256", None)
                        if text_hashes is not None and text_digest is not None:
                            text_hashes.append({"path": rel, "sha256": text_digest})
                        files.append({"path": rel, "role": "other", **hashes})
                else:
                    raise ManifestStopped("シンボリックリンク・特殊ファイルは対象にできません")

    directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        visit(directory_fd)
    finally:
        os.close(directory_fd)
    return sorted(files, key=lambda f: f["path"])


def select(files, selectors):
    """Expand explicit file/directory selectors against the scanned inventory."""
    selected = set()
    for selector in selectors:
        if selector != ".":
            selector = _path_key(selector)
        matches = {f["path"] for f in files if selector == "." or _path_key(f["path"]) == selector
                   or _path_key(f["path"]).startswith(selector + "/")}
        if not matches:
            raise ManifestError("指定対象に通常ファイルがありません")
        selected.update(matches)
    return selected


def freeze(root, *, documents=(), code=(), data=(), exclude=(), ignore=(), default_ignores=True,
           asof=None, ledger=None, vintage_series=(), base=None, _protect_file=None):
    """Return a new manifest; role selectors are root-relative POSIX paths."""
    excluded = _unique_paths(exclude)
    patterns = rules([*(DEFAULT_IGNORES if default_ignores else ()), *ignore])
    from .vintages import freeze_vintages, inspect_vintage_pack
    if (asof is None) != (ledger is None):
        raise ManifestError('--asof と --ledger は併せて指定してください')
    pack = inspect_vintage_pack(root, ledger) if ledger is not None else None
    text_hashes = []
    guard = {} if _protect_file is None else {'_protect_file': _protect_file}
    files = scan(root, excluded, ignore=patterns, text_hashes=text_hashes, **guard)
    vintages, vintage_findings = freeze_vintages(root, files, asof=asof, ledger=ledger,
                                              series=vintage_series, base=base, pack=pack)
    roles = {}
    for role, selectors in (("document", documents), ("code", code), ("data", data)):
        for path in select(files, selectors):
            if path in roles and roles[path] != role:
                raise ManifestError("同じファイルに複数の役割は指定できません")
            roles[path] = role
    for entry in files:
        entry["role"] = roles.get(entry["path"], "other")
        if vintages and _path_key(entry["path"]) == _path_key(vintages["ledger"]["path"]):
            entry["role"] = roles.get(entry["path"], "data")
    manifest = {
        **envelope("manifest", "freeze"),
        "hash_algorithm": "sha256",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "files": files, "excluded_paths": excluded,
        "ignore_rules": patterns, "text_hashes": sorted(text_hashes, key=lambda f: f["path"]),
    }
    if vintages is not None:
        manifest["vintages"] = vintages
        manifest["findings"].extend(vintage_findings)
    manifest["manifest_sha256"] = _digest(manifest)
    validate_manifest(manifest)
    return manifest


def write_manifest(manifest, path):
    """Save readable UTF-8 JSON exclusively; existing records are never replaced."""
    validate_manifest(manifest)
    text = json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    _write_record(path, text)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError("JSON のキーが重複しています")
        result[key] = value
    return result


def load_manifest(path):
    """Load a v1–v6 manifest, preserving its original integrity digest."""
    try:
        manifest = json.loads(_json_text(path),
                              object_pairs_hook=_unique_object)
    except ManifestError:
        raise
    except (ValueError, RecursionError):
        raise ManifestError("凍結記録を UTF-8 JSON として読めません") from None
    validate_manifest(manifest)
    return manifest
