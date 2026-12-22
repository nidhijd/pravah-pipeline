import unittest

from support import FIXTURES, enter_products

from pravah.adapters import product_file
from pravah.contracts import DockerStage, DockerTarget, HealthCheck, ProgramSpec, Rebuild

DEMO = (FIXTURES / "products" / "demo.yml").read_text(encoding="utf-8")


class ProductFileTest(unittest.TestCase):
    def load(self, text: str):
        enter_products(self, {"products/demo.yml": text.encode("utf-8")})
        return product_file.load("demo", "HEAD")

    def test_fixture_product_parses(self):
        enter_products(self)

        spec = product_file.load("demo", "HEAD")
        company = product_file.load_company("HEAD")

        self.assertEqual(spec.repositories, (Rebuild("company/demo"),))
        self.assertEqual(spec.programs, (ProgramSpec("web", "company/demo", (), "Dockerfile", "deploy/web.yml"),))
        self.assertEqual(
            spec.stages,
            (DockerStage("production", DockerTarget("runner"), (HealthCheck("http://127.0.0.1:8080/health", 200, 10),), 60, ()),),
        )
        self.assertEqual(spec.pipeline_revision, "1" * 40)
        self.assertEqual(company.allowed_targets, ("docker",))
        self.assertEqual(company.ghcr_organization, "company")

    def test_pin_with_rebuild_on_merge_is_rejected(self):
        text = DEMO.replace("rebuild_on_merge: true", f'rebuild_on_merge: true\n    pin: "{"a" * 40}"')

        with self.assertRaises(ValueError):
            self.load(text)

    def test_kubernetes_stage_is_not_implemented(self):
        text = DEMO.replace("deploy: docker\n    host: runner", "deploy: kubernetes\n    context: company\n    namespace: demo")

        with self.assertRaises(NotImplementedError):
            self.load(text)


if __name__ == "__main__":
    unittest.main()
