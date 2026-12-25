"""Guards on --out, seen-log access controls, and stopped runs. DEMO_ data only."""
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

from datumseal.cli import main
from tests.helpers import fixture_directory


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.base = fixture_directory()
        self.study = self.base / "DEMO_study"
        self.study.mkdir()
        self.data = self.study / "DEMO_data.csv"
        self.data.write_text("year,DEMO_A\n2023,1\n", encoding="utf-8")
        (self.study / "DEMO_other.txt").write_text("DEMO\n", encoding="utf-8")
        self.manifest = self.base / "DEMO_manifest.json"
        self.assertEqual(run("freeze", self.study, "--output", self.manifest)[0], 0)
        self.out = self.base / "DEMO_result.json"

    def passed(self, *extra):
        self.assertEqual(run("verify", self.manifest, self.study, "--out", self.out, *extra)[0], 0)

    def broken(self):
        path = self.base / "DEMO_broken.json"
        path.write_text("{", encoding="utf-8")
        return path

    def assert_stopped_result(self, path, command):
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["command"], command)
        self.assertNotEqual(value["exit_code"], 0)


class OutputIdentityTests(Base):
    def test_unsupported_directory_operations(self):
        log = self.base / "DEMO_seen.jsonl"
        for args, path, message in (
            (("read", self.data, "--out", self.out), self.out, "結果を保存・出力できません"),
            (("seen", "add", log, "--series", "DEMO_A", "--period", "2023"),
             log, "既見記録を読み書きできません"),
        ):
            for missing in ("O_DIRECTORY", "supports_dir_fd"):
                with self.subTest(command=args[0], missing=missing), patch.object(os, missing, set()):
                    if missing == "O_DIRECTORY":
                        del os.O_DIRECTORY
                    code, _, err = run(*args)
                    self.assertEqual(code, 2)
                    self.assertIn(message, err)
                    self.assertFalse(path.exists())

    def test_new_records_require_distinct_result_names(self):
        freeze = ("freeze", self.study, "--output")
        for args, name, alias, options in (
            (freeze, "DEMO_B.json", "DEMO_b.json", ("--force",)),
            (freeze, "DEMO_C.json", "DEMO_c.json", ()),
            (freeze, "DEMO_é.json", "DEMO_e\u0301.json", ("--force",)),
            ((*freeze, self.base / "DEMO_new.json", "--markdown-output"),
             "DEMO_M.md", "DEMO_m.md", ("--force",)),
            (("seen", "add", "--series", "DEMO_A", "--period", "2023"),
             "DEMO_L.jsonl", "DEMO_l.jsonl", ("--force",)),
            (("read", self.data, "--record-seen"), "DEMO_R.jsonl", "DEMO_r.jsonl", ("--force",)),
        ):
            with self.subTest(name=name):
                before = set(self.base.iterdir())
                code, _, err = run(*args, self.base / name, "--out", self.base / alias, *options)
                self.assertEqual(code, 2)
                self.assertIn("別のファイル", err)
                self.assertEqual(set(self.base.iterdir()), before)

    def test_force_checks_again_after_result_temp_write(self):
        from datumseal.output import atomic_write
        record = self.base / "DEMO_new.json"

        def publish(*args, **kwargs):
            with patch("datumseal.output.os.fsync", side_effect=lambda fd: os.link(record, self.out)):
                return atomic_write(*args, **kwargs)

        with patch("datumseal.output.atomic_write", side_effect=publish):
            code, stdout, err = run("freeze", self.study, "--output", record,
                                    "--out", self.out, "--format", "csv", "--force")
        self.assertEqual((code, stdout), (2, ""))
        self.assertTrue(self.out.samefile(record))
        self.assertIn("記録済み", err)
        self.assertIn("結果は保存していません", err)

    def test_display_escapes_controls_only(self):
        path = self.base / "DEMO_日本語\r\n\t\x1b[31m\x7f\x85\x9f"
        code, stdout, _ = run("verify", self.manifest, self.study, "--out", path)
        self.assertEqual(code, 0)
        self.assertTrue(path.is_file())
        self.assertEqual(stdout, str(self.base / r"DEMO_日本語\r\n\x09\x1b[31m\x7f\x85\x9f") + "\n")


