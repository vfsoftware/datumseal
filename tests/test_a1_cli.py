"""CLI integration tests with generated inputs and bounded subprocesses."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unicodedata
import hashlib


class CLITests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(__file__).resolve().parents[1]
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "plan.md").write_text("synthetic plan", encoding="utf-8")
        (self.root / "judge.py").write_text("raise RuntimeError('must not run')\n", encoding="utf-8")
        self.record = self.root / "registration.json"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "datumseal", *map(str, args)],
            cwd=self.workspace, capture_output=True, text=True, timeout=10,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

    def freeze(self):
        result = self.cli("freeze", self.root, "--output", self.record,
                          "--document", "plan.md", "--code", "judge.py", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_freeze_and_compare_json_never_execute_judgment_code(self):
        result = self.freeze()
        manifest = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(manifest["excluded_paths"], ["registration.json"])
        self.assertEqual(json.loads(result.stdout)["manifest_sha256"], manifest["manifest_sha256"])
        result = self.cli("compare", self.record, self.root, "--judgment-code", "judge.py", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["judgment_code"]["status"], "match")
        self.assertTrue(report["content_matches"])
        self.assertIn("非推奨", result.stderr)

    def test_moved_file_is_explained_in_japanese_and_exit_zero(self):
        self.freeze()
        (self.root / "judge.py").rename(self.root / "moved.py")
        result = self.cli("compare", self.record, self.root, "--judgment-code", "moved.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("道だけ変わった・中身は同じ", result.stdout)
        self.assertIn("judge.py", result.stdout)
        self.assertIn("moved.py", result.stdout)
        self.assertIn("判定用コード: 一致", result.stdout)

    def test_content_and_code_mismatch_exit_one_with_details(self):
        self.freeze()
        (self.root / "judge.py").write_text("changed code", encoding="utf-8")
        result = self.cli("compare", self.record, self.root, "--judgment-code", "judge.py", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["judgment_code"]["status"], "mismatch")
        self.assertEqual(report["modified"][0]["path"], "judge.py")
        self.assertEqual(len(report["judgment_code"]["missing"]), 1)
        self.assertEqual(len(report["judgment_code"]["unexpected"]), 1)

    def test_omitted_judgment_code_is_explicitly_not_checked(self):
        self.freeze()
        result = self.cli("compare", self.record, self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("判定用コード: 未照合", result.stdout)

    def test_overwrite_and_corrupt_manifest_fail_without_traceback(self):
        self.freeze()
        original = self.record.read_bytes()
        result = self.cli("freeze", self.root, "--output", self.record)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.record.read_bytes(), original)
        self.record.write_text("not JSON", encoding="utf-8")
        result = self.cli("compare", self.record, self.root, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("error", json.loads(result.stdout))
        self.assertNotIn("Traceback", result.stderr)

    def test_manifest_relocated_inside_root_does_not_hash_itself(self):
        self.freeze()
        moved = self.root / "moved-record.json"
        self.record.rename(moved)
        result = self.cli("compare", moved, self.root, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["content_matches"])
        self.assertEqual(report["excluded_paths"], ["moved-record.json", "registration.json"])

    def test_one_character_manifest_tamper_stops_compare_with_nonzero_exit(self):
        self.freeze()
        original = self.record.read_text(encoding="utf-8")
        tampered = original.replace('"plan.md"', '"qlan.md"', 1)
        self.assertEqual(sum(a != b for a, b in zip(original, tampered)), 1)
        self.assertEqual(len(original), len(tampered))
        self.record.write_text(tampered, encoding="utf-8")
        result = self.cli("compare", self.record, self.root, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("ダイジェスト", json.loads(result.stdout)["error"])
        self.assertNotIn("Traceback", result.stderr)

    def test_unicode_only_difference_has_marker_and_exit_zero_in_json_and_text(self):
        (self.root / "カ\u3099.csv").write_bytes(b"synthetic")
        self.freeze()
        manifest = json.loads(self.record.read_text(encoding="utf-8"))
        entry = next(f for f in manifest["files"] if f["path"].endswith(".csv"))
        native = entry["path"]
        entry["path"] = unicodedata.normalize("NFC" if native != "ガ.csv" else "NFD", native)
        payload = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
        manifest["manifest_sha256"] = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        self.record.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        result = self.cli("compare", self.record, self.root, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["paths_match"])
        self.assertEqual(report["moved"], [])
        self.assertEqual(report["unicode_normalizations"], [{"frozen_path": entry["path"], "path": native}])
        result = self.cli("compare", self.record, self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Unicode 正規化の表記差", result.stdout)

    def test_output_via_symlink_parent_does_not_hide_input(self):
        study = self.root / "DEMO_study"
        study.mkdir()
        (study / "DEMO_plan").write_bytes(b"constant")
        data = study / "DEMO_data.json"
        data.write_bytes(b"original")
        other = self.root / "DEMO_elsewhere"
        (other / "DEMO_sub").mkdir(parents=True)
        (other / study.name).mkdir()
        alias = self.root / "DEMO_alias"
        alias.symlink_to(other / "DEMO_sub", target_is_directory=True)
        output = alias / ".." / study.name / data.name
        result = self.cli("freeze", study, "--output", output, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(output.samefile(other / study.name / data.name))
        data.write_bytes(b"changed")
        report = self.cli("verify", output, study, "--json")
        self.assertEqual(report.returncode, 1, report.stdout)
        self.assertEqual(json.loads(result.stdout)["excluded_paths"], [])
        self.assertEqual(json.loads(report.stdout)["modified"][0]["path"], data.name)

    def test_internal_manifest_uses_directory_entry_spelling(self):
        real = self.root / "Part"
        alias = self.root / "part"
        real.mkdir()
        sensitive = not alias.exists()
        if sensitive:
            alias.mkdir()
            (real / "f.json").write_bytes(b"separate input")
        record = alias / "f.json"
        frozen = self.cli("freeze", self.root, "--output", record, "--json")
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        lookup = record if sensitive else real / "F.JSON"
        verified = self.cli("verify", lookup, self.root, "--json")
        self.assertEqual(verified.returncode, 0, verified.stdout)
        self.assertEqual(json.loads(frozen.stdout)["excluded_paths"],
                         ["part/f.json" if sensitive else "Part/f.json"])
        if sensitive:
            (real / "f.json").write_bytes(b"changed input")
            self.assertEqual(self.cli("verify", lookup, self.root).returncode, 1)

    def test_relocated_manifest_with_case_alias_keeps_other_inputs(self):
        study = self.root / "Study"
        folder = study / "Part"
        folder.mkdir(parents=True)
        (study / "plan").write_bytes(b"unchanged")
        self.assertEqual(self.cli("freeze", study, "--output", self.record).returncode, 0)
        record = self.record.rename(folder / "f.json")
        lookup = study / "part" / "F.json"
        if not lookup.exists():
            lookup = record
        self.assertEqual(self.cli("verify", lookup, study).returncode, 0)
        (study / "extra").write_bytes(b"additional")
        self.assertEqual(self.cli("verify", lookup, study).returncode, 1)

    def test_unicode_root_spelling_does_not_break_internal_manifest_exclusion(self):
        root = self.root / "ガ"
        root.mkdir()
        (root / "plan.md").write_bytes(b"synthetic")
        alias = self.root / "カ\u3099"
        if not alias.exists():
            # On filesystems without Mac's Unicode aliases, emulate the same
            # physical-directory alias outside the scanned root.
            alias.symlink_to(root, target_is_directory=True)
        self.assertTrue(alias.samefile(root))
        record = alias / "registration.json"
        result = self.cli("freeze", root, "--output", record, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["excluded_paths"], ["registration.json"])
        result = self.cli("compare", record, root, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["paths_match"])

    def test_missing_root_and_symlinks_fail_without_writing_manifest(self):
        result = self.cli("freeze", self.root / "missing", "--output", self.record)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.record.exists())
        (self.root / "link").symlink_to(self.root / "plan.md")
        result = self.cli("freeze", self.root, "--output", self.record)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.record.exists())


if __name__ == "__main__":
    unittest.main()
