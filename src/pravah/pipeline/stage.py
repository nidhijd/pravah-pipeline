"""Deploys, rolls back, and recovers a release on one stage."""

import dataclasses
import logging
import os

from pravah import identity
from pravah.adapters import git, product_file, stage_file
from pravah.contracts import (
    Applying,
    Broken,
    CompletedOperation,
    DockerStage,
    Empty,
    GitRevision,
    Ok,
    Outcome,
    Pending,
    PredecessorProof,
    ProductName,
    ProductSpec,
    ProgramImage,
    Release,
    ReleaseId,
    Restored,
    Restoring,
    RollbackRequest,
    RunId,
    Snapshot,
    StageImages,
    StageRecord,
    StageResult,
    StageSpec,
)
from pravah.steps import check
from pravah.steps.deploy import DeployFailed, DockerDeploy

log = logging.getLogger(__name__)


def deploy(stage: StageSpec, release: Release, proof: PredecessorProof | None) -> StageResult:
    product = ProductName(os.environ["PRAVAH_PRODUCT"])
    run_id = RunId(os.environ["PRAVAH_RUN_ID"])
    request_key = os.environ["PRAVAH_REQUEST_KEY"]
    if not request_key or "\n" in request_key:
        raise ValueError("PRAVAH_REQUEST_KEY must be one nonempty line")
    operation_id = identity.operation_id_v1(product, stage.name, "deploy", request_key)
    snapshot = stage_file.load(product, stage.name)
    if (done := _completed(snapshot.record, operation_id)) is not None:
        return done
    if isinstance(snapshot.record, Applying | Restoring):
        recover(snapshot)
        snapshot = stage_file.load(product, stage.name)
        if (done := _completed(snapshot.record, operation_id)) is not None:
            return done

    rejected = StageResult("rejected", release.id, operation_id)
    if not isinstance(snapshot.record, Empty | Ok | Restored):
        return _reject(rejected, f"{stage.name} is {type(snapshot.record).__name__}")
    spec = product_file.load(product, GitRevision("HEAD"))
    if (reason := _unpromotable(spec, stage, release, proof)) is not None:
        return _reject(rejected, reason)
    target = _Target(spec, stage)
    images = snapshot.record.images
    if not target.matches(images.image):
        return _reject(rejected, f"{stage.name} is not running its recorded image list")

    starting = _release(images.image)
    pending = Pending(request_key, operation_id, "deploy", starting, release, None, target.identity, spec.revision, run_id)
    snapshot = stage_file.save(snapshot, Applying(images, pending))
    if (failure := _attempt(target, release)) is not None:
        log.warning("%s deploy of %s failed: %s", stage.name, release.id, failure)
        restore = dataclasses.replace(pending, restore_target=starting)
        return _restore(snapshot, restore, images, "recovered", target, detail=failure)
    if _digests(images.image) != _digests(release.images):
        images = StageImages(release.images, images.image, "deploy")
    stage_file.save(snapshot, Ok(images, _operation(pending, "passed", release.id)))
    return StageResult("passed", release.id, operation_id)


def rollback(request: RollbackRequest) -> StageResult:
    request_key = request.run_id
    operation_id = identity.operation_id_v1(request.product, request.stage, "rollback", request_key)
    snapshot = stage_file.load(request.product, request.stage)
    if (done := _completed(snapshot.record, operation_id)) is not None:
        return done

    rejected = StageResult("rejected", request.expected_release_id, operation_id)
    record = snapshot.record
    if not isinstance(record, Ok | Restored):
        return _reject(rejected, f"{request.stage} is {type(record).__name__}")
    images = record.images
    if images.image_origin != "deploy" or not images.previous_image:
        return _reject(rejected, f"{request.stage} has no deployed release to roll back from")
    current = _release(images.image)
    if current.id != request.expected_release_id:
        return _reject(rejected, f"{request.stage} runs {current.id}, not {request.expected_release_id}")
    spec = product_file.load(request.product, GitRevision("HEAD"))
    stage = next((s for s in spec.stages if s.name == request.stage), None)
    if stage is None:
        return _reject(rejected, f"{request.product} has no stage {request.stage}")
    target = _Target(spec, stage)
    if not target.matches(images.image):
        return _reject(rejected, f"{request.stage} is not running its recorded image list")

    previous = _release(images.previous_image)
    pending = Pending(request_key, operation_id, "rollback", current, previous, previous, target.identity, spec.revision, request.run_id)
    return _restore(snapshot, pending, StageImages(images.previous_image, images.image, "rollback"), "passed", target)


