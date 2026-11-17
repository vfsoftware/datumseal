"""Bundled version registry and document-entry compatibility policy.

Every field change (including optional fields) needs a new Schema version:
additionalProperties is false. Versions are independent per type. Preserve old
files; construction defaults are registered per type (ledger results use v4).
Update the registry, Schema, DEMO_, U-05,
V-02 and documentation together when changing an output version. Tool versions
come separately from pyproject.toml.
"""
from dataclasses import dataclass
from importlib.resources import files
import json
from types import MappingProxyType


class ContractError(ValueError):
    """A contract definition or its JSON value is invalid."""


class UnsupportedSchemaVersion(ContractError):
    """The declared version cannot be interpreted by this tool."""


@dataclass(frozen=True)
class Contract:
    current: int
    default: int
    files: object
    without_schema: object
    old_policy: str = 'read_unchanged'
    load_schema_only: tuple = ()

    @property
    def readable(self):
        return tuple(self.without_schema) + tuple(self.files)


def _contract(current, default, paths, *, without_schema=None, load_schema_only=()):
    return Contract(current, default, MappingProxyType(paths),
                    MappingProxyType(without_schema or {}), load_schema_only=load_schema_only)


# Literal paths retain the historical filename exceptions. "1.0" is a string;
# booleans/floats must never alias integer versions. manifest v1 uses A1's
# handwritten integrity/path validator and has no bundled JSON Schema.
REGISTRY = MappingProxyType({
    'manifest': _contract(6, 6, {
        2: 'datumseal/schemas/manifest.v2.schema.json',
        3: 'datumseal/schemas/manifest.schema.json',
        4: 'datumseal/schemas/manifest.v4.schema.json',
        5: 'datumseal/schemas/manifest.v5.schema.json',
        6: 'datumseal/schemas/manifest.v6.schema.json',
    }, without_schema={1: 'legacy_handwritten_manifest_validation'}),
    'verify_result': _contract(4, 4, {
        2: 'datumseal/schemas/verify_result.v2.schema.json',
        3: 'datumseal/schemas/verify_result.schema.json',
        4: 'datumseal/schemas/verify_result.v4.schema.json',
    }),
    'rejected_rows': _contract(3, 3, {
        1: 'datumseal/tables/rejected_rows_v1.schema.json',
        2: 'datumseal/tables/rejected_rows.schema.json',
        3: 'datumseal/tables/rejected_rows_v3.schema.json',
    }),
    'revision_record': _contract(5, 2, {
        '1.0': 'datumseal/ledger/record.schema.json',
        2: 'datumseal/ledger/record.v2.schema.json',
        3: 'datumseal/ledger/record.v3.schema.json',
        4: 'datumseal/ledger/record.v4.schema.json',
        5: 'datumseal/ledger/record.v5.schema.json',
    }, load_schema_only=(4,)),
    'asof_result': _contract(4, 4, {
        1: 'datumseal/schemas/asof_result.v1.schema.json',
        2: 'datumseal/schemas/asof_result.v2.schema.json',
        3: 'datumseal/schemas/asof_result.v3.schema.json',
        4: 'datumseal/schemas/asof_result.v4.schema.json',
    }),
    'ledger_result': _contract(4, 4, {
        1: 'datumseal/schemas/ledger_result.v1.schema.json',
        2: 'datumseal/schemas/ledger_result.v2.schema.json',
        3: 'datumseal/schemas/ledger_result.v3.schema.json',
        4: 'datumseal/schemas/ledger_result.v4.schema.json',
    }),
    'last_revision_result': _contract(4, 4, {
        1: 'datumseal/schemas/last_revision_result.v1.schema.json',
        2: 'datumseal/schemas/last_revision_result.v2.schema.json',
        3: 'datumseal/schemas/last_revision_result.v3.schema.json',
        4: 'datumseal/schemas/last_revision_result.v4.schema.json',
    }),
    'record_pack': _contract(2, 1, {
        1: 'datumseal/ledger/record_pack.v1.schema.json',
        2: 'datumseal/ledger/record_pack.v2.schema.json',
    }),
    'seen_log': _contract(1, 1, {1: 'datumseal/schemas/seen_log.v1.schema.json'}),
    'command_error': _contract(1, 1, {1: 'datumseal/schemas/command_error.v1.schema.json'}),
    'markdown_result': _contract(1, 1, {1: 'datumseal/schemas/markdown_result.v1.schema.json'}),
    'schemas_result': _contract(1, 1, {1: 'datumseal/schemas/schemas_result.v1.schema.json'}),
})


def contract(name):
    try:
        return REGISTRY[name]
    except (KeyError, TypeError):
        raise ContractError('未対応の結果形式です') from None


