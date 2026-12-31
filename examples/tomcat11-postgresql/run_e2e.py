#!/usr/bin/env python3
"""End-to-end proof of this example on the supported environment: Tomcat 11, Java 21 and PostgreSQL.

    python3 examples/tomcat11-postgresql/run_e2e.py --postgres 16 18

First, the script builds the SDK (`mvn install`) and this example's WAR (`mvn package`) once with a JDK 21; then,
for each PostgreSQL major, on 127.0.0.1 and on ports the kernel hands out:
  2. starts a `postgres:<major>` container, creates the application's role and database with a random password
     (never printed, never on a command line) and applies `sql/schema.sql`;
  3. starts the simulator and registers it in `simut_devices`, with two more devices: a decoy whose host is
     127.0.0.2, from which no webhook may come, and a device of this script that takes 6 s to answer anything;
  4. builds a private Tomcat instance (a CATALINA_BASE in a temporary directory over the Tomcat 11 of CATALINA_HOME,
     with a random SIMUT_API_TOKEN), deploys the WAR and checks the webhooks, the equalization through X-SIMUT-Cfg, the
     refusals (status, error code and that nothing was stored), the REST API against the types the README declares,
     and its error codes;
  4b. checks that the front API is closed: no token or a wrong one gives 401 and leaves the device as it was; a second
     PUT to a device whose first PUT is retrying, and a burst of them, get 429 at once and cost the webhook nothing;
     every PUT that reached the device left one audit line and no other request left one; container errors
     for an unknown route or wrong method are JSON without the server's name or a stack trace, and a body
     that stalls gets 400 without the server's name or a stack trace; nosniff is on;
  4c. starts two more Tomcats, one without SIMUT_API_TOKEN and one with 31 characters of it, and checks that the front
     API answers 503 api_auth_not_configured to everything, that the webhook still answers, and that the log carries
     one WARNING about it and never the token;
  5. undeploys and redeploys the WAR three times; after each undeploy the application must have logged out of the
     device and left no SDK thread and no class loader behind (a thread dump and a class histogram of the JVM, each
     first shown to see them with the application up), and Tomcat must have logged no leak warning;
  6. stops the simulator and checks that the API reports the device as unreachable;
  7. stops and removes what it started: its Tomcats, its simulator, its container, its fake device, its directory.

It never stops a process or a container it did not start. The exit status is 0 only when every check passed; failed
assertions do not stop the run, whereas an unexpected exception or timeout aborts that PostgreSQL major's run, records
a `run` failure, and proceeds to cleanup and the next major. tools/test_example_e2e.py tests the parsers and helpers.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

EXAMPLE = Path(__file__).resolve().parent
REPO = EXAMPLE.parent.parent
README = EXAMPLE / "README.md"
CONTEXT = "simut"  # target/simut.war
DEVICE_UID = "SIMU-E2E-0001"
DECOY_UID = "SIMU-E2E-DECOY"
SLOW_UID = "SIMU-E2E-SLOW"
SLOW_DEVICE_S = 6.0
SERVICE_USER = "servidor"
SERVICE_PASSWORD = "servidor1234"  # noqa: S105 - the simulator's documented default, not a secret
DB_ROLE = "simut"  # as in simut.env.example
WEBHOOK_DEADLINE_S = 4.0  # the board gives up on a POST after 4 s and sends the batch again
FAST_ANSWER_S = 1.0  # what "the answer does not wait for the reading of the device" is held to
API_TOKEN_MIN_LENGTH = 32  # the example refuses a shorter SIMUT_API_TOKEN as "not configured"
# Tomcat's stock HTTP connector waits 20 s on a stalled body, which would cost 20 s per PostgreSQL major here. The code
# path is the same (the body read throws a SocketTimeoutException), so this script's Tomcats wait less.
CONNECTION_TIMEOUT_MS = 8000
BURST = 260  # parallel PUTs of the security review's reproduction (Tomcat's connector has 200 threads)
BURST_DEADLINE_S = 5.0  # a burst of refused PUTs is answered within this, instead of holding threads for the device
TABLES = "simut_alarm_events,simut_devices,simut_readings,simut_sensors,simut_users"
# Tomcat's own words for a leak it finds when an application stops (catalina.jar, org/apache/catalina/loader/
# LocalStrings.properties in 11.0.30: webappClassLoader.stackTrace, warnTimerThread, checkThreadLocalsForLeaks and
# clearJdbc). The JVM of this script's Tomcat runs in English so that these are the words it writes.
LEAK_PATTERN = re.compile(r"failed to stop it|failed to remove it|memory leak|started a thread named")
WEBAPP_LOADER = "org.apache.catalina.loader.ParallelWebappClassLoader"
LIMITS = "SELECT limits_json::text FROM simut_sensors WHERE device_uid = :'uid' AND slot = :slot;"
READINGS = "SELECT count(*) FROM simut_readings WHERE device_uid = :'uid';"
ROWS_AT = "SELECT count(*) FROM simut_readings WHERE ts = to_timestamp(:ts);"
EVENTS = "SELECT count(*) FROM simut_alarm_events WHERE device_uid = :'uid' AND code = :'code';"
KNOWN_CFG = "SELECT upper(cfg_crc) FROM simut_devices WHERE uid = :'uid';"

JSON = {"Content-Type": "application/json"}
Answer = tuple[int, dict[str, str], bytes]  # status, headers, body


@dataclass
class Report:
    results: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append((name, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'}  {name}{': ' + detail if detail else ''}", flush=True)
        return ok

    def failed(self) -> int:
        return sum(1 for _, ok, _ in self.results if not ok)


# ---- parsers: pure, tested by tools/test_example_e2e.py ------------------------------------------------------


def log_sizes(logs: Path) -> dict[str, int]:
    """The size of each log file now, so that later only what was appended is read."""
    return {p.name: p.stat().st_size for p in logs.iterdir() if p.is_file()}


def new_log_lines(logs: Path, before: dict[str, int]) -> list[str]:
    """The lines appended to each log file since `before`; a file that did not exist then is read whole."""
    lines: list[str] = []
    for path in sorted(p for p in logs.iterdir() if p.is_file()):
        with path.open("rb") as f:
            f.seek(before.get(path.name, 0))
            lines += f.read().decode("utf-8", "replace").splitlines()
    return lines


def leak_lines(lines: list[str]) -> list[str]:
    return [line for line in lines if LEAK_PATTERN.search(line)]


def limits_equal(raw: str, channel: str, low: float, high: float) -> bool:
    """True when a stored limits_json holds exactly {"min": low, "max": high} for the channel: the keys count."""
    try:
        limits = json.loads(raw)
    except ValueError:
        return False
    return isinstance(limits, dict) and limits.get(channel) == {"min": low, "max": high}


def ts_interface_keys(text: str, name: str) -> set[str]:
    """The property names of `export interface <name> { ... }` in the README's TypeScript."""
    match = re.search(rf"^export interface {re.escape(name)} \{{\n(.*?)\n\}}", text, re.M | re.S)
    if not match:
        raise ValueError(f"the README has no 'export interface {name}'")
    return set(re.findall(r"^\s+(\w+)\??:", match.group(1), re.M))


def ts_put_answer_keys(text: str) -> set[str]:
    """The property names of the answer type of `updateAlarms` in the README's TypeScript."""
    match = re.search(r"export const updateAlarms = .*?call<\{ (.*?) \}>", text, re.S)
    if not match:
        raise ValueError("the README has no updateAlarms with an inline answer type")
    return set(re.findall(r"(\w+):", match.group(1)))


def webapp_loaders(histogram: str) -> int:
    """How many web application class loaders a `jcmd <pid> GC.class_histogram` counted."""
    match = re.search(rf"^\s*\d+:\s+(\d+)\s+\d+\s+{re.escape(WEBAPP_LOADER)}\b", histogram, re.M)
    return int(match.group(1)) if match else 0


