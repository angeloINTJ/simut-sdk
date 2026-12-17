#!/usr/bin/env python3
"""Local CI runner for simut-sdk: runs every quality gate, mutant and test suite, one line per gate and a total.

A failing gate does not stop the run: every gate runs, so one pass shows every red gate instead of the first one. The exit status is 0 only when every gate passed.

Every gate runs with a JDK 21 first on the PATH and in JAVA_HOME, JAVAC_BIN and JAVA_BIN: Java 21 is the supported
environment (Ubuntu Server + Tomcat 11 + Java 21), and javac 21 warns where javac 17 is silent, so a build proven only
on another JDK can fail under -Werror on the developer's machine. The runner looks in SIMUT_JDK21_HOME, JAVA_HOME,
the javac on the PATH, /usr/lib/jvm, SDKMAN and ~/.local/opt, and keeps the first JDK whose javac says 21. Without one
the run fails, with a gate of its own, though every other gate still runs.

Each header is flushed before its gate starts: the gates write straight to the inherited stdout, and without the
flush a redirected run (`python3 tools/ci_local.py > ci.log`) printed every header after all the gates' output.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
SUPPORTED_JAVA = 21
MISSING_JDK = (
    "FAIL: no JDK 21 found, and Java 21 is the supported environment. Install one (Ubuntu: sudo apt install "
    "openjdk-21-jdk) or point SIMUT_JDK21_HOME at its directory. The other gates still run, on the Java of the PATH."
)

GATES: list[tuple[str, list[str]]] = [
    ("0. Python lint + typing + mutants", [PY, "tools/check_python_quality.py", "--selftest"]),
    ("1. Secrets + mutants", [PY, "tools/scan_secrets.py", "--selftest"]),
    ("2. OpenAPI 3.1 contract", [PY, "openapi/validate_openapi.py"]),
    ("3. OpenAPI mutants", [PY, "tools/check_openapi_mutants.py"]),
    # The strict runner, not `-W error::ResourceWarning -m unittest`: that one exits 0 when a test leaks a socket.
    ("4. Simulator suite (zero warnings)", [PY, "tools/run_strict_unittest.py", "simulator"]),
    ("5. Java build (-Werror) + tests", ["bash", "java/build_and_test.sh"]),
    ("6. SHA-256 Latin-1 parity", [PY, "tools/check_sha256_parity.py"]),
    ("7. Docs index + links + mutants", [PY, "tools/check_docs_index.py", "--selftest"]),
    ("8. Tools self-tests", [PY, "tools/run_strict_unittest.py", "tools", "test_*.py"]),
    # Uses java/target/simut-sdk-0.2.1.jar, built by gate 5 in this same run.
    ("9. Lab backend, scripts, JS and CSP", [PY, "tools/run_strict_unittest.py", "lab", "test_lab.py"]),
    # The release path (java/pom.xml, what goes to Maven Central) and the example a developer copies: no other gate builds them.
    ("10. Maven release build + example", [PY, "tools/check_maven_build.py"]),
]


def default_jdk_candidates() -> list[str | None]:
    """Where a JDK 21 may live, the explicit choice first; find_supported_jdk keeps the first that really is one."""
    javac = shutil.which("javac")
    home = Path.home()
    return [
        os.environ.get("SIMUT_JDK21_HOME"),
        os.environ.get("JAVA_HOME"),
        str(Path(javac).resolve().parent.parent) if javac else None,
        *sorted(str(p) for p in Path("/usr/lib/jvm").glob("*")),
        *sorted(str(p) for p in (home / ".sdkman" / "candidates" / "java").glob("21*")),
        *sorted(str(p) for p in (home / ".local" / "opt").glob("jdk-21*")),
    ]


def jdk_major(home: Path) -> int | None:
    """The feature release `home/bin/javac -version` reports, or None when there is no javac there to ask."""
    try:
        done = subprocess.run(
            [str(home / "bin" / "javac"), "-version"], capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"\bjavac (\d+)", done.stdout + done.stderr)
    return int(match.group(1)) if done.returncode == 0 and match else None


def find_supported_jdk(candidates: Iterable[str | None]) -> Path | None:
    """The first candidate that is a JDK 21: its javac says 21 and a java sits beside it. None when no candidate is."""
    for candidate in candidates:
        if not candidate:
            continue
        home = Path(candidate)
        if (home / "bin" / "java").is_file() and jdk_major(home) == SUPPORTED_JAVA:
            return home
    return None


def java_env(jdk: Path) -> dict[str, str]:
    """The environment with `jdk` as JAVA_HOME, first on the PATH, and as JAVAC_BIN/JAVA_BIN for build_and_test.sh."""
    env = dict(os.environ)
    bin_dir = jdk / "bin"
    env["JAVA_HOME"] = str(jdk)
    env["PATH"] = os.pathsep.join(part for part in (str(bin_dir), env.get("PATH", "")) if part)
    env["JAVAC_BIN"] = str(bin_dir / "javac")
    env["JAVA_BIN"] = str(bin_dir / "java")
    return env


def run_gates(
    gates: Sequence[tuple[str, list[str]]], cwd: Path = ROOT, env: Mapping[str, str] | None = None
) -> int:
    results: list[tuple[str, str, float]] = []
    for label, cmd in gates:
        print(f"\n=== {label} ===", flush=True)
        t0 = time.monotonic()
        try:
            returncode = subprocess.run(cmd, cwd=str(cwd), env=env, check=False).returncode
        except OSError as exc:
            # A gate that cannot even start is a failed gate, never a skipped one.
            print(f"FAIL: cannot run {cmd[0]!r}: {exc}", file=sys.stderr, flush=True)
            returncode = 127
        dt = time.monotonic() - t0
        status = "PASS" if returncode == 0 else f"FAIL (exit {returncode})"
        results.append((label, status, dt))

    failed = sum(1 for _, status, _ in results if status != "PASS")
    print("\n=== CI Local Summary ===")
    for label, status, dt in results:
        print(f"  {label:<34} {status:<16} {dt:6.2f}s")
    print(f"  {len(results) - failed}/{len(results)} gates passed", flush=True)
    return 0 if failed == 0 else 1


def main() -> int:
    jdk = find_supported_jdk(default_jdk_candidates())
    if jdk is None:
        print(MISSING_JDK, file=sys.stderr, flush=True)
        return run_gates([("J. JDK 21 (supported environment)", [PY, "-c", "raise SystemExit(1)"]), *GATES])
    print(f"Java: {jdk} (JDK {SUPPORTED_JAVA}, the supported environment)", flush=True)
    return run_gates(GATES, env=java_env(jdk))


if __name__ == "__main__":
    raise SystemExit(main())