class ExistingGuardTests(Base):
    """Behaviour already in 0.2.1 that had no product test."""

    def test_hard_link_to_frozen_file_is_not_replaced(self):
        os.link(self.data, self.out)
        before = self.data.read_bytes()
        code, _, err = run("verify", self.manifest, self.study, "--out", self.out, "--force")
        self.assertEqual(code, 2)
        self.assertEqual((self.data.read_bytes(), self.out.read_bytes()), (before, before))
        self.assertTrue(err.strip())

    def test_stopped_run_keeps_unrelated_file(self):
        self.out.write_text("DEMO notes\n", encoding="utf-8")
        code, _, err = run("verify", self.broken(), self.study, "--out", self.out, "--force")
        self.assertEqual(code, 2)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "DEMO notes\n")
        self.assertTrue(err.strip())

    def test_output_failure_after_seen_record_reports_recorded(self):
        log = self.base / "DEMO_seen.jsonl"
        with patch("datumseal.output.atomic_write", side_effect=OSError("DEMO")):
            code, _, err = run("read", self.data, "--record-seen", log, "--out", self.out)
        self.assertEqual(code, 2)
        self.assertIn("記録済み", err)
        self.assertEqual(len(log.read_bytes().splitlines()), 1)


class SeenAccessTests(Base):
    def add(self, log, period="2023"):
        return run("seen", "add", log, "--series", "DEMO_A", "--period", period)

    def test_update_keeps_owner_group_and_mode(self):
        log = self.base / "DEMO_seen.jsonl"
        self.assertEqual(self.add(log)[0], 0)
        log.chmod(0o640)
        before = log.stat()
        self.assertEqual(self.add(log, "2024")[0], 0)
        after = log.stat()
        self.assertEqual((after.st_uid, after.st_gid, stat.S_IMODE(after.st_mode)),
                         (before.st_uid, before.st_gid, 0o640))
        self.assertEqual(len(log.read_bytes().splitlines()), 2)

    @unittest.skipUnless(sys.platform == "darwin", "macOS ACL")
    def test_update_keeps_acl(self):
        log = self.base / "DEMO_seen.jsonl"
        self.assertEqual(self.add(log)[0], 0)
        subprocess.run(["chmod", "+a", "everyone allow read", str(log)], check=True)

        def acl():
            listing = subprocess.run(["ls", "-le", str(log)], check=True, capture_output=True, text=True)
            return listing.stdout.splitlines()[1:]

        before = acl()
        self.assertTrue(before)
        self.assertEqual(self.add(log, "2024")[0], 0)
        self.assertEqual(acl(), before)

    def test_log_is_unchanged_when_access_controls_cannot_be_reproduced(self):
        log = self.base / "DEMO_seen.jsonl"
        self.assertEqual(self.add(log)[0], 0)
        before = log.read_bytes()
        with patch("datumseal._seen_access._attributes", side_effect=[("DEMO_A",), ("DEMO_B",)]):
            code, _, err = self.add(log, "2024")
        self.assertNotEqual(code, 0)
        self.assertEqual(log.read_bytes(), before)
        self.assertTrue(err.strip())


