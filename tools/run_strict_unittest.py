#!/usr/bin/env python3
"""unittest discovery that fails on any warning, including a ResourceWarning raised in a finalizer.

`python3 -W error::ResourceWarning -m unittest discover` does NOT fail a test that leaks a socket or a file:
the warning is raised inside a finalizer (__del__), where Python can only print "Exception ignored" and go on,
so the run exits 0 (measured on 2026-12-09 with Python 3.14.4). This runner turns every warning into an error,
records each "unraisable" exception through sys.unraisablehook and each exception that ends a thread through
threading.excepthook, collects garbage after the run so late finalizers report too, and fails if anything was
recorded. A discovery that finds no test, or only skipped tests, also fails: a gate that looked at nothing must
not pass.

Usage: run_strict_unittest.py <start-dir> [<pattern>]
"""

from __future__ import annotations

import gc
import sys
import threading
import unittest
import warnings
from typing import Any


def run(start_dir: str, pattern: str = "test*.py") -> int:
    unraisable: list[str] = []

    def record(info: Any) -> None:
        unraisable.append(f"{info.exc_type.__name__}: {info.exc_value} (in {info.object!r})")
        sys.__unraisablehook__(info)

    def record_thread(args: Any) -> None:
        unraisable.append(f"{args.exc_type.__name__}: {args.exc_value} (in thread {getattr(args.thread, 'name', '?')})")
        threading.__excepthook__(args)

    previous_hook = sys.unraisablehook
    previous_thread_hook = threading.excepthook
    sys.unraisablehook = record
    threading.excepthook = record_thread
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            suite = unittest.defaultTestLoader.discover(start_dir, pattern=pattern, top_level_dir=start_dir)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            gc.collect()
    finally:
        sys.unraisablehook = previous_hook
        threading.excepthook = previous_thread_hook

    if result.testsRun == 0:
        print(f"FAIL: no test found in {start_dir!r} (pattern {pattern!r})", file=sys.stderr, flush=True)
        return 1
    if result.testsRun == len(result.skipped):
        print(f"FAIL: all {result.testsRun} test(s) in {start_dir!r} were skipped", file=sys.stderr, flush=True)
        return 1
    if unraisable:
        print(f"FAIL: {len(unraisable)} warning(s) raised where the test could not see them:", file=sys.stderr)
        for line in unraisable:
            print(f"  {line}", file=sys.stderr)
        sys.stderr.flush()
        return 1
    return 0 if result.wasSuccessful() else 1


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    return run(argv[1], *argv[2:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
