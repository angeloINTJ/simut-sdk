#!/usr/bin/env python3
"""Tests for tools/diagramas.py, the generator of the documentation's figures (2026-12-10; the figures are `arquitetura`, `login`, `chamada` and `equalizacao`, in that order).

`--check` is only worth running if it can fail. Each control below puts ONE fault into a scratch copy of the figures' files, of the documents or of the sources the
figure reads its facts from (never into the tree) and requires exactly the findings that fault is about; the first ones require none, on the files as committed.

  clean            `--check` on the tree exits 0 (by the command line); the table names the four figures, the sixteen places of `arquitetura`, the eighteen of `login`, the
                   nineteen of `chamada` and the seventeen of `equalizacao`, and the files on disk are the eight it draws; the committed files pass the SVG checker; that checker is held by nine faults put into a copy of the light file (the width, a colour that is no token, the other theme's
                   ink, a fill=, a style=, a class with no rule, a var( ), an open tag, no <title>): exactly one fault each, and by the command line a literal colour in a
                   written file exits 1 with one line naming it
  numbers          LOGOUT_TIMEOUT 3 -> 4 changes the two files of `login` alone and the text says 4 s; the request timeout of the two factories 10 -> 20 changes `login` and
                   `chamada` (the `arquitetura` does not draw it) and the text says 20 s; maxBusyRetries of the two factories 3 -> 5, MAX_RESPONSE_BYTES 256 * 1024 -> 128 * 1024
                   and MAX_RETRY_AFTER_SEC 60 -> 30 change the two files of `chamada` alone and the text says 5, 128 KiB and 30; one factory changed exits 2 naming the file
                   (the timeout and maxBusyRetries). The number expected is read here with this file's own pattern, not the tool's
  architecture     Node.js 20 -> 22, Tomcat 11 -> 12 with Java 21 -> 25, and the firmware version, in AGENTS.md; MIN_TOKEN_LENGTH 32 -> 40 in the filter; the cooldown of 5 -> 7 s
                   in the bootstrap; a table renamed in schema.sql; the version of java/pom.xml: each changes the two files of `arquitetura` alone, `--check` names those two and
                   the text says the new value. The visible text names the classes, the routes, the headers and the tables (read here from schema.sql); the alt text names the
                   pieces and the arrows and has no number in it; every file the figure reads is read with at least one pattern
  equalization     FUTURE_TOLERANCE_SECONDS 300 -> 600 (the text goes from 5 to 10 minutos), the MAX_BODY_BYTES of the webhook 256 -> 128 KiB, an error code and a status of the
                   webhook renamed, a table renamed in the repository, the Retry-After of the database failure 5 -> 9 and a route of the snapshot renamed in the client: each changes
                   the two files of `equalizacao` alone and the text says the new value; the cooldown of the registry changes `arquitetura` and `equalizacao`, which read the same
                   pattern. The visible text names the routes, the headers, the nine refusals of the webhook with their status and code, the tables and the five routes of the
                   snapshot; the alt text names the three lanes and has no number in it; the classes are the login's (one accent, no other colour)
  box drawing      a box-drawing character (one of the four the briefing names, or a whole drawn box) put into a copy of docs/MANUAL.md is exactly 1 finding, however many
                   there are; the committed MANUAL has none: the ASCII sketch of the architecture does not come back
  tokens           a light token changed in a copy of lab/web/index.html changes the light file alone, a dark one the dark file alone; the block gone exits 2
  pattern gone     every (file, pattern) the tool read, mangled in a scratch copy, exits 2 naming the file and the pattern, and --write writes nothing; every file it read,
                   deleted, exits 2 naming it; an exception of `chamada` renamed in SimutException.java exits 2 naming that file and the name
  files            one character changed in a written SVG: exactly 1 finding, with the line and the column; a file that is not UTF-8: 1; a file deleted: 1; an .svg in
                   docs/images that no line of the table names: 1
  documents        the figures stand in 70 places (16 of `arquitetura`, 18 of `login`, 19 of `chamada`, 17 of `equalizacao`), a section being the lines from its heading to the next heading of any
                   level: each fault is put into ONE place of ONE figure and gives exactly 1 finding, which names the document and the section, and the 69 others stay clean (no
                   <picture>, the sources swapped, the dark source on another figure, all on another figure, an empty, a blank, a missing and a different alt, a width of 800 or
                   none, no caption, a caption without tools/diagramas.py, another format, the section renamed); a document gone: 1 finding for the document, however many
                   places it holds; a picture of another figure in the same section: 0; one that takes the caption's place: 1; a section renamed: one finding for each figure that
                   stands in it
  order            in a section with two to four figures the pictures stand in the order of the table (arquitetura, login, chamada, equalizacao): two neighbouring pictures swapped (the two
                   units, picture and caption, or the two pictures alone) give exactly 1 finding that names the document, the section and both figures, in each of the eighteen
                   sections that hold two or more; the first and the last of the eleven sections of three or four swapped give 2; the table reversed gives one finding for each pair of
                   neighbours of those sections (n - 1 for a section of n) and nothing else
  unfit text       a label swapped, by a monkeypatch, for a word wider than its box: exit 2 naming the slug, and --write writes nothing
  determinism      two draws give the same bytes; two --write in two processes with the hash seeds 1 and 2 give the same files, and the committed ones
  content          the visible text has no .cpp, no .h, no symbol (category So: an emoji) and no title; every number in it is one of the sources' (read here); every colour is a
                   token; every exception `chamada` names is declared in SimutException.java; the sentences of the clean-context review of 2026-12-10 hold: the `equalizacao` says no more
                   than the code guarantees (the answer does not wait for the re-read, the webhook is the caller, a CRC inside the interval is dropped, the 413 by the Content-Length),
                   the `arquitetura` has the server of the front between the browser and the backend with the token on its call, every route under the context, and the login says the
                   serial is the registered uid's and the change of a password goes in plain text inside the TLS
  budget           each SVG stays under a watermark of bytes, measured on the first --write
  command line     0 clean, 1 with a finding, 2 when it cannot draw; --write then --check; --preview writes one page for each figure and theme, on GitHub's background
  the tree         the files the tests copy are the same bytes at the end as at the start (tearDownModule)
  tables           every CREATE TABLE of the schema is a table of the figure, in lower case, with a schema prefix or IF NOT EXISTS; one the pattern cannot match exits 2 naming the
                   schema; a table the repository names and the schema does not create exits 2 naming both (a table renamed in only one of them is no longer a change of the figure)
  premises         a pattern stands as many times in its file as the tool says (once; 3 and 2 for the two the code repeats, whose copies have to agree): a copy more, a second copy
                   changed and the cooldown stamp moved out of run( ) exit 2 naming the file and the pattern, for every pattern; the versions of AGENTS.md are read by their label
  agreement        the cross-checks of the facts (the status of the two paths, the names, the routes, the KiB, the minutes): one side changed exits 2 naming the file and the guard
  svg branches     each branch of the checker of a drawing is one failure: a colour function or name in the <style>, the colour attributes, an empty title, no style, the root, a
                   radius other than 6 and 12, a coordinate off the grid; a literal colour in REGRAS_DG exits 2 with nothing written; a file equal to its drawing is checked again
  branches         a file or a source that cannot be read or is no UTF-8, the whole Box Drawing block, a caption that only closes, a heading that stands twice, --preview with a file
                   missing or with an empty name, an accent on an ASCII stdout, an exception that is no Falta (exit 2, not the 1 of 'there are findings')
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET  # noqa: S405
from collections.abc import Callable
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import diagramas as dg  # noqa: E402 - the path is set on the line above; tools/ is not a package
import svg_angulo as sa  # noqa: E402

SC = "java/src/main/java/io/github/angelointj/simut/SimutClient.java"
CFG = "java/src/main/java/io/github/angelointj/simut/model/SimutConfig.java"
EXC = "java/src/main/java/io/github/angelointj/simut/SimutException.java"
LAB = "lab/web/index.html"
MANUAL = "docs/MANUAL.md"
AR_CLARO, AR_ESCURO = "arquitetura.svg", "arquitetura-dark.svg"
CLARO, ESCURO = "login.svg", "login-dark.svg"
CH_CLARO, CH_ESCURO = "chamada.svg", "chamada-dark.svg"
EQ_CLARO, EQ_ESCURO = "equalizacao.svg", "equalizacao-dark.svg"
SVGS_ARQ, SVGS_LOGIN, SVGS_CHAMADA, SVGS_EQ = (AR_CLARO, AR_ESCURO), (CLARO, ESCURO), (CH_CLARO, CH_ESCURO), (EQ_CLARO, EQ_ESCURO)
SVGS = SVGS_ARQ + SVGS_LOGIN + SVGS_CHAMADA + SVGS_EQ
# The files only the `arquitetura` reads (the login and the chamada read the three above), spelled out here and not taken from the tool.
EX_JAVA = "examples/tomcat11-postgresql/src/main/java/com/example/simut/"
AGENTS = "AGENTS.md"
POM_SDK = "java/pom.xml"
POM_EXEMPLO = "examples/tomcat11-postgresql/pom.xml"
FILTRO, DEVICES, WEBHOOK, BOOTSTRAP = (f"{EX_JAVA}{nome}.java" for nome in ("ApiAccessFilter", "DevicesApiServlet", "SimutWebhookServlet", "SimutBootstrap"))
SCHEMA = "examples/tomcat11-postgresql/sql/schema.sql"
REGISTRO = "java/src/main/java/io/github/angelointj/simut/SimutClientRegistry.java"
FONTES_ARQ = (AGENTS, POM_SDK, POM_EXEMPLO, FILTRO, DEVICES, WEBHOOK, BOOTSTRAP, SCHEMA, REGISTRO)
# The files only the `equalizacao` reads on top of those (the webhook, the registry and the client it shares): the repository that stores and the HTTP helper that answers.
REPOSITORIO, HTTP = f"{EX_JAVA}DeviceRepository.java", f"{EX_JAVA}Http.java"
FONTES_EQ = (REPOSITORIO, HTTP)
LARGURA = 832
SVG = "{http://www.w3.org/2000/svg}"
CAUDA = "A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele."
# The places of the figures, spelled out here and not taken from the tool: (document, the section's heading line, the folder of the images as that document writes it).
# A control that holds the tool to the names it gave itself holds nothing. A section runs from its heading to the next heading of ANY level.
EXEMPLO = "examples/tomcat11-postgresql/README.md"
LUGARES_ARQ = (
    ("README.md", "## Arquitetura", "docs/images/"),
    (MANUAL, "## 1. Visão geral e arquitetura de integração", "images/"),
    (MANUAL, "### Ambiente suportado", "images/"),
    (MANUAL, "### Regra de ouro: um `SimutClient` por aparelho físico", "images/"),
    (MANUAL, "### Fluxo de equalização via `X-SIMUT-Cfg`", "images/"),
    (MANUAL, "### 6.1 Autenticação e troca de senha", "images/"),
    (MANUAL, "## 7. Tratamento de erros e mapeamento para a API do React", "images/"),
    (MANUAL, "### Checklist antes de ir para produção", "images/"),
    (EXEMPLO, "## O que ele faz", "../../docs/images/"),
    (EXEMPLO, "## O que fica por sua conta", "../../docs/images/"),
    (EXEMPLO, "### 1. Instale Java 21, Maven, PostgreSQL e Tomcat 11", "../../docs/images/"),
    (EXEMPLO, "### Acesso à API do front", "../../docs/images/"),
    (EXEMPLO, "## Problemas comuns", "../../docs/images/"),
    ("java/README.md", "## Uso no Tomcat 11 (Java 21)", "../docs/images/"),
    ("SECURITY.md", "## Modelo de ameaça e boas práticas de integração", "docs/images/"),
    ("lab/README.md", "## O que está rodando e como isso equivale à produção", "../docs/images/"),
)
LUGARES_LOGIN = (
    ("README.md", "## Foco da integração", "docs/images/"),
    (MANUAL, "## 1. Visão geral e arquitetura de integração", "images/"),
    (MANUAL, "### Criando a conta de serviço dedicada no SIMUT", "images/"),
    (MANUAL, "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você", "images/"),
    (MANUAL, "### Fluxo de equalização via `X-SIMUT-Cfg`", "images/"),
    (MANUAL, "### 6.1 Autenticação e troca de senha", "images/"),
    (MANUAL, "## 7. Tratamento de erros e mapeamento para a API do React", "images/"),
    (MANUAL, "### Contas padrão do simulador", "images/"),
    (MANUAL, "### Checklist antes de ir para produção", "images/"),
    (EXEMPLO, "### 6. Cadastre os aparelhos e publique", "../../docs/images/"),
    (EXEMPLO, "## Experimentar sem placa", "../../docs/images/"),
    (EXEMPLO, "### Respostas", "../../docs/images/"),
    (EXEMPLO, "## Problemas comuns", "../../docs/images/"),
    ("java/README.md", "## O que ela resolve", "../docs/images/"),
    ("SECURITY.md", "## Modelo de ameaça e boas práticas de integração", "docs/images/"),
    ("openapi/README.md", "## Cuidados essenciais na implementação", "../docs/images/"),
    ("simulator/README.md", "## Contas padrão", "../docs/images/"),
    ("simulator/README.md", "## Comportamento que imita a placa", "../docs/images/"),
)
LUGARES_CHAMADA = (
    ("README.md", "## Foco da integração", "docs/images/"),
    (MANUAL, "## 1. Visão geral e arquitetura de integração", "images/"),
    (MANUAL, "### Relógio sincronizado (obrigatório para `/api/calib`)", "images/"),
    (MANUAL, "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você", "images/"),
    (MANUAL, "### Fluxo de equalização via `X-SIMUT-Cfg`", "images/"),
    (MANUAL, "### 6.1 Autenticação e troca de senha", "images/"),
    (MANUAL, "## 7. Tratamento de erros e mapeamento para a API do React", "images/"),
    (MANUAL, "### Rotas de simulação e injeção de falhas (`/_sim/*`)", "images/"),
    (MANUAL, "### Checklist antes de ir para produção", "images/"),
    (EXEMPLO, "## O que ele faz", "../../docs/images/"),
    (EXEMPLO, "### 5. Configure o Tomcat", "../../docs/images/"),
    (EXEMPLO, "### Respostas", "../../docs/images/"),
    (EXEMPLO, "## Problemas comuns", "../../docs/images/"),
    ("java/README.md", "## O que ela resolve", "../docs/images/"),
    ("java/README.md", "### Exemplos rápidos", "../docs/images/"),
    ("SECURITY.md", "## Modelo de ameaça e boas práticas de integração", "docs/images/"),
    ("openapi/README.md", "## Cuidados essenciais na implementação", "../docs/images/"),
    ("simulator/README.md", "## Endpoints de teste e injeção de falha (`/_sim/*`)", "../docs/images/"),
    ("lab/README.md", "## Experimentos recomendados na tela", "../docs/images/"),
)
LUGARES_EQ = (
    ("README.md", "## Arquitetura", "docs/images/"),
    ("README.md", "## Foco da integração", "docs/images/"),
    (MANUAL, "## 1. Visão geral e arquitetura de integração", "images/"),
    (MANUAL, "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você", "images/"),
    (MANUAL, "### Fluxo de equalização via `X-SIMUT-Cfg`", "images/"),
    (MANUAL, "### 6.1 Autenticação e troca de senha", "images/"),
    (MANUAL, "## 7. Tratamento de erros e mapeamento para a API do React", "images/"),
    (MANUAL, "### Rotas de simulação e injeção de falhas (`/_sim/*`)", "images/"),
    (MANUAL, "### Checklist antes de ir para produção", "images/"),
    (EXEMPLO, "## O que ele faz", "../../docs/images/"),
    (EXEMPLO, "### 7. Aponte os aparelhos para o servidor", "../../docs/images/"),
    (EXEMPLO, "## Experimentar sem placa", "../../docs/images/"),
    (EXEMPLO, "## Problemas comuns", "../../docs/images/"),
    ("java/README.md", "## O que ela resolve", "../docs/images/"),
    ("SECURITY.md", "## Modelo de ameaça e boas práticas de integração", "docs/images/"),
    ("simulator/README.md", "## Endpoints de teste e injeção de falha (`/_sim/*`)", "../docs/images/"),
    ("lab/README.md", "## Experimentos recomendados na tela", "../docs/images/"),
)
LUGARES = LUGARES_ARQ + LUGARES_LOGIN + LUGARES_CHAMADA + LUGARES_EQ
FIGURAS_ESPERADAS = (("arquitetura", SVGS_ARQ, LUGARES_ARQ), ("login", SVGS_LOGIN, LUGARES_LOGIN), ("chamada", SVGS_CHAMADA, LUGARES_CHAMADA), ("equalizacao", SVGS_EQ, LUGARES_EQ))
DOCUMENTOS = sorted({doc for doc, _, _ in LUGARES})
# The sections that hold two to four figures, worked out here from the places above: there the pictures have to stand in the order of the table (arquitetura, login,
# chamada, equalizacao). (document, heading line, folder of the images, the slugs that stand there in the order of the table)
_SECOES: dict[tuple[str, str], tuple[str, list[str]]] = {}
for _slug, _, _lugares in FIGURAS_ESPERADAS:
    for _doc, _secao, _prefixo in _lugares:
        _SECOES.setdefault((_doc, _secao), (_prefixo, []))[1].append(_slug)
COMPARTILHADAS = tuple((doc, secao, prefixo, tuple(slugs)) for (doc, secao), (prefixo, slugs) in _SECOES.items() if len(slugs) > 1)
# The watermark of each file, in bytes: what the first `--write` gave on 2026-12-10, rounded up to the next hundred. It goes down in the change that shrinks a file, and
# a figure that grows past it says so here, on purpose, and not by surprise.
MARCA = {AR_CLARO: 6900, AR_ESCURO: 6900, CLARO: 6400, ESCURO: 6400, CH_CLARO: 9900, CH_ESCURO: 9900, EQ_CLARO: 9400, EQ_ESCURO: 9400}  # chamada: 9829 bytes each on its first --write, arquitetura: 6263 bytes each (6272 before the unsourced "no build" left it), 2026-12-10, equalizacao: 8864 bytes each on its first --write, 2026-12-10; raised on 2026-12-10 when the cooldown text was made to match the code (the follow-up a burst queues does not wait): arquitetura 6313, equalizacao 9033 bytes each; raised again on 2026-12-10 when the corrections of the clean-context review were drawn: the arquitetura gained the box of the server of the front between the browser and the backend, the context on every route and the rule of the CRC dropped inside the interval (6809 bytes each), the equalizacao the 413 by the Content-Length, the webhook as the caller and the CRC dropped inside the interval (9336 bytes each); rounded up to the next hundred
RESUMO = re.compile(r"diagramas: (\d+) files drawn again from the sources and compared as text, (\d+) places read in the documents, (\d+) finding\(s\)")

BASE = Path(".")
_TMP: tempfile.TemporaryDirectory[str] | None = None
ANTES: dict[str, str] = {}


def impressao() -> dict[str, str]:
    """{relative path: sha256} of what the tests copy: the sources, the documents and the two figures."""
    arquivos = [SC, CFG, EXC, LAB, *FONTES_ARQ, *FONTES_EQ, *DOCUMENTOS, *(f"docs/images/{n}" for n in SVGS)]
    return {rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() if (ROOT / rel).is_file() else "absent" for rel in arquivos}


def setUpModule() -> None:
    global BASE, _TMP, ANTES
    ANTES = impressao()
    _TMP = tempfile.TemporaryDirectory(prefix="diagramas_base_")
    BASE = Path(_TMP.name)
    fonte = sa.Fonte(ROOT)
    dg.desenhar_todas(fonte)  # which files the tool reads
    # A file that is not there (a figure not drawn yet) is not copied: the tests that need it fail on their own, and do not take the others with them.
    for rel in sorted({*fonte.lidos, SC, CFG, EXC, LAB, *FONTES_ARQ, *FONTES_EQ, *DOCUMENTOS, *(f"docs/images/{n}" for n in SVGS)}):
        if (ROOT / rel).is_file():
            (BASE / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, BASE / rel)


def tearDownModule() -> None:
    if _TMP is not None:
        _TMP.cleanup()
    depois = impressao()
    mudados = [rel for rel in depois if depois[rel] != ANTES.get(rel)]
    if mudados:
        raise AssertionError(f"the tests changed {mudados} in the tree: they must write only into scratch copies")


def em_processo(*args: str) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of dg.main( ) in this process: the loops below would spawn hundreds of interpreters otherwise."""
    assert "--write" not in args or "--images" in args, "a --write without --images would write into the tree"
    saida, erro = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
        try:
            rc = dg.main(list(args))
        except SystemExit as e:  # argparse refusing an argument
            rc = e.code if isinstance(e.code, int) else 1
    return rc, saida.getvalue(), erro.getvalue()


def cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    assert "--write" not in args or "--images" in args, "a --write without --images would write into the tree"
    return subprocess.run([sys.executable, "-B", str(TOOLS / "diagramas.py"), *args], capture_output=True, text=True, env=env or os.environ.copy(), check=False)


def verificar(raiz: Path, *extra: str) -> tuple[int, str, str]:
    """`--check` over the scratch tree `raiz` (its sources, its documents, its docs/images)."""
    return em_processo("--check", "--fonte", str(raiz), "--docs", str(raiz), "--images", str(raiz / "docs" / "images"), *extra)


def achados(raiz: Path) -> list[str]:
    """The finding lines of `--check` over the scratch tree. The line that closes the output counts the findings and the exit code follows them: when either disagrees
    with the lines printed, or the command wrote to stderr, a line saying so is added, so a control that wants exactly k findings sees k + 1."""
    rc, so, se = verificar(raiz)
    linhas = so.splitlines()
    fim = linhas.pop() if linhas else ""
    fecho = RESUMO.fullmatch(fim)
    if fecho is None or int(fecho.group(1)) != len(SVGS) or int(fecho.group(2)) != len(LUGARES) or int(fecho.group(3)) != len(linhas) or rc != (1 if linhas else 0) or se:
        linhas.append(f"!! the command closed with {fim!r} and exited {rc} for {len(linhas)} finding line(s), stderr {se.strip()[:120]!r}")
    return linhas


def trocar(caminho: Path, antigo: str, novo: str, vezes: int = 1) -> None:
    t = caminho.read_text(encoding="utf-8")
    assert t.count(antigo) == vezes, f"{caminho.name}: {antigo!r} stands {t.count(antigo)} times, not {vezes}"
    caminho.write_text(t.replace(antigo, novo), encoding="utf-8")


def trocar_ocorrencia(caminho: Path, antigo: str, novo: str, k: int) -> None:
    """`antigo` replaced by `novo` at its k-th occurrence (counted from 1) and at no other."""
    partes = caminho.read_text(encoding="utf-8").split(antigo)
    assert len(partes) > k, f"{caminho.name}: {antigo!r} stands {len(partes) - 1} times, not {k}"
    caminho.write_text(antigo.join(partes[:k]) + novo + antigo.join(partes[k:]), encoding="utf-8")


def desenhar_de(raiz: Path) -> dict[str, str]:
    return dg.desenhar_todas(sa.Fonte(raiz))


def mudados(a: dict[str, str], b: dict[str, str]) -> list[str]:
    return sorted(k for k in a if a[k] != b.get(k))


def texto_visivel(svg: str) -> str:
    """What a reader reads in a drawing: the text of each <text> in the order they are drawn, a space between lines."""
    return " ".join("".join(e.itertext()) for e in ET.fromstring(svg).iter(SVG + "text"))  # noqa: S314 - our own drawing


def nomeia(mensagem: str, rel: str, padrao: str) -> bool:
    """True when the message of a draw that stopped names the file and says that this very pattern was not found (a pattern that is a part of another one's text must not
    pass on the other's message)."""
    return rel in mensagem and re.search("the pattern " + re.escape(padrao) + "(?: was not found|, and )", mensagem) is not None


def limites_da_secao(texto: str, titulo: str) -> tuple[int, int]:
    """(start, end) of the body of the section whose heading line is `titulo`, up to the next heading of any level, found by walking the lines (fences skipped): a control
    must not trust the reader it holds."""
    pos, ini, cerca = 0, None, False
    for linha in texto.splitlines(keepends=True):
        s = linha.rstrip("\n")
        if re.match(r" {0,3}(`{3,}|~{3,})", s):
            cerca = not cerca
        elif not cerca and re.match(r"#{1,6} ", s):
            if ini is None and s == titulo:
                ini = pos + len(linha)
            elif ini is not None:
                return ini, pos
        pos += len(linha)
    assert ini is not None, f"no section {titulo!r}"
    return ini, len(texto)


def alt_de(slug: str) -> str:
    """The alt text of the figure `slug` as the tool's table has it, written as an attribute. It is prose: the control cannot work it out, and holds that the documents
    carry the tool's text. The `outra` figure (one the table does not know) has an alt of its own."""
    alt = next((f.alt for f in dg.FIGURAS if f.slug == slug), "Outra figura, que a tabela não conhece")
    return html.escape(alt, quote=False).replace('"', "&quot;")


def bloco(prefixo: str, slug: str = "login") -> str:
    """The <picture> of the figure `slug` as a document at `prefixo` (the folder of the images, as it writes it) must carry it."""
    return (
        "<picture>\n"
        f'  <source media="(prefers-color-scheme: dark)" srcset="{prefixo}{slug}-dark.svg">\n'
        f'  <source media="(prefers-color-scheme: light)" srcset="{prefixo}{slug}.svg">\n'
        f'  <img src="{prefixo}{slug}.svg" alt="{alt_de(slug)}" width="{LARGURA}">\n'
        "</picture>"
    )


def mudar_token(css: str, tema: str, nome: str, novo: str) -> str:
    """The tokens file with the colour `--nome` of the theme's block set to `novo`."""
    ini = css.index(f'[data-theme="{tema}"] {{')
    fim = css.index("}", ini)
    bloco_do_tema, n = re.subn(rf"(--{nome}:\s*)#[0-9a-f]{{6}}", rf"\g<1>{novo}", css[ini:fim], count=1)
    assert n == 1, f"--{nome} is not in the {tema} block of {LAB}"
    return css[:ini] + bloco_do_tema + css[fim:]


def troca(antigo: str, novo: str) -> Callable[[str], str]:
    """An edit of a section: `antigo` replaced by `novo` once (the control checks that the edit changed something)."""
    return lambda corpo: corpo.replace(antigo, novo, 1)


def so_a_cauda(b: str) -> Callable[[str], str]:
    """The caption of the picture `b` replaced by the closing sentence alone (what the figure shows is gone from it)."""
    return lambda corpo: re.sub(re.escape(b) + r"\n\n[^\n]+", lambda _: b + "\n\n" + CAUDA, corpo, count=1)


def troca_fontes(escura: str, clara: str, slug: str = "login") -> Callable[[str], str]:
    """The two <source> swapped: the dark one shows the light file and the light one the dark file."""
    return lambda corpo: corpo.replace(escura, "@@").replace(clara, clara.replace(f"{slug}.svg", f"{slug}-dark.svg")).replace("@@", escura.replace(f"{slug}-dark.svg", f"{slug}.svg"))


def sem_legenda(b: str) -> Callable[[str], str]:
    """The caption of the picture `b` removed (the paragraph after it): the caption of another picture of the section stays."""
    return lambda corpo: re.sub(re.escape(b) + r"\n\n[^\n]+(\n\n|\n?\Z)", lambda m: b + (m.group(1) or "\n"), corpo, count=1)


def na_legenda(b: str, antigo: str, novo: str) -> Callable[[str], str]:
    """`antigo` replaced by `novo` once in the text that follows the picture `b` (its own caption comes first there)."""

    def fn(corpo: str) -> str:
        i = corpo.index(b) + len(b)
        return corpo[:i] + corpo[i:].replace(antigo, novo, 1)

    return fn


def fim_da_legenda(corpo: str, depois_do_bloco: int) -> int:
    """Where the caption that follows a picture ends: its paragraph, up to the blank line (or the end of the section)."""
    m = re.compile(r"\n[ \t]*\n|\s*\Z").search(corpo, depois_do_bloco + 2)
    assert m is not None
    return m.start()


def troca_unidades(ba: str, bb: str) -> Callable[[str], str]:
    """The two units (picture and caption) of the pictures `ba` and `bb` swapped: `ba` stands first in the section and `bb` after it."""

    def fn(corpo: str) -> str:
        ia, ib = corpo.index(ba), corpo.index(bb)
        assert ia < ib, "the section must hold the two pictures in the order of the table before the fault"
        fa, fb = fim_da_legenda(corpo, ia + len(ba)), fim_da_legenda(corpo, ib + len(bb))
        return corpo[:ia] + corpo[ib:fb] + corpo[fa:ib] + corpo[ia:fa] + corpo[fb:]

    return fn


def troca_blocos(ba: str, bb: str) -> Callable[[str], str]:
    """The two pictures swapped, each caption staying where it was."""
    return lambda corpo: corpo.replace(ba, "\0").replace(bb, ba).replace("\0", bb)


def anexa(outra: str) -> Callable[[str], str]:
    """A picture of another figure (with its caption) at the end of the section."""
    return lambda corpo: corpo.rstrip("\n") + "\n\n" + outra + "\n\nA outra figura.\n\n"


class Base(unittest.TestCase):
    maxDiff = None

    def rascunho(self) -> Path:
        """A scratch copy of the sources, the documents and the figures, removed at the end of the test."""
        tmp = tempfile.TemporaryDirectory(prefix="diagramas_")
        self.addCleanup(tmp.cleanup)
        raiz = Path(tmp.name) / "r"
        shutil.copytree(BASE, raiz)
        return raiz

    def pasta_vazia(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="diagramas_")
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def com_defeito(self, raiz: Path, doc: str, secao: str, fn: Callable[[str], str]) -> list[str]:
        """The findings of `--check` over the scratch tree with the section `secao` of `doc` edited by `fn` (the edit is put back at the end)."""
        alvo = raiz / doc
        original = alvo.read_text(encoding="utf-8")
        ini, fim = limites_da_secao(original, secao)
        novo = fn(original[ini:fim])
        assert novo != original[ini:fim], "the edit changed nothing"
        alvo.write_text(original[:ini] + novo + original[fim:], encoding="utf-8")
        try:
            return achados(raiz)
        finally:
            alvo.write_text(original, encoding="utf-8")


class CleanTests(Base):
    def test_check_on_the_tree_by_the_command_line_exits_0(self) -> None:
        r = cli("--check")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("0 finding(s)"), r.stdout)

    def test_the_scratch_copy_is_clean(self) -> None:
        self.assertEqual(achados(self.rascunho()), [])

    def test_the_table_names_the_four_figures_their_70_places_and_the_eight_files(self) -> None:
        self.assertEqual([f.slug for f in dg.FIGURAS], ["arquitetura", "login", "chamada", "equalizacao"])
        for fig, (slug, _, lugares) in zip(dg.FIGURAS, FIGURAS_ESPERADAS, strict=True):
            self.assertEqual(fig.slug, slug)
            self.assertEqual([(lugar.documento, lugar.secao) for lugar in fig.lugares], [(d, s) for d, s, _ in lugares], slug)
        self.assertEqual((len(LUGARES_ARQ), len(LUGARES_LOGIN), len(LUGARES_CHAMADA), len(LUGARES_EQ), len(COMPARTILHADAS)), (16, 18, 19, 17, 18))
        self.assertEqual(sorted(len(slugs) for _, _, _, slugs in COMPARTILHADAS), [2] * 7 + [3] * 4 + [4] * 7)
        self.assertEqual(sorted(p.name for p in (ROOT / "docs" / "images").glob("*.svg")), sorted(SVGS))

    def test_each_place_of_the_documents_carries_the_picture_and_its_caption(self) -> None:
        for slug, _, lugares in FIGURAS_ESPERADAS:
            for doc, secao, prefixo in lugares:
                with self.subTest(slug=slug, doc=doc, secao=secao):
                    texto = (ROOT / doc).read_text(encoding="utf-8")
                    ini, fim = limites_da_secao(texto, secao)
                    corpo = texto[ini:fim]
                    b = bloco(prefixo, slug)
                    self.assertEqual(corpo.count(b), 1)
                    depois = corpo[corpo.index(b) + len(b):]
                    paragrafo = depois.lstrip("\n").split("\n\n")[0].strip()  # the section may be the last of its file: no blank line after the caption
                    self.assertTrue(paragrafo.endswith(CAUDA) and len(paragrafo) > len(CAUDA) + 20, paragrafo)
                    self.assertTrue(depois.startswith("\n\n"), "the caption is the paragraph after the picture")

    def test_where_figures_share_a_section_they_stand_in_the_order_of_the_table(self) -> None:
        for doc, secao, prefixo, slugs in COMPARTILHADAS:
            with self.subTest(doc=doc, secao=secao):
                texto = (ROOT / doc).read_text(encoding="utf-8")
                ini, fim = limites_da_secao(texto, secao)
                corpo = texto[ini:fim]
                posicoes = [corpo.index(bloco(prefixo, slug)) for slug in slugs]
                self.assertEqual(posicoes, sorted(posicoes), slugs)