def json_error(body: bytes) -> str | None:
    """The `error` code of the example's error body, or None when the body is not one."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("error"), str) and parsed.get("message"):
        return str(parsed["error"])
    return None


def header(headers: dict[str, str], name: str) -> str | None:
    """A response header by name, whatever its case: HTTP header names are case-insensitive."""
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


# What an error body must not give away to whoever reads it: the container's name (its version comes right after it),
# a stack frame, or the name of a class of the application or of the JDK.
INTERNALS_PATTERN = re.compile(r"(?i:tomcat)|Exception|\bat [\w.$]+\([\w.]*(?::\d+)?\)|\.java:\d+|\borg\.apache\.|\bjakarta\.|\bcom\.example\.|\bjava\.[a-z]+\.")


def leaks_internals(body: bytes) -> list[str]:
    """The pieces of `body` that name the server or show where the code failed; empty for a clean error body."""
    return sorted({match.group(0) for match in INTERNALS_PATTERN.finditer(body.decode("utf-8", "replace"))})


@dataclass(frozen=True)
class Audit:
    """One INFO line of the application about a PUT that reached a device."""

    origin: str
    uid: str
    slot: int
    limits: str
    outcome: str


# `10-Dec-2026 12:00:00.000 INFO [http-nio-127.0.0.1-8080-exec-1] <class and method> <message>`: what stands before the
# message depends on Tomcat's formatter, so only the level and the thread are anchored.
AUDIT_PATTERN = re.compile(r" INFO \[[^\]]*\] .*?PUT de limites de alarme: origem=(\S+) uid=(\S+) slot=(\d+) limites=(\S+) resultado=(.+?)\s*$")
TOKEN_WARNING_PATTERN = re.compile(r" WARNING \[[^\]]*\] .*SIMUT_API_TOKEN")
SIM_REQUEST_PATTERN = re.compile(r'"[A-Z]+ \S+ HTTP/\d\.\d" (\d{3}) ')  # the simulator's request log, one line per answer


def audit_lines(lines: list[str]) -> list[Audit]:
    """The audit lines among `lines`, in order."""
    found: list[Audit] = []
    for line in lines:
        match = AUDIT_PATTERN.search(line)
        if match:
            found.append(Audit(match[1], match[2], int(match[3]), match[4], match[5]))
    return found


def token_warnings(lines: list[str]) -> list[str]:
    """The WARNING lines that name SIMUT_API_TOKEN."""
    return [line for line in lines if TOKEN_WARNING_PATTERN.search(line)]


def simulator_refusals(log: str) -> int:
    """How many requests the simulator's request log shows answered 503 (display in use)."""
    return sum(1 for match in SIM_REQUEST_PATTERN.finditer(log) if match[1] == "503")


# ---- plumbing ------------------------------------------------------------------------------------------------


def wait_for(what: str, probe: Callable[[], Any], timeout: float, interval: float = 0.25) -> Any:
    """Polls `probe` until it returns something truthy and returns it; raises TimeoutError naming what never happened."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            value = probe()
        except (OSError, ValueError, subprocess.CalledProcessError):
            value = None
        if value:
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError(f"{what}: not within {timeout:.0f} s")
        time.sleep(interval)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def write_private(path: Path, text: str) -> None:
    """Writes a file only its owner can read, created that way, never chmod-ed after the fact."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def http(
    method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None, timeout: float = 60.0
) -> Answer:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})  # noqa: S310 - http://127.0.0.1 only
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - http://127.0.0.1 only
            return int(resp.status), dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        with err:  # an HTTPError holds the connection open until it is closed
            return int(err.code), dict(err.headers), err.read()


def docker(*args: str, stdin: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    # `sg docker` gives this one command the docker group; the command line carries no secret.
    return subprocess.run(
        ["sg", "docker", "-c", shlex.join(["docker", *args])], input=stdin, text=True, capture_output=True, check=check
    )


class Postgres:
    def __init__(self, major: int, workdir: Path) -> None:
        self.major = major
        self.name = f"simut-e2e-pg{major}-{secrets.token_hex(3)}"
        self.app_password = secrets.token_urlsafe(18)
        self.env_file = workdir / f"pg{major}.env"
        self.port = 0
        self.started = False

    def start(self) -> None:
        write_private(self.env_file, f"POSTGRES_PASSWORD={secrets.token_urlsafe(18)}\n")
        # Marked before the run: a container that docker creates and then fails to start must still be removed.
        self.started = True
        docker("run", "-d", "--name", self.name, "--env-file", str(self.env_file), "-p", "127.0.0.1::5432", f"postgres:{self.major}")
        self.port = int(docker("port", self.name, "5432/tcp").stdout.strip().rsplit(":", 1)[1])
        # During initdb the image runs a server with TCP off: a TCP query only answers once the real server is up.
        wait_for(
            f"PostgreSQL {self.major} accepting TCP",
            lambda: docker("exec", self.name, "psql", "-w", "-h", "127.0.0.1", "-U", "postgres", "-Atc", "select 1", check=False).stdout.strip() == "1",
            120,
            0.5,
        )
        # The password goes in on stdin, never in an argument a `ps` would show.
        self.psql("postgres", "postgres", f"CREATE ROLE {DB_ROLE} LOGIN PASSWORD '{self.app_password}';\nCREATE DATABASE simut OWNER {DB_ROLE};\n")

    def psql(self, user: str, db: str, sql: str, **params: object) -> str:
        """Runs `sql` from stdin; each param is a psql variable, so values reach SQL as :'name' literals, never spliced."""
        args = ["exec", "-i", self.name, "psql", "-w", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-At", "-U", user, "-d", db]
        for key, value in params.items():
            args += ["-v", f"{key}={value}"]
        return docker(*args, stdin=sql).stdout

    def query(self, sql: str, **params: object) -> str:
        return self.psql(DB_ROLE, "simut", sql, **{"uid": DEVICE_UID, **params}).strip()

    def server_version(self) -> str:
        return self.psql("postgres", "postgres", "SHOW server_version;").strip()

    def stop(self) -> None:
        if self.started:
            docker("rm", "-f", "-v", self.name, check=False)
            self.started = False


def clean_simut_env(base: Mapping[str, str]) -> dict[str, str]:
    """Strip caller SIMUT_* and CATALINA_PID vars so child Tomcat and Simulator processes never inherit them."""
    return {k: v for k, v in base.items() if not k.startswith("SIMUT_") and k != "CATALINA_PID"}


class Simulator:
    def __init__(self, uid: str, port: int, webhook_url: str, log: Path, firmware: str | None = None) -> None:
        self.uid, self.port, self.webhook_url, self.log = uid, port, webhook_url, log
        self.firmware = firmware  # None: the simulator's own default, the newest version it reproduces
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        # Not --quiet: its request log is how a check sees that a request reached the device (see refusals()).
        with self.log.open("ab") as out:
            self.proc = subprocess.Popen(
                [sys.executable, str(REPO / "simulator" / "simut_sim.py"), "--host", "127.0.0.1",
                 "--port", str(self.port), "--uid", self.uid, "--service-pass", SERVICE_PASSWORD,
                 "--webhook-url", self.webhook_url, *(["--firmware", self.firmware] if self.firmware else [])],
                env=clean_simut_env(os.environ), stdout=out, stderr=subprocess.STDOUT,
            )
        wait_for("simulator answering", lambda: self.state().get("uid") == self.uid, 20)

    def state(self) -> dict[str, Any]:
        status, _, body = http("GET", f"http://127.0.0.1:{self.port}/_sim/state", timeout=5)
        return json.loads(body) if status == 200 else {}

    def sim(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        status, _, body = http("POST", f"http://127.0.0.1:{self.port}/_sim/{path}", json.dumps(payload).encode(),
                               {"Content-Type": "application/json"})
        if status != 200:
            raise RuntimeError(f"/_sim/{path} answered {status}: {body[:200]!r}")
        return dict(json.loads(body))

    def refusals(self) -> int:
        """The 503s ("display in use") the simulator has answered so far, from its request log."""
        return simulator_refusals(self.log.read_text(encoding="utf-8", errors="replace"))

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)


class SlowDevice:
    """A device that takes SLOW_DEVICE_S to answer anything, then refuses with a 503: reading it back is slow."""

    def __init__(self) -> None:
        self.asked = threading.Event()
        device = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                device.asked.set()
                time.sleep(SLOW_DEVICE_S)
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self) -> None:
                self.do_GET()

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        if self.thread.is_alive():
            self.server.shutdown()
        self.server.server_close()


class Tomcat:
    def __init__(self, home: Path, base: Path, jdk: Path, port: int, api_token: str | None = None) -> None:
        self.home, self.base, self.jdk, self.port = home, base, jdk, port
        self.api_token = api_token  # what the front sends; the same value reaches the JVM as SIMUT_API_TOKEN
        self.proc: subprocess.Popen[bytes] | None = None
        self.console = base / "logs" / "console.log"

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/{CONTEXT}"

    @property
    def log_dir(self) -> Path:
        return self.base / "logs"

    def api_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_token}"} if self.api_token else {}

    def console_size(self) -> int:
        return self.console.stat().st_size

    def console_lines_since(self, offset: int) -> list[str]:
        """What the JVM wrote to its console after `offset` bytes. The console handler writes at once, while the file
        handlers of catalina.*.log are asynchronous and repeat the same lines: counting is done on this one."""
        with self.console.open("rb") as f:
            f.seek(offset)
            return f.read().decode("utf-8", "replace").splitlines()

    def prepare(self, driver_jar: Path) -> None:
        for sub in ("logs", "temp", "webapps", "work", "lib"):
            (self.base / sub).mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.home / "conf", self.base / "conf")
        server = (self.base / "conf" / "server.xml").read_text(encoding="utf-8")
        # No shutdown port (the instance stops on SIGTERM), the HTTP connector on our port and on loopback only, and
        # a 1 s background processor so that removing the WAR undeploys it within a second or two.
        server = server.replace('<Server port="8005"', '<Server port="-1"', 1)
        server = server.replace('<Connector port="8080" protocol="HTTP/1.1"', f'<Connector port="{self.port}" address="127.0.0.1" protocol="HTTP/1.1"', 1)
        server = server.replace('<Engine name="Catalina" defaultHost="localhost">', '<Engine name="Catalina" defaultHost="localhost" backgroundProcessorDelay="1">', 1)
        server = server.replace('connectionTimeout="20000"', f'connectionTimeout="{CONNECTION_TIMEOUT_MS}"', 1)
        # As the README tells the adopter: a request that fails before the application can answer (a body that stalls
        # until the connector gives up) gets Tomcat's page, and this valve keeps the stack trace and the version off it.
        server = re.sub(r'(<Host name="localhost"[^>]*>)', r'\1\n        <Valve className="org.apache.catalina.valves.ErrorReportValve" showReport="false" showServerInfo="false" />', server, count=1)
        for needle in (f'port="{self.port}" address="127.0.0.1"', 'port="-1"', 'backgroundProcessorDelay="1"', f'connectionTimeout="{CONNECTION_TIMEOUT_MS}"', 'showServerInfo="false"'):
            if needle not in server:
                raise RuntimeError(f"server.xml of {self.home} has an unexpected shape: could not set {needle}")
        (self.base / "conf" / "server.xml").write_text(server, encoding="utf-8")
        shutil.copy2(driver_jar, self.base / "lib" / driver_jar.name)

    def start(self, extra_env: dict[str, str]) -> None:
        env = {**clean_simut_env(os.environ), "JAVA_HOME": str(self.jdk), "CATALINA_HOME": str(self.home), "CATALINA_BASE": str(self.base), **extra_env}
        # Tomcat ships translations (pt-BR among them) and JUL localizes level names: in English the log text the
        # checks look for ("SEVERE", "failed to stop it") is the same on every machine.
        env["CATALINA_OPTS"] = f"{env.get('CATALINA_OPTS', '')} -Duser.language=en -Duser.country=US".strip()
        with self.console.open("ab") as out:
            # `catalina.sh run` execs the JVM in the foreground: the PID we hold is the JVM's.
            self.proc = subprocess.Popen([str(self.home / "bin" / "catalina.sh"), "run"], env=env, stdout=out, stderr=subprocess.STDOUT)
        cmdline = Path(f"/proc/{self.proc.pid}/cmdline")
        wait_for("Tomcat JVM running", lambda: self.alive() and b"org.apache.catalina.startup.Bootstrap" in cmdline.read_bytes(), 30)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def deploy(self, war: Path) -> None:
        staged = self.base / f"{CONTEXT}.war.part"
        shutil.copy2(war, staged)
        os.replace(staged, self.base / "webapps" / f"{CONTEXT}.war")  # never a half-copied WAR in webapps

    def undeploy(self) -> None:
        (self.base / "webapps" / f"{CONTEXT}.war").unlink()

    def logs(self) -> str:
        return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(self.log_dir.glob("*")) if p.is_file())

    def jcmd(self, command: str) -> str:
        assert self.proc is not None
        return subprocess.run([str(self.jdk / "bin" / "jcmd"), str(self.proc.pid), command], capture_output=True, text=True, check=True).stdout

    def thread_names(self) -> list[str]:
        return re.findall(r'^"([^"]+)"', self.jcmd("Thread.print"), re.M)

    def webapp_loaders(self) -> int:
        # GC.class_histogram runs a full collection first: what it still counts is reachable.
        return webapp_loaders(self.jcmd("GC.class_histogram"))

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)


