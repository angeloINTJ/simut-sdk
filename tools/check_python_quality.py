#!/usr/bin/env python3
"""Python lint (ruff) and typing (mypy) gate over the Python files of the repository.

The tools are pinned (RUFF_VERSION, MYPY_VERSION) and run isolated from any configuration file:
`uvx <tool>@<pin>` first; a binary from PATH is accepted only when its `--version` equals the pin.
The files come from `git ls-files --cached --others --exclude-standard` (tracked + untracked-not-ignored).

--selftest proves the gate with the SAME commands and flags on throwaway files (a lint violation, a type
violation, hostile config files that would hide them), on fake binaries (version pin, uvx failing) and
through a subprocess on throwaway repositories (exit codes, order of the messages under a pipe).

Exit codes: 0 clean; 1 a tool reported problems; 2 the gate could not run (tool missing, wrong version,
did not start, aborted, no files).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Measured on 2026-12-09 with `uvx ruff --version` and `uvx mypy --version`. Changing a pin changes what
# the gate accepts (default rules and target version move between releases): change it on purpose.
RUFF_VERSION = "0.17.6"
MYPY_VERSION = "2.4.1"

# The project declares Python 3.10+ for its local validation tools (docs/MANUAL.md, "Ferramentas de validação
# local do SDK"). Without --python-version the verdict of mypy depends on the interpreter uv happens to pick:
# on 2026-12-09 `from datetime import UTC` (Python 3.11+) passed without the flag and fails with it.
PYTHON_VERSION = "3.10"

PROBE_TIMEOUT_S = 300  # the first `uvx` run may download the tool
TOOL_TIMEOUT_S = 600  # a tool run on this repository takes about a second (measured 2026-12-09)
TIMEOUT_RC = 124  # what run_tool returns when it had to kill the tool (the same code as GNU timeout)


@dataclass(frozen=True)
class Tool:
    name: str
    version: str
    flags: tuple[str, ...]
    isolation: tuple[str, ...]  # flags that keep config files out; the selftest drops them as a control


RUFF = Tool(
    "ruff",
    RUFF_VERSION,
    (
        "check",
        "--isolated",
        "--select",
        "E,F,B,S,UP",
        # E501: long lines are accepted; S101: asserts are used in tests/gates;
        # S603/S607: gates intentionally run fixed local commands (git, python3, bash).
        "--ignore",
        "E501,S101,S603,S607",
    ),
    ("--isolated",),
)
# `--config-file=` (empty) makes mypy ignore every config file: a mypy.ini/pyproject.toml found in an
# ancestor directory and the user-level $XDG_CONFIG_HOME/mypy/config.
MYPY = Tool("mypy", MYPY_VERSION, ("--config-file=", "--python-version", PYTHON_VERSION, "--ignore-missing-imports"), ("--config-file=",))
TOOLS = (RUFF, MYPY)


class GateError(Exception):
    """The gate could not run: it exits with an error, never with a warning and code 0."""


def git_listing(root: Path, env: Mapping[str, str] | None = None) -> list[str]:
    cmd = ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    try:
        res = subprocess.run(cmd, check=False, capture_output=True, env=None if env is None else dict(env))
    except OSError as exc:
        raise GateError(f"não consegui executar o git: {exc}") from exc
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip()
        raise GateError(f"git ls-files falhou (código {res.returncode}): {detail}")
    return sorted({os.fsdecode(raw) for raw in res.stdout.split(b"\0") if raw})


def discover_python_files(root: Path, env: Mapping[str, str] | None = None) -> list[str]:
    files = [name for name in git_listing(root, env) if name.endswith(".py") and (root / name).is_file()]
    if not files:
        raise GateError("nenhum arquivo .py encontrado (git ls-files listou 0)")
    return files


def classify(rc: int) -> str:
    """Exit status of ruff and mypy: 0 clean, 1 problems reported, anything else the tool did not finish."""
    if rc == 0:
        return "ok"
    if rc == 1:
        return "problems"
    return "aborted"


def probe(cmd: Sequence[str], tool: Tool) -> str | None:
    """None if `cmd --version` reports exactly the pinned version, otherwise why it cannot be used."""
    try:
        res = subprocess.run([*cmd, "--version"], check=False, capture_output=True, text=True, timeout=PROBE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return f"não respondeu a --version em {PROBE_TIMEOUT_S}s"
    except OSError as exc:
        return f"não executou ({exc})"
    if res.returncode != 0:
        detail = (res.stderr.strip() or res.stdout.strip()).splitlines()
        return f"--version saiu com código {res.returncode}" + (f": {detail[0]}" if detail else "")
    match = re.match(rf"{re.escape(tool.name)} (\S+)", res.stdout.strip())
    found = match.group(1) if match else res.stdout.strip()[:40]
    if found != tool.version:
        return f"versão {found!r} no lugar de {tool.version!r}"
    return None


def resolve_runner(tool: Tool, uvx: str | None, path_binary: str | None) -> list[str]:
    """`uvx <tool>@<pin>` first; a PATH binary is only a fallback, and only with the exact pinned version."""
    candidates: list[tuple[str, list[str]]] = []
    if uvx:
        candidates.append((f"uvx {tool.name}@{tool.version}", [uvx, f"{tool.name}@{tool.version}"]))
    if path_binary:
        candidates.append((f"{tool.name} do PATH", [path_binary]))
    if not candidates:
        raise GateError(
            f"{tool.name} {tool.version} não encontrado: instale o uv (para `uvx {tool.name}@{tool.version}`) "
            f"ou ponha {tool.name}=={tool.version} no PATH"
        )
    reasons: list[str] = []
    for label, cmd in candidates:
        why = probe(cmd, tool)
        if why is None:
            return cmd
        reasons.append(f"{label}: {why}")
    raise GateError(
        f"{tool.name} {tool.version} não rodou ({'; '.join(reasons)}). "
        f"Rode uma vez com rede para o uv baixar a ferramenta ou instale {tool.name}=={tool.version} no PATH"
    )


def resolve_runners() -> dict[str, list[str]]:
    uvx = shutil.which("uvx")
    return {tool.name: resolve_runner(tool, uvx, shutil.which(tool.name)) for tool in TOOLS}


def kill_group(proc: subprocess.Popen[str]) -> None:
    """SIGKILL the whole process group of a tool: `uvx` runs the tool as a child, so killing only uvx would
    leave ruff/mypy running."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.communicate()


