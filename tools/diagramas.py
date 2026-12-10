#!/usr/bin/env python3
"""Draws and checks the figures of the documentation: docs/images/<slug>.svg and docs/images/<slug>-dark.svg, one file for each theme of the Ângulo (2026-12-10).

The figures are drawn by the code, not by hand, as in the open-source simut (tools/readme_diagram.py): the numbers, the routes, the headers and the names of the SDK that a
figure shows are read from the sources of this repository with patterns, so a figure that has fallen behind the code is a red gate and not a wrong picture. The builder is
tools/svg_angulo.py (the 4 px grid, 13 px text, a text that may not overlap another nor cross the edge of a box, the same bytes from the same calls). An SVG shown by <img>
cannot see the page's CSS, so each file carries the rules it uses in a <style>, with its theme's values written in; the documents pick the file with <picture> and
prefers-color-scheme (an SVG that switched by a media query of its own would follow the operating system, not GitHub's theme). The drawing is 832 px wide because GitHub's
README column is 838 px wide (measured by the simut on 2026-11-07, Chrome, signed out), so its 13 px text is shown at 13 px there.

The figures: `arquitetura` (boxes in boxes: the supported environment from end to end, the browser, the server of the front or reverse proxy that holds the token, the backend on Tomcat,
the devices and the PostgreSQL, with the arrows of each direction), `login` (a sequence: the login, the calls after it, the logout), `chamada` (a flow: the path of one call of the SimutClient, from the lock of the device to
the result or the exception) and `equalizacao` (a sequence of three lanes, the device, the backend and the PostgreSQL: the webhook's POST with its refusals, the storing, the
answer, the comparison of X-SIMUT-Cfg, the re-read by the SDK and the state written in one transaction).

What it reads (every pattern is recorded in the Fonte of the builder, and tools/test_diagramas.py mangles each one in a scratch copy):
  lab/web/index.html                   the generated block of tokens of the Ângulo: the colours of the two themes and the font stacks
  java/.../SimutClient.java            the routes, the fields, the status, the exceptions and the timeout of the login, of the calls after it and of the logout; for the call,
                                       the lock, the new login and the single resend on a refused session, the wait of a Retry-After, the cap on an answer, the exits
  java/.../model/SimutConfig.java      the default request timeout and the default number of waits (the two factories have to agree on each) and what the change of a
                                       password sends over HTTPS
  java/.../SimutException.java         that each exception the `chamada` names is declared there
  AGENTS.md                            the versions of the supported environment (Tomcat, Java, Node.js) and the firmware the `arquitetura` names
  java/pom.xml, examples/.../pom.xml   the version of the SDK, and the name and the packaging of the example's war
  examples/.../ApiAccessFilter.java    the route the front's calls go to, the header, the scheme and the shortest token; who holds the token
  examples/.../DevicesApiServlet.java, SimutWebhookServlet.java, SimutBootstrap.java
                                       the routes, the headers of the device's POST, the registry, its executor and the interval between two re-reads of a device; for the
                                       `equalizacao`, the webhook's refusals (status and code), its limit of a body, how far ahead a record may be dated and its answer
  examples/.../DeviceRepository.java, Http.java
                                       the tables the `equalizacao` writes (ON CONFLICT DO NOTHING; the UPDATE, the DELETEs) and the answer to a failure of the database
  examples/.../sql/schema.sql          the tables of the PostgreSQL
  java/.../SimutClientRegistry.java    that the registry holds one SimutClient for each device; for the `equalizacao`, the equal CRC, the cooldown and the executor of the re-read

FIGURAS is the table: for each figure its slug, the places in the documents where it stands (a list of (document, section): a figure may stand in many), its alt text and the
function that draws it. To add a figure: write its drawing function and one line there; --write draws it, --check holds it.

  --write      draws every figure in both themes and writes the files into --images (default docs/images); the same sources give the same bytes.
  --check      draws them again and compares the TEXT with the written files, and reads the documents. One line for each finding: a file that differs (with the line and the
               column of the first difference, and the SVG faults it has), is missing or is not UTF-8; an .svg in the folder that no line of FIGURAS names; a document that
               cannot be read; a place whose section is gone or does not hold the figure's <picture> in the format below, with its caption; a section whose pictures do not stand
               in the order of FIGURAS; a box-drawing character in a document of SEM_ESBOCO (the ASCII sketch of the architecture does not come back). Exit 0 clean, 1 with findings, 2
               when it cannot draw (a pattern gone from the sources, a file it reads gone, a text that does not fit or overlaps), with the file and the pattern in the message.
  --preview P  writes P/<slug>-<theme>.html: the theme's file through an <img>, on the background GitHub gives that theme, in a column of GitHub's width.
  --images     the folder of the files (the tests point it at a scratch copy).
  --docs       the root the documents of FIGURAS are read under (default: the repository; the tests point it at a scratch copy).
  --fonte      the root the facts are read from (default: the repository; the tests point it at a scratch copy).

A place is a section of a document: the lines from its heading to the next heading of any level (a heading inside a code fence is no heading). The figure's <picture> has to
stand in that section, and not just anywhere in the file, exactly as below (the paths are relative to the document: docs/images/... in the README.md of the root, images/...
in docs/MANUAL.md, ../../docs/images/... in the example's README), and the paragraph that follows it is its caption: a sentence that says what the figure shows and ends with
CAUDA. A section may hold the pictures of several figures; each is found by the names of its own files, and they stand in the order of FIGURAS (arquitetura, login, chamada, equalizacao):
a picture out of that order is one finding, which names the document, the section and the two figures.

    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
      <img src="images/login.svg" alt="the alt text of FIGURAS" width="832">
    </picture>

tools/test_diagramas.py holds the controls of --check.
"""

from __future__ import annotations

import argparse
import functools
import html
import pathlib
import posixpath
import re
import sys
import weakref
import xml.etree.ElementTree as ET  # noqa: S405 - only our own drawings are parsed
from collections.abc import Callable, Collection, Sequence
from typing import Any, NamedTuple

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
EXC = "java/src/main/java/io/github/angelointj/simut/SimutException.java"
AGENTS = "AGENTS.md"  # the environment (Ubuntu Server, Tomcat, Java, PostgreSQL, Node.js) and the firmware
POM_SDK = "java/pom.xml"
POM_EXEMPLO = "examples/tomcat11-postgresql/pom.xml"
EXEMPLO = "examples/tomcat11-postgresql/src/main/java/com/example/simut/"
FILTRO, DEVICES, WEBHOOK, BOOTSTRAP = (f"{EXEMPLO}{nome}.java" for nome in ("ApiAccessFilter", "DevicesApiServlet", "SimutWebhookServlet", "SimutBootstrap"))
SCHEMA = "examples/tomcat11-postgresql/sql/schema.sql"
REGISTRO = "java/src/main/java/io/github/angelointj/simut/SimutClientRegistry.java"
REPOSITORIO, HTTP = f"{EXEMPLO}DeviceRepository.java", f"{EXEMPLO}Http.java"  # what the `equalizacao` reads on top: the repository that stores, the helper that answers
SEM_ESBOCO = ("docs/MANUAL.md",)  # documents whose architecture is the figure `arquitetura`: no sketch made of box-drawing characters comes back
CAIXA_ASCII = re.compile("[\u2500-\u257f]")  # the Box Drawing block: the light, heavy and double lines, the corners and the crossings
TEMAS = ("claro", "escuro")
LARGURA = sa.LARGURA_README  # 832: GitHub's README column is 838 px (2026-11-07), and the <img> says 832 too
SVG = "{http://www.w3.org/2000/svg}"
FUNDO_GITHUB = {"claro": "#ffffff", "escuro": "#0d1117"}  # the preview's backgrounds: GitHub's light and dark page (the simut, 2026-11-07); never written into a drawing
CAUDA = "A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele."

TemaCss = Callable[[set[str]], str]  # the <style> of a theme for the dg-* classes a drawing uses
_FATOS: weakref.WeakKeyDictionary[sa.Fonte, dict[str, dict[str, str]]] = weakref.WeakKeyDictionary()


def lidos_uma_vez(fn: Callable[[sa.Fonte], dict[str, str]]) -> Callable[[sa.Fonte], dict[str, str]]:
    """The facts of a figure are a pure function of the sources, and a Fonte keeps the text of each file it has read: so they are read once for each Fonte, however many themes and
    figures ask for them (the chamada and the equalizacao start from what the login reads, and the equalizacao from the arquitetura's too). A reader that raises caches nothing, and
    each caller gets its own copy, as the callers add their own facts to it."""

    @functools.wraps(fn)
    def lidos(fonte: sa.Fonte) -> dict[str, str]:
        guardados = _FATOS.setdefault(fonte, {})
        if fn.__name__ not in guardados:
            guardados[fn.__name__] = fn(fonte)
        return dict(guardados[fn.__name__])

    return lidos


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
    "nota_serial": "`{serial}` diferente do uid registrado: `{exc_serial}`, e nenhuma senha sai.\n`{locked}`: `{exc_auth}` com o tempo de bloqueio.",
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
    "rodape": "Por HTTPS o login é o mesmo. A troca de senha vai em texto claro dentro do {tls}, e por HTTP vai como {hash}.\nFixe o certificado do aparelho.",
}


# ---- the facts: read from the sources ------------------------------------------------------------------------------------------------------------------------
@lidos_uma_vez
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