def new_api_token() -> str:
    """A random SIMUT_API_TOKEN of exactly the shortest length the example accepts (24 bytes are 32 base64 characters)."""
    token = secrets.token_urlsafe(24)
    assert len(token) == API_TOKEN_MIN_LENGTH
    return token


def tomcat_app_env(pg: Postgres, api_token: str | None, webhook_key: str | None = "simut-secret") -> dict[str, str]:
    """The variables of simut.env.example, as the EnvironmentFile= of a systemd unit would give them to Tomcat.

    They reach the JVM through its environment, never its command line: the check after start looks for the
    password and the API token in /proc/<pid>/cmdline. With `api_token` None, SIMUT_API_TOKEN is not set at all."""
    extra = {"SIMUT_API_TOKEN": api_token} if api_token is not None else {}
    if webhook_key is not None:
        extra["SIMUT_WEBHOOK_KEY"] = webhook_key
    return {
        **extra,
        "CATALINA_OPTS": "-Dorg.apache.tomcat.util.digester.PROPERTY_SOURCE=org.apache.tomcat.util.digester.EnvironmentPropertySource",
        "SIMUT_DB_URL": f"jdbc:postgresql://127.0.0.1:{pg.port}/simut",
        "SIMUT_DB_USER": DB_ROLE,
        "SIMUT_DB_PASSWORD": pg.app_password,
        "SIMUT_SERVICE_USER": SERVICE_USER,
        "SIMUT_SERVICE_PASSWORD": SERVICE_PASSWORD,
    }


def maven(jdk: Path, mvn: Path, *args: str) -> None:
    env = {**os.environ, "JAVA_HOME": str(jdk)}
    subprocess.run([str(mvn), "-q", "-B", *args], env=env, check=True)


def find_jdk21(explicit: str | None) -> Path:
    home = Path.home()
    candidates = [explicit, os.environ.get("SIMUT_JDK21_HOME"), os.environ.get("JAVA_HOME"),
                  str(home / ".local" / "opt" / "jdk-21"), "/usr/lib/jvm/java-21-openjdk-amd64"]
    for candidate in candidates:
        if not candidate:
            continue
        javac = Path(candidate) / "bin" / "javac"
        try:
            out = subprocess.run([str(javac), "-version"], capture_output=True, text=True, check=False)
        except OSError:
            continue
        if re.search(r"\bjavac 21\b", out.stdout + out.stderr):
            return Path(candidate)
    raise SystemExit("No JDK 21 found: install openjdk-21-jdk or pass --jdk (or set SIMUT_JDK21_HOME).")


def find_maven(explicit: str | None) -> Path:
    found = explicit or shutil.which("mvn") or next((str(p) for p in sorted((Path.home() / ".local" / "opt").glob("apache-maven-*/bin/mvn"))), None)
    if not found:
        raise SystemExit("No Maven found: install maven or pass --maven.")
    return Path(found)


def postgres_driver(example_pom: Path) -> Path:
    """The PostgreSQL JDBC jar the example's pom names, from the local Maven repository (`mvn package` fetched it)."""
    pom = example_pom.read_text(encoding="utf-8")
    dep = re.search(r"<groupId>org\.postgresql</groupId>\s*<artifactId>postgresql</artifactId>\s*<version>([^<]+)</version>", pom)
    if not dep:
        raise RuntimeError("the example's pom.xml has no org.postgresql:postgresql dependency with a version")
    version = dep.group(1).strip()
    jar = Path.home() / ".m2" / "repository" / "org" / "postgresql" / "postgresql" / version / f"postgresql-{version}.jar"
    if not jar.is_file():
        raise RuntimeError(f"{jar} is missing: build the example with Maven first")
    return jar


def api(tomcat: Tomcat, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None,
        authorized: bool = True, timeout: float = 60.0) -> Answer:
    """A call to /api<path>: with the instance's token when `authorized`, otherwise with exactly the headers given."""
    merged = {**(tomcat.api_headers() if authorized else {}), **(headers or {})}
    return http(method, f"{tomcat.url}/api{path}", body, merged, timeout)


def put_alarms(tomcat: Tomcat, uid: str, slot: int, limits: dict[str, float] | bytes,
               headers: dict[str, str] | None = None, authorized: bool = True) -> Answer:
    body = limits if isinstance(limits, bytes) else json.dumps(limits).encode()
    return api(tomcat, "PUT", f"/devices/{uid}/sensors/{slot}/alarms", body, {**JSON, **(headers or {})}, authorized)


def attempt(call: Callable[[], Answer]) -> Answer:
    """The answer of `call`, or status 0 with the reason when there was none: a burst reports a refused or a lost
    connection as a result, it does not die of it."""
    try:
        return call()
    except (OSError, HTTPException) as exc:
        return 0, {}, f"{type(exc).__name__}: {exc}".encode()


def stalled_put(tomcat: Tomcat, uid: str, announced: int, sent: bytes, timeout: float) -> tuple[Answer, float]:
    """A PUT whose body stops short: it announces `announced` bytes, sends `sent` and then goes quiet, as a client on a
    dead link does. Returns the answer (status 0 if there was none within `timeout`) and the seconds it took."""
    conn = HTTPConnection("127.0.0.1", tomcat.port, timeout=timeout)
    t0 = time.monotonic()
    try:
        conn.putrequest("PUT", f"/{CONTEXT}/api/devices/{uid}/sensors/0/alarms")
        for key, value in {**tomcat.api_headers(), **JSON, "Content-Length": str(announced)}.items():
            conn.putheader(key, value)
        conn.endheaders()
        conn.send(sent)
        resp = conn.getresponse()
        return (resp.status, dict(resp.getheaders()), resp.read()), time.monotonic() - t0
    except (OSError, HTTPException) as exc:
        return (0, {}, f"{type(exc).__name__}: {exc}".encode()), time.monotonic() - t0
    finally:
        conn.close()


