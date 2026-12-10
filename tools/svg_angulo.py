"""Draws the SDK's diagrams as SVG: the builder, with the Ângulo's rules built into it. It has no generator of its own; the figures are drawn by the code that calls it.

This is a subset of the builder of the open-source simut (https://github.com/angeloINTJ/simut), copied from its commit
7a178d9a5cda57265399a81a9de82ee3b0db661b (the output of `git rev-parse HEAD` there on 2026-12-10) and adapted. Where each part comes from (file and name, no line numbers):

  tools/manual_diagramas.py   Falta; Fonte (without secao, flags and exigir_flag, which read the PlatformIO build profiles); n; the advance widths (_EM, LARGURA_MONO,
                              LARGURA_OUTROS) and largura_texto; quebrar; Svg; caixa_de_texto; Cx and bloco; mono and rotulo; Sequencia; primeira_diferenca
  tools/readme_diagram.py     runs_de, largura_runs, juntar, palavras_de and quebrar_runs; the render of SvgReadme (the file: size, <title>, <style> and frame);
                              tokens; estilo
  tools/build_manual.py       the CSS rules of the dg-* classes (the `svg.dg` rules of its CSS block), here REGRAS_DG

License: the simut's, MIT, by the same author as this repository (see LICENSE).

What changed in the adaptation (the output of the builder did not: tools/test_svg_angulo.py holds the simut's own bytes for the same calls):
  * tokens( ) reads the colours and the font stacks from the file it is given, in the Fonte it is given, and not from the docs/assets/angulo.css that the simut has and this
    repository does not: here, the generated block of tokens of lab/web/index.html. A pattern that does not match raises Falta naming the file and the pattern.
  * REGRAS_DG is the text of the simut's CSS rules; estilo( ) takes it as its first argument, as the simut passes its whole CSS. Its Falta says what the tokens lack
    (the simut's names the angulo.css it reads).
  * The module is typed (every function is annotated; mypy with --disallow-untyped-defs and --python-version 3.10 is clean) and has no literal colour: the colours
    come from the tokens at run time. The renames are only the ones the lint gate asks for (a variable `l` is now `linha`); zip( ) says strict=False in primeira_diferenca.
  * caixa_de_texto( ) with no top (y) and no `centro` raises ValueError naming the figure; the simut's did a subtraction on None and raised TypeError.
  * Left out: everything that is about the simut's firmware and manual (the sources readers, the numbers, the figures, the checks of the committed files, the
    command line), and the module-level `sys.dont_write_bytecode = True`, which is a side effect on whoever imports it.

The builder's rules, all inherited:
  * the drawing is on a 4 px grid (GRADE): every coordinate and size is a multiple of it; a corner radius is 0, 6 or 12;
  * text is 13 px (TAM), in the reader's own font, so its width varies from machine to machine: the lines are broken by a width estimate that errs on the wide side
    (the advance widths of DejaVu Sans), and the builder refuses a text that overlaps another, crosses the edge of a box or leaves the canvas;
  * the same calls give the same bytes: the attributes of every element are written in a fixed order and the numbers by n( );
  * the SVG names classes (dg-*) and never a colour. A file shown by <img> cannot see the page's CSS, so it carries one <style> with the rules it uses and the values
    of its theme written in (estilo( ), then SvgReadme.render( )): one file for each theme.
"""

from __future__ import annotations

import functools
import html
import math
import pathlib
import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from typing import Any, NamedTuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
LARGURA = 720                        # the canvas width of Svg: the simut's manual shows its figures at 720 px
LARGURA_README = 832                 # SvgReadme's: the simut measured GitHub's README column at 838 px (2026-11-07, Chrome, signed out; not measured again here)
GRADE = 4                            # every coordinate and size is a multiple of it (Ângulo, rule 5)
TAM = 13                             # the size of every text, notes included: 13 px is the smallest style of the Ângulo's type scale
FLAGS_PADRAO = re.M                  # the flags of every pattern the sources are read with; a test mangles the matches with the same ones

Runs = list[tuple[str, str]]         # [(class, text)]: the class '' is plain text, 'dg-m' the code's font
Conteudo = str | Runs


class Falta(Exception):
    """The builder cannot draw from these sources: a file cannot be read, or a pattern it reads a value with is not where it was said to be.
    The message names the file and the pattern."""


