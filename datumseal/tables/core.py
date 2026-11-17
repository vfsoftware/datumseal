"""Row classification, independent of CSV and Excel storage."""
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
import math
import re
import unicodedata
from collections.abc import Iterable, Sequence


YEAR = re.compile(r"(?:[12]\d{3}|[MTSHR][1-9]\d?|(?:明治|大正|昭和|平成|令和)(?:元|[1-9]\d?))(?:年度?)?", re.IGNORECASE)
NOTE = re.compile(r"^(?:\d+\)\s*|\(注\)|※|資料|出所)")
NUMBER = re.compile(r"[+-]?(?:\d[\d,]*(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
MISSING_MARKERS = frozenset({"…", "-", "x", "***", "△"})
SUBTOTALS = frozenset({"小計", "合計", "総計"})
NUMERIC_VALUE = re.compile(r"[+-]?(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")

MESSAGES = {
    "preamble": "指定した見出しより前の行です。",
    "header": "指定した見出し行です。",
    "blank": "空行です。表の終端とは判定しません。",
    "note": "第1列が注の開始形に一致します。",
    "missing_year": "第1列が空ですが、他の列に値があります。",
    "unrecognized_row": "第1列が対応する年でも注の形でもありません。",
    "column_count": "見出しと列数が一致しません。",
    "year_after_end": "注または指定した表の終端より下に年の行があります。",
    "numeric_after_end": "注または指定した表の終端より下に数の行があります。",
    "blocked_value": "表の終端下の値により、この値も渡しません。",
    "strict_blocked": "他の問題行により、厳格モードでこの値も渡しません。",
    "invalid_number": "数の候補を精度を保った有限数に変換できません。元の文字を確認してください。",
    "subtotal_after_end": "注または指定した表の終端より下に小計・合計があります。",
}


@dataclass(frozen=True)
class InputRow:
    number: int
    cells: tuple[str, ...]
    line_end: int | None = None
    issue: str | None = None
    detail: str = ""
    hidden: bool = False
    header_cells: tuple[str, ...] | None = None


@dataclass(frozen=True)
class CellValue:
    raw: str
    kind: str
    value: str | int | float | None
    marker: str | None = None


@dataclass(frozen=True)
class Row:
    number: int
    cells: tuple[str, ...]
    reason: str | None = None
    message: str = ""
    problem: bool = False
    line_end: int | None = None
    kind: str = "rejected"
    values: tuple[CellValue, ...] = ()
    hidden: bool = False


@dataclass(frozen=True)
class AuditReport:
    accepted: tuple[Row, ...]
    excluded: tuple[Row, ...]
    blocked: bool = False
    source_rows: tuple[InputRow, ...] = field(default=(), repr=False)
    encoding: str | None = None
    columns: tuple[str, ...] = ()
    hidden: bool = False

    @property
    def rows_read(self) -> int:
        return len(self.source_rows)

    @property
    def row_counts(self) -> dict[str, int]:
        counts = dict.fromkeys(("value", "header", "note", "blank", "rejected"), 0)
        for row in (*self.accepted, *self.excluded):
            kind = ("rejected" if row.reason else "value") if row.kind == "subtotal" else row.kind
            if kind not in counts:
                raise ValueError("行の保存則違反：不明な分類です。")
            counts[kind] += 1
        return counts

    def validate_conservation(self) -> None:
        """Check against the input ledger, never against an output-derived total."""
        rows = (*self.accepted, *self.excluded)
        source = {row.number: row for row in self.source_rows}
        if (len(source) != self.rows_read or len(rows) != self.rows_read
                or len({r.number for r in rows}) != self.rows_read
                or sum(self.row_counts.values()) != self.rows_read):
            raise ValueError("行の保存則違反：行の欠落または重複があります。")
        for row in rows:
            original = source.get(row.number)
            if original is None or (row.cells, row.line_end, row.hidden) != (original.cells, original.line_end, original.hidden):
                raise ValueError("行の保存則違反：元の行と一致しません。")
            if len(row.values) != len(row.cells) or any(v.raw != c for v, c in zip(row.values, row.cells)):
                raise ValueError("行の保存則違反：セル表現が元の値と一致しません。")
        if (any(r.kind not in {"value", "subtotal"} or r.reason is not None or r.problem for r in self.accepted)
                or any(r.kind == "value" or not r.reason or not r.message for r in self.excluded)
                or (self.blocked and self.accepted)):
            raise ValueError("行の保存則違反：採否と分類が一致しません。")

    @property
    def has_problems(self) -> bool:
        return any(row.problem for row in self.excluded)


class AuditError(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__("問題行があるため値の受け渡しを停止しました。")


def _value(raw: str) -> tuple[CellValue, bool]:
    """Keep the raw text even when a numeric conversion fails."""
    if raw in MISSING_MARKERS:
        return CellValue(raw, "missing", None, raw), False
    text = unicodedata.normalize("NFKC", raw).strip()
    negative = text.startswith("△") or text.startswith("(")
    candidate = text
    if text.startswith("△"):
        candidate = text[1:]
    elif text.startswith("(") and text.endswith(")"):
        candidate = text[1:-1]
    if NUMERIC_VALUE.fullmatch(candidate) and not (negative and candidate.startswith(("+", "-"))):
        try:
            number = Decimal(candidate.replace(",", ""))
            if negative:
                number = number.copy_negate()
            # Avoid giant integers from a short exponent, underflow and silent
            # decimal rounding. The raw value remains available for review.
            if abs(number.adjusted()) > 308 and number != 0:
                raise ValueError
            value = int(number) if number == number.to_integral_value() else float(number)
            if isinstance(value, float) and (not math.isfinite(value) or Decimal(str(value)) != number):
                raise ValueError
            return CellValue(raw, "number", value), False
        except (ValueError, OverflowError, InvalidOperation):
            return CellValue(raw, "text", raw), True
    # Units and Japanese prose remain text, as in the original reader. A
    # malformed numeric-looking ASCII token must be reported, never coerced.
    numeric_candidate = bool(re.match(r"[+\-△(.0-9]", text)) and bool(re.search(r"[0-9]", text)) and all(ord(c) < 128 or c == "△" for c in text) and "%" not in text
    return CellValue(raw, "text", raw), numeric_candidate


def audit_rows(
    rows: Iterable[Sequence[str] | InputRow], *, mode: str = "strict",
    header_row: int = 1, header_rows: int = 1, end_row: int | None = None,
) -> AuditReport:
    """Audit every row; strict exceptions contain a report with no accepted values.

    Row positions are 1-based (physical starting lines for CSV). Raw cells are
    never normalized. ``header_row`` is authoritative; earlier rows are listed
    as preamble. A note closes the table, while a blank line does not.
    """
    if mode not in {"strict", "report"}:
        raise ValueError("mode は strict または report を指定してください。")
    if type(header_row) is not int or header_row < 1:
        raise ValueError("header_row は1以上の整数が必要です。")
    if type(header_rows) is not int or header_rows not in {1, 2}:
        raise ValueError("header_rows は1または2が必要です。")
    if end_row is not None and (type(end_row) is not int or end_row <= header_row):
        raise ValueError("end_row は見出し行より後の整数が必要です。")

    source = []
    previous = 0
    for number, values in enumerate(rows, 1):
        if isinstance(values, InputRow):
            row = values
        else:
            if isinstance(values, (str, bytes)):
                raise ValueError("各行は文字列の配列で渡してください。")
            row = InputRow(number, tuple(values))
        if (type(row.number) is not int or row.number <= previous
                or any(not isinstance(cell, str) for cell in row.cells)):
            raise ValueError("行番号の昇順と文字列セルが必要です。")
        previous = row.number
        source.append(row)
    start = next((i for i, r in enumerate(source) if r.number == header_row), None)
    headers = [] if start is None else source[start:start + header_rows]
    if len(headers) != header_rows or any(h.issue for h in headers):
        raise ValueError("有効な見出しがありません。header_row と表の形を確認してください。")
    effective = [h.header_cells if h.header_cells is not None else h.cells for h in headers]
    width = len(effective[0])
    if width < 2 or any(len(h) != width for h in effective):
        raise ValueError("見出しの列数が一致しません。")
    columns = []
    for col in range(width):
        parts = []
        for h in effective:
            text = h[col].strip()
            if not text:
                raise ValueError("結合を解決できないか、空の見出しがあります。")
            if not parts or parts[-1] != text:
                parts.append(text)
        columns.append(" / ".join(parts))
    if len(set(columns)) != width:
        raise ValueError("列名が重複し、列を一意に決められません。")
    header_end = headers[-1].number
    if end_row is not None and end_row <= header_end:
        raise ValueError("end_row は見出し行より後の整数が必要です。")
    accepted, excluded = [], []
    closed = False
    year_seen = False
    fatal = False

    for raw in source:
        normalized = [unicodedata.normalize("NFKC", c).strip() for c in raw.cells]
        first = normalized[0] if normalized else ""
        is_year = bool(YEAR.fullmatch(first))
        is_subtotal = first in SUBTOTALS and raw.number > header_end
        reason, problem, message = None, False, ""
        after_end = raw.number > header_end and (closed or (end_row is not None and raw.number > end_row))
        first_value, _ = _value(first)
        if raw.issue == "merged_cells" or (after_end and (is_year or is_subtotal or first_value.kind == "number" or NUMBER.fullmatch(first) or (not first and any(normalized)))):
            fatal = True
        if raw.issue:
            reason, problem, message = raw.issue, True, raw.detail
        elif raw.number < header_row:
            reason = "preamble"
        elif raw.number <= header_end:
            reason = "header"
        elif not any(normalized):
            reason = "blank"
        elif is_year:
            year_seen = True
            if closed or (end_row is not None and raw.number > end_row):
                reason, problem = "year_after_end", True
            elif len(raw.cells) != width:
                reason, problem = "column_count", True
        elif is_subtotal:
            if after_end:
                reason, problem = "subtotal_after_end", True
            elif len(raw.cells) != width:
                reason, problem = "column_count", True
        elif NOTE.match(first):
            reason = "note"
        elif after_end and (first_value.kind == "number" or NUMBER.fullmatch(first)):
            reason, problem = "numeric_after_end", True
        elif not first:
            reason, problem = "missing_year", True
        else:
            reason, problem = "unrecognized_row", True
        kind = "value" if reason is None else "header" if reason in {"header", "preamble"} else reason if reason in {"note", "blank"} else "rejected"
        parsed = [(_value(cell) if (is_year or is_subtotal) and column > 0 else (CellValue(cell, "text", cell), False))
                  for column, cell in enumerate(raw.cells)]
        if reason is None and any(invalid for _, invalid in parsed):
            reason, problem, kind = "invalid_number", True, "rejected"
        if is_subtotal:
            kind = "subtotal"
        values = tuple(value for value, _ in parsed)
        row = Row(raw.number, raw.cells, reason, message or MESSAGES.get(reason, ""), problem, raw.line_end, kind, values, raw.hidden)
        (excluded if reason else accepted).append(row)
        # A reader issue must not hide an independently recognizable boundary.
        if raw.number > header_end and NOTE.match(first):
            closed = True

    if not year_seen and not any(r.problem for r in excluded):
        raise ValueError("年の行がありません。見出しと表の形を確認してください。")
    blocked = fatal or (mode == "strict" and any(r.problem for r in excluded))
    if blocked:
        reason = "strict_blocked" if mode == "strict" else "blocked_value"
        excluded.extend(replace(row, reason=reason, message=MESSAGES[reason], kind="subtotal" if row.kind == "subtotal" else "rejected") for row in accepted)
        report = AuditReport((), tuple(sorted(excluded, key=lambda row: row.number)), True, tuple(source), columns=tuple(columns))
        report.validate_conservation()
        raise AuditError(report)
    report = AuditReport(tuple(accepted), tuple(excluded), source_rows=tuple(source), columns=tuple(columns))
    report.validate_conservation()
    return report
