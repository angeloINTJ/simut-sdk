#!/usr/bin/env python3
"""Tests for tools/svg_angulo.py, the builder of the SVG diagrams (the Ângulo's `dg-*` classes, a 4 px grid, 13 px text).

The module is a subset of the builder of the open-source simut, so the first thing held here is that it gives the simut's own bytes. The
goldens, the widths and the rules below were captured on 2026-12-10 from the simut at SIMUT_COMMIT (tools/manual_diagramas.py, tools/readme_diagram.py
and the CSS block of tools/build_manual.py): its code ran under `python3 -I -B` with its tools folder on sys.path only in the capture script, which is
not in this repository, and the calls are the ones written below (desenho_*), run there and here. A change to a golden is a change of what the builder
draws: say why in the commit.

The rest holds what the module refuses (each refusal with its legitimate neighbour, so it is not a builder that refuses everything), the reader of the
tokens (the real lab page, and copies of it with a theme or a pattern gone), `estilo( )` (nothing left of `var(`), and the module's own text (standard
library only, no literal colour, every function annotated). The tests write nothing into the repository: scratch copies live in a temporary folder.
"""

from __future__ import annotations

import ast
import functools
import re
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import svg_angulo as sa  # noqa: E402 - the path is set on the line above; tools/ is not a package

SIMUT_COMMIT = "7a178d9a5cda57265399a81a9de82ee3b0db661b"


# ---- the calls: the same text ran on the simut's builder to capture the goldens -------------------------------------------------------------------------------
def desenho_formas(m: ModuleType) -> str:
    """A box, a text, an arrow and a dot, in every variant the builder has: anchors, runs, the escapes, a 2 px box line, a box with no fill."""
    s = m.Svg('99-formas', 176)
    s.caixa(24, 16, 192, 96, 'dg-caixa-2', 12)
    s.texto(40, 36, 'Pico W', 'dg-t dg-b')
    s.texto(40, 52, 'saída & entrada', 'dg-n dg-c2')
    s.texto(200, 76, 'a < b', 'dg-t', 'end')
    s.texto(120, 100, [('dg-m', 'GP16'), ('', ' · pino 21')], 'dg-t', 'middle')
    s.caixa(264, 16, 96, 32, 'dg-caixa-acento', 6, 2)
    s.caixa(264, 64, 96, 32, 'dg-caixa-apagada', 0)
    s.seta([(216, 32), (264, 32)], 'dg-fio-acento', 'dg-ponta-acento')
    s.seta([(216, 80), (240, 80), (240, 128), (360, 128)])
    s.linha([(24, 144), (360, 144)], 'dg-fio-fino')
    s.no(216, 32, 'dg-no-acento')
    s.no(360, 128, 'dg-no', 8)
    return s.render()


def desenho_blocos(m: ModuleType) -> str:
    """Three boxes of text broken to their width (one of them centred on a height, one kept tall), joined by wires; the height is the drawing's own."""
    s = m.Svg('99-blocos')
    a = m.bloco(s, 24, 16, 192, [('chave do lado positivo', 'dg-t dg-b'),
                                 ('MOSFET de canal P com acionamento, ou pino EN de um regulador de 3,3 V', 'dg-n dg-c2')], 'dg-caixa-2', 12)
    b = m.bloco(s, 296, None, 168, [('responde', 'dg-t'), ([('', 'GET '), ('dg-m', '/api/sensors')], 'dg-n')], 'dg-caixa', 6, a.dir()[1])
    c = m.bloco(s, 296, 144, 168, [('com a altura de outra', 'dg-t')], altura=64)
    s.seta([a.dir(), b.esq()], 'dg-fio-acento', 'dg-ponta-acento')
    s.seta([a.base(), (a.base()[0], c.esq()[1]), c.esq()])
    s.linha([b.base(), c.topo()])
    return s.render()


def desenho_rotulos(m: ModuleType) -> str:
    """The lines of a label, 16 px apart: plain text, a line that is all code, runs, and a second label in another class."""
    s = m.Svg('99-rotulos', 128)
    m.rotulo(s, 16, 24, ['pedido do cliente', m.mono('GET /api/sensors'), [('', 'cabeçalho '), ('dg-m', 'Authorization'), ('', ': Bearer')]], 400)
    m.rotulo(s, 16, 96, ['outra nota, em cinza'], 400, 'dg-n dg-c2')
    return s.render()


def desenho_sequencia(m: ModuleType) -> str:
    """A sequence of chapter-26 kind: a request, an answer, a note at each side, steps marked 1 to 3, and rows with no mark."""
    s = m.Svg('99-sequencia')
    q = m.Sequencia(s, 'Cliente', 'Aparelho')
    q.pedido([m.mono('GET /api/sensors')], 1)
    q.resposta(['200 com a lista:', m.mono('{"sensors": [...]}')])
    q.nota('aparelho', 'recusa com 403 se faltar a permissão', 2)
    q.pedido(['sem marca, em duas linhas', [('', 'com '), ('dg-m', 'POST'), ('', ' e corpo')]])
    q.nota('cliente', 'guarda o token')
    q.resposta(['204'], 3)
    return q.render()


