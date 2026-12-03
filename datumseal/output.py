"""Presentation copies of C0 results; no new result or schema type."""
import argparse
import csv
from contextvars import ContextVar
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import sys
import tempfile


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


def _same_path(left, right):
    if left.resolve() == right.resolve():
        return True
    try:
        return left.samefile(right)
    except OSError:
        return False


@dataclass
class OutputRequest:
    path: Path | None = None
    format: str | None = None
    force: bool = False
    ready: bool = False
    replace_allowed: bool = True
    seen_recorded: bool | None = None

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
                    self.protect(Path(other))
        self.ready = True

    def protect(self, path):
        if _same_path(self.path, path):
            self.ready = False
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


def atomic_write(path, text, force, *, cleanup_notice=None):
    """Publish a complete sibling temp file; link provides no-clobber semantics."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                         dir=path.parent, prefix=".datumseal-",
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if force:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                if cleanup_notice is None:
                    raise
                cleanup_notice(temporary.name)


def emit_output(request, value, *, json_requested=False):
    """Emit only opted-in presentation; return the actual process exit status."""
    if request.path is not None and not request.ready:
        print("エラー: " + value.get("error", "出力先を利用できません"), file=sys.stderr)
        return value["exit_code"]
    # A conflicting --json request gets the canonical usage-error JSON.
    format = "json" if request.format == "csv" and json_requested and not request.ready else request.format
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
            try:
                atomic_write(request.path, rendered, request.force and request.replace_allowed, **cleanup)
            except FileExistsError:
                if not request.force or request.replace_allowed:
                    raise
                print("エラー: " + value.get("error", "既存の出力先を保護しました"), file=sys.stderr)
                return value["exit_code"] or 2
            # Escape control characters to keep the acknowledgement one line.
            display = str(request.path).replace("\r", "\\r").replace("\n", "\\n")
            print(display)
        else:
            sys.stdout.write(rendered)
    except (OSError, UnicodeError):
        if request.seen_recorded is not None:
            raise
        print("エラー: 結果を保存・出力できません。出力先と書込み権限を確認してください", file=sys.stderr)
        return 2
    return value["exit_code"]
