#!/usr/bin/env python3
"""Tests for tools/bench_openapi_parity.py: check() judges one answer against the contract, so it runs without a board.

The tool only ever ran against a board, and a verdict nobody can run offline is an instrument nobody proved. Each
case builds an Answer by hand and asks check() what it finds; the contract is the real one, so a case also breaks
when the contract and the tool stop agreeing on what a header or a status means.

The cases that carry the most weight are the two the review found wrong: a header the contract documents but does
not require (the 503 "no memory" of commit_all has no Retry-After) is not a finding when absent, and a header the
contract documents for other answers of the operation is a finding when it shows up in one that does not document
it (a Retry-After on the 503 of /api/calib, which the contract says has none).
"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import bench_openapi_parity as bench  # noqa: E402

DOC, _ = bench.vo.load_spec((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))

PERMS_OK = {
    "user": "admin",
    "perms": 65535,
    "ntp": 1,
    "time": 1790164800,
    "version": "3.0.4-pro",
    "env": "pico_w_release",
    "mc": 0,
    "lic": 1,
    "langCode": "pt",
    "langName": "Português",
}


def answer(status: int, headers: dict[str, str] | None = None, body: Any = None) -> bench.Answer:
    """What call() returns: header names in lower case, the body as bytes."""
    raw = b"" if body is None else json.dumps(body).encode("utf-8")
    return bench.Answer(status, {k.lower(): v for k, v in (headers or {}).items()}, [], raw)


def check(method: str, path: str, ans: bench.Answer, doc: dict[str, Any] | None = None) -> list[str]:
    return bench.check(DOC if doc is None else doc, method, path, ans)


class HeaderTests(unittest.TestCase):
    def test_required_header_missing_is_a_finding(self) -> None:
        found = check("GET", "/api/login_init", answer(429, body={"ok": False, "err": 3, "retryAfter": 5}))
        self.assertEqual(len(found), 1, found)
        self.assertIn("Retry-After", found[0])
        self.assertIn("required", found[0])

    def test_required_header_present_passes(self) -> None:
        found = check("GET", "/api/login_init", answer(429, {"Retry-After": "5"}, {"ok": False, "err": 3, "retryAfter": 5}))
        self.assertEqual(found, [])

    def test_header_name_is_matched_ignoring_case(self) -> None:
        # call() lower-cases the names it reads; the contract writes them as the RFC does.
        found = check("POST", "/api/calib", answer(429, {"retry-after": "5"}, {"error": "rate limited"}))
        self.assertEqual(found, [])

    def test_optional_header_absent_is_not_a_finding(self) -> None:
        # The 503 of commit_all has two causes and Retry-After comes with one: "no memory" has none.
        found = check("POST", "/api/commit_all", answer(503, body={"error": "no memory"}))
        self.assertEqual(found, [], "a header the contract documents without required: true may be absent")

    def test_optional_header_present_passes(self) -> None:
        found = check("POST", "/api/commit_all", answer(503, {"Retry-After": "5"}, {"error": "Display in use. Retry shortly."}))
        self.assertEqual(found, [])

    def test_component_response_header_is_required(self) -> None:
        # The 503 of force_chpass is the DisplayInUse component, whose Retry-After the firmware always sends.
        body = {"error": "Display in use. Retry shortly."}
        self.assertEqual(check("POST", "/api/force_chpass", answer(503, {"Retry-After": "5"}, body)), [])
        found = check("POST", "/api/force_chpass", answer(503, body=body))
        self.assertEqual(len(found), 1, found)
        self.assertIn("Retry-After", found[0])

    def test_header_documented_for_other_answers_but_not_this_one_is_a_finding(self) -> None:
        # /api/calib documents Retry-After on its 429 and says the 503 (NTP not synced) has none.
        found = check("POST", "/api/calib", answer(503, {"Retry-After": "5"}, {"error": "NTP not synced"}))
        self.assertEqual(len(found), 1, found)
        self.assertIn("Retry-After", found[0])
        self.assertIn("429", found[0], "the finding names the answers that do document the header")

    def test_the_same_503_without_the_header_passes(self) -> None:
        self.assertEqual(check("POST", "/api/calib", answer(503, body={"error": "NTP not synced"})), [])

    def test_cookie_documented_only_on_the_302_is_a_finding_on_the_204(self) -> None:
        self.assertEqual(check("GET", "/logout", answer(204)), [])
        found = check("GET", "/logout", answer(204, {"Set-Cookie": "SIMUTSESS=0"}))
        self.assertEqual(len(found), 1, found)
        self.assertIn("Set-Cookie", found[0])

    def test_logout_302_needs_both_headers(self) -> None:
        both = {"Location": "/login", "Set-Cookie": "SIMUTSESS=0"}
        self.assertEqual(check("GET", "/logout", answer(302, both)), [])
        found = check("GET", "/logout", answer(302, {"Location": "/login"}))
        self.assertEqual(len(found), 1, found)
        self.assertIn("Set-Cookie", found[0])

    def test_header_no_answer_documents_is_ignored(self) -> None:
        # The contract is not a list of every header the board sends: Cache-Control and Content-Type go unjudged.
        headers = {"Content-Type": "application/json", "Cache-Control": "no-store", "Connection": "close"}
        self.assertEqual(check("GET", "/api/perms", answer(200, headers, PERMS_OK)), [])


class ContractSemanticsTests(unittest.TestCase):
    """The verdict follows the contract's own flag: change `required` and the verdict changes."""

    def test_dropping_required_makes_the_absence_acceptable(self) -> None:
        doc = copy.deepcopy(DOC)
        del doc["paths"]["/api/login_init"]["get"]["responses"]["429"]["headers"]["Retry-After"]["required"]
        found = check("GET", "/api/login_init", answer(429, body={"ok": False, "err": 3, "retryAfter": 5}), doc)
        self.assertEqual(found, [])

    def test_adding_required_makes_the_absence_a_finding(self) -> None:
        doc = copy.deepcopy(DOC)
        doc["paths"]["/api/commit_all"]["post"]["responses"]["503"]["headers"]["Retry-After"]["required"] = True
        found = check("POST", "/api/commit_all", answer(503, body={"error": "no memory"}), doc)
        self.assertEqual(len(found), 1, found)

    def test_a_header_added_to_the_contract_for_this_answer_stops_being_undue(self) -> None:
        doc = copy.deepcopy(DOC)
        doc["paths"]["/api/calib"]["post"]["responses"]["503"]["headers"] = {"Retry-After": {"schema": {"type": "integer"}}}
        found = check("POST", "/api/calib", answer(503, {"Retry-After": "5"}, {"error": "NTP not synced"}), doc)
        self.assertEqual(found, [])


