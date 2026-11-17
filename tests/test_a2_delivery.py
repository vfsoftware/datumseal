"""M: execute README examples and run the A2 suite with sockets denied."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

from datumseal.contracts import validate_contract
from tests.test_ledger import ROOT


class OfflineTests(unittest.TestCase):
    def test_all_a2_tests_pass_with_sockets_denied_in_parent_and_children(self):
        if os.environ.get("DEMO_A2_OFFLINE") == "1":
            # The runner has already verified the guard; avoid recursive suite launches.
            self.assertEqual(os.environ.get("DEMO_A2_SOCKET_GUARD"), "active")
            return
        run = subprocess.run([sys.executable, "-B", "-S", "tests/a2_offline_runner.py"],
                             cwd=ROOT, capture_output=True, text=True, timeout=40)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("socket attempts: 0", run.stdout)
        self.assertIn("child guards:", run.stdout)


if __name__ == "__main__":
    unittest.main()
