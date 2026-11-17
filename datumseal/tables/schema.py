"""Offline validator for the vocabulary used by the bundled JSON Schema.

This deliberately supports a strict subset of Draft 2020-12. Unknown keywords
and non-local references fail closed; it is not a general meta-schema engine.
The schema artifact also works with general Draft 2020-12 validators.
"""
from datetime import date, datetime
import json
import math
import re


TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}
KEYWORDS = {
    "$schema", "$id", "$defs", "$ref", "title", "description", "type",
    "properties", "required", "additionalProperties", "items", "minItems",
    "maxItems", "minimum", "minLength", "pattern", "format", "enum", "const",
    "allOf", "anyOf", "uniqueItems", "default", "if", "then", "else",
}


def load_schema(version: int = 3) -> dict:
    from datumseal.registry import schema_resource
    return json.loads(schema_resource("rejected_rows", version).read_text(encoding="utf-8"))


def check_schema(schema: dict) -> None:
    """Check every used keyword, its shape, and local reference targets."""
    def walk(node):
        if not isinstance(node, dict) or set(node) - KEYWORDS:
            raise ValueError("Schemaに未対応または不正なキーワードがあります。")
        for key in ("$schema", "$id", "title", "description"):
            if key in node and not isinstance(node[key], str):
                raise ValueError("Schemaの注記は文字列が必要です。")
        if "type" in node:
            types = node["type"] if isinstance(node["type"], list) else [node["type"]]
            if not types or any(not isinstance(t, str) or t not in TYPES for t in types) or len(set(types)) != len(types):
                raise ValueError("Schemaの型が不正です。")
        for key in ("$defs", "properties"):
            if key in node:
                if not isinstance(node[key], dict):
                    raise ValueError("Schemaの定義はオブジェクトが必要です。")
                for child in node[key].values():
                    walk(child)
        if "required" in node:
            value = node["required"]
            if not isinstance(value, list) or any(not isinstance(k, str) for k in value) or len(set(value)) != len(value):
                raise ValueError("Schemaのrequiredが不正です。")
            if "properties" in node and not set(value) <= node["properties"].keys():
                raise ValueError("Schemaの必須プロパティが未定義です。")
        if "additionalProperties" in node and type(node["additionalProperties"]) is not bool:
            raise ValueError("SchemaのadditionalPropertiesは真偽値が必要です。")
        if "$ref" in node:
            ref = node["$ref"]
            if not isinstance(ref, str) or not ref.startswith("#/$defs/") or ref[8:] not in schema.get("$defs", {}):
                raise ValueError("Schemaの参照先がありません。")
        for key in ("minItems", "maxItems", "minimum", "minLength"):
            if key in node and (type(node[key]) is not int or node[key] < 0):
                raise ValueError("Schemaの下限・上限が不正です。")
        if "pattern" in node:
            if not isinstance(node["pattern"], str):
                raise ValueError("Schemaのpatternは文字列が必要です。")
            try:
                re.compile(node["pattern"])
            except re.error as error:
                raise ValueError("Schemaのpatternが不正です。") from error
        if "format" in node and node["format"] not in ("date-time", "date"):
            raise ValueError("Schemaのformatが未対応です。")
        if "enum" in node and (not isinstance(node["enum"], list) or not node["enum"]):
            raise ValueError("Schemaのenumが不正です。")
        if "items" in node:
            walk(node["items"])
        if "uniqueItems" in node and type(node["uniqueItems"]) is not bool:
            raise ValueError("SchemaのuniqueItemsは真偽値が必要です。")
        for key in ("if", "then", "else"):
            if key in node:
                walk(node[key])
        for key in ("allOf", "anyOf"):
            if key in node:
                if not isinstance(node[key], list) or not node[key]:
                    raise ValueError("Schemaの条件が不正です。")
                for child in node[key]:
                    walk(child)
    walk(schema)
    # This contract needs no recursion. Refuse cycles rather than risking a loop.
    def refs(node):
        found = []
        if isinstance(node, dict):
            if "$ref" in node:
                found.append(node["$ref"][8:])
            for key, value in node.items():
                if key != "$defs":
                    found.extend(refs(value))
        elif isinstance(node, list):
            for value in node:
                found.extend(refs(value))
        return found
    def visit(name, trail):
        if name in trail:
            raise ValueError("Schemaの循環参照は未対応です。")
        for target in refs(schema["$defs"][name]):
            visit(target, trail | {name})
    for name in schema.get("$defs", {}):
        visit(name, set())


def validate(instance, schema: dict | None = None) -> None:
    """Raise ValueError for contract violations; never fetch remote resources."""
    if schema is None:
        version = instance.get("schema_version", 3) if isinstance(instance, dict) else 3
        schema = load_schema(version)
    check_schema(schema)

    def equal(left, right):
        # JSON booleans are not JSON numbers.
        if type(left) in (int, float) and type(right) in (int, float):
            return left == right
        if type(left) is list and type(right) is list:
            return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
        if type(left) is dict and type(right) is dict:
            return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
        return type(left) is type(right) and left == right

    def walk(value, node, path):
        def fail():
            raise ValueError(f"JSON Schema違反: {path}")
        if "$ref" in node:
            walk(value, schema["$defs"][node["$ref"][8:]], path)
        if "type" in node:
            names = node["type"] if isinstance(node["type"], list) else [node["type"]]
            matches = {"object": type(value) is dict, "array": type(value) is list,
                       "string": type(value) is str, "integer": type(value) is int or
                       (type(value) is float and math.isfinite(value) and value.is_integer()),
                       "number": type(value) is int or (type(value) is float and math.isfinite(value)),
                       "boolean": type(value) is bool, "null": value is None}
            if not any(matches[name] for name in names):
                fail()
        if "const" in node and not equal(value, node["const"]):
            fail()
        if "enum" in node and not any(equal(value, item) for item in node["enum"]):
            fail()
        if isinstance(value, dict):
            if any(key not in value for key in node.get("required", [])):
                fail()
            properties = node.get("properties", {})
            if node.get("additionalProperties") is False and set(value) - set(properties):
                fail()
            for key in value.keys() & properties.keys():
                walk(value[key], properties[key], f"{path}.{key}")
        if isinstance(value, list):
            if len(value) < node.get("minItems", 0) or len(value) > node.get("maxItems", len(value)):
                fail()
            if "items" in node:
                for index, item in enumerate(value):
                    walk(item, node["items"], f"{path}[{index}]")
            if node.get("uniqueItems"):
                encoded = [json.dumps(v, sort_keys=True, allow_nan=False) for v in value]
                if len(encoded) != len(set(encoded)):
                    fail()
        if type(value) in (int, float) and value < node.get("minimum", value):
            fail()
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeError:
                fail()
            if len(value) < node.get("minLength", 0) or ("pattern" in node and re.search(node["pattern"], value) is None):
                fail()
            if node.get("format") == "date-time":
                try:
                    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    fail()
                if parsed.tzinfo is None:
                    fail()
            if node.get("format") == "date":
                try:
                    date.fromisoformat(value)
                except ValueError:
                    fail()
        for branch in node.get("allOf", []):
            walk(value, branch, path)
        if "anyOf" in node:
            for branch in node["anyOf"]:
                try:
                    walk(value, branch, path)
                    break
                except ValueError:
                    continue
            else:
                fail()
        if "if" in node:
            try:
                walk(value, node["if"], path)
            except ValueError:
                branch = "else"
            else:
                branch = "then"
            walk(value, node.get(branch, {}), path)
    walk(instance, schema, "$")
