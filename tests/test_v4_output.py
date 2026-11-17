"""V-04: shell consumers, C0 preservation and atomic result publication."""
from contextlib import redirect_stderr, redirect_stdout
import csv
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.helpers import ROOT
from tests.test_ledger import record


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="DEMO_V4_日本語 空白_", dir=ROOT / "tests")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.table = self.base / "DEMO_入力 表.csv"
        self.table.write_text("year,DEMO_値\n2023,4\n", encoding="utf-8")
        self.study = self.base / "DEMO_研究 フォルダ"
        self.study.mkdir()
        (self.study / "DEMO_plan.txt").write_text("DEMO plan", encoding="utf-8")
        self.manifest = self.base / "DEMO_凍結.json"
        self.ledger = self.base / "DEMO_台帳.jsonl"
        self.ledger.write_text(json.dumps(record(), ensure_ascii=False) + "\n", encoding="utf-8")
        self.log = self.base / "DEMO_既見.jsonl"
        self.assertEqual(self.run_cli("freeze", self.study, "--output", self.manifest, "--json").returncode, 0)
        self.assertEqual(self.run_cli("seen", "add", self.log, "--series", "DEMO_A", "--period", "2023", "--json").returncode, 0)

    def run_cli(self, *args, script=None):
        command = shlex.join([sys.executable, "-B", "-m", "datumseal", *map(str, args)])
        return subprocess.run(["/usr/bin/env", "-i", "HOME=" + str(self.base), "PATH=/usr/bin:/bin",
                               "/bin/sh", "-c", script or command], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8", timeout=10)

    def cases(self):
        return [(["read", self.table, "--encoding", "utf-8"], 0),
                (["freeze", self.study, "--output", self.base / "DEMO_new_manifest.json"], 0),
                (["verify", self.manifest, self.study], 0),
                (["ledger", "validate", self.ledger], 0),
                (["ledger", "asof", self.ledger, "--statistic", "DEMO_STATISTIC",
                  "--series", "DEMO_SERIES", "--date", "2026-07-02"], 0),
                (["seen", "add", self.log, "--series", "DEMO_B", "--period", "2024"], 0),
                (["seen", "check", self.log], 0), (["seen", "list", self.log], 0)]

    def assert_saved(self, run, path, expected):
        self.assertEqual(run.returncode, expected, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [str(path)])
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["exit_code"], run.returncode)
        from datumseal.seen_contracts import validate_contract
        validate_contract(value, value["type"])
        return value

    def test_all_eight_operations_save_c0_through_clean_shell(self):
        for index, (args, code) in enumerate(self.cases()):
            with self.subTest(args=args):
                out = self.base / f"DEMO_出力 {index}.json"
                self.assert_saved(self.run_cli(*args, "--out", out), out, code)

    def test_each_operation_saves_exit_two_for_invalid_input(self):
        missing = self.base / "DEMO_無い"
        for index, (args, _) in enumerate(self.cases()):
            args = list(args)
            args[2 if args[0] in ("ledger", "seen") else 1] = missing
            if args[:2] == ["seen", "add"]:
                args = ["seen", "add", self.base / "DEMO_new_seen", "--series", "DEMO_A"]
            out = self.base / f"DEMO_error_{index}.json"
            with self.subTest(args=args):
                self.assert_saved(self.run_cli(*args, "--json", "--out", out), out, 2)

    def test_semantic_stops_keep_exit_one_in_files(self):
        self.table.write_text("year,DEMO_値\n2023,4\nDEMO_不明,5\n", encoding="utf-8")
        (self.study / "DEMO_plan.txt").write_text("DEMO changed", encoding="utf-8")
        self.ledger.write_text((json.dumps(record()) + "\n") * 2, encoding="utf-8")
        self.log.write_bytes(self.log.read_bytes().replace(b"DEMO_A", b"DEMO_X"))
        (self.study / "DEMO_link").symlink_to("DEMO_plan.txt")
        for index, (args, _) in enumerate(self.cases()):
            # verify has its own content mismatch; remove the link for that call.
            if args[0] == "verify":
                (self.study / "DEMO_link").unlink()
            if args[:2] == ["ledger", "asof"]:
                self.ledger.write_text(json.dumps(record()) + "\n", encoding="utf-8")
                args = [*args[:-1], "2026-06-01"]
            out = self.base / f"DEMO_stop_{index}.json"
            with self.subTest(args=args):
                self.assert_saved(self.run_cli(*args, "--out", out), out, 1)

    def test_csv_is_only_findings_utf8_without_bom_and_rfc4180(self):
        reason = 'DEMO_理由, "引用"\r\n次の行'
        value = json.loads((ROOT / "datumseal/examples/DEMO_revision_record.json").read_text(encoding="utf-8"))
        value["findings"] = [dict(level="continue", code="DEMO_NOTE", reason=reason, where="citation")]
        self.ledger.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
        out = self.base / "DEMO_結果.csv"
        run = self.run_cli("ledger", "validate", self.ledger, "--format", "csv", "--out", out)
        self.assertEqual(run.returncode, 0, run.stderr)
        raw = out.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw.decode("utf-8"), 'level,code,reason,where\r\ncontinue,DEMO_NOTE,"DEMO_理由, ""引用""\r\n次の行",line:1:citation\r\n')
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"), newline="")))
        self.assertEqual(rows, [dict(value["findings"][0], where="line:1:citation")])

    def test_csv_for_every_operation_and_empty_findings_header(self):
        for index, (args, code) in enumerate(self.cases()):
            out = self.base / f"DEMO_{index}.csv"
            with self.subTest(args=args):
                run = self.run_cli(*args, "--format", "csv", "--out", out)
                self.assertEqual(run.returncode, code, run.stderr)
                with out.open(encoding="utf-8", newline="") as stream:
                    rows = csv.reader(stream)
                    self.assertEqual(next(rows), ["level", "code", "reason", "where"])
        run = self.run_cli("read", self.table, "--encoding", "utf-8", "--format", "csv")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "level,code,reason,where\n")

    def test_csv_and_json_conflict_is_usage_error_without_side_effects(self):
        out = self.base / "DEMO_conflict.csv"
        run = self.run_cli("seen", "add", self.base / "DEMO_new_log", "--series", "DEMO_A",
                           "--period", "2023", "--json", "--format", "csv", "--out", out)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertFalse((self.base / "DEMO_new_log").exists())

    def test_existing_result_refused_before_side_effect_then_force_replaces(self):
        out = self.base / "DEMO_existing.json"
        out.write_bytes(b"DEMO old")
        new_log = self.base / "DEMO_new_log"
        args = ["seen", "add", new_log, "--series", "DEMO_A", "--period", "2023", "--out", out]
        run = self.run_cli(*args)
        self.assertEqual(run.returncode, 2)
        self.assertTrue(run.stderr.strip())
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(out.read_bytes(), b"DEMO old")
        self.assertFalse(new_log.exists())
        self.assert_saved(self.run_cli(*args, "--force"), out, 0)

    def test_missing_parent_and_directory_output_refused_before_freeze(self):
        for out in (self.base / "DEMO_missing_parent" / "DEMO_result.json", self.study):
            manifest = self.base / "DEMO_not_written.json"
            run = self.run_cli("freeze", self.study, "--output", manifest, "--out", out, "--force")
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertFalse(manifest.exists())
            self.assertTrue(run.stderr.strip())

    def test_force_cannot_overwrite_input_or_command_artifact(self):
        before = self.table.read_bytes()
        for target in (self.table,):
            run = self.run_cli("read", self.table, "--out", target, "--force")
            self.assertEqual(run.returncode, 2)
            self.assertEqual(self.table.read_bytes(), before)
        artifact = self.base / "DEMO_shared.json"
        run = self.run_cli("freeze", self.study, "--output", artifact, "--out", artifact, "--force")
        self.assertEqual(run.returncode, 2)
        self.assertFalse(artifact.exists())

    def test_freeze_force_protects_root_relative_ledger(self):
        ledger = self.study / "DEMO_ledger.jsonl"
        ledger.write_bytes(self.ledger.read_bytes())
        before = ledger.read_bytes()
        run = self.run_cli("freeze", self.study, "--output", self.base / "DEMO_vintage_manifest.json",
                           "--asof", "2026-07-02", "--ledger", ledger.name,
                           "--out", ledger, "--force")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual(ledger.read_bytes(), before)

    def test_result_inside_freeze_root_does_not_invalidate_snapshot(self):
        manifest = self.study / "DEMO_manifest.json"
        out = self.study / "DEMO_result.json"
        self.assert_saved(self.run_cli("freeze", self.study, "--output", manifest, "--out", out), out, 0)
        run = self.run_cli("verify", manifest, self.study, "--json")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assert_saved(self.run_cli("verify", manifest, self.study, "--out", out, "--force"), out, 0)

    def test_atomic_failure_leaves_previous_file_and_no_temporary_files(self):
        from datumseal.cli import main
        out = self.base / "DEMO_atomic.json"
        out.write_bytes(b"DEMO old")
        before = set(self.base.iterdir())
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("os.replace", side_effect=OSError("DEMO_PRIVATE")), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["read", str(self.table), "--out", str(out), "--force"])
        self.assertEqual(code, 2)
        self.assertEqual(out.read_bytes(), b"DEMO old")
        self.assertEqual(set(self.base.iterdir()), before)
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn("DEMO_PRIVATE", stderr.getvalue())

    def test_internal_error_file_matches_actual_exit_three(self):
        out = self.base / "DEMO_internal.json"
        script = "from unittest.mock import patch; from datumseal.cli import main\nwith patch('datumseal.tables.cli.read_table', side_effect=RuntimeError('DEMO_PRIVATE')):\n raise SystemExit(main(" + repr(["read", str(self.table), "--out", str(out)]) + "))\n"
        command = shlex.join([sys.executable, "-B", "-c", script])
        run = self.run_cli(script=command)
        self.assert_saved(run, out, 3)
        self.assertNotIn("DEMO_PRIVATE", out.read_text(encoding="utf-8") + run.stderr)

    def test_common_options_work_before_command_and_family_action(self):
        for index, args in enumerate((["read", self.table, "--encoding", "utf-8"],
                                      ["seen", "--format", "json", "list", self.log],
                                      ["ledger", "--format", "json", "validate", self.ledger])):
            out = self.base / f"DEMO_global_{index}.json"
            self.assert_saved(self.run_cli("--out", out, *args), out, 0)

    def test_bad_operation_arguments_are_saved_as_c0_usage_errors(self):
        for index, args in enumerate((["read", self.table, "--mode", "DEMO_bad"],
                                      ["seen", "add", self.log, "--period"],
                                      ["ledger", "asof", self.ledger])):
            out = self.base / f"DEMO_usage_{index}.json"
            value = self.assert_saved(self.run_cli(*args, "--out", out, "--json"), out, 2)
            self.assertEqual(value["findings"][0]["code"], "usage_error")

    def test_parse_failure_with_force_cannot_destroy_input(self):
        before = self.table.read_bytes()
        run = self.run_cli("read", self.table, "--DEMO_unknown", "--out", self.table, "--force")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual(self.table.read_bytes(), before)

    def test_all_operations_preserve_internal_error_exit_in_real_process(self):
        targets = ["datumseal.tables.cli.read_table", "datumseal.cli.freeze", "datumseal.cli.compare",
                   "datumseal.ledger.sources.validate_ledger", "datumseal.cli.asof",
                   "datumseal.seen_cli.append_seen", "datumseal.seen_cli.load_seen",
                   "datumseal.seen_cli.load_seen"]
        for index, ((args, _), target) in enumerate(zip(self.cases(), targets)):
            out = self.base / f"DEMO_internal_{index}.json"
            script = ("from unittest.mock import patch; from datumseal.cli import main\nwith patch(" +
                      repr(target) + ", side_effect=RuntimeError('DEMO_PRIVATE')):\n raise SystemExit(main(" +
                      repr([*map(str, args), "--out", str(out)]) + "))\n")
            with self.subTest(args=args):
                result = self.run_cli(script=shlex.join([sys.executable, "-B", "-c", script]))
                self.assert_saved(result, out, 3)
                self.assertNotIn("DEMO_PRIVATE", out.read_text(encoding="utf-8") + result.stderr)

    def test_no_clobber_when_destination_appears_during_processing(self):
        from datumseal.cli import main
        from datumseal.tables.readers import read_table
        out = self.base / "DEMO_race.json"
        def concurrent_file(*args, **kwargs):
            out.write_bytes(b"DEMO concurrent result")
            return read_table(*args, **kwargs)
        before = set(self.base.iterdir())
        with patch("datumseal.tables.cli.read_table", side_effect=concurrent_file), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(["read", str(self.table), "--encoding", "utf-8", "--out", str(out)])
        self.assertEqual(code, 2)
        self.assertEqual(out.read_bytes(), b"DEMO concurrent result")
        self.assertEqual(set(self.base.iterdir()), before | {out})

    def test_failed_temp_write_cannot_publish_partial_json(self):
        from datumseal.cli import main
        out = self.base / "DEMO_partial.json"
        before = set(self.base.iterdir())
        # ENOSPC-like flush failure after content is written but before publication.
        with patch("os.fsync", side_effect=OSError("DEMO_PRIVATE")), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(["read", str(self.table), "--out", str(out)])
        self.assertEqual(code, 2)
        self.assertFalse(out.exists())
        self.assertEqual(set(self.base.iterdir()), before)

    def test_force_protects_symlink_and_hardlink_input_aliases(self):
        import os
        before = self.table.read_bytes()
        for name, make_link in (("DEMO_symbolic.csv", lambda p: p.symlink_to(self.table)),
                                ("DEMO_hard.csv", lambda p: os.link(self.table, p))):
            alias = self.base / name
            make_link(alias)
            run = self.run_cli("read", self.table, "--out", alias, "--force")
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertEqual(self.table.read_bytes(), before)

    def test_csv_stop_rows_match_c0_findings_and_exit_code(self):
        self.table.write_text("year,DEMO_value\nDEMO_不明,4\n", encoding="utf-8")
        canonical = self.run_cli("read", self.table, "--encoding", "utf-8", "--json")
        result = self.run_cli("read", self.table, "--encoding", "utf-8", "--format", "csv")
        self.assertEqual(result.returncode, canonical.returncode)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(list(csv.DictReader(io.StringIO(result.stdout))), json.loads(canonical.stdout)["findings"])


if __name__ == "__main__":
    unittest.main()
