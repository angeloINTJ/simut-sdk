#!/usr/bin/env python3
"""Print the release notes of one version: its CHANGELOG.md section, without the development history before it.

Used by .github/workflows/release.yml for the body of the GitHub release:
    python3 tools/release_notes.py 0.2.3 > notes.md
Exit codes: 0 notes printed; 1 CHANGELOG.md has no section for that version.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HISTORY = "### Desenvolvimento antes da publicação"


def section(changelog: str, version: str) -> str | None:
    """The text under `## [version]` up to the next `## [` heading, cut where the development history starts."""
    lines = changelog.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(f"## [{version}]")), None)
    if start is None:
        return None
    body: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## [") or line.startswith(HISTORY):
            break
        body.append(line)
    return "\n".join(body).strip()


def absolute_links(text: str, version: str) -> str:
    """A release body is read on its own page: a link relative to the repository must point at the files of the tag."""
    base = f"https://github.com/angeloINTJ/simut-sdk/blob/v{version}/"
    return re.sub(r"\]\((?!https?://|#)([^)]+)\)", lambda m: f"]({base}{m.group(1)})", text)


def notes(changelog: str, version: str) -> str | None:
    text = section(changelog, version)
    if not text:
        return None
    text = absolute_links(text, version)
    coordinates = (
        "\n\n### Como obter\n"
        f"- Maven Central: `io.github.angelointj:simut-sdk:{version}`.\n"
        "- Nesta release: o JAR, as fontes, o Javadoc, as assinaturas `.asc` e o `SHA256SUMS`. O build é reproduzível "
        "com o mesmo JDK: o mesmo commit gera os mesmos bytes. O `gh attestation verify <jar> --repo "
        "angeloINTJ/simut-sdk --signer-workflow angeloINTJ/simut-sdk/.github/workflows/release.yml` (`gh` 2.49.0 "
        "ou mais novo) confere que o JAR saiu deste workflow."
    )
    return text + coordinates + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: release_notes.py <version>", file=sys.stderr)
        return 2
    text = notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), argv[1])
    if text is None:
        print(f"CHANGELOG.md has no section for {argv[1]}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
