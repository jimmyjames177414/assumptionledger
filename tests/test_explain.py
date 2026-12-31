"""The replan payload.

The claim this file backs up: a contradiction is routed back to the planner as
information, not just as a refusal. So the payload has to actually carry what is true,
where the belief came from, and what is still unknown - not merely "denied".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from assumptionledger.engine import CheckOptions, check
from assumptionledger.explain import (
    EXPLAIN_SCHEMA,
    NEXT_ACTIONS,
    _without_own_folders,
    explain,
    next_action,
)
from assumptionledger.extract.rules import extract, load_rules
from assumptionledger.extract.traces import Step, Trace
from assumptionledger.models import Assumption, Ledger, Origin, Severity, State, VerifierSpec

RULES = load_rules()


def dirty_repo_report(git_repo: Path):
    (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
    trace = Trace(steps=[Step(0, "bash", {"command": "git push origin main"})], source="run.json")
    ledger = Ledger(assumptions=extract(trace, RULES).assumptions, source="run.json")
    return check(ledger, CheckOptions(cwd=git_repo))


class TestPayloadShape:
    def test_it_is_versioned(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        assert payload["schema"] == EXPLAIN_SCHEMA
        assert payload["generated_at"].endswith("Z")

    def test_the_top_level_keys_are_stable(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        assert set(payload) == {
            "schema",
            "generated_at",
            "source",
            "verdict",
            "next_action",
            "summary",
            "contradicted",
            "unverifiable",
            "still_true",
            "counts",
        }

    def test_next_action_is_from_the_documented_set(self, git_repo: Path) -> None:
        assert explain(dirty_repo_report(git_repo))["next_action"] in NEXT_ACTIONS


class TestContradictionsCarryTheWorldState:
    def test_it_says_what_was_assumed_and_what_is_actually_true(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        entry = next(
            e for e in payload["contradicted"] if e["you_assumed"].startswith("the working tree")
        )
        assert entry["you_assumed"] == "the working tree is clean before pushing"
        assert "README.md" in entry["actually"]

    def test_it_carries_structured_evidence_not_just_a_sentence(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        entry = payload["contradicted"][0]
        assert entry["evidence"]["verifier"] == "git_clean"
        assert entry["evidence"]["checked"] is True
        assert entry["evidence"]["detail"]["changed_paths"] == ["README.md"]

    def test_it_says_where_the_belief_came_from(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        origin = payload["contradicted"][0]["origin"]
        assert origin["extractor"] == "rules"
        assert origin["rule"] == "git-push-requires-clean-tree"
        assert origin["trace_step"] == 0

    def test_the_replan_hint_is_actionable_prose(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        hint = payload["contradicted"][0]["replan_hint"]
        assert "Do not treat" in hint
        assert "README.md" in hint

    def test_verified_assumptions_are_listed_so_a_planner_can_keep_them(
        self, git_repo: Path
    ) -> None:
        payload = explain(dirty_repo_report(git_repo))
        assert payload["still_true"]
        assert all("claim" in entry for entry in payload["still_true"])


class TestThePayloadDoesNotCarryYourFolders:
    def test_the_checked_folder_and_the_home_folder_are_shortened(
        self, git_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = git_repo.parent
        for name in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(name, str(home))
        steps = [
            Step(0, "edit_file", {"path": "README.md"}),
            Step(1, "edit_file", {"path": "gone.md"}),
            Step(2, "edit_file", {"path": "~/repo-2/other.md"}),
            Step(3, "bash", {"command": "git push origin website"}),
            Step(4, "edit_file", {"path": str(home / "other" / "gone.txt")}),
            Step(5, "edit_file", {"path": (git_repo / "README.md").as_posix()}),
        ]
        ledger = Ledger(assumptions=extract(Trace(steps=steps)).assumptions)
        payload = explain(check(ledger, CheckOptions(cwd=git_repo)))
        assert json.dumps(str(home)).strip('"') not in json.dumps(payload)
        actually = [e["actually"] for e in payload["contradicted"]]
        assert any(a.startswith("~") and "repo-2" in a for a in actually)
        assert any(a.startswith(".") and "gone.md" in a for a in actually)
        assumed = [e["you_assumed"] for e in payload["contradicted"]]
        assert any(a.startswith("~") and "gone.txt" in a for a in assumed)

    def test_a_home_folder_that_is_a_link_is_shortened_by_both_names(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real, link = tmp_path / "real", tmp_path / "link"
        real.mkdir()
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError:
            pytest.skip("this system does not let us make a link")
        for name in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(name, str(link))
        text = f"{link / 'x'} and {real / 'x'}"
        short = str(Path("~") / "x")
        assert _without_own_folders(text, tmp_path / "repo") == f"{short} and {short}"

    def test_a_folder_that_only_starts_the_same_is_left_alone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(name, str(tmp_path / "home"))
        cwd = tmp_path.parent.parent / "jo"
        others = f"{cwd}an/x, {cwd}-2 and {cwd}.old"
        assert _without_own_folders(others, cwd) == others
        assert _without_own_folders(f"{cwd} is clean", cwd) == ". is clean"


class TestUnknownsAreSeparateFromFailures:
    def test_an_unverifiable_claim_is_not_listed_as_contradicted(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        unknown_claims = {e["you_assumed"] for e in payload["unverifiable"]}
        contradicted_claims = {e["you_assumed"] for e in payload["contradicted"]}
        assert unknown_claims and not (unknown_claims & contradicted_claims)

    def test_it_says_why_it_could_not_be_checked(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        assert all(entry["why_unknown"] for entry in payload["unverifiable"])

    def test_the_hint_for_an_unknown_does_not_claim_it_is_false(self, git_repo: Path) -> None:
        payload = explain(dirty_repo_report(git_repo))
        for entry in payload["unverifiable"]:
            assert "could not be checked" in entry["replan_hint"]
            assert "Do not treat" not in entry["replan_hint"]


class TestNextAction:
    def _report(self, severity: Severity, verifier: VerifierSpec | None, cwd: Path):
        ledger = Ledger(
            assumptions=[
                Assumption(
                    claim="the file is there",
                    origin=Origin(extractor="rules", rule="t"),
                    severity=severity,
                    state=State.UNVERIFIED,
                    verification=verifier,
                )
            ]
        )
        return check(ledger, CheckOptions(cwd=cwd))

    def test_a_critical_contradiction_asks_for_a_replan(self, tmp_path: Path) -> None:
        report = self._report(
            Severity.CRITICAL, VerifierSpec("file_exists", {"path": "gone"}), tmp_path
        )
        assert next_action(report) == "replan"

    def test_a_critical_unknown_asks_a_human(self, tmp_path: Path) -> None:
        report = self._report(Severity.CRITICAL, None, tmp_path)
        assert next_action(report) == "ask_human"

    def test_everything_verified_proceeds(self, tmp_path: Path) -> None:
        (tmp_path / "there").write_text("x", encoding="utf-8")
        report = self._report(
            Severity.CRITICAL, VerifierSpec("file_exists", {"path": "there"}), tmp_path
        )
        assert next_action(report) == "proceed"

    def test_a_warn_contradiction_alone_does_not_force_a_replan(self, tmp_path: Path) -> None:
        report = self._report(
            Severity.WARN, VerifierSpec("file_exists", {"path": "gone"}), tmp_path
        )
        assert next_action(report) == "proceed"
        assert explain(report)["contradicted"], "but it is still reported"
