"""Rounds 6/7: owned fixture cleanup and offline wheelhouse selection (no builds)."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests import test_v2_wheel as v2


ROOT = Path(__file__).resolve().parents[1]


class FixtureCleanupTests(unittest.TestCase):
    def child(self, code, work):
        return subprocess.run([sys.executable, "-B", "-c", code, str(work)],
                              cwd=ROOT, capture_output=True, text=True, timeout=15)

    def test_normal_and_failed_processes_remove_only_owned_directories(self):
        for status in (0, 1):
            with self.subTest(status=status), tempfile.TemporaryDirectory(
                    prefix="DEMO_cleanup_", dir=ROOT / "tests") as folder:
                work = Path(folder)
                foreign = work / ".test-artifacts" / "a3-DEMO_foreign"
                foreign.mkdir(parents=True)
                (foreign / "DEMO_keep").write_text("DEMO_keep")
                result = self.child('''
import sys
from pathlib import Path
from tests import helpers
helpers.ROOT = Path(sys.argv[1])
root = helpers.fixture_directory()
(root / 'DEMO_nested').mkdir()
(root / 'DEMO_nested' / 'DEMO_data').write_text('DEMO_data')
sys.exit('DEMO_failure' if STATUS else 0)
'''.replace("STATUS", str(status)), work)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(list(foreign.parent.iterdir()), [foreign])
                self.assertEqual((foreign / "DEMO_keep").read_text(), "DEMO_keep")

    def test_fork_child_does_not_remove_parent_fixture(self):
        with tempfile.TemporaryDirectory(prefix="DEMO_fork_", dir=ROOT / "tests") as folder:
            work = Path(folder)
            result = self.child('''
import os, sys
from pathlib import Path
from tests import helpers
helpers.ROOT = Path(sys.argv[1])
parent = helpers.fixture_directory()
pid = os.fork()
if pid == 0:
    child = helpers.fixture_directory()
    (helpers.ROOT / 'DEMO_child_path').write_text(str(child))
    sys.exit(0)
_, status = os.waitpid(pid, 0)
assert status == 0
assert parent.is_dir(), 'child deleted parent fixture'
assert not Path((helpers.ROOT / 'DEMO_child_path').read_text()).exists()
''', work)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list((work / ".test-artifacts").iterdir()), [])

    def test_overlapping_processes_keep_each_others_live_fixture(self):
        with tempfile.TemporaryDirectory(prefix="DEMO_parallel_", dir=ROOT / "tests") as folder:
            work = Path(folder)
            result = self.child('''
import subprocess, sys
from pathlib import Path
from tests import helpers
helpers.ROOT = Path(sys.argv[1])
parent = helpers.fixture_directory()
code = "from pathlib import Path; from tests import helpers; import sys; helpers.ROOT=Path(sys.argv[1]); helpers.fixture_directory()"
child = subprocess.run([sys.executable, '-B', '-c', code, str(helpers.ROOT)], timeout=10)
assert child.returncode == 0
assert parent.is_dir()
assert list(parent.parent.iterdir()) == [parent]
''', work)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list((work / ".test-artifacts").iterdir()), [])


class WheelhouseSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="DEMO_wheelhouse_", dir=ROOT / "tests")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.house = self.work / "DEMO_house"
        self.house.mkdir()
        self.cache = self.work / "DEMO_seed_cache"
        self.cache.mkdir()
        self.env_patch = patch.dict(os.environ, {"UV_CACHE_DIR": str(self.cache)})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def options(self):
        # The real cache copier runs against a tiny empty synthetic cache.
        return v2.offline_source_options("DEMO_uv", self.work, {})

    def incomplete_houses(self):
        xlrd = "xlrd-2.0.2-py2.py3-none-any.whl"
        cases = (
            ("absent", None, ("directory unavailable", "setuptools>=77", xlrd)),
            ("empty", (), ("setuptools>=77", xlrd)),
            ("xlrd_only", (xlrd,), ("setuptools>=77",)),
            ("setuptools_only", ("setuptools-77.0.0-py3-none-any.whl",), (xlrd,)),
            ("old_setuptools", (xlrd, "setuptools-76.0.0-py3-none-any.whl"), ("setuptools>=77",)),
        )
        for case, wheels, missing in cases:
            house = self.house / ("DEMO_" + case)
            if wheels is not None:
                house.mkdir()
                for wheel in wheels:
                    (house / wheel).write_bytes(b"DEMO_wheel")
            yield case, house, missing

    def test_explicit_incomplete_wheelhouse_skips_without_cache_fallback(self):
        for case, house, missing in self.incomplete_houses():
            with self.subTest(case=case), patch.dict(os.environ, {"DATUMSEAL_TEST_WHEELHOUSE": str(house)}), patch.object(v2, "seed_cache", side_effect=AssertionError("cache must not be read")), patch.object(v2, "run_process", side_effect=AssertionError("uv must not be called")):
                for select in (v2.wheelhouse_source, self.options):
                    with self.subTest(select=select.__name__):
                        with self.assertRaises(unittest.SkipTest) as error:
                            select()
                        self.assertIn(f"DATUMSEAL_TEST_WHEELHOUSE={house}:", str(error.exception))
                        for name in missing:
                            self.assertIn(name, str(error.exception))

    def test_readback_setup_skips_incomplete_wheelhouse_before_uv_lookup(self):
        for case, house, missing in self.incomplete_houses():
            with self.subTest(case=case), patch.dict(os.environ, {"DATUMSEAL_TEST_WHEELHOUSE": str(house), "DATUMSEAL_TEST_NO_INSTALL": "0"}), patch.object(v2.shutil, "which", side_effect=AssertionError("uv must not be located")), patch.object(v2, "run_process", side_effect=AssertionError("uv must not be called")), patch.object(v2, "seed_cache", side_effect=AssertionError("cache must not be read")):
                with self.assertRaises(unittest.SkipTest) as error:
                    v2.WheelReadbackTests.setUpClass()
                self.assertIn(f"DATUMSEAL_TEST_WHEELHOUSE={house}:", str(error.exception))
                for name in missing:
                    self.assertIn(name, str(error.exception))

    def test_unset_wheelhouse_keeps_cache_options_and_unavailable_diagnostics(self):
        with patch.dict(os.environ), patch.object(v2, "run_process", side_effect=AssertionError("uv must not be called")):
            os.environ.pop("DATUMSEAL_TEST_WHEELHOUSE", None)
            self.assertEqual(v2.wheelhouse_source(), (None, "DATUMSEAL_TEST_WHEELHOUSE not set"))
            self.assertEqual(self.options(), [])
            result = subprocess.CompletedProcess([], 1, "", "No solution found")
            with self.assertRaises(unittest.SkipTest) as error:
                v2.require_success(result, "DEMO_stage", unavailable=True)
            self.assertIn("DATUMSEAL_TEST_WHEELHOUSE not set", str(error.exception))
            self.assertIn("copied nothing", str(error.exception))

    def test_unset_wheelhouse_setup_reaches_cache_lookup_without_running_uv(self):
        class DEMOReadback(v2.WheelReadbackTests):
            pass

        def cache_lookup(args, *, cwd, env):
            self.assertEqual(args, ["DEMO_uv", "--no-config", "cache", "dir"])
            self.assertTrue(cwd.is_dir())
            self.assertNotIn("UV_CACHE_DIR", env)
            self.assertEqual(env["UV_OFFLINE"], "1")
            raise RuntimeError("DEMO_cache_lookup_reached")

        with patch.dict(os.environ, {"DATUMSEAL_TEST_NO_INSTALL": "0"}), patch.object(v2, "ROOT", self.work), patch.object(v2.shutil, "which", return_value="DEMO_uv"), patch.object(v2, "run_process", side_effect=cache_lookup):
            os.environ.pop("DATUMSEAL_TEST_WHEELHOUSE", None)
            os.environ.pop("UV_CACHE_DIR", None)
            try:
                with self.assertRaisesRegex(RuntimeError, "DEMO_cache_lookup_reached"):
                    DEMOReadback.setUpClass()
            finally:
                DEMOReadback.doClassCleanups()
            self.assertEqual(list((self.work / ".test-artifacts").iterdir()), [])

    def test_complete_wheelhouse_uses_find_links_without_accessing_uv_cache(self):
        content = b"DEMO_xlrd_wheel"
        (self.house / "xlrd-2.0.2-py2.py3-none-any.whl").write_bytes(content)
        (self.house / "setuptools-77.0.0-py3-none-any.whl").write_bytes(b"DEMO_setuptools")
        # A fabricated lock lets this test verify hashing without fetching wheels.
        (self.work / "uv.lock").write_text('''[[package]]
name = "xlrd"
version = "2.0.2"
wheels = [{url = "https://example.invalid/xlrd-2.0.2-py2.py3-none-any.whl", hash = "sha256:HASH"}]
'''.replace("HASH", hashlib.sha256(content).hexdigest()))
        with patch.dict(os.environ, {"DATUMSEAL_TEST_WHEELHOUSE": str(self.house)}), patch.object(v2, "ROOT", self.work), patch.object(v2, "seed_cache", side_effect=AssertionError("cache must not be read")), patch.object(v2, "run_process", side_effect=AssertionError("uv must not be called")):
            self.assertEqual(self.options(), ["--no-index", "--find-links", str(self.house)])
        self.assertIn(str(self.house), v2.SEED_NOTE)

    def test_xlrd_hash_mismatch_is_a_failure_not_a_cache_fallback(self):
        (self.house / "xlrd-2.0.2-py2.py3-none-any.whl").write_bytes(b"DEMO_tampered")
        (self.house / "setuptools-77.0.0-py3-none-any.whl").write_bytes(b"DEMO_setuptools")
        with patch.dict(os.environ, {"DATUMSEAL_TEST_WHEELHOUSE": str(self.house)}):
            with self.assertRaisesRegex(AssertionError, "xlrd.*sha256"):
                self.options()


if __name__ == "__main__":
    unittest.main()