def desenho_arquivo(m: ModuleType) -> str:
    """The file a README shows: the size, a title with `&` and `<`, a style and the frame; the same calls on the README's own builder."""
    s = m.SvgReadme('99-arquivo')
    s.caixa(16, 16, 192, 48, 'dg-caixa', 6)
    s.texto(28, 36, 'cliente & aparelho', 'dg-t')
    s.texto(28, 52, '<tópico>', 'dg-n dg-m')
    s.seta([(208, 40), (288, 40)], 'dg-fio-acento', 'dg-ponta-acento')
    return s.render('Pedido & resposta: a < b', 'svg.dg .dg-t{font-size:13px}')


# ---- the goldens, captured from the simut (see the header) ------------------------------------------------------------------------------------------------------
GOLDEN_FORMAS = '\n'.join([
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 176" role="img" class="dg">',
    '<defs>',
    '<marker id="99-formas-ponta" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path class="dg-ponta" d="M0 0L8 4L0 8z"/></marker>',
    '<marker id="99-formas-ponta-acento" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path class="dg-ponta-acento" d="M0 0L8 4L0 8z"/></marker>',
    '</defs>',
    '<rect class="dg-caixa-2" x="24.5" y="16.5" width="191" height="95" rx="12"/>',
    '<text class="dg-t dg-b" x="40" y="36">Pico W</text>',
    '<text class="dg-n dg-c2" x="40" y="52">saída &amp; entrada</text>',
    '<text class="dg-t" x="200" y="76" text-anchor="end">a &lt; b</text>',
    '<text class="dg-t" x="120" y="100" text-anchor="middle"><tspan class="dg-m">GP16</tspan> · pino 21</text>',
    '<rect class="dg-caixa-acento" x="265" y="17" width="94" height="30" rx="6"/>',
    '<rect class="dg-caixa-apagada" x="264.5" y="64.5" width="95" height="31" rx="0"/>',
    '<polyline class="dg-fio-acento" points="216,32 264,32" marker-end="url(#99-formas-ponta-acento)"/>',
    '<polyline class="dg-fio" points="216,80 240,80 240,128 360,128" marker-end="url(#99-formas-ponta)"/>',
    '<polyline class="dg-fio-fino" points="24,144 360,144"/>',
    '<circle class="dg-no-acento" cx="216" cy="32" r="4"/>',
    '<circle class="dg-no" cx="360" cy="128" r="8"/>',
    '</svg>',
]) + '\n'

GOLDEN_BLOCOS = '\n'.join([
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 224" role="img" class="dg">',
    '<defs>',
    '<marker id="99-blocos-ponta" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path class="dg-ponta" d="M0 0L8 4L0 8z"/></marker>',
    '<marker id="99-blocos-ponta-acento" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path class="dg-ponta-acento" d="M0 0L8 4L0 8z"/></marker>',
    '</defs>',
    '<rect class="dg-caixa-2" x="24.5" y="16.5" width="191" height="79" rx="12"/>',
    '<text class="dg-t dg-b" x="36" y="36">chave do lado positivo</text>',
    '<text class="dg-n dg-c2" x="36" y="52">MOSFET de canal P com</text>',
    '<text class="dg-n dg-c2" x="36" y="68">acionamento, ou pino EN</text>',
    '<text class="dg-n dg-c2" x="36" y="84">de um regulador de 3,3 V</text>',
    '<rect class="dg-caixa" x="296.5" y="32.5" width="167" height="47" rx="6"/>',
    '<text class="dg-t" x="308" y="52">responde</text>',
    '<text class="dg-n" x="308" y="68">GET <tspan class="dg-m">/api/sensors</tspan></text>',
    '<rect class="dg-caixa" x="296.5" y="144.5" width="167" height="63" rx="6"/>',
    '<text class="dg-t" x="308" y="164">com a altura de outra</text>',
    '<polyline class="dg-fio-acento" points="216,56 296,56" marker-end="url(#99-blocos-ponta-acento)"/>',
    '<polyline class="dg-fio" points="120,96 120,176 296,176" marker-end="url(#99-blocos-ponta)"/>',
    '<polyline class="dg-fio" points="380,80 380,144"/>',
    '</svg>',
]) + '\n'

GOLDEN_ROTULOS = '\n'.join([
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 128" role="img" class="dg">',
    '<text class="dg-n" x="16" y="24">pedido do cliente</text>',
    '<text class="dg-n" x="16" y="40"><tspan class="dg-m">GET /api/sensors</tspan></text>',
    '<text class="dg-n" x="16" y="56">cabeçalho <tspan class="dg-m">Authorization</tspan>: Bearer</text>',
    '<text class="dg-n dg-c2" x="16" y="96">outra nota, em cinza</text>',
    '</svg>',
]) + '\n'

