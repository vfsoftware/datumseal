"""Read CSV, conservative OOXML, and BIFF8 via lazily imported xlrd.

Values are never inferred from display formatting or cached formula results.
Only explicit header merges may supply derived column names; raw cells remain.
"""
import csv
import codecs
from dataclasses import replace
from heapq import heappop, heappush
from io import StringIO
from pathlib import Path, PurePosixPath
import posixpath
import re
import math
import struct
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .core import AuditError, AuditReport, InputRow, audit_rows

MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 16_384
MAX_CELLS = 1_000_000
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": MAIN}
ADDRESS = re.compile(r"([A-Z]{1,3})([1-9][0-9]*)")


class InputError(ValueError):
    """The input cannot be fully read; neither mode may return partial data."""


def _decode_csv(data: bytes, encoding: str) -> tuple[str, str]:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF32_BE)):
        raise InputError("CSVの文字コードはUTF-8またはCP932が必要です。")
    if encoding != "auto":
        name = codecs.lookup(encoding).name
        if name not in {"utf-8", "utf-8-sig", "cp932"}:
            raise InputError("CSV文字コードはauto・utf-8・utf-8-sig・cp932のみ対応します。")
        if data.startswith(codecs.BOM_UTF8):
            if name == "cp932":
                raise InputError("CSV文字コードの指定とUTF-8 BOMが矛盾します。")
            name = "utf-8-sig"
        text = data.decode(name)
    elif data.startswith(codecs.BOM_UTF8):
        name, text = "utf-8-sig", data.decode("utf-8-sig")
    else:
        candidates = []
        for codec in ("utf-8", "cp932"):
            try:
                candidates.append((codec, data.decode(codec)))
            except UnicodeError:
                continue
        if not candidates:
            raise InputError("CSVの文字コードが分かりません。UTF-8・CP932を確認してください。")
        if len({text for _, text in candidates}) > 1:
            raise InputError("CSVの文字コードが曖昧です。--encoding で明示してください。")
        name, text = candidates[0]
    if any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in text):
        raise InputError("CSVに不正な制御文字があります。文字コードを確認してください。")
    return text, name


def _csv_rows(path: Path, encoding: str, delimiter: str) -> tuple[list[InputRow], str]:
    if len(delimiter) != 1 or delimiter in '\r\n"\x00':
        raise InputError("CSVの区切り文字は改行・引用符以外の1文字が必要です。")
    # Decode without replacement; malformed bytes must not turn into valid cells.
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InputError("入力のサイズ上限（64 MiB）を超えました。")
    text, detected = _decode_csv(data, encoding)
    reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    rows, previous_line, total_cells = [], 0, 0
    for cells in reader:
        total_cells += len(cells)
        if len(rows) >= MAX_ROWS or len(cells) > MAX_COLUMNS or total_cells > MAX_CELLS:
            raise InputError("CSVの行数・列数・セル数の上限を超えました。")
        rows.append(InputRow(previous_line + 1, tuple(cells), reader.line_num))
        previous_line = reader.line_num
    return rows, detected


def _xml(archive: ZipFile, name: str):
    data = archive.read(name)
    # Decode XML as UTF-8/ASCII only. Other encodings are explicitly unsupported;
    # this also prevents UTF-16 from bypassing the DTD/entity check.
    text = data.decode("utf-8-sig")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise InputError("DTD・実体宣言を含むExcel XMLは対応しません。")
    declaration = re.match(r"\s*<\?xml[^?]*encoding\s*=\s*['\"]([^'\"]+)", text, re.IGNORECASE)
    if declaration and declaration.group(1).lower() not in {"utf-8", "utf8", "us-ascii", "ascii"}:
        raise InputError("Excel XMLはUTF-8形式のみ対応します。")
    return ET.fromstring(text)


def _address(value: str) -> tuple[int, int]:
    match = ADDRESS.fullmatch(value)
    if not match:
        raise InputError("Excelセルの座標が不正または省略されています。")
    column = 0
    for letter in match.group(1):
        column = column * 26 + ord(letter) - ord("A") + 1
    row = int(match.group(2))
    if row > MAX_ROWS or column > MAX_COLUMNS:
        raise InputError("Excelの行数・列数の上限を超えました。")
    return row, column


