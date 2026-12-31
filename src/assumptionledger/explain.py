"""``assumptionledger explain`` - the replan payload.

Every gate we surveyed ends in allow, deny or ask. That is fine for a human operator and
close to useless for a planner, which needs to know *what is actually true* so it can
produce a different plan rather than the same plan again.

So a contradiction here is not a refusal, it is information:

    you assumed X; X is false; here is what is actually the case; here is where the
    belief came from.

The payload is JSON with a version string, meant to be handed straight back to whatever
produced the trace. ``next_action`` is a convenience - the commodity allow/deny/ask part -
and the structured body is the point.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .engine import CheckReport, Row
from .models import State, to_iso, utcnow

EXPLAIN_SCHEMA = "assumptionledger.explain/v0.1"

#: The three things a planner can usefully be told to do next.
NEXT_ACTIONS = ("proceed", "replan", "ask_human")


def _without_own_folders(value: Any, cwd: Path) -> Any:
    """``value`` with the checked folder written as ``.`` and the home folder as ``~``.

    The payload goes to a model, and a full path carries the name of a person's home folder.
    """
    if isinstance(value, dict):
        return {k: _without_own_folders(v, cwd) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_own_folders(v, cwd) for v in value]
    if not isinstance(value, str):
        return value
    home = Path(os.path.expanduser("~"))
    for folder, short in ((cwd, "."), (home, "~"), (home.resolve(), "~")):
        if folder.is_absolute() and folder != Path(folder.anchor):
            # A trace on Windows may have either kind of slash.
            for written in (str(folder), folder.as_posix()):
                # Not the start of a longer name: /home/jo is not in /home/joan.
                value = re.sub(re.escape(written) + r"(?![\w-]|\.\w)", short, value)
    return value


def _evidence(row: Row) -> dict[str, Any]:
    observed = row.assumption.observed
    if observed is None:
        return {"verifier": None, "checked": False, "detail": {}}
    return {
        "verifier": observed.verifier,
        "checked": True,
        "observed_at": to_iso(observed.at),
        "detail": observed.detail,
    }


def _origin(row: Row) -> dict[str, Any]:
    origin = row.assumption.origin
    return {
        "extractor": origin.extractor,
        "rule": origin.rule,
        "trace_step": origin.step,
        "model": origin.model,
    }


def _contradiction(row: Row) -> dict[str, Any]:
    actual = row.assumption.observed.actual if row.assumption.observed else row.reason
    return {
        "id": row.assumption.id,
        "severity": row.assumption.severity.value,
        "you_assumed": row.assumption.claim,
        "actually": actual,
        "evidence": _evidence(row),
        "origin": _origin(row),
        "replan_hint": (
            f'Do not treat "{row.assumption.claim}" as true. What is actually the case: '
            f"{actual}. Revise the step this came from before retrying."
        ),
    }


def _unknown(row: Row) -> dict[str, Any]:
    reason = row.reason or (row.assumption.observed.actual if row.assumption.observed else "")
    return {
        "id": row.assumption.id,
        "severity": row.assumption.severity.value,
        "you_assumed": row.assumption.claim,
        "why_unknown": reason,
        "origin": _origin(row),
        "replan_hint": (
            f'"{row.assumption.claim}" could not be checked ({reason}). Treat it as '
            "unknown: either establish it another way or choose a step that does not "
            "depend on it."
        ),
    }


def _confirmed(row: Row) -> dict[str, Any]:
    return {
        "id": row.assumption.id,
        "severity": row.assumption.severity.value,
        "claim": row.assumption.claim,
        "evidence": _evidence(row),
    }


def next_action(report: CheckReport) -> str:
    """``replan`` if something critical is false, ``ask_human`` if something critical is
    unknown, otherwise ``proceed``.

    Warn-level and info-level contradictions appear in the payload but do not change this
    value; escalating them is the caller's decision, not ours.
    """
    if report.contradicted_critical:
        return "replan"
    if report.unchecked_critical:
        return "ask_human"
    return "proceed"


def summarise(report: CheckReport) -> str:
    counts = report.counts
    parts = [
        f"{counts[State.VERIFIED.value]} verified",
        f"{counts[State.CONTRADICTED.value]} contradicted",
        f"{counts[State.UNVERIFIABLE.value]} unverifiable",
    ]
    if counts[State.INFERRED.value]:
        parts.append(f"{counts[State.INFERRED.value]} inferred (not promoted)")
    critical = len(report.contradicted_critical)
    lead = (
        f"{critical} critical assumption{'s' if critical != 1 else ''} contradicted"
        if critical
        else "no critical assumption is contradicted"
    )
    return f"{lead}; {', '.join(parts)}"


def explain(report: CheckReport) -> dict[str, Any]:
    """Build the replan payload for a completed check run."""
    contradicted = [r for r in report.rows if r.assumption.state is State.CONTRADICTED]
    unknown = [
        r
        for r in report.rows
        if r.assumption.state in (State.UNVERIFIABLE, State.INFERRED, State.EXPIRED)
    ]
    verified = [r for r in report.rows if r.assumption.state is State.VERIFIED]

    payload = {
        "schema": EXPLAIN_SCHEMA,
        "generated_at": to_iso(utcnow()),
        "source": report.ledger.source,
        "verdict": "blocked" if report.blocked else "clear",
        "next_action": next_action(report),
        "summary": summarise(report),
        "contradicted": [_contradiction(r) for r in contradicted],
        "unverifiable": [_unknown(r) for r in unknown],
        "still_true": [_confirmed(r) for r in verified],
        "counts": report.counts,
    }
    shortened: dict[str, Any] = _without_own_folders(payload, report.options.cwd)
    return shortened
