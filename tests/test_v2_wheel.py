"""V-02: build offline, install only the wheel, and read it back in isolation."""
import importlib.util
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("datumseal",)
# Deliberately literal: adding a distributed file must require review here.
EXPECTED_PACKAGE_FILES = set("""
datumseal/tables/__init__.py
datumseal/tables/cli.py
datumseal/tables/core.py
datumseal/tables/examples/rejected_rows_v1.json
datumseal/tables/examples/rejected_rows_v2.json
datumseal/tables/readers.py
datumseal/tables/rejected_rows.schema.json
datumseal/tables/rejected_rows_v1.schema.json
datumseal/tables/rejected_rows_v3.schema.json
datumseal/tables/schema.py
datumseal/__init__.py
datumseal/__main__.py
datumseal/_directory.py
datumseal/_seen_access.py
datumseal/cli.py
datumseal/comparison.py
datumseal/contracts.py
datumseal/envelope.py
datumseal/examples/DEMO_PROVENANCE.md
datumseal/examples/DEMO_asof_no_match.json
datumseal/examples/DEMO_asof_result.json
datumseal/examples/DEMO_asof_result_v2.json
datumseal/examples/DEMO_asof_result_v3.json
datumseal/examples/DEMO_asof_result_v4.json
datumseal/examples/DEMO_command_error.json
datumseal/examples/DEMO_last_revision_result.json
datumseal/examples/DEMO_last_revision_result_v2.json
datumseal/examples/DEMO_last_revision_result_v3.json
datumseal/examples/DEMO_last_revision_result_v4.json
datumseal/examples/DEMO_ledger_result.json
datumseal/examples/DEMO_ledger_result_v2.json
datumseal/examples/DEMO_ledger_result_v3.json
datumseal/examples/DEMO_ledger_result_v4.json
datumseal/examples/DEMO_ledger_result_multi_v4.json
datumseal/examples/DEMO_asof_result_multi_v4.json
datumseal/examples/DEMO_last_revision_result_multi_v4.json
datumseal/examples/DEMO_new_change_types_v5.jsonl
datumseal/examples/DEMO_pack_v2.json
datumseal/examples/DEMO_vintage_ledger_v5.jsonl
datumseal/examples/DEMO_revision_record_v5.json
datumseal/examples/DEMO_manifest.json
datumseal/examples/DEMO_manifest.md
datumseal/examples/DEMO_manifest_v5.json
datumseal/examples/DEMO_manifest_v6.json
datumseal/examples/DEMO_manifest_pack_v6.json
datumseal/examples/DEMO_markdown_result.json
datumseal/examples/DEMO_pack.json
datumseal/examples/DEMO_rejected_rows.json
datumseal/examples/DEMO_revision_record.json
datumseal/examples/DEMO_revision_record_v3.json
datumseal/examples/DEMO_revision_record_v4.json
datumseal/examples/DEMO_seen_add.json
datumseal/examples/DEMO_seen_check.json
datumseal/examples/DEMO_seen_list.json
datumseal/examples/DEMO_seen_log.jsonl
datumseal/examples/DEMO_seen_record.json
datumseal/examples/DEMO_seen_table.md
datumseal/examples/DEMO_seen_vintage_check.json
datumseal/examples/DEMO_verify_result.json
datumseal/examples/DEMO_vintage_ledger.jsonl
datumseal/examples/manifest.json
datumseal/examples/manifest.md
datumseal/examples/verify_result.json
datumseal/ignores.py
datumseal/manifest.py
datumseal/markdown.py
datumseal/output.py
datumseal/registry.py
datumseal/schemas/schemas_result.v1.schema.json
datumseal/examples/DEMO_schemas_result.json
datumseal/schemas/asof_result.v1.schema.json
datumseal/schemas/asof_result.v2.schema.json
datumseal/schemas/asof_result.v3.schema.json
datumseal/schemas/asof_result.v4.schema.json
datumseal/schemas/command_error.v1.schema.json
datumseal/schemas/last_revision_result.v1.schema.json
datumseal/schemas/last_revision_result.v2.schema.json
datumseal/schemas/last_revision_result.v3.schema.json
datumseal/schemas/last_revision_result.v4.schema.json
datumseal/schemas/ledger_result.v1.schema.json
datumseal/schemas/ledger_result.v2.schema.json
datumseal/schemas/ledger_result.v3.schema.json
datumseal/schemas/ledger_result.v4.schema.json
datumseal/schemas/manifest.schema.json
datumseal/schemas/manifest.v2.schema.json
datumseal/schemas/manifest.v4.schema.json
datumseal/schemas/manifest.v5.schema.json
datumseal/schemas/manifest.v6.schema.json
datumseal/schemas/markdown_result.v1.schema.json
datumseal/schemas/seen_log.v1.schema.json
datumseal/schemas/verify_result.schema.json
datumseal/schemas/verify_result.v2.schema.json
datumseal/schemas/verify_result.v4.schema.json
datumseal/seen.py
datumseal/seen_cli.py
datumseal/seen_contracts.py
datumseal/version.py
datumseal/vintages.py
datumseal/ledger/__init__.py
datumseal/ledger/_metadata.py
datumseal/ledger/asof.py
datumseal/ledger/last_revision.py
datumseal/ledger/ledger.py
datumseal/ledger/pack.py
datumseal/ledger/sources.py
datumseal/ledger/record.schema.json
datumseal/ledger/record.v2.schema.json
datumseal/ledger/record.v3.schema.json
datumseal/ledger/record.v4.schema.json
datumseal/ledger/record.v5.schema.json
datumseal/ledger/record_pack.v1.schema.json
datumseal/ledger/record_pack.v2.schema.json
""".split())
EXPECTED_DIST_FILES = {
    "METADATA", "WHEEL", "entry_points.txt", "top_level.txt", "RECORD",
    "licenses/LICENSE", "licenses/THIRD_PARTY.md",
}


