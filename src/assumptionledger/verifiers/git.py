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


def _taken_by(own_commit: Any, repo: Path, ctx: VerifierContext) -> set[str]:
    """The changes that a command's own ``git add`` or ``git commit -a`` will take.

    Whole status lines, not paths: a file that was deleted with ``git rm`` and written anew
    has two, and ``commit -a`` takes only the first.
    """
    if not isinstance(own_commit, Mapping):
        raise VerifierConfigError("'own_commit' must be a mapping")
    # A submodule with changes inside it stays dirty after the commit, so it does not count.
    status = ["git", "status", "--porcelain", "--ignore-submodules=dirty"]
    asked = []
    if own_commit.get("tracked"):
        asked.append([*status, "--untracked-files=no"])
    if paths := [str(p) for p in own_commit.get("paths") or ()]:
        asked.append([*status, "--untracked-files=all", "--", *paths])
    taken: set[str] = set()
    for argv in asked:
        output = run_argv(argv, ctx, cwd=repo)
        if output.exit_code == 0:
            taken.update(output.stdout.splitlines())
    return taken


@register(
    "git_clean",
    description="Check that a git working tree has no uncommitted or untracked changes.",
    config_keys=("repo", "untracked", "own_commit"),
)
def git_clean(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    repo = _repo(config, ctx)
    include_untracked = bool(config.get("untracked", True))
    argv = ["git", "status", "--porcelain"]
    if not include_untracked:
        argv.append("--untracked-files=no")
    own_commit = config.get("own_commit")
    if own_commit is not None and include_untracked:
        # Name every file, so that a new folder is not taken as one entry.
        argv.append("--untracked-files=all")
    output = run_argv(argv, ctx, cwd=repo)
    if output.exit_code != 0:
        raise VerifierUnavailable(f"git status failed in {repo}: {output.stderr.strip()}")

    entries = [line for line in output.stdout.splitlines() if line.strip()]
    changed = len(entries)
    if own_commit is not None:
        taken = _taken_by(own_commit, repo, ctx)
        entries = [line for line in entries if line[1] != " " and line not in taken]
    detail = {
        "repo": str(repo),
        "untracked": include_untracked,
        "changed_paths": [line[3:] for line in entries][:50],
        "changed_count": len(entries),
    }
    if own_commit is not None:
        detail["own_commit_count"] = changed - len(entries)
        if not entries:
            return VerifierResult.verified(
                f"the command commits all {changed} change(s) itself before this", **detail
            )
    if not entries:
        return VerifierResult.verified(f"working tree at {repo} is clean", **detail)
    names = ", ".join(line[3:] for line in entries[:5])
    more = f" (+{len(entries) - 5} more)" if len(entries) > 5 else ""
    if own_commit is not None:
        more += ", not in the command's own commit"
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
