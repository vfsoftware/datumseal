"""Q-08 acceptance: invented DEMO_ ledgers only, no external services."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from datumseal.contracts import load_schema, validate_contract
from datumseal.envelope import envelope
from tests.helpers import project_tool_version
from tests.test_ledger import ROOT, record


def revision(**changes):
    row = dict(record(), **envelope("revision_record", "ledger validate"))
    row.update(schema_version=3, revision_start="1990", revision_end="open")
    row.update(changes)
    return row


class RevisionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix=".a2-revision-test-", dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "DEMO_ledger.jsonl"
        self.write(revision())

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def query(self, period="1995", d="2026-09-01", **options):
        import datumseal.ledger
        self.assertTrue(callable(getattr(datumseal.ledger, "last_revision", None)), "last_revision API 未実装")
        value = datumseal.ledger.last_revision(self.path, options.pop("statistic", "DEMO_STATISTIC"),
                                       options.pop("series", "DEMO_SERIES"), period, d, **options)
        validate_contract(value, value["type"])
        return value

    def selected(self, value, vintage="DEMO_V1", partial=False):
        self.assertEqual(value["exit_code"], 0, value)
        self.assertTrue(value["found"])
        self.assertEqual(value["selected"]["vintage_id"], vintage)
        self.assertEqual(value["partial"], partial)

    def stopped(self, value, code):
        self.assertEqual(value["exit_code"], 1, value)
        self.assertFalse(value["found"])
        self.assertIsNone(value["selected"])
        self.assertFalse(value["partial"])
        self.assertIn(code, [f["code"] for f in value["findings"]])

    def test_revision_end_shape_order_and_release_quarter(self):
        from datumseal.ledger import validate_ledger
        for end, start, release, ok in [
            ("open", "1990", "2026-07-01", True),
            ("2026Q3", "1990", "2026-07-01", True),
            ("2026", "1990", "2026-07-01", False),
            ("2026", "1990", "2026-10-01", True),
            ("1993Q4", "1994", "2026-07-01", False),
            ("1994", "1994Q3", "2026-07-01", True),
            ("1994Q1", "1994Q3", "2026-07-01", False),
            ("0000", "1990", "2026-07-01", False),
            ("1994Q5", "1990", "2026-07-01", False),
            (None, "1990", "2026-07-01", False),
            (1994, "1990", "2026-07-01", False),
            ("open\n", "1990", "2026-07-01", False),
        ]:
            with self.subTest(end=end, start=start, release=release):
                self.write(revision(revision_end=end, revision_start=start, release_date=release))
                result = validate_ledger(self.path)
                self.assertEqual(result.ok, ok, result.errors)
                if not ok:
                    self.assertEqual(result.records, ())
                    self.assertEqual(result.errors[0].line, 1)
                    self.assertEqual(result.errors[0].field, "revision_end")

    def test_legacy_records_are_not_filled_or_rewritten(self):
        from datumseal.ledger import asof, validate_ledger
        legacy = record()
        v2 = dict(record(vintage_id="DEMO_V2", release_date="2026-08-01"),
                  **envelope("revision_record", "ledger validate"))
        v2["schema_version"] = 2
        for row in (legacy, v2):
            self.write(row)
            before = self.path.read_bytes()
            self.assertTrue(validate_ledger(self.path).ok)
            self.assertEqual(asof(self.path, "DEMO_STATISTIC", "DEMO_SERIES", "2026-09-01")["exit_code"], 0)
            value = self.query()
            self.stopped(value, "unknown_revision_end")
            self.assertNotIn("revision_end", value["records"][0])
            self.assertEqual(self.path.read_bytes(), before)
            self.write(dict(row, revision_end="open"))
            self.assertFalse(validate_ledger(self.path).ok)

    def test_v3_is_explicit_and_old_schema_files_stay_strict(self):
        from datumseal.ledger import record_schema
        self.assertEqual(record_schema(3)["properties"]["schema_version"]["const"], 3)
        validate_contract(revision(), "revision_record")
        for version in ("1.0", 2):
            self.assertNotIn("revision_end", load_schema("revision_record", version)["properties"])
        for version in (True, 3.0, "3", 4):
            with self.subTest(version=version), self.assertRaises(ValueError):
                record_schema(version)

    def test_comprehensive_then_annual_revision(self):
        self.write(revision(), revision(vintage_id="DEMO_ANNUAL", release_date="2026-08-01",
                                       revision_start="2023", revision_end="2025"))
        self.selected(self.query("1995"))
        self.selected(self.query("2024"), "DEMO_ANNUAL")
        self.selected(self.query("2023Q1"), "DEMO_ANNUAL")
        self.selected(self.query("2025Q4"), "DEMO_ANNUAL")
        self.selected(self.query("2022Q4"))
        self.selected(self.query("2026Q1"))

    def test_disjoint_ranges_share_version_without_duplicate(self):
        from datumseal.ledger import validate_ledger
        rows = [revision(release_date="2026-06-01"),
                revision(vintage_id="DEMO_SPLIT", revision_start="1994", revision_end="2000"),
                revision(vintage_id="DEMO_SPLIT", revision_start="2010", revision_end="2020")]
        for order in (rows, rows[::-1]):
            self.write(*order)
            self.assertTrue(validate_ledger(self.path).ok)
            self.selected(self.query("2005"))
            self.selected(self.query("2015"), "DEMO_SPLIT")
        self.write(rows[1], dict(rows[1], revision_end="2001"))
        self.assertEqual(validate_ledger(self.path).errors[0].code, "duplicate_record")

    def test_newer_unknown_blocks_and_older_unknown_only_warns(self):
        unknown = revision(vintage_id="DEMO_UNKNOWN", release_date="2026-08-01")
        del unknown["revision_end"]
        self.write(revision(), unknown)
        value = self.query()
        self.stopped(value, "unknown_revision_end")
        self.assertEqual(value["unknown_records"][0]["line"], 2)
        self.assertTrue(value["unknown_records"][0]["blocking"])
        self.assertIn("revision_end", value["findings"][-1]["reason"])
        self.assertIn("line:2", value["findings"][-1]["where"])
        self.write(unknown, revision(release_date="2026-09-01"))
        value = self.query()
        self.selected(value)
        self.assertFalse(value["unknown_records"][0]["blocking"])
        self.assertEqual(value["findings"][-1]["level"], "continue")

    def test_unknown_starting_after_query_does_not_block(self):
        unknown = revision(vintage_id="DEMO_UNKNOWN", revision_start="2000", release_date="2026-08-01")
        del unknown["revision_end"]
        self.write(revision(), unknown)
        self.selected(self.query())
        self.assertEqual(self.query()["unknown_records"], [])
        self.write(unknown)
        self.stopped(self.query(), "no_match")
        self.stopped(self.query("2001"), "unknown_revision_end")

    def test_year_partial_and_quarter_boundaries(self):
        self.write(revision(revision_start="1994Q3", revision_end="1995Q2"))
        self.selected(self.query("1994"), partial=True)
        self.selected(self.query("1995"), partial=True)
        self.selected(self.query("1994Q3"))
        self.stopped(self.query("1994Q2"), "no_match")
        self.stopped(self.query("1995Q3"), "no_match")
        unknown = revision(revision_start="1994Q3")
        del unknown["revision_end"]
        self.write(unknown)
        self.stopped(self.query("1994"), "unknown_revision_end")

    def test_future_withdrawal_statistic_series_and_base_filters(self):
        unknown = revision(vintage_id="DEMO_UNKNOWN", release_date="2026-10-01")
        del unknown["revision_end"]
        self.write(revision(base="2015年基準"), unknown,
                   revision(vintage_id="DEMO_WITHDRAWN", release_kind="取り下げ", release_date="2026-09-01"),
                   revision(statistic="DEMO_OTHER", release_date="2026-08-01"),
                   revision(series="DEMO_OTHER", release_date="2026-08-01"),
                   revision(vintage_id="DEMO_BASE", base="2020年基準", release_date="2026-08-01"))
        self.selected(self.query(base="2015年基準"))
        self.selected(self.query(), "DEMO_BASE")
        self.stopped(self.query(base="DEMO_ABSENT"), "no_match")
        row = revision()
        del row["base"]
        self.write(row)
        self.selected(self.query(base=""))

    def test_same_version_year_coverage_is_independent_of_representative_row(self):
        cases = [
            ([revision(revision_start="1994Q1", revision_end="1994Q2"),
              revision(revision_start="1994Q3", revision_end="1994Q4")], False),
            ([revision(revision_start="1994", revision_end="1994"),
              revision(revision_start="1994Q3", revision_end="1994Q4")], False),
            ([revision(revision_start="1994Q1", revision_end="1994Q1"),
              revision(revision_start="1994Q3", revision_end="1994Q4")], True),
        ]
        for rows, partial in cases:
            for order in (rows, rows[::-1]):
                with self.subTest(rows=order, partial=partial):
                    self.write(*order)
                    self.selected(self.query("1994"), partial=partial)

    def test_equal_rank_different_versions_are_ambiguous_in_either_order(self):
        for seq in (None, 2):
            rows = [revision(), revision(vintage_id="DEMO_OTHER")]
            if seq is not None:
                for row in rows:
                    row["release_seq"] = seq
            for order in (rows, rows[::-1]):
                self.write(*order)
                self.stopped(self.query(), "ambiguous_release")
        self.write(revision(), revision(vintage_id="DEMO_SEQ", release_seq=2))
        self.selected(self.query(), "DEMO_SEQ")

    def test_same_rank_unknown_different_version_blocks_but_same_version_marks(self):
        unknown = revision(change_types=["価格だけ"])
        del unknown["revision_end"]
        self.write(revision(), unknown)
        self.selected(self.query())
        unknown["vintage_id"] = "DEMO_OTHER"
        self.write(revision(), unknown)
        self.stopped(self.query(), "unknown_revision_end")

    def test_input_errors_do_not_return_partial_records(self):
        for period in ("1994Q5", "0000", "1994\n", "1994Q1Q2", None, 1994):
            with self.subTest(period=period):
                self.assertEqual(self.query(period)["exit_code"], 2)
        for options in ({"statistic": " "}, {"series": ""}, {"base": 3}, {"d": "2026-02-30"}):
            with self.subTest(options=options):
                self.assertEqual(self.query(**options)["exit_code"], 2)
        self.path.write_text(json.dumps(revision()) + "\n{broken\n")
        value = self.query()
        self.assertEqual(value["exit_code"], 2)
        self.assertNotIn("records", value)
        self.assertIn("line:2", value["findings"][0]["where"])

    def test_v3_validate_and_asof_keep_existing_result_shapes(self):
        from datumseal.cli import main
        from datumseal.ledger import asof
        value = asof(self.path, "DEMO_STATISTIC", "DEMO_SERIES", "2026-09-01")
        validate_contract(value, "asof_result")
        self.assertEqual(value["exit_code"], 0)
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["ledger", "validate", str(self.path), "--json"])
        self.assertEqual(code, 0, out.getvalue())
        validate_contract(json.loads(out.getvalue()), "ledger_result")

    def test_result_schema_rejects_broken_selection_and_unknown_locations(self):
        value = self.query()
        for update in ({"found": False}, {"selected": None}, {"exit_code": 1},
                       {"partial": None}, {"query": {}}, {"conditions": {}},
                       {"unknown_records": [{"line": 0}]}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate_contract(dict(value, **update), "last_revision_result")

    def test_demo_result_matches_real_query(self):
        demo = json.loads((ROOT / "datumseal/examples/DEMO_last_revision_result.json").read_text())
        self.write(*demo["records"])
        value = self.query(demo["query"]["period"], demo["query"]["date"], base=demo["query"]["base"])
        # Preserve the historical artifact; the current result has English v5 rows.
        demo["schema_version"] = 4
        demo["sources"] = [dict(kind="ledger", name=self.path.name,
                               sha256=hashlib.sha256(self.path.read_bytes()).hexdigest(),
                               pack_version=None, records=len(demo["records"]))]
        demo["record_sources"] = [0] * len(demo["records"])
        demo["selected_source"] = 0
        demo["conditions"]["exclude_release_kinds"] = ["withdrawal"]
        for row in [*demo["records"], demo["selected"]]:
            row.update(schema_version=5, release_kind="annual", change_types=["data_update"])
        demo["tool_version"] = project_tool_version()
        self.assertEqual({k: v for k, v in value.items() if k != "generated_at"},
                         {k: v for k, v in demo.items() if k != "generated_at"})

    def invoke(self, *extra, human=False):
        from datumseal.cli import main
        out, err = io.StringIO(), io.StringIO()
        argv = ["ledger", "last-revision", str(self.path), "--statistic", "DEMO_STATISTIC",
                "--series", "DEMO_SERIES", "--period", "1995", "--date", "2026-09-01", *extra]
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv + ([] if human else ["--json"]))
        if human:
            return code, out.getvalue(), err.getvalue()
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        value = json.loads(out.getvalue())
        validate_contract(value, value["type"])
        self.assertEqual(code, value["exit_code"])
        return code, value, err.getvalue()

    def test_cli_zero_one_two_and_human_line_reason(self):
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--period", "1980")[0], 1)
        self.assertEqual(self.invoke("--period", "bad")[0], 2)
        self.assertEqual(self.invoke("--base", "DEMO_MISSING")[0], 1)
        self.assertEqual(self.invoke("--DEMO-bad")[0], 2)
        unknown = revision()
        del unknown["revision_end"]
        self.write(unknown)
        code, out, _ = self.invoke(human=True)
        self.assertEqual(code, 1)
        self.assertIn("決められない", out)
        self.assertIn("line:1", out)
        self.assertIn("revision_end", out)

    def test_cli_internal_failure_is_sanitized_exit_three(self):
        with patch("datumseal.ledger.sources.validate_ledger", side_effect=RuntimeError("DEMO_PRIVATE"), create=True):
            code, value, err = self.invoke()
        self.assertEqual(code, 3)
        self.assertEqual(value["findings"][0]["code"], "internal_error")
        self.assertNotIn("DEMO_PRIVATE", json.dumps(value) + err)

    def test_module_process_returns_zero_one_two_three(self):
        argv = ["ledger", "last-revision", str(self.path), "--statistic", "DEMO_STATISTIC",
                "--series", "DEMO_SERIES", "--period", "1995", "--date", "2026-09-01", "--json"]
        for period, expected in (("1995", 0), ("1980", 1), ("bad", 2)):
            run = subprocess.run([sys.executable, "-B", "-m", "datumseal", *argv, "--period", period],
                                 cwd=ROOT, capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, expected, run.stderr)
            validate_contract(json.loads(run.stdout), json.loads(run.stdout)["type"])
        script = '''import json, sys
from unittest.mock import patch
from datumseal.cli import main
with patch("datumseal.ledger.sources.validate_ledger", side_effect=RuntimeError("DEMO_PRIVATE")):
    raise SystemExit(main(json.loads(sys.argv[1])))
'''
        run = subprocess.run([sys.executable, "-B", "-c", script, json.dumps(argv)],
                             cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 3, run.stderr)
        validate_contract(json.loads(run.stdout), "command_error")
        self.assertNotIn("DEMO_PRIVATE", run.stdout + run.stderr)
