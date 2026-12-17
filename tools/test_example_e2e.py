#!/usr/bin/env python3
"""Tests for the parsers and the request helpers of examples/tomcat11-postgresql/run_e2e.py: the end-to-end harness is
an instrument too.

A review on 2026-12-09 found three of its checks unable to fail: the per-cycle leak check read the tail of the access
log instead of what Tomcat had just written, the limits check ignored which bound was which, and the refusals never
looked for what a refused POST might have stored. The parsers are pure functions now, and each test below fails on the
shape of that old code.

The checks added for the front API (token, 429, error pages, audit line) have the same duty: each helper they stand on
is tested here against a local server, so that a check that can only pass is caught before it reaches a Tomcat.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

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

# What Tomcat 11.0.30's ErrorReportValve wrote for the two failures of the security review of 2026-12-10 (reproduced
# against the example before the fix; the style block is left out): an unmapped route, and a PUT whose body stalled.
TOMCAT_404_PAGE = (
    '<!doctype html><html lang="en"><head><title>HTTP Status 404 – Not Found</title></head><body>'
    '<h1>HTTP Status 404 – Not Found</h1><hr class="line" /><p><b>Type</b> Status Report</p>'
    "<p><b>Description</b> The origin server did not find a current representation for the target resource or is not "
    'willing to disclose that one exists.</p><hr class="line" /><h3>Apache Tomcat/11.0.30</h3></body></html>'
)
TOMCAT_500_PAGE = (
    '<!doctype html><html lang="en"><head><title>HTTP Status 500 – Internal Server Error</title></head><body>'
    '<h1>HTTP Status 500 – Internal Server Error</h1><hr class="line" /><p><b>Type</b> Exception Report</p>'
    "<p><b>Message</b> Read timed out</p><p><b>Description</b> The server encountered an unexpected condition that "
    "prevented it from fulfilling the request.</p><p><b>Exception</b></p><pre>java.net.SocketTimeoutException: Read "
    "timed out\n\torg.apache.tomcat.util.net.NioEndpoint$NioSocketWrapper.doRead(NioEndpoint.java:1229)\n"
    "\tcom.example.simut.DevicesApiServlet.putAlarms(DevicesApiServlet.java:179)\n</pre>"
    '<hr class="line" /><h3>Apache Tomcat/11.0.30</h3></body></html>'
)
# What the example itself answers for the same failures.
CLEAN_BODIES = [
    b'{"error":"not_found","message":"Rota desconhecida. Use GET /api/devices."}',
    b'{"error":"invalid_body","message":"O corpo do pedido n\xc3\xa3o chegou inteiro. Envie o corpo completo."}',
    b'{"error":"internal_error","message":"Erro interno do servidor. Procure o hor\xc3\xa1rio desta chamada no log."}',
]

AUDIT_LINE = ("10-Dec-2026 12:00:00.123 INFO [http-nio-127.0.0.1-18080-exec-3] com.example.simut.DevicesApiServlet.putAlarms "
              "PUT de limites de alarme: origem=127.0.0.1 uid=SIMU-E2E-0001 slot=0 limites=tempMin=2.5,tempMax=8.0 resultado=aplicado")
CLOSED_API_WARNING_LINE = ("10-Dec-2026 12:00:00.001 WARNING [Catalina-utility-1] com.example.simut.ApiAccessFilter.init "
                      "SIMUT_API_TOKEN ausente ou curta: a API do front fica fechada.")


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


class HeaderTests(unittest.TestCase):
    def test_a_header_is_found_whatever_its_case(self) -> None:
        # Tomcat answers `Retry-After`, a proxy may lower-case it: the old inline lookups were case-sensitive in one place.
        headers = {"retry-after": "5", "X-CONTENT-TYPE-OPTIONS": "nosniff"}
        self.assertEqual(E2E.header(headers, "Retry-After"), "5")
        self.assertEqual(E2E.header(headers, "x-content-type-options"), "nosniff")

    def test_an_absent_header_is_none_so_that_an_absent_one_never_equals_the_expected_value(self) -> None:
        self.assertIsNone(E2E.header({"Content-Type": "application/json"}, "WWW-Authenticate"))


class InternalsTests(unittest.TestCase):
    def test_tomcats_own_error_pages_are_caught(self) -> None:
        # The detector is what the 404 and stalled-body checks stand on: it must see what the review saw.
        self.assertEqual(E2E.leaks_internals(TOMCAT_404_PAGE.encode()), ["Tomcat"], "the server's name, with its version after it")
        found = E2E.leaks_internals(TOMCAT_500_PAGE.encode())
        for needle in ("Tomcat", "Exception", "org.apache.", "com.example.", "java.net.", ".java:179"):
            self.assertIn(needle, found, f"{needle!r} in {found}")

    def test_a_stack_frame_with_at_is_caught_too(self) -> None:
        self.assertTrue(E2E.leaks_internals(b"\tat com.acme.Thing.run(Thing.java:12)"))
        self.assertTrue(E2E.leaks_internals(b"Caused by: java.io.IOException"))

    def test_the_examples_own_error_bodies_are_clean(self) -> None:
        for body in CLEAN_BODIES:
            self.assertEqual(E2E.leaks_internals(body), [], body)
            self.assertIsNotNone(E2E.json_error(body), "and each is the example's error body")


class AuditTests(unittest.TestCase):
    def test_an_audit_line_is_read_into_its_fields(self) -> None:
        self.assertEqual(E2E.audit_lines([AUDIT_LINE]),
                         [E2E.Audit("127.0.0.1", "SIMU-E2E-0001", 0, "tempMin=2.5,tempMax=8.0", "aplicado")])

    def test_the_outcome_may_have_spaces(self) -> None:
        line = AUDIT_LINE.replace("resultado=aplicado", "resultado=falhou: SimutBusyException")
        self.assertEqual(E2E.audit_lines([line])[0].outcome, "falhou: SimutBusyException")

    def test_only_audit_lines_at_info_count_and_each_counts_once(self) -> None:
        other = "10-Dec-2026 12:00:00.200 INFO [main] com.example.simut.SimutBootstrap.contextInitialized SIMUT backend pronto"
        warning = AUDIT_LINE.replace(" INFO ", " WARNING ")
        self.assertEqual(len(E2E.audit_lines([other, AUDIT_LINE, warning, AUDIT_LINE, "garbage"])), 2)
        self.assertEqual(E2E.audit_lines([]), [])

    def test_a_line_with_the_fields_in_another_order_is_not_an_audit_line(self) -> None:
        self.assertEqual(E2E.audit_lines([AUDIT_LINE.replace("uid=SIMU-E2E-0001 slot=0", "slot=0 uid=SIMU-E2E-0001")]), [])


class TokenWarningTests(unittest.TestCase):
    def test_a_warning_that_names_the_variable_is_found_and_other_lines_are_not(self) -> None:
        lines = [CLOSED_API_WARNING_LINE, CLOSED_API_WARNING_LINE.replace(" WARNING ", " INFO "),
                 "10-Dec-2026 12:00:00.002 WARNING [main] com.example.simut.SimutWebhookServlet.receive Webhook recusado"]
        self.assertEqual(E2E.token_warnings(lines), [CLOSED_API_WARNING_LINE])


class SimulatorLogTests(unittest.TestCase):
    def test_only_503_answers_are_counted(self) -> None:
        log = ('127.0.0.1 - - [10/Dec/2026 12:00:00] "GET /_sim/state HTTP/1.1" 200 -\n'
               '127.0.0.1 - - [10/Dec/2026 12:00:01] "POST /api/alarms HTTP/1.1" 503 -\n'
               '127.0.0.1 - - [10/Dec/2026 12:00:06] "POST /api/alarms HTTP/1.1" 503 -\n'
               '127.0.0.1 - - [10/Dec/2026 12:00:07] "POST /api/commit HTTP/1.1" 200 -\n'
               "SIMUT simulator listening on http://127.0.0.1:503 (uid=X)\n")
        self.assertEqual(E2E.simulator_refusals(log), 2)
        self.assertEqual(E2E.simulator_refusals(""), 0)


def capturing_server(delay: float = 0.0, status: int = 200) -> tuple[ThreadingHTTPServer, list[dict[str, Any]], dict[str, int]]:
    """A local HTTP server that records each request (method, path, headers, body) and answers `status`; it also counts
    how many requests were in flight at once."""
    seen: list[dict[str, Any]] = []
    flight = {"now": 0, "most": 0}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def handle_any(self) -> None:
            with lock:
                flight["now"] += 1
                flight["most"] = max(flight["most"], flight["now"])
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
            time.sleep(delay)
            payload = b'{"error":"device_busy","message":"m"}'
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "5")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            with lock:
                flight["now"] -= 1

        do_GET = do_PUT = do_POST = handle_any

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen, flight


class RequestHelperTests(unittest.TestCase):
    TOKEN = "t" * 32

    def tomcat(self, port: int, token: str | None) -> Any:
        return E2E.Tomcat(Path("/nonexistent/home"), Path("/nonexistent/base"), Path("/nonexistent/jdk"), port, token)

    def serve(self, delay: float = 0.0, status: int = 200) -> tuple[ThreadingHTTPServer, list[dict[str, Any]], dict[str, int]]:
        server, seen, flight = capturing_server(delay, status)
        self.addCleanup(server.server_close)  # cleanups run last-in first-out: the loop stops, then the socket closes
        self.addCleanup(server.shutdown)
        return server, seen, flight

    def test_the_token_is_sent_only_when_the_call_is_authorized(self) -> None:
        # "No token gives 401" proves nothing if the helper sent a token anyway; "the token gives 200" proves nothing if it did not.
        server, seen, _ = self.serve()
        tomcat = self.tomcat(server.server_address[1], self.TOKEN)
        E2E.api(tomcat, "GET", "/devices")
        E2E.api(tomcat, "GET", "/devices", authorized=False)
        E2E.api(tomcat, "GET", "/devices", headers={"Authorization": "Basic abc"}, authorized=False)
        self.assertEqual([r["headers"].get("Authorization") for r in seen], [f"Bearer {self.TOKEN}", None, "Basic abc"])
        self.assertEqual({r["path"] for r in seen}, {"/simut/api/devices"})

    def test_an_instance_without_a_token_sends_none(self) -> None:
        server, seen, _ = self.serve()
        E2E.api(self.tomcat(server.server_address[1], None), "GET", "/devices")
        self.assertNotIn("Authorization", seen[0]["headers"])

    def test_put_alarms_sends_json_to_the_slot_route(self) -> None:
        server, seen, _ = self.serve()
        tomcat = self.tomcat(server.server_address[1], self.TOKEN)
        E2E.put_alarms(tomcat, "UID1", 3, {"tempMin": 2.5, "tempMax": 8.0})
        E2E.put_alarms(tomcat, "UID1", 3, b'{"tempMin":"cold"}')
        self.assertEqual({(r["method"], r["path"]) for r in seen}, {("PUT", "/simut/api/devices/UID1/sensors/3/alarms")})
        self.assertEqual(json.loads(seen[0]["body"]), {"tempMin": 2.5, "tempMax": 8.0})
        self.assertEqual(seen[1]["body"], b'{"tempMin":"cold"}', "raw bytes go as they are")
        self.assertEqual(seen[0]["headers"].get("Content-Type"), "application/json")

    def test_a_call_with_no_answer_is_a_status_zero_with_the_reason(self) -> None:
        port = E2E.free_port()  # nothing listens there now
        status, headers, body = E2E.attempt(lambda: E2E.put_alarms(self.tomcat(port, self.TOKEN), "U", 0, {"tempMin": 1.0}))
        self.assertEqual((status, headers), (0, {}))
        self.assertIn(b"Error", body)

    def test_a_stalled_put_announces_more_than_it_sends_and_waits_for_the_answer(self) -> None:
        # A stall that sent the whole body would test an ordinary PUT: the server below records what arrives.
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        got: dict[str, bytes] = {}

        def serve() -> None:
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(2)
                data = b""
                try:
                    while True:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                        if b"\r\n\r\n" in data and data.endswith(b'{"te'):
                            break
                except TimeoutError:
                    pass
                got["request"] = data
                time.sleep(0.5)
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Type: application/json\r\nContent-Length: 2\r\n"
                             b"Connection: close\r\n\r\n{}")

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        tomcat = self.tomcat(listener.getsockname()[1], self.TOKEN)
        (status, headers, body), took = E2E.stalled_put(tomcat, "UID1", 60, b'{"te', 10)
        thread.join(5)
        head, _, sent = got["request"].partition(b"\r\n\r\n")
        self.assertEqual((status, body, E2E.header(headers, "Content-Type")), (400, b"{}", "application/json"))
        self.assertGreaterEqual(took, 0.5, "the helper waits for the server's answer")
        self.assertIn(b"PUT /simut/api/devices/UID1/sensors/0/alarms HTTP/1.1", head)
        self.assertIn(b"Content-Length: 60", head)
        self.assertIn(f"Authorization: Bearer {self.TOKEN}".encode(), head)
        self.assertEqual(sent, b'{"te', "four bytes of the sixty, not the whole body")

    def test_a_stalled_put_that_gets_no_answer_reports_status_zero(self) -> None:
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)  # it accepts into the backlog and never answers
        tomcat = self.tomcat(listener.getsockname()[1], self.TOKEN)
        (status, _, body), took = E2E.stalled_put(tomcat, "UID1", 60, b'{"te', 0.5)
        self.assertEqual(status, 0)
        self.assertIn(b"timed out", body)
        self.assertLess(took, 5)

    def test_a_burst_sends_every_request_at_once_and_runs_the_probe_meanwhile(self) -> None:
        # Sent one after the other, 8 requests of 0.3 s would never be in flight together: `most` would be 1.
        server, seen, flight = self.serve(delay=0.3, status=429)
        tomcat = self.tomcat(server.server_address[1], self.TOKEN)
        results, extra = E2E.burst(tomcat, "UID1", {"tempMin": 3.0, "tempMax": 9.0}, 8, lambda: "probe ran")
        self.assertEqual(extra, "probe ran")
        self.assertEqual(len(results), 8)
        self.assertEqual({answer[0] for answer, _ in results}, {429})
        self.assertEqual(len(seen), 8)
        self.assertGreaterEqual(flight["most"], 4, "the requests overlap")
        self.assertTrue(all(seconds >= 0.3 for _, seconds in results))

    def test_the_console_of_an_instance_is_read_from_an_offset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tomcat = E2E.Tomcat(Path("/nonexistent"), Path(tmp), Path("/nonexistent"), 1, None)
            (Path(tmp) / "logs").mkdir()
            tomcat.console.write_text("first\n", encoding="utf-8")
            mark = tomcat.console_size()
            with tomcat.console.open("a", encoding="utf-8") as f:
                f.write("second\nthird\n")
            self.assertEqual(tomcat.console_lines_since(mark), ["second", "third"])
            self.assertEqual(tomcat.console_lines_since(0), ["first", "second", "third"])


class ApiTokenTests(unittest.TestCase):
    def test_the_generated_token_is_the_shortest_the_example_accepts(self) -> None:
        # One character longer would leave the 31-character mutant of the closed-API check as a 32-character token.
        for _ in range(50):
            self.assertEqual(len(E2E.new_api_token()), E2E.API_TOKEN_MIN_LENGTH)

    def test_the_token_reaches_tomcat_by_the_environment_and_only_when_set(self) -> None:
        class FakePg:
            port = 5432
            app_password = "p" * 20

        with_token = E2E.tomcat_app_env(FakePg(), "k" * 32)
        self.assertEqual(with_token["SIMUT_API_TOKEN"], "k" * 32)
        self.assertNotIn("SIMUT_API_TOKEN", E2E.tomcat_app_env(FakePg(), None), "absent means not set, not empty")

    def test_clean_simut_env_strips_caller_simut_and_catalina_pid(self) -> None:
        cleaned = E2E.clean_simut_env({
            "PATH": "/usr/bin",
            "SIMUT_API_TOKEN": "caller-token",
            "SIMUT_FIRMWARE": "3.0.4-pro",
            "SIMUT_HOST": "192.0.2.1",
            "CATALINA_PID": "/var/run/catalina.pid",
        })
        self.assertEqual(cleaned, {"PATH": "/usr/bin"})



if __name__ == "__main__":
    unittest.main()