def burst(tomcat: Tomcat, uid: str, limits: dict[str, float], count: int, meanwhile: Callable[[], Any]) -> tuple[list[tuple[Answer, float]], Any]:
    """Sends `count` PUTs at the same instant, from as many threads, and runs `meanwhile` here while they are in flight.
    Returns each answer with the seconds it took, and what `meanwhile` returned."""
    results: list[tuple[Answer, float] | None] = [None] * count
    gate = threading.Barrier(count + 1)

    def one(index: int) -> None:
        gate.wait(30)
        t0 = time.monotonic()
        answer = attempt(lambda: put_alarms(tomcat, uid, 0, limits))
        results[index] = (answer, time.monotonic() - t0)

    threads = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(count)]
    for thread in threads:
        thread.start()
    gate.wait(30)
    extra = meanwhile()
    for thread in threads:
        thread.join(70)
    return [r for r in results if r is not None], extra


def webhook(
    tomcat: Tomcat, path: str, uid: str | None, cfg: str, body: bytes,
    content_type: str = "application/json", extra: dict[str, str] | None = None,
    webhook_key: str | None = "simut-secret",
) -> tuple[int, float, bytes]:
    """POSTs as the board does: the identity in four headers, nothing of it in the body."""
    headers = {"Content-Type": content_type, "X-SIMUT-Ver": "3.0.4-pro", "X-SIMUT-Env": "releasetwo", "X-SIMUT-Cfg": cfg}
    if webhook_key is not None:
        headers["Authorization"] = f"Bearer {webhook_key}"
    if extra:
        headers.update(extra)
    if uid is not None:
        headers["X-SIMUT-Uid"] = uid
    t0 = time.monotonic()
    status, _, data = http("POST", tomcat.url + path, body, headers)
    return status, time.monotonic() - t0, data


def readings_body(ts: int) -> bytes:
    return json.dumps([{"ts": ts, "tSTM0001": 21.53, "tSTH0001": 22.10, "uSTH0001": 48.2}]).encode()


