#!/usr/bin/env python3
"""Cross-language parity gate for Latin-1 SHA-256 pre-hashing (Python simulator vs. Java SDK).

The firmware hashes the Latin-1 bytes of a password and refuses a character above U+00FF. This gate holds both sides
to that, on the two sides of the limit: U+00FF (ÿ), the last Latin-1 character, must be accepted and hash to the same
bytes, and U+0100 (Ā), the first one above, and U+20AC (€) must be refused. A limit probed only far above it (€) lets
an off-by-one slip through: `> 0x100` in the SDK, or a Python `errors="replace"`, passes every probe but the boundary.

The two sides also agree with a third value that neither computes: EXPECTED_HASHES holds hashes of byte strings
written out by hand (one worked out by coreutils' sha256sum, and the boundary one). Python and Java reading the same
wrong codec would agree with each other and still be wrong; they cannot both agree with a vector they did not produce.

collect_failures( ) takes the two sides as functions, so tools/test_check_sha256_parity.py runs it with mutated sides
and no JVM; main( ) wires in the real simulator function and the SDK's, called through a small compiled probe.
"""

from __future__ import annotations

import base64
import hashlib
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "simulator"))

from simut_sim import sha256_latin1  # noqa: E402

# Worked out outside the SDK: printf '%s' 'senhã123' | iconv -f UTF-8 -t ISO-8859-1 | sha256sum
CANONICAL_VECTOR = (
    "senhã123",
    "ff02550c60ae0b9c5282a69e85a65078c1b88fffeac9f53c241960c2f96f74f5",
)

# U+00FF is the last character Latin-1 holds, so it is hashed as the single byte 0xFF (UTF-8 would make it C3 BF).
LIMIT_ACCEPTED = "abc\u00ff1234"
# The first character above the limit, then a far one (the euro sign): the SDK and the simulator must refuse both.
REFUSED_INPUTS = ["abc\u01001234", "abc\u20ac1234"]

TEST_INPUTS = [
    "",
    "admin1234",
    "senhã123",
    "Câmara_São_João-01!",
    "çáéíóúÀÈÌÒÙñÑ",
    LIMIT_ACCEPTED,
]

# Hashes of byte strings written out by hand, not produced by str.encode( ): see the module docstring.
EXPECTED_HASHES = {
    CANONICAL_VECTOR[0]: CANONICAL_VECTOR[1],
    LIMIT_ACCEPTED: hashlib.sha256(b"abc\xff1234").hexdigest(),
}

JAVA_PROBE = r"""
import io.github.angelointj.simut.SimutClient;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public class ParityProbe {
    public static void main(String[] args) {
        String cmd = args[0];
        String plain = new String(Base64.getDecoder().decode(args[1]), StandardCharsets.UTF_8);
        if ("hash".equals(cmd)) {
            System.out.print(SimutClient.sha256Latin1Hex(plain));
        } else if ("reject".equals(cmd)) {
            try {
                SimutClient.sha256Latin1Hex(plain);
                System.exit(1);
            } catch (IllegalArgumentException expected) {
                System.out.print("REJECTED");
            }
        }
    }
}
"""


class ProbeError(Exception):
    """The Java probe did not answer as its protocol says (it crashed, or the SDK threw where it should not)."""


def describe(plain: str) -> str:
    """A text for a finding: the code points above ASCII, so the finding names the character and not its glyph."""
    points = sorted({f"U+{ord(c):04X}" for c in plain if ord(c) > 0x7F})
    return "texto com " + ", ".join(points) if points else "texto ASCII"


def collect_failures(
    py_hash: Callable[[str], str],
    java_hash: Callable[[str], str],
    java_refuses: Callable[[str], bool],
) -> list[str]:
    """What is wrong between the two sides, as a list of messages (empty: they agree and both honour the limit).

    py_hash raises UnicodeEncodeError for a character above U+00FF; java_hash raises ProbeError when the SDK throws
    or the probe breaks; java_refuses says whether the SDK refused the text, and raises ProbeError on a broken probe.
    """
    failures: list[str] = []
    for plain in TEST_INPUTS:
        label = describe(plain)
        try:
            py = py_hash(plain)
        except UnicodeEncodeError:
            failures.append(f"Python recusou {label}, que cabe em Latin-1")
            continue
        try:
            java = java_hash(plain)
        except ProbeError as exc:
            failures.append(f"o SDK Java não calculou o hash de {label}, que cabe em Latin-1: {exc}")
            continue
        if py != java:
            failures.append(f"hash de {label} difere: py={py} java={java}")
        expected = EXPECTED_HASHES.get(plain)
        if expected is not None:
            for side, value in (("Python", py), ("Java", java)):
                if value != expected:
                    failures.append(f"hash de {label} no lado {side} difere do vetor independente: {value} no lugar de {expected}")
    for plain in REFUSED_INPUTS:
        label = describe(plain)
        try:
            py_hash(plain)
        except UnicodeEncodeError:
            pass
        else:
            failures.append(f"Python aceitou {label}, acima de U+00FF")
        try:
            refused = java_refuses(plain)
        except ProbeError as exc:
            failures.append(f"a sonda Java não respondeu sobre {label}: {exc}")
            continue
        if not refused:
            failures.append(f"o SDK Java aceitou {label}, acima de U+00FF")
    return failures


def _probe(classpath: str, mode: str, plain: str) -> subprocess.CompletedProcess[str]:
    b64 = base64.b64encode(plain.encode("utf-8")).decode("ascii")
    return subprocess.run(["java", "-cp", classpath, "ParityProbe", mode, b64], check=False, capture_output=True, text=True)


def _brief(res: subprocess.CompletedProcess[str]) -> str:
    lines = (res.stderr.strip() or res.stdout.strip()).splitlines()
    return f"java saiu com código {res.returncode}" + (f": {lines[0][:120]}" if lines else "")


def make_java_sides(classpath: str) -> tuple[Callable[[str], str], Callable[[str], bool]]:
    """The two Java-side functions of collect_failures( ), each one a JVM call to the compiled probe."""

    def java_hash(plain: str) -> str:
        res = _probe(classpath, "hash", plain)
        if res.returncode != 0:
            raise ProbeError(_brief(res))
        return res.stdout.strip()

    def java_refuses(plain: str) -> bool:
        res = _probe(classpath, "reject", plain)
        if res.returncode == 0 and res.stdout.strip() == "REJECTED":
            return True
        if res.returncode == 1 and not res.stdout.strip():
            return False  # the probe's own exit when the SDK did not throw
        raise ProbeError(_brief(res))

    return java_hash, java_refuses


def main() -> int:
    jar_path = ROOT / "java" / "target" / "simut-sdk-0.1.0.jar"
    if not jar_path.is_file():
        print(f"FAIL: JAR not found at {jar_path}. Run java/build_and_test.sh first.", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        probe_src = tmp / "ParityProbe.java"
        probe_src.write_text(JAVA_PROBE, encoding="utf-8")
        subprocess.run(
            ["javac", "--release", "17", "-cp", str(jar_path), "-d", str(tmp), str(probe_src)],
            check=True,
        )
        java_hash, java_refuses = make_java_sides(f"{jar_path}:{tmp}")
        failures = collect_failures(sha256_latin1, java_hash, java_refuses)

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    print(
        f"OK: check_sha256_parity ({len(TEST_INPUTS)} vetores idênticos Python↔Java, {len(EXPECTED_HASHES)} contra vetor "
        f"independente, U+00FF aceito e {len(REFUSED_INPUTS)} recusas acima do limite: U+0100 e U+20AC)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
