"""Presentation copies of C0 results; no new result or schema type."""
import argparse
import csv
from contextvars import ContextVar
from dataclasses import dataclass, field
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unicodedata


# Types that commands emit. An allowlist: files a user writes (revision_record,
# record_pack) must never be taken for an earlier result.
_RESULT_TYPES = ("verify_result", "rejected_rows", "asof_result", "ledger_result",
                 "last_revision_result", "command_error", "markdown_result",
                 "schemas_result", "seen_log", "manifest")
_NOT_REPLACED = "出力先の既存ファイルは置き換えていません（今回の結果ではありません）"


# Carries CLI output protection into nested pack reads, including freeze.
active_output = ContextVar("active_output", default=None)


class OutputUsageError(ValueError):
    """Invalid combinations of common presentation options."""


def register_output_arguments(parser):
    """Allow common options at the root, family and operation levels."""
    parser.add_argument("--out", type=Path, default=argparse.SUPPRESS,
                        help="結果の保存先（既存ファイルは --force が必要）")
    parser.add_argument("--format", choices=("json", "csv"), default=argparse.SUPPRESS,
                        help="JSON または C0 findings だけの UTF-8 CSV")
    parser.add_argument("--force", action="store_true", default=argparse.SUPPRESS,
                        help="--out の既存ファイルを置き換える")
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                register_output_arguments(child)


def _inside_folder(path, folder):
    """True when path's directory entry is below folder, also through links."""
    for parent in (path.parent.resolve() / path.name).parents:
        try:
            if parent.samefile(folder):
                return True
        except OSError:
            continue
    return False


def _input_folders(args):
    """Folders whose every file may be an input of this command."""
    canonical = getattr(args, "canonical", None) or ""
    if canonical == "verify":
        return [args.root if args.root is not None else args.manifest.parent]
    if canonical == "freeze":
        return [args.root]
    if canonical.startswith("ledger "):
        return [Path(item) for item in args.ledger if Path(item).is_dir()]
    return []


def _is_result_copy(path, command):
    """True only for bytes exactly as serialize_result() writes them."""
    try:
        if path.is_symlink() or not path.is_file():
            return False
        text = path.read_bytes().decode("utf-8")
        if text.startswith("level,code,reason,where\r\n"):
            rows = list(csv.DictReader(io.StringIO(text, newline="")))
            return (all(row["level"] in ("stop", "continue") for row in rows)
                    and serialize_result({"findings": rows}, "csv") == text)
        value = json.loads(text)
        kind = value["type"]
        # A saved freeze record may have been copied here; only freeze replaces one.
        if kind not in _RESULT_TYPES or (kind == "manifest" and command != "freeze"):
            return False
        if kind == "seen_log" and value.get("kind") != "result":
            return False
        return "exit_code" in value and serialize_result(value, "json") == text
    except (OSError, ValueError, KeyError, TypeError, RecursionError, csv.Error):
        return False


def _stop_reason(value):
    if value.get("error"):
        return value["error"]
    reasons = [item["reason"] for item in value.get("findings", ()) if item["level"] == "stop"]
    return " / ".join(list(dict.fromkeys(reasons))[:3])


def _same_path(left, right):
    if left.resolve() == right.resolve():
        return True
    try:
        return left.samefile(right)
    except OSError:
        return False


def _record_name(path):
    return unicodedata.normalize("NFC", path.name).casefold()


class _OutputCollision(Exception):
    pass


@dataclass
class OutputRequest:
    path: Path | None = None
    format: str | None = None
    force: bool = False
    ready: bool = False
    replace_allowed: bool = True
    seen_recorded: bool | None = None
    in_input_folder: bool = False
    record_created: bool = False
    protected: list[Path] = field(default_factory=list)

    @classmethod
    def from_args(cls, args):
        return cls(getattr(args, "out", None), getattr(args, "format", None),
                   getattr(args, "force", False))

    def prepare(self, args):
        if self.format == "csv" and getattr(args, "json", False):
            raise OutputUsageError("--format csv と --json は併用できません")
        if self.force and self.path is None:
            raise OutputUsageError("--force には --out が必要です")
        if self.path is not None:
            if not self.path.parent.is_dir():
                raise OutputUsageError("出力先の親フォルダがありません。先に用意してください")
            if self.path.is_dir():
                raise OutputUsageError("出力先にはフォルダでなくファイルを指定してください")
            if not self.force and (self.path.exists() or self.path.is_symlink()):
                raise OutputUsageError("出力先が既に存在します。別の出力先か --force を指定してください")
            # --force applies to the presentation copy only, never its inputs or
            # artifacts written by the command itself (including hard links).
            for name in ("input", "manifest", "ledger", "log", "manual_input",
                         "output", "markdown_output", "record_seen"):
                other = getattr(args, name, None)
                if name == "ledger" and other is not None:
                    sources = [args.root / other] if args.canonical == "freeze" else other
                    for source in sources:
                        source = Path(source)
                        self.protect(source)
                        if source.is_dir():
                            from .ledger.pack import _FILES
                            for filename in _FILES:
                                self.protect(source / filename)
                elif isinstance(other, (str, Path)):
                    record = name in ("output", "markdown_output", "record_seen") or (
                        name == "log" and args.canonical == "seen add")
                    self.protect(Path(other), record=record)
            self.in_input_folder = any(_inside_folder(self.path, folder) for folder in _input_folders(args))
            if (self.force and self.in_input_folder and (self.path.exists() or self.path.is_symlink())
                    and not _is_result_copy(self.path, "freeze")):  # any of our copies
                raise OutputUsageError("結果の保存先が入力フォルダの中の既存ファイルです。フォルダの外を指定してください")
        self.ready = True

    def protect(self, path, *, record=False):
        if self.force:
            self.protected.append(path)
        if _same_path(self.path, path) or (
                record and _record_name(self.path) == _record_name(path)
                and _same_path(self.path.parent, path.parent)):
            self.ready = False
            if self.in_input_folder:
                raise OutputUsageError("結果の保存先が入力フォルダの中にあるため置き換えられません。フォルダの外を指定してください")
            raise OutputUsageError("結果の保存先には入力・記録先と別のファイルが必要です")

    @property
    def active(self):
        return self.path is not None or self.format is not None or self.force


