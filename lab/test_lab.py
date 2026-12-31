#!/usr/bin/env python3
"""Testes do laboratório local (lab/): backend Java, scripts de subir e derrubar, defesas HTTP.

Sobe 2 simuladores (simulator/simut_sim.py) e o SimutLabServer em portas livres, exercita o backend por
HTTP cru (soquete, para controlar Host, Origin, cabeçalhos repetidos e corpos hostis) e por uma sonda Java
no mesmo pacote (para o que o HTTP não alcança de forma determinística), roda start_lab.sh e stop_lab.sh
numa cópia da árvore e derruba tudo no fim, mesmo quando um teste falha.

Uso, da raiz do repositório:

    bash java/build_and_test.sh              # gera java/target/simut-sdk-0.4.1.jar
    python3 lab/test_lab.py                  # tudo (cerca de 80 s, 67 testes, medido em 2026-12-09)
    python3 lab/test_lab.py -k webhook       # só os testes cujo nome contém "webhook"

Variáveis de ambiente:

    SIMUT_SDK_JAR       JAR do SDK (padrão: java/target/simut-sdk-0.4.1.jar)
    SIMUT_LAB_DIR       pasta lab/ sob teste (padrão: a pasta deste arquivo). Serve para rodar o mesmo
                        teste contra uma cópia antiga do lab e ver cada teste falhar antes da correção.
    LAB_TEST_SIM_PORTS  "p1,p2": fixa as portas dos simuladores. Só é preciso contra um lab antigo, que
                        ainda tem 18081 e 18082 fixas no Java.
"""

from __future__ import annotations

import atexit
import base64
import concurrent.futures
import contextlib
import ctypes
import fcntl
import hashlib
import http.server
import importlib.util
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LAB_DIR = Path(os.environ.get("SIMUT_LAB_DIR") or HERE).resolve()
SIM_PY = ROOT / "simulator" / "simut_sim.py"
SDK_JAR = Path(os.environ.get("SIMUT_SDK_JAR") or ROOT / "java" / "target" / "simut-sdk-0.4.1.jar").resolve()

UID1 = "SIMU000000000001"
UID2 = "SIMU000000000002"
SIM_ADMIN_PASSWORD = "admin1234"  # noqa: S105 - senha padrão do simulador (simulator/README.md), não é segredo
SECURITY_HEADERS = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}

# Processos iniciados por este arquivo: o atexit e o finally de cada fixture os derrubam.
_PROCS: list[subprocess.Popen[bytes]] = []
_SCRATCH: Path | None = None
_SCRATCH_LOCK = threading.Lock()


def scratch_dir() -> Path:
    """Pasta temporária única da execução (logs, classes, árvores de teste); apagada no atexit."""
    global _SCRATCH
    with _SCRATCH_LOCK:
        if _SCRATCH is None:
            _SCRATCH = Path(tempfile.mkdtemp(prefix="simut-lab-test-"))
        return _SCRATCH


def _cleanup_at_exit() -> None:
    for proc in _PROCS:
        terminate(proc)
    if _SCRATCH is not None:
        shutil.rmtree(_SCRATCH, ignore_errors=True)


atexit.register(_cleanup_at_exit)
for _sig in (signal.SIGTERM, signal.SIGHUP):
    # SystemExit faz o atexit rodar; sem isto um kill deixaria simuladores e JVM órfãos.
    signal.signal(_sig, lambda signum, _frame: sys.exit(128 + signum))


def terminate(proc: subprocess.Popen[bytes], grace: float = 5.0) -> None:
    """SIGTERM, espera, e só então SIGKILL. O hook de desligamento do lab precisa de tempo para o logout."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(grace)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(10)


def spawn(args: list[str], log: Path, env: dict[str, str] | None = None) -> subprocess.Popen[bytes]:
    with log.open("wb") as fh:
        proc = subprocess.Popen(  # noqa: S603 - comandos fixos do próprio teste
            args,
            stdin=subprocess.DEVNULL,
            stdout=fh,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(log.parent),
            start_new_session=True,
        )
    _PROCS.append(proc)
    return proc


def reap(proc: subprocess.Popen[Any]) -> None:
    """Encerra e recolhe um processo de teste (sem recolher, o Popen avisa com ResourceWarning)."""
    if proc.poll() is None:
        proc.kill()
    proc.wait(10)


def mentions_path(cmdline: str, path: str) -> bool:
    """A linha de comando cita `path` ou algo dentro dele, em qualquer ponto de um argumento (`-cp <path>/x.jar:...`), e
    nunca um vizinho cujo nome só começa igual: as árvores `<tmp>/stop` e `<tmp>/stop-argv` existem lado a lado."""
    return re.search(re.escape(path.rstrip(os.sep)) + r"(?=$|[/:\s])", cmdline) is not None


def kill_processes_mentioning(token: str) -> None:
    """Mata o que sobrou de uma árvore temporária (identificada pelo caminho único na linha de comando)."""
    me = os.getpid()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        with contextlib.suppress(OSError):
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            if mentions_path(cmdline, token):
                os.kill(int(entry.name), signal.SIGKILL)


def processes_mentioning(token: str) -> list[int]:
    """PIDs vivos (zumbi não conta: a linha de comando dele é vazia) cuja linha de comando cita o caminho único de uma árvore."""
    found: list[int] = []
    me = os.getpid()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        with contextlib.suppress(OSError):
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            if mentions_path(cmdline, token):
                found.append(int(entry.name))
    return found


_COMPILE_LOCK = threading.Lock()
_COMPILED: Path | None = None


def javac_lab(out: Path) -> subprocess.CompletedProcess[str]:
    src = LAB_DIR / "src" / "lab" / "SimutLabServer.java"
    return subprocess.run(  # noqa: S603
        ["javac", "--release", "17", "-Xlint:all", "-Werror", "-encoding", "UTF-8",
         "-cp", str(SDK_JAR), "-d", str(out), str(src)],
        capture_output=True, text=True, timeout=180, check=False,
    )  # fmt: skip


def compiled_lab_classes() -> Path:
    """Compila o SimutLabServer uma única vez por execução (-Xlint:all -Werror) e devolve a pasta de classes."""
    global _COMPILED
    with _COMPILE_LOCK:
        if _COMPILED is None:
            if not SDK_JAR.is_file():
                raise RuntimeError(
                    f"JAR do SDK não encontrado: {SDK_JAR}. Rode `bash java/build_and_test.sh` ou defina SIMUT_SDK_JAR."
                )
            out = scratch_dir() / "lab-classes"
            out.mkdir()
            res = javac_lab(out)
            if res.returncode != 0:
                raise RuntimeError(f"javac recusou o SimutLabServer.java:\n{res.stdout}{res.stderr}")
            _COMPILED = out
        return _COMPILED


_HANDED_OUT: set[int] = set()
_PORTS_LOCK = threading.Lock()


def _bindable(port: int) -> bool:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # como os servidores do lab
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def free_ports(count: int) -> list[int]:
    """Portas livres de 20000 a 29999, fora da faixa efêmera do Linux (32768 em diante).

    `bind(0)` e fechar devolve portas efêmeras, que o sistema também entrega como porta de ORIGEM de qualquer
    conexão de saída: com vários trabalhos em paralelo, a porta "livre" era ocupada antes de o servidor
    subir. Nunca repete uma porta já entregue nesta execução.
    """
    ports: list[int] = []
    with _PORTS_LOCK:
        while len(ports) < count:
            candidate = 20000 + secrets.randbelow(10000)
            if candidate not in _HANDED_OUT and _bindable(candidate):
                _HANDED_OUT.add(candidate)
                ports.append(candidate)
    return ports


def port_accepts(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_for(cond: Callable[[], Any], what: str, timeout: float = 10.0, interval: float = 0.05) -> Any:
    """Observa até a condição ficar verdadeira (nunca dorme um tempo fixo esperando um efeito)."""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while True:
        try:
            value = cond()
            if value:
                return value
        except (OSError, AssertionError, ValueError, KeyError) as exc:
            last_error = exc
        if time.monotonic() >= deadline:
            detail = f" (último erro: {last_error!r})" if last_error else ""
            raise AssertionError(f"tempo esgotado ({timeout:.0f} s) esperando: {what}{detail}")
        time.sleep(interval)


def simulator_attr(name: str) -> Any:
    """Um nome do módulo do simulador (`simulator/simut_sim.py`), lido da fonte e não de um literal copiado para cá."""
    spec = importlib.util.spec_from_file_location("simut_sim_attrs", SIM_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # o @dataclass do simulador consulta sys.modules ao resolver as anotações
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return getattr(module, name)


def simulator_channel_range(channel: str) -> tuple[float, float]:
    """Faixa plausível de um canal (`CHANNEL_RANGES` do simulador), que espelha o `saneMin`/`saneMax` do firmware
    (SensorChannelTable.h). O lab cita a do canal de temperatura na recusa de um limite fora da faixa; o teste a lê do
    simulador, não de um literal copiado para cá, para o número do lab não envelhecer sem que alguém perceba."""
    bounds: tuple[float, float] = simulator_attr("CHANNEL_RANGES")[channel]
    return bounds


def simulator_temp_password_alphabet() -> str:
    """Os caracteres de que o aparelho (o simulador, `TEMP_PASS_ALPHABET`) tira as 8 letras e números de uma senha temporária."""
    alphabet: str = simulator_attr("TEMP_PASS_ALPHABET")
    return alphabet


def lab_webhook_cooldown_s() -> float:
    """O cooldown da sync disparada por webhook (`WEBHOOK_SYNC_COOLDOWN`), em segundos, lido da fonte do SimutLabServer.java sob teste e
    não de um literal copiado para cá."""
    source = (LAB_DIR / "src" / "lab" / "SimutLabServer.java").read_text(encoding="utf-8")
    match = re.search(r"\bWEBHOOK_SYNC_COOLDOWN\s*=\s*Duration\.ofSeconds\((\d+)\)\s*;", source)
    if match is None:
        raise AssertionError("não achei `WEBHOOK_SYNC_COOLDOWN = Duration.ofSeconds(<número>);` em SimutLabServer.java")
    return float(match.group(1))


_INOTIFY_EVENTS = {0x2: "MODIFY", 0x4: "ATTRIB", 0x8: "CLOSE_WRITE", 0x40: "MOVED_FROM", 0x80: "MOVED_TO", 0x100: "CREATE", 0x200: "DELETE"}


@contextlib.contextmanager
def watch_directory(directory: Path) -> Iterator[Callable[[], list[tuple[str, str]]]]:
    """Observa uma pasta com inotify e entrega uma função que lê (e esvazia) os eventos acumulados: `(nome, tipos)` de cada um.
    O kernel enfileira cada evento no instante da chamada de sistema que o causou, então a história se lê DEPOIS, inteira, sem
    depender de amostragem nem de tempo: serve para provar que um nome só aparece por rename, nunca apagado nem escrito aos poucos."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1 falhou")
    try:
        mask = sum(_INOTIFY_EVENTS)
        if libc.inotify_add_watch(fd, os.fsencode(directory), mask) < 0:
            raise OSError(ctypes.get_errno(), f"inotify_add_watch falhou em {directory}")

        def read_events() -> list[tuple[str, str]]:
            try:
                data = os.read(fd, 1 << 20)
            except BlockingIOError:
                return []
            events: list[tuple[str, str]] = []
            offset = 0
            while offset < len(data):
                _wd, flags, _cookie, length = struct.unpack_from("iIII", data, offset)
                name = data[offset + 16 : offset + 16 + length].split(b"\0", 1)[0].decode()
                events.append((name, "|".join(label for bit, label in _INOTIFY_EVENTS.items() if flags & bit)))
                offset += 16 + length
            return events

        yield read_events
    finally:
        os.close(fd)


DB_BLOCKS = ("permissao", "tmp-e-pasta")


@contextlib.contextmanager
def db_write_blocked(data_dir: Path, how: str) -> Iterator[None]:
    """Faz o lab falhar ao gravar o db_state.json em `data_dir` e desfaz tudo na saída, mesmo se o teste falhar (uma pasta sem
    permissão que ficasse para trás impediria apagar a pasta temporária do teste). `permissao`: a pasta perde a escrita, a falha
    real de um disco montado só para leitura ou de um dono errado (não vale para root, que ignora as permissões). `tmp-e-pasta`:
    o nome pelo qual o lab grava (`db_state.json.tmp`) é uma pasta, o que falha para qualquer usuário."""
    tmp = data_dir / "db_state.json.tmp"
    original_mode = data_dir.stat().st_mode & 0o7777
    if how == "permissao":
        data_dir.chmod(0o555)
    else:
        tmp.mkdir()
    try:
        yield
    finally:
        if how == "permissao":
            data_dir.chmod(original_mode)
        else:
            tmp.rmdir()


def wait_until_quiet(path: Path, quiet_for: float = 0.5, timeout: float = 20.0) -> int:
    """Espera o arquivo parar de crescer por `quiet_for` segundos e devolve o tamanho. Uma pilha de exceção é gravada linha a linha:
    ler o log no meio dela mostraria um "sem quadros" que ainda não é verdade."""

    def settled() -> int:
        size = path.stat().st_size
        time.sleep(quiet_for)
        return size if path.stat().st_size == size else 0

    return int(wait_for(settled, f"{path.name} parar de crescer", timeout=timeout, interval=0))


# --------------------------------------------------------------------------------------------------
# HTTP cru: o teste controla cada byte (Host, Origin, cabeçalhos repetidos, corpos hostis)
# --------------------------------------------------------------------------------------------------


class Resp(NamedTuple):
    status: int
    headers: dict[str, str]  # nomes em minúsculas; se repetido, vale o último
    body: bytes
    head: str  # linha de status + cabeçalhos, como chegaram

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


def _dechunk(data: bytes) -> bytes:
    out = b""
    while data:
        size_line, _, data = data.partition(b"\r\n")
        size = int(size_line.split(b";")[0] or b"0", 16)
        if size == 0:
            break
        out += data[:size]
        data = data[size + 2 :]
    return out


def parse_response(data: bytes) -> Resp:
    if not data:
        raise AssertionError("conexão fechada sem nenhuma resposta HTTP")
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    parts = lines[0].split(" ", 2)
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    if headers.get("transfer-encoding", "").lower() == "chunked":
        body = _dechunk(body)
    return Resp(int(parts[1]), headers, body, "\r\n".join(lines))


def raw_http(port: int, data: bytes, timeout: float = 15.0) -> Resp:
    """Envia os bytes e lê até o servidor fechar. Um servidor pendurado vira falha, não espera infinita."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        try:
            s.sendall(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # o servidor respondeu e fechou antes de ler tudo (413): a resposta ainda está no soquete
        chunks: list[bytes] = []
        while True:
            try:
                chunk = s.recv(65536)
            except TimeoutError:
                raise AssertionError(f"o servidor não respondeu em {timeout:.0f} s (conexão pendurada)") from None
            except ConnectionResetError:
                break
            if not chunk:
                break
            chunks.append(chunk)
    return parse_response(b"".join(chunks))


def request(
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    host: str | None = None,
    timeout: float = 15.0,
) -> Resp:
    hdrs: dict[str, str] = {}
    host_value = f"127.0.0.1:{port}" if host is None else host
    if host_value:
        hdrs["Host"] = host_value
    hdrs.update(headers or {})
    hdrs["Connection"] = "close"
    if body or method in ("POST", "PUT"):
        hdrs.setdefault("Content-Length", str(len(body)))
    head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    return raw_http(port, head.encode("iso-8859-1") + body, timeout)


class InlineBlocks(HTMLParser):
    """Blocos <script> e <style> inline de uma página, lidos por html.parser (independente das regex do Java).

    O texto é normalizado como o navegador faz (CRLF e CR viram LF) antes do hash que a CSP confere.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.scripts: list[str] = []
        self.styles: list[str] = []
        self.handler_attributes: list[str] = []
        self.style_attributes: list[str] = []
        self._open: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = [name for name, _ in attrs]
        self.handler_attributes += [f"{tag}[{n}]" for n in names if n.startswith("on")]
        self.style_attributes += [tag for n in names if n == "style"]
        if tag in ("script", "style") and "src" not in names:
            self._open = (tag, [])

    def handle_data(self, data: str) -> None:
        if self._open:
            self._open[1].append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._open and self._open[0] == tag:
            text = "".join(self._open[1]).replace("\r\n", "\n").replace("\r", "\n")
            (self.scripts if tag == "script" else self.styles).append(text)
            self._open = None


def inline_blocks(page: str) -> InlineBlocks:
    parser = InlineBlocks()
    parser.feed(page)
    parser.close()
    return parser


def csp_hash(text: str) -> str:
    digest = base64.b64encode(hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).digest()).decode()
    return f"'sha256-{digest}'"


def csp_directives(value: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in value.split(";"):
        tokens = part.split()
        if tokens:
            out[tokens[0]] = tokens[1:]
    return out


# --------------------------------------------------------------------------------------------------
# Pilha de teste: 2 simuladores + lab, tudo em portas livres e numa pasta temporária
# --------------------------------------------------------------------------------------------------


class LabProc(NamedTuple):
    proc: subprocess.Popen[bytes]
    port: int
    log: Path
    data_dir: Path


class Stack:
    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.classes = workdir
        self.web_dir = workdir / "web"
        fixed = os.environ.get("LAB_TEST_SIM_PORTS")
        if fixed:
            self.sim_ports = [int(p) for p in fixed.split(",")]
            self.lab_port = free_ports(1)[0]
        else:
            ports = free_ports(3)
            self.lab_port, self.sim_ports = ports[0], ports[1:]
        self.sims: list[subprocess.Popen[bytes]] = []
        self.lab: LabProc | None = None

    # -- construção ------------------------------------------------------------------------------

    def compile(self) -> None:
        self.classes = compiled_lab_classes()
        self.web_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LAB_DIR / "web" / "index.html", self.web_dir / "index.html")

    def start_sim(self, index: int, webhook: bool = True) -> None:
        uid = (UID1, UID2)[index]
        name = ("Camara-Fria-01", "Sala-Vacinas-02")[index]
        port = self.sim_ports[index]
        # Sem --webhook-url o simulador não avisa o lab do que o painel dele muda: o webhook só chega se o teste o mandar.
        announce = ["--webhook-url", f"http://127.0.0.1:{self.lab_port}/webhook/simut"] if webhook else []
        proc = spawn(
            [sys.executable, str(SIM_PY), "--host", "127.0.0.1", "--port", str(port), "--uid", uid, "--name", name,
             "--reboot-ms", "300", "--quiet", *announce],
            self.workdir / f"sim{index + 1}.log",
        )  # fmt: skip
        if index < len(self.sims):
            self.sims[index] = proc
        else:
            self.sims.append(proc)

        def ready() -> bool:
            if proc.poll() is not None:
                raise AssertionError(f"simulador {index + 1} morreu:\n{(self.workdir / f'sim{index + 1}.log').read_text()}")
            return request(port, "GET", "/_sim/state", timeout=2).json()["uid"] == uid

        wait_for(ready, f"simulador {index + 1} responder em {port}", timeout=20)

    def start_lab(
        self, name: str = "lab", port: int | None = None, extra_env: dict[str, str] | None = None,
        jvm_args: list[str] | None = None,
    ) -> LabProc:
        lab_port = port or self.lab_port
        data_dir = self.workdir / f"data-{name}"
        data_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        for var in ("SIMUT_SERVICE_USER", "SIMUT_SERVICE_PASSWORD"):
            env.pop(var, None)
        env.update(
            LAB_PORT=str(lab_port),
            SIM1_PORT=str(self.sim_ports[0]),
            SIM2_PORT=str(self.sim_ports[1]),
            LAB_DATA_DIR=str(data_dir),
            LAB_WEB_DIR=str(self.web_dir),
        )
        env.update(extra_env or {})
        log = self.workdir / f"{name}.log"
        proc = spawn(["java", *(jvm_args or []), "-cp", f"{SDK_JAR}:{self.classes}", "lab.SimutLabServer"], log, env)
        lab = LabProc(proc, lab_port, log, data_dir)

        def ready() -> bool:
            if proc.poll() is not None:
                raise AssertionError(f"o lab '{name}' morreu ao subir:\n{log.read_text()}")
            return bool(request(lab_port, "GET", "/api/lab/health", timeout=2).json()["ok"])

        wait_for(ready, f"lab '{name}' responder em {lab_port}", timeout=60)
        return lab

    def start(self, webhooks: bool = True) -> None:
        self.compile()
        for i in range(2):
            self.start_sim(i, webhooks)
        self.lab = self.start_lab()

    def stop(self) -> None:
        for proc in [*(l.proc for l in [self.lab] if l), *self.sims]:  # noqa: E741
            terminate(proc)

    # -- atalhos de acesso -----------------------------------------------------------------------

    @property
    def db_file(self) -> Path:
        return self.workdir / "data-lab" / "db_state.json"

    @property
    def lab_log(self) -> str:
        return (self.workdir / "lab.log").read_text(encoding="utf-8", errors="replace")

    def api(self, method: str, path: str, payload: Any = None, headers: dict[str, str] | None = None) -> Resp:
        hdrs = {"X-Requested-With": "SimutLab"}
        body = b""
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        return request(self.lab_port, method, path, headers=hdrs, body=body)

    def webhook(
        self, uid: str | None, cfg: str | None, events: Any = None, headers: dict[str, str] | None = None
    ) -> Resp:
        hdrs = {"Content-Type": "application/json"}
        if uid:
            hdrs["X-SIMUT-Uid"] = uid
        if cfg:
            hdrs["X-SIMUT-Cfg"] = cfg
        hdrs.update(headers or {})
        body = json.dumps([] if events is None else events).encode("utf-8")
        return request(self.lab_port, "POST", "/webhook/simut", headers=hdrs, body=body)

    def overview(self) -> dict[str, Any]:
        resp = request(self.lab_port, "GET", "/api/lab/overview")
        assert resp.status == 200, resp.text
        return resp.json()  # type: ignore[no-any-return]

    def device(self, uid: str) -> dict[str, Any]:
        return next(d for d in self.overview()["devices"] if d["uid"] == uid)

    def sim_state(self, index: int) -> dict[str, Any]:
        return request(self.sim_ports[index], "GET", "/_sim/state").json()  # type: ignore[no-any-return]

    def traces(self) -> list[dict[str, Any]]:
        return self.overview()["traceLog"]  # type: ignore[no-any-return]

    def db_cfg(self, uid: str) -> str:
        return self.device(uid)["status"]["cfgCrc"]  # type: ignore[no-any-return]


# --------------------------------------------------------------------------------------------------
# Backend: defesas e comportamento por HTTP
# --------------------------------------------------------------------------------------------------


