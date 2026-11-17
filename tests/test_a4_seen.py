"""A4: fabricated records only; every file stays in the workspace."""
import copy
import hashlib
import json
import unittest
from unittest.mock import patch

from tests.helpers import fixture_directory

T0 = "2026-01-01T00:00:00Z"
T1 = "2026-01-02T00:00:00Z"
T2 = "2026-01-03T00:00:00Z"
T3 = "2026-01-04T00:00:00Z"


def entry(**updates):
    return dict(series="DEMO_SERIES", period="2023", who="DEMO_READER",
                seen_at=T0, read_tool="DEMO_TOOL", source="manual", **updates)


class SeenTests(unittest.TestCase):
    def setUp(self):
        self.root = fixture_directory()
        self.log = self.root / "DEMO_seen.jsonl"

    def add(self, **updates):
        from datumseal.seen import append_seen
        value = entry()
        value.update(updates)
        return append_seen(self.log, [value], generated_at=T2)

    def test_append_preserves_original_bytes_and_links_sha256(self):
        from datumseal.seen import load_seen
        first = self.add()[0]
        before = self.log.read_bytes()
        self.add(period="2024", vintage_id="DEMO_V1")
        self.assertTrue(self.log.read_bytes().startswith(before))
        rows = load_seen(self.log)
        self.assertEqual([r["sequence"] for r in rows], [1, 2])
        self.assertEqual(first["previous_sha256"], "0" * 64)
        self.assertEqual(rows[1]["previous_sha256"], rows[0]["sha256"])
        payload = {k: v for k, v in first.items() if k != "sha256"}
        canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.assertEqual(first["sha256"], hashlib.sha256(canonical.encode()).hexdigest())
        self.assertEqual(rows[1]["vintage_id"], "DEMO_V1")

    def test_mutation_deletion_reorder_tail_mutation_and_whitespace_stop_without_append(self):
        from datumseal.seen import append_seen, load_seen, SeenStopped
        for period in ("2021", "2022", "2023"):
            self.add(period=period)
        original = self.log.read_bytes()
        lines = original.splitlines(keepends=True)
        mutations = [original.replace(b'2022', b'2025'), lines[0] + lines[2],
                     lines[1] + lines[0] + lines[2], original.replace(b'DEMO_READER', b'DEMO_OTHER'),
                     original[:-2], original.replace(b'{', b'{ ', 1), b'\n' + original]
        for raw in mutations:
            self.log.write_bytes(raw)
            with self.subTest(raw=raw[:25]):
                with self.assertRaises(SeenStopped):
                    load_seen(self.log)
                with self.assertRaises(SeenStopped):
                    append_seen(self.log, [entry()], generated_at=T3)
                self.assertEqual(self.log.read_bytes(), raw)

    def test_batch_invalid_entry_is_atomic_and_existing_record_is_not_replaced(self):
        from datumseal.seen import append_seen, SeenError
        self.add()
        original = self.log.read_bytes()
        with self.assertRaises(SeenError):
            append_seen(self.log, [entry(), dict(entry(), series=" ")], generated_at=T2)
        self.assertEqual(self.log.read_bytes(), original)

    def test_before_equal_after_freeze_and_exact_period_and_vintage(self):
        from datumseal.seen import check_seen
        self.add(seen_at=T1, vintage_id="DEMO_V1")
        for frozen, expected in ((T0, False), (T1, True), (T2, True)):
            result = check_seen(self.log, frozen_at=frozen, series=["DEMO_SERIES"], periods=["2023"], now=T3)
            self.assertEqual(result["exploratory"], expected)
            self.assertEqual(result["exit_code"], int(expected))
            self.assertEqual(result["label"], "既見データからの探索" if expected else None)
        self.assertFalse(check_seen(self.log, frozen_at=T2, series=["DEMO_OTHER"], now=T3)["exploratory"])
        self.assertFalse(check_seen(self.log, frozen_at=T2, series=["DEMO_SERIES"], periods=["2024"], now=T3)["exploratory"])
        self.assertFalse(check_seen(self.log, frozen_at=T2, series=["DEMO_SERIES"], vintage_id="DEMO_V2", now=T3)["exploratory"])
        self.add(vintage_id="DEMO_V2", seen_at=None)
        self.assertTrue(check_seen(self.log, frozen_at=T0, series=["DEMO_SERIES"], vintage_id="DEMO_V2", now=T3)["exploratory"])

    def test_unknown_vintage_or_period_matches_conservatively(self):
        from datumseal.seen import check_seen
        self.add(period=None)
        result = check_seen(self.log, frozen_at=T2, series=["DEMO_SERIES"], periods=["2024"], vintage_id="DEMO_V7", now=T3)
        self.assertTrue(result["exploratory"])

    def test_missing_uncertain_future_seen_time_and_clock_reversal_are_seen(self):
        from datumseal.seen import append_seen, check_seen
        for updates in ({"seen_at": None}, {"seen_at": T1, "clock_uncertain": True},
                        {"seen_at": T3}, {"seen_at": T1}):
            log = self.root / ("DEMO_" + str(len(list(self.root.iterdir()))) + ".jsonl")
            append_seen(log, [dict(entry(), **updates)], generated_at=T0 if updates == {"seen_at": T1} else T2)
            result = check_seen(log, frozen_at=T0, series=["DEMO_SERIES"], now=T2)
            self.assertTrue(result["exploratory"], updates)
            self.assertTrue(any(f["level"] == "continue" and f["code"] == "time_uncertain" for f in result["findings"]))
        self.add(seen_at=T1)
        append_seen(self.log, [dict(entry(), seen_at=T1)], generated_at=T0)
        self.assertTrue(check_seen(self.log, frozen_at=T0, now=T3)["exploratory"])

    def test_manual_json_array_and_jsonl_preserve_names_and_missing_time(self):
        from datumseal.seen import import_manual, load_seen, similar_series
        for suffix, text in (("json", json.dumps([entry(), dict(entry(), series="DEMO-SERIES", seen_at=None)])),
                             ("jsonl", json.dumps(dict(entry(), series="DEMO_series")) + "\n")):
            path = self.root / ("DEMO_manual." + suffix)
            path.write_text(text, encoding="utf-8")
            import_manual(self.log, path, generated_at=T2)
        rows = load_seen(self.log)
        self.assertEqual([r["series"] for r in rows], ["DEMO_SERIES", "DEMO-SERIES", "DEMO_series"])
        self.assertTrue(all(r["source"] == "manual" for r in rows))
        self.assertIsNone(rows[1]["seen_at"])
        pairs = similar_series(rows)
        self.assertIn(["DEMO-SERIES", "DEMO_SERIES"], pairs)

    def test_clock_reversal_also_marks_earlier_other_series_as_uncertain(self):
        from datumseal.seen import append_seen, check_seen
        append_seen(self.log, [dict(entry(), series="DEMO_A", seen_at=T2)], generated_at=T2)
        append_seen(self.log, [dict(entry(), series="DEMO_B", seen_at=T0)], generated_at=T0)
        result = check_seen(self.log, frozen_at=T1, series=["DEMO_A"], now=T3)
        self.assertTrue(result["exploratory"])
        self.assertEqual(result["exit_code"], 1)
        self.assertTrue(any(f["code"] == "time_uncertain" and f["where"] == "line:1" for f in result["findings"]))

    def test_manual_missing_time_defaults_null_and_invalid_import_is_not_partial(self):
        from datumseal.seen import import_manual, load_seen, SeenError
        path = self.root / "DEMO_manual.json"
        value = entry()
        del value["seen_at"]
        path.write_text(json.dumps([value]))
        import_manual(self.log, path, generated_at=T2)
        self.assertIsNone(load_seen(self.log)[0]["seen_at"])
        before = self.log.read_bytes()
        for raw in ('[{"series":"DEMO_X"}, {}]', '[NaN]', '{"series":"DEMO_A","series":"DEMO_B"}', '[' * 1500):
            path.write_text(raw)
            with self.subTest(raw=raw[:30]), self.assertRaises(SeenError):
                import_manual(self.log, path)
            self.assertEqual(self.log.read_bytes(), before)

    def test_symlink_hardlink_nonregular_and_busy_destinations_refused(self):
        import os
        from datumseal.seen import append_seen, SeenError
        self.add()
        before = self.log.read_bytes()
        link = self.root / "DEMO_link"
        link.symlink_to(self.log.name)
        with self.assertRaises(SeenError):
            append_seen(link, [entry()])
        hard = self.root / "DEMO_hard"
        os.link(self.log, hard)
        with self.assertRaises(SeenError):
            append_seen(hard, [entry()])
        fifo = self.root / "DEMO_fifo"
        os.mkfifo(fifo)
        with self.assertRaises(SeenError):
            append_seen(fifo, [entry()])
        self.assertEqual(self.log.read_bytes(), before)
        other = self.root / "DEMO_busy.jsonl"
        with patch("datumseal.seen.fcntl.flock", side_effect=BlockingIOError):
            with self.assertRaises(SeenError):
                append_seen(other, [entry()])

    def test_human_table_matches_bundled_demo(self):
        from tests.helpers import ROOT
        from datumseal.seen import load_seen, seen_table
        path = ROOT / "datumseal/examples/DEMO_seen_log.jsonl"
        expected = (ROOT / "datumseal/examples/DEMO_seen_table.md").read_text(encoding="utf-8")
        self.assertEqual(seen_table(load_seen(path)) + "\n", expected)
        row = self.add(series="DEMO_|\nSERIES")[0]
        self.assertIn('DEMO_', seen_table([row]))
        self.assertNotIn("|\nSERIES", seen_table([row]))
        row = self.add(series="DEMO_架空系列")[0]
        self.assertIn("DEMO_架空系列", seen_table([row]))


if __name__ == "__main__":
    unittest.main()