def run_tool(
    runner: Sequence[str],
    tool: Tool,
    files: Sequence[str],
    cwd: Path,
    env: Mapping[str, str] | None = None,
    flags: Sequence[str] | None = None,
    capture: bool = False,
    timeout_s: float = TOOL_TIMEOUT_S,
) -> tuple[int, str]:
    """Run one tool; with capture=False its output goes straight to the terminal. A tool that does not
    finish in `timeout_s` is killed with its children and gives TIMEOUT_RC."""
    cmd = [*runner, *(tool.flags if flags is None else flags), *files]
    pipe = subprocess.PIPE if capture else None
    # Its own process group (start_new_session), so that kill_group() reaches the children of uvx.
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=None if env is None else dict(env), text=True, stdout=pipe, stderr=pipe, start_new_session=True
    )
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        kill_group(proc)
        return TIMEOUT_RC, f"{tool.name} não terminou em {timeout_s:g}s"
    except BaseException:  # Ctrl-C: do not leave the tool running behind us
        kill_group(proc)
        raise
    return proc.returncode, (out or "") + (err or "")


def run_gate(
    files: Sequence[str], root: Path, runners: Mapping[str, Sequence[str]], quiet: bool = False, timeout_s: float = TOOL_TIMEOUT_S
) -> int:
    """Run every tool over `files` (both always run, so one report shows all problems). Used by main() and
    by --selftest. 0 clean; 1 some tool reported problems; 2 some tool did not finish."""

    def say(message: str, error: bool = False) -> None:
        if not quiet:
            print(message, file=sys.stderr if error else sys.stdout, flush=True)

    worst = 0
    for tool in TOOLS:
        rc, _ = run_tool(runners[tool.name], tool, files, root, capture=quiet, timeout_s=timeout_s)
        verdict = classify(rc)
        if verdict == "ok":
            say(f"OK: {tool.name} {tool.version} ({len(files)} arquivos)")
        elif verdict == "problems":
            say(f"FAIL: {tool.name} apontou problemas (código {rc})", error=True)
            worst = max(worst, 1)
        elif rc == TIMEOUT_RC:
            say(f"FAIL: {tool.name} não terminou em {timeout_s:g}s e foi encerrado (timeout)", error=True)
            worst = 2
        else:
            say(f"FAIL: {tool.name} não terminou (código {rc}): erro de uso, de configuração ou falha interna", error=True)
            worst = 2
    return worst


