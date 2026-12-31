#!/usr/bin/env python3
"""Unit and OpenAPI contract parity tests for simulator/simut_sim.py."""

from __future__ import annotations

import contextlib
import copy
import http.client
import io
import json
import select
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "openapi"))

import simut_sim  # noqa: E402
from simut_sim import SimutDevice, SimutServer, is_valid_name, request_args, sha256_latin1  # noqa: E402
from validate_openapi import build_validator  # noqa: E402


class HttpHelper:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    def request(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers or {}, method=method)  # noqa: S310 - local http://127.0.0.1
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:  # noqa: S310 - local http://127.0.0.1
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as err:
            try:
                return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()
            finally:
                err.close()

    def get_json(self, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], Any]:
        st, hdrs, raw = self.request("GET", path, headers=headers)
        return st, hdrs, json.loads(raw.decode("utf-8")) if raw else None

    def post_form(
        self, path: str, fields: dict[str, str], headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], Any]:
        hdrs = {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}
        body = urllib.parse.urlencode(fields).encode("utf-8")
        st, rhdrs, raw = self.request("POST", path, headers=hdrs, data=body)
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            parsed = raw.decode("utf-8", errors="replace")
        return st, rhdrs, parsed

    def login(self, user: str, password: str) -> tuple[int, dict[str, str], Any, str | None]:
        st_init, _, init_body = self.get_json("/api/login_init")
        assert st_init == 200
        st, hdrs, body = self.post_form(
            "/api/login",
            {"user": user, "pass": sha256_latin1(password), "nonce": init_body["nonce"]},
        )
        token = None
        if "set-cookie" in hdrs:
            for part in hdrs["set-cookie"].split(";"):
                part = part.strip()
                if part.startswith("SIMUTSESS="):
                    token = part.split("=", 1)[1]
        return st, hdrs, body, token


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


