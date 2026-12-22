import hashlib
import os
import socket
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
        digest = "sha256:" + hashlib.sha256(b"pravah-demo api image").hexdigest()
        plan = BuildPlan(
            request=BuildRequest("demo", "manual-run", ".github/workflows/demo.yml", None),
            product_revision="1" * 40,
            company_revision="1" * 40,
            fingerprint="1:" + "2" * 64,
            workflow_revision="1" * 40,
            pipeline_revision="0" * 40,
            programs=(ProgramSpec("api", "company/pravah-demo-service", (), "Dockerfile", "deploy/api.yml"),),
            commits=(FrozenRepository("company/pravah-demo-service", COMMIT),),
        )
        result = ImageBuildResult("api", ImageRef("ghcr.io/company/demo/api", digest), plan.commits, COMMIT)

        release = build.assemble(plan, (result,))

        self.assertEqual(release.id, "1:" + hashlib.sha256(f"pravah-release-id 1\napi {digest}\n".encode("utf-8")).hexdigest())
        self.assertEqual(release.id_version, 1)

        with socket.socket() as bound:
            bound.bind(("127.0.0.1", 0))
            port = bound.getsockname()[1]
        app = subprocess.Popen(
            [sys.executable, str(DEMO_APP / "app.py")],
            env={**os.environ, "HOST": "127.0.0.1", "PORT": str(port)},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        for _ in range(500):
            if app.poll() is not None:
                self.fail("demo API exited before it became ready")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.01):
                    break
            except OSError:
                continue
        else:
            self.fail("demo API did not start")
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