# --- selftest ---------------------------------------------------------------------------------

CLEAN_SRC = '"""Fixture limpa."""\n\n\ndef double(n: int) -> int:\n    return n * 2\n'
RUFF_BAD_SRC = "import os\n"  # F401; type-correct
MYPY_BAD_SRC = 'x: int = "a"\n'  # type error; lint-clean
BOTH_BAD_SRC = 'import os\nx: int = "a"\n'
LENIENT_SRC = "def double(n):\n    return n * 2\n"  # clean by default; fails under strict mypy
PY311_SRC = "from datetime import UTC\n\nprint(UTC)\n"  # datetime.UTC exists from Python 3.11: the project declares 3.10+

# Hostile configuration, placed where the tools would find it (an ancestor of the working directory or the
# user-level directory): HIDE makes a violation pass, TIGHTEN makes a clean file fail.
RUFF_HIDE = '[lint.per-file-ignores]\n"*.py" = ["F401"]\n'
MYPY_HIDE = "[mypy]\nignore_errors = True\n"
MYPY_TIGHTEN = "[mypy]\nstrict = True\n"

FAKE_RUFF_OLD = "#!/bin/sh\necho 'ruff 0.0.1'\n"
FAKE_TOOL_ABORTS = "#!/bin/sh\necho 'boom' >&2\nexit 2\n"
FAKE_TOOL_HANGS = "#!/bin/sh\nsleep 20\n"
# Like uvx: the tool runs as a child of the process we start. Its pid goes to $FAKE_PID_FILE.
FAKE_TOOL_SPAWNS = '#!/bin/sh\nsleep 60 &\necho $! > "$FAKE_PID_FILE"\nwait\n'
# A fake uvx that echoes the version found in the `<tool>@<version>` spec it receives.
FAKE_UVX_OK = (
    "#!/bin/sh\n"
    'case "$1" in\n'
    '  ruff@*) echo "ruff ${1#ruff@}" ;;\n'
    '  mypy@*) echo "mypy ${1#mypy@} (compiled: yes)" ;;\n'
    '  *) echo "$1 sem versão fixa" ;;\n'
    "esac\n"
)
FAKE_UVX_FAIL = "#!/bin/sh\necho 'No solution found when resolving tool dependencies' >&2\nexit 1\n"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_exe(path: Path, text: str) -> str:
    write(path, text)
    path.chmod(0o755)
    return str(path)


