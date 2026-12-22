"""Writes a GitHub Actions job summary when the runner provides GITHUB_STEP_SUMMARY."""

import os


def write(markdown: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    text = markdown if markdown.endswith("\n") else markdown + "\n"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)


def run_url(repository: str | None = None, run_id: str | None = None) -> str | None:
    repository = repository if repository is not None else os.environ.get("GITHUB_REPOSITORY", "")
    run_id = run_id if run_id is not None else os.environ.get("GITHUB_RUN_ID", "")
    if not repository or not str(run_id).isdigit():
        return None
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    return f"{server}/{repository}/actions/runs/{run_id}"


def commit_url(repository: str, commit: str) -> str | None:
    if not repository or not commit:
        return None
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    return f"{server}/{repository}/commit/{commit}"


def current_run_line() -> str | None:
    url = run_url()
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if url is None:
        return None
    return f"- Run: [{run_id}]({url})"
