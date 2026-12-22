import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  - puts src on sys.path
from support import enter_products, git

from pravah import summary


class SummaryTest(unittest.TestCase):
    def test_write_is_silent_without_a_summary_file(self):
        os.environ.pop("GITHUB_STEP_SUMMARY", None)
        summary.write("## ignored\n")

    def test_write_appends_markdown_to_the_job_summary(self):
        handle = tempfile.NamedTemporaryFile(delete=False)
        handle.close()
        path = Path(handle.name)
        self.addCleanup(path.unlink)
        os.environ["GITHUB_STEP_SUMMARY"] = str(path)
        self.addCleanup(os.environ.pop, "GITHUB_STEP_SUMMARY", None)

        summary.write("## Freeze demo")
        summary.write("## Assemble demo\n")

        self.assertEqual(path.read_text(encoding="utf-8"), "## Freeze demo\n## Assemble demo\n")

    def test_run_url_skips_a_non_numeric_run_id(self):
        os.environ["GITHUB_SERVER_URL"] = "https://github.com"
        self.addCleanup(os.environ.pop, "GITHUB_SERVER_URL", None)

        self.assertIsNone(summary.run_url("company/demo", "manual"))
        self.assertEqual(
            summary.run_url("company/demo", "42"),
            "https://github.com/company/demo/actions/runs/42",
        )


class AssembleSummaryTest(unittest.TestCase):
    def test_assemble_writes_the_release_id_and_image_digest(self):
        clone = enter_products(self)
        revision = git(clone, "rev-parse", "HEAD")
        digest = "sha256:" + "a" * 64
        Path("build-plan.json").write_text(
            json.dumps(
                {
                    "product": "demo",
                    "event_key": "manual",
                    "workflow_path": ".github/workflows/demo.yml",
                    "product_revision": revision,
                    "company_revision": revision,
                    "fingerprint": "1:" + "2" * 64,
                    "workflow_revision": revision,
                    "pipeline_revision": "1" * 40,
                    "commits": [{"name": "company/demo", "commit": "c" * 40}],
                }
            ),
            encoding="utf-8",
        )
        Path("build-results").mkdir()
        Path("build-results/web.json").write_text(
            json.dumps(
                {
                    "program": "web",
                    "path": "ghcr.io/company/demo/web",
                    "digest": digest,
                    "settings_revision": "c" * 40,
                }
            ),
            encoding="utf-8",
        )
        summary_path = clone / "step-summary"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary_path)
        self.addCleanup(os.environ.pop, "GITHUB_STEP_SUMMARY", None)
        script = Path(__file__).resolve().parents[1] / "scripts" / "assemble_job.py"
        spec = importlib.util.spec_from_file_location("assemble_job", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        module.main()

        written = summary_path.read_text(encoding="utf-8")
        release = json.loads(Path("release.json").read_text(encoding="utf-8"))
        self.assertIn(release["id"], written)
        self.assertIn(digest, written)
        self.assertIn("## Assemble demo", written)


if __name__ == "__main__":
    unittest.main()