class Scenario:
    """The checks a developer relies on, against the deployed application."""

    def __init__(self, report: Report, label: str, tomcat: Tomcat, sim: Simulator, pg: Postgres, slow: SlowDevice | None = None) -> None:
        self.report, self.label, self.tomcat, self.sim, self.pg, self.slow = report, label, tomcat, sim, pg, slow
        self.slowest_webhook = 0.0
        self.ts = 1765300000
        self.readme = README.read_text(encoding="utf-8")
        self.responses: list[tuple[str, dict[str, str]]] = []  # one sample of each kind of answer, for the nosniff check

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        return self.report.check(f"{self.label} {name}", ok, detail)

    def seen(self, kind: str, headers: dict[str, str]) -> None:
        self.responses.append((kind, headers))

    def next_ts(self) -> int:
        """A record instant no other POST of this scenario used, so that a row with it shows who stored it."""
        self.ts += 60
        return self.ts

    def post(self, path: str, uid: str | None, cfg: str, body: bytes, **kwargs: Any) -> tuple[int, float, bytes]:
        status, elapsed, data = webhook(self.tomcat, path, uid, cfg, body, **kwargs)
        self.slowest_webhook = max(self.slowest_webhook, elapsed)
        return status, elapsed, data

    def audits_since(self, mark: int) -> list[Audit]:
        """The audit lines the application wrote after `mark` (a console size taken before the request). The line is
        written before the answer leaves, and the console handler writes at once, so there is nothing to wait for."""
        return audit_lines(self.tomcat.console_lines_since(mark))

    def limits_are(self, slot: int, low: float, high: float) -> bool:
        return limits_equal(self.pg.query(LIMITS, slot=slot), "temp", low, high)

    def equalize_until(self, what: str, done: Callable[[], bool], timeout: float = 30) -> bool:
        """Posts telemetry with the device's current CRC, as the board does on its schedule, until `done` holds.

        The registry holds back a reading that comes within 5 s of the previous one; the board's next POST after the
        window brings the change, which is why its periodic posts are what this loop imitates."""
        ts = self.next_ts()

        def attempt_once() -> bool:
            self.post("/webhook/simut", DEVICE_UID, self.sim.state()["cfg"], readings_body(ts))
            return done()
        try:
            wait_for(what, attempt_once, timeout, 1.0)
            return True
        except TimeoutError:
            return False

    def run(self) -> None:
        tomcat, sim, pg = self.tomcat, self.sim, self.pg
        status, headers, body = api(tomcat, "GET", "/devices")
        self.seen("200 of the API", headers)
        devices: list[dict[str, Any]] = json.loads(body) if status == 200 else []
        self.check("GET /api/devices lists the devices", {d.get("uid") for d in devices} == {DEVICE_UID, DECOY_UID, SLOW_UID}, f"HTTP {status}")
        self.check("an API response carries X-Content-Type-Options: nosniff", header(headers, "X-Content-Type-Options") == "nosniff",
                   f"HTTP {status}, header {header(headers, 'X-Content-Type-Options')}")
        declared = ts_interface_keys(self.readme, "DeviceSummary")
        self.check("devices have the keys of the README's DeviceSummary", bool(devices) and all(set(d) == declared for d in devices),
                   f"declared {sorted(declared)}")

        first = self.next_ts()
        status, _, _ = self.post("/webhook/simut", DEVICE_UID, "00000000", readings_body(first))
        rows = pg.query(READINGS)
        self.check("telemetry POST is stored", 200 <= status < 300 and rows == "3", f"HTTP {status}, {rows} readings")

        device_cfg = sim.state()["cfg"]
        try:
            wait_for("cfg_crc equalized", lambda: pg.query("SELECT upper(cfg_crc) FROM simut_devices WHERE uid = :'uid';") == device_cfg, 20)
            synced = True
        except TimeoutError:
            synced = False
        users = pg.query("SELECT count(*) FROM simut_users WHERE device_uid = :'uid';")
        sensors = pg.query("SELECT count(*) FROM simut_sensors WHERE device_uid = :'uid' AND active;")
        # admin and servidor, and from firmware v3.1.0-pro on the server account every device carries
        firmware = sim.state().get("firmware", "3.0.4-pro")
        expected_users = "2" if firmware == "3.0.4-pro" else "3"
        self.check("a new X-SIMUT-Cfg equalizes the database", synced and users == expected_users and sensors == "3",
                   f"cfg_crc={'device CRC' if synced else 'not equalized'}, {users} users ({expected_users} on {firmware}), "
                   f"{sensors} active sensors")

        status, _, _ = self.post("/webhook/simut", DEVICE_UID, device_cfg, readings_body(first))
        rows = pg.query(READINGS)
        self.check("a resent batch is not stored twice", 200 <= status < 300 and rows == "3", f"HTTP {status}, {rows} readings")

        bad = json.dumps([{"ts": "yesterday", "tSTM0001": 1.0}, {"ts": self.next_ts(), "tSTM0001": 19.5}]).encode()
        status, _, body = self.post("/webhook/simut", DEVICE_UID, device_cfg, bad)
        answer = json.loads(body) if status == 200 else {}
        self.check("a bad record is skipped, not the whole batch",
                   answer.get("stored") == 1 and answer.get("skipped") == 1 and pg.query(READINGS) == "4", f"HTTP {status}, {answer}")

        nul_readings = json.dumps([
            {"ts": self.next_ts(), "tSTM0001": 21.5},
            {"ts": self.next_ts(), "tA\u0000B": 1.0},
        ]).encode()
        status, _, body = self.post("/webhook/simut", DEVICE_UID, device_cfg, nul_readings)
        answer = json.loads(body) if status == 200 else {}
        self.check("a telemetry record with U+0000 in a channel key is skipped, not the whole batch",
                   status == 200 and answer.get("stored") == 1 and answer.get("skipped") == 1 and pg.query(READINGS) == "5",
                   f"HTTP {status}, {answer}")

        nul_events = json.dumps([
            {"ts": self.next_ts(), "id": "tSTM0001", "alarm": "alarm", "seq": 9001},
            {"ts": self.next_ts(), "id": "tA\u0000B", "alarm": "alarm", "seq": 9002},
            {"ts": self.next_ts(), "id": "tSTM0001", "alarm": "alarm", "user": "jo\u0000ao", "seq": 9003},
            {"ts": self.next_ts(), "id": "tSTM0001", "alarm": "alarm", "extra": "x\u0000y", "seq": 9004},
        ]).encode()
        status, _, body = self.post("/webhook/simut/alarm", DEVICE_UID, device_cfg, nul_events)
        answer = json.loads(body) if status == 200 else {}
        self.check("an alarm event with U+0000 in id, user or extra JSON is skipped, not the whole batch",
                   status == 200 and answer.get("stored") == 1 and answer.get("skipped") == 3
                   and pg.query(EVENTS, code="alarm") == "1",
                   f"HTTP {status}, {answer}")

        posted = sim.sim("panel_edit", {"slot": 0, "temp": [3.0, 7.0], "user": "operador"}).get("events", [])
        ok = self.equalize_until("display edit reaches the database", lambda: self.limits_are(0, 3.0, 7.0))
        self.check("an edit on the display reaches the database", ok, pg.query(LIMITS, slot=0)[:160])
        event = pg.query("SELECT code || ' ' || lo || ' ' || hi || ' ' || username FROM simut_alarm_events WHERE device_uid = :'uid' AND code = 'alarm_lim';")
        self.check("the display's alarm_lim event is stored as posted", bool(posted) and event == "alarm_lim 3 7 operador", event or "no row")

        status, _, body = api(tomcat, "GET", f"/devices/{DEVICE_UID}/sensors")
        listed: list[dict[str, Any]] = json.loads(body) if status == 200 else []
        slot0: dict[str, Any] = next((s for s in listed if s.get("slot") == 0), {})
        temp = slot0.get("limits", {}).get("temp")
        self.check("GET /api/devices/{uid}/sensors shows the edit", status == 200 and temp == {"min": 3.0, "max": 7.0}, f"HTTP {status}, temp {temp}")
        declared = ts_interface_keys(self.readme, "Sensor")
        limit_keys = ts_interface_keys(self.readme, "ChannelLimit")
        shapes_ok = bool(listed) and all(
            set(s) == declared and set(s["limits"]) <= {"temp", "hum", "press", "lux"}
            and all(set(limit) == limit_keys for limit in s["limits"].values()) for s in listed)
        self.check("sensors have the keys of the README's Sensor and ChannelLimit", shapes_ok, f"{len(listed)} sensors")

        before = sim.state()["cfg"]
        mark = tomcat.console_size()
        status, _, body = put_alarms(tomcat, DEVICE_UID, 0, {"tempMin": 2.5, "tempMax": 8.0})
        after = sim.state()["cfg"]
        self.check("PUT alarms changes the device", status == 200 and after != before, f"HTTP {status}, device CRC {'changed' if after != before else 'unchanged'}")
        audits = self.audits_since(mark)
        self.check("that PUT left one audit line: who, which device and slot, the new limits, the outcome",
                   len(audits) == 1 and audits[0] == Audit("127.0.0.1", DEVICE_UID, 0, "tempMin=2.5,tempMax=8.0", "aplicado"), str(audits))
        answer = json.loads(body) if status == 200 else {}
        self.check("the PUT answer has the keys the README declares", set(answer) == ts_put_answer_keys(self.readme), str(sorted(answer)))
        ok = self.equalize_until("new limits reach the database", lambda: self.limits_are(0, 2.5, 8.0))
        self.check("the new limits come back through the webhook", ok, pg.query(LIMITS, slot=0)[:160])

        # Single-sided PUTs must be checked against the stored opposite bound, never letting the device rewrite it.
        mark = tomcat.console_size()
        cfg_before = sim.state()["cfg"]
        status, _, body = put_alarms(tomcat, DEVICE_UID, 0, {"tempMin": 20.0})
        self.check("single-sided PUT with min >= stored max gives 400 invalid_body and leaves device untouched",
                   status == 400 and json_error(body) == "invalid_body"
                   and sim.state()["cfg"] == cfg_before and not self.audits_since(mark),
                   f"HTTP {status} {json_error(body)}")
        status, _, body = put_alarms(tomcat, DEVICE_UID, 0, {"tempMax": 2.5})
        self.check("single-sided PUT with max <= stored min gives 400 invalid_body and leaves device untouched",
                   status == 400 and json_error(body) == "invalid_body"
                   and sim.state()["cfg"] == cfg_before and not self.audits_since(mark),
                   f"HTTP {status} {json_error(body)}")
        status, _, _ = put_alarms(tomcat, DEVICE_UID, 0, {"tempMin": 3.5})
        audits = self.audits_since(mark)
        ok = self.equalize_until("single-sided valid min reaches the database", lambda: self.limits_are(0, 3.5, 8.0))
        self.check("valid single-sided PUT updates only that bound and keeps the stored opposite bound",
                   status == 200 and ok and len(audits) == 1
                   and audits[0] == Audit("127.0.0.1", DEVICE_UID, 0, "tempMin=3.5", "aplicado"),
                   f"HTTP {status}, {audits}, {pg.query(LIMITS, slot=0)[:160]}")

        events = sim.sim("panel_edit", {"slot": 1, "maint": 600}).get("events", [])
        count = pg.query(EVENTS, code="maint_on")
        self.check("the device's alarm line is stored", bool(events) and count == "1", f"{len(events)} event(s) posted, {count} stored")
        status, _, _ = self.post("/webhook/simut/alarm", DEVICE_UID, sim.state()["cfg"], json.dumps(events).encode())
        count = pg.query(EVENTS, code="maint_on")
        self.check("a resent alarm line is not stored twice", 200 <= status < 300 and count == "1", f"HTTP {status}, {count} stored")

        self.refusals()
        self.access()
        self.error_pages()
        self.slow_device()
        self.busy()
        self.check(f"every webhook answered within {WEBHOOK_DEADLINE_S:.0f} s", self.slowest_webhook < WEBHOOK_DEADLINE_S,
                   f"slowest {self.slowest_webhook * 1000:.0f} ms")
        missing = sorted({kind for kind, headers in self.responses if header(headers, "X-Content-Type-Options") != "nosniff"})
        self.check(f"nosniff is on every kind of answer the run saw ({len(self.responses)} samples)", bool(self.responses) and not missing,
                   ", ".join(missing) or "all")

    def refusals(self) -> None:
        """Each refusal: the status, the error code, and no row stored with the instant it carried."""
        tomcat, pg, cfg = self.tomcat, self.pg, self.sim.state()["cfg"]
        hook = "/webhook/simut"
        cases: list[tuple[str, int, str, Callable[[int], tuple[int, float, bytes]]]] = [
            ("webhook with an unknown uid", 404, "device_not_found", lambda ts: self.post(hook, "SIMU-NOT-REGISTERED", cfg, readings_body(ts))),
            ("webhook without X-SIMUT-Uid", 400, "missing_uid", lambda ts: self.post(hook, None, cfg, readings_body(ts))),
            ("webhook from a browser (Origin)", 403, "forbidden_origin",
             lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts), extra={"Origin": "http://evil.example"})),
            ("webhook from another address than the device's", 403, "forbidden_source", lambda ts: self.post(hook, DECOY_UID, cfg, readings_body(ts))),
            ("webhook without telemetry key", 401, "unauthorized", lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts), webhook_key=None)),
            ("webhook with wrong telemetry key", 401, "unauthorized", lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts), webhook_key="wrong-key")),
            ("webhook over 256 KiB", 413, "payload_too_large",
             lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts)[:-1] + b" " * (300 * 1024) + b"]")),
            ("webhook in CSV mode", 415, "unsupported_media_type",
             lambda ts: self.post(hook, DEVICE_UID, cfg, f"ts,tSTM0001\n{ts},2\n".encode(), content_type="text/csv")),
            ("webhook with malformed JSON", 400, "invalid_json", lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts)[:-1])),
        ]
        for name, expected_status, expected_error, send in cases:
            ts = self.next_ts()
            mark = tomcat.console_size() if name == "webhook with an unknown uid" else None
            status, _, body = send(ts)
            stored = pg.query(ROWS_AT, ts=ts)
            self.check(f"{name} is refused and stores nothing",
                       status == expected_status and json_error(body) == expected_error and stored == "0",
                       f"HTTP {status} {json_error(body)}, {stored} rows; expected {expected_status} {expected_error}, 0 rows")
            if mark is not None:
                unknown_lines = [line for line in tomcat.console_lines_since(mark)
                                 if "uid desconhecido" in line and "SIMU-NOT-REGISTERED" in line]
                self.check("first unknown-uid webhook logs exactly one WARNING with its uid",
                           len(unknown_lines) == 1, f"{len(unknown_lines)} line(s): {unknown_lines}")
        decoy = pg.query("SELECT (SELECT count(*) FROM simut_readings WHERE device_uid = :'decoy') "
                         "+ (SELECT count(*) FROM simut_alarm_events WHERE device_uid = :'decoy');", decoy=DECOY_UID)
        self.check("nothing was ever stored for the decoy", decoy == "0", f"{decoy} rows")

        # The first copy of (device, ts, channel) wins: a record dated in the future would take the real reading's place.
        future = int(time.time()) + 3600
        batch = json.dumps([{"ts": future, "tSTM0001": 99.0}, {"ts": self.next_ts(), "tSTM0001": 21.5}]).encode()
        status, _, answer = self.post(hook, DEVICE_UID, cfg, batch)
        counted = json.loads(answer) if status == 200 else {}
        ahead = pg.query("SELECT count(*) FROM simut_readings WHERE device_uid = :'uid' AND ts > now() + interval '10 minutes';")
        self.check("a record dated over 5 minutes ahead is skipped and counted, and the rest of its batch is stored",
                   status == 200 and counted.get("stored") == 1 and counted.get("skipped") == 1 and ahead == "0",
                   f"HTTP {status} {counted}, {ahead} row(s) ahead of now")

        # Every refusal was a WARNING line: a flood of unknown uids filled the disk in the review.
        sizes = log_sizes(tomcat.log_dir)
        statuses = {self.post(hook, f"SIMU-FLOOD-{i:04d}", cfg, readings_body(self.next_ts()))[0] for i in range(100)}
        time.sleep(1.5)  # Tomcat's log handler writes asynchronously
        # Distinct messages, not lines: the tarball's logging writes each line to two files.
        messages = {line.split(" WARNING ", 1)[-1] for line in new_log_lines(tomcat.log_dir, sizes) if "uid desconhecido" in line}
        self.check("100 webhooks with unknown uids from one address leave at most one log message (one a minute per source)",
                   statuses == {404} and len(messages) <= 1, f"{len(messages)} message(s), statuses {sorted(statuses)}")
        status, _, body = api(tomcat, "GET", "/devices/SIMU-NOT-REGISTERED/sensors")
        self.check("API with an unknown uid gives 404 device_not_found", status == 404 and json_error(body) == "device_not_found", f"HTTP {status}")

        # A device inserted into simut_devices after startup is not in the registry yet: PUT must answer 503
        # device_not_registered (not 404 sensor_not_found), and repeated webhooks must rate-limit the warning.
        late_uid = "SIMU-LATE-0001"
        pg.psql(DB_ROLE, "simut",
                "INSERT INTO simut_devices (uid, host, port) VALUES (:'u', '127.0.0.1', 18080) ON CONFLICT DO NOTHING;",
                u=late_uid)
        status, _, body = put_alarms(tomcat, late_uid, 0, {"tempMin": 2.0, "tempMax": 8.0})
        self.check("PUT for a device added after startup gives 503 device_not_registered",
                   status == 503 and json_error(body) == "device_not_registered", f"HTTP {status} {json_error(body)}")
        late_sizes = log_sizes(tomcat.log_dir)
        late_statuses = [self.post(hook, late_uid, cfg, readings_body(self.next_ts()))[0] for _ in range(3)]
        time.sleep(1.5)
        late_msgs = {line.split(" WARNING ", 1)[-1] for line in new_log_lines(tomcat.log_dir, late_sizes)
                     if f"Equalização de {late_uid}" in line}
        self.check("3 webhooks for a device added after startup leave at most one WARNING asking to restart Tomcat",
                   late_statuses == [200, 200, 200] and len(late_msgs) <= 1
                   and (not late_msgs or all("reinicie o Tomcat" in m for m in late_msgs)),
                   f"statuses={late_statuses}, msgs={len(late_msgs)}: {sorted(late_msgs)}")
        mark = tomcat.console_size()
        status, _, body = put_alarms(tomcat, DEVICE_UID, 0, b'{"tempMin":"cold"}')
        self.check("API with an invalid body gives 400 invalid_body", status == 400 and json_error(body) == "invalid_body", f"HTTP {status}")
        audits = self.audits_since(mark)
        self.check("a PUT refused before it reaches the device leaves no audit line", not audits, f"{len(audits)} line(s)")

    def access(self) -> None:
        """The front API is closed to a caller without the token. For the PUT the proof is the effect (the device keeps
        its limits), not the status: the security review changed a device's limits with no credential at all."""
        tomcat, sim = self.tomcat, self.sim
        token = tomcat.api_token or ""
        status, headers, body = api(tomcat, "GET", "/devices", authorized=False)
        self.seen("401 without a token", headers)
        challenge = header(headers, "WWW-Authenticate")
        self.check("GET /api/devices without a token gives 401 unauthorized and WWW-Authenticate: Bearer",
                   status == 401 and json_error(body) == "unauthorized" and challenge == "Bearer" and DEVICE_UID.encode() not in body,
                   f"HTTP {status} {json_error(body)}, WWW-Authenticate {challenge}")
        status, _, body = api(tomcat, "GET", "/devicesX", authorized=False)
        self.check("an unknown /api route without a token gives 401 too, not a 404 that maps the routes",
                   status == 401 and json_error(body) == "unauthorized", f"HTTP {status} {json_error(body)}")
        flipped = f"{token[:-1]}{'B' if token.endswith('A') else 'A'}"
        variants = {
            "the right length, last character changed": f"Bearer {flipped}",
            "one character added": f"Bearer {token}x",
            "one character missing": f"Bearer {token[:-1]}",
            "an empty token": "Bearer ",
            "the right token under another scheme": f"Basic {token}",
            "the right token with no scheme": token,
        }
        wrong: list[str] = []
        for name, value in variants.items():
            status, _, body = api(tomcat, "GET", "/devices", headers={"Authorization": value}, authorized=False)
            if status != 401 or json_error(body) != "unauthorized":
                wrong.append(f"{name}: HTTP {status}")
        self.check("a wrong token gives 401, however close it is to the right one", not wrong, "; ".join(wrong) or f"{len(variants)} variants")

        mark = tomcat.console_size()
        cfg_before = sim.state()["cfg"]
        limits = {"tempMin": 1.5, "tempMax": 9.5}  # not what the device has now: if it got through, its CRC changes
        no_token = put_alarms(tomcat, DEVICE_UID, 0, limits, authorized=False)
        wrong_token = put_alarms(tomcat, DEVICE_UID, 0, limits, headers={"Authorization": f"Bearer {flipped}"}, authorized=False)
        cfg_after = sim.state()["cfg"]
        audits = self.audits_since(mark)
        self.check("a PUT without the token, or with a wrong one, gives 401 and the device keeps its limits",
                   no_token[0] == 401 and wrong_token[0] == 401 and cfg_after == cfg_before and not audits,
                   f"HTTP {no_token[0]} and {wrong_token[0]}, device CRC {'unchanged' if cfg_after == cfg_before else 'CHANGED'}, {len(audits)} audit line(s)")

    def error_pages(self) -> None:
        """What the container answers for itself is JSON too, and says nothing about the server."""
        tomcat = self.tomcat
        status, headers, body = api(tomcat, "GET", "/devicesX")
        self.seen("404 of the container", headers)
        leaks = leaks_internals(body)
        kind = header(headers, "Content-Type") or ""
        self.check("GET /api/devicesX gives a JSON 404 not_found, with no mention of the server",
                   status == 404 and json_error(body) == "not_found" and kind.startswith("application/json") and not leaks,
                   f"HTTP {status} {json_error(body)}, {kind or 'no content type'}, leaks {leaks[:6] or 'none'}, body {body[:80]!r}")
        status, headers, body = http("PUT", f"{tomcat.url}/nothing", b"x", {})
        self.seen("405 of the container", headers)
        leaks = leaks_internals(body)
        self.check("a method the container refuses (PUT where no servlet is mapped) gives a JSON 405 method_not_allowed, with no mention of the server",
                   status == 405 and json_error(body) == "method_not_allowed" and not leaks,
                   f"HTTP {status} {json_error(body)}, leaks {leaks[:6] or 'none'}, body {body[:80]!r}")

        patience = CONNECTION_TIMEOUT_MS / 1000
        (status, headers, body), took = stalled_put(tomcat, DEVICE_UID, 60, b'{"te', patience + 30)
        self.seen("400 of a stalled body", headers)
        leaks = leaks_internals(body)
        self.check(f"a PUT whose body stalls gets a 400 without stack trace or server version when the connector gives up ({patience:.0f} s)",
                   status == 400 and not leaks and took >= 0.8 * patience,
                   f"HTTP {status} {json_error(body)} after {took:.1f} s, leaks {leaks[:6] or 'none'}, body {body[:80]!r}")

    def slow_device(self) -> None:
        """The answer to the device does not wait for the reading of the device: against one that takes 6 s to
        answer, the POST that starts that reading is answered in under a second, with its readings stored."""
        ts = self.next_ts()
        status, elapsed, _ = self.post("/webhook/simut", SLOW_UID, "00000001", readings_body(ts))
        asked = self.slow is not None and self.slow.asked.wait(10)
        stored = self.pg.query(ROWS_AT, ts=ts)
        self.check(f"the webhook answers before the slow device is read (under {FAST_ANSWER_S:.0f} s)",
                   200 <= status < 300 and elapsed < FAST_ANSWER_S and asked and stored == "3",
                   f"HTTP {status} in {elapsed * 1000:.0f} ms, the device was asked: {asked}, {stored} readings stored")

    def busy(self) -> None:
        """A display in use outlasts the SDK's retries. The first PUT sleeps in the SDK, holding the device's one slot and
        a Tomcat thread, and answers 503 with Retry-After after 15 s. Every other PUT to that device is turned away at
        once with 429, so a burst of them cannot hold the threads the webhook also needs."""
        tomcat, sim, pg = self.tomcat, self.sim, self.pg
        limits = {"tempMin": 3.0, "tempMax": 9.0}
        mark = tomcat.console_size()
        refused = sim.refusals()
        # The duration goes in the query string; the simulator ignores a JSON body here.
        sim.sim("touch?sec=25", {})
        first: list[tuple[Answer, float]] = []

        def first_put() -> None:
            t0 = time.monotonic()
            first.append((attempt(lambda: put_alarms(tomcat, DEVICE_UID, 0, limits)), time.monotonic() - t0))

        holder = threading.Thread(target=first_put, daemon=True)
        holder.start()
        try:
            # The device's own answer is the evidence that the first PUT is inside the SDK, asleep between two tries.
            wait_for("the device refuses the first PUT", lambda: sim.refusals() > refused, 20, 0.1)
            retrying = True
        except TimeoutError:
            retrying = False

        t0 = time.monotonic()
        status, headers, body = put_alarms(tomcat, DEVICE_UID, 0, limits)
        took = time.monotonic() - t0
        retry = header(headers, "Retry-After")
        self.seen("429 of a second PUT", headers)
        self.check("a second PUT to a device whose first PUT is retrying gets 429 device_busy with Retry-After: 5 at once",
                   retrying and status == 429 and retry == "5" and json_error(body) == "device_busy" and took < FAST_ANSWER_S,
                   f"the device had refused the first PUT: {retrying}; HTTP {status} {json_error(body)}, Retry-After {retry or 'absent'}, answered in {took * 1000:.0f} ms")

        known_cfg = pg.query(KNOWN_CFG) or sim.state()["cfg"]  # the CRC the database has: this POST starts no reading of the device
        results, probe = burst(tomcat, DEVICE_UID, limits, BURST, lambda: self.post("/webhook/simut", DEVICE_UID, known_cfg, readings_body(self.next_ts())))
        statuses = Counter(answer[0] for answer, _ in results)
        slowest = max((secs for _, secs in results), default=0.0)
        self.check(f"{BURST} PUTs at the same instant to that device are all answered 429 within {BURST_DEADLINE_S:.0f} s",
                   statuses == Counter({429: BURST}) and slowest < BURST_DEADLINE_S, f"statuses {dict(statuses)}, slowest {slowest:.1f} s")
        if results:
            self.seen("429 of a burst", results[0][0][1])
        probe_status, probe_s, _ = probe
        self.check(f"a webhook sent during the burst is answered in under {FAST_ANSWER_S:.0f} s",
                   200 <= probe_status < 300 and probe_s < FAST_ANSWER_S, f"HTTP {probe_status} in {probe_s * 1000:.0f} ms")

        holder.join(60)
        (status, headers, body), held = first[0] if first else ((0, {}, b"no answer"), 0.0)
        retry = header(headers, "Retry-After") or ""
        self.check("a display in use gives 503 device_busy with Retry-After",
                   status == 503 and retry.isdigit() and json_error(body) == "device_busy",
                   f"HTTP {status}, Retry-After {retry or 'absent'}, the PUT held its thread {held:.1f} s")
        audits = self.audits_since(mark)
        self.check("of all those PUTs only the one that reached the device left an audit line, with the outcome",
                   len(audits) == 1 and audits[0].origin == "127.0.0.1" and audits[0].uid == DEVICE_UID and audits[0].slot == 0
                   and audits[0].limits == "tempMin=3.0,tempMax=9.0" and "SimutBusyException" in audits[0].outcome, f"{len(audits)} line(s): {audits}")
        wait_for("display released", lambda: not self.sim.state()["touch_active"], 40, 0.5)


