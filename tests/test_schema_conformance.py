"""Our own output validates against our own vendored schemas.

The schemas in ``schemas/`` are the contract for anything that reads a ledger. A schema
nobody validates against is documentation, not a contract, so this file validates the
output of a **real run of the demo pipeline** rather than a hand-written fixture.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from assumptionledger.engine import CheckOptions, check
from assumptionledger.explain import explain
from assumptionledger.extract.rules import extract, load_rules
from assumptionledger.extract.traces import Step, Trace
from assumptionledger.models import Ledger
from assumptionledger.store import dump_ledger

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
RULES = load_rules()

TRACE = Trace(
    steps=[
        Step(0, "bash", {"command": "git push origin main"}),
        Step(1, "write_file", {"path": "src/app.py"}),
        Step(2, "read_file", {"path": "notes.md"}),
    ],
    source="run.json",
)


def validator(name: str) -> Draft202012Validator:
    """A validator that can resolve the sibling ``$ref`` between ledger and assumption."""
    registry: Registry = Registry()
    for path in SCHEMA_DIR.glob("*.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        registry = registry.with_resource(path.name, Resource.from_contents(schema))
    schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=registry)


@pytest.fixture
def checked(git_repo: Path):
    (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
    (git_repo / "src").mkdir()
    ledger = Ledger(assumptions=extract(TRACE, RULES).assumptions, source="run.json")
    report = check(ledger, CheckOptions(cwd=git_repo))
    return ledger, report


class TestLedgerSchema:
    def test_a_real_extraction_validates(self, checked) -> None:
        ledger, _ = checked
        errors = sorted(validator("ledger.schema.json").iter_errors(ledger.to_dict()), key=str)
        assert not errors, [f"{list(e.absolute_path)}: {e.message}" for e in errors]

    def test_a_checked_ledger_with_observations_and_history_validates(self, checked) -> None:
        ledger, _ = checked
        assert any(a.observed for a in ledger.assumptions)
        assert any(a.history for a in ledger.assumptions)
        assert validator("ledger.schema.json").is_valid(ledger.to_dict())

    def test_it_survives_a_yaml_round_trip(self, checked, tmp_path: Path) -> None:
        import yaml

        ledger, _ = checked
        reloaded = yaml.safe_load(dump_ledger(ledger, "yaml"))
        assert validator("ledger.schema.json").is_valid(reloaded)

    def test_the_schema_actually_rejects_something(self) -> None:
        """A schema that passes everything proves nothing."""
        bad = {"ledger_version": "0.1", "assumptions": [{"claim": "no id or origin"}]}
        assert not validator("ledger.schema.json").is_valid(bad)

    def test_an_unknown_state_is_rejected(self, checked) -> None:
        ledger, _ = checked
        payload = ledger.to_dict()
        payload["assumptions"][0]["state"] = "probably-fine"
        assert not validator("ledger.schema.json").is_valid(payload)


class TestExplainSchema:
    def test_a_real_payload_validates(self, checked) -> None:
        _, report = checked
        payload = explain(report)
        errors = sorted(validator("explain.schema.json").iter_errors(payload), key=str)
        assert not errors, [f"{list(e.absolute_path)}: {e.message}" for e in errors]

    def test_the_schema_rejects_an_unknown_next_action(self, checked) -> None:
        _, report = checked
        payload = explain(report)
        payload["next_action"] = "panic"
        assert not validator("explain.schema.json").is_valid(payload)