# ---- the readers ---------------------------------------------------------------------------------------------------------------------------------------------
class Fonte:
    """The files the values are read from, under `raiz`. Every pattern a value is read with is recorded in `padroes` and every file in `lidos`: a test copies those
    files into a scratch tree and mangles each pattern's matches there, so a reader added later is held to the same control without being listed anywhere."""

    def __init__(self, raiz: str | pathlib.Path = ROOT) -> None:
        self.raiz = pathlib.Path(raiz)
        self._texto: dict[str, str] = {}
        self.lidos: list[str] = []
        self.padroes: list[tuple[str, str]] = []
        self.listados: list[tuple[str, str]] = []

    def ler(self, rel: str) -> str:
        if rel not in self._texto:
            try:
                self._texto[rel] = (self.raiz / rel).read_bytes().decode('utf-8')
            except (OSError, UnicodeDecodeError) as e:
                raise Falta(f'{rel}: cannot be read ({e}); the diagrams read their numbers from it') from None
            self.lidos.append(rel)
        return self._texto[rel]

    def achar(self, rel: str, padrao: str, texto: str | None = None) -> re.Match[str]:
        """The match of `padrao` in the file (or in `texto`, a part of it), or Falta naming both."""
        t = self.ler(rel) if texto is None else texto
        if (rel, padrao) not in self.padroes:
            self.padroes.append((rel, padrao))
        m = re.search(padrao, t, FLAGS_PADRAO)
        if m is None:
            raise Falta(f'{rel}: the pattern {padrao} was not found; the diagrams read their numbers there, so the code and the diagrams have to be looked at together')
        return m

    def listar(self, rel: str, glob: str) -> list[str]:
        """The names of the files of the folder `rel` that match `glob`, sorted; Falta when there is none: the diagrams name what the folder holds. A test copies those
        folders (Fonte.listados) into a scratch tree, as it copies the files read (Fonte.lidos)."""
        if (rel, glob) not in self.listados:
            self.listados.append((rel, glob))
        try:
            nomes = sorted(p.name for p in (self.raiz / rel).glob(glob) if p.is_file())
        except OSError as e:
            raise Falta(f'{rel}: cannot be listed ({e}); the diagrams name the files it holds') from None
        if not nomes:
            raise Falta(f'{rel}: no file matches {glob}; the diagrams name the files it holds')
        return nomes

    def define(self, rel: str, nome: str) -> int:
        """The number of `#define NOME n` in the file."""
        return int(self.achar(rel, rf'^#define\s+{nome}\s+(\d+)\b').group(1))

    def exigir(self, rel: str, padrao: str, porque: str, texto: str | None = None) -> None:
        """Falta unless the file (or `texto`, a part of it) still matches `padrao`: a premise the figure rests on, with `porque` in the message to say which (achar( )'s message
        names only the pattern)."""
        if (rel, padrao) not in self.padroes:
            self.padroes.append((rel, padrao))
        if re.search(padrao, self.ler(rel) if texto is None else texto, FLAGS_PADRAO) is None:
            raise Falta(f'{rel}: no longer matches the pattern {padrao}, and {porque}')


# ---- the SVG builder -----------------------------------------------------------------------------------------------------------------------------------------
def n(v: int | float) -> str:
    """A number as the SVG writes it: whole numbers without ".0", the rest with at most two decimals and no trailing zero."""
    if isinstance(v, float):
        if v == int(v):
            return str(int(v))
        return f'{v:.2f}'.rstrip('0').rstrip('.')
    return str(v)


# Advance widths, in em, of DejaVu Sans, which is about as wide as a system-ui face gets: a line that fits with these fits in Segoe UI, Roboto, Helvetica and Arial.
_EM: dict[str, float] = {}
for _letras, _largura in (
        ('  ', .32), ('ijl', .28), ("'|", .30), ('.,:;!', .34), ('()[]{}/\\-', .39), ('ft', .39), ('r', .41), ('s', .52), ('c', .55), ('k', .59), ('vxyz', .59),
        ('aeopbdqghnu', .63), ('m', .97), ('w', .82), ('0123456789', .64),
        ('IJ', .30), ('L', .56), ('F', .58), ('E', .63), ('P', .60), ('T', .61), ('Y', .61), ('S', .63), ('B', .69), ('K', .66), ('R', .70), ('AVXZ', .69), ('C', .70),
        ('DNUH', .75), ('GOQ', .79), ('M', .86), ('W', .99),
        ('+=<>~', .84), ('%', .95), ('&', .78), ('*', .50), ('_', .50), ('·', .32), ('–', .50), ('−', .84), ('—', 1.0), ('Ω', .76), ('²', .40), ('×', .84), ('°', .50),
        ('→', .84), ('≥', .84), ('µ', .64), ('#', .84), ('@', 1.0), ('?', .53), ('"', .46), ('$', .64)):
    for _c in _letras:
        _EM[_c] = _largura
LARGURA_MONO = .62       # DejaVu Sans Mono's .602 and a margin
LARGURA_OUTROS = .65     # a character the table does not know (an accented letter is its base letter)


