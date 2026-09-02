"""Git verifiers: ``git_clean`` and ``git_branch``.

These shell out to ``git``, but the argv is hard-coded in this file. A ledger can say
*which repository* to look at; it cannot say *what to run*. That is why these are not
gated behind ``--allow-commands`` while the generic ``command`` verifier is.

Not a git repository, git not installed, or a git error all mean ``unverifiable``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .base import (
    VerifierConfigError,
    VerifierContext,
    VerifierResult,
    VerifierUnavailable,
    register,
    resolve_path,
    run_argv,
)


def _repo(config: Mapping[str, Any], ctx: VerifierContext) -> Path:
    raw = config.get("repo", ".")
    path = resolve_path(ctx, raw, "repo")
    if not path.is_dir():
        raise VerifierUnavailable(f"not a directory: {path}")
    probe = run_argv(["git", "rev-parse", "--is-inside-work-tree"], ctx, cwd=path)
    if probe.exit_code != 0:
        raise VerifierUnavailable(f"not a git work tree: {path}")
    return path


@register(
    "git_clean",
    description="Check that a git working tree has no uncommitted or untracked changes.",
    config_keys=("repo", "untracked"),
)
def git_clean(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    repo = _repo(config, ctx)
    include_untracked = bool(config.get("untracked", True))
    argv = ["git", "status", "--porcelain"]
    if not include_untracked:
        argv.append("--untracked-files=no")
    output = run_argv(argv, ctx, cwd=repo)
    if output.exit_code != 0:
        raise VerifierUnavailable(f"git status failed in {repo}: {output.stderr.strip()}")

    entries = [line for line in output.stdout.splitlines() if line.strip()]
    detail = {
        "repo": str(repo),
        "untracked": include_untracked,
        "changed_paths": [line[3:] for line in entries][:50],
        "changed_count": len(entries),
    }
    if not entries:
        return VerifierResult.verified(f"working tree at {repo} is clean", **detail)
    names = ", ".join(line[3:] for line in entries[:5])
    more = f" (+{len(entries) - 5} more)" if len(entries) > 5 else ""
    return VerifierResult.contradicted(
        f"{len(entries)} uncommitted change(s): {names}{more}", **detail
    )


@register(
    "git_branch",
    description="Check that the checked-out branch is the expected one.",
    config_keys=("repo", "expect"),
)
def git_branch(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    expected = config.get("expect")
    if not expected:
        raise VerifierConfigError("missing required config key 'expect' (the branch name)")
    repo = _repo(config, ctx)
    output = run_argv(["git", "rev-parse", "--abbrev-ref", "HEAD"], ctx, cwd=repo)
    if output.exit_code != 0:
        raise VerifierUnavailable(f"git rev-parse failed in {repo}: {output.stderr.strip()}")
    current = output.stdout.strip()
    if current == "HEAD":
        raise VerifierUnavailable(f"{repo} has a detached HEAD; there is no current branch")
    detail = {"repo": str(repo), "expected": str(expected), "current": current}
    if current == str(expected):
        return VerifierResult.verified(f"on branch {current}", **detail)
    return VerifierResult.contradicted(f"on branch {current}, expected {expected}", **detail)
