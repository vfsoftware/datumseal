"""JSON command-line interface. Stdout contains one complete report."""
from dataclasses import asdict
import json
from pathlib import Path
import sys

from .core import AuditError
from .readers import read_table
from datumseal.envelope import envelope, finding
from .schema import validate


def add_read_arguments(parser):
    """Read options for the datumseal command."""
    parser.add_argument("input", type=Path)
    parser.add_argument("--mode", choices=("strict", "report"), default="strict")
    parser.add_argument("--header-row", type=int, default=1, help="見出しの行番号（1始まり。CSVは物理行）")
    parser.add_argument("--header-rows", type=int, default=1, help="見出しの段数（1または2）")
    parser.add_argument("--end-row", type=int, help="表の最終行。以降も点検します")
    parser.add_argument("--sheet", help="xlsx / xlsのシート名。複数シートの場合は必須")
    parser.add_argument("--encoding", default="auto", help="CSV文字コード（既定 auto。曖昧なら停止）")
    parser.add_argument("--delimiter", default=",", help="CSV区切り文字（既定 ,）")


def build_report(args):
    output = {
        **envelope("rejected_rows", "read"),
        "source": args.input.name, "encoding": None, "error": None,
        "mode": args.mode, "sheet": args.sheet,
        "header_row": args.header_row, "header_rows": args.header_rows, "end_row": args.end_row,
        "columns": [], "hidden": None,
    }
    code = 0
    try:
        try:
            report = read_table(args.input, mode=args.mode, header_row=args.header_row,
                                header_rows=args.header_rows,
                                end_row=args.end_row, sheet=args.sheet,
                                encoding=args.encoding, delimiter=args.delimiter)
        except AuditError as error:
            report = error.report
        report.validate_conservation()
        output.update(
            status="blocked" if report.blocked else "review_required" if report.has_problems else "ok",
            blocked=report.blocked, has_problems=report.has_problems,
            rows_read=report.rows_read, row_counts=report.row_counts, encoding=report.encoding,
            columns=report.columns, hidden=report.hidden,
            accepted=[asdict(row) for row in report.accepted],
            rejected_rows=[asdict(row) for row in report.excluded],
        )
        if report.has_problems or report.blocked:
            code = 1
        output["findings"] = [finding("stop" if report.blocked else "continue", row.reason,
                                      row.message, f"row:{row.number}")
                              for row in report.excluded if row.problem]
        if report.blocked:
            print("問題行があるため値の受け渡しを停止しました。JSONのrejected_rowsを確認してください。", file=sys.stderr)
    except ValueError as error:
        output.update(status="input_error", blocked=True, has_problems=True,
                      accepted=[], rejected_rows=[], rows_read=None, row_counts=None, error=str(error))
        print("入力の読み取りを停止しました。JSONのerrorを確認してください。", file=sys.stderr)
        code = 2
        output["findings"] = [finding("stop", "input_error", str(error), "input")]
    output["exit_code"] = code
    # Convert immutable tuples to their JSON array representation before validation.
    serialized = json.dumps(output, ensure_ascii=False, allow_nan=False)
    validate(json.loads(serialized))
    return json.loads(serialized), code

