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
import secrets
import stat
import unicodedata

from ._directory import OUTPUT_OPS, require_directory_ops


MAX_BYTES = 64 * 1024 * 1024  # Same input limit as seen logs and tables.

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


def _is_result_copy(name, command, parent=None):
    """Check only a bounded, regular file in the publication directory."""
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return False
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(info, os.fstat(fd)):
                return False
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return False
        text = raw.decode("utf-8")
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not os.path.samestat(info, current) or info.st_ctime_ns != current.st_ctime_ns:
            return False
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
        if kind == "manifest":
            from .manifest import validate_manifest
            validate_manifest(value)
        else:
            from .seen_contracts import validate_contract
            validate_contract(value, kind)
        return "exit_code" in value and serialize_result(value, "json") == text
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError, csv.Error):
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
    freeze_reported: bool = False
    reason_reported: bool = False
    result_saved: bool = False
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


def atomic_write(path, text, force, *, cleanup_notice=None, protected=(), prior_command=None):
    """Pin the parent through publication and cleanup."""
    require_directory_ops(OUTPUT_OPS)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    published = False
    try:
        name = ".datumseal-" + secrets.token_hex(16)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
        replace = force
        try:
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="", closefd=False) as stream:
                    stream.write(text)
                    stream.flush()
                    os.fsync(fd)
                if prior_command is not None:
                    replace = _is_result_copy(path.name, prior_command, parent)
                if replace and any(_same_path(path, other) for other in protected):
                    raise _OutputCollision
                staged = os.fstat(fd)
                if (staged.st_nlink != 1 or not os.path.samestat(
                        staged, os.stat(name, dir_fd=parent, follow_symlinks=False))):
                    raise OSError("temporary result changed")
                if replace:
                    os.replace(name, path.name, src_dir_fd=parent, dst_dir_fd=parent)
                else:
                    os.link(name, path.name, src_dir_fd=parent, dst_dir_fd=parent,
                            follow_symlinks=False)
                published = True
            finally:
                if not (published and replace):
                    try:
                        named = os.stat(name, dir_fd=parent, follow_symlinks=False)
                        if os.path.samestat(named, os.fstat(fd)):
                            os.unlink(name, dir_fd=parent)
                    except FileNotFoundError:
                        pass
                    except OSError as error:
                        if cleanup_notice is None:
                            raise
                        cleanup_notice(name)
        finally:
            os.close(fd)
    except OSError as error:
        error.published = published
        raise
    finally:
        try:
            os.close(parent)
        except OSError as error:
            error.published = published
            raise


def _print_kept(path):
    if path.is_file() or path.is_symlink():
        print(_NOT_REPLACED, file=sys.stderr)


def _save_failure_code(request, value):
    reason = _stop_reason(value)
    if reason and not request.reason_reported:
        print("エラー: " + reason, file=sys.stderr)
    if value["command"] == "freeze" and request.record_created and not request.freeze_reported:
        print("JSON の凍結記録は保存済みです。", file=sys.stderr)
    return 3 if value["exit_code"] == 3 else 2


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
                if not request.in_input_folder:
                    cleanup["prior_command"] = value["command"]
            stopped = value["type"] == "command_error" or not request.replace_allowed
            reason = _stop_reason(value) if value["exit_code"] and stopped else ""
            try:
                atomic_write(request.path, rendered, replace, protected=request.protected, **cleanup)
                written = True
                request.result_saved = True
            except _OutputCollision:
                recorded = "記録済みです。" if request.record_created or request.seen_recorded else ""
                print("エラー: 結果の保存先には入力・記録先と別のファイルが必要です。"
                      + recorded + "結果は保存していません", file=sys.stderr)
                return _save_failure_code(request, value)
            except FileExistsError:
                if not request.force or replace:
                    raise
                if value["exit_code"] == 3:
                    _print_kept(request.path)
                    return _save_failure_code(request, value)
                print("エラー: " + (reason or "処理を停止しました"), file=sys.stderr)
                _print_kept(request.path)
                # Input-folder protection skips prior-result detection. Never
                # mask an internal failure with a destination error either.
                if request.in_input_folder:
                    return value["exit_code"] or 2
                return 2
            if reason:
                print("エラー: " + reason, file=sys.stderr)
                request.reason_reported = True
            # Escape control characters to keep the acknowledgement one line.
            display = str(request.path).replace("\r", "\\r").replace("\n", "\\n")
            display = "".join(f"\\x{ord(c):02x}" if unicodedata.category(c) == "Cc" else c
                              for c in display)
            print(display)
        elif sys.stdout is not None:
            sys.stdout.write(rendered)
    except (OSError, UnicodeError) as error:
        if written or request.path is None:
            raise
        if getattr(error, "published", False):
            print("エラー: 結果は保存しましたが、保存後の後処理に失敗しました。"
                  "出力先の親フォルダを確認してください", file=sys.stderr)
            return _save_failure_code(request, value)
        if request.path is not None and not written:
            _print_kept(request.path)
        if request.seen_recorded is not None:
            raise
        print("エラー: 結果を保存・出力できません。出力先と書込み権限を確認してください", file=sys.stderr)
        return _save_failure_code(request, value)
    return value["exit_code"]
