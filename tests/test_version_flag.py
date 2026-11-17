"""V-01: --version は C0 の tool_version（pyproject の版）と同じ値を出し、終了 0。"""
import io
from contextlib import redirect_stdout
import json
import unittest

from datumseal import cli
from datumseal.version import TOOL_VERSION


class VersionFlagTests(unittest.TestCase):
    def test_version_flag_prints_tool_version_and_exits_zero(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--version"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), TOOL_VERSION)

    def test_version_equals_the_tool_version_in_json_output(self):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["verify", "DEMO_missing.json", "DEMO_missing", "--json"])
        self.assertEqual(json.loads(out.getvalue())["tool_version"], TOOL_VERSION)


if __name__ == "__main__":
    unittest.main()
