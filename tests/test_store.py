"""Ledger files and the optional SQLite history."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from assumptionledger.engine import CheckOptions, check
from assumptionledger.models import (
    Assumption,
    Ledger,
    Observation,
    Origin,
    Severity,
    State,
    Verdict,
    VerifierSpec,
    utcnow,
)
from assumptionledger.store import (
    LedgerFormatError,
    LedgerStore,
    dump_ledger,
    load_ledger,
    save_ledger,
)


def sample_ledger(tmp_path: Path) -> Ledger:
    (tmp_path / "there.txt").write_text("x", encoding="utf-8")
    return Ledger(
        source="run.json",
        assumptions=[
            Assumption(
                claim="there.txt exists",
                origin=Origin(extractor="rules", rule="t", step=0),
                severity=Severity.CRITICAL,
                verification=VerifierSpec("file_exists", {"path": "there.txt"}),
            ),
            Assumption(
                claim="gone.txt exists",
                origin=Origin(extractor="rules", rule="t2", step=1),
                severity=Severity.WARN,
                verification=VerifierSpec("file_exists", {"path": "gone.txt"}),
            ),
        ],
    )


class TestLedgerFiles:
    def test_yaml_round_trip_preserves_everything(self, tmp_path: Path) -> None:
        ledger = sample_ledger(tmp_path)
        check(ledger, CheckOptions(cwd=tmp_path))
        path = save_ledger(ledger, tmp_path / "a.yaml")
        reloaded = load_ledger(path)
        assert [a.to_dict() for a in reloaded.assumptions] == [
            a.to_dict() for a in ledger.assumptions
        ]

    def test_json_round_trip(self, tmp_path: Path) -> None:
        ledger = sample_ledger(tmp_path)
        path = save_ledger(ledger, tmp_path / "a.json")
        assert json.loads(path.read_text(encoding="utf-8"))["ledger_version"] == "0.1"
        assert len(load_ledger(path).assumptions) == 2

    def test_the_format_follows_the_extension(self, tmp_path: Path) -> None:
        ledger = sample_ledger(tmp_path)
        save_ledger(ledger, tmp_path / "a.json")
        assert (tmp_path / "a.json").read_text(encoding="utf-8").lstrip().startswith("{")

    def test_an_unknown_format_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="unknown format"):
            dump_ledger(sample_ledger(tmp_path), "toml")

    def test_a_non_ledger_file_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "x.yaml"
        path.write_text("- just\n- a list\n", encoding="utf-8")
        with pytest.raises(LedgerFormatError):
            load_ledger(path)

    def test_a_bad_enum_value_is_rejected_not_coerced(self, tmp_path: Path) -> None:
        path = tmp_path / "x.yaml"
        path.write_text(
            "ledger_version: '0.1'\nassumptions:\n  - claim: x\n    severity: apocalyptic\n",
            encoding="utf-8",
        )
        with pytest.raises(LedgerFormatError):
            load_ledger(path)


class TestExpiry:
    def _verified(self, tmp_path: Path, expires_in: timedelta) -> Assumption:
        (tmp_path / "there.txt").write_text("x", encoding="utf-8")
        return Assumption(
            claim="there.txt exists",
            origin=Origin(extractor="rules", rule="t"),
            state=State.VERIFIED,
            verification=VerifierSpec("file_exists", {"path": "there.txt"}),
            observed=Observation(
                verdict=Verdict.VERIFIED, actual="there", at=utcnow(), verifier="file_exists"
            ),
            expires_at=utcnow() + expires_in,
        )

    def test_a_fresh_verdict_is_reused_when_asked(self, tmp_path: Path) -> None:
        assumption = self._verified(tmp_path, timedelta(hours=1))
        report = check(
            Ledger(assumptions=[assumption]), CheckOptions(cwd=tmp_path, reuse_fresh=True)
        )
        assert report.rows[0].reused is True

    def test_an_expired_verdict_is_re_checked(self, tmp_path: Path) -> None:
        assumption = self._verified(tmp_path, timedelta(hours=-1))
        report = check(
            Ledger(assumptions=[assumption]), CheckOptions(cwd=tmp_path, reuse_fresh=True)
        )
        assert report.rows[0].reused is False
        assert assumption.state is State.VERIFIED
        assert any(t.to_state is State.EXPIRED for t in assumption.history)

    def test_without_the_flag_everything_is_re_checked(self, tmp_path: Path) -> None:
        assumption = self._verified(tmp_path, timedelta(hours=1))
        report = check(Ledger(assumptions=[assumption]), CheckOptions(cwd=tmp_path))
        assert report.rows[0].reused is False

    def test_a_stale_pass_is_never_reported_as_fresh_evidence(self, tmp_path: Path) -> None:
        """The file goes away after the verdict expires: the re-check must catch it."""
        assumption = self._verified(tmp_path, timedelta(hours=-1))
        (tmp_path / "there.txt").unlink()
        check(Ledger(assumptions=[assumption]), CheckOptions(cwd=tmp_path, reuse_fresh=True))
        assert assumption.state is State.CONTRADICTED


class TestSqliteHistory:
    def test_a_run_is_recorded(self, tmp_path: Path) -> None:
        ledger = sample_ledger(tmp_path)
        report = check(ledger, CheckOptions(cwd=tmp_path))
        store = LedgerStore(tmp_path / "ledger.db")
        run_id = store.record(report)
        assert run_id == 1
        assert len(list(store.iter_observations())) == 2

    def test_history_is_append_only_across_runs(self, tmp_path: Path) -> None:
        store = LedgerStore(tmp_path / "ledger.db")
        ledger = sample_ledger(tmp_path)
        target = ledger.assumptions[0].id
        store.record(check(ledger, CheckOptions(cwd=tmp_path)))
        (tmp_path / "there.txt").unlink()
        store.record(check(ledger, CheckOptions(cwd=tmp_path)))
        history = store.history(target)
        assert [row["state"] for row in history] == ["verified", "contradicted"]

    def test_export_writes_one_json_object_per_line(self, tmp_path: Path) -> None:
        store = LedgerStore(tmp_path / "ledger.db")
        store.record(check(sample_ledger(tmp_path), CheckOptions(cwd=tmp_path)))
        out = tmp_path / "history.jsonl"
        assert store.export_jsonl(out) == 2
        lines = out.read_text(encoding="utf-8").splitlines()
        assert all(isinstance(json.loads(line), dict) for line in lines)
        assert json.loads(lines[0])["payload"]["claim"]

    def test_reopening_an_existing_store_does_not_lose_data(self, tmp_path: Path) -> None:
        path = tmp_path / "ledger.db"
        LedgerStore(path).record(check(sample_ledger(tmp_path), CheckOptions(cwd=tmp_path)))
        assert len(list(LedgerStore(path).iter_observations())) == 2