def leftover_threads(tomcat: Tomcat) -> list[str]:
    return [n for n in tomcat.thread_names() if n.startswith(("HttpClient-", "simut-sdk-worker"))]


def lifecycle(report: Report, label: str, tomcat: Tomcat, sim: Simulator, pg: Postgres, war: Path, cycles: int) -> None:
    """Undeploy and redeploy: each undeploy logs out of the device and leaves no thread, class loader or warning."""
    for cycle in range(1, cycles + 1):
        tag = f"{label} undeploy {cycle}/{cycles}"
        # Positive controls first: with the application up, each instrument must see what it looks for.
        threads_up = leftover_threads(tomcat)
        loaders_up = tomcat.webapp_loaders()
        sessions_up = int(sim.state()["sessions"])
        report.check(f"{tag}: with the application up, the instruments see a session, SDK threads and one class loader",
                     sessions_up >= 1 and bool(threads_up) and loaders_up == 1,
                     f"{sessions_up} session(s), threads {', '.join(threads_up) or 'none'}, {loaders_up} loader(s)")
        sizes = log_sizes(tomcat.log_dir)
        tomcat.undeploy()
        wait_for("application undeployed", lambda: api(tomcat, "GET", "/devices")[0] == 404, 60)
        try:
            wait_for("sessions closed", lambda: int(sim.state()["sessions"]) == 0, 15)
            logged_out = True
        except TimeoutError:
            logged_out = False
        report.check(f"{tag}: logged out of the device", logged_out, f"{sim.state()['sessions']} session(s) left")
        try:
            wait_for("SDK threads gone", lambda: not leftover_threads(tomcat), 5)
            left: list[str] = []
        except TimeoutError:
            left = leftover_threads(tomcat)
        report.check(f"{tag}: no SDK thread left in the JVM", not left, ", ".join(left) or "none")
        try:
            wait_for("class loader collected", lambda: tomcat.webapp_loaders() == 0, 10, 1.0)
            loaders = 0
        except TimeoutError:
            loaders = tomcat.webapp_loaders()
        report.check(f"{tag}: the application's class loader was collected", loaders == 0, f"{loaders} web application class loader(s) still reachable")
        warnings = leak_lines(new_log_lines(tomcat.log_dir, sizes))
        report.check(f"{tag}: no leak warning from Tomcat", not warnings, (warnings[0][:220] if warnings else "none"))

        tomcat.deploy(war)
        wait_for("application redeployed", lambda: api(tomcat, "GET", "/devices")[0] == 200, 120)
        low, high = 10.0 + cycle, 20.0 + cycle
        sim.sim("panel_edit", {"slot": 2, "temp": [low, high], "user": "operador"})
        scenario = Scenario(report, label, tomcat, sim, pg)

        def equalized(s: Scenario = scenario, lo: float = low, hi: float = high) -> bool:
            return s.limits_are(2, lo, hi)

        ok = scenario.equalize_until("redeployed app equalizes", equalized)
        report.check(f"{label} redeploy {cycle}/{cycles}: the application works again", ok, pg.query(LIMITS, slot=2)[:120])