def _check_container_text(element) -> None:
    """A container may hold formatting whitespace, never unparsed value text."""
    if (element.text or "").strip() or any((child.tail or "").strip() for child in element):
        raise InputError("Excel XMLに未対応の直下テキストがあります。")


def _text(element) -> str:
    if element is None:
        return ""
    _check_container_text(element)
    parts = []
    for child in element:
        if child.tag == f"{{{MAIN}}}t":
            if len(child):
                raise InputError("Excel文字列内に未対応の構造があります。")
            parts.append(child.text or "")
        elif child.tag == f"{{{MAIN}}}r":
            _check_container_text(child)
            texts = child.findall("m:t", NS)
            if len(texts) != 1 or any(c.tag not in {f"{{{MAIN}}}t", f"{{{MAIN}}}rPr"} for c in child) or len(texts[0]):
                raise InputError("Excelのリッチテキスト構造が不正です。")
            parts.append(texts[0].text or "")
        elif child.tag not in {f"{{{MAIN}}}rPh", f"{{{MAIN}}}phoneticPr"}:
            raise InputError("未対応のExcel文字列構造です。")
        # Phonetic guides (rPh) are metadata, not part of the cell value.
    return "".join(parts)


def _cell_value(cell, shared: list[str]) -> tuple[str, str | None]:
    _check_container_text(cell)
    allowed = {f"{{{MAIN}}}{tag}" for tag in ("f", "v", "is")}
    if any(child.tag not in allowed for child in cell):
        raise InputError("未対応のExcelセル内容です。")
    if any(len(cell.findall("m:" + tag, NS)) > 1 for tag in ("f", "v", "is")):
        raise InputError("Excelセルに値・数式・文字列が重複しています。")
    kind = cell.get("t", "n")
    inline = cell.find("m:is", NS)
    value_node = cell.find("m:v", NS)
    if ((kind == "inlineStr" and value_node is not None)
            or (kind != "inlineStr" and inline is not None)
            or (value_node is not None and len(value_node))):
        raise InputError("Excelセル型と内容が一致しません。")
    formula = cell.find("m:f", NS)
    if formula is not None:
        return "=" + (formula.text or ""), "formula"
    value = cell.findtext("m:v", default="", namespaces=NS)
    if kind == "inlineStr":
        return _text(cell.find("m:is", NS)), None
    if kind == "s":
        if not re.fullmatch(r"[0-9]+", value) or int(value) >= len(shared):
            raise InputError("共有文字列の参照先が不正です。")
        return shared[int(value)], None
    if kind == "e":
        return value, "excel_error"
    if kind not in {"n", "b", "d", "str"}:
        raise InputError("未対応のExcelセル型です。")
    return value, None


def _sheet_part(archive: ZipFile, sheet: str | None) -> tuple[str, bool]:
    book = _xml(archive, "xl/workbook.xml")
    sheets = book.findall("m:sheets/m:sheet", NS)
    if not sheets or len({s.get("name") for s in sheets}) != len(sheets):
        raise InputError("シート一覧が空または重複しています。")
    if sheet is None:
        if len(sheets) != 1:
            raise InputError("複数シートがあります。sheet / --sheet で対象を指定してください。")
        selected = sheets[0]
    else:
        selected = next((s for s in sheets if s.get("name") == sheet), None)
        if selected is None:
            raise InputError("指定したシートがありません。")
    rels = _xml(archive, "xl/_rels/workbook.xml.rels")
    matches = [r for r in rels.findall(f"{{{PKG_REL}}}Relationship") if r.get("Id") == selected.get(f"{{{DOC_REL}}}id")]
    if len(matches) != 1:
        raise InputError("シートへの参照が不正です。")
    rel = matches[0]
    if rel.get("TargetMode") == "External" or rel.get("Type") != DOC_REL + "/worksheet":
        raise InputError("外部参照またはワークシート以外のシートには対応しません。")
    target = rel.get("Target", "")
    part = target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
    if not target or ".." in PurePosixPath(part).parts or "\\" in part:
        raise InputError("シートの参照先が不正です。")
    state = selected.get("state", "visible")
    if state not in {"visible", "hidden", "veryHidden"}:
        raise InputError("シートの表示状態が不正です。")
    return part, state != "visible"


