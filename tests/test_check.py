import os
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from support import FakeClock

from pravah.contracts import CommandCheck, DockerTarget, HealthCheck, Release
from pravah.steps import check

TARGET = DockerTarget("runner")
RELEASE = Release("1:" + "0" * 64, 1, ())
CHECKOUT = Path("sources", "company", "pravah-demo-service")


class CheckTestCase(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        for name, fake in (("_now", self.clock.now), ("_sleep", self.clock.sleep)):
            patcher = mock.patch.object(check, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_checks(self, checks, seconds):
        return check.run(checks, TARGET, RELEASE, self.clock.now() + timedelta(seconds=seconds), {"web": CHECKOUT})


class HealthCheckTest(CheckTestCase):
    def serve(self, status):
        requests = []

        def http_get(address, timeout):
            requests.append(address)
            return status

        patcher = mock.patch.object(check, "_http_get", http_get)
        patcher.start()
        self.addCleanup(patcher.stop)
        return requests

    def test_configured_status_passes(self):
        requests = self.serve(200)

        result = self.run_checks((HealthCheck("http://127.0.0.1:8080/health", 200, 7),), seconds=28)

        self.assertTrue(result.passed, result.observation)
        self.assertEqual(requests, ["http://127.0.0.1:8080/health"])
        self.assertEqual(self.clock.sleeps, [])

    def test_other_status_retries_every_retry_seconds_until_the_deadline(self):
        requests = self.serve(500)

        result = self.run_checks((HealthCheck("http://127.0.0.1:8080/health", 200, 7),), seconds=28)

        self.assertFalse(result.passed)
        self.assertEqual(self.clock.sleeps, [7, 7, 7, 7])
        self.assertEqual(len(requests), 5)


class CommandCheckTest(CheckTestCase):
    def exit_with(self, code):
        calls = []

        def execute(args, cwd, env, timeout):
            calls.append((args, cwd, env))
            return code

        patcher = mock.patch.object(check, "_execute", execute)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_exit_zero_passes_in_the_program_checkout_without_deploy_credentials(self):
        calls = self.exit_with(0)

        with mock.patch.dict(os.environ, {"KUBECONFIG": "/home/runner/.kube/config", "GITHUB_TOKEN": "secret"}):
            result = self.run_checks((CommandCheck("web", "scripts/ready.sh", 5),), seconds=10)

        self.assertTrue(result.passed, result.observation)
        [(args, cwd, env)] = calls
        self.assertEqual(args[-1], "scripts/ready.sh")
        self.assertEqual(cwd, CHECKOUT)
        self.assertNotIn("KUBECONFIG", env)
        self.assertNotIn("GITHUB_TOKEN", env)

    def test_exit_one_retries_every_retry_seconds_then_fails(self):
        calls = self.exit_with(1)

        result = self.run_checks((CommandCheck("web", "scripts/ready.sh", 5),), seconds=10)

        self.assertFalse(result.passed)
        self.assertEqual(self.clock.sleeps, [5, 5])
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
