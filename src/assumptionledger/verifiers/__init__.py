"""Verifier registry.

Importing this package registers every built-in verifier. Adding one is a
``good-first-issue``: write the function, decorate it with ``@register``, import it here,
and add a test that covers the case where it *cannot* run.
"""

from __future__ import annotations

from . import checksum, command, env, files, git, http, jsonpath  # noqa: F401
from .base import (
    REGISTRY,
    CommandOutput,
    VerifierConfigError,
    VerifierContext,
    VerifierInfo,
    VerifierResult,
    VerifierUnavailable,
    get,
    register,
    resolve_path,
    run_argv,
)

__all__ = [
    "REGISTRY",
    "CommandOutput",
    "VerifierConfigError",
    "VerifierContext",
    "VerifierInfo",
    "VerifierResult",
    "VerifierUnavailable",
    "get",
    "register",
    "resolve_path",
    "run_argv",
]
