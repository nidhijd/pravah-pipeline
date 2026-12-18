"""Versioned identities for releases, build fingerprints, and stage operations.

Each stored identity is `<version>:<lowercase hex SHA-256 of the payload>`.
"""

import hashlib
import re

from pravah.contracts import (
    FrozenRepository,
    GitRevision,
    OperationId,
    OperationKind,
    ProductName,
    ProgramImage,
    ReleaseId,
    StageName,
)

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def _stored_v1(payload: bytes) -> str:
    return "1:" + hashlib.sha256(payload).hexdigest()


def release_id_v1(images: tuple[ProgramImage, ...]) -> ReleaseId:
    """Release id version 1. Its payload bytes and stored form must never change."""
    lines = ["pravah-release-id 1\n"]
    for image in sorted(images, key=lambda image: image.name):
        if not _DIGEST.fullmatch(image.ref.digest):
            raise ValueError(f"{image.name}: digest {image.ref.digest!r} is not sha256: plus 64 lowercase hex digits")
        lines.append(f"{image.name} {image.ref.digest}\n")
    return ReleaseId(_stored_v1("".join(lines).encode("utf-8")))


def release_id(images: tuple[ProgramImage, ...], version: int = 1) -> ReleaseId:
    if version != 1:
        raise ValueError(f"unknown release id version {version}")
    return release_id_v1(images)


def fingerprint_v1(
    pipeline_revision: GitRevision,
    ghcr_organization: str,
    product_file: bytes,
    commits: tuple[FrozenRepository, ...],
) -> str:
    """Build fingerprint version 1. Its payload bytes and stored form must never change."""
    head = f"pravah-fingerprint 1\n{pipeline_revision}\n{ghcr_organization}\n".encode("utf-8")
    tail = "".join(f"{c.name} {c.commit}\n" for c in sorted(commits, key=lambda c: c.name)).encode("utf-8")
    return _stored_v1(head + product_file + tail)


def operation_id_v1(product: ProductName, stage: StageName, kind: OperationKind, request_key: str) -> OperationId:
    """Operation id version 1. Its payload bytes and stored form must never change."""
    payload = f"pravah-operation-id 1\n{product}\n{stage}\n{kind}\n{request_key}\n"
    return OperationId(_stored_v1(payload.encode("utf-8")))
