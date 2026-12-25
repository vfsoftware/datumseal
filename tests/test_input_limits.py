import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from datumseal import manifest, registry
from datumseal.ledger import sources
from datumseal.markdown import write_markdown
from datumseal.tables import readers


def assert_closed(case, fd):
    try:
        os.fstat(fd)
    except OSError:
        return
    os.close(fd)
    case.fail("descriptor leaked")


class InputLimits(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "input"
        self.path.write_bytes(b"abc")
        self.record = manifest.freeze(self.root)

    def test_output_fdopen_failure(self):
        from datumseal.output import atomic_write
        with patch.object(os, "fdopen", side_effect=OSError("DEMO")) as opened:
            with self.assertRaisesRegex(OSError, "DEMO"):
                atomic_write(self.root / "out", "text", False)
        fd = opened.call_args.args[0]
        assert_closed(self, fd)
        self.assertEqual(list(self.root.glob(".datumseal-*")), [])

    def test_private_records(self):
        previous = os.umask(0o022)
        self.addCleanup(os.umask, previous)
        for writer in (manifest.write_manifest, write_markdown):
            with self.subTest(writer=writer.__name__):
                path = self.root / writer.__name__
                writer(self.record, path)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                path.chmod(0o640)
                with self.assertRaises(FileExistsError):
                    writer(self.record, path)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)

    def test_record_size(self):
        from datumseal import compare
        from datumseal.markdown import manifest_markdown
        import json

        for writer, text in (
            (manifest.write_manifest, json.dumps(self.record, ensure_ascii=False, indent=2) + "\n"),
            (write_markdown, manifest_markdown(self.record)),
        ):
            path = self.root / writer.__name__
            size = len(text.encode("utf-8"))
            with self.subTest(writer=writer.__name__):
                with patch.object(manifest, "MAX_JSON_BYTES", size):
                    writer(self.record, path)
                    self.assertEqual(path.read_bytes(), text.encode("utf-8"))
                    if writer is manifest.write_manifest:
                        loaded = manifest.load_manifest(path)
                path.unlink()
                if writer is manifest.write_manifest:
                    self.assertTrue(compare(loaded, self.root)["content_matches"])
                with patch.object(manifest, "MAX_JSON_BYTES", size - 1):
                    with self.assertRaisesRegex(manifest.ManifestError, "上限"):
                        writer(self.record, path)
                    self.assertFalse(path.exists())

    def test_markdown_limit_before_either_record(self):
        from tests.test_u46_registry import invoke
        import json

        self.path.rename(self.root / ("_" * 180))
        record = manifest.freeze(self.root)
        limit = len((json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode())
        output = self.root / "record.json"
        markdown = self.root / "record.md"
        with patch("datumseal.cli.freeze", return_value=record), \
                patch.object(manifest, "MAX_JSON_BYTES", limit):
            code, value = invoke("freeze", self.root, "--output", output,
                                 "--markdown-output", markdown, "--json")
        self.assertEqual(code, 2)
        self.assertIn("上限", value["error"])
        self.assertFalse(output.exists())
        self.assertFalse(markdown.exists())

    def test_json(self):
        manifest.write_manifest(self.record, self.root / "record")
        path = self.root / "record"
        with patch.object(manifest, "MAX_JSON_BYTES", 2, create=True):
            for load in (manifest.load_manifest, lambda p: registry.read_document(p, "manifest")):
                with self.subTest(load=load), self.assertRaisesRegex(ValueError, "上限"):
                    load(path)

    def test_ledger(self):
        with patch.object(sources, "MAX_LEDGER_BYTES", 2, create=True):
            result = sources.read_sources(self.path, "ledger validate")
        self.assertEqual(result["findings"][0]["code"], "file_error")
        self.assertIn("上限", result["findings"][0]["reason"])

    def test_csv_logical_row(self):
        with patch.object(readers, "MAX_CSV_ROW_CHARS", 5, create=True):
            for data in ('"a\nbb"\n', 'a,b,c,d\n'):
                self.path.write_text(data)
                with self.subTest(data=data), self.assertRaisesRegex(readers.InputError, "上限"):
                    readers._csv_rows(self.path, "utf-8", ",")
            self.path.write_text('a,b,c\na,b,c\n')
            self.assertEqual(len(readers._csv_rows(self.path, "utf-8", ",")[0]), 2)

    def test_zip_directory(self):
        info = ZipInfo("表")
        info.extra = b"\x99\x99\x00\x00"
        info.comment = b"note"
        with ZipFile(self.path, "w") as archive:
            archive.writestr(info, b"")
            archive.writestr("a", b"")
        # Two fixed headers, UTF-8 names, extra field and comment.
        size = 2 * 46 + 3 + 1 + 4 + 4
        with patch.object(readers, "MAX_DIRECTORY_BYTES", size - 1), \
                patch.object(readers, "ZipFile", wraps=ZipFile) as opened:
            with self.assertRaisesRegex(readers.InputError, "上限"):
                readers._xlsx_rows(self.path, None, 1, 1)
            opened.assert_not_called()
        with patch.object(readers, "MAX_DIRECTORY_BYTES", size), \
                patch.object(readers, "_sheet_part", side_effect=KeyError("sheet")), \
                self.assertRaisesRegex(KeyError, "sheet"):
            readers._xlsx_rows(self.path, None, 1, 1)

    def test_underreported_directory_count(self):
        import struct

        with ZipFile(self.path, "w") as archive:
            archive.writestr("a", b"")
            archive.writestr("b", b"")
        data = bytearray(self.path.read_bytes())
        struct.pack_into("<HH", data, len(data) - 22 + 8, 1, 1)
        self.path.write_bytes(data)
        with patch.object(readers, "ZipFile", wraps=ZipFile) as opened:
            with self.assertRaisesRegex(readers.InputError, "部品数が一致しません"):
                readers._xlsx_rows(self.path, None, 1, 1)
            opened.assert_not_called()

    def test_directory_boundaries(self):
        for count, length in ((512, 0), (1, 65535)):
            with self.subTest(count=count, length=length):
                with ZipFile(self.path, "w") as archive:
                    for index in range(count):
                        archive.writestr(str(index), b"")
                    archive.comment = b"a" * length
                with patch.object(readers, "_sheet_part", side_effect=KeyError("sheet")), \
                        self.assertRaisesRegex(KeyError, "sheet"):
                    readers._xlsx_rows(self.path, None, 1, 1)

    def test_directory_fields_before_zipfile(self):
        import struct

        with ZipFile(self.path, "w") as archive:
            archive.writestr("a", b"")
        data = self.path.read_bytes()
        for offset, fmt, number, reason in (
            (10, "<H", 513, "上限"), (10, "<H", 65535, "ZIP64"),
            (12, "<I", 0xffffffff, "ZIP64"), (16, "<I", len(data), "位置"),
        ):
            changed = bytearray(data)
            struct.pack_into(fmt, changed, len(data) - 22 + offset, number)
            self.path.write_bytes(changed)
            with self.subTest(offset=offset, number=number), \
                    patch.object(readers, "ZipFile", wraps=ZipFile) as opened:
                with self.assertRaisesRegex(readers.InputError, reason):
                    readers._xlsx_rows(self.path, None, 1, 1)
                opened.assert_not_called()

    def test_xml(self):
        with ZipFile(self.path, "w") as archive:
            archive.writestr("a", b"<a/>")
        with ZipFile(self.path) as archive, patch.object(readers, "MAX_XML_BYTES", 3, create=True), \
                self.assertRaisesRegex(readers.InputError, "上限"):
            readers._xml(archive, "a")


class PackLimits(unittest.TestCase):
    def setUp(self):
        from tests.test_a2_pack import PackTests
        fixture = PackTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.root = fixture.root

    def assert_total_limit(self, result):
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["records"], [])
        issue = result["findings"][0]
        self.assertEqual(issue["code"], "file_error")
        self.assertEqual(issue["where"], "source:1;line:1")
        self.assertIn("合計", issue["reason"])
        self.assertIn("128 MiB", issue["reason"])

    def test_total_exact(self):
        ledger = self.root / "records.jsonl"
        size = ledger.stat().st_size * 2 + (self.root / "pack.json").stat().st_size
        with patch.object(sources, "MAX_TOTAL_LEDGER_BYTES", size, create=True):
            self.assertTrue(sources.validate_sources([self.root, ledger])["ok"])

    def test_total_before_parse(self):
        ledger = self.root / "records.jsonl"
        size = ledger.stat().st_size * 2
        with patch.object(sources, "MAX_TOTAL_LEDGER_BYTES", size - 1, create=True), \
                patch.object(sources, "validate_ledger", wraps=sources.validate_ledger) as parse:
            result = sources.validate_sources([ledger, ledger])
        self.assertEqual(parse.call_count, 1)
        self.assert_total_limit(result)

    def test_total_with_pack(self):
        ledger = self.root / "records.jsonl"
        size = ledger.stat().st_size * 2 + (self.root / "pack.json").stat().st_size
        with patch.object(sources, "MAX_TOTAL_LEDGER_BYTES", size - 1, create=True):
            for inputs in ([ledger, self.root], [self.root, ledger]):
                with self.subTest(inputs=inputs):
                    self.assert_total_limit(sources.validate_sources(inputs))

    def test_pack_without_dir_fd(self):
        from datumseal.ledger.pack import inspect_pack, PackStopped
        with patch.object(os, "supports_dir_fd", set()), self.assertRaises(PackStopped):
            inspect_pack(self.root)

    def test_pack_parent_close_failure(self):
        from datumseal.ledger.pack import inspect_pack, PackStopped
        real_open, real_close = os.open, os.close
        children = []

        def track(path, *args, **kwargs):
            fd = real_open(path, *args, **kwargs)
            if path == "manifest.json":
                children.append(fd)
            return fd

        def close(fd):
            real_close(fd)
            if fd not in children:
                raise OSError("DEMO")

        with patch.object(os, "open", track), patch.object(os, "close", close), \
                self.assertRaises(PackStopped):
            inspect_pack(self.root)
        self.assertEqual(len(children), 1)
        assert_closed(self, children[0])

    def test_capture_total(self):
        from datumseal.ledger.pack import inspect_pack, PackStopped
        limit = max((self.root / name).stat().st_size for name in ("pack.json", "records.jsonl"))
        with patch.object(manifest, "MAX_CAPTURE_BYTES", limit, create=True), \
                self.assertRaisesRegex(PackStopped, "上限"):
            inspect_pack(self.root)

    def test_pack_json(self):
        from datumseal.ledger.pack import inspect_pack, PackStopped
        with patch.object(manifest, "MAX_JSON_BYTES", 2, create=True), \
                self.assertRaisesRegex(PackStopped, "上限"):
            inspect_pack(self.root)

    def test_swap_after_stat(self):
        from datumseal.ledger.pack import inspect_pack, PackStopped
        path = self.root / "manifest.json"
        saved = self.root.parent / "saved"
        original = Path.lstat

        def swap(target):
            info = original(target)
            if target == path and not saved.exists():
                path.rename(saved)
                path.symlink_to(saved)
            return info

        with patch.object(Path, "lstat", swap), self.assertRaises(PackStopped) as stopped:
            inspect_pack(self.root)
        self.assertEqual(stopped.exception.finding["code"], "pack_manifest")
        self.assertTrue(saved.exists())