class SimutSimulatorTests(unittest.TestCase):
    openapi_doc: Any

    @classmethod
    def setUpClass(cls) -> None:
        spec_path = ROOT / "openapi" / "simut-api.yaml"
        cls.openapi_doc = yaml.safe_load(spec_path.read_text(encoding="utf-8"))

    def setUp(self) -> None:
        self.device = SimutDevice(reboot_ms=150)
        self.server = SimutServer("127.0.0.1", 0, self.device, verbose=False)
        self.server.start_background()
        port = self.server.server_address[1]
        self.client = HttpHelper(f"http://127.0.0.1:{port}")

    def tearDown(self) -> None:
        self.server.stop()

    def _validate(self, schema_name: str, payload: Any) -> None:
        build_validator(self.openapi_doc, schema_name).validate(payload)

    def test_auth_login_cookie_bearer_logout_and_limits(self) -> None:
        st, _, init_data = self.client.get_json("/api/login_init")
        self.assertEqual(st, 200)
        self._validate("LoginInitResponse", init_data)

        # Login with service account
        st, _, login_body, token = self.client.login("servidor", "servidor1234")
        self.assertEqual(st, 200)
        self.assertIsNotNone(token)
        self._validate("LoginSuccessResponse", login_body)

        # Bearer works
        st, _, perms = self.client.get_json("/api/perms", {"Authorization": f"Bearer {token}"})
        self.assertEqual(st, 200)
        self._validate("PermsResponse", perms)
        self.assertEqual(perms["perms"], 7945)

        # Cookie takes precedence over Authorization: Bearer
        st, _, _ = self.client.get_json(
            "/api/perms",
            {"Cookie": "OTHER=1", "Authorization": f"Bearer {token}"},
        )
        self.assertEqual(st, 401)

        # Same account replaces old session token
        _, _, _, token2 = self.client.login("servidor", "servidor1234")
        st_old, _, _ = self.client.get_json("/api/perms", {"Authorization": f"Bearer {token}"})
        st_new, _, _ = self.client.get_json("/api/perms", {"Authorization": f"Bearer {token2}"})
        self.assertEqual(st_old, 401)
        self.assertEqual(st_new, 200)

        # Logout via Bearer returns 204 and revokes token
        st_out, _, raw_out = self.client.request("GET", "/logout", {"Authorization": f"Bearer {token2}"})
        self.assertEqual(st_out, 204)
        self.assertEqual(raw_out, b"")
        st_after, _, _ = self.client.get_json("/api/perms", {"Authorization": f"Bearer {token2}"})
        self.assertEqual(st_after, 401)

        # Logout via Cookie returns 302 -> /login
        _, _, _, tok_cookie = self.client.login("admin", "admin1234")
        opener = urllib.request.build_opener(NoRedirectHandler())
        req = urllib.request.Request(f"{self.client.base_url}/logout", headers={"Cookie": f"SIMUTSESS={tok_cookie}"})  # noqa: S310
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req)
        try:
            self.assertEqual(ctx.exception.code, 302)
            self.assertEqual(ctx.exception.headers.get("Location"), "/login")
        finally:
            ctx.exception.close()

    def test_three_session_cap_and_lockout(self) -> None:
        _, _, _, tok_admin = self.client.login("admin", "admin1234")
        _, _, _, tok_srv = self.client.login("servidor", "servidor1234")
        auth_srv = {"Authorization": f"Bearer {tok_srv}"}

        # Create 2 more accounts (total 4 accounts)
        st, _, res = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "op1", "perms": 1}, {"type": "add", "name": "op2", "perms": 1}]}})},
            auth_srv,
        )
        self.assertEqual(st, 200)
        creds = {c["u"]: c["p"] for c in res["creds"]}

        # Occupy 3rd slot with op1
        st1, _, _, _ = self.client.login("op1", creds["op1"])
        self.assertEqual(st1, 200)

        # 4th distinct account (op2) is refused with 403 err:3
        st2, _, body2, _ = self.client.login("op2", creds["op2"])
        self.assertEqual(st2, 403)
        self.assertEqual(body2["err"], 3)

        # Wrong password triggers exponential lockout (401 -> 403)
        self.client.request("GET", "/logout", {"Authorization": f"Bearer {tok_admin}"})
        st_bad, _, body_bad, _ = self.client.login("admin", "wrong")
        self.assertEqual(st_bad, 401)
        self.assertEqual(body_bad["err"], 2)
        self.assertGreaterEqual(body_bad["lockSec"], 2)

        st_locked, _, body_locked, _ = self.client.login("admin", "admin1234")
        self.assertEqual(st_locked, 403)
        self.assertEqual(body_locked["err"], 2)

    def test_users_pin_policy_and_password_changes(self) -> None:
        _, _, _, tok_srv = self.client.login("servidor", "servidor1234")
        auth_srv = {"Authorization": f"Bearer {tok_srv}"}

        # Subset rule: 265 (USER_MGR|SYS_CONFIG|DASHBOARD) cannot grant 6144
        st, _, res = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "lowmgr", "perms": 265}]}})},
            auth_srv,
        )
        self.assertEqual(st, 200)
        low_pass = res["creds"][0]["p"]
        # Force change password on lowmgr (Latin-1 accented password)
        st_l, _, lbody, tok_low = self.client.login("lowmgr", low_pass)
        self.assertEqual(st_l, 200)
        self.assertEqual(lbody["redirect"], "/force_chpass")
        auth_low = {"Authorization": f"Bearer {tok_low}"}

        # Write before chpass returns 409
        st_409, _, b409 = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "x", "perms": 1}]}})},
            auth_low,
        )
        self.assertEqual(st_409, 409)
        self.assertEqual(b409["next"], "/api/force_chpass")

        new_hash = sha256_latin1("senhã123")
        st_fc, _, fc_body = self.client.post_form("/api/force_chpass", {"p1": new_hash, "p2": new_hash}, auth_low)
        self.assertEqual(st_fc, 200)
        self.assertEqual(fc_body, {"status": "ok"})

        # lowmgr tries to create user with perms 6144 -> rejected users.perms
        st_sub, _, b_sub = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "pjoao", "perms": 6144}]}})},
            auth_low,
        )
        self.assertEqual(st_sub, 200)
        self.assertEqual(b_sub["rejected"], ["users.perms"])

        # Service account (7433) creates pjoao with valid PIN
        st_ok, _, b_ok = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "pjoao", "perms": 6144, "pin": "482913"}]}})},
            auth_srv,
        )
        self.assertEqual(st_ok, 200)
        self._validate("CommitResponse", b_ok)
        self.assertIn("users", b_ok["applied"])
        self.assertEqual(b_ok["creds"][0]["u"], "pjoao")

        # Duplicate PIN creates user without PIN and rejects users.pin
        st_dup, _, b_dup = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "pmaria", "perms": 6144, "pin": "482913"}]}})},
            auth_srv,
        )
        self.assertEqual(st_dup, 200)
        self.assertEqual(b_dup["rejected"], ["users.pin"])

        # Lowercase PIN rejected; uppercase accepted after enabling pin_alpha=1
        st_pol, _, _ = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"sys": {"pin_min": 6, "pin_kb": 2, "pin_alpha": 1}})},
            auth_srv,
        )
        self.assertEqual(st_pol, 200)

        st_u, _, users = self.client.get_json("/api/users", auth_srv)
        self.assertEqual(st_u, 200)
        for u in users:
            self._validate("UserAccount", u)
        maria_id = next(u["id"] for u in users if u["name"] == "pmaria")

        st_lc, _, b_lc = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "pin", "id": maria_id, "pin": "abc123"}]}})},
            auth_srv,
        )
        self.assertEqual(b_lc["rejected"], ["users.pin"])

        st_uc, _, b_uc = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "pin", "id": maria_id, "pin": "ABC123"}]}})},
            auth_srv,
        )
        self.assertFalse(b_uc.get("rejected"))

        # Reset and delete by id invalidate active session
        st_d, _, b_d = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "del", "id": maria_id}]}})},
            auth_srv,
        )
        self.assertEqual(st_d, 200)

        # HTTPS mode login_chpass checks plaintext strength
        self.device.https_mode = True
        _, _, init2 = self.client.get_json("/api/login_init")
        st_same, _, b_same = self.client.post_form(
            "/api/login_chpass",
            {"user": "lowmgr", "oldpass": "senhã123", "newpass": "senhã123", "nonce": init2["nonce"]},
        )
        self.assertEqual(st_same, 400)
        self.assertEqual(b_same["err"], 5)

        _, _, init3 = self.client.get_json("/api/login_init")
        st_ch, _, b_ch = self.client.post_form(
            "/api/login_chpass",
            {"user": "lowmgr", "oldpass": "senhã123", "newpass": "NovaSenha99", "nonce": init3["nonce"]},
        )
        self.assertEqual(st_ch, 200)
        self.assertEqual(b_ch, {"ok": True})

    def test_sensors_alarms_rename_reboot_and_contract(self) -> None:
        # /api/sensors returns 403 even when unauthenticated
        st_unauth, _, _ = self.client.get_json("/api/sensors")
        self.assertEqual(st_unauth, 403)

        _, _, _, tok = self.client.login("servidor", "servidor1234")
        auth = {"Authorization": f"Bearer {tok}"}

        for path, schema in (
            ("/api/status", "StatusResponse"),
            ("/api/config", "ConfigResponse"),
            ("/api/sensors", "SensorsResponse"),
            ("/api/alarms", "AlarmsResponse"),
        ):
            st, _, data = self.client.get_json(path, auth)
            self.assertEqual(st, 200)
            self._validate(schema, data)

        # Scan sensors
        st_scan, _, scan_start = self.client.post_form("/api/action?op=sensor_scan", {}, auth)
        self.assertEqual(st_scan, 202)
        self.assertTrue(scan_start["started"])
        time.sleep(0.2)
        st_res, _, scan_res = self.client.post_form("/api/action?op=scan_results", {}, auth)
        self.assertEqual(st_res, 200)
        self._validate("ScanResultsResponse", scan_res)

        # Invalid sensor name -> 400
        st_bad_nm, _, _ = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"slots": {"s": [{"i": 0, "name": 'Bad"Name'}]}})},
            auth,
        )
        self.assertEqual(st_bad_nm, 400)

        # Alarm limit out of range -> 400
        st_bad_lim, _, _ = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"alarms": {"sensors": [{"idx": 0, "temp": [-500.0, 10.0]}]}})},
            auth,
        )
        self.assertEqual(st_bad_lim, 400)

        # Live alarm limit + maint > 30d clamped & rejected
        st_alm, _, b_alm = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"alarms": {"sensors": [{"idx": 0, "temp": [1.5, 9.5], "maint": 3000000}]}})},
            auth,
        )
        self.assertEqual(st_alm, 200)
        self.assertFalse(b_alm["reboot"])
        self.assertEqual(b_alm["rejected"], ["maint"])

        # _nosave=1 with reboot field returns 409
        st_ns, _, b_ns = self.client.post_form(
            "/api/commit_all",
            {"_nosave": "1", "_payload": json.dumps({"sys": {"tz": -2}})},
            auth,
        )
        self.assertEqual(st_ns, 409)
        self.assertIn("time", b_ns["reboot_for"])

        # Touch priority -> 503 Display in use
        self.client.post_form("/_sim/touch?sec=2", {})
        st_503, hdrs_503, _ = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"alarms": {"sensors": [{"idx": 0, "active": False}]}})},
            auth,
        )
        self.assertEqual(st_503, 503)
        self.assertEqual(hdrs_503.get("retry-after"), "5")
        self.client.post_form("/_sim/touch?sec=0", {})

        # Live DS18B20 rename via POST /api/calib (no reboot, persists across subsequent reboots)
        calib_body = json.dumps({"sensors": [{"slot": 0, "name": "Câmara DS18B20"}]}).encode("utf-8")
        st_cal, _, raw_cal = self.client.request(
            "POST",
            "/api/calib",
            {"Content-Type": "application/json", **auth},
            calib_body,
        )
        self.assertEqual(st_cal, 200)
        cal_json = json.loads(raw_cal.decode("utf-8"))
        self._validate("CalibUpdateResponse", cal_json)

        # Rename non-ROM sensor (slot 1 DHT22) -> triggers reboot, clears session, preserves hwId, bumps cfg CRC
        st_st0, _, status_before = self.client.get_json("/api/status", auth)
        self.assertEqual(st_st0, 200)
        old_cfg = status_before["sys"]["cfg"]

        st_ren, _, b_ren = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"slots": {"s": [{"i": 1, "name": "Ambiente Novo"}]}})},
            auth,
        )
        self.assertEqual(st_ren, 200)
        self.assertTrue(b_ren["reboot"])
        self.assertEqual(b_ren["reboot_for"], ["slots"])

        time.sleep(0.25)
        st_old_tok, _, _ = self.client.get_json("/api/status", auth)
        self.assertEqual(st_old_tok, 401)

        _, _, _, tok2 = self.client.login("servidor", "servidor1234")
        auth2 = {"Authorization": f"Bearer {tok2}"}
        st_st1, _, status_after = self.client.get_json("/api/status", auth2)
        self.assertEqual(st_st1, 200)
        self.assertNotEqual(status_after["sys"]["cfg"], old_cfg)
        self.assertEqual(status_after["sensors"][0]["name"], "Câmara DS18B20")
        self.assertEqual(status_after["sensors"][1]["name"], "Ambiente Novo")
        self.assertEqual(status_after["sensors"][1]["id"], "STH0001")

    def _raw_request(self, request_head: bytes) -> int:
        port = self.server.server_address[1]
        with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
            sock.sendall(request_head)
            status_line = sock.makefile("rb").readline().decode("latin-1")
        return int(status_line.split()[1])

    def test_atomic_commit_validation_and_http_limits(self) -> None:
        _, _, _, tok = self.client.login("servidor", "servidor1234")
        auth = {"Authorization": f"Bearer {tok}"}

        # A malformed slots.lim channel is named in "rejected" and the rest of the slot still applies, as in the
        # firmware (Commit.cpp). It used to be a 400 here: the simulator was stricter than the board.
        slot1_temp = list(self.device._cfg["slots"][1]["lim"]["temp"])
        st_lim, _, b_lim = self.client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"slots": {"s": [{"i": 1, "al": False, "lim": {"temp": ["x", 5], "hum": [10, 90]}}]}})},
            auth,
        )
        self.assertEqual(st_lim, 200)
        self.assertEqual(b_lim["rejected"], ["slots.lim"])
        self.assertFalse(self.device._cfg["slots"][1]["al"])
        self.assertEqual(self.device._cfg["slots"][1]["lim"]["hum"], [10.0, 90.0])
        self.assertEqual(self.device._cfg["slots"][1]["lim"]["temp"], slot1_temp)

        # A maint that is not a number (NaN, Infinity, null, text, boolean) is ignored with a 200 while the rest of
        # the entry applies, as in the firmware (the limit reader's verdict is discarded, Commit.cpp).
        # It was a 400 here, and before that a ValueError/OverflowError for NaN/Infinity: neither must come back.
        for const in ("NaN", "Infinity", "-Infinity", "null", '"abc"', "true"):
            want = not self.device._cfg["slots"][0]["al"]
            raw = '{"alarms":{"sensors":[{"idx":0,"active":' + ("true" if want else "false") + ',"maint":' + const + "}]}}"
            st_nf, _, b_nf = self.client.post_form("/api/commit_all", {"_payload": raw}, auth)
            self.assertEqual(st_nf, 200, const)
            self.assertNotIn("rejected", b_nf, const)
            self.assertEqual(self.device._cfg["slots"][0]["al"], want, const)
            self.assertEqual(self.device._cfg["slots"][0]["maint_until"], 0, const)
        # ...while a quoted number is a number for the firmware's reader
        st_q, _, b_q = self._commit({"alarms": {"sensors": [{"idx": 0, "maint": "300"}]}}, auth)
        self.assertEqual((st_q, b_q["applied"]), (200, ["maint"]))
        self.assertGreater(self.device._cfg["slots"][0]["maint_until"], 0)

        # Control routes reject bad input with 400 instead of crashing the handler
        st_touch, _, _ = self.client.post_form("/_sim/touch?sec=abc", {})
        self.assertEqual(st_touch, 400)
        st_pe, _, _ = self.client.request(
            "POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, b"[1]"
        )
        self.assertEqual(st_pe, 400)
        st_pe2, _, _ = self.client.request(
            "POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, b'{"slot":0,"temp":["x",1]}'
        )
        self.assertEqual(st_pe2, 400)

        # An oversized body is refused before it is read, on every route (a guard of the simulator, not of the board).
        # A Content-Length that is not a number is NOT refused: the board reads it as 0 (test_rev2_item7).
        head = "POST /api/login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {}\r\n\r\n"
        self.assertEqual(self._raw_request(head.format(999999).encode()), 413)

    def test_panel_edit_webhook_and_cfg_crc(self) -> None:
        received: list[tuple[dict[str, str], Any]] = []

        class ReceiverHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:  # noqa: N802
                ln = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(ln)
                received.append(({k.lower(): v for k, v in self.headers.items()}, json.loads(raw.decode("utf-8"))))
                self.send_response(200)
                self.end_headers()

        rx_srv = HTTPServer(("127.0.0.1", 0), ReceiverHandler)
        rx_thread = threading.Thread(target=rx_srv.serve_forever, daemon=True)
        rx_thread.start()
        try:
            self.device.webhook_url = f"http://127.0.0.1:{rx_srv.server_address[1]}/alarm"
            _, _, state_before = self.client.get_json("/_sim/state")

            body = json.dumps({"slot": 0, "temp": [3.0, 7.0], "maint": 600, "user": "pjoao"}).encode("utf-8")
            st, _, raw_res = self.client.request("POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, body)
            self.assertEqual(st, 200)
            res = json.loads(raw_res.decode("utf-8"))
            self.assertNotEqual(res["cfg"], state_before["cfg"])
            self.assertEqual(len(received), 1)
            hdrs, events = received[0]
            self.assertEqual(hdrs.get("x-simut-uid"), self.device.uid)
            self.assertEqual(hdrs.get("x-simut-cfg"), res["cfg"])
            self.assertEqual(hdrs.get("authorization"), "Bearer simut-secret")
            for ev in events:
                self._validate("AlarmLineEvent", ev)

            # Custom "Name: value" header form
            self.device._cfg["t_key"] = "X-API-Key: my-webhook-token"
            st2, _, _ = self.client.request("POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, body)
            self.assertEqual(st2, 200)
            self.assertEqual(len(received), 2)
            hdrs2, _ = received[1]
            self.assertEqual(hdrs2.get("x-api-key"), "my-webhook-token")
            self.assertIsNone(hdrs2.get("authorization"))

            # Empty t_key sends no auth header
            self.device._cfg["t_key"] = ""
            st3, _, _ = self.client.request("POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, body)
            self.assertEqual(st3, 200)
            self.assertEqual(len(received), 3)
            hdrs3, _ = received[2]
            self.assertIsNone(hdrs3.get("authorization"))
            self.assertIsNone(hdrs3.get("x-api-key"))
        finally:
            rx_srv.shutdown()
            rx_srv.server_close()

    # ── Fidelity items (simulator vs firmware); each name carries the item number of the review ──

    def _service_auth(self) -> dict[str, str]:
        _, _, _, tok = self.client.login("servidor", "servidor1234")
        return {"Authorization": f"Bearer {tok}"}

    def _commit(
        self,
        payload: Any,
        auth: dict[str, str],
        extra: dict[str, str] | None = None,
        path: str = "/api/commit_all",
    ) -> tuple[int, dict[str, str], Any]:
        return self.client.post_form(path, {"_payload": json.dumps(payload), **(extra or {})}, auth)

    def test_item01_forced_change_barrier_answers_409_before_every_api_handler(self) -> None:
        auth_srv = self._service_auth()
        st, _, res = self._commit(
            {"users": {"actions": [{"type": "add", "name": "novo", "perms": 265}, {"type": "add", "name": "dash", "perms": 1}]}},
            auth_srv,
        )
        self.assertEqual(st, 200)
        creds = {c["u"]: c["p"] for c in res["creds"]}
        _, _, body, tok_novo = self.client.login("novo", creds["novo"])
        self.assertEqual(body["redirect"], "/force_chpass")
        auth_novo = {"Authorization": f"Bearer {tok_novo}"}
        barrier = {"error": "Password change required", "next": "/api/force_chpass"}

        # Every data route but the allowlist is refused before the handler runs, whatever the account's bits
        for path in ("/api/status", "/api/config", "/api/users", "/api/sensors", "/api/alarms", "/api/sec_status"):
            st, _, data = self.client.get_json(path, auth_novo)
            self.assertEqual((st, data), (409, barrier), path)
        st, _, data = self.client.post_form("/api/action?op=tel_sync", {}, auth_novo)
        self.assertEqual((st, data), (409, barrier))

        # The allowlist stays reachable, and so does the page-level logout
        st, _, perms = self.client.get_json("/api/perms", auth_novo)
        self.assertEqual((st, perms["mc"]), (200, 1))
        self.assertEqual(self.client.get_json("/api/login_init", auth_novo)[0], 200)

        # The barrier wraps registered handlers only: no handler (unknown path, wrong method) is a plain 404
        self.assertEqual(self.client.request("GET", "/api/nope", auth_novo)[0], 404)
        self.assertEqual(self.client.request("GET", "/api/commit_all", auth_novo)[0], 404)

        # An account with no entry bit gets the barrier's 409, not the handler's 403
        _, _, _, tok_dash = self.client.login("dash", creds["dash"])
        st, _, data = self._commit({"sys": {"tz": -2}}, {"Authorization": f"Bearer {tok_dash}"})
        self.assertEqual((st, data), (409, barrier))

        # Changing the password lifts it
        new_hash = sha256_latin1("novasenha1")
        st, _, data = self.client.post_form("/api/force_chpass", {"p1": new_hash, "p2": new_hash}, auth_novo)
        self.assertEqual((st, data), (200, {"status": "ok"}))
        self.assertEqual(self.client.get_json("/api/status", auth_novo)[0], 200)

    def test_item12_sim_state_counts_logins_and_ntp_route_toggles_the_clock(self) -> None:
        self.assertEqual(self.client.get_json("/_sim/state")[2]["logins"], 0)
        auth = self._service_auth()
        self.client.login("admin", "admin1234")
        self.assertEqual(self.client.get_json("/_sim/state")[2]["logins"], 2)
        # A refused login does not count (it also starts the lockout, so it comes last)
        self.assertEqual(self.client.login("admin", "wrong")[0], 401)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["logins"], 2)

        self.assertEqual(self.client.get_json("/api/status", auth)[2]["sys"]["ntp"], 1)
        st, _, data = self.client.post_form("/_sim/ntp?synced=0", {})
        self.assertEqual((st, data), (200, {"ok": True, "synced": False}))
        self.assertEqual(self.client.get_json("/api/status", auth)[2]["sys"]["ntp"], 0)
        self.assertEqual(self.client.get_json("/api/perms", auth)[2]["ntp"], 0)
        st, _, raw = self.client.request(
            "POST", "/api/calib", {"Content-Type": "application/json", **auth}, b'{"sensors":[{"slot":0,"name":"NTP"}]}'
        )
        self.assertEqual((st, json.loads(raw)), (503, {"error": "NTP not synced"}))

        self.assertEqual(self.client.post_form("/_sim/ntp?synced=1", {})[2], {"ok": True, "synced": True})
        self.assertEqual(self.client.get_json("/api/status", auth)[2]["sys"]["ntp"], 1)
        self.assertEqual(self.client.post_form("/_sim/ntp?synced=2", {})[0], 400)
        self.assertEqual(self.client.post_form("/_sim/ntp", {})[0], 400)
        self.assertEqual(self.client.request("GET", "/_sim/ntp")[0], 404)

        # A reset brings the clock back and zeroes the counter
        self.client.post_form("/_sim/ntp?synced=0", {})
        self.client.post_form("/_sim/reset", {})
        auth = self._service_auth()
        self.assertEqual(self.client.get_json("/api/status", auth)[2]["sys"]["ntp"], 1)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["logins"], 1)

    def test_item02_commit_publishes_nothing_when_an_apply_pass_raises(self) -> None:
        # The section applicators run one after the other; a failure in the middle of the pass must leave the
        # live state exactly as it was. The commit works on copies and publishes them only at the end: without
        # that, "sys" and "alarms" below would already be live when "users" raises.
        auth = self._service_auth()
        cfg_before = copy.deepcopy(self.device._cfg)
        users_before = [u.name if u else None for u in self.device._users]
        crc_before = self.client.get_json("/_sim/state")[2]["cfg"]

        def explode(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("injected failure after sys and alarms were applied")

        payload = {
            "sys": {"name": "MUDOU", "tz": -2},
            "alarms": {"sensors": [{"idx": 0, "temp": [3.0, 7.0], "active": False}]},
            "users": {"actions": [{"type": "add", "name": "fantasma", "perms": 1}]},
        }
        with mock.patch.object(SimutDevice, "_apply_users_section", explode), contextlib.redirect_stderr(io.StringIO()):
            st, _, data = self._commit(payload, auth)
        self.assertEqual((st, data), (500, {"error": "Internal error"}))
        self.assertEqual(self.device._cfg, cfg_before)
        self.assertEqual([u.name if u else None for u in self.device._users], users_before)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["cfg"], crc_before)

        # The lock is free and the same commit goes through once the applicator works again
        st, _, _ = self._commit(payload, auth)
        self.assertEqual(st, 200)
        self.assertEqual(self.device._cfg["name"], "MUDOU")

    def _calib(self, auth: dict[str, str], payload: Any) -> tuple[int, dict[str, str], Any]:
        st, hdrs, raw = self.client.request(
            "POST", "/api/calib", {"Content-Type": "application/json", **auth}, json.dumps(payload).encode("utf-8")
        )
        return st, hdrs, json.loads(raw.decode("utf-8")) if raw else None

    def test_calibration_block_and_default_without_ntp(self) -> None:
        self.assertEqual(self.client.get_json("/api/calib")[0], 403)
        auth = self._service_auth()
        for invalid in ("slot=1&blocked=2", "slot=-1&blocked=1", "slot=15&blocked=1"):
            self.assertEqual(self.client.post_form("/_sim/calib?" + invalid, {})[0], 400)
        self.assertEqual(self.client.post_form("/_sim/calib?slot=1&blocked=1", {})[0], 200)
        self.client.post_form("/_sim/ntp?synced=0", {})
        status = self.client.get_json("/api/status", auth)[2]
        self._validate("StatusResponse", status)
        sensor = status["sensors"][1]
        self.assertEqual((sensor["cb"], sensor["val"]), (1, "--"))
        self.assertNotIn("hum", sensor)
        self.assertNotIn("cb", status["sensors"][0])
        detail = self.client.get_json("/api/status?sensor=1", auth)[2]
        self._validate("SensorDetailResponse", detail)
        self.assertEqual((detail["cb"], detail["err"], detail["buf"]), (1, 0, 0))
        self.assertTrue(all(c["val"] is None and c["raw"] is None for c in detail["ch"]))
        before = self.client.get_json("/api/calib", auth)[2]
        self._validate("CalibResponse", before)
        self.assertTrue(before["sensors"][1]["blocked"])
        self.assertFalse(before["ntp"])
        self.assertIsNone(before["sensors"][1]["humRead"])
        self.assertEqual([c["ch"] for c in before["sensors"][2]["channels"]], [0, 2])
        edit = {"slot": 1, "default": True}
        edits: list[dict[str, Any]] = [{"refs": {"temp": 0}}, {"refHum": 20}, {"cal": {"temp": []}}]
        for extra in edits:
            self.assertEqual(self._calib(auth, {"sensors": [{**edit, **extra}]})[0], 503)
            self.device._rate_limits.clear()
        self.assertEqual(self._calib(auth, {"sensors": [edit, {"slot": 0, "name": "X"}]})[0], 503)
        self.assertEqual(self.client.get_json("/api/calib", auth)[2], before)
        self.device._rate_limits.clear()
        self.assertEqual(self._calib(auth, {"sensors": [{"slot": 0, "hwId": "bad id"}]})[0], 400)
        self.device._rate_limits.clear()
        st, _, data = self._calib(auth, {"sensors": [edit]})
        self.assertEqual((st, data["version"]), (200, before["calibVersion"] + 1))
        self.assertEqual(self._calib(auth, {"sensors": [edit]})[0], 429)
        self.assertEqual(self.client.get_json("/api/status?sensor=1", auth)[2]["cb"], 0)
        self.assertNotIn("cb", self.client.get_json("/api/status", auth)[2]["sensors"][1])
        after = self.client.get_json("/api/calib", auth)[2]
        self.assertFalse(after["sensors"][1]["blocked"])
        self.assertEqual(after["calibVersion"], data["version"])

    def test_calibration_enrollment_follows_provisioning_only_for_changed_slots(self) -> None:
        auth = self._service_auth()
        for slot in (0, 1):
            self.assertEqual(self.client.post_form(f"/_sim/calib?slot={slot}&blocked=1", {})[0], 200)
        st, _, auth = self._commit_and_settle({"slots": {"s": [{"i": 1, "name": "Sala"}]}}, auth)
        self.assertEqual(st, 200)
        sensors = self.client.get_json("/api/calib", auth)[2]["sensors"]
        self.assertEqual([s["blocked"] for s in sensors], [True, False, False])
        self.assertEqual(self.client.post_form("/api/action?op=sensor_accept&slot=0", {}, auth)[0], 200)
        self.assertEqual(self.client.get_json("/api/status?sensor=0", auth)[2]["cb"], 0)

    def test_item03_calib_validates_before_applying_limits_requests_and_sanitizes_names(self) -> None:
        auth = self._service_auth()
        # 403 comes first (even without a session) and does not spend the limiter window
        st, _, data = self._calib({}, {"sensors": []})
        self.assertEqual((st, data), (403, {"error": "Forbidden"}))

        name_before = self.device._cfg["slots"][0]["name"]
        names_before = dict(self.device._calib_names_by_rom)
        # A bad entry after a good one: pass A refuses everything, nothing was renamed (it used to rename slot 0)
        st, _, data = self._calib(auth, {"sensors": [{"slot": 0, "name": "RENOMEADO"}, {"slot": 1, "hwId": "bad id!"}]})
        self.assertEqual((st, data), (400, {"error": "slot 1: invalid hwId"}))
        self.assertEqual(self.device._cfg["slots"][0]["name"], name_before)
        self.assertEqual(self.device._calib_names_by_rom, names_before)

        # The refused request still spent the window: the limiter runs before the validation (Calib.cpp)
        ok = {"sensors": [{"slot": 0, "name": 'A,"B\\C'}, {"slot": 1, "name": "Ambiente 2", "hwId": "STH0002"}]}
        st, hdrs, data = self._calib(auth, ok)
        self.assertEqual((st, hdrs.get("retry-after"), data), (429, "5", {"error": "rate limited"}))
        self.assertEqual(self.device._cfg["slots"][0]["name"], name_before)

        # Five seconds later it applies; the name is sanitized (comma, quote, backslash become spaces), not ignored
        self.device._rate_limits["127.0.0.1"] -= 6.0
        st, _, _ = self._calib(auth, ok)
        self.assertEqual(st, 200)
        self.assertEqual(self.device._cfg["slots"][0]["name"], "A  B C")
        self.assertEqual(self.device._calib_names_by_rom["28FF641E8016034A"], "A  B C")
        slot1 = self.device._cfg["slots"][1]
        self.assertEqual((slot1["name"], slot1["hwId"]), ("Ambiente 2", "STH0002"))

        # Order of the refusals: permission, then the limiter, then the NTP gate
        self.client.post_form("/_sim/ntp?synced=0", {})
        self.assertEqual(self._calib(auth, ok)[0], 429)
        self.device._rate_limits["127.0.0.1"] -= 6.0
        self.assertEqual(self._calib(auth, ok)[0], 503)
        self.assertEqual(self._calib(auth, ok)[0], 429)  # the 503 spent the window as well

    def _post_raw(self, path: str, body: bytes, headers: dict[str, str]) -> tuple[int, Any]:
        """POST through http.client: unlike urllib it adds no Content-Type of its own, so "no header" is testable."""
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5.0)
        try:
            conn.request("POST", path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else None
        finally:
            conn.close()

    def test_item04_only_urlencoded_bodies_become_arguments(self) -> None:
        def login(content_type: str | None, as_json: bool = False) -> tuple[int, Any]:
            _, _, init = self.client.get_json("/api/login_init")
            fields = {"user": "admin", "pass": sha256_latin1("admin1234"), "nonce": init["nonce"]}
            body = json.dumps(fields).encode() if as_json else urllib.parse.urlencode(fields).encode()
            return self._post_raw("/api/login", body, {"Content-Type": content_type} if content_type else {})

        # The value the Java SDK sends, parameters included: the framework only compares the prefix (startsWith)
        st, data = login("application/x-www-form-urlencoded; charset=UTF-8")
        self.assertEqual((st, data["ok"]), (200, True))
        st, data = login("application/x-www-form-urlencoded")
        self.assertEqual((st, data["ok"]), (200, True))
        # Any other body is the single "plain" argument, so the login has no nonce: 401 err 1 (and no penalty).
        # startsWith is case-sensitive, so a differently-cased type is not a form either.
        for content_type, as_json in (
            ("application/json", True),
            ("application/json", False),
            ("text/plain", False),
            (None, False),
            ("Application/X-WWW-Form-Urlencoded", False),
        ):
            self.assertEqual(login(content_type, as_json), (401, {"ok": False, "err": 1}), content_type)

        # commit_all: _payload only exists as a field of a urlencoded body
        auth = self._service_auth()
        payload = json.dumps({"sys": {"tz": -3}})
        st, data = self._post_raw("/api/commit_all", json.dumps({"_payload": payload}).encode(), {**auth, "Content-Type": "application/json"})
        self.assertEqual((st, data), (400, {"error": "Missing _payload"}))
        form = urllib.parse.urlencode({"_payload": payload}).encode()
        st, data = self._post_raw("/api/commit_all", form, {**auth, "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
        self.assertEqual((st, data["status"]), (200, "ok"))

        # /api/calib is the one route that reads "plain": JSON under a form type is no argument at all
        calib = json.dumps({"sensors": []}).encode()
        st, data = self._post_raw("/api/calib", calib, {**auth, "Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual((st, data), (400, {"error": "empty body"}))
        self.device._rate_limits.clear()
        st, data = self._post_raw("/api/calib", calib, {**auth, "Content-Type": "application/json"})
        self.assertEqual(st, 200)

        # The reader itself: query first, "a=1&b&c=%41+b" drops the entry without "=", GET never reads a body
        hdr = {"content-type": "application/x-www-form-urlencoded; charset=UTF-8"}
        self.assertEqual(request_args("POST", "q=1", hdr, b"a=1&b&c=%41+b"), [("q", "1"), ("a", "1"), ("c", "A b")])
        self.assertEqual(request_args("POST", "q=1", {"Content-Type": "application/json"}, b"{}"), [("q", "1"), ("plain", "{}")])
        self.assertEqual(request_args("GET", "q=1", hdr, b"a=1"), [("q", "1")])

    def test_item05_query_arguments_are_merged_with_the_body(self) -> None:
        auth = self._service_auth()
        name_before = self.device._cfg["name"]
        payload = json.dumps({"sys": {"name": "SECO"}})
        # _dry in the query of a POST is a dry run, as on the board: nothing changes, nothing reboots
        st, _, data = self.client.post_form("/api/commit_all?_dry=1", {"_payload": payload}, auth)
        self.assertEqual((st, data["status"], data["reboot"]), (200, "dry", True))
        self.assertEqual(self.device._cfg["name"], name_before)
        self.assertEqual(self.client.get_json("/api/status", auth)[0], 200)  # no reboot window, session kept
        # Duplicates: the query is listed first and arg() returns the first one, so it wins over the body
        st, _, data = self.client.post_form("/api/commit_all?_dry=1", {"_payload": payload, "_dry": "0"}, auth)
        self.assertEqual((st, data["status"]), (200, "dry"))
        self.assertEqual(self.device._cfg["name"], name_before)
        # The operation can travel in the urlencoded body too
        st, _, data = self.client.post_form("/api/action", {"op": "sensor_scan"}, auth)
        self.assertEqual((st, data), (202, {"started": True}))

    def test_item06_malformed_targets_surrogates_and_internal_errors_always_get_an_answer(self) -> None:
        # The framework compares the path verbatim, so these all match no route and get the 404 handler
        for target in (
            "http://[/api/status",
            "http://127.0.0.1/api/status",
            "/api/status/",
            "//api/status",
            "/API/status",
            "/api/%73tatus",
            "",
        ):
            resp = self.device.handle_request("GET", target, {}, b"")
            self.assertEqual((resp.status, resp.body), (404, b"404: Not Found"), target)
        self.assertEqual(self._raw_request(b"GET http://[/api/status HTTP/1.1\r\nHost: x\r\n\r\n"), 404)

        # A lone surrogate ("\ud800" in JSON) is an invalid name wherever a name is read, not an exception
        self.assertFalse(is_valid_name("\ud800"))
        auth = self._service_auth()
        st, _, data = self.client.post_form("/api/commit_all", {"_payload": '{"sys":{"name":"\\ud800"}}'}, auth)
        self.assertEqual((st, data["rejected"]), (200, ["name"]))
        st, _, data = self.client.post_form("/api/commit_all", {"_payload": '{"slots":{"s":[{"i":0,"name":"\\ud800"}]}}'}, auth)
        self.assertEqual((st, data), (400, {"error": "slot 0: invalid name"}))
        st, _, data = self.client.post_form(
            "/api/commit_all", {"_payload": '{"users":{"actions":[{"type":"add","name":"\\ud800","perms":1}]}}'}, auth
        )
        self.assertEqual((st, data["rejected"]), (200, ["users.name"]))
        # A surrogate where a boolean is read is unreadable, so it is ignored and nothing changes (no restart either:
        # the board classifies by comparing the stored bytes). It used to be stored, and sounds were a restart class.
        st, _, data = self.client.post_form("/api/commit_all", {"_payload": '{"alarms":{"sounds":{"touch":"\\ud800"}}}'}, auth)
        self.assertEqual((st, data["reboot"]), (200, False))
        self.assertIs(self.device._cfg["sounds"]["touch"], True)
        # Nothing can store a surrogate any more, but a response must still be buildable if one ever got into the state
        with self.device._lock:
            self.device._cfg["sounds"]["touch"] = "\ud800"
        self.assertEqual(self.client.get_json("/api/alarms", auth)[0], 200)

        # Whatever else goes wrong inside a handler is a 500 JSON, and the lock is free for the next request
        with mock.patch.object(SimutDevice, "_handle_perms", side_effect=RuntimeError("boom")), contextlib.redirect_stderr(io.StringIO()):
            st, _, data = self.client.get_json("/api/perms", auth)
        self.assertEqual((st, data), (500, {"error": "Internal error"}))
        self.assertEqual(self.client.get_json("/api/perms", auth)[0], 200)

    def test_item07_nosave_changes_do_not_survive_a_reboot(self) -> None:
        auth = self._service_auth()
        st, _, data = self._commit({"alarms": {"sensors": [{"idx": 0, "temp": [1.0, 9.0]}]}}, auth, {"_nosave": "1"})
        self.assertEqual((st, data["saved"], data["applied"]), (200, False, ["alarms"]))
        self.assertEqual(self.device._cfg["slots"][0]["lim"]["temp"], [1.0, 9.0])  # live in RAM
        self.assertEqual(self.client.post_form("/api/action?op=reboot", {}, auth)[0], 200)
        time.sleep(0.25)
        auth = self._service_auth()
        self.assertEqual(self.client.get_json("/api/alarms", auth)[2]["sensors"][0]["lim"]["temp"], [2.0, 8.0])

        # What was saved survives the reboot: a normal commit, and an edit made at the panel
        self.assertEqual(self._commit({"alarms": {"sensors": [{"idx": 0, "temp": [3.0, 7.0]}]}}, auth)[0], 200)
        panel = json.dumps({"slot": 1, "temp": [10.0, 30.0]}).encode("utf-8")
        self.assertEqual(self.client.request("POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, panel)[0], 200)
        self.assertEqual(self.client.post_form("/api/action?op=reboot", {}, auth)[0], 200)
        time.sleep(0.25)
        auth = self._service_auth()
        sensors = self.client.get_json("/api/alarms", auth)[2]["sensors"]
        self.assertEqual((sensors[0]["lim"]["temp"], sensors[1]["lim"]["temp"]), ([3.0, 7.0], [10.0, 30.0]))

    def test_item08_http_mode_password_digest_is_checked_by_length_only(self) -> None:
        auth_srv = self._service_auth()
        _, _, res = self._commit({"users": {"actions": [{"type": "add", "name": "novo", "perms": 265}]}}, auth_srv)
        _, _, _, tok = self.client.login("novo", res["creds"][0]["p"])
        auth = {"Authorization": f"Bearer {tok}"}

        def change(p1: str, p2: str) -> tuple[int, Any]:
            st, _, data = self.client.post_form("/api/force_chpass", {"p1": p1, "p2": p2}, auth)
            return st, data

        # force_chpass only compares length() == 64 and p1 == p2 (Auth.cpp): 64 hex digits and a newline
        # are 65 bytes and refused; 64 characters that are not hex used to be refused by a regex and are accepted
        self.assertEqual(change("a" * 64 + "\n", "a" * 64 + "\n"), (400, {"error": "Invalid payload"}))
        self.assertEqual(change("a" * 63, "a" * 63)[0], 400)
        self.assertEqual(change("a" * 64, "b" * 64)[0], 400)
        self.assertEqual(change("z" * 64, "z" * 64), (200, {"status": "ok"}))
        _, _, init = self.client.get_json("/api/login_init")
        st, _, body = self.client.post_form("/api/login", {"user": "novo", "pass": "z" * 64, "nonce": init["nonce"]})
        self.assertEqual((st, body["ok"]), (200, True))

        # login_chpass has the same two length checks (Auth.cpp); a refusal is a penalty, so it comes last
        _, _, init = self.client.get_json("/api/login_init")
        fields = {"user": "novo", "oldpass": "z" * 64, "newpass": "y" * 64 + "\n", "nonce": init["nonce"]}
        st, _, body = self.client.post_form("/api/login_chpass", fields)
        self.assertEqual((st, body), (401, {"ok": False, "err": 1}))

    def test_item09_slot_text_fields_are_strings_and_hw_id_is_fully_matched(self) -> None:
        auth = self._service_auth()
        self.device._cfg["slots"][5].update(name="Antigo", hwId="H5")  # inactive slot holding stale text
        st, _, data = self._commit({"slots": {"s": [{"i": 5, "name": 123, "hwId": 456}]}}, auth)
        self.assertEqual((st, data["reboot_for"]), (200, ["slots"]))
        slot5 = self.device._cfg["slots"][5]
        self.assertEqual((slot5["name"], slot5["hwId"]), ("", ""))  # empty strings, not the integers 123 and 456
        time.sleep(0.25)
        auth = self._service_auth()
        # On an active slot a number reads as an empty hwId, which is refused (Commit.cpp)
        st, _, data = self._commit({"slots": {"s": [{"i": 0, "hwId": 456}]}}, auth)
        self.assertEqual((st, data), (400, {"error": "slot 0: hardware ID cannot be empty on an active slot"}))
        # isValidHwId() is a full match: the old "$" let a trailing newline through
        for bad in ("ABC\n", "A B", "x" * 16, "\u00c1B"):
            st, _, data = self._commit({"slots": {"s": [{"i": 5, "hwId": bad}]}}, auth)
            self.assertEqual((st, data), (400, {"error": "slot 5: invalid hwId"}), repr(bad))
        self.assertEqual(self.device._cfg["slots"][5]["hwId"], "")

    def test_item10_active_slot_needs_every_pin_of_its_type(self) -> None:
        auth = self._service_auth()
        st, _, data = self._commit({"slots": {"s": [{"i": 3, "a": True, "t": 1, "hwId": "X1"}]}}, auth)
        self.assertEqual((st, data), (400, {"error": "slot 3: pin 0 (1-Wire) not assigned"}))
        bme = {"i": 3, "a": True, "t": 3, "hwId": "X1", "p": [6, 255, 255, 255]}
        st, _, data = self._commit({"slots": {"s": [bme]}}, auth)
        self.assertEqual((st, data), (400, {"error": "slot 3: pin 1 (SCL) not assigned"}))
        self.assertFalse(self.device._cfg["slots"][3]["a"])  # nothing of the refused commit applied
        # Wired, it goes through; a slot that stays inactive needs no pins at all
        bme["p"] = [6, 7, 255, 255]
        st, _, data = self._commit({"slots": {"s": [bme, {"i": 4, "t": 1, "a": False}]}}, auth)
        self.assertEqual((st, data["reboot_for"]), (200, ["slots"]))
        self.assertTrue(self.device._cfg["slots"][3]["a"])

    def test_item11_fail_counter_saturates_at_the_firmware_cap(self) -> None:
        auth = self._service_auth()
        with self.device._lock:
            state = self.device._get_or_alloc_ip_state("10.0.0.9")
            assert state is not None
            for _ in range(15):
                self.device._apply_penalty(state)
        rows = [r for r in self.client.get_json("/api/sec_status", auth)[2]["slots"] if r["ip"] == "10.0.0.9"]
        self.assertEqual(rows[0]["fails"], 12)  # AUTH_FAIL_CAP, not 15
        self.assertLessEqual(rows[0]["lockSec"], 300)

    def test_item11_panel_edit_cfg_crc_is_computed_under_the_lock(self) -> None:
        held: list[bool] = []
        real_crc = SimutDevice._cfg_crc

        def spy(device: SimutDevice) -> str:
            held.append(device._lock.locked())
            return real_crc(device)

        panel = json.dumps({"slot": 0, "temp": [3.0, 7.0]}).encode("utf-8")
        with mock.patch.object(SimutDevice, "_cfg_crc", spy):
            st, _, raw = self.client.request("POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, panel)
        self.assertEqual(st, 200)
        self.assertTrue(held)
        self.assertTrue(all(held), held)  # every CRC read happened while the lock was held
        self.assertEqual(json.loads(raw.decode("utf-8"))["cfg"], self.client.get_json("/_sim/state")[2]["cfg"])

    def test_item11_stalled_body_times_out_instead_of_blocking_the_handler(self) -> None:
        srv = SimutServer("127.0.0.1", 0, self.device, verbose=False, request_timeout=0.3)
        srv.start_background()
        try:
            port = srv.server_address[1]
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                # Content-Length promises 100 bytes, 6 arrive: the handler must give up and close, answering nothing
                sock.sendall(b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\nuser=a")
                started = time.monotonic()
                self.assertEqual(sock.recv(4096), b"")
                self.assertLess(time.monotonic() - started, 3.0)
            self.assertEqual(HttpHelper(f"http://127.0.0.1:{port}").get_json("/_sim/state")[0], 200)
        finally:
            srv.stop()

    def test_idle_keepalive_dropped_like_the_firmware_but_body_keeps_its_budget(self) -> None:
        self.assertEqual(simut_sim.IDLE_KEEPALIVE_SEC, 5.0)  # HTTP_MAX_DATA_WAIT of the device
        srv = SimutServer("127.0.0.1", 0, self.device, verbose=False, request_timeout=2.0, idle_timeout=0.3)
        srv.start_background()
        try:
            port = srv.server_address[1]
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                reader = sock.makefile("rb")
                sock.sendall(b"GET /api/login_init HTTP/1.1\r\nHost: x\r\n\r\n")
                status, head, _ = self._read_http_response(reader)
                self.assertEqual(status, 200)
                self.assertIn("connection: keep-alive", head)
                # Kept alive: a second request on the same connection is answered (HTTP/1.0 closed it here)
                sock.sendall(b"GET /api/login_init HTTP/1.1\r\nHost: x\r\n\r\n")
                self.assertEqual(self._read_http_response(reader)[0], 200)
                # Idle on a kept-alive connection: dropped after idle_timeout, not request_timeout
                started = time.monotonic()
                self.assertEqual(reader.read(), b"")
                self.assertLess(time.monotonic() - started, 1.5)
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                # A body that arrives later than idle_timeout but inside request_timeout is still read and answered
                sock.sendall(b"POST /_sim/touch?sec=0 HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n")
                time.sleep(0.6)
                sock.sendall(b"{}")
                self.assertEqual(self._read_http_response(sock.makefile("rb"))[0], 200)
        finally:
            srv.stop()

    # ── Second review (clean context, 2026-12-09): each name carries the item number of that review ──

    @staticmethod
    def _no_json_constant(token: str) -> Any:
        raise ValueError(f"not JSON: {token}")

    def test_rev2_item1_sounds_are_read_by_type_like_the_board(self) -> None:
        auth = self._service_auth()
        sounds_before = copy.deepcopy(self.device._cfg["sounds"])

        # The poison of the review: a list 700 levels deep fits the 6144 B cap. It used to be stored as the value of a
        # boolean; the flash copy of the commit then raised RecursionError, the answer was a 500 with the configuration
        # already live, and every GET /api/alarms and every later commit failed until /_sim/reset.
        deep = "[" * 700 + "]" * 700
        st, _, data = self.client.post_form("/api/commit_all", {"_payload": '{"alarms":{"sounds":{"touch":' + deep + "}}}"}, auth)
        self.assertEqual(st, 200, data)
        self.assertFalse(data["reboot"])  # unreadable: the stored boolean stays, and nothing changed to restart for
        self.assertEqual(self.device._cfg["sounds"], sounds_before)
        self.assertEqual(self.client.get_json("/api/alarms", auth)[0], 200)
        self.assertEqual(self._commit({"sys": {"tz": -3}}, auth)[0], 200)

        # NaN and Infinity used to be stored and GET /api/alarms printed the token NaN, which is not JSON. A volume
        # that is not a whole number from 0 to 100 keeps the stored one AND is named in "rejected", as on the board.
        raw = '{"alarms":{"sounds":{"volume":NaN,"alarmVolume":Infinity}}}'
        st, _, data = self.client.post_form("/api/commit_all", {"_payload": raw}, auth)
        self.assertEqual((st, data["rejected"], data["reboot"]), (200, ["volume", "alarmVolume"], False))
        st, _, raw_alarms = self.client.request("GET", "/api/alarms", auth)
        sounds = json.loads(raw_alarms, parse_constant=self._no_json_constant)["sounds"]  # strict: a NaN token raises
        self.assertEqual((sounds["volume"], sounds["alarmVolume"]), (70, 100))

        # The readers, value by value. A boolean is true/false/1/0 (any case, bare or quoted); a volume goes through
        # parseIntStrict() on the raw token ("55" counts, 70.0 and true do not); a melody is atol() on the raw text.
        flag, uint, mel = simut_sim._json_flag, simut_sim._json_uint, simut_sim._melody_index
        flag_cases: list[tuple[Any, bool | None]] = [
            (True, True), (False, False), (1, True), (0, False), ("true", True), ("TRUE", True), ("False", False),
            ("1", True), ("0", False), (2, None), (-1, None), (1.0, None), ("yes", None), ("", None), (" true", None),
            (None, None), ([True], None), ({"a": 1}, None), ("tru\u0435", None),  # U+0435: a Cyrillic e inside "true"
        ]
        for flag_value, flag_want in flag_cases:
            self.assertIs(flag(flag_value), flag_want, repr(flag_value))
        uint_cases: list[tuple[Any, int | None]] = [
            (70, 70), (0, 0), (100, 100), ("55", 55), ("+7", 7), ("007", 7), (101, None), (-1, None), (70.0, None),
            (True, None), (None, None), ("abc", None), ("", None), (" 5", None), ("\u0663", None), ([5], None), (2**40, None),
        ]
        for uint_value, uint_want in uint_cases:
            self.assertEqual(uint(uint_value, 100), uint_want, repr(uint_value))
        melody_cases: list[tuple[Any, int]] = [
            (0, 0), (3, 3), (5, 5), (9, 5), (-2, 0), (2.9, 2), (-0.5, 0), ("3", 0), (None, 0), (True, 0), ([3], 0),
            (float("nan"), 0), (float("inf"), 0),
        ]
        for melody_value, melody_want in melody_cases:
            self.assertEqual(mel(melody_value), melody_want, repr(melody_value))

        # End to end, and last because it restarts the device: the readable keys apply, the unreadable ones do not
        st, _, data = self._commit(
            {"alarms": {"sounds": {"volume": "40", "alarmVolume": "abc", "melTouch": 9, "touch": "maybe"}}}, auth
        )
        self.assertEqual((st, data["reboot"], data["reboot_for"], data["rejected"]), (200, True, ["web"], ["alarmVolume"]))
        time.sleep(0.25)
        sounds = self.client.get_json("/api/alarms", self._service_auth())[2]["sounds"]
        self.assertEqual((sounds["volume"], sounds["alarmVolume"], sounds["melTouch"], sounds["touch"]), (40, 100, 5, True))

    def test_rev2_item1_a_failing_flash_copy_publishes_nothing(self) -> None:
        # Whatever can still raise runs BEFORE the first assignment of the commit: the copy that becomes the flash image
        # used to be made after the working configuration was already live, so its failure left a 500 over a published
        # commit.
        auth = self._service_auth()
        cfg_before = copy.deepcopy(self.device._cfg)
        persisted_before = copy.deepcopy(self.device._cfg_persisted)
        users_before = [u.name if u else None for u in self.device._users]
        crc_before = self.client.get_json("/_sim/state")[2]["cfg"]
        payload = {"sys": {"name": "PUBLICADO"}, "users": {"actions": [{"type": "add", "name": "fantasma", "perms": 1}]}}
        with mock.patch.object(SimutDevice, "_flash_copy", side_effect=RuntimeError("injected")), contextlib.redirect_stderr(io.StringIO()):
            st, _, data = self._commit(payload, auth)
        self.assertEqual((st, data), (500, {"error": "Internal error"}))
        self.assertEqual(self.device._cfg, cfg_before)
        self.assertEqual(self.device._cfg_persisted, persisted_before)
        self.assertEqual([u.name if u else None for u in self.device._users], users_before)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["cfg"], crc_before)
        # Nothing is stuck: the same commit goes through once the copy works again
        st, _, _ = self._commit(payload, auth)
        self.assertEqual((st, self.device._cfg["name"]), (200, "PUBLICADO"))

    @staticmethod
    def _drip(sock: socket.socket, chunk: bytes, gap: float, limit: float) -> float | None:
        """Send `chunk` every `gap` seconds for up to `limit` seconds. Seconds until the server closed the connection,
        or None when it never did (each send is far under any per-read timeout, which is the point)."""
        started = time.monotonic()
        while time.monotonic() - started < limit:
            time.sleep(gap)
            try:
                sock.sendall(chunk)
            except OSError:
                return time.monotonic() - started
            readable, _, _ = select.select([sock], [], [], 0)
            if readable:
                try:
                    data = sock.recv(4096)
                except OSError:
                    return time.monotonic() - started
                if data == b"":
                    return time.monotonic() - started
        return None

    def test_rev2_item2_the_body_has_one_wall_clock_budget_not_one_per_read(self) -> None:
        srv = SimutServer("127.0.0.1", 0, self.device, verbose=False, request_timeout=0.6)
        srv.start_background()
        try:
            port = srv.server_address[1]
            # One byte every 0.15 s is far inside a 0.6 s timeout per read, and the whole body would take a minute:
            # the board counts from the end of the headers (SIMUT_BODY_BUDGET_MS) and drops the client at the deadline.
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                sock.sendall(b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: 400\r\n\r\n")
                closed_after = self._drip(sock, b"a", gap=0.15, limit=3.0)
            self.assertIsNotNone(closed_after, "a byte every 0.15 s kept the connection past the 0.6 s body budget")
            assert closed_after is not None
            self.assertGreaterEqual(closed_after, 0.4)  # not before the budget
            self.assertLess(closed_after, 2.0)
            # A body that is slow but finishes inside the budget is read and answered
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                sock.sendall(b"POST /_sim/touch?sec=0 HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\n")
                for byte in (b"0", b"0", b"0", b"0"):
                    time.sleep(0.1)
                    sock.sendall(byte)
                self.assertEqual(self._read_http_response(sock.makefile("rb"))[0], 200)
        finally:
            srv.stop()

    def test_rev2_item2_the_request_line_and_headers_share_one_wall_clock_budget(self) -> None:
        srv = SimutServer("127.0.0.1", 0, self.device, verbose=False, parse_timeout=0.6)
        srv.start_background()
        try:
            port = srv.server_address[1]
            # SIMUT_PARSE_BUDGET_MS: 3 s on the board for the request line and every header together, here 0.6 s
            for first, chunk in ((b"GET /api/login_init HTTP/1.1\r\nHost: x\r\n", b"X-A: b\r\n"), (b"G", b"E")):
                with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                    sock.sendall(first)
                    closed_after = self._drip(sock, chunk, gap=0.15, limit=3.0)
                self.assertIsNotNone(closed_after, f"dribbling {chunk!r} kept the connection past the parse budget")
                assert closed_after is not None
                self.assertGreaterEqual(closed_after, 0.4)
                self.assertLess(closed_after, 2.0)
            # In pieces but inside the budget it is answered, and each request of a kept-alive connection gets a fresh
            # budget: the second one starts 0.75 s after the first one's first byte, past the old deadline
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                reader = sock.makefile("rb")
                for _ in range(2):
                    sock.sendall(b"GET /api/login_init HTTP/1.1\r\n")
                    time.sleep(0.25)
                    sock.sendall(b"Host: x\r\n\r\n")
                    self.assertEqual(self._read_http_response(reader)[0], 200)
                    time.sleep(0.5)
        finally:
            srv.stop()

    def test_rev2_item3_touch_refuses_reboot_and_force_chpass_with_503(self) -> None:
        auth = self._service_auth()
        _, _, res = self._commit({"users": {"actions": [{"type": "add", "name": "novo", "perms": 265}]}}, auth)
        _, _, _, tok_novo = self.client.login("novo", res["creds"][0]["p"])
        auth_novo = {"Authorization": f"Bearer {tok_novo}"}
        novo = next(u for u in self.device._users if u and u.name == "novo")
        busy = {"error": "Display in use. Retry shortly."}
        new_hash = sha256_latin1("novasenha1")

        self.assertEqual(self.client.post_form("/_sim/touch?sec=30", {})[0], 200)
        # reboot: refused, and nothing restarts (the session lives, the device is not in its reboot window)
        st, hdrs, data = self.client.post_form("/api/action?op=reboot", {}, auth)
        self.assertEqual((st, hdrs.get("retry-after"), data), (503, "5", busy))
        self.assertEqual(self.client.get_json("/api/perms", auth)[0], 200)
        self.assertFalse(self.client.get_json("/_sim/state")[2]["rebooting"])
        # force_chpass: refused, and the temporary password stays in force
        st, hdrs, data = self.client.post_form("/api/force_chpass", {"p1": new_hash, "p2": new_hash}, auth_novo)
        self.assertEqual((st, hdrs.get("retry-after"), data), (503, "5", busy))
        self.assertTrue(novo.must_change_password)

        # Negative control: the same two requests go through once the display is free
        self.assertEqual(self.client.post_form("/_sim/touch?sec=0", {})[0], 200)
        st, _, data = self.client.post_form("/api/force_chpass", {"p1": new_hash, "p2": new_hash}, auth_novo)
        self.assertEqual((st, data), (200, {"status": "ok"}))
        self.assertFalse(novo.must_change_password)
        self.assertEqual(self.client.post_form("/api/action?op=reboot", {}, auth)[2], {"ok": True})

    def test_rev2_item4_the_barrier_compares_uris_by_equality_never_by_prefix(self) -> None:
        # The pure decision: the near misses of the allowlist are blocked. login_chpass is not on
        # it (a prefix of /api/login would let it through), nor are the two routes the firmware's own comment names.
        blocks = simut_sim.forced_change_blocks_api
        for uri in (
            "/api/login_chpass", "/api/force_chpassword_reset", "/api/langar", "/api/perms/", "/api/logout/x",
            "/api/login_init2", "/api/logcodes.json", "/download", "/metrics",
        ):
            self.assertTrue(blocks(uri, True, True), uri)
        for uri in sorted(simut_sim.FORCED_CHANGE_ALLOWED_URIS):
            self.assertFalse(blocks(uri, True, True), uri)
        self.assertFalse(blocks("/api/login_chpass", False, True))  # no session: nothing to force
        self.assertFalse(blocks("/api/login_chpass", True, False))  # flag clear: the account is free
        self.assertFalse(blocks("/login", True, True))  # a page is checkPageAccess()'s business

        # On the wire: a session under a forced change that calls login_chpass gets the barrier's 409, and the password
        # does not change. Under a prefix match the handler ran: 200, and the temporary password was gone.
        auth_srv = self._service_auth()
        _, _, res = self._commit({"users": {"actions": [{"type": "add", "name": "novo", "perms": 265}]}}, auth_srv)
        temp = res["creds"][0]["p"]
        _, _, _, tok = self.client.login("novo", temp)
        auth_novo = {"Authorization": f"Bearer {tok}"}
        novo = next(u for u in self.device._users if u and u.name == "novo")

        def login_chpass(headers: dict[str, str]) -> tuple[int, Any]:
            _, _, init = self.client.get_json("/api/login_init", headers)  # on the allowlist, so reachable under the barrier
            fields = {"user": "novo", "oldpass": sha256_latin1(temp), "newpass": sha256_latin1("novasenha1"), "nonce": init["nonce"]}
            st, _, data = self.client.post_form("/api/login_chpass", fields, headers)
            return st, data

        self.assertEqual(login_chpass(auth_novo), (409, {"error": "Password change required", "next": "/api/force_chpass"}))
        self.assertTrue(novo.must_change_password)
        self.assertEqual(novo.pass_hash, sha256_latin1(temp))
        # Control: the same request without the session is the login page's own flow, and it runs
        self.assertEqual(login_chpass({}), (200, {"ok": True}))
        self.assertFalse(novo.must_change_password)

    def test_rev2_item5_action_slot_is_read_by_parse_int_strict(self) -> None:
        for text, want in (
            ("0", 0), ("15", 15), ("+1", 1), ("-0", 0), ("007", 7), ("2147483647", 2147483647), ("-2147483648", -2147483648),
            ("", None), ("+", None), ("-", None), (" 1", None), ("1 ", None), ("1\n", None), ("1_0", None), ("1.0", None),
            ("0x1", None), ("\u0663", None), ("\uff11", None), ("2147483648", None), ("-2147483649", None), ("9" * 30, None),
        ):
            self.assertEqual(simut_sim.parse_int_strict(text), want, repr(text))

        auth = self._service_auth()
        # int() read "1_0" as 10, " 1" as 1 and the digits of other scripts as numbers: the board answers 400 {"error":"slot"}
        for slot in ("1_0", " 1", "1 ", "\u0663", "\uff11", "1.0", "0x1", "", "16", "-1", "99999999999"):
            for op in ("sensor_wipe", "sensor_accept"):
                st, _, data = self.client.post_form("/api/action", {"op": op, "slot": slot}, auth)
                self.assertEqual((st, data), (400, {"error": "slot"}), (op, slot))
        st, _, data = self.client.post_form("/api/action", {"op": "sensor_wipe"}, auth)  # no slot at all
        self.assertEqual((st, data), (400, {"error": "slot"}))
        self.assertEqual([s["pe"] for s in self.device._cfg["slots"]], [0] * 16)  # nothing was wiped
        # What parseIntStrict() takes is taken, a sign included (urlencode writes "+1" as %2B1)
        st, _, data = self.client.post_form("/api/action", {"op": "sensor_wipe", "slot": "+1"}, auth)
        self.assertEqual((st, data), (200, {"ok": True}))
        self.assertGreater(self.device._cfg["slots"][1]["pe"], 0)
        self.assertEqual(self.client.post_form("/api/action", {"op": "sensor_wipe", "slot": "007"}, auth)[0], 200)
        self.assertGreater(self.device._cfg["slots"][7]["pe"], 0)

    def test_rev2_item6_booleans_are_not_integers_and_flags_are_read_like_the_board(self) -> None:
        auth = self._service_auth()
        sensors_before = self.client.get_json("/api/sensors", auth)[2]
        # `true` is an int to isinstance(): it was stored as the type 1 and as pin 1 and printed as true by /api/sensors,
        # and `"i": true` edited slot 1. The board reads these tokens with parseIntStrict(), which refuses "true".
        refused = (
            ({"i": 3, "t": True, "a": False}, "slot 3: bad type true"),
            ({"i": 3, "a": True, "t": 3, "hwId": "B1", "p": [True, 7, 255, 255]}, "slot 3: invalid pins"),
            ({"i": 3, "p": [255.0, 255, 255, 255]}, "slot 3: invalid pins"),
            ({"i": True, "t": 1}, "slot -1 out of range"),
        )
        for item, message in refused:
            st, _, data = self._commit({"slots": {"s": [item]}}, auth)
            self.assertEqual((st, data), (400, {"error": message}), item)
        self.assertEqual(self.client.get_json("/api/sensors", auth)[2], sensors_before)  # a refusal changes nothing

        # The other readers of an integer: alarms[].idx and sys.pin_* (True passed for pin_kb and pin_alpha)
        lim_before = copy.deepcopy(self.device._cfg["slots"][1]["lim"])
        st, _, data = self._commit({"alarms": {"sensors": [{"idx": True, "tmin": 1.0, "tmax": 9.0}]}}, auth)
        self.assertEqual((st, data["applied"]), (200, []))
        self.assertEqual(self.device._cfg["slots"][1]["lim"], lim_before)
        st, _, data = self._commit({"sys": {"pin_kb": True}}, auth)
        self.assertEqual((st, data["rejected"]), (200, ["pin_min"]))
        self.assertEqual(self.device._cfg["pin_kb"], 3)

        # "a" goes through jsonFlag() and decides the validation too: "false" is inactive, so a slot with no type is
        # fine, while "true" is active and needs one (bool("false") was true and refused the first)
        st, _, data = self._commit({"slots": {"s": [{"i": 4, "t": 0, "a": "false"}]}}, auth)
        self.assertEqual((st, data["reboot"]), (200, False))
        st, _, data = self._commit({"slots": {"s": [{"i": 4, "t": 0, "a": "true"}]}}, auth)
        self.assertEqual((st, data), (400, {"error": "slot 4: set a type before enabling"}))
        # Unreadable keeps the stored flag (bool("maybe") was true and the text itself was stored), "false" is false
        st, _, data = self._commit({"slots": {"s": [{"i": 0, "a": "maybe"}]}}, auth)
        self.assertEqual((st, data["reboot"]), (200, False))
        self.assertIs(self.device._cfg["slots"][0]["a"], True)
        st, _, data = self._commit({"slots": {"s": [{"i": 0, "a": "false"}]}}, auth)
        self.assertEqual((st, data["reboot_for"]), (200, ["slots"]))
        self.assertIs(self.device._cfg["slots"][0]["a"], False)

    def test_rev2_item7_content_length_and_methods_are_read_like_the_board(self) -> None:
        # headerValue.toInt() is atol(): the digits it can use, 0 for the rest
        like_board = simut_sim._content_length_like_the_board
        length_cases: list[tuple[str | None, int]] = [
            ("abc", 0), ("", 0), (None, 0), ("12abc", 12), (" 7", 7), ("+7", 7), ("-5", -5), ("0x10", 0), ("1_0", 1),
            ("\u0663", 0), ("007", 7), ("9" * 30, 2**31 - 1),
        ]
        for header_value, length_want in length_cases:
            self.assertEqual(like_board(header_value), length_want, repr(header_value))
        # On the wire a Content-Length that is no number is a request WITHOUT a body, not a 400: the login below reaches
        # the application (401, no nonce). Before this it answered 400 "Bad Content-Length" and closed.
        head = "POST /api/login HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\nContent-Length: {}\r\n\r\n"
        for value in ("abc", "-5", "0x10", "\u0663"):
            self.assertEqual(self._raw_request(head.format(value).encode("utf-8")), 401, value)

        # PUT, PATCH and DELETE are parsed like a POST by the framework and, with no handler, get the 404 handler
        # (http.server answered 501 with its own HTML page)
        auth = self._service_auth()
        for method in ("PUT", "PATCH", "DELETE"):
            for path in ("/api/status", "/api/commit_all", "/api/nope", "/_sim/state"):
                st, hdrs, raw = self.client.request(method, path, {"Content-Type": "application/json", **auth}, b"{}")
                self.assertEqual((st, raw), (404, b"404: Not Found"), (method, path))
                self.assertEqual(hdrs["content-type"], "text/plain; charset=utf-8")
        self.assertEqual(self.client.get_json("/api/status", auth)[0], 200)  # the connection state is intact afterwards

    # ── Third review (2026-12-09): each name carries the number of the finding it proves ──

    def _wait_reboot_done(self, limit: float = 5.0) -> None:
        """Observe the end of the reboot window, not a fixed sleep: /_sim/state answers during it."""
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            if not self.client.get_json("/_sim/state")[2]["rebooting"]:
                return
            time.sleep(0.02)
        self.fail("the device never left its reboot window")

    def _wrong_login(self, user: str = "admin") -> tuple[int, Any]:
        """login_init + a login with a password that is wrong for sure; the answer of the login."""
        _, _, init = self.client.get_json("/api/login_init")
        fields = {"user": user, "pass": sha256_latin1("errada123"), "nonce": init["nonce"]}
        st, _, body = self.client.post_form("/api/login", fields)
        return st, body

    def test_rev3_item4_a_session_ends_when_its_account_is_reset_or_deleted(self) -> None:
        # The board ends a session whose account is gone or whose password someone else set, the next time the session is
        # used (WebManager_Auth.cpp, sessionStillValid()). Mutant M05 dropped the invalidation after the commit and nothing noticed.
        auth = self._service_auth()
        actions = [{"type": "add", "name": "reset1", "perms": 1}, {"type": "add", "name": "gone1", "perms": 1}]
        st, _, res = self._commit({"users": {"actions": actions}}, auth)
        self.assertEqual(st, 200)
        creds = {c["u"]: c["p"] for c in res["creds"]}
        ids = {u["name"]: u["id"] for u in self.client.get_json("/api/users", auth)[2]}
        tokens: dict[str, str | None] = {}
        for name in ("reset1", "gone1"):
            st, _, _, tokens[name] = self.client.login(name, creds[name])
            self.assertEqual(st, 200)
            # /api/perms is on the forced-change allowlist, so an account still on its temporary password reaches it
            self.assertEqual(self.client.get_json("/api/perms", {"Authorization": f"Bearer {tokens[name]}"})[0], 200)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["sessions"], 3)  # servidor and the two accounts

        # reset: the account stays active, so only the revocation can make its old token fail
        st, _, data = self._commit({"users": {"actions": [{"type": "reset", "id": ids["reset1"]}]}}, auth)
        self.assertEqual((st, len(data["creds"])), (200, 1))
        self.assertEqual(self.client.get_json("/api/perms", {"Authorization": f"Bearer {tokens['reset1']}"})[0], 401)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["sessions"], 2)

        # del: the token cannot work with no account, but the dead session must not go on holding one of the three slots
        st, _, data = self._commit({"users": {"actions": [{"type": "del", "id": ids["gone1"]}]}}, auth)
        self.assertEqual(st, 200)
        self.assertEqual(self.client.get_json("/api/perms", {"Authorization": f"Bearer {tokens['gone1']}"})[0], 401)
        self.assertEqual(self.client.get_json("/_sim/state")[2]["sessions"], 1)
        self.assertEqual(self.client.get_json("/api/perms", auth)[0], 200)  # the caller's own session is untouched

    def test_rev3_item4_the_lockout_doubles_from_2_s_and_stops_at_300_s(self) -> None:
        # authLockoutMs() (SystemDefs_Network.h): 1000 << failCount ms, 300 s at most. Mutant M01 made it a flat 2 s.
        def serve_the_lockout() -> None:
            with self.device._lock:
                for state in self.device._ip_states:
                    state.lockout_until = time.monotonic() - 1.0  # skip the wait instead of sleeping it

        seen = []
        for _ in range(3):
            st, body = self._wrong_login()
            self.assertEqual((st, body["err"]), (401, 2))
            seen.append(body["lockSec"])
            serve_the_lockout()
        self.assertEqual(seen, [2, 4, 8])
        with self.device._lock:
            state = self.device._get_or_alloc_ip_state("10.0.0.7")
            assert state is not None
            ladder = [self.device._apply_penalty(state) for _ in range(14)]
        self.assertEqual(ladder, [2, 4, 8, 16, 32, 64, 128, 256, 300, 300, 300, 300, 300, 300])

    def test_rev3_item4_login_input_the_board_refuses_costs_a_penalty(self) -> None:
        # handleApiLogin() (WebManager_Auth.cpp): an invalid name, or a hash over 128 bytes, is a 401 err 1 WITH
        # applyExponentialPenalty(). Mutant M24 answered the same 401 and charged nothing.
        good = sha256_latin1("admin1234")
        for user, pass_hash in (("ad\x01min", good), ("x" * 32, good), ("admin", "a" * 129)):
            self.client.post_form("/_sim/reset", {})
            _, _, init = self.client.get_json("/api/login_init")
            st, _, body = self.client.post_form("/api/login", {"user": user, "pass": pass_hash, "nonce": init["nonce"]})
            self.assertEqual((st, body), (401, {"ok": False, "err": 1}), user)
            # the penalty is on the books: the right credentials meet the lockout instead of getting in
            _, _, init = self.client.get_json("/api/login_init")
            self.assertTrue(init["locked"], user)
            st, _, body = self.client.post_form("/api/login", {"user": "admin", "pass": good, "nonce": init["nonce"]})
            self.assertEqual((st, body["err"]), (403, 2), user)

    def test_rev3_item4_an_expired_nonce_costs_a_penalty_and_a_plain_wrong_one_does_not(self) -> None:
        # validateNonceAndRespond() (WebManager_Auth.cpp): only an EXPIRED nonce that was otherwise right draws the
        # penalty. Mutant M31 kept the 401 err 2 and its lockSec but never charged the penalty.
        good = sha256_latin1("admin1234")
        # Negative control: a nonce nobody issued is a 401 err 1 that costs nothing
        st, _, body = self.client.post_form("/api/login", {"user": "admin", "pass": good, "nonce": "0" * 32})
        self.assertEqual((st, body), (401, {"ok": False, "err": 1}))
        _, _, init = self.client.get_json("/api/login_init")
        self.assertFalse(init["locked"])
        with self.device._lock:
            for state in self.device._ip_states:
                state.nonce_created_at -= simut_sim.NONCE_TTL_SEC + 1.0  # the nonce just issued is now older than its lifetime
        st, _, body = self.client.post_form("/api/login", {"user": "admin", "pass": good, "nonce": init["nonce"]})
        self.assertEqual((st, body), (401, {"ok": False, "err": 2, "lockSec": 2}))
        # the penalty is real: the right credentials now meet the lockout
        _, _, init = self.client.get_json("/api/login_init")
        self.assertTrue(init["locked"])
        st, _, body = self.client.post_form("/api/login", {"user": "admin", "pass": good, "nonce": init["nonce"]})
        self.assertEqual((st, body["err"]), (403, 2))

    def test_rev3_item4_a_second_sensor_scan_while_one_runs_is_busy(self) -> None:
        # handleApiAction() (WebManager_Calib.cpp): 202 starts a scan, 200 {"busy":true} while it runs. Mutant M29
        # never answered busy.
        auth = self._service_auth()
        st, _, data = self.client.post_form("/api/action?op=sensor_scan", {}, auth)
        self.assertEqual((st, data), (202, {"started": True}))
        with self.device._lock:
            self.device._scan_until = time.monotonic() + 60.0  # hold the scan open: the answer must not depend on the machine's speed
        st, _, data = self.client.post_form("/api/action?op=sensor_scan", {}, auth)
        self.assertEqual((st, data), (200, {"busy": True}))
        self.assertIs(self.client.post_form("/api/action?op=scan_results", {}, auth)[2]["scanning"], True)
        with self.device._lock:
            self.device._scan_until = 0.0  # over: a new scan starts
        st, _, data = self.client.post_form("/api/action?op=sensor_scan", {}, auth)
        self.assertEqual((st, data), (202, {"started": True}))

    def test_rev3_item4_the_telemetry_ops_answer_ok_and_need_the_system_bit(self) -> None:
        # handleApiAction() (WebManager_Calib.cpp): tel_sync and tel_reset are 200 {"ok":true}. Mutant M33 turned both
        # into the 400 of an unknown op, and the only test that named tel_sync ended at the forced-change barrier.
        auth = self._service_auth()
        for op in ("tel_sync", "tel_reset"):
            st, _, data = self.client.post_form(f"/api/action?op={op}", {}, auth)
            self.assertEqual((st, data), (200, {"ok": True}), op)
            self.assertEqual(self.client.post_form(f"/api/action?op={op}", {})[0], 401, op)  # no session
        st, _, data = self.client.post_form("/api/action?op=tel_nope", {}, auth)  # negative control: an unknown op is not ok
        self.assertEqual((st, data), (400, {"error": "op"}))

    def test_rev3_item2_a_reboot_clears_the_login_states_like_the_ram_of_the_board(self) -> None:
        # _loginStates[] is an array of the WebManager object (WebManager.h): RAM, so a restart wipes lockouts and nonces.
        # _trigger_reboot() cleared the sessions and the calib limiter and left the login states alive.
        auth = self._service_auth()
        good = sha256_latin1("admin1234")
        st, body = self._wrong_login()
        self.assertEqual((st, body["err"]), (401, 2))
        with self.device._lock:
            for state in self.device._ip_states:
                state.lockout_until = time.monotonic() + 120.0  # long enough that no slow machine sees it expire first
        _, _, init = self.client.get_json("/api/login_init")
        self.assertTrue(init["locked"])  # before the restart: locked, and holding a nonce
        stale_nonce = init["nonce"]
        self.assertEqual(self.client.post_form("/api/action?op=reboot", {}, auth)[0], 200)
        self._wait_reboot_done()

        _, _, init = self.client.get_json("/api/login_init")
        self.assertEqual((init["locked"], init["lockSec"]), (False, 0))
        # the nonce of the old life is gone with the rest of the RAM (a plain wrong nonce: 401 err 1, no penalty)
        st, _, body = self.client.post_form("/api/login", {"user": "admin", "pass": good, "nonce": stale_nonce})
        self.assertEqual((st, body), (401, {"ok": False, "err": 1}))
        st, _, body, token = self.client.login("admin", "admin1234")
        self.assertEqual((st, body["ok"]), (200, True))
        rows = self.client.get_json("/api/sec_status", {"Authorization": f"Bearer {token}"})[2]["slots"]
        self.assertEqual([(r["ip"], r["fails"], r["lockSec"]) for r in rows], [("127.0.0.1", 0, 0)])

    def test_rev3_item5_the_session_token_is_read_the_way_the_board_reads_it(self) -> None:
        # sessionTokenHeader() and the board's session check (WebManager_Auth.cpp): the Cookie header when it holds
        # anything, else "Bearer " (this case, one space) followed by the token; and the session is the one whose
        # "SIMUTSESS=<token>" is a SUBSTRING of that text. The simulator took "bearer", "BEARER" and two spaces, and refused
        # what comes after the token, which the board does not look at.
        _, _, _, tok = self.client.login("servidor", "servidor1234")
        assert tok is not None

        def perms_status(headers: dict[str, str]) -> int:
            return self.client.get_json("/api/perms", headers)[0]

        refused: list[dict[str, str]] = [
            {"Authorization": f"bearer {tok}"},
            {"Authorization": f"BEARER {tok}"},
            {"Authorization": f"Bearer  {tok}"},  # two spaces: the token would start with a blank
            {"Authorization": f"Bearer\t{tok}"},
            {"Authorization": f"Basic {tok}"},
            {"Authorization": tok},
            {"Authorization": "Bearer"},
            {"Cookie": f'SIMUTSESS="{tok}"'},  # quoted: "SIMUTSESS=" + token is not a substring of it
            {"Cookie": f"SIMUTSESS={tok[:-1]}"},  # a prefix of the token is not the token
            {"Cookie": "OTHER=1", "Authorization": f"Bearer {tok}"},  # a Cookie header with content wins, and has no session
        ]
        for headers in refused:
            self.assertEqual(perms_status(headers), 401, headers)
        accepted: list[dict[str, str]] = [
            {"Authorization": f"Bearer {tok}"},
            {"Authorization": f"Bearer {tok}junk"},  # substring: whatever follows the token is not looked at
            {"Cookie": f"SIMUTSESS={tok}"},
            {"Cookie": f"a=b; SIMUTSESS={tok}; c=d"},
            {"Cookie": f"XSIMUTSESS={tok}"},  # ...nor whatever comes before the name of the cookie
            {"Cookie": "", "Authorization": f"Bearer {tok}"},  # hasHeader() is false for an empty Cookie: the Bearer is read
        ]
        for headers in accepted:
            self.assertEqual(perms_status(headers), 200, headers)

        # logout reads the credentials with the same function, and answers 204 for any Authorization header with no Cookie
        st, _, raw = self.client.request("GET", "/logout", {"Authorization": f"bearer {tok}"})
        self.assertEqual((st, raw), (204, b""))
        self.assertEqual(perms_status({"Authorization": f"Bearer {tok}"}), 200)  # a scheme the board does not read ended nothing
        self.assertEqual(self.client.request("GET", "/logout", {"Authorization": f"Bearer {tok}junk"})[0], 204)
        self.assertEqual(perms_status({"Authorization": f"Bearer {tok}"}), 401)  # the substring match ended the session

    def test_rev3_item6_login_chpass_with_a_present_but_empty_field_is_a_401_with_a_penalty(self) -> None:
        # handleApiLoginChpass() tests hasArg() (WebManager_Auth.cpp): "user=" is present, so it goes on to the validation
        # that refuses it with err 1 and applyExponentialPenalty(). Only an ABSENT field is the plain 400.
        for https in (False, True):
            for empty in ("user", "oldpass", "newpass"):
                self.client.post_form("/_sim/reset", {})
                self.device.https_mode = https
                _, _, init = self.client.get_json("/api/login_init")
                fields = {"user": "admin", "oldpass": "admin1234", "newpass": "NovaSenha99", "nonce": init["nonce"]}
                if not https:  # over HTTP the client sends the digests
                    fields["oldpass"], fields["newpass"] = sha256_latin1("admin1234"), sha256_latin1("NovaSenha99")
                fields[empty] = ""
                st, _, body = self.client.post_form("/api/login_chpass", fields)
                self.assertEqual((st, body), (401, {"ok": False, "err": 1}), (https, empty))
                _, _, init = self.client.get_json("/api/login_init")
                self.assertTrue(init["locked"], (https, empty))  # the penalty was charged

        # Negative control: an absent field is a 400 and costs nothing
        self.client.post_form("/_sim/reset", {})
        self.device.https_mode = False
        _, _, init = self.client.get_json("/api/login_init")
        fields = {"user": "admin", "oldpass": sha256_latin1("admin1234"), "nonce": init["nonce"]}  # no newpass
        st, _, body = self.client.post_form("/api/login_chpass", fields)
        self.assertEqual((st, body), (400, {"ok": False, "err": 1}))
        self.assertFalse(self.client.get_json("/api/login_init")[2]["locked"])

    def test_rev3_item8_a_full_table_gives_its_slot_to_the_oldest_activity_that_is_not_locked(self) -> None:
        # ensureLoginStateSlot() (WebManager_Auth.cpp): with the eight slots taken, the new address gets the
        # evictable one (no lockout, or one already served) whose lastActivity is the OLDEST, not the first one in the table.
        def login_init(ip: str) -> int:
            return self.device.handle_request("GET", "/api/login_init", {}, b"", client_ip=ip).status

        def table() -> list[str]:
            return [state.ip for state in self.device._ip_states]

        first_eight = [f"10.0.0.{n}" for n in range(1, 9)]
        for ip in first_eight:
            self.assertEqual(login_init(ip), 200)
            time.sleep(0.003)  # distinct activity stamps, whatever the resolution of the clock
        self.assertEqual(login_init(first_eight[0]), 200)  # the first address is the busiest one now
        time.sleep(0.003)

        self.assertEqual(login_init("10.0.1.1"), 200)
        self.assertEqual(table()[0], "10.0.0.1")  # kept: not the oldest
        self.assertNotIn("10.0.0.2", table())  # the oldest was evicted
        self.assertEqual(len(table()), 8)

        # A slot under lockout cannot be evicted, even when it is the oldest: the next oldest goes
        with self.device._lock:
            by_age = sorted(self.device._ip_states, key=lambda state: state.last_activity)
            self.assertEqual(by_age[0].ip, "10.0.0.3")
            by_age[0].lockout_until = time.monotonic() + 120.0
        self.assertEqual(login_init("10.0.1.2"), 200)
        self.assertIn("10.0.0.3", table())
        self.assertNotIn("10.0.0.4", table())

        # Every slot locked: nothing to evict, the 429 of the board
        with self.device._lock:
            for state in self.device._ip_states:
                state.lockout_until = time.monotonic() + 120.0
        resp = self.device.handle_request("GET", "/api/login_init", {}, b"", client_ip="10.0.1.3")
        self.assertEqual(resp.status, 429)
        self.assertNotIn("10.0.1.3", table())

    def test_rev3_item1_a_name_that_is_not_a_string_reads_as_empty_and_the_trim_is_ascii_only(self) -> None:
        # jsonExtractStringValue() (WebManager_Commit.cpp) answers "" for anything but a JSON string, and an empty name is
        # refused: "users.name" for an account, "name" for sys. The simulator read str(value): null
        # made the account "None" (with a temporary password), true "True", 123 "123". String::trim() of ArduinoCore-API
        # strips isspace() and nothing else; str.strip() also strips U+00A0, U+0085, U+3000 and the control bytes 0x1C-0x1F.
        auth = self._service_auth()

        def names() -> set[str]:
            return {u["name"] for u in self.client.get_json("/api/users", auth)[2]}

        before = names()
        for bad in (None, True, 123, 1.5):
            st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": bad, "perms": 1}]}}, auth)
            self.assertEqual((st, data.get("rejected"), data.get("creds")), (200, ["users.name"], None), repr(bad))
        self.assertEqual(names(), before)  # no account (and no temporary password) came out of any of them
        # A list is no text either; the board's flat parser would cut the array at its "]", so this one is only about the reader
        self.assertEqual(simut_sim._json_string(["x"]), "")
        self.assertEqual(simut_sim._json_string({"a": 1}), "")
        self.assertEqual(simut_sim._json_string("ok"), "ok")

        # ASCII blanks are trimmed, as before (negative control); the others are part of the name, and a control byte is refused
        actions = [{"type": "add", "name": name, "perms": 1} for name in (" \t pad \r\n", " nbsp", "　wide", "a\u0085")]
        st, _, data = self._commit({"users": {"actions": actions}}, auth)
        self.assertEqual((st, data.get("rejected")), (200, None))
        self.assertEqual(names() - before, {"pad", " nbsp", "　wide", "a\u0085"})
        for bad_name in ("ctl\x1c", "\x1fx", "x\x1e"):
            st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": bad_name, "perms": 1}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, ["users.name"]), repr(bad_name))
        self.assertEqual(names() - before, {"pad", " nbsp", "　wide", "a\u0085"})  # "ctl" and "x" were not created

        # sys.name: the same reader and the same trim, shown by dry runs so that nothing restarts
        for bad_sys_name in (None, True, 123, 1.5, ["x"]):
            st, _, data = self._commit({"sys": {"name": bad_sys_name}}, auth, {"_dry": "1"})
            self.assertEqual((st, data.get("rejected"), data.get("reboot_for")), (200, ["name"], None), repr(bad_sys_name))
        for bad_name in ("dev\x1c", "\x1fdev", ""):
            st, _, data = self._commit({"sys": {"name": bad_name}}, auth, {"_dry": "1"})
            self.assertEqual((st, data.get("rejected")), (200, ["name"]), repr(bad_name))
        st, _, data = self._commit({"sys": {"name": " \tdev\n"}}, auth, {"_dry": "1"})
        self.assertEqual((st, data.get("rejected"), data.get("reboot_for")), (200, None, ["identity"]))
        # live, the no-break space stays in the name (it is 2 bytes of 31), and the device restarts for the new identity
        st, _, data = self._commit({"sys": {"name": " sim "}}, auth)
        self.assertEqual((st, data["reboot_for"]), (200, ["identity"]))
        self._wait_reboot_done()
        self.assertEqual(self.client.get_json("/api/config", self._service_auth())[2]["name"], " sim ")

    def test_rev3_item1_a_pin_that_is_not_a_string_reads_as_empty(self) -> None:
        # The same reader gives the PIN (WebManager_Commit.cpp): a number or null is "", which adds an
        # account with no PIN and no complaint, and CLEARS the PIN on a "pin" action. The simulator read str(value):
        # 482913 was a valid PIN, null became the invalid "None".
        auth = self._service_auth()

        def pin_of(name: str) -> bool:
            return next(u["pin"] for u in self.client.get_json("/api/users", auth)[2] if u["name"] == name)

        st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": "pinnum", "perms": 6144, "pin": 482913}]}}, auth)
        self.assertEqual((st, data.get("rejected")), (200, None))
        self.assertFalse(pin_of("pinnum"))
        uid = next(u["id"] for u in self.client.get_json("/api/users", auth)[2] if u["name"] == "pinnum")

        for junk in (123456, None, True, 1.5):
            st, _, data = self._commit({"users": {"actions": [{"type": "pin", "id": uid, "pin": "482913"}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, None))
            self.assertTrue(pin_of("pinnum"))  # a real PIN, so the clearing below is something that happened
            st, _, data = self._commit({"users": {"actions": [{"type": "pin", "id": uid, "pin": junk}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, None), repr(junk))
            self.assertFalse(pin_of("pinnum"), repr(junk))
        # A text that is not a valid PIN is still refused (negative control: only the type changed the answer)
        st, _, data = self._commit({"users": {"actions": [{"type": "pin", "id": uid, "pin": "12"}]}}, auth)
        self.assertEqual((st, data.get("rejected")), (200, ["users.pin"]))

    def test_rev3_item10_perms_and_id_are_raw_tokens_so_a_quoted_number_counts(self) -> None:
        # parseIntStrict(jsonRawToken(obj, "perms" | "id")) (WebManager_Commit.cpp): jsonRawToken() drops the
        # quotes of a quoted value (WebJsonSlice.h), so "perms":"265" and "id":"7" read as the numbers 265 and 7. What
        # parseIntStrict() refuses is refused with or without quotes. The simulator took JSON integers only.
        auth = self._service_auth()

        def users() -> dict[str, Any]:
            return {u["name"]: u for u in self.client.get_json("/api/users", auth)[2]}

        st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": "quoted", "perms": "265"}]}}, auth)
        self.assertEqual((st, data.get("rejected"), len(data["creds"])), (200, None, 1))
        self.assertEqual(users()["quoted"]["perms"], 265)
        uid = users()["quoted"]["id"]
        for action in (
            {"type": "pin", "id": str(uid), "pin": "482913"},
            {"type": "reset", "id": f"+{uid}"},  # parseIntStrict() takes a sign, and zeros ahead of the digits
            {"type": "del", "id": f"{uid:03d}"},
        ):
            st, _, data = self._commit({"users": {"actions": [action]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, None), action)
        self.assertNotIn("quoted", users())  # the quoted "del" really deleted it

        # Not numbers for parseIntStrict(): refused as perms / id, quoted or not
        for bad in (True, 265.0, None, "", "0x109", " 265", "265 ", "2_65", "٣", "99999999999", 9999, -1):
            st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": "bad", "perms": bad}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, ["users.perms"]), repr(bad))
        st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": "sem", "perms": 1}]}}, auth)
        victim = users()["sem"]["id"]
        for bad in (True, float(victim), None, "", "x", " 1", "-1", "99", 99):
            for kind in ("pin", "reset", "del"):
                st, _, data = self._commit({"users": {"actions": [{"type": kind, "id": bad, "pin": "482913"}]}}, auth)
                self.assertEqual((st, data.get("rejected")), (200, ["users.id"]), (kind, bad))
        self.assertIn("sem", users())  # nothing of the above touched it

    def test_rev3_item3_a_burst_of_new_connections_is_not_dropped_by_a_small_listen_backlog(self) -> None:
        # SimutServer inherited request_queue_size = 5 from socketserver: from the 7th connection that arrives before accept()
        # runs, the kernel drops the SYN and the client resends it a second later, so a burst of seven took 1 to 3 s with
        # nothing wrong in the simulator. serve_forever() is NOT running here, so every connection waits in the kernel's queue:
        # that is the burst. A dropped SYN shows as a connect that times out at 0.4 s, long before its retransmission.
        srv = SimutServer("127.0.0.1", 0, self.device, verbose=False)
        socks: list[socket.socket] = []
        try:
            port = srv.server_address[1]
            for number in range(1, 41):
                try:
                    socks.append(socket.create_connection(("127.0.0.1", port), timeout=0.4))
                except OSError as exc:
                    self.fail(f"connection {number} of 40 was not taken by the kernel within 0.4 s: {exc!r}")
        finally:
            for sock in socks:
                sock.close()
            srv.server_close()  # not stop(): shutdown() would wait for a serve_forever() that never ran

    def test_rev3_item7_panel_edit_wants_a_json_integer_slot_and_a_json_boolean_active(self) -> None:
        # bool is a subclass of int in Python: {"slot": true} edited slot 1, and bool("false") was True, bool(0) was False.
        def panel(payload: dict[str, Any]) -> tuple[int, Any]:
            body = json.dumps(payload).encode("utf-8")
            st, _, raw = self.client.request("POST", "/_sim/panel_edit", {"Content-Type": "application/json"}, body)
            return st, json.loads(raw.decode("utf-8"))

        slot1_before = copy.deepcopy(self.device._cfg["slots"][1])
        refused: list[dict[str, Any]] = [
            {"slot": True},
            {"slot": True, "temp": [1.0, 9.0]},
            {"slot": 1.0},
            {"slot": "1"},
            {"slot": 1, "active": "false"},
            {"slot": 1, "active": "true"},
            {"slot": 1, "active": 0},
            {"slot": 1, "active": 1},
            {"slot": 1, "active": None},
            {"slot": 1, "temp": [1.0, 9.0], "maint": 600, "active": "no"},  # one bad field: none of the others is applied
        ]
        for payload in refused:
            self.assertEqual(panel(payload), (400, {"error": "Invalid slot"}), payload)
            self.assertEqual(self.device._cfg["slots"][1], slot1_before, payload)  # a refusal edits nothing

        # Negative control: the same fields as proper JSON types are applied, and say so
        st, data = panel({"slot": 1, "active": False})
        self.assertEqual((st, [e["alarm"] for e in data["events"]]), (200, ["alarm_off"]))
        self.assertIs(self.device._cfg["slots"][1]["al"], False)
        st, data = panel({"slot": 1, "active": True})
        self.assertEqual((st, [e["alarm"] for e in data["events"]]), (200, ["alarm_on"]))
        self.assertIs(self.device._cfg["slots"][1]["al"], True)

    def test_rev3_item11_lang_answers_without_a_session_and_stays_open_under_a_forced_password_change(self) -> None:
        # handleApiLang() (WebManager_Api.cpp) asks for no permission, and /api/lang is on the forced-change allowlist.
        # The simulator has no language pack, so it gives what the board gives with no dictionary to
        # read: {} that no cache keeps. It was a 404, which also hid the allowlist entry: nothing could reach the route.
        st, hdrs, raw = self.client.request("GET", "/api/lang")
        self.assertEqual((st, raw, hdrs.get("cache-control")), (200, b"{}", "no-store"))
        self.assertEqual(hdrs["content-type"], "application/json; charset=utf-8")
        self.assertEqual(self.client.post_form("/api/lang", {})[0], 404)  # GET only, like the registration (WebManager_Core.cpp)

        auth = self._service_auth()
        _, _, res = self._commit({"users": {"actions": [{"type": "add", "name": "novo", "perms": 265}]}}, auth)
        _, _, _, tok = self.client.login("novo", res["creds"][0]["p"])
        auth_novo = {"Authorization": f"Bearer {tok}"}
        self.assertEqual(self.client.get_json("/api/status", auth_novo)[0], 409)  # the barrier is up for this session...
        st, _, raw = self.client.request("GET", "/api/lang", auth_novo)
        self.assertEqual((st, raw), (200, b"{}"))  # ...and /api/lang is not behind it

    def test_rev3_followup1_login_with_a_present_but_empty_field_is_refused_with_a_penalty(self) -> None:
        # handleApiLogin() tests hasArg() (WebManager_Auth.cpp): "user=" is PRESENT, fails isValidName() and is a 401 err 1
        # with the penalty; "pass=" is present too, goes on to the password check, and a wrong password is a 401
        # err 2 with the penalty and its lockSec. Only an ABSENT field is the plain 400. The simulator answered
        # 400 for both and charged nothing.
        good = sha256_latin1("admin1234")
        refused: list[tuple[dict[str, str], dict[str, Any]]] = [
            ({"user": "", "pass": good}, {"ok": False, "err": 1}),
            ({"user": "", "pass": ""}, {"ok": False, "err": 1}),
            ({"user": "admin", "pass": ""}, {"ok": False, "err": 2, "lockSec": 2}),
            ({"user": "nobody", "pass": ""}, {"ok": False, "err": 2, "lockSec": 2}),
        ]
        for fields, expected in refused:
            self.client.post_form("/_sim/reset", {})
            _, _, init = self.client.get_json("/api/login_init")
            st, _, body = self.client.post_form("/api/login", {**fields, "nonce": init["nonce"]})
            self.assertEqual((st, body), (401, expected), fields)
            _, _, init = self.client.get_json("/api/login_init")
            self.assertTrue(init["locked"], fields)  # the penalty was charged

        # Negative control: an ABSENT field is the plain 400 and costs nothing
        for fields in ({"user": "admin"}, {"pass": good}):
            self.client.post_form("/_sim/reset", {})
            _, _, init = self.client.get_json("/api/login_init")
            st, _, body = self.client.post_form("/api/login", {**fields, "nonce": init["nonce"]})
            self.assertEqual((st, body), (400, {"ok": False, "err": 1}), fields)
            self.assertFalse(self.client.get_json("/api/login_init")[2]["locked"], fields)

    def test_rev3_followup2_names_fold_only_ascii_case_and_the_login_matches_the_name_exactly(self) -> None:
        # "admin" and the duplicate check use equalsIgnoreCase() (WebManager_Commit.cpp), which lowers each BYTE
        # with tolower() in the C locale (ArduinoCore-API String.cpp:472-483): only A-Z fold. str.lower() folds every script,
        # so "Élan" and "élan" were one name here and are two accounts there. The login does not fold at all: passwordCheck()
        # compares the name with String::operator!= (PasswordCheck.h) and derives the hash from the name as typed, so
        # "ADMIN" is no account. The simulator ignored the case, in Unicode, in both places.
        auth = self._service_auth()
        names_before = {u["name"] for u in self.client.get_json("/api/users", auth)[2]}

        # ASCII still folds (negative control)
        st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": "Pedro", "perms": 1}]}}, auth)
        self.assertEqual((st, data.get("rejected")), (200, None))
        for same in ("pedro", "PEDRO", "pEdRo"):
            st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": same, "perms": 1}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, ["users.dup"]), same)
        for admin in ("Admin", "ADMIN", "aDmIn"):
            st, _, data = self._commit({"users": {"actions": [{"type": "add", "name": admin, "perms": 1}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, ["users.name"]), admin)

        # É and é are two accounts with a temporary password each, and each one logs in as itself
        actions = [{"type": "add", "name": "Élan", "perms": 1}, {"type": "add", "name": "élan", "perms": 1}]
        st, _, data = self._commit({"users": {"actions": actions}}, auth)
        self.assertEqual((st, data.get("rejected")), (200, None))
        creds = {c["u"]: c["p"] for c in data["creds"]}
        self.assertEqual(set(creds), {"Élan", "élan"})
        for name, temp in creds.items():
            st, _, _, tok = self.client.login(name, temp)
            self.assertEqual(st, 200, name)
            perms = self.client.get_json("/api/perms", {"Authorization": f"Bearer {tok}"})[2]
            self.assertEqual(perms["user"], name)
        now_there = {u["name"] for u in self.client.get_json("/api/users", auth)[2]}
        self.assertEqual(now_there - names_before, {"Pedro", "Élan", "élan"})

        # The login compares exactly: "ADMIN" is not "admin", and the answer is the wrong-password one, with its penalty
        st, _, body, _ = self.client.login("ADMIN", "admin1234")
        self.assertEqual((st, body["err"]), (401, 2))
        with self.device._lock:
            for state in self.device._ip_states:
                state.lockout_until = 0.0  # skip the 2 s of that penalty to try the other route
        _, _, init = self.client.get_json("/api/login_init")
        fields = {
            "user": "ADMIN",
            "oldpass": sha256_latin1("admin1234"),
            "newpass": sha256_latin1("NovaSenha99"),
            "nonce": init["nonce"],
        }
        st, _, body = self.client.post_form("/api/login_chpass", fields)
        self.assertEqual((st, body["err"]), (401, 2))
        admin_account = self.device._users[0]
        assert admin_account is not None
        self.assertEqual(admin_account.pass_hash, sha256_latin1("admin1234"))  # nothing changed

    def test_rev3_followup3_a_reused_slot_keeps_the_nonce_of_its_previous_owner_as_prev_nonce(self) -> None:
        # ensureLoginStateSlot() (WebManager_Auth.cpp) resets the ip, the failure count and the lockout of the slot it
        # reuses, and nothing else; handleApiLoginInit() then moves the nonce that was there into prevNonce. So the
        # new address holds the previous owner's nonce as its previous one, good until 60 s after it was issued. The simulator
        # handed the new address a clean slot.
        def init(ip: str) -> str:
            resp = self.device.handle_request("GET", "/api/login_init", {}, b"", client_ip=ip)
            self.assertEqual(resp.status, 200, ip)
            return str(json.loads(resp.body)["nonce"])

        def login(ip: str, nonce: str) -> tuple[int, Any]:
            fields = {"user": "admin", "pass": sha256_latin1("admin1234"), "nonce": nonce}
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            resp = self.device.handle_request("POST", "/api/login", headers, urllib.parse.urlencode(fields).encode(), client_ip=ip)
            return resp.status, json.loads(resp.body)

        # Negative control: a slot that was FREE has no previous owner, so another address's nonce means nothing to it
        nonce_a = init("10.9.0.1")
        init("10.9.0.2")
        self.assertEqual(login("10.9.0.2", nonce_a), (401, {"ok": False, "err": 1}))
        self.client.post_form("/_sim/reset", {})

        issued: dict[str, str] = {}
        for number in range(1, 9):
            issued[f"10.0.0.{number}"] = init(f"10.0.0.{number}")
            time.sleep(0.003)  # distinct activity stamps, whatever the resolution of the clock
        # The table is full: 10.0.1.1 takes the slot of the oldest one, 10.0.0.1, and its pending nonce comes with it
        init("10.0.1.1")
        self.assertNotIn("10.0.0.1", [state.ip for state in self.device._ip_states])
        # ...while the nonce of a slot that is still somebody else's opens nothing for the newcomer
        self.assertEqual(login("10.0.1.1", issued["10.0.0.5"]), (401, {"ok": False, "err": 1}))
        # (that refusal cleared both nonces of the newcomer, as any refusal does, so the inherited one needs a new newcomer)
        time.sleep(0.003)
        init("10.0.1.2")  # evicts 10.0.0.2, the oldest one left
        self.assertNotIn("10.0.0.2", [state.ip for state in self.device._ip_states])
        st, body = login("10.0.1.2", issued["10.0.0.2"])
        self.assertEqual((st, body["ok"]), (200, True))

    # ── Fourth review (clean context, 2026-12-09): each name carries the number of the finding it proves ──

    def _from(self, ip: str, method: str, path: str, fields: dict[str, str] | None = None) -> tuple[int, Any]:
        """One request as the address `ip`, straight into the device: the HTTP client is always 127.0.0.1."""
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if fields is not None else {}
        body = urllib.parse.urlencode(fields).encode() if fields is not None else b""
        resp = self.device.handle_request(method, path, headers, body, client_ip=ip)
        return resp.status, json.loads(resp.body) if resp.body else None

    def _init_from(self, ip: str) -> str:
        status, body = self._from(ip, "GET", "/api/login_init")
        self.assertEqual(status, 200, ip)
        return str(body["nonce"])

    def _login_from(self, ip: str, nonce: str | None) -> tuple[int, Any]:
        """POST /api/login as `ip`. A nonce of None leaves the field out of the form; "" sends it present and empty."""
        fields = {"user": "admin", "pass": sha256_latin1("admin1234")}
        if nonce is not None:
            fields["nonce"] = nonce
        return self._from(ip, "POST", "/api/login", fields)

    def _chpass_from(self, ip: str, nonce: str | None) -> tuple[int, Any]:
        """POST /api/login_chpass as `ip`, with the same rule for the nonce."""
        fields = {"user": "admin", "oldpass": sha256_latin1("admin1234"), "newpass": sha256_latin1("NovaSenha99")}
        if nonce is not None:
            fields["nonce"] = nonce
        return self._from(ip, "POST", "/api/login_chpass", fields)

    def _admin_hash(self) -> str:
        admin = self.device._users[0]
        assert admin is not None
        return admin.pass_hash

    def _full_table(self) -> dict[str, str]:
        """A clean device whose eight IP slots are taken, each address by its own login_init: 10.0.0.1 is the oldest
        one. Answers the nonce every address holds."""
        self.client.post_form("/_sim/reset", {})
        issued: dict[str, str] = {}
        for number in range(1, 9):
            issued[f"10.0.0.{number}"] = self._init_from(f"10.0.0.{number}")
            time.sleep(0.003)  # distinct activity stamps, whatever the resolution of the clock
        return issued

    def test_rev4_item1_login_and_login_chpass_only_look_for_the_slot_of_the_address(self) -> None:
        # handleApiLogin() and handleApiLoginChpass() call findLoginStateForIp() (WebManager_Auth.cpp), which looks and
        # never allocates. An address with no slot reaches validateNonceAndRespond(-1): no nonce can match, and the
        # answer is the plain 401 err 1. Only login_init allocates (ensureLoginStateSlot()), and only there
        # does a newcomer inherit the nonces of the slot it takes. The simulator allocated, and inherited,
        # in all three routes: a ninth address that never called login_init got in with the nonce the oldest slot still held.
        oldest = "10.0.0.1"
        for name, post in (("login", self._login_from), ("login_chpass", self._chpass_from)):
            with self.subTest(route=name):
                issued = self._full_table()
                table = [state.ip for state in self.device._ip_states]
                self.assertEqual(len(table), 8)
                # No login_init: no slot, and the nonce that is pending in the oldest slot opens nothing
                self.assertEqual(post("10.0.1.1", issued[oldest]), (401, {"ok": False, "err": 1}))
                self.assertEqual([state.ip for state in self.device._ip_states], table)  # it took no slot, evicted nobody
                self.assertEqual(self._admin_hash(), sha256_latin1("admin1234"))  # login_chpass changed no password
                # The refusal touched nothing of the oldest slot: its own address still uses its own nonce
                self.assertEqual(post(oldest, issued[oldest])[0], 200)

            # Control: the same ninth address, but through login_init, takes the slot of the oldest one and holds the nonce
            # it had as its previous one: the same request now gets in
            with self.subTest(route=name, control="through login_init"):
                issued = self._full_table()
                self._init_from("10.0.1.1")
                self.assertNotIn(oldest, [state.ip for state in self.device._ip_states])
                self.assertEqual(post("10.0.1.1", issued[oldest])[0], 200)

    def test_rev4_item1_with_every_slot_locked_login_answers_401_and_only_login_init_answers_429(self) -> None:
        # The 429 err 3 belongs to login_init (handleApiLoginInit()) and to the Basic auth of /metrics
        # (WebManager_Metrics.cpp). Neither login nor login_chpass calls
        # it: an address with no slot gets the 401 err 1 above even when the other eight are all locked out. The simulator
        # answered them 429 as well, and OpenAPI lists no 429 for either route.
        issued = self._full_table()
        with self.device._lock:
            for state in self.device._ip_states:
                state.lockout_until = time.monotonic() + 120.0  # long enough that no slow machine sees it expire first
        for name, post in (("login", self._login_from), ("login_chpass", self._chpass_from)):
            with self.subTest(route=name):
                self.assertEqual(post("10.0.1.1", issued["10.0.0.1"]), (401, {"ok": False, "err": 1}))
                # Negative control: the 401 is not a blanket answer, a slot that is locked says so
                status, body = post("10.0.0.3", issued["10.0.0.3"])
                self.assertEqual((status, body["err"]), (403, 2))
        status, body = self._from("10.0.1.1", "GET", "/api/login_init")
        self.assertEqual((status, body["err"]), (429, 3))  # login_init is the route that says it
        self.assertNotIn("10.0.1.1", [state.ip for state in self.device._ip_states])

    def test_rev4_item1_only_login_init_renews_the_activity_stamp_of_a_slot(self) -> None:
        # lastActivity of a login slot is written in one place, handleApiLoginInit(), and findLoginStateForIp() stamps
        # nothing. The simulator renewed it on every use, so an address that had just posted to login or login_chpass was no
        # longer the oldest when the table filled up, and another slot went in its place.
        oldest = "10.0.0.1"
        for name, post in (("login", self._login_from), ("login_chpass", self._chpass_from)):
            with self.subTest(route=name):
                self._full_table()
                self.assertEqual(post(oldest, "0" * 32), (401, {"ok": False, "err": 1}))  # a refused attempt of the oldest
                time.sleep(0.003)
                self._init_from("10.0.1.1")  # the table is full: somebody gives up the slot
                table = [state.ip for state in self.device._ip_states]
                self.assertNotIn(oldest, table)  # still the oldest, so it is the one that went
                self.assertIn("10.0.0.2", table)

        # Control: login_init is what renews the stamp, so after one the first address is the busiest and the second one goes
        self._full_table()
        self._init_from(oldest)
        time.sleep(0.003)
        self._init_from("10.0.1.1")
        table = [state.ip for state in self.device._ip_states]
        self.assertIn(oldest, table)
        self.assertNotIn("10.0.0.2", table)

    def test_rev4_item1_an_address_that_never_called_login_init_has_no_row_in_sec_status(self) -> None:
        # Nothing allocates a slot for it, so /api/sec_status has no row for it and no penalty can land on it.
        for name, post in (("login", self._login_from), ("login_chpass", self._chpass_from)):
            with self.subTest(route=name):
                self.assertEqual(post("10.0.2.2", "0" * 32), (401, {"ok": False, "err": 1}))
        _, _, _, token = self.client.login("admin", "admin1234")
        rows = self.client.get_json("/api/sec_status", {"Authorization": f"Bearer {token}"})[2]["slots"]
        self.assertEqual([(row["ip"], row["fails"], row["lockSec"]) for row in rows], [("127.0.0.1", 0, 0)])

    def test_rev4_item2_an_empty_authorization_header_is_no_header_for_logout(self) -> None:
        # hasHeader() is true only for a header whose value is not empty (HTTPServer.cpp), and handleLogout() decides
        # byBearer with it: `!hasHeader("Cookie") && hasHeader("Authorization")` (WebManager_Auth.cpp). An Authorization
        # header with no value and no Cookie is therefore no header at all, and the logout is the 302 to /login that expires
        # the cookie, not the 204 of a Bearer client. Checked on the wire: what counts is the value that reaches the handler
        # once the HTTP layer has parsed the line. The simulator already read it so; this test keeps it that way.
        _, _, _, tok = self.client.login("servidor", "servidor1234")
        port = self.server.server_address[1]

        def logout(*header_lines: str) -> tuple[int, str]:
            request = "GET /logout HTTP/1.1\r\nHost: x\r\nConnection: close\r\n" + "".join(f"{line}\r\n" for line in header_lines) + "\r\n"
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                sock.sendall(request.encode("latin-1"))
                status, head, _ = self._read_http_response(sock.makefile("rb"))
            return status, head

        for lines in ((), ("Authorization:",), ("Authorization: ",), ("Cookie:", "Authorization:"), ("Cookie: ", "Authorization: ")):
            status, head = logout(*lines)
            self.assertEqual(status, 302, lines)
            self.assertIn("location: /login", head, lines)
            self.assertIn("set-cookie: simutsess=0;", head, lines)
        # Nothing was read from an empty header, so the live session is still there
        self.assertEqual(self.client.get_json("/api/perms", {"Authorization": f"Bearer {tok}"})[0], 200)

        # Controls: a header WITH content is byBearer, whatever its scheme (an empty Cookie does not hide it)...
        for lines in (("Authorization: Basic x",), ("Authorization: x",), ("Cookie:", "Authorization: Basic x")):
            status, head = logout(*lines)
            self.assertEqual(status, 204, lines)
            self.assertNotIn("set-cookie", head, lines)
        # ...and a Cookie with content wins over it, so that one is the 302 again
        self.assertEqual(logout("Cookie: a=b", "Authorization: Basic x")[0], 302)

    def test_rev4_item3_a_cookie_with_two_live_tokens_is_read_in_slot_order(self) -> None:
        # The board's session check and handleLogout() scan the three slots of _activeSessions in order and take the first whose
        # "SIMUTSESS=<token>" is in the text (WebManager_Auth.cpp), whatever the order of the tokens inside
        # the text. allocSessionSlot() gives a new login the FIRST EMPTY slot, so once a session has ended the order
        # of the slots is no longer the order of the logins. The simulator scanned its sessions in the order they were created.
        _, _, _, tok_first = self.client.login("servidor", "servidor1234")  # slot 0
        _, _, _, tok_admin = self.client.login("admin", "admin1234")  # slot 1

        def who(cookie: str) -> tuple[int, Any]:
            status, _, body = self.client.get_json("/api/perms", {"Cookie": cookie})
            return status, body["user"] if status == 200 else None

        # Without churn the slots are in login order: the first login wins whatever the text says (negative control)
        self.assertEqual(who(f"SIMUTSESS={tok_admin}; SIMUTSESS={tok_first}"), (200, "servidor"))
        self.assertEqual(self.client.request("GET", "/logout", {"Authorization": f"Bearer {tok_first}"})[0], 204)  # slot 0 is free
        _, _, _, tok_again = self.client.login("servidor", "servidor1234")  # the first empty slot, 0: the youngest session

        # Each token alone is its own account: both sessions are live
        self.assertEqual(who(f"SIMUTSESS={tok_admin}"), (200, "admin"))
        self.assertEqual(who(f"SIMUTSESS={tok_again}"), (200, "servidor"))
        # Both in one Cookie: slot 0 wins, in either order of the text
        self.assertEqual(who(f"SIMUTSESS={tok_admin}; SIMUTSESS={tok_again}"), (200, "servidor"))
        self.assertEqual(who(f"SIMUTSESS={tok_again}; SIMUTSESS={tok_admin}"), (200, "servidor"))
        # The logout reads the text the same way and ends only the first session it finds
        resp = self.device.handle_request("GET", "/logout", {"Cookie": f"SIMUTSESS={tok_admin}; SIMUTSESS={tok_again}"}, b"")
        self.assertEqual(resp.status, 302)
        self.assertEqual(who(f"SIMUTSESS={tok_again}")[0], 401)  # slot 0 is gone
        self.assertEqual(who(f"SIMUTSESS={tok_admin}"), (200, "admin"))  # slot 1 was not touched

    def test_rev4_followup1_an_empty_nonce_field_is_an_expired_nonce_when_the_slot_stamp_is_old(self) -> None:
        # validateNonceAndRespond() (WebManager_Auth.cpp) judges "expired" by the STAMPS of the slot, and every refusal
        # empties the two nonce buffers and leaves the stamps. A field that is present and empty ("nonce=": hasArg()
        # is true, and _parseArguments keeps a key with no value, Parsing.cpp) is then EQUAL to the emptied buffer,
        # since String::equals("") is true for an empty String (ArduinoCore-API String.cpp:465-467), and with a stamp 60 s old
        # or more it is "an expired nonce that was otherwise right": the penalty and the 401 err 2.
        # The simulator asked `got and ...`, so an empty field never was one: 401 err 1, nothing charged.
        ip = "10.0.3.1"
        plain = (401, {"ok": False, "err": 1})
        expired = (401, {"ok": False, "err": 2, "lockSec": 2})
        routes = (("login", self._login_from), ("login_chpass", self._chpass_from))

        def emptied_slot(post: Any, twice: bool = False) -> None:
            """A clean device and a slot of `ip` whose buffers a refusal has emptied. The stamps stay; after two login_init
            the first nonce, still good, has moved to prevNonce with its own stamp."""
            self.client.post_form("/_sim/reset", {})
            self._init_from(ip)
            if twice:
                self._init_from(ip)
            self.assertEqual(post(ip, "0" * 32), plain)  # a plain wrong nonce costs nothing

        def age(*, current: bool = False, previous: bool = False) -> None:
            with self.device._lock:
                slot = next(state for state in self.device._ip_states if state.ip == ip)
                if current:
                    slot.nonce_created_at -= simut_sim.NONCE_TTL_SEC + 1.0  # older than the 60 s a nonce lives
                if previous:
                    slot.prev_nonce_created_at -= simut_sim.NONCE_TTL_SEC + 1.0

        def locked() -> bool:
            return bool(self._from(ip, "GET", "/api/login_init")[1]["locked"])

        for name, post in routes:
            with self.subTest(route=name, case="the stamp of the nonce is old"):
                emptied_slot(post)
                age(current=True)
                self.assertEqual(post(ip, ""), expired)
                self.assertTrue(locked())  # the penalty is on the books, not only in the answer
            with self.subTest(route=name, case="only the stamp of the previous nonce is old"):
                emptied_slot(post, twice=True)
                age(previous=True)
                self.assertEqual(post(ip, ""), expired)
                self.assertTrue(locked())

            # Controls: each of these is the plain 401 err 1 and costs nothing
            with self.subTest(route=name, control="no nonce field at all"):
                emptied_slot(post)
                age(current=True)
                self.assertEqual(post(ip, None), plain)
                self.assertFalse(locked())
            with self.subTest(route=name, control="a stamp that is recent"):
                emptied_slot(post)
                self.assertEqual(post(ip, ""), plain)
                self.assertFalse(locked())
            with self.subTest(route=name, control="a wrong value that is not empty"):
                emptied_slot(post)
                age(current=True)
                self.assertEqual(post(ip, "0" * 32), plain)
                self.assertFalse(locked())
            with self.subTest(route=name, control="a slot that never issued a nonce"):
                # What the Basic auth of /metrics leaves on the board: ensureLoginStateSlot() with no login_init, stamps at 0,
                # and `nonceCreatedAt > 0` keeps zero from counting as old
                self.client.post_form("/_sim/reset", {})
                with self.device._lock:
                    self.device._get_or_alloc_ip_state(ip)
                self.assertEqual(post(ip, ""), plain)
                self.assertFalse(locked())

    def test_rev4_followup2_an_unquoted_alarm_limit_is_read_by_its_token_as_a_quoted_one_is(self) -> None:
        # jsonLimitValue() (WebJsonSlice.h) takes the raw token between the brackets, drops the quotes when it has
        # them and hands the rest to parseFloatStrict() (SystemDefs_Validate.h): [+-]digits[.digits], at most 15 digits
        # (PARSE_FLOAT_EXACT_DIGITS, ParseFloat.h). An exponent, or a 16th digit, is "Alarm limit is not a number"
        # (WebManager_Commit.cpp), quoted or not. The simulator held only a quoted token to that rule: json.loads had
        # already made 0.0005 of 5.0E-4, and Double.toString in the SDK writes both forms (0.1 + 0.2 is 0.30000000000000004).
        auth = self._service_auth()
        refused = (400, {"error": "Alarm limit is not a number"})
        before = copy.deepcopy(self.device._cfg["slots"][0]["lim"])
        for token in ("21.11111111111111", "0.30000000000000004", "5.0E-4", "5e-4", "-1.5E1", "1234567890123456"):
            for label, entry in (("pair", '"temp":[' + token + ",30.0]"), ("legacy key", '"tmin":' + token)):
                with self.subTest(token=token, form=label):
                    raw = '{"alarms":{"sensors":[{"idx":0,' + entry + "}]}}"
                    st, _, body = self.client.post_form("/api/commit_all", {"_payload": raw}, auth)
                    self.assertEqual((st, body), refused)
        with self.subTest(check="no refused limit changed slot 0"):
            self.assertEqual(self.device._cfg["slots"][0]["lim"], before)

        # Each block below is a subTest of its own, so that each one fails on its own on the old simulator.
        with self.subTest(form="slots[].lim"):
            # The same reader; there a bad channel is named in "rejected" and left alone (Commit.cpp)
            slot1_temp = list(self.device._cfg["slots"][1]["lim"]["temp"])
            raw = '{"slots":{"s":[{"i":1,"lim":{"temp":[5.0E-4,30.0]}}]}}'
            st, _, body = self.client.post_form("/api/commit_all", {"_payload": raw}, auth)
            self.assertEqual((st, body.get("rejected")), (200, ["slots.lim"]))
            self.assertEqual(self.device._cfg["slots"][1]["lim"]["temp"], slot1_temp)

        with self.subTest(form="maint"):
            # The same reader, and its verdict is discarded (Commit.cpp): 6.0E1 is no number, a 200, no window
            self.client.post_form("/_sim/reset", {})
            auth = self._service_auth()
            self.assertEqual(self.device._cfg["slots"][0]["maint_until"], 0)
            raw = '{"alarms":{"sensors":[{"idx":0,"maint":6.0E1}]}}'
            st, _, body = self.client.post_form("/api/commit_all", {"_payload": raw}, auth)
            self.assertEqual(st, 200)
            self.assertNotIn("maint", body.get("applied", []))
            self.assertEqual(self.device._cfg["slots"][0]["maint_until"], 0)

        # Controls: fifteen digits, a plain decimal and an integer are numbers, unquoted as quoted
        self.client.post_form("/_sim/reset", {})
        auth = self._service_auth()
        for token, value in (("21.1111111111111", 21.1111111111111), ('"21.1111111111111"', 21.1111111111111),
                             ("0.0005", 0.0005), ("-15", -15.0)):  # fmt: skip
            with self.subTest(control=token):
                raw = '{"alarms":{"sensors":[{"idx":0,"temp":[' + token + ",30.0]}]}}"
                st, _, body = self.client.post_form("/api/commit_all", {"_payload": raw}, auth)
                self.assertEqual(st, 200, body)
                self.assertEqual(self.device._cfg["slots"][0]["lim"]["temp"], [value, 30.0])

    # ── Round 5 (S1 to S5): integers and switches read from a raw token, short pin lists, a fractional maint, the top of a range ──

    def _commit_and_settle(self, payload: Any, auth: dict[str, str]) -> tuple[int, Any, dict[str, str]]:
        """One commit. A change in `slots` restarts the simulator and ends every session: when it asks for a restart, wait for the
        end of the reboot window (observed, not slept) and log in again, and give back the auth the caller goes on with."""
        st, _, data = self._commit(payload, auth)
        if st == 200 and data.get("reboot"):
            self._wait_reboot_done()
            auth = self._service_auth()
        return st, data, auth

    def test_rev5_s1_sys_tz_and_the_pin_policy_read_a_quoted_integer(self) -> None:
        # tz is read through parseIntStrict() on the raw token as well (WebManager_Commit.cpp; WebJsonSlice.h), and
        # pin_min, pin_kb and pin_alpha through parseIntStrict(jsonRawToken()). jsonRawToken() hands over a quoted value and
        # a bare one as the same characters ("the CLI-shaped payloads send "tz":"-3"", WebJsonSlice.h) and parseIntStrict()
        # decides. The simulator took a JSON integer only: {"sys":{"tz":"-5"}} went to `rejected`, and the board takes it.
        auth = self._service_auth()
        self.assertEqual((self.device._cfg["tz"], self.device._cfg["pin_min"]), (-3, 4))  # what the cases below start from

        def dry(fields: dict[str, Any]) -> dict[str, Any]:
            # tz is a restart class: a dry run names it without restarting the simulator
            st, _, data = self._commit({"sys": fields}, auth, {"_dry": "1"})
            self.assertEqual((st, data["status"]), (200, "dry"), fields)
            return data  # type: ignore[no-any-return]

        with self.subTest(field="tz"):
            for tz in ("-5", "+5", "007", "-0", "14", "-12", 5):  # the bare 5 is the control that always worked
                data = dry({"tz": tz})
                self.assertEqual((data.get("rejected"), data.get("reboot_for")), (None, ["time"]), repr(tz))
            # What parseIntStrict() or the range refuses is `rejected`, quoted or not
            for bad_tz in ("15", "-13", "-5.0", " -5", "-5 ", "0x5", "\u0663", "", "abc", 5.0, True, None):
                data = dry({"tz": bad_tz})
                self.assertEqual((data.get("rejected"), data.get("reboot_for")), (["tz"], None), repr(bad_tz))

        with self.subTest(field="pin policy"):
            for fields in ({"pin_min": "5"}, {"pin_min": "5", "pin_kb": "2", "pin_alpha": "1"}, {"pin_kb": "1"}, {"pin_alpha": "+1"}, {"pin_min": 5}):
                data = dry(fields)
                self.assertEqual((data.get("rejected"), data["applied"]), (None, ["users"]), fields)
            # Not a number for parseIntStrict(), or a number the policy refuses (9 is over the ceiling of kb 3): `rejected`
            for refused in ({"pin_min": "5.0"}, {"pin_kb": "x"}, {"pin_alpha": " 1"}, {"pin_min": ""}, {"pin_min": "9"}, {"pin_kb": "4"}, {"pin_alpha": "2"}, {"pin_kb": True}, {"pin_min": 5.0}):
                data = dry(refused)
                self.assertEqual((data.get("rejected"), data["applied"]), (["pin_min"], []), refused)
        self.assertEqual((self.device._cfg["tz"], self.device._cfg["pin_min"]), (-3, 4))  # a dry run changes nothing

    def test_rev5_s1_slots_i_and_t_read_a_quoted_integer(self) -> None:
        # getInt() (WebManager_Commit.cpp) is parseIntStrict(jsonRawToken()): "i":"1" is slot 1 and "t":"2" is type 2, as
        # "tz":"-3" is -3. What it refuses it answers with its default: -1 for "i" ("slot -1 out of range") and the stored type for "t"
        # (the simulator keeps its 400 there, which README lists as stricter than the board).
        auth = self._service_auth()

        def slot(number: int) -> dict[str, Any]:
            return self.device._cfg["slots"][number]  # type: ignore[no-any-return]

        with self.subTest(field="i"):
            for want, spelling in ((False, "1"), (True, "+1"), (False, "001")):
                st, _, data = self._commit({"slots": {"s": [{"i": spelling, "al": want}]}}, auth)
                self.assertEqual((st, data.get("applied")), (200, ["alarms"]), spelling)
                self.assertEqual([slot(n)["al"] for n in range(3)], [True, want, True], spelling)  # slot 1, and no other
            for raw, shown in (
                ("1.0", -1), (" 1", -1), ("1 ", -1), ("0x1", -1), ("\u0663", -1), ("", -1), ("1_0", -1), ("abc", -1),
                ("99999999999", -1), (1.0, -1), (True, -1), (None, -1), ("16", 16), ("-2", -2), (16, 16),
            ):  # fmt: skip
                st, _, data = self._commit({"slots": {"s": [{"i": raw, "al": False}]}}, auth)
                self.assertEqual((st, data), (400, {"error": f"slot {shown} out of range"}), repr(raw))

        with self.subTest(field="t"):
            for raw_type, shown_type in (("2.0", '"2.0"'), (" 2", '" 2"'), ("abc", '"abc"'), (True, "true"), (None, "null"), ("9", "9"), (9, "9")):
                st, _, data = self._commit({"slots": {"s": [{"i": 6, "t": raw_type, "a": False}]}}, auth)
                self.assertEqual((st, data), (400, {"error": f"slot 6: bad type {shown_type}"}), repr(raw_type))
            self.assertEqual(slot(6)["t"], 0)  # a refusal changes nothing
            st, data, auth = self._commit_and_settle({"slots": {"s": [{"i": 6, "t": "2", "a": False}]}}, auth)
            self.assertEqual((st, data.get("reboot_for")), (200, ["slots"]))
            self.assertIs(type(slot(6)["t"]), int)  # the number 2, not the text "2"
            self.assertEqual(slot(6)["t"], 2)

        with self.subTest(field="i frees the pins of its slot"):
            # Pass 1 frees the pins of every slot the payload names before it checks any of them, and it reads the number
            # of each slot the way it reads it afterwards. GP3 is slot 1's: slot 4 may take it only when slot 1 is in the payload.
            move = {"i": 4, "t": 2, "a": True, "hwId": "T4", "p": [3, 255, 255, 255]}
            st, _, data = self._commit({"slots": {"s": [move]}}, auth)
            self.assertEqual((st, data), (400, {"error": "slot 4: GP3 already used by slot 1"}))  # control: the claim holds
            st, data, auth = self._commit_and_settle({"slots": {"s": [{"i": "1", "a": False}, move]}}, auth)
            self.assertEqual((st, slot(4)["p"], slot(1)["a"], slot(4)["a"]), (200, [3, 255, 255, 255], False, True))

    def test_rev5_s1_alarms_idx_reads_a_quoted_integer(self) -> None:
        # parseIntStrict(jsonRawToken(obj, "idx")) (WebManager_Commit.cpp): "idx":"1" is slot 1. What it refuses is skipped with
        # a 200 and nothing in `rejected`, as for a bare `true`.
        auth = self._service_auth()

        def temp_limits() -> list[list[float]]:
            return [list(self.device._cfg["slots"][n]["lim"]["temp"]) for n in range(3)]

        before = temp_limits()
        for want, spelling in ((17.5, "1"), (16.5, "+1"), (15.5, "001")):
            st, _, data = self._commit({"alarms": {"sensors": [{"idx": spelling, "tmin": want}]}}, auth)
            self.assertEqual((st, data["applied"]), (200, ["alarms"]), spelling)
            self.assertEqual(temp_limits(), [before[0], [want, before[1][1]], before[2]], spelling)  # slot 1, and no other
        for raw in ("1.0", " 1", "1 ", "0x1", "", "abc", "16", "-1", "99999999999", 1.0, True, None, 16, -1):
            st, _, data = self._commit({"alarms": {"sensors": [{"idx": raw, "tmin": 1.0}]}}, auth)
            self.assertEqual((st, data["applied"], data.get("rejected")), (200, [], None), repr(raw))
        self.assertEqual(temp_limits(), [before[0], [15.5, before[1][1]], before[2]])  # none of the refused ones edited a slot

    def _switch_spellings(self, payload_for: Callable[[Any], dict[str, Any]], read: Callable[[], Any]) -> None:
        """Every spelling of a boolean that jsonFlag() (WebJsonSlice.h) reads, for one switch of slot 0: true, false, 1 and 0, in
        any case, quoted or not. What it cannot read keeps the stored flag, and nothing names the field in `rejected`."""
        auth = self._service_auth()

        def send(value: Any) -> tuple[int, Any]:
            st, _, data = self._commit(payload_for(value), auth)
            return st, data

        for off in (False, 0, "0", "false", "False", "FALSE"):
            with self.subTest(off=off):
                send(True)  # a JSON boolean, which always worked
                st, data = send(off)
                self.assertEqual((st, data["applied"], read()), (200, ["alarms"], False))
        for on in (True, 1, "1", "true", "True", "TRUE"):
            with self.subTest(on=on):
                send(False)
                st, data = send(on)
                self.assertEqual((st, data["applied"], read()), (200, ["alarms"], True))
        unreadables: tuple[Any, ...] = ("maybe", "yes", "", " 1", "1 ", "01", 2, -1, 0.0, 1.0, None, [], {})
        for unreadable in unreadables:
            for stored in (True, False):
                with self.subTest(unreadable=unreadable, stored=stored):
                    send(stored)
                    st, data = send(unreadable)
                    self.assertEqual((st, data["applied"], data.get("rejected"), read()), (200, [], None, stored))

    def test_rev5_s2_the_alarm_switch_of_alarms_sensors_reads_every_spelling_of_a_boolean(self) -> None:
        # jsonBoolValue(obj, "active", stored) (WebManager_Commit.cpp) is jsonFlag() -> parseBoolStrict(jsonRawToken())
        # (SystemDefs_Validate.h). The simulator took a JSON boolean only: "active":0 and "active":"false" answered 200 and the
        # alarm stayed on.
        self._switch_spellings(
            lambda value: {"alarms": {"sensors": [{"idx": 0, "active": value}]}},
            lambda: self.device._cfg["slots"][0]["al"],
        )

    def test_rev5_s2_the_alarm_switch_of_slots_al_reads_every_spelling_of_a_boolean(self) -> None:
        # getBool(obj, "al") (WebManager_Commit.cpp) is the same jsonFlag(): "al":0 answered 200 and changed nothing.
        self._switch_spellings(
            lambda value: {"slots": {"s": [{"i": 0, "al": value}]}},
            lambda: self.device._cfg["slots"][0]["al"],
        )

    def test_rev5_s3_a_pin_list_is_completed_to_four_and_cut_at_four_like_getpins(self) -> None:
        # getPins() (WebManager_Commit.cpp) starts from four PIN_UNUSED (255), fills them with the first four items of the list
        # and never looks at a fifth: [3] is the one-pin setup of a DHT22 and a list of six is its first four. The simulator answered
        # 400 "invalid pins" to every list that was not exactly four long. Pass 1 then judges the completed four.
        auth = self._service_auth()

        def refused(item: dict[str, Any], message: str) -> None:
            st, _, data = self._commit({"slots": {"s": [item]}}, auth)
            self.assertEqual((st, data), (400, {"error": message}), item)

        with self.subTest(check="pass 1 judges the completed pins"):
            refused({"i": 6, "t": 5, "a": True, "hwId": "T6", "p": [9]}, "slot 6: pin 1 (SCL) not assigned")
            refused({"i": 6, "t": 2, "a": True, "hwId": "T6", "p": []}, "slot 6: pin 0 (Data) not assigned")
            refused({"i": 6, "t": 2, "a": True, "hwId": "T6", "p": [3]}, "slot 6: GP3 already used by slot 1")
            refused({"i": 6, "p": [16]}, "slot 6: GP16 not a sensor pin (0-15)")
            refused({"i": 6, "p": [7, 8, 9, 16, 1]}, "slot 6: GP16 not a sensor pin (0-15)")  # the fourth item is read
        with self.subTest(check="a wrong type is still refused (README, divergences)"):
            wrong: tuple[Any, ...] = ([True], ["3"], [1.5], [None], [255.0], [7, "x"], 3, None, "7", {})
            for pins in wrong:
                refused({"i": 6, "p": pins}, "slot 6: invalid pins")
        with self.subTest(check="completed to four, cut at four"):
            for given, stored in (
                ([7], [7, 255, 255, 255]),
                ([7, 8], [7, 8, 255, 255]),
                ([], [255, 255, 255, 255]),
                ([7, 8, 9, 10, 11], [7, 8, 9, 10]),
                ([7, 8, 9, 10, "x", True, None, 2.5], [7, 8, 9, 10]),  # past the fourth nothing is read, not even to be refused
            ):
                with self.subTest(p=given):
                    st, _, auth = self._commit_and_settle({"slots": {"s": [{"i": 6, "p": given}]}}, auth)
                    self.assertEqual((st, self.device._cfg["slots"][6]["p"]), (200, stored))
            st, _, auth = self._commit_and_settle({"slots": {"s": [{"i": 6, "t": 2, "a": True, "hwId": "T6", "p": [9]}]}}, auth)
            self.assertEqual((st, self.device._cfg["slots"][6]["p"], self.device._cfg["slots"][6]["a"]), (200, [9, 255, 255, 255], True))

    def test_rev5_s4_a_negative_fractional_maint_is_refused_and_leaves_the_window_open(self) -> None:
        # maintF < 0 is judged on the float (WebManager_Commit.cpp): -0.5 is `rejected` and the window stays. int(-0.5) is 0,
        # which the simulator took for "close it". Likewise 0.5 is no 0: (uint32_t)0.5 is 0 s from now, a window that
        # ends right away, which is not the stored 0 of a closed one.
        auth = self._service_auth()

        def until() -> int:
            return self.device._cfg["slots"][0]["maint_until"]  # type: ignore[no-any-return]

        for value in (-0.5, -0.1, -0.9, "-0.5", -1, -600):  # the last two are int controls: they were refused before too
            with self.subTest(maint=value):
                st, _, data = self._commit({"alarms": {"sensors": [{"idx": 0, "maint": 600}]}}, auth)  # a window, open
                self.assertEqual(st, 200)
                opened = until()
                self.assertGreater(opened, 0)
                st, _, data = self._commit({"alarms": {"sensors": [{"idx": 0, "maint": value}]}}, auth)
                self.assertEqual((st, data.get("rejected"), data["applied"]), (200, ["maint"], []))
                self.assertEqual(until(), opened)  # the window is as it was
        with self.subTest(maint=0.5):
            st, _, data = self._commit({"alarms": {"sensors": [{"idx": 0, "maint": 0.5}]}}, auth)
            self.assertEqual((st, data.get("rejected")), (200, None))
            self.assertLessEqual(abs(until() - self.device._now_epoch()), 2)  # it ends now: not the 0 of a closed window
        with self.subTest(maint=0):
            st, _, data = self._commit({"alarms": {"sensors": [{"idx": 0, "maint": 0}]}}, auth)
            self.assertEqual((st, data["applied"], until()), (200, ["maint"], 0))

    def test_rev5_s5_the_minimum_rewritten_at_the_top_of_the_range_is_not_rounded(self) -> None:
        # chMin = saneMax - 0.1f with no rounding (WebManager_Commit.cpp): a band that starts and ends at the top of the range
        # is rewritten to [327.56, 327.66] (about, the board keeps a float), not to [327.6, 327.66]; the lux one has the same shape.
        auth = self._service_auth()
        for channel, top in (("temp", 327.66), ("lux", 167772.15)):
            with self.subTest(channel=channel):
                st, _, data = self._commit({"alarms": {"sensors": [{"idx": 0, channel: [top, top]}]}}, auth)
                self.assertEqual(st, 200, data)
                low, high = self.device._cfg["slots"][0]["lim"][channel]
                self.assertEqual(high, top)
                self.assertAlmostEqual(low, top - 0.1, places=9)
                self.assertNotEqual(low, round(low, 1))  # the old rule rounded it to one decimal: 327.6 and 167772.0

    def test_rev5_logout_is_204_for_a_bearer_client_302_for_the_rest_and_never_cached(self) -> None:
        # handleLogout() (WebManager_Auth.cpp): byBearer is "no Cookie header and an Authorization one", whatever the
        # scheme, and answers 204; every other case (a Cookie, or neither header) is the 302 to /login that expires the cookie. The
        # status, Location and Set-Cookie already matched; the two answers also carry Cache-Control: no-cache, no-store,
        # must-revalidate, which the simulator did not send.
        port = self.server.server_address[1]
        cache = "no-cache, no-store, must-revalidate"
        expired = "SIMUTSESS=0; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Strict"

        def logout(headers: dict[str, str]) -> tuple[int, dict[str, str]]:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
            try:
                conn.request("GET", "/logout", headers=headers)
                resp = conn.getresponse()
                resp.read()
                return resp.status, {name.lower(): value for name, value in resp.getheaders()}
            finally:
                conn.close()

        for label, headers, status in (
            ("neither header", {}, 302),
            ("a Cookie", {"Cookie": "SIMUTSESS=x"}, 302),
            ("a Cookie and an Authorization", {"Cookie": "SIMUTSESS=x", "Authorization": "Bearer x"}, 302),
            ("Authorization: Bearer", {"Authorization": "Bearer x"}, 204),
            ("Authorization: Basic", {"Authorization": "Basic x"}, 204),
            ("an empty Cookie and an Authorization", {"Cookie": "", "Authorization": "Bearer x"}, 204),
        ):
            with self.subTest(case=label):
                got, hdrs = logout(headers)
                self.assertEqual(got, status)
                self.assertEqual(hdrs.get("cache-control"), cache)
                if status == 302:
                    self.assertEqual((hdrs.get("location"), hdrs.get("set-cookie")), ("/login", expired))
                else:
                    self.assertEqual((hdrs.get("location"), hdrs.get("set-cookie")), (None, None))

    @staticmethod
    def _read_http_response(reader: Any) -> tuple[int, str, bytes]:
        """One HTTP/1.1 response from a socket file: status, lower-cased header block, body (by Content-Length)."""
        status_line = reader.readline().decode("latin-1")
        lines: list[str] = []
        while True:
            line = reader.readline().decode("latin-1")
            if line in ("\r\n", "\n", ""):
                break
            lines.append(line.strip().lower())
        length = next((int(h.split(":", 1)[1]) for h in lines if h.startswith("content-length:")), 0)
        return int(status_line.split()[1]), "\n".join(lines), reader.read(length)


class SimutFirmwareVersionTests(unittest.TestCase):
    """What v3.1.0-pro changed (the server account, the perm action, log_n, the 64-character current password of
    login_chpass over HTTPS), each against its v3.0.4-pro counterpart, which the simulator still reproduces."""

    # The version the v3.1.0-pro behaviours run on; SimutFirmwareV311Tests runs them all again on v3.1.1-pro.
    V310 = "3.1.0-pro"

    def _start(self, ver: str, https_mode: bool = False, env: str = "releasetwo") -> tuple[SimutDevice, HttpHelper]:
        device = SimutDevice(reboot_ms=150, ver=ver, https_mode=https_mode, env=env)
        server = SimutServer("127.0.0.1", 0, device, verbose=False)
        server.start_background()
        self.addCleanup(server.stop)
        return device, HttpHelper(f"http://127.0.0.1:{server.server_address[1]}")

    @staticmethod
    def _auth(client: HttpHelper, user: str, password: str) -> dict[str, str]:
        st, _, _, tok = client.login(user, password)
        assert st == 200 and tok, (user, st)
        return {"Authorization": f"Bearer {tok}"}

    @staticmethod
    def _users(client: HttpHelper, auth: dict[str, str]) -> dict[str, dict[str, Any]]:
        st, _, users = client.get_json("/api/users", auth)
        assert st == 200, st
        return {u["name"]: u for u in users}

    @staticmethod
    def _act(client: HttpHelper, auth: dict[str, str], *actions: dict[str, Any], dry: bool = False) -> dict[str, Any]:
        fields = {"_payload": json.dumps({"users": {"actions": list(actions)}})}
        if dry:
            fields["_dry"] = "1"
        st, _, res = client.post_form("/api/commit_all", fields, auth)
        assert st == 200, (st, res)
        return res

    def _provisioned_server(self, client: HttpHelper, admin: dict[str, str], slot: int) -> dict[str, str]:
        """MANUAL §2: the admin resets the server, which logs in with the one-time password and completes the change."""
        cred = self._act(client, admin, {"type": "reset", "id": slot})["creds"][0]
        self.assertEqual(cred["u"], "server")
        st, _, body, tok = client.login("server", cred["p"])
        self.assertEqual((st, body["redirect"]), (200, "/force_chpass"))
        auth = {"Authorization": f"Bearer {tok}"}
        st, _, _ = client.post_form("/api/force_chpass", {"p1": sha256_latin1("Plataforma2026"), "p2": sha256_latin1("Plataforma2026")}, auth)
        self.assertEqual(st, 200)
        return self._auth(client, "server", "Plataforma2026")

    def test_the_firmware_is_one_of_those_reproduced_and_says_so(self) -> None:
        self.assertEqual(simut_sim.FIRMWARE_VERSIONS, ("3.4.1-pro", "3.4.0-pro", "3.3.1-pro", "3.3.0-pro", "3.2.6-pro", "3.2.4-pro", "3.1.1-pro", "3.1.0-pro", "3.0.4-pro"))
        self.assertEqual(SimutDevice().ver, "3.4.1-pro")
        for ver in ("3.0.3-pro", "3.2.3-pro", "3.2.7-pro"):
            with self.assertRaises(ValueError):
                SimutDevice(ver=ver)
        for ver in simut_sim.FIRMWARE_VERSIONS:
            _, client = self._start(ver)
            admin = self._auth(client, "admin", "admin1234")
            self.assertEqual(client.get_json("/api/perms", admin)[2]["version"], ver)
            self.assertEqual(client.get_json("/api/status", admin)[2]["sys"]["ver"], ver)
            self.assertEqual(client.get_json("/_sim/state")[2]["firmware"], ver)

    def test_v310_creates_the_server_account_and_v304_does_not(self) -> None:
        _, client = self._start(self.V310)
        admin = self._auth(client, "admin", "admin1234")
        srv = self._users(client, admin)["server"]
        self.assertEqual((srv["id"], srv["perms"], srv.get("pin")), (2, 7433, False))
        # Its password is nobody's until the admin resets it, and the one-time password asks for the forced change
        self._provisioned_server(client, admin, 2)

        _, old = self._start("3.0.4-pro")
        self.assertNotIn("server", self._users(old, self._auth(old, "admin", "admin1234")))

    def test_v310_adopts_a_hand_made_server_and_creates_one_where_there_is_room(self) -> None:
        device = SimutDevice(ver=self.V310)
        device._users[2] = None  # the account the factory state made
        device._users[5] = simut_sim.UserRecord(slot=5, active=True, name="Server", pass_hash=sha256_latin1("x"), perms=265,
                                                pin_hash="d", must_change_pin=True)
        device._users[7] = simut_sim.UserRecord(slot=7, active=True, name="SERVER", pass_hash=sha256_latin1("x"), perms=1, pin_hash="e")
        device._trigger_reboot()
        adopted, other = device._users[5], device._users[7]
        assert adopted is not None and other is not None
        # The lower one is the server: its password and bits stay, its PIN goes; the other one is an ordinary account
        self.assertEqual((adopted.name, adopted.perms, adopted.pass_hash, adopted.pin_hash, adopted.must_change_pin),
                         ("Server", 265, sha256_latin1("x"), "", False))
        self.assertEqual(other.pin_hash, "e")
        self.assertIsNone(device._users[2])

        device = SimutDevice(ver=self.V310)
        device._users[2] = simut_sim.UserRecord(slot=2, active=True, name="maria", pass_hash=sha256_latin1("x"), perms=1)
        device._ensure_server_account()
        created = device._users[3]
        assert created is not None
        self.assertEqual((created.name, created.perms, created.must_change_password, created.pin_hash), ("server", 7433, True, ""))

        device = SimutDevice(ver=self.V310)
        for i in range(1, simut_sim.MAX_USERS):
            device._users[i] = simut_sim.UserRecord(slot=i, active=True, name=f"u{i}", pass_hash=sha256_latin1("x"), perms=1)
        device._ensure_server_account()
        self.assertEqual(sum(1 for u in device._users if u and u.name == "server"), 0)

    def test_v310_nobody_deletes_the_server_gives_it_a_pin_or_takes_its_name(self) -> None:
        _, client = self._start(self.V310)
        admin = self._auth(client, "admin", "admin1234")
        mgr = self._auth(client, "servidor", "servidor1234")  # 7945 holds every bit of the server's 7433
        for name in ("server", "SERVER", "Server"):
            self.assertEqual(self._act(client, mgr, {"type": "add", "name": name, "perms": 1}).get("rejected"), ["users.name"])
        for auth in (admin, mgr):
            self.assertEqual(self._act(client, auth, {"type": "del", "id": 2}).get("rejected"), ["users.id"])
            self.assertEqual(self._act(client, auth, {"type": "pin", "id": 2, "pin": "4711"}).get("rejected"), ["users.id"])
        # Only an admin or the server itself resets it
        self.assertEqual(self._act(client, mgr, {"type": "reset", "id": 2}).get("rejected"), ["users.id"])
        server = self._provisioned_server(client, admin, 2)
        own = self._act(client, server, {"type": "reset", "id": 2})
        self.assertNotIn("rejected", own)
        self.assertEqual(own["creds"][0]["u"], "server")
        # Its password changed, so its session ends at its next request (MANUAL §2: it logs in again with the new one)
        self.assertEqual(client.get_json("/api/perms", server)[0], 401)
        self.assertEqual(self._users(client, admin)["server"]["id"], 2)

    def test_v304_lets_an_account_be_named_server_and_handled_as_any_other(self) -> None:
        _, client = self._start("3.0.4-pro")
        mgr = self._auth(client, "servidor", "servidor1234")
        res = self._act(client, mgr, {"type": "add", "name": "server", "perms": 7433, "pin": "4711"})
        self.assertNotIn("rejected", res)
        slot = self._users(client, mgr)["server"]["id"]
        self.assertNotIn("rejected", self._act(client, mgr, {"type": "reset", "id": slot}))
        self.assertNotIn("rejected", self._act(client, mgr, {"type": "del", "id": slot}))

    def test_v310_perm_changes_the_bits_and_nothing_else(self) -> None:
        device, client = self._start(self.V310)
        mgr = self._auth(client, "servidor", "servidor1234")
        created = self._act(client, mgr, {"type": "add", "name": "op", "perms": 6144, "pin": "5813"})["creds"][0]
        op_slot = self._users(client, mgr)["op"]["id"]
        before = copy.deepcopy(device._users[op_slot])
        # A dry run decides and changes nothing
        dry = self._act(client, mgr, {"type": "perm", "id": op_slot, "perms": 7168}, dry=True)
        self.assertEqual((dry["status"], dry.get("rejected")), ("dry", None))
        self.assertEqual(self._users(client, mgr)["op"]["perms"], 6144)
        res = self._act(client, mgr, {"type": "perm", "id": op_slot, "perms": "7168"})  # read like the other integers
        self.assertEqual((res["reboot"], res["applied"], res.get("rejected")), (False, ["users"], None))
        after = device._users[op_slot]
        assert before is not None and after is not None
        self.assertEqual(after.perms, 7168)
        self.assertEqual((after.pass_hash, after.must_change_password, after.pin_hash),
                         (before.pass_hash, before.must_change_password, before.pin_hash))
        # The open session of the account takes the new bits at its next request
        st, _, body, tok = client.login("op", created["p"])
        self.assertEqual(body["redirect"], "/force_chpass")
        op = {"Authorization": f"Bearer {tok}"}
        client.post_form("/api/force_chpass", {"p1": sha256_latin1("Operador2026"), "p2": sha256_latin1("Operador2026")}, op)
        self._act(client, mgr, {"type": "perm", "id": op_slot, "perms": 2048})
        self.assertEqual(client.get_json("/api/perms", op)[2]["perms"], 2048)

    def test_v310_perm_follows_who_may_change_whom(self) -> None:
        device, client = self._start(self.V310)
        admin = self._auth(client, "admin", "admin1234")
        mgr = self._auth(client, "servidor", "servidor1234")  # 7945: no FILE_READ (0x20), no NET_CONFIG (0x10)
        self._act(client, admin, {"type": "add", "name": "fr", "perms": 0x21}, {"type": "add", "name": "op", "perms": 6144})
        users = self._users(client, admin)
        fr, op, mgr_slot = users["fr"]["id"], users["op"]["id"], users["servidor"]["id"]
        # An admin by its bits (0xFFFF) outside slot 0, which only the console can make: it is a caller here too
        device._users[9] = simut_sim.UserRecord(slot=9, active=True, name="root2", pass_hash=sha256_latin1("Root2pass1"), perms=0xFFFF)

        def rejected(auth: dict[str, str], action: dict[str, Any]) -> list[str] | None:
            return self._act(client, auth, action).get("rejected")

        # A user manager: only accounts within its bits, adding only bits it holds; never the server, an admin or itself
        self.assertEqual(rejected(mgr, {"type": "perm", "id": 2, "perms": 7433}), ["users.id"])
        self.assertEqual(rejected(mgr, {"type": "perm", "id": fr, "perms": 1}), ["users.id"])
        self.assertEqual(rejected(mgr, {"type": "perm", "id": 9, "perms": 1}), ["users.id"])
        self.assertEqual(rejected(mgr, {"type": "perm", "id": mgr_slot, "perms": 1}), ["users.id"])
        self.assertEqual(rejected(mgr, {"type": "perm", "id": op, "perms": 6144 | 0x20}), ["users.perms"])
        self.assertIsNone(rejected(mgr, {"type": "perm", "id": op, "perms": 2048}))
        # The bits must be there and fit the mask for this version; the account must exist
        for bad in ({"type": "perm", "id": op}, {"type": "perm", "id": op, "perms": 32768 if device._since("3.3.0-pro") else 8192},
                    {"type": "perm", "id": op, "perms": -1}, {"type": "perm", "id": op, "perms": True},
                    {"type": "perm", "id": op, "perms": None}, {"type": "perm", "id": op, "perms": "abc"}):
            self.assertEqual(rejected(admin, bad), ["users.perms"], bad)
        for bad_id in (0, 32, "abc", 17):
            self.assertEqual(rejected(admin, {"type": "perm", "id": bad_id, "perms": 1}), ["users.id"], bad_id)
        # The server: any account but its own and an admin's, taking away freely, adding only its bits
        server = self._provisioned_server(client, admin, 2)
        # It may keep a bit the account had and it lacks (FILE_READ), adding one it holds (SYS_CONFIG)
        self.assertIsNone(rejected(server, {"type": "perm", "id": fr, "perms": 0x29}))
        self.assertIsNone(rejected(server, {"type": "perm", "id": fr, "perms": 0x01}))
        self.assertEqual(rejected(server, {"type": "perm", "id": fr, "perms": 0x11}), ["users.perms"])
        for target in (0, 9, 2):
            self.assertEqual(rejected(server, {"type": "perm", "id": target, "perms": 1}), ["users.id"], target)
        # An admin: any account but slot 0 and its own, any assignable bit, the server's included
        self.assertIsNone(rejected(admin, {"type": "perm", "id": 2, "perms": 7945}))
        self.assertEqual(self._users(client, admin)["server"]["perms"], 7945)
        # The admin by its bits outside slot 0 too: the server's bits and its password, but neither slot 0 nor itself. The board
        # keeps three web sessions, so the user manager's goes first.
        self.assertEqual(client.request("GET", "/logout", headers=mgr)[0], 204)
        root2 = self._auth(client, "root2", "Root2pass1")
        self.assertIsNone(rejected(root2, {"type": "perm", "id": 2, "perms": 7433}))
        reset = self._act(client, root2, {"type": "reset", "id": 2})
        self.assertEqual((reset.get("rejected"), reset["creds"][0]["u"]), (None, "server"))
        self.assertEqual(rejected(root2, {"type": "perm", "id": 0, "perms": 1}), ["users.id"])
        self.assertEqual(rejected(root2, {"type": "perm", "id": 9, "perms": 1}), ["users.id"])
        self.assertIsNone(rejected(admin, {"type": "perm", "id": 9, "perms": 8191}))

    def test_v304_does_not_know_perm(self) -> None:
        _, client = self._start("3.0.4-pro")
        mgr = self._auth(client, "servidor", "servidor1234")
        self._act(client, mgr, {"type": "add", "name": "op", "perms": 6144})
        op = self._users(client, mgr)["op"]["id"]
        self.assertEqual(self._act(client, mgr, {"type": "perm", "id": op, "perms": 2048}).get("rejected"), ["users.type"])
        self.assertEqual(self._users(client, mgr)["op"]["perms"], 6144)

    def test_v310_log_n_is_two_to_sixty_four_and_a_new_count_restarts(self) -> None:
        device, client = self._start(self.V310)
        mgr = self._auth(client, "servidor", "servidor1234")

        def commit(value: Any, extra: dict[str, str] | None = None) -> tuple[int, Any]:
            st, _, res = client.post_form("/api/commit_all", {"_payload": json.dumps({"sys": {"log_n": value}}), **(extra or {})}, mgr)
            return st, res

        def settle() -> dict[str, str]:
            deadline = time.monotonic() + 5
            while device._is_rebooting() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(device._is_rebooting())
            return self._auth(client, "servidor", "servidor1234")

        self.assertEqual(client.get_json("/api/config", mgr)[2]["log_n"], 6)
        for bad in (1, 65, 0, 300, "abc", True, None, 2.5):
            st, res = commit(bad)
            self.assertEqual((st, res.get("rejected"), res["reboot"]), (200, ["log_n"], False), bad)
        st, res = commit(2, {"_nosave": "1"})
        self.assertEqual((st, res["reboot_for"]), (409, ["web"]))
        # The stored byte is 0 until the first save: the 6 the device reads is a change, and restarts it once
        st, res = commit(6)
        self.assertEqual((st, res["reboot"], res.get("reboot_for")), (200, True, ["web"]))
        mgr = settle()
        st, res = commit(6)  # now the same count changes nothing
        self.assertEqual((st, res["reboot"], res.get("reboot_for")), (200, False, None))
        st, res = commit("2")
        self.assertEqual((st, res["reboot"], res["reboot_for"]), (200, True, ["web"]))
        mgr = settle()
        self.assertEqual(client.get_json("/api/config", mgr)[2]["log_n"], 2)

    def test_v304_has_no_log_n(self) -> None:
        _, client = self._start("3.0.4-pro")
        mgr = self._auth(client, "servidor", "servidor1234")
        st, _, cfg = client.get_json("/api/config", mgr)
        self.assertEqual(st, 200)  # an error body has no log_n either
        self.assertNotIn("log_n", cfg)
        st, _, res = client.post_form("/api/commit_all", {"_payload": json.dumps({"sys": {"log_n": 1}})}, mgr)
        self.assertEqual((st, res.get("rejected"), res["reboot"]), (200, None, False))

    def test_reboot_window_drops_connections_without_http_503(self) -> None:
        device = SimutDevice(reboot_ms=400)
        srv = SimutServer("127.0.0.1", 0, device)
        srv.start_background()
        try:
            client = HttpHelper(f"http://127.0.0.1:{srv.server_address[1]}")
            _, _, _, tok = client.login("admin", "admin1234")
            auth = {"Authorization": f"Bearer {tok}"}

            st, hdrs, data = client.post_form("/api/action?op=reboot", {}, auth)
            self.assertEqual((st, data), (200, {"ok": True}))
            self.assertEqual(hdrs.get("connection"), "close")

            for route in ("/api/login_init", "/api/status", "/nao-existe"):
                with self.assertRaises(Exception) as ctx:
                    client.request("GET", route, auth if route == "/api/status" else None)
                self.assertIsInstance(ctx.exception, (OSError, http.client.HTTPException))

            st_sim, _, state = client.get_json("/_sim/state")
            self.assertEqual(st_sim, 200)
            self.assertTrue(state["rebooting"])

            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if not client.get_json("/_sim/state")[2]["rebooting"]:
                    break
                time.sleep(0.02)
            self.assertEqual(client.get_json("/api/login_init")[0], 200)
        finally:
            srv.stop()

    def test_login_chpass_over_https_reads_a_64_character_current_password_as_the_digest_on_v310(self) -> None:
        digest = sha256_latin1("servidor1234")
        for ver, expected in ((self.V310, 200), ("3.0.4-pro", 401)):
            _, client = self._start(ver, https_mode=True)
            nonce = client.get_json("/api/login_init")[2]["nonce"]
            st, _, _ = client.post_form("/api/login_chpass",
                                        {"user": "servidor", "oldpass": digest, "newpass": "NovaSenha42", "nonce": nonce})
            self.assertEqual(st, expected, ver)
            if expected == 200:
                self._auth(client, "servidor", "NovaSenha42")

    def test_issue07_firmware_parity_seven_behaviors(self) -> None:
        device, client = self._start(self.V310)
        auth = self._auth(client, "admin", "admin1234")

        # 1. Non-ROM slots return 16 hex zeros in GET /api/sensors.
        st, _, sensors = client.get_json("/api/sensors", auth)
        self.assertEqual(st, 200)
        self.assertEqual(
            [s["rom"] for s in sensors["slots"][:4]],
            ["28FF641E8016034A", "0000000000000000", "0000000000000000", "0000000000000000"],
        )

        # 2. _dry=1 includes rebooting classes in applied as well as reboot_for.
        st, _, dry = client.post_form(
            "/api/commit_all?_dry=1",
            {"_payload": json.dumps({"sys": {"name": "NovoNome"}})},
            auth,
        )
        self.assertEqual(st, 200)
        self.assertEqual(dry["status"], "dry")
        self.assertEqual(dry["reboot_for"], ["identity"])
        self.assertEqual(dry["applied"], ["identity"])

        # 3. scan_results returns scanning=true before any scan and delivers results only once per scan.
        st, _, before_scan = client.post_form("/api/action?op=scan_results", {}, auth)
        self.assertEqual((st, before_scan["scanning"]), (200, True))
        self.assertEqual(client.post_form("/api/action?op=sensor_scan", {}, auth)[0], 202)
        time.sleep(0.2)
        st, _, first_read = client.post_form("/api/action?op=scan_results", {}, auth)
        st2, _, second_read = client.post_form("/api/action?op=scan_results", {}, auth)
        self.assertEqual((st, first_read["scanning"]), (200, False))
        self.assertEqual((st2, second_read["scanning"]), (200, True))

        # 4. GET /api/config includes t_port (0 on v3.1.0-pro+, 80 on v3.0.4-pro).
        st, _, cfg = client.get_json("/api/config", auth)
        self.assertEqual((st, cfg.get("t_port")), (200, 0))
        _, client304 = self._start("3.0.4-pro")
        auth304 = self._auth(client304, "admin", "admin1234")
        self.assertEqual(client304.get_json("/api/config", auth304)[2].get("t_port"), 80)

        # 5. Changing slots[].t zeroes rom and updates provision epoch (pe).
        pe_before = device._cfg["slots"][0]["pe"]
        st, _, res = client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"slots": {"s": [{"i": 0, "t": 2}]}})},
            auth,
        )
        self.assertEqual((st, res["reboot"], res["reboot_for"]), (200, True, ["slots"]))
        deadline = time.monotonic() + 5.0
        while device._is_rebooting() and time.monotonic() < deadline:
            time.sleep(0.02)
        auth = self._auth(client, "admin", "admin1234")
        slot0 = client.get_json("/api/sensors", auth)[2]["slots"][0]
        self.assertEqual(slot0["rom"], "0000000000000000")
        self.assertGreater(device._cfg["slots"][0]["pe"], pe_before)

        # 6. 403 login during the last second of lockout reports lockSec=0 via integer division.
        nonce = client.get_json("/api/login_init")[2]["nonce"]
        ip_state = device._find_ip_state("127.0.0.1")
        assert ip_state is not None
        ip_state.lockout_until = time.monotonic() + 0.6
        st, _, locked_resp = client.post_form(
            "/api/login",
            {"user": "admin", "pass": sha256_latin1("admin1234"), "nonce": nonce},
        )
        self.assertEqual((st, locked_resp["err"], locked_resp["lockSec"]), (403, 2, 0))

        # 7. login_chpass changes sys.cfg CRC so X-SIMUT-Cfg triggers equalization.
        cfg_before = client.get_json("/api/status", auth)[2]["sys"]["cfg"]
        nonce = client.get_json("/api/login_init")[2]["nonce"]
        # Clear lockout we injected above before calling login_chpass.
        ip_state.lockout_until = 0.0
        st, _, _ = client.post_form(
            "/api/login_chpass",
            {
                "user": "servidor",
                "oldpass": sha256_latin1("servidor1234"),
                "newpass": sha256_latin1("NovaSenha99"),
                "nonce": nonce,
            },
        )
        self.assertEqual(st, 200)
        cfg_after = client.get_json("/api/status", auth)[2]["sys"]["cfg"]
        self.assertNotEqual(cfg_after, cfg_before)

    def test_issue06_panelless_alpha_and_air_variants(self) -> None:
        doc = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))
        config_validator = build_validator(doc, "ConfigResponse")

        # alpha: panel-less, so GET /api/config omits pin_* and sys.pin_* is ignored without rejected,
        # while _dry=1 and _nosave=1 remain available.
        alpha_dev, alpha_client = self._start(self.V310, env="alpha")
        alpha_auth = self._auth(alpha_client, "admin", "admin1234")
        st, _, alpha_cfg = alpha_client.get_json("/api/config", alpha_auth)
        self.assertEqual(st, 200)
        for key in ("pin_min", "pin_max", "pin_kb", "pin_alpha"):
            self.assertNotIn(key, alpha_cfg)
        config_validator.validate(alpha_cfg)

        st, _, res = alpha_client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"sys": {"pin_min": 6, "pin_kb": 2, "pin_alpha": 1}})},
            alpha_auth,
        )
        self.assertEqual((st, res.get("applied"), res.get("rejected")), (200, [], None))
        self.assertEqual(alpha_dev._cfg["pin_min"], 4)

        st, _, dry_res = alpha_client.post_form(
            "/api/commit_all?_dry=1",
            {"_payload": json.dumps({"sys": {"tz": -4}})},
            alpha_auth,
        )
        self.assertEqual((st, dry_res["status"]), (200, "dry"))

        # air: also omits pin_* and ignores sys.pin_*, and refuses both _dry=1 and _nosave=1 with 400.
        air_dev, air_client = self._start(self.V310, env="air")
        air_auth = self._auth(air_client, "admin", "admin1234")
        st, _, air_cfg = air_client.get_json("/api/config", air_auth)
        self.assertEqual(st, 200)
        for key in ("pin_min", "pin_max", "pin_kb", "pin_alpha"):
            self.assertNotIn(key, air_cfg)
        config_validator.validate(air_cfg)

        st, _, res = air_client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"sys": {"pin_min": 6}})},
            air_auth,
        )
        self.assertEqual((st, res.get("applied"), res.get("rejected")), (200, [], None))
        self.assertEqual(air_dev._cfg["pin_min"], 4)

        for flag in ("_dry=1", "_nosave=1"):
            st, _, err = air_client.post_form(
                f"/api/commit_all?{flag}",
                {"_payload": json.dumps({"sys": {"tz": -4}})},
                air_auth,
            )
            self.assertEqual((st, err), (400, {"error": "dry run not available on this build"}), flag)



