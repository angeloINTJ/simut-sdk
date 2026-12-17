"""Self-tests of tools/check_maven_build.py: the parts that decide the verdict without running Maven.

The gate itself was proven against real builds on 2026-12-10: with project.build.outputTimestamp removed from java/pom.xml
the three JARs differed between two builds (exit 1), and with the example calling a method the SDK does not have the example
did not compile (exit 1); see docs/VERIFICATION.md.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_maven_build as gate  # noqa: E402


class FindMavenTests(unittest.TestCase):
    def test_the_first_executable_candidate_wins_and_missing_ones_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp) / "plain-file"
            plain.write_text("not executable")
            mvn = Path(tmp) / "mvn"
            mvn.write_text("#!/bin/sh\n")
            mvn.chmod(mvn.stat().st_mode | stat.S_IXUSR)
            found = gate.find_maven([None, "", str(Path(tmp) / "absent"), str(plain), str(mvn)])
            self.assertEqual(found, mvn)

    def test_no_candidate_means_none(self) -> None:
        self.assertIsNone(gate.find_maven([None, "/nonexistent/mvn"]))

    def test_maven_cmd_comes_first(self) -> None:
        saved = os.environ.get("MAVEN_CMD")
        os.environ["MAVEN_CMD"] = "/chosen/mvn"
        try:
            self.assertEqual(gate.maven_candidates()[0], "/chosen/mvn")
        finally:
            if saved is None:
                os.environ.pop("MAVEN_CMD", None)
            else:
                os.environ["MAVEN_CMD"] = saved


class CompareBuildsTests(unittest.TestCase):
    def _builds(self, tmp: str, first: dict[str, bytes], second: dict[str, bytes]) -> tuple[Path, Path]:
        a, b = Path(tmp) / "a", Path(tmp) / "b"
        for folder, files in ((a, first), (b, second)):
            folder.mkdir()
            for name, data in files.items():
                (folder / name).write_bytes(data)
        return a, b

    def test_identical_builds_have_no_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a, b = self._builds(tmp, {"x.jar": b"same"}, {"x.jar": b"same"})
            self.assertEqual(gate.compare_builds(a, b, ["x.jar"]), [])

    def test_one_differing_jar_is_exactly_one_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a, b = self._builds(tmp, {"x.jar": b"1", "y.jar": b"same"}, {"x.jar": b"2", "y.jar": b"same"})
            findings = gate.compare_builds(a, b, ["x.jar", "y.jar"])
            self.assertEqual(len(findings), 1, findings)
            self.assertIn("x.jar: the two builds differ", findings[0])

    def test_a_missing_jar_is_a_finding_not_a_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a, b = self._builds(tmp, {"x.jar": b"1"}, {})
            self.assertEqual(gate.compare_builds(a, b, ["x.jar"]), ["x.jar: missing from the second build"])


class MissingContentTests(unittest.TestCase):
    def _jar(self, folder: Path, name: str, entries: list[str]) -> None:
        with zipfile.ZipFile(folder / name, "w") as archive:
            for entry in entries:
                archive.writestr(entry, "x")

    def test_artifacts_with_their_expected_entry_have_no_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for suffix, entry in gate.EXPECTED_ENTRY.items():
                self._jar(folder, f"simut-sdk-9.9.9{suffix}.jar", [entry])
            self.assertEqual(gate.missing_content(folder, "9.9.9"), [])

    def test_an_empty_jar_is_exactly_one_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for suffix, entry in gate.EXPECTED_ENTRY.items():
                self._jar(folder, f"simut-sdk-9.9.9{suffix}.jar", [] if suffix == "" else [entry])
            findings = gate.missing_content(folder, "9.9.9")
            self.assertEqual(len(findings), 1, findings)
            self.assertIn("simut-sdk-9.9.9.jar", findings[0])


class ProjectVersionTests(unittest.TestCase):
    def test_reads_the_sdk_version_of_the_real_pom(self) -> None:
        version = gate.project_version(gate.SDK_DIR / "pom.xml")
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")

    def test_print_version_prints_the_pom_version_and_runs_no_build(self) -> None:
        out = subprocess.run(
            [sys.executable, str(Path(gate.__file__)), "--print-version"], capture_output=True, text=True, check=True
        ).stdout
        self.assertEqual(out.strip(), gate.project_version(gate.SDK_DIR / "pom.xml"))

    def test_the_artifacts_are_the_three_that_maven_central_requires(self) -> None:
        self.assertEqual(
            gate.artifact_names("1.2.3"),
            ["simut-sdk-1.2.3.jar", "simut-sdk-1.2.3-sources.jar", "simut-sdk-1.2.3-javadoc.jar"],
        )

    def test_maven_version_key_sorts_numerically(self) -> None:
        paths = [
            Path("/opt/apache-maven-3.9.9/bin/mvn"),
            Path("/opt/apache-maven-3.9.16/bin/mvn"),
            Path("/opt/apache-maven-3.10.0/bin/mvn"),
        ]
        ordered = [p.parent.parent.name for p in sorted(paths, key=gate.maven_version_key, reverse=True)]
        self.assertEqual(ordered, ["apache-maven-3.10.0", "apache-maven-3.9.16", "apache-maven-3.9.9"])

    def test_example_version_matches_sdk_and_rejects_mismatch_or_missing(self) -> None:
        sdk_version = gate.project_version(gate.SDK_DIR / "pom.xml")
        self.assertEqual(gate.check_example_version(sdk_version, gate.EXAMPLE_DIR / "pom.xml"), [])

        with tempfile.TemporaryDirectory() as tmp:
            pom = Path(tmp) / "pom.xml"
            pom.write_text(
                "<project><dependencies><dependency>"
                "<groupId>io.github.angelointj</groupId>"
                "<artifactId>simut-sdk</artifactId>"
                "<version>0.2.0</version>"
                "</dependency></dependencies></project>",
                encoding="utf-8",
            )
            findings = gate.check_example_version("0.2.1", pom)
            self.assertEqual(len(findings), 1)
            self.assertIn("0.2.0", findings[0])
            self.assertIn("0.2.1", findings[0])

            pom.write_text("<project><dependencies></dependencies></project>", encoding="utf-8")
            missing = gate.check_example_version("0.2.1", pom)
            self.assertEqual(len(missing), 1)
            self.assertIn("missing", missing[0])



if __name__ == "__main__":
    unittest.main()
