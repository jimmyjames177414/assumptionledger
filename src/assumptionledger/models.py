"""Core data model.

An :class:`Assumption` is a claim an agent is relying on, in a form a machine can check.
A :class:`Ledger` is a file of them. Everything here is plain dataclasses so a ledger
round-trips through YAML or JSON with no framework.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

LEDGER_VERSION = "0.1"


def utcnow() -> datetime:
    """Timezone-aware now, in UTC."""
    return datetime.now(timezone.utc)


def to_iso(value: datetime) -> str:
    """ISO-8601 with a trailing ``Z``, which is what the schemas expect."""
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class Severity(str, Enum):
    """How much a contradiction of this assumption matters."""

    CRITICAL = "critical"
    WARN = "warn"
    INFO = "info"


class State(str, Enum):
    """Lifecycle state of an assumption.

    ``verified`` / ``contradicted`` / ``unverifiable`` are LTL3's
    ``true`` / ``false`` / ``inconclusive`` renamed - see NOVELTY.md, we do not claim them.
    """

    INFERRED = "inferred"
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"
    UNVERIFIABLE = "unverifiable"


class Verdict(str, Enum):
    """The three-valued result of running one verifier.

    There is deliberately no fourth value. A verifier that cannot run returns
    ``UNVERIFIABLE`` - never ``VERIFIED``, never ``CONTRADICTED``.
    """

    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    UNVERIFIABLE = "unverifiable"


VERDICT_TO_STATE: Mapping[Verdict, State] = {
    Verdict.VERIFIED: State.VERIFIED,
    Verdict.CONTRADICTED: State.CONTRADICTED,
    Verdict.UNVERIFIABLE: State.UNVERIFIABLE,
}


@dataclass(frozen=True)
class Origin:
    """Where an assumption came from. Provenance is not optional in this tool."""

    extractor: str
    rule: str | None = None
    step: int | None = None
    model: str | None = None
    confidence: float | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(
            {
                "extractor": self.extractor,
                "rule": self.rule,
                "step": self.step,
                "model": self.model,
                "confidence": self.confidence,
                "note": self.note,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Origin:
        return cls(
            extractor=str(data.get("extractor", "unknown")),
            rule=_opt_str(data.get("rule")),
            step=_opt_int(data.get("step")),
            model=_opt_str(data.get("model")),
            confidence=_opt_float(data.get("confidence")),
            note=_opt_str(data.get("note")),
        )


@dataclass(frozen=True)
class VerifierSpec:
    """How to check a claim against reality.

    ``config`` is left as a free-form mapping on purpose: verifiers are a registry that
    contributors extend, and a closed union would make that a core-code change.
    """

    type: str
    config: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, **self.config}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VerifierSpec:
        config = {k: v for k, v in data.items() if k != "type"}
        return cls(type=str(data["type"]), config=config)


@dataclass(frozen=True)
class Observation:
    """What was actually seen the last time the verifier ran."""

    verdict: Verdict
    actual: str
    at: datetime
    verifier: str | None = None
    duration_ms: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(
            {
                "verdict": self.verdict.value,
                "actual": self.actual,
                "at": to_iso(self.at),
                "verifier": self.verifier,
                "duration_ms": self.duration_ms,
                "detail": self.detail or None,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Observation:
        return cls(
            verdict=Verdict(data["verdict"]),
            actual=str(data.get("actual", "")),
            at=from_iso(str(data["at"])),
            verifier=_opt_str(data.get("verifier")),
            duration_ms=_opt_int(data.get("duration_ms")),
            detail=dict(data.get("detail") or {}),
        )


@dataclass(frozen=True)
class Transition:
    """One state change, kept so the history of a belief is auditable."""

    at: datetime
    from_state: State
    to_state: State
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "at": to_iso(self.at),
            "from": self.from_state.value,
            "to": self.to_state.value,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Transition:
        return cls(
            at=from_iso(str(data["at"])),
            from_state=State(data["from"]),
            to_state=State(data["to"]),
            reason=str(data.get("reason", "")),
        )


def assumption_id(claim: str, rule: str | None = None) -> str:
    """Content-addressed id, derived from the claim and the rule that produced it.

    Deliberately not a ULID. A stable id is what makes ``assumptionledger diff`` meaningful
    across runs, and it keeps output reproducible. The trace step is *not* part of the id,
    so an agent that pushes twice states the same assumption once - the ledger records the
    first step at which the belief appeared.
    """
    digest = hashlib.sha256(f"{claim}|{rule or ''}".encode())
    return "a" + digest.hexdigest()[:12]


@dataclass
class Assumption:
    """A single machine-checkable belief."""

    claim: str
    origin: Origin
    severity: Severity = Severity.WARN
    state: State = State.UNVERIFIED
    verification: VerifierSpec | None = None
    observed: Observation | None = None
    expires_at: datetime | None = None
    id: str = ""
    tags: list[str] = field(default_factory=list)
    history: list[Transition] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.id:
            self.id = assumption_id(self.claim, self.origin.rule)

    @property
    def is_critical(self) -> bool:
        return self.severity is Severity.CRITICAL

    def satisfies_critical_gate(self) -> bool:
        """Only a verified assumption satisfies a critical gate.

        In particular an ``inferred`` assumption never does, which is what keeps
        LLM-proposed claims from being trusted (see ``extract/llm.py``).
        """
        return self.state is State.VERIFIED

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(
            {
                "id": self.id,
                "claim": self.claim,
                "origin": self.origin.to_dict(),
                "severity": self.severity.value,
                "state": self.state.value,
                "verification": self.verification.to_dict() if self.verification else None,
                "observed": self.observed.to_dict() if self.observed else None,
                "expires_at": to_iso(self.expires_at) if self.expires_at else None,
                "tags": self.tags or None,
                "history": [t.to_dict() for t in self.history] or None,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Assumption:
        verification = data.get("verification")
        observed = data.get("observed")
        expires_at = data.get("expires_at")
        return cls(
            claim=str(data["claim"]),
            origin=Origin.from_dict(data.get("origin") or {"extractor": "unknown"}),
            severity=Severity(data.get("severity", Severity.WARN.value)),
            state=State(data.get("state", State.UNVERIFIED.value)),
            verification=VerifierSpec.from_dict(verification) if verification else None,
            observed=Observation.from_dict(observed) if observed else None,
            expires_at=from_iso(str(expires_at)) if expires_at else None,
            id=str(data.get("id") or ""),
            tags=[str(t) for t in data.get("tags") or []],
            history=[Transition.from_dict(t) for t in data.get("history") or []],
        )


@dataclass
class Ledger:
    """A file of assumptions plus where they came from."""

    assumptions: list[Assumption] = field(default_factory=list)
    version: str = LEDGER_VERSION
    generated_at: datetime = field(default_factory=utcnow)
    source: str | None = None
    tool: str = "assumptionledger"
    meta: dict[str, Any] = field(default_factory=dict)

    def by_id(self, assumption_id_: str) -> Assumption | None:
        for assumption in self.assumptions:
            if assumption.id == assumption_id_:
                return assumption
        return None

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(
            {
                "ledger_version": self.version,
                "tool": self.tool,
                "generated_at": to_iso(self.generated_at),
                "source": self.source,
                "meta": self.meta or None,
                "assumptions": [a.to_dict() for a in self.assumptions],
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Ledger:
        generated = data.get("generated_at")
        return cls(
            assumptions=[Assumption.from_dict(a) for a in data.get("assumptions") or []],
            version=str(data.get("ledger_version", LEDGER_VERSION)),
            generated_at=from_iso(str(generated)) if generated else utcnow(),
            source=_opt_str(data.get("source")),
            tool=str(data.get("tool", "assumptionledger")),
            meta=dict(data.get("meta") or {}),
        )


# --- small helpers ----------------------------------------------------------------


def _drop_none(data: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v is not None}


def _opt_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _opt_float(value: Any) -> float | None:
    return None if value is None else float(value)


def sorted_assumptions(assumptions: Sequence[Assumption]) -> list[Assumption]:
    """Stable presentation order: critical first, then by claim."""
    rank = {Severity.CRITICAL: 0, Severity.WARN: 1, Severity.INFO: 2}
    return sorted(assumptions, key=lambda a: (rank[a.severity], a.claim))
