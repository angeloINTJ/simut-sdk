#!/usr/bin/env python3
"""No firmware line number in comments, docstrings or documents.

The devices run simut-pro, which is closed source: its line numbers point into code nobody outside can read, and in the
open-source simut (angeloINTJ/simut) the same code sits at other lines. A reference to the firmware names the file or the
function, and only one that also exists in the open-source simut (decided by the maintainer on 2026-12-09). This test
holds the part a machine can check without a list of closed names (which would publish them): no source file name
followed by a colon and a line, or by a comma, "e" or "and" and a line (what is left when only the first of two
references to one file goes), no bare colon-and-line, and no number right after the word for line, in English or
Portuguese. A number of 4000 or more is a port, not a
line: no firmware file is that long. `String.cpp` is the ArduinoCore-API's, which is public.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import tokenize
import unittest
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
N = r"(?:[1-9]\d{0,2}|[1-3]\d{3})"
_FW_FILE = r"(?P<file>[A-Za-z_][\w-]*\.(?:cpp|h|hpp|ino|inc))"
FILE_LINE = re.compile(rf"{_FW_FILE}(?::{N}|#L{N}(?:-L?{N})?|\({N}(?:-{N})?\))")
BARE_LINE = re.compile(rf"(?<![\w/.:\]\)\"\[{{'\\])(?<!localhost):{N}(?:-{N})?(?![\d-])")
FILE_THEN_LINE = re.compile(rf"(?P<file>[A-Za-z_][\w-]*\.(?:cpp|h|hpp|ino|inc))`?\s*(?:,|\be\b|\band\b)\s*{N}(?:[-/]{N})*(?![\w.])")
LINE_WORD = re.compile(rf"\b(?:lines?|linhas?)\s+{N}(?:\s*-\s*{N})?(?![\w.])", re.I)
PUBLIC_FILES = {"String.cpp"}


def prose(rel: str, src: str) -> Iterator[tuple[int, str]]:
    """The comments, docstrings and document text of a file, with the line each starts on; never code."""
    if rel.endswith(".py"):
        prev = None
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            docstring = tok.type == tokenize.STRING and (prev is None or prev.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT))
            if tok.type == tokenize.COMMENT or docstring:
                yield tok.start[0], tok.string
            if tok.type not in (tokenize.COMMENT, tokenize.NL):
                prev = tok
    elif rel.endswith((".java", ".js")):
        for m in re.finditer(r"//[^\n]*|/\*.*?\*/", src, re.S):
            yield src.count("\n", 0, m.start()) + 1, m.group(0)
    else:
        yield 1, src


def findings(rel: str, src: str) -> list[str]:
    out = []
    for start, text in prose(rel, src):
        for m in FILE_LINE.finditer(text):
            if m.group("file") not in PUBLIC_FILES:
                out.append(f"{rel}:{start + text.count(chr(10), 0, m.start())}: {m.group(0)}")
        for m in FILE_THEN_LINE.finditer(text):
            if m.group("file") not in PUBLIC_FILES:
                out.append(f"{rel}:{start + text.count(chr(10), 0, m.start())}: {m.group(0)}")
        for pattern in (BARE_LINE, LINE_WORD):
            for m in pattern.finditer(text):
                out.append(f"{rel}:{start + text.count(chr(10), 0, m.start())}: {m.group(0)}")
    return out


def list_tracked_files(root: Path = ROOT) -> list[str]:
    """List tracked and unignored files using -z so non-ASCII filenames are never quoted or escaped."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        check=True,
    ).stdout
    return [os.fsdecode(raw) for raw in out.split(b"\0") if raw]


class NoFirmwareLineNumbersTests(unittest.TestCase):
    def test_the_repository_cites_no_firmware_line(self) -> None:
        found: list[str] = []
        for rel in list_tracked_files(ROOT):
            path = ROOT / rel
            if not path.is_file():
                continue
            raw = path.read_bytes()
            if b"\x00" in raw:
                continue
            found += findings(rel, raw.decode("utf-8", errors="replace"))
        self.assertEqual(found, [], "firmware line numbers: name the file or the function (only one the open-source simut has)")

    def test_a_line_reference_is_caught_in_every_kind_of_file(self) -> None:
        self.assertTrue(findings("a.md", "como a placa faz (`WebManager_Auth.cpp:905`)."))
        self.assertTrue(findings("a.md", "o laço da placa (`:824`)."))
        self.assertTrue(findings("a.py", "x = 1  # see Commit.cpp:128-134\n"))
        self.assertTrue(findings("a.py", 'def f():\n    """Reads it as the board does (:975)."""\n'))
        self.assertTrue(findings("A.java", "int x; // as in WebManager_Commit.cpp:447\n"))
        self.assertTrue(findings("a.py", "x = 1  # handleLogout( ), WebManager_Auth.cpp and 833-848\n"))
        self.assertTrue(findings("a.md", "(WebManager_Core.cpp, WebManager_Calib.cpp e 927/964/971)"))
        self.assertEqual(len(findings("a.md", "`SIMUT_PARSE_BUDGET_MS` na linha 50 e `SIMUT_BODY_BUDGET_MS` nas linhas 134-138")), 2)
        self.assertTrue(findings("a.py", 'def f():\n    \"\"\"See line 42 of the parser.\"\"\"\n'))
        # Additional file types, non-ASCII paths, #L<n>, GitHub links, and (<n>) forms.
        self.assertTrue(findings("build.sh", "# WebManager_Auth.cpp:12\n"))
        self.assertTrue(findings("pom.xml", "<!-- WebManager_Commit.cpp:45 -->\n"))
        self.assertTrue(findings("schema.sql", "-- StorageManager.cpp:88\n"))
        self.assertTrue(findings("docs/Visão.md", "veja WebManager_Auth.cpp#L42"))
        self.assertTrue(
            findings("a.md", "https://github.com/angeloINTJ/simut/blob/main/src/WebManager_Auth.cpp#L42-L50")
        )
        self.assertTrue(findings("a.md", "veja WebManager_Commit.cpp(128)"))

    def test_ports_times_slices_code_and_public_files_are_not_lines(self) -> None:
        self.assertEqual(findings("a.md", "simuladores em `:18081` e `:18082`, http://localhost:8080 e 127.0.0.1:5432"), [])
        self.assertEqual(findings("a.md", "às 22:34:01, `ArduinoCore-API String.cpp:465-467`"), [])
        self.assertEqual(findings("a.md", "`ArduinoCore-API String.cpp#L465` e `String.cpp(465)`"), [])
        self.assertEqual(findings("a.py", 'body = data[:160]\nmsg = f"{x[:220]}"\nport = ":80"\n'), [])
        self.assertEqual(findings("A.java", 'String s = "{\\"seq\\":12}"; int y = a ? 1 :23;\n'), [])
        self.assertEqual(findings("a.md", "128 linhas \"at ...\" e 168 KB; (`WebManager_Commit.cpp`, slots pass 2); (Commit.cpp). Era um 400"), [])
        self.assertEqual(findings("a.md", "6144 bytes, `WebManager_Commit.cpp`, e o `/api/calib` tem o seu `413`; a linha de pedido; String.cpp e 465"), [])


if __name__ == "__main__":
    unittest.main()
