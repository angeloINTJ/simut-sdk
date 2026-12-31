#!/usr/bin/env python3
"""Local HTTP simulator for SIMUT devices (Python stdlib only)."""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import math
import os
import re
import secrets
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# Permission bitmasks
PERM_DASHBOARD = 0x0001
PERM_HISTORY = 0x0002
PERM_LOGS = 0x0004
PERM_SYS_CONFIG = 0x0008
PERM_NET_CONFIG = 0x0010
PERM_FILE_READ = 0x0020
PERM_FILE_UPLOAD = 0x0040
PERM_FILE_DELETE = 0x0080
PERM_USER_MGR = 0x0100
PERM_CALIB = 0x0200
PERM_ALARM_LIMITS = 0x0400
PERM_ALARM_BLOCK = 0x0800
PERM_MAINT = 0x1000
PERM_DISPLAY_VIEW = 0x2000
PERM_TERMINAL_VIEW = 0x4000
LEGACY_ALL_BITS = 0x1FFF
PERM_ALL_BITS = LEGACY_ALL_BITS | PERM_DISPLAY_VIEW | PERM_TERMINAL_VIEW
PERM_FULL_ADMIN = 0xFFFF

COMMIT_ENTRY_PERMS = PERM_SYS_CONFIG | PERM_NET_CONFIG | PERM_USER_MGR

MAX_USERS = 32
# The firmware versions the simulator reproduces, newest first; the first is the default (--firmware). v3.1.1-pro
# changed no route, field or answer of the API (its web and API sources are those of v3.1.0-pro, compared on
# 2026-12-13), so every _since("3.1.0-pro") behaviour holds for it as well. v3.2.4-pro (2026-12-20) adds 503 with
# Retry-After: 60 during post-OTA trial hold on commit_all and syncs paired DS18B20 names into /calib.csv on
# commit_all slots/calib. v3.2.6-pro (2026-12-26) includes v3.2.5-pro's GET /api/status?sensor=<slot>, sys.mcut /
# metr.tmn / metr.tmx and POST /api/action?op=tel_sync 503 low_rssi below -88 dBm (without Retry-After), and fixes
# tot counting for every sensor family.
FIRMWARE_VERSIONS = ("3.4.1-pro", "3.4.0-pro", "3.3.1-pro", "3.3.0-pro", "3.2.6-pro", "3.2.4-pro", "3.1.1-pro", "3.1.0-pro", "3.0.4-pro")
# v3.1.0-pro: every device carries an account of this name for the company's server, created with this mask (7433,
# RECOMMENDED_SERVICE_ACCOUNT of the SDK).
SERVER_ACCOUNT = "server"
SERVER_ACCOUNT_PERMS = 0x1D09
# v3.1.0-pro: how many files the event log is kept in (log_n), and its range. The board keeps it in a byte that no factory
# default writes: it is 0 until log_n is first saved, and 0 (or any count out of range) reads as 6.
LOG_N_DEFAULT = 6
LOG_N_MIN = 2
LOG_N_MAX = 64

MAX_SENSORS = 16
MAX_SESSION_SLOTS = 3
SESSION_IDLE_SEC = 900.0
NONCE_TTL_SEC = 60.0
MAX_LOGIN_IP_SLOTS = 8
# The name of the session cookie, and of the prefix the board puts in front of a Bearer token before it compares
SESSION_COOKIE = "SIMUTSESS"
MAINT_MAX_SEC = 30 * 24 * 3600
# isRateLimited(5000) of handleApiCalibPost: one request per client IP every 5 s (flash-heavy route)
CALIB_MIN_INTERVAL_SEC = 5.0
# AUTH_FAIL_CAP (SystemDefs_Network.h): the consecutive-failure counter saturates here instead of running free
AUTH_FAIL_CAP = 12
# SIMUT_BODY_BUDGET_MS of the Arduino WebServer (Parsing.cpp): a wall-clock budget for the WHOLE body, counted from
# the end of the headers. It is not a per-read timeout: a peer that sends one byte just under it still loses the
# connection when the 15 s are spent.
REQUEST_TIMEOUT_SEC = 15.0
# SIMUT_PARSE_BUDGET_MS (Parsing.cpp): the same kind of budget, 3 s, for the request line plus ALL the headers,
# counted from the first byte of the request.
PARSE_BUDGET_SEC = 3.0
# HTTP_MAX_DATA_WAIT of the Arduino WebServer (WebServerTemplate.h): a keep-alive connection with no next request is
# dropped after 5 s. Clients must cope with a pooled connection that dies right when they reuse it (the Java SDK
# resends a request that got no answer byte). The firmware's 30 ms drop while another client waits is not emulated.
IDLE_KEEPALIVE_SEC = 5.0

TEMP_PASS_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # noqa: S105 - alphabet, not a secret
# Upper bound for any request body; real firmware buffers are far smaller (commit_all _payload <= 6144).
MAX_BODY_BYTES = 65536
# fullmatch, never match + "$": "$" also accepts a trailing newline, isValidHwId() does not
HWID_RE = re.compile(r"[A-Za-z0-9_-]{1,15}")
FLOAT_STRICT_RE = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
# The HTTP-mode password digest: the firmware only checks length() == 64, not that it is hex (Auth.cpp)
PASSWORD_DIGEST_LEN = 64

CHANNEL_UNITS = {"temp": "°C", "hum": "%", "press": "hPa", "lux": "lx"}
CHANNEL_RANGES: dict[str, tuple[float, float]] = {
    "temp": (-327.68, 327.66),
    "hum": (0.0, 102.3),
    "press": (0.0, 1638.3),
    "lux": (0.0, 167772.15),
}

SENSOR_TYPES: dict[int, dict[str, Any]] = {
    1: {"t": 1, "n": "DS18B20", "nv": 1, "ch": 1, "sn": True, "pins": ["1-Wire"], "channels": ["temp"]},
    2: {"t": 2, "n": "DHT22", "nv": 2, "ch": 3, "sn": False, "pins": ["Data"], "channels": ["temp", "hum"]},
    3: {"t": 3, "n": "BME280", "nv": 3, "ch": 7, "sn": False, "pins": ["SDA", "SCL"], "channels": ["temp", "hum", "press"]},
    5: {"t": 5, "n": "BMP280", "nv": 2, "ch": 5, "sn": False, "pins": ["SDA", "SCL"], "channels": ["temp", "press"]},
}

PIN_MAX_BY_KB = {1: 16, 2: 12, 3: 8}

# The /api/ routes a session under a forced password change may still reach on firmware 3.0.4-pro.
# Equality only, never a prefix, exactly as the firmware compares them.
FORCED_CHANGE_ALLOWED_URIS = frozenset(
    {
        "/api/force_chpass",
        "/api/logout",
        "/api/login",
        "/api/login_init",
        "/api/lang",
        "/api/logcodes",
        "/api/perms",
    }
)


def forced_change_blocks_api(uri: str, has_session: bool, must_change: bool) -> bool:
    """True means answer 409 and never run the handler, as the firmware's barrier does."""
    is_data_route = uri.startswith("/api/") or uri in ("/download", "/metrics")
    if not is_data_route or not has_session or not must_change:
        return False
    return uri not in FORCED_CHANGE_ALLOWED_URIS


class DeviceRebootingError(ConnectionResetError):
    """Raised when a non-/_sim/ request arrives during the simulated reboot window."""


def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {token}")


def _loads_strict_json(raw: str) -> Any:
    """json.loads that rejects NaN/Infinity (Python accepts them by default; RFC 8259 and the firmware do not)."""
    return json.loads(raw, parse_constant=_reject_non_finite_json)


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except OverflowError:  # a JSON integer beyond the double range
        return False


def _is_json_int(val: Any) -> bool:
    """A JSON integer. bool is a subclass of int in Python, so isinstance(True, int) holds and `"t": true` was read as
    type 1 (and stored as a boolean, which /api/sensors then printed). The board reads the token "true" with
    parseIntStrict(), which refuses it."""
    return isinstance(val, int) and not isinstance(val, bool)


def parse_int_strict(text: str) -> int | None:
    """parseIntStrict() (SystemDefs_Validate.h), None being its false: an optional sign, then ASCII digits and
    nothing else, and the value must fit an int32. int() is a different reader: it takes "1_0", surrounding spaces and
    the digits of other scripts, so `slot=1_0` would have been slot 10 here and a 400 on the board. Note that "+1" and
    "-0" ARE numbers for the board."""
    if not text:
        return None
    neg = text[0] == "-"
    start = 1 if text[0] in "+-" else 0
    if start == len(text):  # a sign alone
        return None
    limit = 2**31 if neg else 2**31 - 1  # |INT32_MIN| / INT32_MAX, as in the firmware loop
    acc = 0
    for ch in text[start:]:
        if not "0" <= ch <= "9":  # code points, so "١" (U+0661) and "１" (U+FF11) are not digits
            return None
        digit = ord(ch) - 48
        if acc > (limit - digit) // 10:  # acc * 10 + digit would leave int32
            return None
        acc = acc * 10 + digit
    return -acc if neg else acc


def _json_token(val: Any) -> str | None:
    """The text jsonRawToken() (WebJsonSlice.h) hands to parseIntStrict()/parseBoolStrict() for a decoded JSON value: quoted or bare it
    is the same characters. A float, null, list or object has no spelling those parsers take (a "." or "e" is no digit,
    "null" is neither a number nor a boolean), so None stands for all of them."""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, str):
        return val
    return None


def _json_int(val: Any) -> int | None:
    """parseIntStrict(jsonRawToken(...)) (WebJsonSlice.h, SystemDefs_Validate.h) on a decoded JSON value, None
    being its false. jsonRawToken() drops the quotes of a quoted value, so 2 and "2" are the same characters for it ("the page
    sends `"tz":-3` and the CLI-shaped payloads send `"tz":"-3"`", WebJsonSlice.h) and parseIntStrict() is what decides:
    an optional sign and ASCII digits, nothing else, and the value fits an int32. What it refuses (true, 2.0, "2.0", " 2", null)
    is None for every reader of an integer that goes through it: getInt() (slots[].i and slots[].t), sys.tz, the
    pin policy, alarms.sensors[].idx, alarms.sounds and the users ids."""
    tok = _json_token(val)
    return None if tok is None else parse_int_strict(tok)


def _json_flag(val: Any) -> bool | None:
    """jsonFlag() (WebJsonSlice.h) = parseBoolStrict() (SystemDefs_Validate.h) on the raw token: true or false
    in any case, or the single characters 1 and 0, bare or quoted. None means unreadable, and then the board keeps the
    stored value."""
    tok = _json_token(val)
    if tok is None:
        return None
    if tok in ("0", "1"):
        return tok == "1"
    if tok.isascii() and tok.lower() in ("true", "false"):  # asciiEqualsCi(): ASCII letters only
        return tok.lower() == "true"
    return None


def _json_uint(val: Any, hi: int) -> int | None:
    """A whole number from 0 to hi through parseIntStrict() on the raw token, as the board reads alarms.sounds ("70"
    counts, 70.0 and true do not). None means unreadable: the board keeps the stored value AND names the field in "rejected"."""
    num = _json_int(val)
    return num if num is not None and 0 <= num <= hi else None


PIN_UNUSED = 255  # PIN_UNUSED of the firmware: a pin position that holds no GPIO
MAX_SENSOR_PINS = 4  # MAX_SENSOR_PINS: the pin positions of a slot


def _read_pins(val: Any) -> list[int] | None:
    """getPins() (WebManager_Commit.cpp) on a decoded JSON value: the four pins of a slot, from the first four items of the
    list and PIN_UNUSED for each one the list does not reach. The loop stops at the fourth (`idx < MAX_SENSOR_PINS`), so a fifth item
    is never read, not even to be refused. None stands for the board's false: `p` is no list, or one of those four items is no JSON
    integer (true, 255.0, null, and a quoted "3": the board takes the text between the commas as it is, with no jsonRawToken(), so
    the quotes make it no number for it either). The board then keeps the stored pins under a 200; this simulator refuses it with a
    400 (README, "Divergências conhecidas")."""
    if not isinstance(val, list):
        return None
    pins: list[int] = []
    for item in val[:MAX_SENSOR_PINS]:
        if not _is_json_int(item):
            return None
        pins.append(item)
    return pins + [PIN_UNUSED] * (MAX_SENSOR_PINS - len(pins))


