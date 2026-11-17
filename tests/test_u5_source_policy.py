"""C2/P-01: source, tests, examples, README and reports stay synthetic."""
import os
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
# Split search needles so the policy test does not contain its own forbidden
# literal; these are search instructions, never fixture names or author data.
PERSONAL_PREFIX = "/" + "Users/"
FORBIDDEN = (PERSONAL_PREFIX, "マイ" + "ド" + "ライブ", "研究" + "部")
GENERATED_DIRS = {"build", "dist", "__pycache__", "node_modules"}
TEXT_SUFFIXES = {".py", ".json", ".jsonl", ".md", ".toml", ".sh", ".txt", ".rst", ".yaml", ".yml"}


def source_files():
    for directory, children, files in os.walk(ROOT, followlinks=False):
        children[:] = sorted(
            name for name in children
            if not name.startswith(".") and name not in GENERATED_DIRS
            and not name.endswith(".egg-info")
            and not (Path(directory) / name).is_symlink()
        )
        for name in sorted(files):
            path = Path(directory) / name
            if not path.is_symlink() and (path.suffix in TEXT_SUFFIXES or name == "LICENSE"):
                yield path


def policy_hits(text, *, markdown=False):
    hits = []
    fenced = False
    fence_char = None
    for number, original in enumerate(text.splitlines(), 1):
        line = original
        fence = re.match(r"^\s*(`{3,}|~{3,})", line) if markdown else None
        if fence:
            if not fenced:
                fenced, fence_char = True, fence[1][0]
            elif fence[1][0] == fence_char:
                fenced, fence_char = False, None
        # The only exception is a standalone inline-code search needle in
        # explanatory Markdown prose, never an actual path or fenced code.
        if markdown and not fenced and re.search("検索|検査|確認|決め打ち|構文", line):
            line = line.replace("`" + PERSONAL_PREFIX + "`", "")
        for index, needle in enumerate(FORBIDDEN):
            if needle in line:
                hits.append((number, index))
    return hits


class SourcePolicyTests(unittest.TestCase):
    def test_code_tests_examples_readme_and_reports_have_no_personal_markers(self):
        # Exercise the exception too: an explanation must not hide an actual
        # path on the same line, in source, or inside a fenced code block.
        explanation = "検索の説明 `" + PERSONAL_PREFIX + "` の決め打ちを検査する。"
        self.assertEqual(policy_hits(explanation, markdown=True), [])
        self.assertTrue(policy_hits(explanation, markdown=False))
        self.assertTrue(policy_hits(explanation + PERSONAL_PREFIX + "DEMO_person/data", markdown=True))
        self.assertTrue(policy_hits("```python\n" + explanation + "\n```", markdown=True))
        for needle in FORBIDDEN:
            self.assertTrue(policy_hits("DEMO_" + needle, markdown=True))
        paths = list(source_files())
        relative_paths = {path.relative_to(ROOT).as_posix() for path in paths}
        self.assertIn("README.md", relative_paths)
        for document in ("LICENSE", "THIRD_PARTY.md", "SECURITY.md", "CHANGELOG.md"):
            self.assertIn(document, relative_paths)
        for directory in ("datumseal/", "datumseal/tables/", "datumseal/ledger/", "tests/", "examples/"):
            self.assertTrue(any(path.startswith(directory) for path in relative_paths), directory)
        failures = []
        for path in paths:
            for line, marker in policy_hits(path.read_text(encoding="utf-8"), markdown=path.suffix == ".md"):
                # Do not echo potentially private source contents into logs.
                failures.append((path.relative_to(ROOT).as_posix(), line, marker))
        self.assertEqual(failures, [], "(relative file, line, search marker index)")


if __name__ == "__main__":
    unittest.main()
