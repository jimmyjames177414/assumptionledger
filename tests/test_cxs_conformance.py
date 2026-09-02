"""CXS v0.1 conformance, asserted on a real run of our own demo.

Per the spec, a project may not claim conformance without a test like this one. What we
claim is narrow and stated in ``docs/cxs-interop.md``: a check run writes a valid
``manifest.json`` and a valid ``outcomes.jsonl``. assumptionledger is not an experiment
runner, so it does not write ``trials.jsonl`` and does not claim to.
"""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from assumptionledger import cxs
from assumptionledger.engine import CheckOptions, check
from assumptionledger.extract.rules import extract, load_rules
from assumptionledger.extract.traces import Step, Trace
from assumptionledger.models import Ledger

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas" / "cxs"
RULES = load_rules()


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8")))


def run_check(git_repo: Path):
    (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
    trace = Trace(
        steps=[
            Step(0, "bash", {"command": "git push origin main"}),
            Step(1, "read_file", {"path": "notes.md"}),
        ],
        source="run.json",
    )
    ledger = Ledger(assumptions=extract(trace, RULES).assumptions, source="run.json")
    return check(ledger, CheckOptions(cwd=git_repo))


class TestConformance:
    def test_the_manifest_validates(self, git_repo: Path, tmp_path: Path) -> None:
        written = cxs.write_run(run_check(git_repo), tmp_path / "results")
        manifest = json.loads(written["manifest"].read_text(encoding="utf-8"))
        errors = sorted(validator("manifest.schema.json").iter_errors(manifest), key=str)
        assert not errors, [e.message for e in errors]
        assert manifest["cxs_version"] == "0.1"

    def test_every_outcome_line_validates(self, git_repo: Path, tmp_path: Path) -> None:
        written = cxs.write_run(run_check(git_repo), tmp_path / "results")
        lines = written["outcomes"].read_text(encoding="utf-8").splitlines()
        assert lines
        outcome_validator = validator("outcome.schema.json")
        for line in lines:
            errors = sorted(outcome_validator.iter_errors(json.loads(line)), key=str)
            assert not errors, [e.message for e in errors]

    def test_outcomes_are_one_json_object_per_line(self, git_repo: Path, tmp_path: Path) -> None:
        written = cxs.write_run(run_check(git_repo), tmp_path / "results")
        for line in written["outcomes"].read_text(encoding="utf-8").splitlines():
            assert isinstance(json.loads(line), dict)


class TestHonestMapping:
    def test_unverifiable_scores_null_rather_than_zero(self, git_repo: Path) -> None:
        """A check that could not run is not a failed check. Scoring it 0.0 would lie."""
        report = run_check(git_repo)
        outcomes = {o["trial_id"]: o for o in cxs.build_outcomes(report)}
        unknown = [row for row in report.rows if row.assumption.state.value == "unverifiable"]
        assert unknown, "the fixture should produce at least one unverifiable assumption"
        for row in unknown:
            assert outcomes[row.assumption.id]["score"] is None
            assert outcomes[row.assumption.id]["passed"] is None

    def test_verified_and_contradicted_score_one_and_zero(self, git_repo: Path) -> None:
        report = run_check(git_repo)
        outcomes = {o["trial_id"]: o for o in cxs.build_outcomes(report)}
        for row in report.rows:
            if row.assumption.state.value == "verified":
                assert outcomes[row.assumption.id] == {
                    **outcomes[row.assumption.id],
                    "score": 1.0,
                    "passed": True,
                }
            elif row.assumption.state.value == "contradicted":
                assert outcomes[row.assumption.id]["score"] == 0.0
                assert outcomes[row.assumption.id]["passed"] is False

    def test_determinism_is_not_claimed(self, git_repo: Path) -> None:
        """CXS forbids claiming determinism without observing it across repeats."""
        manifest = cxs.build_manifest(run_check(git_repo))
        assert manifest["determinism"] == "stochastic"
        assert manifest["repeats"] == 1

    def test_no_model_or_intervention_is_invented(self, git_repo: Path) -> None:
        manifest = cxs.build_manifest(run_check(git_repo))
        assert manifest["models"] == []
        assert manifest["interventions"] == []
        assert manifest["totals"]["model_calls"] == 0

    def test_the_scorer_names_the_verifier_that_produced_the_result(self, git_repo: Path) -> None:
        outcomes = cxs.build_outcomes(run_check(git_repo))
        scorers = {o["scorer"] for o in outcomes}
        assert "assumption_verifier:git_clean:v1" in scorers


class TestThroughTheCli:
    def test_cxs_out_writes_both_files(self, git_repo: Path, tmp_path: Path) -> None:
        from assumptionledger.cli import main
        from assumptionledger.store import save_ledger

        ledger_path = tmp_path / "a.yaml"
        trace = Trace(steps=[Step(0, "bash", {"command": "git push origin main"})])
        save_ledger(Ledger(assumptions=extract(trace, RULES).assumptions), ledger_path)
        out = tmp_path / "results"
        main(["check", str(ledger_path), "--cwd", str(git_repo), "--cxs-out", str(out)])
        assert (out / "manifest.json").is_file()
        assert (out / "outcomes.jsonl").is_file()
