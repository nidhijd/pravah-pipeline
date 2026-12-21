import unittest

from support import PRODUCTS, enter_products

from pravah.adapters import product_file
from pravah.contracts import DockerStage, DockerTarget, HealthCheck, ProgramSpec, Rebuild

DEMO = (PRODUCTS / "products" / "pravah-demo-service.yml").read_text(encoding="utf-8")


class ProductFileTest(unittest.TestCase):
    def load(self, text: str):
        enter_products(self, {"products/pravah-demo-service.yml": text.encode("utf-8")})
        return product_file.load("pravah-demo-service", "HEAD")

    def test_demo_templates_parse(self):
        enter_products(self)

        spec = product_file.load("pravah-demo-service", "HEAD")
        company = product_file.load_company("HEAD")

        self.assertEqual(spec.repositories, (Rebuild("company/pravah-demo-service"),))
        self.assertEqual(spec.programs, (ProgramSpec("web", "company/pravah-demo-service", (), "Dockerfile", "deploy/web.yml"),))
        self.assertEqual(
            spec.stages,
            (DockerStage("production", DockerTarget("pravah-runner"), (HealthCheck("http://127.0.0.1:8080/health", 200, 10),), 60),),
        )
        self.assertEqual(spec.pipeline_revision, "0" * 40)
        self.assertEqual(company.allowed_targets, ("docker",))

    def test_pin_with_rebuild_on_merge_is_rejected(self):
        text = DEMO.replace("rebuild_on_merge: true", f'rebuild_on_merge: true\n    pin: "{"a" * 40}"')

        with self.assertRaises(ValueError):
            self.load(text)

    def test_kubernetes_stage_is_not_implemented(self):
        text = DEMO.replace("deploy: docker\n    host: pravah-runner", "deploy: kubernetes\n    context: company\n    namespace: demo")

        with self.assertRaises(NotImplementedError):
            self.load(text)


if __name__ == "__main__":
    unittest.main()
