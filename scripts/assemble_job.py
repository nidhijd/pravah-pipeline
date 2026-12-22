"""Assemble one release from image build results. Run from a pravah-products checkout."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah import summary
from pravah.adapters import product_file
from pravah.contracts import (
    BuildPlan,
    BuildRequest,
    CommitId,
    Digest,
    FrozenRepository,
    GitRevision,
    ImageBuildResult,
    ImageRef,
    ProductName,
    ProgramName,
    ProgramSpec,
    RepositoryName,
)
from pravah.pipeline import build


def main() -> None:
    plan_path = Path("build-plan.json")
    results_dir = Path("build-results")
    if not plan_path.is_file() or not results_dir.is_dir():
        raise SystemExit("assemble needs build-plan.json and build-results/ from the build job")
    raw = json.loads(plan_path.read_text(encoding="utf-8"))
    spec = product_file.load(ProductName(raw["product"]), GitRevision(raw["product_revision"]))
    plan = BuildPlan(
        request=BuildRequest(ProductName(raw["product"]), raw["event_key"], raw["workflow_path"], None),
        product_revision=GitRevision(raw["product_revision"]),
        company_revision=GitRevision(raw["company_revision"]),
        fingerprint=raw["fingerprint"],
        workflow_revision=GitRevision(raw["workflow_revision"]),
        pipeline_revision=GitRevision(raw["pipeline_revision"]),
        programs=spec.programs,
        commits=tuple(FrozenRepository(RepositoryName(item["name"]), CommitId(item["commit"])) for item in raw["commits"]),
    )
    results = []
    for path in sorted(results_dir.glob("*.json")):
        item = json.loads(path.read_text(encoding="utf-8"))
        results.append(
            ImageBuildResult(
                ProgramName(item["program"]),
                ImageRef(item["path"], Digest(item["digest"])),
                plan.commits,
                GitRevision(item["settings_revision"]),
            )
        )
    release = build.assemble(plan, tuple(results))
    payload = {
        "id": release.id,
        "id_version": release.id_version,
        "images": [
            {"name": image.name, "path": image.ref.path, "digest": image.ref.digest, "settings_revision": image.settings_revision}
            for image in release.images
        ],
    }
    text = json.dumps(payload)
    Path("release.json").write_text(text, encoding="utf-8")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"release={text}\n")
    _write_summary(raw["product"], release, raw["commits"])
    print(release.id)


def _write_summary(product: str, release, commits: list) -> None:
    lines = [
        f"## Assemble {product}",
        "",
        f"- Release: `{release.id}`",
    ]
    current = summary.current_run_line()
    if current:
        lines.append(current)
    lines.extend(["", "| Program | Image | Digest |", "| --- | --- | --- |"])
    for image in release.images:
        lines.append(f"| `{image.name}` | `{image.ref.path}` | `{image.ref.digest}` |")
    lines.extend(["", "| Repository | Commit |", "| --- | --- |"])
    for item in commits:
        url = summary.commit_url(item["name"], item["commit"])
        commit = f"[`{item['commit']}`]({url})" if url else f"`{item['commit']}`"
        lines.append(f"| `{item['name']}` | {commit} |")
    summary.write("\n".join(lines))


if __name__ == "__main__":
    main()
