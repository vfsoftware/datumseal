"""A1-04: portable Unicode spellings, with inputs generated in the test."""
import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unicodedata
import unittest
from unittest.mock import patch

from datumseal import ManifestError, compare, freeze, load_manifest, write_manifest
from datumseal.contracts import validate_contract
from tests.test_a1_freeze import WorkspaceCase


def seal_fixture(manifest):
    """Author a portable fixture independently of the product's digest helper."""
    payload = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    manifest["manifest_sha256"] = hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    return manifest


class UnicodeTests(WorkspaceCase):
    def test_real_nfc_and_nfd_filenames_are_same_with_explicit_marker(self):
        nfc = "ガイド/結果だ.csv"
        nfd = unicodedata.normalize("NFD", nfc)
        self.assertNotEqual(nfc, nfd)
        self.put(nfc, b"x\n1\n")
        other = self.base / "other"
        (other / Path(nfd).parent).mkdir(parents=True)
        (other / nfd).write_bytes(b"x\n1\n")
        original = freeze(self.root)
        current_path = next(other.rglob("*.csv")).relative_to(other).as_posix()
        # Some Mac filesystems expose both creations as NFD. Exercise both
        # portable manifest spellings explicitly, rather than skipping a case.
        for form in ("NFC", "NFD"):
            manifest = copy.deepcopy(original)
            stored = unicodedata.normalize(form, nfc)
            manifest["files"][0]["path"] = stored
            seal_fixture(manifest)
            record = self.base / (form + ".json")
            write_manifest(manifest, record)
            result = compare(load_manifest(record), other)
            with self.subTest(form=form):
                self.assertTrue(result["content_matches"])
                self.assertTrue(result["paths_match"])
                self.assertEqual(len(result["unchanged"]), 1)
                for key in ("moved", "modified", "added", "removed"):
                    self.assertEqual(result[key], [])
                markers = ([{"frozen_path": stored, "path": current_path}]
                           if stored != current_path else [])
                self.assertEqual(result["unicode_normalizations"], markers)
                validate_contract(result, "verify_result")

    def test_role_and_judgment_selectors_accept_other_unicode_form(self):
        name = unicodedata.normalize("NFD", "コードだ/判定が.py")
        self.put(name, b"raise RuntimeError('never run')\n")
        manifest = freeze(self.root, code=["コードだ"])
        self.assertEqual(manifest["files"][0]["role"], "code")
        result = compare(manifest, self.root, judgment_code=[unicodedata.normalize("NFC", name)])
        self.assertEqual(result["judgment_code"]["status"], "match")
        self.assertTrue(result["paths_match"])

    def test_exclusion_accepts_other_unicode_form_and_does_not_hash_manifest(self):
        self.put("plan.md")
        name = "凍結だ.json"
        manifest = freeze(self.root, exclude=[name])
        record = self.root / unicodedata.normalize("NFD", name)
        write_manifest(manifest, record)
        result = compare(load_manifest(record), self.root)
        self.assertTrue(result["content_matches"])
        self.assertEqual(result["added"], [])

    def test_normalized_path_with_changed_contents_is_modified(self):
        name = "値が.csv"
        path = self.put(unicodedata.normalize("NFD", name), b"old")
        manifest = freeze(self.root)
        manifest["files"][0]["path"] = unicodedata.normalize("NFC", name)
        seal_fixture(manifest)
        path.write_bytes(b"new")
        result = compare(manifest, self.root)
        self.assertFalse(result["content_matches"])
        self.assertEqual(len(result["modified"]), 1)
        self.assertEqual(result["added"], [])
        self.assertEqual(result["removed"], [])

    def test_real_rename_still_counts_as_move(self):
        path = self.put(unicodedata.normalize("NFD", "値が.csv"), b"same")
        manifest = freeze(self.root)
        path.rename(self.root / "別だ.csv")
        result = compare(manifest, self.root)
        self.assertTrue(result["content_matches"])
        self.assertFalse(result["paths_match"])
        self.assertEqual(len(result["moved"]), 1)
        self.assertEqual(result["unicode_normalizations"], [])

    def test_manifest_canonical_collision_stops_before_scanning(self):
        self.put("ガ.csv")
        manifest = freeze(self.root)
        manifest["files"][0]["path"] = "ガ.csv"
        manifest["files"].append({**manifest["files"][0], "path": "カ\u3099.csv"})
        seal_fixture(manifest)
        with patch("datumseal.comparison.scan", side_effect=AssertionError("must stop before scan")):
            with self.assertRaises(ManifestError):
                compare(manifest, self.root)

    def test_scan_canonical_collision_is_rejected_instead_of_silently_pairing(self):
        self.put("カ\u3099.csv")
        native = next(self.root.iterdir()).name
        alias = unicodedata.normalize("NFC" if native != "ガ.csv" else "NFD", native)

        class Inventory:
            def __enter__(self):
                return iter([SimpleNamespace(name=native), SimpleNamespace(name=alias)])

            def __exit__(self, *args):
                return False

        # Emulate a source filesystem that can expose both canonical spellings;
        # Mac may prohibit physically creating this collision. First read is real.
        with patch("datumseal.manifest.os.scandir", return_value=Inventory()):
            with self.assertRaisesRegex(ManifestError, "正規化"):
                freeze(self.root)

    def test_unicode_spelling_tamper_is_not_silently_resealed(self):
        self.put("カ\u3099.csv")
        manifest = freeze(self.root)
        path = manifest["files"][0]["path"]
        manifest["files"][0]["path"] = unicodedata.normalize(
            "NFC" if path != "ガ.csv" else "NFD", path)
        with patch("datumseal.comparison.scan", side_effect=AssertionError("must stop before scan")):
            with self.assertRaisesRegex(ManifestError, "ダイジェスト"):
                compare(manifest, self.root)


if __name__ == "__main__":
    unittest.main()