def _xlsx_rows(path: Path, sheet: str | None, header_row: int, header_rows: int) -> tuple[list[InputRow], bool]:
    with ZipFile(path) as archive:
        members = archive.infolist()
        if (len(members) > 512 or sum(m.file_size for m in members) > MAX_BYTES
                or len({m.filename for m in members}) != len(members)):
            raise InputError("Excel ZIPのサイズ・部品数が上限超過、または部品名が重複しています。")
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [_text(si) for si in _xml(archive, "xl/sharedStrings.xml").findall("m:si", NS)]
        part, sheet_hidden = _sheet_part(archive, sheet)
        root = _xml(archive, part)
        if root.tag != f"{{{MAIN}}}worksheet":
            raise InputError("対応するExcelワークシートではありません。")
        data_parts = root.findall("m:sheetData", NS)
        if len(data_parts) != 1:
            raise InputError("Excelのセルデータがないか、重複しています。")
        data = data_parts[0]
        sparse, visibility, previous, total_cells = {}, {}, 0, 0
        for row in data:
            if row.tag != f"{{{MAIN}}}row":
                raise InputError("未対応のExcel行構造です。")
            index_text = row.get("r", "")
            if not re.fullmatch(r"[1-9][0-9]*", index_text):
                raise InputError("Excelの行番号が不正または省略されています。")
            index = int(index_text)
            if index <= previous or index > MAX_ROWS:
                raise InputError("Excelの行番号が重複・逆順、または上限を超えています。")
            cells, issues = {}, set()
            for cell in row:
                if cell.tag != f"{{{MAIN}}}c":
                    raise InputError("未対応のExcelセル構造です。")
                cell_row, column = _address(cell.get("r", ""))
                if cell_row != index or column in cells:
                    raise InputError("Excelセルの座標が行番号と不一致、または重複しています。")
                value, issue = _cell_value(cell, shared)
                cells[column] = value
                if issue:
                    issues.add(issue)
            sparse[index] = (cells, issues)
            hidden = row.get("hidden", "0")
            if hidden not in {"0", "1", "true", "false"}:
                raise InputError("行のhidden属性が不正です。")
            visibility[index] = hidden in {"1", "true"}
            previous = index
        merge_ranges = []
        for merge in root.findall("m:mergeCells/m:mergeCell", NS):
            ends = merge.get("ref", "").split(":")
            if len(ends) != 2:
                raise InputError("結合セル範囲が不正です。")
            start_row, start_col = _address(ends[0])
            last_row, last_col = _address(ends[1])
            merge_ranges.append((start_row, start_col, last_row, last_col))
        return _excel_rows(sparse, visibility, previous, merge_ranges, sheet_hidden, header_row, header_rows)


