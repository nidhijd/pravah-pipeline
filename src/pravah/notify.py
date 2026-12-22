"""Posts outcome alerts to the webhook for a company.yml notification_channel name."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Literal

from pravah import summary

_CHANNEL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

NotifyStatus = Literal["sent", "skipped_no_webhook", "failed"]


def webhook_for_channel(channel: str) -> str | None:
    if not _CHANNEL.fullmatch(channel):
        return None
    env_key = "PRAVAH_NOTIFICATION_WEBHOOK_" + channel.upper().replace("-", "_")
    return os.environ.get(env_key) or os.environ.get("PRAVAH_NOTIFICATION_WEBHOOK")


def failure_message(*, product: str, stage: str | None, step: str, reason: str, run_url: str | None) -> str:
    lines = [f"Pravah failure — {product}"]
    if stage:
        lines.append(f"Stage: {stage}")
    lines.append(f"Step: {step}")
    lines.append(f"Reason: {reason}")
    if run_url:
        lines.append(f"Run: {run_url}")
    return "\n".join(lines)


def success_message(*, product: str, stage: str | None, step: str, release_id: str, run_url: str | None) -> str:
    lines = [f"Pravah success — {product}"]
    if stage:
        lines.append(f"Stage: {stage}")
    lines.append(f"Step: {step}")
    lines.append(f"Release: {release_id}")
    if run_url:
        lines.append(f"Run: {run_url}")
    return "\n".join(lines)


def post(channel: str, text: str) -> bool:
    url = webhook_for_channel(channel)
    if not url:
        return False
    body = json.dumps({"text": text}).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def alert_failure(
    channel: str,
    *,
    product: str,
    stage: str | None,
    step: str,
    reason: str,
) -> NotifyStatus:
    """Sends a failure alert. Never raises."""
    url = webhook_for_channel(channel)
    if not url:
        return "skipped_no_webhook"
    text = failure_message(
        product=product,
        stage=stage,
        step=step,
        reason=reason,
        run_url=summary.run_url(),
    )
    return "sent" if post(channel, text) else "failed"


def alert_success(
    channel: str,
    *,
    product: str,
    stage: str | None,
    step: str,
    release_id: str,
) -> NotifyStatus:
    """Sends a success alert. Never raises."""
    url = webhook_for_channel(channel)
    if not url:
        return "skipped_no_webhook"
    text = success_message(
        product=product,
        stage=stage,
        step=step,
        release_id=release_id,
        run_url=summary.run_url(),
    )
    return "sent" if post(channel, text) else "failed"