"""Execute the published examples and reject undocumented diagnostics, offline."""
import ast
import csv
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import venv


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("datumseal",)
CODE = re.compile(r"[a-z][a-z0-9_]*\Z")
CHAPTERS = ("01-start.md", "02-codes.md", "03-json.md", "04-stata-r.md", "05-record-packs.md")


def collect_codes(source):
    """Inspect diagnostic constructors, code fields, and table row reasons.

    Computed suffixes come from the source's membership guards. Unknown
    expressions fail closed rather than silently shrinking coverage. Forwarded
    codes originate in another constructor or in user-supplied record findings.
    """
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    domains = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.In):
            rhs = node.comparators[0]
            if isinstance(rhs, (ast.Tuple, ast.List, ast.Set)):
                values = {v.value for v in rhs.elts if isinstance(v, ast.Constant) and isinstance(v.value, str)}
                domains.setdefault(ast.unparse(node.left), set()).update(values)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == "next"
                and node.value.args and isinstance(node.value.args[0], ast.GeneratorExp)):
            generator = node.value.args[0]
            if isinstance(generator.elt, ast.Name):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        key = generator.elt.id + "['code']"
                        if key in domains:
                            domains[target.id + "['code']"] = domains[key]

    def values(node):
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) and CODE.fullmatch(node.value) else set()
        if isinstance(node, ast.IfExp):
            return values(node.body) | values(node.orelse)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            suffixes = domains.get(ast.unparse(node.right))
            parent = parents.get(node)
            while parent is not None:
                if isinstance(parent, ast.If):
                    test = parent.test
                    if (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.In)
                            and ast.unparse(test.left) == ast.unparse(node.right)
                            and isinstance(test.comparators[0], (ast.Tuple, ast.List, ast.Set))):
                        suffixes = {v.value for v in test.comparators[0].elts if isinstance(v, ast.Constant)}
                        break
                parent = parents.get(parent)
            if suffixes is None:
                suffixes = values(node.right)
            if not suffixes:
                raise AssertionError("Unresolved diagnostic suffix: " + ast.unparse(node.right))
            return {a + b for a in values(node.left) for b in suffixes}
        # These are forwarding sites, not additional diagnostic definitions.
        if ast.unparse(node) in {"code", "issue_code", "issue.code", "f['code']", "w['code']", "row.reason", "issue['code']"}:
            return set()
        raise AssertionError("Unresolved diagnostic expression: " + ast.unparse(node))

    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else ""
            index = {"finding": 1, "Issue": 1, "stopped": 0, "_stop": 0, "PackStopped": 0, "_error": 3}.get(name)
            if index is not None:
                arg = node.args[index] if len(node.args) > index else next(k.value for k in node.keywords if k.arg in {"code", "issue_code"})
                found.update(values(arg))
            if name == "dict":
                for keyword in node.keywords:
                    if keyword.arg == "code":
                        found.update(values(keyword.value))
            if name in {"InputRow", "Row", "replace"}:
                for keyword in node.keywords:
                    if keyword.arg in {"issue", "reason"} and isinstance(keyword.value, (ast.Constant, ast.IfExp)):
                        found.update(values(keyword.value))
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "code":
                    found.update(values(value))
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"MESSAGES", "details"} and isinstance(node.value, ast.Dict):
                    found.update(key.value for key in node.value.keys if isinstance(key, ast.Constant) and CODE.fullmatch(key.value))
                # New row reasons must be documented even before MESSAGES is updated.
                targets = target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]
                sources = node.value.elts if isinstance(node.value, (ast.Tuple, ast.List)) else [node.value]
                for left, right in zip(targets, sources):
                    if isinstance(left, ast.Name) and left.id in {"reason", "issue"}:
                        pending = [right]
                        while pending:
                            item = pending.pop()
                            if isinstance(item, ast.IfExp):
                                pending.extend((item.body, item.orelse))
                            elif isinstance(item, ast.Constant) and isinstance(item.value, str) and CODE.fullmatch(item.value):
                                found.add(item.value)
    return found


def code_rows(path):
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\| `([a-z][a-z0-9_]*)` \| (.*?) \| (.*?) \| (.*?) \|$", line)
        if match:
            if match[1] in rows:
                raise AssertionError("Duplicate code: " + match[1])
            rows[match[1]] = match.groups()[1:]
    return rows


