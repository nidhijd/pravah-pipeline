"""Reads and writes the record for one stage of one product on the deployments branch."""

import dataclasses
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

from pravah.adapters import git
from pravah.contracts import (
    Applying,
    Broken,
    CompletedOperation,
    Digest,
    Empty,
    GitRevision,
    ImageRef,
    Ok,
    Pending,
    ProductName,
    ProgramImage,
    Release,
    Restored,
    Restoring,
    Snapshot,
    StageImages,
    StageName,
    StageRecord,
)

_RETRIES = 5
_BRANCH = "deployments"
_REMOTE_BRANCH = f"refs/remotes/origin/{_BRANCH}"
_STATES: dict[str, type] = {
    "empty": Empty,
    "applying": Applying,
    "ok": Ok,
    "restoring": Restoring,
    "restored": Restored,
    "broken": Broken,
}


class StaleSnapshot(RuntimeError):
    pass


def load(product: ProductName, stage: StageName) -> Snapshot:
    path = _path(product, stage)
    head = _fetch_head()
    revision = _file_revision(head, path)
    if not revision:
        record: StageRecord = Empty(StageImages((), (), None), None)
    elif (content := _show(head, path)) is None:
        raise ValueError(f"{path} was deleted after {revision}. Reconcile the stage before changing it.")
    else:
        record = _parse(yaml.safe_load(content))
    return Snapshot(product, stage, record, GitRevision(revision), GitRevision(head), None)


def save(snapshot: Snapshot, record: StageRecord) -> Snapshot:
    path = _path(snapshot.product, snapshot.stage)
    content = yaml.safe_dump(_dump(record), sort_keys=False).encode("utf-8")
    message = _message(snapshot, record)
    head: str = snapshot.branch_head
    for _ in range(_RETRIES + 1):
        revision = _file_revision(head, path)
        if revision != snapshot.file_revision:
            if _show(head, path) == content:
                return dataclasses.replace(snapshot, record=record, file_revision=GitRevision(revision), branch_head=GitRevision(head))
            raise StaleSnapshot(f"{path} changed from {snapshot.file_revision or 'nothing'} to {revision}")
        commit = _commit(head, path, content, message)
        try:
            git.run(["push", "--quiet", "origin", f"{commit}:refs/heads/{_BRANCH}"])
            return dataclasses.replace(snapshot, record=record, file_revision=GitRevision(commit), branch_head=GitRevision(commit))
        except git.GitError:
            head = _fetch_head()
    raise RuntimeError(f"could not push {path} after {_RETRIES} retries")


def _fetch_head() -> str:
    try:
        git.run(["fetch", "--quiet", "origin", f"+refs/heads/{_BRANCH}:{_REMOTE_BRANCH}"])
        return git.text(["rev-parse", "--verify", f"{_REMOTE_BRANCH}^{{commit}}"])
    except git.GitError as error:
        raise RuntimeError(f"cannot read the {_BRANCH} branch that holds stage records: {error}") from error


def _path(product: ProductName, stage: StageName) -> str:
    return f"deployments/{product}/{stage}.yml"


def _file_revision(head: str, path: str) -> str:
    return git.text(["log", "-1", "--format=%H", head, "--", path])


def _show(head: str, path: str) -> bytes | None:
    try:
        return git.run(["show", f"{head}:{path}"])
    except git.GitError:
        return None


def _commit(head: str, path: str, content: bytes, message: str) -> str:
    blob = git.run(["hash-object", "-w", "--stdin"], input=content).decode().strip()
    with tempfile.TemporaryDirectory() as scratch:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch, "index"))}
        git.run(["read-tree", head], env=env)
        git.run(["update-index", "--add", "--cacheinfo", f"100644,{blob},{path}"], env=env)
        tree = git.run(["write-tree"], env=env).decode().strip()
    return git.run(["commit-tree", tree, "-p", head, "-m", message]).decode().strip()


def _message(snapshot: Snapshot, record: StageRecord) -> str:
    state = _state(record)
    operation = getattr(record, "pending", None) or getattr(record, "last_operation", None)
    if operation is None:
        return f"{snapshot.product}/{snapshot.stage}: {state}"
    return f"{snapshot.product}/{snapshot.stage}: {state}\n\noperation {operation.operation_id}\nrun {operation.run_id}"


def _state(record: StageRecord) -> str:
    return next(name for name, cls in _STATES.items() if isinstance(record, cls))


def _dump(record: StageRecord) -> dict[str, Any]:
    pending = getattr(record, "pending", None)
    last = getattr(record, "last_operation", None)
    return {
        "state": _state(record),
        "image": [_dump_image(i) for i in record.images.image],
        "previous_image": [_dump_image(i) for i in record.images.previous_image],
        "image_origin": record.images.image_origin,
        "pending": None if pending is None else _dump_pending(pending),
        "last_operation": None if last is None else dataclasses.asdict(last),
    }


def _dump_image(image: ProgramImage) -> dict[str, str]:
    return {"name": image.name, "path": image.ref.path, "digest": image.ref.digest, "settings_revision": image.settings_revision}


def _dump_release(release: Release) -> dict[str, Any]:
    return {"id": release.id, "id_version": release.id_version, "images": [_dump_image(i) for i in release.images]}


def _dump_pending(pending: Pending) -> dict[str, Any]:
    return {
        "request_key": pending.request_key,
        "operation_id": pending.operation_id,
        "kind": pending.kind,
        "starting_release": _dump_release(pending.starting_release),
        "proposed_release": _dump_release(pending.proposed_release),
        "restore_target": None if pending.restore_target is None else _dump_release(pending.restore_target),
        "target_identity": pending.target_identity,
        "configuration_revision": pending.configuration_revision,
        "run_id": pending.run_id,
    }


def _parse(data: dict[str, Any]) -> StageRecord:
    cls = _STATES[data["state"]]
    fields = {f.name for f in dataclasses.fields(cls)}
    values: dict[str, Any] = {
        "images": StageImages(
            tuple(_parse_image(i) for i in data["image"]),
            tuple(_parse_image(i) for i in data["previous_image"]),
            data["image_origin"],
        )
    }
    if "pending" in fields:
        values["pending"] = _parse_pending(data["pending"])
    if "last_operation" in fields:
        last = data["last_operation"]
        values["last_operation"] = None if last is None else CompletedOperation(**last)
    return cls(**values)


def _parse_image(data: dict[str, str]) -> ProgramImage:
    return ProgramImage(data["name"], ImageRef(data["path"], Digest(data["digest"])), GitRevision(data["settings_revision"]))


def _parse_release(data: dict[str, Any]) -> Release:
    return Release(data["id"], data["id_version"], tuple(_parse_image(i) for i in data["images"]))


def _parse_pending(data: dict[str, Any]) -> Pending:
    restore = data["restore_target"]
    return Pending(
        request_key=data["request_key"],
        operation_id=data["operation_id"],
        kind=data["kind"],
        starting_release=_parse_release(data["starting_release"]),
        proposed_release=_parse_release(data["proposed_release"]),
        restore_target=None if restore is None else _parse_release(restore),
        target_identity=data["target_identity"],
        configuration_revision=data["configuration_revision"],
        run_id=data["run_id"],
    )
