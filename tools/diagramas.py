#!/usr/bin/env python3
"""Draws and checks the figures of the documentation: docs/images/<slug>.svg and docs/images/<slug>-dark.svg, one file for each theme of the Ângulo (2026-12-10).

The figures are drawn by the code, not by hand, as in the open-source simut (tools/readme_diagram.py): the numbers, the routes, the headers and the names of the SDK that a
figure shows are read from the sources of this repository with patterns, so a figure that has fallen behind the code is a red gate and not a wrong picture. The builder is
tools/svg_angulo.py (the 4 px grid, 13 px text, a text that may not overlap another nor cross the edge of a box, the same bytes from the same calls). An SVG shown by <img>
cannot see the page's CSS, so each file carries the rules it uses in a <style>, with its theme's values written in; the documents pick the file with <picture> and
prefers-color-scheme (an SVG that switched by a media query of its own would follow the operating system, not GitHub's theme). The drawing is 832 px wide because GitHub's
README column is 838 px wide (measured by the simut on 2026-11-07, Chrome, signed out), so its 13 px text is shown at 13 px there.

What it reads (every pattern is recorded in the Fonte of the builder, and tools/test_diagramas.py mangles each one in a scratch copy):
  lab/web/index.html                   the generated block of tokens of the Ângulo: the colours of the two themes and the font stacks
  java/.../SimutClient.java            the routes, the fields, the status, the exceptions and the timeout of the login, of the calls after it and of the logout
  java/.../model/SimutConfig.java      the default request timeout (the two factories have to agree) and what the change of a password sends over HTTPS

FIGURAS is the table: for each figure its slug, the places in the documents where it stands (a list of (document, section): a figure may stand in many), its alt text and the
function that draws it. To add a figure: write its drawing function and one line there; --write draws it, --check holds it.

  --write      draws every figure in both themes and writes the files into --images (default docs/images); the same sources give the same bytes.
  --check      draws them again and compares the TEXT with the written files, and reads the documents. One line for each finding: a file that differs (with the line and the
               column of the first difference, and the SVG faults it has), is missing or is not UTF-8; an .svg in the folder that no line of FIGURAS names; a document that
               cannot be read; a place whose section is gone or does not hold the figure's <picture> in the format below, with its caption. Exit 0 clean, 1 with findings, 2
               when it cannot draw (a pattern gone from the sources, a file it reads gone, a text that does not fit or overlaps), with the file and the pattern in the message.
  --preview P  writes P/<slug>-<theme>.html: the theme's file through an <img>, on the background GitHub gives that theme, in a column of GitHub's width.
  --images     the folder of the files (the tests point it at a scratch copy).
  --docs       the root the documents of FIGURAS are read under (default: the repository; the tests point it at a scratch copy).
  --fonte      the root the facts are read from (default: the repository; the tests point it at a scratch copy).

A place is a section of a document: the lines from its heading to the next heading of any level (a heading inside a code fence is no heading). The figure's <picture> has to
stand in that section, and not just anywhere in the file, exactly as below (the paths are relative to the document: docs/images/... in the README.md of the root, images/...
in docs/MANUAL.md, ../../docs/images/... in the example's README), and the paragraph that follows it is its caption: a sentence that says what the figure shows and ends with
CAUDA. A section may hold the pictures of several figures; each is found by the names of its own files.

    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
      <img src="images/login.svg" alt="the alt text of FIGURAS" width="832">
    </picture>

tools/test_diagramas.py holds the controls of --check.
"""

from __future__ import annotations

import argparse
import html
import pathlib
import posixpath
import re
import sys
import xml.etree.ElementTree as ET  # noqa: S405 - only our own drawings are parsed
from collections.abc import Callable, Collection, Sequence
from typing import NamedTuple

TOOLS = pathlib.Path(__file__).resolve().parent
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import svg_angulo as sa  # noqa: E402 - the path is set above; tools/ is not a package

IMAGENS_REL = "docs/images"  # where the files live, as the documents' relative paths are made from it
IMAGENS = ROOT / IMAGENS_REL
LAB = "lab/web/index.html"  # the generated block of tokens of the Ângulo: the colours and the font stacks
SC = "java/src/main/java/io/github/angelointj/simut/SimutClient.java"
CFG = "java/src/main/java/io/github/angelointj/simut/model/SimutConfig.java"
TEMAS = ("claro", "escuro")
LARGURA = sa.LARGURA_README  # 832: GitHub's README column is 838 px (2026-11-07), and the <img> says 832 too
SVG = "{http://www.w3.org/2000/svg}"
FUNDO_GITHUB = {"claro": "#ffffff", "escuro": "#0d1117"}  # the preview's backgrounds: GitHub's light and dark page (the simut, 2026-11-07); never written into a drawing
CAUDA = "A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele."