class StoppedRunTests(Base):
    """Review findings 1 and 6."""

    def test_stopped_verify_replaces_previous_passing_result(self):
        self.passed()
        code, _, err = run("verify", self.broken(), self.study, "--out", self.out, "--force")
        self.assertEqual(code, 2)
        self.assert_stopped_result(self.out, "verify")
        self.assertIn("エラー: ", err)

    def test_missing_root_and_link_in_root_replace_previous_result(self):
        self.passed()
        self.assertEqual(run("verify", self.manifest, self.base / "DEMO_missing",
                             "--out", self.out, "--force")[0], 2)
        self.assert_stopped_result(self.out, "verify")
        self.passed("--force")
        (self.study / "DEMO_link").symlink_to(self.data)
        self.assertEqual(run("verify", self.manifest, self.study, "--out", self.out, "--force")[0], 1)
        self.assert_stopped_result(self.out, "verify")

    def test_stopped_freeze_replaces_previous_freeze_copy(self):
        self.assertEqual(run("freeze", self.study, "--output", self.base / "DEMO_m2.json",
                             "--out", self.out)[0], 0)
        code = run("freeze", self.study, "--output", self.manifest, "--out", self.out, "--force")[0]
        self.assertEqual(code, 2)
        self.assert_stopped_result(self.out, "freeze")

    def test_stopped_verify_replaces_previous_csv_result(self):
        out = self.base / "DEMO_result.csv"
        self.assertEqual(run("verify", self.manifest, self.study, "--out", out, "--format", "csv")[0], 0)
        self.assertEqual(run("verify", self.broken(), self.study, "--out", out,
                             "--format", "csv", "--force")[0], 2)
        self.assertIn(b"stop,", out.read_bytes())

    def test_stopped_verify_keeps_manifest_shaped_files_and_says_so(self):
        copy = self.base / "DEMO_copy.json"
        self.assertEqual(run("freeze", self.study, "--output", self.base / "DEMO_m2.json",
                             "--out", copy)[0], 0)
        for target in (copy, self.manifest):
            before = target.read_bytes()
            code, _, err = run("verify", self.broken(), self.study, "--out", target, "--force")
            self.assertEqual(code, 2)
            self.assertEqual(target.read_bytes(), before)
            self.assertIn("置き換えていません", err)

    def test_broken_pack_shows_reason_and_replaces_previous_result(self):
        self.passed()
        pack = self.base / "DEMO_pack"
        pack.mkdir()
        code, _, err = run("ledger", "validate", pack, "--out", self.out, "--force")
        self.assertNotEqual(code, 0)
        self.assertNotEqual(json.loads(self.out.read_text(encoding="utf-8"))["exit_code"], 0)
        self.assertIn("manifest", err)

    def test_stopped_run_keeps_result_stored_inside_root(self):
        out = self.study / "DEMO_result.json"
        manifest = self.base / "DEMO_m2.json"
        self.assertEqual(run("freeze", self.study, "--output", manifest, "--out", out)[0], 0)
        before = out.read_bytes()
        code, _, err = run("freeze", self.study, "--output", manifest, "--out", out, "--force")
        self.assertEqual(code, 2)
        self.assertEqual(out.read_bytes(), before)
        self.assertIn("置き換えていません", err)

    def test_content_difference_is_not_reported_as_a_stop(self):
        self.data.write_text("year,DEMO_A\n2023,9\n", encoding="utf-8")
        code, _, err = run("verify", self.manifest, self.study, "--out", self.out)
        self.assertEqual((code, err), (1, ""))

    def test_freeze_force_cannot_replace_a_file_inside_root(self):
        for out in (self.data, self.base / "DEMO_alias" / self.data.name):
            if out.parent.name == "DEMO_alias":
                out.parent.symlink_to(self.study, target_is_directory=True)
            before = self.data.read_bytes()
            target = self.base / "DEMO_m3.json"
            code, _, err = run("freeze", self.study, "--output", target, "--out", out, "--force")
            self.assertEqual(code, 2)
            self.assertEqual(self.data.read_bytes(), before)
            self.assertFalse(target.exists())
            self.assertIn("フォルダの中", err)


class UserInputTests(Base):
    """Files a user writes must never pass for an earlier result."""

    def user_line(self, path, row_type, **extra):
        row = {"type": row_type, "schema_version": 1, "exit_code": 0, "command": "DEMO", "findings": []}
        path.write_text(json.dumps(dict(row, **extra)) + "\n", encoding="utf-8")
        return path.read_bytes()

    def test_freeze_keeps_single_line_input_inside_root(self):
        for kind, extra in (("revision_record", {}), ("record_pack", {}), ("seen_log", {"kind": "record"})):
            with self.subTest(kind=kind):
                path = self.study / f"DEMO_{kind}.jsonl"
                before = self.user_line(path, kind, **extra)
                code = run("freeze", self.study, "--output", self.base / f"DEMO_{kind}_m.json",
                           "--out", path, "--force")[0]
                self.assertEqual((kind, code, path.read_bytes()), (kind, 2, before))

    def test_stopped_verify_without_root_keeps_single_line_input(self):
        for kind, extra in (("revision_record", {}), ("record_pack", {}), ("seen_log", {"kind": "record"})):
            with self.subTest(kind=kind):
                path = self.base / f"DEMO_{kind}.jsonl"
                before = self.user_line(path, kind, **extra)
                code, _, err = run("verify", self.manifest, self.base / "DEMO_missing", "--out", path, "--force")
                self.assertEqual((kind, code, path.read_bytes()), (kind, 2, before))
                self.assertIn("置き換えていません", err)

    def test_table_sharing_the_findings_header_is_not_a_result(self):
        path = self.base / "DEMO_table.csv"
        path.write_bytes(b"level,code,reason,where\r\nDEMO_1,a,b,c\r\n")
        before = path.read_bytes()
        self.assertEqual(run("verify", self.broken(), self.study, "--out", path, "--force")[0], 2)
        self.assertEqual(path.read_bytes(), before)


class KeptFileTests(Base):
    """Every branch that leaves an old file says so."""

    def test_second_verify_with_result_next_to_manifest_names_the_folder(self):
        nested = self.base / "DEMO_nested"
        nested.mkdir()
        (nested / "DEMO.txt").write_text("DEMO\n", encoding="utf-8")
        manifest = self.base / "DEMO_nested_manifest.json"
        self.assertEqual(run("freeze", nested, "--output", manifest)[0], 0)
        manifest = manifest.rename(nested / "DEMO_manifest.json")
        out = nested / "DEMO_result.json"
        args = ("verify", manifest, "--out", out, "--force")
        self.assertEqual(run(*args)[0], 0)
        before = out.read_bytes()
        code, _, err = run(*args)
        self.assertEqual((code, out.read_bytes()), (2, before))
        self.assertIn("入力フォルダの中", err)
        self.assertIn("置き換えていません", err)

    def test_refusals_and_argument_errors_say_the_file_was_kept(self):
        self.passed()
        before = self.out.read_bytes()
        for args in (("verify", self.manifest, self.study, "--out", self.data, "--force"),
                     ("verify", self.manifest, self.study, "--DEMO", "--out", self.out, "--force")):
            code, _, err = run(*args)
            self.assertEqual(code, 2)
            self.assertIn("置き換えていません", err)
        self.assertEqual(self.out.read_bytes(), before)

    def test_failed_write_says_the_file_was_kept(self):
        self.passed()
        with patch("os.replace", side_effect=OSError("DEMO")):
            code, _, err = run("verify", self.manifest, self.study, "--out", self.out, "--force")
        self.assertEqual(code, 2)
        self.assertIn("置き換えていません", err)

    def test_parent_close_after_publication(self):
        real = os.close

        def close(fd):
            parent = os.path.samestat(os.fstat(fd), self.out.parent.stat())
            real(fd)
            if parent and self.out.exists():
                raise OSError("DEMO close")

        for flags in ((), ("--force",)):
            if flags:
                self.out.write_text("old")
            with self.subTest(flags=flags), patch.object(os, "close", close):
                code, _, err = run("verify", self.manifest, self.study, "--out", self.out, *flags)
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(self.out.read_text())["exit_code"], 0)
                self.assertNotIn("置き換えていません", err)
                self.assertIn("保存しました", err)

    def test_cleanup_failure_after_saving_is_reported_as_saved(self):
        real = os.unlink

        def unlink(path, *args, **kwargs):
            if Path(path).name.startswith(".datumseal-"):
                raise OSError("DEMO")
            return real(path, *args, **kwargs)

        with patch.object(os, "unlink", unlink):
            code, _, err = run("verify", self.manifest, self.study, "--out", self.out)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8"))["exit_code"], 0)
        self.assertNotIn("置き換えていません", err)
        self.assertIn("保存しました", err)

    def test_link_to_an_earlier_result_is_not_replaced(self):
        self.passed()
        link = self.base / "DEMO_link.json"
        link.symlink_to(self.out)
        before = self.out.read_bytes()
        code, _, err = run("verify", self.broken(), self.study, "--out", link, "--force")
        self.assertEqual(code, 2)
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.out.read_bytes(), before)
        self.assertIn("置き換えていません", err)


