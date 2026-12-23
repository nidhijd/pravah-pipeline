"""Shared fixtures: temporary Git repositories, a Docker stand-in, and a clock that never sleeps."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = Path(__file__).resolve().parents[1] / "src"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
DEMO_APP = ROOT / "pravah-demo-service"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def new_repository(path: Path, files: dict[str, bytes]) -> str:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "Pravah Test")
    git(path, "config", "user.email", "test@pravah.invalid")
    git(path, "config", "core.autocrlf", "false")
    for name, content in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_bytes(content)
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "initial")
    return git(path, "rev-parse", "HEAD")


def enter_products(test: unittest.TestCase, files: dict[str, bytes] | None = None) -> Path:
    """Makes a products-shaped clone from the test fixtures and uses it as the job working directory."""
    scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    test.addCleanup(scratch.cleanup)
    root = Path(scratch.name)
    if files is None:
        files = {
            "company.yml": (FIXTURES / "company.yml").read_bytes(),
            "products/demo.yml": (FIXTURES / "products" / "demo.yml").read_bytes(),
        }
    clone = root / "clone"
    new_repository(clone, files)
    git(root, "init", "-q", "--bare", "-b", "main", "origin.git")
    git(clone, "remote", "add", "origin", str(root / "origin.git"))
    git(clone, "push", "-q", "origin", "main")
    git(clone, "push", "-q", "origin", "main:refs/heads/deployments")
    test.addCleanup(os.chdir, os.getcwd())
    os.chdir(clone)
    return clone


def add_program_checkout(releases: Path) -> str:
    """Checks out the fixture program settings at sources/company/demo and returns that commit."""
    return new_repository(releases / "sources" / "company" / "demo", {"deploy/web.yml": (FIXTURES / "deploy" / "web.yml").read_bytes()})


class FakeDocker:
    """Replaces deploy._run. Keeps containers in memory and answers ps, inspect, pull, rm, and run."""

    def __init__(self):
        self.containers: dict[str, str] = {}
        self.commands: list[list[str]] = []

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(args)
        verb, rest = args[3], args[4:]
        stdout = ""
        if verb == "ps":
            stdout = "".join(f"{name}\n" for name in self.containers)
        elif verb == "inspect":
            names = rest[2:]
            stdout = json.dumps([{"Name": f"/{n}", "Config": {"Image": self.containers[n]}, "State": {"Running": True}} for n in names])
        elif verb == "rm":
            del self.containers[rest[-1]]
        elif verb == "run":
            self.containers[rest[rest.index("--name") + 1]] = rest[-1]
        return subprocess.CompletedProcess(args, 0, stdout, "")

    def digest(self, container: str) -> str | None:
        reference = self.containers.get(container)
        return None if reference is None else reference.partition("@")[2]


class FakeClock:
    def __init__(self):
        self.current = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.current += timedelta(seconds=seconds)
