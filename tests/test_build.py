import importlib.util
import json
import os
import unittest
from pathlib import Path

import yaml
from support import enter_products, git, new_repository

from pravah.adapters import product_file
from pravah.contracts import ProgramName
from pravah.pipeline.build import image_path
from pravah.pipeline.generator import render

DIGEST = "sha256:" + "a" * 64
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_job.py"


def _build_job():
    spec = importlib.util.spec_from_file_location("build_job", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildJobTest(unittest.TestCase):
    def test_generated_workflow_builds_each_program_and_uploads_one_result(self):
        enter_products(self)
        spec = product_file.load("demo", "HEAD")
        company = product_file.load_company("HEAD")

        workflow = yaml.safe_load(render(spec, spec.pipeline_revision, company.ghcr_organization).text)
        build = workflow["jobs"]["build"]

        self.assertEqual(build["strategy"]["matrix"]["program"], ["web"])
        self.assertEqual(build["permissions"], {"contents": "read", "packages": "write"})
        self.assertEqual(build["runs-on"], "self-hosted")
        uses = [step.get("uses", "") for step in build["steps"]]
        self.assertTrue(any(item.startswith("docker/login-action@8aa5831fb8d48d8f76594c7ddde61ae58019f550") for item in uses))
        self.assertTrue(any(item.startswith("docker/setup-buildx-action@bb05f3f5519dd87d3ba754cc423b652a5edd6d2c") for item in uses))
        self.assertTrue(any(item.startswith("docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc") for item in uses))
        setup = next(step for step in build["steps"] if step.get("id") == "buildx")
        self.assertTrue(setup["uses"].startswith("docker/setup-buildx-action@bb05f3f5519dd87d3ba754cc423b652a5edd6d2c"))
        push = next(step for step in build["steps"] if step.get("id") == "push")
        self.assertEqual(push["with"]["builder"], "${{ steps.buildx.outputs.name }}")
        self.assertIn("push-by-digest=true", push["with"]["outputs"])
        self.assertEqual(push["with"]["context"], "${{ steps.prepare.outputs.context }}")
        self.assertEqual(push["with"]["file"], "${{ steps.prepare.outputs.file }}")
        upload = next(step for step in build["steps"] if str(step.get("uses", "")).startswith("actions/upload-artifact@"))
        self.assertEqual(upload["with"]["name"], "build-result-${{ matrix.program }}-${{ github.run_attempt }}")
        self.assertEqual(upload["with"]["path"], "${{ matrix.program }}.json")
        self.assertNotIn("exit 1", render(spec, spec.pipeline_revision, company.ghcr_organization).text)

    def test_prepare_checks_out_the_frozen_commit_and_names_the_program_dockerfile(self):
        clone = enter_products(self)
        source = clone / "sources" / "company" / "demo"
        first = new_repository(source, {"Dockerfile": b"FROM scratch\n", "deploy/web.yml": b"ports: []\n"})
        (source / "later.txt").write_text("later", encoding="utf-8")
        git(source, "add", "-A")
        git(source, "commit", "-q", "-m", "later")
        self._write_plan(first)
        output = clone / "github-output"
        os.environ["GITHUB_OUTPUT"] = str(output)
        self.addCleanup(os.environ.pop, "GITHUB_OUTPUT", None)

        summary = clone / "step-summary"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        self.addCleanup(os.environ.pop, "GITHUB_STEP_SUMMARY", None)

        _build_job().prepare(ProgramName("web"))

        self.assertEqual(git(source, "rev-parse", "HEAD"), first)
        written = output.read_text(encoding="utf-8")
        self.assertIn("context=sources/company/demo\n", written)
        self.assertIn("file=sources/company/demo/Dockerfile\n", written)
        self.assertIn("image=ghcr.io/company/demo/web\n", written)
        self.assertIn(f"org.opencontainers.image.revision={first}", written)
        self.assertIn("## Build web", summary.read_text(encoding="utf-8"))
        self.assertIn(first, summary.read_text(encoding="utf-8"))

    def test_record_writes_the_result_assemble_reads(self):
        clone = enter_products(self)
        source = clone / "sources" / "company" / "demo"
        commit = new_repository(source, {"Dockerfile": b"FROM scratch\n"})
        self._write_plan(commit)

        summary = clone / "step-summary"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        self.addCleanup(os.environ.pop, "GITHUB_STEP_SUMMARY", None)

        _build_job().record(ProgramName("web"), DIGEST)

        result = json.loads(Path("web.json").read_text(encoding="utf-8"))
        self.assertIn(DIGEST, summary.read_text(encoding="utf-8"))
        self.assertEqual(
            result,
            {
                "program": "web",
                "path": "ghcr.io/company/demo/web",
                "digest": DIGEST,
                "settings_revision": commit,
            },
        )
        self.assertEqual(image_path("company", "demo", ProgramName("web")), result["path"])

    def test_record_rejects_a_digest_that_is_not_sha256(self):
        clone = enter_products(self)
        source = clone / "sources" / "company" / "demo"
        commit = new_repository(source, {"Dockerfile": b"FROM scratch\n"})
        self._write_plan(commit)

        with self.assertRaises(SystemExit):
            _build_job().record(ProgramName("web"), "latest")

    def _write_plan(self, commit: str) -> None:
        Path("build-plan.json").write_text(
            json.dumps(
                {
                    "product": "demo",
                    "product_revision": git(Path.cwd(), "rev-parse", "HEAD"),
                    "company_revision": git(Path.cwd(), "rev-parse", "HEAD"),
                    "commits": [{"name": "company/demo", "commit": commit}],
                }
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