GOLDEN_SEQUENCIA = '\n'.join([
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 344" role="img" class="dg">',
    '<defs>',
    '<marker id="99-sequencia-ponta" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path class="dg-ponta" d="M0 0L8 4L0 8z"/></marker>',
    '</defs>',
    '<rect class="dg-caixa" x="32.5" y="16.5" width="119" height="31" rx="6"/>',
    '<text class="dg-t dg-b" x="44" y="36">Cliente</text>',
    '<rect class="dg-caixa" x="532.5" y="16.5" width="159" height="31" rx="6"/>',
    '<text class="dg-t" x="544" y="36">Aparelho</text>',
    '<polyline class="dg-fio-fino" points="92,48 92,328"/>',
    '<polyline class="dg-fio-fino" points="612,48 612,328"/>',
    '<text class="dg-n" x="116" y="76"><tspan class="dg-m">GET /api/sensors</tspan></text>',
    '<polyline class="dg-fio" points="100,88 612,88" marker-end="url(#99-sequencia-ponta)"/>',
    '<rect class="dg-caixa-acento" x="84.5" y="80.5" width="15" height="15" rx="6"/>',
    '<text class="dg-n dg-b dg-sobre-acento" x="92" y="92" text-anchor="middle">1</text>',
    '<text class="dg-n" x="116" y="112">200 com a lista:</text>',
    '<text class="dg-n" x="116" y="128"><tspan class="dg-m">{"sensors": [...]}</tspan></text>',
    '<polyline class="dg-fio-tracejado" points="612,140 92,140" marker-end="url(#99-sequencia-ponta)"/>',
    '<rect class="dg-caixa-2" x="316.5" y="152.5" width="279" height="31" rx="6"/>',
    '<text class="dg-n" x="328" y="172">recusa com 403 se faltar a permissão</text>',
    '<rect class="dg-caixa-acento" x="84.5" y="160.5" width="15" height="15" rx="6"/>',
    '<text class="dg-n dg-b dg-sobre-acento" x="92" y="172" text-anchor="middle">2</text>',
    '<text class="dg-n" x="116" y="208">sem marca, em duas linhas</text>',
    '<text class="dg-n" x="116" y="224">com <tspan class="dg-m">POST</tspan> e corpo</text>',
    '<polyline class="dg-fio" points="92,236 612,236" marker-end="url(#99-sequencia-ponta)"/>',
    '<rect class="dg-caixa-2" x="108.5" y="248.5" width="127" height="31" rx="6"/>',
    '<text class="dg-n" x="120" y="268">guarda o token</text>',
    '<text class="dg-n" x="116" y="304">204</text>',
    '<polyline class="dg-fio-tracejado" points="612,316 100,316" marker-end="url(#99-sequencia-ponta)"/>',
    '<rect class="dg-caixa-acento" x="84.5" y="308.5" width="15" height="15" rx="6"/>',
    '<text class="dg-n dg-b dg-sobre-acento" x="92" y="320" text-anchor="middle">3</text>',
    '</svg>',
]) + '\n'

GOLDEN_ARQUIVO = '\n'.join([
    '<svg xmlns="http://www.w3.org/2000/svg" width="832" height="80" viewBox="0 0 832 80" role="img" class="dg">',
    '<title>Pedido &amp; resposta: a &lt; b</title>',
    '<style>svg.dg .dg-t{font-size:13px}</style>',
    '<rect class="dg-quadro" x=".5" y=".5" width="831" height="79" rx="12"/>',
    '<defs>',
    '<marker id="99-arquivo-ponta-acento" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path class="dg-ponta-acento" d="M0 0L8 4L0 8z"/></marker>',
    '</defs>',
    '<rect class="dg-caixa" x="16.5" y="16.5" width="191" height="47" rx="6"/>',
    '<text class="dg-t" x="28" y="36">cliente &amp; aparelho</text>',
    '<text class="dg-n dg-m" x="28" y="52">&lt;tópico&gt;</text>',
    '<polyline class="dg-fio-acento" points="208,40 288,40" marker-end="url(#99-arquivo-ponta-acento)"/>',
    '</svg>',
]) + '\n'