def _excel_rows(sparse, visibility, previous, merge_ranges, sheet_hidden, header_row, header_rows):
    """Shared raw-row ledger and conservative header projection for both formats."""
    header_end = header_row + header_rows - 1
    header_width = max((max(sparse.get(r, ({}, set()))[0], default=0)
                        for r in range(header_row, header_end + 1)), default=0)
    # Sort once by start row. Active column masks cannot intersect, so a
    # range can be removed from the mask as soon as its last row is behind us.
    active = []
    occupied = 0
    merges = sorted(merge_ranges)
    for start_row, start_col, last_row, last_col in merges:
        if (not 1 <= start_row <= last_row <= MAX_ROWS
                or not 1 <= start_col <= last_col <= MAX_COLUMNS):
            raise InputError("結合セル範囲が逆順です。")
        width = last_col - start_col + 1
        if (last_row - start_row + 1) * width > MAX_CELLS:
            raise InputError("Excelの結合範囲のセル数上限を超えました。")
        while active and active[0][0] < start_row:
            _, expired = heappop(active)
            occupied ^= expired
        mask = ((1 << width) - 1) << (start_col - 1)
        if occupied & mask:
            raise InputError("結合セル範囲が重複しています。列を決められません。")
        occupied |= mask
        heappush(active, (last_row, mask))

    total_cells = 0
    merge_ends = {}
    projected = {}
    last = max(previous, max((r[2] for r in merges), default=0))
    for start_row, start_col, last_row, last_col in merges:
        if header_row <= start_row <= last_row <= header_end:
            anchor = sparse.get(start_row, ({}, set()))[0].get(start_col, "")
            if not anchor.strip():
                raise InputError("結合見出しの左上が空です。列を決められません。")
            for r in range(start_row, last_row + 1):
                cells, issues = sparse.get(r, ({}, set()))
                if issues or any(cells.get(c, "") != "" for c in range(start_col, last_col + 1)
                                 if (r, c) != (start_row, start_col)):
                    raise InputError("結合見出しに別の値や数式があります。列を決められません。")
                for c in range(start_col, last_col + 1):
                    projected[r, c] = anchor
            header_width = max(header_width, last_col)
        else:
            merge_ends[start_row] = merge_ends.get(start_row, 0) + 1
            merge_ends[last_row + 1] = merge_ends.get(last_row + 1, 0) - 1
    rows = []
    merged = 0
    for number in range(1, last + 1):
        merged += merge_ends.get(number, 0)
        cells, issues = sparse.get(number, ({}, set()))
        # Excel omits empty cells; pad to the declared header, never truncate.
        width = max(max(cells, default=0), header_width)
        total_cells += width
        if total_cells > MAX_CELLS:
            raise InputError("Excelの展開後セル数の上限を超えました。")
        issue = "merged_cells" if merged else "formula" if "formula" in issues else "excel_error" if issues else None
        details = {"merged_cells": "見出し外または見出しをまたぐ結合セルは列を決められないため停止します。", "formula": "数式は評価せず、キャッシュ値も採用しません。Excelで開いて保存し直してください。", "excel_error": "Excelのエラー値を含む行です。"}
        raw_cells = tuple(cells.get(c, "") for c in range(1, width + 1))
        header_cells = tuple(projected.get((number, c), cells.get(c, "")) for c in range(1, width + 1)) if header_row <= number <= header_end else None
        rows.append(InputRow(number, raw_cells, issue=issue, detail=details.get(issue, ""),
                             hidden=sheet_hidden or visibility.get(number, False), header_cells=header_cells))
    return rows, sheet_hidden


