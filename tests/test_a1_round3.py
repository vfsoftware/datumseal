"""Round 3: generated inputs, portable contracts, and bounded real CLI calls."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from datumseal import ManifestError, compare, freeze, load_manifest, write_manifest
from datumseal.contracts import ContractError, validate_contract
from tests.helpers import project_tool_version
from tests.test_a1_freeze import WorkspaceCase
from tests.test_a1_unicode import seal_fixture


class Round3Tests(WorkspaceCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "datumseal", *map(str, args)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True,
            text=True, timeout=10,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

    def test_default_ignored_files_before_and_after_freeze_do_not_change_inventory(self):
        self.put("plan.md", b"plan")
        self.put("nested/__pycache__/broken.pyc", b"cache")
        self.put(".git/config", b"not research")
        frozen = freeze(self.root)
        self.assertEqual([f["path"] for f in frozen["files"]], ["plan.md"])
        for name in (".DS_Store", "nested/.DS_Store", "more.pyc", ".hg/store", ".svn/entries"):
            self.put(name, b"ignored")
        result = compare(frozen, self.root)
        self.assertTrue(result["paths_match"])
        self.assertEqual(result["added"], [])
        self.assertEqual(result["ignore_rules"], frozen["ignore_rules"])

    def test_ignore_config_is_sealed_reused_and_directory_globs_are_component_scoped(self):
        self.put("keep.txt")
        self.put("cache/deep/result.txt")
        self.put("nested/run.tmp")
        self.put("output/a/table.csv")
        self.put("output/a/deeper/keep.csv", b"keep")
        frozen = freeze(self.root, ignore=["cache", "*.tmp", "output/*/*.csv"])
        self.assertEqual([f["path"] for f in frozen["files"]],
                         ["keep.txt", "output/a/deeper/keep.csv"])
        self.put("cache/new.txt")
        self.put("deep/new.tmp")
        self.assertTrue(compare(frozen, self.root)["paths_match"])
        frozen["ignore_rules"].append("*.txt")
        with self.assertRaisesRegex(ManifestError, "ダイジェスト"):
            compare(frozen, self.root)

    def test_ignored_directory_is_not_opened_and_ignored_symlink_is_not_followed(self):
        self.put("plan.md")
        self.put(".git/opaque")
        (self.root / "__pycache__").symlink_to(self.base / "missing", target_is_directory=True)
        real_open = os.open

        def guarded_open(path, *args, **kwargs):
            if path in (".git", "__pycache__"):
                raise AssertionError("ignored entries must not be opened")
            return real_open(path, *args, **kwargs)

        with patch("datumseal.manifest.os.open", side_effect=guarded_open):
            self.assertEqual(len(freeze(self.root)["files"]), 1)

    def test_defaults_can_be_disabled_and_invalid_rules_stop(self):
        self.put("plan.md")
        self.put(".DS_Store")
        frozen = freeze(self.root, default_ignores=False)
        self.assertEqual(frozen["ignore_rules"], [])
        self.assertEqual(len(frozen["files"]), 2)
        for rule in ("", "../out", "/absolute", "a//b", "a/../b", "!keep", "**/tmp"):
            with self.subTest(rule=rule), self.assertRaises(ManifestError):
                freeze(self.root, ignore=[rule])

    def test_crlf_is_modified_by_default_and_separately_marked_when_requested(self):
        path = self.put("judge.py", b"a\r\nb\r\n")
        frozen = freeze(self.root, code=["judge.py"])
        path.write_bytes(b"a\nb\n")
        strict = compare(frozen, self.root, judgment_code=["judge.py"])
        self.assertEqual(len(strict["modified"]), 1)
        self.assertFalse(strict["content_matches"])
        marked = compare(frozen, self.root, text_normalize=True, judgment_code=["judge.py"])
        self.assertEqual(marked["modified"], [])
        self.assertEqual([e["path"] for e in marked["text_normalized"]], ["judge.py"])
        self.assertNotEqual(marked["text_normalized"][0]["before"]["sha256"],
                            marked["text_normalized"][0]["after"]["sha256"])
        self.assertFalse(marked["content_matches"])
        self.assertEqual(marked["judgment_code"]["status"], "mismatch")
        self.assertEqual(path.read_bytes(), b"a\nb\n")
        validate_contract(frozen, "manifest")
        validate_contract(marked, "verify_result")

    def test_normalization_handles_chunk_boundary_but_not_binary_or_other_edits(self):
        payloads = {
            "boundary.txt": (b"a" * (1024 * 1024 - 1) + b"\r\nend\r\n",
                             b"a" * (1024 * 1024 - 1) + b"\nend\n"),
            "utf8.txt": ("値\r\n".encode(), "値\n".encode()),
            "nul.bin": (b"a\0\r\n", b"a\0\n"),
            "bad.bin": (b"\xff\r\n", b"\xff\n"),
            "bare.txt": (b"a\rb", b"a\nb"),
            "space.txt": (b"a \r\n", b"a\n"),
            "bom.txt": (b"\xef\xbb\xbfa\r\n", b"a\n"),
        }
        for name, (before, _) in payloads.items():
            self.put(name, before)
        frozen = freeze(self.root)
        for name, (_, after) in payloads.items():
            self.put(name, after)
        result = compare(frozen, self.root, text_normalize=True)
        self.assertEqual([e["path"] for e in result["text_normalized"]], ["boundary.txt", "utf8.txt"])
        self.assertEqual([e["path"] for e in result["modified"]],
                         ["bad.bin", "bare.txt", "bom.txt", "nul.bin", "space.txt"])

    def test_duplicate_moves_are_candidates_never_arbitrary_pairs(self):
        self.put("a.txt", b"same")
        self.put("b.txt", b"same")
        frozen = freeze(self.root)
        (self.root / "a.txt").rename(self.root / "c.txt")
        (self.root / "b.txt").rename(self.root / "d.txt")
        result = compare(frozen, self.root)
        self.assertEqual(result["moved"], [])
        self.assertEqual(result["added"], [])
        self.assertEqual(result["removed"], [])
        self.assertEqual(result["ambiguous_moves"][0]["frozen_paths"], ["a.txt", "b.txt"])
        self.assertEqual(result["ambiguous_moves"][0]["current_paths"], ["c.txt", "d.txt"])
        self.assertIn("決められない", result["warnings"][0]["reason"])
        self.assertTrue(result["content_matches"])
        self.assertFalse(result["paths_match"])

    def test_duplicate_imbalance_and_stable_path_are_not_hidden(self):
        self.put("a.txt", b"same")
        self.put("b.txt", b"same")
        frozen = freeze(self.root)
        (self.root / "b.txt").rename(self.root / "c.txt")
        self.put("d.txt", b"same")
        result = compare(frozen, self.root)
        self.assertEqual([e["path"] for e in result["unchanged"]], ["a.txt"])
        self.assertEqual(result["moved"], [])
        self.assertEqual(result["ambiguous_moves"][0]["frozen_paths"], ["b.txt"])
        self.assertEqual(result["ambiguous_moves"][0]["current_paths"], ["c.txt", "d.txt"])
        self.assertFalse(result["content_matches"])

    def test_old_versions_preserve_scope_and_digest_and_refuse_text_option(self):
        self.put("a.txt", b"same")
        self.put(".DS_Store", b"old included file")
        for version in (1, 2):
            frozen = freeze(self.root, default_ignores=False)
            for field in ("type", "generated_at", "command", "exit_code", "findings"):
                frozen.pop(field)
            frozen.pop("ignore_rules", None)
            frozen.pop("text_hashes", None)
            frozen["schema_version"] = version
            if version == 1:
                frozen.pop("tool_version")
            seal_fixture(frozen)
            record = self.base / f"v{version}.json"
            write_manifest(frozen, record)
            original = record.read_bytes()
            loaded = load_manifest(record)
            result = compare(loaded, self.root)
            self.assertTrue(result["paths_match"])
            self.assertEqual(result["schema_version"], 4)
            self.assertEqual(record.read_bytes(), original)
            self.assertEqual(result["manifest_sha256"], frozen["manifest_sha256"])
            with self.assertRaisesRegex(ManifestError, "再凍結"):
                compare(loaded, self.root, text_normalize=True)

    def test_cli_ignore_normalize_warning_and_internal_markdown_output(self):
        self.put("a.txt", b"same")
        self.put("b.txt", b"same")
        self.put("judge.py", b"a\r\n")
        self.put("draft.tmp", b"ignore")
        record, markdown = self.root / "record.json", self.root / "record.md"
        run = self.cli("freeze", self.root, "--output", record,
                       "--ignore", "*.tmp", "--markdown-output", markdown, "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(markdown.exists())
        frozen = json.loads(run.stdout)
        self.assertEqual(frozen["excluded_paths"], ["record.json", "record.md"])
        self.put("new.tmp")
        same = self.cli("compare", record, self.root, "--json")
        self.assertEqual(same.returncode, 0, same.stderr)
        self.put("judge.py", b"a\n")
        (self.root / "a.txt").rename(self.root / "c.txt")
        (self.root / "b.txt").rename(self.root / "d.txt")
        run = self.cli("compare", record, self.root, "--text-normalize", "--json")
        self.assertEqual(run.returncode, 1, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(len(report["text_normalized"]), 1)
        self.assertEqual(len(report["ambiguous_moves"]), 1)
        run = self.cli("compare", record, self.root, "--text-normalize")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("決められない", run.stdout)
        self.assertIn("改行", run.stdout)
        rendered = self.cli("markdown", record)
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        self.assertEqual(rendered.stdout, markdown.read_text(encoding="utf-8"))

    def test_markdown_escapes_paths_and_does_not_overwrite_or_render_bad_digest(self):
        self.put("a|<b>`\n.md", b"abc")
        frozen = freeze(self.root)
        record = self.base / "record.json"
        write_manifest(frozen, record)
        run = self.cli("markdown", record)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("a&#124;&lt;b&gt;&#96;<br>.md", run.stdout)
        self.assertNotIn(str(self.root), run.stdout)
        self.assertEqual(sum(line.startswith("| a") for line in run.stdout.splitlines()), 1)
        output = self.base / "existing.md"
        output.write_bytes(b"preserve")
        run = self.cli("markdown", record, "--output", output)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(output.read_bytes(), b"preserve")
        frozen["files"][0]["size"] += 1
        record.write_text(json.dumps(frozen), encoding="utf-8")
        run = self.cli("markdown", record)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, "")

    def test_current_required_fields_and_nested_shapes_reject_corruption(self):
        self.put("a.txt", b"x\r\n")
        frozen = freeze(self.root)
        self.assertEqual(frozen["schema_version"], 6)
        self.put("a.txt", b"x\n")
        report = compare(frozen, self.root, text_normalize=True)
        for name, sample, fields in (
            ("manifest", frozen, ("ignore_rules", "text_hashes")),
            ("verify_result", report, ("ignore_rules", "text_normalize", "text_normalized", "warnings", "ambiguous_moves")),
        ):
            validate_contract(sample, name)
            for field in fields:
                bad = copy.deepcopy(sample)
                del bad[field]
                with self.subTest(name=name, field=field), self.assertRaises(ContractError):
                    validate_contract(bad, name)
        for field, value in (("ignore_rules", ["../escape"]),
                             ("text_hashes", [{"path": "a.txt", "sha256": "bad"}])):
            bad = copy.deepcopy(frozen)
            bad[field] = value
            with self.subTest(field=field), self.assertRaises(ContractError):
                validate_contract(bad, "manifest")

    def test_checked_in_json_and_markdown_examples_match_real_outputs(self):
        examples = Path(__file__).resolve().parents[1] / "datumseal" / "examples"
        self.assertTrue((examples / "DEMO_manifest.json").is_file(), "fixed manifest example is missing")
        self.put("plan.md", b"abc")
        version = project_tool_version()
        frozen = freeze(self.root, documents=["plan.md"])
        self.assertEqual(frozen["manifest_sha256"], seal_fixture(dict(frozen))["manifest_sha256"])
        frozen["created_at"] = "2026-11-11T00:00:00+00:00"
        frozen["generated_at"] = "2026-11-11T00:00:00Z"
        frozen["schema_version"] = 4  # Preserve the historical v4 JSON/Markdown golden.
        seal_fixture(frozen)
        expected = load_manifest(examples / "DEMO_manifest.json")
        self.assertEqual(expected["manifest_sha256"], seal_fixture(dict(expected))["manifest_sha256"])
        expected_current = seal_fixture(dict(expected, tool_version=version))
        self.assertEqual(frozen, expected_current)
        record = self.base / "record.json"
        write_manifest(frozen, record)
        rendered = self.cli("markdown", record)
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        expected_markdown = (examples / "DEMO_manifest.md").read_text(encoding="utf-8")
        for name in ("tool_version", "manifest_sha256"):
            expected_markdown = expected_markdown.replace(
                f"| {name} | {expected[name]} |",
                f"| {name} | {expected_current[name]} |",
                1,
            )
        self.assertEqual(rendered.stdout, expected_markdown)
        report = compare(frozen, self.root)
        report["created_at"] = "2026-11-11T00:00:00+00:00"
        report["generated_at"] = "2026-11-11T00:00:00Z"
        expected_report = json.loads((examples / "DEMO_verify_result.json").read_text(encoding="utf-8"))
        for name in ("tool_version", "manifest_sha256"):
            self.assertEqual(expected_report[name], expected[name])
        self.assertEqual(report, dict(expected_report, tool_version=version,
                                      manifest_sha256=expected_current["manifest_sha256"]))
        for name, sample in (("manifest", expected), ("verify_result", expected_report)):
            validate_contract(sample, name)
        broken = copy.deepcopy(expected_report)
        broken["ambiguous_moves"] = [{"sha256": "a" * 64}]
        with self.assertRaises(ContractError):
            validate_contract(broken, "verify_result")

        broken = copy.deepcopy(expected_report)
        broken["text_normalized"] = [{"path": "plan.md", "before": frozen["files"][0]}]
        with self.assertRaises(ContractError):
            validate_contract(broken, "verify_result")
        broken = copy.deepcopy(expected_report)
        broken["warnings"] = [{"code": "unknown"}]
        with self.assertRaises(ContractError):
            validate_contract(broken, "verify_result")

    def test_markdown_preserves_literal_filename_instead_of_strikethrough(self):
        self.put("~~result~~.md", b"abc")
        record = self.base / "record.json"
        write_manifest(freeze(self.root), record)
        run = self.cli("markdown", record)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("&#126;&#126;result&#126;&#126;.md", run.stdout)

    def test_ignore_rules_accept_unicode_alias_and_cli_switches_are_effective(self):
        self.put("plan.md")
        self.put("カ\u3099/ignored.tmp")
        frozen = freeze(self.root, ignore=["ガ"])
        self.assertEqual([f["path"] for f in frozen["files"]], ["plan.md"])
        self.put(".DS_Store")
        record = self.base / "record.json"
        run = self.cli("freeze", self.root, "--output", record, "--no-default-ignores", "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(".DS_Store", [f["path"] for f in json.loads(run.stdout)["files"]])
        run = self.cli("freeze", self.root, "--output", self.base / "bad.json", "--ignore", "../bad", "--json")
        self.assertEqual(run.returncode, 2)
        self.assertIn("error", json.loads(run.stdout))
        self.assertFalse((self.base / "bad.json").exists())

    def test_text_metadata_path_corruption_stops_before_scan_even_if_resealed(self):
        self.put("a.txt")
        frozen = freeze(self.root)
        for entries in ([{**frozen["text_hashes"][0], "path": "missing.txt"}],
                        [frozen["text_hashes"][0], frozen["text_hashes"][0]]):
            bad = copy.deepcopy(frozen)
            bad["text_hashes"] = entries
            seal_fixture(bad)
            with self.subTest(entries=entries):
                with patch("datumseal.comparison.scan", side_effect=AssertionError("must stop first")):
                    with self.assertRaises(ManifestError):
                        compare(bad, self.root)

    def test_mutation_during_raw_and_normalized_read_is_rejected(self):
        path = self.put("a.txt", b"x\r\n")
        original_fstat = os.fstat
        calls = 0

        def mutate_on_final_stat(fd):
            nonlocal calls
            calls += 1
            if calls == 2:
                path.write_bytes(b"different\n")
            return original_fstat(fd)

        with patch("datumseal.manifest.os.fstat", side_effect=mutate_on_final_stat):
            with self.assertRaisesRegex(ManifestError, "変化"):
                freeze(self.root)

    def test_markdown_scope_values_cannot_become_headings_or_horizontal_rules(self):
        self.put("plan.md")
        frozen = freeze(self.root, ignore=["# hidden", "1. item"], exclude=["---"])
        record = self.base / "record.json"
        write_manifest(frozen, record)
        run = self.cli("markdown", record)
        self.assertEqual(run.returncode, 0, run.stderr)
        for value in ("# hidden", "1. item", "---"):
            self.assertIn(f"- <code>{value}</code>\n", run.stdout)


if __name__ == "__main__":
    unittest.main()
