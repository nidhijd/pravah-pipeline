"""Build PRAVAH_PUBLICATION JSON for route_job.py.

Reads workflow_dispatch inputs or a repository_dispatch client_payload from the environment.
"""

import json
import os


def main() -> None:
    event = os.environ["GITHUB_EVENT_NAME"]
    if event == "workflow_dispatch":
        payload = {
            "repository": os.environ["INPUT_REPOSITORY"],
            "commit": os.environ["INPUT_COMMIT"],
            "run_id": os.environ.get("INPUT_RUN_ID") or "manual",
        }
    else:
        payload = json.loads(os.environ["EVENT_PAYLOAD"])

    serialized = json.dumps(payload)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"json={serialized}\n")
    print(serialized)


if __name__ == "__main__":
    main()