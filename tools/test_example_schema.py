#!/usr/bin/env python3
"""The DDL of docs/MANUAL.md §5 and the example's sql/schema.sql must not drift apart.

The example applies sql/schema.sql to a real PostgreSQL in its end-to-end run; the MANUAL shows the same three tables to
a reader who never runs it. Only the file is proven against a database, so the MANUAL's text must be in it verbatim.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANUAL = ROOT / "docs" / "MANUAL.md"
SCHEMA = ROOT / "examples" / "tomcat11-postgresql" / "sql" / "schema.sql"


def manual_ddl(text: str) -> str:
    """The first ```sql block after the MANUAL's schema heading."""
    match = re.search(r"### Esquema SQL sugerido para o PostgreSQL\n.*?```sql\n(.*?)```", text, re.S)
    if not match:
        raise AssertionError("docs/MANUAL.md has no ```sql block under 'Esquema SQL sugerido para o PostgreSQL'")
    return match.group(1)


class ManualSchemaTests(unittest.TestCase):
    def test_the_schema_file_carries_the_manual_ddl_verbatim(self) -> None:
        ddl = manual_ddl(MANUAL.read_text(encoding="utf-8"))
        self.assertEqual(ddl.count("CREATE TABLE"), 3, "the MANUAL's DDL should have its three tables")
        # assertTrue, not assertIn: on failure assertIn prints both files whole.
        self.assertTrue(ddl in SCHEMA.read_text(encoding="utf-8"), "sql/schema.sql no longer has the MANUAL's DDL as is")

    def test_a_changed_manual_ddl_is_noticed(self) -> None:
        # Control: one character changed in the MANUAL's DDL must break the containment above.
        ddl = manual_ddl(MANUAL.read_text(encoding="utf-8"))
        mutated = ddl.replace("VARCHAR(32)", "VARCHAR(33)", 1)
        self.assertNotEqual(mutated, ddl)
        self.assertFalse(mutated in SCHEMA.read_text(encoding="utf-8"), "a mutated DDL must not be found")


if __name__ == "__main__":
    unittest.main()
