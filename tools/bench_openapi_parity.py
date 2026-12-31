#!/usr/bin/env python3
"""Respostas reais de uma placa SIMUT contra openapi/simut-api.yaml: o contrato conferido onde ele vale.

Só bancada, nunca no CI (precisa de uma placa). Chama as rotas que não mudam nada, mais o login de que elas
precisam, um commit_all em dry run e, só antes da v3.4.0-pro com ntp 0, POST /api/calib, que ela então recusa antes
de ler o corpo. Cada resposta é validada contra o schema que o contrato documenta para aquele método, caminho e
status. Um status que o contrato não documenta é achado. Um cabeçalho é achado em dois casos: o contrato o marca
`required: true` (o campo do Header Object, falso quando ausente) e ele falta, ou a resposta o traz e o contrato só o
documenta noutras respostas da mesma operação (um `Retry-After` no `503` de `/api/calib`, que o contrato diz não ter).
Um cabeçalho documentado sem `required` pode faltar: o `503` `no memory` de `commit_all` não tem `Retry-After`.

    SIMUT_BENCH_PASS=... python3 tools/bench_openapi_parity.py --url https://192.168.3.24:8080 --cafile cert.pem

A senha vem do ambiente (SIMUT_BENCH_PASS) e nunca é impressa. Cada pedido abre a sua conexão, então a ferramenta
não cai na fronteira de ociosidade do keep-alive da placa. `--spec` valida contra outra cópia do contrato: uma cópia
com mutante precisa reprovar, e é assim que se confere que a ferramenta morde. Contra o simulador
(`--url http://127.0.0.1:PORTA`) ela serve de prova do instrumento antes da placa.

Saída: 0 todas as respostas conferem; 1 achados; 2 a placa ou o contrato não puderam ser lidos.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "openapi"))

import validate_openapi as vo  # noqa: E402

TIMEOUT_S = 20.0
# GETs that only read. /api/users needs an account with PERM_USER_MGR (admin has it).
READ_ONLY_GETS = ("/api/perms", "/api/sec_status", "/api/users", "/api/status", "/api/config", "/api/sensors", "/api/alarms", "/api/calib")
# jsonschema messages of these keywords name properties, never echo a value; the others print the offending value,
# which in a real answer can be a token or a name, so they are reported by keyword and expected value only.
NAME_ONLY_KEYWORDS = frozenset({"required", "additionalProperties"})
# What the board can answer that the script cannot read: cut bodies, garbage status lines, JSON of the wrong shape.
READ_FAILURES = (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException)


@dataclass(frozen=True)
class Answer:
    status: int
    headers: dict[str, str]  # names in lower case
    cookies: list[str]
    body: bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 302 is an answer to check (it has its own entry in the contract), not a hop to follow."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call(
    opener: urllib.request.OpenerDirector,
    base: str,
    method: str,
    path: str,
    *,
    token: str | None = None,
    form: dict[str, str] | None = None,
    json_body: bytes | None = None,
) -> Answer:
    headers = {"Connection": "close"}
    data: bytes | None = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_body is not None:
        data = json_body
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)  # noqa: S310 - main() admits only http and https
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            return Answer(
                resp.status,
                {k.lower(): v for k, v in resp.headers.items()},
                resp.headers.get_all("Set-Cookie") or [],
                resp.read(),
            )
    except urllib.error.HTTPError as exc:
        return Answer(
            exc.code,
            {k.lower(): v for k, v in exc.headers.items()},
            exc.headers.get_all("Set-Cookie") or [],
            exc.read(),
        )


def session_token(ans: Answer) -> str | None:
    for cookie in ans.cookies:
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("SIMUTSESS="):
                return part[len("SIMUTSESS=") :]
    return None


def documented_headers(doc: dict[str, Any], response: Any) -> dict[str, tuple[str, bool]]:
    """The headers a response object documents, as {lower-case name: (name as written, required)}.

    `required` is the Header Object's own flag; OpenAPI reads it as false when it is absent. Internal $refs (the
    response itself, as in the DisplayInUse component, or one of its headers) are followed.
    """
    entry = vo.resolve_local(doc, response)
    headers = entry.get("headers") if isinstance(entry, dict) else None
    found: dict[str, tuple[str, bool]] = {}
    for name, node in (headers if isinstance(headers, dict) else {}).items():
        header = vo.resolve_local(doc, node)
        found[str(name).lower()] = (str(name), isinstance(header, dict) and header.get("required") is True)
    return found


def check(doc: dict[str, Any], method: str, path: str, ans: Answer) -> list[str]:
    """Findings of one real answer against what the contract documents for it."""
    where = f"{method} {path} -> HTTP {ans.status}"
    route_path = path.split("?", 1)[0]
    try:
        responses = doc["paths"][route_path][method.lower()]["responses"]
    except (KeyError, TypeError):
        return [f"{where}: o contrato não tem a operação"]
    entry = vo.resolve_local(doc, responses.get(str(ans.status)))
    if not isinstance(entry, dict):
        return [f"{where}: status não documentado (documentados: {', '.join(sorted(map(str, responses)))})"]
    sent = {name.lower() for name in ans.headers}
    documented = documented_headers(doc, entry)
    found = [
        f"{where}: cabeçalho {name} ausente, e o contrato o marca required: true"
        for lower, (name, required) in documented.items()
        if required and lower not in sent
    ]
    # A header the contract documents for other answers of this operation and not for this one: the contract says
    # this answer has none, and the board sent it.
    elsewhere: dict[str, tuple[str, list[str]]] = {}
    for code, other in responses.items():
        if str(code) != str(ans.status):
            for lower, (name, _) in documented_headers(doc, other).items():
                elsewhere.setdefault(lower, (name, []))[1].append(str(code))
    found += [
        f"{where}: cabeçalho {name} presente, mas o contrato só o documenta nas respostas {', '.join(sorted(codes))} desta operação"
        for lower, (name, codes) in sorted(elsewhere.items())
        if lower in sent and lower not in documented
    ]
    content = entry.get("content") or {}
    media = content.get("application/json")
    if not content:
        if ans.body.strip():
            found.append(f"{where}: o contrato não documenta corpo e a placa mandou {len(ans.body)} B")
        return found
    if not isinstance(media, dict):
        return found  # a non-JSON body (text/plain, text/html) has no schema to hold it to
    try:
        payload = json.loads(ans.body)
    except ValueError:
        return [*found, f"{where}: o corpo não é JSON ({len(ans.body)} B)"]
    schema = vo.dereference_schema(doc, media.get("schema", {}))
    errors = sorted(vo.ByteAwareValidator(schema).iter_errors(payload), key=lambda e: [str(p) for p in e.absolute_path])
    for err in errors[:5]:
        at = "/".join(str(p) for p in err.absolute_path) or "(raiz)"
        if err.validator in NAME_ONLY_KEYWORDS:
            why = err.message
        else:
            why = f"viola {err.validator!r} (o contrato pede {err.validator_value!r})"
        found.append(f"{where}: {at}: {why[:160]}")
    if len(errors) > 5:
        found.append(f"{where}: mais {len(errors) - 5} erro(s) de schema")
    return found


def _version_at_least(ver: str, minimum: tuple[int, int, int]) -> bool:
    parts = ver.split("-", 1)[0].split(".")
    try:
        parsed = tuple(int(parts[i]) if i < len(parts) else 0 for i in range(3))
    except ValueError:
        return False
    return parsed >= minimum


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="endereço da placa, por exemplo https://192.168.3.24:8080")
    ap.add_argument("--cafile", help="certificado em que confiar no https (o autoassinado da placa)")
    ap.add_argument("--user", default="admin", help="conta do login (padrão: admin)")
    ap.add_argument("--spec", type=Path, default=ROOT / "openapi" / "simut-api.yaml", help="contrato a conferir")
    args = ap.parse_args(argv)

    password = os.environ.get("SIMUT_BENCH_PASS", "")
    if not password:
        print("FAIL: defina SIMUT_BENCH_PASS com a senha da conta", file=sys.stderr)
        return 2
    try:
        # The board hashes the Latin-1 bytes of the password; the error text would quote the character, so it is not shown.
        digest = hashlib.sha256(password.encode("latin-1")).hexdigest()
    except UnicodeEncodeError:
        print("FAIL: SIMUT_BENCH_PASS tem caractere fora de Latin-1 (acima de U+00FF), que a placa não aceita", file=sys.stderr)
        return 2
    try:
        doc, spec_findings = vo.load_spec(args.spec.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, vo.SpecError) as exc:
        print(f"FAIL: não foi possível ler o contrato {args.spec}: {exc}", file=sys.stderr)
        return 2
    if spec_findings:
        print(f"FAIL: o contrato {args.spec.name} tem chaves duplicadas; rode openapi/validate_openapi.py", file=sys.stderr)
        return 2

    scheme = urllib.parse.urlsplit(args.url).scheme
    if scheme not in ("http", "https"):
        print(f"FAIL: --url precisa ser http:// ou https://, não {args.url!r}", file=sys.stderr)
        return 2
    handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
    if scheme == "https":
        if not args.cafile:
            print("FAIL: https exige --cafile com o certificado da placa", file=sys.stderr)
            return 2
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=args.cafile)))
    opener = urllib.request.build_opener(*handlers)
    base = args.url.rstrip("/")

    problems: list[str] = []
    checked = 0

    def expect(method: str, path: str, ans: Answer) -> Answer:
        nonlocal checked
        checked += 1
        found = check(doc, method, path, ans)
        problems.extend(found)
        print(f"{'OK  ' if not found else 'FAIL'} {method} {path} -> HTTP {ans.status}")
        return ans

    try:
        init = expect("GET", "/api/login_init", call(opener, base, "GET", "/api/login_init"))
        nonce = str(json.loads(init.body)["nonce"])
        login = expect(
            "POST", "/api/login", call(opener, base, "POST", "/api/login", form={"user": args.user, "pass": digest, "nonce": nonce})
        )
        token = session_token(login)
        if token is None:
            print(f"FAIL: o login de {args.user} respondeu HTTP {login.status} sem SIMUTSESS", file=sys.stderr)
            return 2
        status: dict[str, Any] = {}
        for path in READ_ONLY_GETS:
            ans = expect("GET", path, call(opener, base, "GET", path, token=token))
            if path == "/api/status" and ans.status == 200:
                status = json.loads(ans.body)
        sys_info = status.get("sys") or {}
        version = str(sys_info.get("ver", ""))
        if _version_at_least(version, (3, 3, 0)):
            paths = ["/api/dash_layout", "/api/term?ch=syslog", "/api/term?ch=tel"]
            if _version_at_least(version, (3, 3, 1)):
                paths.extend(("/api/term?ch=mem", "/api/term?ch=flash"))
            for path in paths:
                expect("GET", path, call(opener, base, "GET", path, token=token))
        if _version_at_least(version, (3, 2, 5)):
            active_slots = [
                int(s["slot"]) for s in (status.get("sensors") or []) if isinstance(s, dict) and 0 <= int(s.get("slot", -1)) <= 15
            ]
            if active_slots:
                slot = active_slots[0]
                expect(
                    "GET",
                    f"/api/status?sensor={slot}",
                    call(opener, base, "GET", f"/api/status?sensor={slot}", token=token),
                )
            else:
                print("SKIP GET /api/status?sensor=<slot>: nenhum sensor ativo em 0..15")
        payload = json.dumps({"alarms": {"sensors": []}})
        expect("POST", "/api/commit_all", call(opener, base, "POST", "/api/commit_all", token=token, form={"_dry": "1", "_payload": payload}))
        # With default enrollment the clock check moved after parsing. Even an empty list can reach a save.
        if not _version_at_least(version, (3, 0, 4)) or _version_at_least(version, (3, 4, 0)):
            print("SKIP POST /api/calib: sem garantia de recusa antes da gravação")
        elif sys_info.get("ntp") == 0:
            calib = expect("POST", "/api/calib", call(opener, base, "POST", "/api/calib", token=token, json_body=b'{"sensors":[]}'))
            if calib.status == 429:
                # The 5 s rate limit is checked before the clock, and a run right after another bench test finds it
                # spent: wait as long as the board says, once, so the 503 itself is what gets checked.
                time.sleep(min(int(calib.headers.get("retry-after", "5")), 10) + 0.25)
                calib = expect("POST", "/api/calib", call(opener, base, "POST", "/api/calib", token=token, json_body=b'{"sensors":[]}'))
            if calib.status != 503:
                problems.append(f"POST /api/calib -> HTTP {calib.status}: com ntp 0 a placa deveria recusar com 503")
        else:
            print("SKIP POST /api/calib: o relógio está acertado, e a sonda só roda com ntp 0 (recusa antes de ler o corpo)")
        expect("GET", "/logout", call(opener, base, "GET", "/logout", token=token))
    except READ_FAILURES as exc:
        print(f"FAIL: a placa não respondeu como o roteiro espera: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if problems:
        print(f"FAIL: {len(problems)} achado(s) em {checked} respostas contra {args.spec.name}:", file=sys.stderr)
        for line in problems:
            print(f"  {line}", file=sys.stderr)
        return 1
    print(f"OK: {checked} respostas reais conferem com {args.spec.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
