"""The ``env_var`` verifier.

The simplest one in the set, and the only one that can always run: the environment is
always readable, so this never returns ``unverifiable``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from .base import VerifierConfigError, VerifierContext, VerifierResult, register


@register(
    "env_var",
    description="Check that an environment variable is set, or set to a particular value.",
    config_keys=("name", "expect", "must_be_set"),
)
def env_var(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    name = config.get("name")
    if not name:
        raise VerifierConfigError("missing required config key 'name'")
    name = str(name)
    environment = ctx.env if ctx.env is not None else os.environ
    value = environment.get(name)
    is_set = value is not None
    # Never echo the value: environment variables routinely hold credentials.
    detail = {"name": name, "is_set": is_set}

    if "expect" in config:
        expected = str(config["expect"])
        if not is_set:
            return VerifierResult.contradicted(f"${name} is not set", **detail)
        if value == expected:
            return VerifierResult.verified(f"${name} = {expected!r}", **detail, matched=True)
        return VerifierResult.contradicted(
            f"${name} is set but does not equal {expected!r}", **detail, matched=False
        )

    must_be_set = bool(config.get("must_be_set", True))
    if is_set == must_be_set:
        return VerifierResult.verified(f"${name} is {'set' if is_set else 'not set'}", **detail)
    return VerifierResult.contradicted(f"${name} is {'set' if is_set else 'not set'}", **detail)
