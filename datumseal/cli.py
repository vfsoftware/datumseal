"""Command-line interface: JSON for automation, Japanese text for review."""
import argparse
import json
import os
from pathlib import Path
import sys

from . import ManifestError, compare, freeze, load_manifest, write_manifest
from .markdown import manifest_markdown, write_markdown
from .manifest import ManifestStopped, _check_record_size, _write_record
from .seen import _warn_seen
from .seen_cli import (validate_contract, register_seen, add_read_seen_arguments, record_read)
from .envelope import envelope, finding
from .registry import register_schemas
from .output import (OutputRequest, OutputUsageError, active_output, register_output_arguments,
                     recover_output_request, emit_output, result_paths, _record_name, _stop_reason)
from datumseal.ledger import asof


def _entry_spelling(path, root):
    # Match scan's spelling only when the filesystem resolves the alias to
    # that entry. Never fold two distinct inputs into one exclusion.
    parts = []
    for name in path.relative_to(root).parts:
        child = root / name
        try:
            identity = child.lstat()
        except FileNotFoundError:
            pass  # New output: retain the requested filename.
        else:
            names = os.listdir(root)
            if name not in names:
                key = _record_name(child)
                matches = [item for item in names if _record_name(root / item) == key
                           and os.path.samestat(identity, (root / item).lstat())]
                if len(matches) == 1:
                    name = matches[0]
        parts.append(name)
        root = child
    return "/".join(parts)


def _inside(path, root):
    # Resolve directory links before ".." so an external output cannot
    # exclude an unrelated input at the lexically collapsed path.
    path = Path(path)
    path = path.parent.resolve() / path.name
    root = Path(root).resolve()
    try:
        return _entry_spelling(path, root)
    except ValueError:
        # Mac may accept two Unicode spellings of one parent directory.
        # Compare directory identity, not just normalized absolute strings:
        # other filesystems can have distinct NFC/NFD sibling directories.
        for parent in path.parents:
            try:
                same = parent.samefile(root)
            except OSError:
                continue
            if same:
                return _entry_spelling(path, parent)
        return None


def _quoted(path):
    return json.dumps(path, ensure_ascii=False)


def _human_report(report):
    lines = ["凍結との照合", f"記録 SHA-256: {report['manifest_sha256']}",
             "中身: " + ("一致" if report["content_matches"] else "差分あり")]
    for key, title in (("unchanged", "同じ"), ("moved", "道だけ変わった・中身は同じ"),
                       ("modified", "中身が変わった"), ("added", "足された"), ("removed", "消えた")):
        lines.append(f"{title}: {len(report[key])} 件")
        for entry in report[key]:
            path = _quoted(entry["path"])
            if key == "moved":
                path = f"{_quoted(entry['old_path'])} → {path}"
            lines.append(f"  {path}")
    lines.append(f"改行だけの差（CRLF/LF・元のバイトは不一致）: {len(report['text_normalized'])} 件")
    for entry in report["text_normalized"]:
        lines.append(f"  {_quoted(entry['path'])}")
    for warning in report["warnings"]:
        lines.append(f"警告: {warning['reason']}")
        lines.append("  凍結時: " + json.dumps(warning["frozen_paths"], ensure_ascii=False))
        lines.append("  現在: " + json.dumps(warning["current_paths"], ensure_ascii=False))
    for group in report["ambiguous_moves"]:
        lines.append("移動の対応が未確定: " + json.dumps(
            {"frozen_paths": group["frozen_paths"], "current_paths": group["current_paths"]}, ensure_ascii=False))
    statuses = {"match": "一致", "mismatch": "不一致", "not_checked": "未照合（指定なし）",
                "no_frozen_code": "照合不可（凍結時のコード指定なし）"}
    code = report["judgment_code"]
    lines.append("判定用コード: " + statuses[code["status"]])
    for key, title in (("missing", "一致しない凍結コード"), ("unexpected", "凍結に対応しない判定コード")):
        for entry in code[key]:
            lines.append(f"  {title}: {_quoted(entry['path'])} SHA-256={entry['sha256']}")
    lines.append("除外パス: " + json.dumps(report["excluded_paths"], ensure_ascii=False))
    lines.append("無視規則: " + json.dumps(report["ignore_rules"], ensure_ascii=False))
    for marker in report["unicode_normalizations"]:
        lines.append("Unicode 正規化の表記差: "
                     f"{_quoted(marker['frozen_path'])} → {_quoted(marker['path'])}")
    return "\n".join(lines)


