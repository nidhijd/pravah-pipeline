"""Deploy and check one stage. Run from a pravah-products checkout on the deployment runner."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah import notify, summary
from pravah.adapters import git, product_file, stage_file
from pravah.contracts import (
    CommitId,
    Digest,
    GitRevision,
    ImageRef,
    OperationId,
    PredecessorProof,
    ProductName,
    ProductSpec,
    ProgramImage,
    ProgramName,
    Release,
    ReleaseId,
    RepositoryName,
)
from pravah.pipeline import stage


def _release_payload(release: Release) -> str:
    return json.dumps(
        {
            "id": release.id,
            "id_version": release.id_version,
            "images": [
                {
                    "name": image.name,
                    "path": image.ref.path,
                    "digest": image.ref.digest,
                    "settings_revision": image.settings_revision,
                }
                for image in release.images
            ],
        }
    )


def main() -> None:
    product = ProductName(os.environ["PRAVAH_PRODUCT"])
    stage_name = os.environ["PRAVAH_STAGE"]
    raw = json.loads(os.environ["PRAVAH_RELEASE"])
    release = Release(
        ReleaseId(raw["id"]),
        raw["id_version"],
        tuple(
            ProgramImage(
                ProgramName(image["name"]),
                ImageRef(image["path"], Digest(image["digest"])),
                GitRevision(image["settings_revision"]),
            )
            for image in raw["images"]
        ),
    )
    spec = product_file.load(product, GitRevision("HEAD"))
    _checkout_programs(spec, release)
    pending = getattr(stage_file.load(product, stage_name).record, "pending", None)
    if pending is not None:
        for saved in (pending.starting_release, pending.proposed_release, pending.restore_target):
            if saved is not None:
                _checkout_programs(spec, saved)
    target = next(item for item in spec.stages if item.name == stage_name)
    proof = None
    predecessor = os.environ.get("PRAVAH_PREDECESSOR_OPERATION", "")
    if predecessor:
        proof = PredecessorProof(release.id, OperationId(predecessor))
    result = stage.deploy(target, release, proof)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"release={_release_payload(release)}\n")
            handle.write(f"release_id={release.id}\noperation_id={result.operation_id}\n")
    _write_summary(product, stage_name, release.id, result)
    print(result.outcome, result.release_id, result.operation_id)
    if result.outcome != "passed":
        _notify_stage_failure(product, stage_name, result)
        raise SystemExit(1)


def _notify_stage_failure(product: ProductName, stage_name: str, result) -> None:
    company = product_file.load_company(GitRevision("HEAD"))
    step = "validation" if result.outcome == "rejected" else "deploy"
    reason = result.detail or result.outcome
    status = notify.alert_failure(
        company.notification_channel,
        product=str(product),
        stage=stage_name,
        step=step,
        reason=reason,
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


def _write_summary(product: ProductName, stage_name: str, release_id: str, result) -> None:
    lines = [
        f"## {stage_name}",
        "",
        f"- Product: `{product}`",
        f"- Outcome: `{result.outcome}`",
        f"- Release: `{result.release_id}`",
        f"- Proposed release: `{release_id}`",
        f"- Operation: `{result.operation_id}`",
    ]
    if result.detail:
        lines.append(f"- Detail: {result.detail}")
    current = summary.current_run_line()
    if current:
        lines.append(current)
    if result.outcome == "recovered":
        lines.extend(["", "The stage restored the release that was running before this attempt."])
    elif result.outcome == "broken":
        lines.extend(["", "Recovery did not restore a verified release. Inspect the stage record and the target."])
    elif result.outcome == "rejected":
        lines.extend(["", "The stage refused this release. No deploy was applied."])
    summary.write("\n".join(lines))


def _checkout_programs(spec: ProductSpec, release: Release) -> None:
    programs = {program.name: program for program in spec.programs}
    for image in release.images:
        program = programs.get(image.name)
        if program is None:
            raise SystemExit(f"{image.name} is not a program in this product")
        _checkout(program.repository, CommitId(image.settings_revision))


def _checkout(repository: RepositoryName, commit: CommitId) -> None:
    path = git.checkout(repository)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        token = os.environ.get("GITHUB_TOKEN", "")
        url = f"https://x-access-token:{token}@github.com/{repository}.git" if token else f"https://github.com/{repository}.git"
        git.run(["clone", "--quiet", url, str(path)])
        git.run(["fetch", "--quiet", "--tags", "origin"], cwd=path)
    git.run(["checkout", "--quiet", "--detach", commit], cwd=path)
    head = git.text(["rev-parse", "HEAD"], cwd=path)
    if head != commit:
        raise SystemExit(f"{repository}: checked out {head}, expected frozen commit {commit}")


if __name__ == "__main__":
    main()
