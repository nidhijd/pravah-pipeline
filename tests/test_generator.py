import unittest

import yaml
from support import enter_products

from pravah.adapters import product_file
from pravah.pipeline.generator import render


class GeneratorTest(unittest.TestCase):
    def test_validate_installs_pyyaml_before_checking_the_workflow(self):
        enter_products(self)
        spec = product_file.load("demo", "HEAD")
        company = product_file.load_company("HEAD")

        workflow = yaml.safe_load(render(spec, spec.pipeline_revision, company.ghcr_organization).text)
        runs = [step.get("run") for step in workflow["jobs"]["validate"]["steps"]]

        self.assertIn("pip install pyyaml", runs)
        self.assertLess(runs.index("pip install pyyaml"), runs.index("python pipeline/scripts/verify_workflow.py demo"))

        notify = workflow["jobs"]["notify-failure"]
        self.assertEqual(notify["if"], "${{ failure() }}")
        self.assertEqual(notify["runs-on"], "self-hosted")
        notify_run = next(step["run"] for step in notify["steps"] if "notify_failure.py" in step.get("run", ""))
        self.assertIn("notify_failure.py", notify_run)
        notify_env = next(step["env"] for step in notify["steps"] if "notify_failure.py" in step.get("run", ""))
        self.assertIn("PRAVAH_NOTIFICATION_WEBHOOK", notify_env)

        stage = workflow["jobs"]["stage-production"]
        self.assertEqual(stage["secrets"], "inherit")

        success = workflow["jobs"]["notify-success"]
        self.assertEqual(success["if"], "${{ success() }}")
        success_run = next(step["run"] for step in success["steps"] if "notify_success.py" in step.get("run", ""))
        self.assertIn("notify_success.py", success_run)
        success_env = next(step["env"] for step in success["steps"] if "notify_success.py" in step.get("run", ""))
        self.assertIn("needs.stage-production.outputs.release_id", success_env["PRAVAH_RELEASE_ID"])


if __name__ == "__main__":
    unittest.main()
