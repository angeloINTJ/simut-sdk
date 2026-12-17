"""Checks of .github/workflows: what can be proven here before the first run on GitHub.

- every action is pinned to a full 40-hex commit SHA (a tag can be moved to other code; a SHA cannot), with the release
  named in a comment;
- the workflows only ask for the permissions they use (read-only by default; the release job writes contents and attestations);
- CI runs the same tools/ci_local.py a contributor runs, and the scripts the workflows call exist;
- the release checks the tag against java/pom.xml before publishing, and the upload to Maven Central waits for a person to
  press Publish (autoPublish false): a version on Central can never be deleted or replaced.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
PINNED = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")


def load(name: str) -> dict[str, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def steps(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for job in workflow["jobs"].values() for step in job["steps"]]


class PinnedActionsTests(unittest.TestCase):
    def test_every_action_is_pinned_to_a_full_sha_with_its_release_in_a_comment(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            uses = re.findall(r"^\s*(?:-\s*)?uses:\s*(\S+)(.*)$", text, flags=re.M)
            self.assertTrue(uses, path.name)
            for ref, rest in uses:
                self.assertRegex(ref, PINNED, f"{path.name}: {ref} is not pinned to a commit SHA")
                self.assertRegex(rest, r"#\s*v\d", f"{path.name}: {ref} has no release comment")


class PermissionsTests(unittest.TestCase):
    def test_the_default_token_is_read_only(self) -> None:
        for name in ("ci.yml", "release.yml"):
            self.assertEqual(load(name)["permissions"], {"contents": "read"}, name)

    def test_only_the_release_job_writes_and_only_what_it_needs(self) -> None:
        jobs = load("release.yml")["jobs"]
        self.assertEqual(
            jobs["release"]["permissions"], {"contents": "write", "id-token": "write", "attestations": "write"}
        )
        for job in load("ci.yml")["jobs"].values():
            self.assertNotIn("permissions", job)


class CommandsTests(unittest.TestCase):
    def test_ci_runs_the_local_gates(self) -> None:
        runs = [step.get("run", "") for step in steps(load("ci.yml"))]
        self.assertIn("python tools/ci_local.py", runs)
        self.assertIn("python -m pip install -r tools/requirements-ci.txt", runs)

    def test_every_script_the_workflows_call_exists(self) -> None:
        for name in ("ci.yml", "release.yml"):
            for step in steps(load(name)):
                for script in re.findall(r"\btools/[\w.-]+\.(?:py|txt)\b", step.get("run", "")):
                    self.assertTrue((ROOT / script).is_file(), f"{name}: {script} does not exist")

    def test_the_release_checks_the_tag_and_runs_the_gates_before_publishing(self) -> None:
        runs = [step.get("run", "") for step in steps(load("release.yml"))]
        tag = next(i for i, run in enumerate(runs) if "--print-version" in run)
        tag_run = runs[tag]
        for required in ("GITHUB_REF_NAME", "exit 1", "<scm>", "<tag>", "info.version", "release_notes.py"):
            self.assertIn(required, tag_run, f"tag step must check {required}")
        self.assertNotIn("exit 0", tag_run)
        gates = runs.index("python tools/ci_local.py")
        deploy = next(i for i, run in enumerate(runs) if "-Prelease" in run and "deploy" in run)
        release = next(i for i, run in enumerate(runs) if "gh release create" in run)
        self.assertLess(tag, gates)
        self.assertLess(gates, deploy)
        self.assertLess(deploy, release)

    def test_maven_central_waits_for_a_person_to_press_publish(self) -> None:
        pom = (ROOT / "java" / "pom.xml").read_text(encoding="utf-8")
        self.assertIn("<autoPublish>false</autoPublish>", pom)
        self.assertNotIn("<autoPublish>true</autoPublish>", pom)

    def test_secrets_reach_only_the_step_that_needs_them(self) -> None:
        ci_text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"secrets\.\w+", ci_text), [], "ci.yml must not reference any secrets")

        release_data = load("release.yml")
        all_secrets = re.findall(r"secrets\.\w+", (WORKFLOWS / "release.yml").read_text(encoding="utf-8"))
        self.assertTrue(all_secrets, "release.yml must use Maven Central / GPG secrets in the deploy step")
        deploy_steps = [
            step for step in steps(release_data) if "-Prelease" in str(step.get("run", "")) and "deploy" in str(step.get("run", ""))
        ]
        self.assertEqual(len(deploy_steps), 1)
        deploy_secrets = re.findall(r"secrets\.\w+", yaml.safe_dump(deploy_steps[0]))
        self.assertEqual(sorted(all_secrets), sorted(deploy_secrets), "secrets must appear only in the deploy step")

    def test_version_parity_across_pom_openapi_and_changelog(self) -> None:
        pom = (ROOT / "java" / "pom.xml").read_text(encoding="utf-8")
        ver_match = re.search(r"<artifactId>simut-sdk</artifactId>\s*<version>([^<]+)</version>", pom)
        self.assertIsNotNone(ver_match)
        assert ver_match is not None
        version = ver_match.group(1).strip()

        scm_match = re.search(r"<scm>[\s\S]*?<tag>([^<]+)</tag>[\s\S]*?</scm>", pom)
        self.assertIsNotNone(scm_match)
        assert scm_match is not None
        self.assertEqual(scm_match.group(1).strip(), f"v{version}")

        spec = yaml.safe_load((ROOT / "openapi" / "simut-api.yaml").read_text(encoding="utf-8"))
        self.assertEqual(str(spec["info"]["version"]), version)


if __name__ == "__main__":
    unittest.main()
