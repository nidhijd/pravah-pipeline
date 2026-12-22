"""Prepare one program build and record its pushed digest. Run from a pravah-products checkout."""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pravah import summary
from pravah.adapters import git, product_file
from pravah.contracts import CommitId, GitRevision, ProductName, ProgramName, ProgramSpec, RepositoryName
from pravah.pipeline.build import image_path

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def main(argv: list[str]) -> None:
    if argv == ["prepare"]:
        prepare(ProgramName(os.environ["PRAVAH_PROGRAM"]))
        return
    if argv == ["record"]:
        record(ProgramName(os.environ["PRAVAH_PROGRAM"]), os.environ["PRAVAH_DIGEST"])
        return
    raise SystemExit("usage: build_job.py prepare|record")


def prepare(program_name: ProgramName) -> None:
    plan = _plan()
    spec = product_file.load(ProductName(plan["product"]), GitRevision(plan["product_revision"]))
    company = product_file.load_company(GitRevision(plan["company_revision"]))
    program = _program(spec.programs, program_name)
    commits = {RepositoryName(item["name"]): CommitId(item["commit"]) for item in plan["commits"]}
    needed = (program.repository, *program.dependencies)
    for repository in needed:
        _checkout(repository, commits[repository])
    context = git.checkout(program.repository)
    outputs = {
        "context": context.as_posix(),
        "file": (context / program.dockerfile).as_posix(),
        "image": image_path(company.ghcr_organization, spec.name, program.name),
        "build_contexts": "\n".join(
            f"{dependency.replace('/', '-')}={git.checkout(dependency).as_posix()}" for dependency in program.dependencies
        ),
        "labels": "\n".join(_labels(program, commits)),
    }
    _write_outputs(outputs)
    _write_prepare_summary(spec.name, program, outputs["image"], commits, needed)
    print(outputs["image"])


def record(program_name: ProgramName, digest: str) -> None:
    if _DIGEST.fullmatch(digest) is None:
        raise SystemExit(f"digest {digest!r} is not sha256: plus 64 lowercase hex digits")
    plan = _plan()
    spec = product_file.load(ProductName(plan["product"]), GitRevision(plan["product_revision"]))
    company = product_file.load_company(GitRevision(plan["company_revision"]))
    program = _program(spec.programs, program_name)
    commits = {RepositoryName(item["name"]): CommitId(item["commit"]) for item in plan["commits"]}
    payload = {
        "program": program.name,
        "path": image_path(company.ghcr_organization, spec.name, program.name),
        "digest": digest,
        "settings_revision": commits[program.repository],
    }
    Path(f"{program.name}.json").write_text(json.dumps(payload), encoding="utf-8")
    summary.write(
        "\n".join(
            [
                f"## Build {program.name} result",
                "",
                f"- Image: `{payload['path']}`",
                f"- Digest: `{digest}`",
                f"- Settings revision: `{payload['settings_revision']}`",
            ]
        )
    )
    print(payload["path"] + "@" + digest)


def _write_prepare_summary(
    product: ProductName,
    program: ProgramSpec,
    image: str,
    commits: dict[RepositoryName, CommitId],
    needed: tuple[RepositoryName, ...],
) -> None:
    lines = [
        f"## Build {program.name}",
        "",
        f"- Product: `{product}`",
        f"- Image: `{image}`",
        "",
        "| Repository | Commit |",
        "| --- | --- |",
    ]
    for repository in needed:
        commit = commits[repository]
        url = summary.commit_url(repository, commit)
        shown = f"[`{commit}`]({url})" if url else f"`{commit}`"
        lines.append(f"| `{repository}` | {shown} |")
    summary.write("\n".join(lines))


def _plan() -> dict:
    path = Path("build-plan.json")
    if not path.is_file():
        raise SystemExit("build needs build-plan.json from the freeze job")
    return json.loads(path.read_text(encoding="utf-8"))


def _program(programs: tuple[ProgramSpec, ...], name: ProgramName) -> ProgramSpec:
    for program in programs:
        if program.name == name:
            return program
    raise SystemExit(f"{name} is not a program in this product")


def _checkout(repository: RepositoryName, commit: CommitId) -> None:
    path = git.checkout(repository)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        token = os.environ.get("GITHUB_TOKEN", "")
        url = f"https://x-access-token:{token}@github.com/{repository}.git" if token else f"https://github.com/{repository}.git"
        git.run(["clone", "--quiet", url, str(path)])
        git.run(["fetch", "--quiet", "--tags", "origin"], cwd=path)
    git.run(["checkout", "--quiet", "--detach", commit], cwd=path)
    head = git.text(["rev-parse", "HEAD"], cwd=path)
    if head != commit:
        raise SystemExit(f"{repository}: checked out {head}, expected frozen commit {commit}")


def _labels(program: ProgramSpec, commits: dict[RepositoryName, CommitId]) -> tuple[str, ...]:
    labels = [
        f"org.opencontainers.image.revision={commits[program.repository]}",
        f"org.opencontainers.image.source=https://github.com/{program.repository}",
        f"pravah.program={program.name}",
        f"pravah.settings={program.settings}",
        f"pravah.settings-revision={commits[program.repository]}",
    ]
    for repository, commit in commits.items():
        labels.append(f"pravah.source.{repository.replace('/', '.')}={commit}")
    return tuple(labels)


def _write_outputs(outputs: dict[str, str]) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for name, value in outputs.items():
            if "\n" in value:
                handle.write(f"{name}<<EOF\n{value}\nEOF\n")
            else:
                handle.write(f"{name}={value}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