class SimutFirmwareV311Tests(SimutFirmwareVersionTests):
    """v3.1.1-pro changed no route, field or answer of the API (its web and API sources are those of v3.1.0-pro):
    every v3.1.0-pro behaviour above holds on it, run here again against a device that says it is v3.1.1-pro."""

    V310 = "3.1.1-pro"


class SimutFirmwareV324Tests(SimutFirmwareVersionTests):
    """v3.2.4-pro keeps every v3.1.0-pro behaviour and adds 503 Retry-After: 60 during post-OTA trial hold on
    commit_all plus /calib.csv persistence for paired DS18B20 sensors on commit_all slots/calib."""

    V310 = "3.2.4-pro"

    def test_v324_trial_hold_returns_503_with_retry_after_60_while_dry_and_older_differ(self) -> None:
        doc = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))
        err_validator = build_validator(doc, "ErrorResponse")

        # On 3.2.4-pro: trial hold refuses live commit_all with 503 + Retry-After: 60, keeps _dry/_nosave working.
        dev, client = self._start("3.2.4-pro")
        auth = self._auth(client, "admin", "admin1234")
        self.assertEqual(client.get_json("/_sim/state")[2]["trial_hold"], False)

        st, _, bad = client.post_form("/_sim/trial_hold?active=2", {})
        self.assertEqual(st, 400)
        self.assertIn("error", bad)

        st, _, ok = client.post_form("/_sim/trial_hold?active=1", {})
        self.assertEqual((st, ok), (200, {"ok": True, "trialHold": True}))
        self.assertEqual(client.get_json("/_sim/state")[2]["trial_hold"], True)

        tz_before = dev._cfg["tz"]
        payload = json.dumps({"sys": {"tz": -4}})
        st, hdrs, err = client.post_form("/api/commit_all", {"_payload": payload}, auth)
        self.assertEqual((st, hdrs.get("retry-after")), (503, "60"))
        self.assertEqual(err, {"error": "Updating — try again shortly."})
        err_validator.validate(err)
        self.assertEqual(dev._cfg["tz"], tz_before)

        st, _, dry_res = client.post_form("/api/commit_all?_dry=1", {"_payload": payload}, auth)
        self.assertEqual((st, dry_res["status"]), (200, "dry"))
        live_payload = json.dumps({"alarms": {"sensors": [{"idx": 0, "active": False}]}})
        st, _, ns_res = client.post_form("/api/commit_all?_nosave=1", {"_payload": live_payload}, auth)
        self.assertEqual((st, ns_res["saved"]), (200, False))

        st, _, off = client.post_form("/_sim/trial_hold?active=0", {})
        self.assertEqual((st, off), (200, {"ok": True, "trialHold": False}))
        self.assertEqual(client.get_json("/_sim/state")[2]["trial_hold"], False)
        st, _, live_res = client.post_form("/api/commit_all", {"_payload": payload}, auth)
        self.assertEqual((st, live_res["status"]), (200, "ok"))
        self.assertEqual(dev._cfg["tz"], -4)

        # On 3.1.1-pro: trial hold fails live commit_all with 500 save failed and leaves config unchanged.
        old_dev, old_client = self._start("3.1.1-pro")
        old_auth = self._auth(old_client, "admin", "admin1234")
        old_tz = old_dev._cfg["tz"]
        self.assertEqual(old_client.post_form("/_sim/trial_hold?active=1", {})[0], 200)
        st, hdrs, err = old_client.post_form("/api/commit_all", {"_payload": json.dumps({"sys": {"tz": -5}})}, old_auth)
        self.assertEqual((st, hdrs.get("retry-after"), err), (500, None, {"error": "save failed"}))
        self.assertEqual(old_dev._cfg["tz"], old_tz)

    def _wait_reboot_done(self, client: HttpHelper) -> None:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if not client.get_json("/_sim/state")[2]["rebooting"]:
                return
            time.sleep(0.02)
        self.fail("simulator stayed in reboot state")

    def test_v324_commit_all_slots_persists_paired_ds18b20_name_across_reboot(self) -> None:
        # On 3.2.4-pro: renaming paired DS18B20 slot 0 via commit_all slots updates _calib_names_by_rom and survives reboot.
        dev, client = self._start("3.2.4-pro")
        auth = self._auth(client, "admin", "admin1234")
        payload = json.dumps({"slots": {"s": [{"i": 0, "name": "Câmara Commit"}]}})
        st, _, res = client.post_form("/api/commit_all", {"_payload": payload}, auth)
        self.assertEqual((st, res["reboot"]), (200, True))
        self.assertEqual(dev._calib_names_by_rom["28FF641E8016034A"], "Câmara Commit")
        self._wait_reboot_done(client)
        auth = self._auth(client, "admin", "admin1234")
        st, _, sensors = client.get_json("/api/sensors", auth)
        self.assertEqual(st, 200)
        self.assertEqual(sensors["slots"][0]["name"], "Câmara Commit")

        # On 3.1.1-pro: commit_all slots does NOT update _calib_names_by_rom, so reboot restores "Câmara 1".
        old_dev, old_client = self._start("3.1.1-pro")
        old_auth = self._auth(old_client, "admin", "admin1234")
        st, _, old_res = old_client.post_form("/api/commit_all", {"_payload": payload}, old_auth)
        self.assertEqual((st, old_res["reboot"]), (200, True))
        self.assertEqual(old_dev._calib_names_by_rom["28FF641E8016034A"], "Câmara 1")
        self._wait_reboot_done(old_client)
        old_auth = self._auth(old_client, "admin", "admin1234")
        st, _, old_sensors = old_client.get_json("/api/sensors", old_auth)
        self.assertEqual(st, 200)
        self.assertEqual(old_sensors["slots"][0]["name"], "Câmara 1")