TemaCss = Callable[[set[str]], str]  # the <style> of a theme for the dg-* classes a drawing uses


class Lugar(NamedTuple):
    documento: str  # from the root the documents are read under (--docs): "docs/MANUAL.md"
    secao: str  # the heading line of the section, with its # marks: "### 6.1 Autenticação e troca de senha"


class Figura(NamedTuple):
    slug: str  # the name of its files: <slug>.svg (light) and <slug>-dark.svg (dark)
    lugares: tuple[Lugar, ...]
    alt: str  # the alt text of the <img>; no number in it (a number is read from the sources, and prose cannot be)
    desenhar: Callable[[sa.Fonte, TemaCss], str]


# ---- the words of the login figure ---------------------------------------------------------------------------------------------------------------------------
# {fields} are filled from the sources (fatos_login); `code` marks what is set in the code's font. Visible text: Portuguese, sentence case, no file name of the firmware.
TEXTOS = {
    "cliente": "Seu backend ({classe})",
    "aparelho": "Aparelho SIMUT",
    "titulo": "Login do {classe} no aparelho SIMUT: pedidos, respostas e exceções",
    "init_pedido": "`{metodo_init} {rota_init}`",
    "init_prazo": "prazo de `{prazo_nome}`, {prazo} s por padrão",
    "init_resposta": "`{ok_init}` com `{nonce}`, `{serial}` e `{locked}`",
    "nota_serial": "`{serial}` diferente do esperado: `{exc_serial}`, e nenhuma senha sai.\n`{locked}`: `{exc_auth}` com o tempo de bloqueio.",
    "nota_hash": "`{campo_pass}` é o {hash} da senha, em hexadecimal, dos bytes Latin-1.",
    "login_pedido": "`{metodo_login} {rota_login}` com `{campo_user}`, `{campo_pass}` e `{campo_nonce}`",
    "login_resposta": "`{ok_login} {cabecalho_cookie}: {cookie}=…`",
    "login_resposta_2": "e o campo `{campo_redirect}`",
    "nota_status": "Status diferente de `{ok_login}`: `{exc_auth}`.\n`{campo_redirect}` igual a `{redirect_troca}`: senha temporária.\nNesse caso, `{entrar}()` devolve `false`.",
    "chamadas": "chamadas seguintes: `{cabecalho_auth}: {esquema} <sessão>`",
    "chamadas_resposta": "`{ok_chamada}`; ou `{conflito}` com `{rota_troca}` no corpo, se a senha é temporária",
    "nota_conflito": "Vira `{exc_troca}`; a troca vai em `{metodo_troca} {rota_troca}`.",
    "logout_pedido": "`{metodo_logout} {rota_logout}`",
    "logout_prazo": "em `{fechar}()`, com prazo de até `{logout_nome}`: {logout_s} s",
    "nota_fechar": "`{fechar}()` ignora a falha do logout.",
    "rodape": "Por HTTPS o login é o mesmo. A troca de senha vai em texto dentro do {tls}, e por HTTP vai como {hash}.\nFixe o certificado do aparelho.",
}