def _xls_preflight(book, index):
    """Inspect BIFF8 before xlrd discards formulas or overwrites duplicate cells.

    These stream offsets are private xlrd 2.0.2 fields. Fail closed on other
    BIFF versions; never search arbitrary bytes for apparent formula markers.
    """
    mem, pos = book.mem, book._sh_abs_posn[index]
    end = book.base + book.stream_len
    if not book.base <= pos < end <= len(mem):
        raise InputError(".xls のシート参照が不正です。")
    seen, row_records = set(), set()
    last_row = last_col = 0
    first = True
    while pos + 4 <= end:
        code, size = struct.unpack_from('<HH', mem, pos)
        pos += 4
        if pos + size > end:
            raise InputError(".xls のBIFFレコードが壊れています。")
        data = mem[pos:pos + size]
        pos += size
        if first:
            if code != 0x0809 or size < 4 or struct.unpack_from('<HH', data) != (0x0600, 0x0010):
                raise InputError(".xls はBIFF8ワークシートのみ対応します。")
            first = False
            continue
        if code == 0x000A:
            if size:
                raise InputError(".xls のシート終端レコードが壊れています。")
            return last_row
        if code == 0x0809:
            raise InputError(".xls の入れ子シート構造には対応しません。")
        if code in {0x0006, 0x0206, 0x0406, 0x0221, 0x04BC, 0x0236}:
            raise InputError(".xls に数式セルがあります。xlrdでは式の元表現を保存できないため、保存結果を採用せず停止します。")
        coordinates = []
        if code in {0x0203, 0x0204, 0x00FD, 0x027E, 0x0205, 0x0201, 0x00D6}:
            if size < 6:
                raise InputError(".xls のセルレコードが壊れています。")
            coordinates = [struct.unpack_from('<HH', data)]
        elif code in {0x00BD, 0x00BE}:  # MULRK / MULBLANK
            if size < 6:
                raise InputError(".xls の複数セルレコードが壊れています。")
            r, first_col = struct.unpack_from('<HH', data)
            final_col, = struct.unpack_from('<H', data, size - 2)
            unit = 6 if code == 0x00BD else 2
            if final_col < first_col or size != 6 + unit * (final_col - first_col + 1):
                raise InputError(".xls の複数セル範囲が不正です。")
            coordinates = [(r, c) for c in range(first_col, final_col + 1)]
        elif code == 0x0208:  # ROW also preserves explicit empty/hidden rows.
            if size != 16:
                raise InputError(".xls の行レコードが壊れています。")
            r, = struct.unpack_from('<H', data)
            if r in row_records:
                raise InputError(".xls の行が重複しています。")
            row_records.add(r)
            last_row = max(last_row, r + 1)
        for r, c in coordinates:
            if (r, c) in seen:
                raise InputError(".xls のセル座標が重複しています。")
            seen.add((r, c))
            last_row, last_col = max(last_row, r + 1), max(last_col, c + 1)
        if (last_row > min(MAX_ROWS, 65536) or last_col > min(MAX_COLUMNS, 256)
                or last_row * last_col > MAX_CELLS):
            raise InputError(".xls の行数・列数・セル数の上限を超えました。")
    raise InputError(".xls のシート終端がなく、完全に読み取れません。")


def _xls_rows(path, sheet, header_row, header_rows):
    try:
        import xlrd  # Only this path requires the pinned external reader.
    except ImportError:
        raise InputError(".xls を読むための xlrd が無い環境です。xlrd 2.0.2 が必要です。") from None
    book = None
    try:
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise InputError("入力のサイズ上限（64 MiB）を超えました。")
        # Diagnostics may contain source values; never send xlrd's logfile to stdout.
        book = xlrd.open_workbook(file_contents=data, formatting_info=True,
                                  on_demand=True, ragged_rows=True, logfile=StringIO())
        if book.biff_version != 80:
            raise InputError(".xls はBIFF8形式のみ対応します。古い形式は .xlsx に保存し直してください。")
        names = book.sheet_names()
        if not names or len(set(names)) != len(names):
            raise InputError("シート一覧が空または重複しています。")
        if sheet is None:
            if len(names) != 1:
                raise InputError("複数シートがあります。sheet / --sheet で対象を指定してください。")
            index = 0
        else:
            if sheet not in names:
                raise InputError("指定したシートがありません。")
            index = names.index(sheet)
        previous = _xls_preflight(book, index)
        selected = book.sheet_by_index(index)
        if selected.visibility not in {0, 1, 2}:
            raise InputError("シートの表示状態が不正です。")
        sheet_hidden = selected.visibility != 0
        previous = max(previous, selected.nrows)
        sparse, visibility = {}, {}
        total_cells = 0
        for r in range(previous):
            cells, issues = {}, set()
            width = selected.row_len(r) if r < selected.nrows else 0
            total_cells += width
            if r >= MAX_ROWS or width > MAX_COLUMNS or total_cells > MAX_CELLS:
                raise InputError("Excelの行数・列数・セル数の上限を超えました。")
            for c in range(width):
                cell = selected.cell(r, c)
                if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK}:
                    value = ''
                elif cell.ctype == xlrd.XL_CELL_TEXT:
                    value = cell.value
                elif cell.ctype == xlrd.XL_CELL_NUMBER:
                    if not math.isfinite(cell.value):
                        raise InputError(".xls に有限数でない数値セルがあります。")
                    # BIFF stores a binary number, not its original typed spelling.
                    value = str(int(cell.value)) if cell.value.is_integer() else repr(cell.value)
                elif cell.ctype == xlrd.XL_CELL_DATE:
                    raise InputError(".xls に日付セルがあります。元の日付表現を再現できないため、通し番号や文字列に変換せず停止します。")
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = 'TRUE' if cell.value else 'FALSE'
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    if cell.value not in xlrd.error_text_from_code:
                        raise InputError(".xls に未対応のExcelエラー値があります。")
                    value = xlrd.error_text_from_code[cell.value]
                    issues.add('excel_error')
                else:
                    raise InputError("未対応の .xls セル型です。")
                cells[c + 1] = value
            sparse[r + 1] = cells, issues
            info = selected.rowinfo_map.get(r)
            visibility[r + 1] = bool(info and info.hidden)
        merges = [(r1 + 1, c1 + 1, r2, c2) for r1, r2, c1, c2 in selected.merged_cells]
        return _excel_rows(sparse, visibility, previous, merges, sheet_hidden, header_row, header_rows)
    except InputError:
        raise
    except Exception as error:
        # xlrd raises several parser/compound-document errors, including builtin
        # IndexError/struct.error/assertions. No input fragments escape this boundary.
        raise InputError(".xls を完全に読み取れません。パスワード・破損・非対応構造を確認してください。") from error
    finally:
        if book is not None:
            book.release_resources()