def largura_texto(s: str, tam: int = 13, mono: bool = False) -> int:
    """A conservative width, in px, of `s` set at `tam` px: the text is drawn in the reader's font, so the width varies from machine to machine."""
    if mono:
        return math.ceil(len(s) * LARGURA_MONO * tam)
    return math.ceil(sum(_EM.get(unicodedata.normalize('NFD', c)[0], LARGURA_OUTROS) for c in s) * tam)


def quebrar(texto: str, largura: int, tam: int = 13, mono: bool = False) -> list[str]:
    """`texto` broken at spaces into lines that fit in `largura` px by largura_texto( ). A word wider than a line is an error: breaking inside it, or letting it out of its
    box, would hide a layout that does not fit. A no-break space (U+00A0, as in "3,3 V") keeps its two words on one line."""
    linhas: list[str] = []
    atual = ''
    for palavra in texto.split(' '):
        if not palavra:
            continue
        if largura_texto(palavra, tam, mono) > largura:
            raise ValueError(f'the word {palavra!r} is wider than the {largura} px of its line')
        tentativa = f'{atual} {palavra}' if atual else palavra
        if atual and largura_texto(tentativa, tam, mono) > largura:
            linhas.append(atual)
            atual = palavra
        else:
            atual = tentativa
    if atual:
        linhas.append(atual)
    return linhas


