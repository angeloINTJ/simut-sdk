#!/usr/bin/env python3
"""Documentation gate: docs index (Living/Snapshot), relative links and anchors, with --selftest.

The markdown files come from `git ls-files --cached --others --exclude-standard`, so ignored folders
(.venv, build) are out and a new file that is not committed yet is in.

Rules (each one has a mutant in --selftest that must produce exactly one finding; the exemptions
(code, external schemes, ignored files) have controls in the clean fixture, which must produce none):
  * every docs/**/*.md except docs/README.md is the target of a link in a table row of docs/README.md
    whose same line says Living or Snapshot (exact path match, not a substring);
  * every relative link, image, reference definition and HTML href/src points to something that exists
    and stays inside the repository; a #fragment must match a heading anchor (GitHub rules) or an
    explicit <a id|name="...">;
  * links inside fenced code blocks and inline code are examples, not links; external schemes
    (http, https, mailto and any other scheme) are not checked.

--selftest builds throwaway git repositories and runs the SAME check_repo() used on the real one.
Exit codes: 0 clean; 1 findings; 2 the gate could not look (git failed, no markdown, docs/README.md
missing, unreadable markdown).
"""

from __future__ import annotations

import argparse
import html
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
INDEX = "docs/README.md"
CLASSIFICATIONS = ("Living", "Snapshot")


class GateError(Exception):
    """The gate could not look: it exits with an error, never with a warning and code 0."""


@dataclass(frozen=True)
class Finding:
    path: str
    line: int  # 0 = the file as a whole
    rule: str
    message: str

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: [{self.rule}] {self.message}"


@dataclass(frozen=True)
class Link:
    line: int
    target: str
    kind: str  # inline | html | definition | reference


@dataclass
class Doc:
    path: str
    lines: list[str]
    links: list[Link]
    anchors: set[str]
    findings: list[Finding] = field(default_factory=list)  # found while parsing (malformed link, open fence)
    definitions: dict[str, str] = field(default_factory=dict)


# --- markdown parsing --------------------------------------------------------------------------