class SvgTests(Base):
    def setUp(self) -> None:
        self.cores, self.familias = sa.tokens(sa.Fonte(ROOT), LAB)
        self.luz = (ROOT / "docs" / "images" / CLARO).read_text(encoding="utf-8")
        self.luzes = {nome: (ROOT / "docs" / "images" / nome).read_text(encoding="utf-8") for nome in (AR_CLARO, CLARO, CH_CLARO, EQ_CLARO)}

    def test_the_committed_files_pass_the_checker(self) -> None:
        for nome in SVGS:
            tema = "escuro" if "-dark" in nome else "claro"
            texto = (ROOT / "docs" / "images" / nome).read_text(encoding="utf-8")
            with self.subTest(nome=nome):
                self.assertEqual(dg.falhas_do_svg(texto, set(self.cores[tema].values())), [])
                self.assertGreaterEqual(len(set(self.cores[tema].values()) & set(re.findall(r"#[0-9a-f]{6}", texto))), 3)
                raiz = ET.fromstring(texto)  # noqa: S314 - our own drawing
                self.assertEqual((raiz.get("width"), (raiz.get("viewBox") or "").split()[:3]), (str(LARGURA), ["0", "0", str(LARGURA)]))
                self.assertEqual(len(raiz.findall(SVG + "title")), 1)
                self.assertEqual(set(re.findall(r"font-size:(\d+)px", texto)), {"13"}, "the text is 13 px")
                classes = {c for e in raiz.iter() for c in e.get("class", "").split()}
                self.assertTrue(all(c == "dg" or c.startswith("dg-") for c in classes), classes)
                self.assertNotIn("var(", texto)

    def test_the_two_files_of_each_figure_carry_their_own_theme(self) -> None:
        for claro, escuro in (SVGS_ARQ, SVGS_LOGIN, SVGS_CHAMADA, SVGS_EQ):
            with self.subTest(figura=claro):
                escura = (ROOT / "docs" / "images" / escuro).read_text(encoding="utf-8")
                claras, escuras = set(re.findall(r"#[0-9a-f]{6}", self.luzes[claro])), set(re.findall(r"#[0-9a-f]{6}", escura))
                self.assertNotEqual(claras, escuras)
                self.assertFalse(escuras & {self.cores["claro"]["tinta"], self.cores["claro"]["superficie"]}, "the dark file carries the colours of the light one")

    def test_the_checker_finds_each_fault_once(self) -> None:
        tinta, claras = self.cores["claro"]["tinta"], set(self.cores["claro"].values())
        self.assertNotIn(self.cores["escuro"]["tinta"], claras, "the control of the other theme's ink needs a colour the light theme does not have")
        for nome, luz in self.luzes.items():
            casos = (
                ("a width of 800", luz.replace(f'width="{LARGURA}"', 'width="800"', 1), "width=800"),
                ("a colour that is no token", luz.replace(tinta, "#123456", 1), "#123456"),
                ("the dark theme's ink in a light file", luz.replace(tinta, self.cores["escuro"]["tinta"], 1), self.cores["escuro"]["tinta"]),
                ("a fill= with a colour name", luz.replace("<rect ", '<rect fill="red" ', 1), 'fill="red"'),
                ("a style= on an element", luz.replace("<rect ", '<rect style="opacity:.5" ', 1), 'style="opacity:.5"'),
                ("a class with no rule", luz.replace('<text class="dg-t', '<text class="dg-zzz', 1), "dg-zzz"),
                ("a var( ) left in the style", luz.replace(f"fill:{tinta}", "fill:var(--tinta)", 1), "var("),
                ("an open tag", luz.replace("</svg>", "", 1), "not well-formed"),
                ("no <title>", re.sub(r"<title>.*?</title>\n", "", luz, count=1), "no <title>"),
            )
            for descr, mutada, agulha in casos:
                with self.subTest(arquivo=nome, defeito=descr):
                    falhas = dg.falhas_do_svg(mutada, claras)
                    self.assertNotEqual(mutada, luz)
                    self.assertEqual(len(falhas), 1, falhas)
                    self.assertIn(agulha, falhas[0])

    def test_a_literal_colour_in_a_written_file_exits_1_by_the_command_line(self) -> None:
        for nome, luz in self.luzes.items():
            with self.subTest(arquivo=nome):
                raiz = self.rascunho()
                alvo = raiz / "docs" / "images" / nome
                alvo.write_text(luz.replace(self.cores["claro"]["tinta"], "#123456", 1), encoding="utf-8")
                r = cli("--check", "--fonte", str(raiz), "--docs", str(raiz), "--images", str(raiz / "docs" / "images"))
                self.assertEqual((r.returncode, r.stderr), (1, ""), r.stdout)
                nomeadas = [linha for linha in r.stdout.splitlines() if "#123456" in linha]
                self.assertEqual(len(nomeadas), 1, r.stdout)
                self.assertTrue(nomeadas[0].startswith(f"docs/images/{nome}: "), nomeadas)