class UsageError(ValueError):
    """Argparse usage failure, caught at the shared JSON boundary."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not echo user-supplied values into machine diagnostics.
        self.print_usage(sys.stderr)
        raise UsageError("コマンドの引数が不正です。--help を確認してください")


def _json_option(parser):
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="結果を標準出力の単一 JSON で表示")


def register_read(commands):
    from datumseal.tables.cli import add_read_arguments
    read = commands.add_parser("read", help="CSV・xlsx・xls（xlrd が必要）の行を理由つきで検査")
    add_read_arguments(read)
    add_read_seen_arguments(read)
    _json_option(read)
    read.set_defaults(handler=_read, canonical="read")


def register_freeze(commands):
    create = commands.add_parser("freeze", help="ルート内のファイルを JSON 記録に凍結")
    create.add_argument("root", type=Path)
    create.add_argument("--output", required=True, type=Path, help="新規 JSON ファイル（上書き不可）")
    for flag in ("document", "code", "data"):
        create.add_argument(f"--{flag}", action="append", default=[], help="役割の相対パス（繰り返し可）")
    create.add_argument("--ignore", action="append", default=[], help="追加の無視規則（繰り返し可）")
    create.add_argument("--no-default-ignores", action="store_true")
    create.add_argument("--markdown-output", type=Path, help="同じ記録の Markdown 表を新規保存")
    create.add_argument("--asof", help="版を求める日付 YYYY-MM-DD（--ledger と併用）")
    create.add_argument("--ledger", help="凍結ルート内の台帳ファイルまたは記録集フォルダの相対パス")
    create.add_argument("--vintage-series", nargs=2, action="append", default=[], metavar=("STATISTIC", "SERIES"))
    create.add_argument("--base", help="asof に渡す基準（完全一致）")
    _json_option(create)
    create.set_defaults(handler=_freeze, canonical="freeze")


def register_verify(commands):
    for name in ("verify", "compare"):
        check = commands.add_parser(name, help="凍結記録と現在の中身を照合" + ("（非推奨の別名）" if name == "compare" else ""))
        check.add_argument("manifest", type=Path)
        if name == "compare":
            check.add_argument("root", type=Path)
        else:
            check.add_argument("root", type=Path, nargs="?", help="省略時は manifest の親フォルダ")
        check.add_argument("--judgment-code", action="append", help="判定用コードの相対パス（繰り返し可）")
        check.add_argument("--text-normalize", action="store_true", help="CRLF/LF だけの差を別記")
        _json_option(check)
        check.set_defaults(handler=_verify, canonical="verify")


def register_ledger(commands):
    ledger = commands.add_parser("ledger", help="改定台帳の検査")
    _json_option(ledger)
    actions = ledger.add_subparsers(dest="ledger_command", required=True)
    check = actions.add_parser("validate", help="JSON Lines 台帳を検査")
    check.add_argument("ledger", nargs="+")
    check.add_argument("--prefer")
    _json_option(check)
    check.set_defaults(canonical="ledger validate")  # run by datumseal.ledger.pack._adapt (validate_sources)
    latest = actions.add_parser("asof", help="指定日の時点で最新の版を取り出す")
    latest.add_argument("ledger", nargs="+")
    latest.add_argument("--prefer")
    latest.add_argument("--statistic", required=True)
    latest.add_argument("--series", required=True)
    latest.add_argument("--date", required=True)
    latest.add_argument("--base", default=None)
    _json_option(latest)
    latest.set_defaults(handler=_asof, canonical="ledger asof")
    from datumseal.ledger.last_revision import register_last_revision
    register_last_revision(actions)
    from datumseal.ledger.pack import register_pack_inputs
    register_pack_inputs(actions)


# Add a registrar for each future command family (e.g. seen). No placeholder commands.
COMMAND_REGISTRARS = (register_read, register_freeze, register_verify, register_ledger)


def build_parser():
    parser = Parser(prog="datumseal", description="表の検査・凍結と照合・改定台帳")
    _json_option(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    for register in COMMAND_REGISTRARS:
        register(commands)
    register_seen(commands)
    render = commands.add_parser("markdown", help="既存の凍結記録を Markdown 表へ（互換機能）")
    render.add_argument("manifest", type=Path)
    render.add_argument("--output", type=Path)
    _json_option(render)
    render.set_defaults(handler=_markdown, canonical="markdown")
    register_schemas(commands)
    register_output_arguments(parser)
    return parser


def _read(args):
    from datumseal.tables.cli import build_report
    value, _ = build_report(args)
    if args.record_seen is not None:
        args._output_request.seen_recorded = False
        args._output_request.seen_recorded = record_read(args, value)
    return value, None


def _freeze(args):
    guard = _scan_output_guard(args)
    outputs = [args.output] + ([args.markdown_output] if args.markdown_output else [])
    for output in outputs:
        if output.exists() or output.is_symlink():
            raise FileExistsError()
        if not output.parent.is_dir():
            raise ManifestError("凍結記録の出力先の親フォルダがありません")
    if args.markdown_output and os.path.abspath(args.output) == os.path.abspath(args.markdown_output):
        raise ManifestError("JSON と Markdown には別々の新規出力先が必要です")
    internal = [rel for output in outputs + result_paths(args) if (rel := _inside(output, args.root))]
    manifest = freeze(args.root, documents=args.document, code=args.code, data=args.data,
                      exclude=internal, ignore=args.ignore,
                      asof=args.asof, ledger=args.ledger, vintage_series=args.vintage_series, base=args.base,
                      default_ignores=not args.no_default_ignores, **guard)
    args._output_request.replace_allowed = True
    if args.markdown_output:
        markdown = manifest_markdown(manifest)
        _check_record_size(markdown)
    write_manifest(manifest, args.output)
    args._output_request.record_created = True
    if args.markdown_output:
        try:
            _write_record(args.markdown_output, markdown)
        except OSError:
            print("JSON の凍結記録は保存済みです。Markdown の保存に失敗しました。", file=sys.stderr)
            args._output_request.freeze_reported = True
            raise
    return manifest, f"凍結しました: {len(manifest['files'])} 件\n記録 SHA-256: {manifest['manifest_sha256']}"


def _verify(args):
    if args.command == "compare":
        print("非推奨: compare は verify を使用してください。", file=sys.stderr)
    root = args.root if args.root is not None else args.manifest.parent
    guard = _scan_output_guard(args)
    manifest = load_manifest(args.manifest)
    internal = _inside(args.manifest, root)
    report = compare(manifest, root, judgment_code=args.judgment_code,
                     exclude=[internal] if internal else [], text_normalize=args.text_normalize,
                     **guard)
    args._output_request.replace_allowed = True
    return report, _human_report(report)


def _scan_output_guard(args):
    output = args._output_request
    if output.path is None or not output.force:
        return {}
    # Until the inventory is known, even an error result must not replace a file.
    output.replace_allowed = False
    return {"_protect_file": output.protect}


def _asof(args):
    value = asof(args.ledger, args.statistic, args.series, args.date, base=args.base, prefer=args.prefer)
    if value.get("found"):
        row = value["selected"]
        human = f"最新版: {row['vintage_id']}（公表日 {row['release_date']}、順番 {row['release_seq']}）"
    else:
        human = "\n".join(item["reason"] for item in value["findings"])
    return value, human


def _markdown(args):
    manifest = load_manifest(args.manifest)
    text = manifest_markdown(manifest)
    if args.output:
        write_markdown(manifest, args.output)
        args._output_request.record_created = True
    value = dict(envelope("markdown_result", "markdown"), markdown=text)
    return value, "" if args.output else text.rstrip("\n")


def _error(command, code, reason, issue_code):
    return dict(envelope("command_error", command, code,
                         [finding("stop", issue_code, reason, command)]), error=reason)


def _command_hint(argv):
    """Keep the attempted command in reports even when parsing fails."""
    tokens = [token for token in argv if token != "--json"]
    if tokens and tokens[0] in ("read", "freeze", "verify", "markdown", "compare"):
        return "verify" if tokens[0] == "compare" else tokens[0]
    if len(tokens) >= 2 and tokens[0] == "ledger" and tokens[1] in ("validate", "asof"):
        return "ledger " + tokens[1]
    return "datumseal"


def _report_output_failure(recorded, original_error=None, *, saved=False, frozen=False, code=2):
    message = "結果の表示・保存を完了できませんでした。"
    if saved:
        message = "結果は保存済みです。表示だけ失敗しました。"
    if original_error:
        _warn_seen(original_error)
    if frozen:
        _warn_seen("JSON の凍結記録は保存済みです。")
    if recorded is None:
        _warn_seen(message)
    elif recorded:
        _warn_seen("記録済みです。" + message + "同じ操作を再実行せず、seen list で確認してください")
    else:
        _warn_seen("今回の既見記録は未確定です。" + message)
    # A failed buffered stdout write can throw again at interpreter shutdown,
    # changing the exit status after we acknowledged the committed update.
    if sys.stdout is not None and sys.stdout is sys.__stdout__:
        try:
            sys.stdout.flush()
        except OSError:
            try:
                with open(os.devnull, "wb") as sink:
                    os.dup2(sink.fileno(), sys.stdout.fileno())
            except (OSError, ValueError):
                pass
        except ValueError:
            pass
    return 3 if code == 3 else 2


def main(argv=None):
    if sys.stderr is None:
        from contextlib import redirect_stderr
        from io import StringIO
        with redirect_stderr(StringIO()):
            return _main(argv)
    return _main(argv)


def _main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["--version"]:
        from .version import TOOL_VERSION
        print(TOOL_VERSION)
        return 0
    json_requested = "--json" in argv
    command = _command_hint(argv)
    default_json = False
    serialized = None
    output = None
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        command = args.canonical
        default_json = command == "read"
        json_requested = getattr(args, "json", False)
        output = OutputRequest.from_args(args)
        output.prepare(args)
        args._output_request = output
        token = active_output.set(output if output.force else None)
        try:
            value, human = args.handler(args)
        finally:
            active_output.reset(token)
        validate_contract(value, value["type"])
        # ASCII escapes preserve cells/reasons while also supporting ASCII stdout.
        # Serialization failures belong to the same C1 exception boundary.
        if json_requested or default_json:
            serialized = json.dumps(value, ensure_ascii=True, allow_nan=False)
    except Exception as error:
        if output is not None and output.seen_recorded:
            return _report_output_failure(True)
        if isinstance(error, (UsageError, OutputUsageError)):
            value = _error(command, 2, str(error), "usage_error")
        elif isinstance(error, ManifestStopped):
            value = _error(command, 1, str(error), "input_stopped")
        elif isinstance(error, (ManifestError, OSError)):
            # An OSError can contain absolute paths.
            reason = str(error) if isinstance(error, ManifestError) else "入力または出力を読み書きできません"
            if isinstance(error, FileExistsError):
                reason = "出力先が既に存在します。別の新規ファイルを指定してください"
            value = _error(command, 2, reason, "invalid_input")
        else:
            value = _error(command, 3, "内部の失敗により処理を停止しました", "internal_error")
        human = None
    output = output if output is not None else recover_output_request(argv)
    try:
        if output.active:
            exit_code = emit_output(output, value, json_requested=json_requested)
        else:
            exit_code = value["exit_code"]
            if json_requested or default_json:
                print(serialized if serialized is not None else json.dumps(value, ensure_ascii=True, allow_nan=False))
            elif value["type"] == "command_error":
                print("エラー: " + value["error"], file=sys.stderr)
                output.reason_reported = True
            elif human:
                print(human)
        if sys.stdout is not None:
            sys.stdout.flush()
    except Exception as error:
        if output.seen_recorded is None and not isinstance(error, (OSError, ValueError)):
            raise
        return _report_output_failure(
            output.seen_recorded, None if output.reason_reported else _stop_reason(value), saved=output.result_saved,
            frozen=command == "freeze" and output.record_created and not output.freeze_reported,
            code=value["exit_code"])
    return exit_code
