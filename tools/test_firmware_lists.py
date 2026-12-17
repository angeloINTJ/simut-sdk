"""The firmware versions the simulator reproduces are written out by hand in four other places; these tests keep them equal.

- java/build_and_test.sh runs the Java integration suite once per version (run_integration "<version>" "<uid>"), each run
  with its own UID;
- examples/tomcat11-postgresql/run_e2e.py offers each version in --firmware;
- simulator/docker-compose.yml runs only versions the simulator reproduces, the newest among them;
- simulator/README.md lists the reproduced versions in the `--firmware` row of its flags table.

Why: on 2026-12-13 the simulator gained v3.1.1-pro, and nothing failed for a script that kept running only the older
versions; the Java suite's own version check had compared by name and was found only because 3.1.1-pro was added to
build_and_test.sh by hand. FIRMWARE_VERSIONS is read from the simulator's source text, not imported, so the check does
not depend on the simulator starting.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def simulator_versions(source: str) -> tuple[str, ...]:
    """FIRMWARE_VERSIONS as the simulator's source writes it."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FIRMWARE_VERSIONS" for t in node.targets):
            value = ast.literal_eval(node.value)
            assert isinstance(value, tuple) and all(isinstance(v, str) for v in value)
            return value
    raise AssertionError("simulator/simut_sim.py has no FIRMWARE_VERSIONS")


def integration_runs(script: str) -> list[tuple[str, str]]:
    """The (version, uid) pairs build_and_test.sh runs the integration suite with, in order."""
    return re.findall(r'^run_integration "([^"]+)" "([^"]+)"\s*$', script, flags=re.M)


def e2e_choices(source: str) -> list[str]:
    """The --firmware choices of run_e2e.py."""
    m = re.search(r'add_argument\("--firmware", choices=\[([^\]]*)\]', source)
    assert m, "run_e2e.py has no --firmware with choices"
    return re.findall(r'"([^"]+)"', m.group(1))


def compose_versions(text: str) -> list[str]:
    """The SIMUT_FIRMWARE of each service in docker-compose.yml."""
    services = yaml.safe_load(text)["services"]
    return [str(s["environment"]["SIMUT_FIRMWARE"]) for s in services.values()]


def sim_readme_versions(text: str) -> list[str]:
    """The firmware versions listed in the description cell of `--firmware` in simulator/README.md."""
    for line in text.splitlines():
        if line.lstrip().startswith("| `--firmware`"):
            desc = line.rstrip().rstrip("|").rsplit("|", 1)[-1]
            return re.findall(r"\b\d+\.\d+\.\d+-pro\b", desc)
    raise AssertionError("simulator/README.md has no `--firmware` table row")


def findings(
    versions: tuple[str, ...],
    runs: list[tuple[str, str]],
    choices: list[str],
    compose: list[str],
    readme_versions: list[str],
) -> list[str]:
    """What differs from the simulator's list, one line per problem."""
    out = []
    ran = [v for v, _ in runs]
    if sorted(ran) != sorted(versions):
        out.append(f"build_and_test.sh runs {ran}, the simulator reproduces {list(versions)}")
    uids = [u for _, u in runs]
    if len(set(uids)) != len(uids):
        out.append(f"build_and_test.sh repeats a UID: {uids}")
    if sorted(choices) != sorted(versions):
        out.append(f"run_e2e.py --firmware offers {choices}, the simulator reproduces {list(versions)}")
    if not set(compose) <= set(versions):
        out.append(f"docker-compose.yml runs {compose}, not all reproduced by the simulator {list(versions)}")
    if versions and versions[0] not in compose:
        out.append(f"docker-compose.yml does not run the newest version, {versions[0]}")
    if sorted(readme_versions) != sorted(versions):
        out.append(f"simulator/README.md --firmware lists {readme_versions}, the simulator reproduces {list(versions)}")
    return out


class FirmwareListsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.versions = simulator_versions((ROOT / "simulator" / "simut_sim.py").read_text(encoding="utf-8"))
        self.script = (ROOT / "java" / "build_and_test.sh").read_text(encoding="utf-8")
        self.e2e = (ROOT / "examples" / "tomcat11-postgresql" / "run_e2e.py").read_text(encoding="utf-8")
        self.compose = (ROOT / "simulator" / "docker-compose.yml").read_text(encoding="utf-8")
        self.sim_readme = (ROOT / "simulator" / "README.md").read_text(encoding="utf-8")

    def _findings(
        self,
        script: str | None = None,
        e2e: str | None = None,
        compose: str | None = None,
        sim_readme: str | None = None,
    ) -> list[str]:
        return findings(
            self.versions,
            integration_runs(script or self.script),
            e2e_choices(e2e or self.e2e),
            compose_versions(compose or self.compose),
            sim_readme_versions(sim_readme or self.sim_readme),
        )

    def test_the_five_lists_agree(self) -> None:
        self.assertGreaterEqual(len(self.versions), 2)
        self.assertEqual(self._findings(), [])

    def test_each_mutation_gives_exactly_one_finding(self) -> None:
        newest, oldest = self.versions[0], self.versions[-1]
        line = next(f'run_integration "{v}" "{u}"' for v, u in integration_runs(self.script) if v == newest)
        choices = re.search(r'add_argument\("--firmware", choices=\[[^\]]*\]', self.e2e)
        assert choices
        fewer = choices.group(0).replace(f', "{oldest}"', "").replace(f'"{oldest}", ', "")
        readme_row = next(r for r in self.sim_readme.splitlines() if r.lstrip().startswith("| `--firmware`"))
        mutated_row = readme_row.replace(f" ou `{oldest}`", "").replace(f"`{oldest}`, ", "")
        mutants = {
            "a version build_and_test.sh no longer runs": {"script": self.script.replace(line + "\n", "")},
            "two runs with the same UID": {"script": re.sub(r'(run_integration "[^"]+" )"[^"]+"', r'\1"SIMU000000000009"',
                                                            self.script)},
            "a version run_e2e.py no longer offers": {"e2e": self.e2e.replace(choices.group(0), fewer)},
            "the Compose file without the newest version": {"compose": self.compose.replace(f'"{newest}"', f'"{oldest}"')},
            "simulator/README.md without one version": {"sim_readme": self.sim_readme.replace(readme_row, mutated_row)},
        }
        original = {"script": self.script, "e2e": self.e2e, "compose": self.compose, "sim_readme": self.sim_readme}
        for name, change in mutants.items():
            with self.subTest(name):
                for key, text in change.items():
                    self.assertNotEqual(text, original[key], f"{name}: the mutation changed nothing")
                self.assertEqual(len(self._findings(**change)), 1, name)


if __name__ == "__main__":
    unittest.main()
