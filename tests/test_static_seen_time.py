"""Sub-microsecond boundaries in synthetic seen records."""
import unittest

from datumseal.seen import append_seen, check_seen
from tests.helpers import fixture_directory
from tests.test_a4_seen import entry


class SeenTimeTests(unittest.TestCase):
    def check_boundary(self, seen, frozen, expected):
        log = fixture_directory() / "seen.jsonl"
        second = "2026-01-01T00:00:00."
        later = "2026-01-01T00:00:01Z"
        append_seen(log, [dict(entry(), seen_at=second + seen + "Z")], generated_at=later)
        result = check_seen(log, frozen_at=second + frozen + "+00:00", now=later)
        self.assertEqual(len(result["matches"]), expected)
        self.assertEqual(result["exit_code"], expected)

    def test_just_after_freeze(self):
        self.check_boundary("1234569", "123456", 0)

    def test_equal_with_trailing_zeroes(self):
        self.check_boundary("12345690", "1234569", 1)

    def test_before_precise_freeze(self):
        self.check_boundary("12345671", "12345672", 1)

    def test_after_precise_freeze(self):
        self.check_boundary("12345672000000000001", "12345672", 0)
