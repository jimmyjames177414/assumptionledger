"""Running the verifiers.

The engine's job is narrow: for each assumption, decide whether it may be checked, check
it, and record what happened. Its one invariant is the one from ``verifiers/base.py``,
enforced here a second time:

    **Anything that is not a clean pass or a clean fail becomes ``unverifiable``.**

A verifier that raises, a verifier type that does not exist, a malformed spec, a missing
verifier, a gate that is closed - all of them land in ``unverifiable``. There is no path
through this module that turns "we could not check" into "checked and fine".

The second invariant lives here and nowhere else, because this is the only place it could
be bypassed:

    **Only a ``rules``-authored assumption may carry a verifier that executes a program.**

AgentTrust rejects execution-based verification precisely because it reintroduces "the
very arbitrary-execution risk we are guarding against", and that objection is correct for
any design where model output can reach a command. So model output cannot reach one:
``command`` verifiers may only come from the version-controlled rule YAML in this
repository, and ``--allow-commands`` does not lift that. See SECURITY.md.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import verifiers
from .models import (
    VERDICT_TO_STATE,
    Assumption,
    Ledger,
    Observation,
    Severity,
    State,
    Verdict,
    utcnow,
)
from .states import transition

#: Why an assumption was not checked at all (as opposed to checked and unverifiable).
NOT_CHECKED_INFERRED = (
    "inferred, not promoted; a model-proposed claim is not evidence until a human or a "
    "rule promotes it (assumptionledger promote)"
)
NOT_CHECKED_SUPERSEDED = "superseded"

#: The only provenance that may carry a program-executing verifier. Deliberately one
#: entry: the commands this tool runs come from rule YAML that lives in version control
#: and changes through a pull request, never from a ledger someone handed us.
TRUSTED_COMMAND_EXTRACTORS = frozenset({"rules"})

UNTRUSTED_COMMAND_REASON = (
    "refused: a program-executing verifier on a {extractor}-authored assumption. Only "
    "rules-authored assumptions may run commands, and --allow-commands does not lift this"
)


@dataclass(frozen=True)
class CheckOptions:
    """Everything that changes what a check is allowed to do."""

    cwd: Path = field(default_factory=Path.cwd)
    allow_commands: bool = False
    allow_network: bool = False
    timeout: float = verifiers.base.DEFAULT_TIMEOUT_SECONDS
    #: Also block on a critical assumption that could not be checked (fail closed).
    strict: bool = False
    #: Skip re-running a verifier whose previous verdict has not yet expired.
    reuse_fresh: bool = False
    env: Mapping[str, str] | None = None

    def to_context(self) -> verifiers.VerifierContext:
        return verifiers.VerifierContext(
            cwd=self.cwd,
            allow_commands=self.allow_commands,
            allow_network=self.allow_network,
            timeout=self.timeout,
            env=self.env,
        )


@dataclass
class Row:
    """One assumption's outcome in one check run."""

    assumption: Assumption
    verdict: Verdict | None
    reason: str = ""
    duration_ms: int = 0
    reused: bool = False

    @property
    def blocking(self) -> bool:
        return self.assumption.is_critical and self.assumption.state is State.CONTRADICTED


@dataclass
class CheckReport:
    """The result of ``assumptionledger check``."""

    ledger: Ledger
    rows: list[Row] = field(default_factory=list)
    started_at: datetime = field(default_factory=utcnow)
    options: CheckOptions = field(default_factory=CheckOptions)

    @property
    def counts(self) -> dict[str, int]:
        tally: dict[str, int] = {state.value: 0 for state in State}
        for row in self.rows:
            tally[row.assumption.state.value] += 1
        return tally

    @property
    def contradicted_critical(self) -> list[Row]:
        return [r for r in self.rows if r.blocking]

    @property
    def unchecked_critical(self) -> list[Row]:
        """Critical assumptions we could not settle - the fail-closed candidates."""
        return [
            r
            for r in self.rows
            if r.assumption.is_critical
            and r.assumption.state in (State.UNVERIFIABLE, State.INFERRED)
        ]

    @property
    def blocked(self) -> bool:
        if self.contradicted_critical:
            return True
        return bool(self.options.strict and self.unchecked_critical)

    @property
    def exit_code(self) -> int:
        return 1 if self.blocked else 0


def _settle(assumption: Assumption, verdict: Verdict, actual: str, reason: str) -> None:
    """Record an outcome, moving the assumption's state if the move is legal."""
    target = VERDICT_TO_STATE[verdict]
    assumption.observed = Observation(
        verdict=verdict,
        actual=actual,
        at=utcnow(),
        verifier=assumption.verification.type if assumption.verification else None,
        detail={},
    )
    if assumption.state is not target:
        transition(assumption, target, reason)