def require_version(name, version):
    entry = contract(name)
    if not any(type(version) is type(v) and version == v for v in entry.readable):
        readable = ', '.join(map(str, entry.readable))
        # Never reflect the untrusted version value (it may contain private text).
        raise UnsupportedSchemaVersion(
            f'{name}: この道具が読める版は {readable} です。変換の道具は未提供')
    return entry


def schema_path(name, version=None):
    entry = contract(name)
    version = entry.default if version is None else version
    require_version(name, version)
    if version in entry.without_schema:
        raise ContractError(f'{name}: この旧形式には Schema がありません')
    return entry.files[version]


def schema_resource(name, version=None):
    package, relative = schema_path(name, version).split('/', 1)
    return files(package).joinpath(relative)


def document_findings(name, version):
    from .envelope import finding
    entry = require_version(name, version)
    if version != entry.current:
        return [finding('continue', 'old_schema_version',
                        f'{name}: 読める古い版 {version} をそのまま読みます（現在の版 {entry.current}）',
                        f'{name}:schema_version')]
    return []


def read_document(path, name):
    """Read a whole result/manifest, preserving it; return separate entry notes.

    Low-level validate_contract and ledger record readers deliberately emit no
    compatibility findings. Consumers of result JSON can use this entry API.
    """
    from pathlib import Path
    from .manifest import _unique_object, validate_manifest
    from .contracts import validate_contract
    value = json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=_unique_object)
    if not isinstance(value, dict) or 'schema_version' not in value:
        raise ContractError('schema_version が必要です')
    notes = document_findings(name, value['schema_version'])
    if name == 'manifest':
        validate_manifest(value)
    else:
        validate_contract(value, name)
    return value, notes


def run_document_command(args, *, handler):
    """Keep handlers' validation/stop order; add only document-entry findings.

    The diagnostic probe runs after the existing handler. It never supplies
    manifest data, replaces integrity checks, or changes seen's argument/chain
    gates. JSON and filesystem failures retain the existing C1 error boundary.
    """
    from pathlib import Path
    from .manifest import ManifestError, _unique_object
    from .envelope import envelope, finding
    path = getattr(args, 'manifest', None)
    if args.canonical not in ('verify', 'markdown', 'seen check') or path is None:
        return handler(args)

    def notes():
        raw = json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=_unique_object)
        if isinstance(raw, dict) and 'schema_version' in raw:
            return document_findings('manifest', raw['schema_version'])
        return []

    try:
        value, human = handler(args)
    except ManifestError as error:
        # SeenError and ManifestStopped subclasses own their existing gates.
        if type(error) is not ManifestError:
            raise
        try:
            notes()
        except UnsupportedSchemaVersion as unsupported:
            reason = str(unsupported)
            note = finding('stop', 'unsupported_schema_version', reason, 'manifest:schema_version')
            return dict(envelope('command_error', args.canonical, 2, [note]), error=reason), None
        except (OSError, ValueError, RecursionError):
            pass
        raise
    try:
        value['findings'].extend(notes())
    except (OSError, ValueError, RecursionError):
        pass  # A changed/unavailable diagnostic input cannot replace the result.
    return value, human


def schemas_result():
    from .envelope import envelope
    rows = [dict(type=name, current=entry.current, readable=list(entry.readable),
                 files=[dict(version=version, path=path) for version, path in entry.files.items()])
            for name, entry in REGISTRY.items()]
    return dict(envelope('schemas_result', 'schemas'), schemas=rows)


def _schemas(args):
    value = schemas_result()
    lines = [f"tool_version: {value['tool_version']}", 'type\tcurrent\treadable\tfiles']
    for row in value['schemas']:
        lines.append('\t'.join((row['type'], str(row['current']),
                                ', '.join(map(str, row['readable'])),
                                ', '.join(f"{f['version']}={f['path']}" for f in row['files']))))
    return value, '\n'.join(lines)


def register_schemas(commands):
    import argparse
    from functools import partial
    parser = commands.add_parser('schemas', help='現在の版・読める版・同梱 Schema の一覧')
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(handler=_schemas, canonical='schemas')
    # Register the compatibility adapter at the existing document entrances;
    # the CLI dispatcher and original handlers remain untouched.
    document_parsers = [commands.choices[name] for name in ('verify', 'compare', 'markdown')]
    seen = commands.choices['seen']
    actions = next(action for action in seen._actions if isinstance(action, argparse._SubParsersAction))
    document_parsers.append(actions.choices['check'])
    for document in document_parsers:
        document.set_defaults(handler=partial(run_document_command, handler=document.get_default('handler')))