class Svg:
    """One diagram's SVG, built from shapes on a 4 px grid. The attributes of every element are written in a fixed order and the numbers by n( ), so the same calls give the
    same bytes. Boxes are drawn inside their coordinates (a 1 px line at x + .5, so that it is a whole pixel at its width). Text is placed by its baseline; the builder keeps the
    estimated box of every text and refuses one that overlaps another, leaves the canvas or sits off the grid, and one that crosses the edge of a box (a text is wholly inside a
    box or wholly outside it: a box's line through a glyph is what the simut's review of 2026-11-06 saw at 2,5x in its figure 16-transicao)."""

    largura = LARGURA     # the canvas width; SvgReadme draws at the README's own

    def __init__(self, slug: str, altura: int | None = None) -> None:
        """`altura` is the canvas height, or None to let the drawing say: the height is then its lowest point and 16 px (a flow is laid out from the top, and its height is
        what its boxes add up to)."""
        if altura is not None and altura % GRADE:
            raise ValueError(f'{slug}: the height {altura} is off the {GRADE} px grid')
        self.slug, self._altura, self.fundo = slug, altura, 0
        self.corpo: list[str] = []
        self.textos: list[tuple[tuple[float, float, float, float], str]] = []
        self.pontas: set[str] = set()
        self.caixas: list[tuple[int, int, int, int, bool]] = []

    @property
    def altura(self) -> int:
        return self._altura if self._altura is not None else -(-(self.fundo + 16) // GRADE) * GRADE

    def _abaixo(self, y: int) -> None:
        self.fundo = max(self.fundo, y)

    def _corta(self, rotulo: str, t: tuple[float, float, float, float], b: tuple[int, int, int, int], depois: Sequence[tuple[int, int, int, int, bool]] | None) -> None:
        """Refuse the text `rotulo`, whose estimated box is t = (x0, y0, x1, y1), when it crosses the edge of the box b = (x0, y0, x1, y1): it overlaps it and is not wholly inside it.
        `depois` are the boxes drawn after b (None when the box is the one being drawn, and the text is already there): a text wholly inside one of them that is filled sits on it, and the edge
        of b under that box is not seen through it (the USB connector of a pin map, drawn over the edge of the board)."""
        dentro = t[0] >= b[0] and t[1] >= b[1] and t[2] <= b[2] and t[3] <= b[3]
        coberto = any(c[4] and t[0] >= c[0] and t[1] >= c[1] and t[2] <= c[2] and t[3] <= c[3] for c in depois or ())
        if not dentro and not coberto and min(t[2], b[2]) - max(t[0], b[0]) > 1 and min(t[3], b[3]) - max(t[1], b[1]) > 1:
            raise ValueError(f'{self.slug}: the text {rotulo!r} (about x={n(t[0])} to {n(t[2])}, y={n(t[1])} to {n(t[3])}) crosses the edge of the box at x={b[0]} to {b[2]}, y={b[1]} to {b[3]}')

    def _grade(self, *valores: int) -> None:
        for v in valores:
            if v % GRADE:
                raise ValueError(f'{self.slug}: {v} is off the {GRADE} px grid')

    def caixa(self, x: int, y: int, w: int, h: int, cls: str = 'dg-caixa', raio: int = 6, traco: int = 1) -> None:
        """A box of w x h with its corner at (x, y); `raio` is 6 (a small box), 12 (a container) or 0; `traco` is the width of its line, drawn inside the box."""
        self._grade(x, y, w, h)
        if raio not in (0, 6, 12):
            raise ValueError(f'{self.slug}: a corner radius of {raio}: the Ângulo has 6 and 12')
        d = traco / 2
        for (tx0, ty0, tx1, ty1), rot in self.textos:
            self._corta(rot, (tx0, ty0, tx1, ty1), (x, y, x + w, y + h), None)
        self.caixas.append((x, y, x + w, y + h, cls != 'dg-caixa-apagada'))
        self._abaixo(y + h)
        self.corpo.append(f'<rect class="{cls}" x="{n(x + d)}" y="{n(y + d)}" width="{n(w - traco)}" height="{n(h - traco)}" rx="{raio}"/>')

    def texto(self, x: int, y: int, conteudo: Conteudo, cls: str = 'dg-t', ancora: str = 'start') -> None:
        """A text with its baseline at y. `conteudo` is a string or a list of (class, string) runs, the class '' for plain text: the runs are how a GP name goes in the
        code's font in the middle of a sentence. The size is 13 px for both classes (TAM): dg-t is the text, dg-n the note."""
        self._grade(x, y)
        runs = [('', conteudo)] if isinstance(conteudo, str) else conteudo
        classes = cls.split()
        tam = TAM
        w = sum(largura_texto(s, tam, 'dg-m' in classes or 'dg-m' in c.split()) for c, s in runs)
        x0 = x if ancora == 'start' else x - w if ancora == 'end' else x - w / 2
        caixa = (x0, y - tam + 2, x0 + w, y + 4)
        rotulo = ''.join(s for _, s in runs)
        self._abaixo(caixa[3])
        if caixa[0] < 4 or caixa[2] > self.largura - 4 or caixa[1] < 0 or (self._altura is not None and caixa[3] > self._altura):
            raise ValueError(f'{self.slug}: the text {rotulo!r} (about {w} px wide, from x={n(x0)}) leaves the canvas')
        for outra, rot in self.textos:
            if min(caixa[2], outra[2]) - max(caixa[0], outra[0]) > 1 and min(caixa[3], outra[3]) - max(caixa[1], outra[1]) > 1:
                raise ValueError(f'{self.slug}: the text {rotulo!r} overlaps {rot!r}')
        for k, b in enumerate(self.caixas):
            self._corta(rotulo, caixa, b[:4], self.caixas[k + 1:])
        self.textos.append((caixa, rotulo))
        corpo = ''.join(html.escape(s, quote=False) if not c else f'<tspan class="{c}">{html.escape(s, quote=False)}</tspan>' for c, s in runs)
        a = '' if ancora == 'start' else f' text-anchor="{ancora}"'
        self.corpo.append(f'<text class="{cls}" x="{x}" y="{y}"{a}>{corpo}</text>')

    def linha(self, pontos: Sequence[tuple[int, int]], cls: str = 'dg-fio') -> None:
        self._grade(*[v for p in pontos for v in p])
        self._abaixo(max(y for _, y in pontos))
        self.corpo.append(f'<polyline class="{cls}" points="{" ".join(f"{x},{y}" for x, y in pontos)}"/>')

    def seta(self, pontos: Sequence[tuple[int, int]], cls: str = 'dg-fio', ponta: str = 'dg-ponta') -> None:
        """A line whose last point is an arrowhead's tip."""
        self._grade(*[v for p in pontos for v in p])
        self._abaixo(max(y for _, y in pontos))
        self.pontas.add(ponta)
        self.corpo.append(f'<polyline class="{cls}" points="{" ".join(f"{x},{y}" for x, y in pontos)}" marker-end="url(#{self.slug}-{ponta[3:]})"/>')

    def no(self, x: int, y: int, cls: str = 'dg-no', raio: int = 4) -> None:
        """A junction or a terminal: a dot of 8 px, or of 16 (a marked event)."""
        self._grade(x, y)
        if raio not in (4, 8):
            raise ValueError(f'{self.slug}: a dot of radius {raio}: the figures have 4 and 8')
        self._abaixo(y + raio)
        self.corpo.append(f'<circle class="{cls}" cx="{x}" cy="{y}" r="{raio}"/>')

    def render(self) -> str:
        partes = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.largura} {self.altura}" role="img" class="dg">']
        if self.pontas:
            partes.append('<defs>')
            for ponta in sorted(self.pontas):
                partes.append(f'<marker id="{self.slug}-{ponta[3:]}" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" '
                              f'orient="auto"><path class="{ponta}" d="M0 0L8 4L0 8z"/></marker>')
            partes.append('</defs>')
        partes += self.corpo
        partes.append('</svg>')
        return '\n'.join(partes) + '\n'


