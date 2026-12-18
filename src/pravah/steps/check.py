"""Runs a stage's ordered checks against a deployed release before a deadline."""

import http.client
import os
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pravah.contracts import (
    Check,
    CheckResult,
    CommandCheck,
    DockerTarget,
    HealthCheck,
    KubernetesTarget,
    MetricCheck,
    ProgramName,
    Release,
    VmTarget,
    WaitCheck,
)

_COMMAND_ENVIRONMENT = ("PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _http_get(address: str, timeout: float) -> int:
    try:
        with _opener.open(address, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def _execute(args: list[str], cwd: Path, env: dict[str, str], timeout: float) -> int:
    return subprocess.run(args, cwd=cwd, env=env, timeout=timeout, stdin=subprocess.DEVNULL).returncode


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def deadline_after(seconds: int) -> datetime:
    return _now() + timedelta(seconds=seconds)


def run(
    checks: tuple[Check, ...],
    target: DockerTarget | VmTarget | KubernetesTarget,
    release: Release,
    deadline: datetime,
    checkouts: Mapping[ProgramName, Path],
) -> CheckResult:
    for check in checks:
        match check:
            case HealthCheck():
                result = _retry(lambda timeout: _health(check, timeout), check.retry_seconds, deadline)
            case CommandCheck():
                result = _retry(lambda timeout: _command(check, checkouts[check.program], timeout), check.retry_seconds, deadline)
            case WaitCheck() | MetricCheck():
                raise NotImplementedError(f"{type(check).__name__} is not implemented")
        if not result.passed:
            return result
    return CheckResult(True, f"{len(checks)} checks passed")


def _retry(attempt: Callable[[float], CheckResult], retry_seconds: int, deadline: datetime) -> CheckResult:
    while True:
        result = attempt(max(_remaining(deadline), 1.0))
        if result.passed:
            return result
        remaining = _remaining(deadline)
        if remaining <= 0:
            return result
        _sleep(min(retry_seconds, remaining))


def _remaining(deadline: datetime) -> float:
    return (deadline - _now()).total_seconds()


def _health(check: HealthCheck, timeout: float) -> CheckResult:
    try:
        status = _http_get(check.address, timeout)
    except (OSError, http.client.HTTPException) as error:
        return CheckResult(False, f"GET {check.address} failed: {error}")
    return CheckResult(status == check.status, f"GET {check.address} returned {status}, expected {check.status}")


def _command(check: CommandCheck, checkout: Path, timeout: float) -> CheckResult:
    environment = {name: os.environ[name] for name in _COMMAND_ENVIRONMENT if name in os.environ}
    try:
        code = _execute(["sh", check.command], checkout, environment, timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return CheckResult(False, f"{check.program}: {check.command} failed: {error}")
    return CheckResult(code == 0, f"{check.program}: {check.command} exited {code}")