class SimutFirmwareV326Tests(SimutFirmwareV324Tests):
    """v3.2.6-pro keeps every v3.2.4-pro behaviour and adds GET /api/status?sensor=<slot> (tot fixed for all
    sensor families), sys.mcut / metr.tmn / metr.tmx, and POST /api/action?op=tel_sync 503 low_rssi below -88 dBm."""

    V310 = "3.2.6-pro"

    def test_v326_status_mcu_temp_and_sensor_detail_match_openapi(self) -> None:
        doc = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))
        status_v = build_validator(doc, "StatusResponse")
        detail_v = build_validator(doc, "SensorDetailResponse")
        union_v = build_validator(doc, "StatusOrSensorDetailResponse")

        _, client = self._start(self.V310)
        auth = self._auth(client, "admin", "admin1234")
        st, _, status = client.get_json("/api/status", auth)
        self.assertEqual(st, 200)
        status_v.validate(status)
        union_v.validate(status)
        self.assertIn("mcut", status["sys"])
        self.assertIn("tmn", status["metr"])
        self.assertIn("tmx", status["metr"])

        # Both DS18B20 (slot 0) and non-DS18B20 DHT22 (slot 1) report tot > 0 on v3.2.6-pro.
        for slot, expected_type in ((0, "DS18B20"), (1, "DHT22")):
            st, _, detail = client.get_json(f"/api/status?sensor={slot}", auth)
            self.assertEqual(st, 200)
            detail_v.validate(detail)
            union_v.validate(detail)
            self.assertEqual(detail["slot"], slot)
            self.assertEqual(detail["type"], expected_type)
            self.assertGreater(detail["tot"], 0)

        # Inactive slot -> 404; invalid slot forms -> 400.
        st, _, err = client.get_json("/api/status?sensor=15", auth)
        self.assertEqual((st, err), (404, {"error": "Sensor not active"}))
        for bad in ("", "-1", "16", "1_0", "abc"):
            st, _, err = client.get_json(f"/api/status?sensor={bad}", auth)
            self.assertEqual((st, err), (400, {"error": "Invalid sensor slot"}), f"sensor={bad!r}")

        # Forced password change barrier returns 409 before sensor detail handling.
        st, _, created = client.post_form(
            "/api/commit_all",
            {"_payload": json.dumps({"users": {"actions": [{"type": "add", "name": "tmpdash", "perms": 1}]}})},
            auth,
        )
        self.assertEqual(st, 200)
        tmp_auth = self._auth(client, "tmpdash", created["creds"][0]["p"])
        st, _, barrier = client.get_json("/api/status?sensor=0", tmp_auth)
        self.assertEqual((st, barrier), (409, {"error": "Password change required", "next": "/api/force_chpass"}))

        # On 3.2.4-pro: mcut/tmn/tmx are absent and ?sensor= is ignored.
        _, old_client = self._start("3.2.4-pro")
        old_auth = self._auth(old_client, "admin", "admin1234")
        st, _, old_status = old_client.get_json("/api/status?sensor=0", old_auth)
        self.assertEqual(st, 200)
        status_v.validate(old_status)
        self.assertNotIn("mcut", old_status["sys"])
        self.assertNotIn("tmn", old_status["metr"])
        self.assertNotIn("tmx", old_status["metr"])

    def test_v326_tel_sync_low_rssi_returns_503_without_retry_after(self) -> None:
        doc = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))
        unavail_v = build_validator(doc, "ActionUnavailableError")

        _, client = self._start(self.V310)
        auth = self._auth(client, "admin", "admin1234")
        self.assertEqual(client.get_json("/_sim/state")[2]["rssi"], -55)
        self.assertEqual(client.post_form("/_sim/rssi?dbm=1", {})[0], 400)
        self.assertEqual(client.post_form("/_sim/rssi?dbm=-128", {})[0], 400)
        self.assertEqual(client.post_form("/_sim/rssi?dbm=bad", {})[0], 400)

        # Boundary -88 dBm is still healthy.
        self.assertEqual(client.post_form("/_sim/rssi?dbm=-88", {})[0], 200)
        self.assertEqual(client.get_json("/api/status", auth)[2]["sys"]["rssi"], -88)
        self.assertEqual(client.post_form("/api/action?op=tel_sync", {}, auth)[0], 200)

        # Below -88 dBm -> 503 low_rssi without Retry-After.
        self.assertEqual(client.post_form("/_sim/rssi?dbm=-89", {})[0], 200)
        st, hdrs, err = client.post_form("/api/action?op=tel_sync", {}, auth)
        self.assertEqual((st, hdrs.get("retry-after")), (503, None))
        self.assertEqual(err, {"ok": False, "error": "low_rssi", "rssi": -89, "min": -88})
        unavail_v.validate(err)

        # Reset restores default RSSI (-55).
        self.assertEqual(client.post_form("/_sim/reset", {})[0], 200)
        self.assertEqual(client.get_json("/_sim/state")[2]["rssi"], -55)

        # On 3.2.4-pro: tel_sync ignores -89 dBm and answers 200.
        _, old_client = self._start("3.2.4-pro")
        old_auth = self._auth(old_client, "admin", "admin1234")
        self.assertEqual(old_client.post_form("/_sim/rssi?dbm=-89", {})[0], 200)
        self.assertEqual(old_client.post_form("/api/action?op=tel_sync", {}, old_auth)[0], 200)


