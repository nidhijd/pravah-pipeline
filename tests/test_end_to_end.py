import hashlib
import os
import subprocess
import sys
import unittest
from unittest import mock

from support import DEMO_APP

from pravah.contracts import (
    BuildPlan,
    BuildRequest,
    DockerTarget,
    FrozenRepository,
    HealthCheck,
    ImageBuildResult,
    ImageRef,
    ProgramSpec,
)
from pravah.pipeline import build
from pravah.steps import check

COMMIT = "c" * 40


class DemoAppEndToEndTest(unittest.TestCase):
    def test_live_demo_app_passes_its_health_check_for_an_assembled_release(self):
        digest = "sha256:" + hashlib.sha256(b"pravah-demo-service web image").hexdigest()
        plan = BuildPlan(
            request=BuildRequest("demo", "manual-run", ".github/workflows/demo.yml", None),
            product_revision="1" * 40,
            company_revision="1" * 40,
            fingerprint="1:" + "2" * 64,
            workflow_revision="1" * 40,
            pipeline_revision="0" * 40,
            programs=(ProgramSpec("web", "company/pravah-demo-service", (), "Dockerfile", "deploy/web.yml"),),
            commits=(FrozenRepository("company/pravah-demo-service", COMMIT),),
        )
        result = ImageBuildResult("web", ImageRef("ghcr.io/company/demo/web", digest), plan.commits, COMMIT)

        release = build.assemble(plan, (result,))

        self.assertEqual(release.id, "1:" + hashlib.sha256(f"pravah-release-id 1\nweb {digest}\n".encode("utf-8")).hexdigest())
        self.assertEqual(release.id_version, 1)

        app = subprocess.Popen(
            [sys.executable, str(DEMO_APP / "app.py")],
            env={**os.environ, "HOST": "127.0.0.1", "PORT": "0"},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(app.stdout.close)
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        port = int(app.stdout.readline().split()[-1])
        sleeps = []

        with mock.patch.object(check, "_sleep", sleeps.append):
            checked = check.run(
                (HealthCheck(f"http://127.0.0.1:{port}/health", 200, 1),),
                DockerTarget("runner"),
                release,
                check.deadline_after(30),
                {},
            )

        self.assertTrue(checked.passed, checked.observation)
        self.assertEqual(sleeps, [])


if __name__ == "__main__":
    unittest.main()
