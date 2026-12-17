"""Tests for tools/release_notes.py."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import release_notes as rn  # noqa: E402


class ReleaseNotesTests(unittest.TestCase):
    def test_extracts_section_strips_history_and_rewrites_links(self) -> None:
        changelog = (
            "# Changelog\n\n"
            "## [0.2.1] — 2026-12-13\n\n"
            "Veja [SECURITY](SECURITY.md) e [MANUAL](docs/MANUAL.md#secao) e [externo](https://example.com).\n\n"
            "### Desenvolvimento antes da publicação\n"
            "Isso não entra na release.\n\n"
            "## [0.2.0] — 2026-12-10\n"
            "Anterior.\n"
        )
        out = rn.notes(changelog, "0.2.1")
        self.assertIsNotNone(out)
        assert out is not None
        self.assertIn("https://github.com/angeloINTJ/simut-sdk/blob/v0.2.1/SECURITY.md", out)
        self.assertIn("https://github.com/angeloINTJ/simut-sdk/blob/v0.2.1/docs/MANUAL.md#secao", out)
        self.assertIn("https://example.com", out)
        self.assertNotIn("Desenvolvimento antes da publicação", out)
        self.assertNotIn("Anterior.", out)

    def test_missing_or_empty_section_returns_none(self) -> None:
        changelog = "# Changelog\n\n## [0.2.1] — 2026-12-13\n\n## [0.2.0] — 2026-12-10\nOk.\n"
        self.assertIsNone(rn.notes(changelog, "9.9.9"))
        self.assertIsNone(rn.notes(changelog, "0.2.1"))

    def test_current_pom_version_has_non_empty_changelog_notes(self) -> None:
        pom = (ROOT / "java" / "pom.xml").read_text(encoding="utf-8")
        ver_match = re.search(r"<artifactId>simut-sdk</artifactId>\s*<version>([^<]+)</version>", pom)
        self.assertIsNotNone(ver_match)
        assert ver_match is not None
        version = ver_match.group(1).strip()
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        out = rn.notes(changelog, version)
        self.assertIsNotNone(out, f"CHANGELOG.md has no non-empty section for {version}")


if __name__ == "__main__":
    unittest.main()
