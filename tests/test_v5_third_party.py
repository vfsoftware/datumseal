"""V-05: dependency-to-notice coverage and offline wheel license readback."""
from email.parser import BytesParser
import importlib.metadata as metadata
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]


def canonical_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement):
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9_.-]*)", requirement)
    if not match:
        raise AssertionError(f"Unrecognized requirement: {requirement!r}")
    return canonical_name(match[1])


def base_requirements(requirements):
    # Include every environment branch, but not dependencies of optional extras.
    return [item for item in requirements
            if not re.search(r"\bextra\b", item.partition(";")[2])]


def license_family(value):
    aliases = {"MIT": "MIT", "BSD": "BSD", "BSD-3-Clause": "BSD",
               "BSD-4-Clause": "BSD", "BSD License": "BSD",
               "PSF": "PSF", "PSF-2.0": "PSF",
               "Python Software Foundation License": "PSF"}
    if value.strip() not in aliases:
        raise AssertionError(f"Unreviewed license: {value!r}")
    return aliases[value.strip()]


def installed_license(distribution):
    info = distribution.metadata
    value = info.get("License-Expression") or info.get("License")
    if value:
        return license_family(value)
    classifiers = [item.rsplit(" :: ", 1)[-1]
                   for item in info.get_all("Classifier", [])
                   if item.startswith("License :: OSI Approved :: ")]
    if len(classifiers) != 1:
        raise AssertionError(f"Missing or ambiguous license: {info['Name']}")
    return license_family(classifiers[0])


def notice_info(text, name):
    # Accept normalized PyPI spellings and the existing Japanese prose format.
    pattern = r"[-_.]+".join(map(re.escape, canonical_name(name).split("-")))
    token = rf"(?<![A-Za-z0-9_.-]){pattern}(?![A-Za-z0-9_.-])"
    text = text.replace("`", "")
    versions = set(re.findall(token + r"(?:\s*==\s*|\s+)(\d+(?:\.\d+)+)(?![\d.])",
                              text, re.I))
    licenses = re.findall(token + r"(?:\s+\d+(?:\.\d+)+)?\s*[（(]([^、）)]+)",
                          text, re.I)
    if not versions or not licenses:
        raise AssertionError(f"Notice missing name, version or license: {name}")
    return versions, {license_family(value) for value in licenses}


def xlrd_license_bytes(distribution):
    paths = [path for path in distribution.files or ()
             if ".dist-info/" in str(path)
             and Path(path).name.upper().startswith("LICENSE")]
    if not paths:
        raise AssertionError("xlrd dist-info license is missing")
    return [distribution.locate_file(path).read_bytes() for path in paths]


class ThirdPartyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        cls.lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
        cls.notice = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
        cls.packages = {canonical_name(item["name"]): item for item in cls.lock["package"]}
        cls.product_name = canonical_name(cls.project["project"]["name"])

    def distribution_or_skip(self, name):
        try:
            return metadata.distribution(name)
        except metadata.PackageNotFoundError:
            self.skipTest(f"{name} is not installed; lock/notice checks still run")

    def test_runtime_and_test_dependency_boundaries(self):
        project = self.project["project"]
        self.assertEqual(project["dependencies"], ["xlrd==2.0.2"])
        self.assertEqual(project["optional-dependencies"]["test"], ["jsonschema==4.26.0"])
        product = self.packages[self.product_name]
        self.assertEqual({item["name"] for item in product["dependencies"]}, {"xlrd"})
        self.assertEqual({item["name"] for item in product["optional-dependencies"]["test"]},
                         {"jsonschema"})
        for requirement in project["dependencies"] + project["optional-dependencies"]["test"]:
            name = requirement_name(requirement)
            self.assertEqual(requirement, f"{name}=={self.packages[name]['version']}")

    def test_every_locked_dependency_has_notice_and_locked_version(self):
        # Forward coverage: iterate actual dependencies, never just listed notices.
        dependencies = {name for name in self.packages if name != self.product_name}
        dependencies.update(requirement_name(item) for item in self.project["project"]["dependencies"])
        dependencies.update(requirement_name(item) for item in
                            self.project["project"]["optional-dependencies"]["test"])
        for name in sorted(dependencies):
            with self.subTest(package=name):
                versions, _ = notice_info(self.notice, name)
                self.assertEqual(versions, {self.packages[name]["version"]})
                for child in self.packages[name].get("dependencies", []):
                    self.assertIn(canonical_name(child["name"]), dependencies)

    def test_installed_metadata_matches_lock_notice_and_dependency_coverage(self):
        for name in sorted(self.packages.keys() - {self.product_name}):
            with self.subTest(package=name):
                distribution = self.distribution_or_skip(name)
                self.assertEqual(canonical_name(distribution.metadata["Name"]), name)
                self.assertEqual(distribution.version, self.packages[name]["version"])
                versions, licenses = notice_info(self.notice, name)
                self.assertEqual(versions, {distribution.version})
                self.assertEqual(licenses, {installed_license(distribution)})
                for requirement in base_requirements(distribution.requires or []):
                    child = requirement_name(requirement)
                    self.assertIn(child, self.packages, f"Unlisted METADATA dependency of {name}")
                    notice_info(self.notice, child)

    def test_removing_any_dependency_notice_is_detected(self):
        for name in sorted(self.packages.keys() - {self.product_name}):
            with self.subTest(package=name):
                pattern = r"[-_.]+".join(map(re.escape, name.split("-")))
                missing = re.sub(pattern, "DEMO_omitted", self.notice, flags=re.I)
                with self.assertRaisesRegex(AssertionError, "Notice missing"):
                    notice_info(missing, name)

    def test_unknown_dependency_cannot_pass_notice_coverage(self):
        with self.assertRaisesRegex(AssertionError, "Notice missing"):
            notice_info(self.notice, "DEMO_new_dependency")

    def test_xlrd_license_is_reproduced_verbatim(self):
        distribution = self.distribution_or_skip("xlrd")
        notice = (ROOT / "THIRD_PARTY.md").read_bytes()
        for original in xlrd_license_bytes(distribution):
            self.assertIn(original, notice, "Complete xlrd LICENSE must be reproduced verbatim")


class ThirdPartyWheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if importlib.util.find_spec("setuptools") is None:
            raise unittest.SkipTest("Offline wheel check needs pre-existing setuptools on PYTHONPATH; do not install")
        # Build in a fresh copy: no stale dist wheel, egg-info or source-tree writes.
        artifacts = ROOT / ".test-artifacts"
        artifacts.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix="DEMO_v5_", dir=artifacts)
        cls.addClassCleanup(temporary.cleanup)
        work = Path(temporary.name)
        source = work / "DEMO_source"
        source.mkdir()
        for name in ("pyproject.toml", "README.md", "LICENSE", "THIRD_PARTY.md"):
            shutil.copyfile(ROOT / name, source / name)
        for name in ("datumseal",):
            shutil.copytree(ROOT / name, source / name,
                            ignore=shutil.ignore_patterns("__pycache__", ".*"))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(work))
        run = subprocess.run([sys.executable, "-B", "-c",
                              "from setuptools.build_meta import build_wheel; build_wheel('DEMO_wheel')"],
                             cwd=source, env=env, text=True, capture_output=True, timeout=30)
        if run.returncode:
            raise AssertionError("Offline wheel build failed:\n" + run.stdout + run.stderr)
        wheels = list((source / "DEMO_wheel").glob("*.whl"))
        if len(wheels) != 1:
            raise AssertionError("Expected exactly one freshly built wheel")
        cls.wheel = wheels[0]

    def test_wheel_dist_info_contains_notice_and_xlrd_license(self):
        with ZipFile(self.wheel) as archive:
            paths = [name for name in archive.namelist()
                     if ".dist-info/" in name and name.endswith("/THIRD_PARTY.md")]
            self.assertEqual(len(paths), 1, "THIRD_PARTY.md missing from wheel dist-info")
            contents = archive.read(paths[0])
            self.assertEqual(contents, (ROOT / "THIRD_PARTY.md").read_bytes())
            try:
                distribution = metadata.distribution("xlrd")
            except metadata.PackageNotFoundError:
                self.skipTest("xlrd is not installed; wheel notice readback was checked")
            for original in xlrd_license_bytes(distribution):
                self.assertIn(original, contents)

    def test_wheel_requires_dist_excludes_test_only_packages_without_extra(self):
        with ZipFile(self.wheel) as archive:
            paths = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
            self.assertEqual(len(paths), 1)
            info = BytesParser().parsebytes(archive.read(paths[0]))
        requirements = info.get_all("Requires-Dist", [])
        self.assertEqual(base_requirements(requirements), ["xlrd==2.0.2"])
        test_requirements = [item for item in requirements if item not in base_requirements(requirements)]
        self.assertEqual(len(test_requirements), 1)
        self.assertRegex(test_requirements[0], r"^jsonschema==4\.26\.0;\s*extra\s*==\s*['\"]test['\"]$")
        lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
        test_only = {canonical_name(item["name"]) for item in lock["package"]}
        test_only -= {canonical_name(info["Name"]), "xlrd"}
        self.assertTrue(test_only.isdisjoint(map(requirement_name, base_requirements(requirements))))


if __name__ == "__main__":
    unittest.main()
