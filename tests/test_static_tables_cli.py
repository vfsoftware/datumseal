import csv
import io
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from datumseal import cli
from datumseal.tables import readers


class BooleanTests(unittest.TestCase):
    def test_boolean_without_value(self):
        cell = ET.fromstring(f'<c xmlns="{readers.MAIN}" t="b"/>')
        self.assertEqual(readers._cell_value(cell, []), ("", None))

    def test_boolean_text_and_invalid_values(self):
        for raw, expected in (("1", "TRUE"), ("0", "FALSE"), ("true", "TRUE"), ("false", "FALSE"),
                              ("2", None), ("", "")):
            with self.subTest(raw=raw):
                cell = ET.fromstring(f'<c xmlns="{readers.MAIN}" t="b"><v>{raw}</v></c>')
                if expected is None:
                    with self.assertRaises(readers.InputError):
                        readers._cell_value(cell, [])
                else:
                    self.assertEqual(readers._cell_value(cell, []), (expected, None))


class ReadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "input.csv"
        self.path.write_text("year,value\n2020,1\n", encoding="utf-8")

    def test_deflate_error(self):
        path = self.path.with_suffix(".xlsx")
        path.write_bytes(b"PK\x03\x04")
        with patch.object(readers, "_xlsx_rows", side_effect=zlib.error("private")), \
                patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr"):
            self.assertEqual(cli.main(["read", str(path)]), 2)
            self.assertIn("input_error", out.getvalue())
            self.assertNotIn("private", out.getvalue())

    def test_stdout_failure(self):
        for method in ("write", "flush"):
            with self.subTest(method=method), patch("sys.stdout") as out, \
                    patch("sys.stderr", new_callable=io.StringIO) as err:
                getattr(out, method).side_effect = BrokenPipeError()
                self.assertEqual(cli.main(["read", str(self.path)]), 2)
                self.assertIn("結果の表示・保存", err.getvalue())
                self.assertNotIn("既見", err.getvalue())

    def test_field_limit(self):
        limit = csv.field_size_limit()
        self.path.write_text("year,value\n2020," + "a" * (limit + 1), encoding="utf-8")
        with self.assertRaisesRegex(readers.InputError, f"フィールド.*{limit}文字"):
            readers.read_table(self.path)

    def test_help(self):
        self.assertIn("xls（xlrd", cli.build_parser().format_help())

    def test_closed_pipe_exit_status(self):
        for size in (1, 32768):
            self.path.write_text("year,value\n2020," + "1" + " " * size + "\n", encoding="utf-8")
            for record in (False, True):
                with self.subTest(size=size, record=record):
                    log = self.path.with_name(f"seen-{size}.jsonl")
                    args = [sys.executable, "-m", "datumseal", "read", str(self.path), "--json"]
                    if record:
                        args.extend(["--record-seen", str(log)])
                    reader, writer = os.pipe()
                    os.close(reader)
                    with os.fdopen(writer, "wb") as pipe:
                        run = subprocess.run(args, stdout=pipe, stderr=subprocess.PIPE,
                                             text=True, timeout=10)
                    self.assertEqual(run.returncode, 2, run.stderr)
                    self.assertIn("結果の表示・保存", run.stderr)
                    self.assertEqual("記録済み" in run.stderr, record)
                    self.assertNotIn("Exception ignored", run.stderr)
                    self.assertNotIn("Traceback", run.stderr)
                    if record:
                        self.assertEqual(len(log.read_bytes().splitlines()), 1)

    def assert_limit(self, path, limit, *options):
        for cap, expected in ((limit, 0), (limit - 1, 2)):
            with self.subTest(cap=cap), patch.object(readers, "MAX_SHARED_CHARS", cap), \
                    patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr"):
                code = cli.main(["read", str(path), *options])
                self.assertEqual(code, expected, out.getvalue())
                if expected:
                    import json
                    self.assertIn(f"{cap}文字", json.loads(out.getvalue())["error"])

    def test_merged_shared_header_limit(self):
        from tests.helpers import make_xlsx, sheet_xml
        rows = [["年", "人口", ""], ["年度", "男", "女"], ["2023", "2", "3"]]
        xml = sheet_xml(rows, extra='<mergeCells><mergeCell ref="B1:C1"/></mergeCells>')
        xml = xml.replace('t="inlineStr"><is><t xml:space="preserve">人口</t></is>',
                          't="s"><v>0</v>')
        shared = f'<sst xmlns="{readers.MAIN}"><si><t>人口</t></si></sst>'
        path = make_xlsx(self.path.with_suffix(".xlsx"), xml=xml, shared_strings=shared)
        self.assert_limit(path, 4, "--header-rows", "2")

    def test_repeated_xls_text_limit(self):
        from tests.test_a3_xls import make_xls
        rows = [["年", "値"], ["2023", "12"], ["2024", "12"]]
        path = make_xls(self.path.with_suffix(".xls"), rows)
        self.assert_limit(path, 14)

    def test_missing_stdout(self):
        root = self.path.parent
        record = root / "record.json"

        def check(code, *args, both=False):
            redirect = ">&- 2>&-" if both else ">&-"
            result = subprocess.run(
                ["/bin/sh", "-c", 'exec "$@" ' + redirect, "sh",
                 sys.executable, "-m", "datumseal", *args],
                capture_output=True, text=True, timeout=10)
            with self.subTest(args=args):
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

        check(0, "freeze", root, "--output", record)
        check(0, "verify", record, root)
        self.path.write_text("year,value\n2020,2\n")
        check(1, "verify", record, root)
        check(2, "verify", root / "missing", root, both=True)
        check(0, "read", self.path, "--format", "json")
        check(0, "read", self.path, "--out", root / "out.json")
        check(0, "read", self.path, "--record-seen", root / "seen.jsonl")
        for name in ("out.json", "seen.jsonl"):
            self.assertTrue((root / name).stat().st_size)

    def test_missing_streams_internal_error(self):
        with patch("sys.stdout", None), patch("sys.stderr", None), \
                patch.object(cli, "validate_contract", side_effect=RuntimeError):
            self.assertEqual(cli.main(["read", str(self.path)]), 3)
            self.assertEqual(cli._report_output_failure(True), 2)

    def test_formatted_pipe(self):
        target = self.path.with_name("result.json")
        for option in (["--format", "json"], ["--out", target]):
            with self.subTest(option=option):
                reader, writer = os.pipe()
                os.close(reader)
                with os.fdopen(writer, "wb") as pipe:
                    result = subprocess.run(
                        [sys.executable, "-m", "datumseal", "read", self.path, *option],
                        stdout=pipe, stderr=subprocess.PIPE, text=True, timeout=10)
                self.assertEqual(result.returncode, 2, result.stderr)
                if target in option:
                    self.assertTrue(target.stat().st_size)
                    self.assertIn("結果は保存済み", result.stderr)

    def test_display_preserves_reason(self):
        with patch("sys.stdout") as out, patch("sys.stderr", new_callable=io.StringIO) as err:
            out.write.side_effect = BrokenPipeError()
            with patch.object(cli, "validate_contract", side_effect=RuntimeError):
                self.assertEqual(cli.main(["read", str(self.path)]), 3)
                self.assertIn("内部の失敗", err.getvalue())
            self.assertEqual(cli.main(["freeze", str(self.path.parent), "--output",
                                       str(self.path.with_name("record.json"))]), 2)
            self.assertIn("凍結記録は保存済み", err.getvalue())

    def test_save_failure_messages(self):
        script = """
from unittest.mock import patch
from datumseal import cli
with patch("datumseal.output.atomic_write", side_effect=OSError("full")), patch(
        "datumseal.cli._write_record", side_effect=OSError("full")):
    raise SystemExit(cli.main())
"""
        root = self.path.parent
        for markdown in (False, True):
            with self.subTest(markdown=markdown):
                record = root / f"record-{markdown}.json"
                args = [sys.executable, "-c", script, "freeze", root, "--output", record,
                        "--out", root / "result.json"]
                if markdown:
                    args.extend(["--markdown-output", root / "report.md"])
                result = subprocess.run(args, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertTrue(record.is_file())
                self.assertIn("結果を保存・出力できません", result.stderr)
                self.assertEqual(result.stderr.count("JSON の凍結記録は保存済みです"), 1)
                if markdown:
                    self.assertIn("入力または出力を読み書きできません", result.stderr)

    def test_internal_save_failure(self):
        from datumseal.output import _OutputCollision
        for index, failure in enumerate((OSError(), OSError(), _OutputCollision())):
            failure.published = index == 1
            with self.subTest(index=index), patch("sys.stderr", new_callable=io.StringIO) as err, \
                    patch.object(cli, "validate_contract", side_effect=RuntimeError), \
                    patch("datumseal.output.atomic_write", side_effect=failure):
                self.assertEqual(cli.main(["freeze", str(self.path.parent), "--output",
                                           str(self.path.with_name(f"{index}.json")), "--out",
                                           str(self.path.with_name("result.json"))]), 3)
                self.assertEqual(err.getvalue().count("内部の失敗"), 1)
                self.assertIn("JSON の凍結記録は保存済み", err.getvalue())

    def test_reason_once(self):
        with patch("sys.stdout") as out, patch("sys.stderr", new_callable=io.StringIO) as err, \
                patch.object(cli, "validate_contract", side_effect=RuntimeError):
            out.write.side_effect = BrokenPipeError()
            self.assertEqual(cli.main(["read", str(self.path), "--out",
                                       str(self.path.with_name("result.json"))]), 3)
            self.assertEqual(err.getvalue().count("内部の失敗"), 1)

    def test_json_only_saved(self):
        with patch("sys.stdout") as out, patch("sys.stderr", new_callable=io.StringIO) as err, \
                patch.object(cli, "_write_record", side_effect=OSError):
            out.write.side_effect = BrokenPipeError()
            self.assertEqual(cli.main(["freeze", str(self.path.parent), "--output",
                                       str(self.path.with_name("record.json")), "--markdown-output",
                                       str(self.path.with_name("record.md")), "--json"]), 2)
            self.assertEqual(err.getvalue().count("凍結記録は保存済み"), 1)
            self.assertIn("Markdown の保存に失敗", err.getvalue())

    def test_missing_stderr(self):
        import json
        self.path.write_text("x,y\n1,2,3\n")
        result = subprocess.run(["/bin/sh", "-c", 'exec "$@" 2>&-', "sh", sys.executable,
                                 "-m", "datumseal", "read", self.path, "--json"],
                                capture_output=True, text=True, timeout=10)
        self.assertTrue(json.loads(result.stdout)["blocked"])
        with patch("sys.stderr", None), patch("sys.stdout", new_callable=io.StringIO):
            cli.main(["read", str(self.path), "--json"])
            self.assertIsNone(sys.stderr)