def closed_instance(report: Report, label: str, name: str, token: str | None, args: argparse.Namespace, jdk: Path, war: Path,
                    driver: Path, pg: Postgres, sim: Simulator, workdir: Path) -> None:
    """One more Tomcat, with SIMUT_API_TOKEN absent (`token` None) or too short: the front API stays closed."""
    tag = f"{label} SIMUT_API_TOKEN {name}"
    tomcat = Tomcat(Path(args.catalina_home), workdir / f"tomcat-{name.replace(' ', '-')}", jdk, free_port(), token)
    try:
        tomcat.prepare(driver)
        tomcat.start(tomcat_app_env(pg, token))
        tomcat.deploy(war)
        # Not "== 503": until the application is up, Tomcat itself answers 404.
        wait_for("application up", lambda: api(tomcat, "GET", "/devices", authorized=False)[0] != 404, 120)
        cfg_before = sim.state()["cfg"]
        # A well-formed token in every case: the short one itself, or a random one when the variable is absent.
        presented = tomcat.api_headers() or {"Authorization": f"Bearer {new_api_token()}"}
        answers = {
            "GET with no token": api(tomcat, "GET", "/devices", authorized=False),
            "GET with a token": api(tomcat, "GET", "/devices", headers=presented, authorized=False),
            "PUT with a token": put_alarms(tomcat, DEVICE_UID, 0, {"tempMin": 1.0, "tempMax": 9.0}, headers=presented, authorized=False),
        }
        cfg_after = sim.state()["cfg"]
        closed = all(status == 503 and json_error(body) == "api_auth_not_configured" and DEVICE_UID.encode() not in body
                     for status, _, body in answers.values())
        report.check(f"{tag}: every /api request gets 503 api_auth_not_configured and the device is untouched",
                     closed and cfg_after == cfg_before,
                     ", ".join(f"{k} HTTP {v[0]} {json_error(v[2])}" for k, v in answers.items()) + f"; device CRC {'unchanged' if cfg_after == cfg_before else 'CHANGED'}")
        status, _, body = webhook(tomcat, "/webhook/simut", "SIMU-NOT-REGISTERED", "00000000", readings_body(1765300000))
        report.check(f"{tag}: the webhook is not behind it (it answers its own 404 for an unknown uid)",
                     status == 404 and json_error(body) == "device_not_found", f"HTTP {status} {json_error(body)}")
        warnings = token_warnings(tomcat.console_lines_since(0))
        logs = tomcat.logs()
        report.check(f"{tag}: one WARNING at startup names SIMUT_API_TOKEN, and no log holds the token",
                     len(warnings) == 1 and "SIMUT backend pronto" in logs and (token is None or token not in logs),
                     f"{len(warnings)} warning(s): {(warnings[0][:200] if warnings else 'none')}")
    finally:
        tomcat.stop()


