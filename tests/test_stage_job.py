import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from support import enter_products, git, new_repository

from pravah.adapters import product_file
from pravah.contracts import StageResult

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "stage_job.py"


def _stage_job():
    spec = importlib.util.spec_from_file_location("stage_job", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StageJobTest(unittest.TestCase):
    def test_stage_checks_out_each_program_repository_at_the_settings_revision(self):
        clone = enter_products(self)
        source = clone / "sources" / "company" / "demo"
        settings = new_repository(source, {"deploy/web.yml": b'ports:\n  - "8080:8080"\n'})
        (source / "later.txt").write_text("later", encoding="utf-8")
        git(source, "add", "-A")
        git(source, "commit", "-q", "-m", "later")
        spec = product_file.load("demo", "HEAD")
        release = {
            "id": "1:" + "0" * 64,
            "id_version": 1,
            "images": [
                {
                    "name": "web",
                    "path": "ghcr.io/company/demo/web",
                    "digest": "sha256:" + "a" * 64,
                    "settings_revision": settings,
                }
            ],
        }
        os.environ.update(
            {
                "PRAVAH_PRODUCT": "demo",
                "PRAVAH_STAGE": "production",
                "PRAVAH_RELEASE": json.dumps(release),
                "PRAVAH_RUN_ID": "run-1",
                "PRAVAH_REQUEST_KEY": "run-1",
            }
        )
        self.addCleanup(lambda: [os.environ.pop(name, None) for name in ("PRAVAH_PRODUCT", "PRAVAH_STAGE", "PRAVAH_RELEASE", "PRAVAH_RUN_ID", "PRAVAH_REQUEST_KEY")])

        summary = clone / "step-summary"
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        self.addCleanup(os.environ.pop, "GITHUB_STEP_SUMMARY", None)

        with mock.patch("pravah.pipeline.stage.deploy", return_value=StageResult("passed", release["id"], "op-1")):
            _stage_job().main()

        self.assertEqual(git(source, "rev-parse", "HEAD"), settings)
        self.assertEqual(spec.programs[0].repository, "company/demo")
        written = summary.read_text(encoding="utf-8")
        self.assertIn("## production", written)
        self.assertIn("`passed`", written)
        self.assertIn("`op-1`", written)

    def test_stage_failure_notifies_before_exiting(self):
        enter_products(self)
        release = {
            "id": "1:" + "0" * 64,
            "id_version": 1,
            "images": [
                {
                    "name": "web",
                    "path": "ghcr.io/company/demo/web",
                    "digest": "sha256:" + "a" * 64,
                    "settings_revision": "abc",
                }
            ],
        }
        os.environ.update(
            {
                "PRAVAH_PRODUCT": "demo",
                "PRAVAH_STAGE": "production",
                "PRAVAH_RELEASE": json.dumps(release),
                "PRAVAH_RUN_ID": "run-1",
                "PRAVAH_REQUEST_KEY": "run-1",
            }
        )
        self.addCleanup(lambda: [os.environ.pop(name, None) for name in ("PRAVAH_PRODUCT", "PRAVAH_STAGE", "PRAVAH_RELEASE", "PRAVAH_RUN_ID", "PRAVAH_REQUEST_KEY")])

        failed = StageResult("recovered", release["id"], "op-1", "check failed")
        module = _stage_job()
        with mock.patch.object(module, "_checkout_programs"):
            with mock.patch("pravah.pipeline.stage.deploy", return_value=failed):
                with mock.patch("pravah.notify.alert_failure", return_value="sent") as alert:
                    with self.assertRaises(SystemExit) as error:
                        module.main()
                    self.assertEqual(error.exception.code, 1)
        alert.assert_called_once()
        self.assertEqual(alert.call_args.kwargs["step"], "deploy")
        self.assertEqual(alert.call_args.kwargs["reason"], "check failed")


if __name__ == "__main__":
    unittest.main()
