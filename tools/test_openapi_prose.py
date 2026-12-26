#!/usr/bin/env python3
"""Tests for the sentences of openapi/ that state what the board does and that no rule of the validator derives.

The password-change barrier of the firmware lets seven /api/ routes through, by exact equality (3.0.4-pro), and it
only judges a request that carries a live session token: a Cookie header with SIMUTSESS=<token> or, with no Cookie
header at all, Authorization: Bearer <token> (WebManager_Auth.cpp, sessionTokenHeader( ) and the session check). The validator checks the 409 body that the operations document, not the
sentences around it, so a text that lists four routes, or that says "any Cookie or Authorization", stayed wrong without
any gate noticing. These tests hold the three places that say it (the barrier response and login_chpass in the contract,
and the README) to the firmware's list and to the credential that counts.

The same goes for two more sentences of the contract that the validator cannot derive: what GET /logout answers to each
combination of Cookie and Authorization, and since which firmware GET /api/login_init sends `name` and `serial`.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "openapi"))

import validate_openapi as vo  # noqa: E402

# Written out from the firmware (3.0.4-pro), not read from the validator: the validator's own list (four routes) is
# what these tests judge against it.
FIRMWARE_EXEMPT_ROUTES = (
    "/api/force_chpass",
    "/api/logout",
    "/api/login",
    "/api/login_init",
    "/api/lang",
    "/api/logcodes",
    "/api/perms",
)


def load_spec() -> dict[str, Any]:
    doc: Any = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    return doc


def barrier_response_text() -> str:
    return str(load_spec()["components"]["responses"]["PasswordChangeRequired"]["description"])


def login_chpass_text() -> str:
    return str(load_spec()["paths"]["/api/login_chpass"]["post"]["description"])


def readme_barrier_item() -> str:
    """The README line that explains the 409 of the barrier (an item of "Cuidados essenciais")."""
    lines = (ROOT / "openapi" / "README.md").read_text(encoding="utf-8").splitlines()
    items = [line for line in lines if line.startswith("6. ") and "Password change required" in line]
    assert len(items) == 1, f"expected one README item on the 409 of the barrier, found {len(items)}"
    return items[0]


class ExemptRoutesTests(unittest.TestCase):
    def test_the_barrier_response_names_the_seven_routes_the_firmware_exempts(self) -> None:
        text = barrier_response_text()
        missing = [route for route in FIRMWARE_EXEMPT_ROUTES if f"`{route}`" not in text]
        self.assertEqual(missing, [], "o texto da resposta 409 omite rotas isentas do firmware")

    def test_the_readme_names_the_seven_routes_the_firmware_exempts(self) -> None:
        text = readme_barrier_item()
        missing = [route for route in FIRMWARE_EXEMPT_ROUTES if f"`{route}`" not in text]
        self.assertEqual(missing, [], "o item 6 do README omite rotas isentas do firmware")

    def test_the_validator_exempts_the_routes_of_the_contract_that_the_firmware_exempts(self) -> None:
        # The validator demands the 409 of every /api/* operation but the exempt ones: its list must be exactly the
        # firmware's, restricted to the paths the contract documents (lang, logcodes and /api/logout are not paths here).
        documented = {route for route in FIRMWARE_EXEMPT_ROUTES if route in load_spec()["paths"]}
        self.assertEqual(documented, set(vo.PASSWORD_BARRIER_EXEMPT))


class CredentialThatCountsTests(unittest.TestCase):
    """What makes the barrier answer 409 to login_chpass is a live session token, not any Cookie or Authorization."""

    def assert_names_the_credential(self, text: str, where: str) -> None:
        for needle in ("SIMUTSESS", "Bearer"):
            self.assertIn(needle, text, f"{where} não diz que o que conta é o token de sessão ({needle} ausente)")

    def test_login_chpass_names_the_session_token_that_triggers_the_409(self) -> None:
        self.assert_names_the_credential(login_chpass_text(), "a descrição de login_chpass")

    def test_the_readme_names_the_session_token_that_triggers_the_409(self) -> None:
        self.assert_names_the_credential(readme_barrier_item(), "o item 6 do README")

    def test_no_text_says_that_any_cookie_or_authorization_triggers_it(self) -> None:
        # A Cookie without the token, or an Authorization that is not a Bearer one (or that a Cookie header hides), is no session.
        for where, text in (("o item 6 do README", readme_barrier_item()), ("login_chpass", login_chpass_text())):
            for imprecise in ("levar `Cookie` ou `Authorization`", "`Cookie` nem `Authorization`"):
                self.assertNotIn(imprecise, text, where)


def readme_logout_row() -> str:
    """The row of the README's route matrix for GET /logout."""
    lines = (ROOT / "openapi" / "README.md").read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith("| `GET /logout`")]
    assert len(rows) == 1, f"expected one README row for GET /logout, found {len(rows)}"
    return rows[0]


