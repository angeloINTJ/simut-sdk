#!/usr/bin/env python3
"""Maven gate: the release build of the SDK is reproducible, and the Tomcat example compiles against it.

What it proves, in order:
1. java/pom.xml builds with the release profile (JAR, sources and Javadoc), the way .github/workflows/release.yml builds it,
   minus the signature (gpg.skip) and the upload, which need the maintainer's key and token.
2. Two builds of the same tree, each in a fresh copy, give byte-identical JARs (SHA-256). That is what lets anyone check the
   JAR on Maven Central against the tag; without project.build.outputTimestamp every archive entry carries the build time.
3. examples/tomcat11-postgresql compiles against this SDK. The SDK goes into the local Maven repository (~/.m2), as the
   example's README tells a developer testing an unpublished change, and the WAR is built in a copy of the example. No other
   gate compiles the example, which is the code a developer copies.

Side effect on a developer machine: the SDK installed in ~/.m2 is resolved before Maven Central's copy of the same
version (delete ~/.m2/repository/io/github/angelointj/simut-sdk/ to go back to the published one).
`--print-version` prints the SDK version of java/pom.xml and exits (the release workflow compares it with the tag).
Maven is looked for in MAVEN_CMD, on the PATH and in ~/.local/opt/apache-maven-*/bin. The JDK is the one in JAVA_HOME
(tools/ci_local.py points it at a JDK 21). Exit codes: 0 every check passed; 1 a check failed; 2 the gate could not run
(no Maven, or a build that broke).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SDK_DIR = ROOT / "java"
EXAMPLE_DIR = ROOT / "examples" / "tomcat11-postgresql"
BUILD_TIMEOUT_S = 900
MISSING_MAVEN = (
    "FAIL: Maven not found (MAVEN_CMD, PATH, ~/.local/opt/apache-maven-*/bin). Install it (Ubuntu: sudo apt install maven) "
    "or point MAVEN_CMD at the mvn executable."
)


def maven_version_key(path: Path) -> tuple[int, ...]:
    """Numeric version tuple from an apache-maven-<ver>/bin/mvn path so 3.9.16 sorts above 3.9.9."""
    folder = path.parent.parent.name
    return tuple(int(part) for part in re.findall(r"\d+", folder))


def maven_candidates() -> list[str | None]:
    """Where mvn may be, the explicit choice first; find_maven keeps the first that is an executable file."""
    home_opt = Path.home() / ".local" / "opt"
    return [
        os.environ.get("MAVEN_CMD"),
        shutil.which("mvn"),
        *(str(p) for p in sorted(home_opt.glob("apache-maven-*/bin/mvn"), key=maven_version_key, reverse=True)),
    ]


def find_maven(candidates: Iterable[str | None]) -> Path | None:
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return Path(candidate)
    return None


def artifact_names(version: str) -> list[str]:
    return [f"simut-sdk-{version}.jar", f"simut-sdk-{version}-sources.jar", f"simut-sdk-{version}-javadoc.jar"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_builds(first: Path, second: Path, names: Sequence[str]) -> list[str]:
    """One finding per artifact that is missing from a build or differs between the two builds."""
    findings: list[str] = []
    for name in names:
        a, b = first / name, second / name
        if not a.is_file() or not b.is_file():
            findings.append(f"{name}: missing from {'the first' if not a.is_file() else 'the second'} build")
        elif sha256(a) != sha256(b):
            findings.append(f"{name}: the two builds differ ({sha256(a)[:16]} vs {sha256(b)[:16]})")
    return findings


# One entry each artifact must hold: two builds that are empty or wrong in the same way would still be byte-identical.
EXPECTED_ENTRY = {
    "": "io/github/angelointj/simut/SimutClient.class",
    "-sources": "io/github/angelointj/simut/SimutClient.java",
    "-javadoc": "io/github/angelointj/simut/SimutClient.html",
}


def missing_content(build: Path, version: str) -> list[str]:
    """One finding per artifact of `build` that lacks the entry that shows it holds what its name says."""
    findings: list[str] = []
    for suffix, entry in EXPECTED_ENTRY.items():
        jar = build / f"simut-sdk-{version}{suffix}.jar"
        try:
            with zipfile.ZipFile(jar) as archive:
                if entry not in archive.namelist():
                    findings.append(f"{jar.name}: no {entry} inside")
        except (OSError, zipfile.BadZipFile) as exc:
            findings.append(f"{jar.name}: not a readable JAR ({exc})")
    return findings


def project_version(pom: Path) -> str:
    """The project's own <version>: the first one after </artifactId> of the project, before <dependencies>."""
    text = pom.read_text(encoding="utf-8")
    head = text.split("<dependencies>", 1)[0].split("<build>", 1)[0]
    start = head.index("<artifactId>simut-sdk</artifactId>")
    rest = head[start:]
    return rest.split("<version>", 1)[1].split("</version>", 1)[0].strip()


