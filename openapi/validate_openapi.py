#!/usr/bin/env python3
"""Local validator for openapi/simut-api.yaml.

Checks the OpenAPI 3.1 structure, every internal $ref, every JSON Schema 2020-12 node (components and
inline) and a set of positive/negative payload samples.

Every check is a *rule* with a stable id (see RULES) and reports findings instead of stopping at the first
one. tools/check_openapi_mutants.py keeps spec mutants for every rule and requires that exactly the rules
named for a mutant fire, so a rule that stops biting, or that another rule shadows, fails that gate instead
of passing silently.
"""

from __future__ import annotations

import copy
import difflib
import json
import re
import sys
from collections.abc import Callable, Hashable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, ValidationError, validators
from jsonschema.exceptions import SchemaError

HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}

# Fields of the OpenAPI 3.1 objects whose keys are checked, by kind. A key outside the list is almost always a
# typo ("requestBdy", "gett") that makes what it carries vanish without a word; "x-*" extensions are valid in
# every one of them. A node that is a Reference Object ($ref) may only carry the REFERENCE_FIELDS.
_PARAMETER_FIELDS = frozenset(
    {"name", "in", "description", "required", "deprecated", "allowEmptyValue", "style", "explode", "allowReserved",
     "schema", "example", "examples", "content"}
)
OBJECT_FIELDS: dict[str, frozenset[str]] = {
    "root": frozenset(
        {"openapi", "info", "jsonSchemaDialect", "servers", "paths", "webhooks", "components", "security", "tags",
         "externalDocs"}
    ),
    "path_item": frozenset(HTTP_METHODS | {"parameters", "summary", "description", "servers", "$ref"}),
    "operation": frozenset(
        {"tags", "summary", "description", "externalDocs", "operationId", "parameters", "requestBody", "responses",
         "callbacks", "deprecated", "security", "servers"}
    ),
    "parameter": _PARAMETER_FIELDS,
    "request_body": frozenset({"description", "content", "required"}),
    "response": frozenset({"description", "headers", "content", "links"}),
    "media_type": frozenset({"schema", "example", "examples", "encoding"}),
    "header": _PARAMETER_FIELDS - {"name", "in"},
}
OBJECT_LABELS = {
    "root": "raiz do documento",
    "path_item": "Path Item",
    "operation": "Operation",
    "parameter": "Parameter",
    "request_body": "RequestBody",
    "response": "Response",
    "media_type": "MediaType",
    "header": "Header",
}
REFERENCE_FIELDS = frozenset({"$ref", "summary", "description"})
PARAMETER_LOCATIONS = ("path", "query", "header", "cookie")

# Keywords of a Schema Object: the vocabularies of JSON Schema 2020-12 (core, applicator, unevaluated, validation,
# format-annotation, content, meta-data) plus what the OAS 3.1 adds (discriminator, xml, externalDocs, example);
# "x-*" extensions are accepted as well. A keyword outside the list is almost always a typo ("requird",
# "maxLenght"): jsonschema ignores an unknown keyword, so the restriction it was meant to state vanishes without a
# word, and a leftover of OAS 3.0 such as "nullable" never constrains anything in 3.1.
SCHEMA_KEYWORDS = frozenset(
    {
        "$schema", "$id", "$ref", "$anchor", "$dynamicRef", "$dynamicAnchor", "$vocabulary", "$comment", "$defs",
        "prefixItems", "items", "contains", "additionalProperties", "properties", "patternProperties",
        "dependentSchemas", "propertyNames", "if", "then", "else", "allOf", "anyOf", "oneOf", "not",
        "unevaluatedItems", "unevaluatedProperties",
        "type", "const", "enum", "multipleOf", "maximum", "exclusiveMaximum", "minimum", "exclusiveMinimum",
        "maxLength", "minLength", "pattern", "maxItems", "minItems", "uniqueItems", "maxContains", "minContains",
        "maxProperties", "minProperties", "required", "dependentRequired",
        "format", "contentEncoding", "contentMediaType", "contentSchema",
        "title", "description", "default", "deprecated", "readOnly", "writeOnly", "examples",
        "discriminator", "xml", "externalDocs", "example",
    }
)  # fmt: skip
# Where a keyword holds a schema (a subschema), a list of them, or a map from a name to a schema. Everything else
# (enum, const, default, examples, required, discriminator, ...) holds data, and what is inside is not a keyword.
_SCHEMA_VALUED = frozenset(
    {"items", "contains", "additionalProperties", "propertyNames", "if", "then", "else", "not", "unevaluatedItems",
     "unevaluatedProperties", "contentSchema"}
)
_SCHEMA_LISTED = frozenset({"prefixItems", "allOf", "anyOf", "oneOf"})
_SCHEMA_MAPPED = frozenset({"properties", "patternProperties", "dependentSchemas", "$defs"})

SCHEMA_REF_PREFIX = "#/components/schemas/"
RESPONSE_REF_PREFIX = "#/components/responses/"

# Operations the contract must keep (section, name, method). Written out on purpose instead of derived from
# the spec: a derived list would shrink together with the spec, and deleting a whole path would go unnoticed.
# tools/check_openapi_mutants.py derives one deletion mutant per operation from the spec itself, so an
# operation that exists in the spec but is missing here makes that gate fail.
EXPECTED_OPERATIONS: tuple[tuple[str, str, str], ...] = (
    ("paths", "/api/login_init", "get"),
    ("paths", "/api/login", "post"),
    ("paths", "/logout", "get"),
    ("paths", "/api/perms", "get"),
    ("paths", "/api/force_chpass", "post"),
    ("paths", "/api/login_chpass", "post"),
    ("paths", "/api/sec_status", "get"),
    ("paths", "/api/users", "get"),
    ("paths", "/api/dash_layout", "get"),
    ("paths", "/api/dash_layout", "post"),
    ("paths", "/api/term", "get"),
    ("paths", "/api/term", "post"),
    ("paths", "/api/status", "get"),
    ("paths", "/api/config", "get"),
    ("paths", "/api/sensors", "get"),
    ("paths", "/api/alarms", "get"),
    ("paths", "/api/commit_all", "post"),
    ("paths", "/api/action", "post"),
    ("paths", "/api/calib", "get"),
    ("paths", "/api/calib", "post"),
    ("webhooks", "alarmLineEvent", "post"),
)

# What each operation answers: {status: {response header: required}}. A removed status, a removed header or a
# header that stops being required changes what a client may rely on (the 409 of commit_all, the 429 of /api/calib,
# the Retry-After of the 429 of login_init were each deleted in a mutation that passed every other rule), so each is
# written out here, from the firmware (WebManager_*.cpp, 3.0.4-pro) and not derived from the spec. `required` is the
# Header Object's own flag (OAS: false when absent): true only for what the firmware sends every time. The two 503
# of commit_all and /api/action have two causes and Retry-After comes with one of them, so it is not required there.
# tools/check_openapi_mutants.py deletes every status and header the spec documents, and flips every required, so an
# answer documented in the spec and missing here makes that gate fail. Extra statuses in the spec are allowed.
EXPECTED_RESPONSES: dict[tuple[str, str, str], dict[str, dict[str, bool]]] = {
    ("paths", "/api/login_init", "get"): {"200": {}, "429": {"Retry-After": True}},
    ("paths", "/api/login", "post"): {"200": {"Set-Cookie": True}, "400": {}, "401": {}, "403": {}},
    ("paths", "/logout", "get"): {"204": {}, "302": {"Location": True, "Set-Cookie": True}},
    ("paths", "/api/perms", "get"): {"200": {}, "401": {}},
    ("paths", "/api/force_chpass", "post"): {"200": {}, "400": {}, "403": {}, "500": {}, "503": {"Retry-After": True}},
    ("paths", "/api/login_chpass", "post"): {"200": {}, "400": {}, "401": {}, "403": {}, "409": {}, "500": {}},
    ("paths", "/api/sec_status", "get"): {"200": {}, "401": {}, "403": {}, "409": {}},
    ("paths", "/api/users", "get"): {"200": {}, "401": {}, "403": {}, "409": {}},
    ("paths", "/api/dash_layout", "get"): {"200": {}, "401": {}, "403": {}, "409": {}},
    ("paths", "/api/dash_layout", "post"): {
        "200": {}, "400": {}, "401": {}, "403": {}, "409": {}, "429": {}, "500": {}, "503": {"Retry-After": True},
    },
    ("paths", "/api/term", "get"): {"200": {}, "400": {}, "401": {}, "403": {}, "409": {}, "503": {}},
    ("paths", "/api/term", "post"): {"200": {}, "400": {}, "401": {}, "403": {}, "409": {}, "503": {}},
    ("paths", "/api/status", "get"): {"200": {}, "400": {}, "401": {}, "403": {}, "404": {}, "409": {}},
    ("paths", "/api/config", "get"): {"200": {}, "401": {}, "403": {}, "409": {}},
    ("paths", "/api/sensors", "get"): {"200": {}, "403": {}, "409": {}},
    ("paths", "/api/alarms", "get"): {"200": {}, "401": {}, "403": {}, "409": {}},
    ("paths", "/api/commit_all", "post"): {
        "200": {}, "400": {}, "401": {}, "403": {}, "409": {}, "500": {}, "503": {"Retry-After": False},
    },
    ("paths", "/api/action", "post"): {
        "200": {}, "202": {}, "400": {}, "401": {}, "403": {}, "404": {}, "409": {}, "422": {}, "500": {},
        "501": {}, "503": {"Retry-After": False},
    },
    ("paths", "/api/calib", "get"): {"200": {}, "403": {}, "409": {}},
    ("paths", "/api/calib", "post"): {
        "200": {}, "400": {}, "403": {}, "409": {}, "413": {}, "429": {"Retry-After": True}, "500": {}, "503": {},
    },
    ("webhooks", "alarmLineEvent", "post"): {"200": {}},
}  # fmt: skip

# The /api/* routes the forced-password-change barrier of firmware 3.0.4-pro lets through, among the ones this
# contract documents (lang and logcodes are outside the contract, and logout is the page route "/logout", which the
# barrier does not read: it reads /api/ only). Every other /api/* operation answers 409 with the barrier's body before
# its handler runs, so the contract must document that answer for it. Written out, not read from the spec.
PASSWORD_BARRIER_EXEMPT = frozenset({"/api/login_init", "/api/login", "/api/perms", "/api/force_chpass"})
PASSWORD_BARRIER_BODY = {"error": "Password change required", "next": "/api/force_chpass"}


@dataclass(frozen=True)
class RequestBodyOf:
    """A sample target that is no named schema: the schema an operation declares inline for its request body.

    The `user` of the login, the `user` of login_chpass and the `_payload` of commit_all carry a limit in bytes
    (`x-max-bytes`) but sit inline under paths, with no name in components/schemas, so build_validator( ) cannot reach
    them and a limit deleted or changed there passed every sample. A sample aimed at one of them says which operation.
    """

    path: str
    method: str = "post"
    media: str = "application/x-www-form-urlencoded"

    def __str__(self) -> str:
        return f"{self.method.upper()} {self.path} ({self.media})"