class NumbersTests(Base):
    def test_logout_timeout_3_to_4_changes_the_two_files_of_login_and_the_text(self) -> None:
        antes = desenhar_de(ROOT)
        n = int(re.search(r"LOGOUT_TIMEOUT = Duration\.ofSeconds\((\d+)\);", (ROOT / SC).read_text(encoding="utf-8")).group(1))  # type: ignore[union-attr]
        self.assertEqual(re.search(r"LOGOUT_TIMEOUT\D*(\d+) s", texto_visivel(antes[CLARO])).group(1), str(n))  # type: ignore[union-attr]
        raiz = self.rascunho()
        trocar(raiz / SC, f"LOGOUT_TIMEOUT = Duration.ofSeconds({n});", f"LOGOUT_TIMEOUT = Duration.ofSeconds({n + 1});")
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_LOGIN))
        for nome in SVGS_LOGIN:
            self.assertEqual(re.search(r"LOGOUT_TIMEOUT\D*(\d+) s", texto_visivel(depois[nome])).group(1), str(n + 1))  # type: ignore[union-attr]
        a = achados(raiz)
        self.assertEqual(sorted(linha.split(": ")[0] for linha in a), sorted(f"docs/images/{s}" for s in SVGS_LOGIN), a)
        self.assertTrue(all("differs from what the code draws" in linha for linha in a), a)

    def test_the_request_timeout_of_the_two_factories_10_to_20_changes_login_and_chamada(self) -> None:
        antes = desenhar_de(ROOT)
        cfg = (ROOT / CFG).read_text(encoding="utf-8")
        padrao = r"(password,\s+Duration\.ofSeconds\()(\d+)(\),)"
        valores = {m.group(2) for m in re.finditer(padrao, cfg)}
        self.assertEqual(len(re.findall(padrao, cfg)), 2)
        self.assertEqual(len(valores), 1)
        n = int(valores.pop())
        for nome in (CLARO, CH_CLARO):
            self.assertEqual(re.search(r"requestTimeout\D*(\d+)\s+s", texto_visivel(antes[nome])).group(1), str(n), nome)  # type: ignore[union-attr]
        raiz = self.rascunho()
        alvo = raiz / CFG
        alvo.write_text(re.sub(padrao, rf"\g<1>{n * 2}\3", alvo.read_text(encoding="utf-8")), encoding="utf-8")
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_LOGIN + SVGS_CHAMADA))  # the arquitetura does not draw the timeout
        for nome in SVGS_LOGIN + SVGS_CHAMADA:
            self.assertEqual(re.search(r"requestTimeout\D*(\d+)\s+s", texto_visivel(depois[nome])).group(1), str(n * 2), nome)  # type: ignore[union-attr]

    def test_max_busy_retries_of_the_two_factories_3_to_5_changes_the_chamada_alone(self) -> None:
        antes = desenhar_de(ROOT)
        cfg = (ROOT / CFG).read_text(encoding="utf-8")
        padrao = r"(password,\s+Duration\.ofSeconds\(\d+\),\s+)(\d+)(,)"
        valores = {m.group(2) for m in re.finditer(padrao, cfg)}
        self.assertEqual(len(re.findall(padrao, cfg)), 2)
        self.assertEqual(len(valores), 1)
        n = int(valores.pop())
        self.assertEqual(re.search(r"maxBusyRetries\D*(\d+)", texto_visivel(antes[CH_CLARO])).group(1), str(n))  # type: ignore[union-attr]
        raiz = self.rascunho()
        alvo = raiz / CFG
        alvo.write_text(re.sub(padrao, rf"\g<1>{n + 2}\3", alvo.read_text(encoding="utf-8")), encoding="utf-8")
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_CHAMADA))
        for nome in SVGS_CHAMADA:
            self.assertEqual(re.search(r"maxBusyRetries\D*(\d+)", texto_visivel(depois[nome])).group(1), str(n + 2))  # type: ignore[union-attr]
        a = achados(raiz)
        self.assertEqual(sorted(linha.split(": ")[0] for linha in a), sorted(f"docs/images/{s}" for s in SVGS_CHAMADA), a)

    def test_max_response_bytes_256_to_128_kib_changes_the_chamada_alone(self) -> None:
        antes = desenhar_de(ROOT)
        m = re.search(r"MAX_RESPONSE_BYTES = (\d+) \* (\d+);", (ROOT / SC).read_text(encoding="utf-8"))
        self.assertIsNotNone(m)
        a, b = int(m.group(1)), int(m.group(2))  # type: ignore[union-attr]
        kib = a * b // 1024
        self.assertEqual(re.search(r"(\d+)\s+KiB", texto_visivel(antes[CH_CLARO])).group(1), str(kib))  # type: ignore[union-attr]
        raiz = self.rascunho()
        trocar(raiz / SC, f"MAX_RESPONSE_BYTES = {a} * {b};", f"MAX_RESPONSE_BYTES = {a // 2} * {b};")
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_CHAMADA))
        for nome in SVGS_CHAMADA:
            self.assertEqual(re.search(r"(\d+)\s+KiB", texto_visivel(depois[nome])).group(1), str(kib // 2))  # type: ignore[union-attr]
        self.assertEqual(sorted(linha.split(": ")[0] for linha in achados(raiz)), sorted(f"docs/images/{s}" for s in SVGS_CHAMADA))

    def test_max_retry_after_sec_60_to_30_changes_the_chamada_alone(self) -> None:
        antes = desenhar_de(ROOT)
        n = int(re.search(r"MAX_RETRY_AFTER_SEC = (\d+);", (ROOT / SC).read_text(encoding="utf-8")).group(1))  # type: ignore[union-attr]
        self.assertEqual(re.search(r"\b(\d+) a (\d+)\s+s\b", texto_visivel(antes[CH_CLARO])).group(2), str(n))  # type: ignore[union-attr]
        raiz = self.rascunho()
        trocar(raiz / SC, f"MAX_RETRY_AFTER_SEC = {n};", f"MAX_RETRY_AFTER_SEC = {n // 2};")
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_CHAMADA))
        for nome in SVGS_CHAMADA:
            self.assertEqual(re.search(r"\b(\d+) a (\d+)\s+s\b", texto_visivel(depois[nome])).group(2), str(n // 2))  # type: ignore[union-attr]
        self.assertEqual(sorted(linha.split(": ")[0] for linha in achados(raiz)), sorted(f"docs/images/{s}" for s in SVGS_CHAMADA))

    def test_one_factory_changed_exits_2_naming_the_file(self) -> None:
        for descr, antigo, novo in (("the request timeout", "Duration.ofSeconds(10),", "Duration.ofSeconds(20),"), ("maxBusyRetries", "            3,\n", "            5,\n")):
            with self.subTest(descr):
                raiz = self.rascunho()
                alvo = raiz / CFG
                t = alvo.read_text(encoding="utf-8")
                ini = t.index("public static SimutConfig https(")
                self.assertIn(antigo, t[ini:])
                alvo.write_text(t[:ini] + t[ini:].replace(antigo, novo, 1), encoding="utf-8")
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""))
                self.assertIn(CFG, se)
                destino = self.pasta_vazia() / "nada"
                rc, so, se = em_processo("--write", "--fonte", str(raiz), "--images", str(destino))
                self.assertEqual(rc, 2)
                self.assertFalse(destino.exists(), "--write on sources that disagree wrote something")

    def test_every_number_the_figures_show_is_the_sources(self) -> None:
        sc, cfg = (ROOT / SC).read_text(encoding="utf-8"), (ROOT / CFG).read_text(encoding="utf-8")

        def le(texto: str, padrao: str) -> re.Match[str]:
            m = re.search(padrao, texto)
            assert m is not None, padrao
            return m

        timeout = le(cfg, r"password,\s+Duration\.ofSeconds\((\d+)\),").group(1)
        logout = le(sc, r"LOGOUT_TIMEOUT = Duration\.ofSeconds\((\d+)\);").group(1)
        ok = le(sc, r"private boolean loginLocked[\s\S]*?statusCode\(\) != (\d+)").group(1)
        conflito = le(sc, r"code == (\d+) && body\.contains").group(1)
        a, b = le(sc, r"MAX_RESPONSE_BYTES = (\d+) \* (\d+);").groups()
        kib = str(int(a) * int(b) // 1024)
        tentativas = le(cfg, r"password,\s+Duration\.ofSeconds\(\d+\),\s+(\d+),").group(1)
        espera_min = le(sc, r"Math\.max\((\d+), Integer\.parseInt\(v\.trim\(\)\)\)").group(1)
        espera_max = le(sc, r"MAX_RETRY_AFTER_SEC = (\d+);").group(1)
        sessao = le(sc, r"boolean needsRelogin = resp\.statusCode\(\) == (\d+)").group(1)
        proibido = le(sc, r"sensors403Quirk && resp\.statusCode\(\) == (\d+)").group(1)
        ocupado = le(sc, r"resp\.statusCode\(\) == (\d+) && isTransientBusy\(resp\) && busyAttempt").group(1)
        limite = le(sc, r"boolean retryable = resp\.statusCode\(\) == (\d+) \|\|").group(1)
        webhook, http = (ROOT / WEBHOOK).read_text(encoding="utf-8"), (ROOT / HTTP).read_text(encoding="utf-8")
        recusas = {s for s, c in re.findall(r'Http\.error\(resp, (\d+), "([a-z_]+)"', webhook) if c != "method_not_allowed"}  # the 405 of a GET is no refusal of a POST
        resposta_ok = le(webhook, r"Http\.json\(resp, (\d+), answer\);").group(1)
        falha_banco = set(re.findall(r'error\(resp, (\d+), "(?:database_unavailable|internal_error)"', http))
        espera_banco = le(http, r'setHeader\("Retry-After", "(\d+)"\)').group(1)
        digitos = le(webhook, r'Pattern\.compile\("\[0-9A-Fa-f\]\{(\d+)\}"\)').group(1)
        corpo_a, corpo_b = le(webhook, r"MAX_BODY_BYTES = (\d+) \* (\d+);").groups()
        corpo_kib = str(int(corpo_a) * int(corpo_b) // 1024)
        minutos = str(int(le(webhook, r"FUTURE_TOLERANCE_SECONDS = (\d+);").group(1)) // 60)
        agents = (ROOT / AGENTS).read_text(encoding="utf-8")
        tomcat = le(agents, r"Tomcat (\d+) \+ Java \d+ \+ PostgreSQL").group(1)
        java = le(agents, r"Tomcat \d+ \+ Java (\d+) \+ PostgreSQL").group(1)
        node = le(agents, r"\(Node\.js (\d+)\+\)").group(1)
        firmware = le(agents, r"\*\*Firmware:\*\* simut-pro v([0-9.]+)-pro ou mais novo").group(1).split(".")
        sdk = le((ROOT / POM_SDK).read_text(encoding="utf-8"), r"<artifactId>simut-sdk</artifactId>\s+<version>([0-9.]+)</version>").group(1).split(".")
        minimo = le((ROOT / FILTRO).read_text(encoding="utf-8"), r"MIN_TOKEN_LENGTH = (\d+);").group(1)
        intervalo = le((ROOT / BOOTSTRAP).read_text(encoding="utf-8"), r"setSyncCooldown\(Duration\.ofSeconds\((\d+)\)\)").group(1)
        segunda = le((ROOT / WEBHOOK).read_text(encoding="utf-8"), r'the "(\d+)nd line"').group(1)
        esperados = {  # what each figure draws: nothing else, but the numbers of the steps that the login draws in their markers
            "arquitetura": ({tomcat, java, node, *firmware, *sdk, minimo, intervalo, segunda}, set()),
            "login": ({timeout, logout, ok, conflito}, {str(k) for k in range(1, 10)}),
            "chamada": ({timeout, kib, tentativas, espera_min, espera_max, sessao, proibido, ocupado, limite, ok, conflito}, set()),
            "equalizacao": ({*recusas, resposta_ok, *falha_banco, espera_banco, digitos, corpo_kib, minutos, intervalo, segunda, ok}, {str(k) for k in range(1, 5)}),
        }
        desenhados = desenhar_de(ROOT)
        for slug, (claro, escuro) in (("arquitetura", SVGS_ARQ), ("login", SVGS_LOGIN), ("chamada", SVGS_CHAMADA), ("equalizacao", SVGS_EQ)):
            for nome in (claro, escuro):
                sem_nomes = re.sub(r"SHA-256|Latin-1", "", texto_visivel(desenhados[nome]))
                numeros = set(re.findall(r"\d+", sem_nomes))
                esperado, passos = esperados[slug]
                with self.subTest(nome=nome):
                    self.assertTrue(esperado <= numeros, f"{esperado} not all in {numeros}")
                    self.assertEqual(numeros - esperado - passos, set(), "a number the sources do not give")


def plano(svg: str) -> str:
    """The visible text of a drawing with the no-break spaces (which keep a number with its name on one line) as plain spaces."""
    return texto_visivel(svg).replace("\u00a0", " ")


def le_arquivo(rel: str, padrao: str) -> str:
    """The first group of `padrao` in a file of the tree, found here with this file's own pattern."""
    m = re.search(padrao, (ROOT / rel).read_text(encoding="utf-8"), re.M)
    assert m is not None, f"{rel}: {padrao}"
    return m.group(1)


def textos_com_posicao(svg: str) -> list[tuple[int, int, str]]:
    """(x, y, text) of every <text> of a drawing, in the order they are drawn, the no-break spaces as plain ones: where a text stands, and not just what it says."""
    return [(int(e.get("x", "0")), int(e.get("y", "0")), "".join(e.itertext()).replace("\u00a0", " ")) for e in ET.fromstring(svg).iter(SVG + "text")]  # noqa: S314 - our own drawing


def y_do_texto(textos: list[tuple[int, int, str]], prefixo: str) -> int:
    """The baseline of the one text that starts with `prefixo`: a text that is missing or stands twice fails here, so that a control that asks where a piece is cannot pass on none."""
    ys = [y for _, y, texto in textos if texto.startswith(prefixo)]
    assert len(ys) == 1, f"{prefixo!r} starts {len(ys)} texts, not one"
    return ys[0]


class ArchitectureTests(Base):
    """What the `arquitetura` draws is read from AGENTS.md, the two poms, the example's classes and its schema: a value changed in a scratch copy of one of them changes the
    two files of the figure alone, `--check` names exactly those two, and the text says the new value."""

    def troca_e_confere(self, rel: str, antigo: str, novo: str, padrao: str, mudam: tuple[str, ...] = SVGS_ARQ) -> None:
        antes = desenhar_de(ROOT)
        raiz = self.rascunho()
        trocar(raiz / rel, antigo, novo)
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(mudam))
        for nome in mudam:
            self.assertRegex(plano(depois[nome]), padrao, nome)
            self.assertNotEqual(plano(antes[nome]), plano(depois[nome]), nome)
        a = achados(raiz)
        self.assertEqual(sorted(linha.split(": ")[0] for linha in a), sorted(f"docs/images/{s}" for s in mudam), a)
        self.assertTrue(all("differs from what the code draws" in linha for linha in a), a)

    def test_node_20_to_22_in_agents_changes_the_arquitetura_alone(self) -> None:
        n = int(le_arquivo(AGENTS, r"\(Node\.js (\d+)\+\)"))
        self.assertRegex(plano(desenhar_de(ROOT)[AR_CLARO]), rf"Node\.js {n}\+")
        self.troca_e_confere(AGENTS, f"(Node.js {n}+)", f"(Node.js {n + 2}+)", rf"Node\.js {n + 2}\+")

    def test_tomcat_and_java_in_agents_change_the_arquitetura_alone(self) -> None:
        tomcat, java = int(le_arquivo(AGENTS, r"Tomcat (\d+) \+ Java")), int(le_arquivo(AGENTS, r"Java (\d+) \+ PostgreSQL"))
        self.troca_e_confere(AGENTS, f"Tomcat {tomcat} + Java {java} + PostgreSQL, com o front", f"Tomcat {tomcat + 1} + Java {java + 4} + PostgreSQL, com o front",
                             rf"(?s)Tomcat {tomcat + 1}\b.*Java {java + 4}\b")

    def test_the_firmware_version_in_agents_changes_the_arquitetura_alone(self) -> None:
        v = le_arquivo(AGENTS, r"\*\*Firmware:\*\* simut-pro (v[0-9.]+-pro) ou mais novo")
        self.troca_e_confere(AGENTS, f"**Firmware:** simut-pro {v} ou mais novo", "**Firmware:** simut-pro v3.1.0-pro ou mais novo", r"simut-pro v3\.1\.0-pro")

    def test_min_token_length_32_to_40_changes_the_arquitetura_alone(self) -> None:
        n = int(le_arquivo(FILTRO, r"MIN_TOKEN_LENGTH = (\d+);"))
        self.assertRegex(plano(desenhar_de(ROOT)[AR_CLARO]), rf"\b{n}\b")
        self.troca_e_confere(FILTRO, f"MIN_TOKEN_LENGTH = {n};", f"MIN_TOKEN_LENGTH = {n + 8};", rf"\b{n + 8}\b")

    def test_the_cooldown_of_5_to_7_s_changes_the_arquitetura_and_the_equalizacao(self) -> None:
        """The two figures read the same pattern of the bootstrap: the interval between two re-reads of a device is drawn by both."""
        n = int(le_arquivo(BOOTSTRAP, r"setSyncCooldown\(Duration\.ofSeconds\((\d+)\)\)"))
        antes = desenhar_de(ROOT)
        for nome in (AR_CLARO, EQ_CLARO):
            self.assertRegex(plano(antes[nome]), rf"\b{n} s\b", nome)
        self.troca_e_confere(BOOTSTRAP, f"setSyncCooldown(Duration.ofSeconds({n}))", f"setSyncCooldown(Duration.ofSeconds({n + 2}))", rf"\b{n + 2} s\b", SVGS_ARQ + SVGS_EQ)

    def test_the_version_of_the_sdk_pom_changes_the_arquitetura_alone(self) -> None:
        v = le_arquivo(POM_SDK, r"<artifactId>simut-sdk</artifactId>\s+<version>([0-9.]+)</version>")
        self.assertRegex(plano(desenhar_de(ROOT)[AR_CLARO]), rf"simut-sdk {re.escape(v)}")
        self.troca_e_confere(POM_SDK, f"<artifactId>simut-sdk</artifactId>\n    <version>{v}</version>", "<artifactId>simut-sdk</artifactId>\n    <version>0.9.0</version>", r"simut-sdk 0\.9\.0")



class EqualizationTests(Base):
    """What the `equalizacao` draws is read from the webhook, the repository, the HTTP helper, the registry and the client: a value changed in a scratch copy of one of them
    changes the two files of the figure alone (the cooldown, which the `arquitetura` draws too, changes both: ArchitectureTests), `--check` names exactly those two, and the
    text says the new value."""

    def troca_e_confere(self, rel: str, antigo: str, novo: str, padrao: str) -> None:
        antes = desenhar_de(ROOT)
        raiz = self.rascunho()
        trocar(raiz / rel, antigo, novo)
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_EQ))
        for nome in SVGS_EQ:
            self.assertRegex(plano(depois[nome]), padrao, nome)
            self.assertNotEqual(plano(antes[nome]), plano(depois[nome]), nome)
        a = achados(raiz)
        self.assertEqual(sorted(linha.split(": ")[0] for linha in a), sorted(f"docs/images/{s}" for s in SVGS_EQ), a)
        self.assertTrue(all("differs from what the code draws" in linha for linha in a), a)

    def test_future_tolerance_300_to_600_s_changes_the_equalizacao_alone_and_the_text_says_10_minutos(self) -> None:
        n = int(le_arquivo(WEBHOOK, r"FUTURE_TOLERANCE_SECONDS = (\d+);"))
        self.assertEqual(n % 60, 0)
        self.assertRegex(plano(desenhar_de(ROOT)[EQ_CLARO]), rf"mais de {n // 60} minutos")
        self.troca_e_confere(WEBHOOK, f"FUTURE_TOLERANCE_SECONDS = {n};", f"FUTURE_TOLERANCE_SECONDS = {n * 2};", rf"mais de {n * 2 // 60} minutos")

    def test_max_body_bytes_256_to_128_kib_changes_the_equalizacao_alone(self) -> None:
        m = re.search(r"MAX_BODY_BYTES = (\d+) \* (\d+);", (ROOT / WEBHOOK).read_text(encoding="utf-8"))
        self.assertIsNotNone(m)
        a, b = int(m.group(1)), int(m.group(2))  # type: ignore[union-attr]
        kib = a * b // 1024
        self.assertRegex(plano(desenhar_de(ROOT)[EQ_CLARO]), rf"\b{kib} KiB")
        self.troca_e_confere(WEBHOOK, f"MAX_BODY_BYTES = {a} * {b};", f"MAX_BODY_BYTES = {a // 2} * {b};", rf"\b{kib // 2} KiB")

    def test_an_error_code_renamed_in_the_webhook_changes_the_equalizacao_alone(self) -> None:
        self.assertIn("missing_uid", plano(desenhar_de(ROOT)[EQ_CLARO]))
        self.troca_e_confere(WEBHOOK, '"missing_uid"', '"uid_ausente"', "uid_ausente")
        raiz = self.rascunho()
        trocar(raiz / WEBHOOK, '"missing_uid"', '"uid_ausente"')
        self.assertNotIn("missing_uid", plano(desenhar_de(raiz)[EQ_CLARO]))

    def test_a_status_changed_in_the_webhook_changes_the_equalizacao_alone(self) -> None:
        self.assertRegex(plano(desenhar_de(ROOT)[EQ_CLARO]), r"403 forbidden_origin")
        self.troca_e_confere(WEBHOOK, 'Http.error(resp, 403, "forbidden_origin"', 'Http.error(resp, 409, "forbidden_origin"', r"409 forbidden_origin")

    def test_the_retry_after_of_the_database_failure_5_to_9_s_changes_the_equalizacao_alone(self) -> None:
        n = le_arquivo(HTTP, r'setHeader\("Retry-After", "(\d+)"\)')
        self.assertRegex(plano(desenhar_de(ROOT)[EQ_CLARO]), rf"Retry-After: {n}\b")
        self.troca_e_confere(HTTP, f'resp.setHeader("Retry-After", "{n}");', 'resp.setHeader("Retry-After", "9");', r"Retry-After: 9\b")

    def test_a_route_of_the_snapshot_renamed_in_the_client_changes_the_equalizacao_alone(self) -> None:
        self.assertIn("GET /api/users", plano(desenhar_de(ROOT)[EQ_CLARO]))
        self.troca_e_confere(SC, 'executeAuthenticated("GET", "/api/users", null, false);', 'executeAuthenticated("GET", "/api/utilizadores", null, false);', "GET /api/utilizadores")


class BoxDrawingTests(Base):
    def test_the_manual_as_committed_has_no_box_drawing_character(self) -> None:
        texto = (ROOT / MANUAL).read_text(encoding="utf-8")
        self.assertEqual([c for c in texto if "\u2500" <= c <= "\u257f"], [])

    def test_one_character_of_a_box_is_exactly_one_finding_and_a_whole_box_is_still_one(self) -> None:
        raiz = self.rascunho()
        alvo = raiz / MANUAL
        original = alvo.read_text(encoding="utf-8")
        for caractere in "┌└│─":
            with self.subTest(caractere=caractere):
                alvo.write_text(original + f"\n{caractere} texto\n", encoding="utf-8")
                a = achados(raiz)
                self.assertEqual(len(a), 1, a)
                self.assertTrue(a[0].startswith(f"{MANUAL}: ") and caractere in a[0], a)
        alvo.write_text(original + "\n┌─┐\n│ │\n└─┘\n", encoding="utf-8")
        a = achados(raiz)
        self.assertEqual(len(a), 1, a)
        alvo.write_text(original, encoding="utf-8")
        self.assertEqual(achados(raiz), [], "the manual put back is not clean")

    def test_a_box_in_another_document_is_no_finding_of_this_check(self) -> None:
        raiz = self.rascunho()
        alvo = raiz / "SECURITY.md"
        alvo.write_text(alvo.read_text(encoding="utf-8") + "\n┌─┐\n", encoding="utf-8")
        self.assertEqual(achados(raiz), [])


class TokenTests(Base):
    def test_a_token_colour_changes_the_files_of_its_theme_alone(self) -> None:
        antes = desenhar_de(ROOT)
        for tema, mudam in (("claro", [AR_CLARO, CLARO, CH_CLARO, EQ_CLARO]), ("escuro", [AR_ESCURO, ESCURO, CH_ESCURO, EQ_ESCURO])):
            with self.subTest(tema=tema):
                raiz = self.rascunho()
                css = raiz / LAB
                css.write_text(mudar_token(css.read_text(encoding="utf-8"), tema, "tinta-2", "#123456"), encoding="utf-8")
                depois = desenhar_de(raiz)
                parados = [n for n in SVGS if n not in mudam]
                self.assertEqual(mudados(antes, depois), sorted(mudam))
                self.assertTrue(all("#123456" in depois[n] for n in mudam) and not any("#123456" in depois[n] for n in parados))
                self.assertEqual(sorted(linha.split(": ")[0] for linha in achados(raiz)), sorted(f"docs/images/{n}" for n in mudam))

    def test_without_the_block_of_tokens_it_exits_2_naming_the_file(self) -> None:
        raiz = self.rascunho()
        trocar(raiz / LAB, '[data-theme="escuro"] {', '[data-theme="escuro-x"] {')
        rc, so, se = verificar(raiz)
        self.assertEqual((rc, so), (2, ""))
        self.assertIn(LAB, se)


