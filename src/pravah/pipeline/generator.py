"""Renders and verifies the release workflow derived from a product file."""

import difflib
from typing import Any

import yaml

from pravah.contracts import GitRevision, ProductName, ProductSpec, Workflow, WorkflowJob

_CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"  # v7.0.1
_SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"  # v7.1.0
_DOWNLOAD = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093"  # v4
_UPLOAD = "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"  # v4
_LOGIN = "docker/login-action@8aa5831fb8d48d8f76594c7ddde61ae58019f550"  # v4.8.0
_SETUP_BUILDX = "docker/setup-buildx-action@bb05f3f5519dd87d3ba754cc423b652a5edd6d2c"  # v4.2.0
_BUILD_PUSH = "docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc"  # v7.4.0


def workflow_path(product: ProductName) -> str:
    return f".github/workflows/{product}.yml"


def render(spec: ProductSpec, pipeline_revision: GitRevision, ghcr_organization: str) -> Workflow:
    def shared(name: str) -> str:
        return f"{ghcr_organization}/pravah-pipeline/.github/workflows/{name}.yml@{pipeline_revision}"

    jobs = [
        WorkflowJob("validate", (), None, None),
        WorkflowJob("freeze", ("validate",), shared("freeze"), None),
        WorkflowJob("build", ("freeze",), None, None),
        WorkflowJob("assemble", ("build",), shared("assemble"), None),
    ]
    extras: dict[str, dict[str, Any]] = {
        "validate": {
            "runs-on": "ubuntu-latest",
            "steps": [
                {"uses": _CHECKOUT},
                {
                    "uses": _CHECKOUT,
                    "with": {"repository": f"{ghcr_organization}/pravah-pipeline", "ref": pipeline_revision, "path": "pipeline"},
                },
                {"uses": _SETUP_PYTHON, "with": {"python-version": "3.12"}},
                {"run": "pip install pyyaml"},
                {"name": "Verify committed workflow", "run": f"python pipeline/scripts/verify_workflow.py {spec.name}"},
            ],
        },
        "freeze": {"with": {"product": spec.name, "repository": "${{ inputs.repository }}", "commit": "${{ inputs.commit }}"}},
        "build": {
            "name": "build ${{ matrix.program }}",
            "runs-on": "self-hosted",
            "permissions": {"contents": "read", "packages": "write"},
            "strategy": {"fail-fast": True, "matrix": {"program": [program.name for program in spec.programs]}},
            "steps": [
                {"uses": _CHECKOUT},
                {
                    "uses": _CHECKOUT,
                    "with": {"repository": f"{ghcr_organization}/pravah-pipeline", "ref": pipeline_revision, "path": "pipeline"},
                },
                {"uses": _SETUP_PYTHON, "with": {"python-version": "3.12"}},
                {"run": "pip install pyyaml"},
                {"uses": _DOWNLOAD, "with": {"name": "build-plan"}},
                {
                    "id": "prepare",
                    "env": {"PRAVAH_PROGRAM": "${{ matrix.program }}", "GITHUB_TOKEN": "${{ github.token }}"},
                    "run": "python pipeline/scripts/build_job.py prepare",
                },
                {
                    "uses": _LOGIN,
                    "with": {"registry": "ghcr.io", "username": "${{ github.actor }}", "password": "${{ github.token }}"},
                },
                {"id": "buildx", "uses": _SETUP_BUILDX},
                {
                    "id": "push",
                    "uses": _BUILD_PUSH,
                    "env": {"DOCKER_BUILD_RECORD_UPLOAD": "false"},
                    "with": {
                        "builder": "${{ steps.buildx.outputs.name }}",
                        "context": "${{ steps.prepare.outputs.context }}",
                        "file": "${{ steps.prepare.outputs.file }}",
                        "build-contexts": "${{ steps.prepare.outputs.build_contexts }}",
                        "labels": "${{ steps.prepare.outputs.labels }}",
                        "provenance": False,
                        "sbom": False,
                        "outputs": "type=registry,name=${{ steps.prepare.outputs.image }},push-by-digest=true,name-canonical=true,push=true",
                    },
                },
                {
                    "name": "Verify digest is readable",
                    "run": "docker buildx imagetools inspect ${{ steps.prepare.outputs.image }}@${{ steps.push.outputs.digest }}",
                },
                {
                    "env": {"PRAVAH_PROGRAM": "${{ matrix.program }}", "PRAVAH_DIGEST": "${{ steps.push.outputs.digest }}"},
                    "run": "python pipeline/scripts/build_job.py record",
                },
                {
                    "uses": _UPLOAD,
                    "with": {
                        "name": "build-result-${{ matrix.program }}-${{ github.run_attempt }}",
                        "path": "${{ matrix.program }}.json",
                        "if-no-files-found": "error",
                        "retention-days": 1,
                    },
                },
            ],
        },
        "assemble": {"with": {"product": spec.name}},
    }
    previous = "assemble"
    for stage in spec.stages:
        job_id = f"stage-{stage.name}"
        jobs.append(WorkflowJob(job_id, (previous,), shared("stage"), f"pravah:{spec.name}:{stage.name}"))
        inputs = {"product": spec.name, "stage": stage.name, "release": f"${{{{ needs.{previous}.outputs.release }}}}"}
        if previous != "assemble":
            inputs["predecessor_operation"] = f"${{{{ needs.{previous}.outputs.operation_id }}}}"
        extras[job_id] = {"name": stage.name, "permissions": {"contents": "write"}, "with": inputs, "secrets": "inherit"}
        previous = job_id

    notify_needs = tuple(job.job_id for job in jobs)
    last_job = previous
    jobs.append(WorkflowJob("notify-failure", notify_needs, None, None))
    jobs.append(WorkflowJob("notify-success", notify_needs, None, None))
    extras["notify-failure"] = {
        "if": "${{ failure() }}",
        "needs": list(notify_needs),
        "runs-on": "self-hosted",
        "steps": [
            {"uses": _CHECKOUT},
            {
                "uses": _CHECKOUT,
                "with": {
                    "repository": f"{ghcr_organization}/pravah-pipeline",
                    "ref": pipeline_revision,
                    "path": "pipeline",
                },
            },
            {"uses": _SETUP_PYTHON, "with": {"python-version": "3.12"}},
            {
                "env": {
                    "PRAVAH_PRODUCT": spec.name,
                    "PRAVAH_NOTIFICATION_WEBHOOK": "${{ secrets.PRAVAH_NOTIFICATION_WEBHOOK }}",
                },
                "run": (
                    "python pipeline/scripts/notify_failure.py "
                    f"--step pipeline --reason \"Product release failed; inspect the failed job in this workflow run.\""
                ),
            },
        ],
    }
    extras["notify-success"] = {
        "if": "${{ success() }}",
        "needs": list(notify_needs),
        "runs-on": "self-hosted",
        "steps": [
            {"uses": _CHECKOUT},
            {
                "uses": _CHECKOUT,
                "with": {
                    "repository": f"{ghcr_organization}/pravah-pipeline",
                    "ref": pipeline_revision,
                    "path": "pipeline",
                },
            },
            {"uses": _SETUP_PYTHON, "with": {"python-version": "3.12"}},
            {
                "env": {
                    "PRAVAH_PRODUCT": spec.name,
                    "PRAVAH_NOTIFICATION_WEBHOOK": "${{ secrets.PRAVAH_NOTIFICATION_WEBHOOK }}",
                    "PRAVAH_RELEASE_ID": f"${{{{ needs.{last_job}.outputs.release_id }}}}",
                },
                "run": "python pipeline/scripts/notify_success.py --step pipeline",
            },
        ],
    }

    document = {
        "name": spec.name,
        "on": {
            "workflow_dispatch": {
                "inputs": {
                    "repository": {"description": "Repository whose publication started this run", "required": False, "default": ""},
                    "commit": {"description": "Published commit of that repository", "required": False, "default": ""},
                }
            }
        },
        "permissions": {"contents": "read"},
        "jobs": {job.job_id: _body(job) | extras[job.job_id] for job in jobs},
    }
    header = f"# Generated by pravah-pipeline from products/{spec.name}.yml. Do not edit.\n"
    text = header + yaml.safe_dump(document, sort_keys=False, width=1000)
    return Workflow(workflow_path(spec.name), tuple(jobs), text)


def _body(job: WorkflowJob) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if job.needs:
        body["needs"] = list(job.needs)
    if job.concurrency is not None:
        body["concurrency"] = {"group": job.concurrency, "queue": "max", "cancel-in-progress": False}
    if job.uses is not None:
        body["uses"] = job.uses
    return body


def verify(spec: ProductSpec, pipeline_revision: GitRevision, ghcr_organization: str, committed: str) -> None:
    expected = render(spec, pipeline_revision, ghcr_organization).text
    if committed != expected:
        diff = "".join(difflib.unified_diff(committed.splitlines(True), expected.splitlines(True), "committed", "generated"))
        raise ValueError(f"{workflow_path(spec.name)} differs from the generated workflow:\n{diff}")
