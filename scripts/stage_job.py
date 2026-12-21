"""Deploy and check one stage. Run from a pravah-products checkout on the deployment runner."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah.adapters import product_file
from pravah.contracts import (
    Digest,
    GitRevision,
    ImageRef,
    OperationId,
    PredecessorProof,
    ProductName,
    ProgramImage,
    ProgramName,
    Release,
    ReleaseId,
)
from pravah.pipeline import stage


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
    target = next(item for item in spec.stages if item.name == stage_name)
    proof = None
    predecessor = os.environ.get("PRAVAH_PREDECESSOR_OPERATION", "")
    if predecessor:
        proof = PredecessorProof(release.id, OperationId(predecessor))
    result = stage.deploy(target, release, proof)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"release={release.id}\noperation_id={result.operation_id}\n")
    print(result.outcome, result.release_id, result.operation_id)
    if result.outcome != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