LARGURAS = (
    ('Pico W', False, 13, 44),
    ('GP16 · pino 21', False, 13, 97),
    ('configuração Ângulo', False, 13, 136),
    ('3,3\xa0V e 4,7 kΩ', False, 13, 94),
    ('GET /api/login_init', True, 13, 154),
    (' ', False, 16, 6),
)
LARGURA_DE_UM_CARACTERE_DESCONHECIDO = 9
QUEBRAS = (
    ('um dois tres quatro cinco', 80, False, ['um dois', 'tres quatro', 'cinco']),
    ('MOSFET de canal P com acionamento, ou pino EN de um regulador de 3,3 V', 168, False, ['MOSFET de canal P com', 'acionamento, ou pino EN', 'de um regulador de 3,3 V']),
    ('3,3\xa0V fica junto e o resto quebra onde couber', 100, False, ['3,3\xa0V fica junto', 'e o resto', 'quebra onde', 'couber']),
    ('GET /api/sensors?x=1&y=2 HTTP', 190, True, ['GET', '/api/sensors?x=1&y=2', 'HTTP']),
)
NUMEROS = (
    (4, '4'),
    (24.0, '24'),
    (24.5, '24.5'),
    (0.333333, '0.33'),
    (2.5, '2.5'),
    (-3.0, '-3'),
)
DIFERENCAS = (
    ('abc', 'abc', (1, 4)),
    ('abc\ndef', 'abc\ndeg', (2, 3)),
    ('abc\ndef', 'abc\ndef\nx', (2, 4)),
    ('', 'x', (1, 1)),
    ('a\n\nbc', 'a\n\nbd', (3, 2)),
    ('xyz', 'abc', (1, 1)),
)
RUNS = (
    ('sem código', [('', 'sem código')]),
    ('o `loop( )` roda o `AppManager::loop( )`.', [('', 'o '), ('dg-m', 'loop( )'), ('', ' roda o '), ('dg-m', 'AppManager::loop( )'), ('', '.')]),
    ('`a``b` fim', [('dg-m', 'a'), ('dg-m', 'b'), ('', ' fim')]),
)
QUEBRAS_DE_RUNS = (
    ('Tudo menos o display: `loop( )` alimenta o watchdog e roda o `AppManager::loop( )`. O único (`TouchPriority`).', 200, [[('', 'Tudo menos o display:')], [('dg-m', 'loop( )'), ('', ' alimenta o watchdog')], [('', 'e roda o')], [('dg-m', 'AppManager::loop( )'), ('', '. O')], [('', 'único ('), ('dg-m', 'TouchPriority'), ('', ').')]]),
    ('3,3\xa0V e `GP16`, `GP17` e mais algumas palavras para quebrar', 120, [[('', '3,3\xa0V e '), ('dg-m', 'GP16'), ('', ',')], [('dg-m', 'GP17'), ('', ' e mais')], [('', 'algumas palavras')], [('', 'para quebrar')]]),
)
NOMES_DE_COR = ('acento', 'acento-forte', 'acento-tinta', 'alerta', 'alerta-suave', 'linha', 'linha-forte', 'perigo', 'perigo-suave', 'positivo', 'positivo-suave', 'superficie', 'superficie-2', 'tinta', 'tinta-2')
NOMES_DE_FAMILIA = ('mono', 'texto')
GOLDEN_ESTILO = [
    'svg.dg text{fill:cor-tinta;font-family:familia-texto}',
    'svg.dg .dg-t{font-size:13px}',
    'svg.dg .dg-n{font-size:13px}',
    'svg.dg .dg-m{font-family:familia-mono}',
    'svg.dg .dg-b{font-weight:600}',
    'svg.dg .dg-c2{fill:cor-tinta-2}',
    'svg.dg .dg-sobre-acento{fill:cor-acento-tinta}',
    'svg.dg .dg-sobre-forte{fill:cor-superficie}',
    'svg.dg .dg-ok{fill:cor-positivo}',
    'svg.dg .dg-aviso{fill:cor-alerta}',
    'svg.dg .dg-perigo{fill:cor-perigo}',
    'svg.dg .dg-caixa,svg.dg .dg-caixa-2,svg.dg .dg-caixa-acento,svg.dg .dg-caixa-forte,svg.dg .dg-caixa-apagada,svg.dg .dg-caixa-ok,svg.dg .dg-caixa-aviso,svg.dg .dg-caixa-perigo{stroke-width:1;vector-effect:non-scaling-stroke}',
    'svg.dg .dg-caixa{fill:cor-superficie;stroke:cor-linha-forte}',
    'svg.dg .dg-caixa-2{fill:cor-superficie-2;stroke:cor-linha-forte}',
    'svg.dg .dg-caixa-acento{fill:cor-acento;stroke:cor-acento-forte}',
    'svg.dg .dg-caixa-forte{fill:cor-tinta-2;stroke:cor-tinta-2}',
    'svg.dg .dg-caixa-apagada{fill:none;stroke:cor-linha-forte;stroke-dasharray:3 3}',
    'svg.dg .dg-caixa-ok{fill:cor-positivo-suave;stroke:cor-positivo}',
    'svg.dg .dg-caixa-aviso{fill:cor-alerta-suave;stroke:cor-alerta}',
    'svg.dg .dg-caixa-perigo{fill:cor-perigo-suave;stroke:cor-perigo}',
    'svg.dg .dg-comp,svg.dg .dg-comp-acento{fill:cor-superficie;stroke-width:2}',
    'svg.dg .dg-comp{stroke:cor-tinta-2}',
    'svg.dg .dg-comp-acento{stroke:cor-acento}',
    'svg.dg .dg-fio,svg.dg .dg-fio-acento,svg.dg .dg-fio-fino,svg.dg .dg-fio-tracejado{fill:none;stroke-linejoin:round}',
    'svg.dg .dg-fio{stroke:cor-tinta-2;stroke-width:2}',
    'svg.dg .dg-fio-acento{stroke:cor-acento;stroke-width:2}',
    'svg.dg .dg-fio-fino{stroke:cor-linha-forte;stroke-width:1;vector-effect:non-scaling-stroke}',
    'svg.dg .dg-fio-tracejado{stroke:cor-tinta-2;stroke-width:2;stroke-dasharray:6 4}',
    'svg.dg .dg-fio-ok,svg.dg .dg-fio-perigo{fill:none;stroke-linejoin:round;stroke-width:2}',
    'svg.dg .dg-fio-ok{stroke:cor-positivo}',
    'svg.dg .dg-fio-perigo{stroke:cor-perigo}',
    'svg.dg .dg-ponta-ok{fill:cor-positivo}',
    'svg.dg .dg-ponta-perigo{fill:cor-perigo}',
    'svg.dg .dg-no{fill:cor-tinta-2}',
    'svg.dg .dg-no-acento{fill:cor-acento}',
    'svg.dg .dg-no-ok{fill:cor-positivo}',
    'svg.dg .dg-no-perigo{fill:cor-perigo}',
    'svg.dg .dg-ponta{fill:cor-tinta-2}',
    'svg.dg .dg-ponta-acento{fill:cor-acento}',
    'svg.dg .dg-quadro{fill:cor-superficie;stroke:cor-linha;stroke-width:1}',
]
GOLDEN_ESTILO_PARCIAL = [
    'svg.dg text{fill:cor-tinta;font-family:familia-texto}',
    'svg.dg .dg-t{font-size:13px}',
    'svg.dg .dg-fio{fill:none;stroke-linejoin:round}',
    'svg.dg .dg-fio{stroke:cor-tinta-2;stroke-width:2}',
    'svg.dg .dg-quadro{fill:cor-superficie;stroke:cor-linha;stroke-width:1}',
]


