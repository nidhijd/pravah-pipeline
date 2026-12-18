"""Maps a published version to the build requests of the products it affects."""

from pravah.contracts import BuildRequest, ProductSpec, Publication, Rebuild
from pravah.pipeline.generator import workflow_path


def affected(publication: Publication, products: tuple[ProductSpec, ...]) -> tuple[BuildRequest, ...]:
    version = publication.version
    return tuple(
        BuildRequest(spec.name, f"{version.repository}\n{version.commit}", workflow_path(spec.name), version)
        for spec in products
        if Rebuild(version.repository) in spec.repositories
    )