@dataclass(frozen=True)
class ResponseBodyOf:
    """A sample target that is no named schema: the schema an operation declares for the body of one of its responses.

    A sample on a named schema proves the schema and nothing about the operation that cites it: pointing the response at
    another schema, a looser one, left every sample green. A sample aimed at the response says which operation and status.
    """

    path: str
    status: str
    method: str = "post"
    media: str = "application/json"

    def __str__(self) -> str:
        return f"{self.method.upper()} {self.path} -> {self.status} ({self.media})"


@dataclass(frozen=True)
class ParameterOf:
    """A sample target for an operation's parameter schema (query, path, header, or cookie)."""

    path: str
    name: str
    method: str = "post"
    location: str = "query"

    def __str__(self) -> str:
        return f"{self.method.upper()} {self.path} param {self.location}:{self.name}"


# A sample is aimed at the name of a schema in components/schemas, at the request body or response body of an
# operation, or at one of its parameter schemas.
SampleTarget = str | RequestBodyOf | ResponseBodyOf | ParameterOf

LOGIN_BODY = RequestBodyOf("/api/login")
LOGIN_CHPASS_BODY = RequestBodyOf("/api/login_chpass")
COMMIT_ALL_BODY = RequestBodyOf("/api/commit_all")
COMMIT_ALL_FORBIDDEN = ResponseBodyOf("/api/commit_all", "403")
ACTION_SLOT_PARAM = ParameterOf("/api/action", "slot", method="post", location="query")
STATUS_SENSOR_PARAM = ParameterOf("/api/status", "sensor", method="get", location="query")
ACTION_UNAVAILABLE = ResponseBodyOf("/api/action", "503")

_SHA256_HEX = "0123456789abcdef" * 4  # 64 hex digits: what `pass`, `oldpass` and `newpass` carry over HTTP


# The body of the 403 of a device whose licence is not active (firmware 3.0.4-pro): the verdict says why, here one of
# the seven the contract lists.
LICENSE_LOCKED_BODY = {"error": "License required", "licensed": False, "verdict": "WRONG_BOARD"}

# What GET /api/config answers on each firmware, built from the fields the contract describes and not captured from a board.
# v3.1.0-pro sends log_n (6, the factory value) and the stored t_port, which is 0 when the transport's own port is meant
# (the factory value), never the port resolved at connection time; v3.0.4-pro sends no log_n, and its t_port was 1..65535
# with 80 as the factory value. Fields of the real body that the contract leaves open (the telemetry destination, h_int) are
# not listed: ConfigResponse accepts them. The negative samples of log_n and t_port below start from the v3.1.0-pro body, so
# each differs from a valid one by that one field.
CONFIG_V310_BODY: dict[str, Any] = {
    "name": "simut",
    "tz": -3,
    "log": True,
    "log_n": 6,
    "res": 12,
    "s_int": 2000,
    "t_transport": 0,
    "t_sec": False,
    "t_cert": False,
    "t_port": 0,
    "ntp_enabled": True,
    "now_epoch": 1790164800,
    "pin_min": 4,
    "pin_max": 8,
    "pin_kb": 3,
    "pin_alpha": 0,
    "t_key": "simu***",
    "serial": "6A73539D612923CA",
    "sensors": [{"hwid": "STM0009", "active": True, "hum": False, "press": False, "dec": [2, 1, 1]}],
}
CONFIG_V304_BODY: dict[str, Any] = {**{k: v for k, v in CONFIG_V310_BODY.items() if k != "log_n"}, "t_port": 80}

# The answers of the board that have one fixed shape and that the contract closes (additionalProperties: false): the
# schema, the body the board sends and, for each property that is a constant of the firmware, a value it never sends.
# Every field of these bodies is required. A row gives POSITIVE_CASES its body and NEGATIVE_CASES, through
# _closed_answer_negatives( ), one sample per restriction the schema states, each differing from the real body by that
# one change: an extra property, a field missing, a constant with another value. Removing a restriction from the spec then
# lets the sample that states it through, and the rule of its kind reports it (negative_closed_shapes,
# negative_required_fields, negative_const_values). tools/check_openapi_mutants.py removes each restriction of each row
# (ANSWER_SHAPES there) to prove it. The sources: WebManager_Auth.cpp (the 409 of the barrier), the licence
# check of the firmware (the 403 of a locked device), WebManager_Core.cpp/WebManager_Send.cpp (the 403 and {"ok":true}), WebManager_Calib.cpp and
# sensors/ScanResultJson.h (the bodies of /api/action). `next` of the barrier and `ok` of OkTrueResponse keep their own
# samples below, and so no wrong constant is listed for them here.
CLOSED_ANSWERS: tuple[tuple[str, dict[str, Any], dict[str, Any]], ...] = (
    ("PasswordChangeRequiredError", PASSWORD_BARRIER_BODY, {"error": "password change required"}),
    ("PermissionDeniedError", {"error": "Forbidden"}, {"error": "Denied"}),
    ("LicenseRequiredError", LICENSE_LOCKED_BODY, {"error": "Forbidden", "licensed": True}),
    ("SectionForbiddenError", {"error": "Forbidden", "section": "net"}, {"error": "Denied"}),
    ("OkTrueResponse", {"ok": True}, {}),
    ("ActionBusyResponse", {"busy": True}, {"busy": False}),
    (
        "ScanProgressResponse",
        {"scanning": True, "step": 3, "total": 16, "pin": 2, "bus": "GPIO", "found": 1},
        {"scanning": False},
    ),
    (
        "ScanResultsResponse",
        {"scanning": False, "found": [{"pin": 255, "type": 5, "rom": "", "name": "BMP280", "sda": 4, "scl": 5}]},
        {"scanning": True},
    ),
    ("SensorAcceptResponse", {"ok": True, "epoch_moved": False}, {"ok": False}),
    ("LowRssiError", {"ok": False, "error": "low_rssi", "rssi": -92, "min": -88}, {"ok": True, "error": "unavailable"}),
)

SENSOR_DETAIL_BODY: dict[str, Any] = {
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
            "cm": "lin",
            "pts": [[20.0, 20.5]],
        },
        {
            "k": "hum",
            "i18n": "ch_hum",
            "u": "%",
            "dec": 1,
            "val": None,
            "raw": None,
            "min": 20.0,
            "max": 80.0,
            "off": 0.0,
            "cm": "none",
            "pts": [],
        },
    ],
}


def _closed_answer_negatives() -> list[tuple[str, SampleTarget, Any, str]]:
    """The negative samples of CLOSED_ANSWERS: per row, an extra property, each field missing, each constant changed."""
    cases: list[tuple[str, SampleTarget, Any, str]] = []
    for schema, body, wrong_constants in CLOSED_ANSWERS:
        cases.append(("closed_shapes", schema, {**body, "unexpected": 1}, f"propriedade a mais em {schema}"))
        for field in body:
            cases.append(
                ("required_fields", schema, {k: v for k, v in body.items() if k != field}, f"{field} ausente de {schema}")
            )
        for field, wrong in wrong_constants.items():
            cases.append(("const_values", schema, {**body, field: wrong}, f"{field} de {schema} com {wrong!r}"))
    return cases


def _commit_payload_of_bytes(size: int) -> str:
    """A commit_all `_payload` of exactly `size` UTF-8 bytes: the JSON of one accented device name, padded with spaces.

    The "ç" is two bytes and one character, so the text has one character fewer than it has bytes: at 6144 bytes it is
    under maxLength (characters) and sits on the limit of x-max-bytes, at 6145 it is still under maxLength and one byte
    over the limit. The firmware compares String::length( ), which counts bytes, with 6144 (WebManager_Commit.cpp).
    """
    text = '{"sys":{"name":"ç"}}'
    return text + " " * (size - len(text.encode("utf-8")))


SENSORS_16_BODY: dict[str, Any] = {
    "nslot": 16,
    "npin": 4,
    "gmax": 15,
    "types": [{"t": 1, "n": "DS18B20", "nv": 1, "ch": 1, "sn": True, "pins": ["1-Wire"]}],
    "slots": [
        {
            "i": i,
            "a": i == 0,
            "t": 1 if i == 0 else 0,
            "p": [0, 255, 255, 255] if i == 0 else [255, 255, 255, 255],
            "rom": "28FF641E8016034A" if i == 0 else "",
            "hwId": "STM0009" if i == 0 else "",
            "name": "Câmara 1" if i == 0 else "",
            "al": i == 0,
            "lim": {"temp": [2.0, 8.0]},
            "dec": {"temp": 2, "hum": 1, "press": 1},
        }
        for i in range(16)
    ],
}

SENSORS_11_BODY: dict[str, Any] = {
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
            "name": "Sala" if i == 1 else "",
            "al": i == 1,
            "lim": {"temp": [0.0, 10.0], "hum": [20.0, 80.0]},
            "dec": {"temp": 1, "hum": 0, "press": 0},
        }
        for i in range(11)
    ],
}


# (target, sample): the sample is valid for the firmware and the target must accept it.
TERMINAL_POLL = ResponseBodyOf("/api/term", "200", "get")
FLASH_POLL = {
    "active": True, "next": 2, "dropped": 0, "fso": 1048576, "fss": 1048576, "hm": [[0, 1], [255, 255]],
    "sum": {"er": 256, "pr": 0, "eb": 1048576, "pb": 0, "mu": 2000, "ov": 1, "ex": 0, "mt": 1, "mo": 1, "mf": 1048576},
    "items": [],
}
MEMORY_POLL = {
    "active": True, "next": 2, "dropped": 0, "sram": 270336, "stat": 139264, "htot": 131072,
    "sum": {"pk": 65536, "ml": 49152, "mf": 250, "fl": 0, "pt": 1, "pc": 0}, "items": [],
}
HTTP_ITEM = {
    "seq": 1, "ep": 0, "up": 10, "line": "DATA", "tr": "HTTPS", "ok": False, "st": -1, "ms": 50,
    "plen": 2, "tgt": "example.invalid", "hdr": "", "pay": "[]",
}

BLOCKED_READING = {
    "slot": 1, "gpio": 2, "id": "DHT", "name": "Sala", "type": "DHT22", "ch": 2, "pc": 1,
    "pr": "Data", "dec": [1, 1, 1], "val": "--", "cb": 1,
}
BLOCKED_CALIB_SENSOR = {
    "slot": 1, "gpio": 2, "rom": "0000000000000000", "hwId": "DHT", "name": "Sala", "blocked": True,
    "hasHum": True, "hasPress": False, "tempRead": None, "tempOffset": 0, "humRead": None, "humOffset": 0,
    "pressRead": None, "pressOffset": 0, "channels": [
        {"ch": 0, "key": "temp", "unit": "°C", "dec": 1, "label": "ch_temp", "read": None, "raw": None,
         "offset": 0, "min": -327.68, "max": 327.66, "mode": "lin", "pts": []},
    ],
}

POSITIVE_CASES: list[tuple[SampleTarget, Any]] = [
    (
        "LoginInitResponse",
        {"nonce": "a" * 32, "locked": False, "lockSec": 0, "name": "simut", "serial": "6A73539D612923CA"},
    ),
    ("LoginSuccessResponse", {"ok": True, "redirect": "/force_chpass"}),
    ("UserAccount", {"id": 3, "name": "joao", "perms": 6144, "pin": True}),
    ("SensorsResponse", SENSORS_16_BODY),
    ("SensorsResponse", SENSORS_11_BODY),
    (
        "AlarmsResponse",
        {
            "sensors": [
                {
                    "idx": 0,
                    "name": "Geladeira",
                    "type": "DS18B20",
                    "gpio": 2,
                    "has_hum": False,
                    "tmin": 2.0,
                    "tmax": 8.0,
                    "hmin": 20.0,
                    "hmax": 80.0,
                    "active": True,
                    "lim": {"temp": [2.0, 8.0]},
                    "maint": 0,
                }
            ],
            "sounds": {"mute": False, "volume": 70},
        },
    ),
    (
        "StatusResponse",
        {
            "sys": {
                "name": "simut",
                "ver": "3.0.4-pro",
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
                "slot": "B",
                "trial": 0,
                "reverted": "",
            },
            "metr": {"so": 10, "se": 0},
            "sensors": [
                {
                    "slot": 0,
                    "gpio": 0,
                    "id": "STM0009",
                    "name": "Câmara 1",
                    "type": "DS18B20",
                    "ch": 1,
                    "pc": 1,
                    "pr": "1-Wire",
                    "dec": [2, 1, 1],
                    "val": 4.25,
                }
            ],
        },
    ),
    (
        "CommitPayload",
        {
            "users": {
                "actions": [
                    {"type": "add", "name": "joao", "perms": 6144, "pin": "482913"},
                    {"type": "pin", "id": 3, "pin": ""},
                    {"type": "reset", "id": 3},
                    {"type": "del", "id": 3},
                ]
            }
        },
    ),
    ("CommitPayload", {"slots": {"s": [{"i": 0, "name": "Câmara fria 1"}]}}),
    (
        "CommitPayload",
        {"alarms": {"sensors": [{"idx": 0, "temp": [2.0, None], "active": True, "maint": 7200}]}},
    ),
    ("CommitPayload", {"sys": {"pin_min": 6, "pin_kb": 2, "pin_alpha": 1}}),
    (
        "CommitResponse",
        {"status": "ok", "reboot": False, "applied": ["users"], "creds": [{"u": "joao", "p": "K7M2QX9A"}]},
    ),
    (
        "AlarmLineEvent",
        {"ts": 1789834751, "id": "tSTM0009", "maint": "maint_on", "until": 1789835051, "user": "joao", "seq": 4},
    ),
    (
        "CalibUpdateRequest",
        {"sensors": [{"slot": 0, "name": "Câmara DS18B20"}]},
    ),
    (
        "CalibUpdateResponse",
        {"ok": True, "version": 1790164800},
    ),
    # Every 200 body of POST /api/action, one sample per form (WebManager_Calib.cpp handleApiAction( ) and
    # sensors/ScanResultJson.h). {"ok":true,"epoch_moved":false} is the real answer of sensor_accept (Calib.cpp):
    # it matched OkTrueResponse and SensorAcceptResponse alike, so oneOf refused what the board sends. The body of each form
    # is also a row of CLOSED_ANSWERS, which holds the schema of that form to it on its own.
    ("ActionResponse", {"ok": True}),
    ("ActionResponse", {"ok": True, "epoch_moved": False}),
    ("ActionResponse", {"ok": True, "epoch_moved": True}),
    ("ActionResponse", {"busy": True}),
    ("ActionResponse", {"scanning": True, "step": 4, "total": 16, "pin": 3, "bus": "GPIO", "found": 1}),
    (
        "ActionResponse",
        {"scanning": False, "found": [{"pin": 0, "type": 1, "rom": "28FF641E8016034A", "name": "DS18B20"}]},
    ),
    # Every err of the login answers (WebManager_Auth.cpp: 1 invalid input or nonce, 2 wrong credential or IP locked,
    # 3 sessions full, 5 new password equal to the old one) and both redirects of a login.
    ("AuthError", {"ok": False, "err": 1}),
    ("AuthError", {"ok": False, "err": 2, "lockSec": 8}),
    ("AuthError", {"ok": False, "err": 3}),
    ("AuthError", {"ok": False, "err": 5}),
    ("LoginSlotsFullError", {"ok": False, "err": 3, "retryAfter": 5}),
    ("LoginSuccessResponse", {"ok": True, "redirect": "/", "token": "0123456789abcdef0123456789abcdef"}),
    # The answer of a dry run (WebManager_Commit.cpp): the same shape as the real one, status "dry".
    ("CommitResponse", {"status": "dry", "reboot": False, "applied": ["alarms"], "rejected": ["alarms.tmax"]}),
    # The limit of a name is in bytes (isValidName( ) is strlen( ) <= 15 or 31), not in characters: 7 "ç" and an "a" are
    # 8 characters and exactly 15 bytes, 15 "ç" and an "a" are 16 characters and exactly 31 bytes. Both sit on the limit.
    ("UserActionAdd", {"type": "add", "name": "ç" * 7 + "a"}),
    ("SlotEditItem", {"i": 0, "name": "ç" * 15 + "a"}),
    # Every other field that carries a limit in bytes gets a sample on it too: a limit lowered by one byte would make the
    # contract refuse a name the board accepts, and only a sample of that exact size sees it (the listed account, the
    # device name of `sys`, the sensor name of /api/calib).
    ("UserAccount", {"id": 3, "name": "ç" * 7 + "a", "perms": 1}),
    ("CommitPayload", {"sys": {"name": "ç" * 15 + "a"}}),
    ("CalibUpdateRequest", {"sensors": [{"slot": 0, "name": "ç" * 15 + "a"}]}),
    # The three that are inline in their operation (RequestBodyOf): the `user` of login and of login_chpass, which the board
    # checks with isValidName(user, 31) (WebManager_Auth.cpp), and the `_payload` of commit_all, 6144 bytes.
    (LOGIN_BODY, {"user": "ç" * 15 + "a", "pass": _SHA256_HEX, "nonce": "a" * 32}),
    (
        LOGIN_CHPASS_BODY,
        {"user": "ç" * 15 + "a", "oldpass": _SHA256_HEX, "newpass": _SHA256_HEX[::-1], "nonce": "a" * 32},
    ),
    (COMMIT_ALL_BODY, {"_payload": _commit_payload_of_bytes(6144)}),
    # The two 403 bodies (requirePerm( ) and the one of a device with no licence active); the barrier's 409 is a row of
    # CLOSED_ANSWERS.
    ("ForbiddenError", {"error": "Forbidden"}),
    ("ForbiddenError", LICENSE_LOCKED_BODY),
    # The 403 of commit_all has three bodies, aimed at the response of the operation and not at a schema that it might stop
    # citing: the entry refused (WebManager_Commit.cpp), the first section of the payload that the account may not touch
    # (named as in WebCommitSections.h) and a device with no licence active.
    (COMMIT_ALL_FORBIDDEN, {"error": "Forbidden"}),
    (COMMIT_ALL_FORBIDDEN, {"error": "Forbidden", "section": "net"}),
    (COMMIT_ALL_FORBIDDEN, LICENSE_LOCKED_BODY),
    (RequestBodyOf("/api/dash_layout"), {"layout": ""}),
    (RequestBodyOf("/api/term"), {"ch": "mem", "op": "start"}),
    (ParameterOf("/api/term", "ch", method="get"), "flash"),
    (ResponseBodyOf("/api/term", "200"), {"ch": "flash", "active": True, "next": 2, "dropped": 0}),
    (TERMINAL_POLL, MEMORY_POLL),
    (TERMINAL_POLL, FLASH_POLL),
    (TERMINAL_POLL, {"active": True, "next": 2, "dropped": 0, "items": [HTTP_ITEM]}),
    (TERMINAL_POLL, {"active": True, "next": 2, "dropped": 0,
                     "items": [{**HTTP_ITEM, "ctx": -207, "dnsMs": 50, "tcpMs": 0, "tlsMs": 0, "httpMs": 0}]}),
    (ResponseBodyOf("/api/dash_layout", "200", "get"), {"layout": "info,metr/sens;40,60;metr;sens:300"}),
    (RequestBodyOf("/api/term"), {"ch": "syslog", "op": "level", "lvl": 4}),
    (RequestBodyOf("/api/term"), {"ch": "tel", "op": "start"}),
    (ResponseBodyOf("/api/term", "200"), {"ch": "tel", "active": True, "next": 1, "dropped": 0}),
    (ResponseBodyOf("/api/term", "200", "get"), {"active": False, "next": 1, "dropped": 0, "lvl": 1, "items": []}),
    ("UserActionAdd", {"type": "add", "name": "diag", "perms": 0}),
    ("UserActionAdd", {"type": "add", "name": "diag", "perms": 32767}),
    # The v3.1.0-pro `perm` action, with the v3.3.0-pro ceiling, sits on
    # both edges of its two ranges (id 1..31, perms 0..32767) and is aimed at UserAction, so that dropping `perm` from the
    # union is seen too; once more inside a commit_all payload, with the perms 7433 that the `server` account is created with.
    ("UserAction", {"type": "perm", "id": 1, "perms": 0}),
    ("UserAction", {"type": "perm", "id": 31, "perms": 32767}),
    ("CommitPayload", {"users": {"actions": [{"type": "perm", "id": 2, "perms": 7433}]}}),
    # `server` is an ordinary name on v3.0.4-pro, which the contract also describes, so no schema may refuse it, in any case:
    # v3.1.0-pro refuses it with users.name in `rejected`, and the contract says so in words.
    ("UserActionAdd", {"type": "add", "name": "server"}),
    ("UserActionAdd", {"type": "add", "name": "SERVER"}),
    # sys.t_port of v3.1.0-pro: 0 (the transport's own port), "" (the firmware reads it as 0) and the top of the range.
    ("CommitPayload", {"sys": {"t_port": 0}}),
    ("CommitPayload", {"sys": {"t_port": ""}}),
    ("CommitPayload", {"sys": {"t_port": 65535}}),
    # sys.log_n of v3.1.0-pro, both ends of 2..64.
    ("CommitPayload", {"sys": {"log_n": 2}}),
    ("CommitPayload", {"sys": {"log_n": 64}}),
    # GET /api/config: the v3.1.0-pro body (log_n and a stored t_port of 0), the v3.0.4-pro body (no log_n, so it is not required,
    # and the t_port of 80 that a saved 80 keeps), and the other ends of both ranges.
    ("ConfigResponse", CONFIG_V310_BODY),
    ("ConfigResponse", CONFIG_V304_BODY),
    ("ConfigResponse", {**CONFIG_V310_BODY, "log_n": 2, "t_port": 65535}),
    ("ConfigResponse", {**CONFIG_V310_BODY, "log_n": 64}),
    # The parameter schema of POST /api/action?slot=... (0..15).
    (ACTION_SLOT_PARAM, 15),
    # v3.2.5-pro / v3.2.6-pro: GET /api/status with sys.mcut/metr.tmn/metr.tmx, GET /api/status?sensor=<slot>,
    # and POST /api/action 503 low_rssi without Retry-After.
    (
        "StatusResponse",
        {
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
        },
    ),
    ("SensorDetailResponse", SENSOR_DETAIL_BODY),
    ("SensorDetailResponse", {**SENSOR_DETAIL_BODY, "cb": 0}),
    ("StatusSensor", BLOCKED_READING),
    (ResponseBodyOf("/api/calib", "200", "get"),
     {"ntp": False, "calibVersion": 10, "picoUID": "SIMU1", "sensors": [BLOCKED_CALIB_SENSOR]}),
    ("CalibUpdateRequest", {"sensors": [{"slot": 1, "default": True}]}),
    (
        "StatusOrSensorDetailResponse",
        {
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
        },
    ),
    ("StatusOrSensorDetailResponse", SENSOR_DETAIL_BODY),
    (STATUS_SENSOR_PARAM, 0),
    (STATUS_SENSOR_PARAM, 15),
    (ACTION_UNAVAILABLE, {"error": "Display in use. Retry shortly."}),
    (ACTION_UNAVAILABLE, {"error": "unavailable"}),
    (ACTION_UNAVAILABLE, {"ok": False, "error": "low_rssi", "rssi": -92, "min": -88}),
    # The body of each closed answer, on the schema of its own (its negative samples differ from it by one change).
    *[(schema, body) for schema, body, _ in CLOSED_ANSWERS],
]

