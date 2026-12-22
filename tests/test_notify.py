import json
import os
import unittest
from unittest import mock

from pravah import notify, summary


class NotifyTest(unittest.TestCase):
    def test_webhook_for_channel_uses_named_env_then_fallback(self):
        with mock.patch.dict(os.environ, {"PRAVAH_NOTIFICATION_WEBHOOK_DEMO": "https://example/demo", "PRAVAH_NOTIFICATION_WEBHOOK": "https://example/fallback"}):
            self.assertEqual(notify.webhook_for_channel("demo"), "https://example/demo")
        with mock.patch.dict(os.environ, {"PRAVAH_NOTIFICATION_WEBHOOK": "https://example/fallback"}, clear=True):
            self.assertEqual(notify.webhook_for_channel("demo"), "https://example/fallback")

    def test_post_sends_slack_json(self):
        captured: dict[str, object] = {}

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def urlopen(request, timeout=0):
            captured["url"] = request.full_url
            captured["body"] = request.data
            captured["timeout"] = timeout
            return Response()

        with mock.patch.dict(os.environ, {"PRAVAH_NOTIFICATION_WEBHOOK_DEMO": "https://hooks.example/webhook"}):
            with mock.patch("urllib.request.urlopen", urlopen):
                self.assertTrue(notify.post("demo", "hello"))
        self.assertEqual(captured["url"], "https://hooks.example/webhook")
        self.assertEqual(json.loads(captured["body"]), {"text": "hello"})

    def test_alert_failure_never_raises_and_skips_without_webhook(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                notify.alert_failure("demo", product="demo", stage="production", step="deploy", reason="check failed"),
                "skipped_no_webhook",
            )

    def test_failure_message_includes_run_url(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "org/repo", "GITHUB_RUN_ID": "42"}):
            text = notify.failure_message(product="demo", stage="production", step="deploy", reason="timeout", run_url=summary.run_url())
        self.assertIn("Stage: production", text)
        self.assertIn("org/repo/actions/runs/42", text)

    def test_success_message_includes_release(self):
        text = notify.success_message(
            product="pravah-demo",
            stage=None,
            step="pipeline",
            release_id="1:" + "a" * 64,
            run_url=None,
        )
        self.assertIn("Pravah success", text)
        self.assertIn("Release:", text)


if __name__ == "__main__":
    unittest.main()