def example_sdk_version(pom: Path) -> str | None:
    """The version of io.github.angelointj:simut-sdk requested by the example's pom.xml, or None if absent."""
    text = pom.read_text(encoding="utf-8")
    match = re.search(
        r"<groupId>\s*io\.github\.angelointj\s*</groupId>\s*"
        r"<artifactId>\s*simut-sdk\s*</artifactId>\s*"
        r"<version>\s*([^<\s]+)\s*</version>",
        text,
    )
    return match.group(1).strip() if match else None


def check_example_version(sdk_version: str, example_pom: Path) -> list[str]:
    """Ensure the example's pom.xml asks for the same simut-sdk version that java/pom.xml builds."""
    found = example_sdk_version(example_pom)
    if found is None:
        return [f"{example_pom.name}: missing io.github.angelointj:simut-sdk dependency version"]
    if found != sdk_version:
        return [f"{example_pom.name}: depends on simut-sdk {found}, expected {sdk_version} (java/pom.xml)"]
    return []


def copy_tree(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("target"))
    return dst


def mvn(maven: Path, pom: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [str(maven), "-B", "-q", "-f", str(pom), *args],
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_S,
        check=False,
    )


def broke(step: str, done: subprocess.CompletedProcess[str]) -> int:
    tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-40:])
    print(f"FAIL: {step} broke (exit {done.returncode}):\n{tail}", file=sys.stderr, flush=True)
    return 2


def main(argv: Sequence[str] = ()) -> int:
    if list(argv) == ["--print-version"]:
        # .github/workflows/release.yml checks that the tag is this version before it publishes anything.
        print(project_version(SDK_DIR / "pom.xml"))
        return 0
    maven = find_maven(maven_candidates())
    if maven is None:
        print(MISSING_MAVEN, file=sys.stderr, flush=True)
        return 2
    version = project_version(SDK_DIR / "pom.xml")
    version_findings = check_example_version(version, EXAMPLE_DIR / "pom.xml")
    if version_findings:
        for finding in version_findings:
            print(f"FAIL: {finding}", file=sys.stderr)
        return 1
    names = artifact_names(version)
    with tempfile.TemporaryDirectory(prefix="simut-maven-gate-") as tmp:
        builds: list[Path] = []
        for label in ("first", "second"):
            copy = copy_tree(SDK_DIR, Path(tmp) / f"sdk-{label}")
            done = mvn(maven, copy / "pom.xml", "-Prelease", "-Dgpg.skip=true", "-DskipTests", "package")
            if done.returncode != 0:
                return broke(f"the {label} release build of java/pom.xml", done)
            builds.append(copy / "target")
        findings = compare_builds(builds[0], builds[1], names) + missing_content(builds[0], version)

        installed = mvn(maven, builds[0].parent / "pom.xml", "-DskipTests", "install")
        if installed.returncode != 0:
            return broke("mvn install of the SDK", installed)
        example = copy_tree(EXAMPLE_DIR, Path(tmp) / "example")
        war = mvn(maven, example / "pom.xml", "package")
        if war.returncode != 0:
            print(f"FAIL: examples/tomcat11-postgresql does not compile against simut-sdk {version}", file=sys.stderr)
            return broke("mvn package of the example", war) - 1
        if not any((example / "target").glob("*.war")):
            findings.append("examples/tomcat11-postgresql: mvn package left no WAR in target/")

    for finding in findings:
        print(f"FAIL: {finding}", file=sys.stderr)
    if findings:
        return 1
    print(
        f"OK: check_maven_build (simut-sdk {version}: release build reproducible, {len(names)} JARs byte-identical "
        "in two fresh builds; the Tomcat example compiles against it)",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
