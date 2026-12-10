#!/usr/bin/env python3
"""End-to-end proof of this example on the supported environment: Tomcat 11, Java 21 and PostgreSQL.

    python3 examples/tomcat11-postgresql/run_e2e.py --postgres 16 18

For each PostgreSQL major, on 127.0.0.1 and on ports the kernel hands out:
  1. builds the SDK (`mvn install`) and this example's WAR (`mvn package`) with a JDK 21;
  2. starts a `postgres:<major>` container, creates the application's role and database with a random password
     (never printed, never on a command line) and applies `sql/schema.sql`;
  3. starts the simulator and registers it in `simut_devices`, with two more devices: a decoy whose host is
     127.0.0.2, from which no webhook may come, and a device of this script that takes 6 s to answer anything;
  4. builds a private Tomcat instance (a CATALINA_BASE in a temporary directory over the Tomcat 11 of CATALINA_HOME),
     deploys the WAR and checks the webhooks, the equalization through X-SIMUT-Cfg, the refusals (status, error code
     and that nothing was stored), the REST API against the types the README declares, and its error codes;
  5. undeploys and redeploys the WAR three times; after each undeploy the application must have logged out of the
     device and left no SDK thread and no class loader behind (a thread dump and a class histogram of the JVM, each
     first shown to see them with the application up), and Tomcat must have logged no leak warning;
  6. stops the simulator and checks that the API reports the device as unreachable;
  7. stops and removes what it started: its Tomcat, its simulator, its container, its fake device, its directory.

It never stops a process or a container it did not start. The exit status is 0 only when every check passed; every
check runs even after one fails, and the summary lists them all. tools/test_example_e2e.py tests the parsers below.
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
from collections.abc import Callable
from dataclasses import dataclass, field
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
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})  # noqa: S310 - http://127.0.0.1 only
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - http://127.0.0.1 only
            return int(resp.status), dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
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


class Simulator:
    def __init__(self, uid: str, port: int, webhook_url: str, log: Path) -> None:
        self.uid, self.port, self.webhook_url, self.log = uid, port, webhook_url, log
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        with self.log.open("ab") as out:
            self.proc = subprocess.Popen(
                [sys.executable, str(REPO / "simulator" / "simut_sim.py"), "--port", str(self.port), "--uid", self.uid,
                 "--webhook-url", self.webhook_url, "--quiet"],
                stdout=out, stderr=subprocess.STDOUT,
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
    def __init__(self, home: Path, base: Path, jdk: Path, port: int) -> None:
        self.home, self.base, self.jdk, self.port = home, base, jdk, port
        self.proc: subprocess.Popen[bytes] | None = None
        self.console = base / "logs" / "console.log"

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/{CONTEXT}"

    @property
    def log_dir(self) -> Path:
        return self.base / "logs"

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
        for needle in (f'port="{self.port}" address="127.0.0.1"', 'port="-1"', 'backgroundProcessorDelay="1"'):
            if needle not in server:
                raise RuntimeError(f"server.xml of {self.home} has an unexpected shape: could not set {needle}")
        (self.base / "conf" / "server.xml").write_text(server, encoding="utf-8")
        shutil.copy2(driver_jar, self.base / "lib" / driver_jar.name)

    def start(self, extra_env: dict[str, str]) -> None:
        env = {**os.environ, "JAVA_HOME": str(self.jdk), "CATALINA_HOME": str(self.home), "CATALINA_BASE": str(self.base), **extra_env}
        env.pop("CATALINA_PID", None)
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


def tomcat_app_env(pg: Postgres) -> dict[str, str]:
    """The variables of simut.env.example, as the EnvironmentFile= of a systemd unit would give them to Tomcat.

    They reach the JVM through its environment, never its command line: the check after start looks for the
    password in /proc/<pid>/cmdline."""
    return {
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


def webhook(
    tomcat: Tomcat, path: str, uid: str | None, cfg: str, body: bytes,
    content_type: str = "application/json", extra: dict[str, str] | None = None,
) -> tuple[int, float, bytes]:
    """POSTs as the board does: the identity in four headers, nothing of it in the body."""
    headers = {"Content-Type": content_type, "X-SIMUT-Ver": "3.0.4-pro", "X-SIMUT-Env": "releasetwo", "X-SIMUT-Cfg": cfg, **(extra or {})}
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

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        return self.report.check(f"{self.label} {name}", ok, detail)

    def next_ts(self) -> int:
        """A record instant no other POST of this scenario used, so that a row with it shows who stored it."""
        self.ts += 60
        return self.ts

    def post(self, path: str, uid: str | None, cfg: str, body: bytes, **kwargs: Any) -> tuple[int, float, bytes]:
        status, elapsed, data = webhook(self.tomcat, path, uid, cfg, body, **kwargs)
        self.slowest_webhook = max(self.slowest_webhook, elapsed)
        return status, elapsed, data

    def limits_are(self, slot: int, low: float, high: float) -> bool:
        return limits_equal(self.pg.query(LIMITS, slot=slot), "temp", low, high)

    def equalize_until(self, what: str, done: Callable[[], bool], timeout: float = 30) -> bool:
        """Posts telemetry with the device's current CRC, as the board does on its schedule, until `done` holds.

        The registry holds back a reading that comes within 5 s of the previous one; the board's next POST after the
        window brings the change, which is why its periodic posts are what this loop imitates."""
        ts = self.next_ts()

        def attempt() -> bool:
            self.post("/webhook/simut", DEVICE_UID, self.sim.state()["cfg"], readings_body(ts))
            return done()
        try:
            wait_for(what, attempt, timeout, 1.0)
            return True
        except TimeoutError:
            return False

    def run(self) -> None:
        tomcat, sim, pg = self.tomcat, self.sim, self.pg
        status, _, body = http("GET", tomcat.url + "/api/devices")
        devices: list[dict[str, Any]] = json.loads(body) if status == 200 else []
        self.check("GET /api/devices lists the devices", {d.get("uid") for d in devices} == {DEVICE_UID, DECOY_UID, SLOW_UID}, f"HTTP {status}")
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
        self.check("a new X-SIMUT-Cfg equalizes the database", synced and users == "2" and sensors == "3",
                   f"cfg_crc={'device CRC' if synced else 'not equalized'}, {users} users, {sensors} active sensors")

        status, _, _ = self.post("/webhook/simut", DEVICE_UID, device_cfg, readings_body(first))
        rows = pg.query(READINGS)
        self.check("a resent batch is not stored twice", 200 <= status < 300 and rows == "3", f"HTTP {status}, {rows} readings")

        bad = json.dumps([{"ts": "yesterday", "tSTM0001": 1.0}, {"ts": self.next_ts(), "tSTM0001": 19.5}]).encode()
        status, _, body = self.post("/webhook/simut", DEVICE_UID, device_cfg, bad)
        answer = json.loads(body) if status == 200 else {}
        self.check("a bad record is skipped, not the whole batch",
                   answer.get("stored") == 1 and answer.get("skipped") == 1 and pg.query(READINGS) == "4", f"HTTP {status}, {answer}")

        posted = sim.sim("panel_edit", {"slot": 0, "temp": [3.0, 7.0], "user": "operador"}).get("events", [])
        ok = self.equalize_until("display edit reaches the database", lambda: self.limits_are(0, 3.0, 7.0))
        self.check("an edit on the display reaches the database", ok, pg.query(LIMITS, slot=0)[:160])
        event = pg.query("SELECT code || ' ' || lo || ' ' || hi || ' ' || username FROM simut_alarm_events WHERE device_uid = :'uid' AND code = 'alarm_lim';")
        self.check("the display's alarm_lim event is stored as posted", bool(posted) and event == "alarm_lim 3 7 operador", event or "no row")

        status, _, body = http("GET", f"{tomcat.url}/api/devices/{DEVICE_UID}/sensors")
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
        status, _, body = http("PUT", f"{tomcat.url}/api/devices/{DEVICE_UID}/sensors/0/alarms",
                               json.dumps({"tempMin": 2.5, "tempMax": 8.0}).encode(), {"Content-Type": "application/json"})
        after = sim.state()["cfg"]
        self.check("PUT alarms changes the device", status == 200 and after != before, f"HTTP {status}, device CRC {'changed' if after != before else 'unchanged'}")
        answer = json.loads(body) if status == 200 else {}
        self.check("the PUT answer has the keys the README declares", set(answer) == ts_put_answer_keys(self.readme), str(sorted(answer)))
        ok = self.equalize_until("new limits reach the database", lambda: self.limits_are(0, 2.5, 8.0))
        self.check("the new limits come back through the webhook", ok, pg.query(LIMITS, slot=0)[:160])

        events = sim.sim("panel_edit", {"slot": 1, "maint": 600}).get("events", [])
        count = pg.query(EVENTS, code="maint_on")
        self.check("the device's alarm line is stored", bool(events) and count == "1", f"{len(events)} event(s) posted, {count} stored")
        status, _, _ = self.post("/webhook/simut/alarm", DEVICE_UID, sim.state()["cfg"], json.dumps(events).encode())
        count = pg.query(EVENTS, code="maint_on")
        self.check("a resent alarm line is not stored twice", 200 <= status < 300 and count == "1", f"HTTP {status}, {count} stored")

        self.refusals()
        self.slow_device()
        self.busy()
        self.check(f"every webhook answered within {WEBHOOK_DEADLINE_S:.0f} s", self.slowest_webhook < WEBHOOK_DEADLINE_S,
                   f"slowest {self.slowest_webhook * 1000:.0f} ms")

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
            ("webhook over 256 KiB", 413, "payload_too_large",
             lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts)[:-1] + b" " * (300 * 1024) + b"]")),
            ("webhook in CSV mode", 415, "unsupported_media_type",
             lambda ts: self.post(hook, DEVICE_UID, cfg, f"ts,tSTM0001\n{ts},2\n".encode(), content_type="text/csv")),
            ("webhook with malformed JSON", 400, "invalid_json", lambda ts: self.post(hook, DEVICE_UID, cfg, readings_body(ts)[:-1])),
        ]
        for name, expected_status, expected_error, send in cases:
            ts = self.next_ts()
            status, _, body = send(ts)
            stored = pg.query(ROWS_AT, ts=ts)
            self.check(f"{name} is refused and stores nothing",
                       status == expected_status and json_error(body) == expected_error and stored == "0",
                       f"HTTP {status} {json_error(body)}, {stored} rows; expected {expected_status} {expected_error}, 0 rows")
        decoy = pg.query("SELECT (SELECT count(*) FROM simut_readings WHERE device_uid = :'decoy') "
                         "+ (SELECT count(*) FROM simut_alarm_events WHERE device_uid = :'decoy');", decoy=DECOY_UID)
        self.check("nothing was ever stored for the decoy", decoy == "0", f"{decoy} rows")
        status, _, body = http("GET", f"{tomcat.url}/api/devices/SIMU-NOT-REGISTERED/sensors")
        self.check("API with an unknown uid gives 404 device_not_found", status == 404 and json_error(body) == "device_not_found", f"HTTP {status}")
        status, _, body = http("PUT", f"{tomcat.url}/api/devices/{DEVICE_UID}/sensors/0/alarms", b'{"tempMin":"cold"}', {"Content-Type": "application/json"})
        self.check("API with an invalid body gives 400 invalid_body", status == 400 and json_error(body) == "invalid_body", f"HTTP {status}")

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
        """A display in use outlasting the SDK's retries is a 503 with Retry-After for the front, not an error page."""
        # The duration goes in the query string; the simulator ignores a JSON body here.
        self.sim.sim("touch?sec=25", {})
        t0 = time.monotonic()
        status, headers, body = http("PUT", f"{self.tomcat.url}/api/devices/{DEVICE_UID}/sensors/0/alarms",
                                     json.dumps({"tempMin": 3.0, "tempMax": 9.0}).encode(), {"Content-Type": "application/json"})
        took = time.monotonic() - t0
        retry = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
        self.check("a display in use gives 503 device_busy with Retry-After",
                   status == 503 and retry.isdigit() and json_error(body) == "device_busy",
                   f"HTTP {status}, Retry-After {retry or 'absent'}, the PUT held its thread {took:.1f} s")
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
        wait_for("application undeployed", lambda: http("GET", tomcat.url + "/api/devices")[0] == 404, 60)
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
        wait_for("application redeployed", lambda: http("GET", tomcat.url + "/api/devices")[0] == 200, 120)
        low, high = 10.0 + cycle, 20.0 + cycle
        sim.sim("panel_edit", {"slot": 2, "temp": [low, high], "user": "operador"})
        scenario = Scenario(report, label, tomcat, sim, pg)

        def equalized(s: Scenario = scenario, lo: float = low, hi: float = high) -> bool:
            return s.limits_are(2, lo, hi)

        ok = scenario.equalize_until("redeployed app equalizes", equalized)
        report.check(f"{label} redeploy {cycle}/{cycles}: the application works again", ok, pg.query(LIMITS, slot=2)[:120])


