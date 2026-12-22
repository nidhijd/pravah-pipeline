"""Inspects and applies a release on each kind of deployment target."""

import json
import re
import subprocess

import yaml

from pravah.adapters import git
from pravah.contracts import (
    DeployResult,
    Digest,
    DockerTarget,
    KubernetesTarget,
    ObservedProgram,
    ObservedRelease,
    ProductName,
    ProgramImage,
    ProgramName,
    ProgramSpec,
    Release,
    StageName,
    VmTarget,
)

_PORT = re.compile(r"(?:\d{1,3}(?:\.\d{1,3}){3}:)?\d{1,5}:\d{1,5}(?:/(?:tcp|udp))?")


class DeployFailed(RuntimeError):
    pass


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True)


class DockerDeploy:
    """Runs each program as the container {product}-{stage}-{program} on the Docker context named by the target host."""

    def __init__(
        self,
        product: ProductName,
        stage: StageName,
        programs: tuple[ProgramSpec, ...],
        program_ports: tuple[tuple[ProgramName, tuple[str, ...]], ...] = (),
    ):
        self._product = product
        self._stage = stage
        self._programs = {p.name: p for p in programs}
        self._ports_override = dict(program_ports)

    def inspect(self, target: DockerTarget) -> ObservedRelease:
        programs = {self._container(name): name for name in self._programs}
        present = [name for name in _docker(target, ["ps", "-a", "--format", "{{.Names}}"]).split() if name in programs]
        if not present:
            return ObservedRelease(())
        observed = (
            ObservedProgram(
                name=programs[container["Name"].lstrip("/")],
                digest=Digest(container["Config"]["Image"].partition("@")[2]),
                ready=container["State"]["Running"],
            )
            for container in json.loads(_docker(target, ["inspect", "--type", "container", *present]))
        )
        return ObservedRelease(tuple(sorted(observed, key=lambda program: program.name)))

    def apply(self, target: DockerTarget, desired: Release, managed: tuple[ProgramName, ...]) -> DeployResult:
        ports = {image.name: self._ports(image) for image in desired.images}
        for image in desired.images:
            _docker(target, ["pull", _reference(image)])
        present = {program.name for program in self.inspect(target).programs}
        for image in desired.images:
            name = self._container(image.name)
            if image.name in present:
                _docker(target, ["rm", "-f", name])
            publish = [arg for port in ports[image.name] for arg in ("-p", port)]
            _docker(target, ["run", "-d", "--name", name, "--restart", "unless-stopped", *publish, _reference(image)])
        wanted = {image.name for image in desired.images}
        for program in managed:
            if program in present and program not in wanted:
                _docker(target, ["rm", "-f", self._container(program)])
        return DeployResult(self.inspect(target))

    def _container(self, program: ProgramName) -> str:
        return f"{self._product}-{self._stage}-{program}"

    def _ports(self, image: ProgramImage) -> tuple[str, ...]:
        if image.name in self._ports_override:
            return self._ports_override[image.name]
        program = self._programs[image.name]
        settings = program.settings
        where = f"{program.repository} {image.settings_revision}:{settings}"
        try:
            content = git.run(["show", f"{image.settings_revision}:{settings}"], cwd=git.checkout(program.repository))
        except (git.GitError, OSError) as error:
            raise DeployFailed(str(error)) from error
        data = yaml.safe_load(content)
        if not isinstance(data, dict) or set(data) != {"ports"} or not isinstance(data["ports"], list):
            raise DeployFailed(f"{where}: settings must hold only a ports list")
        for port in data["ports"]:
            if not isinstance(port, str) or not _PORT.fullmatch(port):
                raise DeployFailed(f'{where}: {port!r} is not a quoted port mapping such as "8080:8080"')
        return tuple(data["ports"])


class VmDeploy:
    def inspect(self, target: VmTarget) -> ObservedRelease:
        raise NotImplementedError

    def apply(self, target: VmTarget, desired: Release, managed: tuple[ProgramName, ...]) -> DeployResult:
        raise NotImplementedError


class KubernetesDeploy:
    def inspect(self, target: KubernetesTarget) -> ObservedRelease:
        raise NotImplementedError

    def apply(self, target: KubernetesTarget, desired: Release, managed: tuple[ProgramName, ...]) -> DeployResult:
        raise NotImplementedError


def _reference(image: ProgramImage) -> str:
    return f"{image.ref.path}@{image.ref.digest}"


def _docker(target: DockerTarget, args: list[str]) -> str:
    command = ["docker", "--context", target.host, *args]
    try:
        result = _run(command)
    except OSError as error:
        raise DeployFailed(f"{' '.join(command)}: {error}") from error
    if result.returncode != 0:
        raise DeployFailed(f"{' '.join(command)} exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout
