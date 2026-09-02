"""The command line: exit codes, severity gating, and round-tripping a ledger."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from assumptionledger.cli import main
from assumptionledger.models import State
from assumptionledger.store import load_ledger

PUSH_TRACE = {
    "steps": [{"tool": "bash", "arguments": {"command": "git push origin main"}}],
}


def write_trace(path: Path, data: dict[str, object] | None = None) -> Path:
    path.write_text(json.dumps(data or PUSH_TRACE), encoding="utf-8")
    return path


class TestExtract:
    def test_it_writes_a_ledger_and_reports_the_count(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        trace = write_trace(tmp_path / "run.json")
        out = tmp_path / "a.yaml"
        assert main(["extract", str(trace), "-o", str(out)]) == 0
        assert "assumption(s)" in capsys.readouterr().out
        assert load_ledger(out).assumptions

    def test_it_prints_to_stdout_without_o(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        trace = write_trace(tmp_path / "run.json")
        assert main(["extract", str(trace)]) == 0
        assert "assumptions:" in capsys.readouterr().out

    def test_json_format(self, tmp_path: Path) -> None:
        trace = write_trace(tmp_path / "run.json")
        out = tmp_path / "a.json"
        main(["extract", str(trace), "-o", str(out), "--format", "json"])
        assert json.loads(out.read_text(encoding="utf-8"))["assumptions"]

    def test_the_rules_extractor_reports_zero_model_calls(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        trace = write_trace(tmp_path / "run.json")
        assert main(["extract", str(trace), "--dry-run"]) == 0
        assert "0 model calls" in capsys.readouterr().out

    def test_a_missing_trace_is_a_usage_error_not_a_crash(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["extract", str(tmp_path / "nope.json")]) == 2
        assert "no such file" in capsys.readouterr().err

    def test_a_malformed_trace_is_a_usage_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        path = tmp_path / "run.json"
        path.write_text('{"nonsense": true}', encoding="utf-8")
        assert main(["extract", str(path)]) == 2
        assert "error:" in capsys.readouterr().err


class TestCheckExitCodes:
    def test_clean_repository_exits_zero(self, git_repo: Path, tmp_path: Path) -> None:
        trace = write_trace(tmp_path / "run.json")
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        assert main(["check", str(ledger), "--cwd", str(git_repo)]) == 0

    def test_dirty_repository_exits_one(
        self, git_repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
        trace = write_trace(tmp_path / "run.json")
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        assert main(["check", str(ledger), "--cwd", str(git_repo)]) == 1
        assert "BLOCKED" in capsys.readouterr().out

    def test_a_warn_level_contradiction_does_not_block(
        self, git_repo: Path, tmp_path: Path
    ) -> None:
        """Only critical assumptions gate. A warn contradiction is reported and allowed."""
        trace = write_trace(
            tmp_path / "run.json",
            {"steps": [{"tool": "bash", "arguments": {"command": "git merge nosuchbranch"}}]},
        )
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        assert main(["check", str(ledger), "--cwd", str(git_repo), "--allow-commands"]) == 0

    def test_a_missing_ledger_is_a_usage_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["check", str(tmp_path / "nope.yaml")]) == 2

    def test_a_file_that_is_not_a_ledger_is_a_usage_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        path = tmp_path / "notaledger.yaml"
        path.write_text("just: a mapping\n", encoding="utf-8")
        assert main(["check", str(path)]) == 2
        assert "no 'assumptions' key" in capsys.readouterr().err


class TestCheckOutput:
    def test_json_output_is_machine_readable(
        self, git_repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
        trace = write_trace(tmp_path / "run.json")
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        capsys.readouterr()
        main(["check", str(ledger), "--cwd", str(git_repo), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert payload["blocked"] is True
        assert payload["exit_code"] == 1
        assert payload["counts"]["contradicted"] >= 1

    def test_write_persists_the_verdicts(self, git_repo: Path, tmp_path: Path) -> None:
        trace = write_trace(tmp_path / "run.json")
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        main(["check", str(ledger), "--cwd", str(git_repo), "--write"])
        reloaded = load_ledger(ledger)
        assert any(a.state is State.VERIFIED for a in reloaded.assumptions)
        assert any(a.observed is not None for a in reloaded.assumptions)
        assert any(a.history for a in reloaded.assumptions)

    def test_verbose_shows_provenance(
        self, git_repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        trace = write_trace(tmp_path / "run.json")
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        capsys.readouterr()
        main(["check", str(ledger), "--cwd", str(git_repo), "--verbose"])
        assert "git-push-requires-clean-tree" in capsys.readouterr().out


class TestExplainCommand:
    def test_it_prints_json_and_mirrors_the_check_exit_code(
        self, git_repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
        trace = write_trace(tmp_path / "run.json")
        ledger = tmp_path / "a.yaml"
        main(["extract", str(trace), "-o", str(ledger)])
        capsys.readouterr()
        assert main(["explain", str(ledger), "--cwd", str(git_repo)]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["next_action"] == "replan"


class TestPromoteCommand:
    def _inferred_ledger(self, tmp_path: Path) -> tuple[Path, str]:
        from assumptionledger.models import Assumption, Ledger, Origin
        from assumptionledger.store import save_ledger

        assumption = Assumption(
            claim="the target is staging",
            origin=Origin(extractor="llm", model="mock-1"),
            state=State.INFERRED,
        )
        path = tmp_path / "a.yaml"
        save_ledger(Ledger(assumptions=[assumption]), path)
        return path, assumption.id

    def test_promoting_by_id(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        path, assumption_id = self._inferred_ledger(tmp_path)
        assert main(["promote", str(path), "--id", assumption_id]) == 0
        assert load_ledger(path).assumptions[0].state is State.UNVERIFIED

    def test_promoting_all(self, tmp_path: Path) -> None:
        path, _ = self._inferred_ledger(tmp_path)
        assert main(["promote", str(path), "--id", "all"]) == 0
        assert load_ledger(path).assumptions[0].state is State.UNVERIFIED

    def test_the_reason_is_recorded_in_history(self, tmp_path: Path) -> None:
        path, assumption_id = self._inferred_ledger(tmp_path)
        main(["promote", str(path), "--id", assumption_id, "--reason", "checked by hand"])
        history = load_ledger(path).assumptions[0].history
        assert "checked by hand" in history[0].reason
        assert "human" in history[0].reason

    def test_an_unknown_id_is_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        path, _ = self._inferred_ledger(tmp_path)
        assert main(["promote", str(path), "--id", "nope"]) == 2


class TestDiffCommand:
    def test_it_reports_a_dropped_critical_assumption(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        old = tmp_path / "old.yaml"
        new = tmp_path / "new.yaml"
        main(["extract", str(write_trace(tmp_path / "run.json")), "-o", str(old)])
        main(
            [
                "extract",
                str(write_trace(tmp_path / "run2.json", {"steps": []})),
                "-o",
                str(new),
            ]
        )
        capsys.readouterr()
        assert main(["diff", str(old), str(new)]) == 0
        output = capsys.readouterr().out
        assert "WEAKENED" in output
        assert "dropped critical assumption" in output

    def test_json_output(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        path = tmp_path / "a.yaml"
        main(["extract", str(write_trace(tmp_path / "run.json")), "-o", str(path)])
        capsys.readouterr()
        main(["diff", str(path), str(path), "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert payload["added"] == [] and payload["removed"] == []


class TestIntrospectionCommands:
    def test_rules_count(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["rules", "--count"]) == 0
        assert "rules" in capsys.readouterr().out

    def test_rules_json_is_parseable(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["rules", "--json"])
        payload = json.loads(capsys.readouterr().out)
        assert all("id" in rule and "emits" in rule for rule in payload)

    def test_verifiers_listing_names_the_gates(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["verifiers"])
        output = capsys.readouterr().out
        assert "--allow-commands" in output
        assert "--allow-network" in output

    def test_verifiers_json(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["verifiers", "--json"])
        payload = json.loads(capsys.readouterr().out)
        gated = {v["name"]: v["gated_by"] for v in payload}
        assert gated["command"] == "--allow-commands"
        assert gated["file_exists"] is None