def run_process(args, *, cwd, env):
    return subprocess.run([str(arg) for arg in args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)


def seed_cache(source, target):
    """Copy only two cached wheels and their index records; never mutate source.

    uv names these cache folders with a version (wheels-vN, simple-vN) that
    differs between uv releases, so match by prefix. Returns what was found,
    for the skip reason when nothing could be copied.
    """
    wheel_roots = sorted(p for p in source.glob("wheels-v*") if p.is_dir())
    index_roots = sorted(p for p in source.glob("simple-v*") if p.is_dir())
    copied = []
    for package in ("setuptools", "xlrd"):
        for wheel_root in wheel_roots:
            cached = wheel_root / "pypi" / package
            if not cached.is_dir():
                continue  # uv --offline gives the precise unavailable requirement.
            dest = target / wheel_root.name / "pypi" / package
            dest.mkdir(parents=True, exist_ok=True)
            copied.append(f"{wheel_root.name}/{package}")
            for item in sorted(cached.iterdir()):
                if item.is_symlink():
                    resolved = item.resolve()
                    relative = resolved.relative_to(source.resolve())
                    archive = target / relative
                    if not archive.exists():
                        shutil.copytree(resolved, archive)
                    (dest / item.name).symlink_to(os.path.relpath(archive, dest))
                elif item.is_file():
                    shutil.copyfile(item, dest / item.name)
        for index_root in index_roots:
            index = index_root / "pypi" / (package + ".rkyv")
            if index.is_file():
                dest_index = target / index.relative_to(source)
                dest_index.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(index, dest_index)
    return (f"searched {[p.name for p in wheel_roots]} and {[p.name for p in index_roots]} "
            f"for setuptools/xlrd; copied {copied or 'nothing'}")


SEED_NOTE = "not searched"


def wheelhouse_source():
    """Validate explicit wheels or skip; only an unset wheelhouse permits cache."""
    raw = os.environ.get("DATUMSEAL_TEST_WHEELHOUSE")
    if not raw:
        return None, "DATUMSEAL_TEST_WHEELHOUSE not set"
    house = Path(raw).expanduser().resolve()
    xlrd_name = "xlrd-2.0.2-py2.py3-none-any.whl"
    if not house.is_dir():
        raise unittest.SkipTest(
            f"DATUMSEAL_TEST_WHEELHOUSE={house}: directory unavailable; missing setuptools>=77 (*.whl), {xlrd_name}")
    setuptools = [p for p in house.glob("setuptools-*.whl")
                  if p.is_file() and (match := re.fullmatch(
                      r"setuptools-(\d+)(?:\.\d+)*-py3-none-any\.whl", p.name))
                  and int(match[1]) >= 77]
    xlrd = house / xlrd_name
    missing = ([] if setuptools else ["setuptools>=77 (*.whl)"])
    if not xlrd.is_file():
        missing.append(xlrd_name)
    if missing:
        raise unittest.SkipTest(f"DATUMSEAL_TEST_WHEELHOUSE={house}: missing {', '.join(missing)}")
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    package = next(p for p in lock["package"] if p["name"] == "xlrd" and p["version"] == "2.0.2")
    locked = next(w["hash"] for w in package["wheels"] if w["url"].rsplit("/", 1)[-1] == xlrd_name)
    actual = "sha256:" + hashlib.sha256(xlrd.read_bytes()).hexdigest()
    if actual != locked:
        raise AssertionError(f"DATUMSEAL_TEST_WHEELHOUSE={house}: {xlrd_name} sha256 does not match uv.lock")
    return house, f"DATUMSEAL_TEST_WHEELHOUSE={house}: setuptools>=77 and locked {xlrd_name} available"


def offline_source_options(uv, work, env):
    """Use explicit wheels, or the existing read-only cache path when unset."""
    global SEED_NOTE
    house, note = wheelhouse_source()
    SEED_NOTE = note
    if house is not None:
        return ["--no-index", "--find-links", str(house)]
    cache_env = dict(env)
    cache_env.pop("UV_CACHE_DIR", None)
    if "UV_CACHE_DIR" in os.environ:
        source_cache = Path(os.environ["UV_CACHE_DIR"])
    else:
        result = run_process([uv, "--no-config", "cache", "dir"], cwd=work / "empty", env=cache_env)
        require_success(result, "locate read-only cache")
        source_cache = Path(result.stdout.strip())
    SEED_NOTE = note + "; " + seed_cache(source_cache, work / "cache")
    return []


def require_success(result, stage, *, unavailable=False):
    if result.returncode == 0:
        return
    # Only infrastructure absence may skip; backend errors must remain failures.
    diagnostic = result.stdout + result.stderr
    missing = ("No solution found", "not found in the cache", "not available in the cache",
               "No interpreter found", "No Python interpreter found")
    if unavailable and any(reason in diagnostic for reason in missing):
        raise unittest.SkipTest(f"{stage}: offline prerequisite unavailable: {diagnostic} [uv cache: {SEED_NOTE}]")
    raise AssertionError(f"{stage} exited {result.returncode}: {diagnostic}")


# Executed with the installed interpreter, never the source interpreter's paths.
ISOLATION_PROBE = r'''
import importlib.metadata as metadata
import importlib.util
import json, os, pathlib, site, sys
import datumseal.tables, datumseal, datumseal.ledger, xlrd
prefix = pathlib.Path(sys.prefix).resolve()
assert sys.flags.isolated == 1
assert 'PYTHONPATH' not in os.environ
assert not site.ENABLE_USER_SITE
assert pathlib.Path.cwd().resolve() != prefix
for module in (datumseal.tables, datumseal, datumseal.ledger, xlrd):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(prefix), module.__name__
for name in ('tests', 'jsonschema', 'setuptools'):
    assert importlib.util.find_spec(name) is None, name
distributions = {d.metadata['Name'].lower().replace('_', '-'): d.version for d in metadata.distributions()}
assert distributions == {'datumseal': sys.argv[1], 'xlrd': '2.0.2'}, distributions
for path in sys.path:
    if 'site-packages' in pathlib.Path(path).parts:
        assert pathlib.Path(path).resolve().is_relative_to(prefix), path
entry = next(e for e in metadata.distribution('datumseal').entry_points if e.name == 'datumseal')
from datumseal.cli import main
assert entry.load() is main
print(json.dumps({'isolated': True, 'packages': distributions, 'version': sys.version_info[:2]}))
'''

RESOURCE_PROBE = r'''
from importlib.resources import files
import json, sys
from datumseal.tables.schema import validate
from datumseal.contracts import check_schema
mapping = json.loads(sys.argv[1])
def read(path):
    package, relative = path.split('/', 1)
    return files(package).joinpath(relative).read_text(encoding='utf-8')
for path in json.loads(sys.argv[2]):
    check_schema(json.loads(read(path)))
for path, schema_path in mapping.items():
    text = read(path)
    values = [json.loads(line) for line in text.splitlines()] if path.endswith('.jsonl') else [json.loads(text)]
    for value in values:
        validate(value, json.loads(read(schema_path)))
from datumseal.markdown import manifest_markdown
from datumseal.seen import seen_table
for name in ('manifest', 'DEMO_manifest'):
    assert manifest_markdown(json.loads(read('datumseal/examples/' + name + '.json'))) == read('datumseal/examples/' + name + '.md')
rows = [json.loads(line) for line in read('datumseal/examples/DEMO_seen_log.jsonl').splitlines()]
assert seen_table(rows) + '\n' == read('datumseal/examples/DEMO_seen_table.md')
print(json.dumps({'resources_valid': True, 'examples': len(mapping)}))
'''


class WheelReadbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, source_note = wheelhouse_source()
        if os.environ.get("DATUMSEAL_TEST_NO_INSTALL") == "1":
            raise unittest.SkipTest(f"V-02: installation prohibited by this run; installed-wheel checks not executed [{source_note}]")
        uv = shutil.which("uv")
        if uv is None:
            raise unittest.SkipTest(f"V-02: uv is unavailable; no download attempted [{source_note}]")
        parent = ROOT / ".test-artifacts"
        parent.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix="v2-", dir=parent)
        cls.addClassCleanup(temporary.cleanup)
        cls.work = Path(temporary.name)
        cls.empty = cls.work / "empty"
        cls.empty.mkdir()
        # Do not inherit Python/uv/pip configuration, credentials, or project envs.
        cls.env = {key: os.environ[key] for key in ("PATH", "HOME", "SYSTEMROOT") if key in os.environ}
        for name in ("tmp", "cache"):
            (cls.work / name).mkdir()
        cls.env.update(TMPDIR=str(cls.work / "tmp"),
                       UV_CACHE_DIR=str(cls.work / "cache"), UV_OFFLINE="1",
                       UV_PYTHON_DOWNLOADS="never", UV_NO_CONFIG="1", UV_NO_PROGRESS="1",
                       UV_LINK_MODE="copy", PYTHONDONTWRITEBYTECODE="1")
        source_options = offline_source_options(uv, cls.work, cls.env)
        # Setuptools may write build/egg-info: build a copy, preserving this tree.
        source = cls.work / "build-source"
        source.mkdir()
        for name in (*PACKAGES, "tests", "examples"):
            shutil.copytree(ROOT / name, source / name, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for item in ROOT.iterdir():
            if item.name != ".git" and item.is_file() and not item.is_symlink():
                shutil.copyfile(item, source / item.name)
        result = run_process([uv, "build", "--wheel", "--offline", "--no-config",
                              *source_options,
                              "--python", sys.executable, "--out-dir", cls.work / "dist", source],
                             cwd=cls.empty, env=cls.env)
        require_success(result, "build wheel", unavailable=True)
        wheels = list((cls.work / "dist").glob("*.whl"))
        if len(wheels) != 1:
            raise AssertionError("build must produce exactly one fresh wheel")
        cls.wheel = wheels[0]
        cls.version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        if cls.wheel.name != f"datumseal-{cls.version}-py3-none-any.whl":
            raise AssertionError("unexpected distribution wheel filename")
        cls.dist_info = f"datumseal-{cls.version}.dist-info/"
        cls.venv = cls.work / "venv"
        result = run_process([uv, "venv", "--offline", "--no-config", "--python", sys.executable, cls.venv],
                             cwd=cls.empty, env=cls.env)
        require_success(result, "create clean venv", unavailable=True)
        cls.python = cls.venv / "bin" / "python"
        result = run_process([uv, "pip", "install", "--offline", "--no-config", "--no-compile-bytecode",
                              *source_options,
                              "--python", cls.python, cls.wheel], cwd=cls.empty, env=cls.env)
        require_success(result, "install wheel and offline xlrd", unavailable=True)

    def isolated(self, *args):
        self.assertEqual(list(self.empty.iterdir()), [], "CLI cwd must remain empty")
        return run_process([self.python, "-I", "-B", *args], cwd=self.empty, env=self.env)

    def test_version_flag_matches_tool_version_from_the_installed_wheel(self):
        # V-01：--version は C0 の tool_version と同じ値を出して終了 0。
        for invocation in (("-m", "datumseal"), (self.venv / "bin" / "datumseal",)):
            with self.subTest(invocation=str(invocation[-1])):
                result = self.isolated(*invocation, "--version")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), self.version)
                self.assertEqual(result.stderr, "")

    def test_installed_interpreter_and_entry_point_are_isolated(self):
        result = self.isolated("-c", ISOLATION_PROBE, self.version)
        require_success(result, "isolation probe")
        value = json.loads(result.stdout)
        self.assertTrue(value["isolated"])
        self.assertEqual(value["version"], list(sys.version_info[:2]))
        self.assertIn("include-system-site-packages = false", (self.venv / "pyvenv.cfg").read_text())
        self.assertFalse((self.venv / "bin" / "pip").exists())

    def test_all_bundled_schemas_and_examples_read_back_from_installation(self):
        from tests.test_u5_jsonschema import EXAMPLES, make_format_checker
        if importlib.util.find_spec("jsonschema") is None:
            self.skipTest("V-02 official validation requires the preinstalled test-only jsonschema")
        from jsonschema import Draft202012Validator
        mapping = {name: schema for name, schema in EXAMPLES.items() if name in EXPECTED_PACKAGE_FILES}
        schemas = sorted(name for name in EXPECTED_PACKAGE_FILES if name.endswith(".schema.json"))
        with ZipFile(self.wheel) as archive:
            for name in schemas:
                with self.subTest(schema=name):
                    Draft202012Validator.check_schema(json.loads(archive.read(name)))
            examples = {name for name in EXPECTED_PACKAGE_FILES if "/examples/" in name
                        and name.endswith((".json", ".jsonl"))}
            self.assertEqual(set(mapping), examples)
            for name, schema in mapping.items():
                text = archive.read(name).decode("utf-8")
                values = [json.loads(line) for line in text.splitlines()] if name.endswith(".jsonl") else [json.loads(text)]
                validator = Draft202012Validator(json.loads(archive.read(schema)), format_checker=make_format_checker())
                for value in values:
                    with self.subTest(example=name):
                        validator.validate(value)
        result = self.isolated("-c", RESOURCE_PROBE, json.dumps(mapping), json.dumps(schemas))
        require_success(result, "installed resource validation")
        self.assertTrue(json.loads(result.stdout)["resources_valid"])

    def test_existing_a4_readback_on_the_fresh_wheel(self):
        # Reuse the existing test verbatim; patch only its artifact locations.
        # Its child uses -I -S and imports from this wheel, not from a checkout.
        from tests import test_a4_wheel as legacy
        root = self.work / "legacy"
        (root / "dist").mkdir(parents=True)
        shutil.copyfile(self.wheel, root / "dist" / self.wheel.name)
        fixture = self.work / "DEMO_legacy"
        fixture.mkdir()
        # Preserve its original wheel-to-source byte comparison in the parent.
        # These comparison samples form no importable product package; the old
        # child still runs with -I -S and asserts the wheel import location.
        for name in EXPECTED_PACKAGE_FILES:
            if name.startswith("datumseal/seen") or name == "datumseal/schemas/seen_log.v1.schema.json" or name.startswith("datumseal/examples/DEMO_seen_"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, path)
        case = legacy.SeenWheelTests("test_built_wheel_resources_and_real_cli_without_source_imports")
        with patch.object(legacy, "ROOT", root), patch.object(legacy, "fixture_directory", return_value=fixture):
            case.test_built_wheel_resources_and_real_cli_without_source_imports()

    def test_demo_expect_commands_exit_codes_envelopes_and_schemas(self):
        from tests.helpers import make_xlsx
        from tests.test_a3_xls import make_xls
        from tests.test_u5_jsonschema import make_format_checker
        if importlib.util.find_spec("jsonschema") is None:
            self.skipTest("V-02 official validation requires the preinstalled test-only jsonschema")
        from jsonschema import Draft202012Validator
        data = self.work / "DEMO_data"
        data.mkdir()
        study = data / "DEMO_study"
        study.mkdir()
        plan = study / "DEMO_plan.md"
        plan.write_text("DEMO_plan\n", encoding="utf-8")
        manifest = data / "DEMO_manifest.json"
        seen = data / "DEMO_seen.jsonl"
        read_seen = data / "DEMO_read_seen.jsonl"
        table = data / "DEMO_table.csv"
        table.write_text("year,DEMO_SERIES\n2023,7\n", encoding="utf-8")
        bad_table = data / "DEMO_bad.csv"
        bad_table.write_text("year,DEMO_SERIES\n2023,7\nDEMO_unknown,9\n", encoding="utf-8")
        rows = [["year", "DEMO_SERIES"], ["2023", "7"]]
        make_xlsx(data / "DEMO_table.xlsx", rows)
        make_xls(data / "DEMO_table.xls", rows)
        with ZipFile(self.wheel) as archive:
            record = json.loads(archive.read("datumseal/examples/DEMO_revision_record_v4.json"))
            pack_metadata = json.loads(archive.read("datumseal/examples/DEMO_pack.json"))
        record["vintage_id"] = "DEMO_V1"
        ledger = study / "DEMO_ledger.jsonl"
        ledger.write_text(json.dumps(record) + "\n", encoding="utf-8")
        broken = data / "DEMO_invalid.jsonl"
        broken.write_text("DEMO_not_json\n", encoding="utf-8")
        duplicate = data / "DEMO_duplicate.jsonl"
        duplicate.write_text(ledger.read_text() * 2, encoding="utf-8")
        manual = data / "DEMO_manual.json"
        manual.write_text(json.dumps([{"series": "DEMO_OTHER", "period": "2024", "who": "DEMO_READER"}]), encoding="utf-8")
        pack = data / "DEMO_pack"
        pack.mkdir()
        (pack / "records.jsonl").write_bytes(ledger.read_bytes())
        (pack / "pack.json").write_text(json.dumps(pack_metadata), encoding="utf-8")
        (pack / "PROVENANCE.md").write_text("DEMO_provenance\n", encoding="utf-8")
        query = ("--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES", "--date", "2027-02-01")
        schema_root = "datumseal/schemas/"
        # (label, argv, expected exit, expected Schema, expected JSON fields).
        # Order is intentional: each generated artifact feeds later real commands.
        DEMO_EXPECT = [
            ("schemas", ("schemas",), 0, schema_root + "schemas_result.v1.schema.json", {"command": "schemas", "type": "schemas_result"}),
            ("read CSV", ("read", table), 0, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "ok", "rows_read": 2, "accepted.0.cells": ["2023", "7"]}),
            ("read XLSX", ("read", data / "DEMO_table.xlsx", "--sheet", "合成表"), 0, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "ok", "rows_read": 2}),
            ("read XLS", ("read", data / "DEMO_table.xls", "--sheet", "DEMO_表"), 0, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "ok", "accepted.0.cells": ["2023", "7"]}),
            ("read report", ("read", bad_table, "--mode", "report"), 1, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "review_required"}),
            ("read strict", ("read", bad_table), 1, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "blocked", "accepted": []}),
            ("read missing", ("read", data / "DEMO_absent.csv"), 2, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "input_error"}),
            ("freeze vintage", ("freeze", study, "--output", manifest, "--ledger", ledger.name, "--asof", "2027-02-01"), 0, schema_root + "manifest.v6.schema.json", {"command": "freeze", "vintages.entries.0.vintage_id": "DEMO_V1"}),
            ("freeze existing", ("freeze", study, "--output", manifest), 2, schema_root + "command_error.v1.schema.json", {"command": "freeze"}),
            ("verify", ("verify", manifest, study), 0, schema_root + "verify_result.v4.schema.json", {"command": "verify", "content_matches": True}),
            ("compare alias", ("compare", manifest, study), 0, schema_root + "verify_result.v4.schema.json", {"command": "verify", "content_matches": True}),
            ("markdown", ("markdown", manifest), 0, schema_root + "markdown_result.v1.schema.json", {"command": "markdown"}),
            ("verify missing", ("verify", data / "DEMO_absent.json", study), 2, schema_root + "command_error.v1.schema.json", {"command": "verify"}),
            ("ledger validate", ("ledger", "validate", ledger), 0, schema_root + "ledger_result.v4.schema.json", {"command": "ledger validate", "ok": True, "records.0.vintage_id": "DEMO_V1"}),
            ("ledger invalid", ("ledger", "validate", broken), 2, schema_root + "ledger_result.v4.schema.json", {"command": "ledger validate", "ok": False}),
            ("ledger duplicate", ("ledger", "validate", duplicate), 1, schema_root + "ledger_result.v4.schema.json", {"command": "ledger validate", "ok": False}),
            ("ledger asof", ("ledger", "asof", ledger, *query), 0, schema_root + "asof_result.v4.schema.json", {"command": "ledger asof", "found": True, "selected.vintage_id": "DEMO_V1"}),
            ("ledger asof absent", ("ledger", "asof", ledger, "--statistic", "DEMO_STATISTIC", "--series", "DEMO_ABSENT", "--date", "2027-02-01"), 1, schema_root + "asof_result.v4.schema.json", {"command": "ledger asof", "found": False, "selected": None}),
            ("last revision", ("ledger", "last-revision", ledger, *query, "--period", "1995"), 0, schema_root + "last_revision_result.v4.schema.json", {"command": "ledger last-revision", "found": True, "selected.vintage_id": "DEMO_V1"}),
            ("freeze pack", ("freeze", pack, "--output", pack / "manifest.json"), 0, schema_root + "manifest.v6.schema.json", {"command": "freeze"}),
            ("validate pack", ("ledger", "validate", pack), 0, schema_root + "ledger_result.v4.schema.json", {"command": "ledger validate", "ok": True}),
            ("asof pack", ("ledger", "asof", pack, *query), 0, schema_root + "asof_result.v4.schema.json", {"command": "ledger asof", "selected.vintage_id": "DEMO_V1"}),
            ("revision pack", ("ledger", "last-revision", pack, *query, "--period", "1995"), 0, schema_root + "last_revision_result.v4.schema.json", {"command": "ledger last-revision", "selected.vintage_id": "DEMO_V1"}),
            ("seen add", ("seen", "add", seen, "--series", "DEMO_SERIES", "--period", "2023", "--vintage-id", "DEMO_V1", "--who", "DEMO_READER", "--seen-at", "2020-01-01T00:00:00Z"), 0, schema_root + "seen_log.v1.schema.json", {"command": "seen add", "records.0.series": "DEMO_SERIES"}),
            ("seen check", ("seen", "check", seen), 0, schema_root + "seen_log.v1.schema.json", {"command": "seen check", "exploratory": None}),
            ("seen exploratory", ("seen", "check", seen, "--manifest", manifest, "--series", "DEMO_SERIES", "--period", "2023"), 1, schema_root + "seen_log.v1.schema.json", {"command": "seen check", "exploratory": True}),
            ("seen list", ("seen", "list", seen), 0, schema_root + "seen_log.v1.schema.json", {"command": "seen list", "records.0.period": "2023"}),
            ("seen import", ("seen", "add", seen, "--import", manual), 0, schema_root + "seen_log.v1.schema.json", {"command": "seen add", "records.1.series": "DEMO_OTHER"}),
            ("record read", ("read", table, "--record-seen", read_seen), 0, "datumseal/tables/rejected_rows_v3.schema.json", {"command": "read", "status": "ok"}),
            ("check read", ("seen", "check", read_seen), 0, schema_root + "seen_log.v1.schema.json", {"command": "seen check", "records.0.source": "read", "records.0.series": "DEMO_SERIES"}),
            ("usage", ("freeze", study), 2, schema_root + "command_error.v1.schema.json", {"command": "freeze"}),
            ("verify mismatch", ("verify", manifest, study), 1, schema_root + "verify_result.v4.schema.json", {"command": "verify", "content_matches": False, "modified.0.path": "DEMO_plan.md"}),
            ("pack mismatch", ("ledger", "validate", pack), 1, schema_root + "ledger_result.v4.schema.json", {"command": "ledger validate", "ok": False, "findings.0.code": "pack_hash_mismatch"}),
        ]
        with ZipFile(self.wheel) as archive:
            def check_case(case, *, module=False):
                label, args, expected_exit, schema_name, fields = case
                invocation = ("-m", "datumseal") if module else (self.venv / "bin" / "datumseal",)
                result = self.isolated(*invocation, *args, "--json")
                self.assertEqual(result.returncode, expected_exit, label + ": " + result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(len(result.stdout.splitlines()), 1, label)
                value = json.loads(result.stdout)
                self.assertEqual(value["exit_code"], expected_exit)
                self.assertEqual(value["tool_version"], self.version)
                self.assertTrue({"type", "schema_version", "generated_at", "command", "exit_code", "findings"} <= value.keys())
                for path, expected in fields.items():
                    actual = value
                    for part in path.split("."):
                        actual = actual[int(part)] if isinstance(actual, list) else actual[part]
                    self.assertEqual(actual, expected, (label, path))
                schema = json.loads(archive.read(schema_name))
                Draft202012Validator(schema, format_checker=make_format_checker()).validate(value)
                if value["type"] in ("ledger_result", "asof_result", "last_revision_result"):
                    self.assertEqual(value["schema_version"], 4)
                    self.assertEqual(value["record_sources"], [0] * len(value["records"]))
                    if value["sources"]:
                        source = Path(args[2])
                        hashed = source / "manifest.json" if source.is_dir() else source
                        self.assertEqual(value["sources"][0], dict(
                            kind="pack" if source.is_dir() else "ledger", name=source.name,
                            sha256=hashlib.sha256(hashed.read_bytes()).hexdigest(),
                            pack_version="2027-1" if source.is_dir() else None,
                            records=len(value["records"])))
                    if value["type"] != "ledger_result":
                        self.assertEqual(value["selected_source"], 0 if value["found"] else None)
                return value

            for case in DEMO_EXPECT:
                with self.subTest(demo=case[0]):
                    if case[0] == "verify mismatch":
                        plan.write_text("DEMO_changed\n", encoding="utf-8")
                    elif case[0] == "pack mismatch":
                        (pack / "PROVENANCE.md").write_text("DEMO_changed\n", encoding="utf-8")
                    check_case(case)
            with self.subTest(demo="module entry"):
                check_case(DEMO_EXPECT[0], module=True)
            # Revalidate the newly written JSONL, not just the command wrappers.
            seen_validator = Draft202012Validator(json.loads(archive.read(schema_root + "seen_log.v1.schema.json")), format_checker=make_format_checker())
            for path in (seen, read_seen):
                for line in path.read_text().splitlines():
                    seen_validator.validate(json.loads(line))

    def test_wheel_inventory_resources_licenses_and_no_private_markers(self):
        with ZipFile(self.wheel) as archive:
            names = archive.namelist()
            expected = EXPECTED_PACKAGE_FILES | {self.dist_info + p for p in EXPECTED_DIST_FILES}
            self.assertEqual(len(names), len(set(names)), "duplicate archive members")
            self.assertEqual(set(names), expected)
            source_files = {p.relative_to(ROOT).as_posix() for package in PACKAGES
                            for p in (ROOT / package).rglob("*")
                            if p.is_file() and (p.name.endswith(".schema.json") or "examples" in p.parts)}
            resources = {name for name in names if name.endswith(".schema.json") or "/examples/" in name}
            self.assertEqual(resources, source_files)
            for name in resources:
                self.assertEqual(archive.read(name), (ROOT / name).read_bytes(), name)
            for name in ("LICENSE", "THIRD_PARTY.md"):
                self.assertEqual(archive.read(self.dist_info + "licenses/" + name), (ROOT / name).read_bytes())
            markers = ("/" + "Users/", "マイ" + "ド" + "ライブ", "研究" + "部")
            for name in names:
                parts = Path(name).parts
                self.assertFalse(any(p == "tests" or p.endswith(".egg-info") for p in parts), name)
                self.assertFalse(Path(name).name.startswith("GPT_報告"), name)
                self.assertNotIn(Path(name).name, ("uv.lock", ".止める"), name)
                self.assertFalse(name.endswith(".log"), name)
                data = name.encode() + b"\n" + archive.read(name)
                for index, marker in enumerate(markers):
                    self.assertNotIn(marker.encode(), data, (name, index))
                    self.assertNotIn(json.dumps(marker)[1:-1].encode(), data, (name, index))


if __name__ == "__main__":
    unittest.main()
