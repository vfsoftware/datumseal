"""Deterministic content-first inventory and judgment-code comparison."""
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .manifest import ManifestError, _path_key, _unique_paths, scan, select, validate_manifest
from .contracts import validate_contract
from .envelope import envelope, finding


def _identity(entry):
    return entry["sha256"], entry["size"]


def _check_code(frozen, current, selectors):
    if selectors is None:
        return {"status": "not_checked", "files": [], "missing": [], "unexpected": []}
    selected = select(current, selectors)
    expected = [f for f in frozen if f["role"] == "code"]
    actual = [f for f in current if f["path"] in selected]
    # Reserve exact content matches; multiplicity matters for copied code files.
    available = Counter(_identity(f) for f in actual)
    missing = []
    for entry in expected:
        key = _identity(entry)
        if available[key]:
            available[key] -= 1
        else:
            missing.append(entry)
    wanted = Counter(_identity(f) for f in expected)
    unexpected = []
    for entry in actual:
        key = _identity(entry)
        if wanted[key]:
            wanted[key] -= 1
        else:
            unexpected.append(entry)
    status = "match" if not missing and not unexpected else "mismatch"
    if not expected:
        status = "no_frozen_code"
    return {"status": status, "files": actual, "missing": missing, "unexpected": unexpected}


def compare(manifest, root, *, judgment_code=None, exclude=(), text_normalize=False,
            capture_paths=(), captured_bytes=None, _protect_file=None):
    """Compare contents before paths; never execute the selected judgment code.

    ``exclude`` can name the current manifest file if it was relocated inside root.
    The effective exclusions are returned, so scope changes remain visible.
    Optionally fill ``captured_bytes`` with the raw bytes hashed for
    ``capture_paths`` (root-relative POSIX paths, matched using Unicode keys).
    Only scanned files are captured; callers must check the comparison before
    trusting them. Captured bytes are kept separate from the report.
    """
    validate_manifest(manifest)
    if text_normalize and manifest["schema_version"] < 3:
        raise ManifestError("この記録には改行照合用ハッシュがありません。v3 で再凍結してください")
    excluded = _unique_paths([*manifest["excluded_paths"], *exclude])
    patterns = manifest.get("ignore_rules", [])
    text_hashes = []
    capture_options = {} if captured_bytes is None else {
        "capture_paths": capture_paths, "captured_bytes": captured_bytes}
    if _protect_file is not None:
        capture_options['_protect_file'] = _protect_file
    current = scan(root, excluded, ignore=patterns, text_hashes=text_hashes, **capture_options)
    old = {_path_key(f["path"]): f for f in manifest["files"]}
    new = {_path_key(f["path"]): f for f in current}
    report = {key: [] for key in ("unchanged", "moved", "modified", "added", "removed")}
    old_counts = Counter(_identity(f) for f in manifest["files"])
    new_counts = Counter(_identity(f) for f in current)
    report["content_matches"] = old_counts == new_counts
    report["paths_match"] = old.keys() == new.keys() and all(
        _identity(old[p]) == _identity(new[p]) for p in old)
    # A pack's edition belongs to the four files at the frozen location.
    # A move elsewhere in the study still permits a content-only match.
    ledger = manifest.get("vintages", {}).get("ledger", {})
    if report["content_matches"] and ledger.get("kind") == "pack":
        from .ledger.pack import _FILES
        folder = _path_key(ledger["path"]).rsplit("/", 1)[0]
        for name in _FILES:
            key = folder + "/" + name
            if key not in old or key not in new or _identity(old[key]) != _identity(new[key]):
                report["content_matches"] = False
                break
    report["text_normalize"] = text_normalize
    report["text_normalized"] = []
    report["warnings"] = []
    report["ambiguous_moves"] = []
    reason = "同じ中身のファイルが複数あり、どれが動いたか決められないため候補を残します"
    for key in sorted(old_counts.keys() | new_counts.keys()):
        if old_counts[key] > 1 or new_counts[key] > 1:
            report["warnings"].append({
                "code": "duplicate_content", "reason": reason,
                "sha256": key[0], "size": key[1],
                "frozen_paths": sorted(f["path"] for f in manifest["files"] if _identity(f) == key),
                "current_paths": sorted(f["path"] for f in current if _identity(f) == key),
            })
    report["unicode_normalizations"] = [
        {"frozen_path": old[key]["path"], "path": new[key]["path"]}
        for key in sorted(old.keys() & new.keys()) if old[key]["path"] != new[key]["path"]
    ]
    for path in sorted(old.keys() & new.keys()):
        if _identity(old[path]) == _identity(new[path]):
            report["unchanged"].append(old.pop(path))
            new.pop(path)
    old_groups, new_groups = defaultdict(list), defaultdict(list)
    for path, entry in sorted(old.items()):
        old_groups[_identity(entry)].append(path)
    for path, entry in sorted(new.items()):
        new_groups[_identity(entry)].append(path)
    for key in sorted(old_groups.keys() & new_groups.keys()):
        if old_counts[key] > 1 or new_counts[key] > 1:
            report["ambiguous_moves"].append({
                "sha256": key[0], "size": key[1], "reason": reason,
                "frozen_paths": sorted(old[p]["path"] for p in old_groups[key]),
                "current_paths": sorted(new[p]["path"] for p in new_groups[key]),
            })
            for p in old_groups[key]:
                old.pop(p)
            for p in new_groups[key]:
                new.pop(p)
            continue
        for before, after in zip(old_groups[key], new_groups[key]):
            entry = old.pop(before)
            report["moved"].append({**entry, "old_path": entry["path"], "path": new.pop(after)["path"]})
    old_text = {_path_key(f["path"]): f["sha256"] for f in manifest.get("text_hashes", [])}
    new_text = {_path_key(f["path"]): f["sha256"] for f in text_hashes}
    for path in sorted(old.keys() & new.keys()):
        category = "modified"
        if text_normalize and path in old_text and path in new_text and old_text[path] == new_text[path]:
            category = "text_normalized"
        report[category].append({"path": new[path]["path"], "before": old.pop(path), "after": new.pop(path)})
    report["removed"] = [old[p] for p in sorted(old)]
    report["added"] = [new[p] for p in sorted(new)]
    report["moved"].sort(key=lambda f: (f["old_path"], f["path"]))
    report["judgment_code"] = _check_code(manifest["files"], current, judgment_code)
    report["manifest_sha256"] = manifest["manifest_sha256"]
    report["excluded_paths"] = excluded
    report["ignore_rules"] = patterns
    report["created_at"] = datetime.now(timezone.utc).isoformat()
    code = 0 if report["content_matches"] and report["judgment_code"]["status"] in ("match", "not_checked") else 1
    findings = [finding("continue", w["code"], w["reason"], "files") for w in report["warnings"]]
    from .vintages import compare_ledger
    ledger_findings = compare_ledger(manifest, current)
    if ledger_findings:
        findings.extend(ledger_findings)
        report["content_matches"] = False
        code = 1
    if not report["content_matches"]:
        findings.append(finding("stop", "content_difference", "凍結した内容との差があります", "files"))
    if report["judgment_code"]["status"] in ("mismatch", "no_frozen_code"):
        findings.append(finding("stop", "judgment_code_" + report["judgment_code"]["status"],
                                "判定用コードが一致しないか凍結時コードがありません", "judgment_code"))
    report.update(envelope("verify_result", "verify", code, findings))
    validate_contract(report, "verify_result")
    return report