def public_text(text):
    """Comments hold test data; fenced examples remain public text."""
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def shell_cases(text):
    """Match every public shell fence to one adjacent hidden expectation."""
    metadata = []

    def comment(match):
        body = match[1].strip()
        if body.startswith("DEMO_EXPECT "):
            metadata.append(json.loads(body.removeprefix("DEMO_EXPECT ")))
            return "\nEXPECT_INDEX_" + str(len(metadata) - 1) + "\n"
        return ""

    visible = re.sub(r"<!--(.*?)-->", comment, text, flags=re.S)
    fences = list(re.finditer(r"^```(?:sh|shell|bash)\n(.*?)^```", visible, re.M | re.S))
    used = []
    for match in fences:
        marker = re.search(r"EXPECT_INDEX_(\d+)\s*\Z", visible[:match.start()])
        if marker is None:
            raise AssertionError("Shell example without hidden expectation")
        index = int(marker[1])
        used.append(index)
        tail = visible[match.end():]
        output = re.match(r"\s*([^\n]+)\n\n```(jsonl|json|text)\n(.*?)\n```", tail, re.S)
        if output is None:
            raise AssertionError("Shell example without visible result")
        yield metadata[index], match[1].strip(), (output[2], output[3])
    if used != list(range(len(metadata))):
        raise AssertionError("Orphaned or repeated hidden expectation")


def shell_examples(text):
    for expected, script, _ in shell_cases(text):
        yield expected, script


def assert_subset(test, actual, excerpt):
    if isinstance(excerpt, dict):
        for key, value in excerpt.items():
            assert_subset(test, actual[key], value)
    elif isinstance(excerpt, list) and excerpt:
        test.assertGreaterEqual(len(actual), len(excerpt))
        for actual_item, shown_item in zip(actual, excerpt):
            assert_subset(test, actual_item, shown_item)
    else:
        test.assertEqual(actual, excerpt)