def _melody_index(val: Any) -> int:
    """extractMelIdx() (WebManager_Commit.cpp): constrain(substring.toInt(), 0, 5), toInt() being atol() on the text
    after the colon. A number is clamped (a decimal is cut, as atol stops at the "."); anything that does not START
    with a digit or a sign (a quoted "3", null, true, a list) reads as 0, which is stored: unlike the volumes this
    reader neither keeps the old value nor reports. Not emulated: atol reads the "1" of `1e1`, a JSON parser gives 10."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    if isinstance(val, float) and not math.isfinite(val):
        return 0
    return max(0, min(5, int(val)))


# The keys of alarms.sounds and how the board reads each one (bloco "Sounds" of WebManager_Commit.cpp)
SOUND_FLAG_KEYS = ("touch", "confirm", "error", "alarm", "web", "attention", "mute")
SOUND_VOLUME_KEYS = ("volume", "alarmVolume")
SOUND_MELODY_KEYS = ("melTouch", "melConfirm", "melError", "melAlarm", "melAttention")


def _content_length_like_the_board(raw: str | None) -> int:
    """headerValue.toInt() of Parsing.cpp, which is atol(): leading whitespace, an optional sign, then the digits it
    can use, and 0 for anything else ("abc" is 0, "12abc" is 12). A value of 0 or less is a request without a body."""
    match = re.match(r"[ \t\n\v\f\r]*([+-]?)([0-9]+)", raw or "")
    if not match:
        return 0
    digits = match.group(2).lstrip("0")
    # atol() saturates instead of failing, and int() of thousands of digits raises: cap the text first
    magnitude = 2**31 - 1 if len(digits) > 10 else min(int(digits or "0"), 2**31 - 1)
    return -magnitude if match.group(1) == "-" else magnitude


def is_valid_hw_id(hw_id: str) -> bool:
    """isValidHwId(): 1..15 characters of [A-Za-z0-9_-], nothing else (no trailing newline)."""
    return HWID_RE.fullmatch(hw_id) is not None


class _JsonFloat(float):
    """A JSON number with a fraction or an exponent that keeps its token. The firmware reads an alarm limit from the raw
    text (jsonLimitValue(), WebJsonSlice.h): 5.0E-4 and 0.30000000000000004 are no number to it, although
    json.loads makes 0.0005 and 0.3 of them. Everywhere else it is the float it always was."""

    token: str = ""


def _json_float(token: str) -> float:
    """parse_float for the commit_all payload: the value, with the token as written."""
    value = _JsonFloat(token)
    value.token = token
    return value


def _limit_value(val: Any) -> tuple[str, float]:
    """jsonLimitValue(): what one limit value says. ("num", x) is a limit, ("absent", 0) keeps the stored bound
    (null or empty) and ("bad", 0) is present but is not a number. Like the firmware it reads the token, quoted or not
    (parseFloatStrict(): [+-]digits[.digits], at most 15 digits), so a quoted number counts as a number and an exponent
    does not; a boolean, a non-finite value or anything structured is no number either."""
    if val is None:
        return "absent", 0.0
    if isinstance(val, _JsonFloat):
        return _limit_value(val.token)
    if _is_json_int(val) and len(str(abs(val))) > 15:  # json.loads keeps every digit of an integer token
        return "bad", 0.0
    if isinstance(val, str):
        tok = val.strip()
        if tok in ("", "null"):
            return "absent", 0.0
        digits = sum(ch.isdigit() for ch in tok)
        if FLOAT_STRICT_RE.fullmatch(tok) and digits <= 15:  # parseFloatStrict(): at most 15 digits
            return "num", float(tok)
        return "bad", 0.0
    if _is_finite_number(val):
        return "num", float(val)
    return "bad", 0.0


def _limit_pair(pair: Any) -> list[tuple[str, float]] | None:
    """jsonLimitPair(): "<channel>":[lo,hi] is two limit values or it is refused as a whole (None)."""
    if not isinstance(pair, list) or len(pair) != 2:
        return None
    bounds = [_limit_value(v) for v in pair]
    if any(kind == "bad" for kind, _ in bounds):
        return None
    return bounds


def parse_request_args(data: str) -> list[tuple[str, str]]:
    """HTTPServer::_parseArguments + urlDecode: split on "&", drop an entry without "=" (the firmware logs "arg
    missing value" and skips it), decode "+" and "%XX" in key and value. A list, not a dict: lookups take the
    first match, as HTTPServer::arg() does."""
    out: list[tuple[str, str]] = []
    for part in data.split("&"):
        key, sep, value = part.partition("=")
        if sep:
            out.append((urllib.parse.unquote_plus(key), urllib.parse.unquote_plus(value)))
    return out


def request_args(method: str, query: str, headers: dict[str, str], body: bytes) -> list[tuple[str, str]]:
    """The argument list the handlers see (Parsing.cpp _parseRequest). The query comes first. A POST-like request
    with a body adds, depending on its Content-Type, either the urlencoded fields or ONE argument called "plain"
    holding the whole body. The type is matched the way the framework does: header name case-insensitive, value
    trimmed and compared with startsWith (case-sensitive), so "application/x-www-form-urlencoded; charset=UTF-8"
    is a form and anything else (JSON, text/plain, no header at all) is "plain"."""
    args = parse_request_args(query)
    if method not in ("POST", "PUT", "PATCH", "DELETE") or not body:
        return args  # GET (and OPTIONS) never read a body
    content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), "").strip()
    text = body.decode("utf-8", errors="replace")
    if content_type.startswith("application/x-www-form-urlencoded"):
        return args + parse_request_args(text)
    return args + [("plain", text)]


def _first_wins(args: list[tuple[str, str]]) -> dict[str, str]:
    """arg(name) of the firmware: the first argument with that name (so a query value shadows the body's)."""
    out: dict[str, str] = {}
    for key, value in args:
        out.setdefault(key, value)
    return out


def sanitize_name(name: str) -> str:
    """sanitizeName() of WebManager_Calib.cpp: control characters, comma, quote and backslash become a space
    (a lone surrogate too: it cannot be a byte the firmware would store)."""
    return "".join(" " if (ord(ch) < 32 or ch in ',"\\' or 0xD800 <= ord(ch) <= 0xDFFF) else ch for ch in name)


def _c_string_field(item: dict[str, Any], key: str, size: int) -> str:
    """jsonExtractCStr(): the value of a JSON string field cut to size-1 bytes; anything else reads as empty."""
    val = item.get(key)
    if not isinstance(val, str):
        return ""
    return val.encode("utf-8", errors="replace")[: size - 1].decode("utf-8", errors="ignore")


# String::trim() of ArduinoCore-API removes isspace() bytes and nothing else, and in the C locale those are these six
# characters. str.strip() with no argument also removes U+00A0, U+0085, U+3000 and the control characters 0x1C-0x1F, so a
# name the board keeps whole (a no-break space) or refuses (a control byte) came out of the simulator trimmed and valid.
BOARD_BLANKS = " \t\n\v\f\r"


# What tolower() folds in the C locale: A-Z and nothing else, byte by byte
_ASCII_FOLD = {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}


def equals_ignore_case_ascii(left: str, right: str) -> bool:
    """String::equalsIgnoreCase() of the framework (ArduinoCore-API String.cpp:472-483): the same length, then tolower() on
    each BYTE in the C locale, so only A-Z fold. str.lower() folds every script ("É" == "é", "K" of the Kelvin sign == "k"),
    which makes two names one that the board keeps apart."""
    return left.translate(_ASCII_FOLD) == right.translate(_ASCII_FOLD)


def _json_string(val: Any) -> str:
    """jsonExtractStringValue() (WebManager_Commit.cpp): the text of a JSON string and "" for anything else (null, a
    number, a boolean, a list or an object). str() of a non-string made the account "None" out of `"name": null` and a PIN
    out of `"pin": 482913`; for the board both are the empty string, which an add refuses (a name) or ignores (a PIN)."""
    return val if isinstance(val, str) else ""


def _is_digest_length(text: str) -> bool:
    """String::length() == 64 on the firmware counts bytes, whatever they are."""
    return len(text.encode("utf-8", errors="replace")) == PASSWORD_DIGEST_LEN


def sha256_latin1(plain: str) -> str:
    return hashlib.sha256(plain.encode("latin-1")).hexdigest()


def is_valid_name(name: str, max_bytes: int = 31) -> bool:
    if not name:
        return False
    try:
        raw = name.encode("utf-8")
    except UnicodeEncodeError:  # lone surrogate (JSON "\\ud800"): no byte string the firmware could store
        return False
    if len(raw) > max_bytes:
        return False
    for ch in name:
        if ord(ch) < 32 or ch in ('"', "\\"):
            return False
    return True


def is_valid_password_policy(plain: str) -> bool:
    if not plain or len(plain) < 8:
        return False
    has_letter = False
    has_digit = False
    for ch in plain:
        code = ord(ch)
        if code > 0xFF:
            return False
        if ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            has_letter = True
        elif "0" <= ch <= "9":
            has_digit = True
    return has_letter and has_digit


def is_valid_pin_policy(pin_min: int, pin_kb: int, pin_alpha: int) -> bool:
    if pin_kb not in PIN_MAX_BY_KB or pin_alpha not in (0, 1):
        return False
    return 4 <= pin_min <= PIN_MAX_BY_KB[pin_kb]


def is_valid_pin(pin: str, pin_min: int, pin_kb: int, pin_alpha: int) -> bool:
    max_len = PIN_MAX_BY_KB.get(pin_kb, 8)
    if not (pin_min <= len(pin) <= max_len):
        return False
    for ch in pin:
        if "0" <= ch <= "9":
            continue
        if pin_alpha == 1 and ("A" <= ch <= "Z"):
            continue
        return False
    return True


def _log_n_read(stored: int) -> int:
    """The count a stored log_n byte stands for: itself when it is 2..64, the default 6 otherwise (0, never saved)."""
    return stored if LOG_N_MIN <= stored <= LOG_N_MAX else LOG_N_DEFAULT


def _version_key(ver: str) -> tuple[int, ...]:
    """"3.1.0-pro" is (3, 1, 0): the numbers before the suffix, compared in order."""
    return tuple(int(part) for part in ver.split("-", 1)[0].split("."))


def valid_layout(layout: str, *, memory_panel: bool) -> bool:
    if not layout:
        return True
    parts = layout.split(";")
    if len(layout) > 192 or len(parts) > 4:
        return False
    columns, widths, hidden, heights = parts + [""] * (4 - len(parts))
    panels = columns.replace("/", ",").split(",")
    ids = set(panels)
    allowed = {"info", "metr", "sens", "disp", "sys", "tel"}
    if memory_panel:
        allowed.add("mem")
    # The seventh panel shares a column. The limit remains six columns.
    if columns.count("/") >= 6 or len(ids) != len(panels) or not ids <= allowed:
        return False

    def within(value: str, lo: int, hi: int) -> bool:
        return bool(re.fullmatch("[0-9]{1,4}", value)) and lo <= int(value) <= hi

    if widths and (widths.count(",") != columns.count("/") or not all(within(w, 5, 100) for w in widths.split(","))):
        return False
    if hidden:
        names = hidden.split(",")
        if len(set(names)) != len(names) or not set(names) <= ids:
            return False
    if heights:
        for entry in heights.split(","):
            panel, _, pixels = entry.partition(":")
            if panel not in ids or not within(pixels, 120, 1200):
                return False
            ids.remove(panel)
    return True


@dataclass
class Terminal:
    capacity: int
    active: bool = False
    level: int = 1
    last_poll: float = 0
    next_seq: int = 1
    dropped: int = 0
    items: list[dict[str, Any]] = field(default_factory=list)

    def clear(self) -> None:
        # Clearing the buffer preserves the cursor held by other sessions. Only start resets it.
        self.items.clear()
        self.dropped = 0

    def stop(self) -> None:
        self.active = False
        self.clear()

    def expire(self) -> None:
        if self.active and time.monotonic() - self.last_poll >= 60:
            self.stop()

    def push(self, **entry: Any) -> None:
        self.expire()
        if not self.active or entry.get("lvl", self.level) < self.level:
            return
        if len(self.items) == self.capacity:
            self.items.pop(0)
            self.dropped += 1
        self.items.append({"seq": self.next_seq, **entry})
        self.next_seq += 1


@dataclass
class Monitor(Terminal):
    """Generate deterministic samples on demand, without a background thread per simulated device."""

    last_sample: float = 0
    samples: int = 0

    def clear(self) -> None:
        super().clear()
        self.samples = 0
        self.last_sample = time.monotonic()

    def sample(self, channel: str, boot: float, *, initial: bool = False) -> None:
        if not self.active:
            return
        now = time.monotonic()
        if initial:
            self.last_sample = now - 1
        # Expiration runs before catch-up, so a suspended client cannot trigger unbounded work.
        while now - self.last_sample >= 1:
            self.last_sample += 1
            self.samples += 1
            up = int((self.last_sample - boot) * 1000) & 0xffffffff
            if channel == "mem":
                self.push(up=up, u=65536, pk=67584, lb=49152, ch=3, tr=16384, ma=2048,
                          al=4, fr=4, fl=0, pt=1, pc=0)
            else:
                self.push(up=up, er=1, pr=1, eb=4096, pb=256, tu=2500, mu=2100,
                          ov=1, ex=0, mt=1, mo=1, mf=1048576)

    def details(self, channel: str) -> dict[str, Any]:
        # Totals and wear cover the whole capture, including entries evicted from the ring.
        n = self.samples
        if channel == "mem":
            return {"sram": 270336, "stat": 139264, "htot": 131072,
                    "sum": {"pk": 67584 if n else 0, "ml": 49152 if n else 0, "mf": 250 if n else 0,
                            "fl": 0, "pt": int(bool(n)), "pc": 0}}
        return {"fso": 1048576, "fss": 1048576, "hm": [[0, min(n, 255)]] if n else [],
                "sum": {"er": n, "pr": n, "eb": n * 4096, "pb": n * 256, "mu": 2100 if n else 0,
                        "ov": n, "ex": 0, "mt": int(bool(n)), "mo": int(bool(n)), "mf": 1048576 if n else 0}}


@dataclass
class UserRecord:
    slot: int
    active: bool
    name: str
    pass_hash: str
    perms: int
    must_change_password: bool = False
    pin_hash: str = ""
    must_change_pin: bool = False
    # A preference follows the account through a reset, but never a replacement in the same slot.
    dashboard_layout: str = ""


@dataclass
class SessionRecord:
    token: str
    user_id: int
    username: str
    perms: int
    last_activity: float
    slot: int  # its index in the board's _activeSessions[3]: the order a token is looked for in (see _find_session)


@dataclass
class IpLoginState:
    ip: str
    nonce: str = ""
    nonce_created_at: float = 0.0
    prev_nonce: str = ""
    prev_nonce_created_at: float = 0.0
    fail_count: int = 0
    lockout_until: float = 0.0
    last_activity: float = 0.0


@dataclass
class HttpResponse:
    status: int
    body: bytes
    content_type: str = "application/json; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)


def json_resp(status: int, payload: Any, headers: dict[str, str] | None = None) -> HttpResponse:
    # errors="replace": a lone surrogate (JSON "\\ud800") cannot be UTF-8; it must not turn a stored value into a
    # response that can never be built again.
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8", errors="replace")
    return HttpResponse(status=status, body=body, content_type="application/json; charset=utf-8", headers=headers or {})


def text_resp(status: int, text: str, headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status=status, body=text.encode("utf-8"), content_type="text/plain; charset=utf-8", headers=headers or {})


class SimutDevice:
    """In-memory SIMUT device state machine."""

    def __init__(
        self,
        uid: str = "SIMU000000000001",
        name: str = "simut-sim",
        ver: str = FIRMWARE_VERSIONS[0],
        env: str = "releasetwo",
        https_mode: bool = False,
        reboot_ms: int = 800,
        webhook_url: str | None = None,
        cors_origin: str | None = None,
        admin_pass: str = "admin1234",  # noqa: S107 - simulator test default
        service_pass: str = "servidor1234",  # noqa: S107 - simulator test default
        t_key: str = "simut-secret",
    ) -> None:
        if ver not in FIRMWARE_VERSIONS:
            raise ValueError(f"firmware {ver!r} is not one the simulator reproduces: {', '.join(FIRMWARE_VERSIONS)}")
        self.uid = uid
        self.initial_name = name
        self.ver = ver
        self.env = env
        self.https_mode = https_mode
        self.reboot_ms = reboot_ms
        self.webhook_url = webhook_url
        self.cors_origin = cors_origin
        self.admin_pass = admin_pass
        self.service_pass = service_pass
        self.t_key = t_key
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._boot_time = time.monotonic()
            self._reboot_until = 0.0
            self._touch_until = 0.0
            self._trial_hold = False
            self._scan_until = 0.0
            self._scan_ready = False
            self._alarm_seq = 0
            # /calib.csv survives a reboot independently of the configuration CRC.
            self._calib_blocked: set[int] = set()
            self._calib_version = self._now_epoch()
            self._calib_names_by_rom: dict[str, str] = {"28FF641E8016034A": "Câmara 1"}
            self._sessions: list[SessionRecord] = []
            self._terminals = self._new_terminals()
            self._ip_states: list[IpLoginState] = []
            # Runtime clock state, not the ntp_enabled config flag: POST /_sim/ntp flips it and it drives
            # the "ntp" field of /api/status and /api/perms and the 503 of /api/calib.
            self._ntp_synced = True
            self._rssi = -55
            self._mcu_temp = 34.5
            self._rate_limits: dict[str, float] = {}  # client IP -> monotonic time of its last rate-limited request
            self._logins = 0  # successful /api/login since the last reset, for GET /_sim/state

            self._cfg: dict[str, Any] = {
                "name": self.initial_name,
                "tz": -3,
                "log": True,
                "res": 12,
                "s_int": 2000,
                "t_transport": 0,
                "t_sec": False,
                "t_cert": False,
                "t_key": self.t_key,
                "t_srv": "",
                "t_port": 0 if self._since("3.1.0-pro") else 80,
                "t_path": "/telemetry",
                "t_int": 1,
                "t_bat": 250,
                "t_mode": 0,
                "ntp_enabled": True,
                "pin_min": 4,
                "pin_kb": 3,
                "pin_alpha": 0,
                "sounds": {
                    "touch": True,
                    "confirm": True,
                    "error": True,
                    "alarm": True,
                    "web": False,
                    "attention": True,
                    "mute": False,
                    "volume": 70,
                    "alarmVolume": 100,
                    "melTouch": 0,
                    "melConfirm": 1,
                    "melError": 2,
                    "melAlarm": 3,
                    "melAttention": 4,
                },
                "slots": self._default_slots(),
            }
            if self._since("3.1.0-pro"):
                self._cfg["log_n"] = 0  # the stored byte: never saved, read as 6
            # What the flash holds. _nosave=1 changes only the running copy, and a reboot brings this one back.
            self._cfg_persisted = copy.deepcopy(self._cfg)

            self._users: list[UserRecord | None] = [None] * MAX_USERS
            self._users[0] = UserRecord(
                slot=0,
                active=True,
                name="admin",
                pass_hash=sha256_latin1(self.admin_pass),
                perms=PERM_FULL_ADMIN,
                must_change_password=False,
                pin_hash=self._hash_pin("1234"),
                must_change_pin=True,
            )
            self._users[1] = UserRecord(
                slot=1,
                active=True,
                name="servidor",
                pass_hash=sha256_latin1(self.service_pass),
                perms=7945,
                must_change_password=False,
            )
            self._ensure_server_account()

    def _new_terminals(self) -> dict[str, Terminal]:
        channels = {"syslog": Terminal(12), "tel": Terminal(4)}
        if self._since("3.3.1-pro"):
            channels.update(mem=Monitor(60), flash=Monitor(60))
        return channels

    def _since(self, version: str) -> bool:
        """Whether the firmware reproduced is `version` or newer: the one question every version-dependent rule asks."""
        return _version_key(self.ver) >= _version_key(version)

    @staticmethod
    def _server_slot(users: list[UserRecord | None]) -> int:
        """The server account of v3.1.0-pro: the lowest active slot from 1 named "server" in any ASCII case, or -1. With two
        such accounts the lower one is the server and the other an ordinary account."""
        for i in range(1, MAX_USERS):
            u = users[i]
            if u and u.active and equals_ignore_case_ascii(u.name, SERVER_ACCOUNT):
                return i
        return -1

    def _ensure_server_account(self) -> None:
        """What v3.1.0-pro does at every load of the configuration. An account named "server" is adopted: it keeps its
        password and its bits and loses its panel PIN. Without one, the account is created in the first free slot from 1,
        with 7433, a password nobody knows, a forced change and no PIN; with no free slot, nothing is created. The
        simulator's factory state puts it in slot 2, after admin and servidor."""
        if not self._since("3.1.0-pro"):
            return
        slot = self._server_slot(self._users)
        if slot > 0:
            adopted = self._users[slot]
            assert adopted is not None
            adopted.pin_hash = ""
            adopted.must_change_pin = False
            return
        free = next((i for i in range(1, MAX_USERS) if (u := self._users[i]) is None or not u.active), -1)
        if free < 0:
            return
        self._users[free] = UserRecord(
            slot=free,
            active=True,
            name=SERVER_ACCOUNT,
            pass_hash=sha256_latin1(secrets.token_urlsafe(24)),
            perms=SERVER_ACCOUNT_PERMS,
            must_change_password=True,
        )

    def _default_slots(self) -> list[dict[str, Any]]:
        slots: list[dict[str, Any]] = []
        for i in range(MAX_SENSORS):
            slots.append(
                {
                    "i": i,
                    "a": False,
                    "t": 0,
                    "p": [255, 255, 255, 255],
                    "rom": "0000000000000000",
                    "hwId": "",
                    "name": "",
                    "al": False,
                    "lim": {"temp": [0.0, 40.0], "hum": [20.0, 80.0], "press": [0.0, 1638.3], "lux": [0.0, 167772.15]},
                    "dec": {"temp": 2, "hum": 1, "press": 1},
                    "maint_until": 0,
                    "pe": 0,
                    "readings": {"temp": 22.0, "hum": 50.0, "press": 1013.0},
                }
            )
        slots[0].update(
            {
                "a": True,
                "t": 1,
                "p": [0, 255, 255, 255],
                "rom": "28FF641E8016034A",
                "hwId": "STM0001",
                "name": "Câmara 1",
                "al": True,
                "lim": {"temp": [2.0, 8.0], "hum": [20.0, 80.0], "press": [0.0, 1638.3], "lux": [0.0, 167772.15]},
                "readings": {"temp": 4.25},
            }
        )
        slots[1].update(
            {
                "a": True,
                "t": 2,
                "p": [3, 255, 255, 255],
                "hwId": "STH0001",
                "name": "Ambiente",
                "al": True,
                "lim": {"temp": [18.0, 26.0], "hum": [30.0, 70.0], "press": [0.0, 1638.3], "lux": [0.0, 167772.15]},
                "readings": {"temp": 23.10, "hum": 55.2},
            }
        )
        slots[2].update(
            {
                "a": True,
                "t": 5,
                "p": [4, 5, 255, 255],
                "hwId": "STB0001",
                "name": "Sala Técnica",
                "al": True,
                "lim": {"temp": [15.0, 30.0], "hum": [20.0, 80.0], "press": [950.0, 1050.0], "lux": [0.0, 167772.15]},
                "readings": {"temp": 24.30, "press": 1012.5},
            }
        )
        return slots

    def _has_panel(self) -> bool:
        return self.env not in ("alpha", "air")

    def _hash_pin(self, pin: str) -> str:
        return hashlib.sha256(f"{self.uid}:{pin}".encode()).hexdigest()

    def _cfg_crc(self) -> str:
        users_snapshot = [
            {
                "slot": u.slot,
                "name": u.name,
                "perms": u.perms,
                "pin_hash": u.pin_hash,
                "pass_hash": u.pass_hash,
                "mc": u.must_change_password,
            }
            for u in self._users
            if u and u.active
        ]
        blob = json.dumps({"cfg": self._cfg, "users": users_snapshot}, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return f"{zlib.crc32(blob) & 0xFFFFFFFF:08X}"

    def _now_epoch(self) -> int:
        return int(time.time())

    def _prune_sessions(self) -> None:
        now = time.monotonic()
        self._sessions = [s for s in self._sessions if (now - s.last_activity) < SESSION_IDLE_SEC]

    def _find_ip_state(self, ip: str) -> IpLoginState | None:
        """findLoginStateForIp() (WebManager_Auth.cpp): the slot the address already holds, or None. It only looks:
        nothing is allocated and the activity stamp is left alone. /api/login and /api/login_chpass go through it, so an address that never called login_init has no slot there, and never gets one."""
        return next((st for st in self._ip_states if st.ip == ip), None)

    def _get_or_alloc_ip_state(self, ip: str) -> IpLoginState | None:
        """ensureLoginStateSlot() (WebManager_Auth.cpp) with the stamp handleApiLoginInit() writes right after it
. It is login_init's alone: the only route of the board that allocates a slot, and therefore the only one where
        a reused slot hands its previous owner's nonces to the newcomer."""
        now = time.monotonic()
        for st in self._ip_states:
            if st.ip == ip:
                st.last_activity = now
                return st
        if len(self._ip_states) < MAX_LOGIN_IP_SLOTS:
            st = IpLoginState(ip=ip, last_activity=now)
            self._ip_states.append(st)
            return st
        # ensureLoginStateSlot() (WebManager_Auth.cpp): a table with no free slot gives the new address the EVICTABLE
        # slot (no lockout, or one already served) whose lastActivity is the OLDEST, the first of them on a tie. The first
        # evictable one in table order, which this used to take, is another slot as soon as the table has been used.
        victim: int | None = None
        for idx, st in enumerate(self._ip_states):
            if st.lockout_until <= now and (victim is None or st.last_activity < self._ip_states[victim].last_activity):
                victim = idx
        if victim is None:  # all eight under an active lockout
            return None
        old = self._ip_states[victim]
        new_st = IpLoginState(ip=ip, last_activity=now)
        # The slot is reused as it is: ensureLoginStateSlot() resets only the ip, the failure count and the lockout,
        # so the previous owner's nonces stay, and login_init then moves the one that was there into prevNonce.
        new_st.nonce, new_st.nonce_created_at = old.nonce, old.nonce_created_at
        new_st.prev_nonce, new_st.prev_nonce_created_at = old.prev_nonce, old.prev_nonce_created_at
        self._ip_states[victim] = new_st
        return new_st

    def _min_lockout_remaining_sec(self) -> int:
        now = time.monotonic()
        rems = [st.lockout_until - now for st in self._ip_states if st.lockout_until > now]
        if not rems:
            return 1
        return max(1, int(min(rems) + 0.999))

    def _apply_penalty(self, st: IpLoginState) -> int:
        # Saturating, like applyExponentialPenalty(): an unbounded counter is what AUTH_FAIL_CAP exists to prevent
        if st.fail_count < AUTH_FAIL_CAP:
            st.fail_count += 1
        sec = min(300, 2**st.fail_count)
        st.lockout_until = time.monotonic() + sec
        return sec

    def _session_credentials(self, headers: dict[str, str]) -> tuple[str, bool]:
        """sessionTokenHeader() (WebManager_Auth.cpp): the text a session token is looked for in, and whether the
        request goes by Bearer (the byBearer of handleLogout(): no Cookie header and an Authorization one). hasHeader() is
        false for an empty value, so an empty Cookie does not hide the Authorization header. The Cookie header is taken
        whole, never parsed; the Authorization one counts only as "Bearer " (this case, one space) and what follows the
        space is what the token is compared against, with no trim: the board has none."""
        lower = {k.lower(): v for k, v in headers.items()}
        cookie = lower.get("cookie", "")
        if cookie:
            return cookie, False
        auth = lower.get("authorization", "")
        if auth.startswith("Bearer "):
            return f"{SESSION_COOKIE}={auth[7:]}", True
        return "", bool(auth)

    def _find_session(self, credentials: str) -> SessionRecord | None:
        """The session whose "SIMUTSESS=<token>" appears anywhere in the credentials: the board's session check and handleLogout()
        ask indexOf(...) != -1 (WebManager_Auth.cpp), a substring test and not an equality, so what comes before
        or after the token is never looked at. They scan _activeSessions[0..2] in SLOT order and stop at
        the first hit, so with two live tokens in one Cookie the lower slot wins, whatever the order of the text. Slots are
        not in login order once a session has ended (allocSessionSlot() takes the first empty one), hence the sort."""
        if not credentials:
            return None
        for sess in sorted(self._sessions, key=lambda s: s.slot):
            if sess.token and f"{SESSION_COOKIE}={sess.token}" in credentials:
                return sess
        return None

    def _authenticate(self, headers: dict[str, str]) -> tuple[UserRecord | None, SessionRecord | None]:
        self._prune_sessions()
        sess = self._find_session(self._session_credentials(headers)[0])
        if sess is None:
            return None, None
        user = self._users[sess.user_id]
        if user and user.active:
            sess.last_activity = time.monotonic()
            sess.perms = user.perms
            return user, sess
        return None, None

    def _cors_headers(self, headers: dict[str, str]) -> dict[str, str]:
        if not self.cors_origin:
            return {}
        return {"Access-Control-Allow-Origin": self.cors_origin}

    def _is_touch_active(self) -> bool:
        return time.monotonic() < self._touch_until

    def _is_rebooting(self) -> bool:
        return time.monotonic() < self._reboot_until

    @staticmethod
    def _flash_copy(cfg: dict[str, Any]) -> dict[str, Any]:
        """The image saveConfiguration() would write for cfg. It is a step of its own because it is the one that can
        still fail after every section applied, and a commit must make it BEFORE it publishes anything: published
        first, a failing copy answered 500 and left the new configuration live and the flash image behind it."""
        return copy.deepcopy(cfg)

    def _persist_cfg(self) -> None:
        """saveConfiguration(): the running configuration becomes the one the next boot loads."""
        self._cfg_persisted = self._flash_copy(self._cfg)

    def _trigger_reboot(self) -> None:
        # A reboot reloads the flash: whatever was applied with _nosave=1 (RAM only) is gone
        # (Commit.cpp)
        self._cfg = copy.deepcopy(self._cfg_persisted)
        self._sessions.clear()
        self._terminals = self._new_terminals()
        self._rate_limits.clear()  # RAM only on the board too
        self._ip_states.clear()  # _loginStates[] of the WebManager object (WebManager.h): lockouts and nonces are RAM too
        self._scan_ready = False
        # Real firmware reloads paired DS18B20 friendlyName from /calib.csv on boot
        for s in self._cfg["slots"]:
            if s["a"] and s["t"] == 1 and s["rom"] and s["rom"] in self._calib_names_by_rom:
                s["name"] = self._calib_names_by_rom[s["rom"]]
        self._ensure_server_account()  # a boot loads the configuration, and v3.1.0-pro ensures the account there
        self._reboot_until = time.monotonic() + (self.reboot_ms / 1000.0)

    def handle_request(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        body: bytes,
        client_ip: str = "127.0.0.1",
    ) -> HttpResponse:
        """Always answers: an unexpected error is a 500 (and a line on stderr), never an exception that leaves
        the client without a response. The state is safe because commit_all publishes working copies only
        after every section applied."""
        try:
            return self._route_request(method, raw_path, headers, body, client_ip)
        except DeviceRebootingError:
            raise
        except Exception as exc:
            print(
                f"[simut_sim] internal error on {method} {raw_path!r}: {exc!r}\n{traceback.format_exc()}",
                file=sys.stderr,
            )
            return json_resp(500, {"error": "Internal error"})

    def _route_request(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        body: bytes,
        client_ip: str,
    ) -> HttpResponse:
        # The framework cuts the target at the first "?" and compares what is left with each registered URI byte
        # for byte (Parsing.cpp, Uri.h): no scheme or authority parsing, no normalization. An absolute-form or
        # malformed target ("http://[/api/status") therefore matches nothing and gets the 404 handler.
        path, _, query_str = raw_path.partition("?")
        args = request_args(method, query_str, headers, body)

        # Simulation control routes work even during reboot window
        if path.startswith("/_sim/"):
            return self._handle_sim_route(method, path, _first_wins(parse_request_args(query_str)), body)

        with self._lock:
            cors = self._cors_headers(headers)
            if self._is_rebooting():
                # On the board, commit_all/action answers, stops the client and reboots (WebManager_Commit.cpp):
                # there is no HTTP 503 "Rebooting" response; callers see a closed/refused connection until boot finishes.
                raise DeviceRebootingError("device is rebooting")

            if method == "OPTIONS":
                if not self.cors_origin:
                    return text_resp(405, "CORS disabled")
                return HttpResponse(
                    status=204,
                    body=b"",
                    content_type="text/plain",
                    headers={
                        **cors,
                        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                        "Access-Control-Allow-Headers": "Authorization, Content-Type",
                        "Access-Control-Max-Age": "600",
                    },
                )

            routes: dict[tuple[str, str], Callable[[], HttpResponse]] = {
                ("GET", "/api/login_init"): lambda: self._handle_login_init(client_ip),
                ("POST", "/api/login"): lambda: self._handle_login(client_ip, headers, args),
                ("GET", "/logout"): lambda: self._handle_logout(headers),
                ("GET", "/api/perms"): lambda: self._handle_perms(headers),
                ("GET", "/api/lang"): lambda: self._handle_lang(),
                ("POST", "/api/force_chpass"): lambda: self._handle_force_chpass(headers, args),
                ("POST", "/api/login_chpass"): lambda: self._handle_login_chpass(client_ip, args),
                ("GET", "/api/sec_status"): lambda: self._handle_sec_status(headers),
                ("GET", "/api/users"): lambda: self._handle_users(headers),
                ("GET", "/api/status"): lambda: self._handle_status(headers, args),
                ("GET", "/api/config"): lambda: self._handle_config(headers),
                ("GET", "/api/sensors"): lambda: self._handle_sensors(headers),
                ("GET", "/api/alarms"): lambda: self._handle_alarms(headers),
                ("POST", "/api/commit_all"): lambda: self._handle_commit_all(headers, args),
                ("GET", "/api/calib"): lambda: self._handle_calib_get(headers),
                ("POST", "/api/calib"): lambda: self._handle_calib_post(headers, args, client_ip),
                ("POST", "/api/action"): lambda: self._handle_action(headers, args),
            }
            if self._since("3.3.0-pro") and method in ("GET", "POST"):
                routes[method, "/api/dash_layout"] = lambda: self._dashboard_layout(method, headers, _first_wins(args), client_ip)
                routes[method, "/api/term"] = lambda: self._terminal(method, headers, _first_wins(args))
            handler = routes.get((method, path))
            if handler is None:
                resp = text_resp(404, "404: Not Found")
            else:
                # The firmware wraps every registered handler in gated(): the barrier answers before the
                # handler runs, so an unknown path or a wrong method (no handler) never reaches it.
                blocked = self._password_change_barrier(path, headers)
                resp = blocked if blocked is not None else handler()

            resp.headers.update(cors)
            return resp

    def _password_change_barrier(self, path: str, headers: dict[str, str]) -> HttpResponse | None:
        """The firmware's password-change barrier: a session whose account still holds its temporary password
        can only change it. Every other /api/ route answers 409 here, before its own permission checks,
        so even an account without any entry bit gets 409 (not 403) until it changes the password."""
        user, _ = self._authenticate(headers)
        has_session = user is not None and user.perms != 0
        must_change = user is not None and user.must_change_password
        if not forced_change_blocks_api(path, has_session, must_change):
            return None
        return json_resp(409, {"error": "Password change required", "next": "/api/force_chpass"})

    # ── Simulation control routes ─────────────────────────────────────────────

    def _handle_sim_route(self, method: str, path: str, query: dict[str, str], body: bytes) -> HttpResponse:
        if path == "/_sim/reset" and method == "POST":
            self.reset()
            return json_resp(200, {"ok": True})

        if path == "/_sim/touch" and method == "POST":
            try:
                sec = float(query.get("sec", "5"))
            except ValueError:
                return json_resp(400, {"error": "Invalid sec"})
            if not math.isfinite(sec):
                return json_resp(400, {"error": "Invalid sec"})
            with self._lock:
                self._touch_until = time.monotonic() + max(0.0, sec)
            return json_resp(200, {"ok": True, "touchSec": sec})

        if path == "/_sim/calib" and method == "POST" and self._since("3.4.0-pro"):
            slot = parse_int_strict(query.get("slot", ""))
            blocked = query.get("blocked")
            with self._lock:
                if slot is None or not 0 <= slot < MAX_SENSORS or not self._cfg["slots"][slot]["a"] or blocked not in ("0", "1"):
                    return json_resp(400, {"error": "Expected active slot and blocked=0|1"})
                if blocked == "1":
                    self._calib_blocked.add(slot)
                else:
                    self._calib_blocked.discard(slot)
                self._advance_calib_version()
            return json_resp(200, {"ok": True})

        if path == "/_sim/ntp" and method == "POST":
            synced = query.get("synced", "")
            if synced not in ("0", "1"):
                return json_resp(400, {"error": "Invalid synced (expected 0 or 1)"})
            with self._lock:
                self._ntp_synced = synced == "1"
            return json_resp(200, {"ok": True, "synced": synced == "1"})

        if path == "/_sim/trial_hold" and method == "POST":
            active = query.get("active", "")
            if active not in ("0", "1"):
                return json_resp(400, {"error": "Invalid active (expected 0 or 1)"})
            with self._lock:
                self._trial_hold = active == "1"
            return json_resp(200, {"ok": True, "trialHold": active == "1"})

        if path == "/_sim/rssi" and method == "POST":
            dbm = parse_int_strict(query.get("dbm", ""))
            if dbm is None or not (-127 <= dbm <= 0):
                return json_resp(400, {"error": "Invalid dbm (expected integer -127..0)"})
            with self._lock:
                self._rssi = dbm
            return json_resp(200, {"ok": True, "rssi": dbm})

        if path == "/_sim/state" and method == "GET":
            with self._lock:
                self._prune_sessions()
                return json_resp(
                    200,
                    {
                        "uid": self.uid,
                        "firmware": self.ver,
                        "cfg": self._cfg_crc(),
                        "sessions": len(self._sessions),
                        "rebooting": self._is_rebooting(),
                        "touch_active": self._is_touch_active(),
                        "trial_hold": self._trial_hold,
                        "rssi": self._rssi,
                        "logins": self._logins,
                    },
                )

        if path == "/_sim/panel_edit" and method == "POST":
            try:
                data = _loads_strict_json(body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return json_resp(400, {"error": "Invalid JSON"})
            if not isinstance(data, dict):
                return json_resp(400, {"error": "Expected JSON object"})
            result = self._apply_panel_edit(data)
            if result is None:
                return json_resp(400, {"error": "Invalid slot"})
            events, cfg_crc = result
            return json_resp(200, {"ok": True, "cfg": cfg_crc, "events": events})

        return text_resp(404, "404: Not Found")

    def _apply_panel_edit(self, data: dict[str, Any]) -> tuple[list[dict[str, Any]], str] | None:
        slot_idx = data.get("slot")
        if isinstance(slot_idx, bool) or not isinstance(slot_idx, int) or not (0 <= slot_idx < MAX_SENSORS):  # `true` is not slot 1
            return None
        # "active" is a JSON boolean: bool("false") was True and bool(0) was False. Checked up front with the other fields,
        # so that a bad one cannot leave the slot half-edited.
        if "active" in data and not isinstance(data["active"], bool):
            return None
        # Validate every numeric field up front so a bad value cannot leave the slot half-edited.
        for ch in ("temp", "hum", "press"):
            if ch in data:
                pair = data[ch]
                if not isinstance(pair, list) or len(pair) != 2 or not all(_is_finite_number(v) for v in pair):
                    return None
        if "maint" in data and not _is_finite_number(data["maint"]):
            return None
        events: list[dict[str, Any]] = []
        with self._lock:
            slot = self._cfg["slots"][slot_idx]
            if not slot["a"]:
                return None
            actor = str(data.get("user", "panel"))
            now = self._now_epoch()
            hw_id = slot["hwId"] or f"S{slot_idx}"

            for ch in ("temp", "hum", "press"):
                if ch in data:
                    lo, hi = float(data[ch][0]), float(data[ch][1])
                    slot["lim"][ch] = [lo, hi]
                    self._alarm_seq += 1
                    prefix = {"temp": "t", "hum": "u", "press": "p"}[ch]
                    events.append(
                        {
                            "ts": now,
                            "id": f"{prefix}{hw_id}",
                            "alarm": "alarm_lim",
                            "lo": lo,
                            "hi": hi,
                            "user": actor,
                            "seq": self._alarm_seq,
                        }
                    )

            if "active" in data:
                slot["al"] = bool(data["active"])
                self._alarm_seq += 1
                events.append(
                    {
                        "ts": now,
                        "id": f"t{hw_id}",
                        "alarm": "alarm_on" if slot["al"] else "alarm_off",
                        "user": actor,
                        "seq": self._alarm_seq,
                    }
                )

            if "maint" in data:
                secs = int(data["maint"])
                self._alarm_seq += 1
                if secs <= 0:
                    slot["maint_until"] = 0
                    events.append(
                        {"ts": now, "id": f"t{hw_id}", "maint": "maint_off", "user": actor, "seq": self._alarm_seq}
                    )
                else:
                    until = now + min(secs, MAINT_MAX_SEC)
                    slot["maint_until"] = until
                    events.append(
                        {
                            "ts": now,
                            "id": f"t{hw_id}",
                            "maint": "maint_on",
                            "until": until,
                            "user": actor,
                            "seq": self._alarm_seq,
                        }
                    )

            self._persist_cfg()  # the panel saves what the operator edits
            cfg_crc = self._cfg_crc()  # inside the lock: a request cannot slip a change in between
            webhook_url = self.webhook_url
            t_key = str(self._cfg.get("t_key", ""))

        if webhook_url and events:
            self._post_webhook(webhook_url, cfg_crc, events, t_key)
        return events, cfg_crc

    @staticmethod
    def _telemetry_auth_header(t_key: str) -> tuple[str, str] | None:
        """Match firmware addTelemetryAuthHeader (TelemetryManager.cpp): 'Name: value' or 'Authorization: Bearer <t_key>'."""
        key = t_key.strip()
        if not key or "\r" in key or "\n" in key:
            return None
        if ":" in key:
            name, _, value = key.partition(":")
            name = name.strip()
            if name:
                return (name, value.strip())
            return None
        return ("Authorization", f"Bearer {key}")

    def _post_webhook(self, url: str, cfg_crc: str, events: list[dict[str, Any]], t_key: str = "") -> None:
        try:
            scheme = urllib.parse.urlsplit(url).scheme
        except ValueError:  # e.g. "http://[": a malformed webhook URL is a delivery failure, not a crash
            scheme = ""
        if scheme not in ("http", "https"):
            print(f"[simut_sim] webhook ignored: unsupported URL scheme in {url!r}", file=sys.stderr)
            return
        headers = {
            "Content-Type": "application/json",
            "X-SIMUT-Uid": self.uid,
            "X-SIMUT-Ver": self.ver,
            "X-SIMUT-Env": self.env,
            "X-SIMUT-Cfg": cfg_crc,
        }
        auth_header = self._telemetry_auth_header(t_key)
        if auth_header is not None:
            headers[auth_header[0]] = auth_header[1]
        # What the board posts in JSON mode: a bare array of the lines, one object each, and the identity in the four X-SIMUT
        # headers instead of the body (buildAlarmPayload(): `s = "["` ... `s.concat(']')`, TelemetryManager.cpp;
        # addIdentityHeaders()). AlarmPayload.h documents the template of ONE line, not the framing of the batch.
        req = urllib.request.Request(  # noqa: S310 - scheme validated above
            url,
            data=json.dumps(events, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0):  # noqa: S310 - scheme validated above
                pass
        except (OSError, ValueError) as exc:
            # Webhook delivery is best effort (like the firmware), but never fail silently.
            print(f"[simut_sim] webhook delivery to {url} failed: {exc}", file=sys.stderr)

    # ── Auth & Session routes ─────────────────────────────────────────────────

    def _handle_login_init(self, ip: str) -> HttpResponse:
        st = self._get_or_alloc_ip_state(ip)
        if st is None:
            retry = self._min_lockout_remaining_sec()
            return json_resp(429, {"ok": False, "err": 3, "retryAfter": retry}, {"Retry-After": str(retry)})
        now = time.monotonic()
        if st.nonce and (now - st.nonce_created_at) < NONCE_TTL_SEC:
            st.prev_nonce = st.nonce
            st.prev_nonce_created_at = st.nonce_created_at
        st.nonce = secrets.token_hex(16)
        st.nonce_created_at = now
        locked = st.lockout_until > now
        lock_sec = int(st.lockout_until - now) if locked else 0
        return json_resp(
            200,
            {
                "nonce": st.nonce,
                "locked": locked,
                "lockSec": lock_sec,
                "name": self._cfg["name"],
                "serial": self.uid,
            },
        )

    def _validate_nonce(self, ip: str, nonce: str | None) -> tuple[bool, HttpResponse | None, IpLoginState | None]:
        """validateNonceAndRespond() (WebManager_Auth.cpp). `nonce` is None when the form has no such field (hasArg()
        false) and "" when it has one with no value ("nonce=", which _parseArguments keeps): the board tells the two apart."""
        # login and login_chpass only LOOK for the slot of the address (findLoginStateForIp(), WebManager_Auth.cpp).
        # With none, validateNonceAndRespond(-1) has no nonce to match and no lockout to report, so the answer
        # is the plain 401 err 1 whatever the nonce is, and nothing is allocated, stamped or penalised. Not even a full table of
        # lockouts changes it: the 429 err 3 is login_init's.
        st = self._find_ip_state(ip)
        if st is None:
            return False, json_resp(401, {"ok": False, "err": 1}), None
        now = time.monotonic()
        if st.lockout_until > now:
            return False, json_resp(403, {"ok": False, "err": 2, "lockSec": max(0, int(st.lockout_until - now))}), st

        # "Expired" is judged by the STAMPS of the slot, zero meaning never issued, and the stamps outlive the strings:
        # every refusal empties nonce and prevNonce and leaves nonceCreatedAt and prevNonceCreatedAt.
        cur_expired = st.nonce_created_at != 0.0 and (now - st.nonce_created_at) >= NONCE_TTL_SEC
        prev_expired = st.prev_nonce_created_at != 0.0 and (now - st.prev_nonce_created_at) >= NONCE_TTL_SEC
        has_arg = nonce is not None
        got = nonce or ""
        cur_ok = has_arg and st.nonce != "" and got == st.nonce and not cur_expired
        prev_ok = has_arg and st.prev_nonce != "" and got == st.prev_nonce and not prev_expired
        # Only an EXPIRED nonce that was otherwise right draws the penalty, and "otherwise right" is `got == buffer`.
        # An empty field equals an emptied buffer (String::equals("") is true for an empty String, ArduinoCore-API
        # String.cpp:465-467), so "nonce=" posted once the stamp is old is an expired nonce too. An absent field is not.
        expired = (
            has_arg
            and not cur_ok
            and not prev_ok
            and ((got == st.nonce and cur_expired) or (got == st.prev_nonce and prev_expired))
        )

        st.nonce = ""
        st.prev_nonce = ""
        if cur_ok or prev_ok:
            return True, None, st

        if expired:
            lock_sec = self._apply_penalty(st)
            return False, json_resp(401, {"ok": False, "err": 2, "lockSec": lock_sec}), st
        return False, json_resp(401, {"ok": False, "err": 1}), st

    def _find_user_by_name(self, name: str) -> UserRecord | None:
        """passwordCheck() (PasswordCheck.h) compares the name with String::operator!=, which is exact, and derives the hash
        from the name AS TYPED: "ADMIN" is no account, and it answers like a wrong password."""
        for u in self._users:
            if u and u.active and u.name == name:
                return u
        return None

    def _handle_login(self, ip: str, headers: dict[str, str], args: list[tuple[str, str]]) -> HttpResponse:
        form = _first_wins(args)
        ok, err_resp, st = self._validate_nonce(ip, form.get("nonce"))
        if not ok:
            return err_resp  # type: ignore[return-value]
        assert st is not None

        # hasArg(), not truthiness (WebManager_Auth.cpp): "user=" and "pass=" are PRESENT and go on. An empty name fails
        # isValidName() below (401 err 1 with the penalty); an empty hash matches no account, so it is the wrong-password
        # answer (401 err 2 with the penalty). Only an absent field is the plain 400.
        if "user" not in form or "pass" not in form:
            return json_resp(400, {"ok": False, "err": 1})
        username, pass_hash = form["user"], form["pass"]
        if not is_valid_name(username, 31) or len(pass_hash) > 128:
            self._apply_penalty(st)
            return json_resp(401, {"ok": False, "err": 1})

        user = self._find_user_by_name(username)
        if not user or user.pass_hash != pass_hash:
            lock_sec = self._apply_penalty(st)
            return json_resp(401, {"ok": False, "err": 2, "lockSec": lock_sec})

        self._prune_sessions()
        existing = next((s for s in self._sessions if s.user_id == user.slot), None)
        if existing is None and len(self._sessions) >= MAX_SESSION_SLOTS:
            return json_resp(403, {"ok": False, "err": 3})

        st.fail_count = 0
        st.lockout_until = 0.0
        token = secrets.token_hex(16)
        now = time.monotonic()
        if existing is not None:
            existing.token = token
            existing.last_activity = now
            existing.perms = user.perms
        else:
            # allocSessionSlot() (WebManager_Auth.cpp): a new account takes the FIRST EMPTY slot of the three. The
            # capacity test above guarantees one is free. The same account logging in again keeps its slot.
            taken = {s.slot for s in self._sessions}
            free_slot = next(i for i in range(MAX_SESSION_SLOTS) if i not in taken)
            self._sessions.append(
                SessionRecord(
                    token=token, user_id=user.slot, username=user.name, perms=user.perms, last_activity=now, slot=free_slot
                )
            )

        self._logins += 1
        cookie = f"SIMUTSESS={token}; Path=/; HttpOnly; SameSite=Strict"
        if self.https_mode:
            cookie += "; Secure"
        redirect = "/force_chpass" if user.must_change_password else "/"
        payload: dict[str, Any] = {"ok": True, "redirect": redirect}
        origin = next((v for k, v in headers.items() if k.lower() == "origin"), "")
        if self.cors_origin and origin == self.cors_origin:
            payload["token"] = token
        return json_resp(200, payload, {"Set-Cookie": cookie})

    def _handle_logout(self, headers: dict[str, str]) -> HttpResponse:
        credentials, by_bearer = self._session_credentials(headers)
        sess = self._find_session(credentials)
        if sess is not None:
            self._sessions = [s for s in self._sessions if s is not sess]
            if sess.perms & PERM_TERMINAL_VIEW and not any(s.perms & PERM_TERMINAL_VIEW for s in self._sessions):
                for terminal in self._terminals.values():
                    terminal.stop()
        # Both answers of the board say no-cache (WebManager_Auth.cpp)
        no_cache = {"Cache-Control": "no-cache, no-store, must-revalidate"}
        if by_bearer:  # any Authorization header with no Cookie, valid scheme or not (WebManager_Auth.cpp)
            return HttpResponse(status=204, body=b"", content_type="text/plain", headers=no_cache)
        return HttpResponse(
            status=302,
            body=b"",
            content_type="text/plain",
            headers={
                "Location": "/login",
                "Set-Cookie": "SIMUTSESS=0; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Strict",
                **no_cache,
            },
        )

    def _handle_perms(self, headers: dict[str, str]) -> HttpResponse:
        user, _ = self._authenticate(headers)
        if not user or user.perms == 0:
            return json_resp(401, {"error": "Unauthorized"})
        return json_resp(
            200,
            {
                "user": user.name,
                "perms": user.perms,
                "ntp": 1 if self._ntp_synced else 0,
                "time": self._now_epoch(),
                "version": self.ver,
                "env": self.env,
                "mc": 1 if user.must_change_password else 0,
                "lic": 1,
                "langCode": "pt-BR",
                "langName": "Português",
            },
        )

    def _handle_lang(self) -> HttpResponse:
        """handleApiLang() (WebManager_Api.cpp) with no dictionary to read: 200 {} that no cache keeps, and the page
        shows its English. The handler asks for no permission, and the route is on the forced-change allowlist. The simulator
        has no language pack, so this is the only answer it can give honestly (README, "Divergências conhecidas")."""
        return json_resp(200, {}, {"Cache-Control": "no-store"})

    def _handle_force_chpass(self, headers: dict[str, str], args: list[tuple[str, str]]) -> HttpResponse:
        user, _ = self._authenticate(headers)
        if not user or user.perms == 0 or not user.must_change_password:
            return text_resp(403, "Forbidden")
        if self._is_touch_active():
            return json_resp(503, {"error": "Display in use. Retry shortly."}, {"Retry-After": "5"})

        form = _first_wins(args)
        p1 = form.get("p1", "")
        p2 = form.get("p2", "")
        if self.https_mode:
            if p1 != p2 or not is_valid_password_policy(p1):
                return json_resp(400, {"error": "Weak password: min 8 chars with a letter and a digit"})
            new_hash = sha256_latin1(p1)
        else:
            if not _is_digest_length(p1) or p1 != p2:
                return json_resp(400, {"error": "Invalid payload"})
            new_hash = p1

        user.pass_hash = new_hash
        user.must_change_password = False
        return json_resp(200, {"status": "ok"})

    def _handle_login_chpass(self, ip: str, args: list[tuple[str, str]]) -> HttpResponse:
        form = _first_wins(args)
        ok, err_resp, st = self._validate_nonce(ip, form.get("nonce"))
        if not ok:
            return err_resp  # type: ignore[return-value]
        assert st is not None

        # hasArg(), not truthiness (WebManager_Auth.cpp): "user=" is PRESENT, and goes on to the checks below, which
        # refuse it with err 1 and the penalty; only an absent field is the plain 400.
        if not all(field in form for field in ("user", "oldpass", "newpass")):
            return json_resp(400, {"ok": False, "err": 1})
        u, op, np = form["user"], form["oldpass"], form["newpass"]

        if self.https_mode:
            if not is_valid_name(u, 31) or not op or not is_valid_password_policy(np):
                self._apply_penalty(st)
                return json_resp(401, {"ok": False, "err": 1})
            # v3.1.0-pro takes a current password of exactly 64 characters as its SHA-256, as the login page does with a
            # field of that length; v3.0.4-pro hashed it whatever its length.
            op_hash = op if self._since("3.1.0-pro") and _is_digest_length(op) else sha256_latin1(op)
            np_hash = sha256_latin1(np)
        else:
            if not is_valid_name(u, 31) or not _is_digest_length(op) or not _is_digest_length(np):
                self._apply_penalty(st)
                return json_resp(401, {"ok": False, "err": 1})
            op_hash = op
            np_hash = np

        if np_hash == op_hash:
            return json_resp(400, {"ok": False, "err": 5})

        user = self._find_user_by_name(u)
        if not user or user.pass_hash != op_hash:
            lock_sec = self._apply_penalty(st)
            return json_resp(401, {"ok": False, "err": 2, "lockSec": lock_sec})

        user.pass_hash = np_hash
        user.must_change_password = False
        st.fail_count = 0
        st.lockout_until = 0.0
        self._sessions = [s for s in self._sessions if s.user_id != user.slot]
        return json_resp(200, {"ok": True})

    def _require_perm(self, headers: dict[str, str], bit: int) -> tuple[UserRecord | None, HttpResponse | None]:
        user, _ = self._authenticate(headers)
        if not user or user.perms == 0:
            return None, json_resp(401, {"error": "Unauthorized"})
        if (user.perms & bit) != bit:
            return None, json_resp(403, {"error": "Forbidden"})
        return user, None

    # ── Read endpoints ────────────────────────────────────────────────────────

    def _handle_sec_status(self, headers: dict[str, str]) -> HttpResponse:
        _, err = self._require_perm(headers, PERM_USER_MGR)
        if err:
            return err
        now = time.monotonic()
        slots = []
        for st in self._ip_states:
            lock_sec = max(0, int(st.lockout_until - now)) if st.lockout_until > now else 0
            age_sec = max(0, int(now - st.last_activity))
            slots.append({"ip": st.ip, "fails": st.fail_count, "lockSec": lock_sec, "ageSec": age_sec})
        return json_resp(200, {"slots": slots})

    def _handle_users(self, headers: dict[str, str]) -> HttpResponse:
        _, err = self._require_perm(headers, PERM_USER_MGR)
        if err:
            return err
        out = []
        has_panel = self._has_panel()
        for u in self._users:
            if not u or not u.active:
                continue
            row: dict[str, Any] = {"id": u.slot, "name": u.name, "perms": u.perms}
            if has_panel:
                row["pin"] = bool(u.pin_hash)
            out.append(row)
        return json_resp(200, out)

    def _dashboard_layout(
        self, method: str, headers: dict[str, str], form: dict[str, str], client_ip: str
    ) -> HttpResponse:
        user, err = self._require_perm(headers, PERM_DASHBOARD)
        if err:
            return err
        assert user is not None
        cache = {"Cache-Control": "no-store"}
        if method == "POST":
            if self._rate_limited(client_ip, 0.2):
                return json_resp(429, {"error": "Too Fast"}, cache)
            if self._is_touch_active():
                return json_resp(503, {"error": "Display in use. Retry shortly."}, {**cache, "Retry-After": "5"})
            if "layout" not in form or not valid_layout(form["layout"], memory_panel=self._since("3.3.1-pro")):
                return json_resp(400, {"error": "Invalid layout"}, cache)
            user.dashboard_layout = form["layout"]
        return json_resp(200, {"layout": user.dashboard_layout}, cache)

    def _terminal(self, method: str, headers: dict[str, str], form: dict[str, str]) -> HttpResponse:
        _, err = self._require_perm(headers, PERM_TERMINAL_VIEW)
        if err:
            return err
        channel = form.get("ch", "")
        term = self._terminals.get(channel)
        if term is None:
            return json_resp(400, {"error": "Invalid channel"})
        term.expire()
        if isinstance(term, Monitor):
            term.sample(channel, self._boot_time)
        cache = {"Cache-Control": "no-store"}
        if method == "POST":
            op = form.get("op")
            if op == "level" and channel != "syslog" or op not in ("level", "start", "stop", "clear"):
                return json_resp(400, {"error": "Invalid op"}, cache)
            if channel == "syslog" and (op == "level" or (op == "start" and "lvl" in form)):
                levels = {"debug": 0, "info": 1, "warn": 2, "warning": 2, "error": 3, "fatal": 4}
                value = form.get("lvl", "").lower()
                level = int(value) if re.fullmatch("[0-4]", value) else levels.get(value)
                if level is None:
                    return json_resp(400, {"error": "Invalid level"}, cache)
                term.level = level
            if op == "start":
                term.clear()
                term.next_seq = 1
                # The immediate sample must see a live session even on a host up for more than a minute.
                term.last_poll = time.monotonic()
                term.active = True
                if isinstance(term, Monitor):
                    term.sample(channel, self._boot_time, initial=True)
            elif op == "stop":
                term.stop()
            elif op == "clear":
                term.clear()
        term.last_poll = time.monotonic()
        result: dict[str, Any] = {"active": term.active, "next": term.next_seq, "dropped": term.dropped}
        if channel == "syslog":
            result["lvl"] = term.level
        if method == "POST":
            result["ch"] = channel
        else:
            if isinstance(term, Monitor) and term.active:
                result.update(term.details(channel))
            # The cursor is unsigned, unlike the signed slot and user fields.
            match = re.match(r"\s*([+-]?)([0-9]+)", form.get("since", "0"))
            since = 0
            if match:
                digits = match[2].lstrip("0") or "0"
                magnitude = int(digits) if len(digits) <= 10 else 2**32
                since = min(magnitude, 0xffffffff)
                if match[1] == "-" and magnitude < 2**32:
                    since = -magnitude & 0xffffffff
            result["items"] = [entry for entry in term.items if entry["seq"] > since]
        return json_resp(200, result, cache)

    def _handle_status(self, headers: dict[str, str], args: list[tuple[str, str]] | None = None) -> HttpResponse:
        _, err = self._require_perm(headers, PERM_DASHBOARD)
        if err:
            return err
        form = _first_wins(args or [])
        if self._since("3.2.5-pro") and "sensor" in form:
            slot_idx = parse_int_strict(form["sensor"])
            if slot_idx is None or not (0 <= slot_idx < MAX_SENSORS):
                return json_resp(400, {"error": "Invalid sensor slot"})
            s = self._cfg["slots"][slot_idx]
            if not s["a"]:
                return json_resp(404, {"error": "Sensor not active"})
            t = s["t"]
            meta = SENSOR_TYPES[t]
            rom = "" if (not s["rom"] or s["rom"] == "0000000000000000") else s["rom"]
            pins = [
                {"l": label, "g": -1 if s["p"][idx] == PIN_UNUSED else s["p"][idx]}
                for idx, label in enumerate(meta["pins"])
            ]
            blocked = slot_idx in self._calib_blocked
            ch_list = []
            for ch_key in meta["channels"]:
                dec = int(s["dec"].get(ch_key, 0))
                val = float(s["readings"].get(ch_key, 0.0))
                lim = s["lim"].get(ch_key, [0.0, 0.0])
                ch_list.append(
                    {
                        "k": ch_key,
                        "i18n": f"ch_{ch_key}",
                        "u": CHANNEL_UNITS[ch_key],
                        "dec": dec,
                        "val": None if blocked else round(val, dec),
                        "raw": None if blocked else round(val, 2),
                        "min": round(float(lim[0]), 2),
                        "max": round(float(lim[1]), 2),
                        "off": 0.0,
                        "cm": "none",
                        "pts": [],
                    }
                )
            return json_resp(
                200,
                {
                    "slot": s["i"],
                    "name": s["name"],
                    "id": s["hwId"],
                    "type": meta["n"],
                    "rom": rom,
                    "pe": s["pe"],
                    "ds_res": int(self._cfg["res"]) if t == 1 else 0,
                    "i2c": "0x76" if t in (3, 5) else "",
                    "pins": pins,
                    "err": 0,
                    "mis": 0,
                    **({"cb": int(blocked)} if self._since("3.4.0-pro") else {}),
                    "tot": 42,
                    "cerr": 0,
                    "cok": 0 if blocked else 42,
                    "buf": 0 if blocked else 10,
                    "win": 10,
                    "int_ms": int(self._cfg["s_int"]),
                    "samp_ms": int(self._cfg["s_int"]),
                    "hist_min": 1,
                    "age_ms": 250,
                    "al": 1 if s["al"] else 0,
                    "ch": ch_list,
                },
            )
        now_epoch = self._now_epoch()
        uptime_ms = int((time.monotonic() - self._boot_time) * 1000)
        sensors = []
        for s in self._cfg["slots"]:
            if not s["a"]:
                continue
            t = s["t"]
            meta = SENSOR_TYPES[t]
            item: dict[str, Any] = {
                "slot": s["i"],
                "gpio": s["p"][0],
                "id": s["hwId"],
                "name": s["name"],
                "type": meta["n"],
                "ch": meta["nv"],
                "pc": len(meta["pins"]),
                "pr": ",".join(meta["pins"]),
                "dec": [s["dec"]["temp"], s["dec"]["hum"], s["dec"]["press"]],
                "val": round(float(s["readings"]["temp"]), s["dec"]["temp"]),
            }
            if "hum" in meta["channels"]:
                item["hum"] = round(float(s["readings"].get("hum", 50.0)), s["dec"]["hum"])
            if "press" in meta["channels"]:
                item["press"] = round(float(s["readings"].get("press", 1013.0)), s["dec"]["press"])
            if s["i"] in self._calib_blocked:
                item.update(cb=1, val="--")
                item.pop("hum", None)
                item.pop("press", None)
            if s["pe"]:
                item["pe"] = s["pe"]
            sensors.append(item)

        sys_block: dict[str, Any] = {
            "name": self._cfg["name"],
            "ver": self.ver,
            "env": self.env,
            "uid": self.uid,
            "mac": "28:CD:C1:0A:1B:2C",
            "cfg": self._cfg_crc(),
            "uptime": uptime_ms,
            "rssi": self._rssi,
            "ip": "127.0.0.1",
            "theme": 0,
            "heap_f": 64000,
            "heap_t": 230400,
            "heap_lb": 40960,
            "fs_u": 120000,
            "fs_t": 1048576,
            "time": now_epoch,
            "ntp": 1 if self._ntp_synced else 0,
            "pending": 0,
            "tel": 1 if self._cfg["t_int"] > 0 else 0,
            "hi": 1,
            "cap": 1 if self._has_panel() else 0,
            "feat": 262026,
            "lic": 1,
        }
        if self._since("3.2.5-pro"):
            sys_block["mcut"] = self._mcu_temp
        if self.env == "releasetwo":
            sys_block.update({"slot": "A", "trial": 0, "reverted": ""})

        metr: dict[str, Any] = {"so": 42, "se": 0}
        if self._since("3.2.5-pro"):
            metr["tmn"] = 33.8
            metr["tmx"] = 35.2
        return json_resp(200, {"sys": sys_block, "metr": metr, "sensors": sensors})

    def _handle_config(self, headers: dict[str, str]) -> HttpResponse:
        _, err = self._require_perm(headers, PERM_SYS_CONFIG)
        if err:
            return err
        tk = self._cfg["t_key"]
        masked_tk = "" if not tk else ("***" if len(tk) <= 4 else f"{tk[:4]}***")
        summary = []
        for s in self._cfg["slots"]:
            channels = SENSOR_TYPES.get(s["t"], {}).get("channels", [])
            summary.append(
                {
                    "hwid": s["hwId"],
                    "active": s["a"],
                    "hum": "hum" in channels,
                    "press": "press" in channels,
                    "dec": [s["dec"]["temp"], s["dec"]["hum"], s["dec"]["press"]],
                }
            )
        body: dict[str, Any] = {
            "name": self._cfg["name"],
            "tz": self._cfg["tz"],
            "log": self._cfg["log"],
            "res": self._cfg["res"],
            "s_int": self._cfg["s_int"],
            "t_transport": self._cfg["t_transport"],
            "t_sec": self._cfg["t_sec"],
            "t_cert": self._cfg["t_cert"],
            "t_port": self._cfg["t_port"],
            "ntp_enabled": self._cfg["ntp_enabled"],
            "now_epoch": self._now_epoch(),
            "t_key": masked_tk,
            "serial": self.uid,
            "sensors": summary,
        }
        if self._has_panel():
            body["pin_min"] = self._cfg["pin_min"]
            body["pin_max"] = PIN_MAX_BY_KB[self._cfg["pin_kb"]]
            body["pin_kb"] = self._cfg["pin_kb"]
            body["pin_alpha"] = self._cfg["pin_alpha"]
        if self._since("3.1.0-pro"):
            # The board sends it after h_int, which the simulator does not model; v3.0.4-pro does not send it.
            body["log_n"] = _log_n_read(self._cfg["log_n"])
        return json_resp(200, body)

    def _handle_sensors(self, headers: dict[str, str]) -> HttpResponse:
        # Firmware returns 403 even when unauthenticated on /api/sensors
        user, _ = self._authenticate(headers)
        if not user or (user.perms & PERM_SYS_CONFIG) == 0:
            return json_resp(403, {"error": "Forbidden"})
        types_list = [
            {k: v for k, v in desc.items() if k != "channels"}
            for desc in SENSOR_TYPES.values()
        ]
        slots_out = []
        for s in self._cfg["slots"]:
            slots_out.append(
                {
                    "i": s["i"],
                    "a": s["a"],
                    "t": s["t"],
                    "p": list(s["p"]),
                    "rom": s["rom"],
                    "hwId": s["hwId"],
                    "name": s["name"],
                    "al": s["al"],
                    "lim": copy.deepcopy(s["lim"]),
                    "dec": copy.deepcopy(s["dec"]),
                }
            )
        return json_resp(200, {"nslot": MAX_SENSORS, "npin": 4, "gmax": MAX_SENSORS - 1, "types": types_list, "slots": slots_out})

    def _handle_alarms(self, headers: dict[str, str]) -> HttpResponse:
        _, err = self._require_perm(headers, PERM_SYS_CONFIG)
        if err:
            return err
        now = self._now_epoch()
        sensors_out = []
        for s in self._cfg["slots"]:
            if not s["a"]:
                continue
            meta = SENSOR_TYPES[s["t"]]
            lim_out = {ch: list(s["lim"][ch]) for ch in meta["channels"]}
            maint_left = max(0, int(s["maint_until"]) - now) if s["maint_until"] > now else 0
            sensors_out.append(
                {
                    "idx": s["i"],
                    "name": s["name"],
                    "type": meta["n"],
                    "gpio": s["p"][0],
                    "has_hum": "hum" in meta["channels"],
                    "tmin": s["lim"]["temp"][0],
                    "tmax": s["lim"]["temp"][1],
                    "hmin": s["lim"]["hum"][0],
                    "hmax": s["lim"]["hum"][1],
                    "active": s["al"],
                    "lim": lim_out,
                    "maint": maint_left,
                }
            )
        return json_resp(200, {"sensors": sensors_out, "sounds": copy.deepcopy(self._cfg["sounds"])})

    # ── Write endpoints ───────────────────────────────────────────────────────

    def _handle_commit_all(self, headers: dict[str, str], args: list[tuple[str, str]]) -> HttpResponse:
        user, _ = self._authenticate(headers)
        if not user or user.perms == 0:
            return json_resp(401, {"error": "Unauthorized"})
        if (user.perms & COMMIT_ENTRY_PERMS) == 0:
            return json_resp(403, {"error": "Forbidden"})
        # A must-change account never gets here: _password_change_barrier answers 409 first.
        if self._is_touch_active():
            return json_resp(503, {"error": "Display in use. Retry shortly."}, {"Retry-After": "5"})

        form = _first_wins(args)
        if "_payload" not in form:
            return json_resp(400, {"error": "Missing _payload"})
        raw_payload = form["_payload"]
        if len(raw_payload) == 0 or len(raw_payload.encode("utf-8")) > 6144:
            return json_resp(400, {"error": "Bad payload"})
        try:
            # Plain json.loads: NaN/Infinity parse and the field readers (_limit_value) judge them one by
            # one, as the firmware's flat parser does; a strict loader refused the whole commit instead. Each
            # number with a fraction or an exponent keeps its token, which is what the limit readers look at.
            payload = json.loads(raw_payload, parse_float=_json_float)
        except (ValueError, RecursionError):
            return json_resp(400, {"error": "Bad payload"})
        if not isinstance(payload, dict):
            return json_resp(400, {"error": "No section"})

        section_perms = {
            "sys": PERM_SYS_CONFIG,
            "slots": PERM_SYS_CONFIG,
            "calib": PERM_SYS_CONFIG,
            "alarms": PERM_SYS_CONFIG,
            "net": PERM_NET_CONFIG,
            "users": PERM_USER_MGR,
        }
        present = [s for s in ("sys", "slots", "calib", "alarms", "net", "users") if s in payload]
        if not present:
            return json_resp(400, {"error": "No section"})
        for sec in present:
            if (user.perms & section_perms[sec]) == 0:
                return json_resp(403, {"error": "Forbidden", "section": sec})

        dry = form.get("_dry") == "1"
        no_save = form.get("_nosave") == "1"
        force_reboot = form.get("_reboot") == "1"
        on_copy = dry or no_save

        if not on_copy and self._trial_hold and self._since("3.2.4-pro"):
            return json_resp(503, {"error": "Updating — try again shortly."}, {"Retry-After": "60"})

        if on_copy and self.env == "air":
            return json_resp(400, {"error": "dry run not available on this build"})

        if on_copy:
            for sec in present:
                allowed = sec in ("sys", "net", "alarms") or (sec == "users" and dry)
                if not allowed:
                    return json_resp(400, {"error": "accepts sys, net and alarms only, and users in a dry run"})

        # Always work on copies and swap them in only after every section succeeded: mutating the live
        # state directly left half-applied commits behind whenever a later section failed or raised.
        cfg_work = copy.deepcopy(self._cfg)
        users_work = copy.deepcopy(self._users)
        before_users = self._users

        rejected: list[str] = []
        creds: list[dict[str, str]] = []
        applied: set[str] = set()
        reboot_for: set[str] = set()

        def reject(key: str) -> None:
            if key not in rejected:
                rejected.append(key)

        # Pre-validate alarms limits atomically
        if "alarms" in payload and isinstance(payload["alarms"], dict):
            err_resp = self._validate_alarms_section(payload["alarms"])
            if err_resp is not None:
                return err_resp

        # Validate and apply slots atomically
        if "slots" in payload and isinstance(payload["slots"], dict):
            err_resp = self._apply_slots_section(payload["slots"], cfg_work, applied, reboot_for, reject)
            if err_resp is not None:
                return err_resp

        if "sys" in payload and isinstance(payload["sys"], dict):
            self._apply_sys_section(payload["sys"], cfg_work, applied, reboot_for, reject)

        if "alarms" in payload and isinstance(payload["alarms"], dict):
            self._apply_alarms_section(payload["alarms"], cfg_work, applied, reboot_for, reject)

        if "users" in payload and isinstance(payload["users"], dict):
            self._apply_users_section(
                payload["users"], user, cfg_work, users_work, dry, creds, applied, reboot_for, reject
            )

        must_reboot = len(reboot_for) > 0

        if no_save:
            if must_reboot:
                return json_resp(
                    409,
                    {
                        "error": "needs a restart; cannot be applied without saving",
                        "reboot_for": sorted(reboot_for),
                    },
                )
            self._cfg = cfg_work
            resp: dict[str, Any] = {"status": "ok", "reboot": False, "saved": False, "applied": sorted(applied)}
            if rejected:
                resp["rejected"] = rejected
            return json_resp(200, resp)

        if dry:
            resp = {"status": "dry", "reboot": must_reboot, "applied": sorted(applied | reboot_for)}
            if reboot_for:
                resp["reboot_for"] = sorted(reboot_for)
            if rejected:
                resp["rejected"] = rejected
            return json_resp(200, resp)

        if self._trial_hold:
            # Pre-v3.2.4-pro refuses the save after validation with 500 instead of 503 Retry-After: 60.
            return json_resp(500, {"error": "save failed"})

        # Live commit: publish the fully validated working copies atomically. Whatever can still raise (the copy that
        # becomes the flash image) runs first; from the first assignment on there is nothing left that can fail, so a
        # 500 never leaves a half-published commit behind.
        old_slots = self._cfg["slots"]
        flash_image = self._flash_copy(cfg_work)
        self._cfg = cfg_work
        self._users = users_work
        self._cfg_persisted = flash_image
        if self._since("3.2.4-pro") and ("slots" in payload or "calib" in payload):
            for s in self._cfg["slots"]:
                old = old_slots[s["i"]]
                if self._since("3.4.0-pro") and s["a"] and any(old[k] != s[k] for k in ("a", "t", "hwId", "name")):
                    self._calib_blocked.discard(s["i"])
                    self._advance_calib_version()
                if s["a"] and s["t"] == 1 and s["rom"] and s["rom"] != "0000000000000000" and s["rom"] in self._calib_names_by_rom:
                    self._calib_names_by_rom[s["rom"]] = s["name"]

        # Invalidate sessions for deleted or password-reset users
        for idx in range(MAX_USERS):
            old_u = before_users[idx]
            new_u = users_work[idx]
            if old_u and old_u.active:
                if (not new_u or not new_u.active) or (new_u.pass_hash != old_u.pass_hash) or (new_u.name != old_u.name):
                    self._sessions = [s for s in self._sessions if s.user_id != idx]

        if force_reboot and not reboot_for:
            reboot_for.add("requested")

        do_reboot = must_reboot or force_reboot
        resp = {"status": "ok", "reboot": do_reboot}
        if not do_reboot:
            resp["applied"] = sorted(applied)
        else:
            resp["reboot_for"] = sorted(reboot_for)
        if rejected:
            resp["rejected"] = rejected
        if creds:
            resp["creds"] = creds

        if do_reboot:
            self._trigger_reboot()
        return json_resp(200, resp)

    def _validate_alarms_section(self, alm: dict[str, Any]) -> HttpResponse | None:
        sensors = alm.get("sensors", [])
        if not isinstance(sensors, list):
            return None
        for item in sensors:
            if not isinstance(item, dict):
                continue
            legacy = [("tmin", "temp"), ("tmax", "temp"), ("hmin", "hum"), ("hmax", "hum")]
            for k, ch in legacy:
                if k in item:
                    kind, val = _limit_value(item[k])
                    if kind == "bad":
                        return json_resp(400, {"error": "Alarm limit is not a number"})
                    lo_b, hi_b = CHANNEL_RANGES[ch]
                    if kind == "num" and not (lo_b <= val <= hi_b):
                        return json_resp(400, {"error": "Alarm limit outside channel range"})
            for ch, (lo_b, hi_b) in CHANNEL_RANGES.items():
                if ch in item:
                    bounds = _limit_pair(item[ch])
                    if bounds is None:
                        return json_resp(400, {"error": "Alarm limit is not a number"})
                    for kind, val in bounds:
                        if kind == "num" and not (lo_b <= val <= hi_b):
                            return json_resp(400, {"error": "Alarm limit outside channel range"})
            # No check on "maint": the firmware reads it with the limit reader and ignores what is not a number.
        return None

    def _apply_alarms_section(
        self,
        alm: dict[str, Any],
        cfg_work: dict[str, Any],
        applied: set[str],
        reboot_for: set[str],
        reject: Any,
    ) -> None:
        sensors = alm.get("sensors", [])
        if isinstance(sensors, list):
            now = self._now_epoch()
            for item in sensors:
                if not isinstance(item, dict) or "idx" not in item:
                    continue
                idx = _json_int(item["idx"])  # parseIntStrict(jsonRawToken(obj, "idx")): "1" is slot 1, `true` and "1.0" are none
                if idx is None or not (0 <= idx < MAX_SENSORS):
                    continue
                slot = cfg_work["slots"][idx]
                if not slot["a"]:
                    continue

                for key, ch, pos in (("tmin", "temp", 0), ("tmax", "temp", 1), ("hmin", "hum", 0), ("hmax", "hum", 1)):
                    kind, val = _limit_value(item.get(key))
                    if kind == "num" and slot["lim"][ch][pos] != val:
                        slot["lim"][ch][pos] = val
                        applied.add("alarms")

                for ch, (_, hi_b) in CHANNEL_RANGES.items():
                    if ch in item:
                        old_pair = list(slot["lim"][ch])
                        for pos, (kind, val) in enumerate(_limit_pair(item[ch]) or []):
                            if kind == "num":
                                slot["lim"][ch][pos] = val
                        if slot["lim"][ch] != old_pair:
                            applied.add("alarms")
                    if slot["lim"][ch][0] >= slot["lim"][ch][1]:
                        new_hi = round(slot["lim"][ch][0] + 0.1, 1)
                        if new_hi > hi_b:
                            slot["lim"][ch][1] = hi_b
                            slot["lim"][ch][0] = hi_b - 0.1  # chMin = saneMax - 0.1f, with no rounding
                        else:
                            slot["lim"][ch][1] = new_hi
                        applied.add("alarms")

                # jsonBoolValue(obj, "active", stored): true, false, 1 and 0, quoted or not; what it cannot read keeps the
                # stored flag and does not name the field in `rejected`
                flag = _json_flag(item["active"]) if "active" in item else None
                if flag is not None and slot["al"] != flag:
                    slot["al"] = flag
                    applied.add("alarms")

                # The firmware discards the reader's verdict, so a maint that is not a number (null, text,
                # boolean, NaN, Infinity) is ignored with a 200 and the rest of the entry still applies.
                kind, maint_val = _limit_value(item.get("maint"))
                if kind == "num":
                    # The comparisons are on the float, as on the board. int(-0.5) is 0, which closed a window the board
                    # keeps (and left `rejected` empty), and 0.5 is no 0: (uint32_t)0.5 is 0 s from now
                    if maint_val < 0:
                        reject("maint")
                    elif maint_val == 0:
                        if slot["maint_until"] != 0:
                            slot["maint_until"] = 0
                            applied.add("maint")
                    else:
                        m = int(maint_val)
                        if m > MAINT_MAX_SEC:
                            m = MAINT_MAX_SEC
                            reject("maint")
                        new_until = now + m
                        if slot["maint_until"] != new_until:
                            slot["maint_until"] = new_until
                            applied.add("maint")

        if "sounds" in alm and isinstance(alm["sounds"], dict):
            # The board reads each key by type and merges (an absent key keeps the stored value). Storing whatever
            # JSON came let one commit write a 700-level list (the next deepcopy raised RecursionError) or a NaN
            # (GET /api/alarms then printed an invalid JSON token) into the live configuration.
            sounds_in = alm["sounds"]
            sounds_now = cfg_work["sounds"]
            before = dict(sounds_now)
            for key in SOUND_FLAG_KEYS:
                if key in sounds_in:
                    flag = _json_flag(sounds_in[key])  # jsonBoolValue(): unreadable keeps the value, and says nothing
                    if flag is not None:
                        sounds_now[key] = flag
            for key in SOUND_VOLUME_KEYS:
                if key in sounds_in:
                    volume = _json_uint(sounds_in[key], 100)  # 0..100, read as the board does: unreadable keeps it AND is reported
                    if volume is None:
                        reject(key)
                    else:
                        sounds_now[key] = volume
            for key in SOUND_MELODY_KEYS:
                if key in sounds_in:
                    sounds_now[key] = _melody_index(sounds_in[key])
            # The sounds live in reserved[] (CFG_RESERVED, a restart class) and the board classifies by comparing the
            # bytes before and after: a commit that changes nothing there does not ask for a restart.
            if sounds_now != before:
                reboot_for.add("web")

    def _apply_slots_section(
        self,
        slots_sec: dict[str, Any],
        cfg_work: dict[str, Any],
        applied: set[str],
        reboot_for: set[str],
        reject: Any,
    ) -> HttpResponse | None:
        items = slots_sec.get("s", [])
        if not isinstance(items, list):
            return None

        # Pass 1: atomic validation
        owner: dict[int, int] = {}
        # The slots this payload names, read the way pass 1 reads each "i": "1" frees the pins of slot 1 like 1
        touched = {n for item in items if isinstance(item, dict) and (n := _json_int(item.get("i"))) is not None}
        for position, slot in enumerate(cfg_work["slots"]):
            if not slot["a"] or position in touched:
                continue
            for pin in slot["p"]:
                if pin < MAX_SENSORS:
                    owner[pin] = position

        for item in items:
            if not isinstance(item, dict):
                continue
            idx = _json_int(item.get("i"))  # getInt(obj, "i", -1): parseIntStrict(jsonRawToken()), so "2" is slot 2
            if idx is None or not (0 <= idx < MAX_SENSORS):
                # getInt() of the board answers its default, -1, for a token that is not an integer
                shown = -1 if idx is None else idx
                return json_resp(400, {"error": f"slot {shown} out of range"})
            cur = cfg_work["slots"][idx]
            raw_type = item.get("t", cur["t"])
            # The same reader, so "3" is type 3, and `true` is no type: it was stored as the type 1 (a boolean in
            # /api/sensors) when this took isinstance(). The board keeps the stored type under a 200 for what is no integer;
            # this simulator refuses it with a 400 (README, "Divergências conhecidas").
            stype = _json_int(raw_type)
            if stype is None or (stype != 0 and stype not in SENSOR_TYPES):
                shown_type = json.dumps(raw_type)[:40] if stype is None else stype
                return json_resp(400, {"error": f"slot {idx}: bad type {shown_type}"})
            # jsonFlag(): true/false/1/0 (and the quoted spellings); anything else keeps the stored flag. A bare
            # bool(item["a"]) made "false" and 5 mean true and stored the raw value, whatever it was.
            flag = _json_flag(item["a"]) if "a" in item else None
            want_active = cur["a"] if flag is None else flag
            # getPins(): four pins, PIN_UNUSED for what a shorter list does not reach (_read_pins says what is refused)
            pins = _read_pins(item["p"]) if "p" in item else list(cur["p"])
            if pins is None:
                return json_resp(400, {"error": f"slot {idx}: invalid pins"})
            for p in pins:
                if p == PIN_UNUSED:
                    continue
                if p < 0 or p >= MAX_SENSORS:
                    return json_resp(400, {"error": f"slot {idx}: GP{p} not a sensor pin (0-{MAX_SENSORS - 1})"})
                if want_active and p in owner:
                    return json_resp(400, {"error": f"slot {idx}: GP{p} already used by slot {owner[p]}"})
                if want_active:
                    owner[p] = idx
            if want_active and stype == 0:
                return json_resp(400, {"error": f"slot {idx}: set a type before enabling"})
            if want_active:
                # Every pin the type needs must be wired (Commit.cpp)
                for k, label in enumerate(SENSOR_TYPES[stype]["pins"]):
                    if pins[k] == PIN_UNUSED:
                        return json_resp(400, {"error": f"slot {idx}: pin {k} ({label}) not assigned"})
            # getStr() of the firmware reads anything that is not a JSON string as "" (Commit.cpp), and
            # that empty string is what pass 2 stores: a number never lands in a text field.
            nm = item["name"] if isinstance(item.get("name"), str) else ""
            if nm and not is_valid_name(nm, 31):
                return json_resp(400, {"error": f"slot {idx}: invalid name"})
            if "hwId" in item:
                hw = item["hwId"] if isinstance(item["hwId"], str) else ""
                if hw and not is_valid_hw_id(hw):
                    return json_resp(400, {"error": f"slot {idx}: invalid hwId"})
                if want_active and not hw:
                    return json_resp(400, {"error": f"slot {idx}: hardware ID cannot be empty on an active slot"})
            # slots[].lim is not judged here: the firmware reads it while applying and names a malformed channel
            # in "rejected" ("slots.lim") with the rest of the slot applied (Commit.cpp).

        # Pass 2: apply
        for item in items:
            if not isinstance(item, dict):
                continue
            idx = _json_int(item.get("i"))
            assert idx is not None  # pass 1 refused every slot object whose "i" is no slot
            slot = cfg_work["slots"][idx]
            for key, target in (("t", "t"), ("a", "a"), ("p", "p"), ("name", "name"), ("hwId", "hwId")):
                if key not in item:
                    continue
                value = item[key]
                if key in ("name", "hwId") and not isinstance(value, str):
                    value = ""  # see pass 1: a non-string text field is stored empty, never as a number
                if key == "t":
                    value = _json_int(value)  # the number, never the text "3" that carried it
                if key == "a":
                    value = _json_flag(value)
                    if value is None:
                        continue  # unreadable: the stored flag stays, as in pass 1
                if key == "p":
                    value = _read_pins(value)  # four pins, PIN_UNUSED for what the list does not reach
                if value != slot[target]:
                    slot[target] = copy.deepcopy(value)
                    if key == "t":
                        # Firmware zeroes the slot's ROM and updates provision epoch when its sensor type changes.
                        slot["rom"] = "0000000000000000"
                        slot["pe"] = self._now_epoch()
                    reboot_for.add("slots")
            al = _json_flag(item["al"]) if "al" in item else None  # getBool(obj, "al"): unreadable keeps the flag
            if al is not None and al != slot["al"]:
                slot["al"] = al
                applied.add("alarms")
            if "lim" in item and isinstance(item["lim"], dict):
                for ch, (lo_b, hi_b) in CHANNEL_RANGES.items():
                    if ch not in item["lim"]:
                        continue
                    bounds = _limit_pair(item["lim"][ch])
                    if bounds is None:
                        reject("slots.lim")
                        continue
                    for pos, (kind, val) in enumerate(bounds):
                        if kind == "num":
                            slot["lim"][ch][pos] = max(lo_b, min(hi_b, val))
                    applied.add("alarms")
        return None

    def _apply_sys_section(
        self,
        sys_sec: dict[str, Any],
        cfg_work: dict[str, Any],
        applied: set[str],
        reboot_for: set[str],
        reject: Any,
    ) -> None:
        if "name" in sys_sec:
            nm = _json_string(sys_sec["name"]).strip(BOARD_BLANKS)  # getStr() then trim() (WebManager_Commit.cpp)
            if is_valid_name(nm, 31):
                if nm != cfg_work["name"]:
                    cfg_work["name"] = nm
                    reboot_for.add("identity")
            else:
                reject("name")

        if "tz" in sys_sec:
            tz = _json_int(sys_sec["tz"])  # -12..14 through parseIntStrict(jsonRawToken()), as the board: "-5" is -5
            if tz is not None and -12 <= tz <= 14:
                if tz != cfg_work["tz"]:
                    cfg_work["tz"] = tz
                    reboot_for.add("time")
            else:
                reject("tz")

        if self._has_panel() and any(k in sys_sec for k in ("pin_min", "pin_kb", "pin_alpha")):
            # parseIntStrict(jsonRawToken()) of each key that is there: "5" is 5 and `true` is no number; one
            # that is no number refuses the whole set (the three travel together)
            p_min = _json_int(sys_sec.get("pin_min", cfg_work["pin_min"]))
            p_kb = _json_int(sys_sec.get("pin_kb", cfg_work["pin_kb"]))
            p_alpha = _json_int(sys_sec.get("pin_alpha", cfg_work["pin_alpha"]))
            if p_min is not None and p_kb is not None and p_alpha is not None and is_valid_pin_policy(p_min, p_kb, p_alpha):
                if (p_min, p_kb, p_alpha) != (cfg_work["pin_min"], cfg_work["pin_kb"], cfg_work["pin_alpha"]):
                    cfg_work["pin_min"] = p_min
                    cfg_work["pin_kb"] = p_kb
                    cfg_work["pin_alpha"] = p_alpha
                    applied.add("users")
            else:
                reject("pin_min")

        if "log_n" in sys_sec and self._since("3.1.0-pro"):
            # The number of event-log files, read like tz. Out of 2..64 it is refused, never pulled to an end, and nothing
            # restarts. The board decides the restart by comparing the stored bytes, so a count other than the stored byte
            # restarts the device ("web"), whose boot trims the log, and the same count changes nothing. The byte is 0 until
            # the first save, so on a device that never saved log_n even the 6 it reads restarts it once. v3.0.4-pro does not
            # know the key and passes over it, as it does with any key it does not read.
            log_n = _json_int(sys_sec["log_n"])
            if log_n is not None and LOG_N_MIN <= log_n <= LOG_N_MAX:
                if log_n != cfg_work["log_n"]:
                    cfg_work["log_n"] = log_n
                    reboot_for.add("web")
            else:
                reject("log_n")

    def _apply_users_section(
        self,
        users_sec: dict[str, Any],
        caller: UserRecord,
        cfg_work: dict[str, Any],
        users_work: list[UserRecord | None],
        dry: bool,
        creds: list[dict[str, str]],
        applied: set[str],
        reboot_for: set[str],
        reject: Any,
    ) -> None:
        actions = users_sec.get("actions", [])
        if not isinstance(actions, list):
            return
        # v3.1.0-pro: the server account, found once for the request (no action in it can move it: add refuses the name,
        # del refuses the account), and who the caller is to it. On v3.0.4-pro there is no server: -1 matches no slot.
        v310 = self._since("3.1.0-pro")
        srv_slot = self._server_slot(users_work) if v310 else -1
        caller_is_server = srv_slot > 0 and caller.slot == srv_slot
        grant_mask = PERM_ALL_BITS if self._since("3.3.0-pro") else LEGACY_ALL_BITS
        caller_is_admin = caller.slot == 0 or caller.perms == PERM_FULL_ADMIN
        for act in actions[:16]:
            if not isinstance(act, dict):
                reject("users.type")
                continue
            atype = act.get("type", "")
            if atype == "add":
                name = _json_string(act.get("name")).strip(BOARD_BLANKS)  # WebManager_Commit.cpp
                reserved = equals_ignore_case_ascii(name, "admin") or (v310 and equals_ignore_case_ascii(name, SERVER_ACCOUNT))
                if not is_valid_name(name, 15) or reserved:
                    reject("users.name")
                    continue
                if any(u and u.active and equals_ignore_case_ascii(u.name, name) for u in users_work):
                    reject("users.dup")
                    continue
                # parseIntStrict(jsonRawToken()) when the key is there, 0 when it is not: a quoted "265" is the
                # number 265, and what is no whole number from 0 to the firmware grant mask is "users.perms"
                perms = _json_uint(act["perms"], grant_mask) if "perms" in act else 0
                if perms is None:
                    reject("users.perms")
                    continue
                if (perms & ~caller.perms) != 0:
                    reject("users.perms")
                    continue
                slot = next((i for i in range(1, MAX_USERS) if (u := users_work[i]) is None or not u.active), -1)
                if slot < 0:
                    reject("users.full")
                    continue

                temp_pw = "".join(secrets.choice(TEMP_PASS_ALPHABET) for _ in range(8))
                new_u = UserRecord(
                    slot=slot,
                    active=True,
                    name=name,
                    pass_hash=sha256_latin1(temp_pw),
                    perms=perms,
                    must_change_password=True,
                )
                pin = _json_string(act.get("pin"))  # a PIN that is not a string reads as "": no PIN, and no complaint
                if pin:
                    if not self._set_user_pin(new_u, pin, cfg_work, users_work):
                        reject("users.pin")
                users_work[slot] = new_u
                applied.add("users")
                if not dry:
                    creds.append({"u": name, "p": temp_pw})

            elif atype == "pin":
                if not self._has_panel():
                    reject("users.pin")
                    continue
                uid = _json_uint(act.get("id"), MAX_USERS - 1)  # parseIntStrict(jsonRawToken()): "7" is 7
                if uid is None:
                    reject("users.id")
                    continue
                target = users_work[uid]
                if not target or not target.active:
                    reject("users.id")
                    continue
                if uid == 0 and caller.slot != 0 and caller.perms != PERM_FULL_ADMIN:
                    reject("users.id")
                    continue
                if uid != caller.slot and (target.perms & ~caller.perms) != 0:
                    reject("users.id")
                    continue
                if uid == srv_slot:  # v3.1.0-pro: the server never has a PIN, whoever asks
                    reject("users.id")
                    continue
                pin = _json_string(act.get("pin"))  # "" clears the PIN, and so does a value that is not a string
                was_must_change = target.must_change_pin
                if not self._set_user_pin(target, pin, cfg_work, users_work):
                    reject("users.pin")
                else:
                    if uid == 0 and pin and pin != "1234" and was_must_change:
                        reboot_for.add("web")
                    else:
                        applied.add("users")

            elif atype in ("del", "reset"):
                uid = _json_uint(act.get("id"), MAX_USERS - 1)  # as above; slot 0, the admin, is never a target
                if uid is None or uid < 1:
                    reject("users.id")
                    continue
                target = users_work[uid]
                if not target or not target.active:
                    reject("users.id")
                    continue
                if uid != caller.slot and (target.perms & ~caller.perms) != 0:
                    reject("users.id")
                    continue
                # v3.1.0-pro: nobody deletes the server, and only an admin or the server itself resets its password
                if uid == srv_slot and (atype == "del" or not (caller_is_admin or caller_is_server)):
                    reject("users.id")
                    continue
                if atype == "del":
                    users_work[uid] = None
                    applied.add("users")
                else:
                    temp_pw = "".join(secrets.choice(TEMP_PASS_ALPHABET) for _ in range(8))
                    target.pass_hash = sha256_latin1(temp_pw)
                    target.must_change_password = True
                    applied.add("users")
                    if not dry:
                        creds.append({"u": target.name, "p": temp_pw})

            elif atype == "perm" and v310:
                # v3.1.0-pro: the bits and nothing else (password, forced change and PIN stay); live, and the target's open
                # session takes them at its next request (_authenticate). The account first, refused as users.id: an admin
                # reaches any account but slot 0 and its own; the server any but its own and an admin's; another user
                # manager only an account whose bits are all its own, never an admin, the server or itself.
                uid = _json_uint(act.get("id"), MAX_USERS - 1)
                target = users_work[uid] if uid is not None else None
                if uid is None or uid < 1 or not target or not target.active or uid == caller.slot:
                    reject("users.id")
                    continue
                target_is_admin = target.perms == PERM_FULL_ADMIN  # slot 0, the other admin, is out by uid >= 1
                if not caller_is_admin and (
                    uid == srv_slot or target_is_admin or not (caller_is_server or (target.perms & ~caller.perms) == 0)
                ):
                    reject("users.id")
                    continue
                # Then the bits, refused as users.perms: a whole number from 0 to the firmware grant mask that must be there (absent
                # is refused, never read as 0), and only an admin adds a bit it does not hold itself.
                new_perms = _json_uint(act["perms"], grant_mask) if "perms" in act else None
                if new_perms is None or (not caller_is_admin and ((new_perms & ~target.perms) & ~caller.perms) != 0):
                    reject("users.perms")
                    continue
                target.perms = new_perms
                applied.add("users")
            else:
                reject("users.type")  # on v3.0.4-pro a "perm" lands here too: the board did not know it

    def _set_user_pin(
        self,
        target: UserRecord,
        pin: str,
        cfg_work: dict[str, Any],
        users_work: list[UserRecord | None],
    ) -> bool:
        if not self._has_panel():
            return False
        if pin == "":
            target.pin_hash = ""
            target.must_change_pin = False
            return True
        if not is_valid_pin(pin, cfg_work["pin_min"], cfg_work["pin_kb"], cfg_work["pin_alpha"]):
            return False
        digest = self._hash_pin(pin)
        for u in users_work:
            if u and u.active and u.slot != target.slot and u.pin_hash == digest:
                return False
        target.pin_hash = digest
        target.must_change_pin = False
        return True

    def _rate_limited(self, client_ip: str, interval: float) -> bool:
        # Layout writes and calibration share the last accepted request per IP, with different windows.
        now = time.monotonic()
        last = self._rate_limits.get(client_ip)
        if last is not None and now - last < interval:
            return True
        self._rate_limits[client_ip] = now
        return False

    def _advance_calib_version(self) -> None:
        # A restored file can already be ahead of the clock, even after NTP returns.
        self._calib_version = max(self._calib_version + 1, self._now_epoch() if self._ntp_synced else 0)

    def _handle_calib_get(self, headers: dict[str, str]) -> HttpResponse:
        user, _ = self._authenticate(headers)
        if not user or not user.perms & PERM_CALIB:
            return json_resp(403, {"error": "Forbidden"})
        sensors = []
        for s in self._cfg["slots"]:
            if not s["a"]:
                continue
            blocked = s["i"] in self._calib_blocked
            keys = SENSOR_TYPES[s["t"]]["channels"]
            item: dict[str, Any] = {
                "slot": s["i"], "gpio": s["p"][0], "rom": s["rom"] or "0000000000000000",
                "hwId": s["hwId"], "name": s["name"], "hasHum": "hum" in keys, "hasPress": "press" in keys,
                "channels": [],
            }
            if self._since("3.4.0-pro"):
                item["blocked"] = blocked
            # Channel numbers are fixed: BMP280 pressure is still channel 2 without humidity.
            for index, key in enumerate(("temp", "hum", "press")):
                raw = None if blocked or key not in keys else round(float(s["readings"].get(key, 0)), 2)
                item[key + "Read"] = raw
                item[key + "Offset"] = 0.0
                if key in keys:
                    dec = s["dec"][key]
                    lo, hi = CHANNEL_RANGES[key]
                    item["channels"].append({
                        "ch": index, "key": key, "unit": CHANNEL_UNITS[key], "dec": dec, "label": "ch_" + key,
                        "read": None if raw is None else round(raw, dec), "raw": raw, "offset": 0.0,
                        "min": lo, "max": hi, "mode": "lin", "pts": [],
                    })
            sensors.append(item)
        return json_resp(200, {
            "ntp": self._ntp_synced, "calibVersion": self._calib_version, "picoUID": self.uid, "sensors": sensors,
        }, {"Cache-Control": "no-store"})

    @staticmethod
    def _needs_calib_clock(item: dict[str, Any], channels: list[str]) -> bool:
        if item.get("default") is not True:
            return True
        curves, refs = item.get("cal"), item.get("refs")
        for key in channels:
            # An empty curve clears a correction. A zero reference is also a real edit.
            if isinstance(curves, dict) and key in curves:
                return True
            if isinstance(refs, dict) and key in refs or "ref" + key.title() in item:
                return True
        return False

    def _handle_calib_post(
        self, headers: dict[str, str], args: list[tuple[str, str]], client_ip: str
    ) -> HttpResponse:
        user, _ = self._authenticate(headers)
        if not user or (user.perms & PERM_CALIB) == 0:
            return json_resp(403, {"error": "Forbidden"})
        # A refusal after the limiter consumes the window, even when the clock is invalid.
        if self._rate_limited(client_ip, CALIB_MIN_INTERVAL_SEC):
            return json_resp(429, {"error": "rate limited"}, {"Retry-After": "5"})
        supports_default = self._since("3.4.0-pro")
        if not supports_default and not self._ntp_synced:
            return json_resp(503, {"error": "NTP not synced"})
        # The body is read from the "plain" argument: only a body that is not urlencoded becomes one, so a JSON
        # body sent as application/x-www-form-urlencoded reads as empty here, as on the board.
        body = _first_wins(args).get("plain", "")
        if not body:
            return json_resp(400, {"error": "empty body"})
        if len(body.encode("utf-8")) > 8192:
            return json_resp(413, {"error": "payload too large"})
        try:
            # json.loads accepts NaN/Infinity: the field readers below treat them as "no slot / no text"
            data = json.loads(body)
        except (ValueError, RecursionError):
            return json_resp(400, {"error": "Invalid JSON"})
        if not isinstance(data, dict):
            return json_resp(400, {"error": "Expected JSON object"})
        sensors = data.get("sensors", [])
        if not isinstance(sensors, list):
            return json_resp(400, {"error": "Invalid sensors"})

        # Pass A: validate the whole payload and touch nothing, so a 400 leaves the device as it was
        # (Calib.cpp).
        needs_ntp = False
        idents: list[tuple[int, str, str]] = []
        for item in sensors:
            if not isinstance(item, dict):
                continue
            slot_idx = item.get("slot", item.get("gpio", -1))
            if isinstance(slot_idx, bool) or not isinstance(slot_idx, int) or not (0 <= slot_idx < MAX_SENSORS):
                continue
            if not self._cfg["slots"][slot_idx]["a"]:
                continue
            new_id = _c_string_field(item, "hwId", 16)
            if new_id and not is_valid_hw_id(new_id):
                return json_resp(400, {"error": f"slot {slot_idx}: invalid hwId"})
            channels = SENSOR_TYPES[self._cfg["slots"][slot_idx]["t"]]["channels"]
            needs_ntp |= self._needs_calib_clock(item, channels)
            # A bad name is sanitized, never refused (Calib.cpp)
            idents.append((slot_idx, new_id, sanitize_name(_c_string_field(item, "name", 32))))

        if needs_ntp and not self._ntp_synced:
            return json_resp(503, {"error": "NTP not synced"})

        # Pass B: the payload validated, the renames land.
        for slot_idx, new_id, new_name in idents:
            self._calib_blocked.discard(slot_idx)
            slot = self._cfg["slots"][slot_idx]
            if new_id:
                slot["hwId"] = new_id
            if new_name:
                slot["name"] = new_name
                if slot["t"] == 1 and slot["rom"] and slot["rom"] != "0000000000000000":
                    self._calib_names_by_rom[slot["rom"]] = new_name
        self._persist_cfg()
        if idents:
            self._advance_calib_version()
        version = self._calib_version if idents else (self._now_epoch() if self._ntp_synced else 0)
        return json_resp(200, {"ok": True, "version": version})

    def _handle_action(self, headers: dict[str, str], args: list[tuple[str, str]]) -> HttpResponse:
        user, err = self._require_perm(headers, PERM_SYS_CONFIG)
        if err:
            return err
        assert user is not None
        form = _first_wins(args)
        op = form.get("op", "")

        if op == "tel_sync":
            if self._since("3.2.5-pro") and self._rssi < -88:
                return json_resp(503, {"ok": False, "error": "low_rssi", "rssi": self._rssi, "min": -88})
            # Synthetic samples only. Never expose a configured URL, key, header or user data in diagnostics.
            self._terminals["syslog"].push(lvl=1, line="<14>1 - simut-sim telemetry - - - tel_sync")
            trace = {"ctx": 200, "dnsMs": 0, "tcpMs": 0, "tlsMs": 0, "httpMs": 1} if self._since("3.3.1-pro") else {}
            self._terminals["tel"].push(
                ep=self._now_epoch(), up=int(time.monotonic() - self._boot_time), line="DATA", tr="HTTP",
                ok=True, st=200, ms=1, plen=2, tgt="http://example.invalid/telemetry", hdr="", pay="[]", **trace,
            )
            return json_resp(200, {"ok": True})

        if op == "tel_reset":
            return json_resp(200, {"ok": True})

        if op == "reboot":
            if self._is_touch_active():
                return json_resp(503, {"error": "Display in use. Retry shortly."}, {"Retry-After": "5"})
            self._trigger_reboot()
            return json_resp(200, {"ok": True})

        if op == "sensor_scan":
            now = time.monotonic()
            if self._scan_until > now:
                return json_resp(200, {"busy": True})
            self._scan_until = now + 0.15
            self._scan_ready = True
            return json_resp(202, {"started": True})

        if op == "scan_results":
            if not self._scan_ready or time.monotonic() < self._scan_until:
                return json_resp(
                    200,
                    {
                        "scanning": True,
                        "step": 4 if self._scan_ready else 0,
                        "total": 16,
                        "pin": 3 if self._scan_ready else 0,
                        "bus": "GPIO" if self._scan_ready else "",
                        "found": 1 if self._scan_ready else 0,
                    },
                )
            self._scan_ready = False
            return json_resp(
                200,
                {
                    "scanning": False,
                    "found": [
                        {"pin": 0, "type": 1, "rom": "28FF641E8016034A", "name": "DS18B20"},
                        {"pin": 3, "type": 2, "rom": "", "name": "DHT22"},
                        {"pin": 255, "type": 5, "rom": "", "name": "BMP280", "sda": 4, "scl": 5},
                    ],
                },
            )

        if op not in ("sensor_wipe", "sensor_accept"):
            return json_resp(400, {"error": "op"})

        # parseIntStrict(), not int(): int() reads "1_0" as 10 and accepts blanks and other scripts' digits
        # (WebManager_Calib.cpp). A missing slot is "" and fails the same way (hasArg() is false).
        slot_idx = parse_int_strict(form.get("slot", ""))
        if slot_idx is None or not (0 <= slot_idx < MAX_SENSORS):
            return json_resp(400, {"error": "slot"})

        slot = self._cfg["slots"][slot_idx]
        if op == "sensor_wipe":
            slot["pe"] = self._now_epoch()
            self._persist_cfg()
            return json_resp(200, {"ok": True})

        # sensor_accept
        if not slot["a"] or slot["t"] != 1:
            return json_resp(409, {"error": "notds18b20"})
        if slot_idx in self._calib_blocked:
            self._calib_blocked.remove(slot_idx)
            self._advance_calib_version()
        return json_resp(200, {"ok": True, "epoch_moved": False})


class _DeadlineReader(io.RawIOBase):
    """The read side of one connection, with the board's wall-clock budgets instead of a timeout per recv().

    socket.settimeout() restarts at every recv(), so a peer sending one byte every 0.4 s never trips a 15 s (or 3 s)
    timeout and keeps its thread for ever. The board counts from a fixed instant (Parsing.cpp: simutReadLine() and
    readBytesWithTimeout() compare millis() with a deadline), so here every recv() is given only the time that is left:
      - waiting for the first byte of a request: idle_timeout per recv (the first recv is the whole wait);
      - from that first byte to the end of the headers: parse_budget in all (SIMUT_PARSE_BUDGET_MS);
      - the body, once the headers are in: set_budget(request_timeout) (SIMUT_BODY_BUDGET_MS).
    An overrun raises TimeoutError, which handle_one_request() turns into a close without an answer, as the board
    drops the client (CLIENT_MUST_STOP)."""

    def __init__(self, sock: socket.socket, idle_timeout: float, parse_budget: float) -> None:
        super().__init__()
        self._sock = sock
        self._idle = idle_timeout
        self._parse_budget = parse_budget
        self._deadline: float | None = None
        self._parse_clock_pending = True

    def readable(self) -> bool:
        return True

    def wait_for_request(self) -> None:
        """A new request is about to be read: no budget of the previous one may carry over on a kept-alive connection."""
        self._deadline = None
        self._parse_clock_pending = True

    def set_budget(self, seconds: float) -> None:
        self._deadline = time.monotonic() + seconds
        self._parse_clock_pending = False

    def readinto(self, buffer: Any) -> int:
        if self._deadline is None:
            timeout = self._idle
        else:
            timeout = self._deadline - time.monotonic()
            if timeout <= 0:  # never settimeout(0): that would turn the socket non-blocking
                raise TimeoutError("request budget spent")
        self._sock.settimeout(timeout)
        try:
            got = self._sock.recv_into(buffer)
        finally:
            self._sock.settimeout(self._idle)  # the response is written under the idle timeout, never a sliver of budget
        if got and self._parse_clock_pending:
            # The first byte of the request has arrived: the request line and all the headers have parse_budget from now
            self._deadline = time.monotonic() + self._parse_budget
            self._parse_clock_pending = False
        return got


class _SimutHTTPHandler(BaseHTTPRequestHandler):
    server: SimutServer
    # The device answers HTTP/1.1 with keep-alive (on by default since v2.3.0, HTTPServer.cpp). The default HTTP/1.0
    # closed every connection after the answer WITHOUT a "Connection: close" header, so the JDK HttpClient (which only
    # reads that header) pooled a dying connection and the next back-to-back request sometimes got no answer at all.
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        # Three budgets, as on the device (see _DeadlineReader): the wait for the next request on a kept-alive connection
        # (idle_timeout, 5 s), the request line plus headers (parse_timeout, 3 s) and the body (request_timeout, 15 s),
        # the last two counted in wall-clock time. Without them a Content-Length longer than the body, or a peer that
        # dribbles bytes, pins a thread for ever. A timed-out read raises TimeoutError, which handle_one_request turns
        # into a plain close of the connection.
        self.connection.settimeout(self.server.idle_timeout)
        self.rfile.close()  # the stock buffered reader (a per-recv timeout); the one below replaces it
        self._reader = _DeadlineReader(self.connection, self.server.idle_timeout, self.server.parse_timeout)
        self.rfile = io.BufferedReader(self._reader, io.DEFAULT_BUFFER_SIZE)

    def handle_one_request(self) -> None:
        self._reader.wait_for_request()
        super().handle_one_request()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if self.server.verbose:
            super().log_message(format, *args)

    def _send_plain(self, status: int, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def _dispatch(self, method: str) -> None:
        # headerValue.toInt() of the board is atol(): a Content-Length that is not a number reads as 0 and the request
        # goes on without a body (it was a 400 here), and a negative one is no body either.
        length = _content_length_like_the_board(self.headers.get("Content-Length"))
        if length > MAX_BODY_BYTES:
            # Refuse before reading: an unbounded rfile.read() lets any client exhaust memory. A simulator guard on every
            # route: the board has no such 413 and simply reads (README, "Divergências conhecidas").
            self._send_plain(413, "Payload Too Large")
            return
        if length > 0:
            self._reader.set_budget(self.server.request_timeout)  # the WHOLE body has this long, not each read
            body = self.rfile.read(length)
        else:
            body = b""
        headers = {k: v for k, v in self.headers.items()}
        try:
            resp = self.server.device.handle_request(
                method=method,
                raw_path=self.path,
                headers=headers,
                body=body,
                client_ip=self.client_address[0],
            )
        except DeviceRebootingError:
            self.close_connection = True
            return
        if not self.path.startswith("/_sim/") and self.server.device._is_rebooting():
            # The request that triggered a reboot answers first and then drops the connection (client().stop()).
            self.close_connection = True
        self.send_response(resp.status)
        self.send_header("Content-Type", resp.content_type)
        self.send_header("Content-Length", str(len(resp.body)))
        for k, v in resp.headers.items():
            self.send_header(k, v)
        # Same decision as the device's _prepareHeader: keep-alive unless the request asked to close.
        self.send_header("Connection", "close" if self.close_connection else "keep-alive")
        self.end_headers()
        if resp.body:
            self.wfile.write(resp.body)

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._dispatch("OPTIONS")

    # The framework parses PUT, PATCH and DELETE like a POST (Parsing.cpp) and, finding no handler for them, answers
    # through the not-found handler: 404. http.server would answer 501 with an HTML page of its own.
    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")


class SimutServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    # The listen backlog. socketserver's 5 let the kernel drop the SYN of every connection past the 6th that arrived before
    # accept() ran, and the client resent it a second later: in a burst of 16 simultaneous connections the slowest took
    # 1.01 to 1.05 s with 5 and 0.00 s with 128 (5 runs each, Python 3.14.4, loopback, 2026-12-09). Not something the board
    # does; it only keeps the simulator from adding a delay of its own.
    request_queue_size = 128

    def __init__(
        self,
        host: str,
        port: int,
        device: SimutDevice,
        verbose: bool = False,
        request_timeout: float = REQUEST_TIMEOUT_SEC,
        idle_timeout: float = IDLE_KEEPALIVE_SEC,
        parse_timeout: float = PARSE_BUDGET_SEC,
    ) -> None:
        self.device = device
        self.verbose = verbose
        self.request_timeout = request_timeout
        self.idle_timeout = idle_timeout
        self.parse_timeout = parse_timeout
        super().__init__((host, port), _SimutHTTPHandler)
        self._thread: threading.Thread | None = None

    def start_background(self) -> None:
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
        if self._thread:
            self._thread.join(timeout=2.0)


def main() -> int:
    parser = argparse.ArgumentParser(description="SIMUT local HTTP simulator")
    parser.add_argument("--host", default=os.environ.get("SIMUT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("SIMUT_PORT", "18080")))
    parser.add_argument("--uid", default=os.environ.get("SIMUT_UID", "SIMU000000000001"))
    parser.add_argument("--name", default=os.environ.get("SIMUT_NAME", "simut-sim"))
    parser.add_argument("--env", default=os.environ.get("SIMUT_ENV", "releasetwo"), choices=["releasetwo", "release", "alpha", "air"])
    parser.add_argument("--https-mode", action="store_true", default=os.environ.get("SIMUT_HTTPS_MODE", "0") == "1")
    parser.add_argument("--reboot-ms", type=int, default=int(os.environ.get("SIMUT_REBOOT_MS", "800")))
    parser.add_argument("--webhook-url", default=os.environ.get("SIMUT_WEBHOOK_URL"))
    parser.add_argument("--cors-origin", default=os.environ.get("SIMUT_CORS_ORIGIN"))
    parser.add_argument("--admin-pass", default=os.environ.get("SIMUT_ADMIN_PASS", "admin1234"))
    parser.add_argument("--service-pass", default=os.environ.get("SIMUT_SERVICE_PASS", "servidor1234"))
    parser.add_argument("--firmware", default=os.environ.get("SIMUT_FIRMWARE", FIRMWARE_VERSIONS[0]), choices=FIRMWARE_VERSIONS)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    if args.firmware not in FIRMWARE_VERSIONS:  # argparse checks choices on the command line, not on a default from SIMUT_FIRMWARE
        parser.error(f"SIMUT_FIRMWARE={args.firmware!r} is not one of {', '.join(FIRMWARE_VERSIONS)}")

    device = SimutDevice(
        uid=args.uid,
        name=args.name,
        env=args.env,
        https_mode=args.https_mode,
        reboot_ms=args.reboot_ms,
        webhook_url=args.webhook_url,
        cors_origin=args.cors_origin,
        admin_pass=args.admin_pass,
        service_pass=args.service_pass,
        ver=args.firmware,
    )
    server = SimutServer(args.host, args.port, device, verbose=not args.quiet)
    print(f"SIMUT simulator listening on http://{args.host}:{server.server_address[1]} (uid={device.uid}, env={device.env}, firmware={device.ver})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
