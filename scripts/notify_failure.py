"""Notify operators of a failed Pravah step. Run from a pravah-products checkout."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah import notify
from pravah.adapters import product_file
from pravah.contracts import GitRevision


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--product", default=os.environ.get("PRAVAH_PRODUCT", ""))
    parser.add_argument("--stage", default=os.environ.get("PRAVAH_STAGE", ""))
    parser.add_argument("--step", required=True)
    parser.add_argument("--reason", required=True)
    args = parser.parse_args()
    if not args.product:
        raise SystemExit("set --product or PRAVAH_PRODUCT")
    company = product_file.load_company(GitRevision("HEAD"))
    stage = args.stage or None
    status = notify.alert_failure(
        company.notification_channel,
        product=args.product,
        stage=stage,
        step=args.step,
        reason=args.reason,
    )
    channel = company.notification_channel
    if status == "skipped_no_webhook":
        print(
            f"::notice title=Failure notification skipped::"
            f"No webhook for notification_channel `{channel}`. "
            f"Set repository secret `PRAVAH_NOTIFICATION_WEBHOOK`, runner env "
            f"PRAVAH_NOTIFICATION_WEBHOOK_{channel.upper().replace('-', '_')}, or PRAVAH_NOTIFICATION_WEBHOOK."
        )
    elif status == "failed":
        print(f"::warning title=Failure notification failed::Webhook for `{channel}` returned an error.")
    else:
        print(f"::notice title=Failure notification sent::Notified channel `{channel}`.")


if __name__ == "__main__":
    main()