def device_offline(report: Report, label: str, tomcat: Tomcat, sim: Simulator) -> None:
    """With the device gone, the front gets 502 device_unreachable, never a 401 or an error page."""
    sim.stop()
    status, _, body = http("PUT", f"{tomcat.url}/api/devices/{DEVICE_UID}/sensors/0/alarms",
                           json.dumps({"tempMin": 4.0, "tempMax": 6.0}).encode(), {"Content-Type": "application/json"})
    report.check(f"{label} a device that is gone gives 502 device_unreachable", status == 502 and json_error(body) == "device_unreachable",
                 f"HTTP {status} {json_error(body)}")


def run_major(report: Report, major: int, args: argparse.Namespace, jdk: Path, war: Path, driver: Path) -> None:
    label = f"pg{major}"
    workdir = Path(tempfile.mkdtemp(prefix=f"simut-e2e-{label}-"))
    pg = Postgres(major, workdir)
    tomcat = Tomcat(Path(args.catalina_home), workdir / "tomcat", jdk, free_port())
    sim = Simulator(DEVICE_UID, free_port(), f"{tomcat.url}/webhook/simut/alarm", workdir / "simulator.log")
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
        tomcat.start(tomcat_app_env(pg))
        assert tomcat.proc is not None
        cmdline = Path(f"/proc/{tomcat.proc.pid}/cmdline").read_bytes()
        report.check(f"{label} the database password is not on Tomcat's command line", pg.app_password.encode() not in cmdline,
                     f"{len(cmdline)} bytes of cmdline checked")
        tomcat.deploy(war)
        wait_for("application deployed", lambda: http("GET", tomcat.url + "/api/devices")[0] == 200, 120)
        report.check(f"{label} WAR deployed on Tomcat", True, f"http://127.0.0.1:{tomcat.port}/{CONTEXT}")
        Scenario(report, label, tomcat, sim, pg, slow).run()
        lifecycle(report, label, tomcat, sim, pg, war, args.cycles)
        device_offline(report, label, tomcat, sim)
        severe = [line for line in tomcat.logs().splitlines() if "SEVERE" in line]
        report.check(f"{label} no SEVERE line in Tomcat's logs", not severe, severe[0][:220] if severe else "none")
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
