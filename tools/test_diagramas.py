#!/usr/bin/env python3
"""Tests for tools/diagramas.py, the generator of the documentation's figures (2026-12-10; the figures are `login` and `chamada`, in that order).

`--check` is only worth running if it can fail. Each control below puts ONE fault into a scratch copy of the figures' files, of the documents or of the sources the
figure reads its facts from (never into the tree) and requires exactly the findings that fault is about; the first ones require none, on the files as committed.

  clean            `--check` on the tree exits 0 (by the command line); the table names the two figures, the eight places of `login` and the nineteen of `chamada`, and the
                   files on disk are the four it draws; the committed files pass the SVG checker; that checker is held by nine faults put into a copy of the light file (the width, a colour that is no token, the other theme's
                   ink, a fill=, a style=, a class with no rule, a var( ), an open tag, no <title>): exactly one fault each, and by the command line a literal colour in a
                   written file exits 1 with one line naming it
  numbers          LOGOUT_TIMEOUT 3 -> 4 changes the two files of `login` alone and the text says 4 s; the request timeout of the two factories 10 -> 20 changes both figures
                   and the text says 20 s; maxBusyRetries of the two factories 3 -> 5, MAX_RESPONSE_BYTES 256 * 1024 -> 128 * 1024 and MAX_RETRY_AFTER_SEC 60 -> 30 change the
                   two files of `chamada` alone and the text says 5, 128 KiB and 30; one factory changed exits 2 naming the file (the timeout and maxBusyRetries). The number
                   expected is read here with this file's own pattern, not the tool's
  tokens           a light token changed in a copy of lab/web/index.html changes the light file alone, a dark one the dark file alone; the block gone exits 2
  pattern gone     every (file, pattern) the tool read, mangled in a scratch copy, exits 2 naming the file and the pattern, and --write writes nothing; every file it read,
                   deleted, exits 2 naming it; an exception of `chamada` renamed in SimutException.java exits 2 naming that file and the name
  files            one character changed in a written SVG: exactly 1 finding, with the line and the column; a file that is not UTF-8: 1; a file deleted: 1; an .svg in
                   docs/images that no line of the table names: 1
  documents        the figures stand in 27 places (8 of `login`, 19 of `chamada`), a section being the lines from its heading to the next heading of any level: each fault
                   is put into ONE place of ONE figure and gives exactly 1 finding, which names the document and the section, and the 26 others stay clean (no <picture>, the sources swapped, the dark
                   source on another figure, all on another figure, an empty, a blank, a missing and a different alt, a width of 800 or none, no caption, a caption without
                   tools/diagramas.py, another format, the section renamed); a document gone: 1 finding for the document, however many places it holds; a picture of another
                   figure in the same section: 0; one that takes the caption's place: 1; a section renamed: one finding for each figure that stands in it
  order            in a section with two figures the pictures stand in the order of the table (login, chamada): the two units (picture and caption) swapped, or the two
                   pictures alone, give exactly 1 finding that names the document, the section and both figures, in each of the seven sections that hold both; the table
                   reversed gives one finding for each of those seven and nothing else
  unfit text       a label swapped, by a monkeypatch, for a word wider than its box: exit 2 naming the slug, and --write writes nothing
  determinism      two draws give the same bytes; two --write in two processes with the hash seeds 1 and 2 give the same files, and the committed ones
  content          the visible text has no .cpp, no .h, no symbol (category So: an emoji) and no title; every number in it is one of the sources' (read here); every colour is a
                   token; every exception `chamada` names is declared in SimutException.java
  budget           each SVG stays under a watermark of bytes, measured on the first --write
  command line     0 clean, 1 with a finding, 2 when it cannot draw; --write then --check; --preview writes one page for each figure and theme, on GitHub's background
  the tree         the files the tests copy are the same bytes at the end as at the start (tearDownModule)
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
CLARO, ESCURO = "login.svg", "login-dark.svg"
CH_CLARO, CH_ESCURO = "chamada.svg", "chamada-dark.svg"
SVGS_LOGIN, SVGS_CHAMADA = (CLARO, ESCURO), (CH_CLARO, CH_ESCURO)
SVGS = SVGS_LOGIN + SVGS_CHAMADA
LARGURA = 832
SVG = "{http://www.w3.org/2000/svg}"
CAUDA = "A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele."
# The places of the figures, spelled out here and not taken from the tool: (document, the section's heading line, the folder of the images as that document writes it).
# A control that holds the tool to the names it gave itself holds nothing. A section runs from its heading to the next heading of ANY level.
EXEMPLO = "examples/tomcat11-postgresql/README.md"
LUGARES_LOGIN = (
    ("README.md", "## Foco da integração", "docs/images/"),
    (MANUAL, "## 1. Visão geral e arquitetura de integração", "images/"),
    (MANUAL, "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você", "images/"),
    (MANUAL, "### Fluxo de equalização via `X-SIMUT-Cfg`", "images/"),
    (MANUAL, "### 6.1 Autenticação e troca de senha", "images/"),
    (MANUAL, "## 7. Tratamento de erros e mapeamento para a API do React", "images/"),
    (EXEMPLO, "### 6. Cadastre os aparelhos e publique", "../../docs/images/"),
    (EXEMPLO, "## Problemas comuns", "../../docs/images/"),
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
LUGARES = LUGARES_LOGIN + LUGARES_CHAMADA
FIGURAS_ESPERADAS = (("login", SVGS_LOGIN, LUGARES_LOGIN), ("chamada", SVGS_CHAMADA, LUGARES_CHAMADA))
DOCUMENTOS = sorted({doc for doc, _, _ in LUGARES})
# The seven sections that hold both figures: there the pictures have to stand in the order of the table (login, then chamada).
COMPARTILHADAS = tuple(lugar for lugar in LUGARES_LOGIN if lugar[:2] in {lugar2[:2] for lugar2 in LUGARES_CHAMADA})
# The watermark of each file, in bytes: what the first `--write` gave on 2026-12-10, rounded up to the next hundred. It goes down in the change that shrinks a file, and
# a figure that grows past it says so here, on purpose, and not by surprise.
MARCA = {CLARO: 6400, ESCURO: 6400, CH_CLARO: 9900, CH_ESCURO: 9900}  # chamada: 9829 bytes each on its first --write, 2026-12-10
RESUMO = re.compile(r"diagramas: (\d+) files drawn again from the sources and compared as text, (\d+) places read in the documents, (\d+) finding\(s\)")

BASE = Path(".")
_TMP: tempfile.TemporaryDirectory[str] | None = None
ANTES: dict[str, str] = {}


def impressao() -> dict[str, str]:
    """{relative path: sha256} of what the tests copy: the sources, the documents and the two figures."""
    arquivos = [SC, CFG, EXC, LAB, *DOCUMENTOS, *(f"docs/images/{n}" for n in SVGS)]
    return {rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() if (ROOT / rel).is_file() else "absent" for rel in arquivos}


def setUpModule() -> None:
    global BASE, _TMP, ANTES
    ANTES = impressao()
    _TMP = tempfile.TemporaryDirectory(prefix="diagramas_base_")
    BASE = Path(_TMP.name)
    fonte = sa.Fonte(ROOT)
    dg.desenhar_todas(fonte)  # which files the tool reads
    # A file that is not there (a figure not drawn yet) is not copied: the tests that need it fail on their own, and do not take the others with them.
    for rel in sorted({*fonte.lidos, SC, CFG, EXC, LAB, *DOCUMENTOS, *(f"docs/images/{n}" for n in SVGS)}):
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

    def test_the_table_names_the_two_figures_their_27_places_and_the_four_files(self) -> None:
        self.assertEqual([f.slug for f in dg.FIGURAS], ["login", "chamada"])
        for fig, (slug, _, lugares) in zip(dg.FIGURAS, FIGURAS_ESPERADAS, strict=True):
            self.assertEqual(fig.slug, slug)
            self.assertEqual([(lugar.documento, lugar.secao) for lugar in fig.lugares], [(d, s) for d, s, _ in lugares], slug)
        self.assertEqual((len(LUGARES_LOGIN), len(LUGARES_CHAMADA), len(COMPARTILHADAS)), (8, 19, 7))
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

    def test_where_the_two_figures_share_a_section_the_login_stands_first(self) -> None:
        for doc, secao, prefixo in COMPARTILHADAS:
            with self.subTest(doc=doc, secao=secao):
                texto = (ROOT / doc).read_text(encoding="utf-8")
                ini, fim = limites_da_secao(texto, secao)
                corpo = texto[ini:fim]
                self.assertLess(corpo.index(bloco(prefixo, "login")), corpo.index(bloco(prefixo, "chamada")))


class SvgTests(Base):
    def setUp(self) -> None:
        self.cores, self.familias = sa.tokens(sa.Fonte(ROOT), LAB)
        self.luz = (ROOT / "docs" / "images" / CLARO).read_text(encoding="utf-8")
        self.luzes = {nome: (ROOT / "docs" / "images" / nome).read_text(encoding="utf-8") for nome in (CLARO, CH_CLARO)}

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
        for claro, escuro in (SVGS_LOGIN, SVGS_CHAMADA):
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

    def test_the_request_timeout_of_the_two_factories_10_to_20_changes_both_figures(self) -> None:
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
        self.assertEqual(mudados(antes, depois), sorted(SVGS))
        for nome in SVGS:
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
        esperados = {  # what each figure draws: nothing else, but the numbers of the steps that the login draws in their markers
            "login": ({timeout, logout, ok, conflito}, {str(k) for k in range(1, 10)}),
            "chamada": ({timeout, kib, tentativas, espera_min, espera_max, sessao, proibido, ocupado, limite, ok, conflito}, set()),
        }
        desenhados = desenhar_de(ROOT)
        for slug, (claro, escuro) in (("login", SVGS_LOGIN), ("chamada", SVGS_CHAMADA)):
            for nome in (claro, escuro):
                sem_nomes = re.sub(r"SHA-256|Latin-1", "", texto_visivel(desenhados[nome]))
                numeros = set(re.findall(r"\d+", sem_nomes))
                esperado, passos = esperados[slug]
                with self.subTest(nome=nome):
                    self.assertTrue(esperado <= numeros, f"{esperado} not all in {numeros}")
                    self.assertEqual(numeros - esperado - passos, set(), "a number the sources do not give")


class TokenTests(Base):
    def test_a_token_colour_changes_the_files_of_its_theme_alone(self) -> None:
        antes = desenhar_de(ROOT)
        for tema, mudam in (("claro", [CLARO, CH_CLARO]), ("escuro", [ESCURO, CH_ESCURO])):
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
        self.assertGreaterEqual(len(fonte.padroes), 60, f"the tool recorded only {len(fonte.padroes)} patterns")  # 2026-12-10: 30 of the login and 30 more of the chamada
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
        self.assertEqual(sorted(fonte.lidos), sorted([SC, CFG, EXC, LAB]))
        for rel in fonte.lidos:
            with self.subTest(rel=rel):
                raiz = self.rascunho()
                (raiz / rel).unlink()
                rc, so, se = verificar(raiz)
                self.assertEqual((rc, so), (2, ""))
                self.assertIn(rel, se)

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
    """Each fault goes into ONE place of the 27, of one figure; it gives exactly 1 finding, which names the document, the section and the figure, and the other 26 stay clean."""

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
        """The MANUAL shows the figures in 13 sections of one file: the block of one of them removed is 1 finding citing that section, though the file still has the other 12."""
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
    """In a section with two figures the pictures stand in the order of the table (login, then chamada): a block out of order is exactly 1 finding."""

    def test_the_two_pictures_out_of_order_give_exactly_one_finding(self) -> None:
        raiz = self.rascunho()
        for doc, secao, p in COMPARTILHADAS:
            ba, bb = bloco(p, "login"), bloco(p, "chamada")
            for descr, fn in (
                ("the two units (picture and caption) swapped", troca_unidades(ba, bb)),
                ("the two pictures swapped, the captions staying where they were", troca_blocos(ba, bb)),
            ):
                with self.subTest(doc=doc, secao=secao, defeito=descr):
                    a = self.com_defeito(raiz, doc, secao, fn)
                    self.assertEqual(len(a), 1, a)
                    self.assertTrue(a[0].startswith(f"{doc}: ") and f'"{secao}"' in a[0], a[0])
                    self.assertTrue("login" in a[0] and "chamada" in a[0] and "order" in a[0], a[0])

    def test_the_order_is_the_one_of_the_table_reversed_it_gives_one_finding_for_each_shared_section(self) -> None:
        raiz = self.rascunho()
        with mock.patch.object(dg, "FIGURAS", tuple(reversed(dg.FIGURAS))):
            a = achados(raiz)
        self.assertEqual(len(a), len(COMPARTILHADAS), a)
        citadas = sorted((x.split(": ")[0], re.search(r'the section "([^"]+)"', x).group(1)) for x in a)  # type: ignore[union-attr]
        self.assertEqual(citadas, sorted((d, s) for d, s, _ in COMPARTILHADAS))


class UnfitTests(Base):
    def test_a_label_wider_than_its_box_stops_the_draw_naming_the_figure(self) -> None:
        for slug, tabela, chaves in (("login", "TEXTOS", ("aparelho", "nota_hash")), ("chamada", "TEXTOS_CHAMADA", ("entrada", "envio_nota"))):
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

    def test_every_exception_the_chamada_names_is_declared_in_the_exception_file(self) -> None:
        declaradas = set(re.findall(r"^\s*public (?:static final )?class (\w+Exception) extends ", (ROOT / EXC).read_text(encoding="utf-8"), re.M))
        for nome in SVGS_CHAMADA:
            nomeadas = set(re.findall(r"\bSimut\w*Exception\b", texto_visivel((ROOT / "docs" / "images" / nome).read_text(encoding="utf-8"))))
            with self.subTest(nome=nome):
                self.assertEqual(nomeadas, {"SimutException", "SimutAuthException", "SimutPasswordChangeRequiredException", "SimutBusyException", "SimutApiException"})
                self.assertEqual(nomeadas - declaradas, set())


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
        self.assertEqual(sorted(p.name for p in previa.iterdir()), ["chamada-claro.html", "chamada-escuro.html", "login-claro.html", "login-escuro.html"])
        for pagina, arquivo, fundo in (
            ("login-claro.html", CLARO, "#ffffff"),
            ("login-escuro.html", ESCURO, "#0d1117"),
            ("chamada-claro.html", CH_CLARO, "#ffffff"),
            ("chamada-escuro.html", CH_ESCURO, "#0d1117"),
        ):
            with self.subTest(pagina=pagina):
                texto = (previa / pagina).read_text(encoding="utf-8")
                imgs = re.findall(r'<img src="([^"]+)"', texto)
                self.assertEqual(len(imgs), 1)
                alvo = Path(urllib.request.url2pathname(urllib.parse.urlparse(imgs[0]).path)).resolve()
                self.assertEqual(alvo, (raiz / "docs" / "images" / arquivo).resolve())
                self.assertEqual(re.findall(r"background:(#[0-9a-fA-F]{6})", texto), [fundo])
                self.assertIn("width:838px", texto)


if __name__ == "__main__":
    unittest.main()
