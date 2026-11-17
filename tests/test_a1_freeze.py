"""A1 contract tests; every input is generated inside this workspace."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from datumseal import (
    ManifestError, compare, freeze, load_manifest, write_manifest,
)


class WorkspaceCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "study"
        self.root.mkdir()

    def put(self, name, content=b"abc"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path


class FreezeTests(WorkspaceCase):
    def test_freeze_records_bytes_roles_and_portable_paths(self):
        self.put("規則.md")
        self.put("src/judge.py", b"pass\n")
        self.put("data/tiny.csv", b"a\n1\n")
        manifest = freeze(self.root, documents=["規則.md"], code=["src"], data=["data"])
        entries = {f["path"]: f for f in manifest["files"]}
        self.assertEqual(entries["規則.md"], {
            "path": "規則.md", "role": "document", "size": 3,
            "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        })
        self.assertEqual(entries["src/judge.py"]["role"], "code")
        self.assertEqual(entries["data/tiny.csv"]["role"], "data")
        self.assertNotIn(str(self.root), json.dumps(manifest))
        self.assertEqual(manifest["hash_algorithm"], "sha256")
        self.assertEqual(len(manifest["manifest_sha256"]), 64)

    def test_roundtrip_and_no_overwrite(self):
        self.put("plan.md")
        manifest = freeze(self.root)
        path = self.base / "registration.json"
        write_manifest(manifest, path)
        self.assertEqual(load_manifest(path), manifest)
        original = path.read_bytes()
        with self.assertRaises(FileExistsError):
            write_manifest(manifest, path)
        self.assertEqual(path.read_bytes(), original)

    def test_internal_manifest_can_be_excluded_without_hiding_other_files(self):
        self.put("plan.md")
        manifest = freeze(self.root, exclude=["registration.json"])
        path = self.root / "registration.json"
        write_manifest(manifest, path)
        self.assertTrue(compare(load_manifest(path), self.root)["content_matches"])
        self.put("new.txt")
        self.assertEqual([x["path"] for x in compare(manifest, self.root)["added"]], ["new.txt"])

    def test_symlinks_and_special_files_are_rejected(self):
        target = self.base / "outside.txt"
        target.write_text("synthetic outside input", encoding="utf-8")
        (self.root / "link").symlink_to(target)
        with self.assertRaises(ManifestError):
            freeze(self.root)

    def test_excluded_record_name_cannot_hide_added_directory_contents(self):
        self.put("plan.md")
        manifest = freeze(self.root, exclude=["registration.json"])
        self.put("registration.json/new.txt", b"added")
        report = compare(manifest, self.root)
        self.assertFalse(report["content_matches"])
        self.assertEqual([f["path"] for f in report["added"]], ["registration.json/new.txt"])

    def test_excluded_path_cannot_hide_a_symlink_or_fifo(self):
        self.put("plan.md")
        target = self.base / "outside"
        target.write_bytes(b"synthetic")
        link = self.root / "registration.json"
        link.symlink_to(target)
        with self.assertRaises(ManifestError):
            freeze(self.root, exclude=["registration.json"])
        link.unlink()
        os.mkfifo(link)
        with self.assertRaises(ManifestError):
            freeze(self.root, exclude=["registration.json"])

    def test_manifest_with_unpaired_surrogate_is_rejected_cleanly(self):
        self.put("plan.md")
        manifest = freeze(self.root)
        manifest["files"][0]["path"] = "invalid-\ud800"
        with self.assertRaises(ManifestError):
            compare(manifest, self.root)

    def test_directory_replacement_cannot_redirect_scan_to_link_target(self):
        self.put("sub/inside.txt")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "outside-only.txt").write_bytes(b"must not be read")
        real_scandir = os.scandir
        calls = 0

        def replace_before_second_scan(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                (self.root / "sub").rename(self.base / "parked")
                (self.root / "sub").symlink_to(outside, target_is_directory=True)
            return real_scandir(path)

        with patch("datumseal.manifest.os.scandir", side_effect=replace_before_second_scan):
            manifest = freeze(self.root)
        self.assertEqual([f["path"] for f in manifest["files"]], ["sub/inside.txt"])
        self.assertEqual(manifest["files"][0]["sha256"],
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_invalid_role_selectors_and_conflicts_are_rejected(self):
        self.put("judge.py")
        for kwargs in ({"code": ["missing.py"]}, {"code": ["../outside"]},
                       {"code": ["judge.py"], "data": ["judge.py"]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ManifestError):
                freeze(self.root, **kwargs)

    def test_empty_inventory_is_rejected(self):
        with self.assertRaises(ManifestError):
            freeze(self.root)

    def test_manifest_rejects_tampering_and_invalid_schema(self):
        self.put("plan.md")
        good = freeze(self.root)
        for mutation in ("sha", "traversal", "duplicate", "version", "size", "role"):
            bad = copy.deepcopy(good)
            if mutation == "sha":
                bad["files"][0]["sha256"] = "0" * 64
            elif mutation == "traversal":
                bad["files"][0]["path"] = "../escape"
            elif mutation == "duplicate":
                bad["files"].append(copy.deepcopy(bad["files"][0]))
            elif mutation == "version":
                bad["schema_version"] = 999
            elif mutation == "size":
                bad["files"][0]["size"] = -1
            else:
                bad["files"][0]["role"] = "execute"
            if mutation != "sha":
                # Seal malformed fixtures independently: schema checks must work
                # even when an author has recalculated the public digest.
                payload = {k: v for k, v in bad.items() if k != "manifest_sha256"}
                raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":")).encode("utf-8")
                bad["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
            with self.subTest(mutation=mutation), self.assertRaises(ManifestError):
                compare(bad, self.root)
        path = self.base / "bad.json"
        path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
        with self.assertRaises(ManifestError):
            load_manifest(path)


class ComparisonTests(WorkspaceCase):
    def test_all_changes_and_code_identity_in_one_report(self):
        self.put("plan.md", b"plan")
        self.put("src/judge.py", b"pass\n")
        self.put("data.csv", b"old")
        self.put("obsolete.txt", b"gone")
        manifest = freeze(self.root, code=["src"])
        (self.root / "src").rename(self.root / "renamed")
        self.put("data.csv", b"new")
        (self.root / "obsolete.txt").unlink()
        self.put("extra.txt", b"extra")
        report = compare(manifest, self.root, judgment_code=["renamed"])
        self.assertEqual([f["path"] for f in report["unchanged"]], ["plan.md"])
        self.assertEqual([(f["old_path"], f["path"]) for f in report["moved"]],
                         [("src/judge.py", "renamed/judge.py")])
        self.assertEqual([f["path"] for f in report["modified"]], ["data.csv"])
        self.assertEqual([f["path"] for f in report["added"]], ["extra.txt"])
        self.assertEqual([f["path"] for f in report["removed"]], ["obsolete.txt"])
        self.assertFalse(report["content_matches"])
        self.assertEqual(report["judgment_code"]["status"], "match")

    def test_content_priority_detects_swap_instead_of_modifications(self):
        self.put("a", b"A")
        self.put("b", b"B")
        manifest = freeze(self.root)
        self.put("a", b"B")
        self.put("b", b"A")
        report = compare(manifest, self.root)
        self.assertEqual(report["modified"], [])
        self.assertEqual(len(report["moved"]), 2)
        self.assertTrue(report["content_matches"])

    def test_root_move_and_duplicates_keep_multiplicity(self):
        self.put("a")
        self.put("b")
        manifest = freeze(self.root)
        moved_root = self.base / "relocated"
        self.root.rename(moved_root)
        report = compare(manifest, moved_root)
        self.assertEqual(len(report["unchanged"]), 2)
        (moved_root / "b").rename(moved_root / "c")
        (moved_root / "d").write_bytes(b"abc")
        report = compare(manifest, moved_root)
        self.assertEqual([f["path"] for f in report["unchanged"]], ["a"])
        self.assertEqual(report["moved"], [])
        self.assertEqual(report["added"], [])
        self.assertEqual(report["ambiguous_moves"][0]["frozen_paths"], ["b"])
        self.assertEqual(report["ambiguous_moves"][0]["current_paths"], ["c", "d"])
        self.assertFalse(report["content_matches"])

    def test_judgment_code_requires_exact_complete_multiset(self):
        self.put("code/main.py", b"main")
        self.put("code/helper.py", b"helper")
        self.put("unrelated.py", b"other")
        manifest = freeze(self.root, code=["code"])
        for selected, status in ((None, "not_checked"), (["code"], "match"),
                                 (["code/main.py"], "mismatch"),
                                 (["code", "unrelated.py"], "mismatch")):
            with self.subTest(selected=selected):
                self.assertEqual(compare(manifest, self.root, judgment_code=selected)
                                 ["judgment_code"]["status"], status)
        self.put("code/helper.py", b"changed")
        self.assertEqual(compare(manifest, self.root, judgment_code=["code"])
                         ["judgment_code"]["status"], "mismatch")

    def test_no_frozen_code_never_reports_match(self):
        self.put("data")
        manifest = freeze(self.root)
        self.assertEqual(compare(manifest, self.root, judgment_code=["data"])
                         ["judgment_code"]["status"], "no_frozen_code")


if __name__ == "__main__":
    unittest.main()
