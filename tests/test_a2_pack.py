"""U-06: real A1 freeze/compare and fabricated DEMO_ packs, offline only."""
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
from unittest.mock import patch

from datumseal import freeze, write_manifest
from datumseal.cli import main
from datumseal.contracts import load_schema, validate_contract
from datumseal.version import TOOL_VERSION
from tests.test_a2_last_revision import revision
from tests.test_ledger import ROOT, record


def pack_metadata(**changes):
    return dict(schema_version=1, tool_version=TOOL_VERSION, pack_version="2027-1",
                pack_year=2027, pack_seq=1, published_on="2027-01-15", supersedes=None,
                record_schema="record.v4", statistics=["DEMO_STATISTIC"], **changes)


def checked_record(**changes):
    row = revision(schema_version=4, verification={"checked_on": "2027-01-10", "checked_by": "independent_reviewer"})
    row.update(changes)
    return row


class PackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".a2-pack-test-", dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "DEMO_pack"
        self.root.mkdir()
        self.write_records(checked_record())
        self.write_pack(pack_metadata())
        (self.root / "PROVENANCE.md").write_text(
            "DEMO_架空資料が出典。DEMO_担当が加工。案内のみの架空見本。窓口: DEMO_窓口。\n", encoding="utf-8")
        self.freeze()

    def write_records(self, *rows):
        (self.root / "records.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    def write_pack(self, value):
        (self.root / "pack.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def freeze(self, **options):
        value = freeze(self.root, exclude=["manifest.json"], **options)
        # A1 refuses overwrites; test refreezes use separate archived manifests.
        target = self.root / "manifest.json"
        if target.exists():
            target.rename(self.root.parent / f"DEMO_manifest_{len(list(self.root.parent.glob('DEMO_manifest_*')))}.json")
        write_manifest(value, target)

    def cli(self, action="validate", path=None, expected=0):
        args = ["ledger", action, str(self.root if path is None else path), "--json"]
        if action != "validate":
            args += ["--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES", "--date", "2027-02-01"]
        if action == "last-revision":
            args += ["--period", "1995"]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        value = json.loads(out.getvalue())
        self.assertEqual(value["exit_code"], code)
        validate_contract(value, value["type"])
        if code:
            self.assertTrue(value["findings"][0]["reason"])
            self.assertTrue(value["findings"][0]["where"])
        return value

    def stopped_all(self, location):
        for action in ("validate", "asof", "last-revision"):
            with self.subTest(action=action):
                value = self.cli(action, expected=1)
                self.assertTrue(any(location in f["where"] for f in value["findings"]), value)
                self.assertFalse(value.get("records"))

    def test_four_file_pack_all_commands_and_v4_file(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        for action in ("validate", "asof", "last-revision"):
            value = self.cli(action)
            self.assertEqual(value["records"][0]["verification"]["checked_by"], "independent_reviewer")
            if action != "validate":
                self.assertEqual(value["selected"]["vintage_id"], "DEMO_V1")
            self.cli(action, path=self.root / "records.jsonl")
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_single_character_tamper_each_payload(self):
        for name in ("records.jsonl", "PROVENANCE.md", "pack.json"):
            with self.subTest(name=name):
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original.replace(b"DEMO_", b"XEMO_", 1) if b"DEMO_" in original else original + b"x")
                self.stopped_all(name)
                path.write_bytes(original)

    def test_missing_manifest(self):
        (self.root / "manifest.json").rename(self.root.parent / "DEMO_saved_manifest.json")
        self.stopped_all("manifest.json")

    def test_broken_manifest(self):
        (self.root / "manifest.json").write_text("{", encoding="utf-8")
        self.stopped_all("manifest.json")

    def test_bad_manifest_self_hash(self):
        path = self.root / "manifest.json"
        value = json.loads(path.read_text())
        value["manifest_sha256"] = "0" * 64
        path.write_text(json.dumps(value))
        self.stopped_all("manifest.json")

    def test_extra_file_even_when_ignored_by_a1(self):
        (self.root / ".DS_Store").write_text("DEMO_extra")
        self.stopped_all(".DS_Store")

    def test_missing_file(self):
        (self.root / "PROVENANCE.md").rename(self.root.parent / "DEMO_saved_provenance.md")
        self.stopped_all("PROVENANCE.md")

    def test_manifest_must_cover_all_three_payloads(self):
        self.freeze(ignore=["pack.json"])
        self.stopped_all("pack.json")

    def test_moved_identical_file_does_not_pass_content_only_comparison(self):
        (self.root / "PROVENANCE.md").rename(self.root / "DEMO_moved.md")
        self.stopped_all("PROVENANCE.md")

    def test_broken_pack_after_valid_freeze(self):
        (self.root / "pack.json").write_text("{", encoding="utf-8")
        self.freeze()
        self.stopped_all("pack.json")

    def test_pack_required_fields_and_types(self):
        original = pack_metadata()
        for field in original:
            for mode in ("missing", "wrong_type"):
                with self.subTest(field=field, mode=mode):
                    value = dict(original)
                    if mode == "missing":
                        del value[field]
                    else:
                        value[field] = [] if field != "statistics" else "DEMO_STATISTIC"
                    self.write_pack(value)
                    self.freeze()
                    self.stopped_all("pack.json")

    def test_pack_seq_bounds_and_invalid_date(self):
        for field, values in (("pack_seq", (0, 5, -1, True, "1")),
                              ("published_on", ("2027-02-30", "2027-1-01", "2027-01-01\n")),
                              ("record_schema", ("record.v2", "record.v999")),
                              ("statistics", ([], ["DEMO_OTHER"], ["DEMO_STATISTIC"] * 2))):
            for invalid in values:
                with self.subTest(field=field, invalid=invalid):
                    value = pack_metadata()
                    value[field] = invalid
                    self.write_pack(value)
                    self.freeze()
                    self.stopped_all("pack.json")

    def test_all_allowed_sequences_and_supersedes(self):
        for seq in (1, 2, 3, 4):
            value = pack_metadata()
            value.update(pack_version=f"2027-{seq}", pack_seq=seq,
                         supersedes=None if seq == 1 else f"2027-{seq - 1}")
            self.write_pack(value)
            self.freeze()
            self.cli()

    def test_record_schema_mismatch(self):
        value = pack_metadata()
        value["record_schema"] = "record.v3"
        self.write_pack(value)
        self.freeze()
        self.stopped_all("records.jsonl")

    def test_record_validate_stop_with_valid_manifest(self):
        for row in (checked_record(change_types=["DEMO_BAD"]), checked_record(revision_start="2099")):
            self.write_records(row)
            self.freeze()
            self.stopped_all("records.jsonl")

    def test_v3_pack_remains_readable(self):
        self.write_records(revision())
        value = pack_metadata()
        value["record_schema"] = "record.v3"
        self.write_pack(value)
        self.freeze()
        for action in ("validate", "asof", "last-revision"):
            self.assertEqual(self.cli(action)["schema_version"], 4)

    def test_verification_optional_strict_and_v1_v2_v3_unchanged(self):
        from datumseal.ledger import validate_ledger
        path = self.root / "records.jsonl"
        for row in (record(), revision(schema_version=2), revision(), checked_record()):
            if row["schema_version"] == 2:
                row.pop("revision_end")
            self.write_records(row)
            self.assertTrue(validate_ledger(path).ok)
        row = checked_record()
        row.pop("verification")
        self.write_records(row)
        self.assertTrue(validate_ledger(path).ok)
        for bad in ({}, None, {"checked_on": "2027-01-10"},
                    {"checked_by": "independent_reviewer"}, {"checked_on": "2027-02-30", "checked_by": "independent_reviewer"},
                    {"checked_on": "2027-01-10", "checked_by": "DEMO_UNKNOWN"},
                    {"checked_on": "2027-01-10", "checked_by": "independent_reviewer", "note": "DEMO_"}):
            self.write_records(checked_record(verification=bad))
            self.assertFalse(validate_ledger(path).ok, bad)
        for who in ("independent_reviewer", "compiler", "automated_check"):
            self.write_records(checked_record(verification={"checked_on": "2027-01-10", "checked_by": who}))
            self.assertTrue(validate_ledger(path).ok)
        for version in ("1.0", 2, 3):
            row = record() if version == "1.0" else revision()
            row["schema_version"] = version
            if version == 2:
                row.pop("revision_end")
            row["verification"] = {"checked_on": "2027-01-10", "checked_by": "independent_reviewer"}
            self.write_records(row)
            self.assertFalse(validate_ledger(path).ok)

    def test_manifest_gate_runs_before_pack_parsing(self):
        (self.root / "pack.json").write_text("{", encoding="utf-8")
        for action in ("validate", "asof", "last-revision"):
            self.assertEqual(self.cli(action, expected=1)["findings"][0]["code"], "pack_hash_mismatch")

    def test_v4_record_stop_findings_and_mixed_versions(self):
        self.write_records(checked_record(exit_code=1))
        self.freeze()
        self.stopped_all("records.jsonl")
        self.write_records(checked_record(), revision(vintage_id="DEMO_V2"))
        self.freeze()
        self.stopped_all("records.jsonl:line:2")

    def test_duplicate_keys_nonfinite_and_non_utf8_pack(self):
        for raw in (b'{"schema_version":1,"schema_version":1}', b'{"pack_year":NaN}', b'\xff'):
            (self.root / "pack.json").write_bytes(raw)
            self.freeze()
            self.stopped_all("pack.json")

    def test_v4_python_selection_results_validate_and_preserve_verification(self):
        from datumseal.ledger import asof, last_revision
        path = self.root / "records.jsonl"
        values = [asof(path, "DEMO_STATISTIC", "DEMO_SERIES", "2027-02-01"),
                  last_revision(path, "DEMO_STATISTIC", "DEMO_SERIES", "1995", "2027-02-01")]
        for value in values:
            validate_contract(value, value["type"])
            self.assertEqual(value["schema_version"], 4)
            self.assertEqual(value["selected"]["verification"]["checked_by"], "independent_reviewer")

    def test_v4_contract_and_new_schemas(self):
        validate_contract(checked_record(), "revision_record")
        validate_contract(pack_metadata(), "record_pack")
        self.assertEqual(load_schema("revision_record", 4)["properties"]["schema_version"]["const"], 4)
        for name in ("ledger_result", "asof_result", "last_revision_result"):
            load_schema(name, 2)

    def test_symlink_and_extra_directory_stop(self):
        extra = self.root / "DEMO_extra"
        extra.mkdir()
        self.stopped_all("DEMO_extra")
        extra.rmdir()
        path = self.root / "PROVENANCE.md"
        path.rename(self.root.parent / "DEMO_link_target.md")
        path.symlink_to("../DEMO_link_target.md")
        self.stopped_all("PROVENANCE.md")

    def test_special_file_input_is_usage_error_without_opening_it(self):
        import os
        path = self.root.parent / "DEMO_pipe"
        os.mkfifo(path)
        run = subprocess.run([sys.executable, "-B", "-S", "-m", "datumseal", "ledger",
                              "validate", str(path), "--json"], cwd=ROOT,
                             capture_output=True, text=True, timeout=2)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)

    def test_special_manifest_stops_without_opening_it(self):
        import os
        path = self.root / "manifest.json"
        path.rename(self.root.parent / "DEMO_saved_manifest.json")
        os.mkfifo(path)
        run = subprocess.run([sys.executable, "-B", "-S", "-m", "datumseal", "ledger",
                              "validate", str(self.root), "--json"], cwd=ROOT,
                             capture_output=True, text=True, timeout=2)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        value = json.loads(run.stdout)
        self.assertEqual(value["findings"][0]["where"], "manifest.json")

    def test_bad_usage_is_two_internal_failure_is_three(self):
        self.cli(path=self.root / "DEMO_missing", expected=2)
        with patch("datumseal.compare", side_effect=RuntimeError("DEMO_internal")):
            self.cli(expected=3)


class PackReadmeTests(unittest.TestCase):
    def test_pack_readme_script_produces_documented_results(self):
        readme = (ROOT / "docs/ja/05-record-packs.md").read_text(encoding="utf-8")
        match = re.search(r"<!-- DEMO_PACK_BEGIN -->\s*```sh\n(.*?)```", readme, re.S)
        self.assertIsNotNone(match, "copyable pack commands missing")
        with tempfile.TemporaryDirectory(prefix=".a2-pack-readme-test-", dir=ROOT) as directory:
            launcher = Path(directory) / "datumseal"
            launcher.write_text(
                "#!/bin/sh\nexec " + shlex.quote(sys.executable) + ' -B -S -m datumseal "$@"\n',
                encoding="utf-8",
            )
            launcher.chmod(0o700)
            env = dict(os.environ, PYTHONPATH=str(ROOT),
                       PATH=directory + os.pathsep + os.environ.get("PATH", os.defpath))
            run = subprocess.run(["/bin/sh", "-eu", "-c", match[1]], cwd=directory,
                                 env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            results = [json.loads(line) for line in run.stdout.splitlines()]
            self.assertEqual(len(results), 4)
            self.assertEqual([v["exit_code"] for v in results], [0, 0, 0, 0])
            self.assertEqual([v["type"] for v in results], ["manifest", "ledger_result", "asof_result", "last_revision_result"])
            for value in results[2:]:
                self.assertEqual(value["selected"]["vintage_id"], "DEMO_V1")
            self.assertEqual(set(p.name for p in (Path(directory) / "DEMO_pack").iterdir()),
                             {"records.jsonl", "PROVENANCE.md", "pack.json", "manifest.json"})


if __name__ == "__main__":
    unittest.main()
