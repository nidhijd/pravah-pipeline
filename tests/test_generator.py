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


if __name__ == "__main__":
    unittest.main()