class BackendTest(unittest.TestCase):
    stack: Stack

    @classmethod
    def setUpClass(cls) -> None:
        workdir = scratch_dir() / "stack"
        workdir.mkdir()
        cls.stack = Stack(workdir)
        try:
            cls.stack.start()
        except BaseException:
            cls.stack.stop()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls.stack.stop()

    # -- utilitários dos testes ------------------------------------------------------------------

    @contextlib.contextmanager
    def page(self, html: str) -> Iterator[None]:
        """Troca o index.html servido durante o teste e restaura o original (a página é lida a cada GET)."""
        index = self.stack.web_dir / "index.html"
        original = index.read_bytes()
        index.write_text(html, encoding="utf-8")
        try:
            yield
        finally:
            index.write_bytes(original)

    def fill_event_ring(self) -> None:
        """Enche a lista de eventos (50 prévias de 512 B): o db_state.json passa de uns 6 KB para uns 40 KB e a
        escrita deixa de levar microssegundos, o que alarga a janela de corrida dos testes 15 e 16. Até 2026-12-09 cada
        evento guardava o corpo inteiro e 50 x 40 KB levavam o arquivo a mais de 2 MB; hoje o tamanho é limitado de
        propósito (test_17) e o mutante "grava no lugar, sem rename" continua sendo pego pelo test_15 (3 de 3 rodadas,
        medido na mesma data). O CRC enviado é o do banco, então nenhuma sincronização é disparada."""
        if self.stack.db_file.stat().st_size >= 30_000:
            return
        cfg = self.stack.db_cfg(UID1)
        for _ in range(50):
            resp = self.stack.webhook(UID1, cfg, [{"pad": "x" * 40000}])
            self.assertEqual(resp.status, 200, resp.text[:200])

    def sensor_limits(self, uid: str, slot: int) -> Any:
        db = json.loads(self.stack.db_file.read_text(encoding="utf-8"))
        row = next(r for r in db["simut_sensors"] if r["device_uid"] == uid and r["slot"] == slot)
        return row["limits"]["temp"]

    # -- defesas que já existiam (regressão) -----------------------------------------------------

    def test_calibration_block_visible_after_sync(self) -> None:
        stack = self.stack
        def sync(blocked: int) -> dict[str, Any]:
            resp = request(stack.sim_ports[0], "POST", f"/_sim/calib?slot=0&blocked={blocked}")
            self.assertEqual(resp.status, 200)
            self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1}/sync").status, 200)
            return dict(stack.device(UID1)["sensors"][0]["live"])

        try:
            live = sync(1)
            self.assertIs(live["calibrationBlocked"], True)
            self.assertEqual(live["tempVal"], "--")
        finally:
            restored = sync(0)
        self.assertIs(restored["calibrationBlocked"], False)
        self.assertIsInstance(restored["tempVal"], (int, float))

    def test_01_host_fora_da_lista_e_recusado(self) -> None:
        port = self.stack.lab_port
        for bad in ("evil.com", f"evil.com:{port}", f"127.0.0.1.evil.com:{port}", f"127.0.0.1:{port + 1}", "127.0.0.1"):
            with self.subTest(host=bad):
                resp = request(port, "GET", "/api/lab/health", host=bad)
                self.assertEqual(resp.status, 403, resp.text)
        for good in (f"127.0.0.1:{port}", f"localhost:{port}", f"LOCALHOST:{port}"):
            with self.subTest(host=good):
                self.assertEqual(request(port, "GET", "/api/lab/health", host=good).status, 200)
        # Dois Host (o ruim primeiro): o JDK ou o lab recusam; nunca pode ser atendido.
        data = f"GET /api/lab/health HTTP/1.1\r\nHost: evil.com\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
        self.assertIn(raw_http(port, data.encode()).status, (400, 403))

    def test_02_origin_e_x_requested_with_nas_rotas_mutaveis(self) -> None:
        sync = f"/api/lab/devices/{UID2}/sync"
        port = self.stack.lab_port
        for origin in ("http://evil.example", "null", f"http://127.0.0.1:{port}.evil.com", f"https://127.0.0.1:{port}"):
            with self.subTest(origin=origin):
                self.assertEqual(self.stack.api("POST", sync, headers={"Origin": origin}).status, 403)
        self.assertEqual(self.stack.api("POST", sync, headers={"Origin": f"http://localhost:{port}"}).status, 200)
        no_csrf = request(port, "POST", sync, headers={"Content-Type": "application/json"}, body=b"{}")
        self.assertEqual(no_csrf.status, 403)
        self.assertEqual(no_csrf.json()["type"], "CsrfBlocked")
        self.assertEqual(request(port, "DELETE", f"/api/lab/devices/{UID2}/users/9").status, 403)
        # O VALOR do cabeçalho conta, não só a presença: o painel manda exatamente `SimutLab`. `XMLHttpRequest` é o que
        # bibliotecas genéricas mandam sem saber deste lab; quem só conferisse "o cabeçalho existe" aceitaria os três.
        for wrong in ("XMLHttpRequest", "simutlab", "SimutLabX", ""):
            for method, path, body in (("POST", sync, b"{}"), ("DELETE", f"/api/lab/devices/{UID2}/users/9", b"")):
                with self.subTest(x_requested_with=wrong, metodo=method):
                    resp = request(port, method, path, body=body,
                                   headers={"X-Requested-With": wrong, "Content-Type": "application/json"})  # fmt: skip
                    self.assertEqual(resp.status, 403, resp.text[:200])
                    self.assertEqual(resp.json()["type"], "CsrfBlocked")

    def test_03_corpo_acima_de_64_kib_retorna_413(self) -> None:
        hdrs = {"Content-Type": "application/json", "X-SIMUT-Uid": UID2, "X-SIMUT-Cfg": self.stack.db_cfg(UID2)}
        for size, expected in ((65536, 200), (65537, 413)):
            body = b"[" + b"1," * ((size - 3) // 2) + b"1]"
            body += b" " * (size - len(body))
            self.assertEqual(len(body), size)
            with self.subTest(size=size):
                resp = request(self.stack.lab_port, "POST", "/webhook/simut", headers=hdrs, body=body)
                self.assertEqual(resp.status, expected, resp.text[:200])

    # -- item 5: Content-Type exato ----------------------------------------------------------------

    def test_04_content_type_exige_application_json_exato(self) -> None:
        sync = f"/api/lab/devices/{UID2}/sync"
        cases = {
            "application/json": 200,
            "application/json; charset=utf-8": 200,
            'application/json; charset="UTF-8"': 200,
            "APPLICATION/JSON": 200,
            "application/json ;charset=utf-8": 200,
            "application/json; charset=iso-8859-1": 415,
            "application/json; charset=x": 415,
            "application/jsonx": 415,
            "application/json-patch+json": 415,
            "application/jsonp": 415,
            "text/plain": 415,
        }
        for content_type, expected in cases.items():
            with self.subTest(content_type=content_type):
                resp = self.stack.api("POST", sync, {}, headers={"Content-Type": content_type})
                self.assertEqual(resp.status, expected, resp.text[:200])
        # O Content-Type só se confere em POST. DELETE não tem corpo legítimo e o lab nem o lê, então um DELETE com
        # corpo text/plain tem a mesma resposta que um sem corpo (o README diz isso; aqui fica provado).
        gone = f"/api/lab/devices/{UID2}/users/999999"
        plain = self.stack.api("DELETE", gone)
        with_body = request(self.stack.lab_port, "DELETE", gone, body=b"x=1",
                            headers={"X-Requested-With": "SimutLab", "Content-Type": "text/plain"})  # fmt: skip
        self.assertNotEqual(with_body.status, 415, with_body.text[:200])
        self.assertEqual((with_body.status, with_body.json()["type"]), (plain.status, plain.json()["type"]))

        # Bytes inválidos em UTF-8 no corpo devem retornar 400 e não gravar U+FFFD no aparelho.
        before_name = self.stack.device(UID1)["sensors"][0]["name"]
        bad_utf8 = request(
            self.stack.lab_port,
            "POST",
            f"/api/lab/devices/{UID1}/sensors/0/rename",
            headers={"X-Requested-With": "SimutLab", "Content-Type": "application/json"},
            body=b'{"name":"C\xe2mara"}',
        )
        self.assertEqual(bad_utf8.status, 400, bad_utf8.text)
        self.assertEqual(self.stack.device(UID1)["sensors"][0]["name"], before_name)

    # -- item 2: JSON profundo --------------------------------------------------------------------

    def test_05_json_aninhado_demais_retorna_400_e_o_lab_continua_de_pe(self) -> None:
        deep = b"[" * 32000 + b"]" * 32000  # 64 000 B: cabe no limite de 64 KiB e estoura a pilha do parser
        rename = f"/api/lab/devices/{UID1}/sensors/0/rename"
        resp = self.stack.api("POST", rename, headers={"Content-Type": "application/json"})
        self.assertEqual(resp.status, 400)  # controle: sem corpo é 400 pelo campo ausente, não por travar
        resp = request(
            self.stack.lab_port, "POST", rename, body=deep,
            headers={"X-Requested-With": "SimutLab", "Content-Type": "application/json"},
        )  # fmt: skip
        self.assertEqual(resp.status, 400, resp.text[:200])
        hook = {"Content-Type": "application/json", "X-SIMUT-Uid": UID2, "X-SIMUT-Cfg": self.stack.db_cfg(UID2)}
        resp = request(self.stack.lab_port, "POST", "/webhook/simut", headers=hook, body=deep)
        self.assertEqual(resp.status, 400, resp.text[:200])
        # Fronteira: 64 níveis passam, 65 não.
        ok64 = request(self.stack.lab_port, "POST", "/webhook/simut", headers=hook, body=b"[" * 64 + b"]" * 64)
        self.assertEqual(ok64.status, 200, ok64.text[:200])
        bad65 = request(self.stack.lab_port, "POST", "/webhook/simut", headers=hook, body=b"[" * 65 + b"]" * 65)
        self.assertEqual(bad65.status, 400, bad65.text[:200])
        self.assertEqual(request(self.stack.lab_port, "GET", "/api/lab/health").status, 200)
        self.assertNotIn("StackOverflowError", self.stack.lab_log)

    # -- item 6: HEAD e cabeçalhos de segurança --------------------------------------------------

    def test_06_head_na_raiz_e_cabecalhos_de_seguranca(self) -> None:
        port = self.stack.lab_port
        get = request(port, "GET", "/")
        head = request(port, "HEAD", "/")
        self.assertEqual((get.status, head.status), (200, 200), head.head)
        self.assertEqual(head.body, b"")
        self.assertEqual(head.headers["content-length"], str(len(get.body)))
        responses = {
            "GET /": get,
            "HEAD /": head,
            "GET /api/lab/health": request(port, "GET", "/api/lab/health"),
            "GET rota inexistente": request(port, "GET", "/nao-existe"),
            "POST sem CSRF": request(port, "POST", f"/api/lab/devices/{UID2}/sync"),
            "OPTIONS": request(port, "OPTIONS", "/api/lab/health"),
        }
        for label, resp in responses.items():
            with self.subTest(resposta=label):
                for name, value in SECURITY_HEADERS.items():
                    self.assertEqual(resp.headers.get(name), value, resp.head)
                csp = csp_directives(resp.headers.get("content-security-policy", ""))
                self.assertEqual(csp.get("default-src"), ["'none'"], resp.head)
                self.assertEqual(csp.get("frame-ancestors"), ["'none'"], resp.head)
        self.assertNotIn("stream closed", self.stack.lab_log)

    def test_07_csp_estrita_quando_a_pagina_nao_usa_handlers_nem_style_inline(self) -> None:
        script = "document.title = 'ok';\r\nconsole.log(1);"
        style = "b{color:red}\r\ni{color:blue}"
        page = f"<!doctype html><html><head><style>{style}</style></head><body><script>{script}</script></body></html>"
        with self.page(page):
            csp = csp_directives(request(self.stack.lab_port, "GET", "/").headers["content-security-policy"])
        self.assertEqual(csp["script-src"], [csp_hash(script)])
        self.assertEqual(csp["style-src"], [csp_hash(style)])
        self.assertEqual(csp["default-src"], ["'none'"])
        self.assertEqual(csp["connect-src"], ["'self'"])
        self.assertEqual(csp["font-src"], ["data:"])
        self.assertEqual(csp["base-uri"], ["'none'"])
        self.assertEqual(csp["form-action"], ["'none'"])
        self.assertEqual(csp["frame-ancestors"], ["'none'"])
        self.assertTrue(all("'unsafe-eval'" not in sources for sources in csp.values()))

    def test_08_csp_relaxa_so_o_que_a_pagina_usa_de_inline(self) -> None:
        script = "function go() {}"
        style = "b{color:red}"
        cases = {
            # rótulo: (página, script-src relaxado?, style-src relaxado?)
            "handler no HTML": (f'<button onclick="go()">x</button><style>{style}</style><script>{script}</script>', True, False),
            "handler montado em JS": (f"<style>{style}</style><script>box.innerHTML = `<i onmouseover=\"go()\">`;</script>", True, False),
            "style= no HTML": (f'<div style="color:red">x</div><style>{style}</style><script>{script}</script>', False, True),
            "setAttribute de style em JS": (f"<style>{style}</style><script>{script}\nel.setAttribute('style', 'x');</script>", False, True),
            # `.cssText` é bloqueado pela CSP de estilo como o atributo style=: sem este caso, tirar `.cssText` do padrão
            # do servidor não quebrava nenhum teste (mutante que sobreviveu na revisão de 2026-12-09).
            "cssText em JS": (f"<style>{style}</style><script>{script}\nbox.style.cssText = 'color:red';</script>", False, True),
        }
        for label, (page, relax_script, relax_style) in cases.items():
            with self.subTest(caso=label), self.page(page):
                csp = csp_directives(request(self.stack.lab_port, "GET", "/").headers["content-security-policy"])
                blocks = inline_blocks(page)
                self.assertEqual(csp["script-src"], ["'unsafe-inline'"] if relax_script else [csp_hash(t) for t in blocks.scripts])
                self.assertEqual(csp["style-src"], ["'unsafe-inline'"] if relax_style else [csp_hash(t) for t in blocks.styles])
                self.assertEqual(csp["default-src"], ["'none'"])
                self.assertEqual(csp["connect-src"], ["'self'"])

    def test_09_a_pagina_real_do_lab_e_servida_com_csp_estrita_que_cobre_os_blocos_dela(self) -> None:
        resp = request(self.stack.lab_port, "GET", "/")
        self.assertEqual(resp.status, 200)
        blocks = inline_blocks(resp.text)
        # A página não pode depender de 'unsafe-inline': sem handlers on*= e sem atributos style=.
        self.assertEqual((blocks.handler_attributes, blocks.style_attributes), ([], []), "a página voltou a usar inline")
        csp = csp_directives(resp.headers["content-security-policy"])
        # Os hashes vêm do analisador do teste (html.parser), não das regex do servidor, e na ordem do documento.
        self.assertEqual(csp["script-src"], [csp_hash(t) for t in blocks.scripts] or ["'none'"])
        self.assertEqual(csp["style-src"], [csp_hash(t) for t in blocks.styles] or ["'none'"])
        self.assertIn("data:", csp["font-src"])  # a fonte vai embutida como data:font/woff2
        self.assertEqual(csp["default-src"], ["'none'"])
        self.assertEqual(csp["connect-src"], ["'self'"])
        self.assertEqual(csp["frame-ancestors"], ["'none'"])
        self.assertTrue(all("'unsafe-inline'" not in v and "'unsafe-eval'" not in v for v in csp.values()))
        self.assertEqual(resp.headers["content-type"], "text/html; charset=utf-8")

    # -- item 7: portas vêm do ambiente ----------------------------------------------------------

    def test_10_portas_dos_simuladores_vem_do_ambiente(self) -> None:
        devices = self.stack.overview()["devices"]
        self.assertEqual([d["port"] for d in devices], self.stack.sim_ports)
        for dev in devices:
            self.assertIsNotNone(dev["status"], f"o lab não alcançou {dev['uid']} em {dev['port']}")

    # -- item 3: webhook ------------------------------------------------------------------------

    def test_11_webhook_com_origin_e_recusado_e_nada_e_gravado(self) -> None:
        stack = self.stack
        cfg = stack.db_cfg(UID2)
        events_before = len(stack.overview()["webhookEvents"])
        traces_before = len(stack.traces())
        db_before = stack.db_file.read_bytes()
        forged = "DEADBEEF"  # CRC diferente do banco: se o webhook fosse aceito, dispararia sync completa
        for origin in ("http://evil.example", "null", f"http://127.0.0.1:{stack.lab_port}"):
            with self.subTest(origin=origin):
                resp = stack.webhook(
                    UID2, forged, [{"alarm": "<img src=x onerror=alert(1)>"}],
                    headers={"Origin": origin, "Content-Type": "text/plain"},
                )  # fmt: skip
                self.assertEqual(resp.status, 403, resp.text)
        time.sleep(0.3)  # janela para uma sync indevida aparecer; a resposta 403 já é a prova principal
        self.assertEqual(len(stack.overview()["webhookEvents"]), events_before)
        self.assertEqual(len(stack.traces()), traces_before)
        self.assertEqual(stack.db_file.read_bytes(), db_before)
        self.assertNotIn("onerror", stack.db_file.read_text(encoding="utf-8"))
        # Controle negativo: o mesmo webhook, sem Origin (como o firmware manda), é aceito.
        resp = stack.webhook(UID2, cfg, [{"alarm": "alarm_on"}])
        self.assertEqual(resp.status, 200, resp.text)
        self.assertEqual(len(stack.overview()["webhookEvents"]), events_before + 1)

    def test_12_webhook_sem_uid_ou_de_aparelho_desconhecido_nao_regrava_o_banco(self) -> None:
        stack = self.stack
        before = stack.db_file.stat()
        events_before = len(stack.overview()["webhookEvents"])
        for label, uid, expected in (("sem uid", None, 400), ("uid desconhecido", "SIMU999999999999", 404)):
            with self.subTest(caso=label):
                resp = stack.webhook(uid, "AAAA0001", [{"alarm": "alarm_on"}])
                self.assertEqual(resp.status, expected, resp.text)
        after = stack.db_file.stat()
        # Gravar no lugar muda o mtime; gravar por rename troca o inode. Nenhum dos dois pode mudar.
        self.assertEqual((after.st_ino, after.st_mtime_ns, after.st_size), (before.st_ino, before.st_mtime_ns, before.st_size))
        self.assertEqual(len(stack.overview()["webhookEvents"]), events_before)

    def test_13_webhook_valido_entra_no_overview_e_no_arquivo_do_banco(self) -> None:
        stack = self.stack
        marker = f"alarm-{time.monotonic_ns()}"
        resp = stack.webhook(UID2, stack.db_cfg(UID2), [{"alarm": marker}])
        self.assertEqual(resp.status, 200, resp.text)
        self.assertFalse(resp.json()["syncTriggered"])
        self.assertIn(marker, json.dumps(stack.overview()["webhookEvents"][0]))
        # O arquivo é o "banco": o evento aceito tem de estar nele, não só na memória.
        self.assertIn(marker, stack.db_file.read_text(encoding="utf-8"))

    def test_13b_webhook_com_surrogate_isolado_retorna_400_e_preserva_o_banco(self) -> None:
        stack = self.stack
        cfg = stack.db_cfg(UID2)
        for bad_raw in ('[{"msg":"\\ud800"}]', '[{"msg":"\\udc00"}]', '[{"msg":"\\ud800a"}]'):
            resp = request(
                stack.lab_port,
                "POST",
                "/webhook/simut",
                headers={
                    "Content-Type": "application/json",
                    "X-SIMUT-Uid": UID2,
                    "X-SIMUT-Cfg": cfg,
                },
                body=bad_raw.encode("utf-8"),
            )
            self.assertEqual(resp.status, 400, f"{bad_raw}: {resp.status} {resp.text}")
        # db_state.json continua íntegro para os pedidos seguintes.
        sync_resp = stack.api("POST", f"/api/lab/devices/{UID2}/sync")
        self.assertEqual(sync_resp.status, 200, sync_resp.text)

        # Par substituto válido continua aceito.
        ok_resp = request(
            stack.lab_port,
            "POST",
            "/webhook/simut",
            headers={
                "Content-Type": "application/json",
                "X-SIMUT-Uid": UID2,
                "X-SIMUT-Cfg": cfg,
            },
            body=b'[{"msg":"\\ud83d\\ude00"}]',
        )
        self.assertEqual(ok_resp.status, 200, ok_resp.text)

    def test_14_webhook_forjado_respeita_o_cooldown_do_registry(self) -> None:
        stack = self.stack

        def equalizations() -> int:
            return sum(1 for t in stack.traces() if t["sdkMethod"].startswith(f"syncIfConfigChangedAsync({UID2})"))

        def cooldown_notices() -> list[dict[str, Any]]:
            """Avisos do trace sobre uma equalização suprimida pelo cooldown (só os deste CRC forjado)."""
            return [t for t in stack.traces()
                    if t["sdkMethod"].startswith("registry.setSyncCooldown") and "cfg=DEADBEEF" in t["summary"]]  # fmt: skip

        first = stack.webhook(UID2, "DEADBEEF")
        self.assertEqual(first.status, 200, first.text)
        self.assertTrue(first.json()["syncTriggered"])
        wait_for(lambda: equalizations() >= 1, "a primeira equalização terminar", timeout=10)
        self.assertEqual(cooldown_notices(), [], "a sync que RODOU não pode ser descrita como suprimida")
        time.sleep(0.05)  # o registry grava o instante do cooldown logo depois do callback
        second = stack.webhook(UID2, "DEADBEEF")
        self.assertEqual(second.status, 200, second.text)
        self.assertFalse(second.json()["syncTriggered"], "o cooldown do registry deveria suprimir a segunda sync")
        time.sleep(0.4)  # ausência só se prova observando: a sync indevida levaria poucas dezenas de ms
        self.assertEqual(equalizations(), 1)
        # O trace explica o porquê: sem este aviso o operador veria um webhook aceito e um banco parado, sem causa.
        # O aviso é escrito antes de a resposta sair (o future suprimido já nasce completo), então não precisa de espera.
        notices = cooldown_notices()
        self.assertEqual(len(notices), 1, notices)
        self.assertTrue(notices[0]["ok"], "suprimir pelo cooldown é o comportamento esperado, não uma falha")
        self.assertIn("suprimida pelo cooldown", notices[0]["summary"])
        self.assertIn(UID2, notices[0]["summary"])
        self.assertIn(f"banco em cfg={stack.db_cfg(UID2)}", notices[0]["summary"])
        self.assertIn("1000 ms", notices[0]["sdkMethod"])
        # Controle negativo: um webhook com o CRC que o banco já tem não roda sync, mas NÃO é cooldown: sem aviso novo.
        # (O trace guarda só 80 entradas e as novas entram na frente: compara-se o aviso mais novo, não a contagem.)
        def newest_cooldown_notice() -> dict[str, Any]:
            return next(t for t in stack.traces() if t["sdkMethod"].startswith("registry.setSyncCooldown"))

        before_same = newest_cooldown_notice()
        same = stack.webhook(UID2, stack.db_cfg(UID2))
        self.assertEqual((same.status, same.json()["syncTriggered"]), (200, False), same.text)
        self.assertEqual(newest_cooldown_notice(), before_same, "o aviso de cooldown apareceu para um webhook sem CRC novo")

    # -- itens 4 e 10: gravação do banco ---------------------------------------------------------

    def test_15_db_state_json_e_sempre_json_valido_sob_escrita_concorrente(self) -> None:
        stack = self.stack
        self.fill_event_ring()
        stop = threading.Event()
        problems: list[str] = []
        counters = {"leituras": 0, "escritas": 0}
        guard = threading.Lock()

        def reader() -> None:
            while not stop.is_set():
                try:
                    data = stack.db_file.read_bytes()
                except FileNotFoundError:
                    problems.append("arquivo ausente durante a troca")
                    continue
                with guard:
                    counters["leituras"] += 1
                if not data:
                    problems.append("arquivo vazio (truncado no lugar)")
                    continue
                try:
                    json.loads(data)
                except ValueError as exc:
                    problems.append(f"JSON inválido com {len(data)} B: {exc}")

        def writer(uid: str) -> None:
            while not stop.is_set():
                resp = stack.api("POST", f"/api/lab/devices/{uid}/sync")
                if resp.status != 200:
                    problems.append(f"sync {uid} retornou {resp.status}")
                with guard:
                    counters["escritas"] += 1

        cfg = stack.db_cfg(UID1)  # nenhum teste mexe no CRC aqui: os webhooks só mudam a lista de eventos

        def hook_writer(tag: int) -> None:
            n = 0
            while not stop.is_set():
                n += 1
                resp = stack.webhook(UID1, cfg, [{"hook": f"{tag}-{n}"}])
                if resp.status != 200:
                    problems.append(f"webhook retornou {resp.status}")
                with guard:
                    counters["escritas"] += 1

        threads = [threading.Thread(target=reader) for _ in range(2)]
        threads += [threading.Thread(target=writer, args=(uid,)) for uid in (UID1, UID1, UID2, UID2)]
        threads += [threading.Thread(target=hook_writer, args=(tag,)) for tag in (1, 2)]  # eventos e snapshots disputam o arquivo
        for t in threads:
            t.start()
        time.sleep(2.5)
        stop.set()
        for t in threads:
            t.join(30)
        self.assertGreater(counters["escritas"], 10, "o teste não gerou escritas suficientes para provar algo")
        self.assertGreater(counters["leituras"], 50, "o leitor quase não rodou")
        self.assertEqual(problems[:5], [], f"{len(problems)} leituras inválidas em {counters['leituras']}")
        # Com tudo parado, o arquivo mostra o MESMO estado que está em memória: gravações juntadas (várias mudanças numa
        # só gravação) não podem deixar o arquivo atrás do que as respostas já prometeram.
        db = json.loads(stack.db_file.read_text(encoding="utf-8"))
        self.assertEqual(db["webhook_events"], stack.overview()["webhookEvents"])
        for row in db["simut_devices"]:
            self.assertEqual(row["cfg_crc"], stack.db_cfg(row["uid"]))

    def test_16_guarda_alteracoes_concorrentes_deixam_o_banco_igual_ao_aparelho(self) -> None:
        """GUARDA DE REGRESSÃO, não prova do item 10: contra o código antigo este teste também passa (medido em
        2026-12-09: 0 de 24 rodadas com 10 threads, 40 threads e 40 threads com a CPU disputada), porque a janela
        entre ler o snapshot e gravá-lo é de microssegundos. A prova que morde está na sonda Java
        (`persistSnapshot` descartando o snapshot lido antes do gravado). Aqui se confere o que a trava por
        aparelho não pode quebrar: todos os pedidos concorrentes terminam em 200 (sem deadlock) e o banco fica
        igual ao aparelho."""
        stack = self.stack
        self.fill_event_ring()  # escritas longas: os manipuladores se enfileiram e a ordem de gravação embaralha
        for rnd in range(3):
            results: list[tuple[int, str]] = []

            def worker(i: int, rnd: int = rnd, results: list[tuple[int, str]] = results) -> None:
                lo, hi = 1.0 + 0.1 * (rnd * 10 + i), 20.0 + 0.1 * (rnd * 10 + i)
                resp = stack.api("POST", f"/api/lab/devices/{UID1}/sensors/0/alarms", {"tempMin": lo, "tempMax": hi})
                results.append((resp.status, resp.text[:200]))

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
            for t in threads:
                t.start()
                time.sleep(0.01)  # largada escalonada: leituras e alterações se intercalam e os pedidos se enfileiram na gravação
            for t in threads:
                t.join(60)
            self.assertEqual([r for r in results if r[0] != 200], [], "alguma alteração concorrente falhou")
            self.assertEqual(len(results), 10)
            in_db = self.sensor_limits(UID1, 0)
            self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1}/sync").status, 200)
            on_device = self.sensor_limits(UID1, 0)  # leitura nova do aparelho, gravada pela sync
            self.assertEqual(in_db, on_device, f"rodada {rnd}: o banco ficou com um snapshot mais antigo que o aparelho")

    def test_17_webhooks_grandes_guardam_so_uma_previa_e_nao_inflam_o_banco(self) -> None:
        """60 webhooks de ~63 KB (perto do máximo aceito, 64 KiB). Medido em 2026-12-09 no código anterior, com 60 POSTs
        de 64 003 B: db_state.json de 17,6 MB, overview de 6,4 MB e 51 ms por POST (mediana), porque cada evento
        guardava o corpo inteiro e cada POST regravava o arquivo todo. Agora cada evento guarda uma prévia de 512 B e a
        lista tem no máximo 50 eventos: o arquivo e o overview ficam do tamanho de 50 prévias, não de 50 corpos
        (medido na mesma data: 41 524 B no arquivo, cerca de 88 KB no overview, 3 ms por POST). Os limites abaixo são
        a marca d'água dessa medida; se o formato do evento encolher, eles descem na mesma mudança."""
        stack = self.stack
        cfg = stack.db_cfg(UID1)  # igual ao do banco: nenhum webhook dispara sync, só a lista de eventos muda
        sent = 60  # mais que o limite de 50: a fila também precisa descartar os mais antigos

        def mentions(value: Any, marker: str) -> None:
            text = json.dumps(value)  # a mensagem mostra só o começo: o valor pode ter 60 KB
            self.assertTrue(marker in text, f"{marker!r} não aparece em {text[:160]!r}...")

        for i in range(sent):
            resp = stack.webhook(UID1, cfg, [{"marker": f"vol-{i:02d}"}] + [1] * 21000)
            self.assertEqual(resp.status, 200, resp.text[:200])
        events = stack.overview()["webhookEvents"]
        self.assertEqual(len(events), 50, "a lista de eventos tem limite")
        mentions(events[0]["events"], f"vol-{sent - 1:02d}")  # o mais novo vem primeiro
        mentions(events[-1]["events"], f"vol-{sent - 50:02d}")  # sobram os 50 mais novos
        for event in events:
            self.assertIsInstance(event["events"], str, "um corpo grande vira prévia (texto)")
            self.assertLessEqual(len(event["events"].encode("utf-8")), 512)
            self.assertIs(event["eventsTruncated"], True)
            self.assertGreater(event["payloadBytes"], 60000, "o tamanho original continua informado")
        db_size = stack.db_file.stat().st_size
        overview_size = len(request(stack.lab_port, "GET", "/api/lab/overview").body)
        self.assertLessEqual(db_size, 50_000, f"db_state.json com {db_size} B: os eventos voltaram a guardar o corpo inteiro?")
        self.assertLessEqual(overview_size, 105_000, f"overview com {overview_size} B")
        # O arquivo é o banco: o evento mais novo está nele, e a lista dele também respeita o limite.
        db = json.loads(stack.db_file.read_text(encoding="utf-8"))
        self.assertEqual(len(db["webhook_events"]), 50)
        mentions(db["webhook_events"][0]["events"], f"vol-{sent - 1:02d}")
        # Controle negativo: um evento pequeno (o caso real do firmware) fica como veio, sem virar prévia.
        small = f"small-{time.monotonic_ns()}"
        self.assertEqual(stack.webhook(UID1, cfg, [{"alarm": small}]).status, 200)
        newest = stack.overview()["webhookEvents"][0]
        self.assertEqual(newest["events"], [{"alarm": small}])
        self.assertNotIn("eventsTruncated", newest)

    # -- achado L1 da revisão seguinte: a gravação do banco que falha -------------------------------

    def db_failures(self, stack: Stack | None = None) -> list[dict[str, Any]]:
        """Entradas do trace em que a gravação do db_state.json falhou (a mais nova primeiro), no lab de `stack` (o da classe, se omitido)."""
        return [t for t in (stack or self.stack).traces() if t["direction"] == "Backend -> Banco" and not t["ok"]]

    def test_18_falha_ao_gravar_o_db_state_json_chega_a_resposta_e_ao_trace(self) -> None:
        """Achado L1. `writeDbFile` devolvia false e só escrevia no stderr, o `flushDbState` ignorava, o trace "Backend -> Banco"
        saía com ok=true e o webhook e o sync respondiam 200, contra o que o README promete ("o evento aceito já está no arquivo
        quando a resposta sai"). Agora a falha chega à resposta (500, dizendo o que houve e o que fazer) e ao trace (ok=false), e
        a gravação seguinte que der certo leva o estado mais novo, inclusive o do pedido que falhou. Dois jeitos de impedir a
        gravação: a pasta sem permissão de escrita (o caso do achado; root ignora a permissão, então ali a variante é pulada) e o
        nome temporário ocupado por uma pasta (falha para qualquer usuário)."""
        stack = self.stack
        data_dir = stack.db_file.parent
        cfg = stack.db_cfg(UID1)  # o CRC do banco: o webhook não dispara sync, só grava o evento
        for how in DB_BLOCKS:
            with self.subTest(bloqueio=how):
                if how == "permissao" and os.getuid() == 0:
                    self.skipTest("root grava em pasta sem permissão de escrita: a variante não provaria nada")
                marker = f"gravacao-{how}-{time.monotonic_ns()}"
                failures_before = self.db_failures()
                with db_write_blocked(data_dir, how):
                    answers = {
                        "webhook": stack.webhook(UID1, cfg, [{"alarm": marker}]),
                        "sync": stack.api("POST", f"/api/lab/devices/{UID1}/sync"),
                    }
                    for label, resp in answers.items():
                        self.assertEqual(resp.status, 500, f"{label}: {resp.text[:300]}")
                        error = resp.json()
                        self.assertEqual(error["type"], "DbStateWriteFailed", label)
                        self.assertIn("db_state.json", error["error"], label)
                        self.assertIn(str(data_dir), error["error"], f"{label}: a mensagem não diz em que pasta")
                        self.assertLess(len(error["error"]), 300, f"{label}: a mensagem deixou de ser curta")
                        if how == "permissao":
                            self.assertIn("permissão", error["error"], label)
                new = [t for t in self.db_failures() if t not in failures_before]
                self.assertGreaterEqual(len(new), 2, f"o trace não registrou as duas gravações que falharam: {new}")
                for entry in new:
                    self.assertIn("db_state.json", entry["summary"])
                # Controle: com a pasta de volta, o mesmo webhook e o mesmo sync respondem 200...
                control = stack.webhook(UID1, cfg, [{"alarm": f"{marker}-controle"}])
                self.assertEqual(control.status, 200, control.text[:300])
                self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1}/sync").status, 200)
                # ...e o arquivo traz o estado mais novo: o evento do webhook que levou 500 também está nele.
                saved = stack.db_file.read_text(encoding="utf-8")
                self.assertIn(marker, saved, "a gravação seguinte não levou o evento do pedido que falhou")
                self.assertIn(f"{marker}-controle", saved)

    def test_18b_criar_usuario_e_redefinir_senha_sem_gravar_o_banco_dizem_que_a_senha_nao_e_mostrada(self) -> None:
        """Achado L1, as duas rotas que devolvem uma senha temporária. O aparelho a mostra uma única vez e ela só viaja na resposta:
        se o banco não grava, o pedido responde 500 e a senha se perde. A mensagem não pode calar isso: diz que a conta foi criada (ou
        a senha redefinida) no aparelho, que o db_state.json não foi gravado e por quê, que por isso a senha temporária não é mostrada
        e o que fazer (liberar a pasta e redefinir a senha dessa conta). A senha não vai para o corpo do erro, nem para o trace, nem
        para o log: o corpo só tem `error` e `type`, e nenhum desses textos tem 8 caracteres seguidos do alfabeto das senhas do
        aparelho (o simulador). Os controles, com a pasta liberada, devolvem a senha, inclusive o redefinir que a mensagem manda fazer."""
        stack = self.stack
        data_dir = stack.db_file.parent
        base = f"/api/lab/devices/{UID2}"
        password = re.compile(f"[{simulator_temp_password_alphabet()}]{{8}}")

        def user_id(name: str) -> int:
            return next(int(u["id"]) for u in stack.device(UID2)["users"] if u["name"] == name)

        def without_dir(text: str) -> str:
            return text.replace(str(data_dir), "")  # o caminho da pasta de teste tem letras e números: não é senha

        def issued(resp: Resp, label: str) -> None:
            self.assertEqual(resp.status, 200, f"{label}: {resp.text[:300]}")
            self.assertRegex(resp.json()["temporaryPassword"], f"^{password.pattern}$", f"{label}: o controle não trouxe uma senha de verdade")

        names = ["l1alvo"]
        issued(stack.api("POST", f"{base}/users", {"name": "l1alvo", "perms": 7168}), "controle: criar com a pasta liberada")
        target = user_id("l1alvo")
        issued(stack.api("POST", f"{base}/users/{target}/reset"), "controle: redefinir com a pasta liberada")
        try:
            for how in DB_BLOCKS:
                with self.subTest(bloqueio=how):
                    if how == "permissao" and os.getuid() == 0:
                        self.skipTest("root grava em pasta sem permissão de escrita: a variante não provaria nada")
                    name = "l1s" + ("perm" if how == "permissao" else "tmp")  # um nome de conta tem até 15 bytes
                    names.append(name)
                    failures_before, log_before = self.db_failures(), len(stack.lab_log)
                    with db_write_blocked(data_dir, how):
                        answers = (
                            ("criar usuário", stack.api("POST", f"{base}/users", {"name": name, "perms": 7168}), f"O usuário '{name}' foi criado no aparelho"),
                            ("redefinir senha", stack.api("POST", f"{base}/users/{target}/reset"), "A senha de 'l1alvo' foi redefinida no aparelho"),
                        )  # fmt: skip
                    for label, resp, done in answers:
                        self.assertEqual(resp.status, 500, f"{label}: {resp.text[:300]}")
                        body = resp.json()
                        self.assertEqual(sorted(body), ["error", "type"], f"{label}: o corpo do erro tem outro campo (a senha?)")
                        self.assertEqual(body["type"], "DbStateWriteFailed", label)
                        error = body["error"]
                        for needle in (done, ", mas o db_state.json não foi gravado: ", str(data_dir), "a senha temporária não é mostrada", "redefina a senha dessa conta"):
                            self.assertIn(needle, error, label)
                        if how == "permissao":
                            self.assertIn("permissão de escrita", error, label)
                        self.assertIsNone(password.search(without_dir(error)), f"{label}: a mensagem traz algo com cara de senha temporária: {error}")
                    new = [t for t in self.db_failures() if t not in failures_before]
                    self.assertGreaterEqual(len(new), 2, f"o trace não registrou as duas gravações que falharam: {new}")
                    for entry in new:
                        self.assertIsNone(password.search(without_dir(entry["summary"])), f"o trace traz algo com cara de senha: {entry['summary']}")
                    self.assertIsNone(password.search(without_dir(stack.lab_log[log_before:])), "o log traz algo com cara de senha temporária")
                    # A conta existe no aparelho, e liberada a pasta, redefinir a senha dela (o que a mensagem manda fazer) devolve a senha.
                    issued(stack.api("POST", f"{base}/users/{user_id(name)}/reset"), f"controle depois de liberar a pasta ({how})")
        finally:
            for name in names:
                with contextlib.suppress(StopIteration):
                    stack.api("DELETE", f"{base}/users/{user_id(name)}")

    @contextlib.contextmanager
    def stack_without_webhook(self, name: str) -> Iterator[Stack]:
        """Uma pilha só deste teste (2 simuladores e 1 lab, com portas e pasta de dados próprias), derrubada na saída. Os simuladores sobem
        SEM `--webhook-url`: o que o aparelho muda no painel dele o lab só fica sabendo pelo webhook que o teste mandar. Na pilha
        compartilhada o simulador manda o dele sozinho, com a pasta ainda liberada, e a diferença de cfg que o teste precisa já teria
        sumido (o mesmo motivo do simulador sem webhook do `job_nosnap`)."""
        workdir = self.stack.workdir / name
        workdir.mkdir()
        own = Stack(workdir)
        try:
            own.start(webhooks=False)
            yield own
        finally:
            own.stop()

    def test_18c_webhook_com_cfg_novo_equaliza_mesmo_quando_o_db_state_json_nao_grava(self) -> None:
        """Regressão do commit c7fb0f7 (achado L1). A falha de gravação passou a subir como `DbStateWriteException` de dentro do
        `flushDbState`, e o `handleWebhook` a deixava subir ANTES do trace do webhook e da sync: com o `db_state.json` sem poder ser
        gravado, um webhook com `X-SIMUT-Cfg` diferente do cfg conhecido respondia 500 e não equalizava, e a memória e o painel ficavam
        no cfg antigo até outro webhook ou um "Sincronizar". Agora o webhook guarda a falha, faz o trace, dispara a sync (com o carimbo
        de ordem de antes) e só então responde 500. A sync grava o snapshot novo na memória antes do arquivo: como a pasta segue
        bloqueada, o trace dela diz que quem ficou para trás é o arquivo (e não "o banco continua em cfg=<antigo>"), com o motivo.
        O aparelho muda o cfg direto no simulador, numa pilha em que o simulador não manda webhook (ver `stack_without_webhook`), e o
        webhook com o cfg novo é o que o teste manda. Duas variantes de bloqueio (o `permissao` é pulado para root), um controle antes
        (com a pasta liberada: 200, equaliza e grava) e, depois de liberar a pasta, a conferência de que o arquivo recebe o que ficou
        só na memória."""
        cooldown_s = lab_webhook_cooldown_s() + 0.3  # o registry carimba o fim da sync um pouco depois de o teste vê-la
        devices = ((UID1, 0), (UID2, 1))  # (uid, índice do simulador)
        synced_at: dict[str, float] = {}
        edits = 0
        with self.stack_without_webhook("webhook-db") as own:
            data_dir = own.db_file.parent

            def device_edit(uid: str, index: int) -> str:
                """O painel do aparelho muda o limite de temperatura do slot 0: devolve o cfg novo do aparelho, que o lab ainda não sabe."""
                nonlocal edits
                edits += 1
                resp = request(
                    own.sim_ports[index], "POST", "/_sim/panel_edit", headers={"Content-Type": "application/json"},
                    body=json.dumps({"slot": 0, "temp": [0.5 + edits, 12.5 + edits], "user": "teste"}).encode(),
                )  # fmt: skip
                self.assertEqual(resp.status, 200, resp.text)
                cfg = str(resp.json()["cfg"])
                self.assertEqual(own.sim_state(index)["cfg"], cfg)
                self.assertNotEqual(own.db_cfg(uid), cfg, "pré-condição: o lab não pode saber do cfg novo antes do webhook")
                return cfg

            def saved_cfg(uid: str) -> str | None:
                """O cfg do aparelho como está no ARQUIVO (o overview mostra a memória do lab, que é outra coisa)."""
                db = json.loads(own.db_file.read_text(encoding="utf-8"))
                row = next((d for d in db["simut_devices"] if d["uid"] == uid), None)
                return None if row is None else str(row["cfg_crc"])

            def past_cooldown(uid: str) -> None:
                """O registry suprime a sync de um aparelho que equalizou há menos de 1 s (test_14): sem esperar, o teste mediria o cooldown e não a gravação."""
                time.sleep(max(0.0, synced_at.get(uid, 0.0) + cooldown_s - time.monotonic()))

            def blocked_variant(how: str, uid: str, index: int) -> None:
                past_cooldown(uid)
                new = device_edit(uid, index)
                marker = f"equaliza-{how}-{time.monotonic_ns()}"
                failures_before = self.db_failures(own)
                syncs_before = [t for t in own.traces() if t["sdkMethod"] == f"syncIfConfigChangedAsync({uid})"]
                with db_write_blocked(data_dir, how):
                    resp = own.webhook(uid, new, [{"alarm": marker}])
                    # A resposta segue sendo a falha de gravação (500, com a pasta na mensagem)...
                    self.assertEqual(resp.status, 500, resp.text[:300])
                    error = resp.json()
                    self.assertEqual(error["type"], "DbStateWriteFailed")
                    self.assertIn("db_state.json", error["error"])
                    self.assertIn(str(data_dir), error["error"], "a mensagem não diz em que pasta")
                    # ...mas a sync rodou: o lab passou ao cfg do aparelho (a memória e o painel), embora o arquivo não possa ser gravado.
                    wait_for(lambda: own.db_cfg(uid) == new, f"o lab equalizar {uid} para cfg={new} com a gravação falhando", timeout=10)
                    # O webhook entrou no trace, como entra quando a gravação dá certo, e a falha do arquivo também.
                    received = [t for t in own.traces()
                                if t["direction"] == "SIMUT -> Webhook" and f"Webhook recebido de {uid} com X-SIMUT-Cfg={new}" in t["summary"]]  # fmt: skip
                    self.assertEqual(len(received), 1, "o webhook que não gravou ficou fora do trace")
                    new_failures = [t for t in self.db_failures(own) if t not in failures_before]
                    self.assertTrue(any(t["sdkMethod"] == "/webhook/simut" for t in new_failures), f"a falha do webhook não foi para o trace: {new_failures}")
                    sync = wait_for(
                        lambda: next((t for t in own.traces()
                                      if t["sdkMethod"] == f"syncIfConfigChangedAsync({uid})" and t not in syncs_before), None),
                        "a sync disparada pelo webhook aparecer no trace", timeout=10,
                    )  # fmt: skip
                    synced_at[uid] = time.monotonic()
                    # O trace da sync diz o que aconteceu de verdade: a memória tem o cfg novo, o arquivo não foi gravado, e por quê.
                    summary = sync["summary"]
                    self.assertFalse(sync["ok"], summary)
                    for needle in ("db_state.json", str(data_dir), f"cfg={new}", "memória"):
                        self.assertIn(needle, summary)
                    if how == "permissao":
                        self.assertIn("permissão de escrita", summary)
                    self.assertNotIn("o banco continua em cfg=", summary, "a frase antiga diz que o cfg novo não chegou, e ele chegou")
                # Liberada a pasta, o que ficou só na memória entra no arquivo na próxima gravação que der certo (o mesmo cfg não
                # dispara sync: o lab já o tem).
                again = own.webhook(uid, new, [{"alarm": f"{marker}-liberada"}])
                self.assertEqual(again.status, 200, again.text[:300])
                self.assertFalse(again.json()["syncTriggered"], again.text)
                self.assertEqual(saved_cfg(uid), new)
                self.assertIn(marker, own.db_file.read_text(encoding="utf-8"), "o evento do webhook que levou 500 não chegou ao arquivo")

            # Controle: com a pasta liberada, o mesmo procedimento equaliza o lab e grava o arquivo. Sem ele, uma falha do arnês (o
            # simulador que não muda o cfg, o webhook que não chega) passaria por falha da correção.
            control_uid, control_index = devices[0]
            control_cfg = device_edit(control_uid, control_index)
            resp = own.webhook(control_uid, control_cfg, [{"alarm": "controle"}])
            self.assertEqual(resp.status, 200, resp.text[:300])
            self.assertTrue(resp.json()["syncTriggered"], resp.text)
            wait_for(lambda: own.db_cfg(control_uid) == control_cfg, f"o lab equalizar {control_uid} para cfg={control_cfg} (controle)", timeout=10)
            wait_for(lambda: saved_cfg(control_uid) == control_cfg, f"o arquivo ter cfg={control_cfg} (controle)", timeout=10)
            synced_at[control_uid] = time.monotonic()

            for position, how in enumerate(DB_BLOCKS):
                with self.subTest(bloqueio=how):
                    if how == "permissao" and os.getuid() == 0:
                        self.skipTest("root grava em pasta sem permissão de escrita: a variante não provaria nada")
                    variant_uid, variant_index = devices[(position + 1) % len(devices)]
                    blocked_variant(how, variant_uid, variant_index)

    def test_18d_panel_edit_nao_anuncia_o_banco_gravado_quando_o_db_state_json_nao_grava(self) -> None:
        """Achado da revisão do ramo, irmão da L1. O panel-edit mede a equalização pelo cfg na MEMÓRIA do lab e anunciava, com 200,
        "Equalização concluída: o banco passou de cfg=X para cfg=Y". A sync põe o snapshot novo na memória antes de gravar o arquivo:
        com o db_state.json sem poder ser gravado, o anúncio dizia que o banco mudou quando só a memória mudou. Agora, visto o cfg novo
        na memória, o panel-edit garante o arquivo e, se ele não gravar, responde 500 DbStateWriteFailed, como o webhook e o sync.
        Controle: com a pasta liberada, 200, crcChanged e o arquivo com o cfg do aparelho."""
        stack = self.stack
        data_dir = stack.db_file.parent
        cooldown_s = lab_webhook_cooldown_s() + 0.3  # a sync do webhook do aparelho é suprimida por 1 s depois da anterior (test_14)
        edits = 0

        def panel_edit() -> Resp:
            nonlocal edits
            edits += 1
            time.sleep(cooldown_s)
            return stack.api("POST", f"/api/lab/devices/{UID1}/sim/panel-edit",
                             {"slot": 0, "temp": [1.5 + edits, 13.5 + edits], "user": "display"})  # fmt: skip

        def saved_cfg() -> str | None:
            """O cfg do aparelho como está no ARQUIVO (o overview mostra a memória do lab, que é outra coisa)."""
            db = json.loads(stack.db_file.read_text(encoding="utf-8"))
            row = next((d for d in db["simut_devices"] if d["uid"] == UID1), None)
            return None if row is None else str(row["cfg_crc"])

        for how in DB_BLOCKS:
            with self.subTest(bloqueio=how):
                if how == "permissao" and os.getuid() == 0:
                    self.skipTest("root grava em pasta sem permissão de escrita: a variante não provaria nada")
                with db_write_blocked(data_dir, how):
                    resp = panel_edit()
                    self.assertEqual(resp.status, 500, f"o panel-edit anunciou o banco gravado sem o arquivo: {resp.text[:300]}")
                    error = resp.json()
                    self.assertEqual(error["type"], "DbStateWriteFailed")
                    self.assertIn("db_state.json", error["error"])
                    self.assertNotEqual(saved_cfg(), stack.sim_state(0)["cfg"], "pré-condição: o arquivo não podia ter o cfg novo")
        # Controle: com a pasta liberada, o mesmo experimento responde 200 e o arquivo traz o cfg do aparelho.
        resp = panel_edit()
        self.assertEqual(resp.status, 200, resp.text[:300])
        self.assertTrue(resp.json()["crcChanged"], resp.text[:300])
        self.assertEqual(saved_cfg(), stack.sim_state(0)["cfg"], "com a pasta liberada, o arquivo tem de trazer o cfg do aparelho")

    def test_19_lab_que_sobe_sem_poder_gravar_o_banco_diz_isso_e_nao_repete_a_leitura(self) -> None:
        """Achado L1, na partida. O startup lê cada aparelho (até 15 tentativas) e grava o snapshot: com a gravação falhando em
        silêncio ele anunciava "Carga inicial concluída". Agora o trace diz que o banco não foi gravado, e a leitura não se repete
        (ler o aparelho de novo não conserta a gravação): uma linha de falha no log por aparelho, não quinze. O aparelho foi lido,
        então o snapshot está na memória e o painel o mostra."""
        stack = self.stack
        baseline = [stack.sim_state(i)["sessions"] for i in (0, 1)]
        data_dir = stack.workdir / "data-lab-readonly"
        (data_dir / "db_state.json.tmp").mkdir(parents=True)  # o nome pelo qual o lab grava é uma pasta: falha para qualquer usuário
        admin = {"SIMUT_SERVICE_USER": "admin", "SIMUT_SERVICE_PASSWORD": SIM_ADMIN_PASSWORD}
        lab = stack.start_lab("lab-readonly", port=free_ports(1)[0], extra_env=admin)
        try:
            overview = request(lab.port, "GET", "/api/lab/overview").json()
            for device in overview["devices"]:
                self.assertIsNotNone(device["status"], f"o snapshot lido de {device['uid']} deveria estar na memória")
            startup = [t for t in overview["traceLog"] if t["sdkMethod"].startswith("fetchSnapshot(")]
            self.assertEqual(len(startup), 2, startup)
            for entry in startup:
                self.assertFalse(entry["ok"], entry)
                self.assertIn("db_state.json", entry["summary"])
                self.assertNotIn("Carga inicial concluída", entry["summary"])
            log = lab.log.read_text(encoding="utf-8", errors="replace")
            # ASCII de propósito: o stderr da JVM sai na codificação do ambiente (LANG=C troca o "ã" por "?").
            self.assertEqual(log.count("foi gravado"), 2, f"uma gravação que falha por aparelho; o startup repetiu a leitura?\n{log[-1500:]}")
        finally:
            terminate(lab.proc)  # o logout do admin nos aparelhos acontece no desligamento: o test_90 mede as sessões
            wait_for(lambda: [stack.sim_state(i)["sessions"] for i in (0, 1)] == baseline, "logout do lab-readonly", timeout=10)

    # -- item 8: respostas honestas dos experimentos -----------------------------------------------

    def test_20_panel_edit_informa_se_o_crc_do_banco_mudou(self) -> None:
        stack = self.stack
        before = stack.db_cfg(UID1)
        resp = stack.api("POST", f"/api/lab/devices/{UID1}/sim/panel-edit",
                         {"slot": 0, "temp": [3.5, 7.5], "maint": 120, "user": "display"})  # fmt: skip
        self.assertEqual(resp.status, 200, resp.text)
        out = resp.json()
        device_cfg = stack.sim_state(0)["cfg"]
        self.assertIsNot(out["crcChanged"], None)
        self.assertTrue(out["crcChanged"], out)
        self.assertEqual(out["equalizedCfg"], device_cfg)
        self.assertNotEqual(out["equalizedCfg"], before)
        trace = next(t for t in stack.traces() if t["sdkMethod"].startswith("syncIfConfigChangedAsync(" + UID1))
        self.assertIn(device_cfg, trace["summary"])

    def test_21_panel_edit_sem_mudanca_de_crc_diz_crc_changed_falso(self) -> None:
        stack = self.stack
        self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1}/sync").status, 200)  # banco == aparelho
        lim = self.sensor_limits(UID1, 0)
        before = stack.db_cfg(UID1)
        resp = stack.api("POST", f"/api/lab/devices/{UID1}/sim/panel-edit", {"slot": 0, "temp": lim, "user": "display"})
        self.assertEqual(resp.status, 200, resp.text)
        out = resp.json()
        self.assertIs(out["crcChanged"], False, out)
        self.assertEqual(out["equalizedCfg"], before)
        self.assertEqual(stack.sim_state(0)["cfg"], before)
        # Erro do simulador (slot inválido): continua sem equalização e o campo existe.
        bad = stack.api("POST", f"/api/lab/devices/{UID1}/sim/panel-edit", {"slot": 99})
        self.assertEqual(bad.status, 400, bad.text)

    def test_22_touch_test_so_afirma_o_503_quando_o_sdk_esperou(self) -> None:
        stack = self.stack
        resp = stack.api("POST", f"/api/lab/devices/{UID1}/sim/touch-test")
        self.assertEqual(resp.status, 200, resp.text)
        out = resp.json()
        self.assertIs(out["busyObserved"], True, out)
        self.assertGreaterEqual(out["elapsedMs"], 4000)
        sdk = next(t for t in stack.traces() if t["sdkMethod"].startswith("client.setAlarmEnabled"))
        self.assertIn("503", sdk["summary"])

    def test_23_restaurar_a_placa_volta_ao_estado_de_fabrica_e_ressincroniza_o_banco(self) -> None:
        """Experimento 3 (`sim/reset`): o simulador volta ao estado de fábrica e o banco acompanha. O aparelho 2 serve
        de cobaia (os testes de painel e de conta de serviço usam o 1), e o simulador derruba as sessões no reset: o
        SDK precisa entrar de novo sozinho para a ressincronização funcionar."""
        stack = self.stack
        base = f"/api/lab/devices/{UID2}"
        marker, temp_user = f"Reset-{time.monotonic_ns() % 100000}", f"reset{time.monotonic_ns() % 100000}"
        self.assertEqual(stack.api("POST", f"{base}/sensors/0/rename", {"name": marker}).status, 200)
        self.assertEqual(stack.api("POST", f"{base}/users", {"name": temp_user, "perms": 7168}).status, 200)
        changed_cfg = stack.sim_state(1)["cfg"]
        row = next(s for s in stack.device(UID2)["sensors"] if s["slot"] == 0)
        self.assertEqual(row["name"], marker, "pré-condição: a alteração chegou ao banco")
        self.assertIn(temp_user, [u["name"] for u in stack.device(UID2)["users"]])
        self.assertEqual(stack.db_cfg(UID2), changed_cfg)

        resp = stack.api("POST", f"{base}/sim/reset")
        self.assertEqual(resp.status, 200, resp.text)
        out = resp.json()
        factory_cfg = stack.sim_state(1)["cfg"]  # o simulador diz, ele mesmo, em que CRC ficou
        self.assertIs(out["ok"], True)
        self.assertEqual(out["cfgCrc"], factory_cfg)
        self.assertNotEqual(factory_cfg, changed_cfg, "o reset não mudou o CRC do aparelho")

        # O banco (overview e arquivo) acompanha o aparelho: sem o nome e o usuário criados antes do reset.
        device = stack.device(UID2)
        self.assertEqual(device["status"]["cfgCrc"], factory_cfg)
        self.assertNotEqual(next(s for s in device["sensors"] if s["slot"] == 0)["name"], marker)
        self.assertNotIn(temp_user, [u["name"] for u in device["users"]])
        db = json.loads(stack.db_file.read_text(encoding="utf-8"))
        self.assertEqual(next(r for r in db["simut_devices"] if r["uid"] == UID2)["cfg_crc"], factory_cfg)
        self.assertNotIn(marker, json.dumps(db["simut_sensors"]))
        self.assertNotIn(temp_user, json.dumps(db["simut_users"]))
        trace = next(t for t in stack.traces() if t["sdkMethod"] == "POST /_sim/reset")
        self.assertTrue(trace["ok"])
        self.assertIn(UID2, trace["summary"])

    def test_24_panel_edit_recusa_corpo_invalido_no_lab_sem_chamar_o_simulador(self) -> None:
        """O corpo do panel-edit passa pelo parser do lab e é reserializado antes de ir ao simulador. Repassar os bytes
        crus (mutante que sobreviveu na revisão de 2026-12-09) também dava 400 para um corpo inválido, vindo do
        simulador: o status não distingue. O que distingue é quem recusou: a resposta de erro do lab (`type`), nenhuma
        chamada ao simulador no trace e o CRC do aparelho intacto."""
        stack = self.stack
        url = f"/api/lab/devices/{UID1}/sim/panel-edit"
        hdrs = {"X-Requested-With": "SimutLab", "Content-Type": "application/json"}
        cfg_before = stack.sim_state(0)["cfg"]

        def simulator_calls() -> int:
            return sum(1 for t in stack.traces() if t["sdkMethod"] == "POST /_sim/panel_edit")

        calls_before = simulator_calls()
        cases = {
            "lista em vez de objeto": (b"[1, 2]", "objeto"),
            "JSON truncado": (b'{"slot": 0, "temp": [3', None),
            "texto solto": (b"slot=0", None),
            "aninhado além do limite": (b'{"a":' * 70 + b"1" + b"}" * 70, "profundidade"),
            "escape \\u inválido": (rb'{"user": "\u+041"}', "hexadecimais"),
        }
        for label, (body, needle) in cases.items():
            with self.subTest(caso=label):
                resp = request(stack.lab_port, "POST", url, headers=hdrs, body=body)
                self.assertEqual(resp.status, 400, resp.text[:300])
                self.assertEqual(resp.json()["type"], "IllegalArgumentException", "quem recusou foi o simulador, não o lab")
                if needle:
                    self.assertIn(needle, resp.json()["error"])
        self.assertEqual(simulator_calls(), calls_before, "um corpo inválido chegou ao simulador")
        self.assertEqual(stack.sim_state(0)["cfg"], cfg_before)

    # -- item 14: números e permissões ------------------------------------------------------------

    def test_30_perms_so_aceita_bits_conhecidos_e_numeros_finitos(self) -> None:
        stack = self.stack
        users = f"/api/lab/devices/{UID2}/users"
        # Texto não é número: "7168", "+1" e dígitos de outro alfabeto passavam pelo Integer.parseInt.
        bad_perms: list[Any] = [65535, 32768, -1, 4294967297, 1.5, "7168x", "7168", "+1", "\u0667\u0661\u0666\u0668"]
        for perms in bad_perms:
            with self.subTest(perms=perms):
                resp = stack.api("POST", users, {"name": "labtest", "perms": perms})
                self.assertEqual(resp.status, 400, resp.text[:200])
        raw = b'{"name":"labtest","perms":1e999}'
        resp = request(stack.lab_port, "POST", users, body=raw,
                    headers={"X-Requested-With": "SimutLab", "Content-Type": "application/json"})  # fmt: skip
        self.assertEqual(resp.status, 400, resp.text[:200])
        alarms = f"/api/lab/devices/{UID2}/sensors/0/alarms"
        for body in (b'{"tempMin":-1e999,"tempMax":1e999}', b'{"tempMin":"NaN","tempMax":"10"}',
                     b'{"tempMin":"Infinity","tempMax":"10"}', b'{"maintSeconds":1e999}'):  # fmt: skip
            with self.subTest(alarms=body):
                resp = request(stack.lab_port, "POST", alarms, body=body,
                            headers={"X-Requested-With": "SimutLab", "Content-Type": "application/json"})  # fmt: skip
                self.assertEqual(resp.status, 400, resp.text[:200])
        # Controle negativo: bits conhecidos continuam funcionando, inclusive o conjunto completo.
        for name, perms in (("labtest1", 7168), ("labtest2", 8191), ("labview", 32767)):
            with self.subTest(criar=perms):
                resp = stack.api("POST", users, {"name": name, "perms": perms})
                self.assertIn(resp.status, (200, 422), resp.text[:200])  # 422 = o aparelho nega acima da conta de serviço
        created = stack.api("POST", users, {"name": "labtest3", "perms": 7168})
        self.assertEqual(created.status, 200, created.text[:200])
        row = next(u for u in stack.device(UID2)["users"] if u["name"] == "labtest3")
        self.assertEqual(row["perms"], 7168)

    # -- achados 1, 5, 6 e 7 da revisão de 2026-12-09 -----------------------------------------------

    def alarm_post(self, slot: Any, body: Any, uid: str = UID2) -> Resp:
        return self.stack.api("POST", f"/api/lab/devices/{uid}/sensors/{slot}/alarms", body)

    def update_alarm_traces(self) -> int:
        return sum(1 for t in self.stack.traces() if t["sdkMethod"].startswith("client.updateAlarms"))

    def test_31_alarmes_recusam_o_pedido_que_nao_mudaria_nada_ou_mudaria_errado(self) -> None:
        """Achado 1. Contra o código anterior: `{}`, `{"tempMin":1}` sozinho e `{"tempmin":1,"tempmax":2}` davam 200 e
        o trace dizia "atualizados" sem nada mudar; `{"active":1}` e `{"active":"yes"}` DESLIGAVAM o alarme
        (Boolean.parseBoolean); o slot 99 e o -1 davam 200; tempMin maior ou igual a tempMax ia ao aparelho, que
        reescreve a máxima como mínima + 0,1 em silêncio (o test_36 confere o que a mensagem diz disso). A testemunha de
        que nada mudou é o CRC do APARELHO (simulador), não o que o lab diz."""
        stack = self.stack
        device_before = stack.sim_state(1)["cfg"]
        updates_before = self.update_alarm_traces()
        max_maint = 30 * 24 * 3600
        cases: list[tuple[str, Any, Any, str]] = [
            # rótulo, slot, corpo, trecho que a mensagem precisa ter para dizer o que corrigir
            ("corpo vazio", 0, {}, "Nenhum campo"),
            ("tempMin sozinho", 0, {"tempMin": 1}, "tempMax"),
            ("tempMax sozinho", 0, {"tempMax": 9}, "tempMin"),
            ("chave com a caixa errada", 0, {"tempmin": 1, "tempmax": 2}, "quis dizer 'tempMin'"),
            ("chave desconhecida ao lado de campos válidos", 0, {"tempMin": 1, "tempMax": 2, "foo": 1}, "'foo'"),
            ("active numérico", 0, {"active": 1}, "true ou false"),
            ("active texto", 0, {"active": "yes"}, "true ou false"),
            ("active texto false", 0, {"active": "false"}, "true ou false"),
            ("active nulo", 0, {"active": None}, "true ou false"),
            ("limites iguais", 0, {"tempMin": 5, "tempMax": 5}, "menor que"),
            ("limites invertidos", 0, {"tempMin": 9, "tempMax": 2}, "menor que"),
            ("limites iguais em float", 0, {"tempMin": 5, "tempMax": 5.0000001}, "nessa precisão os dois são iguais (5.0)"),
            ("tempMin que não é número", 0, {"tempMin": "abc", "tempMax": 9}, "tempMin"),
            ("NaN como texto", 0, {"tempMin": "NaN", "tempMax": "10"}, "finito"),
            ("manutenção negativa", 0, {"maintSeconds": -1}, "maintSeconds"),
            ("manutenção acima do máximo", 0, {"maintSeconds": max_maint + 1}, "maintSeconds"),
            ("manutenção fracionária", 0, {"maintSeconds": 1.5}, "maintSeconds"),
            ("manutenção em texto", 0, {"maintSeconds": "abc"}, "maintSeconds"),
            ("manutenção em texto numérico", 0, {"maintSeconds": "60"}, "maintSeconds"),
            ("manutenção em texto com sinal", 0, {"maintSeconds": "+60"}, "maintSeconds"),
            ("manutenção em dígitos de outro alfabeto", 0, {"maintSeconds": "\u0666\u0660"}, "maintSeconds"),
            ("slot 99", 99, {"active": True}, "0 a 15"),
            ("slot -1", -1, {"active": True}, "0 a 15"),
            ("slot 16", 16, {"active": True}, "0 a 15"),
            ("slot que não é número", "abc", {"active": True}, "0 a 15"),
            ("slot sem sensor ativo", 5, {"active": True}, "não tem sensor ativo"),
        ]  # fmt: skip
        for label, slot, body, needle in cases:
            with self.subTest(caso=label):
                resp = self.alarm_post(slot, body)
                self.assertEqual(resp.status, 400, resp.text[:300])
                self.assertIn(needle, resp.json()["error"])
        self.assertEqual(stack.sim_state(1)["cfg"], device_before, "um pedido recusado mudou o aparelho")
        self.assertEqual(self.update_alarm_traces(), updates_before, "um pedido recusado deixou um trace de atualização")
        self.assertTrue(stack.device(UID2)["sensors"][0]["alarmsActive"], "o alarme do slot 0 foi desligado por um pedido recusado")

    def test_32b_renomear_slot_inativo_devolve_400_sem_chamar_calib(self) -> None:
        device_before = self.stack.sim_state(1)["cfg"]
        resp = self.stack.api("POST", f"/api/lab/devices/{UID2}/sensors/9/rename", {"name": "Fantasma"})
        self.assertEqual(resp.status, 400, resp.text[:300])
        self.assertIn("não tem sensor ativo", resp.json()["error"])
        self.assertEqual(self.stack.sim_state(1)["cfg"], device_before)

    def test_32_alarmes_aplicam_so_o_que_o_pedido_manda_e_dizem_isso(self) -> None:
        """Achado 1, controles positivos: o que é válido continua passando, e a resposta e o trace listam só os campos
        que o pedido mandou aplicar (o texto fixo "Limites/alarme/manutenção atualizados" afirmava os três sempre)."""
        stack = self.stack
        original = self.sensor_limits(UID2, 0)

        def sensor() -> dict[str, Any]:
            return next(s for s in stack.device(UID2)["sensors"] if s["slot"] == 0)

        def last_summary() -> str:
            return next(t["summary"] for t in stack.traces() if t["sdkMethod"] == "client.updateAlarms(slot=0)")

        try:
            res = self.alarm_post(0, {"tempMin": 2.5, "tempMax": 9.5})
            self.assertEqual(res.status, 200, res.text)
            self.assertEqual(res.json()["applied"], {"temp": [2.5, 9.5]})
            self.assertEqual(self.sensor_limits(UID2, 0), [2.5, 9.5], "o aparelho não ficou com os limites pedidos")
            self.assertEqual(last_summary(), "Aplicado no slot 0: limites de temperatura 2.5 a 9.5 °C")

            res = self.alarm_post(0, {"active": False})
            self.assertEqual((res.status, res.json()["applied"]), (200, {"active": False}), res.text)
            self.assertIs(sensor()["alarmsActive"], False)
            self.assertEqual(last_summary(), "Aplicado no slot 0: alarme bloqueado")
            res = self.alarm_post(0, {"active": True})
            self.assertEqual((res.status, res.json()["applied"]), (200, {"active": True}), res.text)
            self.assertIs(sensor()["alarmsActive"], True)

            res = self.alarm_post(0, {"maintSeconds": 300})
            self.assertEqual((res.status, res.json()["applied"]), (200, {"maintSeconds": 300}), res.text)
            self.assertGreater(sensor()["maintRemainingSec"], 0)
            self.assertEqual(last_summary(), "Aplicado no slot 0: manutenção de 300 s")
            res = self.alarm_post(0, {"maintSeconds": 0})
            self.assertEqual((res.status, res.json()["applied"]), (200, {"maintSeconds": 0}), res.text)
            self.assertEqual(sensor()["maintRemainingSec"], 0)
            self.assertEqual(last_summary(), "Aplicado no slot 0: manutenção encerrada")

            res = self.alarm_post(0, {"tempMin": 3, "tempMax": 8, "active": True, "maintSeconds": 60})
            self.assertEqual(res.status, 200, res.text)
            self.assertEqual(res.json()["applied"], {"temp": [3.0, 8.0], "active": True, "maintSeconds": 60})
        finally:
            self.alarm_post(0, {"tempMin": original[0], "tempMax": original[1], "active": True, "maintSeconds": 0})

    def test_33_pin_fora_da_politica_e_erro_do_pedido_e_diz_a_regra(self) -> None:
        """Achado 7. O SDK recusa o PIN antes de enviá-lo com uma SimutException simples, e o lab a devolvia como 502
        (erro do aparelho). É erro do pedido: 400, com a regra do aparelho na mensagem."""
        stack = self.stack
        users = f"/api/lab/devices/{UID2}/users"
        policy = stack.device(UID2)["pinPolicy"]
        rule = f"de {policy['minLen']} a {policy['maxLen']} caracteres"
        bad_pins = {
            "curto demais": "1" * (policy["minLen"] - 1),
            "longo demais": "1" * (policy["maxLen"] + 1),
            "letras numa política só de números": "ABCD",
        }
        for label, pin in bad_pins.items():
            with self.subTest(caso=label):
                resp = stack.api("POST", users, {"name": "pinpol", "perms": 7168, "pin": pin})
                self.assertEqual(resp.status, 400, resp.text[:300])
                self.assertIn("PIN", resp.json()["error"])
                self.assertIn(rule, resp.json()["error"])
                self.assertIn("somente números", resp.json()["error"])
        self.assertNotIn("pinpol", [u["name"] for u in stack.device(UID2)["users"]], "um PIN recusado criou o usuário")
        created = stack.api("POST", users, {"name": "pinpol", "perms": 7168, "pin": "1234"})  # controle: PIN válido
        self.assertEqual(created.status, 200, created.text[:300])
        user_id = next(u["id"] for u in stack.device(UID2)["users"] if u["name"] == "pinpol")
        try:
            bad = stack.api("POST", f"{users}/{user_id}/pin", {"pin": "12"})
            self.assertEqual(bad.status, 400, bad.text[:300])
            self.assertIn(rule, bad.json()["error"])
            self.assertEqual(stack.api("POST", f"{users}/{user_id}/pin", {"pin": "5678"}).status, 200)
        finally:
            stack.api("DELETE", f"{users}/{user_id}")

    def test_34_rota_ou_metodo_inexistente_responde_404_sem_esperar_a_trava_do_aparelho(self) -> None:
        """Achado 5. A trava por aparelho era tomada antes de conferir método e rota: um GET que não existe esperou um
        touch-test inteiro (4,5 s) para responder 404. Com a trava tomada de verdade (toque confirmado no
        simulador), os 404 voltam na hora, e uma rota que existe (controle) espera."""
        stack = self.stack
        results: dict[str, Resp] = {}

        def touch() -> None:
            results["touch"] = stack.api("POST", f"/api/lab/devices/{UID1}/sim/touch-test")

        worker = threading.Thread(target=touch)
        worker.start()
        try:
            wait_for(lambda: stack.sim_state(0)["touch_active"], "o toque começar (a trava do aparelho 1 está tomada)", timeout=15)
            quick: dict[str, tuple[str, str, Any]] = {
                "GET em rota que não existe": ("GET", f"/api/lab/devices/{UID1}/nao-existe", None),
                "POST em rota que não existe": ("POST", f"/api/lab/devices/{UID1}/sensors/0/nao-existe", {}),
                "GET em rota que só aceita POST": ("GET", f"/api/lab/devices/{UID1}/sync", None),
                "DELETE em rota que só aceita POST": ("DELETE", f"/api/lab/devices/{UID1}/sync", None),
                "POST em rota que só aceita DELETE": ("POST", f"/api/lab/devices/{UID1}/users/3", {}),
            }  # fmt: skip
            for label, (method, path, payload) in quick.items():
                with self.subTest(caso=label):
                    t0 = time.monotonic()
                    resp = stack.api(method, path, payload)
                    elapsed = time.monotonic() - t0
                    self.assertEqual(resp.status, 404, resp.text[:200])
                    self.assertLess(elapsed, 1.0, f"o 404 esperou {elapsed:.1f} s pela trava do aparelho")
            t0 = time.monotonic()
            sync = stack.api("POST", f"/api/lab/devices/{UID1}/sync")
            waited = time.monotonic() - t0
            self.assertEqual(sync.status, 200, sync.text[:200])
            self.assertGreater(waited, 1.5, "o controle não esperou: a trava não estava tomada e o teste não provou nada")
        finally:
            worker.join(30)
        self.assertEqual(results["touch"].status, 200, results["touch"].text[:200])

    def test_35_json_segue_o_rfc_8259_em_escapes_numeros_e_controles(self) -> None:
        """Achado 6. O LabJson dizia seguir o RFC 8259 e aceitava `\\u+041` e `\\u-001` (Integer.parseInt aceita
        sinal), `007`, `1.` e `-.5`, e um controle cru dentro de string. Aqui pela porta do webhook (que valida o JSON
        inteiro e responde 400, sem gravar nada); a sonda Java confere a mesma gramática direto no parser."""
        stack = self.stack
        hdrs = {"Content-Type": "application/json", "X-SIMUT-Uid": UID2, "X-SIMUT-Cfg": stack.db_cfg(UID2)}  # CRC do banco: sem sync

        def post(body: bytes) -> Resp:
            return request(stack.lab_port, "POST", "/webhook/simut", headers=hdrs, body=body)

        invalid = {
            "\\u com sinal de mais": rb'["\u+041"]',
            "\\u com sinal de menos": rb'["\u-001"]',
            "\\u com dígito que não é hexadecimal": rb'["\u12G4"]',
            "\\u com menos de 4 dígitos": rb'["\u41"]',
            "zero à esquerda": b"[007]",
            "ponto sem dígitos": b"[1.]",
            "sem parte inteira": b"[-.5]",
            "só o sinal": b"[-]",
            "expoente sem dígitos": b"[1e]",
            "sinal de mais na frente": b"[+1]",
            "dígitos de outro alfabeto": "[١٢٣]".encode(),
            "quebra de linha crua em string": b'["a\nb"]',
            "tabulação crua em string": b'["a\tb"]',
            "controle U+0001 cru em string": b'["a\x01b"]',
        }  # fmt: skip
        db_before = stack.db_file.read_bytes()
        for label, body in invalid.items():
            with self.subTest(recusa=label):
                resp = post(body)
                self.assertEqual(resp.status, 400, resp.text[:200])
        self.assertEqual(stack.db_file.read_bytes(), db_before, "um corpo inválido deixou rastro no banco")
        valid = {
            "\\u com 4 dígitos": rb'["\u0041"]',
            "números do RFC": b"[0, -0, 0.5, 1e5, 1E+5, -1.5e-3, 10, 0e0, 12345678901]",
            "controles com escape": rb'["a\nb\t\u0000"]',
            "UTF-8 e DEL cru": "[\"é☃\x7f\"]".encode(),
            "espaços entre os tokens": b" \n[ 1 ,\t2 ]\r\n",
        }  # fmt: skip
        for label, body in valid.items():
            with self.subTest(aceita=label):
                self.assertEqual(post(body).status, 200)

    def test_36_limites_iguais_ou_trocados_dizem_o_que_o_aparelho_faria_de_verdade(self) -> None:
        """Achado 3 da segunda revisão. A mensagem dizia que "o aparelho inverte limites iguais ou trocados". O firmware não
        troca nada: com mínima >= máxima reescreve a máxima como mínima + 0,1 (limitada ao teto do canal), sem avisar e com
        200 (WebManager_Commit.cpp). Recusar o pedido continua certo; a afirmação é que estava errada."""
        device_before = self.stack.sim_state(1)["cfg"]
        for label, body in (("iguais", {"tempMin": 5, "tempMax": 5}), ("trocados", {"tempMin": 9, "tempMax": 2})):
            with self.subTest(limites=label):
                resp = self.alarm_post(0, body)
                self.assertEqual(resp.status, 400, resp.text[:300])
                error = resp.json()["error"]
                self.assertIn("menor que", error)
                self.assertIn("mínima + 0.1", error, "a mensagem não diz o que o aparelho faria com limites iguais ou trocados")
                self.assertNotIn("invert", error, "o aparelho não inverte: reescreve a máxima")
        self.assertEqual(self.stack.sim_state(1)["cfg"], device_before, "um pedido recusado mudou o aparelho")

    def test_37_limite_fora_da_faixa_do_canal_volta_traduzido_e_com_a_faixa(self) -> None:
        """Achado 5 da segunda revisão. `{"tempMin":-200,"tempMax":500}` passa pela validação do lab (números finitos, mínima
        menor que a máxima) e o APARELHO o recusa com 400 e o texto cru em inglês, que o lab devolvia. Agora a mensagem
        diz o que houve e como corrigir, com a faixa do canal (a do firmware, lida do simulador pelo teste), e o trace
        registra a chamada que o aparelho recusou. A testemunha de que nada mudou é o CRC do APARELHO."""
        stack = self.stack
        low, high = simulator_channel_range("temp")
        device_before = stack.sim_state(1)["cfg"]
        updates_before = self.update_alarm_traces()
        resp = self.alarm_post(0, {"tempMin": -200, "tempMax": 500})
        self.assertEqual(resp.status, 400, resp.text[:300])
        self.assertEqual(resp.json()["type"], "IllegalArgumentException")
        error = resp.json()["error"]
        for raw in ("Alarm limit", "SIMUT API error", "HTTP 400"):
            self.assertNotIn(raw, error, "a mensagem repassa o texto cru do aparelho")
        for needle in ("-200.0", "500.0", "tempMin", "tempMax", "faixa", str(low), str(high)):
            self.assertIn(needle, error)
        self.assertEqual(stack.sim_state(1)["cfg"], device_before, "o aparelho recusou, e mesmo assim mudou")
        self.assertEqual(self.update_alarm_traces(), updates_before + 1, "a chamada que o aparelho recusou não aparece no trace")
        trace = next(t for t in stack.traces() if t["sdkMethod"] == "client.updateAlarms(slot=0)")
        self.assertFalse(trace["ok"])
        self.assertEqual(trace["summary"], error)
        # Controles: os dois extremos da faixa e um par comum passam, então a recusa vem da faixa, não do formato do pedido.
        original = self.sensor_limits(UID2, 0)
        try:
            for bounds in ((low, high), (2.0, 8.0)):
                with self.subTest(dentro=bounds):
                    ok = self.alarm_post(0, {"tempMin": bounds[0], "tempMax": bounds[1]})
                    self.assertEqual(ok.status, 200, ok.text[:300])
        finally:
            self.alarm_post(0, {"tempMin": original[0], "tempMax": original[1]})

    def test_38_o_slot_da_url_so_aceita_digitos_ascii(self) -> None:
        """Achado 6 da segunda revisão. `Integer.parseInt` aceita um sinal e dígitos de outros alfabetos: `%2B0` chega ao lab
        como "+0", e "-0" e o zero arábico-índico "٠" (`%D9%A0`) também valem 0. Todos viravam o slot 0, e o lab agia sobre
        ele. Um slot tem uma escrita só. A testemunha é o APARELHO (CRC do simulador): um pedido recusado não pode mudá-lo."""
        stack = self.stack
        base = f"/api/lab/devices/{UID2}/sensors"
        spellings = {
            "sinal de mais (%2B0)": "%2B0",
            "sinal de mais em outro slot (%2B5)": "%2B5",
            "zero com sinal (-0)": "-0",
            "zero arábico-índico": "%D9%A0",
            "zero de largura total": "%EF%BC%90",
            "um persa-arábico": "%DB%B1",
        }
        device_before = stack.sim_state(1)["cfg"]
        try:
            for label, segment in spellings.items():
                with self.subTest(slot=label):
                    resp = stack.api("POST", f"{base}/{segment}/alarms", {"active": False})
                    self.assertEqual(resp.status, 400, resp.text[:300])
                    self.assertIn("0 a 15", resp.json()["error"])
            self.assertEqual(stack.sim_state(1)["cfg"], device_before, "um slot escrito de outro jeito mudou o aparelho")
            # Controle: o mesmo corpo no slot escrito "0" muda o aparelho; sem isso a asserção acima não provaria nada.
            ok = stack.api("POST", f"{base}/0/alarms", {"active": False})
            self.assertEqual(ok.status, 200, ok.text[:300])
            self.assertNotEqual(stack.sim_state(1)["cfg"], device_before)
        finally:
            stack.api("POST", f"{base}/0/alarms", {"active": True})

    # -- item 9 (leitura): nome da conta de serviço ----------------------------------------------

    def test_40_overview_informa_a_conta_de_servico_do_lab(self) -> None:
        self.assertEqual(self.stack.overview()["labServiceUser"], "servidor")

    def test_41_a_conta_de_servico_vem_do_ambiente_e_e_a_que_fica_protegida(self) -> None:
        """`servidor` é só o padrão: com SIMUT_SERVICE_USER=admin o lab entra como admin, informa isso no overview e
        recusa (409) o reset e a exclusão do admin. Quem comparasse com o literal "servidor" passaria nos testes 40 e 99."""
        stack = self.stack
        baseline = [stack.sim_state(i)["sessions"] for i in (0, 1)]
        admin = {"SIMUT_SERVICE_USER": "admin", "SIMUT_SERVICE_PASSWORD": SIM_ADMIN_PASSWORD}
        lab = stack.start_lab("lab-admin", port=free_ports(1)[0], extra_env=admin)

        def call(method: str, path: str, payload: Any = None) -> Resp:
            hdrs = {"X-Requested-With": "SimutLab"}
            body = b""
            if payload is not None:
                hdrs["Content-Type"] = "application/json"
                body = json.dumps(payload).encode("utf-8")
            return request(lab.port, method, path, headers=hdrs, body=body)

        def users() -> list[dict[str, Any]]:
            devices = call("GET", "/api/lab/overview").json()["devices"]
            return next(d for d in devices if d["uid"] == UID1)["users"]  # type: ignore[no-any-return]

        try:
            self.assertEqual(call("GET", "/api/lab/overview").json()["labServiceUser"], "admin")
            admin_id = next(u["id"] for u in users() if u["name"] == "admin")
            base = f"/api/lab/devices/{UID1}/users/{admin_id}"
            for label, resp in (("reset", call("POST", f"{base}/reset")), ("delete", call("DELETE", base))):
                with self.subTest(acao=label):
                    self.assertEqual(resp.status, 409, resp.text)
                    self.assertEqual(resp.json()["type"], "ServiceAccountProtected")
                    self.assertIn("admin", resp.json()["error"])
            # O efeito, não só o código: a conta continua lá e o lab continua entrando com ela.
            self.assertEqual(call("POST", f"/api/lab/devices/{UID1}/sync").status, 200)
            self.assertIn("admin", [u["name"] for u in users()])
            # Controle negativo: o 409 não é geral; outra conta pode ser resetada e excluída por este lab.
            created = call("POST", f"/api/lab/devices/{UID1}/users", {"name": "descartavel2", "perms": 7168})
            self.assertEqual(created.status, 200, created.text[:200])
            other = next(u for u in users() if u["name"] == "descartavel2")
            self.assertEqual(call("POST", f"/api/lab/devices/{UID1}/users/{other['id']}/reset").status, 200)
            self.assertEqual(call("DELETE", f"/api/lab/devices/{UID1}/users/{other['id']}").status, 200)
        finally:
            terminate(lab.proc)  # o logout do admin nos aparelhos acontece no desligamento: o test_90 mede as sessões
            wait_for(lambda: [stack.sim_state(i)["sessions"] for i in (0, 1)] == baseline, "logout do lab-admin", timeout=10)

    # -- achados L2 a L5 da revisão seguinte ---------------------------------------------------------

    def test_42_nome_e_pin_so_aceitam_texto_json(self) -> None:
        """Achado L2. `requireString` lia qualquer tipo com `String.valueOf`: `{"name":true}` renomeava o sensor para "true" e
        `{"name":12.50}` criava o usuário "12.5". O PIN fazia o mesmo, e um PIN que chega como número perde o zero à esquerda
        (`0012` nem é número JSON, e `12` virava "12"). Agora nome e PIN só valem como texto, e a recusa diz o que o lab recebeu. A
        testemunha de que nada mudou é o CRC do APARELHO (simulador), não o que o lab diz."""
        stack = self.stack
        base = f"/api/lab/devices/{UID2}"
        wrong_values: dict[str, Any] = {"booleano": True, "número": 12.5, "objeto": {"a": 1}}
        device_before = stack.sim_state(1)["cfg"]
        sensor_name = next(s["name"] for s in stack.device(UID2)["sensors"] if s["slot"] == 0)
        users_before = sorted(u["name"] for u in stack.device(UID2)["users"])
        for label, value in wrong_values.items():
            for route, payload in (("sensors/0/rename", {"name": value}), ("users", {"name": value, "perms": 7168})):
                with self.subTest(nome=label, rota=route):
                    resp = stack.api("POST", f"{base}/{route}", payload)
                    self.assertEqual(resp.status, 400, resp.text[:300])
                    for needle in ("name", "texto"):
                        self.assertIn(needle, resp.json()["error"])
        self.assertEqual(stack.sim_state(1)["cfg"], device_before, "um nome que não é texto mudou o aparelho")
        self.assertEqual(sorted(u["name"] for u in stack.device(UID2)["users"]), users_before, "um nome que não é texto criou um usuário")
        self.assertEqual(next(s["name"] for s in stack.device(UID2)["sensors"] if s["slot"] == 0), sensor_name)
        # Controle: o mesmo corpo com texto passa (o nome atual do sensor, para o teste não deixar rastro e não esperar o limite de 1 chamada a cada 5 s).
        self.assertEqual(stack.api("POST", f"{base}/sensors/0/rename", {"name": sensor_name}).status, 200)
        created = stack.api("POST", f"{base}/users", {"name": "l2texto", "perms": 7168})
        self.assertEqual(created.status, 200, created.text[:300])
        user_id = next(u["id"] for u in stack.device(UID2)["users"] if u["name"] == "l2texto")

        def user_row() -> dict[str, Any]:
            return next(u for u in stack.device(UID2)["users"] if u["id"] == user_id)  # type: ignore[no-any-return]

        try:
            for label, value in {"número": 1234, "booleano": True, "objeto": {"a": 1}}.items():
                for route, payload in ((f"users/{user_id}/pin", {"pin": value}), ("users", {"name": "l2pin", "perms": 7168, "pin": value})):
                    with self.subTest(pin=label, rota=route):
                        resp = stack.api("POST", f"{base}/{route}", payload)
                        self.assertEqual(resp.status, 400, resp.text[:300])
                        for needle in ("pin", "texto"):
                            self.assertIn(needle, resp.json()["error"])
            self.assertNotIn("l2pin", [u["name"] for u in stack.device(UID2)["users"]], "um PIN que não é texto criou o usuário")
            self.assertFalse(user_row()["hasPin"], "um PIN que não é texto foi gravado")
            # Controle: o PIN como texto passa; chave errada, corpo vazio ou null dão 400 sem apagar o PIN.
            self.assertEqual(stack.api("POST", f"{base}/users/{user_id}/pin", {"pin": "5678"}).status, 200)
            self.assertTrue(user_row()["hasPin"])
            for bad_body in ({"Pin": "5678"}, {}, {"pin": None}, {"pin": "5678", "extra": 1}):
                r_bad = stack.api("POST", f"{base}/users/{user_id}/pin", bad_body)
                self.assertEqual(r_bad.status, 400, f"{bad_body}: {r_bad.status} {r_bad.text}")
                self.assertTrue(user_row()["hasPin"], f"{bad_body} apagou o PIN")
            r_empty = request(
                stack.lab_port,
                "POST",
                f"/api/lab/devices/{UID2}/users/{user_id}/pin",
                headers={"X-Requested-With": "SimutLab", "Content-Type": "application/json"},
                body=b"",
            )
            self.assertEqual(r_empty.status, 400, r_empty.text)
            self.assertTrue(user_row()["hasPin"], "corpo vazio apagou o PIN")
            self.assertEqual(stack.api("POST", f"{base}/users/{user_id}/pin", {"pin": "  "}).status, 200)
            self.assertFalse(user_row()["hasPin"])
            self.assertEqual(stack.api("POST", f"{base}/users/{user_id}/pin", {"pin": "5678"}).status, 200)
            self.assertEqual(stack.api("POST", f"{base}/users/{user_id}/pin", {"pin": ""}).status, 200)
            self.assertFalse(user_row()["hasPin"])
        finally:
            stack.api("DELETE", f"{base}/users/{user_id}")

    def test_43_limites_de_temperatura_so_aceitam_numero_json(self) -> None:
        """Achado L3. `requireTemperature` aceitava texto e o lia com `Double.parseDouble`, que segue a sintaxe de literal do Java:
        `"0x1p2"` valia 4, `"1d"` valia 1 e `" 4 "` valia 4 (o `maintSeconds` e o `perms` já só aceitavam número JSON). O painel envia
        número (`parseNumero` devolve Number e o corpo sai de `JSON.stringify`), então o lab não precisa de texto. A testemunha de
        que nada mudou é o CRC do APARELHO (simulador)."""
        stack = self.stack
        texts = {"float hexadecimal": "0x1p2", "sufixo d": "1d", "sufixo f": "4f", "espaços ao redor": " 4 ", "texto numérico comum": "4", "vírgula": "4,5"}
        device_before = stack.sim_state(1)["cfg"]
        updates_before = self.update_alarm_traces()
        for label, text in texts.items():
            for key, body in (("tempMin", {"tempMin": text, "tempMax": 20}), ("tempMax", {"tempMin": -5, "tempMax": text})):
                with self.subTest(campo=key, texto=label):
                    resp = self.alarm_post(0, body)
                    self.assertEqual(resp.status, 400, resp.text[:300])
                    for needle in (key, "sem aspas"):
                        self.assertIn(needle, resp.json()["error"])
        self.assertEqual(stack.sim_state(1)["cfg"], device_before, "um limite em texto mudou o aparelho")
        self.assertEqual(self.update_alarm_traces(), updates_before, "um limite em texto chegou a ser enviado ao aparelho")
        # Controle: o mesmo par como número JSON passa e o aparelho fica com ele.
        original = self.sensor_limits(UID2, 0)
        try:
            ok = self.alarm_post(0, {"tempMin": 4, "tempMax": 9.5})
            self.assertEqual(ok.status, 200, ok.text[:300])
            self.assertEqual(ok.json()["applied"], {"temp": [4.0, 9.5]})
            self.assertEqual(self.sensor_limits(UID2, 0), [4.0, 9.5])
        finally:
            self.alarm_post(0, {"tempMin": original[0], "tempMax": original[1]})

    def test_44_o_uid_do_aparelho_na_url_e_decodificado_uma_vez(self) -> None:
        """Achado L4. O `getPath()` do JDK já devolve o caminho decodificado e o lab decodificava o uid de novo: `%2531` chegava
        como `%31` e virava `1`, então `SIMU00000000000%2531` agia sobre o aparelho `SIMU000000000001`. Um uid tem uma escrita só.
        Controle: o uid escrito normalmente (e com um `%31` decodificado uma vez) continua valendo."""
        stack = self.stack
        sync = f"/api/lab/devices/{UID1}/sync"
        self.assertEqual(stack.api("POST", sync).status, 200)
        self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1[:-1]}%31/sync").status, 200, "um %31 decodificado uma vez é o dígito 1")
        for label, spelled, shown in (("%2531", f"{UID1[:-1]}%2531", f"{UID1[:-1]}%31"), ("%25301", f"{UID1[:-2]}%25301", f"{UID1[:-2]}%301")):
            with self.subTest(escrita=label):
                resp = stack.api("POST", f"/api/lab/devices/{spelled}/sync")
                self.assertEqual(resp.status, 404, resp.text[:300])
                self.assertIn(f"Aparelho desconhecido: {shown}", resp.json()["error"])

    def test_45_conexao_abandonada_no_meio_do_corpo_vira_uma_linha_no_log_sem_pilha(self) -> None:
        """Achado L5. Um cliente que cai com o corpo pela metade (ou o prazo do JDK, que fecha a conexão parada) fazia a leitura do
        corpo lançar IOException, e o handler imprimia a pilha inteira: 64 conexões abandonadas deixaram 128 linhas "at
        lab.SimutLabServer.readRequestBody" e 168 KB no log. Agora é uma linha por conexão. Num lab próprio, com o prazo
        `maxRspTime` de 2 s (o JDK leva 120 s para fechar as paradas): `count` conexões que o JDK fecha e `count` que o cliente
        fecha com o corpo pela metade. O erro inesperado de verdade continua com a pilha: a sonda Java confere."""
        stack = self.stack
        baseline = [stack.sim_state(i)["sessions"] for i in (0, 1)]
        admin = {"SIMUT_SERVICE_USER": "admin", "SIMUT_SERVICE_PASSWORD": SIM_ADMIN_PASSWORD}
        lab = stack.start_lab("lab-abandoned", port=free_ports(1)[0], extra_env=admin, jvm_args=["-Dsun.net.httpserver.maxRspTime=2"])
        count = 6
        head = (f"POST /webhook/simut HTTP/1.1\r\nHost: 127.0.0.1:{lab.port}\r\nX-SIMUT-Uid: {UID1}\r\nX-SIMUT-Cfg: AAAA0000\r\n"
                "Content-Type: application/json\r\nContent-Length: 100\r\n\r\n").encode()  # fmt: skip
        parked: list[socket.socket] = []
        baseline_lines = len(lab.log.read_text(encoding="utf-8", errors="replace").splitlines())  # a linha "Rodando em ..."

        def log_lines() -> list[str]:
            return lab.log.read_text(encoding="utf-8", errors="replace").splitlines()[baseline_lines:]

        def events() -> list[str]:
            """As linhas que abrem uma entrada do log: a pilha de uma exceção são linhas recuadas (quadros, Suppressed, "... n more")."""
            return [line for line in log_lines() if line and not line[0].isspace()]

        try:
            for _ in range(count):  # fica parada com o corpo prometido e nunca enviado, até o prazo do JDK
                sock = socket.create_connection(("127.0.0.1", lab.port), timeout=5)
                sock.sendall(head)
                parked.append(sock)
            for _ in range(count):  # o cliente cai: manda o começo do corpo e fecha
                with socket.create_connection(("127.0.0.1", lab.port), timeout=5) as sock:
                    sock.sendall(head + b'{"alarm":')
            wait_for(lambda: len(events()) >= 2 * count, "uma entrada no log para cada conexão abandonada", timeout=30)
            wait_until_quiet(lab.log)
            lines = log_lines()
            self.assertEqual([line for line in lines if line[:1].isspace()], [], "sobrou pilha no log")
            self.assertNotIn("readRequestBody", "\n".join(lines))
            self.assertLessEqual(len(lines), 2 * count, "mais linhas no log que conexões abandonadas")
            for line in lines:
                self.assertIn("no meio do corpo", line)  # ASCII de propósito: o stderr da JVM sai na codificação do ambiente
            # Controle: o lab continua de pé, e um pedido inteiro não deixa nada no log.
            self.assertEqual(request(lab.port, "GET", "/api/lab/health").status, 200)
            whole = request(lab.port, "POST", "/webhook/simut", body=b"[]", headers={"Content-Type": "application/json", "X-SIMUT-Uid": UID1})
            self.assertEqual(whole.status, 200, whole.text[:200])
            self.assertEqual(log_lines(), lines, "um pedido inteiro escreveu no log")
        finally:
            for sock in parked:
                sock.close()
            terminate(lab.proc)  # o logout do admin nos aparelhos acontece no desligamento: o test_90 mede as sessões
            wait_for(lambda: [stack.sim_state(i)["sessions"] for i in (0, 1)] == baseline, "logout do lab-abandoned", timeout=10)

    # -- item 13: desligamento ---------------------------------------------------------------------

    def test_90_shutdown_para_o_http_antes_de_liberar_as_sessoes(self) -> None:
        stack = self.stack
        baseline = [stack.sim_state(i)["sessions"] for i in (0, 1)]
        # O simulador guarda UMA sessão por conta: um segundo lab com a mesma conta trocaria o token do primeiro
        # em vez de somar. Por isso o segundo lab entra como admin e a contagem de sessões fica exata.
        admin = {"SIMUT_SERVICE_USER": "admin", "SIMUT_SERVICE_PASSWORD": SIM_ADMIN_PASSWORD}
        second = stack.start_lab("lab2", port=free_ports(1)[0], extra_env=admin)
        self.assertEqual([stack.sim_state(i)["sessions"] for i in (0, 1)], [b + 1 for b in baseline])
        second.proc.send_signal(signal.SIGTERM)
        wait_for(lambda: second.proc.poll() is not None, "o segundo lab encerrar", timeout=15)
        wait_for(lambda: [stack.sim_state(i)["sessions"] for i in (0, 1)] == baseline, "logout nos dois aparelhos", timeout=10)
        log = second.log.read_text(encoding="utf-8", errors="replace")
        http_stop, registry_close = log.find("parando o servidor HTTP"), log.find("Liberando sessões")
        self.assertGreaterEqual(http_stop, 0, log)
        self.assertGreater(registry_close, http_stop, f"o registry fechou antes do HTTP parar:\n{log}")
        self.assertFalse(port_accepts(second.port))

    # -- item 11: falha assíncrona visível --------------------------------------------------------

    def test_95_falha_da_equalizacao_assincrona_aparece_no_trace(self) -> None:
        stack = self.stack
        terminate(stack.sims[1])  # o aparelho 2 some: a sync disparada pelo webhook vai falhar
        wait_for(lambda: not port_accepts(stack.sim_ports[1]), "o simulador 2 parar", timeout=10)
        resp = stack.webhook(UID2, "CAFE0001")
        self.assertEqual(resp.status, 200, resp.text)  # o webhook em si é aceito: o erro é da sync
        failure = wait_for(
            lambda: next((t for t in stack.traces()
                          if t["sdkMethod"].startswith(f"syncIfConfigChangedAsync({UID2})") and not t["ok"]), None),
            "uma entrada de falha da equalização no trace", timeout=10,
        )  # fmt: skip
        self.assertIn("Falha", failure["summary"])

    # -- item 9: conta de serviço (por último: o código antigo a destrói e os outros testes precisam dela) --

    def test_99_conta_de_servico_nao_pode_ser_resetada_nem_excluida(self) -> None:
        stack = self.stack
        service = "servidor"  # padrão do lab e do simulador; o `labServiceUser` do overview é checado no test_40
        users = stack.device(UID1)["users"]
        svc = next(u for u in users if u["name"] == service)
        base = f"/api/lab/devices/{UID1}/users/{svc['id']}"
        for label, resp in (("reset", stack.api("POST", f"{base}/reset")), ("delete", stack.api("DELETE", base))):
            with self.subTest(acao=label):
                self.assertEqual(resp.status, 409, resp.text)
                self.assertEqual(resp.json()["type"], "ServiceAccountProtected")
                self.assertIn(service, resp.json()["error"])
        # A conta continua usável: o lab ainda consegue ler o aparelho com a senha de sempre.
        self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1}/sync").status, 200)
        self.assertIn(service, [u["name"] for u in stack.device(UID1)["users"]])
        # Controle negativo: outra conta continua podendo ser resetada e excluída.
        created = stack.api("POST", f"/api/lab/devices/{UID1}/users", {"name": "descartavel", "perms": 7168})
        self.assertEqual(created.status, 200, created.text[:200])
        other = next(u for u in stack.device(UID1)["users"] if u["name"] == "descartavel")
        self.assertEqual(stack.api("POST", f"/api/lab/devices/{UID1}/users/{other['id']}/reset").status, 200)
        self.assertEqual(stack.api("DELETE", f"/api/lab/devices/{UID1}/users/{other['id']}").status, 200)


