"""U-06 folder adapter. A1 owns all manifest hashing and comparison."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat

import datumseal
from datumseal._directory import PACK_OPS, require_directory_ops
from datumseal.contracts import ContractError, validate_contract
from datumseal.envelope import finding, record_result_version
from datumseal.output import active_output
from datumseal.manifest import InputTooLarge, _json_bytes
from .ledger import ValidationResult, _object_without_duplicates, _reject_constant, validate_ledger


_PAYLOADS = {"records.jsonl", "PROVENANCE.md", "pack.json"}
_FILES = _PAYLOADS | {"manifest.json"}


class PackStopped(ValueError):
    """A pack failed a named check; messages contain no file contents."""

    def __init__(self, code, reason, where):
        self.finding = finding("stop", code, reason, where)
        super().__init__(reason)


def _stop(code, reason, where):
    raise PackStopped(code, reason, where)


def _check_inventory(root):
    try:
        present = {item.name for item in root.iterdir()}
        if present != _FILES:
            _stop("pack_inventory", "記録集に余計なファイルまたはファイルの欠けがあります",
                  ";".join(sorted(present ^ _FILES)))
        for name in sorted(_FILES):
            if not stat.S_ISREG((root / name).lstat().st_mode):
                _stop("pack_inventory", "記録集はリンクではない通常ファイル4つだけにしてください", name)
    except OSError:
        _stop("pack_inventory", "記録集のファイル一覧を読めません", "manifest.json:files")


@dataclass(frozen=True)
class PackInput:
    records_path: Path
    validated: ValidationResult
    manifest_sha256: str
    pack_version: str
    payload_size: int


def inspect_pack(root: Path) -> PackInput:
    """Verify A1 first, then metadata, then the complete ledger. Read only."""
    root = Path(root)
    manifest_path = root / "manifest.json"
    output = active_output.get()
    guard = {}
    if output is not None:
        replace_allowed = output.replace_allowed
        output.replace_allowed = False
        guard = {"_protect_file": output.protect}
    try:
        if root.is_symlink() or manifest_path.is_symlink():
            _stop("pack_manifest", "記録集と manifest はリンクにできません", "manifest.json")
        expected_file = manifest_path.lstat()
        if not stat.S_ISREG(expected_file.st_mode):
            _stop("pack_manifest", "manifest は通常ファイルである必要があります", "manifest.json")
        # Parse and validate the exact bytes retained for provenance, without
        # reopening manifest.json after A1's integrity/path checks.
        from datumseal.manifest import _unique_object, validate_manifest
        require_directory_ops(PACK_OPS)
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open("manifest.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
            try:
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    actual = os.fstat(fd)
                    if not stat.S_ISREG(actual.st_mode) or not os.path.samestat(expected_file, actual):
                        _stop("pack_manifest", "manifest が読み取り前に変わりました", "manifest.json")
                    manifest_bytes = _json_bytes(stream)
            finally:
                os.close(fd)
        finally:
            os.close(directory)
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"), object_pairs_hook=_unique_object)
        except (ValueError, RecursionError):
            raise datumseal.ManifestError("凍結記録を UTF-8 JSON として読めません") from None
        validate_manifest(manifest)
        # A1 honors exclusions and ignores. Inventory checks below also cover
        # ignored entries and require the three payloads to have frozen hashes.
    except InputTooLarge as error:
        _stop("pack_manifest", str(error), "manifest.json")
    except (datumseal.ManifestError, OSError, UnicodeError):
        _stop("pack_manifest", "manifest が無いか壊れていて読み取れません", "manifest.json")
    payload_bytes = {}
    try:
        report = datumseal.compare(manifest, root, exclude=["manifest.json"],
                                         capture_paths=("pack.json", "records.jsonl"),
                                         captured_bytes=payload_bytes, **guard)
    except InputTooLarge as error:
        _stop("pack_manifest", str(error), "manifest.json:files")
    except (datumseal.ManifestError, OSError, UnicodeError):
        # A1 rejects links without a path. Diagnose the inventory only after
        # its comparison was attempted, to retain the required gate order.
        _check_inventory(root)
        _stop("pack_manifest", "manifest とファイルを照合できません", "manifest.json:files")

    differences = []
    for category in ("modified", "added", "removed", "moved"):
        for item in report[category]:
            differences.append(item["path"])
            if "old_path" in item:
                differences.append(item["old_path"])
    if not report["content_matches"] or not report["paths_match"]:
        _stop("pack_hash_mismatch", "manifest とファイルのハッシュまたは場所が一致しません",
              ";".join(sorted(set(differences))) or "manifest.json:files")
    frozen = {item["path"] for item in manifest["files"]}
    if frozen != _PAYLOADS:
        _stop("pack_inventory", "manifest の対象は本文3ファイルすべてである必要があります",
              ";".join(sorted(frozen ^ _PAYLOADS)))
    _check_inventory(root)

    try:
        metadata = json.loads(payload_bytes["pack.json"].decode("utf-8"),
                              object_pairs_hook=_object_without_duplicates, parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError):
        _stop("pack_metadata", "pack.json を重複キーのない UTF-8 JSON として読めません", "pack.json")
    try:
        validate_contract(metadata, "record_pack")
    except ContractError as error:
        # The bundled validator reports field paths and fixed reasons, not values.
        _stop("pack_metadata", str(error), "pack.json")

    records_path = root / "records.jsonl"
    validated = validate_ledger(records_path, content=payload_bytes["records.jsonl"])
    if not validated.ok:
        issue = validated.errors[0]
        _stop(issue.code, issue.reason, f"records.jsonl:line:{issue.line}" +
              (f":{issue.field}" if issue.field else ""))
    expected = int(metadata["record_schema"].removeprefix("record.v"))
    for line, version in enumerate(validated.input_versions, 1):
        if type(version) is not int or version != expected:
            _stop("pack_record_schema", "pack.json の record_schema と記録の版が一致しません",
                  f"pack.json:record_schema;records.jsonl:line:{line}:schema_version")
    if set(metadata["statistics"]) != {row["statistic"] for row in validated.records}:
        _stop("pack_statistics", "statistics と記録に含む統計の一覧が一致しません", "pack.json:statistics")
    if output is not None:
        output.replace_allowed = replace_allowed
    return PackInput(records_path, validated, hashlib.sha256(manifest_bytes).hexdigest(),
                     metadata["pack_version"], len(payload_bytes["pack.json"]) + len(payload_bytes["records.jsonl"]))


def validate_pack(root: Path) -> Path:
    """Retain the public path-returning API and all existing pack gates."""
    return inspect_pack(root).records_path


def _adapt(handler):
    def read(args):
        if args.canonical != "ledger validate":
            return _promote(handler(args))
        from .sources import validate_sources
        value = validate_sources(args.ledger, prefer=args.prefer)
        stops = sum(item['level'] == 'stop' for item in value['findings'])
        warnings = sum(item['level'] == 'continue' for item in value['findings'])
        human = f"台帳: {len(value.get('records', []))} 件、停止 {stops} 件、警告 {warnings} 件"
        if len(args.ledger) > 1 and value['findings']:
            human += "\n" + "\n".join(f"{item['where']}: {item['reason']}" for item in value['findings'])
        elif len(args.ledger) == 1 and Path(args.ledger[0]).is_dir() and stops:
            human = "\n".join(f"{item['where']}: {item['reason']}" for item in value['findings'])
        return _promote((value, human))
    return read


def _promote(result):
    value, human = result
    return record_result_version(value), human


def register_pack_inputs(actions):
    """Wrap only the three registered ledger commands, preserving file input."""
    for command in ("validate", "asof", "last-revision"):
        parser = actions.choices[command]
        parser.set_defaults(handler=_adapt(parser.get_default("handler")))