# ---- runs of text, and the file a README shows ---------------------------------------------------------------------------------------------------------------
def runs_de(texto: str, cls: str = '') -> Runs:
    """[(class, text)] of a text in which `code` marks what is set in the code's font."""
    partes = texto.split('`')
    if len(partes) % 2 == 0:
        raise ValueError(f'unbalanced backticks in {texto!r}')
    return [(('dg-m' if k % 2 else cls), p) for k, p in enumerate(partes) if p]


_largura_cacheada = functools.lru_cache(maxsize=None)(largura_texto)    # a pure function of its text; a search that asks it the same words hundreds of times does not repeat the sum


def largura_runs(runs: Sequence[tuple[str, str]]) -> int:
    """The width Svg.texto( ) estimates for these runs, run by run as it does."""
    return sum(_largura_cacheada(s, TAM, 'dg-m' in c.split()) for c, s in runs)


def juntar(runs: Sequence[tuple[str, str]]) -> Runs:
    """Adjacent runs of one class merged, so a line is written as few <tspan> as it needs."""
    saida: Runs = []
    for c, s in runs:
        if saida and saida[-1][0] == c:
            saida[-1] = (c, saida[-1][1] + s)
        else:
            saida.append((c, s))
    return saida


def palavras_de(runs: Sequence[tuple[str, str]]) -> list[Runs]:
    """The words of `runs`, each a list of (class, text): a plain run breaks at its spaces, a run in the code's font never does (`loop( )` has a space of the house style
    inside it), and what touches with no space between (the parenthesis before `TouchPriority`, the full stop after `loop( )`) is one word."""
    palavras: list[Runs] = []
    colar = False         # colar: the next piece joins the last word
    for c, s in runs:
        pedacos = [s] if 'dg-m' in c.split() else s.split(' ')
        for k, p in enumerate(pedacos):
            if k > 0:
                colar = False
            if p:
                if colar and palavras:
                    palavras[-1].append((c, p))
                else:
                    palavras.append([(c, p)])
                colar = True
        if 'dg-m' not in c.split() and s.endswith(' '):
            colar = False
    return palavras


def quebrar_runs(runs: Sequence[tuple[str, str]], largura: int) -> list[Runs]:
    """`runs` broken into lines that fit in `largura` px by the builder's estimate (palavras_de( ) says what may not be broken). A word wider than the line is an error,
    as in quebrar( ): breaking inside it, or letting it out of its box, would hide a layout that does not fit."""
    linhas: list[Runs] = []
    atual: Runs = []
    for palavra in palavras_de(runs):
        if largura_runs(juntar(palavra)) > largura:
            raise ValueError(f'the word {"".join(s for _, s in palavra)!r} is wider than the {largura} px of its line')
        tentativa = atual + ([('', ' ')] if atual else []) + palavra
        if atual and largura_runs(juntar(tentativa)) > largura:
            linhas.append(juntar(atual))
            atual = list(palavra)
        else:
            atual = tentativa
    if atual:
        linhas.append(juntar(atual))
    return linhas


class SvgReadme(Svg):
    """The builder at the README's width. The file is shown by an <img>: it carries its size, a <title> and the rules of the classes it uses."""

    largura = LARGURA_README

    def render(self, titulo: str = '', estilo: str = '') -> str:
        """The file: its size, a <title>, the <style>, and a frame under the drawing (a surface, a 1 px line, the card's corner). With its own background the file reads
        wherever it is opened alone (the raw file, a reader that ignores <picture>), and every text sits on a background of the Ângulo's table of combinations, not on the page's."""
        partes = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.largura}" height="{self.altura}" viewBox="0 0 {self.largura} {self.altura}" role="img" class="dg">',
                  f'<title>{html.escape(titulo, quote=False)}</title>', f'<style>{estilo}</style>',
                  f'<rect class="dg-quadro" x=".5" y=".5" width="{self.largura - 1}" height="{self.altura - 1}" rx="12"/>']
        if self.pontas:
            partes.append('<defs>')
            for ponta in sorted(self.pontas):
                partes.append(f'<marker id="{self.slug}-{ponta[3:]}" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" '
                              f'orient="auto"><path class="{ponta}" d="M0 0L8 4L0 8z"/></marker>')
            partes.append('</defs>')
        partes += self.corpo
        partes.append('</svg>')
        return '\n'.join(partes) + '\n'