# --------------------------------------------------------------------------------------------------
# Sonda Java: o que o HTTP não alcança de forma determinística (limites do parser, Error escapando,
# decisões puras dos experimentos). Roda no pacote `lab` para ver os membros package-private.
# --------------------------------------------------------------------------------------------------

PROBE_JAVA = r"""
package lab;

import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpContext;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpPrincipal;
import io.github.angelointj.simut.SimutException;
import io.github.angelointj.simut.model.DeviceSnapshot;
import io.github.angelointj.simut.model.DeviceStatus;
import io.github.angelointj.simut.model.PinPolicy;
import io.github.angelointj.simut.model.SimutSensor;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.PrintStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.function.Consumer;
import java.util.function.Supplier;

public final class Probe {
    private static int failures;

    private interface Body {
        void run() throws Throwable;
    }

    private static void check(String name, Body body) {
        try {
            body.run();
            System.out.println("OK    " + name);
        } catch (Throwable t) {
            failures++;
            String detail = String.valueOf(t);
            System.out.println("FALHA " + name + " -> " + (detail.length() > 300 ? detail.substring(0, 300) : detail));
        }
    }

    private static void require(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }

    /** Chama um método estático (package-private ou privado) pelo nome; sua ausência é uma falha do check. */
    private static Object call(String name, Object... args) throws Throwable {
        for (Method m : SimutLabServer.class.getDeclaredMethods()) {
            if (m.getName().equals(name) && m.getParameterCount() == args.length && Modifier.isStatic(m.getModifiers())) {
                m.setAccessible(true);
                try {
                    return m.invoke(null, args);
                } catch (InvocationTargetException e) {
                    throw e.getCause();
                }
            }
        }
        throw new AssertionError("método ausente em SimutLabServer: " + name + "/" + args.length);
    }

    private static void expectIllegalArgument(Body body) throws Throwable {
        try {
            body.run();
        } catch (IllegalArgumentException expected) {
            return;
        } catch (Throwable other) {
            throw new AssertionError("esperava IllegalArgumentException e veio " + other);
        }
        throw new AssertionError("esperava IllegalArgumentException e nada foi lançado");
    }

    /** Método de instância (privado ou não) pelo nome e número de parâmetros; ausente é falha do check. */
    private static Method instanceMethod(String name, int params) {
        for (Method m : SimutLabServer.class.getDeclaredMethods()) {
            if (m.getName().equals(name) && m.getParameterCount() == params && !Modifier.isStatic(m.getModifiers())) {
                m.setAccessible(true);
                return m;
            }
        }
        throw new AssertionError("método ausente em SimutLabServer: " + name + "/" + params);
    }

    /** Acessor de um record (ou método sem argumentos) pelo nome; os tipos novos do lab não são referenciados direto. */
    private static Object member(Object target, String accessor) throws Exception {
        Method m = target.getClass().getDeclaredMethod(accessor);
        m.setAccessible(true);
        return m.invoke(target);
    }

    /** Constante {@code static int} do SimutLabServer pelo nome; ausente é falha do check, não de compilação. */
    private static int intConstant(String name) throws Exception {
        Field f = SimutLabServer.class.getDeclaredField(name);
        f.setAccessible(true);
        return f.getInt(null);
    }

    private static DeviceSnapshot snapshotWithCfg(String uid, String cfgCrc) {
        DeviceStatus status = new DeviceStatus(uid, "n", "v", "env", cfgCrc, "127.0.0.1", 1L, 0, true, List.of());
        return new DeviceSnapshot(status, new PinPolicy(4, 8, 3, 0), List.of(), List.of());
    }

    private static Object parse(String json) {
        return SimutLabServer.LabJson.parse(json);
    }

    private static Object newServer(Path dir) throws Exception {
        for (Constructor<?> c : SimutLabServer.class.getConstructors()) {
            if (c.getParameterCount() == 7) {
                return c.newInstance(8090, 18081, 18082, "servidor", "x", dir, dir);
            }
            if (c.getParameterCount() == 5) {
                return c.newInstance(8090, "servidor", "x", dir, dir);
            }
        }
        throw new AssertionError("construtor de SimutLabServer não encontrado");
    }

    /** Troca de HttpExchange que lança um Error ao ler os cabeçalhos e registra o que o servidor devolve. */
    private static class FakeExchange extends HttpExchange {
        final Headers response = new Headers();
        final ByteArrayOutputStream out = new ByteArrayOutputStream();
        int status = -1;
        boolean closed;

        @Override public Headers getRequestHeaders() { throw new StackOverflowError("simulado pelo teste"); }
        @Override public Headers getResponseHeaders() { return response; }
        @Override public URI getRequestURI() { return URI.create("/api/lab/health"); }
        @Override public String getRequestMethod() { return "GET"; }
        @Override public HttpContext getHttpContext() { return null; }
        @Override public void close() { closed = true; }
        @Override public InputStream getRequestBody() { return new ByteArrayInputStream(new byte[0]); }
        @Override public OutputStream getResponseBody() { return out; }
        @Override public void sendResponseHeaders(int code, long length) { status = code; }
        @Override public InetSocketAddress getRemoteAddress() { return new InetSocketAddress("127.0.0.1", 1); }
        @Override public int getResponseCode() { return status; }
        @Override public InetSocketAddress getLocalAddress() { return new InetSocketAddress("127.0.0.1", 2); }
        @Override public String getProtocol() { return "HTTP/1.1"; }
        @Override public Object getAttribute(String name) { return null; }
        @Override public void setAttribute(String name, Object value) { }
        @Override public void setStreams(InputStream i, OutputStream o) { }
        @Override public HttpPrincipal getPrincipal() { return null; }
    }

    /** POST /webhook/simut de um aparelho conhecido cujo corpo falha ao ser lido: o cliente caiu antes de mandá-lo inteiro (L5). */
    private static final class DroppedBodyExchange extends FakeExchange {
        final Headers request = new Headers();
        final IOException failure;

        DroppedBodyExchange(IOException failure) {
            this.failure = failure;
            request.add("Host", "127.0.0.1:8090");
            request.add("X-SIMUT-Uid", "SIMU000000000001");
        }

        @Override public Headers getRequestHeaders() { return request; }
        @Override public String getRequestMethod() { return "POST"; }
        @Override public URI getRequestURI() { return URI.create("/webhook/simut"); }
        @Override public InputStream getRequestBody() {
            return new InputStream() {
                @Override public int read() throws IOException { throw failure; }
            };
        }
    }

    /** Uma falha do próprio lab (não do cliente) ao ler o pedido: tem de continuar saindo com a pilha (L5). */
    private static final class UnexpectedFailureExchange extends FakeExchange {
        @Override public Headers getRequestHeaders() { throw new IllegalStateException("falha inesperada simulada pelo teste"); }
    }

    /** O que o servidor escreve em System.err ao tratar a troca, e a troca depois de tratada. */
    private static String stderrOf(Object server, FakeExchange exchange) throws Exception {
        Method handle = SimutLabServer.class.getDeclaredMethod("handleHttp", HttpExchange.class);
        handle.setAccessible(true);
        PrintStream realErr = System.err;
        ByteArrayOutputStream captured = new ByteArrayOutputStream();
        System.setErr(new PrintStream(captured, true, StandardCharsets.UTF_8));
        try {
            handle.invoke(server, exchange);
        } finally {
            System.err.flush();
            System.setErr(realErr);
        }
        return captured.toString(StandardCharsets.UTF_8);
    }

    public static void main(String[] args) throws Exception {
        Path dir = Files.createTempDirectory("lab-probe");

        check("json: 64 níveis de array são aceitos", () -> parse("[".repeat(64) + "]".repeat(64)));
        check("json: 65 níveis de array são recusados com IllegalArgumentException",
            () -> expectIllegalArgument(() -> parse("[".repeat(65) + "]".repeat(65))));
        check("json: 65 níveis de objeto são recusados com IllegalArgumentException",
            () -> expectIllegalArgument(() -> parse("{\"a\":".repeat(65) + "1" + "}".repeat(65))));
        check("json: 32000 níveis dão IllegalArgumentException, não StackOverflowError",
            () -> expectIllegalArgument(() -> parse("[".repeat(32000) + "]".repeat(32000))));
        check("json: 1e999 é recusado (Infinity não chega ao SDK)", () -> expectIllegalArgument(() -> parse("1e999")));
        check("json: -1e999 é recusado", () -> expectIllegalArgument(() -> parse("[-1e999]")));
        check("json: 1e308 continua válido", () -> parse("[1e308]"));

        check("serialização: NaN e Infinity viram null (JSON válido)", () -> {
            String out = SimutLabServer.LabJson.stringify(List.of(Double.NaN, Double.POSITIVE_INFINITY,
                Double.NEGATIVE_INFINITY, 1.5, Map.of("f", Float.NaN)));
            require("[null,null,null,1.5,{\"f\":null}]".equals(out), "veio " + out);
        });

        check("Content-Type: só application/json exato, ignorando parâmetros e caixa", () -> {
            require(Boolean.TRUE.equals(call("isJsonContentType", "application/json")), "application/json");
            require(Boolean.TRUE.equals(call("isJsonContentType", "application/json; charset=utf-8")), "com charset");
            require(Boolean.TRUE.equals(call("isJsonContentType", "APPLICATION/JSON")), "maiúsculas");
            require(Boolean.TRUE.equals(call("isJsonContentType", " application/json ;charset=utf-8")), "espaços");
            require(Boolean.FALSE.equals(call("isJsonContentType", " application/json ;charset=x")), "charset inválido");
            for (String bad : new String[] {"application/jsonx", "application/json-patch+json", "text/plain", ""}) {
                require(Boolean.FALSE.equals(call("isJsonContentType", bad)), "deveria recusar " + bad);
            }
            require(Boolean.FALSE.equals(call("isJsonContentType", (Object) null)), "null");
        });

        check("perms: só bits conhecidos (0x7FFF) e inteiros de 32 bits", () -> {
            require(Integer.valueOf(7168).equals(call("requireKnownPerms", parse("7168"))), "7168");
            require(Integer.valueOf(0).equals(call("requireKnownPerms", parse("0"))), "0");
            require(Integer.valueOf(8191).equals(call("requireKnownPerms", parse("8191"))), "8191");
            require(Integer.valueOf(32767).equals(call("requireKnownPerms", parse("32767"))), "32767");
            for (String bad : new String[] {"32768", "65535", "-1", "4294967297", "1.5", "\"abc\"", "true", "\"7168\"", "\"+1\""}) {
                expectIllegalArgument(() -> call("requireKnownPerms", parse(bad)));
            }
        });

        check("decisão do touch-test: 503 só vale com toque confirmado e espera de verdade", () -> {
            require(Boolean.TRUE.equals(call("isBusyObserved", Boolean.TRUE, 5000L)), "toque + 5 s");
            require(Boolean.FALSE.equals(call("isBusyObserved", Boolean.TRUE, 3999L)), "toque mas sem esperar");
            require(Boolean.FALSE.equals(call("isBusyObserved", Boolean.FALSE, 6000L)), "sem toque");
            require(Boolean.FALSE.equals(call("isBusyObserved", (Object) null, 6000L)), "toque não confirmado");
        });

        check("decisão do panel-edit: CRC só 'mudou' se o banco chegou ao CRC novo do aparelho", () -> {
            require(Boolean.TRUE.equals(call("isCrcChanged", "AAAA0001", "BBBB0002", "BBBB0002")), "mudou");
            require(Boolean.TRUE.equals(call("isCrcChanged", "AAAA0001", "bbbb0002", "BBBB0002")), "caixa");
            require(Boolean.TRUE.equals(call("isCrcChanged", null, "BBBB0002", "BBBB0002")), "banco vazio antes");
            require(Boolean.FALSE.equals(call("isCrcChanged", "AAAA0001", "AAAA0001", "BBBB0002")), "banco parado");
            require(Boolean.FALSE.equals(call("isCrcChanged", "AAAA0001", "CCCC0003", "BBBB0002")), "outro CRC");
            require(Boolean.FALSE.equals(call("isCrcChanged", "AAAA0001", "AAAA0001", "AAAA0001")), "aparelho não mudou");
            require(Boolean.FALSE.equals(call("isCrcChanged", "AAAA0001", null, "BBBB0002")), "banco sem snapshot");
        });

        check("syncTriggered: future já falho não vira CompletionException", () -> {
            require(Boolean.FALSE.equals(call("wasSyncTriggered", CompletableFuture.failedFuture(new RuntimeException("x")))),
                "falho");
            require(Boolean.TRUE.equals(call("wasSyncTriggered", CompletableFuture.completedFuture(true))), "true");
            require(Boolean.FALSE.equals(call("wasSyncTriggered", CompletableFuture.completedFuture(false))), "false");
            require(Boolean.TRUE.equals(call("wasSyncTriggered", new CompletableFuture<Boolean>())), "em andamento");
        });

        check("persistSnapshot: um snapshot lido ANTES do que já está gravado é descartado (item 10)", () -> {
            Path d = Files.createTempDirectory("lab-probe-persist");
            Object server = newServer(d);
            Method persist = instanceMethod("persistSnapshot", 4); // (uid, snapshot, motivo, instante da leitura)
            String uid = "SIMU000000000001";
            require(Boolean.TRUE.equals(persist.invoke(server, uid, snapshotWithCfg(uid, "NEW00001"), "novo", 2_000L)),
                "o primeiro snapshot deveria ser gravado");
            require(Boolean.FALSE.equals(persist.invoke(server, uid, snapshotWithCfg(uid, "OLD00001"), "velho", 1_000L)),
                "o snapshot lido antes deveria ser descartado");
            String db = Files.readString(d.resolve("db_state.json"));
            require(db.contains("NEW00001") && !db.contains("OLD00001"), "o banco ficou com o snapshot mais antigo");
            require(Boolean.TRUE.equals(persist.invoke(server, uid, snapshotWithCfg(uid, "NEW00002"), "mais novo", 3_000L)),
                "um snapshot ainda mais novo deveria entrar");
            require(Files.readString(d.resolve("db_state.json")).contains("NEW00002"), "o mais novo não foi gravado");
        });

        check("prévia: corta em 512 bytes UTF-8 sem partir caractere (acento, par substituto)", () -> {
            require("abc".equals(call("truncateUtf8", "abc", 512)), "texto curto passa inteiro");
            require(((String) call("truncateUtf8", "a".repeat(600), 512)).length() == 512, "ASCII corta em 512");
            String accents = (String) call("truncateUtf8", "é".repeat(300), 512);
            require(accents.length() == 256 && accents.getBytes(StandardCharsets.UTF_8).length == 512, "acento: " + accents.length());
            String emoji = "😀"; // 4 bytes em UTF-8, dois chars em UTF-16
            require(("a".repeat(510)).equals(call("truncateUtf8", "a".repeat(510) + emoji, 512)), "o par substituto não pode ser partido");
            require(("a".repeat(508) + emoji).equals(call("truncateUtf8", "a".repeat(508) + emoji, 512)), "512 exatos cabem");
        });

        check("evento de webhook: pequeno fica como veio; grande vira prévia com o tamanho original", () -> {
            Object small = call("webhookEventRecord", "t", "SIMU000000000001", "AAAA0001", "BBBB0002", "[{\"alarm\":\"alarm_on\"}]");
            Map<?, ?> s = (Map<?, ?>) small;
            require(s.get("events") instanceof List, "o evento pequeno deveria continuar sendo a lista: " + s);
            require(!s.containsKey("eventsTruncated"), "evento pequeno não é prévia");
            String big = "[" + "1,".repeat(30000) + "1]";
            Map<?, ?> b = (Map<?, ?>) call("webhookEventRecord", "t", "SIMU000000000001", "AAAA0001", "BBBB0002", big);
            require(b.get("events") instanceof String p && p.getBytes(StandardCharsets.UTF_8).length <= 512, "prévia > 512 B: " + b.get("events"));
            require(Boolean.TRUE.equals(b.get("eventsTruncated")), "faltou eventsTruncated");
            require(Integer.valueOf(big.getBytes(StandardCharsets.UTF_8).length).equals(b.get("payloadBytes")), "payloadBytes: " + b.get("payloadBytes"));
            Map<?, ?> blank = (Map<?, ?>) call("webhookEventRecord", "t", "SIMU000000000001", "AAAA0001", "BBBB0002", "  ");
            require(List.of().equals(blank.get("events")), "corpo em branco = nenhum evento");
            expectIllegalArgument(() -> call("webhookEventRecord", "t", "SIMU000000000001", "AAAA0001", "BBBB0002", "[1,"));
            Map<?, ?> long_cfg = (Map<?, ?>) call("webhookEventRecord", "t", "SIMU000000000001", "X".repeat(5000), "BBBB0002", "[]");
            require(((String) long_cfg.get("incomingCfg")).length() <= 64, "o CRC guardado também tem limite (um CRC tem 8 caracteres)");
        });

        check("webhooks: a lista guarda no máximo 50 eventos e o arquivo só é regravado quando falta um estado novo", () -> {
            Path d = Files.createTempDirectory("lab-probe-events");
            Object server = newServer(d);
            Method record = instanceMethod("recordWebhookEvent", 1); // acrescenta à lista e devolve a versão do estado
            Method flush = instanceMethod("flushDbState", 1);        // garante um arquivo pelo menos nessa versão
            Field writesField = SimutLabServer.class.getDeclaredField("dbWrites");
            writesField.setAccessible(true);
            Field eventsField = SimutLabServer.class.getDeclaredField("webhookEvents");
            eventsField.setAccessible(true);
            Path db = d.resolve("db_state.json");
            String uid = "SIMU000000000001";
            long v1 = (Long) record.invoke(server, call("webhookEventRecord", "t1", uid, "AAAA0001", null, "[{\"n\":\"um\"}]"));
            long v2 = (Long) record.invoke(server, call("webhookEventRecord", "t2", uid, "AAAA0001", null, "[{\"n\":\"dois\"}]"));
            require(!Files.exists(db), "registrar o evento não grava o arquivo: quem grava é o flush");
            flush.invoke(server, v1);
            require((Long) writesField.get(server) == 1L, "o primeiro flush deveria gravar uma vez");
            String first = Files.readString(db);
            require(first.contains("\"um\"") && first.contains("\"dois\""), "quem grava leva o estado MAIS novo, com os dois eventos");
            flush.invoke(server, v2); // o evento 2 já está no arquivo: esperar a trava e gravar de novo seria trabalho jogado fora
            require((Long) writesField.get(server) == 1L, "regravou um estado que já estava no arquivo: " + writesField.get(server));
            long v3 = (Long) record.invoke(server, call("webhookEventRecord", "t3", uid, "AAAA0001", null, "[{\"n\":\"tres\"}]"));
            flush.invoke(server, v3);
            require((Long) writesField.get(server) == 2L, "um evento novo exige uma gravação nova");
            require(Files.readString(db).contains("\"tres\""), "o evento novo não chegou ao arquivo");
            for (int i = 0; i < 120; i++) {
                record.invoke(server, call("webhookEventRecord", "t" + i, uid, "AAAA0001", null, "[{\"i\":" + i + "}]"));
            }
            List<?> kept = (List<?>) eventsField.get(server);
            require(kept.size() == 50, "a lista deveria parar em 50 eventos: " + kept.size());
            Object newest = ((Map<?, ?>) kept.get(0)).get("receivedAt");
            Object oldest = ((Map<?, ?>) kept.get(49)).get("receivedAt");
            require("t119".equals(newest) && "t70".equals(oldest), "o mais novo vem primeiro e os mais antigos saem: " + newest + " ... " + oldest);
        });

        check("handleHttp responde 500 e fecha a troca quando um Error escapa (nenhum Throwable sem resposta)", () -> {
            Object server = newServer(dir);
            FakeExchange ex = new FakeExchange();
            Method m = SimutLabServer.class.getDeclaredMethod("handleHttp", HttpExchange.class);
            m.setAccessible(true);
            try {
                m.invoke(server, ex);
            } catch (InvocationTargetException e) {
                throw new AssertionError("o Throwable escapou sem resposta HTTP: " + e.getCause());
            }
            require(ex.status == 500, "esperava 500, veio " + ex.status);
            require(ex.closed, "a troca não foi fechada");
        });

        check("json: o RFC 8259 vale em \\u, números e controles em string (item 6)", () -> {
            String[] bad = {
                "[\"\\u+041\"]", "[\"\\u-001\"]", "[\"\\u12G4\"]", "[\"\\u41\"]", "[\"\\u004\"]",
                "[007]", "[01]", "[-01]", "[1.]", "[-.5]", "[.5]", "[-]", "[1e]", "[1e+]", "[1.e5]", "[+1]", "[0x10]",
                "[\u0661\u0662\u0663]", "[1\u0662]",
                "[\"a\nb\"]", "[\"a\tb\"]", "[\"a" + (char) 1 + "b\"]", "[\"" + (char) 0x1f + "\"]",
            };
            for (String doc : bad) {
                expectIllegalArgument(() -> parse(doc));
            }
            String[] good = {
                "[\"\\u0041\"]", "[0,-0,0.5,1e5,1E+5,-1.5e-3,10,0e0,12345678901]", "[\"a\\nb\\t\\u0000\"]",
                "[\"é☃" + (char) 0x7f + "\"]", " [ 1 , 2 ] ", "{\"a\":[]}", "\"\\u00e9\"", "-0", "0",
            };
            for (String doc : good) {
                parse(doc);
            }
            require("A".equals(((List<?>) parse("[\"\\u0041\"]")).get(0)), "\\u0041 deveria virar A");
            require(Integer.valueOf(0).equals(parse("0")) && Double.valueOf(0.5).equals(parse("0.5")), "tipos dos números");
        });

        check("asDouble: só número JSON finito (NaN e infinito: mutante da revisão; texto, nem o que o parseDouble lê: L3)", () -> {
            Object[] bad = {
                "NaN", "Infinity", "-Infinity", "1e999", Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY, "abc", "",
                "2.5", "4", " 4 ", "0x1p2", "1d", "4f", "+4", "٤", null, Boolean.TRUE, List.of(1), Map.of("a", 1),
            };
            for (Object value : bad) {
                expectIllegalArgument(() -> call("asDouble", value));
            }
            require(Double.valueOf(2.5).equals(call("asDouble", 2.5)), "decimal");
            require(Double.valueOf(3.0).equals(call("asDouble", 3)), "inteiro");
            require(Double.valueOf(5.0).equals(call("asDouble", 5L)), "inteiro de 64 bits");
        });

        check("temperatura do pedido: só número JSON finito, escrito sem aspas (L3)", () -> {
            require(Double.valueOf(-5.5).equals(call("requireTemperature", parse("{\"t\":-5.5}"), "t")), "decimal");
            require(Double.valueOf(4.0).equals(call("requireTemperature", parse("{\"t\":4}"), "t")), "inteiro");
            String[] bad = {"{\"t\":\"0x1p2\"}", "{\"t\":\"1d\"}", "{\"t\":\" 4 \"}", "{\"t\":\"4\"}", "{\"t\":\"NaN\"}",
                "{\"t\":true}", "{\"t\":null}", "{}", "{\"t\":[1]}", "{\"t\":{\"a\":1}}"};
            for (String doc : bad) {
                expectIllegalArgument(() -> call("requireTemperature", parse(doc), "t"));
            }
            try {
                call("requireTemperature", parse("{\"t\":\"0x1p2\"}"), "t");
            } catch (IllegalArgumentException e) {
                require(e.getMessage().contains("t precisa ser") && e.getMessage().contains("sem aspas") && e.getMessage().contains("0x1p2"),
                    "a mensagem não diz o que o lab recebeu nem o que corrigir: " + e.getMessage());
            }
        });

        check("nome e PIN: só texto JSON; ausente, null ou em branco é 'sem valor' (L2)", () -> {
            require("Sala".equals(call("requireString", parse("{\"name\":\"  Sala \"}"), "name")), "o nome é aparado");
            String[] badNames = {"{\"name\":true}", "{\"name\":12.5}", "{\"name\":7}", "{\"name\":{\"a\":1}}", "{\"name\":[\"x\"]}",
                "{\"name\":null}", "{}", "{\"name\":\"  \"}", "{\"name\":\"\"}"};
            for (String doc : badNames) {
                expectIllegalArgument(() -> call("requireString", parse(doc), "name"));
            }
            require("1234".equals(call("optionalPin", parse("{\"pin\":\" 1234 \"}"))), "o PIN em texto é aparado");
            require("0012".equals(call("optionalPin", parse("{\"pin\":\"0012\"}"))), "o zero à esquerda fica");
            for (String doc : new String[] {"{}", "{\"pin\":null}", "{\"pin\":\"\"}", "{\"pin\":\"   \"}"}) {
                require(call("optionalPin", parse(doc)) == null, "sem PIN: " + doc);
            }
            for (String doc : new String[] {"{\"pin\":1234}", "{\"pin\":12.5}", "{\"pin\":true}", "{\"pin\":{\"a\":1}}", "{\"pin\":[1]}"}) {
                expectIllegalArgument(() -> call("optionalPin", parse(doc)));
            }
        });

        check("alarmes: o pedido só passa inteiro e válido (item 1)", () -> {
            Object all = call("parseAlarmRequest", "3", parse("{\"tempMin\":2.5,\"tempMax\":9,\"active\":false,\"maintSeconds\":60}"));
            require(Integer.valueOf(3).equals(member(all, "slot")) && Double.valueOf(2.5).equals(member(all, "tempMin"))
                && Double.valueOf(9.0).equals(member(all, "tempMax")) && Boolean.FALSE.equals(member(all, "active"))
                && Integer.valueOf(60).equals(member(all, "maintSeconds")), "campos: " + all);
            require("limites de temperatura 2.5 a 9.0 °C; alarme bloqueado; manutenção de 60 s".equals(member(all, "describe")), "" + member(all, "describe"));
            Object only = call("parseAlarmRequest", "15", parse("{\"active\":true}"));
            require(member(only, "tempMin") == null && member(only, "maintSeconds") == null, "só o que veio: " + only);
            require(Map.of("active", true).equals(member(only, "applied")) && "alarme ativado".equals(member(only, "describe")), "applied: " + member(only, "applied"));
            call("parseAlarmRequest", "0", parse("{\"maintSeconds\":0}"));
            call("parseAlarmRequest", "0", parse("{\"maintSeconds\":2592000}"));
            // Controle positivo da comparação em float: 5.000001 é outro float que 5, e o aparelho aceita o par.
            call("parseAlarmRequest", "0", parse("{\"tempMin\":5,\"tempMax\":5.000001}"));
            String[] bad = {
                "{}", "{\"tempMin\":1}", "{\"tempMax\":1}", "{\"tempmin\":1,\"tempmax\":2}", "{\"foo\":1,\"active\":true}",
                "{\"active\":1}", "{\"active\":\"yes\"}", "{\"active\":null}", "{\"active\":[true]}",
                "{\"tempMin\":5,\"tempMax\":5}", "{\"tempMin\":9,\"tempMax\":2}", "{\"tempMin\":\"NaN\",\"tempMax\":3}",
                "{\"tempMin\":null,\"tempMax\":3}", "{\"tempMin\":true,\"tempMax\":3}",
                "{\"maintSeconds\":-1}", "{\"maintSeconds\":2592001}", "{\"maintSeconds\":1.5}", "{\"maintSeconds\":true}",
                "{\"maintSeconds\":\"60\"}", "{\"maintSeconds\":\"+60\"}", "{\"tempMin\":5,\"tempMax\":5.0000001}",
            };
            for (String doc : bad) {
                expectIllegalArgument(() -> call("parseAlarmRequest", "0", parse(doc)));
            }
            for (String slot : new String[] {"-1", "16", "99", "abc", "", "1.5", "0x1"}) {
                expectIllegalArgument(() -> call("parseAlarmRequest", slot, parse("{\"active\":true}")));
            }
        });

        check("alarmes: só a recusa do aparelho por limite fora da faixa vira a mensagem do lab (achado 5)", () -> {
            String raw = "{\"error\":\"Alarm limit outside channel range\"}";
            require(Boolean.TRUE.equals(call("isChannelRangeRefusal", new SimutException.SimutApiException(400, "SIMUT API error HTTP 400: " + raw, raw))), "400 + texto do aparelho");
            String other = "{\"error\":\"Alarm limit is not a number\"}";
            require(Boolean.FALSE.equals(call("isChannelRangeRefusal", new SimutException.SimutApiException(400, "x", other))), "outro 400 do aparelho");
            require(Boolean.FALSE.equals(call("isChannelRangeRefusal", new SimutException.SimutApiException(500, "x", raw))), "mesmo texto, outro código");
            require(Boolean.FALSE.equals(call("isChannelRangeRefusal", new SimutException.SimutApiException(400, "x", "Alarm limit outside channel range"))), "texto cru sem JSON");
            require(Boolean.FALSE.equals(call("isChannelRangeRefusal", new SimutException.SimutApiException(400, "x", "{\"error\":7}"))), "error que não é texto");
            require(Boolean.FALSE.equals(call("isChannelRangeRefusal", new SimutException.SimutApiException(400, "x", null))), "sem corpo");
            String message = (String) call("describeChannelRangeRefusal", -200.0, 500.0);
            require(message.contains("-200.0") && message.contains("500.0") && message.contains("-327.68") && message.contains("327.66"), message);
            require(!message.contains("Alarm limit"), "texto cru do aparelho: " + message);
        });

        check("caminho: slot e id só com dígitos ASCII, sem sinal nem outro alfabeto (achado 6)", () -> {
            String[] bad = {"+0", "-0", "+3", "\u0660", "\uFF10", "\u06F1", "0\u0660", " 0", "", "1.5", "0x1", "99999999999"};
            for (String raw : bad) {
                expectIllegalArgument(() -> call("parseIntParam", raw, "userId"));
                expectIllegalArgument(() -> call("parseIntParam", raw, "slot"));
                expectIllegalArgument(() -> call("parseAlarmRequest", raw, parse("{\"active\":true}")));
            }
            for (String good : new String[] {"0", "7", "15", "2147483647"}) {
                require(Integer.valueOf(good).equals(call("parseIntParam", good, "userId")), "deveria valer " + good);
            }
            for (String slot : new String[] {"0", "15"}) {
                call("parseAlarmRequest", slot, parse("{\"active\":true}"));
            }
        });

        check("sensor do slot: o alarme vem da lista lida e um slot vazio é recusado (itens 1 e 10)", () -> {
            SimutSensor on = new SimutSensor(0, true, 1, "t", List.of(0), "", "h", "n", true, Map.of(), 0);
            SimutSensor off = new SimutSensor(1, true, 1, "t", List.of(0), "", "h", "n", false, Map.of(), 0);
            SimutSensor empty = new SimutSensor(5, false, 0, "", List.of(), "", "", "", false, Map.of(), 0);
            List<SimutSensor> list = List.of(on, off, empty);
            require(Boolean.TRUE.equals(call("alarmActiveOf", list, 0)), "slot 0 ligado");
            require(Boolean.FALSE.equals(call("alarmActiveOf", list, 1)), "slot 1 desligado: o lab não pode presumir ligado");
            for (int slot : new int[] {5, 7}) { // vazio e ausente
                try {
                    call("alarmActiveOf", list, slot);
                } catch (Throwable t) {
                    require(t.getClass().getSimpleName().equals("DeviceStateConflictException"), "veio " + t);
                    continue;
                }
                throw new AssertionError("deveria recusar o slot " + slot);
            }
            call("requireActiveSensor", list, 0);
            for (int slot : new int[] {5, 7}) {
                expectIllegalArgument(() -> call("requireActiveSensor", list, slot));
            }
        });

        check("rotas do aparelho: método e caminho numa tabela só, sem tocar em trava (item 5)", () -> {
            String[][] table = { // método, caminho (sem o prefixo), rota esperada ("-" = nenhuma)
                {"POST", "u/sync", "SYNC"}, {"GET", "u/sync", "-"}, {"DELETE", "u/sync", "-"}, {"POST", "u/sync/extra", "-"},
                {"POST", "u/sensors/0/rename", "RENAME"}, {"POST", "u/sensors/0/alarms", "ALARMS"},
                {"GET", "u/sensors/0/alarms", "-"}, {"POST", "u/sensors/0/outra", "-"}, {"POST", "u/sensor/0/alarms", "-"},
                {"POST", "u/users", "CREATE_USER"}, {"GET", "u/users", "-"},
                {"POST", "u/users/3/pin", "USER_PIN"}, {"POST", "u/users/3/reset", "USER_RESET"}, {"POST", "u/users/3/x", "-"},
                {"DELETE", "u/users/3", "USER_DELETE"}, {"POST", "u/users/3", "-"},
                {"POST", "u/sim/touch-test", "TOUCH_TEST"}, {"POST", "u/sim/reset", "SIM_RESET"},
                {"POST", "u/sim/panel-edit", "PANEL_EDIT"}, {"GET", "u/sim/touch-test", "-"}, {"POST", "u/sim/outra", "-"},
                {"POST", "u/nao-existe", "-"}, {"POST", "u", "-"},
            };
            for (String[] row : table) {
                Object route = call("matchDeviceRoute", row[0], row[1].split("/"));
                String got = route == null ? "-" : route.toString();
                require(got.equals(row[2]), row[0] + " " + row[1] + " deveria ser " + row[2] + " e veio " + got);
            }
        });

        check("PIN fora da política: só a SimutException simples do SDK vira erro do pedido (item 7)", () -> {
            String sdkMessage = "PIN does not match active device PinPolicy: PinPolicy[minLen=4, maxLen=8, keypad=3, alphabet=0]";
            require(Boolean.TRUE.equals(call("isPinPolicyViolation", new SimutException(sdkMessage))), "a exceção do SDK");
            require(Boolean.FALSE.equals(call("isPinPolicyViolation", new SimutException("HTTP request failed for /api/users", new RuntimeException("x")))), "falha de rede");
            require(Boolean.FALSE.equals(call("isPinPolicyViolation", new SimutException.SimutApiException(400, sdkMessage, ""))), "erro HTTP do aparelho");
            require(Boolean.FALSE.equals(call("isPinPolicyViolation", new SimutException(400, sdkMessage))), "com código HTTP");
            require("de 4 a 8 caracteres, somente números (0-9)".equals(call("describePinPolicy", new PinPolicy(4, 8, 3, 0))), "política numérica");
            String alnum = (String) call("describePinPolicy", new PinPolicy(6, 10, 3, 1));
            require(alnum.startsWith("de 6 a 10 caracteres") && alnum.contains("letras de A a Z"), alnum);
        });

        check("ordem dos snapshots: o carimbo da sync do webhook é o do pedido, não o do fim da leitura (item 9)", () -> {
            Path d = Files.createTempDirectory("lab-probe-order");
            Object server = newServer(d);
            String uid = "SIMU000000000001";
            Method persist = instanceMethod("persistSnapshot", 4);
            Method sinkFor = instanceMethod("webhookSnapshotSink", 2); // (uid, carimbo do pedido da sync)
            long requestedAt = System.nanoTime();
            // Um pedido do painel que leu DEPOIS de a sync ser pedida grava o snapshot mais novo...
            require(Boolean.TRUE.equals(persist.invoke(server, uid, snapshotWithCfg(uid, "NEW00001"), "painel", requestedAt + 5_000_000L)), "painel");
            // ...e o callback atrasado da sync (a thread dela ficou parada) chega com o que ela leu antes: não pode vencer.
            @SuppressWarnings("unchecked")
            Consumer<DeviceSnapshot> sink = (Consumer<DeviceSnapshot>) sinkFor.invoke(server, uid, requestedAt);
            sink.accept(snapshotWithCfg(uid, "OLD00001"));
            String db = Files.readString(d.resolve("db_state.json"));
            require(db.contains("NEW00001") && !db.contains("OLD00001"), "o snapshot lido antes ficou como o mais novo");
            // Controle: sem nada mais novo gravado, o snapshot da sync entra.
            Path d2 = Files.createTempDirectory("lab-probe-order2");
            Object other = newServer(d2);
            @SuppressWarnings("unchecked")
            Consumer<DeviceSnapshot> sink2 = (Consumer<DeviceSnapshot>) sinkFor.invoke(other, uid, requestedAt);
            sink2.accept(snapshotWithCfg(uid, "SYNC0001"));
            require(Files.readString(d2.resolve("db_state.json")).contains("SYNC0001"), "a sync sozinha deveria gravar");
        });

        check("ordem dos snapshots: a leitura do painel é carimbada ANTES de ler (item 9)", () -> {
            Path d = Files.createTempDirectory("lab-probe-stamp");
            Object server = newServer(d);
            String uid = "SIMU000000000001";
            Method persist = instanceMethod("persistSnapshot", 4);
            Method readAndPersist = instanceMethod("readAndPersist", 3); // (uid, leitura, motivo)
            // Outra leitura que COMEÇOU depois desta e termina (e grava) enquanto esta ainda lê: a do carimbo mais novo vence.
            Supplier<DeviceSnapshot> read = () -> {
                try {
                    persist.invoke(server, uid, snapshotWithCfg(uid, "OTHER001"), "outra leitura", System.nanoTime());
                } catch (ReflectiveOperationException e) {
                    throw new IllegalStateException(e);
                }
                return snapshotWithCfg(uid, "OWN00001");
            };
            readAndPersist.invoke(server, uid, read, "painel");
            String db = Files.readString(d.resolve("db_state.json"));
            require(db.contains("OTHER001") && !db.contains("OWN00001"), "a leitura que começou antes venceu: " + db);
        });

        check("prazos do HttpServer: o lab define os que o operador não definiu e respeita os que ele definiu (item 4)", () -> {
            System.clearProperty("sun.net.httpserver.maxReqTime");
            System.clearProperty("sun.net.httpserver.maxRspTime");
            System.setProperty("sun.net.httpserver.idleInterval", "7"); // o operador já escolheu este
            call("configureHttpDeadlines");
            require("10".equals(System.getProperty("sun.net.httpserver.maxReqTime")), "maxReqTime: " + System.getProperty("sun.net.httpserver.maxReqTime"));
            require("120".equals(System.getProperty("sun.net.httpserver.maxRspTime")), "maxRspTime: " + System.getProperty("sun.net.httpserver.maxRspTime"));
            require("7".equals(System.getProperty("sun.net.httpserver.idleInterval")), "o valor do operador foi trocado");
        });

        check("pool HTTP: no máximo HTTP_MAX_THREADS threads, mesmo com muito mais tarefas bloqueadas (item 4)", () -> {
            ThreadPoolExecutor pool = (ThreadPoolExecutor) call("newHttpPool");
            CountDownLatch release = new CountDownLatch(1);
            int max = intConstant("HTTP_MAX_THREADS");
            int tasks = max * 6;
            for (int i = 0; i < tasks; i++) {
                pool.execute(() -> {
                    try {
                        release.await();
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                    }
                });
            }
            Thread.sleep(300);
            int threads = pool.getPoolSize();
            int queued = pool.getQueue().size();
            release.countDown();
            pool.shutdown();
            require(threads == max, "threads: " + threads);
            require(queued == tasks - threads, "na fila: " + queued);
        });

        check("db_state.json: gravação que falha lança, não conta como gravada e a próxima que der certo leva o estado mais novo (L1)", () -> {
            Path d = Files.createTempDirectory("lab-probe-writefail");
            Files.createDirectory(d.resolve("db_state.json.tmp")); // o nome pelo qual o lab grava é uma pasta: falha para qualquer usuário
            Object server = newServer(d);
            Method record = instanceMethod("recordWebhookEvent", 1);
            Method flush = instanceMethod("flushDbState", 1);
            Field writesField = SimutLabServer.class.getDeclaredField("dbWrites");
            writesField.setAccessible(true);
            String uid = "SIMU000000000001";
            long v1 = (Long) record.invoke(server, call("webhookEventRecord", "t1", uid, "AAAA0001", null, "[{\"n\":\"um\"}]"));
            long v2 = (Long) record.invoke(server, call("webhookEventRecord", "t2", uid, "AAAA0001", null, "[{\"n\":\"dois\"}]"));
            for (long version : new long[] {v1, v2, v2}) { // o que não foi gravado não vira "gravado": nem a versão que a falha já tentou
                try {
                    flush.invoke(server, version);
                } catch (InvocationTargetException e) {
                    Throwable cause = e.getCause();
                    require(cause.getClass().getSimpleName().equals("DbStateWriteException"), "veio " + cause);
                    require(cause.getMessage().contains("db_state.json") && cause.getMessage().contains(d.toString()), "mensagem: " + cause.getMessage());
                    continue;
                }
                throw new AssertionError("a gravação falhou e o flush voltou como se o arquivo estivesse em dia (versão " + version + ")");
            }
            require((Long) writesField.get(server) == 0L, "nenhuma gravação deveria ter sido contada");
            require(!Files.exists(d.resolve("db_state.json")), "não deveria haver arquivo");
            Files.delete(d.resolve("db_state.json.tmp"));
            flush.invoke(server, v1); // a próxima que der certo leva o estado MAIS novo: os dois eventos
            String text = Files.readString(d.resolve("db_state.json"));
            require(text.contains("\"um\"") && text.contains("\"dois\""), "o arquivo não tem o estado mais novo: " + text);
            require((Long) writesField.get(server) == 1L, "uma gravação contada: " + writesField.get(server));
        });

        check("persistSnapshot: a falha de gravação sobe a quem chamou e o snapshot não se perde (L1)", () -> {
            Path d = Files.createTempDirectory("lab-probe-persistfail");
            Files.createDirectory(d.resolve("db_state.json.tmp"));
            Object server = newServer(d);
            Method persist = instanceMethod("persistSnapshot", 4);
            String uid = "SIMU000000000001";
            try {
                persist.invoke(server, uid, snapshotWithCfg(uid, "MEM00001"), "teste", 2_000L);
                throw new AssertionError("a falha de gravação não chegou a quem pediu o snapshot");
            } catch (InvocationTargetException e) {
                require(e.getCause().getClass().getSimpleName().equals("DbStateWriteException"), "veio " + e.getCause());
            }
            Files.delete(d.resolve("db_state.json.tmp"));
            require(Boolean.TRUE.equals(persist.invoke(server, uid, snapshotWithCfg(uid, "MEM00002"), "depois", 3_000L)), "o seguinte deveria gravar");
            require(Files.readString(d.resolve("db_state.json")).contains("MEM00002"), "o arquivo não tem o snapshot mais novo");
        });

        check("db_state.json: a mensagem da falha diz o motivo, a pasta e o que fazer (L1)", () -> {
            Path dataDir = Path.of("/dados/lab");
            String denied = (String) call("describeDbWriteFailure", dataDir, new java.nio.file.AccessDeniedException("/dados/lab/db_state.json.tmp"));
            require(denied.contains("db_state.json") && denied.contains("permissão de escrita") && denied.contains("/dados/lab")
                && denied.contains("sincronize"), denied);
            String full = (String) call("describeDbWriteFailure", dataDir, new java.nio.file.FileSystemException("/x", null, "No space left on device"));
            require(full.contains("No space left on device") && full.contains("/dados/lab") && !full.contains("permissão"), full);
            String plain = (String) call("describeDbWriteFailure", dataDir, new IOException("falha qualquer"));
            require(plain.contains("falha qualquer"), plain);
            String bare = (String) call("describeDbWriteFailure", dataDir, new java.nio.file.NoSuchFileException("/dados/lab/db_state.json.tmp"));
            require(bare.contains("NoSuchFileException"), bare);
        });

        check("conexão que cai no meio do corpo: uma linha no log, sem pilha; falha inesperada de verdade continua com a pilha (L5)", () -> {
            Object server = newServer(dir);
            DroppedBodyExchange dropped = new DroppedBodyExchange(new IOException("connection closed before all data received"));
            String droppedLog = stderrOf(server, dropped);
            String[] lines = droppedLog.strip().split("\\R");
            require(lines.length == 1, "esperava uma linha e vieram " + lines.length + ": " + droppedLog);
            require(!droppedLog.contains("\tat ") && droppedLog.contains("no meio do corpo de POST /webhook/simut")
                && droppedLog.contains("connection closed before all data received"), droppedLog);
            require(dropped.status == 500 && dropped.closed, "a troca devia ser respondida e fechada: " + dropped.status);
            UnexpectedFailureExchange unexpected = new UnexpectedFailureExchange();
            String unexpectedLog = stderrOf(server, unexpected);
            require(unexpectedLog.contains("falha inesperada simulada pelo teste") && unexpectedLog.contains("\tat lab.SimutLabServer"),
                "a falha inesperada perdeu a pilha: " + unexpectedLog);
            require(unexpected.status == 500 && unexpected.closed, "a troca devia ser respondida e fechada: " + unexpected.status);
        });

        System.exit(failures == 0 ? 0 : 1);
    }
}
"""


