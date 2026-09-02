"""The assumption lifecycle, as an explicit state machine.

One rule matters more than the rest and is enforced here rather than by convention:

    ``inferred`` cannot become ``verified``.

An inferred assumption is a *guess* about what the agent believes - typically produced by
the ``llm`` extractor. It has to be promoted to ``unverified`` by a human or by a
deterministic rule before any evidence can be attached to it. That is the whole reason a
model cannot talk its way past a critical gate.
"""

from __future__ import annotations

from collections.abc import Mapping

from .models import Assumption, State, Transition, utcnow

#: Which promoters may move an assumption out of ``inferred``.
PROMOTERS = frozenset({"human", "rule"})

LEGAL_TRANSITIONS: Mapping[State, frozenset[State]] = {
    # A guess. It may only be promoted (to unverified) or replaced. Note the absence of
    # State.VERIFIED - this is the LLM containment rule.
    State.INFERRED: frozenset({State.UNVERIFIED, State.SUPERSEDED, State.INFERRED}),
    # Has a verifier, has not been run (or the last run told us nothing).
    State.UNVERIFIED: frozenset(
        {State.VERIFIED, State.CONTRADICTED, State.UNVERIFIABLE, State.SUPERSEDED}
    ),
    # Checked and true - which is a fact about the past, so it can go stale.
    State.VERIFIED: frozenset(
        {
            State.VERIFIED,
            State.CONTRADICTED,
            State.UNVERIFIABLE,
            State.EXPIRED,
            State.SUPERSEDED,
        }
    ),
    # Checked and false. The world can change back.
    State.CONTRADICTED: frozenset(
        {State.VERIFIED, State.CONTRADICTED, State.UNVERIFIABLE, State.SUPERSEDED}
    ),
    # We could not find out. A later run may be able to.
    State.UNVERIFIABLE: frozenset(
        {State.VERIFIED, State.CONTRADICTED, State.UNVERIFIABLE, State.SUPERSEDED}
    ),
    # Was verified, then the verdict aged out.
    State.EXPIRED: frozenset(
        {State.VERIFIED, State.CONTRADICTED, State.UNVERIFIABLE, State.SUPERSEDED}
    ),
    # Terminal. Replaced by another assumption.
    State.SUPERSEDED: frozenset(),
}

TERMINAL_STATES = frozenset({State.SUPERSEDED})

#: States in which an assumption is treated as evidence-bearing.
SETTLED_STATES = frozenset({State.VERIFIED, State.CONTRADICTED})


class IllegalTransition(ValueError):
    """Raised when a caller tries to move an assumption somewhere it may not go."""

    def __init__(self, from_state: State, to_state: State) -> None:
        super().__init__(
            f"illegal assumption transition {from_state.value} -> {to_state.value}"
            + (
                "; an inferred assumption must be promoted to 'unverified' first"
                if from_state is State.INFERRED and to_state is State.VERIFIED
                else ""
            )
        )
        self.from_state = from_state
        self.to_state = to_state


def can_transition(from_state: State, to_state: State) -> bool:
    """True if ``from_state -> to_state`` is a legal move."""
    return to_state in LEGAL_TRANSITIONS[from_state]


def transition(assumption: Assumption, to_state: State, reason: str) -> Assumption:
    """Move ``assumption`` to ``to_state``, recording the move in its history.

    Raises :class:`IllegalTransition` rather than silently clamping, because a silent
    clamp is how a guess becomes a fact.
    """
    if not can_transition(assumption.state, to_state):
        raise IllegalTransition(assumption.state, to_state)
    assumption.history.append(
        Transition(at=utcnow(), from_state=assumption.state, to_state=to_state, reason=reason)
    )
    assumption.state = to_state
    return assumption


def promote(assumption: Assumption, by: str, reason: str) -> Assumption:
    """Promote an ``inferred`` assumption to ``unverified``.

    ``by`` must be ``human`` or ``rule``. A model may not promote its own guess; that is
    the point of the containment rule.
    """
    if by not in PROMOTERS:
        raise ValueError(f"promoter must be one of {sorted(PROMOTERS)}, got {by!r}")
    if assumption.state is not State.INFERRED:
        raise ValueError(
            f"only an inferred assumption can be promoted, {assumption.id} is "
            f"{assumption.state.value}"
        )
    return transition(assumption, State.UNVERIFIED, f"promoted by {by}: {reason}")


def supersede(assumption: Assumption, reason: str) -> Assumption:
    """Retire an assumption. Terminal."""
    return transition(assumption, State.SUPERSEDED, reason)
