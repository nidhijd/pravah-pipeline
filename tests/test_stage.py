import os
import unittest
from pathlib import Path
from unittest import mock

from support import FakeClock, FakeDocker, add_program_checkout, enter_products, git

from pravah import identity
from pravah.adapters import product_file, stage_file
from pravah.contracts import Applying, Empty, GitRevision, ImageRef, Ok, OperationId, Pending, ProgramImage, Release, Restored, RollbackRequest, RunId
from pravah.pipeline import stage
from pravah.steps import check, deploy

A = "sha256:" + "a" * 64
B = "sha256:" + "b" * 64
CONTAINER = "demo-production-web"


class StageTest(unittest.TestCase):
    def setUp(self):
        self.revision = add_program_checkout(enter_products(self))
        self.docker = FakeDocker()
        self.clock = FakeClock()
        self.healthy: set[str] = set()
        fakes = (
            mock.patch.object(deploy, "_run", self.docker),
            mock.patch.object(check, "_now", self.clock.now),
            mock.patch.object(check, "_sleep", self.clock.sleep),
            mock.patch.object(check, "_http_get", lambda address, timeout: 200 if self.docker.digest(CONTAINER) in self.healthy else 500),
            mock.patch.dict(os.environ, {"PRAVAH_PRODUCT": "demo", "PRAVAH_RUN_ID": "run-1"}),
        )
        for fake in fakes:
            fake.start()
            self.addCleanup(fake.stop)
        self.production = product_file.load("demo", "HEAD").stages[0]

    def release(self, digest: str) -> Release:
        images = (ProgramImage("web", ImageRef("ghcr.io/company/demo/web", digest), self.revision),)
        return Release(identity.release_id(images), 1, images)

    def deploy(self, digest: str, request_key: str):
        with mock.patch.dict(os.environ, {"PRAVAH_REQUEST_KEY": request_key}):
            return stage.deploy(self.production, self.release(digest), None)

    def record(self):
        return stage_file.load("demo", "production").record

    def test_stage_records_are_written_to_the_deployments_branch(self):
        root = Path.cwd()
        main_before = git(root, "rev-parse", "origin/main")
        deployments_before = git(root, "ls-remote", "origin", "refs/heads/deployments").split()[0]
        self.healthy = {A}

        result = self.deploy(A, "first")

        self.assertEqual(result.outcome, "passed")
        self.assertEqual(git(root, "ls-remote", "origin", "refs/heads/main").split()[0], main_before)
        self.assertNotEqual(git(root, "ls-remote", "origin", "refs/heads/deployments").split()[0], deployments_before)
        self.assertIsInstance(self.record(), Ok)

    def test_missing_deployments_branch_is_refused(self):
        git(Path.cwd(), "push", "-q", "origin", ":refs/heads/deployments")

        with self.assertRaisesRegex(RuntimeError, "deployments branch"):
            stage_file.load("demo", "production")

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
        self.assertTrue(result.detail)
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
        request = RollbackRequest("demo", "production", self.release(B).id, "rollback-run-1")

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

    def test_unexpected_apply_error_restores_the_starting_list(self):
        self.healthy = {A}
        self.deploy(A, "first")
        apply = deploy.DockerDeploy.apply

        def fail_once(deployer, target, desired, managed):
            if desired.images == self.release(B).images and self.docker.digest(CONTAINER) == A:
                raise NotADirectoryError("sources/company/demo")
            return apply(deployer, target, desired, managed)

        with mock.patch.object(deploy.DockerDeploy, "apply", fail_once):
            result = self.deploy(B, "second")

        self.assertEqual(result.outcome, "recovered")
        self.assertIsInstance(self.record(), Restored)
        self.assertEqual(self.docker.digest(CONTAINER), A)

    def test_interrupted_applying_is_closed_before_a_new_deploy(self):
        self.healthy = {B}
        self._leave_applying(B, "interrupted")

        result = self.deploy(B, "retry")

        self.assertEqual(result.outcome, "passed")
        record = self.record()
        self.assertIsInstance(record, Ok)
        self.assertEqual(record.images.image, self.release(B).images)
        self.assertEqual(self.docker.digest(CONTAINER), B)

    def test_rerun_of_an_interrupted_first_deploy_closes_the_attempt(self):
        self._leave_applying(B, "run-1")

        result = self.deploy(B, "run-1")

        self.assertEqual(result.outcome, "recovered")
        self.assertIsInstance(self.record(), Empty)
        self.assertIsNone(self.docker.digest(CONTAINER))

    def _leave_applying(self, digest: str, request_key: str) -> None:
        snapshot = stage_file.load("demo", "production")
        spec = product_file.load("demo", "HEAD")
        proposed = self.release(digest)
        pending = Pending(
            request_key,
            OperationId(identity.operation_id_v1("demo", "production", "deploy", request_key)),
            "deploy",
            self.release_from(snapshot.record.images.image),
            proposed,
            None,
            "docker:runner",
            GitRevision(spec.revision),
            RunId(request_key),
        )
        stage_file.save(snapshot, Applying(snapshot.record.images, pending))

    def release_from(self, images):
        return Release(identity.release_id(images), 1, images)


if __name__ == "__main__":
    unittest.main()
