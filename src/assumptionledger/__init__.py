"""assumptionledger - make an agent's implicit assumptions explicit, then check them.

The public surface, in the order you would use it::

    from assumptionledger import load_trace, extract_with_rules, check, explain

    trace = load_trace("run.json")
    ledger = extract_with_rules(trace)          # deterministic, offline, no model
    report = check(ledger)                      # runs the verifiers
    payload = explain(report)                   # what to tell the planner
"""

from __future__ import annotations

from .diff import diff
from .engine import CheckOptions, CheckReport, check, critical_gate_satisfied
from .explain import explain
from .extract.rules import ExtractionResult, load_rules
from .extract.rules import extract as _extract_with_rules
from .extract.traces import Trace, load_trace, load_trace_data
from .models import (
    Assumption,
    Ledger,
    Observation,
    Origin,
    Severity,
    State,
    Verdict,
    VerifierSpec,
)
from .states import IllegalTransition, promote, transition
from .store import LedgerStore, load_ledger, save_ledger

__version__ = "0.1.0"


def extract_with_rules(trace: Trace, source: str | None = None) -> Ledger:
    """Run the deterministic extractor and wrap the result in a :class:`Ledger`."""
    result: ExtractionResult = _extract_with_rules(trace, load_rules())
    return Ledger(assumptions=result.assumptions, source=source or trace.source)


__all__ = [
    "Assumption",
    "CheckOptions",
    "CheckReport",
    "ExtractionResult",
    "IllegalTransition",
    "Ledger",
    "LedgerStore",
    "Observation",
    "Origin",
    "Severity",
    "State",
    "Trace",
    "Verdict",
    "VerifierSpec",
    "__version__",
    "check",
    "critical_gate_satisfied",
    "diff",
    "explain",
    "extract_with_rules",
    "load_ledger",
    "load_rules",
    "load_trace",
    "load_trace_data",
    "promote",
    "save_ledger",
    "transition",
]
