#!/usr/bin/env python3
"""Tests for tools/ci_local.py: the runner is an instrument too, so it gets its own mutants."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import ci_local  # noqa: E402


def _gate(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def _quiet_run(gates: list[tuple[str, list[str]]]) -> int:
    # The fake gates' headers and summaries would otherwise land in the real CI log, inside gate 8.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return ci_local.run_gates(gates)


class RunGatesTests(unittest.TestCase):
    def test_all_green_exits_zero(self) -> None:
        self.assertEqual(_quiet_run([("a", _gate("pass")), ("b", _gate("pass"))]), 0)

    def test_failing_gate_fails_the_run_and_later_gates_still_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "ran"
            gates = [
                ("red", _gate("raise SystemExit(3)")),
                ("after", _gate(f"open({str(marker)!r}, 'w').close()")),
            ]
            self.assertEqual(_quiet_run(gates), 1)
            self.assertTrue(marker.exists(), "a gate after a failing one must still run")

    def test_missing_executable_is_a_failure_not_a_crash(self) -> None:
        self.assertEqual(_quiet_run([("ghost", ["/nonexistent/simut-gate"])]), 1)

    def test_headers_precede_gate_output_when_redirected(self) -> None:
        # Through a pipe the parent's stdout is block-buffered: without flush=True every header came after all gates.
        script = textwrap.dedent(
            f"""
            import sys
            sys.path.insert(0, {str(TOOLS)!r})
            import ci_local
            gate = [sys.executable, "-c", "print('GATE-OUTPUT', flush=True)"]
            raise SystemExit(ci_local.run_gates([("first", gate)]))
            """
        )
        out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True).stdout
        self.assertLess(out.index("=== first ==="), out.index("GATE-OUTPUT"), out)

    def test_every_gate_command_points_at_an_existing_file(self) -> None:
        root = TOOLS.parent
        for label, cmd in ci_local.GATES:
            # Paths only ("tools/x.py"); a discovery pattern such as "test_*.py" is not a file.
            scripts = [arg for arg in cmd if "/" in arg and arg.endswith((".py", ".sh"))]
            for rel in scripts:
                self.assertTrue((root / rel).is_file(), f"{label}: {rel} does not exist")


def _fake_jdk(root: Path, name: str, major: int) -> Path:
    """A directory shaped like a JDK whose javac reports `major` and whose java is a stub."""
    home = root / name
    (home / "bin").mkdir(parents=True)
    for tool, text in (("javac", f"javac {major}.0.13"), ("java", f'openjdk version "{major}.0.13"')):
        script = home / "bin" / tool
        script.write_text(f"#!/bin/sh\necho '{text}'\n", encoding="utf-8")
        script.chmod(0o755)
    return home


class SupportedJdkTests(unittest.TestCase):
    """The supported environment is Java 21: every gate runs with a JDK 21 first on the PATH, and a run without one fails."""

    def test_the_first_jdk_21_is_taken_and_others_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seventeen = _fake_jdk(root, "jdk-17", 17)
            twenty_one = _fake_jdk(root, "jdk-21", 21)
            found = ci_local.find_supported_jdk([None, str(root / "missing"), str(seventeen), str(twenty_one)])
            self.assertEqual(found, twenty_one)
            self.assertIsNone(ci_local.find_supported_jdk([str(seventeen)]))

    def test_simut_jdk21_home_is_the_first_candidate(self) -> None:
        with mock.patch.dict(os.environ, {"SIMUT_JDK21_HOME": "/opt/chosen-jdk-21", "JAVA_HOME": "/opt/other"}):
            self.assertEqual(ci_local.default_jdk_candidates()[:2], ["/opt/chosen-jdk-21", "/opt/other"])

    def test_gates_run_with_the_jdk_21_first_on_the_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jdk = _fake_jdk(root, "jdk-21", 21)
            # A javac 25 ahead on the PATH, as on a machine whose default Java is another release.
            decoy = _fake_jdk(root, "jdk-25", 25)
            seen = root / "seen"
            probe = (
                "import os, shutil; "
                f"open({str(seen)!r}, 'w').write('\\n'.join([os.environ.get('JAVA_HOME', ''), "
                "shutil.which('javac') or '', os.environ.get('JAVAC_BIN', ''), os.environ.get('JAVA_BIN', '')]))"
            )
            saved = (ci_local.GATES, ci_local.default_jdk_candidates)
            ci_local.GATES = [("probe", _gate(probe))]
            ci_local.default_jdk_candidates = lambda: [str(jdk)]
            path = os.pathsep.join([str(decoy / "bin"), os.environ.get("PATH", "")])
            try:
                with (
                    mock.patch.dict(os.environ, {"PATH": path}),
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(ci_local.main(), 0)
            finally:
                ci_local.GATES, ci_local.default_jdk_candidates = saved
            java_home, javac, javac_bin, java_bin = seen.read_text(encoding="utf-8").split("\n")
            self.assertEqual(java_home, str(jdk))
            self.assertEqual(javac, str(jdk / "bin" / "javac"), "the JDK 21 must come first on the PATH")
            self.assertEqual((javac_bin, java_bin), (str(jdk / "bin" / "javac"), str(jdk / "bin" / "java")))

    def test_without_a_jdk_21_the_run_fails_and_every_gate_still_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seventeen = _fake_jdk(root, "jdk-17", 17)
            marker = root / "ran"
            saved = (ci_local.GATES, ci_local.default_jdk_candidates)
            ci_local.GATES = [("green", _gate(f"open({str(marker)!r}, 'w').close()"))]
            ci_local.default_jdk_candidates = lambda: [str(seventeen)]
            err = io.StringIO()
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    self.assertEqual(ci_local.main(), 1, "a run without the supported JDK must fail")
            finally:
                ci_local.GATES, ci_local.default_jdk_candidates = saved
            self.assertTrue(marker.exists(), "the other gates must still run")
            self.assertIn("SIMUT_JDK21_HOME", err.getvalue(), "the failure must say how to point at a JDK 21")


if __name__ == "__main__":
    unittest.main()
