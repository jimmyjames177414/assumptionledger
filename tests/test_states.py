"""The lifecycle state machine, including the one transition that must never exist."""

from __future__ import annotations

import pytest

from assumptionledger.models import Assumption, Origin, State
from assumptionledger.states import (
    LEGAL_TRANSITIONS,
    IllegalTransition,
    can_transition,
    promote,
    supersede,
    transition,
)


def make(state: State = State.UNVERIFIED) -> Assumption:
    return Assumption(claim="the sky is blue", origin=Origin(extractor="rules"), state=state)


class TestContainment:
    """An inferred assumption cannot become verified. This is the LLM containment rule."""

    def test_inferred_cannot_go_straight_to_verified(self) -> None:
        assert not can_transition(State.INFERRED, State.VERIFIED)

    def test_inferred_to_verified_raises_with_a_useful_message(self) -> None:
        assumption = make(State.INFERRED)
        with pytest.raises(IllegalTransition) as caught:
            transition(assumption, State.VERIFIED, "should not be allowed")
        assert "must be promoted" in str(caught.value)
        assert assumption.state is State.INFERRED

    def test_inferred_cannot_go_straight_to_contradicted_either(self) -> None:
        # Not because contradicting a guess is harmful, but because a guess with no
        # verifier has no evidence to be contradicted by.
        assert not can_transition(State.INFERRED, State.CONTRADICTED)

    def test_promotion_is_the_only_way_out(self) -> None:
        assumption = make(State.INFERRED)
        promote(assumption, by="human", reason="operator vouched for it")
        assert assumption.state is State.UNVERIFIED
        transition(assumption, State.VERIFIED, "checked")
        assert assumption.state is State.VERIFIED

    def test_a_model_may_not_promote_its_own_guess(self) -> None:
        assumption = make(State.INFERRED)
        with pytest.raises(ValueError, match="promoter must be one of"):
            promote(assumption, by="llm", reason="I am confident")
        assert assumption.state is State.INFERRED

    @pytest.mark.parametrize("state", [State.UNVERIFIED, State.VERIFIED, State.CONTRADICTED])
    def test_only_inferred_assumptions_can_be_promoted(self, state: State) -> None:
        with pytest.raises(ValueError, match="only an inferred assumption"):
            promote(make(state), by="human", reason="nope")


class TestTransitions:
    def test_verified_can_be_contradicted_later(self) -> None:
        assumption = make(State.VERIFIED)
        transition(assumption, State.CONTRADICTED, "the world moved")
        assert assumption.state is State.CONTRADICTED

    def test_contradicted_can_recover(self) -> None:
        assumption = make(State.CONTRADICTED)
        transition(assumption, State.VERIFIED, "fixed")
        assert assumption.state is State.VERIFIED

    def test_unverifiable_can_settle_later(self) -> None:
        assumption = make(State.UNVERIFIABLE)
        transition(assumption, State.VERIFIED, "the tool got installed")
        assert assumption.state is State.VERIFIED

    def test_superseded_is_terminal(self) -> None:
        assert LEGAL_TRANSITIONS[State.SUPERSEDED] == frozenset()
        assumption = make(State.VERIFIED)
        supersede(assumption, "replaced by a2")
        for target in State:
            assert not can_transition(assumption.state, target)

    def test_history_records_every_move(self) -> None:
        assumption = make(State.INFERRED)
        promote(assumption, by="human", reason="reviewed")
        transition(assumption, State.VERIFIED, "checked")
        assert [(t.from_state, t.to_state) for t in assumption.history] == [
            (State.INFERRED, State.UNVERIFIED),
            (State.UNVERIFIED, State.VERIFIED),
        ]
        assert "reviewed" in assumption.history[0].reason

    def test_every_state_has_a_transition_table_entry(self) -> None:
        assert set(LEGAL_TRANSITIONS) == set(State)


class TestCriticalGate:
    def test_only_verified_satisfies_a_critical_gate(self) -> None:
        for state in State:
            assumption = make(state)
            assert assumption.satisfies_critical_gate() is (state is State.VERIFIED)
