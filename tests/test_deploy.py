import unittest
from unittest import mock

from support import FIXTURES, FakeDocker, add_program_checkout, enter_products, new_repository

from pravah.contracts import (
    DockerTarget,
    ImageRef,
    KubernetesTarget,
    ObservedProgram,
    ObservedRelease,
    ProgramImage,
    ProgramSpec,
    Release,
    VmTarget,
)
from pravah.steps import deploy

DIGEST = "sha256:" + "c" * 64
WEB = ProgramSpec("web", "company/demo", (), "Dockerfile", "deploy/web.yml")


class DockerDeployTest(unittest.TestCase):
    def test_apply_runs_the_platform_named_container_from_the_digest(self):
        revision = add_program_checkout(enter_products(self))
        docker = FakeDocker()
        release = Release("1:" + "0" * 64, 1, (ProgramImage("web", ImageRef("ghcr.io/company/demo/web", DIGEST), revision),))

        with mock.patch.object(deploy, "_run", docker):
            result = deploy.DockerDeploy("demo", "production", (WEB,)).apply(DockerTarget("runner"), release, ("web",))

        reference = f"ghcr.io/company/demo/web@{DIGEST}"
        self.assertIn(["docker", "--context", "runner", "pull", reference], docker.commands)
        self.assertIn(
            ["docker", "--context", "runner", "run", "-d", "--name", "demo-production-web", "--restart", "unless-stopped", "-p", "8080:8080", reference],
            docker.commands,
        )
        self.assertEqual(result.observed, ObservedRelease((ObservedProgram("web", DIGEST, True),)))

    def test_program_settings_override_default_ports(self):
        clone = enter_products(self)
        checkout = clone / "sources" / "company" / "demo"
        revision = new_repository(
            checkout,
            {
                "deploy/web.yml": (FIXTURES / "deploy" / "web.yml").read_bytes(),
                "deploy/web-preprod.yml": b'ports:\n  - "9081:80"\n',
            },
        )
        docker = FakeDocker()
        release = Release("1:" + "0" * 64, 1, (ProgramImage("web", ImageRef("ghcr.io/company/demo/web", DIGEST), revision),))
        deployer = deploy.DockerDeploy("demo", "pre-prod", (WEB,), (("web", "deploy/web-preprod.yml"),))

        with mock.patch.object(deploy, "_run", docker):
            deployer.apply(DockerTarget("pre"), release, ("web",))

        self.assertIn(
            ["docker", "--context", "pre", "run", "-d", "--name", "demo-pre-prod-web", "--restart", "unless-stopped", "-p", "9081:80", f"ghcr.io/company/demo/web@{DIGEST}"],
            docker.commands,
        )

    def test_vm_and_kubernetes_are_not_implemented(self):
        release = Release("1:" + "0" * 64, 1, ())
        cases = (
            (deploy.VmDeploy(), VmTarget("vm-host", ("web",))),
            (deploy.KubernetesDeploy(), KubernetesTarget("company", "demo")),
        )
        for deployer, target in cases:
            with self.subTest(type(deployer).__name__):
                with self.assertRaises(NotImplementedError):
                    deployer.inspect(target)
                with self.assertRaises(NotImplementedError):
                    deployer.apply(target, release, ("web",))


if __name__ == "__main__":
    unittest.main()
