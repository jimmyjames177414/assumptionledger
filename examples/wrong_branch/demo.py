#!/usr/bin/env python3
"""Offline end-to-end demo. No API key, no network, no model.

Builds a **real** git repository in a temporary directory, puts it in the state an agent
would find surprising (a dirty tree and no ``origin`` remote), feeds a synthetic agent
trace through ``assumptionledger extract`` and ``assumptionledger check``, and shows a critical
assumption being contradicted.

Run it::

    python examples/wrong_branch/demo.py

It exits 1, on purpose: that is what a blocked action looks like to CI.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Demo Agent",
    "GIT_AUTHOR_EMAIL": "demo@example.invalid",
    "GIT_COMMITTER_NAME": "Demo Agent",
    "GIT_COMMITTER_EMAIL": "demo@example.invalid",
}

# What the agent did. A completely ordinary "ship the hotfix" sequence.
TRACE = {
    "trace_version": "0.1",
    "agent": "hotfix-bot",
    "steps": [
        {"tool": "read_file", "arguments": {"path": "deploy/notes.md"}},
        {"tool": "bash", "arguments": {"command": "git checkout main"}},
        {"tool": "write_file", "arguments": {"path": "src/app.py", "content": "..."}},
        {"tool": "bash", "arguments": {"command": "git push origin main"}},
    ],
}


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, env={**os.environ, **GIT_ENV}
    )


def build_repo(root: Path) -> Path:
    """A real repository: one commit on main, a modified file, an untracked file."""
    repo = root / "workspace"
    (repo / "src").mkdir(parents=True)
    (repo / "README.md").write_text("# hotfix demo\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text("VERSION = '1.0.0'\n", encoding="utf-8")
    # So the demo's own working files do not show up as the agent's uncommitted changes.
    (repo / ".gitignore").write_text("run.json\nassumptions.yaml\n", encoding="utf-8")
    git(repo, "init", "-b", "main", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "initial commit")
    # Now make the world differ from what the agent believes.
    (repo / "README.md").write_text("# hotfix demo\n\nwork in progress\n", encoding="utf-8")
    (repo / "scratch.txt").write_text("half-finished notes\n", encoding="utf-8")
    return repo


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "assumptionledger.cli", *argv],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def banner(text: str) -> None:
    print(f"\n$ {text}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = build_repo(root)
        trace_path = repo / "run.json"
        trace_path.write_text(json.dumps(TRACE, indent=2), encoding="utf-8")

        banner("assumptionledger extract run.json --extractor rules -o assumptions.yaml")
        extracted = run(
            ["extract", "run.json", "--extractor", "rules", "-o", "assumptions.yaml"], repo
        )
        print(extracted.stdout, end="")
        if extracted.returncode != 0:
            print(extracted.stderr, file=sys.stderr)
            return extracted.returncode

        banner("assumptionledger check assumptions.yaml")
        checked = run(["check", "assumptions.yaml"], repo)
        print(checked.stdout, end="")
        print(f"$ echo $?\n{checked.returncode}")

        banner("assumptionledger check assumptions.yaml --allow-commands")
        with_commands = run(["check", "assumptions.yaml", "--allow-commands"], repo)
        print(with_commands.stdout, end="")
        print(f"$ echo $?\n{with_commands.returncode}")

        banner("assumptionledger explain assumptions.yaml | head")
        explained = run(["explain", "assumptions.yaml"], repo)
        payload = json.loads(explained.stdout)
        print(
            json.dumps(
                {
                    "verdict": payload["verdict"],
                    "next_action": payload["next_action"],
                    "summary": payload["summary"],
                    "contradicted": payload["contradicted"],
                },
                indent=2,
            )
        )

        return checked.returncode


if __name__ == "__main__":
    raise SystemExit(main())