LAB_INDEX = "lab/web/index.html"  # the generated tokens block of the lab page: the SDK has no docs/assets/angulo.css
MODULE = TOOLS / "svg_angulo.py"
TEMAS = ("claro", "escuro")


class GoldenTests(unittest.TestCase):
    """The builder gives, for the same calls, the very text the simut's builder gave (SIMUT_COMMIT)."""

    def test_shapes(self) -> None:
        self.assertEqual(desenho_formas(sa), GOLDEN_FORMAS)

    def test_blocks_of_text_broken_to_their_width(self) -> None:
        self.assertEqual(desenho_blocos(sa), GOLDEN_BLOCOS)

    def test_labels(self) -> None:
        self.assertEqual(desenho_rotulos(sa), GOLDEN_ROTULOS)

    def test_sequence(self) -> None:
        self.assertEqual(desenho_sequencia(sa), GOLDEN_SEQUENCIA)

    def test_file_with_a_title_that_needs_escapes(self) -> None:
        svg = desenho_arquivo(sa)
        self.assertEqual(svg, GOLDEN_ARQUIVO)
        self.assertEqual((svg.count("<style>"), svg.count("<title>")), (1, 1))  # one <style> and one <title> for the file
        self.assertIn("<title>Pedido &amp; resposta: a &lt; b</title>", svg)

    def test_the_same_calls_give_the_same_bytes(self) -> None:
        for desenho in (desenho_formas, desenho_blocos, desenho_rotulos, desenho_sequencia, desenho_arquivo):
            with self.subTest(desenho=desenho.__name__):
                self.assertEqual(desenho(sa), desenho(sa))


class MeasureTests(unittest.TestCase):
    """The estimates and the small readers the builder rests on, against the values the simut gave for the same inputs."""

    def test_width_of_a_text(self) -> None:
        for texto, mono, tam, esperado in LARGURAS:
            with self.subTest(texto=texto):
                self.assertEqual(sa.largura_texto(texto, tam, mono), esperado)
        self.assertEqual(sa.largura_texto("€"), LARGURA_DE_UM_CARACTERE_DESCONHECIDO)  # a character the table does not know counts as a wide one
        self.assertEqual(sa.largura_texto("Â"), sa.largura_texto("A"))  # an accented letter is its base letter

    def test_lines_broken_at_the_spaces(self) -> None:
        for texto, largura, mono, esperado in QUEBRAS:
            with self.subTest(texto=texto):
                self.assertEqual(sa.quebrar(texto, largura, 13, mono), esperado)

    def test_numbers_as_the_svg_writes_them(self) -> None:
        for valor, esperado in NUMEROS:
            with self.subTest(valor=valor):
                self.assertEqual(sa.n(valor), esperado)

    def test_runs_and_their_lines(self) -> None:
        for texto, esperado in RUNS:
            with self.subTest(texto=texto):
                self.assertEqual(sa.runs_de(texto), esperado)
        for texto, largura, linhas in QUEBRAS_DE_RUNS:
            with self.subTest(texto=texto):
                self.assertEqual(sa.quebrar_runs(sa.runs_de(texto), largura), linhas)

    def test_first_difference(self) -> None:
        for a, b, esperado in DIFERENCAS:
            with self.subTest(a=a, b=b):
                self.assertEqual(sa.primeira_diferenca(a, b), esperado)


