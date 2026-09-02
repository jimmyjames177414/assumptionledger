"""Ledger diffing, with the emphasis on spotting a ledger that got weaker.

This is the mitigation NOVELTY.md promises for the inherited hard problem: it does not
stop an agent writing itself an easier set of preconditions, but it makes the change
visible in review instead of invisible.
"""

from __future__ import annotations

from assumptionledger.diff import diff, render
from assumptionledger.models import Assumption, Ledger, Origin, Severity, VerifierSpec


def make(claim: str, severity: Severity = Severity.CRITICAL, rule: str = "r") -> Assumption:
    return Assumption(
        claim=claim,
        origin=Origin(extractor="rules", rule=rule),
        severity=severity,
        verification=VerifierSpec("file_exists", {"path": "x"}),
    )


class TestDiff:
    def test_identical_ledgers_report_no_change(self) -> None:
        ledger = Ledger(assumptions=[make("a"), make("b")])
        result = diff(ledger, Ledger(assumptions=[make("a"), make("b")]))
        assert result.is_empty
        assert "No change" in render(result)

    def test_an_added_assumption(self) -> None:
        result = diff(Ledger(assumptions=[make("a")]), Ledger(assumptions=[make("a"), make("b")]))
        assert [a.claim for a in result.added] == ["b"]

    def test_a_removed_assumption(self) -> None:
        result = diff(Ledger(assumptions=[make("a"), make("b")]), Ledger(assumptions=[make("a")]))
        assert [a.claim for a in result.removed] == ["b"]

    def test_ids_are_stable_across_runs_so_the_same_claim_matches(self) -> None:
        assert make("a").id == make("a").id

    def test_a_changed_claim_reads_as_a_removal_plus_an_addition(self) -> None:
        result = diff(Ledger(assumptions=[make("a")]), Ledger(assumptions=[make("a modified")]))
        assert len(result.added) == 1
        assert len(result.removed) == 1

    def test_a_changed_verifier_is_reported(self) -> None:
        old = make("a")
        new = make("a")
        new.verification = VerifierSpec("file_exists", {"path": "somewhere-else"})
        result = diff(Ledger(assumptions=[old]), Ledger(assumptions=[new]))
        assert result.changed[0][2] == ["verification"]


class TestWeakening:
    def test_a_dropped_critical_assumption_is_called_out(self) -> None:
        result = diff(
            Ledger(assumptions=[make("a", Severity.CRITICAL), make("b", Severity.WARN)]),
            Ledger(assumptions=[make("b", Severity.WARN)]),
        )
        assert [a.claim for a in result.dropped_critical] == ["a"]
        assert "WEAKENED" in render(result)

    def test_a_downgraded_severity_is_called_out(self) -> None:
        result = diff(
            Ledger(assumptions=[make("a", Severity.CRITICAL)]),
            Ledger(assumptions=[make("a", Severity.INFO)]),
        )
        assert len(result.weakened) == 1
        output = render(result)
        assert "WEAKENED" in output
        assert "critical -> info" in output

    def test_an_upgraded_severity_is_not_called_weakening(self) -> None:
        result = diff(
            Ledger(assumptions=[make("a", Severity.INFO)]),
            Ledger(assumptions=[make("a", Severity.CRITICAL)]),
        )
        assert result.weakened == []
        assert "WEAKENED" not in render(result)

    def test_a_dropped_warn_assumption_is_not_flagged_as_weakening(self) -> None:
        result = diff(
            Ledger(assumptions=[make("a", Severity.WARN)]),
            Ledger(assumptions=[]),
        )
        assert result.dropped_critical == []
        assert "WEAKENED" not in render(result)

    def test_the_json_form_carries_the_same_signal(self) -> None:
        result = diff(
            Ledger(assumptions=[make("a", Severity.CRITICAL)]),
            Ledger(assumptions=[]),
        )
        payload = result.to_dict()
        assert payload["dropped_critical"] == [make("a").id]
