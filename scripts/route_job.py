"""Verify a publication event and dispatch the product workflows it affects.

Run from a pravah-products checkout after the pipeline library is on PYTHONPATH.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah.adapters import product_file
from pravah.contracts import CommitId, GitRevision, Publication, RepositoryName, RunId, Version
from pravah.pipeline import routing

_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
_COMMIT = re.compile(r"[0-9a-f]{40}")


def main() -> None:
    publication = _publication(json.loads(os.environ["PRAVAH_PUBLICATION"]))
    products = product_file.load_all(GitRevision("HEAD"))
    requests = routing.affected(publication, products)
    if not requests:
        print(f"no product rebuilds {publication.version.repository}@{publication.version.commit}")
        return
    for request in requests:
        _dispatch(request)
        print(request.product, request.workflow_path)


def _publication(data: dict) -> Publication:
    repository = data.get("repository", "")
    commit = data.get("commit", "")
    run_id = data.get("run_id", "")
    if _REPOSITORY.fullmatch(repository) is None:
        raise SystemExit(f"repository {repository!r} is not owner/name")
    if _COMMIT.fullmatch(commit) is None:
        raise SystemExit(f"commit {commit!r} is not a full git commit id")
    if not str(run_id):
        raise SystemExit("run_id is required")
    version = Version(RepositoryName(repository), CommitId(commit), f"sha-{commit}")
    return Publication(version, RunId(str(run_id)))


def _dispatch(request) -> None:
    workflow = Path(request.workflow_path).name
    command = ["gh", "workflow", "run", workflow, "--ref", "main"]
    if request.triggering is not None:
        command.extend(
            [
                "-f",
                f"repository={request.triggering.repository}",
                "-f",
                f"commit={request.triggering.commit}",
            ]
        )
    subprocess.run(command, check=True)


if __name__ == "__main__":
    main()