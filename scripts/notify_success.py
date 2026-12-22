"""Notify operators of a successful Pravah step. Run from a pravah-products checkout."""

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
    parser.add_argument("--release", default=os.environ.get("PRAVAH_RELEASE_ID", ""))
    args = parser.parse_args()
    if not args.product:
        raise SystemExit("set --product or PRAVAH_PRODUCT")
    if not args.release:
        raise SystemExit("set --release or PRAVAH_RELEASE_ID")
    company = product_file.load_company(GitRevision("HEAD"))
    stage = args.stage or None
    status = notify.alert_success(
        company.notification_channel,
        product=args.product,
        stage=stage,
        step=args.step,
        release_id=args.release,
    )
    channel = company.notification_channel
    if status == "skipped_no_webhook":
        print(
            f"::notice title=Success notification skipped::"
            f"No webhook for notification_channel `{channel}`. "
            f"Set repository secret `PRAVAH_NOTIFICATION_WEBHOOK`, runner env "
            f"PRAVAH_NOTIFICATION_WEBHOOK_{channel.upper().replace('-', '_')}, or PRAVAH_NOTIFICATION_WEBHOOK."
        )
    elif status == "failed":
        print(f"::warning title=Success notification failed::Webhook for `{channel}` returned an error.")
    else:
        print(f"::notice title=Success notification sent::Notified channel `{channel}`.")


if __name__ == "__main__":
    main()