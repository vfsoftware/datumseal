"""Regression cases for seen publication, ledger selection and freeze output."""
import json
import os
import unittest
from unittest.mock import patch

from datumseal import freeze
from datumseal.ledger import asof
from tests.test_u46_sources import demo_row
from tests.helpers import fixture_directory
from tests.test_v022_review import run


class StaticLedgerTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()

    def test_parent_close_after_seen_publication(self):
        target = self.root / "DEMO_seen"
        close = os.close
        parent = self.root.stat()

        def fail_parent(fd):
            same = os.path.samestat(os.fstat(fd), parent)
            close(fd)
            if same:
                raise OSError("parent close")

        for count, period in enumerate(("2023", "2024"), 1):
            with self.subTest(period=period), patch("os.close", fail_parent):
                code, _, err = run("seen", "add", target, "--series", "DEMO_A", "--period", period)
                self.assertEqual(code, 0, err)
                self.assertEqual(len(target.read_bytes().splitlines()), count)
                self.assertIn("記録済みです。同じ操作を再実行しないでください。", err)

    def test_row_codes_cannot_override_no_match(self):
        ledger = self.root / "DEMO_ledger.jsonl"
        for code in ("ambiguous_release", "selected_is_one_of_many"):
            with self.subTest(code=code):
                note = dict(level="continue", code=code, reason="DEMO_reason", where="DEMO_row")
                row = dict(demo_row(), findings=[note])
                ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
                value = freeze(self.root, asof="2026-06-01", ledger=ledger.name)
                self.assertEqual(value["vintages"]["entries"][0]["code"], "no_match")
                self.assertIn("DEMO_reason", [f["reason"] for f in value["findings"]])

    def test_prefer_selects_content_but_first_equal_input_owns_it(self):
        paths = [self.root / f"DEMO_{name}.jsonl" for name in "ABC"]
        row = demo_row()
        for path, item in zip(paths, (row, row, dict(row, note="DEMO_other"))):
            path.write_text(json.dumps(item) + "\n", encoding="utf-8")
        value = asof(paths, row["statistic"], row["series"], "2026-08-01", prefer=paths[1])
        self.assertEqual(value["record_sources"], [0])
        self.assertEqual(value["selected_source"], 0)
        self.assertEqual([s["records"] for s in value["sources"]], [1, 0, 0])
        self.assertEqual(value["selected"].get("note"), row.get("note"))

    def test_failed_sync_never_publishes_record(self):
        from datumseal import write_manifest
        from datumseal.markdown import write_markdown

        (self.root / "DEMO_plan").write_text("DEMO", encoding="utf-8")
        manifest = freeze(self.root)
        for writer in (write_manifest, write_markdown):
            target = self.root / writer.__name__
            with self.subTest(writer=writer.__name__), patch("os.fsync", side_effect=OSError("DEMO")):
                with self.assertRaisesRegex(OSError, "DEMO"):
                    writer(manifest, target)
                self.assertFalse(target.exists())
                self.assertEqual(list(self.root.glob(".datumseal-*")), [])

    def test_missing_markdown_parent_stops_before_json(self):
        study = self.root / "DEMO_study"
        study.mkdir()
        (study / "DEMO_plan").write_text("DEMO", encoding="utf-8")
        target = self.root / "DEMO_record.json"
        code, _, err = run("freeze", study, "--output", target,
                           "--markdown-output", self.root / "missing" / "DEMO.md")
        self.assertEqual(code, 2, err)
        self.assertFalse(target.exists())

    def test_record_created_after_preflight_is_preserved(self):
        from datumseal import write_manifest

        (self.root / "DEMO_plan").write_text("DEMO", encoding="utf-8")
        manifest = freeze(self.root)
        target = self.root / "DEMO_record.json"
        self.assertFalse(target.exists())

        target.write_bytes(b"DEMO concurrent record")
        with self.assertRaises(FileExistsError):
            write_manifest(manifest, target)
        self.assertEqual(target.read_bytes(), b"DEMO concurrent record")

    def test_record_without_links(self):
        from datumseal.manifest import _write_record

        target = self.root / "DEMO_record.json"
        with patch("os.link", side_effect=OSError("unsupported")):
            _write_record(target, "{}")
        self.assertEqual(target.read_bytes(), b"{}")

    def test_partial_record_failure(self):
        from datumseal.manifest import _write_record

        target = self.root / "DEMO_record.json"
        fdopen = os.fdopen

        def broken_stream(fd, *args, **kwargs):
            stream = fdopen(fd, *args, **kwargs)
            def fail(text):
                os.write(fd, b"{")
                raise OSError("partial")
            stream.write = fail
            return stream

        with patch("os.fdopen", broken_stream), self.assertRaisesRegex(OSError, "partial"):
            _write_record(target, "{}")
        self.assertFalse(target.exists())

    def test_replacement_survives_failed_sync(self):
        from datumseal.manifest import _write_record

        target = self.root / "DEMO_record.json"
        def replace(fd):
            target.rename(self.root / "DEMO_moved")
            target.write_bytes(b"DEMO replacement")
            raise OSError("failed sync")

        with patch("os.fsync", replace), self.assertRaisesRegex(OSError, "failed sync"):
            _write_record(target, "{}")
        self.assertEqual(target.read_bytes(), b"DEMO replacement")

    def test_markdown_failure_reports_saved_json(self):
        study = self.root / "DEMO_study"
        study.mkdir()
        (study / "DEMO_plan").write_text("DEMO", encoding="utf-8")
        target = self.root / "DEMO_record.json"
        with patch("datumseal.cli._write_record", side_effect=OSError("full")):
            code, _, err = run("freeze", study, "--output", target,
                               "--markdown-output", self.root / "DEMO.md")
        self.assertEqual(code, 2, err)
        self.assertTrue(target.is_file())
        self.assertIn("JSON の凍結記録は保存済みです", err)

    def test_selected_row_preserves_reason(self):
        ledger = self.root / "DEMO_ledger.jsonl"
        note = dict(level="continue", code="selected_is_one_of_many",
                    reason="DEMO_reason", where="DEMO_row")
        ledger.write_text(json.dumps(dict(demo_row(), findings=[note])) + "\n", encoding="utf-8")
        value = freeze(self.root, asof="2026-08-01", ledger=ledger.name)
        self.assertIn("DEMO_reason", [f["reason"] for f in value["findings"]])

    def test_refresh_identity_on_failure(self):
        from datumseal.manifest import _write_record
        target = self.root / "record.json"
        real = os.fstat

        def identity(fd):
            info = real(fd)
            return info if info.st_size else self.root.stat()

        with patch("os.fstat", identity), patch("os.fsync", side_effect=OSError), \
                self.assertRaises(OSError):
            _write_record(target, "{}")
        self.assertFalse(target.exists())

    def test_setup_failure_cleanup(self):
        from datumseal.manifest import _write_record
        real = os.fstat
        for method in ("fstat", "fdopen"):
            target = self.root / method
            with self.subTest(method=method):
                with patch("os." + method, side_effect=OSError) as fail, \
                        patch("os.close", wraps=os.close) as close, self.assertRaises(OSError):
                    if method == "fstat":
                        def once(fd):
                            if fail.call_count == 1:
                                raise OSError
                            return real(fd)
                        fail.side_effect = once
                    _write_record(target, "{}")
                close.assert_called_once()
                self.assertFalse(target.exists())

    def test_refresh_identity_before_close(self):
        from datumseal.manifest import _write_record
        target = self.root / "record.json"
        real, close = os.fstat, os.close

        def fail(fd):
            close(fd)
            raise OSError

        with patch("os.fstat", lambda fd: real(fd) if real(fd).st_size else self.root.stat()), \
                patch("os.close", fail), self.assertRaises(OSError):
            _write_record(target, "{}")
        self.assertFalse(target.exists())
