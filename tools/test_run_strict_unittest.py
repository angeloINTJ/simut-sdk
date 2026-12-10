#!/usr/bin/env python3
"""Tests for tools/run_strict_unittest.py: each case is a suite the plain `-W error::ResourceWarning` run passes."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parent / "run_strict_unittest.py"

CLEAN = """
    import unittest
    class Clean(unittest.TestCase):
        def test_ok(self) -> None:
            self.assertTrue(True)
"""
LEAK_IN_FINALIZER = """
    import gc
    import socket
    import unittest
    class Leak(unittest.TestCase):
        def test_leaks_a_socket(self) -> None:
            s = socket.socket()
            del s
            gc.collect()
"""
LEAK_COLLECTED_LATE = """
    import gc
    import socket
    import unittest
    gc.disable()  # only an explicit collection may finalize the cycle below
    class Box:
        pass
    class Late(unittest.TestCase):
        def test_leak_found_only_by_final_collection(self) -> None:
            box = Box()
            box.sock = socket.socket()
            box.self_ref = box  # a reference cycle: no refcount reaches zero, only the collector frees it
            del box
"""
ALL_SKIPPED = """
    import unittest
    class Skipped(unittest.TestCase):
        @unittest.skip("looks at nothing")
        def test_nothing(self) -> None:
            pass
"""
EXCEPTION_IN_THREAD = """
    import threading
    import unittest
    class Threaded(unittest.TestCase):
        def test_thread_dies(self) -> None:
            t = threading.Thread(target=lambda: 1 / 0)
            t.start()
            t.join()
"""
WARNS_IN_TEST = """
    import unittest
    import warnings
    class Warns(unittest.TestCase):
        def test_warns(self) -> None:
            warnings.warn("deprecated thing", DeprecationWarning, stacklevel=1)
"""


def run_suite(source: str | None) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        if source is not None:
            (Path(tmp) / "test_case.py").write_text(textwrap.dedent(source), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(RUNNER), tmp], capture_output=True, text=True, check=False)
        return proc.returncode, proc.stdout + proc.stderr


class StrictRunnerTests(unittest.TestCase):
    def test_clean_suite_passes(self) -> None:
        code, out = run_suite(CLEAN)
        self.assertEqual(code, 0, out)

    def test_resource_warning_in_finalizer_fails(self) -> None:
        code, out = run_suite(LEAK_IN_FINALIZER)
        self.assertEqual(code, 1, out)
        self.assertIn("ResourceWarning", out)

    def test_leak_only_seen_by_final_collection_fails(self) -> None:
        code, out = run_suite(LEAK_COLLECTED_LATE)
        self.assertEqual(code, 1, out)
        self.assertIn("ResourceWarning", out)
        self.assertIn("OK", out)  # the test itself passed: only the final collection can have failed the run

    def test_warning_inside_a_test_fails(self) -> None:
        code, out = run_suite(WARNS_IN_TEST)
        self.assertEqual(code, 1, out)

    def test_all_skipped_suite_fails(self) -> None:
        code, out = run_suite(ALL_SKIPPED)
        self.assertEqual(code, 1, out)
        self.assertIn("skipped", out)

    def test_exception_in_a_thread_fails(self) -> None:
        code, out = run_suite(EXCEPTION_IN_THREAD)
        self.assertEqual(code, 1, out)
        self.assertIn("ZeroDivisionError", out)

    def test_empty_discovery_fails(self) -> None:
        code, out = run_suite(None)
        self.assertEqual(code, 1, out)
        self.assertIn("no test found", out)


if __name__ == "__main__":
    unittest.main()