class ResultSafetyTests(Base):
    def stopped(self):
        return run("verify", self.base / "DEMO_missing", self.study,
                   "--out", self.out, "--force")

    def test_real_results_are_replaced_on_early_freeze_stop(self):
        from datumseal.output import _RESULT_TYPES
        from tests.test_a2_last_revision import revision

        ledger = self.base / "DEMO_ledger.jsonl"
        ledger.write_text(json.dumps(revision()) + "\n")
        query = (ledger, "--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES",
                 "--date", "2026-07-02")
        log = self.base / "DEMO_seen.jsonl"
        cases = {
            "verify_result": ("verify", self.manifest, self.study),
            "rejected_rows": ("read", self.data, "--encoding", "utf-8"),
            "asof_result": ("ledger", "asof", *query),
            "ledger_result": ("ledger", "validate", ledger),
            "last_revision_result": ("ledger", "last-revision", *query, "--period", "1995"),
            "command_error": ("verify", self.broken(), self.study),
            "markdown_result": ("markdown", self.manifest),
            "schemas_result": ("schemas",),
            "seen_log": ("seen", "add", log, "--series", "DEMO_A", "--period", "2023"),
            "manifest": ("freeze", self.study, "--output"),
        }
        self.assertEqual(set(cases), set(_RESULT_TYPES))
        for kind, args in cases.items():
            for fmt in ("json", "csv"):
                with self.subTest(kind=kind, fmt=fmt):
                    out = self.base / f"DEMO_prior_{kind}.{fmt}"
                    extra = [self.base / f"DEMO_frozen_{fmt}.json"] if kind == "manifest" else []
                    code, _, err = run(*args, *extra, "--format", fmt, "--out", out)
                    self.assertEqual(code, 2 if kind == "command_error" else 0, err)
                    before = out.read_bytes()
                    if fmt == "json":
                        self.assertEqual(json.loads(before)["type"], kind)
                    else:
                        self.assertTrue(before.startswith(b"level,code,reason,where\r\n"))
                    # Existing manifest stops freeze before its input inventory is known.
                    code, stdout, err = run("freeze", self.study, "--output", self.manifest,
                                            "--force", "--out", out)
                    self.assertEqual((code, stdout.strip()), (2, str(out)), err)
                    self.assertNotEqual(out.read_bytes(), before)
                    self.assert_stopped_result(out, "freeze")

    def test_kept_result_preserves_unrelated_stop_codes(self):
        from datumseal.manifest import ManifestStopped

        self.passed()
        inside = self.study / "DEMO_prior.json"
        inside.write_bytes(self.out.read_bytes())
        self.out.write_text("unrecognized")
        for path, error, expected in ((inside, ManifestStopped("DEMO"), 1),
                                      (inside, RuntimeError(), 3),
                                      (self.out, RuntimeError(), 3),
                                      (self.out, ManifestStopped("DEMO"), 2)):
            with self.subTest(path=path, expected=expected):
                before = path.read_bytes()
                with patch("datumseal.cli.compare", side_effect=error):
                    code, _, err = run("verify", self.manifest, self.study,
                                       "--force", "--out", path)
                self.assertEqual(code, expected, err)
                self.assertEqual(path.read_bytes(), before)

    def test_incomplete_or_unknown_result_is_kept(self):
        self.passed()
        valid = json.loads(self.out.read_bytes())
        for candidate in ({"type": "verify_result", "exit_code": 0, "note": "demo"},
                          dict(valid, schema_version=999), dict(valid, findings="wrong"),
                          {k: v for k, v in valid.items() if k != "command"}):
            with self.subTest(keys=list(candidate)):
                original = json.dumps(candidate) + "\n"
                self.out.write_text(original)
                self.assertEqual(self.stopped()[0], 2)
                self.assertEqual(self.out.read_text(), original)

    def test_over_limit_result_is_kept(self):
        self.passed()
        original = self.out.read_bytes()
        with patch("datumseal.output.MAX_BYTES", len(original) - 1, create=True):
            self.assertEqual(self.stopped()[0], 2)
            self.assertEqual(self.out.read_bytes(), original)
        with patch("datumseal.output.MAX_BYTES", len(original)):
            self.assertEqual(self.stopped()[0], 2)
            self.assertNotEqual(self.out.read_bytes(), original)

    def test_publication_stays_in_original_parent(self):
        replace = os.replace
        for kind in ("seen", "output"):
            parent = self.base / kind
            parent.mkdir()
            moved = self.base / (kind + "_moved")
            target = parent / "DEMO_target"
            if kind == "seen":
                args = ("seen", "add", target, "--series", "DEMO_A", "--period")
                self.assertEqual(run(*args, "2023")[0], 0)
                args = (*args, "2024")
            else:
                target.write_text("old")
                args = ("verify", self.manifest, self.study, "--out", target, "--force")

            def swap(src, dst, **kwargs):
                parent.rename(moved)
                parent.mkdir()
                target.write_text("keep")
                return replace(src, dst, **kwargs)

            with self.subTest(kind=kind), patch("os.replace", swap):
                self.assertEqual(run(*args)[0], 0)
                self.assertEqual(target.read_text(), "keep")
                self.assertEqual(list(moved.glob(".datumseal-*")), [])


if __name__ == "__main__":
    unittest.main()