# ---- the facts: read from the sources ------------------------------------------------------------------------------------------------------------------------
def fatos_login(fonte: sa.Fonte) -> dict[str, str]:
    """What the login figure draws, read from the sources in `fonte`: every value is a group of a pattern, none is written here."""
    f: dict[str, str] = {}

    def ler(rel: str, padrao: str, *nomes: str) -> None:
        for nome, valor in zip(nomes, fonte.achar(rel, padrao).groups(), strict=True):
            f[nome] = valor

    ler(SC, r"^public final class (SimutClient) implements AutoCloseable \{", "classe")
    # the default timeout: the two factories of the configuration give it, and they have to agree
    de = {
        esquema: fonte.achar(
            CFG,
            rf'public static SimutConfig {esquema}\(String host, int port, String username, String password\) \{{\s+return new SimutConfig\(\s+buildUri\("{esquema}", host, port\),'
            r"\s+username,\s+password,\s+Duration\.ofSeconds\((\d+)\),",
        ).group(1)
        for esquema in ("http", "https")
    }
    if de["http"] != de["https"]:
        raise sa.Falta(f"{CFG}: SimutConfig.http gives a request timeout of {de['http']} s and SimutConfig.https of {de['https']} s: the figure draws one default, so they have to agree")
    f["prazo"] = de["http"]
    # GET /api/login_init, and what the client does with the answer
    ler(SC, r'private String fetchNonceLocked\(\) \{\s+HttpRequest req = HttpRequest\.newBuilder\(uri\("(/api/login_init)"\)\)\s+\.timeout\(config\.(requestTimeout)\(\)\)\s+\.(GET)\(\)',
        "rota_init", "prazo_nome", "metodo_init")
    ler(SC, r'HttpResponse<String> resp = sendOnceMoreIfClosedUnanswered\(http, req\);\s+if \(resp\.statusCode\(\) != (\d+)\) \{\s+throw new SimutAuthException\(resp\.statusCode\(\), \d+, '
            r'parseRetryAfter\(resp, \d+\), "login_init failed', "ok_init")
    ler(SC, r'if \(asBool\(m\.get\("(locked)"\)\)\) \{\s+throw new (SimutAuthException)\(\d+, \d+, asInt\(m\.get\("lockSec"\)\), "Client IP is locked out"\);', "locked", "exc_auth")
    ler(SC, r'String serial = asStr\(m\.get\("(serial)"\)\);\s+String expected = expectedSerial;\s+if \(expected != null && !serial\.isEmpty\(\) && !serial\.equalsIgnoreCase\(expected\)\) \{'
            r'\s+throw new (SimutException)\([^;]*no password was sent to it"\);', "serial", "exc_serial")
    ler(SC, r'return asStr\(m\.get\("(nonce)"\)\);', "nonce")
    # POST /api/login: the form, the hash, the status
    ler(SC, r'String nonce = fetchNonceLocked\(\);\s+Map<String, String> form = new LinkedHashMap<>\(\);\s+form\.put\("(user)", config\.username\(\)\);'
            r'\s+form\.put\("(pass)", sha256Latin1Hex\(currentPassword\)\);\s+form\.put\("(nonce)", nonce\);\s+HttpResponse<String> resp = sendForm\("(/api/login)", form, null\);'
            r'\s+if \(resp\.statusCode\(\) != (\d+)\) \{\s+throw parseAuthError\(resp\);', "campo_user", "campo_pass", "campo_nonce", "rota_login", "ok_login")
    ler(SC, r"private HttpResponse<String> sendForm\(String path, Map<String, String> form, String bearerToken\) \{[\s\S]*?\.(POST)\(HttpRequest\.BodyPublishers\.ofString\(encoded\.toString\(\), "
            r"StandardCharsets\.UTF_8\)\);", "metodo_login")
    fonte.exigir(SC, r"private static SimutAuthException parseAuthError\(HttpResponse<String> resp\) \{", "the figure says a login the device refuses is a SimutAuthException")
    ler(SC, r'public static String sha256Latin1Hex\(String plain\) \{[\s\S]*?MessageDigest md = MessageDigest\.getInstance\("(SHA-256)"\);\s+'
            r"byte\[\] digest = md\.digest\(plain\.getBytes\(StandardCharsets\.ISO_8859_1\)\);\s+StringBuilder hex = new StringBuilder\(digest\.length \* 2\);\s+"
            r"for \(byte b : digest\) \{\s+hex\.append\(Character\.forDigit\(\(b >> 4\) & 0xF, 16\)\);", "hash")
    # the answer: the cookie and the redirect (a login that does not depend on HTTPS: no isHttps between the start of loginLocked and its last statement)
    ler(SC, r'for \(String setCookie : resp\.headers\(\)\.allValues\("(Set-Cookie)"\)\) \{\s+for \(String part : setCookie\.split\(";"\)\) \{\s+String trimmed = part\.trim\(\);'
            r'\s+if \(trimmed\.startsWith\("(SIMUTSESS)="\)\) \{', "cabecalho_cookie", "cookie")
    ler(SC, r'private boolean loginLocked\(\) \{(?:(?!isHttps)[\s\S])*?this\.token = sessToken;(?:(?!isHttps)[\s\S])*?return !"(/force_chpass)"\.equals\(asStr\(body\.get\("(redirect)"\)\)\);',
        "redirect_troca", "campo_redirect")
    ler(SC, r"public boolean (login)\(\) \{\s+lock\.lock\(\);\s+try \{\s+return loginLocked\(\);", "entrar")
    # the calls after it, the 409 and the change of the password
    ler(SC, r'\.GET\(\);\s+if \(token != null\) \{\s+b\.header\("(Authorization)", "(Bearer) " \+ token\);', "cabecalho_auth", "esquema")
    ler(SC, r"if \(resp\.statusCode\(\) != (\d+)\) throw toApiException\(resp\);", "ok_chamada")
    ler(SC, r'private static RuntimeException toApiException\(HttpResponse<String> resp\) \{\s+int code = resp\.statusCode\(\);\s+String body = resp\.body\(\);'
            r'\s+if \(code == (\d+) && body\.contains\("(/api/force_chpass)"\)\) \{\s+return new (SimutPasswordChangeRequiredException)\(', "conflito", "rota_troca", "exc_troca")
    ler(SC, r'HttpResponse<String> resp = executeAuthenticated\("(POST)", "(/api/force_chpass)", form, false\);', "metodo_troca", "rota_troca_post")
    if f["rota_troca_post"] != f["rota_troca"]:
        raise sa.Falta(f"{SC}: the 409 names {f['rota_troca']} and the change of the password goes to {f['rota_troca_post']}: the figure draws one route")
    # close( ) and the logout
    ler(SC, r"static final Duration (LOGOUT_TIMEOUT) = Duration\.ofSeconds\((\d+)\);", "logout_nome", "logout_s")
    ler(SC, r'Duration timeout = config\.requestTimeout\(\)\.compareTo\(LOGOUT_TIMEOUT\) < 0 \? config\.requestTimeout\(\) : LOGOUT_TIMEOUT;\s+HttpRequest req = HttpRequest\.newBuilder\(uri\("(/logout)"\)\)'
            r'\s+\.timeout\(timeout\)\s+\.header\("Authorization", "Bearer " \+ token\)\s+\.(GET)\(\)', "rota_logout", "metodo_logout")
    fonte.exigir(SC, r"boundedSend\(http, req\);\s+\} catch \(IOException \| InterruptedException e\) \{\s+if \(e instanceof InterruptedException\) Thread\.currentThread\(\)\.interrupt\(\);"
                     r"\s+\} finally \{\s+token = null;", "the figure says close( ) ignores the failure of the logout")
    ler(SC, r"public void (close)\(\) \{\s+closed = true;\s+closeSignal\.countDown\(\);\s+try \{\s+logout\(\);", "fechar")
    # the footer: HTTPS
    fonte.exigir(SC, r"String encoded = config\.isHttps\(\) \? newPassword : sha256Latin1Hex\(newPassword\);",
                 "the figure says the change of a password goes in plain text over HTTPS and as a hash over HTTP")
    ler(CFG, r"@return \{@code true\} for https, where password changes go in plain text inside (TLS);", "tls")
    fonte.exigir(SC, r"purpose: against that, HTTPS with the device's certificate pinned\.", "the figure says to pin the certificate of the device")
    return f


