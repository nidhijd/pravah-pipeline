"""Runs git in the job's working directory and locates repository checkouts."""

import subprocess
from pathlib import Path

from pravah.contracts import RepositoryName


class GitError(RuntimeError):
    pass


def run(args: list[str], *, cwd: Path | None = None, input: bytes | None = None, env: dict[str, str] | None = None) -> bytes:
    result = subprocess.run(["git", *args], cwd=cwd, input=input, env=env, capture_output=True)
    if result.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def text(args: list[str], *, cwd: Path | None = None) -> str:
    return run(args, cwd=cwd).decode("utf-8").strip()


def checkout(repository: RepositoryName) -> Path:
    """The job checks out each code repository at sources/<org>/<repo>."""
    return Path("sources", *repository.split("/"))