# --------------------------------------------------------------------------------------------------
# Trabalhos lentos e independentes da pilha de teste (a sonda Java e os scripts, que compilam Java por conta
# própria): rodam em segundo plano, em paralelo ao backend, e os testes só conferem o resultado.
# --------------------------------------------------------------------------------------------------


class JobResult(NamedTuple):
    returncode: int
    output: str
    data: dict[str, Any]


_JOBS: dict[str, concurrent.futures.Future[JobResult]] = {}
_JOBS_LOCK = threading.Lock()
_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="job")


def process_alive(pid: int) -> bool:
    """Vivo de verdade: um zumbi tem linha de comando vazia."""
    try:
        return bool(Path(f"/proc/{pid}/cmdline").read_bytes().strip(b"\0"))
    except OSError:
        return False


def proc_starttime(pid: int) -> int:
    """Campo 22 de /proc/<pid>/stat: quando o processo nasceu, em ticks desde o boot. Lido aqui, em Python,
    para o teste não depender do bash dos scripts. O nome do processo (campo 2) vem entre parênteses e pode ter
    espaço e `)` dentro: os campos seguintes se contam a partir do ÚLTIMO `)`."""
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    return int(stat[stat.rindex(")") + 2 :].split()[19])


def read_pid_record(path: Path) -> tuple[int, int, int] | None:
    """Lê o `.pid` no formato `PID:STARTTIME:PORTA` que o start_lab.sh grava; `None` se estiver em outro formato."""
    parts = path.read_text(encoding="utf-8").strip().split(":")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def write_pid_record(path: Path, pid: int, starttime: int, port: int) -> None:
    path.write_text(f"{pid}:{starttime}:{port}\n", encoding="utf-8")


