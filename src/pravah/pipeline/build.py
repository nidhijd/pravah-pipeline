"""Freezes a build plan and assembles the built images into a release."""

from collections import Counter
from pathlib import Path

from pravah import identity
from pravah.adapters import git, product_file
from pravah.contracts import (
    BuildPlan,
    BuildRequest,
    CommitId,
    FrozenRepository,
    ImageBuildResult,
    Pinned,
    ProductName,
    ProductSpec,
    ProgramImage,
    ProgramName,
    Rebuild,
    Release,
    RepositorySpec,
    Version,
)


def image_path(organization: str, product: ProductName, program: ProgramName) -> str:
    return f"ghcr.io/{organization}/{product}/{program}"


def freeze(request: BuildRequest, spec: ProductSpec) -> BuildPlan:
    triggering = request.triggering
    if triggering is not None and Rebuild(triggering.repository) not in spec.repositories:
        raise ValueError(f"{triggering.repository} does not rebuild {spec.name}")
    company = product_file.load_company(spec.revision)
    commits = tuple(FrozenRepository(r.name, _select(r, triggering)) for r in spec.repositories)
    fingerprint = identity.fingerprint_v1(spec.pipeline_revision, company.ghcr_organization, product_file.raw(spec.name, spec.revision), commits)
    return BuildPlan(
        request=request,
        product_revision=spec.revision,
        company_revision=company.revision,
        fingerprint=fingerprint,
        workflow_revision=spec.revision,
        pipeline_revision=spec.pipeline_revision,
        programs=spec.programs,
        commits=commits,
    )


def assemble(plan: BuildPlan, results: tuple[ImageBuildResult, ...]) -> Release:
    counts = Counter(r.program for r in results)
    expected = {p.name for p in plan.programs}
    duplicate = sorted(name for name, count in counts.items() if count > 1)
    missing = sorted(expected - counts.keys())
    unexpected = sorted(counts.keys() - expected)
    if duplicate or missing or unexpected:
        raise ValueError(f"build results: duplicate {duplicate}, missing {missing}, unexpected {unexpected}")
    images = tuple(sorted((ProgramImage(r.program, r.ref, r.settings_revision) for r in results), key=lambda image: image.name))
    return Release(identity.release_id_v1(images), 1, images)


def _select(repository: RepositorySpec, triggering: Version | None) -> CommitId:
    checkout = git.checkout(repository.name)
    published = _published(checkout)
    if triggering is not None and triggering.repository == repository.name:
        commit = triggering.commit
    elif isinstance(repository, Pinned):
        commit = repository.pin
    else:
        main = git.text(["rev-list", "--first-parent", "origin/main"], cwd=checkout).split()
        commit = next((CommitId(c) for c in main if c in published), None)
        if commit is None:
            raise ValueError(f"{repository.name} has no published commit on main")
    if commit not in published:
        raise ValueError(f"{repository.name}: tag sha-{commit} does not point at {commit}")
    return commit


def _published(checkout: Path) -> set[str]:
    """Commits whose tag sha-<full commit id> points at that commit."""
    lines = git.text(["for-each-ref", "--format=%(refname:strip=2) %(objectname) %(*objectname)", "refs/tags/sha-*"], cwd=checkout).splitlines()
    published = set()
    for line in lines:
        tag, *objects = line.split()
        commit = objects[-1]
        if tag == f"sha-{commit}":
            published.add(commit)
    return published
