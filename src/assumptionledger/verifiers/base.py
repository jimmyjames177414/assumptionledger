"""Verifier registry, context and the one safety rule that matters.

A verifier answers exactly one question: *is this claim true right now?* It returns one of
three verdicts. There is no fourth.

    **A verifier that cannot run returns ``UNVERIFIABLE``.**
    Never ``VERIFIED``, never ``CONTRADICTED``.

Missing binary, unreadable path, network down, timeout, disabled by policy, or an
unexpected crash all land in the same place: we do not know. Treating "the check could not
run" as "the check passed" would make this tool worse than not having it.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..models import Verdict

DEFAULT_TIMEOUT_SECONDS = 10.0


class VerifierUnavailable(Exception):
    """Raised by a verifier when it cannot determine an answer.

    Always converted to :attr:`Verdict.UNVERIFIABLE`, never to a pass or a fail.
    """


class VerifierConfigError(Exception):
    """Raised when a verifier spec is missing a required key or is malformed."""


@dataclass(frozen=True)
class VerifierResult:
    """The outcome of running one verifier."""

    verdict: Verdict
    actual: str
    detail: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def verified(cls, actual: str, **detail: Any) -> VerifierResult:
        return cls(Verdict.VERIFIED, actual, detail)

    @classmethod
    def contradicted(cls, actual: str, **detail: Any) -> VerifierResult:
        return cls(Verdict.CONTRADICTED, actual, detail)

    @classmethod
    def unverifiable(cls, actual: str, **detail: Any) -> VerifierResult:
        return cls(Verdict.UNVERIFIABLE, actual, detail)


@dataclass(frozen=True)
class VerifierContext:
    """Everything a verifier is allowed to know about the invocation."""

    cwd: Path = field(default_factory=Path.cwd)
    #: ``command`` verifiers stay off unless the operator opted in on THIS invocation.
    allow_commands: bool = False
    #: Verifiers that talk to the network are off for the same reason: an imported ledger
    #: should not be able to make your machine call out to a URL it chose.
    allow_network: bool = False
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    env: Mapping[str, str] | None = None


VerifierFn = Callable[[Mapping[str, Any], VerifierContext], VerifierResult]


@dataclass(frozen=True)
class VerifierInfo:
    name: str
    fn: VerifierFn
    description: str
    #: True only for verifiers where the *ledger file* chooses which process runs.
    #: These are refused unless ``--allow-commands`` is passed. See SECURITY.md.
    executes_arbitrary: bool
    #: True for verifiers that make an outbound request. Refused unless
    #: ``--allow-network`` is passed.
    performs_network: bool
    config_keys: tuple[str, ...]

    @property
    def gate_flag(self) -> str | None:
        """The CLI flag an operator must pass to enable this verifier, if any."""
        if self.executes_arbitrary:
            return "--allow-commands"
        if self.performs_network:
            return "--allow-network"
        return None


REGISTRY: dict[str, VerifierInfo] = {}


def register(
    name: str,
    *,
    description: str,
    executes_arbitrary: bool = False,
    performs_network: bool = False,
    config_keys: Sequence[str] = (),
) -> Callable[[VerifierFn], VerifierFn]:
    def decorate(fn: VerifierFn) -> VerifierFn:
        REGISTRY[name] = VerifierInfo(
            name=name,
            fn=fn,
            description=description,
            executes_arbitrary=executes_arbitrary,
            performs_network=performs_network,
            config_keys=tuple(config_keys),
        )
        return fn

    return decorate


def get(name: str) -> VerifierInfo | None:
    return REGISTRY.get(name)


# --- shared helpers ---------------------------------------------------------------


def resolve_path(ctx: VerifierContext, raw: Any, key: str = "path") -> Path:
    if raw is None:
        raise VerifierConfigError(f"missing required config key {key!r}")
    candidate = Path(str(raw)).expanduser()
    return candidate if candidate.is_absolute() else (ctx.cwd / candidate)


@dataclass(frozen=True)
class CommandOutput:
    exit_code: int
    stdout: str
    stderr: str


def run_argv(
    argv: Sequence[str],
    ctx: VerifierContext,
    cwd: Path | None = None,
) -> CommandOutput:
    """Run ``argv`` with no shell, converting every failure mode into ``VerifierUnavailable``.

    Missing program, missing working directory, timeout and OS error all raise, so a
    caller cannot mistake "could not run" for "passed".

    This function does not decide whether running the command is *allowed*. The typed
    verifiers (``git_clean``, ``git_branch``) pass an argv this package hard-codes and are
    always safe; the ``command`` verifier passes an argv taken from the ledger file and is
    gated on ``ctx.allow_commands`` before it gets here.
    """
    program = argv[0]
    if shutil.which(program) is None:
        raise VerifierUnavailable(f"{program!r} is not on PATH")
    workdir = cwd or ctx.cwd
    if not workdir.is_dir():
        raise VerifierUnavailable(f"working directory does not exist: {workdir}")
    try:
        completed = subprocess.run(
            list(argv),
            cwd=str(workdir),
            capture_output=True,
            text=True,
            timeout=ctx.timeout,
            shell=False,
            check=False,
            env=dict(ctx.env) if ctx.env is not None else None,
        )
    except subprocess.TimeoutExpired as exc:
        raise VerifierUnavailable(f"timed out after {ctx.timeout}s: {' '.join(argv)}") from exc
    except OSError as exc:
        raise VerifierUnavailable(f"could not run {' '.join(argv)}: {exc}") from exc
    return CommandOutput(
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )
