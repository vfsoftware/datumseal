"""Local version registry for C0 contracts; no schema URI is fetched.

Validation supports only the vocabulary used by bundled Draft 2020-12 schemas.
Unknown keywords, unsupported versions and non-local references fail closed.
"""
import json

from .registry import (REGISTRY, ContractError, require_version, schema_resource)
from .version import TOOL_VERSION

SCHEMA_VERSION = REGISTRY["manifest"].current


def check_schema(schema):
    from datumseal.tables.schema import check_schema as check
    try:
        if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
            raise ValueError("Draft 2020-12 の Schema が必要です")
        check(schema)
    except (ValueError, AttributeError) as error:
        raise ContractError(str(error)) from None


def load_schema(name, version=None):
    """Load a declared contract; use the registered construction defaults."""
    path = schema_resource(name, version)
    schema = json.loads(path.read_text(encoding="utf-8"))
    check_schema(schema)
    return schema


_SOURCE_RESULTS = ("ledger_result", "asof_result", "last_revision_result")


def validate_contract(value, name):
    """Validate the declared version; never reinterpret an unknown old version."""
    version = value.get("schema_version") if isinstance(value, dict) else None
    if version is None:
        raise ContractError("schema_version が必要です")
    entry = require_version(name, version)
    if version in entry.without_schema:
        from .manifest import validate_manifest
        validate_manifest(value)
        return
    root = load_schema(name, version)
    from datumseal.tables.schema import validate
    try:
        validate(value, root)
    except ValueError as error:
        raise ContractError(f"{name}: {error}") from None
    if name in _SOURCE_RESULTS and isinstance(version, int) and version >= 4:
        # JSON Schema cannot compare two arrays' lengths; this is the product-side check.
        if len(value["record_sources"]) != len(value["records"]):
            raise ContractError(f"{name}: record_sources の長さが records と一致しません")

        count = len(value["sources"])
        indices = value["record_sources"]
        selected = value.get("selected_source")
        if any(index >= count for index in indices) or (selected is not None and selected >= count):
            raise ContractError(f"{name}: source の添字が sources の範囲外です")
        from collections import Counter
        totals = Counter(indices)
        if any(totals[index] != source["records"] for index, source in enumerate(value["sources"])):
            raise ContractError(f"{name}: sources の records が record_sources の件数と一致しません")