def recover(snapshot: Snapshot) -> StageResult:
    record = snapshot.record
    if not isinstance(record, Applying | Restoring):
        raise ValueError(f"{snapshot.stage} is {type(record).__name__}")
    spec = product_file.load(snapshot.product, GitRevision("HEAD"))
    stage = next(item for item in spec.stages if item.name == snapshot.stage)
    target = _Target(spec, stage)
    pending = record.pending
    if isinstance(record, Restoring):
        return _resume(snapshot, pending, target)
    try:
        observed = {program.name: program.digest for program in target.deployer.inspect(stage.target).programs}
    except DeployFailed as error:
        return _broken(snapshot, pending, str(error))
    if observed == _digests(pending.proposed_release.images):
        if (failure := _attempt(target, pending.proposed_release)) is None:
            return _succeed(snapshot, pending)
        return _restore(
            snapshot,
            dataclasses.replace(pending, restore_target=pending.starting_release),
            record.images,
            "recovered",
            target,
            detail=failure,
        )
    if observed == _digests(pending.starting_release.images):
        if pending.starting_release.images and _attempt(target, pending.starting_release) is not None:
            return _broken(snapshot, pending, f"{snapshot.stage} starting release failed verification")
        return _close(snapshot, pending)
    return _restore(snapshot, dataclasses.replace(pending, restore_target=pending.starting_release), record.images, "recovered", target)


class _Target:
    def __init__(self, spec: ProductSpec, stage: StageSpec):
        match stage:
            case DockerStage():
                self.deployer = DockerDeploy(spec.name, stage.name, spec.programs, stage.program_settings)
                self.identity = f"docker:{stage.target.host}"
            case _:
                raise NotImplementedError(f"{type(stage).__name__} is not implemented")
        self.stage = stage
        self.managed = tuple(p.name for p in spec.programs)
        self.checkouts = {p.name: git.checkout(p.repository) for p in spec.programs}

    def matches(self, images: tuple[ProgramImage, ...]) -> bool:
        observed = self.deployer.inspect(self.stage.target).programs
        return {p.name: p.digest for p in observed} == _digests(images)

    def attempt(self, release: Release) -> str | None:
        """Applies the release and runs the stage checks. Returns the failure, or None when it passed."""
        try:
            observed = self.deployer.apply(self.stage.target, release, self.managed).observed.programs
        except DeployFailed as error:
            return str(error)
        if {p.name: p.digest for p in observed} != _digests(release.images) or not all(p.ready for p in observed):
            return f"observed {observed} after applying {release.id}"
        if not release.images:
            return None
        result = check.run(self.stage.checks, self.stage.target, release, check.deadline_after(self.stage.timeout_seconds), self.checkouts)
        return None if result.passed else result.observation


def _attempt(target: _Target, release: Release) -> str | None:
    try:
        return target.attempt(release)
    except Exception as error:
        return str(error)


