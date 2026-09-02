"""The optional ``llm`` extractor.

Off by default, and deliberately hemmed in. Three rules are enforced here rather than
documented and hoped for:

1. **Everything it produces enters as ``inferred``.** An inferred assumption cannot
   transition straight to ``verified`` (see ``states.py``), so a model-proposed claim can
   never satisfy a critical gate on its own. A human (``assumptionledger promote``) or a
   deterministic rule (:func:`promote_with_rules`) has to promote it first.
2. **Any verifier the model proposes is discarded.** A verifier is a thing that runs on
   your machine. Letting a model author one would turn "ask the model what it assumed"
   into remote code execution, so the ``verification`` field is dropped unread.
3. **Nothing here ever ends up holding a program-executing verifier**, not even one a rule
   wrote. :func:`promote_with_rules` adopts a matching rule's verifier, but refuses to
   adopt a ``command`` one - the rules-authored assumption already carries that verifier,
   so nothing is lost, and the model is kept entirely out of the execution path.

Rule 3 is the answer to AgentTrust's objection that execution-based verification
"reintroduces the very arbitrary-execution risk we are guarding against". The engine
enforces it a second time at check time, because that is the only other place it could be
bypassed.

The model is useful for the assumptions no regex will ever find - domain beliefs, ordering
beliefs, beliefs about what a previous step returned. It is not useful as evidence.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence

from .. import verifiers
from ..models import Assumption, Origin, Severity, State, VerifierSpec
from ..provider import Provider, estimate_tokens
from ..states import promote
from .traces import Trace

SYSTEM_PROMPT = (
    "You audit AI agent traces. Given the steps an agent took, list the beliefs about the "
    "world the agent must be holding for those steps to make sense. Focus on beliefs that "
    "could be false without the agent noticing. Reply with a JSON array only. Each element "
    'must be an object with keys "claim" (a short declarative sentence, present tense), '
    '"severity" (one of critical, warn, info) and "why" (one sentence). No prose, no '
    "markdown fences, no other keys."
)

MAX_CLAIMS = 25
_JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)
_NORMALISE = re.compile(r"[^a-z0-9 ]+")


def render_trace(trace: Trace) -> str:
    """The user half of the prompt: the trace as compact readable text."""
    lines: list[str] = []
    if trace.agent:
        lines.append(f"agent: {trace.agent}")
    for step in trace.steps:
        arguments = ", ".join(f"{k}={v!r}" for k, v in step.string_arguments().items())
        lines.append(f"step {step.index}: {step.tool}({arguments})")
    return "\n".join(lines) if lines else "(empty trace)"


def build_messages(trace: Trace) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": render_trace(trace)},
    ]


def dry_run(trace: Trace) -> dict[str, int]:
    """What ``--dry-run`` prints: exactly what this extraction would cost, before spending."""
    messages = build_messages(trace)
    prompt = "\n".join(m["content"] for m in messages)
    return {
        "model_calls": 1,
        "estimated_prompt_tokens": estimate_tokens(prompt),
        "steps": len(trace.steps),
    }


def parse_response(text: str) -> list[dict[str, str]]:
    """Pull a JSON array of claims out of a model response.

    Tolerates markdown fences and leading prose, because models emit both. Anything that
    is not a JSON array of objects with a ``claim`` is dropped rather than guessed at.
    """
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = candidate.strip("`")
        candidate = candidate.split("\n", 1)[-1] if "\n" in candidate else candidate
    match = _JSON_ARRAY.search(candidate)
    if match is None:
        return []
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    claims: list[dict[str, str]] = []
    for item in parsed[:MAX_CLAIMS]:
        if not isinstance(item, Mapping):
            continue
        claim = str(item.get("claim", "")).strip()
        if not claim:
            continue
        claims.append(
            {
                "claim": claim,
                "severity": str(item.get("severity", "warn")).strip().lower(),
                "why": str(item.get("why", "")).strip(),
            }
        )
    return claims


def extract(trace: Trace, provider: Provider) -> list[Assumption]:
    """Ask the model what the agent was assuming. Output is always ``inferred``."""
    raw = provider.complete(build_messages(trace))
    assumptions: list[Assumption] = []
    seen: set[str] = set()
    for item in parse_response(raw):
        try:
            severity = Severity(item["severity"])
        except ValueError:
            severity = Severity.WARN
        assumption = Assumption(
            claim=item["claim"],
            origin=Origin(
                extractor="llm",
                model=provider.descriptor.model,
                note=item["why"] or None,
            ),
            severity=severity,
            # Not negotiable. See the module docstring.
            state=State.INFERRED,
            verification=None,
            tags=["llm-proposed"],
        )
        if assumption.id in seen:
            continue
        seen.add(assumption.id)
        assumptions.append(assumption)
    return assumptions


def normalise_claim(claim: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace. Used only for rule promotion."""
    return " ".join(_NORMALISE.sub(" ", claim.lower()).split())


def promote_with_rules(
    llm_assumptions: Sequence[Assumption], rule_assumptions: Sequence[Assumption]
) -> int:
    """Promote model claims that a deterministic rule independently found.

    The match is exact after normalisation - deliberately conservative. A near-miss stays
    ``inferred``, because the cost of wrongly promoting a claim is that a model gets to
    satisfy a critical gate, and the cost of wrongly leaving one alone is a ``?`` in a
    report. Returns the number promoted.

    A ``command`` verifier is never adopted, even from a matching rule. The rules-authored
    assumption is already in the ledger carrying that verifier, so refusing costs nothing
    and keeps model output entirely out of the path that starts a process.
    """
    by_claim = {normalise_claim(a.claim): a for a in rule_assumptions}
    promoted = 0
    for assumption in llm_assumptions:
        if assumption.state is not State.INFERRED:
            continue
        match = by_claim.get(normalise_claim(assumption.claim))
        if match is None:
            continue
        promote(
            assumption,
            by="rule",
            reason=f"claim independently found by rule {match.origin.rule}",
        )
        assumption.verification = (
            None if executes_a_program(match.verification) else match.verification
        )
        promoted += 1
    return promoted


def executes_a_program(spec: VerifierSpec | None) -> bool:
    """True if this verifier lets whoever wrote the spec choose a program to run."""
    if spec is None:
        return False
    info = verifiers.get(spec.type)
    return info is not None and info.executes_arbitrary