def fail_closed(report: Report, label: str, args: argparse.Namespace, jdk: Path, war: Path, driver: Path, pg: Postgres,
                sim: Simulator, workdir: Path) -> None:
    """The front API stays closed while SIMUT_API_TOKEN is missing or shorter than API_TOKEN_MIN_LENGTH characters."""
    closed_instance(report, label, "absent", None, args, jdk, war, driver, pg, sim, workdir)
    closed_instance(report, label, "one character short", new_api_token()[:-1], args, jdk, war, driver, pg, sim, workdir)


def device_offline(report: Report, label: str, tomcat: Tomcat, sim: Simulator) -> None:
    """With the device gone, the front gets 502 device_unreachable, never a 401 or an error page."""
    sim.stop()
    mark = tomcat.console_size()
    status, _, body = put_alarms(tomcat, DEVICE_UID, 0, {"tempMin": 4.0, "tempMax": 6.0})
    report.check(f"{label} a device that is gone gives 502 device_unreachable", status == 502 and json_error(body) == "device_unreachable",
                 f"HTTP {status} {json_error(body)}")
    audits = audit_lines(tomcat.console_lines_since(mark))
    report.check(f"{label} that PUT left one audit line with its outcome",
                 len(audits) == 1 and audits[0].uid == DEVICE_UID and audits[0].limits == "tempMin=4.0,tempMax=6.0" and audits[0].outcome.startswith("falhou"),
                 str(audits))


def run_major(report: Report, major: int, args: argparse.Namespace, jdk: Path, war: Path, driver: Path) -> None:
    label = f"pg{major}"
    workdir = Path(tempfile.mkdtemp(prefix=f"simut-e2e-{label}-"))
    pg = Postgres(major, workdir)
    api_token = new_api_token()
    tomcat = Tomcat(Path(args.catalina_home), workdir / "tomcat", jdk, free_port(), api_token)
    sim = Simulator(DEVICE_UID, free_port(), f"{tomcat.url}/webhook/simut/alarm", workdir / "simulator.log", args.firmware)
    slow = SlowDevice()
    try:
        pg.start()
        report.check(f"{label} PostgreSQL up", True, f"server_version {pg.server_version()}")
        pg.psql(DB_ROLE, "simut", (EXAMPLE / "sql" / "schema.sql").read_text(encoding="utf-8"))
        tables = pg.query("SELECT string_agg(tablename, ',' ORDER BY tablename) FROM pg_tables WHERE schemaname = 'public';")
        report.check(f"{label} sql/schema.sql creates the five tables", tables == TABLES, tables)
        sim.start()
        slow.start()
        pg.query("INSERT INTO simut_devices (uid, host, port, use_https) VALUES (:'uid', '127.0.0.1', :port, false), "
                 "(:'decoy', '127.0.0.2', 9, false), (:'slow', '127.0.0.1', :slow_port, false);",
                 port=sim.port, decoy=DECOY_UID, slow=SLOW_UID, slow_port=slow.port)
        tomcat.prepare(driver)
        tomcat.start(tomcat_app_env(pg, api_token))
        assert tomcat.proc is not None
        cmdline = Path(f"/proc/{tomcat.proc.pid}/cmdline").read_bytes()
        report.check(f"{label} the database password, service password and API token are not on Tomcat's command line",
                     pg.app_password.encode() not in cmdline and SERVICE_PASSWORD.encode() not in cmdline
                     and api_token.encode() not in cmdline and b"org.apache.catalina.startup.Bootstrap" in cmdline,
                     f"{len(cmdline)} bytes of cmdline checked")
        tomcat.deploy(war)
        wait_for("application deployed", lambda: api(tomcat, "GET", "/devices")[0] == 200, 120)
        report.check(f"{label} WAR deployed on Tomcat", True, f"http://127.0.0.1:{tomcat.port}/{CONTEXT}")
        Scenario(report, label, tomcat, sim, pg, slow).run()
        lifecycle(report, label, tomcat, sim, pg, war, args.cycles)
        # After the lifecycle: the lifecycle's positive control wants the main application's session at the device, and an
        # instance that wrongly let a request through would log in with the same account and take that session over.
        fail_closed(report, label, args, jdk, war, driver, pg, sim, workdir)
        device_offline(report, label, tomcat, sim)
        logs = tomcat.logs()
        severe = [line for line in logs.splitlines() if "SEVERE" in line]
        report.check(f"{label} no SEVERE line in Tomcat's logs", not severe, severe[0][:220] if severe else "none")
        report.check(f"{label} with SIMUT_API_TOKEN set, no log holds the token and none warns about it",
                     "SIMUT backend pronto" in logs and api_token not in logs and not token_warnings(tomcat.console_lines_since(0)),
                     f"{len(logs)} characters of logs read")
    except Exception as exc:  # one failed step fails the run, and cleanup must still happen
        report.check(f"{label} run", False, f"{type(exc).__name__}: {exc}")
        tail = tomcat.logs().splitlines()[-25:] if tomcat.log_dir.exists() else []
        print("\n".join(["--- Tomcat logs (tail) ---", *tail]), flush=True)
    finally:
        # Each stop on its own: one that fails must not leave the others running.
        for stop in (tomcat.stop, sim.stop, slow.stop, pg.stop):
            try:
                stop()
            except Exception as exc:  # reported, and the next stop still runs
                print(f"{label}: cleanup step failed: {type(exc).__name__}: {exc}", flush=True)
        if args.keep:
            print(f"{label}: kept {workdir}", flush=True)
        else:
            shutil.rmtree(workdir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--postgres", type=int, nargs="+", default=[16, 18], help="PostgreSQL majors (Docker image tags)")
    parser.add_argument("--jdk", help="a JDK 21 home (default: SIMUT_JDK21_HOME, JAVA_HOME, ~/.local/opt/jdk-21)")
    parser.add_argument("--maven", help="the mvn executable (default: mvn on the PATH, ~/.local/opt/apache-maven-*)")
    parser.add_argument("--catalina-home", default=os.environ.get("CATALINA_HOME", str(Path.home() / ".local" / "opt" / "tomcat-11")))
    parser.add_argument("--sdk-dir", default=str(REPO / "java"), help="the SDK sources to build and install (default: this repository's java/)")
    parser.add_argument("--cycles", type=int, default=3, help="undeploy/redeploy cycles")
    parser.add_argument("--keep", action="store_true", help="keep each run's temporary directory (logs, CATALINA_BASE)")
    parser.add_argument("--firmware", choices=["3.4.1-pro", "3.4.0-pro", "3.3.1-pro", "3.3.0-pro", "3.2.6-pro", "3.2.4-pro", "3.1.1-pro", "3.1.0-pro", "3.0.4-pro"],
                        help="the firmware the simulator reproduces (default: its own, the newest)")
    args = parser.parse_args()
    # SIGTERM (a closed terminal, a CI timeout) becomes SystemExit: the `finally` blocks stop what was started.
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))

    report = Report()
    jdk = find_jdk21(args.jdk)
    mvn = find_maven(args.maven)
    maven(jdk, mvn, "-f", str(Path(args.sdk_dir) / "pom.xml"), "install")
    maven(jdk, mvn, "-f", str(EXAMPLE / "pom.xml"), "clean", "package")
    wars = sorted((EXAMPLE / "target").glob("*.war"))
    report.check("SDK and WAR built with JDK 21", len(wars) == 1, f"{jdk}, {wars[0].name if wars else 'no WAR'}")
    driver = postgres_driver(EXAMPLE / "pom.xml")
    for major in args.postgres:
        run_major(report, major, args, jdk, wars[0], driver)

    print("\n=== Summary ===")
    for name, ok, detail in report.results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{': ' + detail if detail and not ok else ''}")
    print(f"  {len(report.results) - report.failed()}/{len(report.results)} checks passed", flush=True)
    return 0 if report.failed() == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