class LogoutAnswerTests(unittest.TestCase):
    """What GET /logout answers depends on two headers and on nothing else.

    handleLogout( ) in WebManager_Auth.cpp (3.0.4-pro): byBearer = !hasHeader("Cookie") && hasHeader("Authorization").
    byBearer answers 204, with no Set-Cookie and no Location, whatever the scheme of the Authorization and whether or not its
    token has a live session. Every other case (a Cookie, or neither header) answers 302 to /login with a Set-Cookie that
    expires SIMUTSESS. hasHeader( ) is false for an empty value (HTTPServer.cpp of the framework WebServer), so an
    empty header counts as absent. The contract said that 204 was for `Authorization: Bearer` and 302 for `Cookie`: it left out
    an Authorization of another scheme (a 204 that ends no session) and the request with neither header (a 302).
    """

    @staticmethod
    def operation() -> dict[str, Any]:
        op = load_spec()["paths"]["/logout"]["get"]
        assert isinstance(op, dict)
        return op

    def test_the_operation_says_that_any_authorization_without_a_cookie_gets_the_204(self) -> None:
        self.assertIn("qualquer `Authorization` sem `Cookie`", str(self.operation()["description"]))

    def test_the_operation_says_that_a_cookie_or_neither_header_gets_the_302(self) -> None:
        text = str(self.operation()["description"])
        for needle in ("`302`", "`Cookie`", "nenhum dos dois cabeçalhos"):
            self.assertIn(needle, text)

    def test_the_204_and_302_answers_state_the_condition_of_each(self) -> None:
        responses = self.operation()["responses"]
        self.assertIn("qualquer esquema", str(responses["204"]["description"]))
        self.assertIn("nenhum dos dois cabeçalhos", str(responses["302"]["description"]))

    def test_the_status_is_not_presented_as_proof_that_a_session_ended(self) -> None:
        # The board answers the same with or without a live session behind the credential: only the token ends one.
        for where, text in (
            ("a descrição da operação", str(self.operation()["description"])),
            ("o 204", str(self.operation()["responses"]["204"]["description"])),
            ("o 302", str(self.operation()["responses"]["302"]["description"])),
        ):
            self.assertIn("sessão viva", text, f"{where} não diz que só o token de uma sessão viva encerra a sessão")

    def test_no_text_ties_the_204_to_a_bearer_token_or_the_302_to_a_cookie_alone(self) -> None:
        responses = self.operation()["responses"]
        for where, text, imprecise in (
            ("a descrição da operação", str(self.operation()["description"]), "quando chamado com `Authorization: Bearer` sem `Cookie`"),
            ("a descrição da operação", str(self.operation()["description"]), "quando chamado com `Cookie`."),
            ("o 204", str(responses["204"]["description"]), "(via `Authorization: Bearer` sem cookie)"),
            ("o 302", str(responses["302"]["description"]), "Sessão encerrada (via cookie)"),
            ("a linha do README", readme_logout_row(), "`204` com `Bearer` (sem cookie)"),
        ):
            self.assertNotIn(imprecise, text, where)

    def test_the_302_set_cookie_header_says_that_it_expires_the_cookie(self) -> None:
        # WebManager_Auth.cpp: SIMUTSESS=0; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Strict
        header = self.operation()["responses"]["302"]["headers"]["Set-Cookie"]
        self.assertIn("Expires=Thu, 01 Jan 1970 00:00:00 GMT", str(header.get("description", "")))

    def test_the_readme_row_says_the_same_as_the_contract(self) -> None:
        row = readme_logout_row()
        for needle in ("qualquer `Authorization`", "nenhum dos dois"):
            self.assertIn(needle, row)


class LoginInitNameAndSerialTests(unittest.TestCase):
    """GET /api/login_init sends `name` and `serial` on every supported firmware.

    The supported range starts at v3.0.4-pro (README, "Escopo de suporte"), which answers
    {"nonce","locked","lockSec","name","serial"} every time, so both keys are required. The notes used to keep them out
    of `required` because firmware older than v2.16.4-pro did not send them; that firmware is not supported.
    """

    FIELDS = ("name", "serial")

    @staticmethod
    def schema() -> dict[str, Any]:
        schema = load_spec()["components"]["schemas"]["LoginInitResponse"]
        assert isinstance(schema, dict)
        return schema

    def description(self, field: str) -> str:
        return str(self.schema()["properties"][field]["description"])

    def test_the_fields_are_required_because_every_supported_firmware_sends_them(self) -> None:
        self.assertEqual(set(self.schema()["required"]) & set(self.FIELDS), set(self.FIELDS))

    def test_the_notes_do_not_mention_unsupported_firmware(self) -> None:
        for field in self.FIELDS:
            text = self.description(field)
            self.assertNotIn("v2.", text, field)
            self.assertNotIn("fora de `required`", text, field)
            self.assertNotIn("opcional em firmwares recentes", text, field)


