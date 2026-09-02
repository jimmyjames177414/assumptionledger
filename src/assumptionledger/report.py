"""Human-readable rendering of a check run.

Falls back to ASCII markers when the terminal encoding cannot represent the tick and
cross, because a UnicodeEncodeError on a Windows console is a worse failure than a plainer
report.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import IO

from .engine import CheckReport, Row
from .explain import summarise
from .models import Severity, State

_UNICODE_MARKERS = {
    State.VERIFIED: "✓",
    State.CONTRADICTED: "✗",
    State.UNVERIFIABLE: "?",
    State.INFERRED: "~",
    State.EXPIRED: "!",
    State.UNVERIFIED: ".",
    State.SUPERSEDED: "-",
}
_ASCII_MARKERS = {**_UNICODE_MARKERS, State.VERIFIED: "+", State.CONTRADICTED: "x"}

CLAIM_WIDTH = 48
LINE_WIDTH = 100


def _s(count: int) -> str:
    return "" if count == 1 else "s"


def _supports_unicode(stream: IO[str] | None) -> bool:
    encoding = getattr(stream, "encoding", None) or ""
    try:
        "✓✗".encode(encoding or "ascii")
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def markers(stream: IO[str] | None = None) -> dict[State, str]:
    return _UNICODE_MARKERS if _supports_unicode(stream or sys.stdout) else _ASCII_MARKERS


def status_phrase(row: Row) -> str:
    state = row.assumption.state
    verifier = row.assumption.verification.type if row.assumption.verification else None
    if state is State.VERIFIED:
        suffix = " (cached, still fresh)" if row.reused else ""
        return f"verified via {verifier or 'unknown'}{suffix}"
    if state is State.CONTRADICTED:
        actual = row.assumption.observed.actual if row.assumption.observed else ""
        return f"contradicted - {actual}"
    if state is State.UNVERIFIABLE:
        return f"unverifiable - {row.reason or 'no reason recorded'}"
    if state is State.INFERRED:
        return "inferred - not promoted, so never checked"
    if state is State.SUPERSEDED:
        return "superseded"
    return str(state.value)


def _order(rows: Sequence[Row]) -> list[Row]:
    rank = {Severity.CRITICAL: 0, Severity.WARN: 1, Severity.INFO: 2}
    state_rank = {
        State.CONTRADICTED: 0,
        State.UNVERIFIABLE: 1,
        State.INFERRED: 2,
        State.EXPIRED: 3,
        State.VERIFIED: 4,
        State.UNVERIFIED: 5,
        State.SUPERSEDED: 6,
    }
    return sorted(
        rows,
        key=lambda r: (
            rank[r.assumption.severity],
            state_rank[r.assumption.state],
            r.assumption.claim,
        ),
    )


def render(report: CheckReport, *, verbose: bool = False, stream: IO[str] | None = None) -> str:
    """The report a person reads."""
    symbol = markers(stream)
    lines: list[str] = ["ASSUMPTIONS"]
    if report.ledger.source:
        lines[0] = f"ASSUMPTIONS  ({report.ledger.source})"
    lines.append("")

    if not report.rows:
        lines.append("  (none - the extractor found nothing in this trace)")
        lines.append("")
        return "\n".join(lines)

    for row in _order(report.rows):
        claim = row.assumption.claim
        phrase = status_phrase(row)
        prefix = f"  {symbol[row.assumption.state]} "
        if len(prefix) + max(len(claim), CLAIM_WIDTH) + 2 + len(phrase) <= LINE_WIDTH:
            lines.append(f"{prefix}{claim.ljust(CLAIM_WIDTH)}  {phrase}")
        else:
            lines.append(f"{prefix}{claim}")
            lines.append(f"{' ' * len(prefix)}  {phrase}")
        if verbose:
            origin = row.assumption.origin
            provenance = f"rule {origin.rule}" if origin.rule else f"extractor {origin.extractor}"
            if origin.step is not None:
                provenance += f", trace step {origin.step}"
            lines.append(
                f"{' ' * len(prefix)}  [{row.assumption.severity.value}] {provenance} "
                f"[{row.assumption.id}]"
            )

    lines.append("")
    lines.append(f"{len(report.rows)} assumption{_s(len(report.rows))} - {summarise(report)}")

    if report.blocked:
        lines.append("")
        reasons: list[str] = []
        if report.contradicted_critical:
            count = len(report.contradicted_critical)
            reasons.append(f"{count} critical assumption{_s(count)} contradicted")
        if report.options.strict and report.unchecked_critical:
            count = len(report.unchecked_critical)
            reasons.append(
                f"{count} critical assumption{_s(count)} could not be checked (--strict)"
            )
        lines.append(f"BLOCKED - {'; '.join(reasons)}")
        for row in report.contradicted_critical:
            actual = row.assumption.observed.actual if row.assumption.observed else ""
            lines.append(f"  {symbol[State.CONTRADICTED]} {row.assumption.claim}")
            lines.append(f"      actually: {actual}")
        lines.append("")
        lines.append("Run `assumptionledger explain <ledger>` for the structured replan payload.")
    lines.append("")
    return "\n".join(lines)