class StatusAndBodyTests(unittest.TestCase):
    def test_calibration_versioned_fields(self) -> None:
        self.assertIn("/api/calib", bench.READ_ONLY_GETS)
        sensor = dict(bench.vo.BLOCKED_CALIB_SENSOR)
        body = {"ntp": False, "calibVersion": 100, "picoUID": "SIMU1", "sensors": [sensor]}
        for flag in (True, False):
            sensor["blocked"] = flag
            self.assertEqual(check("GET", "/api/calib", answer(200, body=body)), [])
        del sensor["blocked"]
        self.assertEqual(check("GET", "/api/calib", answer(200, body=body)), [])
        sensor["blocked"] = 1
        self.assertTrue(check("GET", "/api/calib", answer(200, body=body)))


    def test_undocumented_status_is_a_finding(self) -> None:
        found = check("GET", "/api/users", answer(418, body={"error": "teapot"}))
        self.assertEqual(len(found), 1, found)
        self.assertIn("não documentado", found[0])

    def test_unknown_operation_is_a_finding(self) -> None:
        found = check("GET", "/api/nope", answer(200, body={}))
        self.assertEqual(len(found), 1, found)
        self.assertIn("não tem a operação", found[0])

    def test_valid_body_passes(self) -> None:
        self.assertEqual(check("GET", "/api/perms", answer(200, body=PERMS_OK)), [])

    def test_missing_required_property_is_a_finding(self) -> None:
        body = {k: v for k, v in PERMS_OK.items() if k != "mc"}
        found = check("GET", "/api/perms", answer(200, body=body))
        self.assertEqual(len(found), 1, found)
        self.assertIn("mc", found[0])

    def test_a_value_the_schema_refuses_is_reported_without_echoing_it(self) -> None:
        received = "VALUE-THAT-MUST-NOT-LEAK"
        found = check("GET", "/api/perms", answer(200, body={**PERMS_OK, "perms": received}))
        self.assertEqual(len(found), 1, found)
        self.assertNotIn(received, found[0], "a finding names the keyword and the expected value, never the received one")
        self.assertIn("perms", found[0])

    def test_body_that_is_not_json_is_a_finding(self) -> None:
        bad = bench.Answer(200, {}, [], b"<html>not json</html>")
        found = check("GET", "/api/perms", bad)
        self.assertEqual(len(found), 1, found)
        self.assertIn("não é JSON", found[0])

    def test_body_where_the_contract_documents_none_is_a_finding(self) -> None:
        raw = bench.Answer(204, {}, [], b"unexpected")
        found = check("GET", "/logout", raw)
        self.assertEqual(len(found), 1, found)
        self.assertIn("não documenta corpo", found[0])

    def test_status_sensor_query_and_v325_fields_match_contract(self) -> None:
        detail = {
            "slot": 0,
            "name": "Câmara 1",
            "id": "STM0009",
            "type": "DS18B20",
            "rom": "28FF641E8016034A",
            "pe": 1790164800,
            "ds_res": 12,
            "i2c": "",
            "pins": [{"l": "1-Wire", "g": 0}],
            "err": 0,
            "mis": 0,
            "tot": 42,
            "cerr": 0,
            "cok": 42,
            "buf": 10,
            "win": 10,
            "int_ms": 2000,
            "samp_ms": 2000,
            "hist_min": 1,
            "age_ms": 250,
            "al": 1,
            "ch": [
                {
                    "k": "temp",
                    "i18n": "ch_temp",
                    "u": "°C",
                    "dec": 2,
                    "val": 4.25,
                    "raw": 4.25,
                    "min": 2.0,
                    "max": 8.0,
                    "off": 0.0,
                    "cm": "none",
                    "pts": [],
                }
            ],
        }
        status = {
            "sys": {
                "name": "simut",
                "ver": "3.2.6-pro",
                "env": "releasetwo",
                "uid": "6A73539D612923CA",
                "mac": "28:cd:c1:0a:1b:2c",
                "cfg": "3F2A91C4",
                "uptime": 120000,
                "rssi": -55,
                "ip": "192.168.3.33",
                "theme": 0,
                "heap_f": 60000,
                "heap_t": 230400,
                "heap_lb": 40960,
                "fs_u": 100000,
                "fs_t": 1048576,
                "time": 1790164800,
                "ntp": 1,
                "pending": 0,
                "tel": 1,
                "hi": 1,
                "cap": 1,
                "feat": 262026,
                "lic": 1,
                "mcut": 34.5,
            },
            "metr": {"so": 10, "se": 0, "tmn": 33.8, "tmx": 35.2},
            "sensors": [],
        }
        self.assertEqual(check("GET", "/api/status", answer(200, body=status)), [])
        self.assertEqual(check("GET", "/api/status?sensor=0", answer(200, body=detail)), [])
        self.assertEqual(check("GET", "/api/status?sensor=99", answer(400, body={"error": "Invalid sensor slot"})), [])
        self.assertEqual(check("GET", "/api/status?sensor=5", answer(404, body={"error": "Sensor not active"})), [])
        low_rssi = {"ok": False, "error": "low_rssi", "rssi": -92, "min": -88}
        self.assertEqual(check("POST", "/api/action?op=tel_sync", answer(503, body=low_rssi)), [])

    def test_wired_11_slot_sensors_and_status_match_contract(self) -> None:
        sensors_11 = {
            "nslot": 11,
            "npin": 4,
            "gmax": 10,
            "types": [
                {"t": 2, "n": "DHT22", "nv": 2, "ch": 3, "sn": False, "pins": ["Data"]},
                {"t": 5, "n": "BMP280", "nv": 2, "ch": 5, "sn": False, "pins": ["SDA", "SCL"]},
            ],
            "slots": [
                {
                    "i": i,
                    "a": i == 1,
                    "t": 2 if i == 1 else 0,
                    "p": [3, 255, 255, 255] if i == 1 else [255, 255, 255, 255],
                    "rom": "0000000000000000" if i == 1 else "",
                    "hwId": "STH0005" if i == 1 else "",
                    "name": "DHT22" if i == 1 else "",
                    "al": False,
                    "lim": {"temp": [0.0, 10.0], "hum": [20.0, 80.0]},
                    "dec": {"temp": 1, "hum": 0, "press": 0},
                }
                for i in range(11)
            ],
        }
        wired_status = {
            "sys": {
                "name": "SIM0025",
                "ver": "3.2.6-pro",
                "env": "wiretft",
                "uid": "E6642815E34C1824",
                "mac": "2A:15:E3:4E:18:24",
                "cfg": "39E79D98",
                "uptime": 60000,
                "link": 1,
                "ip": "192.168.3.40",
                "theme": 0,
                "heap_f": 60000,
                "heap_t": 230400,
                "heap_lb": 40960,
                "fs_u": 100000,
                "fs_t": 1048576,
                "time": 1790164800,
                "ntp": 1,
                "pending": 0,
                "tel": 1,
                "hi": 1,
                "cap": 1,
                "feat": 262026,
                "lic": 1,
                "mcut": 33.7,
            },
            "metr": {"tmn": 33.2, "tmx": 37.4},
            "sensors": [],
        }
        detail_1 = {
            "slot": 1,
            "name": "DHT22",
            "id": "STH0005",
            "type": "DHT22",
            "rom": "",
            "pe": 1790164800,
            "ds_res": 0,
            "i2c": "",
            "pins": [{"l": "Data", "g": 3}],
            "err": 0,
            "mis": 0,
            "tot": 37,
            "cerr": 0,
            "cok": 37,
            "buf": 10,
            "win": 10,
            "int_ms": 2000,
            "samp_ms": 2000,
            "hist_min": 1,
            "age_ms": 14,
            "al": 0,
            "ch": [
                {
                    "k": "temp",
                    "i18n": "ch_temp",
                    "u": "°C",
                    "dec": 1,
                    "val": 24.5,
                    "raw": 24.5,
                    "min": 0.0,
                    "max": 10.0,
                    "off": 0.0,
                    "cm": "none",
                    "pts": [],
                }
            ],
        }
        self.assertEqual(check("GET", "/api/sensors", answer(200, body=sensors_11)), [])
        self.assertEqual(check("GET", "/api/status", answer(200, body=wired_status)), [])
        self.assertEqual(check("GET", "/api/status?sensor=1", answer(200, body=detail_1)), [])
        self.assertEqual(check("GET", "/api/status?sensor=11", answer(400, body={"error": "Invalid sensor slot"})), [])
        bad = check("GET", "/api/sensors", answer(200, body={**sensors_11, "nslot": 12}))
        self.assertEqual(len(bad), 1, bad)


if __name__ == "__main__":
    unittest.main()