def result_paths(args):
    """The presentation copy is also an output when freezing inside the root."""
    return [args.out] if getattr(args, "out", None) is not None else []


def recover_output_request(argv):
    """Retain an explicit destination even if operation argument parsing fails."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--format", choices=("json", "csv"))
    parser.add_argument("--force", action="store_true")
    try:
        args, _ = parser.parse_known_args(argv)
    except argparse.ArgumentError:
        return OutputRequest()
    request = OutputRequest.from_args(args)
    # With an invalid operation we cannot identify and protect all its inputs.
    # Preserve existing files even with --force; only publish to a new path.
    request.force = False
    try:
        # Syntax errors still get a C0 file when its destination is usable.
        request.prepare(args)
    except (OutputUsageError, OSError, ValueError):
        pass
    return request


def serialize_result(value, format):
    if format != "csv":
        return json.dumps(value, ensure_ascii=True, allow_nan=False) + "\n"
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=("level", "code", "reason", "where"),
                            lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({name: item[name] for name in writer.fieldnames}
                     for item in value["findings"])
    return stream.getvalue()


def atomic_write(path, text, force, *, cleanup_notice=None, protected=()):
    """Publish a complete sibling temp file; link provides no-clobber semantics."""
    temporary = None
    published = False
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                         dir=path.parent, prefix=".datumseal-",
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if force:
            if any(_same_path(path, other) for other in protected):
                raise _OutputCollision
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
        published = True
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as error:
                if cleanup_notice is None:
                    error.published = published
                    raise
                cleanup_notice(temporary.name)


def _print_kept(path):
    if path.is_file() or path.is_symlink():
        print(_NOT_REPLACED, file=sys.stderr)


def emit_output(request, value, *, json_requested=False):
    """Emit only opted-in presentation; return the actual process exit status."""
    if request.path is not None and not request.ready:
        print("エラー: " + value.get("error", "出力先を利用できません"), file=sys.stderr)
        _print_kept(request.path)
        return value["exit_code"]
    # A conflicting --json request gets the canonical usage-error JSON.
    format = "json" if request.format == "csv" and json_requested and not request.ready else request.format
    written = False
    try:
        rendered = serialize_result(value, format)
        if request.path is not None:
            cleanup = {}
            if request.seen_recorded is not None:
                from .seen import _warn_seen_cleanup

                def notice(name):
                    _warn_seen_cleanup(
                        request.seen_recorded,
                        f"結果出力先の親フォルダに今回の一時出力 {name} が残っている可能性があります。"
                        "管理担当は名前・所有者・種類を内容を開かずに確認してください。",
                    )

                cleanup["cleanup_notice"] = notice
            replace = request.force and request.replace_allowed
            if request.force and not replace:
                # The run stopped before the inputs were listed. Outside the input
                # folders only an earlier result may go; inside, it could be an input.
                replace = not request.in_input_folder and _is_result_copy(request.path, value["command"])
            stopped = value["type"] == "command_error" or not request.replace_allowed
            reason = _stop_reason(value) if value["exit_code"] and stopped else ""
            try:
                atomic_write(request.path, rendered, replace, protected=request.protected, **cleanup)
                written = True
            except _OutputCollision:
                recorded = "記録済みです。" if request.record_created or request.seen_recorded else ""
                print("エラー: 結果の保存先には入力・記録先と別のファイルが必要です。"
                      + recorded + "結果は保存していません", file=sys.stderr)
                return 2
            except FileExistsError:
                if not request.force or replace:
                    raise
                print("エラー: " + (reason or "処理を停止しました"), file=sys.stderr)
                _print_kept(request.path)
                return value["exit_code"] or 2
            if reason:
                print("エラー: " + reason, file=sys.stderr)
            # Escape control characters to keep the acknowledgement one line.
            display = str(request.path).replace("\r", "\\r").replace("\n", "\\n")
            display = "".join(f"\\x{ord(c):02x}" if unicodedata.category(c) == "Cc" else c
                              for c in display)
            print(display)
        else:
            sys.stdout.write(rendered)
    except (OSError, UnicodeError) as error:
        if getattr(error, "published", False):
            print("エラー: 結果は保存しましたが、一時ファイルを片付けられませんでした。"
                  "出力先の親フォルダを確認してください", file=sys.stderr)
            return 2
        if request.path is not None and not written:
            _print_kept(request.path)
        if request.seen_recorded is not None:
            raise
        print("エラー: 結果を保存・出力できません。出力先と書込み権限を確認してください", file=sys.stderr)
        return 2
    return value["exit_code"]
