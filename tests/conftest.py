"""Shared fixtures.

Two principles, both from the project's own rules:

* nothing in this suite touches the network or a model, so it runs with no secrets;
* the git tests drive a **real** git repository in a temporary directory. Mocking git
  would test our mock's idea of ``git status``, which is exactly the class of mistake this
  tool exists to catch.
"""

from __future__ import annotations

import http.server
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test Runner",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test Runner",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a real git command in ``repo``."""
    import os

    env = {**os.environ, **GIT_ENV}
    if os.name == "nt":  # pragma: no cover - exercised on the Windows CI job
        env["GIT_CONFIG_GLOBAL"] = "NUL"
        env["GIT_CONFIG_SYSTEM"] = "NUL"
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """A real git repository on branch ``main`` with one commit and a clean tree."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main", "-q")
    (repo / "README.md").write_text("# demo\n", encoding="utf-8")
    git(repo, "add", "README.md")
    git(repo, "commit", "-q", "-m", "initial commit")
    return repo


@pytest.fixture
def http_server() -> Iterator[str]:
    """A local HTTP server. ``/ok`` returns 200, everything else 404."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            status = 200 if self.path == "/ok" else 404
            self.send_response(status)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args: object) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