# ---- the words of the chamada figure -------------------------------------------------------------------------------------------------------------------------
# {fields} are filled from the sources (fatos_chamada); `code` is set in the code's font and **x** in bold (the status of an exit). A "\n" starts a new line of an exit's label;
# a no-break space (\u00a0) keeps a number with its unit on one line.
TEXTOS_CHAMADA = {
    "recipiente": "{classe}",
    "entrada": "chamada pública, como `{metodo}()`",
    "entrada_nota": "pega a trava: uma chamada por vez por aparelho",
    "sessao": "tem sessão?",
    "login": "faz o login",
    "envio": "envia o pedido ao aparelho",
    "envio_nota": "a resposta inteira chega em até `{prazo_nome}` ({prazo}\u00a0s por padrão) e tem no máximo {limite}\u00a0KiB",
    "envio_nota_2": "conexão ociosa fechada antes do primeiro byte: reenvia uma vez",
    "recusa": "`{codigo_sessao}`?",
    "recusa_nota": "ou `{codigo_proibido}` em `{rota_sensores}` e `{rota_calib}`, se `{metodo_perms} {rota_perms}` responde `{codigo_sessao}`",
    "relogin": "descarta a sessão, faz o login e reenvia uma vez",
    "ocupado": "`{codigo_ocupado}` com `{cabecalho_espera}`?",
    "ocupado_nota": "ou `{codigo_limite}` em `{rota_calib}`, até `{max_nome}` esperas: {max_padrao} por padrão",
    "espera": "espera o `{cabecalho_espera}`",
    "espera_nota": "de {espera_min} a {espera_max}\u00a0s, com a trava; `{fechar}()` acorda a espera",
    "volta": "volta ao envio",
    "sim": "sim",
    "nao": "não",
    "ok_pergunta": "status `{codigo_ok}`?",
    "troca_pergunta": "`{codigo_conflito}` com `{rota_troca}`?",
    "ocupado_final": "`{codigo_ocupado}` com `{cabecalho_espera}`?",
    "outro": "qualquer outro status",
    "outro_nota": "como `{codigo_ocupado}` sem `{cabecalho_espera}`, `{codigo_proibido}` ou `{codigo_limite}`",
    "saida_login": "login que falha\n`{exc_auth}`\nou `{exc_base}`",
    "saida_envio": "prazo, tamanho ou rede\n`{exc_base}`",
    "saida_ok": "**{codigo_ok}** devolve o resultado",
    "saida_troca": "**{codigo_conflito}** troca de senha pendente\n`{exc_troca}`",
    "saida_ocupado": "**{codigo_ocupado}** esperas esgotadas\n`{exc_ocupado}`",
    "saida_outro": "**outro** status\n`{exc_api}`",
    "titulo": "Caminho de uma chamada do {classe}: a trava, a sessão, o envio, a nova tentativa e as exceções",
}