# ---- boxes of text, labels and the sequence -------------------------------------------------------------------------------------------------------------------
def caixa_de_texto(s: Svg, x: int, y: int | None, w: int, itens: Sequence[tuple[Conteudo, str]], cls: str = 'dg-caixa', raio: int = 6,
                   centro: int | None = None, altura: int | None = None) -> tuple[int, int]:
    """A box at x, `w` wide, whose text is broken to fit inside 12 px of margin on each side: `itens` is [(text, class)], each text broken by quebrar( ). The height is the
    lines' (8 px, 16 px a line, 8 px), or `altura` when that is more (two boxes side by side keep one height). `y` is the top, or None with `centro` the height the box is centred
    on. Returns (y, height)."""
    linhas: list[tuple[Conteudo, str]] = []
    for texto, c in itens:
        tam = TAM
        if isinstance(texto, str):
            linhas += [(linha, c) for linha in quebrar(texto, w - 24, tam, 'dg-m' in c.split())]
        else:                       # runs, in one line: the code's font for a command in the middle of a sentence
            if sum(largura_texto(tx, tam, 'dg-m' in cr.split() or 'dg-m' in c.split()) for cr, tx in texto) > w - 24:
                raise ValueError(f'{s.slug}: the line {"".join(tx for _, tx in texto)!r} does not fit in a box of {w} px')
            linhas.append((texto, c))
    h = max(16 + 16 * len(linhas), altura or 0)
    if y is None:
        if centro is None:
            raise ValueError(f'{s.slug}: a box with no top (y) needs `centro`, the height it is centred on')
        y = centro - h // 2
    s.caixa(x, y, w, h, cls, raio)
    for k, (linha, c) in enumerate(linhas):
        s.texto(x + 12, y + 20 + 16 * k, linha, c)
    return y, h


