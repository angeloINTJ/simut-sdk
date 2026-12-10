#!/usr/bin/env python3
"""Tests for the parsers of examples/tomcat11-postgresql/run_e2e.py: the end-to-end harness is an instrument too.

A review on 2026-12-09 found three of its checks unable to fail: the per-cycle leak check read the tail of the access
log instead of what Tomcat had just written, the limits check ignored which bound was which, and the refusals never
looked for what a refused POST might have stored. The parsers are pure functions now, and each test below fails on the
shape of that old code.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "examples" / "tomcat11-postgresql" / "run_e2e.py"


def load_harness() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_e2e", HARNESS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_e2e"] = module  # dataclasses resolves annotations through sys.modules
    spec.loader.exec_module(module)
    return module


E2E = load_harness()

# Tomcat 11.0.30, catalina.jar, org/apache/catalina/loader/LocalStrings.properties (English), with the
# placeholders filled: the four messages it writes for a leak it finds when an application stops.
TOMCAT_LEAK_MESSAGES = [
    "The web application [simut] appears to have started a thread named [HttpClient-1-SelectorManager] but has "
    "failed to stop it. This is very likely to create a memory leak. Stack trace of thread:",
    "The web application [simut] appears to have started a TimerThread named [t] via the java.util.Timer API but has "
    "failed to stop it. To prevent a memory leak, the timer (and hence the associated thread) has been forcibly canceled.",
    "The web application [simut] created a ThreadLocal with key of type [k] (value [kv]) and a value of type [v] "
    "(value [vv]) but failed to remove it when the web application was stopped. Threads are going to be renewed over "
    "time to try and avoid a probable memory leak.",
    "The web application [simut] registered the JDBC driver [org.postgresql.Driver] but failed to unregister it when "
    "the web application was stopped. To prevent a memory leak, the JDBC Driver has been forcibly unregistered.",
]


class LogSliceTests(unittest.TestCase):
    def test_only_the_lines_appended_after_the_snapshot_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            # The access log sorts first and grows by itself; it hid catalina's new lines from the old slice.
            (logs / "catalina.2026-12-09.log").write_text("INFO deploy\n", encoding="utf-8")
            (logs / "console.log").write_text("INFO start\n", encoding="utf-8")
            (logs / "localhost_access_log.2026-12-09.txt").write_text("GET /simut/api/devices 200\n" * 300, encoding="utf-8")
            before = E2E.log_sizes(logs)
            with (logs / "catalina.2026-12-09.log").open("a", encoding="utf-8") as f:
                f.write(f"WARNING {TOMCAT_LEAK_MESSAGES[0]}\n")
            with (logs / "console.log").open("a", encoding="utf-8") as f:
                f.write(f"WARNING {TOMCAT_LEAK_MESSAGES[2]}\n")
            with (logs / "localhost_access_log.2026-12-09.txt").open("a", encoding="utf-8") as f:
                f.write("GET /simut/api/devices 404\n" * 50)
            (logs / "localhost.2026-12-09.log").write_text(f"SEVERE {TOMCAT_LEAK_MESSAGES[3]}\n", encoding="utf-8")
            lines = E2E.new_log_lines(logs, before)
            self.assertEqual(len(E2E.leak_lines(lines)), 3, "every leak line written after the snapshot, and only those")
            self.assertNotIn("INFO deploy", lines)
            self.assertEqual(sum(1 for line in lines if line.startswith("GET")), 50)


class LeakPatternTests(unittest.TestCase):
    def test_each_tomcat_leak_message_is_seen(self) -> None:
        for message in TOMCAT_LEAK_MESSAGES:
            self.assertTrue(E2E.LEAK_PATTERN.search(message), message[:60])

    def test_an_ordinary_line_is_not_a_leak(self) -> None:
        for line in ("INFO [main] org.apache.catalina.startup.HostConfig.deployWAR Deploying web application archive",
                     "INFO Undeploying context [/simut]", "WARNING com.example.simut.SimutWebhookServlet Webhook recusado"):
            self.assertFalse(E2E.LEAK_PATTERN.search(line), line)


class LimitsTests(unittest.TestCase):
    def test_the_bounds_must_be_the_right_ones(self) -> None:
        self.assertTrue(E2E.limits_equal('{"temp": {"min": 3.0, "max": 7.0}}', "temp", 3.0, 7.0))
        self.assertFalse(E2E.limits_equal('{"temp": {"min": 7.0, "max": 3.0}}', "temp", 3.0, 7.0), "swapped bounds")
        self.assertFalse(E2E.limits_equal('{"temp": {"a": 3.0, "b": 7.0}}', "temp", 3.0, 7.0), "other keys")
        self.assertFalse(E2E.limits_equal('{"hum": {"min": 3.0, "max": 7.0}}', "temp", 3.0, 7.0), "other channel")
        self.assertFalse(E2E.limits_equal("not json", "temp", 3.0, 7.0))


class ReadmeTypesTests(unittest.TestCase):
    """The harness checks the API's JSON against the README's TypeScript, so the README must parse."""

    def test_the_readme_types_parse_into_their_keys(self) -> None:
        text = E2E.README.read_text(encoding="utf-8")
        self.assertEqual(E2E.ts_interface_keys(text, "DeviceSummary"),
                         {"uid", "host", "port", "useHttps", "cfgCrc", "firmwareVersion", "lastSyncAt"})
        self.assertEqual(E2E.ts_interface_keys(text, "ChannelLimit"), {"min", "max"})
        self.assertIn("maintRemainingSec", E2E.ts_interface_keys(text, "Sensor"))
        self.assertEqual(E2E.ts_put_answer_keys(text), {"status", "reboot", "applied"})

    def test_a_missing_interface_is_an_error_not_an_empty_set(self) -> None:
        with self.assertRaises(ValueError):
            E2E.ts_interface_keys("export interface Other {\n  a: string;\n}", "DeviceSummary")
        with self.assertRaises(ValueError):
            E2E.ts_put_answer_keys("nothing here")


class ParserTests(unittest.TestCase):
    def test_web_application_loaders_are_counted_from_a_class_histogram(self) -> None:
        histogram = (" num     #instances         #bytes  class name (module)\n"
                     "   1:         51345        3804680  [B (java.base@21.0.13)\n"
                     " 812:             2            208  org.apache.catalina.loader.ParallelWebappClassLoader\n")
        self.assertEqual(E2E.webapp_loaders(histogram), 2)
        self.assertEqual(E2E.webapp_loaders(histogram.replace("ParallelWebappClassLoader", "WebappLoader")), 0)

    def test_an_error_body_is_known_by_its_code_and_message(self) -> None:
        self.assertEqual(E2E.json_error(b'{"error":"device_busy","message":"Tente de novo"}'), "device_busy")
        self.assertIsNone(E2E.json_error(b'{"error":"device_busy"}'), "a code without a message is not the example's body")
        self.assertIsNone(E2E.json_error(b"<html>404</html>"))


if __name__ == "__main__":
    unittest.main()