def check_assumption(
    assumption: Assumption, options: CheckOptions, now: datetime | None = None
) -> Row:
    """Check one assumption. Never raises; every failure mode becomes a verdict."""
    moment = now or utcnow()

    if assumption.state is State.SUPERSEDED:
        return Row(assumption=assumption, verdict=None, reason=NOT_CHECKED_SUPERSEDED)

    if assumption.state is State.INFERRED:
        # The containment rule, enforced at the only place it could be bypassed.
        return Row(assumption=assumption, verdict=None, reason=NOT_CHECKED_INFERRED)

    if (
        options.reuse_fresh
        and assumption.state is State.VERIFIED
        and assumption.observed is not None
    ):
        if assumption.expires_at is None or assumption.expires_at > moment:
            return Row(assumption=assumption, verdict=Verdict.VERIFIED, reason="", reused=True)
        transition(assumption, State.EXPIRED, "verdict aged out; re-checking")

    spec = assumption.verification
    if spec is None:
        reason = "no verifier attached; the claim was named but cannot be checked"
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(assumption=assumption, verdict=Verdict.UNVERIFIABLE, reason=reason)

    info = verifiers.get(spec.type)
    if info is None:
        reason = f"unknown verifier type {spec.type!r}"
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(assumption=assumption, verdict=Verdict.UNVERIFIABLE, reason=reason)

    if info.executes_arbitrary and assumption.origin.extractor not in TRUSTED_COMMAND_EXTRACTORS:
        # Checked before the opt-in flag, because the flag does not lift this one.
        reason = UNTRUSTED_COMMAND_REASON.format(extractor=assumption.origin.extractor)
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(assumption=assumption, verdict=Verdict.UNVERIFIABLE, reason=reason)

    gate = info.gate_flag
    if gate == "--allow-commands" and not options.allow_commands:
        reason = "command verifiers are disabled; re-run with --allow-commands to run them"
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(assumption=assumption, verdict=Verdict.UNVERIFIABLE, reason=reason)
    if gate == "--allow-network" and not options.allow_network:
        reason = "network verifiers are disabled; re-run with --allow-network to run them"
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(assumption=assumption, verdict=Verdict.UNVERIFIABLE, reason=reason)

    context = options.to_context()
    started = time.monotonic()
    try:
        result = info.fn(spec.config, context)
    except verifiers.VerifierUnavailable as exc:
        reason = str(exc)
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(
            assumption=assumption,
            verdict=Verdict.UNVERIFIABLE,
            reason=reason,
            duration_ms=_elapsed(started),
        )
    except Exception as exc:
        # A verifier that crashes told us nothing. The alternative - letting the exception
        # escape - would abort the run and leave every later assumption unexamined.
        reason = f"verifier {spec.type!r} raised {type(exc).__name__}: {exc}"
        _settle(assumption, Verdict.UNVERIFIABLE, reason, reason)
        return Row(
            assumption=assumption,
            verdict=Verdict.UNVERIFIABLE,
            reason=reason,
            duration_ms=_elapsed(started),
        )

    duration = _elapsed(started)
    _settle(assumption, result.verdict, result.actual, f"{spec.type}: {result.actual}")
    if assumption.observed is not None:
        assumption.observed = Observation(
            verdict=result.verdict,
            actual=result.actual,
            at=assumption.observed.at,
            verifier=spec.type,
            duration_ms=duration,
            detail=dict(result.detail),
        )
    return Row(
        assumption=assumption,
        verdict=result.verdict,
        reason="" if result.verdict is not Verdict.UNVERIFIABLE else result.actual,
        duration_ms=duration,
    )


def check(ledger: Ledger, options: CheckOptions | None = None) -> CheckReport:
    """Check every assumption in ``ledger``, in place, and report."""
    resolved = options or CheckOptions()
    report = CheckReport(ledger=ledger, options=resolved)
    moment = utcnow()
    for assumption in ledger.assumptions:
        report.rows.append(check_assumption(assumption, resolved, now=moment))
    return report


def critical_gate_satisfied(assumptions: Sequence[Assumption]) -> bool:
    """True only if every critical assumption is verified.

    Used by the tests that pin the containment rule: an ``inferred`` assumption is not
    verified, so a ledger whose critical claims came from a model never passes this.
    """
    return all(a.satisfies_critical_gate() for a in assumptions if a.severity is Severity.CRITICAL)


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