class SimutFirmwareV330Tests(SimutFirmwareV326Tests):
    V310 = "3.3.0-pro"

    def test_v330_layout_is_per_account_and_rate_limit_precedes_touch(self) -> None:
        device, client = self._start("3.3.0-pro")
        admin = self._auth(client, "admin", "admin1234")
        service = self._auth(client, "servidor", "servidor1234")
        route = "/api/dash_layout"
        self.assertEqual(client.get_json(route)[0], 401)
        layout = {"layout": "info,metr/sens;40,60;metr;sens:300"}
        with mock.patch("simut_sim.time.monotonic", return_value=time.monotonic()):
            self.assertEqual(client.post_form(route, layout, service)[2], layout)
            self.assertEqual(client.post_form(route, layout, admin)[0], 429)
        self.assertEqual(client.get_json(route, admin)[2], {"layout": ""})
        self.assertEqual(client.get_json(route, service)[2], layout)
        device._rate_limits.clear()
        device._touch_until = time.monotonic() + 5
        st, hdrs, _ = client.post_form(route, layout, admin)
        self.assertEqual((st, hdrs["retry-after"]), (503, "5"))
        device._touch_until = 0
        for bad in ("info/info", "info;;tel", "info;4", "info/sens;5", "sens;;;sens:119", "info////", "a" * 193):
            device._rate_limits.clear()
            self.assertEqual(client.post_form(route, {"layout": bad}, service)[0], 400, bad)
        self.assertEqual(client.get_json(route, service)[2], layout)
        self._act(client, admin, {"type": "del", "id": 1}, {"type": "add", "name": "servidor", "perms": 1})
        replacement = device._users[1]
        assert replacement
        self.assertEqual(replacement.dashboard_layout, "")

    def test_v330_live_streams_permissions_filters_cursors_and_lifetime(self) -> None:
        device, client = self._start("3.3.0-pro")
        admin = self._auth(client, "admin", "admin1234")
        service = self._auth(client, "servidor", "servidor1234")
        route = "/api/term"
        tel = route + "?ch=tel"
        log = route + "?ch=syslog"
        self.assertEqual(client.get_json(tel)[0], 401)
        self.assertEqual(client.get_json(tel, service)[0], 403)
        self.assertEqual(client.get_json(route, admin)[0], 400)
        self.assertFalse(client.get_json(log, admin)[2]["active"])
        for bad in ({"ch": "tel", "op": "level", "lvl": "1"}, {"ch": "syslog", "op": "level"},
                    {"ch": "syslog", "op": "start", "lvl": "5"}):
            self.assertEqual(client.post_form(route, bad, admin)[0], 400)
        spec = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text())
        for ch in ("tel", "syslog"):
            st, _, response = client.post_form(route, {"op": "start", "ch": ch, "lvl": "WARN"}, admin)
            self.assertEqual(st, 200)
            build_validator(spec, "TerminalControl").validate(response)
        for _ in range(5):
            self.assertEqual(client.post_form("/api/action", {"op": "tel_sync"}, admin)[0], 200)
        self.assertEqual(client.get_json(log, admin)[2]["items"], [])
        _, _, poll = client.get_json(tel + "&since=2", admin)
        build_validator(spec, "TerminalPoll").validate(poll)
        self.assertEqual([item["seq"] for item in poll["items"]], [3, 4, 5])
        self.assertEqual((poll["next"], poll["dropped"]), (6, 1))
        self.assertEqual(client.get_json(tel + "&since=4294967295", admin)[2]["items"], [])
        device._terminals["tel"].last_poll -= 61
        self.assertFalse(client.get_json(tel, admin)[2]["active"])
        self.assertTrue(client.get_json(log, admin)[2]["active"])
        client.request("GET", "/logout", admin)
        self.assertFalse(device._terminals["syslog"].active)

    def test_v330_grants_are_versioned_and_never_include_full_admin(self) -> None:
        for ver, ceiling in (("3.2.6-pro", 8191), ("3.3.0-pro", 32767)):
            _, client = self._start(ver)
            admin = self._auth(client, "admin", "admin1234")
            for bits in (8191, 8192, 16384, 32767, 32768, 65535):
                for action in ({"type": "add", "name": "diag", "perms": bits},
                               {"type": "perm", "id": 1, "perms": bits}):
                    resp = self._act(client, admin, action, dry=True)
                    self.assertEqual(resp.get("rejected", []), [] if bits <= ceiling else ["users.perms"], (ver, action))
            if ceiling == 8191:
                for route in ("/api/dash_layout", "/api/term?ch=tel"):
                    self.assertEqual(client.request("GET", route, admin)[0], 404)


