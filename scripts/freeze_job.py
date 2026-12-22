"""Freeze one product release. Run from a pravah-products checkout."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah import summary
from pravah.adapters import git, product_file
from pravah.contracts import BuildRequest, CommitId, GitRevision, ProductName, RepositoryName, RunId, Version
from pravah.pipeline import build
from pravah.pipeline.generator import workflow_path


def main() -> None:
    product = ProductName(os.environ["PRAVAH_PRODUCT"])
    spec = product_file.load(product, GitRevision("HEAD"))
    repository = os.environ.get("PRAVAH_REPOSITORY", "")
    commit = os.environ.get("PRAVAH_COMMIT", "")
    triggering = None
    if repository or commit:
        if not repository or not commit:
            raise SystemExit("repository and commit must both be set, or both be empty")
        triggering = Version(RepositoryName(repository), CommitId(commit), f"sha-{commit}")
    request = BuildRequest(product, os.environ["PRAVAH_RUN_ID"], workflow_path(product), triggering)
    for repo in spec.repositories:
        checkout = git.checkout(repo.name)
        if not checkout.exists():
            checkout.parent.mkdir(parents=True, exist_ok=True)
            token = os.environ.get("GITHUB_TOKEN", "")
            url = f"https://x-access-token:{token}@github.com/{repo.name}.git" if token else f"https://github.com/{repo.name}.git"
            git.run(["clone", "--quiet", url, str(checkout)])
            git.run(["fetch", "--quiet", "--tags", "origin"], cwd=checkout)
    plan = build.freeze(request, spec)
    payload = {
        "product": plan.request.product,
        "event_key": plan.request.event_key,
        "workflow_path": plan.request.workflow_path,
        "product_revision": plan.product_revision,
        "company_revision": plan.company_revision,
        "fingerprint": plan.fingerprint,
        "workflow_revision": plan.workflow_revision,
        "pipeline_revision": plan.pipeline_revision,
        "commits": [{"name": item.name, "commit": item.commit} for item in plan.commits],
    }
    Path("build-plan.json").write_text(json.dumps(payload), encoding="utf-8")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"plan={json.dumps(payload)}\n")
    _write_summary(plan, triggering)
    print(plan.fingerprint)


def _write_summary(plan, triggering: Version | None) -> None:
    lines = [
        f"## Freeze {plan.request.product}",
        "",
        f"- Fingerprint: `{plan.fingerprint}`",
        f"- Product revision: `{plan.product_revision}`",
        f"- Company revision: `{plan.company_revision}`",
        f"- Workflow revision: `{plan.workflow_revision}`",
        f"- Pipeline revision: `{plan.pipeline_revision}`",
    ]
    if triggering is None:
        lines.append("- Trigger: latest published commits")
    else:
        commit = summary.commit_url(triggering.repository, triggering.commit)
        source = f"[{triggering.commit}]({commit})" if commit else f"`{triggering.commit}`"
        lines.append(f"- Trigger: `{triggering.repository}` @ {source}")
    current = summary.current_run_line()
    if current:
        lines.append(current)
    lines.extend(["", "| Repository | Commit |", "| --- | --- |"])
    for item in plan.commits:
        url = summary.commit_url(item.name, item.commit)
        commit = f"[`{item.commit}`]({url})" if url else f"`{item.commit}`"
        lines.append(f"| `{item.name}` | {commit} |")
    summary.write("\n".join(lines))


if __name__ == "__main__":
    main()
