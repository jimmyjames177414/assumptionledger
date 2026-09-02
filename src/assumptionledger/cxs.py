"""Interop with the Context Experiment Interchange Spec (CXS) v0.1.

assumptionledger is not an experiment runner, so only part of CXS applies. What maps
cleanly is the *outcome* half: a verifier scoring a claim is the same shape as a scorer
scoring a trial. The mapping is one-way and deliberately narrow:

===========================  ==========================================================
CXS field                    assumptionledger
===========================  ==========================================================
``trial_id``                 the assumption's content-addressed id
``scorer``                   ``assumption_verifier:<verifier type>:v1``
``score`` / ``passed``       ``1.0``/true when verified, ``0.0``/false when contradicted,
                             **null when unverifiable** - the whole point of the third
                             verdict is that it is not a zero
``detail``                   the verifier's observation
===========================  ==========================================================

``interventions`` and ``models`` are empty: nothing here perturbs a context or calls a
model during a check. ``determinism`` is reported as ``stochastic`` because CXS forbids
claiming determinism without having observed identical output across repeats, and a check
runs once. See ``docs/cxs-interop.md``.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from pathlib import Path
from typing import Any

from .engine import CheckReport
from .models import State, to_iso, utcnow

CXS_VERSION = "0.1"
SCORER_PREFIX = "assumption_verifier"
TOOL_VERSION = "0.1.0"

_SCORE = {
    State.VERIFIED: (1.0, True),
    State.CONTRADICTED: (0.0, False),
}


def experiment_id(report: CheckReport) -> str:
    seed = f"{report.ledger.source or ''}|{to_iso(report.started_at)}|{len(report.rows)}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:26]


def build_manifest(report: CheckReport) -> dict[str, Any]:
    ledger_bytes = json.dumps(report.ledger.to_dict(), sort_keys=True).encode("utf-8")
    return {
        "cxs_version": CXS_VERSION,
        "experiment_id": experiment_id(report),
        "tool": {"name": "assumptionledger", "version": TOOL_VERSION},
        "created_at": to_iso(utcnow()),
        "models": [],
        "interventions": [],
        "dataset": {
            "name": report.ledger.source or "ledger",
            "sha256": hashlib.sha256(ledger_bytes).hexdigest(),
            "n_items": len(report.rows),
            "source": report.ledger.source or "in-memory ledger",
        },
        "scorer": f"{SCORER_PREFIX}:v1",
        "repeats": 1,
        "seed": None,
        "determinism": "stochastic",
        "cache": {"hits": 0, "misses": 0},
        "totals": {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
        "environment": {
            "python": platform.python_version(),
            "platform": sys.platform,
        },
        "notes": (
            "A check run, expressed as CXS outcomes. No model was called and no "
            "intervention was applied, so 'models' and 'interventions' are empty. "
            "'determinism' is reported as stochastic because CXS requires observing "
            "identical output across repeats before claiming otherwise, and a check runs "
            "once. An unverifiable assumption has a null score, not a zero."
        ),
    }


def build_outcomes(report: CheckReport) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = []
    for row in report.rows:
        verifier = row.assumption.verification.type if row.assumption.verification else "none"
        score, passed = _SCORE.get(row.assumption.state, (None, None))
        detail: dict[str, Any] = {
            "claim": row.assumption.claim,
            "severity": row.assumption.severity.value,
            "state": row.assumption.state.value,
            "extractor": row.assumption.origin.extractor,
            "rule": row.assumption.origin.rule,
        }
        if row.assumption.observed is not None:
            detail["actual"] = row.assumption.observed.actual
        if row.reason:
            detail["reason"] = row.reason
        outcomes.append(
            {
                "trial_id": row.assumption.id,
                "scorer": f"{SCORER_PREFIX}:{verifier}:v1",
                "score": score,
                "passed": passed,
                "detail": detail,
            }
        )
    return outcomes


def write_run(report: CheckReport, out_dir: Path | str) -> dict[str, Path]:
    """Write ``manifest.json`` and ``outcomes.jsonl`` into ``out_dir``."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    manifest_path = directory / "manifest.json"
    outcomes_path = directory / "outcomes.jsonl"
    manifest_path.write_text(json.dumps(build_manifest(report), indent=2) + "\n", encoding="utf-8")
    with outcomes_path.open("w", encoding="utf-8") as handle:
        for outcome in build_outcomes(report):
            handle.write(json.dumps(outcome, sort_keys=True) + "\n")
    return {"manifest": manifest_path, "outcomes": outcomes_path}