class SimutFirmwareV331Tests(SimutFirmwareV330Tests):
    V310 = "3.3.1-pro"

    def test_v331_monitor_channels_and_layout_are_versioned(self) -> None:
        for version, expected in (("3.3.0-pro", 400), (self.V310, 200)):
            device, client = self._start(version)
            admin = self._auth(client, "admin", "admin1234")
            self.assertEqual(client.post_form("/api/dash_layout", {"layout": "info/mem;40,60"}, admin)[0], expected)
            for ch in ("mem", "flash"):
                self.assertEqual(client.get_json("/api/term?ch=" + ch, admin)[0], expected)
                self.assertEqual(client.post_form("/api/term", {"ch": ch, "op": "start"}, admin)[0], expected)
            for invalid in ("flash", "info/disp/mett", "info/disp/metr/sens/sys/tel/mem", "mem/mem"):
                device._rate_limits.clear()
                self.assertEqual(client.post_form("/api/dash_layout", {"layout": invalid}, admin)[0], 400)

    def test_v331_capture_windows_and_summaries(self) -> None:
        device, client = self._start(self.V310)
        admin = self._auth(client, "admin", "admin1234")
        service = self._auth(client, "servidor", "servidor1234")
        doc = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text())
        poll = build_validator(doc, "TerminalPoll")
        control = build_validator(doc, "TerminalControl")
        for ch in ("mem", "flash"):
            url = "/api/term?ch=" + ch
            self.assertEqual(client.get_json(url, service)[0], 403)
            self.assertEqual(client.post_form(url, {"op": "level", "lvl": "1"}, admin)[0], 400)
            with mock.patch("simut_sim.time.monotonic", return_value=time.monotonic()) as clock:
                def command(op: str, path: str = url) -> dict[str, Any]:
                    status, _, result = client.post_form(path, {"op": op}, admin)
                    self.assertEqual(status, 200)
                    control.validate(result)
                    return result
                self.assertEqual(command("start")["next"], 2)
                data = client.get_json(url, admin)[2]
                poll.validate(data)
                self.assertEqual(len(data["items"]), 1)
                self.assertIn("sum", data)
                self.assertIn("sram" if ch == "mem" else "hm", data)
                clock.return_value += 40
                self.assertEqual(len(client.get_json(url + "&since=1", admin)[2]["items"]), 40)
                clock.return_value += 25
                data = client.get_json(url, admin)[2]
                poll.validate(data)
                self.assertEqual((len(data["items"]), data["dropped"], data["next"]), (60, 6, 67))
                self.assertEqual(command("clear")["next"], 67)
                empty = client.get_json(url, admin)[2]
                poll.validate(empty)
                self.assertEqual(empty["items"], [])
                self.assertFalse(any(empty["sum"].values()))
                self.assertEqual(empty.get("hm", []), [])
                self.assertFalse(command("stop")["active"])
                self.assertEqual(command("start")["next"], 2)
                clock.return_value += 61
                idle = client.get_json(url, admin)[2]
                poll.validate(idle)
                self.assertFalse(idle["active"])
                self.assertNotIn("sum", idle)


if __name__ == "__main__":
    unittest.main()
