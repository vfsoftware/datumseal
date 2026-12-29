"""seen command family and minimal A3 hook, with synthetic DEMO_ data."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.helpers import ROOT, fixture_directory, make_xlsx
from tests.test_a4_seen import T0, T1, T2, T3, entry


class SeenCLITests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()
        self.log = self.root / "DEMO_seen.jsonl"
        self.table = self.root / "DEMO_table.csv"
        self.table.write_text("year,DEMO_A,DEMO_B\n2023,1,2\n2024,3,4\n", encoding="utf-8")

    def invoke(self, *args):
        from datumseal.cli import main
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(map(str, args)))
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        value = json.loads(out.getvalue())
        self.assertEqual(value["exit_code"], code)
        from datumseal.seen_contracts import validate_contract
        validate_contract(value, value["type"])
        return code, value, err.getvalue()

    def add(self):
        return self.invoke("seen", "add", self.log, "--series", "DEMO_A", "--period", "2023",
                           "--who", "DEMO_READER", "--read-tool", "DEMO_TOOL", "--seen-at", T0, "--json")

    def manifest(self, created_at=T1):
        from datumseal import freeze, write_manifest
        from datumseal.manifest import _digest
        study = self.root / "DEMO_study"
        study.mkdir()
        (study / "DEMO_plan.txt").write_text("DEMO plan")
        value = freeze(study)
        value["created_at"] = created_at
        value["manifest_sha256"] = _digest(value)
        path = self.root / "DEMO_manifest.json"
        write_manifest(value, path)
        return path

    def test_zero_byte_existing_log_cannot_clear_history(self):
        self.assertEqual(self.add()[0], 0)
        manifest = self.manifest()
        self.assertEqual(self.invoke("seen", "check", self.log, "--manifest", manifest, "--json")[0], 1)
        self.log.write_bytes(b"")
        for action in (("check", self.log, "--manifest", manifest), ("list", self.log),
                       ("add", self.log, "--series", "DEMO_B", "--period", "2024")):
            with self.subTest(action=action[0]):
                code, value, _ = self.invoke("seen", *action, "--json")
                self.assertEqual(code, 1)
                self.assertEqual(value["findings"][0]["code"], "input_stopped")
                self.assertEqual(self.log.read_bytes(), b"")

    def test_add_check_list_json_and_manifest_uses_created_at(self):
        self.assertEqual(self.add()[0], 0)
        code, value, _ = self.invoke("seen", "check", self.log, "--manifest", self.manifest(),
                                      "--series", "DEMO_A", "--period", "2023", "--json")
        self.assertEqual(code, 1)
        self.assertTrue(value["exploratory"])
        self.assertEqual(value["label"], "既見データからの探索")
        self.assertEqual(self.invoke("seen", "check", self.log, "--json")[0], 0)
        self.assertEqual(self.invoke("--json", "seen", "list", self.log)[0], 0)
        self.assertEqual(self.invoke("seen", "--json", "list", self.log)[0], 0)
        self.assertEqual(self.invoke("seen", "list", self.root / "DEMO_missing", "--json")[0], 2)

    def test_all_actions_exit_zero_one_two_three_and_sanitize_internal_errors(self):
        self.add()
        with patch("datumseal.seen_cli.append_seen", side_effect=RuntimeError("DEMO_SECRET")):
            code, value, err = self.add()
        self.assertEqual(code, 3)
        self.assertNotIn("DEMO_SECRET", json.dumps(value) + err)
        for action in ("check", "list"):
            with patch("datumseal.seen_cli.load_seen", side_effect=RuntimeError("DEMO_SECRET")):
                self.assertEqual(self.invoke("seen", action, self.log, "--json")[0], 3)
        self.log.write_bytes(self.log.read_bytes().replace(b'DEMO_A', b'DEMO_B'))
        before = self.log.read_bytes()
        for action in ("check", "list"):
            code, value, _ = self.invoke("seen", action, self.log, "--json")
            self.assertEqual(code, 1)
            self.assertEqual(value["findings"][0]["level"], "stop")
        self.assertEqual(self.add()[0], 1)
        self.assertEqual(self.log.read_bytes(), before)
        for args in (("seen", "add"), ("seen", "check"), ("seen", "list"),
                     ("seen", "add", self.log, "--series", " ", "--period", "2023"),
                     ("seen", "check", self.log, "--series", "DEMO_A")):
            self.assertEqual(self.invoke(*args, "--json")[0], 2)

    def test_invalid_dates_unknown_versions_bad_manifest_and_bad_manual_input_exit_two(self):
        self.assertEqual(self.invoke("seen", "add", self.log, "--series", "DEMO_A", "--period", "2023",
                                     "--seen-at", "not-a-time", "--json")[0], 2)
        self.add()
        bad_manifest = self.root / "DEMO_bad.json"
        bad_manifest.write_text('{}')
        self.assertEqual(self.invoke("seen", "check", self.log, "--manifest", bad_manifest, "--json")[0], 2)
        bad_import = self.root / "DEMO_manual.jsonl"
        bad_import.write_text('{bad')
        self.assertEqual(self.invoke("seen", "add", self.log, "--import", bad_import, "--json")[0], 2)
        row = json.loads(self.log.read_text())
        row["schema_version"] = 999
        self.log.write_text(json.dumps(row) + "\n")
        self.assertEqual(self.invoke("seen", "check", self.log, "--json")[0], 2)

    def test_manual_import_and_similar_names_do_not_match(self):
        path = self.root / "DEMO_manual.json"
        path.write_text(json.dumps([dict(entry(), series="DEMO-A"), dict(entry(), series="DEMO_AA")]))
        self.assertEqual(self.invoke("seen", "add", self.log, "--import", path, "--json")[0], 0)
        code, result, _ = self.invoke("seen", "check", self.log, "--manifest", self.manifest(),
                                      "--series", "DEMO_A", "--json")
        self.assertEqual(code, 0)
        self.assertFalse(result["exploratory"])
        self.assertTrue(result["similar_series"])
        self.assertTrue(all(r["source"] == "manual" for r in result["records"]))

    def test_read_records_each_exposed_cell_and_keeps_existing_report(self):
        from datumseal.seen import load_seen
        code, original, _ = self.invoke("read", self.table, "--json")
        code2, hooked, _ = self.invoke("read", self.table, "--record-seen", self.log,
                                        "--seen-who", "DEMO_READER", "--seen-vintage-id", "DEMO_V1", "--json")
        self.assertEqual(code2, code)
        for value in (original, hooked):
            value.pop("generated_at")
        self.assertEqual(hooked, original)
        rows = load_seen(self.log)
        self.assertEqual({row["read_tool"] for row in rows}, {"datumseal read"})
        self.assertEqual([(r["series"], r["period"]) for r in rows],
                         [("DEMO_A", "2023"), ("DEMO_B", "2023"), ("DEMO_A", "2024"), ("DEMO_B", "2024")])
        self.assertEqual([r["reading"]["row"] for r in rows], [2, 2, 3, 3])
        self.assertEqual([r["reading"]["column"] for r in rows], [2, 3, 2, 3])
        self.assertTrue(all(r["source"] == "read" and r["who"] == "DEMO_READER" and r["vintage_id"] == "DEMO_V1" for r in rows))
        self.assertTrue(all(r["seen_at"] == r["generated_at"] for r in rows))

    def test_read_problem_rows_strict_report_end_range_and_input_error(self):
        from datumseal.seen import load_seen
        self.table.write_text("year,DEMO_A\n2023,1\nDEMO_BAD,2\n2024,3\n", encoding="utf-8")
        for mode in ("strict", "report"):
            log = self.root / ("DEMO_" + mode + ".jsonl")
            code, value, _ = self.invoke("read", self.table, "--mode", mode, "--record-seen", log)
            self.assertEqual(code, 1)
            self.assertEqual(len(load_seen(log)), 3)
            self.assertEqual([r["reading"]["row"] for r in load_seen(log)], [2, 3, 4])
        self.table.write_text("year,DEMO_A\n2023,1\n2024,3\n", encoding="utf-8")
        self.assertEqual(self.invoke("read", self.table, "--end-row", "2", "--record-seen", self.log)[0], 1)
        self.assertEqual(len(load_seen(self.log)), 2)
        missing = self.root / "DEMO_no_log.jsonl"
        self.assertEqual(self.invoke("read", self.root / "DEMO_missing.csv", "--record-seen", missing)[0], 2)
        self.assertFalse(missing.exists())

    def test_read_multiline_period_and_xlsx_selected_sheet_two_headers(self):
        from datumseal.seen import load_seen
        self.table.write_text('year,DEMO_A\n"2023\n",1\n', encoding="utf-8")
        self.invoke("read", self.table, "--record-seen", self.log)
        self.assertEqual(load_seen(self.log)[0]["reading"]["period_label"], "2023\n")
        self.assertEqual(load_seen(self.log)[0]["reading"]["line_end"], 3)
        xlsx = make_xlsx(self.root / "DEMO_table.xlsx", [["年", "DEMO_A"], ["年", "DEMO_B"], ["2023", "…"]], second_sheet=True)
        log = self.root / "DEMO_xlsx.jsonl"
        self.assertEqual(self.invoke("read", xlsx, "--sheet", "合成表", "--header-rows", "2", "--record-seen", log)[0], 0)
        row = load_seen(log)[0]
        self.assertEqual(row["series"], "DEMO_A / DEMO_B")
        self.assertEqual(row["reading"]["sheet"], "合成表")
        self.assertEqual(row["reading"]["row"], 3)

    def test_read_refuses_corrupt_log_and_protects_input_alias(self):
        self.add()
        self.log.write_bytes(self.log.read_bytes().replace(b'DEMO_A', b'DEMO_B'))
        self.assertEqual(self.invoke("read", self.table, "--record-seen", self.log)[0], 1)
        before = self.table.read_bytes()
        self.assertEqual(self.invoke("read", self.table, "--record-seen", self.table)[0], 2)
        self.assertEqual(self.table.read_bytes(), before)

    def test_read_rejected_years_keep_their_exact_period_and_actual_width(self):
        from datumseal.seen import load_seen
        self.table.write_text("year,DEMO_A,DEMO_B\n2023,1,2\n2024,1,2,3\n2025,4\n", encoding="utf-8")
        code, _, _ = self.invoke("read", self.table, "--mode", "report", "--record-seen", self.log)
        self.assertEqual(code, 1)
        rows = load_seen(self.log)
        self.assertEqual([(r["period"], r["reading"]["column"]) for r in rows],
                         [("2023", 2), ("2023", 3), ("2024", 2), ("2024", 3), ("2025", 2)])
        self.assertEqual(rows[2]["reading"]["columns_read"], 4)
        self.assertEqual(rows[-1]["reading"]["columns_read"], 2)
        self.assertTrue(any(f["code"] == "unmapped_columns" for f in rows[2]["findings"]))

    def test_legacy_manifest_offset_is_compared_as_an_instant(self):
        from datumseal.manifest import _digest
        self.add()
        path = self.manifest()
        value = json.loads(path.read_text())
        legacy = {k: value[k] for k in ("hash_algorithm", "created_at", "files", "excluded_paths")}
        legacy.update(schema_version=1, created_at="2026-01-02T09:00:00+09:00")
        legacy["manifest_sha256"] = _digest(legacy)
        path.write_text(json.dumps(legacy))
        self.assertEqual(self.invoke("seen", "check", self.log, "--manifest", path, "--series", "DEMO_A", "--json")[0], 1)

    def test_internal_failure_has_code_three_at_process_boundary(self):
        self.add()
        cases = (("append_seen", ["seen", "add", str(self.log), "--series", "DEMO_A", "--period", "2023"]),
                 ("load_seen", ["seen", "check", str(self.log)]),
                 ("load_seen", ["seen", "list", str(self.log)]))
        script = """
import json, sys
from unittest.mock import patch
from datumseal.cli import main
with patch('datumseal.seen_cli.' + sys.argv[1], side_effect=RuntimeError('DEMO_PRIVATE')):
    raise SystemExit(main(json.loads(sys.argv[2]) + ['--json']))
"""
        for target, args in cases:
            run = subprocess.run([sys.executable, "-B", "-c", script, target, json.dumps(args)],
                                 cwd=ROOT, text=True, capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 3, run.stderr)
            self.assertEqual(json.loads(run.stdout)["exit_code"], 3)
            self.assertNotIn("DEMO_PRIVATE", run.stdout + run.stderr)

    def test_real_process_and_human_table(self):
        run = subprocess.run([sys.executable, "-B", "-m", "datumseal", "seen", "add", str(self.log),
                              "--series", "DEMO_A", "--period", "2023", "--json"],
                             cwd=ROOT, text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["command"], "seen add")
        from datumseal.cli import main
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["seen", "list", str(self.log)]), 0)
        self.assertIn("| 系列 |", out.getvalue())


if __name__ == "__main__":
    unittest.main()
