"""seen subcommand registration and the small, datumseal-only A3 adapter."""
import argparse
from pathlib import Path
import unicodedata

from .envelope import finding
from .manifest import load_manifest
from .seen import (SeenError, append_seen, check_seen, import_manual, load_seen,
                   result, seen_table)
from .seen_contracts import validate_contract  # also forwards existing C0 types


def _json_option(parser):
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="結果を標準出力の単一 JSON で表示")


def register_seen(commands):
    seen = commands.add_parser("seen", help="既に見た系列・期間の記録")
    _json_option(seen)
    actions = seen.add_subparsers(dest="seen_command", required=True)
    add = actions.add_parser("add", help="既見記録に追記（手動一覧の取込みも可）")
    add.add_argument("log", type=Path)
    add.add_argument("--import", dest="manual_input", type=Path, help="UTF-8 JSON配列またはJSON Lines")
    add.add_argument("--series")
    add.add_argument("--period", action="append", dest="periods", help="期間ラベル（繰り返し可）")
    add.add_argument("--vintage-id")
    add.add_argument("--who", default=None)
    add.add_argument("--seen-at", help="見たUTC時刻。省略は時刻不明として既見側")
    add.add_argument("--read-tool")
    add.add_argument("--clock-uncertain", action="store_true", help="時計を信用できない記録")
    _json_option(add)
    add.set_defaults(handler=_add, canonical="seen add")
    check = actions.add_parser("check", help="鎖の検査、または凍結前の既見判定")
    check.add_argument("log", type=Path)
    check.add_argument("--manifest", type=Path, help="A1凍結記録。省略時は鎖の検査だけ")
    check.add_argument("--series", action="append", default=[])
    check.add_argument("--period", action="append", dest="periods", default=[])
    check.add_argument("--vintage-id")
    _json_option(check)
    check.set_defaults(handler=_check, canonical="seen check")
    listing = actions.add_parser("list", help="人が読む表またはJSON")
    listing.add_argument("log", type=Path)
    _json_option(listing)
    listing.set_defaults(handler=_list, canonical="seen list")


def _add(args):
    args._output_request.seen_recorded = False
    if args.manual_input:
        if any((args.series is not None, args.periods is not None, args.vintage_id is not None,
                args.who is not None, args.seen_at is not None, args.read_tool is not None, args.clock_uncertain)):
            raise SeenError("手動一覧と個別項目の指定は併用できません")
        if args.manual_input.resolve() == args.log.resolve():
            raise SeenError("取込み元と記録先は別のファイルが必要です")
        history, rows = import_manual(args.log, args.manual_input, include_history=True)
    else:
        if not args.series or not args.periods:
            raise SeenError("series と period、または --import が必要です")
        base = dict(series=args.series, who=args.who if args.who is not None else "unspecified",
                    seen_at=args.seen_at, read_tool=args.read_tool if args.read_tool is not None else "manual",
                    source="manual", clock_uncertain=args.clock_uncertain)
        if args.vintage_id is not None:
            base["vintage_id"] = args.vintage_id
        history, rows = append_seen(args.log, [dict(base, period=p) for p in args.periods],
                                    include_history=True)
    args._output_request.seen_recorded = True
    # Use the committed generation, including prior names for suggestions.
    value = result("seen add", history)
    return value, f"追記しました: {len(rows)} 件\n" + seen_table(value["records"])


def _check(args):
    if not args.manifest and (args.series or args.periods or args.vintage_id is not None):
        raise SeenError("分析対象の指定には --manifest が必要です")
    if any(not name.strip() for name in (*args.series, *args.periods)) or args.vintage_id is not None and not args.vintage_id.strip():
        raise SeenError("系列・期間・版は空にできません")
    manifest = load_manifest(args.manifest) if args.manifest else None
    frozen = manifest["created_at"] if manifest else None
    rows = load_seen(args.log)
    value = check_seen(args.log, rows=rows, frozen_at=frozen, series=args.series,
                       periods=args.periods, vintage_id=args.vintage_id, manifest=manifest)
    human = seen_table(rows)
    if value["label"]:
        human += "\n" + value["label"]
    for note in value["findings"]:
        human += "\n" + note["reason"]
    return value, human


def _list(args):
    rows = load_seen(args.log)
    return result("seen list", rows), seen_table(rows)


def add_read_seen_arguments(parser):
    parser.add_argument("--record-seen", type=Path, help="実際に読んだ値の範囲を既見JSONLへ追記")
    parser.add_argument("--seen-who", default="unspecified", help="記録上の読者識別子")
    parser.add_argument("--seen-vintage-id", help="読み取った系列の版（任意）")


def record_read(args, report):
    """Use the A3 report itself, never reopen/reparse the source table."""
    if args.input.resolve() == args.record_seen.resolve():
        raise SeenError("入力表と既見記録先は別のファイルが必要です")
    if report["status"] == "input_error":
        return False
    from .seen import utc_now
    from datumseal.tables.core import YEAR
    observed_at = utc_now()
    entries = []
    rows = sorted(report["accepted"] + report["rejected_rows"], key=lambda r: r["number"])
    for row in rows:
        if row["kind"] in ("header", "blank", "note"):
            continue
        for column, name in enumerate(report["columns"][1:len(row["cells"])], 2):
            # Preserve A3's original label even on a rejected year row.
            period = row["cells"][0] if YEAR.fullmatch(unicodedata.normalize("NFKC", row["cells"][0]).strip()) else None
            item = dict(series=name, period=period, who=args.seen_who, seen_at=observed_at,
                        read_tool="datumseal read", source="read", clock_uncertain=False,
                        reading=dict(source=report["source"], sheet=report["sheet"], row=row["number"],
                                     line_end=row["line_end"], column=column, period_label=row["cells"][0],
                                     columns_read=len(row["cells"]), header_columns=len(report["columns"]),
                                     status=report["status"], row_kind=row["kind"]))
            if args.seen_vintage_id is not None:
                item["vintage_id"] = args.seen_vintage_id
            entries.append(item)
    return bool(append_seen(args.record_seen, entries, generated_at=observed_at, command="read"))
