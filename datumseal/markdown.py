"""Human-readable, deterministic rendering of an already sealed manifest."""
import html
from pathlib import Path

from .manifest import validate_manifest, _path_key


def _cell(value):
    text = html.escape(str(value), quote=True)
    for char in "|`*_[]()!\\~":
        text = text.replace(char, f"&#{ord(char)};")
    return text.replace("\r", "&#13;").replace("\n", "<br>")


def manifest_markdown(manifest):
    """Validate first; retain raw digests, scope rules, and all inventory rows."""
    validate_manifest(manifest)
    lines = ["# 凍結記録", "", "| 項目 | 値 |", "| --- | --- |"]
    for field in ("schema_version", "tool_version", "created_at", "hash_algorithm", "manifest_sha256"):
        lines.append(f"| {field} | {_cell(manifest.get(field, '未記録（旧形式）'))} |")
    lines.extend(["", "## 無視・除外", ""])
    for field, title in (("ignore_rules", "無視規則"), ("excluded_paths", "記録ファイルの除外")):
        lines.append(f"{title}:")
        values = manifest.get(field, [])
        # Inline HTML prevents a rule like '# title' or '---' from becoming
        # a block inside the list. Values are escaped before the wrapper.
        lines.extend([f"- <code>{_cell(v)}</code>" for v in values] or ["- なし"])
        lines.append("")
    lines.extend(["## ファイル", "", "| 相対パス | 役割 | バイト数 | SHA-256（元のバイト） | SHA-256（CRLF→LF） |",
                  "| --- | --- | ---: | --- | --- |"])
    text_hashes = {_path_key(f["path"]): f["sha256"] for f in manifest.get("text_hashes", [])}
    for entry in sorted(manifest["files"], key=lambda f: f["path"]):
        cells = [entry["path"], entry["role"], entry["size"], entry["sha256"],
                 text_hashes.get(_path_key(entry["path"]), "対象外・未記録")]
        lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    lines.extend(["", "自己ハッシュは破損の検出用です。署名・第三者の時刻証明ではありません。", ""])
    return "\n".join(lines)


def write_markdown(manifest, path):
    text = manifest_markdown(manifest)
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
