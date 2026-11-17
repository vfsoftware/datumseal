"""Explicitly selected wheel readback; no installation or dependency fetching."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
from tests.helpers import ROOT, fixture_directory


class SeenWheelTests(unittest.TestCase):
    def test_built_wheel_resources_and_real_cli_without_source_imports(self):
        wheels = sorted((ROOT / "dist").glob("datumseal-*.whl"))
        if not wheels:
            self.skipTest("Run the authorized offline wheel build before this readback")
        wheel = wheels[-1]
        fixture = fixture_directory()
        script = r'''
import contextlib, importlib.metadata, io, json, pathlib, sys
sys.path.insert(0, sys.argv[1])
from importlib.resources import files
from datumseal import seen
from datumseal.cli import main
from datumseal.seen_contracts import load_schema, validate_contract
assert '.whl/' in seen.__file__, seen.__file__
package = files('datumseal')
assert json.loads(package.joinpath('schemas/seen_log.v1.schema.json').read_text()) == load_schema()
examples = package.joinpath('examples')
for path in examples.iterdir():
    if path.name.startswith('DEMO_seen_') and path.name.endswith('.json'):
        value = json.loads(path.read_text(encoding='utf-8'))
        validate_contract(value, 'seen_log')
log_bytes = examples.joinpath('DEMO_seen_log.jsonl').read_bytes()
for line in log_bytes.splitlines():
    validate_contract(json.loads(line), 'seen_log')
expected_table = examples.joinpath('DEMO_seen_table.md').read_text(encoding='utf-8')
root = pathlib.Path(sys.argv[2])
log = root / 'DEMO_seen.jsonl'
log.write_bytes(log_bytes)
assert seen.seen_table(seen.load_seen(log)) + '\n' == expected_table
entry = next(e for e in importlib.metadata.distribution('datumseal').entry_points if e.name == 'datumseal')
assert entry.load() is main

def invoke(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in args] + ['--json'])
    assert len(out.getvalue().splitlines()) == 1
    value = json.loads(out.getvalue())
    validate_contract(value, value['type'])
    assert value['exit_code'] == code
    return code, value
assert invoke(['seen', 'list', log])[0] == 0
assert invoke(['seen', 'check', log])[0] == 0
assert invoke(['seen', 'add', log, '--series', 'DEMO_A', '--period', '2025'])[0] == 0
study = root / 'DEMO_study'
study.mkdir()
(study / 'DEMO_plan.md').write_text('DEMO plan')
manifest = root / 'DEMO_manifest.json'
assert invoke(['freeze', study, '--output', manifest])[0] == 0
assert invoke(['seen', 'check', log, '--manifest', manifest, '--series', 'DEMO_A'])[0] == 1
source = root / 'DEMO_input.csv'
source.write_text('year,DEMO_READ\n2023,7\n', encoding='utf-8')
new_log = root / 'DEMO_read_seen.jsonl'
assert invoke(['read', source, '--record-seen', new_log])[0] == 0
assert seen.load_seen(new_log)[0]['series'] == 'DEMO_READ'
print(json.dumps({'wheel_only': True, 'resources_valid': True, 'commands': ['seen add', 'seen check', 'seen list', 'read --record-seen']}))
'''
        run = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script, str(wheel), str(fixture)],
                             cwd=ROOT, text=True, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertTrue(json.loads(run.stdout)["wheel_only"])
        from zipfile import ZipFile
        with ZipFile(wheel) as archive:
            for path in [*(ROOT / "datumseal").glob("seen*.py"),
                         ROOT / "datumseal/schemas/seen_log.v1.schema.json",
                         *(ROOT / "datumseal/examples").glob("DEMO_seen_*")]:
                self.assertEqual(archive.read(path.relative_to(ROOT).as_posix()), path.read_bytes())


if __name__ == "__main__":
    unittest.main()
