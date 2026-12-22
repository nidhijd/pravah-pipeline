"""Reads a product file and the company settings at a fixed Git revision."""

import re
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

import yaml

from pravah.adapters import git
from pravah.contracts import (
    Check,
    CommandCheck,
    CommitId,
    CompanySettings,
    DockerStage,
    DockerTarget,
    Follow,
    GitRevision,
    HealthCheck,
    Pinned,
    ProductName,
    ProductSpec,
    ProgramName,
    ProgramSpec,
    Rebuild,
    RepositoryName,
    RepositorySpec,
    StageName,
    StageSpec,
)

_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_RESERVED = {"route", "rollback", "validate"}
_ORGANIZATION = re.compile(r"[A-Za-z0-9-]+")
_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_DOCKER_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
_DOCKER_PORT = re.compile(r"(?:\d{1,3}(?:\.\d{1,3}){3}:)?\d{1,5}:\d{1,5}(?:/(?:tcp|udp))?")
_TARGETS = ("docker", "vm", "kubernetes")


def raw(product: ProductName, revision: GitRevision) -> bytes:
    return git.run(["show", f"{revision}:products/{_name(product, 'product')}.yml"])


def parse(product: ProductName, content: bytes, revision: GitRevision) -> ProductSpec:
    data = _fields(yaml.safe_load(content), "product file", {"product", "pipeline_revision", "repositories", "programs", "stages"})
    if _name(data["product"], "product") != product:
        raise ValueError(f"products/{product}.yml names product {data['product']!r}")

    repositories = tuple(_repository(item, f"repositories[{i}]") for i, item in enumerate(_list(data["repositories"], "repositories", nonempty=True)))
    _unique([r.name for r in repositories], "repository")
    declared = {r.name for r in repositories}

    programs = tuple(_program(item, f"programs[{i}]", declared) for i, item in enumerate(_list(data["programs"], "programs", nonempty=True)))
    _unique([p.name for p in programs], "program")
    program_names = {p.name for p in programs}

    stages = tuple(_stage(item, f"stages[{i}]", program_names) for i, item in enumerate(_list(data["stages"], "stages", nonempty=True)))
    _unique([s.name for s in stages], "stage")

    return ProductSpec(
        ProductName(product),
        repositories,
        programs,
        stages,
        GitRevision(_match(_COMMIT, data["pipeline_revision"], "product file.pipeline_revision")),
        revision,
    )


def load(product: ProductName, revision: GitRevision) -> ProductSpec:
    resolved = _resolve(revision)
    return parse(product, raw(product, resolved), resolved)


def load_all(revision: GitRevision) -> tuple[ProductSpec, ...]:
    resolved = _resolve(revision)
    paths = git.text(["ls-tree", "-r", "--name-only", resolved, "products"]).splitlines()
    names = sorted(
        ProductName(path.rsplit("/", 1)[-1].removesuffix(".yml"))
        for path in paths
        if path.endswith(".yml") and not path.endswith("/.gitkeep")
    )
    return tuple(load(name, resolved) for name in names)


def parse_company(content: bytes, revision: GitRevision) -> CompanySettings:
    where = "company.yml"
    data = _fields(
        yaml.safe_load(content),
        where,
        {"allowed_targets", "ghcr_organization", "notification_channel", "default_deadline_seconds"},
    )
    targets = [_one_of(item, _TARGETS, f"{where}.allowed_targets") for item in _list(data["allowed_targets"], f"{where}.allowed_targets", nonempty=True)]
    _unique(targets, "allowed target")
    return CompanySettings(
        allowed_targets=tuple(targets),
        ghcr_organization=_match(_ORGANIZATION, data["ghcr_organization"], f"{where}.ghcr_organization"),
        notification_channel=_string(data["notification_channel"], f"{where}.notification_channel"),
        default_deadline_seconds=_positive(data["default_deadline_seconds"], f"{where}.default_deadline_seconds"),
        revision=revision,
    )


def load_company(revision: GitRevision) -> CompanySettings:
    resolved = _resolve(revision)
    return parse_company(git.run(["show", f"{resolved}:company.yml"]), resolved)


def _resolve(revision: GitRevision) -> GitRevision:
    return GitRevision(git.text(["rev-parse", "--verify", f"{revision}^{{commit}}"]))


def _repository(value: Any, where: str) -> RepositorySpec:
    data = _fields(value, where, {"name", "rebuild_on_merge"}, {"pin"})
    name = RepositoryName(_match(_REPOSITORY, data["name"], f"{where}.name"))
    rebuild = _boolean(data["rebuild_on_merge"], f"{where}.rebuild_on_merge")
    if "pin" not in data:
        return Rebuild(name) if rebuild else Follow(name)
    pin = CommitId(_match(_COMMIT, data["pin"], f"{where}.pin"))
    if rebuild:
        raise ValueError(f"{where}: pin cannot be combined with rebuild_on_merge: true")
    return Pinned(name, pin)


def _program(value: Any, where: str, repositories: set[RepositoryName]) -> ProgramSpec:
    data = _fields(value, where, {"name", "repository", "dependencies", "dockerfile", "settings"})
    dependencies = [_declared(item, repositories, f"{where}.dependencies") for item in _list(data["dependencies"], f"{where}.dependencies", nonempty=False)]
    _unique(dependencies, f"{where} dependency")
    return ProgramSpec(
        name=ProgramName(_name(data["name"], f"{where}.name")),
        repository=_declared(data["repository"], repositories, f"{where}.repository"),
        dependencies=tuple(dependencies),
        dockerfile=_relative_path(data["dockerfile"], f"{where}.dockerfile"),
        settings=_relative_path(data["settings"], f"{where}.settings"),
    )