def git_env(home: Path) -> dict[str, str]:
    """No inherited GIT_* (under a git hook GIT_DIR/GIT_INDEX_FILE would aim `git init/add` at the real
    repository) and no global/system git configuration or ignore file (it would change the listing)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(XDG_CONFIG_HOME=str(home / "xdg-git"), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


def run_git(repo: Path, env: Mapping[str, str], *args: str) -> None:
    try:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=dict(env))
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise GateError(f"git {' '.join(args)} falhou no selftest: {detail}") from exc
    except OSError as exc:
        raise GateError(f"não consegui executar o git no selftest: {exc}") from exc


def init_repo(repo: Path, env: Mapping[str, str], files: Mapping[str, str]) -> Path:
    """A git repository whose files are untracked-not-ignored (listed through `--others`)."""
    repo.mkdir(parents=True)
    run_git(repo, env, "-c", "init.defaultBranch=main", "init", "-q")
    for name, text in files.items():
        write(repo / name, text)
    return repo


class Checks:
    """Counts checks and keeps the failures; the selftest never stops at the first one."""

    def __init__(self) -> None:
        self.total = 0
        self.failures: list[str] = []

    def ok(self, condition: bool, description: str) -> None:
        self.total += 1
        if not condition:
            self.failures.append(description)

    def gate_error(self, description: str, call: Callable[[], object], needle: str) -> None:
        """`call` must raise GateError, and for the reason named by `needle`."""
        try:
            call()
        except GateError as exc:
            self.ok(needle in str(exc), f"{description}: erro de outra causa ({exc})")
        else:
            self.ok(False, f"{description}: o portão deveria sair com erro e seguiu adiante")


def process_gone(pid: int, wait_s: float = 3.0) -> bool:
    """True once `pid` no longer runs (a zombie waiting to be reaped counts as gone). Waits up to `wait_s`."""
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:
            if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        except (OSError, IndexError):
            pass
        time.sleep(0.05)
    return False


def selftest_resolution(c: Checks, tmp: Path) -> None:
    """Tool resolution with fake binaries: version pin, uvx failing is not "problems"."""
    for rc, expected in ((0, "ok"), (1, "problems"), (2, "aborted"), (-9, "aborted"), (139, "aborted")):
        c.ok(classify(rc) == expected, f"código de saída {rc} deveria ser '{expected}', veio '{classify(rc)}'")
    bins = tmp / "bin"
    old_bin = write_exe(bins / "old" / "ruff", FAKE_RUFF_OLD)
    exact_bin = write_exe(bins / "exact" / "ruff", f"#!/bin/sh\necho 'ruff {RUFF_VERSION}'\n")
    uvx_ok = write_exe(bins / "uvx_ok" / "uvx", FAKE_UVX_OK)
    uvx_fail = write_exe(bins / "uvx_fail" / "uvx", FAKE_UVX_FAIL)
    c.gate_error("PATH com versão diferente do pino", lambda: resolve_runner(RUFF, None, old_bin), "0.0.1")
    c.gate_error("nem uvx nem binário no PATH", lambda: resolve_runner(RUFF, None, None), "não encontrado")
    c.gate_error("uvx falha e PATH com versão errada", lambda: resolve_runner(RUFF, uvx_fail, old_bin), "não rodou")
    c.gate_error("uvx falha (sem rede, cache frio)", lambda: resolve_runner(RUFF, uvx_fail, None), "não rodou")
    c.ok(resolve_runner(RUFF, None, exact_bin) == [exact_bin], "binário do PATH com a versão exata deveria ser aceito")
    c.ok(resolve_runner(RUFF, uvx_fail, exact_bin) == [exact_bin], "uvx falho deveria cair no binário do PATH exato")
    c.ok(
        resolve_runner(RUFF, uvx_ok, old_bin) == [uvx_ok, f"ruff@{RUFF_VERSION}"],
        "um ruff qualquer do PATH não pode vencer o uvx com o pino na linha de comando",
    )
    c.ok(resolve_runner(MYPY, uvx_ok, None) == [uvx_ok, f"mypy@{MYPY_VERSION}"], "uvx deveria receber mypy@<pino>")


def selftest_discovery(c: Checks, tmp: Path) -> None:
    """File discovery in a throwaway git repository: tracked + untracked-not-ignored, only *.py on disk."""
    env = git_env(tmp)
    repo = init_repo(tmp / "repo", env, {".gitignore": "ign.py\n.venv/\n", **{n: "x = 1\n" for n in ("a/x.py", "b/c/y.py", "gone.py", "notes.txt")}})
    run_git(repo, env, "add", "-f", "--", ".gitignore", "a/x.py", "b/c/y.py", "gone.py", "notes.txt")
    (repo / "gone.py").unlink()
    for name in ("z.py", "ign.py", ".venv/lib/q.py"):
        write(repo / name, "x = 1\n")
    found = discover_python_files(repo, env)
    c.ok(found == ["a/x.py", "b/c/y.py", "z.py"], f"descoberta de .py diferente do esperado: {found}")
    only_text = init_repo(tmp / "only_text", env, {"notes.txt": "x\n"})
    c.gate_error("repositório sem .py", lambda: discover_python_files(only_text, env), "nenhum arquivo .py")
    not_a_repo = tmp / "not_a_repo"
    not_a_repo.mkdir()
    no_repo_env = {**env, "GIT_CEILING_DIRECTORIES": str(tmp)}  # git must not climb into an enclosing repository
    c.gate_error("diretório fora de repositório git", lambda: discover_python_files(not_a_repo, no_repo_env), "git ls-files falhou")
    no_git_env = {**env, "PATH": str(tmp / "sem-git")}
    c.gate_error("git ausente do PATH", lambda: discover_python_files(repo, no_git_env), "não consegui executar o git")


def selftest_tools(c: Checks, tmp: Path, runners: Mapping[str, Sequence[str]]) -> None:
    """The real tools with the real flags on throwaway files. Hostile config files must change nothing."""

    def verdicts(case: Path, name: str, env: Mapping[str, str] | None = None, isolated: bool = True) -> dict[str, tuple[str, str]]:
        """classify() and the output of both tools on one file; isolated=False drops the isolation flags
        (the control that proves a hostile config really hides or tightens)."""
        out: dict[str, tuple[str, str]] = {}
        for tool in TOOLS:
            flags = None if isolated else [f for f in tool.flags if f not in tool.isolation]
            rc, text = run_tool(runners[tool.name], tool, [name], case, env, flags, capture=True)
            out[tool.name] = (classify(rc), text)
        return out

    base = tmp / "base"
    write(base / "clean.py", CLEAN_SRC)
    write(base / "ruff_bad.py", RUFF_BAD_SRC)
    write(base / "mypy_bad.py", MYPY_BAD_SRC)
    write(base / "py311_only.py", PY311_SRC)
    got = verdicts(base, "clean.py")
    c.ok(got["ruff"][0] == "ok" and got["mypy"][0] == "ok", f"arquivo limpo deveria passar nos dois: {got}")
    got = verdicts(base, "ruff_bad.py")
    c.ok(got["ruff"][0] == "problems" and "F401" in got["ruff"][1], f"ruff deveria apontar F401: {got['ruff']}")
    c.ok(got["mypy"][0] == "ok", f"mypy não deveria reclamar de import não usado: {got['mypy']}")
    got = verdicts(base, "mypy_bad.py")
    c.ok(got["mypy"][0] == "problems" and "[assignment]" in got["mypy"][1], f"mypy deveria apontar assignment: {got['mypy']}")
    c.ok(got["ruff"][0] == "ok", f"ruff não deveria reclamar do erro de tipo: {got['ruff']}")
    got = verdicts(base, "py311_only.py")
    c.ok(got["mypy"][0] == "problems" and "UTC" in got["mypy"][1], f"mypy deveria checar contra Python {PYTHON_VERSION} (datetime.UTC é 3.11+): {got['mypy']}")
    c.ok(got["ruff"][0] == "ok", f"ruff não deveria reclamar de datetime.UTC: {got['ruff']}")

    # Hostile config in an ancestor directory (the working directory is a child of it).
    hide = tmp / "hide"
    write(hide / "ruff.toml", RUFF_HIDE)
    write(hide / "mypy.ini", MYPY_HIDE)
    proj = hide / "proj"
    write(proj / "both_bad.py", BOTH_BAD_SRC)
    got = verdicts(proj, "both_bad.py", isolated=False)
    c.ok(got["ruff"][0] == "ok" and got["mypy"][0] == "ok", f"controle: a config hostil do ancestral deveria esconder as violações: {got}")
    got = verdicts(proj, "both_bad.py")
    c.ok(got["ruff"][0] == "problems" and "F401" in got["ruff"][1], f"config do ancestral escondeu o F401 do ruff: {got['ruff']}")
    c.ok(got["mypy"][0] == "problems", f"config do ancestral escondeu o erro do mypy: {got['mypy']}")

    # Hostile user-level configuration ($XDG_CONFIG_HOME), no config file in any ancestor.
    xdg = tmp / "xdg"
    write(xdg / "ruff" / "ruff.toml", RUFF_HIDE)
    write(xdg / "mypy" / "config", MYPY_HIDE)
    user_proj = tmp / "user_case"
    write(user_proj / "both_bad.py", BOTH_BAD_SRC)
    user_env = {**os.environ, "XDG_CONFIG_HOME": str(xdg)}
    got = verdicts(user_proj, "both_bad.py", user_env, isolated=False)
    c.ok(got["ruff"][0] == "ok" and got["mypy"][0] == "ok", f"controle: a config hostil do usuário deveria esconder as violações: {got}")
    got = verdicts(user_proj, "both_bad.py", user_env)
    c.ok(got["ruff"][0] == "problems", f"config do usuário escondeu o erro do ruff: {got['ruff']}")
    c.ok(got["mypy"][0] == "problems", f"config do usuário escondeu o erro do mypy: {got['mypy']}")

    # Hostile mypy config that tightens the rules: a file clean by the gate's rules must stay clean.
    # (ruff needs no such case: its --select on the command line already overrides select/extend-select.)
    proj = tmp / "tight" / "proj"
    write(tmp / "tight" / "mypy.ini", MYPY_TIGHTEN)
    write(proj / "lenient.py", LENIENT_SRC)
    got = verdicts(proj, "lenient.py", isolated=False)
    c.ok(got["mypy"][0] == "problems", f"controle: o strict do ancestral deveria reprovar o arquivo: {got['mypy']}")
    got = verdicts(proj, "lenient.py")
    c.ok(got["mypy"][0] == "ok", f"o strict do ancestral vazou para o gate: {got['mypy']}")


def selftest_gate(c: Checks, tmp: Path, runners: Mapping[str, Sequence[str]]) -> None:
    """The gate itself: run_gate() with a tool that aborts, and the whole script through a subprocess
    (exit codes, both tools always run, messages in chronological order under a pipe)."""
    env = git_env(tmp)
    clean = init_repo(tmp / "gate_clean", env, {"ok.py": CLEAN_SRC})
    aborting = {"ruff": [write_exe(tmp / "bin" / "ruff_aborts", FAKE_TOOL_ABORTS)], "mypy": runners["mypy"]}
    c.ok(run_gate(["ok.py"], clean, aborting, quiet=True) == 2, "ferramenta que aborta (código 2) deveria dar código 2 no gate")
    hanging = {"ruff": [write_exe(tmp / "bin" / "ruff_hangs", FAKE_TOOL_HANGS)], "mypy": runners["mypy"]}
    started = time.monotonic()
    code = run_gate(["ok.py"], clean, hanging, quiet=True, timeout_s=1)
    elapsed = time.monotonic() - started
    c.ok(code == 2 and elapsed < 15, f"ferramenta que não termina deveria ser encerrada pelo timeout (código 2 em ~1s); veio código {code} em {elapsed:.1f}s")
    pid_file = tmp / "spawned.pid"
    spawner = write_exe(tmp / "bin" / "ruff_spawns", FAKE_TOOL_SPAWNS)
    rc, _ = run_tool([spawner], RUFF, ["ok.py"], clean, {**os.environ, "FAKE_PID_FILE": str(pid_file)}, timeout_s=1)
    child = int(pid_file.read_text()) if pid_file.exists() else 0
    c.ok(rc == TIMEOUT_RC and child > 0, f"timeout: esperado código {TIMEOUT_RC} e o pid do filho gravado; veio código {rc}, pid {child}")
    gone = child > 0 and process_gone(child)
    c.ok(gone, "o timeout deveria encerrar também os filhos da ferramenta (como o uvx tem), e o filho seguiu vivo")
    if child > 0 and not gone:
        os.kill(child, signal.SIGKILL)  # do not leave it running even when the check fails
    c.ok(run_gate(["ok.py"], clean, runners, quiet=True) == 0, "arquivo limpo deveria dar código 0 no gate")

    def script(repo: Path) -> subprocess.CompletedProcess[str]:
        # stdout and stderr in the same pipe, as in `2>&1 | cat`: the order is what a CI log shows.
        return subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--root", str(repo)],
            check=False, text=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    res = script(clean)
    c.ok(res.returncode == 0 and f"OK: ruff {RUFF_VERSION} (1 arquivos)" in res.stdout and f"OK: mypy {MYPY_VERSION} (1 arquivos)" in res.stdout, f"script em repositório limpo: código {res.returncode}, saída {res.stdout!r}")
    typed_bad = init_repo(tmp / "gate_mypy_bad", env, {"bad.py": MYPY_BAD_SRC})
    res = script(typed_bad)
    ok_at, fail_at = res.stdout.find("OK: ruff"), res.stdout.find("FAIL: mypy")
    c.ok(res.returncode == 1 and 0 <= ok_at < fail_at, f"erro de tipo: esperado código 1 e 'OK: ruff' antes de 'FAIL: mypy'; veio código {res.returncode}, saída {res.stdout!r}")
    lint_bad = init_repo(tmp / "gate_ruff_bad", env, {"bad.py": RUFF_BAD_SRC})
    res = script(lint_bad)
    c.ok(res.returncode == 1 and "FAIL: ruff" in res.stdout and "OK: mypy" in res.stdout, f"erro de lint: esperado código 1 com os dois relatórios; veio código {res.returncode}, saída {res.stdout!r}")
    no_py = init_repo(tmp / "gate_no_py", env, {"notes.txt": "x\n"})
    res = script(no_py)
    c.ok(res.returncode == 2 and "nenhum arquivo .py" in res.stdout, f"repositório sem .py: esperado código 2; veio código {res.returncode}, saída {res.stdout!r}")


def run_selftest() -> tuple[int, list[str]]:
    """Return (checks run, failures). Raises GateError if a real tool cannot run."""
    c = Checks()
    with tempfile.TemporaryDirectory(prefix="check_python_quality_selftest_") as tmp_name:
        tmp = Path(tmp_name)
        selftest_resolution(c, tmp)
        selftest_discovery(c, tmp)
        runners = resolve_runners()
        selftest_tools(c, tmp, runners)
        selftest_gate(c, tmp, runners)
    return c.total, c.failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Python lint (ruff) and typing (mypy) gate")
    parser.add_argument("--selftest", action="store_true", help="Run mutation self-test before the gate")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository to check (default: the one holding this script)")
    args = parser.parse_args()
    root = args.root.resolve()

    if args.selftest:
        try:
            checks, failures = run_selftest()
        except GateError as exc:
            print(f"FAIL: o selftest não conseguiu rodar: {exc}", file=sys.stderr, flush=True)
            return 2
        if failures:
            for failure in failures:
                print(f"FAIL: selftest check_python_quality: {failure}", file=sys.stderr, flush=True)
            print(f"FAIL: check_python_quality --selftest ({checks - len(failures)}/{checks} verificações)", file=sys.stderr, flush=True)
            return 1
        print(f"OK: check_python_quality --selftest ({checks}/{checks} mutantes e controles)", flush=True)

    try:
        files = discover_python_files(root)
        runners = resolve_runners()
    except GateError as exc:
        print(f"FAIL: {exc}", file=sys.stderr, flush=True)
        return 2
    return run_gate(files, root, runners)


if __name__ == "__main__":
    raise SystemExit(main())
