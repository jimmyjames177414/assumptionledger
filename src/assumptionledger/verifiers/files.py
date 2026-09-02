"""Filesystem verifiers: ``file_exists`` and ``file_absent``.

Note the boundary these draw. "The file is not there" is an *answer* - the check ran and
the claim is false, so the verdict is ``contradicted``. "I was not allowed to look" is not
an answer, so the verdict is ``unverifiable``.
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
)

_KINDS = ("any", "file", "dir")


def _kind_of(path: Path) -> str:
    if path.is_dir():
        return "dir"
    if path.is_file():
        return "file"
    return "other"


def _probe(config: Mapping[str, Any], ctx: VerifierContext) -> tuple[Path, bool, str]:
    """Return (resolved path, exists-and-matches-kind, description)."""
    path = resolve_path(ctx, config.get("path"))
    kind = str(config.get("kind", "any"))
    if kind not in _KINDS:
        raise VerifierConfigError(f"'kind' must be one of {_KINDS}, got {kind!r}")
    try:
        exists = path.exists()
    except OSError as exc:  # permission denied on a parent directory, bad symlink loop
        raise VerifierUnavailable(f"could not stat {path}: {exc}") from exc
    if not exists:
        return path, False, f"{path} does not exist"
    actual_kind = _kind_of(path)
    if kind != "any" and actual_kind != kind:
        return path, False, f"{path} exists but is a {actual_kind}, not a {kind}"
    return path, True, f"{path} exists ({actual_kind})"


@register(
    "file_exists",
    description="Check that a path exists (optionally that it is a file or a directory).",
    config_keys=("path", "kind"),
)
def file_exists(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    path, ok, description = _probe(config, ctx)
    detail = {"path": str(path), "kind": str(config.get("kind", "any"))}
    if ok:
        return VerifierResult.verified(description, **detail)
    return VerifierResult.contradicted(description, **detail)


@register(
    "file_absent",
    description="Check that a path does NOT exist. Ignores 'kind': anything counts as present.",
    config_keys=("path",),
)
def file_absent(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    path = resolve_path(ctx, config.get("path"))
    try:
        present = path.exists()
    except OSError as exc:
        raise VerifierUnavailable(f"could not stat {path}: {exc}") from exc
    detail = {"path": str(path)}
    if present:
        return VerifierResult.contradicted(f"{path} already exists ({_kind_of(path)})", **detail)
    return VerifierResult.verified(f"{path} does not exist", **detail)
