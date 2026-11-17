"""Execute the command strings consumed by R and Stata, without either app."""
import csv
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT


class ExampleCommandsTests(unittest.TestCase):
    def test_examples_commands_execute_from_clean_shell_with_unicode_spaces(self):
        with tempfile.TemporaryDirectory(prefix="DEMO_見本 空白_'\"$(false)`_", dir=ROOT / "tests") as folder:
            base = Path(folder)
            # Source-tree launcher; no installation, package build or network.
            launcher = base / "DEMO_絶対 CLI"
            launcher.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-B", "-m", "datumseal"]) + ' "$@"\n', encoding="utf-8")
            launcher.chmod(0o700)
            table = base / "DEMO_入力 表.csv"
            for sample in ("DEMO_call.R", "DEMO_call.do"):
                path = ROOT / "examples/stata_r" / sample
                self.assertTrue(path.is_file(), str(path))
                text = path.read_text(encoding="utf-8")
                if sample.endswith(".R"):
                    commands = re.findall(r"^DEMO_\w+_COMMAND <- '([^']+)'$", text, re.M)
                else:
                    commands = re.findall(r'^local DEMO_\w+_COMMAND `"(.*)"\x27$', text, re.M)
                self.assertEqual(len(commands), 2, "Run the actual JSON and CSV command strings used by the sample")
                for state, row in ((0, "2023,4"), (1, "DEMO_不明,4")):
                    table.write_text("year,DEMO_value\n" + row + "\n", encoding="utf-8")
                    json_path = base / f"DEMO_{sample}_{state}.json"
                    csv_path = base / f"DEMO_{sample}_{state}.csv"
                    env = {"HOME": folder, "PATH": "/usr/bin:/bin", "DEMO_CLI": str(launcher),
                           "DEMO_INPUT": str(table), "DEMO_JSON": str(json_path), "DEMO_CSV": str(csv_path)}
                    for command in commands:
                        if sample.endswith(".do"):
                            # Stata expands shell-quoted locals before shell runs.
                            for name, value in env.items():
                                command = command.replace("`" + name + "_SH'", shlex.quote(value))
                                command = command.replace("$" + name, value)
                        result = subprocess.run(["/bin/sh", "-c", command], cwd=ROOT, env=env,
                                                capture_output=True, text=True, encoding="utf-8", timeout=10)
                        self.assertEqual(result.returncode, state, result.stderr)
                    self.assertEqual(json.loads(json_path.read_text(encoding="utf-8"))["exit_code"], state)
                    with csv_path.open(encoding="utf-8", newline="") as stream:
                        reader = csv.DictReader(stream)
                        self.assertEqual(reader.fieldnames, ["level", "code", "reason", "where"])
                        findings = list(reader)
                    self.assertEqual(bool(findings), bool(state))


if __name__ == "__main__":
    unittest.main()