class ManualContractCountsTests(unittest.TestCase):
    def test_manual_states_the_current_operation_and_schema_counts(self) -> None:
        doc = load_spec()
        ops = sum(1 for _ in vo.iter_operations(doc))
        schemas = len(doc["components"]["schemas"])
        manual = (ROOT / "docs" / "MANUAL.md").read_text(encoding="utf-8")
        self.assertRegex(
            manual,
            rf"\b{ops} operações\b[^\n]*\b{schemas} schemas\b",
            f"docs/MANUAL.md must match openapi/simut-api.yaml ({ops} operações, {schemas} schemas)",
        )


class V324ProseTests(unittest.TestCase):
    """Prose changes introduced by firmware v3.2.4-pro that the schema validator does not derive."""

    @staticmethod
    def commit_all_503() -> dict[str, Any]:
        resp = load_spec()["paths"]["/api/commit_all"]["post"]["responses"]["503"]
        assert isinstance(resp, dict)
        return resp

    def test_info_mentions_v324_pro(self) -> None:
        self.assertIn("v3.2.4-pro", str(load_spec()["info"]["description"]))

    def test_commit_all_503_documents_updating_trial_hold_and_no_memory_scope(self) -> None:
        resp = self.commit_all_503()
        desc = str(resp["description"])
        for needle in ("v3.2.4-pro", "60", "Updating — try again shortly.", "no memory"):
            self.assertIn(needle, desc)
        examples = resp["content"]["application/json"]["examples"]
        self.assertIn("updating", examples)
        self.assertEqual(examples["updating"]["value"], {"error": "Updating — try again shortly."})
        self.assertIn("60", str(resp["headers"]["Retry-After"]["description"]))

    def test_calib_description_notes_v324_commit_all_calib_csv_sync(self) -> None:
        desc = str(load_spec()["paths"]["/api/calib"]["post"]["description"])
        self.assertIn("v3.2.4-pro", desc)
        self.assertIn("/calib.csv", desc)
        self.assertIn("commit_all", desc)

    def test_openapi_readme_documents_v324_pro(self) -> None:
        readme = (ROOT / "openapi" / "README.md").read_text(encoding="utf-8")
        self.assertIn("v3.2.4-pro", readme)
        self.assertIn("Updating — try again shortly.", readme)


class V326ProseTests(unittest.TestCase):
    """Prose changes introduced by firmware v3.2.5-pro and v3.2.6-pro that the schema validator does not derive."""

    def test_info_mentions_v325_and_v326_pro(self) -> None:
        desc = str(load_spec()["info"]["description"])
        self.assertIn("v3.2.5-pro", desc)
        self.assertIn("v3.2.6-pro", desc)
        self.assertIn("tot", desc)

    def test_status_documents_sensor_query_and_mcu_temp(self) -> None:
        spec = load_spec()
        status_get = spec["paths"]["/api/status"]["get"]
        self.assertIn("?sensor=", str(status_get["description"]))
        self.assertIn("v3.2.5-pro", str(status_get["description"]))
        self.assertIn("mcut", spec["components"]["schemas"]["StatusResponse"]["properties"]["sys"]["properties"])
        self.assertIn("tmn", spec["components"]["schemas"]["StatusResponse"]["properties"]["metr"]["properties"])
        self.assertIn("tmx", spec["components"]["schemas"]["StatusResponse"]["properties"]["metr"]["properties"])

    def test_action_503_documents_low_rssi_without_retry_after(self) -> None:
        resp = load_spec()["paths"]["/api/action"]["post"]["responses"]["503"]
        desc = str(resp["description"])
        for needle in ("v3.2.5-pro", "low_rssi", "-88 dBm"):
            self.assertIn(needle, desc)
        self.assertIn("lowRssi", resp["content"]["application/json"]["examples"])
        self.assertEqual(
            resp["content"]["application/json"]["examples"]["lowRssi"]["value"],
            {"ok": False, "error": "low_rssi", "rssi": -92, "min": -88},
        )
        self.assertIn("low_rssi", str(resp["headers"]["Retry-After"]["description"]))

    def test_openapi_readme_documents_v326_pro(self) -> None:
        readme = (ROOT / "openapi" / "README.md").read_text(encoding="utf-8")
        for needle in ("v3.2.6-pro", "v3.2.5-pro", "low_rssi", "mcut", "?sensor="):
            self.assertIn(needle, readme)


if __name__ == "__main__":
    unittest.main()