def _restore(snapshot: Snapshot, pending: Pending, restored: StageImages, outcome: Outcome, target: _Target, *, detail: str = "") -> StageResult:
    images = snapshot.record.images
    snapshot = stage_file.save(snapshot, Restoring(images, pending))
    release = pending.restore_target
    if release is None:
        return _broken(snapshot, pending, f"{snapshot.stage} has no restore target")
    if (failure := _attempt(target, release)) is not None:
        log.error("%s restore of %s failed: %s", snapshot.stage, release.id, failure)
        stage_file.save(snapshot, Broken(images, pending, _operation(pending, "broken", release.id)))
        return StageResult("broken", release.id, pending.operation_id, failure)
    operation = _operation(pending, outcome, release.id)
    stage_file.save(snapshot, Restored(restored, operation) if release.images else Empty(restored, operation))
    return StageResult(outcome, release.id, pending.operation_id, detail)


def _resume(snapshot: Snapshot, pending: Pending, target: _Target) -> StageResult:
    if pending.restore_target is None:
        return _broken(snapshot, pending, f"{snapshot.stage} has no restore target")
    if pending.kind == "rollback":
        restored = StageImages(pending.restore_target.images, pending.starting_release.images, "rollback")
        return _restore(snapshot, pending, restored, "passed", target)
    return _restore(snapshot, pending, snapshot.record.images, "recovered", target)


def _succeed(snapshot: Snapshot, pending: Pending) -> StageResult:
    images = snapshot.record.images
    if _digests(images.image) != _digests(pending.proposed_release.images):
        images = StageImages(pending.proposed_release.images, images.image, "deploy")
    stage_file.save(snapshot, Ok(images, _operation(pending, "passed", pending.proposed_release.id)))
    return StageResult("passed", pending.proposed_release.id, pending.operation_id)


def _close(snapshot: Snapshot, pending: Pending) -> StageResult:
    operation = _operation(pending, "recovered", pending.starting_release.id)
    record = Restored(snapshot.record.images, operation) if pending.starting_release.images else Empty(snapshot.record.images, operation)
    stage_file.save(snapshot, record)
    return StageResult("recovered", pending.starting_release.id, pending.operation_id)


def _broken(snapshot: Snapshot, pending: Pending, reason: str) -> StageResult:
    log.error("%s recovery failed: %s", snapshot.stage, reason)
    stage_file.save(snapshot, Broken(snapshot.record.images, pending, _operation(pending, "broken", pending.proposed_release.id)))
    return StageResult("broken", pending.proposed_release.id, pending.operation_id, reason)


def _unpromotable(spec: ProductSpec, stage: StageSpec, release: Release, proof: PredecessorProof | None) -> str | None:
    names = [s.name for s in spec.stages]
    if stage.name not in names or spec.stages[names.index(stage.name)] != stage:
        return f"{stage.name} differs from products/{spec.name}.yml at {spec.revision}"
    position = names.index(stage.name)
    if position == 0:
        return None
    if proof is None or proof.release_id != release.id:
        return f"{stage.name} needs proof that {names[position - 1]} passed {release.id}"
    previous = stage_file.load(spec.name, names[position - 1]).record
    if not isinstance(previous, Ok) or previous.last_operation.operation_id != proof.operation_id or previous.last_operation.release_id != release.id:
        return f"{names[position - 1]} is not ok for {release.id} and operation {proof.operation_id}"
    return None


def _completed(record: StageRecord, operation_id: str) -> StageResult | None:
    operation = getattr(record, "last_operation", None)
    if operation is None or operation.operation_id != operation_id:
        return None
    return StageResult(operation.outcome, operation.release_id, operation.operation_id)


def _reject(result: StageResult, reason: str) -> StageResult:
    log.warning("rejected: %s", reason)
    return StageResult(result.outcome, result.release_id, result.operation_id, reason)


def _operation(pending: Pending, outcome: Outcome, release_id: ReleaseId) -> CompletedOperation:
    return CompletedOperation(pending.request_key, pending.operation_id, pending.kind, outcome, release_id, pending.run_id)


def _release(images: tuple[ProgramImage, ...]) -> Release:
    return Release(identity.release_id_v1(images), 1, images)


def _digests(images: tuple[ProgramImage, ...]) -> dict[str, str]:
    return {i.name: i.ref.digest for i in images}
