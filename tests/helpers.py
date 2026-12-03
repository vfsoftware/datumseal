"""Generate only tiny, invented fixtures inside the authorized workspace."""
from pathlib import Path
import atexit
import os
import re
import shutil
import tempfile
import tomllib
from zipfile import ZipFile
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
import csv
from io import StringIO
from datumseal.tables import AuditError, audit_rows as _audit_rows, read_table as _read_table

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROW_COUNTS = {}
_FIXTURE_DIRECTORIES = set()


def _cleanup_fixture_directories():
    # A fork inherits this registry. Only the creating process owns each path;
    # never glob the shared parent or remove another process's live fixtures.
    for owner, path in tuple(_FIXTURE_DIRECTORIES):
        if owner != os.getpid():
            continue
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            pass  # A caller may already have cleaned up its own fixture.
        _FIXTURE_DIRECTORIES.discard((owner, path))


atexit.register(_cleanup_fixture_directories)


def project_tool_version():
    """Read the release expectation independently of the package under test."""
    with (ROOT / "pyproject.toml").open("rb") as stream:
        return tomllib.load(stream)["project"]["version"]


def assert_conserved(report, expected_count):
    """Apply the new contract to every old and new successful/blocked fixture."""
    report.validate_conservation()
    assert report.rows_read == expected_count
    assert sum(report.row_counts.values()) == expected_count
    rows = (*report.accepted, *report.excluded)
    assert len(rows) == expected_count
    assert len({r.number for r in rows}) == expected_count
    assert all(r.reason and r.message for r in report.excluded)
    counts = report.row_counts
    assert expected_count == counts["value"] + counts["header"] + counts["note"] + (counts["blank"] + counts["rejected"])


def audit_rows(rows, **options):
    rows = list(rows)
    try:
        report = _audit_rows(rows, **options)
    except AuditError as error:
        assert_conserved(error.report, len(rows))
        raise
    assert_conserved(report, len(rows))
    return report


def read_table(path, **options):
    def check(report):
        path_obj = Path(path)
        if path_obj.suffix.lower() == ".csv":
            # Independently count records, including blank/multiline records.
            text = path_obj.read_bytes().decode(report.encoding)
            count = sum(1 for _ in csv.reader(StringIO(text, newline=""), delimiter=options.get("delimiter", ",")))
        else:
            # Count recorded by the fixture writer, independently of product readers.
            count = FIXTURE_ROW_COUNTS[(path_obj, options.get("sheet") or "合成表")]
        assert_conserved(report, count)
    try:
        report = _read_table(path, **options)
    except AuditError as error:
        check(error.report)
        raise
    check(report)
    return report


def fixture_directory():
    parent = ROOT / ".test-artifacts"
    parent.mkdir(exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="a3-", dir=parent))
    _FIXTURE_DIRECTORIES.add((os.getpid(), path))
    return path


def sheet_xml(rows, *, extra=""):
    body = []
    for number, cells in enumerate(rows, 1):
        entries = []
        for col, value in enumerate(cells):
            address = f"{chr(65 + col)}{number}"
            entries.append(f'<c r="{address}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>')
        body.append(f'<row r="{number}">{"".join(entries)}</row>')
    return '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join(body) + '</sheetData>' + extra + '</worksheet>'


def make_xlsx(path, rows=None, *, xml=None, second_sheet=False, shared_strings=None):
    worksheet = xml if xml is not None else sheet_xml(rows)
    try:
        root = ET.fromstring(worksheet)
    except ET.ParseError:
        pass  # Broken XML fixtures must never produce a successful product report.
    else:
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        positions = [int(row.get("r")) for row in root.findall("m:sheetData/m:row", ns)]
        for merge in root.findall("m:mergeCells/m:mergeCell", ns):
            positions.extend(int(n) for n in re.findall(r"[0-9]+", merge.get("ref", "")))
        FIXTURE_ROW_COUNTS[(path, "合成表")] = max(positions, default=0)
    if second_sheet:
        FIXTURE_ROW_COUNTS[(path, "別表")] = 2
    sheets = '<sheet name="合成表" sheetId="1" r:id="rId1"/>'
    rels = '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
    content_types = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    if second_sheet:
        sheets += '<sheet name="別表" sheetId="2" r:id="rId2"/>'
        rels += '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        content_types += '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    if shared_strings is not None:
        rels += '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        content_types += '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
    with ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", content_types + '</Types>')
        archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + sheets + '</sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rels + '</Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
        if second_sheet:
            archive.writestr("xl/worksheets/sheet2.xml", sheet_xml([["年", "値"], ["H30", "9"]]))
        if shared_strings is not None:
            archive.writestr("xl/sharedStrings.xml", shared_strings)
    return path