# (slug, target, sample, reason): the sample breaks one limit of the firmware and the target must refuse it.
# Each slug becomes the rule "negative_<slug>", so a limit relaxed in the spec is attributed to its own rule.
NEGATIVE_CASES: list[tuple[str, SampleTarget, Any, str]] = [
    ("required_fields", TERMINAL_POLL, {k: v for k, v in MEMORY_POLL.items() if k != "sum"}, "RAM sem resumo"),
    ("required_fields", TERMINAL_POLL, {k: v for k, v in FLASH_POLL.items() if k != "hm"}, "flash sem mapa"),
    ("required_fields", TERMINAL_POLL, {"active": True, "next": 2, "dropped": 0, "items": [{**HTTP_ITEM, "ctx": -208}]},
     "diagnóstico HTTP parcial"),
    ("enum_values", RequestBodyOf("/api/term"), {"ch": "flash", "op": "level", "lvl": 1}, "level em flash"),
    ("max_items", TERMINAL_POLL, {**FLASH_POLL, "hm": [[0, 1, 2]]}, "setor com mais de dois valores"),
    ("enum_values", RequestBodyOf("/api/term"), {"ch": "tel", "op": "level", "lvl": 2}, "level em tel"),
    ("required_fields", RequestBodyOf("/api/term"), {"ch": "syslog", "op": "level"}, "level sem lvl"),
    ("required_fields", RequestBodyOf("/api/dash_layout"), {}, "layout ausente"),
    ("required_fields", ResponseBodyOf("/api/term", "200", "get"), {"active": True, "next": 1, "dropped": 0}, "sem items"),
    ("perms_ceiling", "UserActionAdd", {"type": "add", "name": "diag", "perms": 32768}, "primeiro bit reservado"),
    ("perms_ceiling", "UserActionAdd", {"type": "add", "name": "joao", "perms": 65535}, "perms acima de 32767"),
    ("pin_uppercase", "UserActionAdd", {"type": "add", "name": "joao", "pin": "abcd"}, "PIN em minúsculas"),
    ("pin_uppercase", "UserActionPin", {"type": "pin", "id": 3, "pin": "abcd"}, "PIN em minúsculas em UserActionPin"),
    ("slot_range", "SlotEditItem", {"i": 16, "name": "Sensor"}, "slot acima de 15"),
    ("slot_range", "CalibSensorEdit", {"slot": 16, "name": "Sensor"}, "slot acima de 15 em CalibSensorEdit"),
    ("slot_range", ACTION_SLOT_PARAM, 16, "parâmetro slot de /api/action acima de 15"),
    ("slot_range", STATUS_SENSOR_PARAM, 16, "parâmetro sensor de /api/status acima de 15"),
    ("slot_range", STATUS_SENSOR_PARAM, -1, "parâmetro sensor de /api/status abaixo de 0"),
    ("slot_range", "SensorDetailResponse", {**SENSOR_DETAIL_BODY, "slot": 16}, "slot acima de 15 em SensorDetailResponse"),
    (
        "enum_values",
        "SensorDetailResponse",
        {**SENSOR_DETAIL_BODY, "ch": [{**SENSOR_DETAIL_BODY["ch"][0], "cm": "quad"}]},
        "modo de calibração fora de none, off, lin e cub em SensorDetailResponse",
    ),
    ("enum_values", "StatusSensor", {**BLOCKED_READING, "cb": 0}, "cb presente sem bloqueio no resumo"),
    ("enum_values", "SensorDetailResponse", {**SENSOR_DETAIL_BODY, "cb": 2}, "cb inválido no detalhe"),
    ("enum_values", "CalibSensor", {**BLOCKED_CALIB_SENSOR, "blocked": 1}, "blocked numérico"),
    ("enum_values", "CalibSensorEdit", {"slot": 1, "default": 1}, "default numérico"),
    ("enum_values", "SensorDetailResponse", {**SENSOR_DETAIL_BODY, "err": 2}, "err fora de 0 e 1 em SensorDetailResponse"),
    ("closed_shapes", ACTION_UNAVAILABLE, {"error": "unavailable", "unexpected": 1}, "propriedade a mais no 503 de /api/action"),
    ("required_fields", ACTION_UNAVAILABLE, {"ok": False, "error": "low_rssi"}, "low_rssi sem rssi e min no 503 de /api/action"),
    ("hwid_charset", "SlotEditItem", {"i": 0, "hwId": "BAD ID!"}, "hwId com caracteres inválidos"),
    ("hwid_charset", "CalibSensorEdit", {"slot": 0, "hwId": "BAD ID!"}, "hwId com caracteres inválidos em CalibSensorEdit"),
    ("maint_window", "AlarmSensorEdit", {"idx": 0, "maint": 2592001}, "maint acima de 30 dias"),
    # The five bodies of the /api/action 200 are closed and exclusive: a body that mixes two of them is none of them.
    ("action_body_mixed", "ActionResponse", {"ok": True, "busy": True}, "corpo de /api/action que mistura duas formas"),
    (
        "action_progress_incomplete",
        "ActionResponse",
        {"scanning": True},
        "progresso da varredura sem step, total, pin, bus e found",
    ),
    ("forbidden_license_incomplete", "ForbiddenError", {"error": "License required"}, "403 de licença sem licensed e verdict"),
    # id 0 is the admin account: the API deletes and resets every other one, never that one (WebManager_Commit.cpp).
    ("admin_id_zero", "UserAction", {"type": "reset", "id": 0}, "reset da conta admin (id 0)"),
    ("user_action_type", "UserAction", {"type": "promote", "id": 3}, "ação de usuário que não é add, pin, del, reset nem perm"),
    # The 16-entry ceilings of every list a client sends (the board answers 400 past them, or ignores the rest).
    ("max_items", "CommitPayload", {"slots": {"s": [{"i": 0}] * 17}}, "17 slots em um commit_all"),
    ("max_items", "CommitPayload", {"users": {"actions": [{"type": "pin", "id": 3, "pin": ""}] * 17}}, "17 ações de usuário"),
    ("max_items", "CommitPayload", {"alarms": {"sensors": [{"idx": 0}] * 17}}, "17 sensores de alarme"),
    ("max_items", "CalibUpdateRequest", {"sensors": [{"slot": 0}] * 17}, "17 sensores em /api/calib"),
    # Closed sets: a value outside one is an answer, or a redirect, the firmware never gives.
    ("enum_values", "AuthError", {"ok": False, "err": 4}, "err de login fora de 1, 2, 3 e 5"),
    ("enum_values", "CommitResponse", {"status": "maybe", "reboot": False}, "status de commit fora de ok e dry"),
    ("enum_values", "SlotEditItem", {"i": 0, "t": 4}, "tipo de sensor fora de 0, 1, 2, 3 e 5"),
    (
        "enum_values",
        "LoginSuccessResponse",
        {"ok": True, "redirect": "https://evil.example/"},
        "redirect de login para fora de / e /force_chpass",
    ),
    ("const_values", "OkTrueResponse", {"ok": False}, "ok false no corpo de sucesso"),
    ("const_values", "LoginSuccessResponse", {"ok": False, "redirect": "/"}, "login com ok false"),
    (
        "const_values",
        "CommitConflictError",
        {"error": "Password change required", "next": "/api/evil"},
        "409 de commit apontando para outra rota",
    ),
    ("required_fields", "LoginSuccessResponse", {"ok": True}, "login sem redirect"),
    ("required_fields", "UserActionAdd", {"type": "add"}, "add sem name"),
    ("required_fields", "CommitResponse", {"status": "ok"}, "commit sem reboot"),
    (
        "required_fields",
        "LoginInitResponse",
        {"locked": False, "lockSec": 0, "name": "simut", "serial": "6A73539D612923CA"},
        "login_init sem nonce",
    ),
    (
        "required_fields",
        "LoginInitResponse",
        {"nonce": "a" * 32, "locked": False, "lockSec": 0, "serial": "6A73539D612923CA"},
        "login_init sem name",
    ),
    (
        "required_fields",
        "LoginInitResponse",
        {"nonce": "a" * 32, "locked": False, "lockSec": 0, "name": "simut"},
        "login_init sem serial",
    ),
    # maxLength counts characters and the firmware counts bytes: these names pass maxLength and break x-max-bytes.
    ("max_bytes", "UserActionAdd", {"type": "add", "name": "ç" * 8}, "nome de conta com 8 caracteres e 16 bytes"),
    ("max_bytes", "UserAccount", {"id": 3, "name": "ç" * 8, "perms": 1}, "conta listada com 16 bytes de nome"),
    ("max_bytes", "SlotEditItem", {"i": 0, "name": "ç" * 16}, "nome de slot com 16 caracteres e 32 bytes"),
    ("max_bytes", "CommitPayload", {"sys": {"name": "ç" * 16}}, "nome do aparelho com 32 bytes"),
    (
        "max_bytes",
        "CalibUpdateRequest",
        {"sensors": [{"slot": 0, "name": "ç" * 16}]},
        "nome de sensor em /api/calib com 32 bytes",
    ),
    # One byte over the limit of the three inline ones, still under maxLength: 16 "ç" are 16 characters and 32 bytes, and the
    # payload has 6144 characters and 6145 bytes.
    (
        "max_bytes",
        LOGIN_BODY,
        {"user": "ç" * 16, "pass": _SHA256_HEX, "nonce": "a" * 32},
        "user do login com 16 caracteres e 32 bytes",
    ),
    (
        "max_bytes",
        LOGIN_CHPASS_BODY,
        {"user": "ç" * 16, "oldpass": _SHA256_HEX, "newpass": _SHA256_HEX[::-1], "nonce": "a" * 32},
        "user de login_chpass com 16 caracteres e 32 bytes",
    ),
    (
        "max_bytes",
        COMMIT_ALL_BODY,
        {"_payload": _commit_payload_of_bytes(6145)},
        "_payload do commit_all com 6144 caracteres e 6145 bytes",
    ),
    (
        "barrier_next_route",
        "PasswordChangeRequiredError",
        {"error": "Password change required", "next": "/api/users"},
        "409 da barreira que aponta para outra rota",
    ),
    # The verdict of a locked device is one of the names firmware 3.0.4-pro gives.
    (
        "enum_values",
        "LicenseRequiredError",
        {**LICENSE_LOCKED_BODY, "verdict": "EXPIRED"},
        "verdict de licença fora dos sete nomes do firmware (EXPIRED, que o 3.0.4-pro não envia)",
    ),
    # The 403 of commit_all, on the response of the operation: a section outside the six of the firmware (no more than
    # ErrorResponse refuses it) and the licence body without licensed and verdict.
    (
        "enum_values",
        COMMIT_ALL_FORBIDDEN,
        {"error": "Forbidden", "section": "files"},
        "403 do commit_all com seção fora das seis do firmware",
    ),
    (
        "forbidden_license_incomplete",
        COMMIT_ALL_FORBIDDEN,
        {"error": "License required"},
        "403 de licença do commit_all sem licensed e verdict",
    ),
    # The `perm` action of v3.1.0-pro, aimed at UserAction (the union a commit_all payload uses). Each sample differs from a valid
    # `perm` by one change, so removing the restriction that states it lets the sample through: a field missing (an absent
    # perms is refused, never read as 0), perms 32768, the admin slot, the slot after the last, an extra property and a type
    # that is none of the five with the body of `perm`.
    ("required_fields", "UserAction", {"type": "perm", "id": 3}, "perm sem perms (um perms ausente nunca é lido como 0)"),
    ("required_fields", "UserAction", {"type": "perm", "perms": 1}, "perm sem id"),
    ("required_fields", "UserAction", {"id": 3, "perms": 1}, "perm sem type"),
    ("perms_ceiling", "UserAction", {"type": "perm", "id": 3, "perms": 32768}, "perm com perms acima de 32767"),
    ("admin_id_zero", "UserAction", {"type": "perm", "id": 0, "perms": 1}, "perm na conta admin (id 0)"),
    ("user_id_ceiling", "UserAction", {"type": "perm", "id": 32, "perms": 1}, "perm com id acima de 31"),
    ("closed_shapes", "UserAction", {"type": "perm", "id": 3, "perms": 1, "unexpected": 1}, "propriedade a mais em perm"),
    ("user_action_type", "UserAction", {"type": "promote", "id": 3, "perms": 1}, "type fora dos cinco, com o corpo de perm"),
    # sys.log_n of v3.1.0-pro is 2..64 (commit_all answers rejected: ["log_n"] outside it), and GET /api/config never sends a value
    # outside it. The samples of GET /api/config start from a whole valid body, so that only log_n or t_port is wrong in them.
    ("log_n_range", "CommitPayload", {"sys": {"log_n": 1}}, "log_n abaixo de 2"),
    ("log_n_range", "CommitPayload", {"sys": {"log_n": 65}}, "log_n acima de 64"),
    ("log_n_range", "ConfigResponse", {**CONFIG_V310_BODY, "log_n": 1}, "log_n abaixo de 2 em GET /api/config"),
    ("log_n_range", "ConfigResponse", {**CONFIG_V310_BODY, "log_n": 65}, "log_n acima de 64 em GET /api/config"),
    # sys.t_port of v3.1.0-pro is 0..65535 or "": anything else (65536, -1, "abc", null) goes to rejected as t_port. GET /api/config
    # sends the stored integer, so the "" that a request may carry is not a value of the answer.
    ("t_port", "CommitPayload", {"sys": {"t_port": -1}}, "t_port abaixo de 0"),
    ("t_port", "CommitPayload", {"sys": {"t_port": 65536}}, "t_port acima de 65535"),
    ("t_port", "CommitPayload", {"sys": {"t_port": "abc"}}, 't_port com texto que não é ""'),
    ("t_port", "CommitPayload", {"sys": {"t_port": None}}, "t_port null"),
    ("t_port", "ConfigResponse", {**CONFIG_V310_BODY, "t_port": -1}, "t_port abaixo de 0 em GET /api/config"),
    ("t_port", "ConfigResponse", {**CONFIG_V310_BODY, "t_port": 65536}, "t_port acima de 65535 em GET /api/config"),
    ("t_port", "ConfigResponse", {**CONFIG_V310_BODY, "t_port": ""}, 't_port "" em GET /api/config (o aparelho devolve o inteiro guardado)'),
    ("enum_values", "SensorsResponse", {**SENSORS_11_BODY, "nslot": 12}, "nslot fora de {11, 16}"),
    ("enum_values", "SensorsResponse", {**SENSORS_11_BODY, "gmax": 11}, "gmax fora de {10, 15}"),
    ("max_items", "SensorsResponse", {**SENSORS_11_BODY, "slots": SENSORS_11_BODY["slots"][:10]}, "slots com 10 itens (abaixo de minItems 11)"),
    ("max_items", "SensorsResponse", {**SENSORS_16_BODY, "slots": [*SENSORS_16_BODY["slots"], SENSORS_16_BODY["slots"][-1]]}, "slots com 17 itens (acima de maxItems 16)"),
    # The closed answers: an extra property, each field missing, each constant with another value (CLOSED_ANSWERS).
    *_closed_answer_negatives(),
]