# Ocupa o lugar de um simulador: só dorme. Para o stop_lab.sh só conta a linha de comando e o instante de nascimento
# do processo, então um dorminhoco com a linha de comando certa prova mais (e mais depressa) que um simulador de verdade.
LOOKALIKE_SIMULATOR = """\
import ctypes
import os
import signal
import time

comm = os.environ.get("LOOKALIKE_COMM")
if comm:
    ctypes.CDLL(None).prctl(15, comm.encode(), 0, 0, 0)  # PR_SET_NAME: troca o nome do processo (campo 2 do stat)
if os.environ.get("LOOKALIKE_IGNORE_TERM"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # só o SIGKILL derruba: é o que o stop_lab.sh faz depois de 5 s
time.sleep(300)
"""


def spawn_lookalike(script: Path, port: int, comm: str | None = None, ignore_term: bool = False) -> subprocess.Popen[bytes]:
    """Processo com a linha de comando EXATA que o start_lab.sh dá a um simulador:
    `python3 <script> --host 127.0.0.1 --port <p> --uid ... --name ... --reboot-ms 300`."""
    script.parent.mkdir(parents=True, exist_ok=True)
    # Truncar o script entre dois Popen pode fazer o primeiro Python ler um programa vazio e sair com 0.
    if not script.exists() or script.read_text(encoding="utf-8") != LOOKALIKE_SIMULATOR:
        script.write_text(LOOKALIKE_SIMULATOR, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("LOOKALIKE_COMM", "LOOKALIKE_IGNORE_TERM")}
    if comm:
        env["LOOKALIKE_COMM"] = comm
    if ignore_term:
        env["LOOKALIKE_IGNORE_TERM"] = "1"
    proc = subprocess.Popen(  # noqa: S603,S607 - dorminhoco do próprio teste
        ["python3", str(script), "--host", "127.0.0.1", "--port", str(port), "--uid", UID1, "--name", "Camara-Fria-01",
         "--reboot-ms", "300"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, start_new_session=True,
    )  # fmt: skip
    _PROCS.append(proc)
    return proc


def make_root(name: str) -> Path:
    """Árvore mínima: lab/ (scripts, fonte, web), simulator/ e java/target/ com o JAR do SDK."""
    root = scratch_dir() / name
    (root / "lab").mkdir(parents=True)
    for script in ("start_lab.sh", "stop_lab.sh"):
        shutil.copy2(LAB_DIR / script, root / "lab" / script)
    shutil.copytree(LAB_DIR / "src", root / "lab" / "src")
    shutil.copytree(LAB_DIR / "web", root / "lab" / "web")
    (root / "simulator").mkdir()
    shutil.copy2(SIM_PY, root / "simulator" / "simut_sim.py")
    (root / "java" / "target").mkdir(parents=True)
    shutil.copy2(SDK_JAR, root / "java" / "target" / "simut-sdk-0.4.1.jar")
    return root


def run_script(
    root: Path, script: str, env: dict[str, str] | None = None, timeout: float = 120
) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    for var in ("SIMUT_SDK_JAR", "LAB_PORT", "SIM1_PORT", "SIM2_PORT", "LAB_BUILD_DIR", "LAB_LOCK_WAIT_SEC"):
        full_env.pop(var, None)
    full_env.update(env or {})
    return subprocess.run(  # noqa: S603
        ["bash", str(root / "lab" / script)],
        cwd="/", env=full_env, capture_output=True, text=True, timeout=timeout, check=False,
    )  # fmt: skip


def ports_env() -> tuple[dict[str, str], tuple[int, int, int]]:
    lab, sim1, sim2 = free_ports(3)
    return {"LAB_PORT": str(lab), "SIM1_PORT": str(sim1), "SIM2_PORT": str(sim2)}, (lab, sim1, sim2)


def pid_files(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "lab" / "build").glob("*.pid"))


