import unittest

from support import FIXTURES, enter_products

from pravah.adapters import product_file
from pravah.contracts import CommitId, Publication, RepositoryName, RunId, Version
from pravah.pipeline import routing


class RoutingTest(unittest.TestCase):
    def test_publication_selects_products_that_rebuild_the_repository(self):
        enter_products(self)
        publication = Publication(
            Version(RepositoryName("company/demo"), CommitId("a" * 40), f"sha-{'a' * 40}"),
            RunId("publish-run"),
        )

        requests = routing.affected(publication, product_file.load_all("HEAD"))

        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].product, "demo")
        self.assertEqual(requests[0].triggering.repository, "company/demo")
        self.assertEqual(requests[0].workflow_path, ".github/workflows/demo.yml")

    def test_publication_ignores_products_without_rebuild_on_merge(self):
        solo = (
            (FIXTURES / "products" / "demo.yml")
            .read_text(encoding="utf-8")
            .replace("product: demo", "product: solo")
            .replace("rebuild_on_merge: true", "rebuild_on_merge: false")
        )
        enter_products(
            self,
            {
                "company.yml": (FIXTURES / "company.yml").read_bytes(),
                "products/solo.yml": solo.encode("utf-8"),
            },
        )
        publication = Publication(
            Version(RepositoryName("company/demo"), CommitId("b" * 40), f"sha-{'b' * 40}"),
            RunId("publish-run"),
        )

        self.assertEqual(routing.affected(publication, product_file.load_all("HEAD")), ())


if __name__ == "__main__":
    unittest.main()