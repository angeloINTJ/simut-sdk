#!/usr/bin/env python3
"""Tests for tools/check_sha256_parity.py: collect_failures( ) with a faithful pair of sides and with mutated ones.

The gate needs the SDK's jar, which the other tools tests do not, so these cases give collect_failures( ) the Java
side as a Python function: a faithful one that mirrors SimutClient.sha256Latin1Hex (refuse above U+00FF, hash the
Latin-1 bytes), and mutants of it. A gate that only ever passes has not been shown to look; each mutant here is a
defect the gate must report, and the faithful pair is the control that it does not report everything.
"""

from __future__ import annotations

import hashlib
import sys
import unittest
from collections.abc import Callable
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import check_sha256_parity as parity  # noqa: E402


def latin1_bytes(plain: str, limit: int = 0xFF) -> bytes:
    """The bytes of a text, one per character, built by hand; a character above `limit` is refused as the SDK does."""
    if any(ord(c) > limit for c in plain):
        raise ValueError("above the limit")
    return bytes(ord(c) & 0xFF for c in plain)


def faithful_java_hash(plain: str) -> str:
    try:
        return hashlib.sha256(latin1_bytes(plain)).hexdigest()
    except ValueError as exc:
        raise parity.ProbeError("IllegalArgumentException") from exc


def faithful_java_refuses(plain: str) -> bool:
    return any(ord(c) > 0xFF for c in plain)


def java_with_limit(limit: int) -> tuple[Callable[[str], str], Callable[[str], bool]]:
    """The Java side of an SDK whose check is `> limit` instead of `> 0xFF`."""

    def java_hash(plain: str) -> str:
        try:
            return hashlib.sha256(latin1_bytes(plain, limit)).hexdigest()
        except ValueError as exc:
            raise parity.ProbeError("IllegalArgumentException") from exc

    def java_refuses(plain: str) -> bool:
        return any(ord(c) > limit for c in plain)

    return java_hash, java_refuses