def job_probe() -> JobResult:
    work = scratch_dir() / "probe"
    probe_classes = work / "classes"
    probe_classes.mkdir(parents=True)
    lab_classes = compiled_lab_classes()
    probe_src = work / "Probe.java"
    probe_src.write_text(PROBE_JAVA, encoding="utf-8")
    res = subprocess.run(  # noqa: S603
        ["javac", "--release", "17", "-encoding", "UTF-8", "-cp", f"{SDK_JAR}:{lab_classes}",
         "-d", str(probe_classes), str(probe_src)],
        capture_output=True, text=True, timeout=180, check=False,
    )  # fmt: skip
    if res.returncode != 0:
        return JobResult(res.returncode, "a sonda não compilou:\n" + res.stdout + res.stderr, {"compiled": False})
    run = subprocess.run(  # noqa: S603
        ["java", "-cp", f"{SDK_JAR}:{lab_classes}:{probe_classes}", "lab.Probe"],
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    failed = [line for line in run.stdout.splitlines() if line.startswith("FALHA")]
    return JobResult(run.returncode, run.stdout + run.stderr[-2000:], {"compiled": True, "failed": failed})


class _OldLabHandler(http.server.BaseHTTPRequestHandler):
    """Um "lab antigo" na porta: responde 200 JSON a tudo, como o que sobrou de uma execução anterior."""

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps({"ok": True, "port": self.connection.getsockname()[1]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


def job_busy() -> JobResult:
    """start_lab.sh com a porta do painel ocupada por um servidor que responde 200 a tudo."""
    root = make_root("busy")
    env, (lab_port, sim1, sim2) = ports_env()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", lab_port), _OldLabHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        res = run_script(root, "start_lab.sh", env, timeout=90)
        data = {
            "lab_port": lab_port,
            "owner_status": request(lab_port, "GET", "/", host=f"127.0.0.1:{lab_port}").status,
            "sims_listening": [port_accepts(sim1), port_accepts(sim2)],
            "pid_files": pid_files(root),
        }
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)
        kill_processes_mentioning(str(root))


def job_e2e() -> JobResult:
    """start_lab.sh com portas próprias, uso do lab subido e stop_lab.sh, tudo a partir de outro diretório."""
    root = make_root("e2e")
    env, (lab_port, sim1, sim2) = ports_env()
    data: dict[str, Any] = {"lab_port": lab_port, "sim_ports": [sim1, sim2]}
    try:
        res = run_script(root, "start_lab.sh", env)
        if res.returncode == 0:
            build = root / "lab" / "build"
            # O que o start_lab.sh gravou, ao lado do que o kernel diz do mesmo processo agora (lido em Python).
            records = {name: read_pid_record(build / f"{name}.pid") for name in ("server", "sim1", "sim2")}
            data["pid_records"] = {
                name: None if rec is None else {"pid": rec[0], "starttime": rec[1], "port": rec[2],
                                                "real_starttime": proc_starttime(rec[0])}
                for name, rec in records.items()
            }  # fmt: skip
            data["pid_raw"] = {name: (build / f"{name}.pid").read_text() for name in records}
            # O PID é o primeiro campo, no formato novo e no antigo (só o PID): o "morreu de verdade?" vale nos dois.
            pids = {name: int(raw.strip().split(":")[0]) for name, raw in data["pid_raw"].items()}
            data["health"] = request(lab_port, "GET", "/api/lab/health").json()
            data["devices"] = request(lab_port, "GET", "/api/lab/overview").json()["devices"]
            data["db_exists"] = (build / "db_state.json").is_file()
            # A trava existe e está LIVRE com o laboratório de pé: se um processo de fundo herdasse o descritor dela, ela ficaria
            # presa enquanto o laboratório vivesse e o stop_lab.sh esperaria para sempre.
            lock_file = build / ".lab.lock"
            data["lock_exists"] = lock_file.is_file()
            if lock_file.is_file():
                with lock_file.open("a") as handle:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        data["lock_free"] = True
                    except OSError:
                        data["lock_free"] = False
            stop = run_script(root, "stop_lab.sh", env={"LAB_LOCK_WAIT_SEC": "10"}, timeout=60)  # trava presa: desiste em 10 s, não em 120
            data["stop_returncode"] = stop.returncode
            data["stop_output"] = stop.stdout + stop.stderr
            try:
                wait_for(lambda: not any(port_accepts(p) for p in (lab_port, sim1, sim2)), "as 3 portas fecharem", timeout=15)
                data["ports_closed"] = True
            except AssertionError:
                data["ports_closed"] = False
            data["alive_after_stop"] = sorted(name for name, pid in pids.items() if process_alive(pid))
            data["pid_files"] = pid_files(root)
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        kill_processes_mentioning(str(root))


def job_javadies() -> JobResult:
    """start_lab.sh com um `java` que morre na hora: tudo que já subiu precisa ser derrubado."""
    root = make_root("javadies")
    env, (lab_port, sim1, sim2) = ports_env()
    bindir = scratch_dir() / "javadies-bin"
    bindir.mkdir()
    stub = bindir / "java"
    stub.write_text("#!/bin/sh\necho 'java de mentira: falha simulada' >&2\nexit 3\n")
    stub.chmod(0o755)
    env["PATH"] = f"{bindir}{os.pathsep}{os.environ['PATH']}"
    try:
        t0 = time.monotonic()
        res = run_script(root, "start_lab.sh", env)
        data = {
            "elapsed": time.monotonic() - t0,
            "listening": [port_accepts(p) for p in (lab_port, sim1, sim2)],
            "pid_files": pid_files(root),
        }
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        kill_processes_mentioning(str(root))


FLOOD_CONNECTIONS = 300  # basta para separar um pool com teto de uma thread por conexão (a medição datada está em docs/VERIFICATION.md)

# Orçamento de threads da inundação: quanto a JVM do lab pode ganhar do repouso ao pico. É a soma de três tetos, e o teste
# confere ou lê dois deles em vez de confiar num número copiado:
#   FLOOD_POOL_THREADS  o teto do pool HTTP; o teste confere que é o HTTP_MAX_THREADS do SimutLabServer.java, então mudar o
#                       teto exige remedir e atualizar este orçamento na mesma alteração (marca d'água, não número que segue sozinho);
#   ParallelGCThreads   os trabalhadores do GC que o G1 cria sob carga: crescem com as CPUs, então o valor vem da própria JVM
#                       (-XX:+PrintFlagsFinal), não de uma constante;
#   FLOOD_JIT_SLACK     folga para as threads de compilação do JIT, que nascem e morrem conforme a carga.
# Medido em 2026-12-09 (JDK 25, 16 CPUs) em 21 rodadas: 9 do trabalho sozinho, 5 dentro da suíte inteira e 7 com as threads contadas por
# família. Repouso 30; pico de +40 a +43; ao fim da inundação (14 rodadas o mediram) de +40 a +42. Nas 7 rodadas com famílias o pool deu
# +31 (já havia 1 no repouso), o GC +12 (1 -> 13, o ParallelGCThreads desta máquina), as demais threads +0 e o JIT de -3 a -1 (5 no
# repouso, de 2 a 4 no pico; o teto dele aqui é CICompilerCount = 12). O maior total visto, +43, é o pool mais o GC: nenhuma rodada viu o
# JIT acima do repouso. Orçamento desta máquina: 32 + 13 + 3 = 48, cinco acima do maior pico visto; a folga de 3 cobre o JIT subir, sem
# dobrar o orçamento. Um pool sem teto cria uma thread por conexão: passaria de 300.
FLOOD_POOL_THREADS = 32
FLOOD_JIT_SLACK = 3


def lab_source_int(name: str) -> int:
    """Valor de uma constante `static final int` do SimutLabServer.java sob teste, lido da fonte que o lab compila."""
    source = (LAB_DIR / "src" / "lab" / "SimutLabServer.java").read_text(encoding="utf-8")
    match = re.search(rf"\bstatic final int {name}\s*=\s*(\d+)\s*;", source)
    if match is None:
        raise AssertionError(f"não achei `static final int {name} = <número>;` em SimutLabServer.java")
    return int(match.group(1))


def jvm_flag(name: str) -> int:
    """Opção numérica da JVM como ela a calcula nesta máquina (`java -XX:+PrintFlagsFinal`, a mesma `java` que sobe o lab)."""
    run = subprocess.run(  # noqa: S603,S607
        ["java", "-XX:+PrintFlagsFinal", "-version"], capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    match = re.search(rf"^\s*\w+\s+{name}\s+=\s+(\d+)", run.stdout, re.MULTILINE)
    if match is None:
        raise AssertionError(f"a JVM não informou {name} (java -XX:+PrintFlagsFinal -version, código {run.returncode})")
    return int(match.group(1))


def flood_thread_budget() -> dict[str, int]:
    parts = {"pool": FLOOD_POOL_THREADS, "gc": jvm_flag("ParallelGCThreads"), "jit": FLOOD_JIT_SLACK}
    parts["total"] = sum(parts.values())
    return parts


def jvm_threads(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
        if line.startswith("Threads:"):
            return int(line.split()[1])
    raise AssertionError(f"sem a linha Threads em /proc/{pid}/status")


def job_flood() -> JobResult:
    """Achado 4: muitas conexões com o pedido pela metade contra um lab com a configuração de fábrica (sem -D nenhum).
    O código anterior abria uma thread por conexão e nunca as fechava (a medição datada está em docs/VERIFICATION.md).
    Pilha própria: a inundação não pode atrapalhar os outros testes."""
    work = scratch_dir() / "flood"
    work.mkdir()
    stack = Stack(work)
    socks: list[socket.socket] = []
    try:
        stack.start()
        assert stack.lab is not None
        pid, port = stack.lab.proc.pid, stack.lab_port
        base = jvm_threads(pid)
        half_request = f"GET /api/lab/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n".encode()  # falta a linha em branco final
        for _ in range(FLOOD_CONNECTIONS):
            sock = socket.create_connection(("127.0.0.1", port), timeout=5)
            sock.sendall(half_request)
            socks.append(sock)
        t0 = time.monotonic()
        peak = base
        while time.monotonic() - t0 < 2.0:  # as threads só aparecem quando o despachante entrega cada conexão
            peak = max(peak, jvm_threads(pid))
            time.sleep(0.1)
        # Um pedido de verdade durante a inundação: fica na fila do pool até o JDK fechar as conexões paradas.
        health: dict[str, float] = {}

        def probe_health() -> None:
            start = time.monotonic()
            request(port, "GET", "/api/lab/health", timeout=60)
            health["during"] = time.monotonic() - start

        prober = threading.Thread(target=probe_health)
        prober.start()
        open_socks = set(range(len(socks)))
        closed_at: dict[int, float] = {}
        deadline = t0 + 40.0
        while open_socks and time.monotonic() < deadline:
            readable, _, _ = select.select([socks[i] for i in open_socks], [], [], 0.5)
            for sock in readable:
                index = socks.index(sock)
                with contextlib.suppress(OSError):
                    sock.recv(65536)  # EOF ou reset: o servidor encerrou a conexão (qualquer resposta também conta)
                closed_at[index] = time.monotonic() - t0
                open_socks.discard(index)
        prober.join(60)
        threads_after = jvm_threads(pid)
        after = request(port, "GET", "/api/lab/health", timeout=10)
        data = {
            "budget": flood_thread_budget(), "pool_cap_in_source": lab_source_int("HTTP_MAX_THREADS"),
            "base": base, "peak": peak, "closed": len(closed_at), "total": len(socks),
            "first_closed_s": min(closed_at.values()) if closed_at else None,
            "last_closed_s": max(closed_at.values()) if closed_at else None,
            "threads_after": threads_after, "health_during_s": health.get("during"), "health_after": after.status,
        }  # fmt: skip
        return JobResult(0, json.dumps(data), data)
    finally:
        for sock in socks:
            sock.close()
        stack.stop()


def job_nosnap() -> JobResult:
    """Achado 10: lab que subiu com o aparelho 1 fora do ar (sem snapshot) e o touch-test. O código anterior presumia o
    alarme do slot 0 "ligado" sem snapshot e o ligava. A testemunha é o CRC do APARELHO (simulador), não o lab."""
    work = scratch_dir() / "nosnap"
    work.mkdir()
    stack = Stack(work)
    sim1_port, sim2_port = free_ports(2)
    stack.sim_ports = [sim1_port, sim2_port]  # nada escuta nelas quando o lab sobe: a sincronização inicial falha
    sim: subprocess.Popen[bytes] | None = None
    try:
        stack.compile()
        stack.start_lab()
        status_before = stack.device(UID1)["status"]
        sim = spawn(
            [sys.executable, str(SIM_PY), "--host", "127.0.0.1", "--port", str(sim1_port), "--uid", UID1,
             "--name", "Sem-Snapshot", "--reboot-ms", "300", "--quiet"],
            work / "sim-nosnap.log",
        )  # fmt: skip
        wait_for(lambda: request(sim1_port, "GET", "/_sim/state", timeout=2).json()["uid"] == UID1, "o simulador subir", timeout=20)
        # Alarme do slot 0 DESLIGADO no aparelho, pelo controle do simulador (sem --webhook-url: o lab não é avisado).
        edit = request(sim1_port, "POST", "/_sim/panel_edit", headers={"Content-Type": "application/json"},
                       body=json.dumps({"slot": 0, "active": False, "user": "teste"}).encode())  # fmt: skip
        cfg_before = request(sim1_port, "GET", "/_sim/state").json()["cfg"]
        resp = stack.api("POST", f"/api/lab/devices/{UID1}/sim/touch-test")
        cfg_after = request(sim1_port, "GET", "/_sim/state").json()["cfg"]
        slot0 = next((s for s in stack.device(UID1)["sensors"] if s["slot"] == 0), None)
        data = {
            "status_before": status_before, "edit_status": edit.status, "touch_status": resp.status, "touch_body": resp.text[:300],
            "cfg_before": cfg_before, "cfg_after": cfg_after, "alarm_after": None if slot0 is None else slot0["alarmsActive"],
        }  # fmt: skip
        return JobResult(0, json.dumps(data), data)
    finally:
        if sim is not None:
            terminate(sim)
        stack.stop()


def _clean_env(extra: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    for var in ("SIMUT_SDK_JAR", "LAB_PORT", "SIM1_PORT", "SIM2_PORT", "LAB_BUILD_DIR", "LAB_LOCK_WAIT_SEC"):
        env.pop(var, None)
    env.update(extra)
    return env


def job_twostarts() -> JobResult:
    """Achado 2: dois start_lab.sh ao mesmo tempo, mesma pasta de build e mesmas portas. Sem trava, a perdedora apagava os
    .pid da vencedora na limpeza e deixava simuladores órfãos."""
    root = make_root("twostarts")
    env, (lab_port, sim1, sim2) = ports_env()
    full_env = _clean_env(env)
    procs = [
        subprocess.Popen(  # noqa: S603,S607
            ["bash", str(root / "lab" / "start_lab.sh")], cwd="/", env=full_env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
        )  # fmt: skip
        for _ in range(2)
    ]
    try:
        outputs = [proc.communicate(timeout=180)[0] for proc in procs]
        codes = [proc.returncode for proc in procs]
        data: dict[str, Any] = {"codes": codes, "outputs": [o[-600:] for o in outputs]}
        data["pid_files"] = pid_files(root)
        data["listening"] = [port_accepts(p) for p in (lab_port, sim1, sim2)]
        data["health"] = request(lab_port, "GET", "/api/lab/health").json() if port_accepts(lab_port) else None
        # Cada .pid aponta para um processo VIVO: a vencedora não ficou sem registro dos próprios processos.
        build = root / "lab" / "build"
        data["recorded_alive"] = {
            name: (rec is not None and process_alive(rec[0]))
            for name in ("server", "sim1", "sim2")
            for rec in [read_pid_record(build / f"{name}.pid") if (build / f"{name}.pid").exists() else None]
        }  # fmt: skip
        stop = run_script(root, "stop_lab.sh", timeout=60)
        data["stop_returncode"] = stop.returncode
        data["stop_output"] = stop.stdout + stop.stderr
        with contextlib.suppress(AssertionError):
            wait_for(lambda: not processes_mentioning(str(root)), "nenhum processo da árvore sobrar", timeout=10)
        data["orphans"] = processes_mentioning(str(root))
        return JobResult(0, "\n".join(outputs), data)
    finally:
        for proc in procs:
            reap(proc)
        kill_processes_mentioning(str(root))


def job_wrapper() -> JobResult:
    """Achado 12: `java` embrulhado num script que acrescenta opções da JVM. O stop_lab.sh recusava o PID (a linha de comando
    deixava de ter 4 argumentos), apagava o .pid e dizia "encerrado" com o servidor ainda de pé."""
    root = make_root("wrapper")
    env, (lab_port, sim1, sim2) = ports_env()
    real_java = shutil.which("java")
    assert real_java, "java não está no PATH"
    bindir = scratch_dir() / "wrapper-bin"
    bindir.mkdir()
    stub = bindir / "java"
    stub.write_text(f'#!/bin/sh\nexec "{real_java}" -Xss1m -Dlab.wrapper=1 "$@"\n', encoding="utf-8")
    stub.chmod(0o755)
    env["PATH"] = f"{bindir}{os.pathsep}{os.environ['PATH']}"
    data: dict[str, Any] = {}
    try:
        res = run_script(root, "start_lab.sh", env)
        if res.returncode == 0:
            build = root / "lab" / "build"
            record = read_pid_record(build / "server.pid")
            assert record is not None
            data["server_argv"] = [a.decode() for a in Path(f"/proc/{record[0]}/cmdline").read_bytes().split(b"\0") if a]
            stop = run_script(root, "stop_lab.sh", timeout=60)
            data["stop_returncode"] = stop.returncode
            data["stop_output"] = stop.stdout + stop.stderr
            try:
                wait_for(lambda: not any(port_accepts(p) for p in (lab_port, sim1, sim2)), "as 3 portas fecharem", timeout=15)
                data["ports_closed"] = True
            except AssertionError:
                data["ports_closed"] = False
            data["server_alive_after_stop"] = process_alive(record[0])
            data["pid_files"] = pid_files(root)
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        kill_processes_mentioning(str(root))


def job_stalejar() -> JobResult:
    """Achado 11: o JAR do SDK só era gerado se não existisse (um JAR velho entrava em silêncio) e o script apagava
    java/target/classes, que é do java/build_and_test.sh e do Maven. Três subidas na mesma árvore, na ordem: JAR ausente,
    JAR em dia (controle: não regenera) e JAR mais velho que as fontes (regenera)."""
    root = make_root("stalejar")
    sources = root / "java" / "src" / "main" / "java"
    shutil.copytree(ROOT / "java" / "src" / "main" / "java", sources)  # copy2: as datas das fontes são preservadas
    jar = root / "java" / "target" / "simut-sdk-0.4.1.jar"
    sentinel = root / "java" / "target" / "classes" / "SENTINELA.txt"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("saída do java/build_and_test.sh: o start_lab.sh não pode apagar", encoding="utf-8")
    newest_source = max(f.stat().st_mtime for f in sources.rglob("*.java"))
    jar.unlink()
    env, _ports = ports_env()
    data: dict[str, Any] = {}

    def start_and_stop(label: str) -> None:
        res = run_script(root, "start_lab.sh", env)
        data[f"{label}_rc"] = res.returncode
        data[f"{label}_generated"] = "==> Gerando" in res.stdout
        data[f"{label}_output"] = (res.stdout + res.stderr)[-800:]
        if res.returncode == 0 and jar.is_file():
            with zipfile.ZipFile(jar) as archive:
                names = set(archive.namelist())
            data[f"{label}_has_client"] = "io/github/angelointj/simut/SimutClient.class" in names
            data[f"{label}_has_marker"] = "STALE_JAR_MARKER" in names
        data[f"{label}_sentinel"] = sentinel.is_file()
        run_script(root, "stop_lab.sh", timeout=60)

    try:
        start_and_stop("missing")  # JAR ausente: gera, sem tocar em java/target/classes
        jar_stamp = jar.stat().st_mtime_ns
        start_and_stop("fresh")  # JAR recém-gerado, mais novo que as fontes: não regenera
        data["fresh_untouched"] = jar.stat().st_mtime_ns == jar_stamp
        with zipfile.ZipFile(jar, "a") as archive:
            archive.writestr("STALE_JAR_MARKER", "este JAR é de antes das fontes atuais")
        os.utime(jar, (newest_source - 3600, newest_source - 3600))  # mais velho que a fonte mais nova
        start_and_stop("stale")  # JAR velho: regenera (o marcador some)
        return JobResult(0, json.dumps(data), data)
    finally:
        kill_processes_mentioning(str(root))


class _CountingProxy(http.server.BaseHTTPRequestHandler):
    """Faz o papel de um proxy de ambiente: conta cada pedido que chega e responde 502."""

    hits: list[str] = []  # noqa: RUF012 - compartilhado de propósito entre as instâncias do manipulador

    def _any(self) -> None:
        _CountingProxy.hits.append(f"{self.command} {self.path}")
        self.send_response(502)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = do_CONNECT = _any  # noqa: N815

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


def job_proxy() -> JobResult:
    """Achado 3: a sonda de prontidão do start_lab.sh obedecia http_proxy/HTTP_PROXY. Com um proxy no ambiente e sem no_proxy,
    nunca confirmava o serviço local e derrubava processos saudáveis (o código anterior falhava em 20 s)."""
    root = make_root("proxy")
    env, _ports = ports_env()
    _CountingProxy.hits = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _CountingProxy)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    proxy_url = f"http://127.0.0.1:{server.server_address[1]}"
    env.update(http_proxy=proxy_url, HTTP_PROXY=proxy_url, https_proxy=proxy_url, HTTPS_PROXY=proxy_url, no_proxy="", NO_PROXY="")
    try:
        res = run_script(root, "start_lab.sh", env, timeout=150)
        data: dict[str, Any] = {"proxy_hits": list(_CountingProxy.hits)}
        if res.returncode == 0:
            stop = run_script(root, "stop_lab.sh", timeout=60)
            data["stop_returncode"] = stop.returncode
            data["stop_output"] = stop.stdout + stop.stderr
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)
        kill_processes_mentioning(str(root))


def job_sigkill() -> JobResult:
    """Mutante que sobreviveu na revisão de 2026-12-09: o `kill -KILL` do stop_lab.sh nunca era exercitado. Um processo com a
    linha de comando de um simulador do lab que IGNORA o SIGTERM só sai pelo SIGKILL, depois dos 5 s de espera."""
    root = make_root("sigkill")
    build = root / "lab" / "build"
    build.mkdir()
    port = free_ports(1)[0]
    stubborn = spawn_lookalike(root / "simulator" / "simut_sim.py", port, ignore_term=True)
    try:
        wait_for(lambda: Path(f"/proc/{stubborn.pid}/cmdline").read_bytes().strip(b"\0") != b"", "o processo existir")
        time.sleep(0.5)  # o Python precisa instalar o SIG_IGN antes de o stop mandar o SIGTERM
        write_pid_record(build / "sim1.pid", stubborn.pid, proc_starttime(stubborn.pid), port)
        t0 = time.monotonic()
        res = run_script(root, "stop_lab.sh", timeout=60)
        data: dict[str, Any] = {
            "elapsed": time.monotonic() - t0,
            "stop_returncode": res.returncode,
            "stop_output": res.stdout + res.stderr,
            "process_returncode": stubborn.wait(10),
            "pid_files": pid_files(root),
        }
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        reap(stubborn)
        kill_processes_mentioning(str(root))


# Prazo curto da trava nos trabalhos de link simbólico. O stop que RECONHECE a trava herdada do start não espera por ela; o
# que não reconhece espera esse prazo e sai com 1. Com 5 s o defeito aparece em segundos, em vez de custar os 120 s do padrão.
SYMLINK_LOCK_WAIT_SEC = "5"


def _recorded_pids(build: Path) -> dict[str, int]:
    """PID de cada `.pid` no formato `PID:STARTTIME:PORTA`, por nome (o que não existe, ou está em outro formato, fica de fora)."""
    pids: dict[str, int] = {}
    for name in ("server", "sim1", "sim2"):
        record = read_pid_record(build / f"{name}.pid") if (build / f"{name}.pid").is_file() else None
        if record is not None:
            pids[name] = record[0]
    return pids


def _restart_on_symlinked_path(
    tag: str, entry: Path, build: Path, env: dict[str, str], ports: tuple[int, int, int], tokens: list[str]
) -> dict[str, Any]:
    """Sobe, reinicia sobre o laboratório de pé e pára, sempre chamando os scripts por `entry` (a árvore de scripts, que pode
    ser alcançada por um link simbólico). `build` é a pasta física dos `.pid`. O reinício é o `start_lab.sh` chamando o
    `stop_lab.sh` com a trava herdada; só o stop que a reconhece o conclui, e então o reinício termina em 0 com PIDs novos."""
    lab_port, sim1, sim2 = ports
    data: dict[str, Any] = {"tag": tag}
    first = run_script(entry, "start_lab.sh", env, timeout=200)
    data["first_rc"] = first.returncode
    data["first_output"] = (first.stdout + first.stderr)[-1200:]
    first_pids = _recorded_pids(build)
    data["first_pids"] = first_pids
    if first.returncode != 0:
        return data
    t0 = time.monotonic()
    restart = run_script(entry, "start_lab.sh", env, timeout=200)
    data["restart_elapsed"] = time.monotonic() - t0
    data["restart_rc"] = restart.returncode
    data["restart_output"] = (restart.stdout + restart.stderr)[-1200:]
    # O stop_lab.sh do reinício tem a stderr herdada do start (só a stdout vai para /dev/null): se ele esperou a trava e
    # desistiu, o erro dele está aqui. O texto vem da saída inteira, não da cauda.
    data["restart_stop_gave_up_on_lock"] = "continua mexendo" in restart.stdout + restart.stderr
    data["restart_pids"] = _recorded_pids(build)
    data["old_alive_after_restart"] = sorted(name for name, pid in first_pids.items() if process_alive(pid))
    data["restart_health"] = request(lab_port, "GET", "/api/lab/health").json() if port_accepts(lab_port) else None
    data["restart_listening"] = [port_accepts(p) for p in (lab_port, sim1, sim2)]
    stop = run_script(entry, "stop_lab.sh", env={**env, "LAB_LOCK_WAIT_SEC": "30"}, timeout=60)
    data["stop_rc"] = stop.returncode
    data["stop_output"] = stop.stdout + stop.stderr
    with contextlib.suppress(AssertionError):
        wait_for(lambda: not any(processes_mentioning(token) for token in tokens), "nenhum processo da árvore sobrar", timeout=10)
    return data


def job_symlink_build() -> JobResult:
    """Achado 1 da segunda revisão: o stop chamado pelo start reconhecia a trava herdada (descritor 9) comparando TEXTO, o
    caminho físico de `/proc/self/fd/9` contra o caminho lógico de LAB_BUILD_DIR. Com um link simbólico no caminho os dois
    diferem: o stop não reconhecia a trava que o próprio start segura, esperava LAB_LOCK_WAIT_SEC, saía com 1 e o reinício
    falhava com "porta já em uso". Aqui LAB_BUILD_DIR passa por um link: sobe, reinicia sobre o laboratório de pé e, por fim,
    falha uma subida de propósito (um `java` que morre), que só não deixa simuladores órfãos se o stop da limpeza também
    reconhecer a trava."""
    root = make_root("symlink-build")
    real = scratch_dir() / "symlink-build-real"
    real.mkdir()
    link = scratch_dir() / "symlink-build-link"
    link.symlink_to(real, target_is_directory=True)
    env, ports = ports_env()
    env.update(LAB_BUILD_DIR=str(link / "build"), LAB_LOCK_WAIT_SEC=SYMLINK_LOCK_WAIT_SEC)
    build = real / "build"
    try:
        data = _restart_on_symlinked_path("symlink-build", root, build, env, ports, [str(root)])
        if data["first_rc"] != 0:
            return JobResult(data["first_rc"], data["first_output"], data)
        # Subida que falha DEPOIS de os simuladores subirem: a limpeza (cleanup_on_failure) chama o stop com a trava herdada.
        bindir = scratch_dir() / "symlink-build-bin"
        bindir.mkdir()
        stub = bindir / "java"
        stub.write_text("#!/bin/sh\necho 'java de mentira: falha simulada' >&2\nexit 3\n")
        stub.chmod(0o755)
        t0 = time.monotonic()
        failed = run_script(root, "start_lab.sh", {**env, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"}, timeout=200)
        data["failed_elapsed"] = time.monotonic() - t0
        data["failed_rc"] = failed.returncode
        data["failed_output"] = (failed.stdout + failed.stderr)[-1200:]
        data["failed_listening"] = [port_accepts(p) for p in ports]
        data["failed_pid_files"] = sorted(p.name for p in build.glob("*.pid"))
        with contextlib.suppress(AssertionError):  # o stop da limpeza já esperou a porta; aqui só o kernel recolher os processos
            wait_for(lambda: not processes_mentioning(str(root)), "nenhum processo da árvore sobrar", timeout=10)
        data["failed_orphans"] = processes_mentioning(str(root))
        return JobResult(0, json.dumps(data), data)
    finally:
        kill_processes_mentioning(str(root))


def job_symlink_repo() -> JobResult:
    """O mesmo achado pelo outro caminho: o repositório inteiro é alcançado por um link simbólico e LAB_BUILD_DIR não existe
    (o padrão é `lab/build`, derivado do caminho lógico do próprio script)."""
    root = make_root("symlink-repo")
    link = scratch_dir() / "symlink-repo-link"
    link.symlink_to(root, target_is_directory=True)
    env, ports = ports_env()
    env["LAB_LOCK_WAIT_SEC"] = SYMLINK_LOCK_WAIT_SEC
    try:
        data = _restart_on_symlinked_path("symlink-repo", link, root / "lab" / "build", env, ports, [str(root), str(link)])
        return JobResult(data["first_rc"], data["first_output"], data)
    finally:
        kill_processes_mentioning(str(root))
        kill_processes_mentioning(str(link))


def job_buildjar() -> JobResult:
    """Suspeita 7 da segunda revisão: o start_lab.sh troca o JAR por rename "para quem lê nunca ver um arquivo pela metade", mas o
    java/build_and_test.sh deixava o `jar` gravar no caminho final. O `jar` do JDK grava num temporário em java.io.tmpdir, apaga
    o destino e tenta um rename; com o tmpdir em outro dispositivo (o /tmp é tmpfs nesta máquina) o rename falha com EXDEV e ele
    copia para o caminho final (medido com strace no JDK 17.0.21.1): o nome some, reaparece vazio e é escrito aos poucos, e um
    start concorrente o vê faltando ou pela metade. Roda a cópia do script numa árvore mínima, SEM fontes de teste: depois de
    empacotar, o `javac` dos testes não tem o que compilar e o script pára ali, de modo que só a troca do JAR é conferida.
    O efeito, lido do histórico do inotify: o nome do JAR só pode aparecer por rename (MOVED_TO), nunca por DELETE, CREATE ou
    MODIFY. Segundo cenário: um `jar` que cria o arquivo pedido e falha não pode tocar no JAR que já existia nem deixar temporário."""
    root = scratch_dir() / "buildjar"
    java = root / "java"
    java.mkdir(parents=True)
    shutil.copy2(ROOT / "java" / "build_and_test.sh", java / "build_and_test.sh")
    shutil.copy2(ROOT / "java" / "pom.xml", java / "pom.xml")  # o script lê dele a data que grava em cada entrada do JAR
    shutil.copytree(ROOT / "java" / "src" / "main", java / "src" / "main")
    (java / "src" / "test" / "java").mkdir(parents=True)
    target = java / "target"
    target.mkdir()
    jar_path = target / "simut-sdk-0.4.1.jar"
    old = b"JAR ANTIGO, INTEIRO\n" * 8192

    def build(extra_env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            ["bash", str(java / "build_and_test.sh")], cwd="/", env=_clean_env(extra_env),
            capture_output=True, text=True, timeout=240, check=False,
        )  # fmt: skip

    def jar_events(events_of: Callable[[], list[tuple[str, str]]]) -> list[str]:
        return [kinds for name, kinds in events_of() if name == jar_path.name]

    data: dict[str, Any] = {}
    jar_path.write_bytes(old)
    with watch_directory(target) as events_of:  # depois de escrever o JAR antigo: só conta o que o build fizer
        res = build({})
        data["ok_rc"] = res.returncode
        data["ok_output"] = (res.stdout + res.stderr)[-1500:]
        data["ok_packaged"] = "Packaging" in res.stdout and "Compiling integration tests" in res.stdout
        data["ok_jar_events"] = jar_events(events_of)
    data["ok_leftovers"] = sorted(p.name for p in target.glob("*.tmp.*"))
    try:
        with zipfile.ZipFile(jar_path) as archive:
            data["ok_jar_has_client"] = "io/github/angelointj/simut/SimutClient.class" in archive.namelist()
    except zipfile.BadZipFile:
        data["ok_jar_has_client"] = False

    bindir = scratch_dir() / "buildjar-bin"
    bindir.mkdir()
    stub = bindir / "jar"
    stub.write_text(
        '#!/bin/sh\nwhile [ "$#" -gt 0 ]; do if [ "$1" = "--file" ]; then out="$2"; fi; shift; done\n'
        'echo parcial > "$out"\nexit 1\n', encoding="utf-8")  # fmt: skip
    stub.chmod(0o755)
    jar_path.write_bytes(old)
    with watch_directory(target) as events_of:
        res = build({"JAR_BIN": str(stub)})
        data["fail_rc"] = res.returncode
        data["fail_output"] = (res.stdout + res.stderr)[-800:]
        data["fail_jar_events"] = jar_events(events_of)
    data["fail_jar_intact"] = jar_path.read_bytes() == old
    data["fail_leftovers"] = sorted(p.name for p in target.glob("*.tmp.*"))
    return JobResult(0, json.dumps(data), data)


def job_zeroports() -> JobResult:
    """Achado L6: porta com zero à esquerda. O script aceitava "08090" (aritmética `10#`), mas esperava ler "08090" de volta no campo
    `port` do health, que traz 8090: nunca dizia "pronto" e, passados 40 s, derrubava o laboratório saudável. Agora a variável volta
    de `check_port_number` sem os zeros. Três coisas: a subida com as três portas escritas com zeros, a mesma porta escrita de dois
    jeitos (a comparação de portas repetidas é por texto e as deixava passar) e os valores que a validação tem de recusar."""
    root = make_root("zeroports")
    _env, (lab_port, sim1, sim2) = ports_env()
    padded = {"LAB_PORT": f"0{lab_port}", "SIM1_PORT": f"00{sim1}", "SIM2_PORT": f"0{sim2}"}
    data: dict[str, Any] = {"lab_port": lab_port}
    try:
        res = run_script(root, "start_lab.sh", padded)
        if res.returncode == 0:
            build = root / "lab" / "build"
            data["pid_ports"] = {name: (build / f"{name}.pid").read_text(encoding="utf-8").strip().split(":")[-1] for name in ("server", "sim1", "sim2")}
            data["expected_pid_ports"] = {"server": str(lab_port), "sim1": str(sim1), "sim2": str(sim2)}
            data["health"] = request(lab_port, "GET", "/api/lab/health").json()
            stop = run_script(root, "stop_lab.sh", timeout=60)
            data["stop_rc"] = stop.returncode
            data["stop_output"] = stop.stdout + stop.stderr
            with contextlib.suppress(AssertionError):
                wait_for(lambda: not any(port_accepts(p) for p in (lab_port, sim1, sim2)), "as 3 portas fecharem", timeout=15)
            data["listening_after_stop"] = [port_accepts(p) for p in (lab_port, sim1, sim2)]
        clash = run_script(root, "start_lab.sh", {"LAB_PORT": f"0{lab_port}", "SIM1_PORT": str(lab_port), "SIM2_PORT": str(sim2)})
        data["clash_rc"] = clash.returncode
        data["clash_output"] = (clash.stdout + clash.stderr)[-600:]
        data["clash_listening"] = [port_accepts(p) for p in (lab_port, sim1, sim2)]
        data["clash_pid_files"] = pid_files(root)
        bad_values = {"só zeros": "00000", "zero": "0", "acima do máximo": "65536", "acima do máximo, com zeros": "065536",
                      "enrolado em 64 bits (vale 8090 na aritmética do bash)": "18446744073709559706"}  # fmt: skip
        data["refused"] = {
            label: run_script(root, "start_lab.sh", {"LAB_PORT": bad, "SIM1_PORT": str(sim1), "SIM2_PORT": str(sim2)}).returncode
            for label, bad in bad_values.items()
        }
        return JobResult(res.returncode, res.stdout + res.stderr, data)
    finally:
        kill_processes_mentioning(str(root))


JOB_FUNCS: dict[str, Callable[[], JobResult]] = {
    "zeroports": job_zeroports,
    "probe": job_probe,
    "symlinkbuild": job_symlink_build,
    "busy": job_busy,
    "e2e": job_e2e,
    "javadies": job_javadies,
    "flood": job_flood,
    "nosnap": job_nosnap,
    "twostarts": job_twostarts,
    "wrapper": job_wrapper,
    "stalejar": job_stalejar,
    "proxy": job_proxy,
    "sigkill": job_sigkill,
    "symlinkrepo": job_symlink_repo,
    "buildjar": job_buildjar,
}
JOB_FOR_TEST = {
    "test_sonda_java": "probe", "test_s15_": "symlinkbuild", "test_s2_": "busy", "test_s3_": "e2e", "test_s4_": "javadies",
    "test_flood": "flood", "test_nosnap": "nosnap", "test_s9_": "twostarts", "test_s10_": "wrapper",
    "test_s12_": "stalejar", "test_s13_": "proxy", "test_s14_": "sigkill", "test_s16_": "symlinkrepo",
    "test_s17_": "buildjar", "test_s18_": "zeroports",
}  # fmt: skip


def start_job(name: str) -> concurrent.futures.Future[JobResult]:
    with _JOBS_LOCK:
        if name not in _JOBS:
            _JOBS[name] = _POOL.submit(JOB_FUNCS[name])
        return _JOBS[name]


def job(name: str) -> JobResult:
    return start_job(name).result(timeout=300)


def _flatten(suite: Any) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


def load_tests(loader: unittest.TestLoader, tests: unittest.TestSuite, pattern: str | None) -> unittest.TestSuite:
    """Protocolo load_tests: dispara já na carga os trabalhos lentos dos testes selecionados (o `-k` vale),
    para correrem em paralelo ao backend em vez de somarem tempo no fim."""
    ids = " ".join(t.id() for t in _flatten(tests))
    for marker, name in JOB_FOR_TEST.items():
        if marker in ids:
            start_job(name)
    return tests


class ProbeTest(unittest.TestCase):
    def test_sonda_java_limites_do_parser_e_decisoes_dos_experimentos(self) -> None:
        res = job("probe")
        self.assertTrue(res.data["compiled"], res.output)
        self.assertEqual((res.returncode, res.data["failed"]), (0, []), res.output)


class StalledConnectionsTest(unittest.TestCase):
    def test_flood_conexoes_paradas_nao_criam_threads_sem_limite_e_sao_encerradas(self) -> None:
        res = job("flood")
        data = res.data
        self.assertEqual(data["total"], FLOOD_CONNECTIONS)
        budget = data["budget"]
        self.assertEqual(
            data["pool_cap_in_source"], FLOOD_POOL_THREADS,
            "o teto do pool no SimutLabServer.java mudou: meça de novo a inundação e atualize FLOOD_POOL_THREADS e o comentário do orçamento",
        )  # fmt: skip
        self.assertLess(budget["total"], FLOOD_CONNECTIONS, f"um orçamento de {budget['total']} threads não separa o pool limitado de uma thread por conexão")
        self.assertLessEqual(
            data["peak"] - data["base"], budget["total"],
            f"{FLOOD_CONNECTIONS} pedidos incompletos levaram a JVM de {data['base']} para {data['peak']} threads (orçamento {budget})",
        )  # fmt: skip
        self.assertEqual(data["closed"], data["total"], f"o servidor deixou conexões paradas abertas: {data}")
        self.assertLess(data["last_closed_s"], 25, f"as conexões paradas demoraram a ser encerradas: {data}")
        self.assertLessEqual(data["threads_after"] - data["base"], budget["total"], str(data))
        self.assertIsNotNone(data["health_during_s"], "o pedido feito durante a inundação nunca foi respondido")
        self.assertLess(data["health_during_s"], 25, f"o lab ficou sem responder: {data}")
        self.assertEqual(data["health_after"], 200)


class NoSnapshotTest(unittest.TestCase):
    def test_nosnap_touch_test_sem_snapshot_nao_liga_o_alarme_do_slot_0(self) -> None:
        data = job("nosnap").data
        self.assertIsNone(data["status_before"], "pré-condição: o lab deveria ter subido sem snapshot do aparelho 1")
        self.assertEqual(data["edit_status"], 200, "pré-condição: desligar o alarme do slot 0 no simulador")
        self.assertEqual(data["touch_status"], 200, data["touch_body"])
        self.assertEqual(data["cfg_after"], data["cfg_before"], "o touch-test mudou a configuração do aparelho")
        self.assertIs(data["alarm_after"], False, "o touch-test ligou o alarme do slot 0")


class SimulatorOfflineTest(unittest.TestCase):
    def test_sim_reset_and_panel_edit_return_502_when_simulator_is_offline(self) -> None:
        with tempfile.TemporaryDirectory(prefix="simut-lab-offline-") as tmp:
            work = Path(tmp)
            stack = Stack(work)
            stack.sim_ports = free_ports(2)
            stack.compile()
            stack.lab = stack.start_lab()
            try:
                cases: tuple[tuple[str, dict[str, Any] | None], ...] = (
                    (f"/api/lab/devices/{UID1}/sim/reset", None),
                    (
                        f"/api/lab/devices/{UID1}/sim/panel-edit",
                        {"slot": 0, "temp": [3.0, 7.0], "maint": 300, "user": "display"},
                    ),
                )
                for path, body in cases:
                    with self.subTest(path=path):
                        resp = stack.api("POST", path, body)
                        self.assertEqual(resp.status, 502, resp.text[:300])
                        err = resp.json()
                        self.assertEqual(err.get("type"), "SimulatorError", err)
                        msg = str(err.get("error", ""))
                        self.assertIn("não respondeu", msg)
                        self.assertIn("start_lab.sh", msg)
                        self.assertNotIn("(null)", msg)
                        self.assertNotIn("Erro interno no servidor", resp.text)

                sync = stack.api("POST", f"/api/lab/devices/{UID1}/sync")
                self.assertEqual(sync.status, 502, sync.text[:300])
                self.assertEqual(sync.json().get("type"), "SimutException", sync.text[:300])
                self.assertEqual(stack.api("GET", "/api/lab/health").status, 200)

                overview = stack.api("GET", "/api/lab/overview")
                self.assertEqual(overview.status, 200, overview.text[:300])
                trace = overview.json()["traceLog"]
                for method in ("POST /_sim/reset", "POST /_sim/panel_edit"):
                    entries = [t for t in trace if t["sdkMethod"] == method]
                    self.assertEqual(len(entries), 1, method)
                    self.assertFalse(entries[0]["ok"], entries[0])
                    self.assertIn("não respondeu", entries[0]["summary"])

                log = stack.lab_log
                self.assertNotIn("ConnectException", log)
                self.assertNotIn("Erro interno", log)
            finally:
                stack.stop()


# --------------------------------------------------------------------------------------------------
# Scripts start_lab.sh e stop_lab.sh, numa cópia da árvore (nunca tocam em lab/build de verdade)
# --------------------------------------------------------------------------------------------------


class ScriptsTest(unittest.TestCase):
    def test_stop_continua_se_cmdline_falhar_durante_a_leitura(self) -> None:
        root = make_root("cmdline-read-error")
        build = root / "lab" / "build"
        build.mkdir()
        # Um diretório passa em -r e abre, mas read falha. Reproduz o erro depois da abertura
        # sem depender de acertar o instante em que o processo sai durante a consulta a /proc.
        script = root / "lab" / "stop_lab.sh"
        source = script.read_text(encoding="utf-8")
        self.assertIn("/proc/$1/cmdline", source)
        script.write_text(source.replace("/proc/$1/cmdline", "${BUILD_DIR}"), encoding="utf-8")
        proc = subprocess.Popen(["sleep", "300"])  # noqa: S603,S607
        self.addCleanup(reap, proc)
        write_pid_record(build / "server.pid", proc.pid, proc_starttime(proc.pid), free_ports(1)[0])
        (build / "sim1.pid").write_text("inválido", encoding="utf-8")
        res = run_script(root, "stop_lab.sh", timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIsNone(proc.poll(), "sem confirmar a linha de comando, o stop deve preservar o processo")
        self.assertIn(str(proc.pid), res.stderr)
        self.assertEqual(pid_files(root), [])

    def test_s1_stop_lab_so_encerra_o_processo_que_o_start_lab_iniciou(self) -> None:
        """O `.pid` guarda PID e starttime. Um PID reaproveitado tem OUTRO starttime, mesmo quando a linha de comando
        do novo dono cita o simulador (um `tail -f simut_sim.py`, ou um simulador iniciado à mão): não é morto."""
        root = make_root("stop")
        self.addCleanup(kill_processes_mentioning, str(root))
        build = root / "lab" / "build"
        build.mkdir()
        port = free_ports(1)[0]
        alien = subprocess.Popen(["sleep", "300"])  # noqa: S603,S607 - processo do "usuário", sem relação com o lab
        twin = spawn_lookalike(root / "simulator" / "simut_sim.py", port)  # mesma linha de comando de um simulador do lab
        self.addCleanup(reap, alien)
        self.addCleanup(reap, twin)
        # O número de cada .pid foi reaproveitado: o starttime gravado é o do processo ANTIGO, que já não existe.
        write_pid_record(build / "server.pid", alien.pid, proc_starttime(alien.pid) - 7, port)
        write_pid_record(build / "sim1.pid", twin.pid, proc_starttime(twin.pid) + 7, port)
        (build / "sim2.pid").write_text("não-é-número\n")
        res = run_script(root, "stop_lab.sh", timeout=30)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIsNone(alien.poll(), "o stop_lab.sh matou um processo que não é do laboratório")
        self.assertIsNone(twin.poll(), "o stop_lab.sh matou um processo de outro starttime só porque a linha de comando cita o simulador")
        self.assertIn(str(alien.pid), out, "o aviso deveria citar o PID preservado")
        self.assertIn(str(twin.pid), out, "o aviso deveria citar o PID preservado")
        self.assertEqual(pid_files(root), [], "os .pid velhos deveriam ser apagados")
        # Controle negativo: o MESMO processo, agora com o starttime certo gravado, é encerrado. Só o starttime mudou.
        write_pid_record(build / "sim1.pid", twin.pid, proc_starttime(twin.pid), port)
        res = run_script(root, "stop_lab.sh", timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(twin.wait(10), -signal.SIGTERM, "o processo do laboratório deveria ter recebido SIGTERM")
        self.assertIsNone(alien.poll(), "o processo alheio continua de pé")
        self.assertEqual(pid_files(root), [])

    def test_s1b_stop_lab_confere_tambem_a_linha_de_comando_do_laboratorio(self) -> None:
        """Mesmo com PID e starttime batendo, a linha de comando precisa ser a do lab (argumentos inteiros, não um
        trecho de texto): cada caso abaixo tem o starttime CERTO e erra uma só coisa."""
        root = make_root("stop-argv")
        self.addCleanup(kill_processes_mentioning, str(root))
        build = root / "lab" / "build"
        build.mkdir()
        port, other_port = free_ports(2)
        sim_script = root / "simulator" / "simut_sim.py"
        foreign_script = scratch_dir() / "stop-argv-outra-arvore" / "simulator" / "simut_sim.py"
        alien = subprocess.Popen(["sleep", "300"])  # noqa: S603,S607
        first = spawn_lookalike(sim_script, port)
        # O primeiro interpretador ainda pode estar abrindo o script quando o segundo é lançado.
        # Marcar o mtime detecta a regravação mesmo quando nenhum processo viu o arquivo vazio.
        os.utime(sim_script, (1, 1))
        stamp = sim_script.stat().st_mtime_ns
        procs = {
            "ok": first,
            "outra árvore": spawn_lookalike(foreign_script, port),
            "outra porta": spawn_lookalike(sim_script, other_port),
        }
        self.addCleanup(reap, alien)
        for proc in procs.values():
            self.addCleanup(reap, proc)
        self.assertEqual(sim_script.stat().st_mtime_ns, stamp, "o segundo lançamento regravou o script em uso")
        cases = {
            # rótulo: (arquivo, conteúdo do .pid, processo que tem de continuar vivo)
            "processo alheio (sleep) tratado como o servidor":
                ("server.pid", f"{alien.pid}:{proc_starttime(alien.pid)}:{port}\n", alien),
            "simulador iniciado à mão a partir de OUTRA árvore do repositório":
                ("sim1.pid", f"{procs['outra árvore'].pid}:{proc_starttime(procs['outra árvore'].pid)}:{port}\n", procs["outra árvore"]),
            "simulador desta árvore, mas em outra porta que a gravada":
                ("sim1.pid", f"{procs['outra porta'].pid}:{proc_starttime(procs['outra porta'].pid)}:{port}\n", procs["outra porta"]),
            "formato antigo, só o PID (sem starttime não há prova)":
                ("sim1.pid", f"{procs['ok'].pid}\n", procs["ok"]),
        }  # fmt: skip
        for label, (name, content, survivor) in cases.items():
            with self.subTest(caso=label):
                (build / name).write_text(content, encoding="utf-8")
                res = run_script(root, "stop_lab.sh", timeout=30)
                out = res.stdout + res.stderr
                self.assertEqual(res.returncode, 0, out)
                self.assertIsNone(survivor.poll(), f"o stop_lab.sh matou um processo que não é o do laboratório:\n{out}")
                self.assertIn(str(survivor.pid), out, "o aviso deveria citar o PID preservado")
                self.assertEqual(pid_files(root), [], "o .pid que não vale deveria ser apagado")
        # Controle negativo: o processo com a linha de comando, o starttime e a porta certos é o único encerrado.
        ok = procs["ok"]
        write_pid_record(build / "sim1.pid", ok.pid, proc_starttime(ok.pid), port)
        res = run_script(root, "stop_lab.sh", timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(ok.wait(10), -signal.SIGTERM, "com tudo certo, o processo deveria ter recebido SIGTERM")
        for label, proc in [("sleep", alien), *[(k, p) for k, p in procs.items() if k != "ok"]]:
            self.assertIsNone(proc.poll(), f"o controle também matou o processo '{label}'")

    def test_s1c_stop_lab_le_o_starttime_de_processo_com_nome_estranho(self) -> None:
        """O nome do processo (campo 2 do stat) pode ter espaço e `)`; quem conta campos a partir do começo da linha
        erra o starttime e deixa o processo do lab de pé."""
        root = make_root("stop-comm")
        self.addCleanup(kill_processes_mentioning, str(root))
        build = root / "lab" / "build"
        build.mkdir()
        port = free_ports(1)[0]
        comm = "x) y (z 1 2"
        twin = spawn_lookalike(root / "simulator" / "simut_sim.py", port, comm=comm)
        self.addCleanup(reap, twin)
        wait_for(lambda: Path(f"/proc/{twin.pid}/comm").read_text().strip() == comm, "o processo trocar o próprio nome")
        stat = Path(f"/proc/{twin.pid}/stat").read_text()
        self.assertIn(f"({comm})", stat)  # o campo 2 do stat traz mesmo um `)` e espaços no meio
        write_pid_record(build / "sim1.pid", twin.pid, proc_starttime(twin.pid), port)
        res = run_script(root, "stop_lab.sh", timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(twin.wait(10), -signal.SIGTERM, "o starttime foi lido errado e o processo do lab ficou de pé")

    def test_s2_start_lab_recusa_porta_em_uso_e_nao_diz_pronto(self) -> None:
        res = job("busy")
        self.assertNotEqual(res.returncode, 0, "o script deveria falhar com a porta ocupada:\n" + res.output)
        self.assertNotIn("pronto", res.output.lower())
        self.assertIn(str(res.data["lab_port"]), res.output)
        self.assertEqual(res.data["owner_status"], 200, "o dono da porta foi atingido")
        self.assertEqual(res.data["sims_listening"], [False, False], "o script deixou simuladores de pé")
        self.assertEqual(res.data["pid_files"], [])

    def test_s3_start_lab_ponta_a_ponta_com_portas_proprias_e_stop_lab(self) -> None:
        res = job("e2e")
        data = res.data
        self.assertEqual(res.returncode, 0, res.output)
        self.assertIn("pronto", res.output.lower())
        self.assertEqual((data["health"]["ok"], data["health"]["port"]), (True, data["lab_port"]))
        self.assertEqual([d["port"] for d in data["devices"]], data["sim_ports"])
        self.assertTrue(all(d["status"] is not None for d in data["devices"]), "o Java não alcançou os simuladores nas portas dadas")
        self.assertTrue(data["db_exists"])
        # O que o start_lab.sh gravou em cada .pid (`PID:STARTTIME:PORTA`) é o que o kernel diz do processo: sem isso
        # o stop_lab.sh não reconheceria o próprio lab. O starttime esperado vem do /proc lido pelo teste, não do script.
        for name, port in (("server", data["lab_port"]), ("sim1", data["sim_ports"][0]), ("sim2", data["sim_ports"][1])):
            with self.subTest(pid_file=name):
                record = data["pid_records"][name]
                self.assertIsNotNone(record, f"{name}.pid não está no formato PID:STARTTIME:PORTA: {data['pid_raw'][name]!r}")
                self.assertEqual(record["starttime"], record["real_starttime"])
                self.assertEqual(record["port"], port)
        self.assertTrue(data["lock_exists"], "o start_lab.sh não criou a trava .lab.lock")
        self.assertTrue(data["lock_free"], "a trava ficou presa com o laboratório de pé: um processo de fundo herdou o descritor")
        self.assertEqual(data["stop_returncode"], 0, data.get("stop_output", ""))
        self.assertTrue(data["ports_closed"], "as portas continuaram abertas depois do stop_lab.sh")
        self.assertEqual(data["alive_after_stop"], [])
        self.assertEqual(data["pid_files"], [])

    def test_s4_start_lab_derruba_o_que_subiu_quando_o_java_morre(self) -> None:
        res = job("javadies")
        self.assertNotEqual(res.returncode, 0, res.output)
        self.assertNotIn("pronto", res.output.lower())
        self.assertLess(res.data["elapsed"], 60)
        self.assertEqual(res.data["listening"], [False, False, False], "sobrou algo escutando depois da falha")
        self.assertEqual(res.data["pid_files"], [], "pid velho depois da falha")

    # -- achados 2, 3, 11 e 12 da revisão de 2026-12-09 ----------------------------------------------

    @staticmethod
    def hold_lock(root: Path) -> Any:
        """Segura a trava do laboratório como o start_lab.sh a seguraria: um flock exclusivo em lab/build/.lab.lock."""
        build = root / "lab" / "build"
        build.mkdir(parents=True, exist_ok=True)
        handle = (build / ".lab.lock").open("a")
        fcntl.flock(handle, fcntl.LOCK_EX)
        return handle

    def test_s5_stop_lab_espera_a_trava_de_um_start_ou_stop_em_andamento(self) -> None:
        root = make_root("lock-stop")
        self.addCleanup(kill_processes_mentioning, str(root))
        ports, _ = ports_env()
        holder = self.hold_lock(root)
        self.addCleanup(holder.close)
        env = _clean_env({**ports, "LAB_LOCK_WAIT_SEC": "30"})
        proc = subprocess.Popen(  # noqa: S603,S607
            ["bash", str(root / "lab" / "stop_lab.sh")], cwd="/", env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        self.addCleanup(reap, proc)
        time.sleep(1.5)  # ausência só se prova observando: um stop sem trava terminaria em milissegundos
        self.assertIsNone(proc.poll(), "o stop_lab.sh não esperou a trava de um start/stop em andamento")
        holder.close()  # solta a trava
        out, _ = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("Nada registrado para encerrar", out)
        # Prazo curto e trava presa: desiste com erro, diz por quê e não afirma que encerrou.
        holder = self.hold_lock(root)
        self.addCleanup(holder.close)
        res = run_script(root, "stop_lab.sh", env={**ports, "LAB_LOCK_WAIT_SEC": "1"}, timeout=30)
        self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("trava", res.stderr)
        self.assertNotIn("encerrado", res.stdout)

    def test_s6_start_lab_recusa_subir_com_a_trava_tomada_e_nao_toca_em_nada(self) -> None:
        root = make_root("lock-start")
        self.addCleanup(kill_processes_mentioning, str(root))
        env, (lab_port, sim1, sim2) = ports_env()
        holder = self.hold_lock(root)
        self.addCleanup(holder.close)
        t0 = time.monotonic()
        res = run_script(root, "start_lab.sh", env, timeout=60)
        out = res.stdout + res.stderr
        self.assertNotEqual(res.returncode, 0, "o start_lab.sh subiu com outro start/stop segurando a trava:\n" + out)
        self.assertLess(time.monotonic() - t0, 10, "a segunda subida deveria sair na hora, não esperar")
        self.assertIn("trava", out)
        self.assertNotIn("pronto", out.lower())
        self.assertEqual(pid_files(root), [])
        self.assertEqual([port_accepts(p) for p in (lab_port, sim1, sim2)], [False, False, False])
        self.assertFalse((root / "lab" / "build" / "classes").exists(), "compilou apesar de não ter a trava")

    def test_s7_stop_lab_nao_diz_encerrado_quando_sobra_um_processo_na_porta_do_laboratorio(self) -> None:
        """O stop recusa um PID cuja linha de comando não é a do lab (apaga o .pid e avisa), mas a porta gravada continua
        escutando: dizer "encerrado" com código 0 era mentira. Agora diz a porta e sai com 1."""
        root = make_root("stop-survivor")
        self.addCleanup(kill_processes_mentioning, str(root))
        build = root / "lab" / "build"
        build.mkdir()
        port = free_ports(1)[0]
        listener = subprocess.Popen(  # noqa: S603
            [sys.executable, "-c",
             "import socket, sys, time\ns = socket.socket()\ns.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
             "s.bind(('127.0.0.1', int(sys.argv[1])))\ns.listen()\ntime.sleep(300)", str(port)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )  # fmt: skip
        _PROCS.append(listener)
        self.addCleanup(reap, listener)
        wait_for(lambda: port_accepts(port), "o processo alheio escutar na porta")
        # starttime CERTO, mas a linha de comando não é a de um servidor do lab: o stop o recusa (e o deixa vivo).
        write_pid_record(build / "server.pid", listener.pid, proc_starttime(listener.pid), port)
        res = run_script(root, "stop_lab.sh", timeout=30)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn(str(port), res.stderr)
        self.assertIn("continua em uso", res.stderr)
        self.assertNotIn("encerrado", res.stdout)
        self.assertIsNone(listener.poll(), "o stop_lab.sh matou um processo que não é do laboratório")
        self.assertEqual(pid_files(root), [], "o .pid que não vale deveria ser apagado")
        # Controle negativo: sem ninguém escutando na porta gravada, o mesmo registro velho é só limpeza (código 0).
        terminate(listener)
        wait_for(lambda: not port_accepts(port), "a porta ser liberada")
        write_pid_record(build / "server.pid", listener.pid, 1, port)
        res = run_script(root, "stop_lab.sh", timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("encerrado", res.stdout)

    @unittest.skipIf(os.getuid() == 0 or not Path("/proc/1/stat").exists() or os.stat("/proc/1").st_uid == os.getuid(),
                     "precisa de um processo de OUTRO usuário legível em /proc (aqui o PID 1 é do mesmo usuário ou está oculto)")  # fmt: skip
    def test_s8_stop_lab_recusa_um_processo_de_outro_usuario_pelo_dono_e_nao_pela_linha_de_comando(self) -> None:
        """Mutante que sobreviveu na revisão de 2026-12-09: o teste do dono (`stat -c %u`) nunca era exercitado. A revisão o
        deu como intestável sem um segundo usuário; o PID 1 (de root) serve: o starttime bate, e o aviso diz que a recusa
        foi pelo DONO. Sem a checagem, a recusa viria da linha de comando e o aviso diria outra coisa."""
        root = make_root("stop-owner")
        self.addCleanup(kill_processes_mentioning, str(root))
        build = root / "lab" / "build"
        build.mkdir()
        port = free_ports(1)[0]
        write_pid_record(build / "server.pid", 1, proc_starttime(1), port)
        res = run_script(root, "stop_lab.sh", timeout=30)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("o processo é de outro usuário", out)
        self.assertEqual(pid_files(root), [])

    def test_s9_dois_start_lab_ao_mesmo_tempo_deixam_um_laboratorio_inteiro_e_sem_orfaos(self) -> None:
        res = job("twostarts")
        data = res.data
        codes = sorted(data["codes"])
        self.assertEqual(codes[0], 0, f"nenhuma subida venceu: {data['codes']}\n{res.output[-1500:]}")
        self.assertNotEqual(codes[1], 0, f"as duas subidas disseram que venceram: {data['codes']}")
        loser = data["outputs"][data["codes"].index(codes[1])]
        self.assertIn("outro start_lab.sh", loser, "a perdedora deveria dizer que outra subida segura a trava")
        self.assertEqual(data["pid_files"], ["server.pid", "sim1.pid", "sim2.pid"], "a perdedora apagou os .pid da vencedora")
        self.assertEqual(data["recorded_alive"], {"server": True, "sim1": True, "sim2": True})
        self.assertEqual(data["listening"], [True, True, True])
        self.assertTrue(data["health"] and data["health"]["ok"])
        self.assertEqual(data["stop_returncode"], 0, data.get("stop_output", ""))
        self.assertEqual(data["orphans"], [], "sobraram processos da árvore depois do stop_lab.sh")

    def test_s10_stop_lab_encerra_o_java_embrulhado_por_script_que_acrescenta_opcoes_da_jvm(self) -> None:
        res = job("wrapper")
        data = res.data
        self.assertEqual(res.returncode, 0, res.output)
        self.assertIn("-Xss1m", data["server_argv"], "o embrulho não acrescentou argumentos: o teste não provaria nada")
        self.assertEqual(data["stop_returncode"], 0, data["stop_output"])
        self.assertTrue(data["ports_closed"], "as portas continuaram abertas depois do stop_lab.sh")
        self.assertFalse(data["server_alive_after_stop"], f"o servidor ficou órfão:\n{data['stop_output']}")
        self.assertEqual(data["pid_files"], [])

    def test_s12_start_lab_regenera_o_jar_velho_e_nao_apaga_java_target_classes(self) -> None:
        data = job("stalejar").data
        for label in ("missing", "fresh", "stale"):
            with self.subTest(subida=label):
                self.assertEqual(data[f"{label}_rc"], 0, data[f"{label}_output"])
                self.assertTrue(data[f"{label}_has_client"], "o JAR não tem o SDK")
                self.assertTrue(data[f"{label}_sentinel"], "o start_lab.sh apagou java/target/classes")
        self.assertTrue(data["missing_generated"], "sem JAR, o script deveria gerá-lo")
        self.assertFalse(data["fresh_generated"], "JAR em dia regenerado sem necessidade")
        self.assertTrue(data["fresh_untouched"])
        self.assertTrue(data["stale_generated"], "JAR mais velho que as fontes entrou em silêncio")
        self.assertFalse(data["stale_has_marker"], "o JAR velho continuou em uso")

    def test_s13_start_lab_confirma_a_prontidao_sem_passar_pelo_proxy_do_ambiente(self) -> None:
        res = job("proxy")
        self.assertEqual(res.returncode, 0, res.output)
        self.assertEqual(res.data["proxy_hits"], [], "a sonda de prontidão foi pelo proxy do ambiente")
        self.assertEqual(res.data.get("stop_returncode"), 0)

    def test_s14_stop_lab_manda_sigkill_ao_processo_que_ignora_o_sigterm(self) -> None:
        data = job("sigkill").data
        self.assertEqual(data["stop_returncode"], 0, data["stop_output"])
        self.assertIn("SIGKILL", data["stop_output"])
        self.assertEqual(data["process_returncode"], -signal.SIGKILL, "o processo não morreu pelo SIGKILL")
        self.assertGreaterEqual(data["elapsed"], 5.0, "o SIGKILL veio antes dos 5 s de espera pelo SIGTERM")
        self.assertEqual(data["pid_files"], [])

    # -- achado 1 da segunda revisão: a trava herdada pelo stop e os links simbólicos ----------------------------

    def check_restart_through_symlink(self, data: dict[str, Any]) -> None:
        """O reinício é o start chamando o stop com a trava herdada. Um stop que não a reconhece espera LAB_LOCK_WAIT_SEC,
        sai com 1 (o start ignora), a porta continua ocupada e o start desiste: o código de saída, os PIDs e a porta contam
        o que houve, e "não pagou o prazo" decorre deles (o stop que espera nunca ganha a trava, porque o start a segura)."""
        self.assertEqual(data["first_rc"], 0, data["first_output"])
        self.assertEqual(sorted(data["first_pids"]), ["server", "sim1", "sim2"], data["first_output"])
        self.assertEqual(data["restart_rc"], 0, "o reinício falhou:\n" + data["restart_output"])
        self.assertFalse(data["restart_stop_gave_up_on_lock"], "o stop do reinício esperou uma trava que o próprio start segura")
        self.assertEqual(data["old_alive_after_restart"], [], "o reinício deixou o laboratório antigo de pé")
        self.assertEqual(sorted(data["restart_pids"]), ["server", "sim1", "sim2"])
        for name, pid in data["first_pids"].items():
            self.assertNotEqual(data["restart_pids"][name], pid, f"{name}: o reinício não trocou o processo")
        self.assertEqual(data["restart_listening"], [True, True, True])
        self.assertTrue(data["restart_health"] and data["restart_health"]["ok"])
        self.assertEqual(data["stop_rc"], 0, data.get("stop_output", ""))

    def test_s15_stop_lab_reconhece_a_trava_do_start_com_lab_build_dir_atras_de_link_simbolico(self) -> None:
        data = job("symlinkbuild").data
        self.check_restart_through_symlink(data)
        # A limpeza de uma subida que falha (cleanup_on_failure) chama o stop com a mesma trava herdada: sem reconhecê-la, os
        # simuladores que já tinham subido ficam órfãos e escutando.
        self.assertNotEqual(data["failed_rc"], 0, data["failed_output"])
        self.assertNotIn("pronto", data["failed_output"].lower())
        self.assertEqual(data["failed_listening"], [False, False, False], "a limpeza da subida que falhou deixou algo escutando")
        self.assertEqual(data["failed_pid_files"], [], "pid velho depois da falha")
        self.assertEqual(data["failed_orphans"], [], "sobraram processos da árvore depois da subida que falhou")

    def test_s16_stop_lab_reconhece_a_trava_do_start_com_o_repositorio_atras_de_link_simbolico(self) -> None:
        self.check_restart_through_symlink(job("symlinkrepo").data)

    def test_s17_build_and_test_troca_o_jar_por_rename_como_o_start_lab(self) -> None:
        data = job("buildjar").data
        self.assertTrue(data["ok_packaged"], "o script não chegou a empacotar: o teste não provaria nada\n" + data["ok_output"])
        # Um leitor concorrente só vê o JAR inteiro se o nome dele só aparece por rename. DELETE, CREATE e MODIFY são as janelas
        # em que o JAR some, ou reaparece vazio e é escrito aos poucos.
        self.assertEqual(data["ok_jar_events"], ["MOVED_TO"], "o build mexeu no nome do JAR sem ser por rename")
        self.assertTrue(data["ok_jar_has_client"], "o JAR novo não está inteiro")
        self.assertEqual(data["ok_leftovers"], [], "o build deixou um temporário ao lado do JAR")
        self.assertNotEqual(data["fail_rc"], 0, "o build deveria falhar com o `jar` que falha:\n" + data["fail_output"])
        self.assertEqual(data["fail_jar_events"], [], "um empacotamento que falhou chegou a mexer no nome do JAR")
        self.assertTrue(data["fail_jar_intact"], "um empacotamento que falhou estragou o JAR que já existia")
        self.assertEqual(data["fail_leftovers"], [], "o empacotamento que falhou deixou um temporário")

    def test_s18_start_lab_aceita_porta_com_zero_a_esquerda_e_diz_pronto(self) -> None:
        """Achado L6: com `LAB_PORT=0NNNNN` o script validava a porta, mas esperava "0NNNNN" no campo `port` do health (que traz o número) e
        nunca dizia "pronto". As três portas voltam da validação sem os zeros: sobe, grava o `.pid` com o número, e a mesma porta escrita
        de dois jeitos é recusada na hora, antes de iniciar qualquer coisa."""
        res = job("zeroports")
        data = res.data
        self.assertEqual(res.returncode, 0, "o script não subiu com as portas escritas com zeros:\n" + res.output[-1500:])
        self.assertIn("pronto", res.output.lower())
        self.assertEqual(data["health"], {"ok": True, "port": data["lab_port"], "devices": 2})
        self.assertEqual(data["pid_ports"], data["expected_pid_ports"], "o .pid guardou a porta com os zeros")
        self.assertEqual(data["stop_rc"], 0, data.get("stop_output", ""))
        self.assertEqual(data["listening_after_stop"], [False, False, False])
        self.assertEqual(data["clash_rc"], 2, "a mesma porta escrita de dois jeitos deveria ser recusada na validação:\n" + data["clash_output"])
        self.assertIn("diferentes", data["clash_output"])
        self.assertEqual(data["clash_listening"], [False, False, False], "a recusa chegou depois de iniciar algo")
        self.assertEqual(data["clash_pid_files"], [])
        # Controle: o que a validação já recusava continua recusado (código 2), e o número que o bash enrola em 64 bits também.
        self.assertEqual(set(data["refused"].values()), {2}, data["refused"])

    def test_s19_start_and_stop_lab_validate_before_stopping_and_check_missing_pids(self) -> None:
        root = make_root("issue22")
        custom_build = root / "custom-build"
        lab_p, sim1_p, sim2_p = free_ports(3)
        base_env = {
            **os.environ,
            "LAB_PORT": str(lab_p),
            "SIM1_PORT": str(sim1_p),
            "SIM2_PORT": str(sim2_p),
            "LAB_BUILD_DIR": str(custom_build),
        }
        try:
            started = subprocess.run(
                ["bash", str(root / "lab" / "start_lab.sh")],
                cwd=str(root),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
            self.assertIn(f"LAB_BUILD_DIR={custom_build}", started.stdout)

            # 1. Invalid SIMUT_SDK_JAR fails without stopping the running lab.
            bad_jar = subprocess.run(
                ["bash", str(root / "lab" / "start_lab.sh")],
                cwd=str(root),
                env={**base_env, "SIMUT_SDK_JAR": str(root / "nonexistent.jar")},
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertNotEqual(bad_jar.returncode, 0)
            self.assertIn("SIMUT_SDK_JAR", bad_jar.stderr)
            self.assertEqual(request(lab_p, "GET", "/api/lab/health", timeout=2).status, 200)

            # 2. Privileged port (<1024) reports permission error (not "in use") and keeps lab alive.
            if os.geteuid() != 0:
                priv_port = subprocess.run(
                    ["bash", str(root / "lab" / "start_lab.sh")],
                    cwd=str(root),
                    env={**base_env, "LAB_PORT": "80"},
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertNotEqual(priv_port.returncode, 0)
                self.assertIn("sem permissão", priv_port.stderr)
                self.assertNotIn("já está em uso", priv_port.stderr)
                self.assertEqual(request(lab_p, "GET", "/api/lab/health", timeout=2).status, 200)

            # 3. Missing .pid files while ports are listening fails instead of claiming "encerrado".
            saved_pids: dict[Path, bytes] = {}
            for pid_file in custom_build.glob("*.pid"):
                saved_pids[pid_file] = pid_file.read_bytes()
                pid_file.unlink()
            no_pid_stop = subprocess.run(
                ["bash", str(root / "lab" / "stop_lab.sh")],
                cwd=str(root),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(no_pid_stop.returncode, 1, no_pid_stop.stdout + no_pid_stop.stderr)
            self.assertNotIn("Laboratório SIMUT encerrado", no_pid_stop.stdout)

            # Restore .pid files and stop cleanly.
            for pid_file, content in saved_pids.items():
                pid_file.write_bytes(content)
            clean_stop = subprocess.run(
                ["bash", str(root / "lab" / "stop_lab.sh")],
                cwd=str(root),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(clean_stop.returncode, 0, clean_stop.stdout + clean_stop.stderr)
            self.assertIn("Laboratório SIMUT encerrado.", clean_stop.stdout)

            # 4. With no .pid files and free ports, stop_lab.sh says nothing registered and exits 0.
            idle_stop = subprocess.run(
                ["bash", str(root / "lab" / "stop_lab.sh")],
                cwd=str(root),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(idle_stop.returncode, 0, idle_stop.stdout + idle_stop.stderr)
            self.assertIn("Nada registrado para encerrar", idle_stop.stdout)
        finally:
            subprocess.run(
                ["bash", str(root / "lab" / "stop_lab.sh")],
                cwd=str(root),
                env=base_env,
                capture_output=True,
                timeout=60,
                check=False,
            )


def find_node() -> Path | None:
    """Locate a Node.js binary (NODE_BIN, PATH, or ~/.nvm/versions/node/*/bin/node)."""
    candidates: list[str | None] = [
        os.environ.get("NODE_BIN"),
        shutil.which("node"),
    ]
    nvm_dir = Path.home() / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        def _ver_key(p: Path) -> tuple[int, ...]:
            return tuple(int(part) for part in re.findall(r"\d+", p.parent.parent.name))

        candidates.extend(str(p) for p in sorted(nvm_dir.glob("*/bin/node"), key=_ver_key, reverse=True))
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return Path(candidate)
    return None


class LabWebJsTests(unittest.TestCase):
    def test_inline_scripts_pass_node_syntax_check(self) -> None:
        node = find_node()
        self.assertIsNotNone(node, "Node.js not found (NODE_BIN, PATH, or ~/.nvm)")
        assert node is not None
        html = (LAB_DIR / "web" / "index.html").read_text(encoding="utf-8")
        blocks = InlineBlocks()
        blocks.feed(html)
        self.assertGreaterEqual(len(blocks.scripts), 2)

        with tempfile.TemporaryDirectory(prefix="simut-js-syntax-") as tmp:
            for idx, script in enumerate(blocks.scripts):
                js_file = Path(tmp) / f"block_{idx}.js"
                js_file.write_text(script, encoding="utf-8")
                done = subprocess.run([str(node), "--check", str(js_file)], capture_output=True, text=True, timeout=30, check=False)
                self.assertEqual(done.returncode, 0, f"SyntaxError in script block {idx}: {done.stderr}")

            # Negative control: invalid JavaScript syntax must fail node --check.
            bad_file = Path(tmp) / "bad.js"
            bad_file.write_text('"use strict";\nthis is not valid javascript;\n', encoding="utf-8")
            bad_done = subprocess.run([str(node), "--check", str(bad_file)], capture_output=True, text=True, timeout=30, check=False)
            self.assertNotEqual(bad_done.returncode, 0)

    def test_inline_script_contract_and_ui_behaviors(self) -> None:
        node = find_node()
        self.assertIsNotNone(node, "Node.js not found (NODE_BIN, PATH, or ~/.nvm)")
        assert node is not None
        index_html = LAB_DIR / "web" / "index.html"
        server_java = LAB_DIR / "src" / "lab" / "SimutLabServer.java"
        contract_mjs = LAB_DIR / "test_web_contract.mjs"

        done = subprocess.run(
            [str(node), str(contract_mjs), str(index_html), str(server_java)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

        # Negative control: mutating X-Requested-With header value must fail the contract test.
        with tempfile.TemporaryDirectory(prefix="simut-js-mutant-") as tmp:
            mutated = Path(tmp) / "index.html"
            text = index_html.read_text(encoding="utf-8")
            self.assertIn('"X-Requested-With": "SimutLab"', text)
            mutated.write_text(text.replace('"X-Requested-With": "SimutLab"', '"X-Requested-With": "Errado"', 1), encoding="utf-8")
            bad = subprocess.run(
                [str(node), str(contract_mjs), str(mutated), str(server_java)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertNotEqual(bad.returncode, 0, "Mutating X-Requested-With should fail the JS contract check")


if __name__ == "__main__":
    unittest.main(verbosity=2)