class Cx(NamedTuple):
    """A box drawn: its corner and size, and the points on its sides where a wire meets it (the middle of the side, which is on the grid when the width is a multiple of 8 and
    the height is 16 + 16 lines)."""
    x: int
    y: int
    w: int
    h: int

    def esq(self, dy: int = 0) -> tuple[int, int]:
        return (self.x, self.y + self.h // 2 + dy)

    def dir(self, dy: int = 0) -> tuple[int, int]:
        return (self.x + self.w, self.y + self.h // 2 + dy)

    def topo(self, dx: int = 0) -> tuple[int, int]:
        return (self.x + self.w // 2 + dx, self.y)

    def base(self, dx: int = 0) -> tuple[int, int]:
        return (self.x + self.w // 2 + dx, self.y + self.h)


def bloco(s: Svg, x: int, y: int | None, w: int, itens: Sequence[tuple[Conteudo, str]], cls: str = 'dg-caixa', raio: int = 6,
          centro: int | None = None, altura: int | None = None) -> Cx:
    """caixa_de_texto( ) that returns the box as a Cx."""
    y, h = caixa_de_texto(s, x, y, w, itens, cls, raio, centro, altura)
    return Cx(x, y, w, h)


def mono(*partes: str) -> Runs:
    """The runs of a line that is all code: a topic, a header, a payload."""
    return [('dg-m', ''.join(partes))]


def rotulo(s: Svg, x: int, y: int, itens: Sequence[Conteudo], limite: int, cls: str = 'dg-n') -> None:
    """The lines of a label, 16 px apart from the baseline y, in 13 px (`cls`, dg-n and a colour class if it has one): each is a string or a list of (class, text) runs. A line that would
    reach `limite` (the next line of the drawing: a lifeline, a box) is an error, as the builder's own guard is for a text that overlaps another."""
    for k, item in enumerate(itens):
        runs = [('', item)] if isinstance(item, str) else item
        w = sum(largura_texto(t, TAM, c == 'dg-m') for c, t in runs)
        if x + w > limite:
            raise ValueError(f'{s.slug}: the line {"".join(t for _, t in runs)!r} is about {w} px wide from x={x}, past {limite}')
        s.texto(x, y + 16 * k, runs, cls)


class Sequencia:
    """A sequence between the client, at the left, and the device, at the right, as the simut's figures of the API chapter draw it: a header and a thin line down from each, and the rows in
    the order they happen. A request is a solid arrow to the device and an answer a dashed one back, each with its label above (13 px: the lines are strings or runs, the first usually in
    the code's font); a step is an accent square on the client's line; a note is a box beside a line, the client's to its right and the device's to its left. The rows are kept and drawn at the
    end, when the lines' length is known, so that the lines go under everything."""
    X_C, X_A = 92, 612

    def __init__(self, s: Svg, cliente: str, aparelho: str) -> None:
        self.s, self.cliente, self.aparelho = s, cliente, aparelho
        self.linhas: list[tuple[str, Any, int | None, int, int]] = []     # (kind, its data, the step's number, y, y of the arrow); the data is the labels, or a note's (side, text, width)
        self.y = 64                                       # the rows start 16 px under the headers (a header is 32 px, from y=16)

    def _mensagem(self, tipo: str, itens: Sequence[Conteudo], numero: int | None) -> None:
        y_seta = self.y + 16 * len(itens) + 8             # the labels' lines, then the arrow 12 px under the last baseline, then 12 px to the next row
        self.linhas.append((tipo, itens, numero, self.y, y_seta))
        self.y = y_seta + 12

    def pedido(self, itens: Sequence[Conteudo], numero: int | None = None) -> None:
        self._mensagem('pedido', itens, numero)

    def resposta(self, itens: Sequence[Conteudo], numero: int | None = None) -> None:
        self._mensagem('resposta', itens, numero)

    def nota(self, lado: str, texto: str, numero: int | None = None) -> None:
        w = -(-(largura_texto(texto, TAM) + 24) // 8) * 8
        self.linhas.append(('nota', (lado, texto, w), numero, self.y, self.y + 16))
        self.y += 44

    def _marca(self, y: int, numero: int) -> None:
        self.s.caixa(self.X_C - 8, y - 8, 16, 16, 'dg-caixa-acento', 6)
        self.s.texto(self.X_C, y + 4, str(numero), 'dg-n dg-b dg-sobre-acento', 'middle')

    def render(self) -> str:
        s = self.s
        cabecalho = bloco(s, self.X_C - 60, 16, 120, [(self.cliente, 'dg-t dg-b')])
        bloco(s, self.X_A - 80, 16, 160, [(self.aparelho, 'dg-t')])
        for x in (self.X_C, self.X_A):
            s.linha([(x, cabecalho.y + cabecalho.h), (x, self.y)], 'dg-fio-fino')
        for tipo, dados, numero, y, y_seta in self.linhas:
            if tipo == 'nota':
                lado, texto, w = dados
                bloco(s, self.X_C + 16 if lado == 'cliente' else self.X_A - 16 - w, y, w, [(texto, 'dg-n')], 'dg-caixa-2', 6)
                if numero:
                    self._marca(y_seta, numero)
                continue
            rotulo(s, self.X_C + 24, y + 12, dados, self.X_A - 8)
            ponta = self.X_C + (8 if numero else 0)
            if tipo == 'pedido':
                s.seta([(ponta, y_seta), (self.X_A, y_seta)], 'dg-fio', 'dg-ponta')
            else:
                s.seta([(self.X_A, y_seta), (ponta, y_seta)], 'dg-fio-tracejado', 'dg-ponta')
            if numero:
                self._marca(y_seta, numero)
        return s.render()


def primeira_diferenca(a: str, b: str) -> tuple[int, int]:
    """(line, column), from 1, of the first character where two texts differ."""
    i = next((k for k, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return a.count('\n', 0, i) + 1, i - (a.rfind('\n', 0, i) + 1) + 1


# ---- the style: the dg-* rules with the values of a theme written in ---------------------------------------------------------------------------------------
# The simut's CSS rules for the classes of its diagrams (the `svg.dg` rules of the CSS block of tools/build_manual.py), as they are there: every colour is a token.
REGRAS_DG = """\
svg.dg text{fill:var(--tinta);font-family:var(--font-texto)}
svg.dg .dg-t{font-size:13px}
svg.dg .dg-n{font-size:13px}
svg.dg .dg-m{font-family:var(--font-mono)}
svg.dg .dg-b{font-weight:600}
svg.dg .dg-c2{fill:var(--tinta-2)}
svg.dg .dg-sobre-acento{fill:var(--acento-tinta)}
svg.dg .dg-sobre-forte{fill:var(--superficie)}
svg.dg .dg-ok{fill:var(--positivo)}
svg.dg .dg-aviso{fill:var(--alerta)}
svg.dg .dg-perigo{fill:var(--perigo)}
svg.dg .dg-caixa,svg.dg .dg-caixa-2,svg.dg .dg-caixa-acento,svg.dg .dg-caixa-forte,svg.dg .dg-caixa-apagada,svg.dg .dg-caixa-ok,svg.dg .dg-caixa-aviso,svg.dg .dg-caixa-perigo{stroke-width:1;vector-effect:non-scaling-stroke}
svg.dg .dg-caixa{fill:var(--superficie);stroke:var(--linha-forte)}
svg.dg .dg-caixa-2{fill:var(--superficie-2);stroke:var(--linha-forte)}
svg.dg .dg-caixa-acento{fill:var(--acento);stroke:var(--acento-forte)}
svg.dg .dg-caixa-forte{fill:var(--tinta-2);stroke:var(--tinta-2)}
svg.dg .dg-caixa-apagada{fill:none;stroke:var(--linha-forte);stroke-dasharray:3 3}
svg.dg .dg-caixa-ok{fill:var(--positivo-suave);stroke:var(--positivo)}
svg.dg .dg-caixa-aviso{fill:var(--alerta-suave);stroke:var(--alerta)}
svg.dg .dg-caixa-perigo{fill:var(--perigo-suave);stroke:var(--perigo)}
svg.dg .dg-comp,svg.dg .dg-comp-acento{fill:var(--superficie);stroke-width:2}
svg.dg .dg-comp{stroke:var(--tinta-2)}
svg.dg .dg-comp-acento{stroke:var(--acento)}
svg.dg .dg-fio,svg.dg .dg-fio-acento,svg.dg .dg-fio-fino,svg.dg .dg-fio-tracejado{fill:none;stroke-linejoin:round}
svg.dg .dg-fio{stroke:var(--tinta-2);stroke-width:2}
svg.dg .dg-fio-acento{stroke:var(--acento);stroke-width:2}
svg.dg .dg-fio-fino{stroke:var(--linha-forte);stroke-width:1;vector-effect:non-scaling-stroke}
svg.dg .dg-fio-tracejado{stroke:var(--tinta-2);stroke-width:2;stroke-dasharray:6 4}
svg.dg .dg-fio-ok,svg.dg .dg-fio-perigo{fill:none;stroke-linejoin:round;stroke-width:2}
svg.dg .dg-fio-ok{stroke:var(--positivo)}
svg.dg .dg-fio-perigo{stroke:var(--perigo)}
svg.dg .dg-ponta-ok{fill:var(--positivo)}
svg.dg .dg-ponta-perigo{fill:var(--perigo)}
svg.dg .dg-no{fill:var(--tinta-2)}
svg.dg .dg-no-acento{fill:var(--acento)}
svg.dg .dg-no-ok{fill:var(--positivo)}
svg.dg .dg-no-perigo{fill:var(--perigo)}
svg.dg .dg-ponta{fill:var(--tinta-2)}
svg.dg .dg-ponta-acento{fill:var(--acento)}
"""


def tokens(fonte: Fonte, arquivo: str) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """{'claro': {name: value}, 'escuro': {...}} of the colours, and {'texto': stack, 'mono': stack} of the families, read from `arquivo` (under the root of `fonte`): a file with
    the generated block of tokens of the Ângulo, as lab/web/index.html has. A pattern that does not match is a Falta naming the file and the pattern."""
    blocos = {'claro': fonte.achar(arquivo, r'^:root,\s*\[data-theme="claro"\] \{([^}]*)\}').group(1),
              'escuro': fonte.achar(arquivo, r'^\[data-theme="escuro"\] \{([^}]*)\}').group(1)}
    cores = {tema: dict(re.findall(r'--([a-z0-9-]+):\s*(#[0-9a-f]{6});', bloco)) for tema, bloco in blocos.items()}
    familias = {nome: fonte.achar(arquivo, rf'^\s+--font-{nome}:\s+([^;]+);').group(1).strip() for nome in ('texto', 'mono')}
    return cores, familias


def estilo(css: str, cores: Mapping[str, str], familias: Mapping[str, str], usadas: Collection[str]) -> str:
    """The rules of `css` (REGRAS_DG) for the diagrams that the drawing uses (`usadas`, the dg-* classes it names), with the theme's values written in place of the tokens."""

    def valor(m: re.Match[str]) -> str:
        nome = m.group(1)
        if nome.startswith('font-'):
            if nome[5:] not in familias:
                raise Falta(f'the tokens do not define --{nome}, which the rules of the dg-* classes ask for')
            return familias[nome[5:]]
        if nome not in cores:
            raise Falta(f'the tokens do not define --{nome}, which the rules of the dg-* classes ask for')
        return cores[nome]

    regras: list[str] = []
    for seletores, corpo in re.findall(r'(svg\.dg[^{}]*)\{([^}]*)\}', css):
        manter: list[str] = []
        for sel in seletores.split(','):
            classes = re.findall(r'\.(dg-[\w-]+)', sel)
            if not classes or classes[-1] in usadas:
                manter.append(sel.strip())
        if not manter:
            continue
        regras.append(','.join(manter) + '{' + re.sub(r'var\(--([\w-]+)\)', valor, corpo) + '}')
    for nome in ('superficie', 'linha'):
        if nome not in cores:
            raise Falta(f'the tokens do not define --{nome}, which the frame of the file asks for')
    regras.append(f'svg.dg .dg-quadro{{fill:{cores["superficie"]};stroke:{cores["linha"]};stroke-width:1}}')   # the frame of a file: the surface and a 1 px line
    return ''.join(regras)
