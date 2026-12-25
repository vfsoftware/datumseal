"""ローカルの JSON Lines を検査する。取得やネット接続は行わない。"""

from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
import re


# Data contract, independent of the registry's future latest record version.
IMPLICIT_RECORD_VERSION = 5


def result_with_source(value, path, *, kind="ledger", pack_version=None):
    """Attach single-input provenance outside canonical revision records.

    A failed/unreadable input has no verified source. Never manufacture a hash
    or replace the existing stop finding with a hashing error in that case.
    """
    import hashlib
    from datumseal.envelope import record_result_version
    if value["type"] not in ("ledger_result", "asof_result", "last_revision_result"):
        return value
    from .sources import Sources
    if isinstance(path, Sources):
        return record_result_version(path.attach(value))
    sources = []
    if path is not None:
        path = Path(path)
        hashed = path / "manifest.json" if kind == "pack" else path
        try:
            digest = hashlib.sha256()
            with hashed.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError:
            if value["records"] or value["exit_code"] == 0:
                raise
        else:
            name = path.name if path.name not in ("", "..") else path.resolve().name
            sources.append(dict(kind=kind, name=name, sha256=digest.hexdigest(),
                                pack_version=pack_version, records=len(value["records"])))
    value["sources"] = sources
    value["record_sources"] = [0] * len(value["records"])
    if value["type"] != "ledger_result":
        value["selected_source"] = 0 if value["selected"] is not None else None
    return record_result_version(value)


RELEASE_KIND_ALIASES = dict(zip(
    ("速報", "年次改定", "包括改定・基準改定", "誤りの訂正", "取り下げ"),
    ("preliminary", "annual", "comprehensive", "correction", "withdrawal")))
CHANGE_TYPE_ALIASES = dict(zip(
    ("区分の付け替え", "測り方の変更", "元データの変更", "範囲の変更", "価格だけ", "数値の更新",
     "季節調整の更新", "基準年の変更", "表章の変更"),
    ("reclassification", "method", "source_data", "coverage", "price_only", "data_update",
     "seasonal_adjustment", "rebasing", "presentation")))


def _translate_values(record, kinds, changes):
    """Translate known strings only; leave wrong types for schema diagnostics."""
    row = dict(record) if isinstance(record, dict) else record
    if isinstance(row, dict):
        if isinstance(row.get("release_kind"), str):
            row["release_kind"] = kinds.get(row["release_kind"], row["release_kind"])
        if isinstance(row.get("change_types"), list):
            row["change_types"] = [changes.get(item, item) if isinstance(item, str) else item
                                   for item in row["change_types"]]
    return row


@dataclass(frozen=True)
class Issue:
    line: int
    code: str
    field: str
    reason: str
    related_line: int | None = None


@dataclass(frozen=True)
class ValidationResult:
    records: tuple[dict, ...] = ()
    errors: tuple[Issue, ...] = ()
    warnings: tuple[Issue, ...] = ()
    # Original declarations, before canonical v5 output; pack checks use these.
    input_versions: tuple[int | str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


def record_schema(version=3) -> dict:
    """同梱の JSON Schema を返す。呼び出しごとに独立した辞書。"""
    from datumseal.registry import require_version, schema_resource
    entry = require_version("revision_record", version)
    if version in entry.load_schema_only:
        raise ValueError("この記録の版は load_schema で読みます")
    return json.loads(schema_resource("revision_record", version).read_text(encoding="utf-8"))


def group_for_change_type(change_type: str) -> str:
    """閉じた選択肢から group を導出。未知の値は ValueError。"""
    if not isinstance(change_type, str):
        raise ValueError("change_types の選択肢にない値です")
    change_type = CHANGE_TYPE_ALIASES.get(change_type, change_type)
    if change_type not in CHANGE_TYPE_ALIASES.values():
        raise ValueError("change_types の選択肢にない値です")
    return {"reclassification": "classification", "presentation": "classification",
            "price_only": "price", "rebasing": "price"}.get(change_type, "within_classification")


class _InvalidRecord(ValueError):
    def __init__(self, field: str, reason: str):
        self.field = field
        super().__init__(reason)


def _field(parent: str, child: str) -> str:
    return f"{parent}.{child}" if parent else child


def _check_schema(value, schema: dict, field: str = "") -> None:
    """同梱スキーマ専用。汎用 JSON Schema 実装ではない。"""
    kind = schema.get("type")
    valid_type = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and (not isinstance(value, float) or value.is_integer())),
    }
    if kind is not None and not valid_type[kind]:
        raise _InvalidRecord(field, f"型は {kind} である必要があります")
    if "const" in schema and value != schema["const"]:
        raise _InvalidRecord(field, "対応する schema_version ではありません")
    if "enum" in schema and value not in schema["enum"]:
        raise _InvalidRecord(field, "選択肢にない値です")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                raise _InvalidRecord(_field(field, name), "必須項目がありません")
        properties = schema.get("properties", {})
        for name, item in value.items():
            try:
                name.encode("utf-8")
            except UnicodeError:
                raise _InvalidRecord(field, "UTF-8 で表現できない項目名です") from None
            if name in properties:
                _check_schema(item, properties[name], _field(field, name))
            elif schema.get("additionalProperties") is False:
                raise _InvalidRecord(_field(field, name), "定義されていない項目です")
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeError:
            raise _InvalidRecord(field, "UTF-8 で表現できない文字列です") from None
        if len(value) < schema.get("minLength", 0):
            raise _InvalidRecord(field, "空文字は使えません")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise _InvalidRecord(field, "文字列の形式が不正です（空白だけも不可）")
        if schema.get("format") == "date":
            try:
                date.fromisoformat(value)
            except ValueError:
                raise _InvalidRecord(field, "実在する YYYY-MM-DD の日付が必要です") from None
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise _InvalidRecord(field, "取り下げ以外は change_types が1つ以上必要です")
        if schema.get("uniqueItems") and any(item in value[:index] for index, item in enumerate(value)):
            raise _InvalidRecord(field, "配列の値が重複しています")
        for index, item in enumerate(value):
            if "items" in schema:
                _check_schema(item, schema["items"], f"{field}[{index}]")
    for condition in schema.get("allOf", []):
        try:
            _check_schema(value, condition["if"], field)
        except _InvalidRecord:
            branch = "else"
        else:
            branch = "then"
        _check_schema(value, condition.get(branch, {}), field)