def utf8_hash(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def wrong_off_the_vectors(plain: str) -> str:
    """A Java side that hashes right where EXPECTED_HASHES holds an independent vector and wrong on every other input.

    The vectors cannot see it, and neither can a codec check (the last digit is changed, not the encoding): only the
    comparison of the two sides can.
    """
    good = faithful_java_hash(plain)
    if plain in parity.EXPECTED_HASHES:
        return good
    return good[:-1] + ("0" if good[-1] != "0" else "1")


def run(
    py_hash: Callable[[str], str] = parity.sha256_latin1,
    java_hash: Callable[[str], str] = faithful_java_hash,
    java_refuses: Callable[[str], bool] = faithful_java_refuses,
) -> list[str]:
    return parity.collect_failures(py_hash, java_hash, java_refuses)


class FaithfulPairTests(unittest.TestCase):
    def test_the_real_simulator_function_and_a_faithful_java_agree(self) -> None:
        self.assertEqual(run(), [])

    def test_the_inputs_sit_on_the_two_sides_of_the_limit(self) -> None:
        # Guards the constants themselves: the probes are only a boundary while they hold exactly these code points.
        self.assertIn(0xFF, {ord(c) for c in parity.LIMIT_ACCEPTED})
        self.assertIn(parity.LIMIT_ACCEPTED, parity.TEST_INPUTS)
        refused = {ord(c) for text in parity.REFUSED_INPUTS for c in text if ord(c) > 0x7F}
        self.assertEqual(refused, {0x100, 0x20AC})

    def test_the_independent_vectors_are_not_produced_by_the_codec_under_test(self) -> None:
        expected = parity.EXPECTED_HASHES[parity.LIMIT_ACCEPTED]
        self.assertEqual(expected, hashlib.sha256(bytes([0x61, 0x62, 0x63, 0xFF, 0x31, 0x32, 0x33, 0x34])).hexdigest())
        self.assertNotEqual(expected, utf8_hash(parity.LIMIT_ACCEPTED), "UTF-8 would hash U+00FF as C3 BF")


class JavaSideMutantTests(unittest.TestCase):
    def test_java_that_accepts_u0100_is_reported(self) -> None:
        # `> 0x100` where the SDK says `> 0xFF`: every probe far above the limit still passes.
        java_hash, java_refuses = java_with_limit(0x100)
        failures = run(java_hash=java_hash, java_refuses=java_refuses)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("U+0100", failures[0])
        self.assertIn("Java aceitou", failures[0])

    def test_java_that_refuses_u00ff_is_reported(self) -> None:
        # `> 0xFE`: it refuses the last Latin-1 character, so a password with ÿ could never log in.
        java_hash, java_refuses = java_with_limit(0xFE)
        failures = run(java_hash=java_hash, java_refuses=java_refuses)
        self.assertTrue(any("U+00FF" in f and "Java" in f for f in failures), failures)

    def test_java_that_accepts_everything_is_reported_twice(self) -> None:
        java_hash, java_refuses = java_with_limit(0x10FFFF)
        failures = [f for f in run(java_hash=java_hash, java_refuses=java_refuses) if "Java aceitou" in f]
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(any("U+0100" in f for f in failures))
        self.assertTrue(any("U+20AC" in f for f in failures))

    def test_java_that_hashes_with_another_codec_is_reported(self) -> None:
        failures = run(java_hash=utf8_hash)
        self.assertTrue(any("difere" in f for f in failures), failures)

    def test_java_that_diverges_where_no_independent_vector_exists_is_reported(self) -> None:
        # EXPECTED_HASHES holds two inputs. For every other one, nothing but the comparison of the two sides can tell that
        # the SDK hashes differently from the simulator: a gate that stopped comparing (`if py != java` gone) would pass
        # this Java, because the two vectors it does hold are answered right. The message must be the comparison's own,
        # with both hashes, not the vector's: the vectors say "difere" too.
        off_the_vectors = [text for text in parity.TEST_INPUTS if text not in parity.EXPECTED_HASHES]
        self.assertGreaterEqual(len(off_the_vectors), 2, "the case needs inputs that have no independent vector")
        failures = run(java_hash=wrong_off_the_vectors)
        self.assertEqual(len(failures), len(off_the_vectors), failures)
        for failure in failures:
            self.assertIn("difere: py=", failure)
            self.assertIn("java=", failure)
        self.assertFalse(any("vetor independente" in f for f in failures), failures)

    def test_a_broken_probe_is_a_failure_and_not_a_pass(self) -> None:
        def crashing_refuses(plain: str) -> bool:
            raise parity.ProbeError("java saiu com código 2")

        failures = run(java_refuses=crashing_refuses)
        self.assertEqual(len(failures), len(parity.REFUSED_INPUTS), failures)
        self.assertTrue(all("sonda Java não respondeu" in f for f in failures))


class PythonSideMutantTests(unittest.TestCase):
    def test_python_that_replaces_instead_of_refusing_is_reported(self) -> None:
        def replacing(plain: str) -> str:
            return hashlib.sha256(plain.encode("latin-1", errors="replace")).hexdigest()

        failures = run(py_hash=replacing)
        self.assertEqual(len([f for f in failures if "Python aceitou" in f]), 2, failures)

    def test_python_that_refuses_u00ff_is_reported(self) -> None:
        def refuses_ff(plain: str) -> str:
            if "\u00ff" in plain:
                raise UnicodeEncodeError("latin-1", plain, 0, 1, "mutant")
            return parity.sha256_latin1(plain)

        failures = run(py_hash=refuses_ff)
        self.assertTrue(any("Python recusou" in f and "U+00FF" in f for f in failures), failures)

    def test_python_that_hashes_with_another_codec_is_reported(self) -> None:
        failures = run(py_hash=utf8_hash)
        self.assertTrue(any("difere" in f for f in failures), failures)


class SharedErrorTests(unittest.TestCase):
    def test_both_sides_wrong_the_same_way_are_caught_by_the_independent_vectors(self) -> None:
        # Python and Java both hash UTF-8: they agree with each other, which is what a parity gate alone would call a
        # pass. The vectors written out by hand are what they cannot both reproduce.
        failures = run(py_hash=utf8_hash, java_hash=utf8_hash)
        self.assertFalse(any("difere:" in f and "py=" in f for f in failures), "the two sides agree; this is not a mismatch")
        independent = [f for f in failures if "vetor independente" in f]
        self.assertEqual(len(independent), 2 * len(parity.EXPECTED_HASHES), failures)


if __name__ == "__main__":
    unittest.main()
