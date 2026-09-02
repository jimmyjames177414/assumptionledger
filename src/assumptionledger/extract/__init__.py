"""Extraction: turning a trace into the assumptions behind it.

Two extractors, and the difference between them is the whole design:

* :mod:`.rules` is deterministic, offline, and produces ``unverified`` assumptions that
  can go on to be verified. It is the product.
* :mod:`.llm` is opt-in, needs an endpoint, and produces ``inferred`` assumptions that
  cannot be verified until something trustworthy promotes them.
"""

from __future__ import annotations

from . import llm, rules
from .rules import ExtractionResult, Rule, RuleError, load_rules
from .traces import Step, Trace, TraceFormatError, load_trace, load_trace_data

__all__ = [
    "ExtractionResult",
    "Rule",
    "RuleError",
    "Step",
    "Trace",
    "TraceFormatError",
    "llm",
    "load_rules",
    "load_trace",
    "load_trace_data",
    "rules",
]