class RefusalTests(unittest.TestCase):
    """What the builder refuses. Each case has its control (the legitimate neighbour is drawn), so the refusal is not a builder that refuses all."""

    SLUG = "99-teste"

    def refuses(self, call: Callable[[], object], *needles: str) -> None:
        with self.assertRaises(ValueError) as caught:
            call()
        for needle in needles:
            self.assertIn(needle, str(caught.exception))

    def test_a_text_over_another(self) -> None:
        s = sa.Svg(self.SLUG, 100)
        s.texto(16, 28, "um texto")
        s.texto(16, 60, "um texto abaixo")  # control: below, not over
        self.refuses(lambda: s.texto(20, 28, "outro texto em cima"), self.SLUG, "overlaps")

    def test_a_text_across_the_edge_of_a_box(self) -> None:
        def cena() -> sa.Svg:
            s = sa.Svg(self.SLUG, 200)
            s.caixa(100, 40, 80, 40)
            return s

        s = cena()
        s.texto(108, 64, "dentro")  # control: wholly inside a box is drawn
        s.texto(16, 64, "fora")  # control: wholly outside is drawn
        self.refuses(lambda: cena().texto(148, 64, "atravessa a borda"), self.SLUG, "crosses the edge")
        t = sa.Svg(self.SLUG, 200)  # a box drawn over part of a text is refused as well
        t.texto(60, 120, "um texto comprido")
        self.refuses(lambda: t.caixa(100, 100, 80, 40), self.SLUG, "crosses the edge")

    def test_a_text_off_the_screen(self) -> None:
        s = sa.Svg(self.SLUG, 100)
        s.texto(4, 28, "no limite")  # control: 4 px is the margin, drawn
        for x, y in ((sa.LARGURA - 8, 60), (0, 72), (16, 100)):  # past the right edge, past the left margin, below the height
            with self.subTest(x=x, y=y):
                self.refuses(functools.partial(s.texto, x, y, "fora do quadro"), self.SLUG, "leaves the canvas")

    def test_a_coordinate_off_the_4_px_grid(self) -> None:
        s = sa.Svg(self.SLUG, 100)
        s.caixa(8, 8, 40, 40)  # control: on the grid
        casos = (
            lambda: s.caixa(10, 8, 40, 40),
            lambda: s.caixa(8, 8, 41, 40),
            lambda: s.texto(10, 28, "x"),
            lambda: s.linha([(0, 0), (6, 0)]),
            lambda: s.seta([(0, 2), (8, 2)]),
            lambda: s.no(5, 8),
            lambda: sa.Svg(self.SLUG, 10),
        )
        for k, caso in enumerate(casos):
            with self.subTest(caso=k):
                self.refuses(caso, self.SLUG, "off the 4 px grid")

    def test_a_corner_radius_out_of_the_scale(self) -> None:
        s = sa.Svg(self.SLUG, 100)
        for raio in (0, 6, 12):  # control: the three radii are drawn
            s.caixa(8, 8, 40, 40, raio=raio)
        desenho = s.render()
        for raio in (0, 6, 12):
            self.assertIn(f'rx="{raio}"', desenho)
        self.refuses(lambda: s.caixa(8, 8, 40, 40, raio=8), self.SLUG, "corner radius")
        self.refuses(lambda: s.no(8, 8, raio=5), self.SLUG, "dot of radius")  # a dot has 4 or 8

    def test_a_word_wider_than_its_line(self) -> None:
        # The simut's message has no slug here: quebrar( ) is a function of the text and does not know the figure.
        self.refuses(lambda: sa.quebrar("uma_palavra_enorme_sem_espacos_nenhuns", 40), "is wider than the 40 px")
        s = sa.Svg(self.SLUG)
        self.refuses(lambda: sa.bloco(s, 16, 16, 64, [("palavra_enorme_demais_para_caber", "dg-t")]), "is wider than the 40 px")
        self.assertEqual(sa.quebrar("cabe", 40), ["cabe"])  # control

    def test_an_unbalanced_backtick(self) -> None:
        self.refuses(lambda: sa.runs_de("um `trecho sem fim"), "unbalanced backticks")  # no slug either, as in the simut
        self.assertEqual(sa.runs_de("um `trecho` com fim"), [("", "um "), ("dg-m", "trecho"), ("", " com fim")])  # control

    def test_a_line_that_does_not_fit_in_its_box_or_its_label(self) -> None:
        s = sa.Svg(self.SLUG, 200)
        sa.rotulo(s, 16, 24, ["cabe em duzentos"], 200)  # control
        self.refuses(lambda: sa.rotulo(s, 16, 56, ["não cabe em quarenta pixels"], 56), self.SLUG, "past 56")
        sa.bloco(s, 16, 80, 192, [([("", "uma linha de runs "), ("dg-m", "GP16")], "dg-t")])  # control
        self.refuses(lambda: sa.bloco(s, 16, 128, 64, [([("", "uma linha de runs comprida")], "dg-t")]), self.SLUG, "does not fit in a box of 64 px")
        self.refuses(lambda: sa.bloco(s, 16, None, 64, [("x", "dg-t")]), self.SLUG, "centro")  # no top and no centre to take it from


