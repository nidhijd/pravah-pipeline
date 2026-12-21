"""Writes the generated workflow for one product in the current pravah-products checkout."""

from pathlib import Path

from pravah.adapters import git, product_file
from pravah.contracts import GitRevision
from pravah.pipeline.generator import render


def write(product: str) -> Path:
    product_path = Path("products", f"{product}.yml")
    if not product_path.is_file():
        raise SystemExit(f"{product_path} does not exist. The argument is the product name, and the file must be named products/<product>.yml.")
    revision = GitRevision(git.text(["rev-parse", "--verify", "HEAD^{commit}"]))
    spec = product_file.parse(product, product_path.read_bytes(), revision)
    company = product_file.parse_company(Path("company.yml").read_bytes(), revision)
    workflow = render(spec, spec.pipeline_revision, company.ghcr_organization)
    path = Path(workflow.filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(workflow.text.encode())
    return path