# ---- the login figure ----------------------------------------------------------------------------------------------------------------------------------------
class SequenciaLogin(sa.Sequencia):
    """The builder's sequence, laid out for the README's 832 px: a wider header for the client (its name has a class in it), the device's line at the right margin, notes that
    wrap and may hold code, and a footer across both lines. The rows are the builder's own (pedido, resposta), kept and drawn at the end by desenhar( ), when the lines' length
    is known, so that the lines go under everything. A note has paragraphs, one for each line of its text."""

    X_C, X_A = 140, 720
    LARGURA_CLIENTE, LARGURA_APARELHO = 216, 160  # the headers are centred on their lines: 32 px of margin at each side of the 832
    LARGURA_NOTA = 552  # the widest a note may be: it starts 16 px right of the client's line and ends 12 px before the device's
    MARGEM = 32

    def __init__(self, s: sa.Svg, cliente: str, aparelho: str) -> None:
        super().__init__(s, cliente, aparelho)
        linhas = max(len(sa.quebrar(cliente, self.LARGURA_CLIENTE - 24)), len(sa.quebrar(aparelho, self.LARGURA_APARELHO - 24)))
        self.h_cabecalho = 16 + 16 * linhas
        self.y = 16 + self.h_cabecalho + 16  # the rows start 16 px under the headers
        self.rodape = ""

    def nota(self, lado: str, texto: str, numero: int | None = None) -> None:
        linhas: list[sa.Runs] = []
        for paragrafo in texto.split("\n"):
            linhas += sa.quebrar_runs(sa.runs_de(paragrafo), self.LARGURA_NOTA - 24)
        w = -(-(max(sa.largura_runs(linha) for linha in linhas) + 24) // 8) * 8
        self.linhas.append(("nota", (lado, linhas, w), numero, self.y, self.y + 16))
        self.y += 16 + 16 * len(linhas) + 12

    def desenhar(self) -> None:
        s = self.s
        sa.bloco(s, self.X_C - self.LARGURA_CLIENTE // 2, 16, self.LARGURA_CLIENTE, [(self.cliente, "dg-t dg-b")], altura=self.h_cabecalho)
        sa.bloco(s, self.X_A - self.LARGURA_APARELHO // 2, 16, self.LARGURA_APARELHO, [(self.aparelho, "dg-t dg-b")], altura=self.h_cabecalho)
        fim = self.y
        for x in (self.X_C, self.X_A):
            s.linha([(x, 16 + self.h_cabecalho), (x, fim)], "dg-fio-fino")
        for tipo, dados, numero, y, y_seta in self.linhas:
            if tipo == "nota":
                lado, linhas, w = dados
                sa.bloco(s, self.X_C + 16 if lado == "cliente" else self.X_A - 16 - w, y, w, [(linha, "dg-n") for linha in linhas], "dg-caixa-2", 6)
                if numero:
                    self._marca(y_seta, numero)
                continue
            sa.rotulo(s, self.X_C + 24, y + 12, dados, self.X_A - 8)
            ponta = self.X_C + (8 if numero else 0)
            if tipo == "pedido":
                s.seta([(ponta, y_seta), (self.X_A, y_seta)], "dg-fio", "dg-ponta")
            else:
                s.seta([(self.X_A, y_seta), (ponta, y_seta)], "dg-fio-tracejado", "dg-ponta")
            if numero:
                self._marca(y_seta, numero)
        if self.rodape:
            linhas_r: list[sa.Runs] = []
            for paragrafo in self.rodape.split("\n"):
                linhas_r += sa.quebrar_runs(sa.runs_de(paragrafo), s.largura - 2 * self.MARGEM - 24)
            sa.bloco(s, self.MARGEM, fim, s.largura - 2 * self.MARGEM, [(linha, "dg-n") for linha in linhas_r], "dg-caixa-2", 6)

    def render(self) -> str:
        raise NotImplementedError("a SequenciaLogin is drawn by desenhar( ); the file is the Svg's own render(title, style)")


def desenhar_login(fonte: sa.Fonte, tema_css: TemaCss) -> str:
    """The SVG of the login figure, its <style> being `tema_css(the classes it uses)`."""
    f = fatos_login(fonte)
    t = {chave: texto.format(**f) for chave, texto in TEXTOS.items()}
    s = sa.SvgReadme("login")
    q = SequenciaLogin(s, t["cliente"], t["aparelho"])
    q.pedido([sa.runs_de(t["init_pedido"]), sa.runs_de(t["init_prazo"])], 1)
    q.resposta([sa.runs_de(t["init_resposta"])])
    q.nota("cliente", t["nota_serial"])
    q.nota("cliente", t["nota_hash"])
    q.pedido([sa.runs_de(t["login_pedido"])], 2)
    q.resposta([sa.runs_de(t["login_resposta"]), sa.runs_de(t["login_resposta_2"])])
    q.nota("cliente", t["nota_status"])
    q.pedido([sa.runs_de(t["chamadas"])], 3)
    q.resposta([sa.runs_de(t["chamadas_resposta"])])
    q.nota("cliente", t["nota_conflito"])
    q.pedido([sa.runs_de(t["logout_pedido"]), sa.runs_de(t["logout_prazo"])], 4)
    q.nota("cliente", t["nota_fechar"])
    q.rodape = t["rodape"]
    q.desenhar()
    usadas = set(s.pontas)
    for m in re.finditer(r'class="([^"]+)"', "\n".join(s.corpo)):
        usadas.update(m.group(1).split())
    return s.render(t["titulo"], tema_css(usadas))


# ---- the table -----------------------------------------------------------------------------------------------------------------------------------------------
# The places of each figure, in the order they stand in the documents; within a section the pictures follow the order of this table (arquitetura, login, chamada, equalizacao).
FIGURAS: tuple[Figura, ...] = (
    Figura(
        "login",
        (
            Lugar("README.md", "## Foco da integração"),
            Lugar("docs/MANUAL.md", "## 1. Visão geral e arquitetura de integração"),
            Lugar("docs/MANUAL.md", "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você"),
            Lugar("docs/MANUAL.md", "### Fluxo de equalização via `X-SIMUT-Cfg`"),
            Lugar("docs/MANUAL.md", "### 6.1 Autenticação e troca de senha"),
            Lugar("docs/MANUAL.md", "## 7. Tratamento de erros e mapeamento para a API do React"),
            Lugar("examples/tomcat11-postgresql/README.md", "### 6. Cadastre os aparelhos e publique"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Problemas comuns"),
        ),
        "Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, "
        "o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout.",
        desenhar_login,
    ),
)


def arquivo(slug: str, tema: str) -> str:
    """docs/images/<this>: login.svg for the light theme, login-dark.svg for the dark one."""
    return f"{slug}-dark.svg" if tema == "escuro" else f"{slug}.svg"


def tema_de(nome: str) -> str:
    return "escuro" if nome.endswith("-dark.svg") else "claro"


def caminho_relativo(documento: str, nome: str) -> str:
    """The path of the file `nome` of docs/images as the document writes it: images/x.svg in docs/MANUAL.md, docs/images/x.svg in README.md."""
    return posixpath.relpath(f"{IMAGENS_REL}/{nome}", posixpath.dirname(documento) or ".")


def alt_html(alt: str) -> str:
    return html.escape(alt, quote=False).replace('"', "&quot;")


def bloco_esperado(figura: Figura, documento: str) -> str:
    claro, escuro = (caminho_relativo(documento, arquivo(figura.slug, tema)) for tema in TEMAS)
    return (
        "<picture>\n"
        f'  <source media="(prefers-color-scheme: dark)" srcset="{escuro}">\n'
        f'  <source media="(prefers-color-scheme: light)" srcset="{claro}">\n'
        f'  <img src="{claro}" alt="{alt_html(figura.alt)}" width="{LARGURA}">\n'
        "</picture>"
    )


# ---- drawing every figure ------------------------------------------------------------------------------------------------------------------------------------
def desenhar_todas(fonte: sa.Fonte, figuras: Sequence[Figura] | None = None) -> dict[str, str]:
    """{file: the SVG text} of every figure in both themes, drawn from the sources in `fonte`. Raises sa.Falta when a file or a pattern is gone, and ValueError (naming the
    figure) for a layout that does not fit or a drawing that is no valid SVG."""
    figuras = FIGURAS if figuras is None else figuras
    cores, familias = sa.tokens(fonte, LAB)
    desenhados: dict[str, str] = {}
    for fig in figuras:
        for tema in TEMAS:

            def tema_css(usadas: set[str], tema: str = tema) -> str:
                return sa.estilo(sa.REGRAS_DG, cores[tema], familias, usadas)

            try:
                svg = fig.desenhar(fonte, tema_css)
            except ValueError as e:
                msg = str(e)
                raise ValueError(msg if msg.startswith(f"{fig.slug}:") else f"{fig.slug}: {msg}") from None
            falhas = falhas_do_svg(svg, set(cores[tema].values()))
            if falhas:
                raise ValueError(f"{fig.slug}: the code draws {arquivo(fig.slug, tema)} with {'; '.join(falhas)}")
            desenhados[arquivo(fig.slug, tema)] = svg
    return desenhados


def falhas_do_svg(texto: str, permitidas: Collection[str]) -> list[str]:
    """The faults of one drawing as an <img> shows it: [] when it is well-formed XML, LARGURA wide, with a <title> and a <style>, no colour but the values of its theme's token
    block (`permitidas`), none outside the <style>, no var( ) left in it (an <img> sees no property of the page) and a rule in the <style> for every class an element uses."""
    try:
        raiz = ET.fromstring(texto)  # noqa: S314 - our own drawing and the file written from it
    except ET.ParseError as erro:
        return [f"not well-formed XML ({erro})"]
    falhas: list[str] = []
    if raiz.tag != SVG + "svg" or raiz.get("width") != str(LARGURA) or not (raiz.get("viewBox") or "").startswith(f"0 0 {LARGURA} "):
        falhas.append(f'the root is {raiz.tag} with width={raiz.get("width")} and viewBox={raiz.get("viewBox")}, not an <svg> {LARGURA} wide')
    titulo, estilo = raiz.find(SVG + "title"), raiz.find(SVG + "style")
    if titulo is None or not (titulo.text or "").strip():
        falhas.append("no <title>")
    regras = (estilo.text or "") if estilo is not None else ""
    if not regras.strip():
        falhas.append("no <style>")
    atributos = [v for e in raiz.iter() for v in e.attrib.values()]
    for cor in re.findall(r"(?<!url\()#[0-9a-fA-F]{3,8}\b", "\n".join([regras, *atributos])):
        if cor not in permitidas:
            falhas.append(f"the colour {cor} is no value of the theme's tokens")
    if re.search(r"\b(?:rgb|rgba|hsl|hsla)\(", regras + "\n".join(atributos)):
        falhas.append("a colour written as a function")
    if "var(" in texto:
        falhas.append("a var( ) left in the file")
    for e in raiz.iter():
        if e.tag == SVG + "style":
            continue
        etiqueta = e.tag.rsplit("}", 1)[-1]
        for nome in ("fill", "stroke", "style", "color", "stop-color", "flood-color", "lighting-color"):
            valor = e.get(nome)
            if valor is None:
                continue
            neutro = valor in ("none", "currentColor", "inherit") or valor.startswith("url(#")  # a value that is no colour
            if nome == "style" or not neutro:
                falhas.append(f'<{etiqueta} {nome}="{valor}">: a colour outside the <style>')
    com_regra = set(re.findall(r"\.(dg-[\w-]+)", regras))
    for c in sorted({c for e in raiz.iter() if e is not raiz for c in e.get("class", "").split()} - com_regra):
        falhas.append(f"the class {c} has no rule in the <style>")
    return falhas


# ---- the files -----------------------------------------------------------------------------------------------------------------------------------------------
def conferir_imagens(imagens: str | pathlib.Path, desenhados: dict[str, str], cores: dict[str, dict[str, str]]) -> list[str]:
    """One line for each written file that is missing, is not text, or differs from what the code draws (with the SVG faults it has)."""
    achados: list[str] = []
    for nome, svg in desenhados.items():
        rel = f"{IMAGENS_REL}/{nome}"
        caminho = pathlib.Path(imagens) / nome
        if not caminho.is_file():
            achados.append(f"{rel}: missing (python3 tools/diagramas.py --write draws it)")
            continue
        try:
            texto = caminho.read_bytes().decode("utf-8")
        except UnicodeDecodeError as e:
            achados.append(f"{rel}: not UTF-8 text ({e})")
            continue
        except OSError as e:
            achados.append(f"{rel}: cannot be read ({e})")
            continue
        falhas = falhas_do_svg(texto, set(cores[tema_de(nome)].values()))
        if texto != svg:
            linha, coluna = sa.primeira_diferenca(texto, svg)
            achado = f"{rel}: differs from what the code draws, first at line {linha} column {coluna} (python3 tools/diagramas.py --write draws it again)"
            achados.append(achado + (f"; it also has: {'; '.join(falhas)}" if falhas else ""))
        elif falhas:
            achados.append(f"{rel}: {'; '.join(falhas)}")
    return achados


def conferir_orfaos(imagens: str | pathlib.Path, figuras: Sequence[Figura]) -> list[str]:
    """One line for each .svg of the folder that no line of FIGURAS names."""
    nomes = {arquivo(fig.slug, tema) for fig in figuras for tema in TEMAS}
    try:
        existentes = sorted(p.name for p in pathlib.Path(imagens).glob("*.svg") if p.is_file())
    except OSError:
        return []
    return [f"{IMAGENS_REL}/{n}: no line of FIGURAS names it (delete it, or add its figure to tools/diagramas.py)" for n in existentes if n not in nomes]


# ---- the documents -------------------------------------------------------------------------------------------------------------------------------------------
CERCA = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CABECALHO = re.compile(r"^#{1,6}[ \t]+\S")
PICTURE = re.compile(r"<picture>.*?</picture>", re.S)
FORMATO = re.compile(
    r'<picture>\s*<source media="\(prefers-color-scheme: dark\)" srcset="([^"]*)">\s*<source media="\(prefers-color-scheme: light\)" srcset="([^"]*)">'
    r'\s*<img src="([^"]*)" alt="([^"]*)"([^>]*)>\s*</picture>'
)


def secao_de(texto: str, titulo: str) -> str | None:
    """The body of the section whose heading line is `titulo`: the lines up to the next heading of any level (a line inside a code fence is no heading), or None."""
    achou, cerca, corpo = False, "", []
    for linha in texto.split("\n"):
        m = CERCA.match(linha)
        if cerca:
            if m and m.group(1)[0] == cerca[0] and len(m.group(1)) >= len(cerca):
                cerca = ""
        elif m:
            cerca = m.group(1)
        elif CABECALHO.match(linha):
            if achou:
                break
            if linha.rstrip() == titulo:
                achou = True
                continue
        if achou:
            corpo.append(linha)
    return "\n".join(corpo) if achou else None


def conferir_lugar(fig: Figura, documento: str, secao: str, texto: str) -> list[str]:
    """The findings of one place: the section of the document has to hold the figure's <picture>, in the format of the docstring, and its caption after it."""
    corpo = secao_de(texto, secao)
    if corpo is None:
        return [f'{documento}: no section "{secao}"']
    onde = f'{documento}: the section "{secao}"'
    esperado = bloco_esperado(fig, documento)
    claro, escuro = (caminho_relativo(documento, arquivo(fig.slug, tema)) for tema in TEMAS)
    seus = re.compile(rf"(?<![\w.-]){re.escape(fig.slug)}(?:-dark)?\.svg\b")
    blocos = [m for m in PICTURE.finditer(corpo) if seus.search(m.group(0))]
    if not blocos:
        return [f"{onde} has no <picture> of {fig.slug} (the files {escuro} and {claro}, in the format of tools/diagramas.py)"]
    if len(blocos) > 1:
        return [f"{onde} has {len(blocos)} <picture> of {fig.slug}, and one is expected"]
    bloco = blocos[0]
    f = FORMATO.fullmatch(bloco.group(0))
    if f is None:
        return [f"{onde}: the <picture> of {fig.slug} is not in the format of tools/diagramas.py (a dark and a light <source>, then an <img> with src, alt and width)"]
    fonte_escura, fonte_clara, img, alt, resto = f.groups()
    achados: list[str] = []
    if (fonte_escura, fonte_clara, img) != (escuro, claro, claro):
        achados.append(f"{onde}: the <picture> of {fig.slug} shows {fonte_escura}, {fonte_clara}, {img}, not {escuro}, {claro}, {claro}")
    if not alt.strip():
        achados.append(f"{onde}: the <img> of {fig.slug} has no alt text")
    elif alt != alt_html(fig.alt):
        achados.append(f"{onde}: the alt text of the <img> of {fig.slug} is not the one of FIGURAS")
    if re.fullmatch(rf'\s+width="{LARGURA}"\s*', resto) is None:
        achados.append(f'{onde}: the <img> of {fig.slug} is not width="{LARGURA}", the width the figure is drawn at')
    if not achados and bloco.group(0) != esperado:
        achados.append(f"{onde}: the <picture> of {fig.slug} is not written exactly as tools/diagramas.py writes it (its two-space indent and its line breaks)")
    m = re.match(r"[ \t]*\n[ \t]*\n(?=\S)(.*?)(?=\n[ \t]*\n|\s*\Z)", corpo[bloco.end():], re.S)
    legenda = " ".join(m.group(1).split()) if m else ""
    if not (legenda.endswith(CAUDA) and legenda[: -len(CAUDA)].strip()):
        achados.append(f"{onde}: the paragraph after the <picture> of {fig.slug} must say what the figure shows and end with: {CAUDA}")
    return achados


def conferir_documentos(raiz: str | pathlib.Path, figuras: Sequence[Figura]) -> list[str]:
    """One line for each document that cannot be read (once, however many places it holds) and for each place that does not hold its figure as it must."""
    achados: list[str] = []
    textos: dict[str, str | None] = {}
    for fig in figuras:
        for documento, secao in fig.lugares:
            if documento not in textos:
                try:
                    textos[documento] = (pathlib.Path(raiz) / documento).read_bytes().decode("utf-8")
                except (OSError, UnicodeDecodeError) as e:
                    textos[documento] = None
                    achados.append(f"{documento}: cannot be read ({e})")
            texto = textos[documento]
            if texto is not None:
                achados += conferir_lugar(fig, documento, secao, texto)
    return achados


# ---- writing, previewing, the command line -------------------------------------------------------------------------------------------------------------------
def gravar(imagens: str | pathlib.Path, desenhados: dict[str, str]) -> None:
    pasta = pathlib.Path(imagens)
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, svg in desenhados.items():
        with open(pasta / nome, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(svg)


def previa(pasta: str | pathlib.Path, imagens: str | pathlib.Path, figuras: Sequence[Figura]) -> int:
    """P/<slug>-<theme>.html: the theme's file through an <img>, on the background GitHub gives that theme, in a column of GitHub's width. Returns how many pages."""
    destino = pathlib.Path(pasta)
    paginas = 0
    for fig in figuras:
        for tema in TEMAS:
            caminho = pathlib.Path(imagens) / arquivo(fig.slug, tema)
            if not caminho.is_file():
                raise sa.Falta(f"{caminho}: cannot be previewed, it is missing (python3 tools/diagramas.py --write draws it)")
            destino.mkdir(parents=True, exist_ok=True)
            corpo = (
                f'<div style="background:{FUNDO_GITHUB[tema]};padding:16px 0"><div style="width:838px;margin:0 auto">'
                f'<img src="{caminho.resolve().as_uri()}" alt="" style="max-width:100%"></div></div>'
            )
            (destino / f"{fig.slug}-{tema}.html").write_text(
                f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>{fig.slug} ({tema})</title></head><body style="margin:0">{corpo}</body></html>\n', encoding="utf-8"
            )
            paginas += 1
    return paginas


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    modo = ap.add_mutually_exclusive_group(required=True)
    modo.add_argument("--write", action="store_true", help="draw every figure in both themes and write the files")
    modo.add_argument("--check", action="store_true", help="draw them again, compare the text with the written files, and read the documents")
    modo.add_argument("--preview", metavar="PASTA", help="write PASTA/<slug>-<theme>.html for each figure and theme")
    ap.add_argument("--images", default=str(IMAGENS), help="the folder of the files (default docs/images)")
    ap.add_argument("--docs", default=str(ROOT), help="the root the documents of FIGURAS are read under (default: the repository)")
    ap.add_argument("--fonte", default=str(ROOT), help="the root of the tree the facts are read from (default: the repository)")
    a = ap.parse_args(argv)
    if a.preview:
        try:
            paginas = previa(a.preview, a.images, FIGURAS)
        except sa.Falta as e:
            print(f"diagramas: {e}", file=sys.stderr)
            return 2
        print(f"diagramas: wrote {paginas} pages to {a.preview}")
        return 0
    fonte = sa.Fonte(a.fonte)
    try:
        desenhados = desenhar_todas(fonte)
    except (sa.Falta, ValueError) as e:
        print(f"diagramas: {e}", file=sys.stderr)
        return 2
    if a.write:
        gravar(a.images, desenhados)
        print(f"diagramas: wrote {len(desenhados)} files to {a.images}")
        return 0
    cores, _ = sa.tokens(fonte, LAB)
    achados = conferir_imagens(a.images, desenhados, cores) + conferir_orfaos(a.images, FIGURAS) + conferir_documentos(a.docs, FIGURAS)
    for linha in achados:
        print(linha)
    lugares = sum(len(fig.lugares) for fig in FIGURAS)
    print(f"diagramas: {len(desenhados)} files drawn again from the sources and compared as text, {lugares} places read in the documents, {len(achados)} finding(s)")
    return 1 if achados else 0


if __name__ == "__main__":
    sys.exit(main())