def read_table(
    path: str | Path, *, mode: str = "strict", header_row: int = 1, header_rows: int = 1,
    end_row: int | None = None, sheet: str | None = None,
    encoding: str = "auto", delimiter: str = ",",
) -> AuditReport:
    """Read one explicit table. Unreadable inputs stop in both modes.

    CSV positions use physical lines, Excel positions use worksheet row numbers.
    Limits reject the entire input rather than returning a truncated prefix.
    """
    path = Path(path)
    if type(header_row) is not int or header_row < 1 or type(header_rows) is not int or header_rows not in {1, 2}:
        raise ValueError("header_row は1以上、header_rows は1または2の整数が必要です。")
    try:
        suffix = path.suffix.lower()
        if suffix not in {".csv", ".xlsx", ".xls"}:
            raise InputError("対応する入力は .csv・.xlsx・.xls です。")
        if path.stat().st_size > MAX_BYTES:
            raise InputError("入力のサイズ上限（64 MiB）を超えました。")
        if suffix == ".csv":
            if sheet is not None:
                raise InputError("CSVにはシートを指定できません。")
            rows, detected = _csv_rows(path, encoding, delimiter)
            hidden = False
        else:
            with path.open('rb') as stream:
                signature = stream.read(8)
            if suffix == '.xls' and signature != bytes.fromhex('D0CF11E0A1B11AE1'):
                raise InputError(".xls の中身がOLE複合ファイルではありません。.xlsx 等の中身と拡張子の不一致・破損を確認してください。")
            if suffix == '.xlsx' and not signature.startswith(b'PK\x03\x04'):
                raise InputError(".xlsx の中身がOOXML ZIPではありません。.xls 等の中身と拡張子の不一致・暗号化・破損を確認してください。")
            reader = _xls_rows if suffix == '.xls' else _xlsx_rows
            rows, hidden = reader(path, sheet, header_row, header_rows)
            detected = None
    except InputError:
        raise
    except (OSError, UnicodeError, LookupError, csv.Error, BadZipFile, ET.ParseError, KeyError, RuntimeError, NotImplementedError) as error:
        # Do not copy low-level error text, paths, or fragments of input data.
        raise InputError("入力を完全に読み取れません。形式・文字コード・ファイルを確認してください。") from error
    try:
        report = audit_rows(rows, mode=mode, header_row=header_row, header_rows=header_rows, end_row=end_row)
    except AuditError as error:
        raise AuditError(replace(error.report, encoding=detected, hidden=hidden)) from None
    return replace(report, encoding=detected, hidden=hidden)