def _stage(value: Any, where: str, programs: set[ProgramName]) -> StageSpec:
    deploy = value.get("deploy") if isinstance(value, dict) else None
    match deploy:
        case "docker":
            data = _fields(
                value,
                where,
                {"name", "deploy", "host", "timeout_seconds", "checks"},
                {"program_ports"},
            )
            checks = tuple(_check(item, f"{where}.checks[{i}]", programs) for i, item in enumerate(_list(data["checks"], f"{where}.checks", nonempty=True)))
            return DockerStage(
                name=StageName(_name(data["name"], f"{where}.name")),
                target=DockerTarget(_match(_DOCKER_HOST, data["host"], f"{where}.host")),
                checks=checks,
                timeout_seconds=_positive(data["timeout_seconds"], f"{where}.timeout_seconds"),
                program_ports=_program_ports(data.get("program_ports"), f"{where}.program_ports", programs),
            )
        case "vm" | "kubernetes":
            raise NotImplementedError(f"{where}: deploy {deploy} is not implemented")
        case _:
            raise ValueError(f"{where}: unknown deploy {deploy!r}")


def _check(value: Any, where: str, programs: set[ProgramName]) -> Check:
    kind = value.get("type") if isinstance(value, dict) else None
    match kind:
        case "health":
            data = _fields(value, where, {"type", "address", "status", "retry_seconds"})
            status = _integer(data["status"], f"{where}.status")
            if not 100 <= status <= 599:
                raise ValueError(f"{where}.status: {status} is not an HTTP status")
            return HealthCheck(_address(data["address"], f"{where}.address"), status, _positive(data["retry_seconds"], f"{where}.retry_seconds"))
        case "command":
            data = _fields(value, where, {"type", "program", "command", "retry_seconds"})
            program = ProgramName(_name(data["program"], f"{where}.program"))
            if program not in programs:
                raise ValueError(f"{where}.program: {program} is not a declared program")
            return CommandCheck(program, _relative_path(data["command"], f"{where}.command"), _positive(data["retry_seconds"], f"{where}.retry_seconds"))
        case "wait" | "metric":
            raise NotImplementedError(f"{where}: {kind} checks are not implemented")
        case _:
            raise ValueError(f"{where}: unknown check type {kind!r}")


def _program_ports(value: Any, where: str, programs: set[ProgramName]) -> tuple[tuple[ProgramName, tuple[str, ...]], ...]:
    if value is None:
        return ()
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected a mapping")
    entries: list[tuple[ProgramName, tuple[str, ...]]] = []
    for key, ports in value.items():
        program = ProgramName(_name(key, f"{where}.{key}"))
        if program not in programs:
            raise ValueError(f"{where}.{key}: {program} is not a declared program")
        entries.append((program, _port_list(ports, f"{where}.{key}")))
    return tuple(sorted(entries, key=lambda item: item[0]))


def _port_list(value: Any, where: str) -> tuple[str, ...]:
    items = _list(value, where, nonempty=True)
    ports: list[str] = []
    for index, item in enumerate(items):
        if not isinstance(item, str) or not _DOCKER_PORT.fullmatch(item):
            raise ValueError(f'{where}[{index}]: {item!r} is not a quoted port mapping such as "8080:8080"')
        ports.append(item)
    return tuple(ports)


def _fields(value: Any, where: str, required: set[str], optional: set[str] = frozenset()) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected a mapping")
    missing = sorted(required - value.keys())
    unknown = sorted(value.keys() - required - optional)
    if missing:
        raise ValueError(f"{where}: missing {', '.join(missing)}")
    if unknown:
        raise ValueError(f"{where}: unknown {', '.join(map(str, unknown))}")
    return value


def _list(value: Any, where: str, *, nonempty: bool) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{where}: expected a list")
    if nonempty and not value:
        raise ValueError(f"{where}: must not be empty")
    return value


def _unique(values: list[str], what: str) -> None:
    seen = set()
    for value in values:
        if value in seen:
            raise ValueError(f"duplicate {what} {value}")
        seen.add(value)


def _string(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{where}: expected a nonempty string")
    return value


def _match(pattern: re.Pattern[str], value: Any, where: str) -> str:
    if not pattern.fullmatch(_string(value, where)):
        raise ValueError(f"{where}: {value!r} does not match {pattern.pattern}")
    return value


def _name(value: Any, where: str) -> str:
    name = _match(_NAME, value, where)
    if name in _RESERVED:
        raise ValueError(f"{where}: {name} is reserved")
    return name


def _declared(value: Any, repositories: set[RepositoryName], where: str) -> RepositoryName:
    if _string(value, where) not in repositories:
        raise ValueError(f"{where}: {value!r} is not a declared repository")
    return value


def _relative_path(value: Any, where: str) -> str:
    path = PurePosixPath(_string(value, where))
    if path.is_absolute() or ".." in path.parts or "\\" in value:
        raise ValueError(f"{where}: {value!r} must be a relative path inside the repository")
    return value


def _address(value: Any, where: str) -> str:
    parsed = urlparse(_string(value, where))
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{where}: {value!r} is not an http or https address")
    return value


def _one_of(value: Any, choices: tuple[str, ...], where: str) -> Any:
    if value not in choices:
        raise ValueError(f"{where}: {value!r} is not one of {', '.join(choices)}")
    return value


def _boolean(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{where}: expected true or false")
    return value


def _integer(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{where}: expected an integer")
    return value


def _positive(value: Any, where: str) -> int:
    number = _integer(value, where)
    if number <= 0:
        raise ValueError(f"{where}: must be greater than zero")
    return number