class DocumentationTests(unittest.TestCase):
    def test_readme_is_a_short_ledger_guide_without_development_details(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 120)
        ledger = text.split("## 改定の台帳 / Revision ledger", 1)[1]
        self.assertLessEqual(len(ledger.splitlines()), 12)
        for language in ("ja", "en"):
            for chapter in ("01-start.md", "05-record-packs.md"):
                self.assertIn(f"docs/{language}/{chapter}", ledger)
        self.assertIn("docs/dev/ledger-development.md", text)
        self.assertIsNone(re.search(r"datumseal/|datumseal/ledger/|datumseal/tables/|examples/|\.schema\.json",
                                    text.replace("https://github.com/vfsoftware/datumseal/blob/v0.3.0/", "")))
        self.assertIsNone(re.search(r"Schema の版の規則|schema_version|record_schema|group_for_change_type|envelope\(|load_schema\(", text))
        self.assertIsNone(re.search(r"物理行|終端|契約版|既見側|決定不能|入手済み|読書き|停止判定|比較不能", text))
        self.assertIsNone(re.search(r"^\|.*(?:preliminary|reclassification|seasonal_adjustment|rebasing|within_classification).*\|$", text, re.M))
        development = (ROOT / "docs/dev/ledger-development.md").read_text(encoding="utf-8")
        for detail in ("Schema の版の規則", "record_schema(5)", "envelope()", "load_schema()",
                       "group_for_change_type()", "datumseal/examples/DEMO_vintage_ledger_v5.jsonl"):
            self.assertIn(detail, development)
        for path in (ROOT / "docs").rglob("*.md"):
            if path.name != "05-record-packs.md":
                self.assertIsNone(re.search(r"^\| (?:preliminary|reclassification|seasonal_adjustment|rebasing) \|", path.read_text(), re.M), path)

    def test_first_release_changelog_describes_the_initial_release(self):
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        first_release = text.split("\n## 0.2.0\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("最初の公開版 / First public release", first_release)
        self.assertIsNone(re.search(r"以前は|加えました|追加しました|Previously|Added|now include", first_release, re.I))

    def test_bilingual_ledger_exit_explanations_and_invalid_record_row(self):
        for language, stop_terms, error_terms, one, two in (
            ("ja", ("必須項目の欠け", "選択肢の外の値", "invalid_record"),
             ("読めない", "壊れた JSON", "文字コード"), "終了コード1", "終了コード2"),
            ("en", ("Missing required fields", "values outside the allowed choices", "invalid_record"),
             ("Unreadable", "malformed JSON", "encoding errors"), "exit code 1", "exit code 2"),
        ):
            path = ROOT / "docs" / language / "02-codes.md"
            intro = public_text(path.read_text()).split("\n## ")[1]
            for terms, code in ((stop_terms, one), (error_terms, two)):
                matching = [line for line in intro.splitlines() if all(term in line for term in terms)]
                self.assertEqual(len(matching), 1, (language, terms))
                self.assertIn(code, matching[0])
                for action in ("validate", "asof", "last-revision"):
                    self.assertIn(action, matching[0])
            self.assertIn(one, code_rows(path)["invalid_record"][0])
            exception_terms = (("重複", "未来の改定開始", "記録自体の停止") if language == "ja" else
                               ("duplicates", "revision starts after release", "stopped records"))
            exception = [line for line in intro.splitlines() if all(term in line for term in exception_terms)]
            self.assertEqual(len(exception), 1)
            self.assertIn("`validate`" + (" は終了コード1" if language == "ja" else " gives exit code 1"), exception[0])
            self.assertIn("`asof`・`last-revision` は終了コード2" if language == "ja" else
                          "`asof` and `last-revision` give exit code 2", exception[0])
            self.assertNotIn("その他の不正", intro)
            self.assertNotIn("exit 2 for an invalid ledger", intro)

    def test_english_codes_explains_japanese_reason_text(self):
        text = public_text((ROOT / "docs/en/02-codes.md").read_text())
        self.assertIn("The `reason` text may be in Japanese.", text)

    def test_ledger_exit_codes_match_actual_cli_processes(self):
        from datumseal.contracts import validate_contract
        text = (ROOT / "docs/en/01-start.md").read_text()
        ledger = re.search(r"cat > DEMO_ledger.jsonl <<'DEMO_LEDGER'\n(.*?)\nDEMO_LEDGER", text, re.S)[1]
        row = json.loads(ledger.splitlines()[0])
        missing = {key: value for key, value in row.items() if key != "citation"}
        cases = [
            ("missing", json.dumps(missing) + "\n", 1, "invalid_record"),
            ("release", json.dumps(dict(row, release_kind="DEMO_UNKNOWN")) + "\n", 1, "invalid_record"),
            ("change", json.dumps(dict(row, change_types=["DEMO_UNKNOWN"])) + "\n", 1, "invalid_record"),
            ("duplicate", (json.dumps(row) + "\n") * 2, 1, "duplicate_record"),
            ("future", json.dumps(dict(row, revision_start="2027")) + "\n", 1, "revision_after_release"),
            ("stopped", json.dumps(dict(row, exit_code=1)) + "\n", 1, "record_stopped"),
            ("unreadable", None, 2, "file_error"),
            ("json", "{\n", 2, "invalid_json"),
            ("encoding", b"\xff\n", 2, "encoding_error"),
        ]
        with tempfile.TemporaryDirectory(prefix=".v6-exit-", dir=ROOT) as directory:
            for condition, content, expected, diagnostic in cases:
                path = Path(directory) / ("DEMO_" + condition + ".jsonl")
                if content is not None:
                    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
                for action in ("validate", "asof", "last-revision"):
                    with self.subTest(condition=condition, action=action):
                        actual_expected = (2 if action != "validate" and condition in {"duplicate", "future", "stopped"}
                                           else expected)
                        args = [sys.executable, "-B", "-m", "datumseal", "ledger", action, str(path), "--json"]
                        if action != "validate":
                            args += ["--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES", "--date", "2026-09-01"]
                        if action == "last-revision":
                            args += ["--period", "1995"]
                        run = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=10)
                        self.assertEqual(run.returncode, actual_expected, run.stdout + run.stderr)
                        self.assertEqual(run.stderr, "")
                        self.assertEqual(len(run.stdout.splitlines()), 1)
                        value = json.loads(run.stdout)
                        validate_contract(value, value["type"])
                        self.assertEqual(value["exit_code"], run.returncode)
                        self.assertEqual(value["findings"][0]["code"], diagnostic)
                        self.assertFalse(value.get("records"))
                        self.assertIsNone(value.get("selected"))

    def test_hidden_contract_parser_rejects_missing_or_orphaned_metadata(self):
        valid = ('<!-- DEMO_EXPECT {"exit_code":0,"stdout":"hi\\n"} -->\n'
                 '```sh\necho hi\n```\n\nOn success:\n\n```text\nhi\n```\n')
        self.assertEqual(list(shell_cases(valid)),
                         [({"exit_code": 0, "stdout": "hi\n"}, "echo hi", ("text", "hi"))])
        for text in (
            '```bash\necho hi\n```',
            '```sh\necho hi\n```',
            '<!-- DEMO_EXPECT {"exit_code":0,"stdout":"hi\\n"} -->',
            '# DEMO_EXPECT {}\n```sh\necho hi\n```',
            valid + '<!-- DEMO_EXPECT {"exit_code":0} -->',
            '<!-- DEMO_EXPECT {"exit_code":0} -->\n' + valid,
            valid.replace('```text\nhi\n```', ''),
        ):
            with self.assertRaises(AssertionError):
                list(shell_examples(text))

    def test_start_installation_version_and_small_first_example(self):
        import tomllib
        version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        wheel = "datumseal-" + version + "-py3-none-any.whl"
        for language in ("ja", "en"):
            text = (ROOT / "docs" / language / "01-start.md").read_text()
            visible = public_text(text)
            examples = list(shell_examples(text))
            self.assertEqual(examples[0][1], "python3 --version")
            self.assertEqual(examples[1], ({"exit_code": 0, "stdout": version + "\n"}, "datumseal --version"))
            self.assertIn("uv tool install " + wheel, visible)
            self.assertIn(".venv/bin/pip install " + wheel, visible)
            self.assertNotIn("pip install --user", visible)
            self.assertIn("xlrd", visible)
            self.assertNotIn("PYTHONPATH", visible)
            self.assertNotIn("pipx", visible)
            self.assertNotIn("python3 -m datumseal", "\n".join(script for _, script in examples))
            self.assertTrue(examples[2][1].startswith("printf "))
            self.assertIn("datumseal read DEMO_table.csv --encoding utf-8 --json", examples[3][1])
            self.assertNotIn("<<", examples[2][1] + examples[3][1])
            self.assertEqual(len(re.findall(r"5分|five.minutes", visible, re.I)), 1)
        readme = (ROOT / "README.md").read_text()
        self.assertIn("`uv tool install datumseal`", readme)
        self.assertIn("`.venv/bin/pip install datumseal`", readme)
        for language in ("ja", "en"):
            text = (ROOT / "docs" / language / "01-start.md").read_text()
            shared = [script for _, script in shell_examples(text)
                      if script.startswith(("datumseal freeze DEMO_study --output DEMO_manifest.json", "datumseal verify DEMO_manifest.json"))]
            self.assertEqual(len(shared), 2)
            for script in shared:
                self.assertIn(script + "\n", readme)
        self.assertIn("docs/ja/01-start.md", "\n".join(readme.splitlines()[:3]))
        self.assertIn("docs/en/01-start.md", "\n".join(readme.splitlines()[:3]))
        self.assertIn("最初の公開版", (ROOT / "CHANGELOG.md").read_text())

    def test_short_ledger_and_hidden_commands_cover_selection_cases(self):
        schema = json.loads((ROOT / "datumseal/ledger/record.v5.schema.json").read_text())
        for language in ("ja", "en"):
            text = (ROOT / "docs" / language / "01-start.md").read_text()
            examples = list(shell_examples(text))
            ledgers = re.findall(r"cat > DEMO_ledger.jsonl <<'DEMO_LEDGER'\n(.*?)\nDEMO_LEDGER", text, re.S)
            self.assertEqual(len(ledgers), 1)
            rows = [json.loads(line) for line in ledgers[0].splitlines()]
            self.assertEqual(len(rows), 2)
            self.assertEqual([row["vintage_id"] for row in rows], ["DEMO_BENCHMARK", "DEMO_ANNUAL"])
            self.assertEqual([row["release_kind"] for row in rows], ["comprehensive", "annual"])
            self.assertEqual([row["change_types"] for row in rows], [["reclassification"], ["data_update"]])
            for row in rows:
                self.assertEqual(set(row), set(schema["required"]))
                self.assertEqual(set(row["citation"]), set(schema["properties"]["citation"]["required"]))
                self.assertTrue(json.dumps(row, ensure_ascii=False).isascii())
                self.assertEqual(text.count(json.dumps(row, separators=(",", ":"))), 1)
            commands = [(expected, script) for expected, script in examples
                        if script.startswith("datumseal ledger ")]
            self.assertGreaterEqual(len(commands), 7)
            for action in ("validate", "asof", "last-revision"):
                self.assertTrue(any(script.startswith("datumseal ledger " + action + " ")
                                    and expected["exit_code"] == 0 for expected, script in commands))
            for vintage in ("DEMO_BENCHMARK", "DEMO_ANNUAL"):
                self.assertTrue(any("last-revision" in script and expected.get("selected.vintage_id") == vintage
                                    and expected.get("partial") is False for expected, script in commands))
            self.assertTrue(any("--base DEMO_BASE_2015" in script and expected.get("selected.vintage_id") == "DEMO_BENCHMARK"
                                for expected, script in commands))
            self.assertTrue(any(expected.get("findings.0.code") == "unknown_revision_end"
                                and expected["exit_code"] == 1 for expected, _ in commands))
            self.assertTrue(any("--period 1980" in script and expected.get("found") is False
                                and expected.get("selected", "missing") is None for expected, script in commands))
            self.assertIn("05-record-packs.md#", public_text(text))

    def test_ledger_value_tables_match_schema_and_input_aliases(self):
        from datumseal.ledger.ledger import RELEASE_KIND_ALIASES, CHANGE_TYPE_ALIASES, group_for_change_type
        schema = json.loads((ROOT / "datumseal/ledger/record.v5.schema.json").read_text())

        def rows(text, heading):
            section = text.split("### " + heading, 1)[1]
            table = re.search(r"^\|[^\n]+\n\|[- :|]+\n((?:\|[^\n]+\n?)+)", section, re.M)
            self.assertIsNotNone(table, heading)
            return [tuple(cell.strip().strip("`") for cell in line.strip("|").split("|"))
                    for line in table[1].splitlines()]

        release = {canonical: alias for alias, canonical in RELEASE_KIND_ALIASES.items()}
        changes = {canonical: alias for alias, canonical in CHANGE_TYPE_ALIASES.items()}
        for field, aliases, width in (("release_kind", release, 2), ("change_type", changes, 3)):
            prop = schema["properties"]["release_kind"] if width == 2 else schema["properties"]["change_types"]["items"]
            self.assertEqual(set(prop["enum"]), set(aliases))
            definition = schema["$defs"][field + "_input"]
            self.assertEqual(set(definition["enum"]), set(aliases) | set(aliases.values()))
            schema_pairs = dict((canonical, alias.strip()) for alias, canonical in
                                re.findall(r"([^;]+?) -> ([a-z_]+)(?:;|$)", definition["description"]))
            self.assertEqual(schema_pairs, aliases)
            expected = {(canonical, alias) if width == 2 else (canonical, alias, group_for_change_type(canonical))
                        for canonical, alias in aliases.items()}
            for text in ((ROOT / "docs" / lang / "05-record-packs.md").read_text() for lang in ("ja", "en")):
                actual = rows(text, "release_kind" if width == 2 else "change_types")
                self.assertEqual(len(actual), len(expected))
                self.assertEqual(set(actual), expected)
            if width == 3:
                self.assertEqual({row[2] for row in expected}, set(schema["$defs"]["group"]["enum"]))
        for language, heading in (("ja", "## 台帳に書く値"), ("en", "## Values to write in the ledger")):
            text = (ROOT / "docs" / language / "05-record-packs.md").read_text()
            self.assertIn(heading, text)
            for word in ("seasonal_adjustment", "rebasing", "presentation", "source_data", "v5", "invalid_record"):
                self.assertIn(word, public_text(text))

    def test_no_test_markers_inside_any_document_code_fence(self):
        for path in (ROOT / "docs").rglob("*.md"):
            for block in re.findall(r"^```[^\n]*\n(.*?)^```", path.read_text(), re.M | re.S):
                self.assertIsNone(re.search(r"DEMO_EXPECT|stdout_contains", block), path.relative_to(ROOT))

    def test_english_start_and_pack_examples_have_english_values(self):
        for chapter in ("01-start.md", "05-record-packs.md"):
            text = (ROOT / "docs/en" / chapter).read_text()
            for block in re.findall(r"^```[^\n]*\n(.*?)^```", text, re.M | re.S):
                self.assertTrue(block.isascii(), chapter)
            self.assertNotIn("DEMO_COMPAT", text)

    def test_documented_invalid_records_stop_all_ledger_commands_with_one(self):
        from contextlib import redirect_stdout, redirect_stderr
        from datumseal.cli import main
        from datumseal.contracts import validate_contract
        schema = json.loads((ROOT / "datumseal/ledger/record.v5.schema.json").read_text())
        text = (ROOT / "docs/en/01-start.md").read_text()
        ledger = re.search(r"cat > DEMO_ledger.jsonl <<'DEMO_LEDGER'\n(.*?)\nDEMO_LEDGER", text, re.S)[1]
        row = json.loads(ledger.splitlines()[0])
        invalid = []
        for field in schema["required"]:
            value = json.loads(json.dumps(row))
            del value[field]
            invalid.append(("missing " + field, value))
        for field in schema["properties"]["citation"]["required"]:
            value = json.loads(json.dumps(row))
            del value["citation"][field]
            invalid.append(("missing citation." + field, value))
        invalid.extend((
            ("unknown release kind", dict(row, release_kind="DEMO_UNKNOWN")),
            ("unknown change type", dict(row, change_types=["DEMO_UNKNOWN"])),
        ))
        with tempfile.TemporaryDirectory(prefix=".v6-invalid-", dir=ROOT) as directory:
            path = Path(directory) / "DEMO_invalid.jsonl"
            for condition, value in invalid:
                path.write_text(json.dumps(value) + "\n", encoding="utf-8")
                for action in ("validate", "asof", "last-revision"):
                    with self.subTest(condition=condition, action=action):
                        args = ["ledger", action, str(path), "--json"]
                        if action != "validate":
                            args += ["--statistic", "DEMO_STATISTIC", "--series", "DEMO_SERIES", "--date", "2026-09-01"]
                        if action == "last-revision":
                            args += ["--period", "1995"]
                        out, err = io.StringIO(), io.StringIO()
                        with redirect_stdout(out), redirect_stderr(err):
                            code = main(args)
                        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
                        self.assertEqual(len(out.getvalue().splitlines()), 1)
                        result = json.loads(out.getvalue())
                        validate_contract(result, result["type"])
                        self.assertEqual(result["exit_code"], 1)
                        self.assertEqual(result["findings"][0]["code"], "invalid_record")
                        self.assertEqual(result["findings"][0]["level"], "stop")
                        self.assertFalse(result.get("records"))
                        self.assertIsNone(result.get("selected"))

    def test_grouped_codes_and_concrete_remedies_use_real_cli_options(self):
        run = subprocess.run([sys.executable, "-B", "-m", "datumseal", "read", "--help"],
                             cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        for language in ("ja", "en"):
            path = ROOT / "docs" / language / "02-codes.md"
            text = public_text(path.read_text())
            groups = re.findall(r"^### (.*?)\n(.*?)(?=^### |^## |\Z)", text, re.M | re.S)
            self.assertEqual(len(groups), 7)
            for label in ("read", "freeze", "seen", "ledger"):
                self.assertTrue(any(label in heading for heading, _ in groups))
            markers = set(re.findall(r"^\| `([a-z_]+)` \|", groups[-1][1], re.M))
            self.assertEqual(markers, {"header", "note", "blank", "preamble", "selected"})
            rows = code_rows(path)
            self.assertIn("--encoding cp932", rows["input_error"][2])
            self.assertIn("Excel", rows["formula"][2])
            self.assertIn("--header-rows 2", rows["merged_cells"][2])
            self.assertIn("UTF-8", rows["encoding_error"][2])
            self.assertIn("--help", rows["usage_error"][2])
            for code in ("input_error", "merged_cells"):
                for option in re.findall(r"--[a-z-]+", rows[code][2]):
                    self.assertIn(option, run.stdout)
            self.assertTrue(any("--encoding cp932" in script for _, script in shell_examples(path.read_text())))

    def test_output_options_have_executable_examples_in_both_languages(self):
        for language in ("ja", "en"):
            for chapter in ("01-start.md", "02-codes.md", "04-stata-r.md"):
                with self.subTest(language=language, chapter=chapter):
                    examples = list(shell_examples((ROOT / "docs" / language / chapter).read_text(encoding="utf-8")))
                    scripts = "\n".join(script for _, script in examples)
                    for option in ("--out", "--force", "--format csv"):
                        self.assertIn(option, scripts)
                    self.assertTrue(any("json_file" in expected for expected, _ in examples))
                    self.assertTrue(any("csv_rows" in expected for expected, _ in examples))
                    if chapter == "02-codes.md":
                        self.assertTrue(any(expected["exit_code"] == 2 for expected, _ in examples))

    def test_stata_r_documented_commands_match_shipped_examples(self):
        for language in ("ja", "en"):
            text = (ROOT / "docs" / language / "04-stata-r.md").read_text(encoding="utf-8")
            for filename, fence, pattern in (
                ("DEMO_call.R", "r", r"^DEMO_\w+_COMMAND <- .*$"),
                ("DEMO_call.do", "stata", r"^local DEMO_\w+_COMMAND .*$"),
            ):
                with self.subTest(language=language, sample=filename):
                    self.assertIn("../../examples/stata_r/" + filename, text)
                    sample = (ROOT / "examples/stata_r" / filename).read_text(encoding="utf-8")
                    blocks = re.findall(r"^```" + fence + r"\n(.*?)^```", text, re.M | re.S)
                    self.assertTrue(blocks)
                    for block in blocks:
                        self.assertIn(block.strip(), sample)
                    self.assertEqual(re.findall(pattern, "\n".join(blocks), re.M), re.findall(pattern, sample, re.M))
                    self.assertEqual(len(re.findall(pattern, sample, re.M)), 2)

    def test_five_matching_chapters(self):
        for language in ("ja", "en"):
            self.assertEqual(sorted(p.name for p in (ROOT / "docs" / language).glob("*.md")), list(CHAPTERS))
        for name in CHAPTERS:
            self.assertTrue((ROOT / "docs/ja" / name).read_text(encoding="utf-8").strip())
            self.assertTrue((ROOT / "docs/en" / name).read_text(encoding="utf-8").strip())
            self.assertEqual(list(shell_examples((ROOT / "docs/ja" / name).read_text(encoding="utf-8"))),
                             list(shell_examples((ROOT / "docs/en" / name).read_text(encoding="utf-8"))))

    def test_every_source_code_has_meaning_and_remedy_in_both_languages(self):
        codes = set()
        for package in PACKAGES:
            for path in (ROOT / package).rglob("*.py"):
                codes.update(collect_codes(path.read_text(encoding="utf-8")))
        self.assertIn("pack_manifest", codes)
        self.assertIn("judgment_code_mismatch", codes)
        self.assertIn("vintage_ambiguous_release", codes)
        for language in ("ja", "en"):
            rows = code_rows(ROOT / "docs" / language / "02-codes.md")
            self.assertEqual(set(rows), codes)
            for cells in rows.values():
                self.assertTrue(all(cell.strip() for cell in cells))
        self.assertEqual(set(code_rows(ROOT / "docs/ja/02-codes.md")), set(code_rows(ROOT / "docs/en/02-codes.md")))

    def test_code_collector_detects_additions_and_rejects_unknown_computation(self):
        source = '''
finding("stop", "new_finding", "", "")
Issue(1, "new_ledger_issue", "", "")
_stop("new_pack_stop", "", "")
_error("read", 2, "", "new_cli_error")
x = {"code": "new_field"}
x = dict(code="new_manifest_code")
MESSAGES = {"new_row_reason": "message"}
reason, problem = "new_assigned_reason", True
row = InputRow(1, (), issue="new_reader_issue")
if status in ("one", "two"):
    finding("stop", "computed_" + status, "", "")
'''
        self.assertEqual(collect_codes(source), {"new_finding", "new_ledger_issue", "new_pack_stop", "new_cli_error", "new_field", "new_manifest_code", "new_row_reason", "new_assigned_reason", "new_reader_issue", "computed_one", "computed_two"})
        with self.assertRaisesRegex(AssertionError, "Unresolved diagnostic"):
            collect_codes('finding("stop", make_unknown_code(), "", "")')

    def test_public_text_has_no_private_or_internal_markers(self):
        forbidden = re.compile(r"/" + r"Users/|マイ" + r"ド" + r"ライブ|研究" + r"部|(?<![A-Za-z0-9])(?:U[2-9]|J[2-4])(?![0-9])|需要" + r"制約|GPT|rkt|skt|R03(?:[0-9]{2}|xx)", re.I)
        paths = [ROOT / "README.md", ROOT / "CHANGELOG.md", ROOT / "THIRD_PARTY.md",
                 ROOT / "SECURITY.md", ROOT / "LICENSE", ROOT / "pyproject.toml",
                 *(ROOT / "docs").rglob("*")]
        for path in paths:
            if path.is_file():
                content = path.read_text(encoding="utf-8")
                self.assertIsNone(forbidden.search(content), path.relative_to(ROOT))
                self.assertIsNone(re.search(r"DEMO_EXPECT|stdout_contains", public_text(content)), path.relative_to(ROOT))
        self.assertLessEqual(len((ROOT / "README.md").read_text(encoding="utf-8").splitlines()), 120)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"回|A[1-4]|U-0[0-9]|部門", changelog))
        import tomllib
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        self.assertIn("## " + version, changelog)

    def test_schema_links_cover_every_bundled_schema_and_resolve(self):
        schemas = {p.relative_to(ROOT).as_posix() for package in PACKAGES for p in (ROOT / package).rglob("*.schema.json")}
        for language in ("ja", "en"):
            path = ROOT / "docs" / language / "03-json.md"
            links = re.findall(r"\]\(([^)]+\.schema\.json)\)", path.read_text(encoding="utf-8"))
            resolved = {(path.parent / target).resolve().relative_to(ROOT).as_posix() for target in links}
            self.assertEqual(resolved, schemas)
        for path in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]:
            for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", path.read_text(encoding="utf-8")):
                if "://" not in target:
                    self.assertTrue((path.parent / target).exists(), (path.relative_to(ROOT), target))

    def test_all_shell_examples_run_in_empty_workspaces_offline(self):
        for language in ("ja", "en"):
            executed = 0
            commands = set()
            for name in CHAPTERS:
                path = ROOT / "docs" / language / name
                examples = list(shell_cases(path.read_text(encoding="utf-8")))
                if not examples:
                    continue
                with tempfile.TemporaryDirectory(prefix=".v6-demo-", dir=ROOT) as directory:
                    work = Path(directory) / "DEMO_workspace"
                    work.mkdir()
                    helpers = Path(directory) / "DEMO_tools"
                    helpers.mkdir()
                    # sitecustomize is inherited by every Python spawned via sh.
                    (helpers / "sitecustomize.py").write_text('import sys\ndef deny(event, args):\n    if event.startswith("socket."):\n        raise RuntimeError("DEMO_NETWORK_DENIED")\nsys.addaudithook(deny)\n', encoding="utf-8")
                    shell_python = sys.executable
                    if name == "05-record-packs.md":
                        # Model uv tool install: the CLI can import Datumseal, the shell's Python cannot.
                        plain_env = Path(directory) / "DEMO_python"
                        venv.EnvBuilder().create(plain_env)
                        shell_python = str(plain_env / "bin" / "python3")
                    for executable, interpreter, suffix in (
                        ("python3", shell_python, ""), ("datumseal", sys.executable, " -m datumseal")
                    ):
                        wrapper = helpers / executable
                        environment = ""
                        if name == "05-record-packs.md" and executable == "python3":
                            environment = "PYTHONPATH=" + shlex.quote(str(helpers)) + " "
                        wrapper.write_text("#!/bin/sh\n" + environment + "exec "
                                           + shlex.quote(interpreter) + " -B" + suffix + ' "$@"\n',
                                           encoding="utf-8")
                        wrapper.chmod(0o700)
                    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join((str(helpers), str(ROOT))), TMPDIR=directory, PATH=str(helpers) + os.pathsep + os.environ.get("PATH", ""))
                    probe = subprocess.run(["/bin/sh", "-c", "python3 -c 'import socket; socket.socket()'"], cwd=work, env=env, capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(probe.returncode, 0)
                    self.assertIn("DEMO_NETWORK_DENIED", probe.stderr)
                    if name == "05-record-packs.md":
                        probe = subprocess.run(
                            ["python3", "-c", "import datumseal"], cwd=work, env=env,
                            capture_output=True, text=True, timeout=10,
                        )
                        self.assertNotEqual(probe.returncode, 0)
                        self.assertIn("No module named 'datumseal'", probe.stderr)
                    for expected, script, (output_kind, excerpt) in examples:
                        with self.subTest(language=language, chapter=name, example=executed):
                            self.assertTrue(script)
                            self.assertIn("exit_code", expected)
                            self.assertGreater(len(expected), 1, "Also document main output")
                            run = subprocess.run(["/bin/sh", "-eu", "-c", script], cwd=work, env=env, capture_output=True, text=True, timeout=20)
                            self.assertEqual(run.returncode, expected["exit_code"], run.stdout + run.stderr)
                            if output_kind == "json":
                                assert_subset(self, json.loads(run.stdout), json.loads(excerpt))
                            elif output_kind == "jsonl":
                                lines = [json.loads(line) for line in run.stdout.splitlines()]
                                shown = [json.loads(line) for line in excerpt.splitlines()]
                                self.assertEqual(len(lines), len(shown))
                                for actual, snippet in zip(lines, shown):
                                    assert_subset(self, actual, snippet)
                            elif "stdout_python_version" in expected:
                                self.assertEqual(run.stdout, "Python " + sys.version.split()[0] + "\n")
                                self.assertRegex(excerpt, r"^Python 3\.(?:1[1-9]|[2-9][0-9])\.[0-9]+$")
                            elif run.stdout:
                                self.assertIn(excerpt + "\n", run.stdout)
                            else:
                                self.assertIn(excerpt, {"（画面への表示はありません）", "(no output)"})
                            if "stderr_contains" in expected:
                                self.assertIn(expected["stderr_contains"], run.stderr)
                            for missing in expected.get("absent_files", []):
                                self.assertFalse((work / missing).exists(), missing)
                            for kind in ("json_file", "csv_file"):
                                if kind in expected:
                                    self.assertTrue((work / expected[kind]).is_file(), expected[kind])
                            if "json_file" in expected:
                                saved = json.loads((work / expected["json_file"]).read_text(encoding="utf-8"))
                                from datumseal.seen_contracts import validate_contract
                                validate_contract(saved, saved["type"])
                                for key, wanted in expected["result"].items():
                                    actual = saved
                                    for part in key.split("."):
                                        actual = actual[int(part)] if isinstance(actual, list) else actual[part]
                                    self.assertEqual(actual, wanted, key)
                            if "csv_rows" in expected:
                                content = ((work / expected["csv_file"]).read_text(encoding="utf-8")
                                           if "csv_file" in expected else run.stdout)
                                reader = csv.DictReader(io.StringIO(content))
                                self.assertEqual(reader.fieldnames, ["level", "code", "reason", "where"])
                                rows = list(reader)
                                self.assertEqual(len(rows), len(expected["csv_rows"]))
                                for row, wanted in zip(rows, expected["csv_rows"]):
                                    for key, value in wanted.items():
                                        self.assertEqual(row[key], value)
                                    self.assertTrue(row["reason"])
                                    self.assertTrue(row["where"])
                            if "stdout" in expected:
                                self.assertEqual(run.stdout, expected["stdout"])
                            elif "json_lines" in expected:
                                values = [json.loads(line) for line in run.stdout.splitlines()]
                                self.assertEqual(len(values), len(expected["json_lines"]))
                                from datumseal.seen_contracts import validate_contract
                                for value, fields in zip(values, expected["json_lines"]):
                                    validate_contract(value, value["type"])
                                    for key, wanted in fields.items():
                                        actual = value
                                        for part in key.split("."):
                                            actual = actual[int(part)] if isinstance(actual, list) else actual[part]
                                        self.assertEqual(actual, wanted, key)
                            elif "stdout_python_version" in expected:
                                self.assertEqual(run.stdout, "Python " + sys.version.split()[0] + "\n")
                            elif "stdout_contains" in expected:
                                self.assertIn(expected["stdout_contains"], run.stdout)
                            elif "csv_rows" not in expected:
                                self.assertEqual(len(run.stdout.splitlines()), 1, run.stdout)
                                value = json.loads(run.stdout)
                                from datumseal.seen_contracts import validate_contract
                                validate_contract(value, value["type"])
                                for key, wanted in expected.items():
                                    actual = value
                                    for part in key.split("."):
                                        actual = actual[int(part)] if isinstance(actual, list) else actual[part]
                                    self.assertEqual(actual, wanted, key)
                            for match in re.findall(r"(?:datumseal|python3 -m datumseal) ([a-z-]+(?: (?:validate|asof|last-revision|add|check|list))?)", script):
                                commands.add(match)
                            executed += 1
            self.assertGreaterEqual(executed, 15)
            self.assertTrue({"read", "freeze", "verify", "ledger validate", "ledger asof", "ledger last-revision", "seen add", "seen check", "seen list"} <= commands)


if __name__ == "__main__":
    unittest.main()
