"""C0: generated examples, invalid examples, and public JSON boundaries."""
import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from datumseal import compare, freeze, load_manifest, write_manifest


class ContractTests(unittest.TestCase):
    def setUp(self):
        # A missing contracts module must produce a clear missing-feature failure.
        self.assertIsNotNone(importlib.util.find_spec("datumseal.contracts"),
                             "C0 contract validator is not implemented")
        self.contracts = importlib.import_module("datumseal.contracts")
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "study"
        self.root.mkdir()
        (self.root / "plan.md").write_bytes(b"abc")
        self.entry = {"path": "plan.md", "role": "document", "size": 3,
                      "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}
        self.manifest = {
            "schema_version": 2, "tool_version": "0.2.0",
            "created_at": "2026-11-11T00:00:00+00:00", "hash_algorithm": "sha256",
            "files": [self.entry], "excluded_paths": [], "manifest_sha256": "a" * 64,
        }
        self.report = {
            "schema_version": 2, "tool_version": "0.2.0",
            "created_at": "2026-11-11T00:00:00Z", "manifest_sha256": "a" * 64,
            "unchanged": [self.entry], "moved": [], "modified": [], "added": [], "removed": [],
            "content_matches": True, "paths_match": True, "excluded_paths": [],
            "unicode_normalizations": [],
            "judgment_code": {"status": "not_checked", "files": [], "missing": [], "unexpected": []},
        }

    def test_schema_documents_are_checked_and_handwritten_examples_pass(self):
        for name, sample in (("manifest", self.manifest), ("verify_result", self.report)):
            with self.subTest(name=name):
                schema = self.contracts.load_schema(name)
                self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
                self.contracts.check_schema(schema)
                self.contracts.validate_contract(sample, name)

    def test_broken_metadata_and_unknown_fields_are_rejected_by_both_contracts(self):
        for name, sample in (("manifest", self.manifest), ("verify_result", self.report)):
            for key, value in (("schema_version", True), ("schema_version", 999),
                               ("tool_version", ""), ("tool_version", 5),
                               ("created_at", "2026-11-11T09:00:00+09:00"),
                               ("created_at", "2026-02-30T00:00:00Z"),
                               ("created_at", "2026-11-11"), ("manifest_sha256", "bad"),
                               ("manifest_sha256", "a" * 64 + "\n"),
                               ("tool_version", "0.2.0\n"),
                               ("extra", "unexpected")):
                bad = copy.deepcopy(sample)
                bad[key] = value
                with self.subTest(name=name, key=key, value=value):
                    with self.assertRaises(self.contracts.ContractError):
                        self.contracts.validate_contract(bad, name)
            for key in sample:
                bad = copy.deepcopy(sample)
                del bad[key]
                with self.subTest(name=name, missing=key):
                    with self.assertRaises(self.contracts.ContractError):
                        self.contracts.validate_contract(bad, name)

    def test_broken_nested_manifest_examples_are_rejected(self):
        for key, value in (("size", -1), ("size", True), ("role", "execute"),
                           ("sha256", "g" * 64), ("path", "../escape"),
                           ("sha256", "a" * 64 + "\n"),
                           ("path", "/absolute"), ("path", "dir//file"),
                           ("path", "dir\n/../escape"), ("path", "dir\n/b:escape")):
            bad = copy.deepcopy(self.manifest)
            bad["files"][0][key] = value
            with self.subTest(key=key, value=value):
                with self.assertRaises(self.contracts.ContractError):
                    self.contracts.validate_contract(bad, "manifest")
        for field, value in (("files", []), ("excluded_paths", ["record", "record"])):
            bad = copy.deepcopy(self.manifest)
            bad[field] = value
            with self.subTest(field=field), self.assertRaises(self.contracts.ContractError):
                self.contracts.validate_contract(bad, "manifest")

    def test_all_five_change_shapes_are_accepted_and_invalid_nested_results_fail(self):
        result = copy.deepcopy(self.report)
        result["moved"] = [{**self.entry, "old_path": "before.md"}]
        result["modified"] = [{"path": "plan.md", "before": self.entry, "after": self.entry}]
        result["added"] = [self.entry]
        result["removed"] = [self.entry]
        result["unicode_normalizations"] = [{"frozen_path": "ガ.md", "path": "カ\u3099.md"}]
        result["content_matches"] = result["paths_match"] = False
        self.contracts.validate_contract(result, "verify_result")
        mutations = [
            ("moved", [{**self.entry}]),
            ("modified", [{"path": "plan.md", "before": self.entry}]),
            ("added", [{**self.entry, "size": -1}]),
            ("content_matches", "true"),
            ("judgment_code", {"status": "unknown", "files": [], "missing": [], "unexpected": []}),
            ("unicode_normalizations", [{"path": "カ\u3099.md"}]),
        ]
        for key, value in mutations:
            bad = copy.deepcopy(result)
            bad[key] = value
            with self.subTest(key=key), self.assertRaises(self.contracts.ContractError):
                self.contracts.validate_contract(bad, "verify_result")

    def test_schema_structure_rejects_typos_invalid_patterns_and_broken_refs(self):
        for change in ("keyword", "pattern", "ref", "required", "type"):
            schema = copy.deepcopy(self.contracts.load_schema("manifest"))
            if change == "keyword":
                schema["propertiez"] = {}
            elif change == "pattern":
                schema["properties"]["tool_version"]["pattern"] = "["
            elif change == "ref":
                schema["properties"]["files"]["items"] = {"$ref": "#/$defs/missing"}
            elif change == "required":
                schema["required"].append("missing")
            else:
                schema["properties"]["tool_version"]["type"] = "strnig"
            with self.subTest(change=change), self.assertRaises(self.contracts.ContractError):
                self.contracts.check_schema(schema)

    def test_library_outputs_pass_contracts_with_utc_version_and_integrity(self):
        manifest = freeze(self.root, documents=["plan.md"])
        self.contracts.validate_contract(manifest, "manifest")
        self.assertEqual(manifest["tool_version"], "0.2.1")
        result = compare(manifest, self.root)
        self.contracts.validate_contract(result, "verify_result")
        self.assertEqual(result["manifest_sha256"], manifest["manifest_sha256"])
        self.assertEqual(result["tool_version"], manifest["tool_version"])
        second = freeze(self.root, documents=["plan.md"])
        for key in ("created_at", "generated_at", "manifest_sha256"):
            manifest.pop(key)
            second.pop(key)
        self.assertEqual(manifest, second)

    def test_existing_version_one_is_read_without_resealing_and_results_use_v4(self):
        legacy = freeze(self.root)
        for field in ("type", "generated_at", "command", "exit_code", "findings"):
            legacy.pop(field)
        legacy.pop("tool_version")
        legacy.pop("ignore_rules")
        legacy.pop("text_hashes")
        legacy["schema_version"] = 1
        payload = {k: v for k, v in legacy.items() if k != "manifest_sha256"}
        legacy["manifest_sha256"] = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        path = self.base / "legacy.json"
        write_manifest(legacy, path)
        self.assertEqual(load_manifest(path), legacy)
        result = compare(load_manifest(path), self.root)
        self.assertEqual(result["schema_version"], 4)
        self.contracts.validate_contract(result, "verify_result")
        self.assertEqual(result["manifest_sha256"], legacy["manifest_sha256"])

    def test_cli_json_returns_entire_saved_manifest_and_contract_result(self):
        record = self.base / "registration.json"
        workspace = Path(__file__).resolve().parents[1]
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for args, name in ((["freeze", str(self.root), "--output", str(record)], "manifest"),
                           (["compare", str(record), str(self.root)], "verify_result")):
            run = subprocess.run([sys.executable, "-m", "datumseal", *args, "--json"],
                                 cwd=workspace, env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            if name == "verify_result":
                self.assertIn("非推奨", run.stderr)
            else:
                self.assertEqual(run.stderr, "")
            value = json.loads(run.stdout)
            self.contracts.validate_contract(value, name)
            if name == "manifest":
                self.assertEqual(value, json.loads(record.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
