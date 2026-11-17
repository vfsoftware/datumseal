"""A4's scoped C0 extension; existing contracts and registries stay untouched."""
from importlib.resources import files
import json

from .contracts import ContractError, check_schema, validate_contract as _validate_existing
from .envelope import envelope

SCHEMA_VERSION = 1


def load_schema(version=None):
    version = SCHEMA_VERSION if version is None else version
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ContractError("未対応の seen_log 契約版です")
    schema = json.loads(files("datumseal").joinpath(
        "schemas", f"seen_log.v{version}.schema.json").read_text(encoding="utf-8"))
    check_schema(schema)
    return schema


def validate_contract(value, name):
    """CLI boundary adapter: delegate every existing type without reinterpretation."""
    if name != "seen_log":
        return _validate_existing(value, name)
    if not isinstance(value, dict) or "schema_version" not in value:
        raise ContractError("schema_version が必要です")
    schema = load_schema(value["schema_version"])
    from datumseal.tables.schema import validate
    try:
        validate(value, schema)
    except ValueError:
        raise ContractError("seen_log が Schema に合いません") from None


def seen_envelope(command, exit_code=0, findings=(), *, generated_at=None):
    # Use the C0 constructor for shared fields, without mutating its version registry.
    value = envelope("command_error", command, exit_code, findings, generated_at=generated_at)
    return dict(value, type="seen_log", schema_version=SCHEMA_VERSION)