def _negative_rule_texts() -> dict[str, str]:
    """One rule per slug: several samples may share a slug, and the rule fires for each one that is accepted."""
    reasons: dict[str, list[str]] = {}
    for slug, _, _, reason in NEGATIVE_CASES:
        reasons.setdefault(f"negative_{slug}", []).append(reason)
    return {rule: f"amostra inválida é recusada ({'; '.join(why)})" for rule, why in reasons.items()}


# Every rule id the validator can report. Report.add refuses an id that is not listed here.
RULES: dict[str, str] = {
    "yaml_duplicate_key": "chave repetida no mesmo mapa YAML (a última venceria em silêncio)",
    "openapi_version": "campo openapi é 3.1.x",
    "top_level_shape": "raiz, info, paths e components são mapas (webhooks, se existir)",
    "info_fields": "info.title e info.version preenchidos",
    "path_item_shape": "cada item de paths/webhooks é um mapa",
    **{f"{kind}_keys": f"{label} só tem campos do OpenAPI 3.1 (ou x-*)" for kind, label in OBJECT_LABELS.items()},
    "parameter_fields": "todo parâmetro tem name e in em path, query, header ou cookie",
    "operation_shape": "cada operação é um mapa",
    "operation_id": "operationId presente e textual",
    "operation_id_unique": "operationId único no contrato",
    "operation_summary": "summary presente",
    "operation_responses": "responses é um mapa não vazio",
    "response_status_code": "código de resposta é 100 a 599, 1XX a 5XX ou default (string)",
    "response_description": "toda resposta tem description",
    "path_params": "todo {param} do path declarado com in: path e required: true",
    "security_refs": "todo requisito de security aponta para um esquema existente",
    "refs_present": "a spec usa ao menos um $ref",
    "refs_resolve": "todo $ref é interno e resolve",
    "ref_target_kind": "$ref de schema aponta para components/schemas; de resposta, para components/responses",
    "schemas_valid": "todo schema (components e inline) é JSON Schema 2020-12 válido",
    "schema_keywords": "todo schema só usa palavras-chave do JSON Schema 2020-12, da OAS 3.1 ou x-*",
    "operations_inventory": f"as {len(EXPECTED_OPERATIONS)} operações esperadas existem",
    "responses_inventory": "cada operação esperada documenta os status e os cabeçalhos (e o required deles) de EXPECTED_RESPONSES",
    "password_barrier": "toda rota /api/* fora das isentas documenta o 409 da troca de senha pendente com o corpo real",
    "sample_schema": "o schema de cada amostra (nomeado, ou o corpo de pedido de uma operação) existe, resolve e é válido",
    "positive_samples": "amostras válidas do firmware são aceitas",
    **_negative_rule_texts(),
}


@dataclass(frozen=True)
class Finding:
    rule: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.where}: {self.message}"


class SpecError(AssertionError):
    """The spec violates at least one rule.

    Subclasses AssertionError so callers written for the old validate_* contract keep working.
    """

    def __init__(self, findings: list[Finding]) -> None:
        super().__init__("\n".join(str(f) for f in findings))
        self.findings = findings


class Report:
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def add(self, rule: str, where: str, message: str) -> None:
        if rule not in RULES:
            # A typo here would otherwise create a rule no mutant can ever exercise.
            raise KeyError(f"Unregistered rule id: {rule}")
        self.findings.append(Finding(rule, where, message))


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that reports repeated keys; PyYAML keeps the last one without a word."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.report = Report()

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Hashable, Any]:
        first_line: dict[Hashable, int] = {}
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                # "<<" entries are expanded and may be overridden by design (flatten_mapping).
                continue
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, Hashable):
                continue  # the base class refuses unhashable keys with its own error
            line = key_node.start_mark.line + 1
            if key in first_line:
                self.report.add(
                    "yaml_duplicate_key",
                    f"linha {line}",
                    f"chave {key!r} repetida (a primeira está na linha {first_line[key]}); "
                    "apague uma das duas, porque só a última valeria",
                )
            else:
                first_line[key] = line
        mapping: dict[Hashable, Any] = super().construct_mapping(node, deep=deep)
        return mapping


