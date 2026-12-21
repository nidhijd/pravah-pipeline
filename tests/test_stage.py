import os
import unittest
from unittest import mock

from support import FakeClock, FakeDocker, add_demo_checkout, enter_products

from pravah import identity
from pravah.adapters import product_file, stage_file
from pravah.contracts import ImageRef, Ok, ProgramImage, Release, Restored, RollbackRequest
from pravah.pipeline import stage
from pravah.steps import check, deploy

A = "sha256:" + "a" * 64
B = "sha256:" + "b" * 64
CONTAINER = "pravah-demo-service-production-web"


class StageTest(unittest.TestCase):
    def setUp(self):
        self.revision = add_demo_checkout(enter_products(self))
        self.docker = FakeDocker()
        self.clock = FakeClock()
        self.healthy: set[str] = set()
        fakes = (
            mock.patch.object(deploy, "_run", self.docker),
            mock.patch.object(check, "_now", self.clock.now),
            mock.patch.object(check, "_sleep", self.clock.sleep),
            mock.patch.object(check, "_http_get", lambda address, timeout: 200 if self.docker.digest(CONTAINER) in self.healthy else 500),
            mock.patch.dict(os.environ, {"PRAVAH_PRODUCT": "pravah-demo-service", "PRAVAH_RUN_ID": "run-1"}),
        )
        for fake in fakes:
            fake.start()
            self.addCleanup(fake.stop)
        self.production = product_file.load("pravah-demo-service", "HEAD").stages[0]

    def release(self, digest: str) -> Release:
        images = (ProgramImage("web", ImageRef("ghcr.io/company/demo/web", digest), self.revision),)
        return Release(identity.release_id(images), 1, images)

    def deploy(self, digest: str, request_key: str):
        with mock.patch.dict(os.environ, {"PRAVAH_REQUEST_KEY": request_key}):
            return stage.deploy(self.production, self.release(digest), None)

    def record(self):
        return stage_file.load("pravah-demo-service", "production").record

    def test_successful_deploy_moves_the_old_list_to_previous(self):
        self.healthy = {A, B}
        self.deploy(A, "first")

        result = self.deploy(B, "second")

        self.assertEqual(result.outcome, "passed")
        record = self.record()
        self.assertIsInstance(record, Ok)
        self.assertEqual(record.images.image, self.release(B).images)
        self.assertEqual(record.images.previous_image, self.release(A).images)
        self.assertEqual(record.images.image_origin, "deploy")
        self.assertEqual(self.docker.digest(CONTAINER), B)

    def test_failed_health_restores_the_starting_list(self):
        self.healthy = {A}
        self.deploy(A, "first")

        result = self.deploy(B, "second")

        self.assertEqual(result.outcome, "recovered")
        self.assertEqual(result.release_id, self.release(A).id)
        record = self.record()
        self.assertIsInstance(record, Restored)
        self.assertEqual(record.images.image, self.release(A).images)
        self.assertEqual(record.images.previous_image, ())
        self.assertEqual(self.docker.digest(CONTAINER), A)

    def test_rollback_swaps_once_and_the_same_request_does_not_swap_back(self):
        self.healthy = {A, B}
        self.deploy(A, "first")
        self.deploy(B, "second")
        request = RollbackRequest("pravah-demo-service", "production", self.release(B).id, "rollback-run-1")

        first = stage.rollback(request)
        commands = len(self.docker.commands)
        second = stage.rollback(request)

        self.assertEqual(first.outcome, "passed")
        self.assertEqual(second, first)
        self.assertEqual(len(self.docker.commands), commands)
        record = self.record()
        self.assertEqual(record.images.image, self.release(A).images)
        self.assertEqual(record.images.previous_image, self.release(B).images)
        self.assertEqual(record.images.image_origin, "rollback")
        self.assertEqual(self.docker.digest(CONTAINER), A)


if __name__ == "__main__":
    unittest.main()