class FonteTests(unittest.TestCase):
    """The reader the tokens are read with: it reads, matches, lists and refuses naming the file and the pattern; it writes nothing."""

    def test_reads_matches_lists_and_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "a.h").write_text("#define N 12\nlinha 2\n", encoding="utf-8")
            (raiz / "pasta").mkdir()
            (raiz / "pasta" / "b.txt").write_text("b", encoding="utf-8")
            (raiz / "pasta" / "a.txt").write_text("a", encoding="utf-8")
            f = sa.Fonte(raiz)
            self.assertEqual(f.ler("a.h"), "#define N 12\nlinha 2\n")
            f.ler("a.h")
            self.assertEqual(f.lidos, ["a.h"])  # a file is listed once
            self.assertEqual(f.define("a.h", "N"), 12)
            self.assertEqual(f.achar("a.h", r"^linha (\d)").group(1), "2")  # ^ is the start of each line
            self.assertIn(("a.h", r"^linha (\d)"), f.padroes)
            self.assertEqual(f.listar("pasta", "*.txt"), ["a.txt", "b.txt"])
            f.exigir("a.h", r"^#define N", "N is defined")
            recusas: list[tuple[str, Callable[[], object], str]] = [
                ("a missing file", lambda: f.ler("nao-existe.h"), "nao-existe.h"),
                ("a pattern that is gone", lambda: f.achar("a.h", r"^nada"), r"^nada"),
                ("a #define that is gone", lambda: f.define("a.h", "M"), "a.h"),
                ("a folder with no match", lambda: f.listar("pasta", "*.md"), "*.md"),
                ("a premise that is gone", lambda: f.exigir("a.h", r"^#define M", "M is the premise"), "M is the premise"),
            ]
            for rotulo, chamada, esperado in recusas:
                with self.subTest(rotulo), self.assertRaises(sa.Falta) as caught:
                    chamada()
                self.assertIn(esperado, str(caught.exception))
            self.assertEqual(sorted(p.name for p in raiz.iterdir()), ["a.h", "pasta"])  # nothing was written next to what it read


def theme_blocks_read_apart(texto: str) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """The colours of the two themes and the two font stacks of the lab page, read line by line with no regular expression: what tokens( ) is held against."""
    cores: dict[str, dict[str, str]] = {"claro": {}, "escuro": {}}
    familias: dict[str, str] = {}
    tema = ""
    for linha in texto.splitlines():
        if linha.startswith('[data-theme="claro"]'):
            tema = "claro"
        elif linha.startswith('[data-theme="escuro"]'):
            tema = "escuro"
        elif linha.startswith("}"):
            tema = ""
        elif linha.strip().startswith("--") and ":" in linha:
            nome, resto = linha.strip()[2:].split(":", 1)
            valor = resto.split(";")[0].strip()
            if nome in ("font-texto", "font-mono"):
                familias[nome[5:]] = valor
            elif tema and valor.startswith("#"):
                cores[tema][nome] = valor
    return cores, familias


class TokensTests(unittest.TestCase):
    def scratch(self, tmp: str, texto: str) -> sa.Fonte:
        destino = Path(tmp) / LAB_INDEX
        destino.parent.mkdir(parents=True)
        destino.write_text(texto, encoding="utf-8")
        return sa.Fonte(tmp)

    def test_the_two_themes_and_the_two_families_of_the_lab_page(self) -> None:
        cores, familias = sa.tokens(sa.Fonte(ROOT), LAB_INDEX)
        esperado_cores, esperado_familias = theme_blocks_read_apart((ROOT / LAB_INDEX).read_text(encoding="utf-8"))
        self.assertEqual(set(cores), set(TEMAS))
        self.assertGreaterEqual(len(esperado_cores["claro"]), 15)  # the other reading looked at something
        self.assertEqual(cores, esperado_cores)
        self.assertEqual(set(cores["claro"]), set(cores["escuro"]))
        self.assertNotEqual(cores["claro"], cores["escuro"])
        self.assertEqual(set(familias), {"texto", "mono"})
        self.assertEqual(familias, esperado_familias)

    def test_a_copy_without_a_theme_is_refused_naming_the_file_and_the_pattern(self) -> None:
        original = (ROOT / LAB_INDEX).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(sa.tokens(self.scratch(tmp, original), LAB_INDEX), sa.tokens(sa.Fonte(ROOT), LAB_INDEX))  # control: an untouched copy reads the same
        for tema in TEMAS:
            sem_o_bloco = re.sub(rf'^(?::root,\s*)?\[data-theme="{tema}"\] \{{[^}}]*\}}\n', "", original, flags=re.M)
            self.assertNotEqual(sem_o_bloco, original, tema)
            with self.subTest(tema=tema), tempfile.TemporaryDirectory() as tmp:
                fonte = self.scratch(tmp, sem_o_bloco)
                with self.assertRaises(sa.Falta) as caught:
                    sa.tokens(fonte, LAB_INDEX)
                padrao = next(p for _, p in fonte.padroes if tema in p)
                self.assertIn(padrao, str(caught.exception))
                self.assertIn(LAB_INDEX, str(caught.exception))

    def test_every_pattern_it_reads_with_is_held_to_the_same_control(self) -> None:
        fonte = sa.Fonte(ROOT)
        sa.tokens(fonte, LAB_INDEX)
        padroes = [p for _, p in fonte.padroes]
        self.assertEqual(len(padroes), 4)  # the two themes' blocks and the two font stacks
        original = (ROOT / LAB_INDEX).read_text(encoding="utf-8")
        for padrao in padroes:
            estragado = re.sub(padrao, lambda m: "§" + m.group(0)[1:], original, flags=sa.FLAGS_PADRAO)  # the first character of each match, gone
            self.assertNotEqual(estragado, original, padrao)
            with self.subTest(padrao=padrao), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(sa.Falta) as caught:
                    sa.tokens(self.scratch(tmp, estragado), LAB_INDEX)
                self.assertIn(padrao, str(caught.exception))
                self.assertIn(LAB_INDEX, str(caught.exception))