FENCE_RE = re.compile(r"^[ \t]*(?:>[ \t]*)*(`{3,}|~{3,})(.*)$")
CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
DEFINITION_RE = re.compile(
    r"""^ {0,3}\[(?!\^)([^\]\n]+)\]:[ \t]*(<[^>\n]*>|\S+)(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^)\n]*\)))?[ \t]*$"""
)
REFERENCE_LABEL_RE = re.compile(r"\[([^\[\]]*)\]")
# A tag name is followed by whitespace, "/" or ">": `<https://x/?src=1>` is an autolink, not a tag.
HTML_TAG_RE = re.compile(r"<[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
LIST_ITEM_RE = re.compile(r"^ *(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")
LINE_ANCHOR_RE = re.compile(r"L\d+(?:C\d+)?(?:-L\d+(?:C\d+)?)?")  # GitHub blob-view line anchors: #L10, #L10-L20
TABLE_DELIMITER_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
CLASS_WORD_RE = re.compile(r"\b(?:" + "|".join(CLASSIFICATIONS) + r")\b")
HTML_LINK_ATTR_RE = re.compile(r"""(?<![\w-])(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""", re.IGNORECASE)
HTML_SRCSET_ATTR_RE = re.compile(r"""(?<![\w-])srcset\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""", re.IGNORECASE)
HTML_ANCHOR_TAG_RE = re.compile(r"<a\b[^<>]*>", re.IGNORECASE)
HTML_ANCHOR_ATTR_RE = re.compile(r"""(?<![\w-])(?:id|name)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""", re.IGNORECASE)
ATX_RE = re.compile(r"^ {0,3}(?:>[ \t]*)*#{1,6}(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
SETEXT_RE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
NOT_SETEXT_TEXT_RE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|[|>#<\[])")
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
INLINE_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
REFERENCE_LINK_RE = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def mask_fences(lines: Sequence[str]) -> tuple[list[str], int]:
    """Blank fenced code blocks. Returns (lines, line number of a fence that never closes, or 0)."""
    masked: list[str] = []
    fence: tuple[str, int, int] | None = None  # (character, length, opening line)
    for number, line in enumerate(lines, 1):
        match = FENCE_RE.match(line)
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = (match.group(1)[0], len(match.group(1)), number)
                masked.append("")
            else:
                masked.append(line)
            continue
        if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= fence[1] and not match.group(2).strip():
            fence = None
        masked.append("")
    return masked, (fence[2] if fence else 0)


def mask_indented_code(lines: Sequence[str]) -> list[str]:
    """Blank indented code blocks: 4+ spaces after a blank line, outside a list. The indented continuation
    of a list item is not code, so it stays."""
    out: list[str] = []
    in_list = False
    after_blank = True  # the start of the document counts as a blank line: a code block cannot interrupt a paragraph
    in_code = False
    for line in lines:
        if not line.strip():
            out.append(line)
            after_blank = True
            continue
        expanded = line.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        if indent >= 4 and not in_list and (after_blank or in_code):
            out.append("")
            in_code = True
        else:
            out.append(line)
            in_code = False
            if LIST_ITEM_RE.match(expanded):
                in_list = True
            elif indent < 2:
                in_list = False
        after_blank = False
    return out


def blank_ranges(text: str, ranges: Sequence[tuple[int, int]]) -> str:
    """Replace the characters in `ranges` by spaces, keeping newlines: offsets and line numbers do not move."""
    chars = list(text)
    for start, end in ranges:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def blank_code_spans(line: str) -> str:
    return CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), line)


def normalize_label(label: str) -> str:
    return " ".join(label.split()).casefold()


def parse_destination(text: str, start: int) -> tuple[str, int] | None:
    """Parse `dest "title")` after `](`. Returns (destination, offset after `)`), or None if malformed."""
    n = len(text)
    i = start
    while i < n and text[i] in " \t\n":
        i += 1
    if i < n and text[i] == "<":
        j = i + 1
        while j < n and text[j] not in "<>\n":
            j += 2 if text[j] == "\\" else 1
        if j >= n or text[j] != ">":
            return None
        dest, i = text[i + 1 : j], j + 1
    else:
        depth, j = 0, i
        while j < n:
            ch = text[j]
            if ch == "\\" and j + 1 < n:
                j += 2
                continue
            if ch in " \t\n" or ord(ch) < 32:
                break
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
            j += 1
        if depth != 0:
            return None
        dest, i = text[i:j], j
    k = i
    while k < n and text[k] in " \t\n":
        k += 1
    if k > i and k < n and text[k] in "\"'(":
        closer = ")" if text[k] == "(" else text[k]
        j = k + 1
        while j < n and text[j] != closer:
            j += 2 if text[j] == "\\" else 1
        if j >= n:
            return None
        k = j + 1
        while k < n and text[k] in " \t\n":
            k += 1
    if k < n and text[k] == ")":
        return dest, k + 1
    return None


def scan_inline(text: str, definitions: Mapping[str, str], line_of: Callable[[int], int]) -> tuple[list[Link], list[Link]]:
    """Inline links/images (including nested ones) and reference uses. Returns (links, malformed)."""
    links: list[Link] = []
    malformed: list[Link] = []
    stack: list[int] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            stack.append(i)
        elif ch == "]" and stack:
            start = stack.pop()
            following = text[i + 1] if i + 1 < n else ""
            if following == "(":
                parsed = parse_destination(text, i + 2)
                if parsed is None:
                    malformed.append(Link(line_of(i), text[start : i + 1 + 40].split("\n")[0], "inline"))
                else:
                    links.append(Link(line_of(i), parsed[0], "inline"))
                    i = parsed[1]
                    continue
            elif following == "[":
                label_match = REFERENCE_LABEL_RE.match(text, i + 1)
                if label_match:
                    label = normalize_label(label_match.group(1)) or normalize_label(text[start + 1 : i])
                    if label in definitions:
                        links.append(Link(line_of(i), definitions[label], "reference"))
                    i = label_match.end()
                    continue
            else:
                label = normalize_label(text[start + 1 : i])
                if label in definitions:
                    links.append(Link(line_of(i), definitions[label], "reference"))
        i += 1
    return links, malformed


def html_links(text: str, line_of: Callable[[int], int]) -> list[Link]:
    links: list[Link] = []
    for tag in HTML_TAG_RE.finditer(text):
        for attr in HTML_LINK_ATTR_RE.finditer(tag.group(0)):
            value = next(g for g in attr.groups() if g is not None)
            links.append(Link(line_of(tag.start() + attr.start()), value, "html"))
        for attr in HTML_SRCSET_ATTR_RE.finditer(tag.group(0)):
            value = next(g for g in attr.groups() if g is not None)
            line = line_of(tag.start() + attr.start())
            for candidate in value.split(","):
                parts = candidate.strip().split()
                if parts:
                    links.append(Link(line, parts[0], "html"))
    return links


def heading_text(markdown: str) -> str:
    """Plain text of a heading, as GitHub renders it before building the anchor."""
    out: list[str] = []
    for index, part in enumerate(re.split(r"(`+[^`]*`+)", markdown)):
        if index % 2:  # a code span: its content, literally (underscores included)
            out.append(part.strip("`"))
            continue
        part = IMAGE_RE.sub(r"\1", part)
        part = INLINE_LINK_RE.sub(r"\1", part)
        part = REFERENCE_LINK_RE.sub(r"\1", part)
        part = re.sub(r"<[^>]*>", "", part)
        part = html.unescape(part)
        out.append(re.sub(r"(?<![^\W_])_+|_+(?![^\W_])", "", part))  # emphasis underscores, not snake_case
    return "".join(out)


def github_slug(text: str) -> str:
    """GitHub heading anchor: lowercase; keep letters, marks, digits, '-' and '_'; space becomes '-'."""
    out: list[str] = []
    for ch in text.strip().lower():
        if ch == " ":
            out.append("-")
        elif ch in "-_" or unicodedata.category(ch)[0] in "LMN":
            out.append(ch)
    return "".join(out)


def heading_anchors(masked: Sequence[str]) -> set[str]:
    """Anchors of ATX and setext headings, in document order; repeated ones get -1, -2 (as github-slugger)."""
    headings: list[str] = []
    for index, line in enumerate(masked):
        atx = ATX_RE.match(line)
        if atx:
            headings.append(atx.group(1) or "")
        elif (
            line.strip()
            and not NOT_SETEXT_TEXT_RE.match(line)
            and (index == 0 or not masked[index - 1].strip())
            and index + 1 < len(masked)
            and SETEXT_RE.match(masked[index + 1])
        ):
            headings.append(line.strip())
    occurrences: dict[str, int] = {}
    anchors: set[str] = set()
    for heading in headings:
        base = github_slug(heading_text(heading))
        slug = base
        while slug in occurrences:
            occurrences[base] = occurrences.get(base, 0) + 1
            slug = f"{base}-{occurrences[base]}"
        occurrences[slug] = 0
        anchors.add(slug)
    return anchors


def parse_markdown(path: str, text: str) -> Doc:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    masked, open_fence = mask_fences(lines)
    masked = mask_indented_code(masked)
    findings: list[Finding] = []
    if open_fence:
        findings.append(Finding(path, open_fence, "fence-unclosed", "bloco de código cercado sem fechamento: o resto do arquivo não foi verificado"))

    # An HTML comment is not rendered, so what is inside it is neither a link nor an anchor. A `<!--` inside
    # a code span is not a comment: look for them with the code spans already blanked.
    spanless = [blank_code_spans(line) for line in masked]
    comments = [m.span() for m in COMMENT_RE.finditer("\n".join(spanless))]
    masked = blank_ranges("\n".join(masked), comments).split("\n")
    spanless = blank_ranges("\n".join(spanless), comments).split("\n")

    definitions: dict[str, str] = {}
    links: list[Link] = []
    clean: list[str] = []
    for number, line in enumerate(masked, 1):
        match = DEFINITION_RE.match(line)
        if match:
            target = match.group(2)[1:-1] if match.group(2).startswith("<") else match.group(2)
            definitions.setdefault(normalize_label(match.group(1)), target)
            links.append(Link(number, target, "definition"))
            clean.append("")
        else:
            clean.append(spanless[number - 1])
    body = "\n".join(clean)
    starts = [0]
    for line in clean:
        starts.append(starts[-1] + len(line) + 1)

    def line_of(offset: int) -> int:
        return bisect_right(starts, offset)

    inline, malformed = scan_inline(body, definitions, line_of)
    links += inline + html_links(body, line_of)
    for bad in malformed:
        findings.append(Finding(path, bad.line, "link-malformed", f"destino de link inválido (espaço exige <...> ou %20): {bad.target}"))

    anchors = heading_anchors(masked)
    for tag in HTML_ANCHOR_TAG_RE.finditer(body):
        for attr in HTML_ANCHOR_ATTR_RE.finditer(tag.group(0)):
            anchors.add(next(g for g in attr.groups() if g is not None))
    return Doc(path, lines, links, {unicodedata.normalize("NFC", a) for a in anchors}, findings, definitions)


# --- checks ------------------------------------------------------------------------------------


def parse_target(raw: str) -> tuple[str, str] | None:
    """(path, fragment) of a link target; None when there is nothing to check (empty or external)."""
    target = html.unescape(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", raw.strip()))
    if not target or SCHEME_RE.match(target) or target.startswith("//"):
        return None
    path, _, fragment = target.partition("#")
    return unquote(path.split("?", 1)[0]), unquote(fragment)


def resolve(doc_path: str, link_path: str) -> str | None:
    """Repository-relative path a link points to, or None when it leaves the repository root."""
    joined = link_path.lstrip("/") if link_path.startswith("/") else posixpath.join(posixpath.dirname(doc_path), link_path)
    normal = posixpath.normpath(joined)
    if normal == ".." or normal.startswith("../"):
        return None
    return normal


def parents(path: str) -> list[str]:
    """Every directory above `path`, root ('.') included: 'a/b/c.txt' -> ['a/b', 'a', '.']."""
    found: list[str] = []
    current = posixpath.dirname(path)
    while current:
        found.append(current)
        current = posixpath.dirname(current)
    return [*found, "."]


def split_cells(row: str) -> list[str]:
    text = row.strip().removeprefix("|")
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", text)]


def strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn")


def table_cell(lines: Sequence[str], index: int, header_prefix: str) -> str:
    """The cell of the table row lines[index] whose column header starts with `header_prefix` (accent-insensitive)."""
    start = index
    while start > 0 and lines[start - 1].lstrip().startswith("|"):
        start -= 1
    if index < start + 2 or not TABLE_DELIMITER_RE.match(lines[start + 1]):
        return ""
    headers = split_cells(lines[start])
    column = next((i for i, header in enumerate(headers) if header_prefix in strip_accents(header).lower()), None)
    cells = split_cells(lines[index])
    return cells[column] if column is not None and column < len(cells) else ""


def classification_cell(lines: Sequence[str], index: int) -> str:
    """The 'Classificação' cell of the table row lines[index]."""
    return table_cell(lines, index, "classifica")


def document_cell(lines: Sequence[str], index: int) -> str:
    """The 'Documento' cell of the table row lines[index]."""
    return table_cell(lines, index, "documento")


class Checker:
    def __init__(self, root: Path, listed: Collection[str]) -> None:
        self.root = root
        self.listed = set(listed)  # what git lists: tracked + untracked-not-ignored
        self.listed_dirs = {parent for name in self.listed for parent in parents(name)}
        self.docs: dict[str, Doc] = {}
        self.links_checked = 0
        self.anchors_checked = 0

    def load(self, rel: str) -> Doc:
        if rel not in self.docs:
            try:
                text = (self.root / rel).read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as exc:
                raise GateError(f"não consegui ler {rel}: {exc}") from exc
            self.docs[rel] = parse_markdown(rel, text)
        return self.docs[rel]

    def check_fragment(self, out: list[Finding], doc: Doc, link: Link, target: Doc, fragment: str) -> None:
        if not fragment or LINE_ANCHOR_RE.fullmatch(fragment):
            return
        self.anchors_checked += 1
        if unicodedata.normalize("NFC", fragment) not in target.anchors:
            out.append(
                Finding(doc.path, link.line, "anchor-missing", f"âncora inexistente: {link.target} (nenhum cabeçalho nem <a id|name> '{fragment}' em {target.path})")
            )

    def check_links(self, doc: Doc) -> list[Finding]:
        out = list(doc.findings)
        for link in doc.links:
            if link.kind == "reference":  # the definition it uses is checked on its own line
                continue
            parsed = parse_target(link.target)
            if parsed is None:
                continue
            path, fragment = parsed
            self.links_checked += 1
            if not path:
                self.check_fragment(out, doc, link, doc, fragment)
                continue
            rel = resolve(doc.path, path)
            if rel is None:
                out.append(Finding(doc.path, link.line, "link-outside", f"o link aponta para fora do repositório: {link.target}"))
            elif not (self.root / rel).exists():
                out.append(Finding(doc.path, link.line, "link-broken", f"link quebrado: {link.target} (não existe: {rel})"))
            elif rel not in self.listed and rel not in self.listed_dirs:
                out.append(Finding(doc.path, link.line, "link-ignored", f"o alvo existe no disco, mas o git não o lista (ignorado ou diretório vazio) e não irá para o repositório: {link.target}"))
            elif fragment and rel.lower().endswith(".md") and (self.root / rel).is_file():
                self.check_fragment(out, doc, link, self.load(rel), fragment)
        return out

    def check_index(self, markdown: Sequence[str]) -> list[Finding]:
        """Every docs/**/*.md except docs/README.md is linked from the Documento column of a table row of
        docs/README.md that says Living or Snapshot."""
        index = self.load(INDEX)
        rows: dict[str, tuple[int, bool]] = {}  # target -> (first line, some row classifies it)
        for line_num, row in enumerate(index.lines, 1):
            if not row.lstrip().startswith("|"):
                continue
            doc_cell = document_cell(index.lines, line_num - 1)
            if not doc_cell:
                continue
            def _row_line(_offset: int, ln: int = line_num) -> int:
                return ln

            cell_links, _ = scan_inline(blank_code_spans(doc_cell), index.definitions, _row_line)
            class_ok = bool(CLASS_WORD_RE.search(classification_cell(index.lines, line_num - 1)))
            for link in cell_links:
                parsed = parse_target(link.target)
                if parsed is None or not parsed[0]:
                    continue
                rel = resolve(INDEX, parsed[0])
                if rel is None:
                    continue
                first, classified = rows.get(rel, (line_num, False))
                rows[rel] = (first, classified or class_ok)
        out: list[Finding] = []
        for rel in markdown:
            if not rel.startswith("docs/") or rel == INDEX:
                continue
            if rel not in rows:
                out.append(Finding(rel, 0, "index-missing", f"não está no índice: acrescente em {INDEX} uma linha de tabela com um link para {rel} e a classificação Living ou Snapshot"))
            elif not rows[rel][1]:
                out.append(Finding(INDEX, rows[rel][0], "index-class", f"a célula Classificação da linha de {rel} não diz Living nem Snapshot"))
        return out


@dataclass
class Report:
    findings: list[Finding]
    files: int
    links: int
    anchors: int


def list_files(root: Path, env: Mapping[str, str] | None = None) -> list[str]:
    cmd = ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    try:
        res = subprocess.run(cmd, check=False, capture_output=True, env=None if env is None else dict(env))
    except OSError as exc:
        raise GateError(f"não consegui executar o git: {exc}") from exc
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip()
        raise GateError(f"git ls-files falhou (código {res.returncode}): {detail}")
    return sorted({os.fsdecode(raw) for raw in res.stdout.split(b"\0") if raw})


def check_repo(root: Path, env: Mapping[str, str] | None = None) -> Report:
    """Check the markdown files git lists under `root` that exist on disk. Used by main() and by --selftest
    alike."""
    listed = list_files(root, env)
    markdown = [name for name in listed if name.lower().endswith(".md") and (root / name).is_file()]
    if not markdown:
        raise GateError("git ls-files não listou nenhum arquivo .md")
    if INDEX not in markdown:
        raise GateError(f"{INDEX} não existe: o índice Living/Snapshot é obrigatório")
    checker = Checker(root, listed)
    findings: list[Finding] = []
    for rel in markdown:
        findings += checker.check_links(checker.load(rel))
    findings += checker.check_index(markdown)
    findings.sort(key=lambda f: (f.path, f.line, f.rule, f.message))
    return Report(findings, len(markdown), checker.links_checked, checker.anchors_checked)


# --- selftest ----------------------------------------------------------------------------------

_FENCE = "`" * 3

INDEX_TEXT = """# Índice

| Documento | Classificação | Descrição |
|---|---|---|
| [`MANUAL.md`](MANUAL.md "Manual de uso") | **Living** | manual |
| [`SNAP.md`](<SNAP.md>) | **Snapshot** | registro |
| [`sub/DEEP.md`](sub/DEEP.md) | **Snapshot** | aninhado |
| [`REF.md`][ref] | **Living** | por referência |
| [`SECURITY.md`](../SECURITY.md) | **Living** | segurança, na raiz do repositório |

| Classificação | Documento |
|---|---|
| **Snapshot** | [`TROCADA.md`](TROCADA.md) |

[ref]: REF.md
"""

MANUAL_TEXT = f"""# Manual

## Visão geral

## Dup

## Dup

## `código` e _ênfase_ & mais

Setext
------

<a id="explicito"></a>

[a](#visão-geral) [b](#dup) [c](#dup-1) [d](#explicito) [e](#código-e-ênfase--mais) [f](#setext) [nfd](#visa\u0303o-geral) [pct](#vis%C3%A3o-geral)
[título](SNAP.md "Registro") [angulo](<SNAP.md>) [espaço](<Meu Arquivo.txt>) [pct](Meu%20Arquivo.txt)
![img](img.png) [![img](img.png)](SNAP.md#seção) <img src="img.png"> <a href='SNAP.md'>x</a>
[uso][r1] [pasta](sub/) [raiz](/README.md) [consulta](SNAP.md?plain=1#seção) [volta](../README.md) [repo](../)
[ext](https://example.invalid/x) [mail](mailto:a@example.invalid) <https://example.invalid> [tel](tel:+5511999999999)
- [x] tarefa feita, [ ] pendente, nota[^1] e arr[0] sem destino

[r1]: SNAP.md#seção

{_FENCE}md
# nao-e-titulo
[x](docs/NAO_EXISTE.md) [y](#nao-e-titulo)
{_FENCE}

Código em linha: `[x](docs/NAO_EXISTE.md)` e ``<a href="docs/NAO_EXISTE.md">``.

    [exemplo em bloco indentado](docs/NAO_EXISTE.md)

Autolink com consulta que parece atributo: <https://example.invalid/page?src=abc&href=x>

<!-- [comentado](FUTURE.md) -->

<!--
# oculto
<a id="oculto-id"></a> <a href="FUTURE2.md">x</a>
-->

[linha](SNAP.md#L2) [faixa](#L1-L3) [coluna](SNAP.md#L1C2-L2C9)

- item

    - subitem com [link](SNAP.md)
"""

CLEAN_FIXTURE: dict[str, str] = {
    ".gitignore": ".venv/\nbuild/\n",
    "README.md": "# Raiz\n\n[docs](docs/README.md) [manual](docs/MANUAL.md#visão-geral) [seg](SECURITY.md)\n",
    "SECURITY.md": "# Segurança\n",
    "docs/README.md": INDEX_TEXT,
    "docs/MANUAL.md": MANUAL_TEXT,
    "docs/SNAP.md": "# Snap\n\n## Seção\n",
    "docs/REF.md": "# Ref\n",
    "docs/TROCADA.md": "# Trocada\n",
    "docs/sub/DEEP.md": "# Deep\n\n[subir](../MANUAL.md#visão-geral)\n",
    "docs/img.png": "png",
    "docs/Meu Arquivo.txt": "texto",
    "docs/GONE.md": "# Some da árvore (rastreado e apagado)\n",
    ".venv/pkg/README.md": "[x](nao_existe.md)\n",
    "build/out.txt": "gerado, ignorado pelo git\n",
}
CLEAN_UNTRACKED = {".venv/pkg/README.md", "build/out.txt"}
CLEAN_DELETED = {"docs/GONE.md"}


def appended(name: str, extra: str) -> dict[str, str]:
    return {name: CLEAN_FIXTURE[name] + extra}


@dataclass(frozen=True)
class Mutant:
    """One defect planted in the clean fixture; it must yield exactly one finding."""

    label: str
    changes: dict[str, str]  # files replaced or added on top of CLEAN_FIXTURE
    untracked: tuple[str, ...]  # files left out of `git add`
    rule: str
    path: str
    line: int | None  # None: the line is not checked


MUTANTS: list[Mutant] = [
    Mutant("doc fora do índice", {"docs/NEW.md": "# Novo\n"}, (), "index-missing", "docs/NEW.md", 0),
    Mutant("doc aninhado fora do índice", {"docs/sub/OTHER.md": "# Outro\n"}, (), "index-missing", "docs/sub/OTHER.md", 0),
    Mutant("docs/SECURITY.md novo (a tabela cita ../SECURITY.md, outro caminho)", {"docs/SECURITY.md": "# x\n"}, (), "index-missing", "docs/SECURITY.md", 0),
    Mutant(
        "doc citado só em lista, fora de linha de tabela (a linha até diz Living)",
        {"docs/LISTED.md": "# Listado\n", "docs/README.md": INDEX_TEXT + "- [listado](LISTED.md) Living\n"},
        (),
        "index-missing",
        "docs/LISTED.md",
        0,
    ),
    Mutant(
        "linha do índice sem Living/Snapshot (outras linhas têm)",
        {"docs/README.md": INDEX_TEXT.replace("| **Snapshot** | registro |", "| sem classe | registro |")},
        (),
        "index-class",
        "docs/README.md",
        6,
    ),
    Mutant(
        "linha com 'Snapshot' só no nome do arquivo (a célula Classificação é '-')",
        {
            "docs/Snapshot-2026.md": "# Snapshot 2026\n",
            "docs/README.md": INDEX_TEXT.replace(
                "| segurança, na raiz do repositório |", "| segurança, na raiz do repositório |\n| [`Snapshot-2026.md`](Snapshot-2026.md) | - | registro |"
            ),
        },
        (),
        "index-class",
        "docs/README.md",
        10,
    ),
    Mutant(
        "Snapshot só na descrição (a célula Classificação é '-')",
        {
            "docs/Desc.md": "# Desc\n",
            "docs/README.md": INDEX_TEXT.replace(
                "| segurança, na raiz do repositório |", "| segurança, na raiz do repositório |\n| [`Desc.md`](Desc.md) | - | um Snapshot do projeto |"
            ),
        },
        (),
        "index-class",
        "docs/README.md",
        10,
    ),
    Mutant(
        "linhas com | sem linha delimitadora (não é tabela GFM, mesmo dizendo Living)",
        {
            "docs/SemTabela.md": "# Sem tabela\n",
            "docs/README.md": INDEX_TEXT + "\n| Documento | Classificação |\n| texto | texto |\n| [`SemTabela.md`](SemTabela.md) | **Living** |\n",
        },
        (),
        "index-missing",
        "docs/SemTabela.md",
        0,
    ),
    Mutant("link quebrado", appended("README.md", "[x](docs/NAO_EXISTE.md)\n"), (), "link-broken", "README.md", 4),
    Mutant("link para arquivo que existe mas o git ignora", appended("README.md", "[x](build/out.txt)\n"), (), "link-ignored", "README.md", 4),
    Mutant("link para diretório que só tem arquivos ignorados", appended("README.md", "[x](build/)\n"), (), "link-ignored", "README.md", 4),
    Mutant("link quebrado em subitem de lista (indentado 4, mas não é código)", appended("README.md", "\n- item\n\n    - [x](docs/NAO_EXISTE.md)\n"), (), "link-broken", "README.md", 7),
    Mutant("âncora que só existe dentro de comentário HTML", appended("README.md", "[x](docs/MANUAL.md#oculto)\n"), (), "anchor-missing", "README.md", 4),
    Mutant("link de imagem aninhado", appended("README.md", "[![i](docs/img.png)](docs/NAO_EXISTE.md)\n"), (), "link-broken", "README.md", 4),
    Mutant("link por referência", appended("README.md", "\n[x][1]\n\n[1]: docs/NAO_EXISTE.md\n"), (), "link-broken", "README.md", 7),
    Mutant("HTML href sem aspas", appended("README.md", "<a href=docs/NAO_EXISTE.md>x</a>\n"), (), "link-broken", "README.md", 4),
    Mutant("HTML src", appended("README.md", '<img src="docs/NAO_EXISTE.png">\n'), (), "link-broken", "README.md", 4),
    Mutant(
        "HTML srcset com descritor",
        appended("README.md", '<picture><source srcset="docs/img.png 1x, docs/NAO_EXISTE-dark.svg 2x"></picture>\n'),
        (),
        "link-broken",
        "README.md",
        4,
    ),
    Mutant(
        "doc citado apenas na coluna Descrição da linha de outro documento",
        {
            "docs/NEWDOC.md": "# Novo\n",
            "docs/README.md": INDEX_TEXT.replace("| manual |", "| manual e [NEWDOC](NEWDOC.md) |"),
        },
        (),
        "index-missing",
        "docs/NEWDOC.md",
        0,
    ),
    Mutant("link com espaço sem <...>", appended("README.md", "[x](docs/Meu Arquivo.txt)\n"), (), "link-malformed", "README.md", 4),
    Mutant("link que sai do repositório", appended("docs/REF.md", "[x](../../outside.md)\n"), (), "link-outside", "docs/REF.md", 2),
    Mutant("âncora inexistente em outro arquivo", appended("README.md", "[x](docs/MANUAL.md#nao-existe)\n"), (), "anchor-missing", "README.md", 4),
    Mutant("âncora inexistente no mesmo arquivo", appended("README.md", "[x](#nao-existe)\n"), (), "anchor-missing", "README.md", 4),
    Mutant("âncora repetida além do último -N", appended("README.md", "[x](docs/MANUAL.md#dup-2)\n"), (), "anchor-missing", "README.md", 4),
    Mutant("âncora que só existe dentro de bloco de código", appended("README.md", "[x](docs/MANUAL.md#nao-e-titulo)\n"), (), "anchor-missing", "README.md", 4),
    Mutant("bloco de código sem fechamento", {"docs/SNAP.md": f"# Snap\n\n## Seção\n\n{_FENCE}\ncodigo\n"}, (), "fence-unclosed", "docs/SNAP.md", 5),
    Mutant("md não rastreado (git add ainda não feito)", {"notes.md": "[x](nao_existe.md)\n"}, ("notes.md",), "link-broken", "notes.md", 1),
]


def git_env(home: Path) -> dict[str, str]:
    """No inherited GIT_* (under a git hook GIT_DIR/GIT_INDEX_FILE would aim `git add` at the real
    repository) and no global/system git configuration or ignore file (it would change the listing)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "xdg"), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


def run_git(repo: Path, env: Mapping[str, str], *args: str) -> None:
    try:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=dict(env))
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise GateError(f"git {' '.join(args)} falhou no repositório temporário do selftest: {detail}") from exc
    except OSError as exc:
        raise GateError(f"não consegui executar o git no selftest: {exc}") from exc


def build_repo(case: Path, env: Mapping[str, str], files: Mapping[str, str | bytes], untracked: Collection[str], deleted: Collection[str] = ()) -> Path:
    """case/repo is a git repository; case/outside.md sits next to it (target of the 'leaves the repository' mutant)."""
    repo = case / "repo"
    repo.mkdir(parents=True)
    (case / "outside.md").write_text("# fora do repositório\n", encoding="utf-8")
    run_git(repo, env, "-c", "init.defaultBranch=main", "init", "-q")
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    tracked = [name for name in files if name not in untracked]
    if tracked:
        run_git(repo, env, "add", "-f", "--", *tracked)
    for name in deleted:
        (repo / name).unlink()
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


def run_selftest() -> tuple[int, list[str]]:
    """Return (checks run, failures). Raises GateError if a throwaway repository cannot be built."""
    c = Checks()
    with tempfile.TemporaryDirectory(prefix="check_docs_index_selftest_") as tmp_name:
        tmp = Path(tmp_name)
        env = git_env(tmp)
        cases = 0

        def case_dir() -> Path:
            nonlocal cases
            cases += 1
            return tmp / f"case{cases}"

        clean = build_repo(case_dir(), env, CLEAN_FIXTURE, CLEAN_UNTRACKED, CLEAN_DELETED)
        report = check_repo(clean, env)
        c.ok(not report.findings, "fixture limpa deveria dar 0 achados: " + "; ".join(str(f) for f in report.findings))
        c.ok(report.files == 8 and report.links >= 20 and report.anchors >= 10, f"contagens da fixture limpa fora do esperado: {report.files} arquivos, {report.links} links, {report.anchors} âncoras")

        for mutant in MUTANTS:
            files = {**CLEAN_FIXTURE, **mutant.changes}
            repo = build_repo(case_dir(), env, files, {*CLEAN_UNTRACKED, *mutant.untracked}, CLEAN_DELETED)
            found = [(f.rule, f.path, f.line) for f in check_repo(repo, env).findings]
            right = len(found) == 1 and found[0][:2] == (mutant.rule, mutant.path) and mutant.line in (None, found[0][2])
            c.ok(right, f"mutante '{mutant.label}': esperado exatamente ({mutant.rule}, {mutant.path}, {mutant.line}), veio {found}")

        no_index = {k: v for k, v in CLEAN_FIXTURE.items() if k != INDEX}
        no_index_repo = build_repo(case_dir(), env, no_index, CLEAN_UNTRACKED, CLEAN_DELETED)
        c.gate_error("sem docs/README.md", lambda: check_repo(no_index_repo, env), "não existe")
        repo = build_repo(case_dir(), env, {"notes.txt": "x\n"}, ())
        c.gate_error("repositório sem .md", lambda: check_repo(repo, env), "nenhum arquivo .md")
        repo = build_repo(case_dir(), env, {**CLEAN_FIXTURE, "bad.md": b"# \xff\xfe invalido\n"}, CLEAN_UNTRACKED, CLEAN_DELETED)
        c.gate_error("markdown que não é UTF-8", lambda: check_repo(repo, env), "não consegui ler bad.md")
        not_a_repo = case_dir()
        not_a_repo.mkdir()
        c.gate_error("diretório fora de repositório git", lambda: check_repo(not_a_repo, {**env, "GIT_CEILING_DIRECTORIES": tmp_name}), "git ls-files falhou")
        c.gate_error("git ausente do PATH", lambda: check_repo(clean, {**env, "PATH": os.path.join(tmp_name, "sem-git")}), "não consegui executar o git")

        # The whole script, as CI runs it: the exit code and the messages are what a pipeline sees.
        def script(root: Path) -> subprocess.CompletedProcess[str]:
            cmd = [sys.executable, str(Path(__file__).resolve()), "--root", str(root)]
            return subprocess.run(cmd, check=False, capture_output=True, text=True, env=env)

        res = script(clean)
        c.ok(res.returncode == 0 and "OK: check_docs_index (8 arquivos .md" in res.stdout, f"script em repositório limpo: código {res.returncode}, saída {res.stdout!r} {res.stderr!r}")
        broken_repo = build_repo(case_dir(), env, {**CLEAN_FIXTURE, **appended("README.md", "[x](docs/NAO_EXISTE.md)\n")}, CLEAN_UNTRACKED, CLEAN_DELETED)
        res = script(broken_repo)
        c.ok(res.returncode == 1 and "DOC GATE FAIL: README.md:4: [link-broken]" in res.stderr and "OK" not in res.stdout, f"script com link quebrado: esperado código 1; veio {res.returncode}, stderr {res.stderr!r}")
        res = script(no_index_repo)
        c.ok(res.returncode == 2 and "não existe" in res.stderr and "OK" not in res.stdout, f"script sem docs/README.md: esperado código 2; veio {res.returncode}, stderr {res.stderr!r}")
    return c.total, c.failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify docs index, relative links and anchors")
    parser.add_argument("--selftest", action="store_true", help="Run mutation self-test before checking")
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
                print(f"FAIL: selftest check_docs_index: {failure}", file=sys.stderr, flush=True)
            print(f"FAIL: check_docs_index --selftest ({checks - len(failures)}/{checks} verificações)", file=sys.stderr, flush=True)
            return 1
        print(f"OK: check_docs_index --selftest ({checks}/{checks} mutantes e controles)", flush=True)

    try:
        report = check_repo(root)
    except GateError as exc:
        print(f"FAIL: {exc}", file=sys.stderr, flush=True)
        return 2
    for finding in report.findings:
        print(f"DOC GATE FAIL: {finding}", file=sys.stderr, flush=True)
    if report.findings:
        return 1
    print(f"OK: check_docs_index ({report.files} arquivos .md, {report.links} links e {report.anchors} âncoras verificados, 0 achados)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
