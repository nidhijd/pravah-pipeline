"""Frozen records shared by the pipeline, the steps, and the adapters."""

from dataclasses import dataclass
from typing import Literal, NewType

CommitId = NewType("CommitId", str)
Digest = NewType("Digest", str)
GitRevision = NewType("GitRevision", str)
ProductName = NewType("ProductName", str)
ProgramName = NewType("ProgramName", str)
ReleaseId = NewType("ReleaseId", str)
RepositoryName = NewType("RepositoryName", str)
RunId = NewType("RunId", str)
StageName = NewType("StageName", str)
OperationId = NewType("OperationId", str)

OperationKind = Literal["deploy", "rollback", "recover"]
Outcome = Literal["passed", "recovered", "rejected", "broken"]


@dataclass(frozen=True)
class Rebuild:
    name: RepositoryName


@dataclass(frozen=True)
class Pinned:
    name: RepositoryName
    pin: CommitId


@dataclass(frozen=True)
class Follow:
    name: RepositoryName


RepositorySpec = Rebuild | Pinned | Follow


@dataclass(frozen=True)
class ProgramSpec:
    name: ProgramName
    repository: RepositoryName
    dependencies: tuple[RepositoryName, ...]
    dockerfile: str
    settings: str


@dataclass(frozen=True)
class HealthCheck:
    address: str
    status: int
    retry_seconds: int


@dataclass(frozen=True)
class CommandCheck:
    program: ProgramName
    command: str  # path inside the program's checkout
    retry_seconds: int


@dataclass(frozen=True)
class WaitCheck:
    seconds: int


@dataclass(frozen=True)
class MetricCheck:
    source: str
    comparator: Literal["below", "at_most", "above", "at_least"]
    threshold: float
    window_seconds: int
    interval_seconds: int


Check = HealthCheck | CommandCheck | WaitCheck | MetricCheck


@dataclass(frozen=True)
class DockerTarget:
    host: str


@dataclass(frozen=True)
class VmTarget:
    host: str
    services: tuple[str, ...]


@dataclass(frozen=True)
class KubernetesTarget:
    context: str
    namespace: str


@dataclass(frozen=True)
class DockerStage:
    name: StageName
    target: DockerTarget
    checks: tuple[Check, ...]
    timeout_seconds: int
    program_ports: tuple[tuple[ProgramName, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class VmStage:
    name: StageName
    target: VmTarget
    checks: tuple[Check, ...]
    timeout_seconds: int


@dataclass(frozen=True)
class KubernetesStage:
    name: StageName
    target: KubernetesTarget
    checks: tuple[Check, ...]
    timeout_seconds: int


StageSpec = DockerStage | VmStage | KubernetesStage


@dataclass(frozen=True)
class ProductSpec:
    name: ProductName
    repositories: tuple[RepositorySpec, ...]
    programs: tuple[ProgramSpec, ...]
    stages: tuple[StageSpec, ...]
    pipeline_revision: GitRevision
    revision: GitRevision


@dataclass(frozen=True)
class CompanySettings:
    allowed_targets: tuple[Literal["docker", "vm", "kubernetes"], ...]
    ghcr_organization: str
    notification_channel: str
    default_deadline_seconds: int
    revision: GitRevision


@dataclass(frozen=True)
class Version:
    repository: RepositoryName
    commit: CommitId
    tag: str


@dataclass(frozen=True)
class Publication:
    version: Version
    run_id: RunId


@dataclass(frozen=True)
class BuildRequest:
    product: ProductName
    event_key: str
    workflow_path: str
    triggering: Version | None


@dataclass(frozen=True)
class FrozenRepository:
    name: RepositoryName
    commit: CommitId


@dataclass(frozen=True)
class BuildPlan:
    request: BuildRequest
    product_revision: GitRevision
    company_revision: GitRevision
    fingerprint: str
    workflow_revision: GitRevision
    pipeline_revision: GitRevision
    programs: tuple[ProgramSpec, ...]
    commits: tuple[FrozenRepository, ...]


@dataclass(frozen=True)
class ImageRef:
    path: str
    digest: Digest


@dataclass(frozen=True)
class ProgramImage:
    name: ProgramName
    ref: ImageRef
    settings_revision: GitRevision  # program repository commit whose settings file this image runs with


@dataclass(frozen=True)
class Release:
    id: ReleaseId
    id_version: int
    images: tuple[ProgramImage, ...]  # sorted by program name


@dataclass(frozen=True)
class ImageBuildResult:
    program: ProgramName
    ref: ImageRef
    source_commits: tuple[FrozenRepository, ...]
    settings_revision: GitRevision


@dataclass(frozen=True)
class StageImages:
    image: tuple[ProgramImage, ...]
    previous_image: tuple[ProgramImage, ...]
    image_origin: Literal["deploy", "rollback"] | None  # None until the first successful release


@dataclass(frozen=True)
class Pending:
    request_key: str
    operation_id: OperationId
    kind: OperationKind
    starting_release: Release
    proposed_release: Release
    restore_target: Release | None
    target_identity: str
    configuration_revision: GitRevision
    run_id: RunId


@dataclass(frozen=True)
class CompletedOperation:
    request_key: str
    operation_id: OperationId
    kind: OperationKind
    outcome: Outcome
    release_id: ReleaseId
    run_id: RunId


@dataclass(frozen=True)
class Empty:
    images: StageImages
    last_operation: CompletedOperation | None  # set when a failed first deploy was cleaned up


@dataclass(frozen=True)
class Applying:
    images: StageImages
    pending: Pending


@dataclass(frozen=True)
class Ok:
    images: StageImages
    last_operation: CompletedOperation


@dataclass(frozen=True)
class Restoring:
    images: StageImages
    pending: Pending


@dataclass(frozen=True)
class Restored:
    images: StageImages
    last_operation: CompletedOperation


@dataclass(frozen=True)
class Broken:
    images: StageImages
    pending: Pending
    last_operation: CompletedOperation | None


StageRecord = Empty | Applying | Ok | Restoring | Restored | Broken


@dataclass(frozen=True)
class PredecessorProof:
    release_id: ReleaseId
    operation_id: OperationId


@dataclass(frozen=True)
class Snapshot:
    product: ProductName
    stage: StageName
    record: StageRecord
    file_revision: GitRevision
    branch_head: GitRevision
    predecessor: PredecessorProof | None


@dataclass(frozen=True)
class StageResult:
    outcome: Outcome
    release_id: ReleaseId
    operation_id: OperationId
    detail: str = ""


@dataclass(frozen=True)
class RollbackRequest:
    product: ProductName
    stage: StageName
    expected_release_id: ReleaseId
    run_id: RunId


@dataclass(frozen=True)
class ObservedProgram:
    name: ProgramName
    digest: Digest
    ready: bool


@dataclass(frozen=True)
class ObservedRelease:
    programs: tuple[ObservedProgram, ...]


@dataclass(frozen=True)
class DeployResult:
    observed: ObservedRelease


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    observation: str


@dataclass(frozen=True)
class WorkflowJob:
    job_id: str
    needs: tuple[str, ...]
    uses: str | None  # None for a job that runs its own shell steps
    concurrency: str | None


@dataclass(frozen=True)
class Workflow:
    filename: str
    jobs: tuple[WorkflowJob, ...]
    text: str