class EstiloTests(unittest.TestCase):
    def usadas(self) -> set[str]:
        return set(re.findall(r"\.(dg-[\w-]+)", sa.REGRAS_DG))

    def test_the_rules_with_made_up_tokens_match_the_simut(self) -> None:
        # No colour at all: each token is a marker, so the check is of the substitution and of the rules, which are the simut's own.
        cores = {nome: f"cor-{nome}" for nome in NOMES_DE_COR}
        familias = {nome: f"familia-{nome}" for nome in NOMES_DE_FAMILIA}
        self.assertEqual(sa.estilo(sa.REGRAS_DG, cores, familias, self.usadas()), "".join(GOLDEN_ESTILO))
        self.assertEqual(sa.estilo(sa.REGRAS_DG, cores, familias, {"dg-t", "dg-fio"}), "".join(GOLDEN_ESTILO_PARCIAL))  # only what the drawing uses

    def test_nothing_is_left_of_var_and_each_theme_has_its_own_values(self) -> None:
        cores, familias = sa.tokens(sa.Fonte(ROOT), LAB_INDEX)
        self.assertIn("var(", sa.REGRAS_DG)  # control: the rules do ask for tokens
        css = {tema: sa.estilo(sa.REGRAS_DG, cores[tema], familias, self.usadas()) for tema in TEMAS}
        for tema, outro in (("claro", "escuro"), ("escuro", "claro")):
            with self.subTest(tema=tema):
                self.assertNotIn("var(", css[tema])
                self.assertIn(cores[tema]["tinta"], css[tema])
                self.assertNotIn(cores[outro]["tinta"], css[tema])
                self.assertIn(f"stroke:{cores[tema]['linha']}", css[tema])  # the frame of the file, which no rule of the manual's CSS has
                self.assertIn(familias["texto"], css[tema])

    def test_a_token_the_rules_ask_for_and_the_theme_lacks_is_refused(self) -> None:
        cores, familias = sa.tokens(sa.Fonte(ROOT), LAB_INDEX)
        claro = cores["claro"]
        sem_acento = {k: v for k, v in claro.items() if k != "acento"}
        sem_linha = {k: v for k, v in claro.items() if k != "linha"}
        sem_mono = {k: v for k, v in familias.items() if k != "mono"}
        self.assertTrue(sa.estilo(sa.REGRAS_DG, claro, familias, self.usadas()))  # control: with everything it draws
        for descr, args, esperado in (
            ("a colour", (sem_acento, familias), "--acento"),
            ("the frame's line", (sem_linha, familias), "--linha"),
            ("a font", (claro, sem_mono), "--font-mono"),
        ):
            with self.subTest(descr), self.assertRaises(sa.Falta) as caught:
                sa.estilo(sa.REGRAS_DG, args[0], args[1], self.usadas())
            self.assertIn(esperado, str(caught.exception))


def top_level_imports(source: str) -> set[str]:
    nomes: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            nomes.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            nomes.add(node.module.split(".")[0])
    return nomes


HEX_COLOUR = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9A-Za-z_])")  # #rrggbb or #rgb; not the #define of a comment nor the #id of a url( )


def unannotated(source: str) -> list[str]:
    achados: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            parametros = [*a.posonlyargs, *a.args, *a.kwonlyargs, *(x for x in (a.vararg, a.kwarg) if x)]
            if node.returns is None or any(p.annotation is None for p in parametros if p.arg not in ("self", "cls")):
                achados.append(f"{node.name} (line {node.lineno})")
    return achados


class SourceTests(unittest.TestCase):
    """Properties of the module's text, each with a control that shows the check finds what it looks for."""

    def test_imports_nothing_but_the_standard_library(self) -> None:
        self.assertEqual(top_level_imports("import yaml\nfrom numpy.linalg import x\nimport os.path\nfrom . import y\n"), {"yaml", "numpy", "os"})  # control
        self.assertEqual({"yaml", "numpy"} - sys.stdlib_module_names, {"yaml", "numpy"})
        usados = top_level_imports(MODULE.read_text(encoding="utf-8"))
        self.assertTrue(usados)  # it looked at something
        self.assertEqual(usados - sys.stdlib_module_names, set())

    def test_no_literal_colour_in_the_source(self) -> None:
        h = "#"  # the samples are put together so that this file has no literal colour either
        for amostra in (f'x = "{h}1f6355"', f"fill: {h}abc;", f"'{h}FFF'", f"stroke:{h}00ff00;"):  # control: the check finds what it looks for
            self.assertTrue(HEX_COLOUR.search(amostra), amostra)
        for amostra in ("#define N 12", "# comment", 'url(#99-ponta)', "# [0-9a-f]{6}", "#[0-9a-f]{6}"):
            self.assertIsNone(HEX_COLOUR.search(amostra), amostra)
        fonte = MODULE.read_text(encoding="utf-8")
        self.assertEqual(HEX_COLOUR.findall(fonte), [])

    def test_every_function_is_annotated(self) -> None:
        self.assertEqual(unannotated("def f(a, b: int) -> None: pass\nclass C:\n    def g(self, x): return x\n"), ["f (line 1)", "g (line 3)"])  # control
        self.assertEqual(unannotated("class C:\n    def g(self, x: int, *a: int, **k: int) -> int: return x\n"), [])
        self.assertEqual(unannotated(MODULE.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