def _revision_date(start: str) -> date:
    year = int(start[:4])
    month = (int(start[-1]) - 1) * 3 + 1 if "Q" in start else 1
    return date(year, month, 1)


def _quarter(period: str, *, end: bool = False) -> int:
    """Validated year/quarter to a sortable quarter; year end means Q4."""
    return int(period[:4]) * 4 + (int(period[-1]) - 1 if "Q" in period else 3 if end else 0)


def _selected_version_lines(records, selected):
    """Return one-based positions of non-withdrawals in the selected version."""
    def identity(row):
        return (row['statistic'], row['series'], row['release_date'], row['release_seq'],
                row['vintage_id'], row.get('base', ''))

    selected_identity = identity(selected)
    return [line for line, row in enumerate(records, 1)
            if row['release_kind'] != 'withdrawal' and identity(row) == selected_identity]


def _object_without_duplicates(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON のキーが重複しています")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError("JSON に NaN や Infinity は使えません")


def _base_warnings(records: list[dict]) -> tuple[Issue, ...]:
    warnings = []
    # 同一日の記録は一括して比較してから、次の日の比較元へ追加する。
    by_statistic = {}
    for line, record in enumerate(records, 1):
        base = record.get("base", "").strip()
        if not base:
            continue
        match = re.fullmatch(r"([0-9]{4})(?:年基準)?", base)
        if match is None or int(match[1]) == 0:
            warnings.append(Issue(line, "base_unorderable", "base", "基準名から年を読み取れず、基準の順序を比較できません"))
            continue
        by_statistic.setdefault(record["statistic"], []).append((record["release_date"], line, int(match[1])))
    for entries in by_statistic.values():
        entries.sort()
        highest = None
        pending = []
        previous_date = None
        for release_date, line, year in entries:
            if release_date != previous_date:
                for candidate in pending:
                    if highest is None or candidate[0] > highest[0]:
                        highest = candidate
                pending = []
                previous_date = release_date
            if highest is not None and year < highest[0]:
                warnings.append(Issue(line, "base_regression", "base",
                                      "前の公表日までに現れた基準より古い基準です", highest[1]))
            pending.append((year, line))
    return tuple(sorted(warnings, key=lambda issue: issue.line))


def validate_ledger(path: str | Path, *, content: bytes | None = None) -> ValidationResult:
    """先頭のエラーで停止。エラー時は部分的な records も返さない。

    warnings は停止しない印。line は1始まり、ファイル・空ファイルの
    エラーでは1。基準の比較は全行の検査成功後に行う。
    """
    canonical_version = IMPLICIT_RECORD_VERSION
    records = []
    input_versions = []
    record_warnings = []
    seen = {}
    line_number = 1

    def stopped(code: str, field: str, reason: str, related_line=None):
        return ValidationResult(errors=(Issue(line_number, code, field, reason, related_line),))

    try:
        # Optional immutable bytes allow callers to hash exactly what is
        # validated. All parsing, normalization and record checks below stay shared.
        from io import BytesIO
        if content is None:
            from datumseal.manifest import InputTooLarge
            from .sources import _read_ledger
            try:
                content = _read_ledger(path)
            except InputTooLarge as error:
                return stopped("file_error", "", str(error))
        with BytesIO(content) as stream:
            for line_number, raw_line in enumerate(stream, 1):
                text = raw_line.decode("utf-8")
                try:
                    record = json.loads(text, object_pairs_hook=_object_without_duplicates,
                                        parse_constant=_reject_constant)
                except (ValueError, RecursionError):
                    return stopped("invalid_json", "", "有効な JSON オブジェクトを1行に1件書いてください（空行・重複キー・非有限数は不可）")
                try:
                    from datumseal.contracts import validate_contract, ContractError, load_schema
                    version = record.get("schema_version", canonical_version) if isinstance(record, dict) else canonical_version
                    canonical = _translate_values(record, RELEASE_KIND_ALIASES, CHANGE_TYPE_ALIASES)
                    if type(version) is int and version in (2, 3, 4):
                        schema = record_schema(version) if version != 4 else load_schema("revision_record", 4)
                        legacy = _translate_values(canonical,
                            {v: k for k, v in RELEASE_KIND_ALIASES.items()},
                            {v: k for k, v in CHANGE_TYPE_ALIASES.items()})
                        if version in (3, 4):
                            _check_schema(legacy, schema)
                        try:
                            validate_contract(legacy, "revision_record")
                        except ContractError:
                            raise _InvalidRecord("schema_version", f"記録が v{version} の Schema に一致しません") from None
                    elif version == "1.0":
                        schema = record_schema("1.0")
                        legacy = _translate_values(canonical,
                            {v: k for k, v in RELEASE_KIND_ALIASES.items()},
                            {v: k for k, v in CHANGE_TYPE_ALIASES.items()})
                        _check_schema(legacy, schema)
                    elif type(version) is int and version == canonical_version:
                        schema = record_schema(canonical_version)
                        _check_schema(canonical, schema)
                        try:
                            validate_contract(dict(canonical, schema_version=canonical_version), "revision_record")
                        except ContractError:
                            raise _InvalidRecord("schema_version", f"記録が v{canonical_version} の Schema に一致しません") from None
                    else:
                        raise _InvalidRecord("schema_version", "未対応の記録 Schema の版です")
                    record = canonical
                    if record.get("exit_code") == 1 or any(f["level"] == "stop" for f in record.get("findings", ())):
                        return stopped("record_stopped", "findings", "記録に停止の判定が付いています")
                    record_warnings.extend(Issue(line_number, f["code"], f["where"], f["reason"])
                                           for f in record.get("findings", ()))
                    if _revision_date(record["revision_start"]) > date.fromisoformat(record["release_date"]):
                        return stopped("revision_after_release", "revision_start", "改定の開始が公表日より後です")
                    end = record.get("revision_end")
                    if end is not None and end != "open":
                        end_quarter = _quarter(end, end=True)
                        if end_quarter < _quarter(record["revision_start"]):
                            return stopped("invalid_record", "revision_end", "改定の終わりが始まりより前です")
                        released = date.fromisoformat(record["release_date"])
                        if end_quarter > released.year * 4 + (released.month - 1) // 3:
                            return stopped("invalid_record", "revision_end", "改定の終わりが公表日の属する期より後です")
                except _InvalidRecord as error:
                    return stopped("invalid_record", error.field, str(error))
                key = (record["statistic"], record["series"], record["vintage_id"],
                       frozenset(record["change_types"]), record["revision_start"])
                if key in seen:
                    return stopped("duplicate_record", "change_types", "統計・系列・版・change_types・revision_start が重複しています", seen[key])
                seen[key] = line_number
                record.setdefault("release_seq", schema["properties"]["release_seq"]["default"])
                input_versions.append(version)
                record["schema_version"] = canonical_version
                records.append(record)
    except UnicodeError:
        return stopped("encoding_error", "", "台帳は UTF-8 で保存してください")
    except OSError:
        return stopped("file_error", "", "台帳ファイルを読み取れません")
    if not records:
        return stopped("empty_ledger", "", "台帳に記録がありません")
    warnings = tuple(sorted((*record_warnings, *_base_warnings(records)), key=lambda issue: issue.line))
    return ValidationResult(records=tuple(records), warnings=warnings, input_versions=tuple(input_versions))
