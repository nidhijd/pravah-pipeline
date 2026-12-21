"""Fail if the committed workflow differs from the committed product file.

Run this from a pravah-products checkout. A release job uses it. It reads git, not uncommitted edits.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah.adapters import git, product_file
from pravah.pipeline.generator import verify, workflow_path


def main(argv: list[str]) -> None:
    if len(argv) != 1:
        raise SystemExit("usage: verify_workflow.py <product>")
    product = argv[0]
    spec = product_file.load(product, "HEAD")
    company = product_file.load_company("HEAD")
    path = workflow_path(spec.name)
    try:
        committed = git.run(["show", f"HEAD:{path}"]).decode("utf-8")
    except git.GitError as error:
        raise SystemExit(f"{path} is not in HEAD. Commit the product file and the generated workflow together.\n{error}") from error
    verify(spec, spec.pipeline_revision, company.ghcr_organization, committed)
    print(f"{path} matches products/{product}.yml")


if __name__ == "__main__":
    main(sys.argv[1:])
