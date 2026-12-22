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

from pravah import summary
from pravah.adapters import product_file
from pravah.contracts import CommitId, GitRevision, Publication, RepositoryName, RunId, Version
from pravah.pipeline import routing

_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
_COMMIT = re.compile(r"[0-9a-f]{40}")


def main() -> None:
    publication = _publication(json.loads(os.environ["PRAVAH_PUBLICATION"]))
    _verify_published(publication.version)
    products = product_file.load_all(GitRevision("HEAD"))
    requests = routing.affected(publication, products)
    if not requests:
        print(f"no product rebuilds {publication.version.repository}@{publication.version.commit}")
        _write_summary(publication, requests)
        return
    for request in requests:
        _dispatch(request)
        print(request.product, request.workflow_path)
    _write_summary(publication, requests)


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


def _verify_published(version: Version) -> None:
    repository = version.repository
    commit = version.commit
    tag = version.tag
    commit_result = subprocess.run(
        ["gh", "api", f"repos/{repository}/commits/{commit}"],
        capture_output=True,
        text=True,
    )
    if commit_result.returncode != 0:
        raise SystemExit(
            f"{repository} has no commit {commit}. "
            "Use the application merge commit from its Publish workflow, not a third-party Actions pin SHA."
        )
    tag_result = subprocess.run(
        ["gh", "api", f"repos/{repository}/git/matching-refs/tags/{tag}"],
        capture_output=True,
        text=True,
    )
    if tag_result.returncode != 0:
        raise SystemExit(f"could not read tags for {repository}: {tag_result.stderr.strip()}")
    refs = json.loads(tag_result.stdout)
    if not refs:
        raise SystemExit(
            f"{repository} is not published at {commit}: missing tag {tag}. "
            "Merge to the application main branch and wait for Publish to push the sha- tag."
        )


def _write_summary(publication: Publication, requests) -> None:
    version = publication.version
    lines = [
        "## Route",
        "",
        f"- Repository: `{version.repository}`",
        f"- Commit: `{version.commit}`",
        f"- Tag: `{version.tag}`",
    ]
    publish = summary.run_url(version.repository, publication.run_id)
    if publish:
        lines.append(f"- Publish run: [{publication.run_id}]({publish})")
    else:
        lines.append(f"- Publish run: `{publication.run_id}`")
    current = summary.current_run_line()
    if current:
        lines.append(current.replace("- Run:", "- Routing run:"))
    commit = summary.commit_url(version.repository, version.commit)
    if commit:
        lines.append(f"- Source: [{version.commit}]({commit})")
    lines.append("")
    if not requests:
        lines.append("No product rebuilds this repository.")
    else:
        lines.append("Dispatched:")
        lines.append("")
        for request in requests:
            lines.append(f"- `{request.product}` (`{request.workflow_path}`)")
    summary.write("\n".join(lines))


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