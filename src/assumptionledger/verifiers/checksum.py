"""The ``checksum`` verifier - "this file is still the one I read".

The literal TOCTOU check: an agent read a file, formed a belief from it, and is now about
to act. If the digest still matches, the belief is at least based on current bytes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from .base import (
    VerifierConfigError,
    VerifierContext,
    VerifierResult,
    VerifierUnavailable,
    register,
    resolve_path,
)

_ALGORITHMS = ("sha256", "sha1", "md5", "sha512")
_CHUNK = 1 << 20


@register(
    "checksum",
    description="Check that a file's digest still matches a recorded value.",
    config_keys=("path", "algorithm", "expect"),
)
def checksum(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    path = resolve_path(ctx, config.get("path"))
    algorithm = str(config.get("algorithm", "sha256")).lower()
    if algorithm not in _ALGORITHMS:
        raise VerifierConfigError(f"'algorithm' must be one of {_ALGORITHMS}, got {algorithm!r}")
    expected = config.get("expect")
    if not expected:
        raise VerifierConfigError("missing required config key 'expect' (the digest to match)")

    digest = hashlib.new(algorithm)
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(_CHUNK):
                digest.update(chunk)
    except FileNotFoundError as exc:
        # The file being gone is an answer to a *checksum* question only in the weakest
        # sense; we cannot compute a digest, so we do not know.
        raise VerifierUnavailable(f"cannot checksum {path}: file does not exist") from exc
    except OSError as exc:
        raise VerifierUnavailable(f"cannot read {path}: {exc}") from exc

    actual_digest = digest.hexdigest()
    detail = {
        "path": str(path),
        "algorithm": algorithm,
        "expected_digest": str(expected),
        "actual_digest": actual_digest,
    }
    if actual_digest == str(expected).strip().lower():
        return VerifierResult.verified(f"{algorithm}({path.name}) = {actual_digest}", **detail)
    return VerifierResult.contradicted(
        f"{algorithm}({path.name}) = {actual_digest}, expected {expected}", **detail
    )