def load_spec(text: str) -> tuple[dict[str, Any], list[Finding]]:
    """Parse the spec YAML; the findings list holds the duplicate keys met on the way.

    Raises yaml.YAMLError for text that is not YAML, and SpecError when the root is not a mapping.
    """
    loader = _UniqueKeyLoader(text)
    try:
        data = loader.get_single_data()
    finally:
        loader.dispose()
    if not isinstance(data, dict):
        raise SpecError(
            [Finding("top_level_shape", "<raiz>", f"o documento deve ser um mapa, não {type(data).__name__}")]
        )
    return data, loader.report.findings


def resolve_pointer(doc: dict[str, Any], ref: str) -> Any:
    if not isinstance(ref, str):
        raise ValueError(f"$ref deve ser texto interno '#/...' (recebido {type(ref).__name__}: {ref!r})")
    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported external $ref: {ref}")
    cur: Any = doc
    for part in ref[2:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(cur, dict) or key not in cur:
            raise KeyError(f"Broken $ref: {ref} (missing '{key}')")
        cur = cur[key]
    return cur


def collect_ref_entries(node: Any, path: str = "") -> list[tuple[str, Any]]:
    refs: list[tuple[str, Any]] = []
    if isinstance(node, dict):
        if "$ref" in node:
            refs.append((path or "<root>", node["$ref"]))
        for k, v in node.items():
            refs.extend(collect_ref_entries(v, f"{path}.{k}" if path else str(k)))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            refs.extend(collect_ref_entries(item, f"{path}[{idx}]"))
    return refs


def collect_refs(node: Any, path: str = "") -> list[tuple[str, str]]:
    return [(where, ref) for where, ref in collect_ref_entries(node, path) if isinstance(ref, str)]


def dereference_schema(doc: dict[str, Any], node: Any, seen: set[str] | None = None) -> Any:
    if seen is None:
        seen = set()
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"]
            if ref in seen:
                raise ValueError(f"Cyclic $ref detected: {ref}")
            target = copy.deepcopy(resolve_pointer(doc, ref))
            resolved = dereference_schema(doc, target, seen | {ref})
            extra = {k: dereference_schema(doc, v, seen) for k, v in node.items() if k != "$ref"}
            if isinstance(resolved, dict) and extra:
                merged = copy.deepcopy(resolved)
                merged.update(extra)
                return merged
            return resolved
        return {k: dereference_schema(doc, v, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [dereference_schema(doc, item, seen) for item in node]
    return node


# ---------------------------------------------------------------------------------------------------------
# Walkers. They skip nodes of the wrong shape: the rule that owns the shape reports them once, and the
# other rules must not pile cascading findings on top (a mutant would then trip several rules at once).
# ---------------------------------------------------------------------------------------------------------


def as_dict(node: Any) -> dict[Any, Any]:
    return node if isinstance(node, dict) else {}


def iter_path_items(doc: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for section in ("paths", "webhooks"):
        for name, item in as_dict(doc.get(section)).items():
            if isinstance(item, dict):
                yield section, str(name), item


def iter_operations(doc: dict[str, Any]) -> Iterator[tuple[str, str, str, dict[str, Any]]]:
    for section, name, item in iter_path_items(doc):
        for method, op in item.items():
            if method in HTTP_METHODS and isinstance(op, dict):
                yield section, name, method, op


def iter_responses(doc: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    for section, name, method, op in iter_operations(doc):
        for code, response in as_dict(op.get("responses")).items():
            yield f"{section}.{name}.{method}.responses.{code}", response
    for name, response in as_dict(as_dict(doc.get("components")).get("responses")).items():
        yield f"components.responses.{name}", response


# Values under these keys are example payloads or enumerated data, never schemas or objects to inspect.
# Note: "default" is intentionally NOT here because walk() stops at `schema` and never enters JSON Schema keywords;
# outside `schema:`, "default" is the HTTP response code under `responses:` whose schema must be validated.
_DATA_KEYS = frozenset({"example", "examples", "enum", "const"})


def iter_schema_roots(doc: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """Every schema root: components.schemas.* plus each `schema` value met under paths, webhooks and the
    other components (parameters, request bodies, responses, headers).

    The walk is keyed on the name `schema` rather than on the exact OpenAPI position, so a misspelled
    container such as `contnt:` does not hide the schema below it. It never enters a schema: check_schema
    covers the subtree of each root.
    """
    components = as_dict(doc.get("components"))
    for name, node in as_dict(components.get("schemas")).items():
        yield f"components.schemas.{name}", node

    def walk(node: Any, where: str) -> Iterator[tuple[str, Any]]:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in _DATA_KEYS or str(key).startswith("x-"):
                    continue
                if key == "schema":
                    yield f"{where}.schema", value
                else:
                    yield from walk(value, f"{where}.{key}")
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                yield from walk(item, f"{where}[{idx}]")

    for section in ("paths", "webhooks"):
        yield from walk(doc.get(section), section)
    for name, node in components.items():
        if name not in ("schemas", "securitySchemes"):
            yield from walk(node, f"components.{name}")


def iter_schema_nodes(node: Any, where: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """The Schema Objects of a schema subtree, as (where, node): the root and every subschema below it.

    It descends only through keywords that hold schemas, so a property called "required" (a name under
    `properties`) or an enum value shaped like a schema is not mistaken for one. A boolean schema or a node of
    the wrong shape yields nothing: schemas_valid reports the shape.
    """
    if not isinstance(node, dict):
        return
    yield where, node
    for key, value in node.items():
        if key in _SCHEMA_VALUED:
            yield from iter_schema_nodes(value, f"{where}.{key}")
        elif key in _SCHEMA_LISTED and isinstance(value, list):
            for idx, item in enumerate(value):
                yield from iter_schema_nodes(item, f"{where}.{key}[{idx}]")
        elif key in _SCHEMA_MAPPED and isinstance(value, dict):
            for name, sub_schema in value.items():
                yield from iter_schema_nodes(sub_schema, f"{where}.{key}.{name}")


def resolve_local(doc: dict[str, Any], node: Any) -> Any:
    """Follow an internal $ref once.

    A broken pointer leaves the bare $ref object, which has no name or description and so matches nothing;
    refs_resolve is the rule that reports the pointer.
    """
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        try:
            return resolve_pointer(doc, node["$ref"])
        except (KeyError, ValueError):
            pass
    return node


# ---------------------------------------------------------------------------------------------------------
# Structure rules. One function per rule id; a missing key or a wrong type is reported by the rule that owns
# it, and the other rules skip that node.
# ---------------------------------------------------------------------------------------------------------


_OPENAPI_VERSION = re.compile(r"3\.1\.[0-9]+")
_STATUS_CODE = re.compile(r"[1-5][0-9][0-9]|[1-5]XX|default")


def rule_openapi_version(doc: dict[str, Any], rep: Report) -> None:
    version = doc.get("openapi")
    if not (isinstance(version, str) and _OPENAPI_VERSION.fullmatch(version)):
        rep.add(
            "openapi_version",
            "openapi",
            f"valor {version!r}; use 3.1.x (3.1.0, 3.1.1...), as versões cujos schemas seguem JSON Schema 2020-12",
        )


def rule_top_level_shape(doc: dict[str, Any], rep: Report) -> None:
    for key, required in (("info", True), ("paths", True), ("components", True), ("webhooks", False)):
        if key not in doc:
            if required:
                rep.add("top_level_shape", key, "chave obrigatória ausente; declare-a como mapa")
        elif not isinstance(doc[key], dict):
            rep.add("top_level_shape", key, f"deve ser um mapa, não {type(doc[key]).__name__}")


def rule_info_fields(doc: dict[str, Any], rep: Report) -> None:
    info = doc.get("info")
    if not isinstance(info, dict):
        return
    for key in ("title", "version"):
        if not info.get(key):
            rep.add("info_fields", f"info.{key}", "campo ausente ou vazio; preencha-o")


def rule_path_item_shape(doc: dict[str, Any], rep: Report) -> None:
    for section in ("paths", "webhooks"):
        for name, item in as_dict(doc.get(section)).items():
            if not isinstance(item, dict):
                rep.add(
                    "path_item_shape",
                    f"{section}.{name}",
                    f"deve ser um mapa de métodos HTTP, não {type(item).__name__}",
                )


def _media_types(content: Any, where: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for media, node in as_dict(content).items():
        if isinstance(node, dict):
            yield "media_type", f"{where}.content.{media}", node


def _parameter_objects(items: Any, where: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for idx, node in enumerate(items if isinstance(items, list) else []):
        if isinstance(node, dict):
            yield "parameter", f"{where}[{idx}]", node
            yield from _media_types(node.get("content"), f"{where}[{idx}]")


def _header_objects(headers: Any, where: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for name, node in as_dict(headers).items():
        if isinstance(node, dict):
            yield "header", f"{where}.headers.{name}", node
            yield from _media_types(node.get("content"), f"{where}.headers.{name}")


def _response_objects(node: dict[str, Any], where: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    yield "response", where, node
    yield from _header_objects(node.get("headers"), where)
    yield from _media_types(node.get("content"), where)


def _request_body_objects(node: dict[str, Any], where: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    yield "request_body", where, node
    yield from _media_types(node.get("content"), where)


def iter_objects(doc: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Every object whose kind is in OBJECT_FIELDS, as (kind, where, node), inline and under components.

    Nodes of the wrong shape are skipped: the rule that owns the shape reports them.
    """
    yield "root", "<raiz>", doc
    for section, name, item in iter_path_items(doc):
        where = f"{section}.{name}"
        yield "path_item", where, item
        yield from _parameter_objects(item.get("parameters"), f"{where}.parameters")
        for method, op in item.items():
            if method not in HTTP_METHODS or not isinstance(op, dict):
                continue
            where_op = f"{where}.{method}"
            yield "operation", where_op, op
            yield from _parameter_objects(op.get("parameters"), f"{where_op}.parameters")
            if isinstance(op.get("requestBody"), dict):
                yield from _request_body_objects(op["requestBody"], f"{where_op}.requestBody")
            for code, response in as_dict(op.get("responses")).items():
                if isinstance(response, dict):
                    yield from _response_objects(response, f"{where_op}.responses.{code}")
    components = as_dict(doc.get("components"))
    for name, node in as_dict(components.get("parameters")).items():
        if isinstance(node, dict):
            yield "parameter", f"components.parameters.{name}", node
            yield from _media_types(node.get("content"), f"components.parameters.{name}")
    for name, node in as_dict(components.get("requestBodies")).items():
        if isinstance(node, dict):
            yield from _request_body_objects(node, f"components.requestBodies.{name}")
    for name, node in as_dict(components.get("responses")).items():
        if isinstance(node, dict):
            yield from _response_objects(node, f"components.responses.{name}")
    yield from _header_objects(components.get("headers"), "components")


def rule_object_keys(doc: dict[str, Any], rep: Report) -> None:
    for kind, where, node in iter_objects(doc):
        is_reference = "$ref" in node and kind not in ("root", "path_item")
        allowed = REFERENCE_FIELDS if is_reference else OBJECT_FIELDS[kind]
        for key in node:
            if key in allowed or (isinstance(key, str) and key.startswith("x-")):
                continue
            rep.add(
                f"{kind}_keys",
                where,
                f"chave {key!r} não existe {'na' if kind == 'root' else 'em'} {OBJECT_LABELS[kind]}; um erro de grafia faz o campo certo sumir "
                f"em silêncio. Use {', '.join(sorted(allowed))} ou x-*",
            )


def rule_parameter_fields(doc: dict[str, Any], rep: Report) -> None:
    for kind, where, node in iter_objects(doc):
        if kind != "parameter" or "$ref" in node:
            continue
        name = node.get("name")
        if not (isinstance(name, str) and name):
            rep.add("parameter_fields", where, "parâmetro sem name; informe o nome do parâmetro")
        if node.get("in") not in PARAMETER_LOCATIONS:
            rep.add(
                "parameter_fields",
                where,
                f"in {node.get('in')!r} inválido; use {', '.join(PARAMETER_LOCATIONS)}",
            )


def rule_operation_shape(doc: dict[str, Any], rep: Report) -> None:
    for section, name, item in iter_path_items(doc):
        for method, op in item.items():
            if method in HTTP_METHODS and not isinstance(op, dict):
                rep.add(
                    "operation_shape",
                    f"{section}.{name}.{method}",
                    f"a operação deve ser um mapa, não {type(op).__name__}",
                )


def rule_operation_id(doc: dict[str, Any], rep: Report) -> None:
    for section, name, method, op in iter_operations(doc):
        op_id = op.get("operationId")
        if not (isinstance(op_id, str) and op_id):
            rep.add(
                "operation_id",
                f"{section}.{name}.{method}",
                "operationId ausente ou não textual; informe um identificador único",
            )


def rule_operation_id_unique(doc: dict[str, Any], rep: Report) -> None:
    first_seen: dict[str, str] = {}
    for section, name, method, op in iter_operations(doc):
        op_id = op.get("operationId")
        if not isinstance(op_id, str):
            continue  # operation_id reports it
        where = f"{section}.{name}.{method}"
        if op_id in first_seen:
            rep.add(
                "operation_id_unique",
                where,
                f"operationId {op_id!r} repetido (já usado em {first_seen[op_id]}); dê um nome único",
            )
        else:
            first_seen[op_id] = where


def rule_operation_summary(doc: dict[str, Any], rep: Report) -> None:
    for section, name, method, op in iter_operations(doc):
        if not op.get("summary"):
            rep.add("operation_summary", f"{section}.{name}.{method}", "summary ausente; descreva a operação em uma frase")


def rule_operation_responses(doc: dict[str, Any], rep: Report) -> None:
    for section, name, method, op in iter_operations(doc):
        responses = op.get("responses")
        if not isinstance(responses, dict) or not responses:
            rep.add(
                "operation_responses",
                f"{section}.{name}.{method}",
                "responses ausente, vazio ou fora de formato; declare ao menos uma resposta",
            )


def rule_response_status_code(doc: dict[str, Any], rep: Report) -> None:
    for section, name, method, op in iter_operations(doc):
        for code in as_dict(op.get("responses")):
            if not (isinstance(code, str) and _STATUS_CODE.fullmatch(code)):
                rep.add(
                    "response_status_code",
                    f"{section}.{name}.{method}.responses",
                    f"código {code!r} inválido; use 3 dígitos de 100 a 599, 1XX a 5XX ou default, entre aspas",
                )


def rule_response_description(doc: dict[str, Any], rep: Report) -> None:
    for where, response in iter_responses(doc):
        if isinstance(response, dict) and "$ref" in response:
            continue  # the target sits in components.responses and is checked there
        description = response.get("description") if isinstance(response, dict) else None
        if not (isinstance(description, str) and description.strip()):
            rep.add("response_description", where, "resposta sem description; escreva o que este código significa")


_PATH_TEMPLATE_VAR = re.compile(r"\{([^{}]+)\}")


def _parameters_of(doc: dict[str, Any], node: dict[str, Any]) -> list[dict[str, Any]]:
    """Parameter objects declared by a path item or an operation, with internal $refs followed."""
    parameters = node.get("parameters")
    if not isinstance(parameters, list):
        return []
    resolved = (resolve_local(doc, p) for p in parameters)
    return [p for p in resolved if isinstance(p, dict)]


def rule_path_params(doc: dict[str, Any], rep: Report) -> None:
    for section, name, item in iter_path_items(doc):
        variables = _PATH_TEMPLATE_VAR.findall(name)
        if section != "paths" or not variables:  # a webhook name is not a URL template
            continue
        for method, op in item.items():
            if method not in HTTP_METHODS or not isinstance(op, dict):
                continue
            # A path-level declaration serves every operation under it; the operation's own one comes first.
            declared = [*_parameters_of(doc, op), *_parameters_of(doc, item)]
            where = f"{section}.{name}.{method}"
            for var in variables:
                named = [p for p in declared if p.get("name") == var]
                in_path = [p for p in named if p.get("in") == "path"]
                if not named:
                    rep.add("path_params", where, f"{{{var}}} está no path sem parâmetro; declare-o em parameters")
                elif not in_path:
                    rep.add("path_params", where, f"parâmetro {var!r} com in: {named[0].get('in')!r}; use in: path")
                elif not any(p.get("required") is True for p in in_path):
                    rep.add("path_params", where, f"parâmetro de path {var!r} precisa de required: true")


def rule_security_refs(doc: dict[str, Any], rep: Report) -> None:
    schemes = as_dict(as_dict(doc.get("components")).get("securitySchemes"))
    requirements: list[tuple[str, Any]] = []
    if "security" in doc:
        requirements.append(("security", doc["security"]))
    for section, name, method, op in iter_operations(doc):
        if "security" in op:
            requirements.append((f"{section}.{name}.{method}.security", op["security"]))
    for where, security in requirements:
        if not isinstance(security, list):
            rep.add("security_refs", where, "deve ser uma lista de requisitos (use [] em rota pública)")
            continue
        for idx, requirement in enumerate(security):
            if not isinstance(requirement, dict):
                rep.add("security_refs", f"{where}[{idx}]", "cada requisito deve ser um mapa esquema → escopos ({} = anônimo)")
                continue
            for scheme in requirement:
                if scheme not in schemes:
                    rep.add(
                        "security_refs",
                        f"{where}[{idx}]",
                        f"esquema {scheme!r} não existe em components.securitySchemes; declare-o ou corrija o nome",
                    )


def rule_refs_present(doc: dict[str, Any], rep: Report) -> None:
    # A spec with no $ref at all means the reader found nothing, not that the spec is clean.
    if not collect_refs(doc):
        rep.add("refs_present", "<spec>", "nenhum $ref encontrado; a spec perdeu as referências ou o leitor não as enxerga")


def rule_refs_resolve(doc: dict[str, Any], rep: Report) -> None:
    for where, ref in collect_ref_entries(doc):
        try:
            resolve_pointer(doc, ref)
        except (KeyError, ValueError) as exc:
            rep.add("refs_resolve", where, str(exc.args[0]))


def rule_ref_target_kind(doc: dict[str, Any], rep: Report) -> None:
    for where, root in iter_schema_roots(doc):
        for loc, ref in collect_refs(root):
            if not ref.startswith(SCHEMA_REF_PREFIX):
                rep.add(
                    "ref_target_kind",
                    where if loc == "<root>" else f"{where}.{loc}",
                    f"$ref {ref!r} usado como schema; aponte para {SCHEMA_REF_PREFIX}<nome>",
                )
    for section, name, method, op in iter_operations(doc):
        for code, response in as_dict(op.get("responses")).items():
            target = response.get("$ref") if isinstance(response, dict) else None
            if isinstance(target, str) and not target.startswith(RESPONSE_REF_PREFIX):
                rep.add(
                    "ref_target_kind",
                    f"{section}.{name}.{method}.responses.{code}",
                    f"$ref {target!r} usado como resposta; aponte para {RESPONSE_REF_PREFIX}<nome>",
                )


def rule_schemas_valid(doc: dict[str, Any], rep: Report) -> None:
    for where, node in iter_schema_roots(doc):
        try:
            check_schema_cached(node)
        except SchemaError as exc:
            inner = "".join(f".{part}" for part in exc.absolute_path)
            rep.add("schemas_valid", f"{where}{inner}", f"JSON Schema 2020-12 inválido: {exc.message[:160]}")


def rule_schema_keywords(doc: dict[str, Any], rep: Report) -> None:
    for where, root in iter_schema_roots(doc):
        for at, node in iter_schema_nodes(root, where):
            for key in node:
                if key in SCHEMA_KEYWORDS or (isinstance(key, str) and key.startswith("x-")):
                    continue
                near = difflib.get_close_matches(str(key), sorted(SCHEMA_KEYWORDS), n=1, cutoff=0.7)
                hint = f" (quis dizer {near[0]!r}?)" if near else ""
                rep.add(
                    "schema_keywords",
                    at,
                    f"palavra-chave {key!r} não existe em JSON Schema 2020-12 nem na OAS 3.1{hint}; um erro de "
                    "grafia faz a restrição sumir em silêncio. Use x-* para uma extensão",
                )


def rule_operations_inventory(doc: dict[str, Any], rep: Report) -> None:
    for section, name, method in EXPECTED_OPERATIONS:
        item = as_dict(doc.get(section)).get(name)
        if not (isinstance(item, dict) and isinstance(item.get(method), dict)):
            rep.add(
                "operations_inventory",
                f"{section}.{name}.{method}",
                "operação esperada ausente; restaure-a no contrato (ou, se a remoção é intencional, "
                "tire-a de EXPECTED_OPERATIONS e atualize README e manual)",
            )


def rule_responses_inventory(doc: dict[str, Any], rep: Report) -> None:
    for (section, name, method), statuses in EXPECTED_RESPONSES.items():
        op = as_dict(as_dict(doc.get(section)).get(name)).get(method)
        if not isinstance(op, dict):
            continue  # operations_inventory reports the missing operation once
        responses = as_dict(op.get("responses"))
        if not responses:
            continue  # operation_responses reports a missing or empty responses once
        for status, headers in statuses.items():
            where = f"{section}.{name}.{method}.responses.{status}"
            if status not in responses:
                rep.add(
                    "responses_inventory",
                    where,
                    "status esperado ausente; restaure-o (ou, se a remoção é intencional, tire-o de "
                    "EXPECTED_RESPONSES e atualize README e manual)",
                )
                continue
            documented = as_dict(as_dict(resolve_local(doc, responses[status])).get("headers"))
            for header, required in headers.items():
                if header not in documented:
                    rep.add("responses_inventory", f"{where}.headers.{header}", "cabeçalho esperado ausente; restaure-o")
                    continue
                is_required = as_dict(resolve_local(doc, documented[header])).get("required") is True
                if is_required != required:
                    rep.add(
                        "responses_inventory",
                        f"{where}.headers.{header}",
                        f"required deveria ser {str(required).lower()}: o firmware "
                        + ("sempre manda este cabeçalho" if required else "só manda este cabeçalho em uma das causas"),
                    )


def rule_password_barrier(doc: dict[str, Any], rep: Report) -> None:
    for section, name, method, op in iter_operations(doc):
        if section != "paths" or not name.startswith("/api/") or name in PASSWORD_BARRIER_EXEMPT:
            continue
        responses = op.get("responses")
        if not isinstance(responses, dict) or not responses:
            continue  # operation_responses reports it once
        where = f"{section}.{name}.{method}.responses.409"
        response = resolve_local(doc, responses.get("409"))
        media = as_dict(as_dict(as_dict(response).get("content")).get("application/json"))
        if "schema" not in media:
            rep.add(
                "password_barrier",
                where,
                "rota /api/* sem o 409 da barreira de troca de senha; use "
                "$ref: '#/components/responses/PasswordChangeRequired'",
            )
            continue
        try:
            schema = dereference_schema(doc, media["schema"])
            check_schema_cached(schema)
        except (KeyError, TypeError, ValueError, SchemaError):
            continue  # a broken $ref or schema is reported once, by refs_resolve or schemas_valid
        if not Draft202012Validator(schema).is_valid(PASSWORD_BARRIER_BODY):
            rep.add(
                "password_barrier",
                where,
                f"o schema do 409 recusa o corpo real da barreira, {json.dumps(PASSWORD_BARRIER_BODY)}",
            )


STRUCTURE_RULES: tuple[Callable[[dict[str, Any], Report], None], ...] = (
    rule_openapi_version,
    rule_top_level_shape,
    rule_info_fields,
    rule_path_item_shape,
    rule_object_keys,
    rule_parameter_fields,
    rule_operation_shape,
    rule_operation_id,
    rule_operation_id_unique,
    rule_operation_summary,
    rule_operation_responses,
    rule_response_status_code,
    rule_response_description,
    rule_path_params,
    rule_security_refs,
    rule_refs_present,
    rule_refs_resolve,
    rule_ref_target_kind,
    rule_schemas_valid,
    rule_schema_keywords,
    rule_operations_inventory,
    rule_responses_inventory,
    rule_password_barrier,
)


def structure_findings(doc: dict[str, Any]) -> list[Finding]:
    rep = Report()
    for rule in STRUCTURE_RULES:
        rule(doc, rep)
    return rep.findings


def validate_structure(doc: dict[str, Any]) -> None:
    findings = structure_findings(doc)
    if findings:
        raise SpecError(findings)


# Schemas check_schema already accepted, by repr. check_schema walks the whole 2020-12 metaschema on every call,
# and the mutation gate re-checks the same ~100 schemas for each of its mutants.
_VALID_SCHEMAS: set[str] = set()


def check_schema_cached(schema: Any) -> None:
    """Draft202012Validator.check_schema that remembers the schemas it accepted.

    Only successes are remembered, so a schema that fails is checked again every time and raises the same
    SchemaError as before: the verdict does not change, only the cost. The key is repr(schema) because, unlike
    json.dumps, it never raises on an odd YAML value and keeps 1, 1.0 and True (or an int key and a str one) apart.
    """
    key = repr(schema)
    if key in _VALID_SCHEMAS:
        return
    Draft202012Validator.check_schema(schema)
    _VALID_SCHEMAS.add(key)


def _x_max_bytes(validator: Any, limit: Any, instance: Any, schema: Any) -> Iterator[ValidationError]:
    """`x-max-bytes`: a limit in UTF-8 bytes, which JSON Schema cannot state.

    The firmware counts bytes (isValidName( ) is strlen( ) <= 15 or 31, the commit payload is String::length( ) <=
    6144) and maxLength counts characters: a name of 8 "ç" is 8 characters and 16 bytes. The keyword sits beside
    maxLength, which stays as the ceiling in characters (a string never has fewer bytes than characters), and this
    validator enforces it, so the samples can hold a limit that the plain 2020-12 vocabulary leaves loose.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        yield ValidationError(f"x-max-bytes deve ser um inteiro positivo, não {limit!r}")
    elif validator.is_type(instance, "string"):
        size = len(instance.encode("utf-8", errors="replace"))
        if size > limit:
            yield ValidationError(f"{size} bytes em UTF-8 passam do limite de {limit} bytes (x-max-bytes)")


# Draft202012Validator plus the x-max-bytes keyword. Every consumer that judges a payload against the contract
# (the samples here, the simulator's tests, tools/bench_openapi_parity.py) builds its validator through this class.
ByteAwareValidator: Any = validators.extend(Draft202012Validator, {"x-max-bytes": _x_max_bytes})


def build_validator(doc: dict[str, Any], schema_name: str) -> Any:
    raw = doc["components"]["schemas"][schema_name]
    resolved = dereference_schema(doc, raw)
    check_schema_cached(resolved)
    return ByteAwareValidator(resolved)


def build_body_validator(doc: dict[str, Any], target: RequestBodyOf | ResponseBodyOf) -> Any:
    """The validator of the schema that an operation declares for a request body or a response body (see RequestBodyOf
    and ResponseBodyOf), followed through a $ref to components/requestBodies or components/responses.

    A missing operation, body, status or media type raises KeyError (or TypeError for a node of the wrong shape): the
    caller turns that into a sample_schema finding, so deleting the body makes its samples fail instead of vanish.
    """
    operation = doc["paths"][target.path][target.method]
    if isinstance(target, RequestBodyOf):
        body = resolve_local(doc, operation["requestBody"])
    else:
        body = resolve_local(doc, operation["responses"][target.status])
    resolved = dereference_schema(doc, body["content"][target.media]["schema"])
    check_schema_cached(resolved)
    return ByteAwareValidator(resolved)


def _brief(exc: Exception) -> str:
    return str(exc.args[0] if exc.args else exc)[:160]


def build_parameter_validator(doc: dict[str, Any], target: ParameterOf) -> Any:
    """The validator of the schema that an operation (or its path item) declares for a parameter."""
    path_item = doc["paths"][target.path]
    operation = path_item[target.method]
    candidates = [*_parameters_of(doc, operation), *_parameters_of(doc, path_item)]
    for param in candidates:
        if param.get("name") == target.name and param.get("in") == target.location:
            resolved = dereference_schema(doc, param["schema"])
            check_schema_cached(resolved)
            return ByteAwareValidator(resolved)
    raise KeyError(f"Parameter {target.location}:{target.name} not found on {target.method.upper()} {target.path}")


def _absence_is_reported_elsewhere(doc: dict[str, Any], target: RequestBodyOf | ResponseBodyOf | ParameterOf) -> bool:
    """True when what a body target hangs from is absent and the inventory rules already report it.

    A deleted operation is one defect with one rule (operations_inventory), and so is a deleted status that the
    contract must document (responses_inventory): the samples aimed at their bodies must not pile a second finding on
    it. What the inventories do not list gets no such help: its absent samples are a sample_schema finding.
    """
    key = ("paths", target.path, target.method)
    if key not in EXPECTED_OPERATIONS:
        return False
    operation = as_dict(as_dict(doc.get("paths")).get(target.path)).get(target.method)
    if not isinstance(operation, dict):
        return True
    if isinstance(target, ResponseBodyOf):
        return target.status in EXPECTED_RESPONSES.get(key, {}) and target.status not in as_dict(operation.get("responses"))
    return False


def sample_findings(doc: dict[str, Any]) -> list[Finding]:
    rep = Report()
    built: dict[SampleTarget, Any] = {}

    def validator_for(target: SampleTarget) -> Any:
        # Built once per target: dereferencing and check_schema dominate the run time. A sample that cannot
        # be evaluated is a failure, never a skip.
        if target not in built:
            if not isinstance(target, str) and _absence_is_reported_elsewhere(doc, target):
                built[target] = None
                return None
            try:
                if isinstance(target, str):
                    built[target] = build_validator(doc, target)
                elif isinstance(target, ParameterOf):
                    built[target] = build_parameter_validator(doc, target)
                else:
                    built[target] = build_body_validator(doc, target)
            except (KeyError, TypeError, ValueError, SchemaError) as exc:
                rep.add("sample_schema", str(target), f"schema da amostra indisponível: {_brief(exc)}")
                built[target] = None
        return built[target]

    for target, sample in POSITIVE_CASES:
        validator = validator_for(target)
        if validator is None:
            continue
        try:
            validator.validate(sample)
        except ValidationError as exc:
            rep.add("positive_samples", str(target), f"amostra válida recusada: {exc.message[:160]}")

    for slug, target, sample, reason in NEGATIVE_CASES:
        validator = validator_for(target)
        if validator is None:
            continue
        try:
            validator.validate(sample)
        except ValidationError:
            continue
        rep.add(f"negative_{slug}", str(target), f"amostra inválida aceita ({reason}); restaure o limite no schema")
    return rep.findings


def validate_samples(doc: dict[str, Any]) -> tuple[int, int]:
    findings = sample_findings(doc)
    if findings:
        raise SpecError(findings)
    return len(POSITIVE_CASES), len(NEGATIVE_CASES)


def _fail(spec_name: str, findings: list[Finding]) -> int:
    print(f"FAIL: {spec_name} reprovado com {len(findings)} achado(s):", file=sys.stderr)
    for finding in findings:
        print(f"  {finding}", file=sys.stderr)
    return 1


def main() -> int:
    spec_path = Path(__file__).resolve().parent / "simut-api.yaml"
    try:
        text = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"FAIL: não foi possível ler {spec_path}: {exc}", file=sys.stderr)
        return 2
    try:
        doc, findings = load_spec(text)
    except yaml.YAMLError as exc:
        print(f"FAIL: {spec_path.name} não é YAML válido: {exc}", file=sys.stderr)
        return 2
    except SpecError as exc:
        return _fail(spec_path.name, exc.findings)
    findings = [*findings, *structure_findings(doc), *sample_findings(doc)]
    if findings:
        return _fail(spec_path.name, findings)

    inline_count = sum(
        1
        for where, node in iter_schema_roots(doc)
        if not where.startswith("components.schemas.") and not (isinstance(node, dict) and "$ref" in node)
    )
    print(
        f"OK: {spec_path.name} validado — {sum(1 for _ in iter_operations(doc))} operações, "
        f"{len(doc['components']['schemas'])} schemas (+{inline_count} inline), "
        f"{len(POSITIVE_CASES)} casos positivos e {len(NEGATIVE_CASES)} negativos, {len(RULES)} regras."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
