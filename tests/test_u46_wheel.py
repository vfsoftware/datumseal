"""Non-installing wheel readback; distinct from V-02's installed environment."""
import json
import subprocess
import sys
import unittest
from zipfile import ZipFile

from tests.helpers import ROOT, fixture_directory
from tests import test_v2_wheel as v2


class ArchiveReadbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wheels = sorted((ROOT / 'dist').glob('datumseal-*.whl'))
        if not wheels:
            raise unittest.SkipTest('U46 archive readback needs an authorized offline build')
        cls.wheel = wheels[-1]
        cls.dist_info = 'datumseal-0.3.0.dist-info/'

    def test_v2_inventory_without_installation(self):
        v2.WheelReadbackTests.test_wheel_inventory_resources_licenses_and_no_private_markers(self)
        with ZipFile(self.wheel) as archive:
            for name in v2.EXPECTED_PACKAGE_FILES:
                self.assertEqual(archive.read(name), (ROOT / name).read_bytes(), name)

    def test_every_resource_and_new_cli_from_archive_without_source_imports(self):
        try:
            from jsonschema import Draft202012Validator
        except ModuleNotFoundError as error:
            if error.name != "jsonschema":
                raise
            self.skipTest("jsonschema is not installed; no download or installation permitted")
        from tests.test_u5_jsonschema import EXAMPLES, make_format_checker
        mapping = {name: schema for name, schema in EXAMPLES.items() if name in v2.EXPECTED_PACKAGE_FILES}
        schemas = sorted(name for name in v2.EXPECTED_PACKAGE_FILES if name.endswith('.schema.json'))
        with ZipFile(self.wheel) as archive:
            for name in schemas:
                Draft202012Validator.check_schema(json.loads(archive.read(name)))
            examples = {name for name in v2.EXPECTED_PACKAGE_FILES if '/examples/' in name
                        and name.endswith(('.json', '.jsonl'))}
            self.assertEqual(set(mapping), examples)
            for name, schema in mapping.items():
                text = archive.read(name).decode('utf-8')
                values = [json.loads(line) for line in text.splitlines()] if name.endswith('.jsonl') else [json.loads(text)]
                validator = Draft202012Validator(json.loads(archive.read(schema)), format_checker=make_format_checker())
                for value in values:
                    validator.validate(value)
        script = "import sys; sys.path.insert(0, sys.argv.pop(1))\n" + v2.RESOURCE_PROBE + '''
from datumseal.cli import main
from datumseal.contracts import validate_contract
from datumseal.registry import REGISTRY
import contextlib, io, datumseal
assert '.whl/' in datumseal.__file__
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert main(['schemas', '--json']) == 0
value = json.loads(out.getvalue())
validate_contract(value, 'schemas_result')
assert {row['type']: row['current'] for row in value['schemas']} == {k: v.current for k, v in REGISTRY.items()}
'''
        run = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', script,
                              str(self.wheel), json.dumps(mapping), json.dumps(schemas)],
                             cwd=fixture_directory(), capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertTrue(json.loads(run.stdout)['resources_valid'])