class PatternTests(Base):
    def test_every_pattern_the_tool_reads_with_is_held_to_a_control(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        self.assertGreaterEqual(len(fonte.padroes), 122, f"the tool recorded only {len(fonte.padroes)} patterns")  # 2026-12-10: 85 of the login, the chamada and the arquitetura, and 37 more of the equalizacao
        raiz = self.rascunho()
        estragos = (lambda m: "§" + m.group(0)[1:], lambda m: m.group(0)[:-1] + "§")  # the first character of each match, and the last when the first leaves two patterns to be told
        for rel, padrao in fonte.padroes:
            alvo = raiz / rel
            original = alvo.read_text(encoding="utf-8")
            viu = []
            try:
                for k, estraga in enumerate(estragos):
                    estragado = re.sub(padrao, estraga, original, flags=sa.FLAGS_PADRAO)
                    if estragado == original:
                        viu.append("the pattern matches nothing in the file the tool read it from")
                        continue
                    alvo.write_text(estragado, encoding="utf-8")
                    rc, so, se = verificar(raiz)
                    if rc == 2 and nomeia(se, rel, padrao) and not so:
                        destino = self.pasta_vazia() / "nada"
                        rc, so, se = em_processo("--write", "--fonte", str(raiz), "--images", str(destino))
                        self.assertTrue(rc == 2 and not destino.exists(), f"--write on {rel}, pattern {padrao}: exit {rc}, wrote {destino.exists()}")
                        break
                    viu.append(f"{('first', 'last')[k]} character mangled: exit {rc}, message {se.strip()[-200:]}")
                else:
                    self.fail(f"{rel}, pattern {padrao}: {' / '.join(viu)}")
            finally:
                alvo.write_text(original, encoding="utf-8")

    def test_every_file_the_tool_reads_deleted_exits_2_naming_it(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        self.assertEqual(sorted(fonte.lidos), sorted([SC, CFG, EXC, LAB, *FONTES_ARQ, *FONTES_EQ]))
        for rel in fonte.lidos:
            with self.subTest(rel=rel):
                raiz = self.rascunho()
                (raiz / rel).unlink()
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""))
                self.assertIn(rel, se)

    def test_the_arquitetura_reads_each_of_its_sources_with_at_least_one_pattern(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        for rel in FONTES_ARQ:
            with self.subTest(rel=rel):
                self.assertTrue(any(r == rel for r, _ in fonte.padroes), f"no pattern reads {rel}")

    def test_the_equalizacao_reads_each_of_its_sources_with_at_least_one_pattern(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        for rel in (*FONTES_EQ, WEBHOOK, REGISTRO, BOOTSTRAP, SC):
            with self.subTest(rel=rel):
                self.assertTrue(any(r == rel for r, _ in fonte.padroes), f"no pattern reads {rel}")

    def test_the_chamada_reads_each_exception_it_names_from_the_exception_file(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        em_exc = [padrao for rel, padrao in fonte.padroes if rel == EXC]
        for nome in ("SimutException", "SimutAuthException", "SimutPasswordChangeRequiredException", "SimutBusyException", "SimutApiException"):
            self.assertTrue(any(nome in padrao for padrao in em_exc), f"no pattern reads {nome} from {EXC}")

    def test_an_exception_renamed_in_the_exception_file_exits_2_naming_the_file_and_the_name(self) -> None:
        for nome, depois_do_nome in (
            ("SimutException", " extends RuntimeException"),
            ("SimutAuthException", " extends SimutException"),
            ("SimutPasswordChangeRequiredException", " extends SimutException"),
            ("SimutBusyException", " extends SimutException"),
            ("SimutApiException", " extends SimutException"),
        ):
            with self.subTest(nome=nome):
                raiz = self.rascunho()
                trocar(raiz / EXC, f"class {nome}{depois_do_nome}", f"class {nome}X{depois_do_nome}")
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""))
                self.assertIn(EXC, se)
                self.assertIn(nome, se)


class FileTests(Base):
    def test_one_character_changed_gives_exactly_one_finding_with_line_and_column(self) -> None:
        raiz = self.rascunho()
        for k, nome in enumerate(SVGS):
            alvo = raiz / "docs" / "images" / nome
            original = alvo.read_bytes()
            t = original.decode("utf-8")
            for j in range(6):
                i = (len(t) - 1) * j // 5  # the first character, the last (the final newline) and four between
                antes = t[:i].split("\n")
                with self.subTest(nome=nome, offset=i):
                    alvo.write_bytes((t[:i] + "§" + t[i + 1:]).encode("utf-8"))
                    a = achados(raiz)
                    self.assertEqual(len(a), 1, a)
                    self.assertTrue(a[0].startswith(f"docs/images/{nome}: differs from what the code draws, first at line {len(antes)} column {len(antes[-1]) + 1} "), a[0])
                    self.assertIn("--write", a[0])
                    alvo.write_bytes(original)
                    self.assertEqual(achados(raiz), [], f"{nome} put back is not clean")
            self.assertGreater(k, -1)

    def test_a_file_that_is_not_utf_8_gives_one_finding(self) -> None:
        raiz = self.rascunho()
        (raiz / "docs" / "images" / ESCURO).write_bytes(b"\xff\xfe<svg")
        a = achados(raiz)
        self.assertEqual(len(a), 1, a)
        self.assertTrue(a[0].startswith(f"docs/images/{ESCURO}: not UTF-8 text"), a)

    def test_a_deleted_file_gives_one_finding(self) -> None:
        for nome in SVGS:
            with self.subTest(nome=nome):
                raiz = self.rascunho()
                (raiz / "docs" / "images" / nome).unlink()
                a = achados(raiz)
                self.assertEqual(len(a), 1, a)
                self.assertTrue(a[0].startswith(f"docs/images/{nome}: missing"), a)

    def test_an_orphan_svg_gives_one_finding(self) -> None:
        raiz = self.rascunho()
        (raiz / "docs" / "images" / "sobra.svg").write_text("<svg/>\n", encoding="utf-8")
        a = achados(raiz)
        self.assertEqual(len(a), 1, a)
        self.assertTrue(a[0].startswith("docs/images/sobra.svg: "), a)
        self.assertIn("FIGURAS", a[0])
        (raiz / "docs" / "images" / "sobra.svg").unlink()
        (raiz / "docs" / "images" / "nota.png").write_bytes(b"\x89PNG")
        self.assertEqual(achados(raiz), [], "a file that is no .svg is not an orphan")


class DocumentTests(Base):
    """Each fault goes into ONE place of the 70, of one figure; it gives exactly 1 finding, which names the document, the section and the figure, and the other 69 stay clean."""

    def test_each_fault_in_one_place_gives_exactly_one_finding(self) -> None:
        raiz = self.rascunho()
        for slug, _, lugares in FIGURAS_ESPERADAS:
            alt = alt_de(slug)
            for doc, secao, p in lugares:
                b = bloco(p, slug)
                escura = f'<source media="(prefers-color-scheme: dark)" srcset="{p}{slug}-dark.svg">'
                clara = f'<source media="(prefers-color-scheme: light)" srcset="{p}{slug}.svg">'
                outra = bloco(p, "outra")  # a figure the table does not know: the other figure of the table would be a second finding in a section that holds both
                defeitos: tuple[tuple[str, Callable[[str], str], str], ...] = (  # (what is wrong, the edit, what the finding says)
                    ("the <picture> removed", troca(b + "\n", ""), "has no <picture>"),
                    ("the two sources swapped", troca_fontes(escura, clara, slug), " shows "),
                    ("the dark source on another figure", troca(escura, escura.replace(f"{slug}-dark.svg", "outra-dark.svg")), " shows "),
                    ("all three files of another figure", troca(b, outra), "has no <picture>"),
                    ("an empty alt", troca(f'alt="{alt}"', 'alt=""'), "has no alt text"),
                    ("a blank alt", troca(f'alt="{alt}"', 'alt="   "'), "has no alt text"),
                    ("the alt attribute gone", troca(f' alt="{alt}"', ""), "is not in the format"),
                    ("another alt", troca(f'alt="{alt}"', 'alt="Outra descrição"'), "alt text of the <img>"),
                    ("a width of 800", troca(b, b.replace(f'width="{LARGURA}">', 'width="800">')), "is not width="),
                    ("no width", troca(b, b.replace(f' width="{LARGURA}">', ">")), "is not width="),
                    ("no caption", sem_legenda(b), "paragraph after the <picture>"),
                    ("a caption without tools/diagramas.py", na_legenda(b, "`tools/diagramas.py`", "o código"), "paragraph after the <picture>"),
                    ("the picture in another format", troca(b, b.replace("\n  <source", "\n    <source")), "not written exactly"),
                    ("a caption taken by another figure's picture", troca(b + "\n\n", b + "\n\n" + outra + "\n\n"), "paragraph after the <picture>"),
                )
                for descr, fn, agulha in defeitos:
                    with self.subTest(slug=slug, doc=doc, secao=secao, defeito=descr):
                        a = self.com_defeito(raiz, doc, secao, fn)
                        self.assertEqual(len(a), 1, a)
                        self.assertTrue(a[0].startswith(f"{doc}: ") and f'"{secao}"' in a[0], a[0])
                        self.assertIn(f" of {slug} ", a[0])
                        self.assertIn(agulha, a[0])

    def test_a_picture_of_another_figure_in_the_same_section_is_no_finding(self) -> None:
        raiz = self.rascunho()
        for slug, _, lugares in FIGURAS_ESPERADAS:
            for doc, secao, p in lugares:
                with self.subTest(slug=slug, doc=doc, secao=secao):
                    self.assertEqual(self.com_defeito(raiz, doc, secao, anexa(bloco(p, "outra"))), [])

    def test_a_picture_under_the_next_heading_does_not_satisfy_the_section(self) -> None:
        """A section runs to the next heading of ANY level: the block and its caption moved under that heading are 1 finding citing the section they left (2 when that
        heading is a place of the same figure, which then holds the picture twice)."""
        raiz = self.rascunho()
        for slug, _, lugares in FIGURAS_ESPERADAS:
            for doc, secao, p in lugares:
                with self.subTest(slug=slug, doc=doc, secao=secao):
                    alvo = raiz / doc
                    original = alvo.read_text(encoding="utf-8")
                    ini, fim = limites_da_secao(original, secao)
                    corpo = original[ini:fim]
                    b = bloco(p, slug)
                    i = corpo.index(b)
                    m = re.compile(r"\n\n[^\n]+(?:\n\n|\n?\Z)").match(corpo, i + len(b))  # a blank line, the caption, and a blank line (or the end of the file)
                    self.assertIsNotNone(m)
                    j = m.end()  # type: ignore[union-attr]
                    sem = corpo[:i] + corpo[j:]
                    proximo = original[fim:].split("\n", 1)[0]  # the heading the picture goes under (none when the section is the last of the file)
                    texto = original[:ini] + sem + (original[fim:] if fim < len(original) else "## Depois\n\n")
                    k = texto.index("\n", ini + len(sem)) + 1  # just after the next heading's line
                    alvo.write_text(texto[:k] + "\n" + corpo[i:j] + texto[k:], encoding="utf-8")
                    try:
                        a = achados(raiz)
                    finally:
                        alvo.write_text(original, encoding="utf-8")
                    esperados = 1 + (1 if (doc, proximo) in {(d, s) for d, s, _ in lugares} else 0)
                    self.assertEqual(len(a), esperados, a)
                    self.assertTrue(any(x.startswith(f"{doc}: ") and f'"{secao}"' in x for x in a), a)

    def test_the_section_renamed_gives_one_finding_for_each_figure_that_stands_in_it(self) -> None:
        raiz = self.rascunho()
        for doc, secao in sorted({(d, s) for _, _, ls in FIGURAS_ESPERADAS for d, s, _ in ls}):
            with self.subTest(doc=doc, secao=secao):
                esperados = sum(1 for _, _, ls in FIGURAS_ESPERADAS for d, s, _ in ls if (d, s) == (doc, secao))
                alvo = raiz / doc
                original = alvo.read_text(encoding="utf-8")
                self.assertEqual(original.count(f"\n{secao}\n"), 1)
                alvo.write_text(original.replace(f"\n{secao}\n", f"\n{secao} (notas)\n", 1), encoding="utf-8")
                try:
                    a = achados(raiz)
                finally:
                    alvo.write_text(original, encoding="utf-8")
                self.assertEqual(len(a), esperados, a)
                self.assertTrue(all(x == f'{doc}: no section "{secao}"' for x in a), a)

    def test_a_picture_in_the_wrong_section_does_not_satisfy_the_right_one(self) -> None:
        """The MANUAL shows the figures in many sections of one file: the block of one of them removed is 1 finding citing that section, though the file still has the others."""
        raiz = self.rascunho()
        alvo = raiz / MANUAL
        original = alvo.read_text(encoding="utf-8")
        for slug, _, lugares in FIGURAS_ESPERADAS:
            for doc, secao, p in [lugar for lugar in lugares if lugar[0] == MANUAL]:
                with self.subTest(slug=slug, secao=secao):
                    ini, fim = limites_da_secao(original, secao)
                    corpo = original[ini:fim]
                    b = bloco(p, slug)
                    self.assertEqual(corpo.count(b), 1)
                    sem = original[:ini] + corpo.replace(b + "\n", "", 1) + original[fim:]
                    restantes = sum(1 for d, _, _ in LUGARES if d == doc) - 1
                    self.assertEqual(sem.count("<picture>"), restantes, "the file still has the blocks of its other sections")
                    self.assertGreaterEqual(restantes, 2)
                    alvo.write_text(sem, encoding="utf-8")
                    try:
                        a = achados(raiz)
                    finally:
                        alvo.write_text(original, encoding="utf-8")
                    self.assertEqual(len(a), 1, a)
                    self.assertTrue(a[0].startswith(f"{doc}: ") and f'"{secao}"' in a[0], a)

    def test_a_document_gone_gives_one_finding_however_many_places_it_holds(self) -> None:
        for doc in DOCUMENTOS:
            with self.subTest(doc=doc):
                raiz = self.rascunho()
                (raiz / doc).unlink()
                a = achados(raiz)
                self.assertEqual(len(a), 1, a)
                self.assertTrue(a[0].startswith(f"{doc}: cannot be read"), a)


class OrderTests(Base):
    """In a section with two to four figures the pictures stand in the order of the table (arquitetura, login, chamada, equalizacao): a block out of order is exactly 1 finding
    for each neighbouring pair that stands against the order."""

    def test_two_neighbouring_pictures_out_of_order_give_exactly_one_finding(self) -> None:
        raiz = self.rascunho()
        for doc, secao, p, slugs in COMPARTILHADAS:
            for antes, depois in zip(slugs, slugs[1:], strict=False):
                ba, bb = bloco(p, antes), bloco(p, depois)
                for descr, fn in (
                    ("the two units (picture and caption) swapped", troca_unidades(ba, bb)),
                    ("the two pictures swapped, the captions staying where they were", troca_blocos(ba, bb)),
                ):
                    with self.subTest(doc=doc, secao=secao, par=(antes, depois), defeito=descr):
                        a = self.com_defeito(raiz, doc, secao, fn)
                        self.assertEqual(len(a), 1, a)
                        self.assertTrue(a[0].startswith(f"{doc}: ") and f'"{secao}"' in a[0], a[0])
                        self.assertTrue(antes in a[0] and depois in a[0] and "order" in a[0], a[0])

    def test_in_a_section_of_three_or_four_the_first_and_the_last_swapped_give_two_findings(self) -> None:
        raiz = self.rascunho()
        de_tres = [s for s in COMPARTILHADAS if len(s[3]) >= 3]
        self.assertEqual(len(de_tres), 11)
        for doc, secao, p, slugs in de_tres:
            with self.subTest(doc=doc, secao=secao):
                a = self.com_defeito(raiz, doc, secao, troca_unidades(bloco(p, slugs[0]), bloco(p, slugs[-1])))
                self.assertEqual(len(a), 2, a)  # the last stands first and the first last: the pair at each end of the section is against the table, the ones between are not
                self.assertTrue(all(x.startswith(f"{doc}: ") and f'"{secao}"' in x and "order" in x for x in a), a)

    def test_the_order_is_the_one_of_the_table_reversed_it_gives_one_finding_for_each_pair_of_neighbours(self) -> None:
        raiz = self.rascunho()
        with mock.patch.object(dg, "FIGURAS", tuple(reversed(dg.FIGURAS))):
            a = achados(raiz)
        esperadas = {(d, s): len(slugs) - 1 for d, s, _, slugs in COMPARTILHADAS}
        citadas: dict[tuple[str, str], int] = {}
        for x in a:
            chave = (x.split(": ")[0], re.search(r'the section "([^"]+)"', x).group(1))  # type: ignore[union-attr]
            citadas[chave] = citadas.get(chave, 0) + 1
        self.assertEqual(citadas, esperadas, a)
        self.assertEqual(len(a), sum(esperadas.values()))


class UnfitTests(Base):
    def test_a_label_wider_than_its_box_stops_the_draw_naming_the_figure(self) -> None:
        for slug, tabela, chaves in (("arquitetura", "TEXTOS_ARQUITETURA", ("front_nota", "registro_nota")), ("login", "TEXTOS", ("aparelho", "nota_hash")), ("chamada", "TEXTOS_CHAMADA", ("entrada", "envio_nota")), ("equalizacao", "TEXTOS_EQUALIZACAO", ("backend", "nota_recusas"))):
            for chave in chaves:
                with self.subTest(slug=slug, chave=chave), mock.patch.dict(getattr(dg, tabela), {chave: "X" * 90 + " fim"}):
                    rc, so, se = em_processo("--check")
                    self.assertEqual((rc, so), (2, ""))
                    self.assertIn(slug, se)
                    destino = self.pasta_vazia() / "nada"
                    rc, so, se = em_processo("--write", "--images", str(destino))
                    self.assertTrue(rc == 2 and not destino.exists() and slug in se, (rc, se))


class DeterminismTests(Base):
    def test_two_draws_give_the_same_bytes(self) -> None:
        self.assertEqual(desenhar_de(ROOT), desenhar_de(ROOT))

    def test_two_writes_with_other_hash_seeds_give_the_same_files_as_each_other_and_the_committed_ones(self) -> None:
        pastas = []
        for semente in ("1", "2"):
            pasta = self.pasta_vazia() / "escritos"
            r = cli("--write", "--images", str(pasta), env={**os.environ, "PYTHONHASHSEED": semente})
            self.assertEqual((r.returncode, sorted(p.name for p in pasta.iterdir())), (0, sorted(SVGS)), r.stderr)
            pastas.append(pasta)
        for nome in SVGS:
            self.assertEqual((pastas[0] / nome).read_bytes(), (pastas[1] / nome).read_bytes())
            self.assertEqual((pastas[0] / nome).read_bytes(), (ROOT / "docs" / "images" / nome).read_bytes())


class ContentTests(Base):
    def test_the_visible_text(self) -> None:
        for nome in SVGS:
            texto = (ROOT / "docs" / "images" / nome).read_text(encoding="utf-8")
            visivel = texto_visivel(texto)
            titulo = "".join(ET.fromstring(texto).find(SVG + "title").itertext())  # type: ignore[union-attr]  # noqa: S314
            with self.subTest(nome=nome):
                self.assertTrue(visivel.strip())
                self.assertIsNone(re.search(r"\.(?:cpp|h)\b", visivel), "a firmware file name")
                self.assertEqual([c for c in visivel if unicodedata.category(c) == "So"], [], "a symbol or an emoji")
                self.assertNotIn(titulo, visivel, "the title lives in the Markdown, not in the drawing")
                self.assertTrue(titulo.strip())

    def test_the_arquitetura_draws_the_pieces_the_documents_name(self) -> None:
        agents = (ROOT / AGENTS).read_text(encoding="utf-8")
        tomcat, java, node = re.search(r"Ubuntu Server \+ Tomcat (\d+) \+ Java (\d+) \+ PostgreSQL, com o front React / TypeScript \(Node\.js (\d+)\+\)", agents).groups()  # type: ignore[union-attr]
        firmware = le_arquivo(AGENTS, r"\*\*Firmware:\*\* simut-pro (v[0-9.]+-pro) ou mais novo")
        sdk = le_arquivo(POM_SDK, r"<artifactId>simut-sdk</artifactId>\s+<version>([0-9.]+)</version>")
        tabelas = re.findall(r"^CREATE TABLE (\w+) \(", (ROOT / SCHEMA).read_text(encoding="utf-8"), re.M)
        self.assertEqual(tabelas, ["simut_devices", "simut_sensors", "simut_users", "simut_readings", "simut_alarm_events"])
        esperados = ["ApiAccessFilter", "DevicesApiServlet", "SimutWebhookServlet", "SimutClientRegistry", "SimutClient", "SimutBootstrap", "simut.war",
                     "/simut/api/*", "/simut/api/devices/*", "/simut/webhook/simut", "/simut/webhook/simut/alarm", "Authorization: Bearer <SIMUT_API_TOKEN>", "Authorization: Bearer",
                     "Servidor do front ou proxy reverso", "sem o token", "guarda o token", "o token nunca vai ao JavaScript do navegador",  # 2026-12-10: the routes under the context, the server of the front
                     "X-SIMUT-Uid", "X-SIMUT-Cfg", "JDBC", "PostgreSQL", "React", "TypeScript", "Ubuntu Server", "Aparelhos SIMUT",
                     f"Tomcat {tomcat}", f"Java {java}", f"Node.js {node}+", f"simut-sdk {sdk}", f"simut-pro {firmware}", *tabelas]
        for nome in SVGS_ARQ:
            visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
            with self.subTest(nome=nome):
                self.assertEqual([x for x in esperados if x not in visivel], [])
                self.assertRegex(visivel, r"nunca fala com o aparelho")
                self.assertRegex(visivel, r"uma chamada por vez")

    def test_the_equalizacao_draws_the_pieces_the_documents_name(self) -> None:
        webhook = (ROOT / WEBHOOK).read_text(encoding="utf-8")
        recusas = [(s, c) for s, c in re.findall(r'Http\.error\(resp, (\d+), "([a-z_]+)"', webhook) if c != "method_not_allowed"]
        self.assertEqual(len(recusas), 9, recusas)  # the nine refusals the figure names: this test's own pattern finds them
        tabelas = re.findall(r"^CREATE TABLE (\w+) \(", (ROOT / SCHEMA).read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(tabelas), 5)
        esperados = [
            "Aparelho SIMUT", "Backend", "Tomcat", "PostgreSQL", "POST /simut/webhook/simut", "POST /simut/webhook/simut/alarm", "X-SIMUT-Uid", "X-SIMUT-Cfg", "Origin", "Content-Type",
            *(f"{s} {c}" for s, c in recusas), "database_unavailable", "internal_error", "Retry-After: 5", "ON CONFLICT DO NOTHING", "skipped", "200 {status, received, stored, skipped}",
            "syncIfConfigChangedAsync", "fetchSnapshot()", "GET /api/status", "GET /api/config", "GET /api/sensors", "GET /api/alarms", "GET /api/users", "GET /api/login_init",
            "POST /api/login", "UPDATE simut_devices", "cfg_crc", "firmware_version", "last_sync_at", *tabelas,
        ]
        for nome in SVGS_EQ:
            visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
            with self.subTest(nome=nome):
                self.assertEqual([x for x in esperados if x not in visivel], [])
                self.assertRegex(visivel, r"mais de \d+ minutos")
                self.assertRegex(visivel, r"\d+ KiB")

    def test_the_equalizacao_uses_the_classes_of_the_login_and_so_one_accent_and_no_other_colour(self) -> None:
        def classes(nome: str) -> set[str]:
            return {c for e in ET.fromstring((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8")).iter() for c in e.get("class", "").split()}  # noqa: S314

        for login, equalizacao in ((CLARO, EQ_CLARO), (ESCURO, EQ_ESCURO)):
            with self.subTest(nome=equalizacao):
                self.assertLessEqual(classes(equalizacao), classes(login))
                self.assertIn("dg-caixa-acento", classes(equalizacao), "the step markers are the accent")

    def test_the_alt_text_of_the_equalizacao_names_the_lanes_and_the_steps_and_has_no_number(self) -> None:
        alt = next(f.alt for f in dg.FIGURAS if f.slug == "equalizacao")
        for palavra in ("aparelho", "backend", "Tomcat", "PostgreSQL", "webhook", "X-SIMUT-Cfg", "ON CONFLICT DO NOTHING", "syncIfConfigChangedAsync", "fetchSnapshot", "SimutClient", "transação",
                        "sem esperar a releitura", "o webhook chama syncIfConfigChangedAsync"):  # 2026-12-10: the answer does not wait for the re-read, and the webhook is the caller
            self.assertIn(palavra, alt)
        self.assertNotIn("antes de reler", alt)
        self.assertNotIn("o SimutClientRegistry chama", alt)
        self.assertIsNone(re.search(r"\d", alt), "a number in the alt text: numbers are read from the sources, and prose cannot be")

    def test_the_alt_text_of_the_arquitetura_names_the_pieces_and_the_arrows_and_has_no_number(self) -> None:
        alt = next(f.alt for f in dg.FIGURAS if f.slug == "arquitetura")
        for palavra in ("navegador", "React", "backend", "Tomcat", "webhook", "aparelho", "PostgreSQL", "JDBC", "SDK", "HTTP", "servidor do front ou proxy reverso", "Node.js", "sem o token", "guarda o token"):
            self.assertIn(palavra, alt)
        self.assertIsNone(re.search(r"\d", alt), "a number in the alt text: numbers are read from the sources, and prose cannot be")

    def test_every_exception_the_chamada_names_is_declared_in_the_exception_file(self) -> None:
        declaradas = set(re.findall(r"^\s*public (?:static final )?class (\w+Exception) extends ", (ROOT / EXC).read_text(encoding="utf-8"), re.M))
        for nome in SVGS_CHAMADA:
            nomeadas = set(re.findall(r"\bSimut\w*Exception\b", texto_visivel((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))))
            with self.subTest(nome=nome):
                self.assertEqual(nomeadas, {"SimutException", "SimutAuthException", "SimutPasswordChangeRequiredException", "SimutBusyException", "SimutApiException"})
                self.assertEqual(nomeadas - declaradas, set())


    def test_the_arquitetura_puts_the_server_of_the_front_between_the_browser_and_the_backend_and_the_token_on_its_call(self) -> None:
        """2026-12-10: the figure drew the Node.js in the browser's box and the token on the browser's arrow, against its own note (the token is never the browser's). Now the server of
        the front or the reverse proxy stands between the browser and the backend, has the Node.js and holds the token. Top to bottom: the browser, its call without the token, that
        server, its call with `Authorization: Bearer <token>`, the note that the browser never has it, and the backend's frame."""
        ordem = ("Navegador do operador", "sem o token", "Servidor do front ou proxy reverso", "com Node.js", "guarda o token", "/simut/api/*", "Authorization: Bearer <SIMUT_API_TOKEN>",
                 "o token nunca vai ao JavaScript do navegador", "Backend no Ubuntu Server")
        for nome in SVGS_ARQ:
            with self.subTest(nome=nome):
                textos = textos_com_posicao((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
                ys = [y_do_texto(textos, prefixo) for prefixo in ordem]
                self.assertEqual(ys, sorted(set(ys)), "the pieces do not stand top to bottom, each lower than the one before")
                self.assertEqual(sum("Node.js" in texto for _, _, texto in textos), 1, "the Node.js is in one box")
                self.assertEqual([texto for _, y, texto in textos if "SIMUT_API_TOKEN" in texto and y < ys[2]], [], "the token's name stands above the server that holds it")

    def test_the_arquitetura_draws_every_route_with_the_context_of_the_war(self) -> None:
        """2026-12-10: the front's route carried the context (/simut/api/*) and the others did not, though the device posts to /simut/webhook/simut: every route is drawn under the
        context that the pom's finalName gives, and none without it."""
        contexto = le_arquivo(POM_EXEMPLO, r"<finalName>(\w+)</finalName>")
        for nome in SVGS_ARQ:
            visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
            with self.subTest(nome=nome):
                for rota in ("/api/*", "/api/devices/*", "/webhook/simut", "/webhook/simut/alarm"):
                    self.assertIn(f"/{contexto}{rota}", visivel)
                self.assertEqual(re.findall(rf"(?<!/{contexto})/(?:api|webhook)/", visivel), [], "a route without the context")

    def test_a_new_crc_inside_the_interval_is_dropped_and_the_figures_say_so(self) -> None:
        """2026-12-10: the figures said the new CRC "waits" the interval out; the registry drops it (the call answers false and nothing is queued), and the next POST after the window starts
        the re-read. A CRC that comes during a re-read, outside the window, is the one follow-up, which does not wait."""
        n = le_arquivo(BOOTSTRAP, r"setSyncCooldown\(Duration\.ofSeconds\((\d+)\)\)")
        for nome in SVGS_ARQ:
            with self.subTest(nome=nome):
                visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
                self.assertIn(f"e um intervalo de {n} s: nesse tempo, depois de uma releitura, um CRC novo do mesmo aparelho é descartado", visivel)
                self.assertNotIn("depois de cada releitura", visivel)
        for nome in SVGS_EQ:
            with self.subTest(nome=nome):
                visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
                self.assertIn(f"Nos {n} s depois de uma releitura, um CRC novo é descartado, e o próximo POST depois disso dispara outra.", visivel)
                self.assertIn(f"Um CRC diferente que chega durante uma releitura, fora desses {n} s, vira uma única releitura seguinte, que não espera.", visivel)
                self.assertNotIn("para disparar outra", visivel)

    def test_the_equalizacao_says_what_the_code_guarantees_and_no_more(self) -> None:
        """2026-12-10: four sentences went past the code. The answer "comes before" the re-read: the code only does not make the answer wait for it (equalize( ) runs before the answer is
        written, and the re-read runs on another thread). The device "has already received" the 200: nothing here knows it. The registry "calls" syncIfConfigChangedAsync: the webhook does, on
        the thread of the request, and the registry reads the device in its executor. The refusals "in the order it checks": the 413 is checked twice, by the Content-Length and, past the 404
        and the 403 of the source, by what is read."""
        deve = (
            "A resposta não espera a releitura, que roda em outra thread: grava primeiro, equaliza depois.",
            "o webhook chama syncIfConfigChangedAsync, e o SimutClientRegistry lê o aparelho fora da thread do pedido, no executor de threads virtuais.",
            "(pelo Content-Length; sem ele, ao ler o corpo)",
            "O backend recusa antes de gravar:",
            "Se a releitura falha, o erro só vai para o log: a resposta 200 não muda.",
        )
        nao_deve = ("A resposta sai antes", "já recebeu", "o SimutClientRegistry chama", "na ordem em que confere")
        for nome in SVGS_EQ:
            visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
            with self.subTest(nome=nome):
                self.assertEqual([x for x in deve if x not in visivel], [])
                self.assertEqual([x for x in nao_deve if x in visivel], [])

    def test_the_login_says_the_serial_is_the_registered_uids_and_the_change_of_a_password_goes_in_plain_text(self) -> None:
        """2026-12-10: only a SimutClient made by the SimutClientRegistry checks the serial (expectSerial is package-private and only register( ) calls it): the note says "the registered
        uid", and the footer says "texto claro" for what a change of a password sends inside the TLS."""
        for nome in SVGS_LOGIN:
            visivel = plano((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))
            with self.subTest(nome=nome):
                self.assertIn("serial diferente do uid registrado: SimutException", visivel)
                self.assertNotIn("diferente do esperado", visivel)
                self.assertIn("vai em texto claro dentro do TLS", visivel)


class BudgetTests(Base):
    def test_each_file_stays_under_its_watermark(self) -> None:
        for nome in SVGS:
            tamanho = (ROOT / "docs" / "images" / nome).stat().st_size
            with self.subTest(nome=nome):
                self.assertLess(tamanho, MARCA[nome], f"{nome} is {tamanho} bytes; the watermark is {MARCA[nome]}")


class CommandLineTests(Base):
    def test_write_then_check_exits_0(self) -> None:
        raiz = self.rascunho()
        destino = raiz / "docs" / "images"
        shutil.rmtree(destino)
        rc, so, se = em_processo("--write", "--fonte", str(raiz), "--images", str(destino))
        self.assertEqual((rc, se), (0, ""))
        self.assertEqual(sorted(p.name for p in destino.iterdir()), sorted(SVGS))
        self.assertEqual(achados(raiz), [])

    def test_a_file_gone_exits_1_with_one_finding_line(self) -> None:
        raiz = self.rascunho()
        (raiz / "docs" / "images" / CLARO).unlink()
        r = cli("--check", "--fonte", str(raiz), "--docs", str(raiz), "--images", str(raiz / "docs" / "images"))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual((r.stdout.count("missing"), r.stdout.count("\n")), (1, 2), r.stdout)

    def test_sources_that_cannot_be_read_exit_2_and_write_nothing(self) -> None:
        vazia = self.pasta_vazia() / "vazia"
        r = cli("--check", "--fonte", str(vazia))
        self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
        self.assertIn("cannot be read", r.stderr)
        destino = self.pasta_vazia() / "nada"
        r = cli("--write", "--images", str(destino), "--fonte", str(vazia))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(destino.exists())

    def test_preview_writes_a_page_for_each_figure_and_theme_on_githubs_background(self) -> None:
        raiz = self.rascunho()
        previa = self.pasta_vazia() / "previa"
        rc, so, se = em_processo("--preview", str(previa), "--images", str(raiz / "docs" / "images"))
        self.assertEqual((rc, se), (0, ""), so)
        self.assertEqual(sorted(p.name for p in previa.iterdir()), ["arquitetura-claro.html", "arquitetura-escuro.html", "chamada-claro.html", "chamada-escuro.html", "equalizacao-claro.html", "equalizacao-escuro.html", "login-claro.html", "login-escuro.html"])
        for pagina, arquivo, fundo in (
            ("arquitetura-claro.html", AR_CLARO, "#ffffff"),
            ("arquitetura-escuro.html", AR_ESCURO, "#0d1117"),
            ("login-claro.html", CLARO, "#ffffff"),
            ("login-escuro.html", ESCURO, "#0d1117"),
            ("chamada-claro.html", CH_CLARO, "#ffffff"),
            ("chamada-escuro.html", CH_ESCURO, "#0d1117"),
            ("equalizacao-claro.html", EQ_CLARO, "#ffffff"),
            ("equalizacao-escuro.html", EQ_ESCURO, "#0d1117"),
        ):
            with self.subTest(pagina=pagina):
                texto = (previa / pagina).read_text(encoding="utf-8")
                imgs = re.findall(r'<img src="([^"]+)"', texto)
                self.assertEqual(len(imgs), 1)
                alvo = Path(urllib.request.url2pathname(urllib.parse.urlparse(imgs[0]).path)).resolve()
                self.assertEqual(alvo, (raiz / "docs" / "images" / arquivo).resolve())
                self.assertEqual(re.findall(r"background:(#[0-9a-fA-F]{6})", texto), [fundo])
                self.assertIn("width:838px", texto)


class TableTests(Base):
    """Every CREATE TABLE of the example's schema is a table of the figure, however it is spelt: a table the reader does not match is a stop (exit 2) naming the schema, not a
    table left out of the picture. The tables the repository writes are checked against the schema's."""

    def test_a_table_spelt_in_another_way_is_still_in_the_figure(self) -> None:
        esperado = desenhar_de(ROOT)
        for descr, escrita in (
            ("lower case", "create table simut_readings ("),
            ("a schema prefix", "CREATE TABLE public.simut_readings ("),
            ("IF NOT EXISTS", "CREATE TABLE IF NOT EXISTS simut_readings ("),
            ("all three at once", "create table if not exists public.simut_readings ("),
        ):
            with self.subTest(descr):
                raiz = self.rascunho()
                trocar(raiz / SCHEMA, "CREATE TABLE simut_readings (", escrita)
                self.assertEqual(desenhar_de(raiz), esperado)

    def test_a_create_table_that_no_pattern_matches_exits_2_naming_the_schema_and_writes_nothing(self) -> None:
        for descr, escrita in (("a name in quotes", 'CREATE TABLE "simut_readings" ('), ("the paren on the next line", "CREATE TABLE simut_readings\n("), ("a temporary table", "CREATE TEMP TABLE simut_readings (")):
            with self.subTest(descr):
                raiz = self.rascunho()
                trocar(raiz / SCHEMA, "CREATE TABLE simut_readings (", escrita)
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""), se)
                self.assertIn(SCHEMA, se)
                self.assertIn("CREATE TABLE", se)
                destino = self.pasta_vazia() / "nada"
                rc, so, se = em_processo("--write", "--fonte", str(raiz), "--images", str(destino))
                self.assertTrue(rc == 2 and not destino.exists(), (rc, se))

    def test_a_table_the_repository_names_and_the_schema_does_not_exits_2_naming_both_files(self) -> None:
        for velho, novo in (("simut_devices", "simut_aparelhos"), ("simut_sensors", "simut_sensores"), ("simut_users", "simut_usuarios"), ("simut_readings", "simut_leituras"), ("simut_alarm_events", "simut_eventos")):
            for rel in (REPOSITORIO, SCHEMA):
                with self.subTest(tabela=velho, renomeada_em=rel):
                    raiz = self.rascunho()
                    alvo = raiz / rel
                    t = alvo.read_text(encoding="utf-8")
                    self.assertIn(velho, t)
                    alvo.write_text(t.replace(velho, novo), encoding="utf-8")
                    rc, so, se = verificar(raiz)
                    self.assertEqual((rc, so), (2, ""), se)
                    self.assertTrue(REPOSITORIO in se and SCHEMA in se, se)

    def test_a_table_renamed_in_the_schema_and_in_the_repository_changes_the_arquitetura_and_the_equalizacao(self) -> None:
        antes = desenhar_de(ROOT)
        raiz = self.rascunho()
        for rel in (SCHEMA, REPOSITORIO):
            alvo = raiz / rel
            alvo.write_text(alvo.read_text(encoding="utf-8").replace("simut_readings", "simut_leituras"), encoding="utf-8")
        depois = desenhar_de(raiz)
        self.assertEqual(mudados(antes, depois), sorted(SVGS_ARQ + SVGS_EQ))
        for nome in SVGS_ARQ + SVGS_EQ:
            self.assertIn("simut_leituras", plano(depois[nome]))
            self.assertNotIn("simut_readings", plano(depois[nome]))


class PremiseTests(Base):
    """A pattern the figures read with stands as many times in its file as the tool says (once, but for two that the code repeats on purpose, whose copies have to agree), and a
    premise that depends on where it stands is held to its method: a second copy, a changed copy or a moved line is a stop (exit 2) naming the file and the pattern, not a figure
    that is quietly wrong. A number is read from the code, and from the prose only by the label that marks the line (`**Ambiente:**`, `**Firmware:**`)."""

    def exige_2(self, raiz: Path, rel: str, *agulhas: str) -> None:
        rc, so, se = verificar(raiz)
        self.assertEqual((rc, so), (2, ""), se)
        self.assertIn(rel, se)
        for agulha in agulhas:
            self.assertIn(agulha, se)

    def test_the_second_copy_of_the_status_check_changed_exits_2_naming_the_file_and_the_pattern(self) -> None:
        raiz = self.rascunho()
        trocar_ocorrencia(raiz / SC, "if (resp.statusCode() != 200) throw toApiException(resp);", "if (resp.statusCode() != 201) throw toApiException(resp);", 2)
        self.exige_2(raiz, SC, r"throw toApiException\(resp\)")

    def test_a_copy_more_of_the_status_check_exits_2_naming_the_file_and_the_pattern(self) -> None:
        raiz = self.rascunho()
        alvo = raiz / SC
        alvo.write_text(alvo.read_text(encoding="utf-8") + "\n// if (resp.statusCode() != 200) throw toApiException(resp);\n", encoding="utf-8")
        self.exige_2(raiz, SC, r"throw toApiException\(resp\)")

    def test_the_second_copy_of_the_skipped_count_changed_exits_2_naming_the_file_and_the_pattern(self) -> None:
        raiz = self.rascunho()
        alvo = raiz / WEBHOOK
        t = alvo.read_text(encoding="utf-8")
        ms = list(re.finditer(r"\} catch \(InvalidBody e\) \{\s+skipped\+\+;", t))
        self.assertEqual(len(ms), 2)
        alvo.write_text(t[: ms[1].start()] + ms[1].group(0).replace("skipped++;", "skipped += 2;") + t[ms[1].end():], encoding="utf-8")
        self.exige_2(raiz, WEBHOOK, "InvalidBody")

    def test_the_cooldown_stamp_moved_out_of_run_exits_2_naming_the_registry(self) -> None:
        raiz = self.rascunho()
        trocar(raiz / REGISTRO, "                lastSyncNanos.put(key, System.nanoTime());\n", "")
        trocar(raiz / REGISTRO, "start(uid, fresh);", "String key = uid;\n            lastSyncNanos.put(key, System.nanoTime());\n            start(uid, fresh);")
        self.exige_2(raiz, REGISTRO, "lastSyncNanos")

    def test_every_pattern_the_tool_reads_with_exits_2_when_its_file_holds_one_copy_more(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        raiz = self.rascunho()
        for rel, padrao in fonte.padroes:
            alvo = raiz / rel
            original = alvo.read_text(encoding="utf-8")
            m = re.search(padrao, original, sa.FLAGS_PADRAO)
            self.assertIsNotNone(m, (rel, padrao))
            alvo.write_text(original + "\n" + m.group(0) + "\n", encoding="utf-8")  # type: ignore[union-attr]
            try:
                with self.subTest(rel=rel, padrao=padrao[:70]):
                    with self.assertRaises(sa.Falta) as c:
                        (dg.desenhar_todas if rel == LAB else dg.fatos_equalizacao)(sa.Fonte(raiz))
                    mensagem = str(c.exception)
                    citado = re.search(r"the pattern (.*?) matches \d+ time", mensagem, re.S)
                    self.assertTrue(rel in mensagem and citado is not None, mensagem)
                    self.assertIn(citado.group(1), {p for r, p in fonte.padroes if r == rel}, mensagem)  # type: ignore[union-attr]
            finally:
                alvo.write_text(original, encoding="utf-8")

    def test_the_prose_around_the_labels_of_agents_can_change_and_the_figure_does_not(self) -> None:
        esperado = desenhar_de(ROOT)
        raiz = self.rascunho()
        trocar(raiz / AGENTS, "um só, Ubuntu Server", "um único, Ubuntu Server")
        trocar(raiz / AGENTS, ", com o front React / TypeScript (Node.js", " e o front React / TypeScript (Node.js")
        trocar(raiz / AGENTS, "-pro ou mais novo. Contrato", "-pro ou posterior. Contrato")
        self.assertEqual(desenhar_de(raiz), esperado)

    def test_a_line_of_agents_without_the_label_is_not_read_for_a_number(self) -> None:
        esperado = desenhar_de(ROOT)
        raiz = self.rascunho()
        alvo = raiz / AGENTS
        alvo.write_text("Antes: Ubuntu Server + Tomcat 99 + Java 99 + PostgreSQL, com o front React / TypeScript (Node.js 99+)\nEra **Firmware:** simut-pro v1.0.0-pro ou mais novo\n" + alvo.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(desenhar_de(raiz), esperado)

    def test_no_pattern_of_the_figures_that_reads_a_number_starts_in_a_comment_of_the_java_files(self) -> None:
        fonte = sa.Fonte(ROOT)
        dg.desenhar_todas(fonte)
        quantos = 0
        for rel, padrao in fonte.padroes:
            if not rel.endswith(".java") or "(\\d+)" not in padrao:
                continue
            t = fonte.ler(rel)
            m = re.search(padrao, t, sa.FLAGS_PADRAO)
            linha = t[t.rfind("\n", 0, m.start()) + 1: t.find("\n", m.start())].strip()  # type: ignore[union-attr]
            if linha.startswith(("*", "//", "/*")):
                quantos += 1
                self.assertIn(rel, (WEBHOOK,), f"{rel}: the number of {padrao[:60]} is read from a comment")
        self.assertLessEqual(quantos, 1, "only the '2nd line' of the webhook's Javadoc, which the code has no number for")


class AgreementTests(Base):
    """The cross-checks of the facts: where the code says one thing in two places, a copy changed on ONE side exits 2 naming the file and the guard's own message (a guard that
    compares two groups that are literals of its own pattern never fires, and the pattern's 'not found' hides it)."""

    CASOS = (
        # (what, file, regex of the text, its replacement, a fragment of the message of the guard)
        ("FUTURE_TOLERANCE_SECONDS that is no whole number of minutes", WEBHOOK, r"(FUTURE_TOLERANCE_SECONDS = )300;", r"\g<1>301;", "no whole number of minutes"),
        ("MAX_RESPONSE_BYTES that is no whole number of KiB", SC, r"(MAX_RESPONSE_BYTES = 256 \* )1024;", r"\g<1>1001;", "no whole number of KiB"),
        ("MAX_BODY_BYTES that is no whole number of KiB", WEBHOOK, r"(MAX_BODY_BYTES = 256 \* )1024;", r"\g<1>1001;", "no whole number of KiB"),
        ("the 401 of the JSON path", SC, r"(boolean needsRelogin = resp\.statusCode\(\) == )401(\s+\|\| \(resp\.statusCode\(\) == 403 && isSessionExpiredOnPermsLocked)", r"\g<1>402\2", "the 401 of the two paths"),
        ("the 403 of the JSON path", SC, r"(\|\| \(resp\.statusCode\(\) == )403( && isSessionExpiredOnPermsLocked)", r"\g<1>404\2", "the 403 of the two paths"),
        ("the 401 of /api/perms", SC, r"(return perms\.statusCode\(\) == )401;", r"\g<1>402;", "the 401 that /api/perms answers"),
        ("the 503 of the JSON path", SC, r"(boolean retryable = resp\.statusCode\(\) == \d+ \|\| \(resp\.statusCode\(\) == )503", r"\g<1>504", "the 503 of the two paths"),
        ("the 503 of toApiException", SC, r"(if \(code == )503( && isTransientBusy\(resp\)\))", r"\g<1>504\2", "the 503 that waits and the 503 that becomes busy"),
        ("the name of the number of waits in the JSON path", SC, r"(retryable && retry < config\.)maxBusyRetries", r"\g<1>maxRetries", "the number of waits of the two paths"),
        ("the route of the 409 body", SC, r'(body\.contains\(")/api/force_chpass("\))', r"\g<1>/api/force_chpass2\2", "the figure draws one route"),
        ("the timeout of the login", SC, r"(private String fetchNonceLocked\(\) \{\s+HttpRequest req = HttpRequest\.newBuilder\(uri\(\"/api/login_init\"\)\)\s+\.timeout\(config\.)requestTimeout", r"\g<1>loginTimeout", "the figure draws one name"),
        ("the route of the servlet that stands behind the filter", DEVICES, r'(urlPatterns = ")/api/devices(/\*")', r"\g<1>/devices\2", "the figure draws the servlet behind the filter"),
        ("the suffix of the alarm line", WEBHOOK, r'(getServletPath\(\)\.endsWith\(")/alarm("\))', r"\g<1>/alarme\2", "the suffix the servlet takes for the alarm line"),
        ("the name of the registry", REGISTRO, r"(public final class )SimutClientRegistry( implements AutoCloseable)", r"\g<1>SimutRegistry\2", "the figure draws one"),
        ("the method of the snapshot in the registry", REGISTRO, r"(sync\.client\.)fetchSnapshot", r"\g<1>snapshot", "the method the client has and the one the registry calls"),
        ("the ON CONFLICT of the events", REPOSITORIO, r"(\?::jsonb\) )ON CONFLICT DO NOTHING", r"\g<1>ON CONFLICT (device_uid, ts, seq) DO NOTHING", "the readings and the events"),
    )

    def test_a_copy_changed_on_one_side_exits_2_naming_the_file_and_the_guard(self) -> None:
        for descr, rel, regex, novo, fragmento in self.CASOS:
            with self.subTest(descr):
                raiz = self.rascunho()
                alvo = raiz / rel
                t, k = re.subn(regex, novo, alvo.read_text(encoding="utf-8"), count=1)
                self.assertEqual(k, 1, f"{rel}: {regex}")
                alvo.write_text(t, encoding="utf-8")
                with self.assertRaises(sa.Falta) as c:
                    dg.fatos_equalizacao(sa.Fonte(raiz))
                self.assertIn(rel, str(c.exception))
                self.assertIn(fragmento, str(c.exception))

    def test_the_four_the_briefing_names_exit_2_by_the_command_line_naming_the_file(self) -> None:
        for descr, rel, regex, novo, _ in self.CASOS[:4]:
            with self.subTest(descr):
                raiz = self.rascunho()
                alvo = raiz / rel
                alvo.write_text(re.sub(regex, novo, alvo.read_text(encoding="utf-8"), count=1), encoding="utf-8")
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""), se)
                self.assertIn(rel, se)
                destino = self.pasta_vazia() / "nada"
                rc, so, se = em_processo("--write", "--fonte", str(raiz), "--images", str(destino))
                self.assertTrue(rc == 2 and not destino.exists(), (rc, se))


class SvgBranchTests(Base):
    """One control for each branch of the checker of a drawing (falhas_do_svg), on the four light files: each fault gives exactly one failure, which names it. Then the two layers
    that hide each other: the drawing is checked before it is written (exit 2, nothing written), and a written file that equals its drawing is checked again."""

    def setUp(self) -> None:
        self.cores, _ = sa.tokens(sa.Fonte(ROOT), LAB)
        self.claras = set(self.cores["claro"].values())
        self.tinta = self.cores["claro"]["tinta"]
        self.luzes = {nome: (ROOT / "docs" / "images" / nome).read_text(encoding="utf-8") for nome in (AR_CLARO, CLARO, CH_CLARO, EQ_CLARO)}

    def uma_falha(self, texto: str, agulha: str, rotulo: str) -> None:
        falhas = dg.falhas_do_svg(texto, self.claras)
        self.assertEqual(len(falhas), 1, (rotulo, falhas))
        self.assertIn(agulha, falhas[0], rotulo)

    def para_cada_luz(self, descr: str, fn: Callable[[str], str], agulha: str | Callable[[str, str], str]) -> None:
        for nome, luz in self.luzes.items():
            mutada = fn(luz)
            self.assertNotEqual(mutada, luz, f"{nome}: {descr} changed nothing")
            with self.subTest(arquivo=nome, defeito=descr):
                self.uma_falha(mutada, agulha if isinstance(agulha, str) else agulha(luz, mutada), f"{nome}: {descr}")

    def test_a_colour_written_as_a_function_in_the_style_is_one_failure(self) -> None:
        for funcao in ("rgb", "rgba", "hsl", "hsla", "hwb", "lab", "lch", "oklab", "oklch", "color", "color-mix"):
            self.para_cada_luz(f"{funcao}( )", troca(f"fill:{self.tinta}", f"fill:{funcao}(1 2 3)"), "a colour written as a function")

    def test_a_colour_name_in_the_style_is_one_failure(self) -> None:
        for nome_da_cor in ("red", "black", "White", "rebeccapurple"):
            self.para_cada_luz(f"fill:{nome_da_cor}", troca(f"fill:{self.tinta}", f"fill:{nome_da_cor}"), nome_da_cor)
        self.para_cada_luz("stroke:blue", lambda luz: re.sub(r"stroke:#[0-9a-f]{6}", "stroke:blue", luz, count=1), "blue")

    def test_a_colour_attribute_other_than_fill_and_style_is_one_failure(self) -> None:
        for atributo in ("stroke", "color", "stop-color", "flood-color", "lighting-color"):
            self.para_cada_luz(f"{atributo}= on an element", troca("<rect ", f'<rect {atributo}="red" '), f'{atributo}="red"')
        self.para_cada_luz("a style= that is no colour", troca("<rect ", '<rect style="none" '), 'style="none"')

    def test_an_empty_title_and_a_missing_or_empty_style_are_one_failure_each(self) -> None:
        self.para_cada_luz("an empty <title>", lambda luz: re.sub(r"<title>.*?</title>", "<title></title>", luz, count=1), "no <title>")
        self.para_cada_luz("a blank <title>", lambda luz: re.sub(r"<title>.*?</title>", "<title>  </title>", luz, count=1), "no <title>")
        sem_estilo = '<svg xmlns="http://www.w3.org/2000/svg" width="832" height="64" viewBox="0 0 832 64" role="img" class="dg"><title>t</title>{}</svg>\n'
        for descr, estilo in (("no <style> at all", ""), ("an empty <style>", "<style></style>"), ("a blank <style>", "<style>   </style>")):
            with self.subTest(defeito=descr):
                self.uma_falha(sem_estilo.format(estilo), "no <style>", descr)

    def test_the_root_has_to_be_an_svg_of_the_width_with_a_viewbox_of_the_width(self) -> None:
        self.para_cada_luz("a root that is a <g>", lambda luz: luz.replace("<svg ", "<g ", 1).replace("</svg>", "</g>"), "svg}g")
        sem_espaco = self.luzes[CLARO].replace(' xmlns="http://www.w3.org/2000/svg"', "", 1)  # no namespace: the children leave it too, so the root's is the first of the failures
        self.assertTrue(dg.falhas_do_svg(sem_espaco, self.claras)[0].startswith("the root is svg with"))
        self.para_cada_luz("no viewBox", lambda luz: re.sub(r' viewBox="[^"]*"', "", luz, count=1), "viewBox=None")
        self.para_cada_luz("a viewBox of 800", lambda luz: re.sub(r'viewBox="0 0 832 ', 'viewBox="0 0 800 ', luz, count=1), "viewBox=0 0 800")

    def test_a_corner_radius_other_than_6_and_12_in_a_written_file_is_one_failure(self) -> None:
        for velho, novo in (('rx="6"', 'rx="7"'), ('rx="12"', 'rx="13"'), ('rx="6"', 'rx="0"'), ('rx="12"', 'rx="6.5"')):
            self.para_cada_luz(f"{velho} -> {novo}", troca(velho, novo), novo)

    def test_a_coordinate_off_the_4_px_grid_in_a_written_file_is_one_failure(self) -> None:
        def mais_um(padrao: str) -> Callable[[str], str]:
            return lambda luz: re.sub(padrao, lambda m: f"{m.group(1)}{float(m.group(2)) + 1:g}{m.group(3)}", luz, count=1)

        casos = (
            ("a text x", mais_um(r'(<text class="[^"]*" x=")(\d+)(")')),
            ("a text y", mais_um(r'(<text class="[^"]*" x="\d+" y=")(\d+)(")')),
            ("a rect x", mais_um(r'(<rect class="dg-caixa[^"]*" x=")([\d.]+)(")')),
            ("a rect y", mais_um(r'(<rect class="dg-caixa[^"]*" x="[\d.]+" y=")([\d.]+)(")')),
            ("a rect width", mais_um(r'(<rect class="dg-caixa[^"]*" x="[\d.]+" y="[\d.]+" width=")([\d.]+)(")')),
            ("a rect height", mais_um(r'(<rect class="dg-caixa[^"]*" x="[\d.]+" y="[\d.]+" width="[\d.]+" height=")([\d.]+)(")')),
            ("the first x of a polyline", mais_um(r'(<polyline class="[^"]*" points=")(\d+)(,)')),
            ("the first y of a polyline", mais_um(r'(<polyline class="[^"]*" points="\d+,)(\d+)( |")')),
            ("the frame's width", mais_um(r'(<rect class="dg-quadro" x="\.5" y="\.5" width=")(\d+)(")')),
        )
        for descr, fn in casos:
            self.para_cada_luz(descr, fn, "off the 4 px grid")
        circulo = mais_um(r'(<circle class="[^"]*" cx=")(\d+)(")')
        self.assertNotEqual(circulo(self.luzes[CH_CLARO]), self.luzes[CH_CLARO])
        self.uma_falha(circulo(self.luzes[CH_CLARO]), "off the 4 px grid", "a circle cx")

    def test_a_literal_colour_in_the_rules_of_the_builder_stops_the_draw_with_exit_2_and_writes_nothing(self) -> None:
        regras = sa.REGRAS_DG.replace("fill:var(--superficie);stroke:var(--linha-forte)}", "fill:#123456;stroke:var(--linha-forte)}", 1)
        self.assertNotEqual(regras, sa.REGRAS_DG)
        destino = self.pasta_vazia() / "nada"
        with mock.patch.object(sa, "REGRAS_DG", regras):
            rc, so, se = em_processo("--write", "--fonte", str(BASE), "--images", str(destino))
        self.assertEqual((rc, so), (2, ""), se)
        self.assertIn("#123456", se)
        self.assertFalse(destino.exists(), "--write wrote a drawing that has a literal colour")

    def test_a_written_file_that_equals_its_drawing_and_has_a_fault_is_a_finding(self) -> None:
        svg = self.luzes[CLARO].replace(self.tinta, "#123456", 1)
        pasta = self.pasta_vazia()
        (pasta / CLARO).write_text(svg, encoding="utf-8")
        achados_ = dg.conferir_imagens(pasta, {CLARO: svg}, self.cores)
        self.assertEqual(len(achados_), 1, achados_)
        self.assertTrue(achados_[0].startswith(f"docs/images/{CLARO}: ") and "#123456" in achados_[0] and "differs" not in achados_[0], achados_)


class BranchControlTests(Base):
    """The live branches that had no control: a file that cannot be read, a document that is no UTF-8, the whole Box Drawing block, a caption that only closes, a heading that
    stands twice, a preview with a missing file, a source that is no UTF-8."""

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a file of mode 000")
    def test_a_written_file_that_cannot_be_read_gives_one_finding(self) -> None:
        raiz = self.rascunho()
        alvo = raiz / "docs" / "images" / ESCURO
        alvo.chmod(0)
        self.addCleanup(alvo.chmod, 0o644)
        a = achados(raiz)
        self.assertEqual(len(a), 1, a)
        self.assertTrue(a[0].startswith(f"docs/images/{ESCURO}: cannot be read"), a)

    def test_a_document_that_is_not_utf_8_gives_one_finding_without_a_traceback(self) -> None:
        for doc in (MANUAL, "SECURITY.md"):
            with self.subTest(doc=doc):
                raiz = self.rascunho()
                (raiz / doc).write_bytes(b"\xff\xfe## sem utf-8\n")
                a = achados(raiz)
                self.assertEqual(len(a), 1, a)
                self.assertTrue(a[0].startswith(f"{doc}: cannot be read"), a)

    def test_every_character_of_the_box_drawing_block_is_exactly_one_finding(self) -> None:
        raiz = self.rascunho()
        alvo = raiz / MANUAL
        original = alvo.read_text(encoding="utf-8")
        for caractere in ("─", "┐", "┘", "═", "║", "╔", "╗", "╚", "╝", "╭", "╮", "╯", "╰", "╿"):
            with self.subTest(caractere=caractere):
                alvo.write_text(original + f"\n{caractere} texto\n", encoding="utf-8")
                a = achados(raiz)
                self.assertEqual(len(a), 1, a)
                self.assertTrue(a[0].startswith(f"{MANUAL}: ") and caractere in a[0], a)
        for fora in ("⓿", "▀"):  # the characters just outside the block are no box
            with self.subTest(fora=fora):
                alvo.write_text(original + f"\n{fora} texto\n", encoding="utf-8")
                self.assertEqual(achados(raiz), [])
        alvo.write_text(original, encoding="utf-8")

    def test_a_caption_that_is_only_the_closing_sentence_gives_one_finding(self) -> None:
        raiz = self.rascunho()
        for slug, _, lugares in FIGURAS_ESPERADAS:
            doc, secao, p = lugares[0]
            b = bloco(p, slug)
            with self.subTest(slug=slug):
                a = self.com_defeito(raiz, doc, secao, so_a_cauda(b))
                self.assertEqual(len(a), 1, a)
                self.assertTrue(a[0].startswith(f"{doc}: ") and "must say what the figure shows" in a[0], a)

    def test_a_heading_that_stands_twice_in_a_document_is_read_by_its_first(self) -> None:
        texto = "# Um\n\nprimeiro corpo\n\n## Dois\n\nmeio\n\n# Um\n\nsegundo corpo\n"
        corpo = dg.secao_de(texto, "# Um")
        assert corpo is not None
        self.assertIn("primeiro corpo", corpo)
        self.assertNotIn("segundo corpo", corpo)
        self.assertIsNone(dg.secao_de(texto, "# Tres"))

    def test_preview_with_a_missing_file_exits_2_naming_it_and_writes_no_page(self) -> None:
        previa = self.pasta_vazia() / "previa"
        rc, so, se = em_processo("--preview", str(previa), "--images", str(self.pasta_vazia() / "sem-imagens"))
        self.assertEqual((rc, so), (2, ""))
        self.assertIn("cannot be previewed", se)
        self.assertFalse(previa.exists())

    def test_a_source_that_is_not_utf_8_exits_2_naming_the_file(self) -> None:
        for rel in (SC, AGENTS, SCHEMA, LAB):
            with self.subTest(rel=rel):
                raiz = self.rascunho()
                (raiz / rel).write_bytes(b"\xff\xfe\x00 sem utf-8\n")
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""))
                self.assertIn(rel, se)
                self.assertIn("cannot be read", se)


class CommandLineRobustnessTests(Base):
    def test_preview_with_an_empty_name_is_no_check(self) -> None:
        rc, so, se = em_processo("--preview", "", "--images", str(self.pasta_vazia() / "nada"))
        self.assertEqual(rc, 2, (so, se))
        self.assertNotIn("files drawn again", so)
        self.assertIn("--preview", se)

    def test_a_finding_with_an_accent_is_printed_on_an_ascii_stdout(self) -> None:
        raiz = self.rascunho()
        trocar(raiz / MANUAL, "\n## 1. Visão geral e arquitetura de integração\n", "\n## 1. Visão geral e arquitetura de integração (notas)\n", 1)
        buf = io.BytesIO()
        saida = io.TextIOWrapper(buf, encoding="ascii", errors="strict", line_buffering=True)
        with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(io.StringIO()):
            rc = dg.main(["--check", "--fonte", str(raiz), "--docs", str(raiz), "--images", str(raiz / "docs" / "images")])
        saida.flush()
        texto = buf.getvalue().decode("ascii")
        self.assertEqual(rc, 1, texto)
        self.assertIn("Vis\\xe3o geral", texto)
        self.assertTrue(texto.rstrip().endswith("finding(s)"), texto)

    def test_an_exception_that_is_no_falta_exits_2_with_the_message_and_writes_nothing(self) -> None:
        destino = self.pasta_vazia() / "nada"
        for descr, contexto in (
            ("a KeyError of a text", mock.patch.dict(dg.TEXTOS, {"cliente": "{inexistente}"})),
            ("a re.error", mock.patch.object(dg, "desenhar_todas", side_effect=re.error("pattern gone bad"))),
        ):
            with self.subTest(descr), contexto:
                for args in (("--check",), ("--write", "--images", str(destino))):
                    rc, so, se = em_processo(*args)
                    self.assertEqual((rc, so), (2, ""), se)
                    self.assertRegex(se, r"KeyError|[Ee]rror")  # re.error is named PatternError from Python 3.13
                self.assertFalse(destino.exists())


if __name__ == "__main__":
    unittest.main()