@lidos_uma_vez
def fatos_chamada(fonte: sa.Fonte) -> dict[str, str]:
    """What the chamada figure draws, read from the sources in `fonte`: every value is a group of a pattern, none is written here. It starts from what the login figure
    reads (the class, the default timeout, the status of an answer, the 409 and the close( )) and adds the call's own."""
    f = fatos_login(fonte)
    f["codigo_ok"], f["codigo_conflito"] = f["ok_chamada"], f["conflito"]  # the status that returns the result, and the one that asks for the change of a password

    def ler(rel: str, padrao: str, *nomes: str) -> None:
        for nome, valor in zip(nomes, fonte.achar(rel, padrao).groups(), strict=True):
            f[nome] = valor

    def concordar(nome: str, outro: str, onde: str) -> None:
        if f[nome] != f[outro]:
            raise sa.Falta(f"{SC}: {onde}: {f[nome]} here and {f[outro]} there: the figure draws one value, so they have to agree")

    # the entry: a public call takes the lock of the device, and logs in when it has no session
    fonte.exigir(SC, r"Serializes all HTTP requests with a \{@link ReentrantLock\} \(one request at a time per device\),", "the figure says one call at a time for each device")
    fonte.exigir(SC, r"private final ReentrantLock lock = new ReentrantLock\(\);", "the figure says a call takes the lock of the device")
    ler(SC, r'public List<SimutSensor> (listSensors)\(\) \{\s+lock\.lock\(\);\s+try \{\s+HttpResponse<String> sensorsResp = executeAuthenticated\("GET", "(/api/sensors)", null, true\);',
        "metodo", "rota_sensores")
    fonte.exigir(SC, r"boolean sensors403Quirk\s+\) \{\s+lock\.lock\(\);\s+try \{\s+if \(token == null\) \{\s+loginLocked\(\);\s+\}\s+for \(int busyAttempt = 0; ; busyAttempt\+\+\) \{\s+checkOpen\(\);"
                     r"\s+HttpResponse<String> resp = sendAuthOnce\(method, path, form\);", "the figure says a call logs in when it has no session, and then sends inside the loop of the waits")
    # the send: the deadline of the whole answer, its cap, the resend of a connection closed before the first byte, and what a failure is
    ler(SC, r"HttpRequest\.Builder b = HttpRequest\.newBuilder\(uri\(path\)\)\s+\.timeout\(config\.(requestTimeout)\(\)\)\s+\.GET\(\);\s+if \(token != null\) \{\s+b\.header\(\"Authorization\", \"Bearer \" \+ token\);"
                r"\s+\}\s+try \{\s+return sendOnceMoreIfClosedUnanswered\(http, b\.build\(\)\);\s+\} catch \(IOException e\) \{\s+throw new (SimutException)\(\"HTTP request failed for \" \+ path, e\);",
        "prazo_nome_envio", "exc_base")
    if f["prazo_nome_envio"] != f["prazo_nome"]:
        raise sa.Falta(f"{SC}: the login waits for {f['prazo_nome']} and the call for {f['prazo_nome_envio']}: the figure draws one name")
    ler(SC, r"static final int MAX_RESPONSE_BYTES = (\d+) \* (\d+);", "bytes_a", "bytes_b")
    produto = int(f["bytes_a"]) * int(f["bytes_b"])
    if produto % 1024:
        raise sa.Falta(f"{SC}: MAX_RESPONSE_BYTES is {produto} bytes, which is no whole number of KiB: the figure shows KiB")
    f["limite"] = str(produto // 1024)
    fonte.exigir(SC, r"http\.sendAsync\(req, cappedUtf8\(MAX_RESPONSE_BYTES\)\);", "the figure says the answer is held to MAX_RESPONSE_BYTES")
    fonte.exigir(SC, r"return timeout\.isPresent\(\)\s+\? pending\.get\(saturatedNanos\(timeout\.get\(\)\), TimeUnit\.NANOSECONDS\)\s+: pending\.get\(\);\s+\} catch \(TimeoutException e\) \{\s+pending\.cancel\(true\);"
                     r"\s+throw new HttpTimeoutException\(", "the figure says the whole answer has to arrive within the timeout")
    fonte.exigir(SC, r'return new IOException\(refusal != null \? refusal : "device answer larger than " \+ max \+ " bytes"\);', "the figure says an answer past the cap is a failure of the send")
    fonte.exigir(SC, r"try \{\s+return boundedSend\(http, req\);\s+\} catch \(IOException e\) \{\s+if \(!closedBeforeAnyAnswerByte\(e\)\) \{\s+throw e;\s+\}\s+return boundedSend\(http, req\);",
                 "the figure says a connection closed before the first byte is sent once more")
    fonte.exigir(SC, r'if \(msg != null && msg\.contains\("header parser received no bytes"\)\) \{\s+return true;', "the figure says it is the connection closed before the first byte that is sent once more")
    # the session: a 401, and a 403 of /api/sensors and /api/calib when GET /api/perms answers 401, drop the session, log in and send once more (the two paths of the client agree)
    ler(SC, r"boolean needsRelogin = resp\.statusCode\(\) == (\d+)\s+\|\| \(sensors403Quirk && resp\.statusCode\(\) == (\d+) && isSessionExpiredOnPermsLocked\(\)\);"
            r"\s+if \(needsRelogin\) \{\s+token = null;\s+loginLocked\(\);\s+resp = sendAuthOnce\(method, path, form\);\s+\}", "codigo_sessao", "codigo_proibido")
    ler(SC, r"private HttpResponse<String> executeAuthenticatedJson\(String path, String jsonBody\) \{\s+lock\.lock\(\);\s+try \{\s+if \(token == null\) \{\s+loginLocked\(\);\s+\}"
            r"\s+for \(int retry = 0; ; retry\+\+\) \{\s+checkOpen\(\);\s+HttpResponse<String> resp = sendJsonOnce\(path, jsonBody, token\);\s+boolean needsRelogin = resp\.statusCode\(\) == (\d+)"
            r"\s+\|\| \(resp\.statusCode\(\) == (\d+) && isSessionExpiredOnPermsLocked\(\)\);\s+if \(needsRelogin\) \{\s+token = null;\s+loginLocked\(\);"
            r"\s+resp = sendJsonOnce\(path, jsonBody, token\);\s+\}", "codigo_sessao_json", "codigo_proibido_json")
    concordar("codigo_sessao", "codigo_sessao_json", "the 401 of the two paths of the client")
    concordar("codigo_proibido", "codigo_proibido_json", "the 403 of the two paths of the client")
    ler(SC, r'private boolean isSessionExpiredOnPermsLocked\(\) \{\s+HttpResponse<String> perms = sendAuthOnce\("(GET)", "(/api/perms)", null\);\s+return perms\.statusCode\(\) == (\d+);',
        "metodo_perms", "rota_perms", "codigo_perms")
    concordar("codigo_sessao", "codigo_perms", "the 401 that /api/perms answers and the one that drops the session")
    ler(SC, r'HttpResponse<String> resp = executeAuthenticatedJson\("(/api/calib)", jsonBody\);', "rota_calib")
    # the wait: a 503 with Retry-After (and a 429 of /api/calib) up to maxBusyRetries times, from 1 s to MAX_RETRY_AFTER_SEC, with the lock; close( ) wakes it
    ler(SC, r"if \(resp\.statusCode\(\) == (\d+) && isTransientBusy\(resp\) && busyAttempt < config\.(maxBusyRetries)\(\)\) \{\s+sleepUnlessClosed\(TimeUnit\.SECONDS\.toNanos\("
            r"retrySleepSeconds\(resp\.headers\(\), \d+\)\)\);\s+continue;\s+\}\s+return resp;", "codigo_ocupado", "max_nome")
    ler(SC, r"boolean retryable = resp\.statusCode\(\) == (\d+) \|\| \(resp\.statusCode\(\) == (\d+) && isTransientBusy\(resp\)\);\s+if \(retryable && retry < config\.(maxBusyRetries)\(\)\) \{"
            r"\s+sleepUnlessClosed\(TimeUnit\.SECONDS\.toNanos\(retrySleepSeconds\(resp\.headers\(\), \d+\)\)\);\s+continue;\s+\}\s+return resp;",
        "codigo_limite", "codigo_ocupado_json", "max_nome_json")
    concordar("codigo_ocupado", "codigo_ocupado_json", "the 503 of the two paths of the client")
    concordar("max_nome", "max_nome_json", "the number of waits of the two paths of the client")
    ler(SC, r'private static boolean isTransientBusy\(HttpResponse<String> resp\) \{\s+return resp\.headers\(\)\.firstValue\("(Retry-After)"\)\.isPresent\(\);', "cabecalho_espera")
    ler(SC, r"return Math\.max\((\d+), Integer\.parseInt\(v\.trim\(\)\)\);", "espera_min")
    ler(SC, r"static final int MAX_RETRY_AFTER_SEC = (\d+);", "espera_max")
    fonte.exigir(SC, r"return Math\.min\(MAX_RETRY_AFTER_SEC, parseRetryAfter\(headers, fallback\)\);", "the figure says the wait is held to MAX_RETRY_AFTER_SEC")
    fonte.exigir(SC, r"private void sleepUnlessClosed\(long nanos\) \{\s+try \{\s+if \(closeSignal\.await\(Math\.max\(1L, nanos\), TimeUnit\.NANOSECONDS\)\) \{\s+throw new SimutException\(\"SimutClient is closed\"\);",
                 "the figure says close( ) wakes the wait")
    # the number of waits: the two factories of the configuration give it, and they have to agree
    de = {
        esquema: fonte.achar(
            CFG,
            rf'public static SimutConfig {esquema}\(String host, int port, String username, String password\) \{{\s+return new SimutConfig\(\s+buildUri\("{esquema}", host, port\),'
            r"\s+username,\s+password,\s+Duration\.ofSeconds\(\d+\),\s+(\d+),\s+Duration\.ofSeconds\(\d+\),",
        ).group(1)
        for esquema in ("http", "https")
    }
    if de["http"] != de["https"]:
        raise sa.Falta(f"{CFG}: SimutConfig.http gives {de['http']} waits and SimutConfig.https {de['https']}: the figure draws one default, so they have to agree")
    f["max_padrao"] = de["http"]
    # the exits: what a status becomes (toApiException), and that each exception the figure names is declared in the exception file
    ler(SC, r'if \(code == (\d+) && isTransientBusy\(resp\)\) \{\s+return new (SimutBusyException)\(parseRetryAfter\(resp, \d+\), "Device busy \(\d+\): " \+ excerpt\(body\)\);\s+\}\s+return new (SimutApiException)\(code, ',
        "codigo_ocupado_final", "exc_ocupado", "exc_api")
    concordar("codigo_ocupado", "codigo_ocupado_final", "the 503 that waits and the 503 that becomes busy")
    fonte.exigir(EXC, r"^public class (SimutException) extends RuntimeException \{", "the figure names SimutException")
    for nome in (f["exc_auth"], f["exc_troca"], f["exc_ocupado"], f["exc_api"]):
        fonte.exigir(EXC, rf"^    public static final class ({nome}) extends SimutException \{{", f"the figure names {nome}")
    return f


# ---- the chamada figure --------------------------------------------------------------------------------------------------------------------------------------
def runs_marcados(texto: str) -> sa.Runs:
    """The runs of a line of an exit's label: `code` in the code's font, **x** in bold."""
    if texto.count("`") % 2 or texto.count("**") % 2:
        raise ValueError(f"unbalanced marks in {texto!r}")
    runs: sa.Runs = []
    for k, pedaco in enumerate(texto.split("**")):
        for j, parte in enumerate(pedaco.split("`")):
            if parte:
                runs.append(("dg-b" if k % 2 else "dg-m" if j % 2 else "", parte))
    return runs


def desenhar_chamada(fonte: sa.Fonte, tema_css: TemaCss) -> str:
    """The SVG of the chamada figure, its <style> being `tema_css(the classes it uses)`. A column of steps and questions in a frame (the SimutClient), joined by arrows with
    "sim" and "não"; the actions that a question starts (the login, the new login, the wait) in a column beside it; the exits go to the right in the colour of their status."""
    f = fatos_chamada(fonte)
    t = {chave: texto.format(**f) for chave, texto in TEXTOS_CHAMADA.items()}
    s = sa.SvgReadme("chamada")
    acento, ok, perigo = ("dg-fio-acento", "dg-ponta-acento"), ("dg-fio-ok", "dg-ponta-ok"), ("dg-fio-perigo", "dg-ponta-perigo")
    x0, x1 = 16, 504  # the frame; the exits cross its right edge and their labels start 16 px past it
    x_col, l_col = 32, 240  # the column of steps
    x_lado, l_lado = 304, 168  # the column of actions beside it
    x_volta, x_rotulo, x_fim = 484, 520, 816  # the way back to the send, the labels of the exits, the end of their arrows
    x_m, x_d = x_col + l_col // 2, x_col + l_col

    def itens(largura: int, titulo: str, *notas: str) -> list[tuple[sa.Conteudo, str]]:
        linhas: list[tuple[sa.Conteudo, str]] = [(linha, "dg-t") for linha in sa.quebrar_runs(sa.runs_de(titulo), largura - 24)]
        for nota in notas:
            linhas += [(linha, "dg-n dg-c2") for linha in sa.quebrar_runs(sa.runs_de(nota), largura - 24)]
        return linhas

    passos = {
        "entrada": itens(l_col, t["entrada"], t["entrada_nota"]),
        "sessao": itens(l_col, t["sessao"]),
        "envio": itens(l_col, t["envio"], t["envio_nota"], t["envio_nota_2"]),
        "recusa": itens(l_col, t["recusa"], t["recusa_nota"]),
        "ocupado": itens(l_col, t["ocupado"], t["ocupado_nota"]),
        "ok": itens(l_col, t["ok_pergunta"]),
        "troca": itens(l_col, t["troca_pergunta"]),
        "final": itens(l_col, t["ocupado_final"]),
        "outro": itens(l_col, t["outro"], t["outro_nota"]),
    }
    abaixo = {"entrada": 16, "sessao": 24, "envio": 16, "recusa": 24, "ocupado": 24, "ok": 24, "troca": 24, "final": 24, "outro": 0}  # the space to the next step
    y, pos = 56, {}
    for nome, linhas in passos.items():
        pos[nome] = (y, 16 + 16 * len(linhas))
        y += pos[nome][1] + abaixo[nome]
    fim = y + 16
    s.caixa(x0, 16, x1 - x0, fim - 16, "dg-caixa-2", 12)
    s.texto(x_col, 36, [("dg-b", t["recipiente"])], "dg-t")
    c = {nome: sa.bloco(s, x_col, pos[nome][0], l_col, linhas) for nome, linhas in passos.items()}
    # the actions a question starts, each centred on its question
    login = sa.bloco(s, x_lado, None, l_lado, itens(l_lado, t["login"]), centro=c["sessao"].y + c["sessao"].h // 2)
    relogin = sa.bloco(s, x_lado, None, l_lado, itens(l_lado, t["relogin"]), centro=c["recusa"].y + c["recusa"].h // 2)
    # the wait is centred on its question, but not higher than 4 px above it: the way of the new login back into the column runs above the question
    linhas_espera = itens(l_lado, t["espera"], t["espera_nota"])
    y_espera = max(c["ocupado"].y + c["ocupado"].h // 2 - (16 + 16 * len(linhas_espera)) // 2, c["ocupado"].y - 4)
    espera = sa.bloco(s, x_lado, y_espera, l_lado, linhas_espera)
    if espera.y < relogin.y + relogin.h + 8 or espera.y + espera.h > c["ocupado"].y + c["ocupado"].h + 24:
        raise ValueError("the box of the wait touches the box of the new login or hangs too far below its question: shorten its text")

    def rotulo_de(nome: str, chave: str) -> None:  # the "sim" or "não" of the arrow that leaves the bottom of a step, at its left
        s.texto(x_m - 12, c[nome].y + c[nome].h + 16, t[chave], "dg-n dg-c2", "end")

    def ramo(nome: str, lado: sa.Cx, rotulo: str) -> None:  # the arrow from a question to the action it starts, at the height of the question
        s.seta([c[nome].dir(), (lado.x, c[nome].y + c[nome].h // 2)], *acento)
        s.texto(x_d + 4, c[nome].y + c[nome].h // 2 - 8, t[rotulo], "dg-n dg-c2")

    def junta(lado: sa.Cx, nome: str) -> None:  # the action's way back into the column, above the step that follows it
        y_junta = c[nome].y - 12
        s.linha([lado.base(), (lado.base()[0], y_junta), (x_m, y_junta)], "dg-fio-acento")
        s.no(x_m, y_junta, "dg-no-acento")

    def saida(x_ini: int, y_seta: int, texto: str, cor: tuple[str, str], classe: str) -> None:
        s.seta([(x_ini, y_seta), (x_fim, y_seta)], *cor)
        linhas = texto.split("\n")
        for k, linha in enumerate(linhas):
            runs = runs_marcados(linha)
            if x_rotulo + sa.largura_runs(runs) > x_fim - 4:
                raise ValueError(f"the line {linha!r} of an exit is about {sa.largura_runs(runs)} px wide from x={x_rotulo}, past {x_fim - 4}")
            s.texto(x_rotulo, y_seta - 8 - 16 * (len(linhas) - 1 - k), runs, f"dg-t {classe}")

    ordem = list(passos)
    for de, para in zip(ordem, ordem[1:], strict=False):
        s.seta([c[de].base(), c[para].topo()], *acento)
        if abaixo[de] == 24:
            rotulo_de(de, "sim" if de == "sessao" else "nao")
    ramo("sessao", login, "nao")
    junta(login, "envio")
    ramo("recusa", relogin, "sim")
    junta(relogin, "ocupado")
    ramo("ocupado", espera, "sim")
    # the wait goes back to the send, under the exit of the send
    y_volta = c["envio"].y + c["envio"].h - 16
    s.seta([espera.dir(), (x_volta, espera.dir()[1]), (x_volta, y_volta), (x_d, y_volta)], *acento)
    s.texto(x_d + 12, y_volta - 8, t["volta"], "dg-n dg-c2")
    # the exits, each at the height of the step that gives it
    saida(login.x + login.w, login.y + login.h // 2, t["saida_login"], perigo, "dg-perigo")
    saida(x_d, c["envio"].y + 16, t["saida_envio"], perigo, "dg-perigo")
    for nome, chave, cor, classe in (("ok", "saida_ok", ok, "dg-ok"), ("troca", "saida_troca", perigo, "dg-perigo"), ("final", "saida_ocupado", perigo, "dg-perigo"), ("outro", "saida_outro", perigo, "dg-perigo")):
        saida(x_d, c[nome].y + c[nome].h // 2, t[chave], cor, classe)
    usadas = set(s.pontas)
    for m in re.finditer(r'class="([^"]+)"', "\n".join(s.corpo)):
        usadas.update(m.group(1).split())
    return s.render(t["titulo"], tema_css(usadas))


# ---- the words of the arquitetura figure --------------------------------------------------------------------------------------------------------------------
# {fields} are filled from the sources (fatos_arquitetura); `code` marks what is set in the code's font; a no-break space (\u00a0) keeps a name with its number on one line.
# Visible text: Portuguese, sentence case, no file name of the firmware, no title (the title lives in the <title> and in the Markdown).
TEXTOS_ARQUITETURA = {
    "front": "Navegador do operador",
    "front_nota": "front {front_a} / {front_b}",
    "aviso": "O front nunca fala com o aparelho.",
    "aviso_2": "Ele só fala com o backend.",
    "front_seta": "sem o token",
    "proxy": "Servidor do front ou proxy reverso",
    "proxy_nota": "com {node_nome}\u00a0{node}+",
    "proxy_nota_2": "guarda o token e o acrescenta ao pedido",
    "api_rota": "`/{contexto}{rota_api}`",
    "api_cabecalho": "`{cabecalho_api}: {esquema_api} <{token_nome}>`",
    "api_nota": "o token nunca vai ao JavaScript do navegador",
    "servidor": "Backend no {so}: {tomcat_nome}\u00a0{tomcat} e {java_nome}\u00a0{java}",
    "servidor_nota": "o `{war}` do exemplo",
    "filtro": "`{filtro}`",
    "filtro_nota": "na frente de `/{contexto}{rota_api}`: só passa com o token de `{token_nome}`, de {token_minimo} caracteres ou mais",
    "devices": "`{servlet_devices}`",
    "devices_nota": "`/{contexto}{rota_devices}`",
    "webhook": "`{servlet_webhook}`",
    "webhook_nota": "`/{contexto}{rota_webhook}`",
    "webhook_nota_2": "`/{contexto}{rota_alarme}`",
    "sdk": "{sdk_nome} {sdk_versao}",
    "registro": "`{registro}`",
    "registro_nota": "um `{cliente}` por aparelho, criado pelo `{bootstrap}`",
    "registro_nota_2": "com um executor de threads virtuais",
    "registro_nota_3": "e um intervalo de {intervalo}\u00a0s: nesse tempo, depois de uma releitura, um CRC novo do mesmo aparelho é descartado",
    "sdk_seta_1": "pelo SDK, em {http} ou {https}",
    "sdk_seta_2": "uma chamada por vez por aparelho",
    "sdk_seta_3": "`{cabecalho_auth}: {esquema}` da sessão",
    "web_seta_1": "`{metodo_webhook}` da telemetria e da {segunda}ª linha de alarmes",
    "web_seta_2": "com `{cab_uid}` e `{cab_cfg}`",
    "jdbc": "{jdbc}",
    "aparelhos": "Aparelhos SIMUT",
    "aparelhos_nota": "mais de um aparelho",
    "aparelhos_nota_2": "firmware {firmware_nome}\u00a0{firmware} ou mais novo",
    "banco": "{banco}",
    "titulo": "Ambiente suportado de ponta a ponta: o front, o servidor do front ou proxy reverso, o backend no Tomcat, os aparelhos SIMUT e o PostgreSQL",
}


@lidos_uma_vez
def fatos_arquitetura(fonte: sa.Fonte) -> dict[str, str]:
    """What the arquitetura figure draws, read from the sources in `fonte`: every name and number is a group of a pattern, none is written here. The prose around them is."""
    f: dict[str, str] = {}

    def ler(rel: str, padrao: str, *nomes: str) -> None:
        for nome, valor in zip(nomes, fonte.achar(rel, padrao).groups(), strict=True):
            f[nome] = valor

    # the environment, as AGENTS.md states it, and the firmware it supports
    ler(AGENTS, r"(Ubuntu Server) \+ (Tomcat) (\d+) \+ (Java) (\d+) \+ (PostgreSQL), com o front (React) / (TypeScript) \((Node\.js) (\d+)\+\)",
        "so", "tomcat_nome", "tomcat", "java_nome", "java", "banco", "front_a", "front_b", "node_nome", "node")
    ler(AGENTS, r"\*\*Firmware:\*\* (simut-pro) (v[0-9.]+-pro) ou mais novo", "firmware_nome", "firmware")
    # the example's war and the SDK's version
    ler(POM_EXEMPLO, r"<packaging>(war)</packaging>", "pacote")
    ler(POM_EXEMPLO, r"<finalName>(simut)</finalName>", "contexto")
    f["war"] = f"{f['contexto']}.{f['pacote']}"
    ler(POM_SDK, r"<artifactId>(simut-sdk)</artifactId>\s+<version>([^<]+)</version>", "sdk_nome", "sdk_versao")
    # the front's way in: the filter stands in front of /api/*, with a header, a scheme and a token of at least so many characters, and the token is not the browser's
    ler(FILTRO, r'@WebFilter\(filterName = "[^"]+", urlPatterns = "(/api/\*)"\)\s+public final class (ApiAccessFilter) implements Filter \{\s+static final String TOKEN_VARIABLE = "(SIMUT_API_TOKEN)";'
                r"\s+static final int MIN_TOKEN_LENGTH = (\d+);", "rota_api", "filtro", "token_nome", "token_minimo")
    ler(FILTRO, r'private static final String SCHEME = "(Bearer) ";', "esquema_api")
    ler(FILTRO, r'if \(!presents\(req\.getHeader\("(Authorization)"\), token\)\) \{', "cabecalho_api")
    fonte.exigir(FILTRO, r"shared by whoever calls \(the server side of the front, or the reverse proxy that adds the\s+\* header\)",
                 "the figure says the token belongs to the server side of the front or to the proxy, and not to the browser")
    ler(DEVICES, r'@WebServlet\(name = "[^"]+", urlPatterns = "(/api/devices/\*)"\)\s+public final class (DevicesApiServlet) extends HttpServlet \{', "rota_devices", "servlet_devices")
    if not f["rota_devices"].startswith(f["rota_api"][:-1]):
        raise sa.Falta(f"{DEVICES}: {f['servlet_devices']} answers {f['rota_devices']}, which is not under {f['rota_api']}, the route of {f['filtro']}: the figure draws the servlet behind the filter")
    # what the device posts: two routes, the second for the alarm line, the headers that carry its identity
    ler(WEBHOOK, r'@WebServlet\(name = "[^"]+", urlPatterns = \{"(/webhook/simut)", "(/webhook/simut/alarm)"\}\)\s+public final class (SimutWebhookServlet) extends HttpServlet \{',
        "rota_webhook", "rota_alarme", "servlet_webhook")
    ler(WEBHOOK, r'protected void service\(HttpServletRequest req, HttpServletResponse resp\) throws IOException \{\s+if \(!"(POST)"\.equals\(req\.getMethod\(\)\)\) \{', "metodo_webhook")
    ler(WEBHOOK, r'boolean alarmLine = req\.getServletPath\(\)\.endsWith\("(/alarm)"\);', "sufixo_alarme")
    if not f["rota_alarme"].endswith(f["sufixo_alarme"]):
        raise sa.Falta(f"{WEBHOOK}: the route {f['rota_alarme']} does not end with {f['sufixo_alarme']}, the suffix the servlet takes for the alarm line")
    ler(WEBHOOK, r'String uid = strip\(req\.getHeader\("(X-SIMUT-Uid)"\)\);', "cab_uid")
    ler(WEBHOOK, r'String incomingCfg = strip\(req\.getHeader\("(X-SIMUT-Cfg)"\)\);', "cab_cfg")
    ler(WEBHOOK, r'the alarm line \(the "(\d+)nd line"\) on', "segunda")
    # the registry: one SimutClient for each device, made by the bootstrap with an executor of virtual threads and a cooldown, over HTTP or HTTPS as the row of the device says
    ler(SC, r"^public final class (SimutClient) implements AutoCloseable \{", "cliente")
    ler(REGISTRO, r"public final class (SimutClientRegistry) implements AutoCloseable \{", "registro")
    fonte.exigir(REGISTRO, r"public SimutClient register\(String uid, SimutConfig config\) \{", "the figure says the registry makes a SimutClient for each device that is registered")
    fonte.exigir(REGISTRO, r"SimutClient client = new SimutClient\(config, sharedHttpClient\);\s+client\.expectSerial\(uid\);\s+SimutClient previous = clients\.put\(uid, client\);",
                 "the figure says the registry holds one SimutClient for each uid")
    ler(BOOTSTRAP, r"public final class (SimutBootstrap) implements ServletContextListener \{", "bootstrap")
    ler(BOOTSTRAP, r"executor = Executors\.(newVirtualThreadPerTaskExecutor)\(\);\s+registry = new (SimutClientRegistry)\(executor\);", "executor", "registro_bootstrap")
    if f["registro_bootstrap"] != f["registro"]:
        raise sa.Falta(f"{BOOTSTRAP}: it makes a {f['registro_bootstrap']} and the registry the SDK declares is {f['registro']}: the figure draws one")
    ler(BOOTSTRAP, r"registry\.setSyncCooldown\(Duration\.ofSeconds\((\d+)\)\);", "intervalo")
    ler(BOOTSTRAP, r"registry\.register\(device\.uid\(\), device\.useHttps\(\)\s+\? SimutConfig\.(https)\(device\.host\(\), device\.port\(\), user, password\)"
                    r"\s+: SimutConfig\.(http)\(device\.host\(\), device\.port\(\), user, password\)\);", "https", "http")
    f["http"], f["https"] = f["http"].upper(), f["https"].upper()
    ler(BOOTSTRAP, r"pelo pool (jdbc)/simut \(", "jdbc")
    f["jdbc"] = f["jdbc"].upper()
    # one call at a time for each device, with the session's Bearer
    fonte.exigir(SC, r"Serializes all HTTP requests with a \{@link ReentrantLock\} \(one request at a time per device\),", "the figure says one call at a time for each device")
    fonte.exigir(SC, r"private final ReentrantLock lock = new ReentrantLock\(\);", "the figure says a call takes the lock of the device")
    ler(SC, r'\.GET\(\);\s+if \(token != null\) \{\s+b\.header\("(Authorization)", "(Bearer) " \+ token\);', "cabecalho_auth", "esquema")
    # the tables: every CREATE TABLE of the example's schema, in the order it creates them
    fonte.achar(SCHEMA, r"^CREATE TABLE (\w+) \(")
    f["tabelas"] = "\n".join(re.findall(r"^CREATE TABLE (\w+) \(", fonte.ler(SCHEMA), re.M))
    return f


# ---- the arquitetura figure ----------------------------------------------------------------------------------------------------------------------------------
def desenhar_arquitetura(fonte: sa.Fonte, tema_css: TemaCss) -> str:
    """The SVG of the arquitetura figure, its <style> being `tema_css(the classes it uses)`. Boxes in boxes: the browser above, under it the server of the front or reverse proxy
    (which holds the token and makes the call to the backend), the backend (Tomcat) in a frame with the filter, the servlet, the SDK with its registry and the webhook, and below
    it the devices and the PostgreSQL. The accent is for the two directions between the backend and the devices; the front's calls and the JDBC line are neutral."""
    f = fatos_arquitetura(fonte)
    t = {chave: texto.format(**f) for chave, texto in TEXTOS_ARQUITETURA.items()}
    s = sa.SvgReadme("arquitetura")
    acento, neutro = ("dg-fio-acento", "dg-ponta-acento"), ("dg-fio", "dg-ponta")
    x_f, w_f, x_aviso, w_aviso = 16, 392, 440, 376  # row 1: the browser, and the note beside it; under the browser, as wide, the server of the front
    x_c, w_c = 16, 800  # the backend's frame
    x_a, w_a, x_b, w_b = 32, 288, 352, 200  # row A of the frame: the filter, and the servlet it stands in front of
    x_s, w_s, x_w, w_w = 32, 480, 544, 256  # row B of the frame: the SDK (with its registry), and the webhook
    x_d, w_d, x_p, w_p = 16, 600, 640, 176  # the last row: the devices, and the PostgreSQL
    x_api, x_sdk, x_web, x_jdbc = 64, 96, 560, 752  # where the arrows and the line run: the front's call, the SDK's, the device's POST, the JDBC

    def itens(largura: int, titulo: sa.Conteudo, *notas: str) -> list[tuple[sa.Conteudo, str]]:
        """A title and the notes under it, each note broken to the box's width (a title is one line: a name, or a short phrase)."""
        linhas: list[tuple[sa.Conteudo, str]] = [(titulo, "dg-t dg-b")]
        for nota in notas:
            linhas += [(linha, "dg-n dg-c2") for linha in sa.quebrar_runs(sa.runs_de(nota), largura - 24)]
        return linhas

    def altura(linhas: Sequence[tuple[sa.Conteudo, str]]) -> int:
        return 16 + 16 * len(linhas)

    def nome(chave: str) -> sa.Runs:
        return sa.runs_de(t[chave])

    tabelas = f["tabelas"].split("\n")
    # ---- the measures, before anything is drawn: a frame is drawn before the boxes in it
    front = itens(w_f, t["front"], t["front_nota"])
    aviso = [(sa.runs_de(t["aviso"]), "dg-n"), (sa.runs_de(t["aviso_2"]), "dg-n dg-c2")]
    h_front = max(altura(front), altura(aviso))
    proxy = itens(w_f, t["proxy"], t["proxy_nota"], t["proxy_nota_2"])
    h_proxy = altura(proxy)
    filtro = itens(w_a, nome("filtro"), t["filtro_nota"])
    devices = itens(w_b, nome("devices"), t["devices_nota"])
    h_a = max(altura(filtro), altura(devices))
    registro = itens(w_s - 32, nome("registro"), t["registro_nota"], t["registro_nota_2"], t["registro_nota_3"])
    h_s = 32 + altura(registro) + 16  # the SDK's frame: its title, the registry, 16 px under it
    webhook = itens(w_w, nome("webhook"), t["webhook_nota"], t["webhook_nota_2"])
    aparelhos = itens(w_d, t["aparelhos"], t["aparelhos_nota"], t["aparelhos_nota_2"])
    banco = itens(w_p, t["banco"], *[f"`{tabela}`" for tabela in tabelas])
    y_f = 16
    y_p = y_f + h_front + 40  # the browser's call to the server of the front, and its label, stand in the 40 px between them
    y_c = y_p + h_proxy + 64  # the server's call and its labels stand in the 64 px between the server and the frame
    y_a = y_c + 52  # under the frame's title and its note
    y_s = y_a + h_a + 24
    y_cb = y_s + h_s + 16  # the frame's bottom
    y_d = y_cb + 80  # the two arrows and the line between the frame and the last row carry their labels in these 80 px

    # ---- the browser and its note; its call to the server of the front (no token); the server, which holds the token, and its call to the backend
    sa.bloco(s, x_f, y_f, w_f, front, "dg-caixa", 6, None, h_front)
    sa.bloco(s, x_aviso, y_f, w_aviso, aviso, "dg-caixa-2", 6, None, h_front)
    s.texto(x_api + 16, y_f + h_front + 24, sa.runs_de(t["front_seta"]), "dg-n dg-c2")
    sa.bloco(s, x_f, y_p, w_f, proxy, "dg-caixa", 6)
    s.seta([(x_api, y_f + h_front), (x_api, y_p)], *neutro)
    sa.rotulo(s, x_api + 16, y_p + h_proxy + 20, [sa.runs_de(t["api_rota"]), sa.runs_de(t["api_cabecalho"])], 816)
    s.texto(x_api + 16, y_p + h_proxy + 52, sa.runs_de(t["api_nota"]), "dg-n dg-c2")

    # ---- the backend's frame, and what is in it
    s.caixa(x_c, y_c, w_c, y_cb - y_c, "dg-caixa-2", 12)
    s.texto(x_api + 48, y_c + 20, t["servidor"], "dg-t dg-b")
    s.texto(x_api + 48, y_c + 36, sa.runs_de(t["servidor_nota"]), "dg-n dg-c2")
    caixa_filtro = sa.bloco(s, x_a, y_a, w_a, filtro, "dg-caixa", 6, None, h_a)
    caixa_devices = sa.bloco(s, x_b, y_a, w_b, devices, "dg-caixa", 6, None, h_a)
    s.seta([caixa_filtro.dir(), caixa_devices.esq()], *neutro)
    s.caixa(x_s, y_s, w_s, h_s, "dg-caixa", 6)
    s.texto(x_s + 12, y_s + 20, t["sdk"], "dg-t dg-b")
    sa.bloco(s, x_s + 16, y_s + 32, w_s - 32, registro, "dg-caixa-2", 6)
    sa.bloco(s, x_w, y_s, w_w, webhook, "dg-caixa", 6, None, h_s)

    # ---- the last row: the devices and the PostgreSQL
    sa.bloco(s, x_d, y_d, w_d, aparelhos, "dg-caixa", 6)
    sa.bloco(s, x_p, y_d, w_p, banco, "dg-caixa", 6)

    # ---- the arrows: the server's call into the filter (the browser's, above, is drawn with the server), the SDK's call to the devices, the devices' POST to the webhook, and the JDBC line
    s.seta([(x_api, y_p + h_proxy), (x_api, y_a)], *neutro)
    s.seta([(x_sdk, y_s + h_s), (x_sdk, y_d)], *acento)
    sa.rotulo(s, x_sdk + 16, y_cb + 20, [sa.runs_de(t["sdk_seta_1"]), sa.runs_de(t["sdk_seta_2"]), sa.runs_de(t["sdk_seta_3"])], x_web)
    s.seta([(x_web, y_d), (x_web, y_s + h_s)], *acento)
    posts = [linha for chave in ("web_seta_1", "web_seta_2") for linha in sa.quebrar_runs(sa.runs_de(t[chave]), x_jdbc - 8 - (x_web + 16))]
    sa.rotulo(s, x_web + 16, y_cb + 20, posts, x_jdbc - 8)
    s.linha([(x_jdbc, y_cb), (x_jdbc, y_d)], "dg-fio")
    s.texto(x_jdbc + 12, y_cb + 44, t["jdbc"], "dg-n")
    usadas = set(s.pontas)
    for m in re.finditer(r'class="([^"]+)"', "\n".join(s.corpo)):
        usadas.update(m.group(1).split())
    return s.render(t["titulo"], tema_css(usadas))


# ---- the words of the equalizacao figure ---------------------------------------------------------------------------------------------------------------------
# {fields} are filled from the sources (fatos_equalizacao), `code` is set in the code's font, a "\n" starts a new paragraph of a note, and a no-break space ( ) keeps a number
# with its unit on one line. Visible text: Portuguese, sentence case, no file name of the firmware, no title (the title lives in the <title> and in the Markdown).
TEXTOS_EQUALIZACAO = {
    "aparelho": "Aparelho SIMUT",
    "backend": "Backend (o exemplo no {tomcat_nome})",
    "banco": "{banco}",
    "post_1": "`{metodo_webhook} /{contexto}{rota_webhook}`: telemetria",
    "post_2": "`{metodo_webhook} /{contexto}{rota_alarme}`: {segunda}ª linha",
    "post_3": "com `{cab_uid}` e `{cab_cfg}`",
    "post_4": "e um array JSON no corpo",
    "nota_recusas": (
        "O backend recusa antes de gravar:\n"
        "{st_origem} `{cod_origem}`: o pedido traz `{cab_origem}`\n"
        "{st_tipo} `{cod_tipo}`: o `{cab_tipo}` não é JSON\n"
        "{st_uid} `{cod_uid}`: falta `{cab_uid}`\n"
        "{st_cfg} `{cod_cfg}`: `{cab_cfg}` sem {cfg_digitos} dígitos hexadecimais\n"
        "{st_corpo} `{cod_corpo}`: o corpo passa de {corpo_kib} KiB (pelo `Content-Length`; sem ele, ao ler o corpo)\n"
        "{st_aparelho} `{cod_aparelho}`: o uid não está em `{tabela_aparelhos}`\n"
        "{st_fonte} `{cod_fonte}`: o IP de origem não é o host cadastrado; só vale o endereço TCP, nunca um cabeçalho\n"
        "{st_json} `{cod_json}`: o corpo não é um JSON válido\n"
        "{st_array} `{cod_array}`: o corpo não é um array"
    ),
    "grava_1": "grava em `{tabela_leituras}`",
    "grava_2": "ou em `{tabela_eventos}`",
    "grava_3": "com `{on_conflict}`",
    "nota_gravacao": (
        "A primeira cópia de cada leitura vence: um lote reenviado não grava duas vezes.\n"
        "Um registro inválido, ou datado mais de {tolerancia_min} minutos à frente, é pulado e contado em `{campo_pulado}`; o lote não é recusado.\n"
        "Se o banco falha: {st_banco} `{cod_banco}` com `{cab_espera_banco}: {espera_banco}`, ou {st_interno} `{cod_interno}`."
    ),
    "resposta": "`{st_ok} {{{campo_status}, {campo_recebido}, {campo_gravado}, {campo_pulado}}}`",
    "nota_cfg": (
        "A resposta não espera a releitura, que roda em outra thread: grava primeiro, equaliza depois.\n"
        "O `{cab_cfg}` é igual ao CRC guardado? Se for igual, nada mais acontece.\n"
        "Se for diferente, o webhook chama `{metodo_sync}`, e o `{registro}` lê o aparelho fora da thread do pedido, no executor de threads virtuais. "
        "Nos {intervalo}\u00a0s depois de uma releitura, um CRC novo é descartado, e o próximo `{metodo_webhook}` depois disso dispara outra. "
        "Um CRC diferente que chega durante uma releitura, fora desses {intervalo}\u00a0s, vira uma única releitura seguinte, que não espera.\n"
        "Sem sessão, a releitura começa pelo login: `{metodo_init} {rota_init}` e `{metodo_login} {rota_login}`."
    ),
    "snapshot_1": "`{metodo_snapshot}()` sob a trava do aparelho",
    "snapshot_2": "`{m_status} {r_status}` e `{m_config} {r_config}`,",
    "snapshot_3": "`{m_sensors} {r_sensors}` e `{m_alarms} {r_alarms}`,",
    "snapshot_4": "e `{m_users} {r_users}`",
    "snapshot_resposta": "`{ok_chamada}` de cada rota, lidos como `{tipo_snapshot}`",
    "estado_1": "numa transação:",
    "estado_2": "`UPDATE {tabela_aparelhos}`,",
    "estado_3": "`{tabela_sensores}` e `{tabela_usuarios}`",
    "nota_estado": (
        "O `UPDATE` grava `{col_crc}`, `{col_versao}` e `{col_sync}`.\n"
        "As linhas de `{tabela_sensores}` e `{tabela_usuarios}` são apagadas e regravadas."
    ),
    "nota_falha": "Se a releitura falha, o erro só vai para o log: a resposta `{st_ok}` não muda.",
    "titulo": "Equalização por {cab_cfg}: o POST do aparelho, a gravação, a resposta e a releitura que atualiza o {banco}",
}


@lidos_uma_vez
def fatos_equalizacao(fonte: sa.Fonte) -> dict[str, str]:
    """What the equalizacao figure draws, read from the sources in `fonte`: every name and number is a group of a pattern, none is written here. It starts from what the chamada
    reads (the routes of the login, the status of an answer, and the premises about the lock and the login of a call) and from what the arquitetura reads (the routes and the headers
    of the webhook, the registry and the cooldown), and adds its own: the refusals of the webhook, what it stores, what it answers, the re-read and what it writes."""
    f = fatos_chamada(fonte)
    f.update(fatos_arquitetura(fonte))

    def ler(rel: str, padrao: str, *nomes: str) -> None:
        for nome, valor in zip(nomes, fonte.achar(rel, padrao).groups(), strict=True):
            f[nome] = valor

    def concordar(nome: str, outro: str, onde: str) -> None:
        if f[nome] != f[outro]:
            raise sa.Falta(f"{onde}: {f[nome]} here and {f[outro]} there: the figure draws one value, so they have to agree")

    # the webhook: the limit of a body, how far ahead a record may be dated, the digits of the CRC, and each refusal in the order the servlet makes it
    ler(WEBHOOK, r"static final int MAX_BODY_BYTES = (\d+) \* (\d+);", "corpo_a", "corpo_b")
    corpo = int(f["corpo_a"]) * int(f["corpo_b"])
    if corpo % 1024:
        raise sa.Falta(f"{WEBHOOK}: MAX_BODY_BYTES is {corpo} bytes, which is no whole number of KiB: the figure shows KiB")
    f["corpo_kib"] = str(corpo // 1024)
    ler(WEBHOOK, r"private static final long FUTURE_TOLERANCE_SECONDS = (\d+);", "tolerancia")
    if int(f["tolerancia"]) % 60:
        raise sa.Falta(f"{WEBHOOK}: FUTURE_TOLERANCE_SECONDS is {f['tolerancia']} s, which is no whole number of minutes: the figure shows minutes")
    f["tolerancia_min"] = str(int(f["tolerancia"]) // 60)
    ler(WEBHOOK, r'private static final Pattern CFG_CRC = Pattern\.compile\("\[0-9A-Fa-f\]\{(\d+)\}"\);', "cfg_digitos")
    ler(WEBHOOK, r'if \(req\.getHeader\("(Origin)"\) != null\) \{\s+Http\.error\(resp, (\d+), "([a-z_]+)",', "cab_origem", "st_origem", "cod_origem")
    ler(WEBHOOK, r'if \(!Http\.isJson\(req\.getContentType\(\)\)\) \{(?:\s+//[^\n]*)*\s+Http\.error\(resp, (\d+), "([a-z_]+)", "[^"]*"\s+\+ "\((Content-Type): application/json\)',
        "st_tipo", "cod_tipo", "cab_tipo")
    ler(WEBHOOK, r'if \(uid == null\) \{\s+Http\.error\(resp, (\d+), "([a-z_]+)",', "st_uid", "cod_uid")
    ler(WEBHOOK, r'if \(incomingCfg == null \|\| !CFG_CRC\.matcher\(incomingCfg\)\.matches\(\)\) \{\s+Http\.error\(resp, (\d+), "([a-z_]+)",', "st_cfg", "cod_cfg")
    ler(WEBHOOK, r'private static void tooLarge\(HttpServletResponse resp\) throws IOException \{\s+Http\.error\(resp, (\d+), "([a-z_]+)",', "st_corpo", "cod_corpo")
    fonte.exigir(WEBHOOK, r"if \(req\.getContentLengthLong\(\) > MAX_BODY_BYTES\) \{\s+tooLarge\(resp\);", "the figure says a body past MAX_BODY_BYTES is refused by its declared length")
    fonte.exigir(WEBHOOK, r"readNBytes\(MAX_BODY_BYTES \+ 1\);\s+if \(body\.length > MAX_BODY_BYTES\) \{\s+tooLarge\(resp\);", "the figure says a body past MAX_BODY_BYTES is refused by what is read")
    ler(WEBHOOK, r'if \(found\.isEmpty\(\)\) \{(?:(?!\n        \}\n)[\s\S])*?Http\.error\(resp, (\d+), "([a-z_]+)",', "st_aparelho", "cod_aparelho")
    ler(WEBHOOK, r'if \(!sourceMatches\(req\.getRemoteAddr\(\), device\.host\(\)\)\) \{(?:(?!\n        \}\n)[\s\S])*?Http\.error\(resp, (\d+), "([a-z_]+)",', "st_fonte", "cod_fonte")
    fonte.exigir(WEBHOOK, r"Only the TCP peer address is trusted, never a header\.", "the figure says only the TCP address of the source counts, never a header")
    ler(WEBHOOK, r'root = Http\.MAPPER\.readTree\(body\);\s+\} catch \(IOException e\) \{\s+Http\.error\(resp, (\d+), "([a-z_]+)",', "st_json", "cod_json")
    ler(WEBHOOK, r'if \(root == null \|\| !root\.isArray\(\)\) \{\s+Http\.error\(resp, (\d+), "([a-z_]+)",', "st_array", "cod_array")
    # what it stores (the first copy wins, a record that is not valid is skipped and counted), what it answers, and that the answer comes before the re-read
    ler(WEBHOOK, r"Parsed<Reading> parsed = parseReadings\(root\);\s+stored = repository\.(saveReadings)\(uid, parsed\.items\(\)\);[\s\S]*?\s+equalize\(uid, incomingCfg, device\.cfgCrc\(\)\);"
                 r'\s+ObjectNode answer = Http\.MAPPER\.createObjectNode\(\);\s+answer\.put\("(status)", "ok"\);\s+answer\.put\("(received)", root\.size\(\)\);'
                 r'\s+answer\.put\("(stored)", stored\);\s+answer\.put\("(skipped)", skipped\);\s+Http\.json\(resp, (\d+), answer\);',
        "grava_leitura", "campo_status", "campo_recebido", "campo_gravado", "campo_pulado", "st_ok")
    ler(WEBHOOK, r"Parsed<AlarmEvent> parsed = parseEvents\(root\);\s+stored = repository\.(saveAlarmEvents)\(uid, parsed\.items\(\)\);", "grava_evento")
    fonte.exigir(WEBHOOK, r"The first copy of \(device, ts, channel\) wins", "the figure says the first copy of a reading wins")
    fonte.exigir(WEBHOOK, r"\} catch \(InvalidBody e\) \{\s+skipped\+\+;", "the figure says a record that is not valid is skipped and counted, and the batch is not refused")
    fonte.exigir(WEBHOOK, r"if \(ts > System\.currentTimeMillis\(\) / 1000 \+ FUTURE_TOLERANCE_SECONDS\) \{\s+throw new InvalidBody\(", "the figure says a record dated too far ahead is one that is not valid")
    fonte.exigir(WEBHOOK, r"\} catch \(SQLException e\) \{\s+Http\.sqlFailure\(resp, e\);", "the figure says a failure of the database is answered by the HTTP helper")
    ler(WEBHOOK, r'CompletableFuture<Boolean> future = registry\.(syncIfConfigChangedAsync)\(uid, incomingCfg, knownCfg, store\);\s+// The answer is already on its way when this fails, '
                 r'so the log is the only place the failure can show up\.\s+future\.whenComplete\(\(ran, error\) -> \{\s+if \(error != null\) \{\s+LOG\.log\(Level\.WARNING, "Equalização de "', "metodo_sync")
    # the registry: an equal CRC stops there, the cooldown holds the same device back, and the re-read runs in its executor
    fonte.exigir(REGISTRO, r"if \(incomingCfgCrc == null \|\| incomingCfgCrc\.equalsIgnoreCase\(lastKnownCfgCrc\)\) \{\s+return CompletableFuture\.completedFuture\(false\);",
                 "the figure says that a CRC equal to the stored one ends it with nothing fetched")
    fonte.exigir(REGISTRO, r"if \(last != null && \(System\.nanoTime\(\) - last\) < cooldownNanos\) \{\s+return CompletableFuture\.completedFuture\(false\);",
                 "the figure says a new CRC waits out the cooldown after a re-read")
    fonte.exigir(REGISTRO, r"lastSyncNanos\.put\(key, System\.nanoTime\(\)\);", "the figure says the cooldown counts from the end of a re-read: the stamp is set when it ends")
    fonte.exigir(REGISTRO, r"A follow-up is not held back by the \{@linkplain #setSyncCooldown cooldown\}",
                 "the figure says the one follow-up queued during a re-read does not wait for the cooldown")
    fonte.exigir(REGISTRO, r"successor\.set\(current\.next\);", "the figure says the follow-up starts when the running re-read ends")
    fonte.exigir(REGISTRO, r"executor\.execute\(\(\) -> run\(uid, sync\)\);", "the figure says the re-read runs in the executor of the registry, off the thread of the request")
    ler(REGISTRO, r"DeviceSnapshot snapshot = sync\.client\.(fetchSnapshot)\(\);\s+sync\.onUpdated\.accept\(snapshot\);", "metodo_snapshot_registro")
    # the client: fetchSnapshot( ) under the lock of the device and the five routes it reads, in its order
    ler(SC, r"public (DeviceSnapshot) (fetchSnapshot)\(\) \{\s+lock\.lock\(\);\s+try \{\s+DeviceStatus status = getStatus\(\);\s+PinPolicy policy = getPinPolicy\(\);"
            r"\s+List<SimutSensor> sensors = listSensors\(\);\s+List<SimutUser> users = listUsers\(\);", "tipo_snapshot", "metodo_snapshot")
    concordar("metodo_snapshot", "metodo_snapshot_registro", f"{SC} and {REGISTRO}: the method the client has and the one the registry calls")
    ler(SC, r'public DeviceStatus getStatus\(\) \{\s+HttpResponse<String> resp = executeAuthenticated\("(GET)", "(/api/\w+)", null, false\);', "m_status", "r_status")
    ler(SC, r'public PinPolicy getPinPolicy\(\) \{\s+HttpResponse<String> resp = executeAuthenticated\("(GET)", "(/api/\w+)", null, false\);', "m_config", "r_config")
    ler(SC, r'public List<SimutSensor> listSensors\(\) \{\s+lock\.lock\(\);\s+try \{\s+HttpResponse<String> sensorsResp = executeAuthenticated\("(GET)", "(/api/\w+)", null, true\);'
            r'\s+if \(sensorsResp\.statusCode\(\) != \d+\) throw toApiException\(sensorsResp\);\s+HttpResponse<String> alarmsResp = executeAuthenticated\("(GET)", "(/api/\w+)", null, false\);',
        "m_sensors", "r_sensors", "m_alarms", "r_alarms")
    ler(SC, r'public List<SimutUser> listUsers\(\) \{\s+HttpResponse<String> resp = executeAuthenticated\("(GET)", "(/api/\w+)", null, false\);', "m_users", "r_users")
    # the repository: the state in one transaction, and the readings and the events with ON CONFLICT DO NOTHING
    ler(REPOSITORIO, r'public void saveSnapshot\(String uid, DeviceSnapshot snapshot\) throws SQLException \{\s+inTransaction\(c -> \{(?:(?!\n    \}\n)[\s\S])*?'
                     r'"UPDATE (\w+) SET (\w+) = \?, (\w+) = \?, (\w+) = now\(\) WHERE uid = \?"(?:(?!\n    \}\n)[\s\S])*?'
                     r"replaceSensors\(c, uid, snapshot\.sensors\(\)\);\s+replaceUsers\(c, uid, snapshot\.users\(\)\);", "tabela_aparelhos", "col_crc", "col_versao", "col_sync")
    ler(REPOSITORIO, r'private static void replaceSensors\(Connection c, String uid, List<SimutSensor> sensors\) throws SQLException \{\s+try \(PreparedStatement delete = '
                     r'c\.prepareStatement\("DELETE FROM (\w+) WHERE device_uid = \?"\)\)', "tabela_sensores")
    ler(REPOSITORIO, r'private static void replaceUsers\(Connection c, String uid, List<SimutUser> users\) throws SQLException \{\s+try \(PreparedStatement delete = '
                     r'c\.prepareStatement\("DELETE FROM (\w+) WHERE device_uid = \?"\)\)', "tabela_usuarios")
    ler(REPOSITORIO, r'public int saveReadings\(String uid, List<Reading> readings\) throws SQLException \{\s+return inTransaction\(c -> \{\s+int inserted = 0;'
                     r'\s+try \(PreparedStatement ps = c\.prepareStatement\(\s+"INSERT INTO (\w+) \(device_uid, ts, channel, value\) VALUES \(\?, \?, \?, \?\) "\s+\+ "(ON CONFLICT DO NOTHING)"\)\)',
        "tabela_leituras", "on_conflict")
    ler(REPOSITORIO, r'public int saveAlarmEvents\(String uid, List<AlarmEvent> events\) throws SQLException \{\s+return inTransaction\(c -> \{\s+int inserted = 0;'
                     r'\s+try \(PreparedStatement ps = c\.prepareStatement\(\s+"INSERT INTO (\w+) \(device_uid, ts, seq, channel_id, code, val, lo, hi, until_ts, "'
                     r'\s+\+ "username, raw\) VALUES \(\?, \?, \?, \?, \?, \?, \?, \?, \?, \?, \?::jsonb\) (ON CONFLICT DO NOTHING)"\)\)', "tabela_eventos", "on_conflict_eventos")
    concordar("on_conflict", "on_conflict_eventos", f"{REPOSITORIO}: the readings and the events")
    # the helper that answers: the failure of the database is 503 with a Retry-After, or 500 when it is no failure of availability
    ler(HTTP, r'if \(unavailable\) \{\s+resp\.setHeader\("([A-Za-z-]+)", "(\d+)"\);\s+error\(resp, (\d+), "([a-z_]+)",[\s\S]*?\);\s+\} else \{\s+error\(resp, (\d+), "([a-z_]+)",',
        "cab_espera_banco", "espera_banco", "st_banco", "cod_banco", "st_interno", "cod_interno")
    return f


# ---- the equalizacao figure ----------------------------------------------------------------------------------------------------------------------------------
class SequenciaEqualizacao:
    """A sequence of three lanes, the device at the left, the backend in the middle and the PostgreSQL at the right, drawn as the login's is (a header and a thin line down from
    each, a request as a solid arrow and an answer as a dashed one with its label above, the accent square of a step on the lane that starts it, notes in a box) and laid out for
    the README's 832 px: a note is one box as wide as the room between the two outer lines, so that the middle line runs behind it. The rows are kept and drawn at the end,
    when the lines' length is known, so that the lines go under everything. A note has paragraphs, one for each line of its text."""

    X = {"aparelho": 104, "backend": 456, "banco": 728}
    LARGURAS = {"aparelho": 144, "backend": 192, "banco": 144}  # the headers are centred on their lines: 32 px of margin at each side of the 832
    X_NOTA, LARGURA_NOTA = 120, 592  # a note starts 16 px right of the device's line and ends 16 px before the PostgreSQL's

    def __init__(self, s: sa.Svg, cabecalhos: dict[str, str]) -> None:
        self.s, self.cabecalhos = s, cabecalhos
        linhas = max(len(sa.quebrar(texto, self.LARGURAS[faixa] - 24)) for faixa, texto in cabecalhos.items())
        self.h_cabecalho = 16 + 16 * linhas
        self.y = 16 + self.h_cabecalho + 16  # the rows start 16 px under the headers
        self.linhas: list[tuple[str, Any, int | None, int, int]] = []  # (kind, its data, the step's number, y, y of the arrow)

    def mensagem(self, tipo: str, de: str, para: str, itens: Sequence[sa.Runs], numero: int | None = None) -> None:
        """A request ("pedido", solid) or an answer ("resposta", dashed) from the lane `de` to the lane `para`, its label over the arrow: the lines are runs."""
        y_seta = self.y + 16 * len(itens) + 8  # the labels' lines, then the arrow 12 px under the last baseline, then 12 px to the next row
        self.linhas.append((tipo, (de, para, itens), numero, self.y, y_seta))
        self.y = y_seta + 12

    def nota(self, texto: str) -> None:
        linhas: list[sa.Runs] = []
        for paragrafo in texto.split("\n"):
            linhas += sa.quebrar_runs(sa.runs_de(paragrafo), self.LARGURA_NOTA - 24)
        self.linhas.append(("nota", linhas, None, self.y, self.y + 16))
        self.y += 16 + 16 * len(linhas) + 12

    def _marca(self, x: int, y: int, numero: int) -> None:
        self.s.caixa(x - 8, y - 8, 16, 16, "dg-caixa-acento", 6)
        self.s.texto(x, y + 4, str(numero), "dg-n dg-b dg-sobre-acento", "middle")

    def desenhar(self) -> None:
        s = self.s
        for faixa, texto in self.cabecalhos.items():
            w = self.LARGURAS[faixa]
            sa.bloco(s, self.X[faixa] - w // 2, 16, w, [(texto, "dg-t dg-b")], altura=self.h_cabecalho)
        fim = self.y
        for x in self.X.values():
            s.linha([(x, 16 + self.h_cabecalho), (x, fim)], "dg-fio-fino")
        for tipo, dados, numero, y, y_seta in self.linhas:
            if tipo == "nota":
                sa.bloco(s, self.X_NOTA, y, self.LARGURA_NOTA, [(linha, "dg-n") for linha in dados], "dg-caixa-2", 6)
                continue
            de, para, itens = dados
            x_de, x_para = self.X[de], self.X[para]
            sa.rotulo(s, min(x_de, x_para) + 24, y + 12, itens, max(x_de, x_para) - 8)
            ponta = x_de + ((8 if x_para > x_de else -8) if numero else 0)
            s.seta([(ponta, y_seta), (x_para, y_seta)], "dg-fio" if tipo == "pedido" else "dg-fio-tracejado", "dg-ponta")
            if numero:
                self._marca(x_de, y_seta, numero)


def desenhar_equalizacao(fonte: sa.Fonte, tema_css: TemaCss) -> str:
    """The SVG of the equalizacao figure, its <style> being `tema_css(the classes it uses)`. The path of one POST of a device: the refusals, the storing, the answer that does
    not wait for the re-read, the comparison of the CRC, the SDK reading the device and the state written in one transaction."""
    f = fatos_equalizacao(fonte)
    t = {chave: texto.format(**f) for chave, texto in TEXTOS_EQUALIZACAO.items()}
    s = sa.SvgReadme("equalizacao")
    q = SequenciaEqualizacao(s, {"aparelho": t["aparelho"], "backend": t["backend"], "banco": t["banco"]})

    def itens(*chaves: str) -> list[sa.Runs]:
        return [sa.runs_de(t[chave]) for chave in chaves]

    q.mensagem("pedido", "aparelho", "backend", itens("post_1", "post_2", "post_3", "post_4"), 1)
    q.nota(t["nota_recusas"])
    q.mensagem("pedido", "backend", "banco", itens("grava_1", "grava_2", "grava_3"), 2)
    q.nota(t["nota_gravacao"])
    q.mensagem("resposta", "backend", "aparelho", itens("resposta"))
    q.nota(t["nota_cfg"])
    q.mensagem("pedido", "backend", "aparelho", itens("snapshot_1", "snapshot_2", "snapshot_3", "snapshot_4"), 3)
    q.mensagem("resposta", "aparelho", "backend", itens("snapshot_resposta"))
    q.mensagem("pedido", "backend", "banco", itens("estado_1", "estado_2", "estado_3"), 4)
    q.nota(t["nota_estado"])
    q.nota(t["nota_falha"])
    q.desenhar()
    usadas = set(s.pontas)
    for m in re.finditer(r'class="([^"]+)"', "\n".join(s.corpo)):
        usadas.update(m.group(1).split())
    return s.render(t["titulo"], tema_css(usadas))


# ---- the table -----------------------------------------------------------------------------------------------------------------------------------------------
# The places of each figure, in the order they stand in the documents; within a section the pictures follow the order of this table (arquitetura, login, chamada, equalizacao).
FIGURAS: tuple[Figura, ...] = (
    Figura(
        "arquitetura",
        (
            Lugar("README.md", "## Arquitetura"),
            Lugar("docs/MANUAL.md", "## 1. Visão geral e arquitetura de integração"),
            Lugar("docs/MANUAL.md", "### Ambiente suportado"),
            Lugar("docs/MANUAL.md", "### Regra de ouro: um `SimutClient` por aparelho físico"),
            Lugar("docs/MANUAL.md", "### Fluxo de equalização via `X-SIMUT-Cfg`"),
            Lugar("docs/MANUAL.md", "### 6.1 Autenticação e troca de senha"),
            Lugar("docs/MANUAL.md", "## 7. Tratamento de erros e mapeamento para a API do React"),
            Lugar("docs/MANUAL.md", "### Checklist antes de ir para produção"),
            Lugar("examples/tomcat11-postgresql/README.md", "## O que ele faz"),
            Lugar("examples/tomcat11-postgresql/README.md", "## O que fica por sua conta"),
            Lugar("examples/tomcat11-postgresql/README.md", "### 1. Instale Java 21, Maven, PostgreSQL e Tomcat 11"),
            Lugar("examples/tomcat11-postgresql/README.md", "### Acesso à API do front"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Problemas comuns"),
            Lugar("java/README.md", "## Uso no Tomcat 11 (Java 21)"),
            Lugar("SECURITY.md", "## Modelo de ameaça e boas práticas de integração"),
            Lugar("lab/README.md", "## O que está rodando e como isso equivale à produção"),
        ),
        "Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho.",
        desenhar_arquitetura,
    ),
    Figura(
        "login",
        (
            Lugar("README.md", "## Foco da integração"),
            Lugar("docs/MANUAL.md", "## 1. Visão geral e arquitetura de integração"),
            Lugar("docs/MANUAL.md", "### Criando a conta de serviço dedicada no SIMUT"),
            Lugar("docs/MANUAL.md", "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você"),
            Lugar("docs/MANUAL.md", "### Fluxo de equalização via `X-SIMUT-Cfg`"),
            Lugar("docs/MANUAL.md", "### 6.1 Autenticação e troca de senha"),
            Lugar("docs/MANUAL.md", "## 7. Tratamento de erros e mapeamento para a API do React"),
            Lugar("docs/MANUAL.md", "### Contas padrão do simulador"),
            Lugar("docs/MANUAL.md", "### Checklist antes de ir para produção"),
            Lugar("examples/tomcat11-postgresql/README.md", "### 6. Cadastre os aparelhos e publique"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Experimentar sem placa"),
            Lugar("examples/tomcat11-postgresql/README.md", "### Respostas"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Problemas comuns"),
            Lugar("java/README.md", "## O que ela resolve"),
            Lugar("SECURITY.md", "## Modelo de ameaça e boas práticas de integração"),
            Lugar("openapi/README.md", "## Cuidados essenciais na implementação"),
            Lugar("simulator/README.md", "## Contas padrão"),
            Lugar("simulator/README.md", "## Comportamento que imita a placa"),
        ),
        "Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, "
        "o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout.",
        desenhar_login,
    ),
    Figura(
        "chamada",
        (
            Lugar("README.md", "## Foco da integração"),
            Lugar("docs/MANUAL.md", "## 1. Visão geral e arquitetura de integração"),
            Lugar("docs/MANUAL.md", "### Relógio sincronizado (obrigatório para `/api/calib`)"),
            Lugar("docs/MANUAL.md", "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você"),
            Lugar("docs/MANUAL.md", "### Fluxo de equalização via `X-SIMUT-Cfg`"),
            Lugar("docs/MANUAL.md", "### 6.1 Autenticação e troca de senha"),
            Lugar("docs/MANUAL.md", "## 7. Tratamento de erros e mapeamento para a API do React"),
            Lugar("docs/MANUAL.md", "### Rotas de simulação e injeção de falhas (`/_sim/*`)"),
            Lugar("docs/MANUAL.md", "### Checklist antes de ir para produção"),
            Lugar("examples/tomcat11-postgresql/README.md", "## O que ele faz"),
            Lugar("examples/tomcat11-postgresql/README.md", "### 5. Configure o Tomcat"),
            Lugar("examples/tomcat11-postgresql/README.md", "### Respostas"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Problemas comuns"),
            Lugar("java/README.md", "## O que ela resolve"),
            Lugar("java/README.md", "### Exemplos rápidos"),
            Lugar("SECURITY.md", "## Modelo de ameaça e boas práticas de integração"),
            Lugar("openapi/README.md", "## Cuidados essenciais na implementação"),
            Lugar("simulator/README.md", "## Endpoints de teste e injeção de falha (`/_sim/*`)"),
            Lugar("lab/README.md", "## Experimentos recomendados na tela"),
        ),
        "Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, "
        "refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com "
        "SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException.",
        desenhar_chamada,
    ),
    Figura(
        "equalizacao",
        (
            Lugar("README.md", "## Arquitetura"),
            Lugar("README.md", "## Foco da integração"),
            Lugar("docs/MANUAL.md", "## 1. Visão geral e arquitetura de integração"),
            Lugar("docs/MANUAL.md", "### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você"),
            Lugar("docs/MANUAL.md", "### Fluxo de equalização via `X-SIMUT-Cfg`"),
            Lugar("docs/MANUAL.md", "### 6.1 Autenticação e troca de senha"),
            Lugar("docs/MANUAL.md", "## 7. Tratamento de erros e mapeamento para a API do React"),
            Lugar("docs/MANUAL.md", "### Rotas de simulação e injeção de falhas (`/_sim/*`)"),
            Lugar("docs/MANUAL.md", "### Checklist antes de ir para produção"),
            Lugar("examples/tomcat11-postgresql/README.md", "## O que ele faz"),
            Lugar("examples/tomcat11-postgresql/README.md", "### 7. Aponte os aparelhos para o servidor"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Experimentar sem placa"),
            Lugar("examples/tomcat11-postgresql/README.md", "## Problemas comuns"),
            Lugar("java/README.md", "## O que ela resolve"),
            Lugar("SECURITY.md", "## Modelo de ameaça e boas práticas de integração"),
            Lugar("simulator/README.md", "## Endpoints de teste e injeção de falha (`/_sim/*`)"),
            Lugar("lab/README.md", "## Experimentos recomendados na tela"),
        ),
        "Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, "
        "com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; "
        "se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, "
        "em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação.",
        desenhar_equalizacao,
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


@functools.lru_cache(maxsize=128)
def _secoes(texto: str) -> dict[str, str]:
    """{heading line, right-stripped: the body of its section} for every heading of `texto` outside a code fence, the first one winning when a heading stands twice. A body is the
    lines from the heading to the next heading of any level, fence lines included. A document is split once, however many places of FIGURAS ask for a section of it."""
    secoes: dict[str, str] = {}
    titulo: str | None = None
    corpo: list[str] = []
    cerca = ""
    for linha in texto.split("\n"):
        m = CERCA.match(linha)
        if cerca:
            if m and m.group(1)[0] == cerca[0] and len(m.group(1)) >= len(cerca):
                cerca = ""
        elif m:
            cerca = m.group(1)
        elif CABECALHO.match(linha):
            if titulo is not None:
                secoes.setdefault(titulo, "\n".join(corpo))
            titulo, corpo = linha.rstrip(), []
            continue
        if titulo is not None:
            corpo.append(linha)
    if titulo is not None:
        secoes.setdefault(titulo, "\n".join(corpo))
    return secoes


def secao_de(texto: str, titulo: str) -> str | None:
    """The body of the section whose heading line is `titulo`: the lines up to the next heading of any level (a line inside a code fence is no heading), or None."""
    return _secoes(texto).get(titulo)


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


def conferir_ordem(figuras: Sequence[Figura], documento: str, secao: str, corpo: str) -> list[str]:
    """One finding for each two neighbouring pictures of a section that stand against the order of `figuras` (the order of FIGURAS). A figure that does not stand once in the
    section has no place in the order: its own finding says so (conferir_lugar)."""
    em_ordem = ", ".join(fig.slug for fig in figuras)
    posicoes: list[tuple[int, Figura]] = []
    for fig in figuras:
        seus = re.compile(rf"(?<![\w.-]){re.escape(fig.slug)}(?:-dark)?\.svg\b")
        blocos = [m for m in PICTURE.finditer(corpo) if seus.search(m.group(0))]
        if len(blocos) == 1:
            posicoes.append((blocos[0].start(), fig))
    na_pagina = sorted(posicoes, key=lambda p: p[0])
    achados: list[str] = []
    for (_, antes), (_, depois) in zip(na_pagina, na_pagina[1:], strict=False):
        if figuras.index(antes) > figuras.index(depois):
            achados.append(f'{documento}: the section "{secao}" has the picture of {antes.slug} before the picture of {depois.slug}, and the order of FIGURAS is {em_ordem}')
    return achados


def conferir_esbocos(raiz: str | pathlib.Path, documentos: Sequence[str], textos: dict[str, str | None]) -> list[str]:
    """One finding for each document of `documentos` that holds a box-drawing character, however many (the first one and its line are named): the architecture is the figure
    `arquitetura`, and a sketch made of characters does not come back. `textos` holds what conferir_documentos has read ({document: text, or None when it cannot be read and
    has been reported})."""
    achados: list[str] = []
    for documento in documentos:
        if documento not in textos:
            try:
                textos[documento] = (pathlib.Path(raiz) / documento).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as e:
                textos[documento] = None
                achados.append(f"{documento}: cannot be read ({e})")
        texto = textos[documento]
        if texto is None:
            continue
        linhas = [(k, CAIXA_ASCII.search(linha)) for k, linha in enumerate(texto.split("\n"), 1)]
        com = [(k, m) for k, m in linhas if m]
        if com:
            achados.append(f"{documento}: a box-drawing character ({com[0][1].group(0)}) stands on line {com[0][0]}, {len(com)} line(s) in all: the architecture is the figure "  # type: ignore[union-attr]
                           "arquitetura, drawn by tools/diagramas.py, and a sketch made of characters does not come back")
    return achados


def conferir_documentos(raiz: str | pathlib.Path, figuras: Sequence[Figura]) -> list[str]:
    """One line for each document that cannot be read (once, however many places it holds), for each place that does not hold its figure as it must, and for each section
    whose pictures do not stand in the order of FIGURAS."""
    achados: list[str] = []
    textos: dict[str, str | None] = {}
    secoes: dict[tuple[str, str], list[Figura]] = {}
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
            secoes.setdefault((documento, secao), []).append(fig)
    for (documento, secao), da_secao in secoes.items():
        texto = textos[documento]
        corpo = secao_de(texto, secao) if texto is not None and len(da_secao) > 1 else None
        if corpo is not None:
            achados += conferir_ordem(da_secao, documento, secao, corpo)
    return achados + conferir_esbocos(raiz, SEM_ESBOCO, textos)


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
