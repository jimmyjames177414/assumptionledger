"""The UNKNOWN safety rule.

    A verifier that cannot run returns ``unverifiable`` - never ``verified``, never
    ``contradicted``.

This is the most important file in the suite. If any of these tests goes green while
returning ``verified``, the tool is actively dangerous: it would be telling an operator
that a claim had been checked when nothing had been checked at all.

Each test drives a *real* failure - a missing binary, an unreadable file, a closed port, a
verifier that raises - rather than asserting on a mock.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

import pytest

from assumptionledger.engine import CheckOptions, check, check_assumption
from assumptionledger.models import (
    Assumption,
    Ledger,
    Origin,
    Severity,
    State,
    Verdict,
    VerifierSpec,
)
from assumptionledger.verifiers import REGISTRY, VerifierContext, VerifierResult, register

from .conftest import git

# Quoted, because a command is split like a shell line and a Windows path has backslashes.
PYTHON = shlex.quote(sys.executable)


def make(verifier: VerifierSpec | None, severity: Severity = Severity.CRITICAL) -> Assumption:
    return Assumption(
        claim="something is true",
        origin=Origin(extractor="rules", rule="test"),
        severity=severity,
        state=State.UNVERIFIED,
        verification=verifier,
    )


def run(assumption: Assumption, **options: object) -> tuple[Verdict | None, State]:
    row = check_assumption(assumption, CheckOptions(**options))  # type: ignore[arg-type]
    return row.verdict, assumption.state


class TestCannotRunIsNeverAPass:
    def test_no_verifier_at_all(self) -> None:
        verdict, state = run(make(None))
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_unknown_verifier_type(self) -> None:
        verdict, state = run(make(VerifierSpec("no_such_verifier", {})))
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_missing_required_config_key(self) -> None:
        verdict, state = run(make(VerifierSpec("file_exists", {})))
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_command_naming_a_binary_that_does_not_exist(self) -> None:
        spec = VerifierSpec("command", {"command": "definitely-not-a-real-binary-xyzzy --help"})
        verdict, state = run(make(spec), allow_commands=True)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_command_that_times_out(self) -> None:
        script = "import time; time.sleep(30)"
        spec = VerifierSpec("command", {"command": f'{PYTHON} -c "{script}"'})
        verdict, state = run(make(spec), allow_commands=True, timeout=0.5)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_git_verifier_outside_a_git_repository(self, tmp_path: Path) -> None:
        verdict, state = run(make(VerifierSpec("git_clean", {"repo": "."})), cwd=tmp_path)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_git_branch_on_a_detached_head(self, git_repo: Path) -> None:
        head = git(git_repo, "rev-parse", "HEAD").stdout.strip()
        git(git_repo, "checkout", "-q", head)
        spec = VerifierSpec("git_branch", {"repo": ".", "expect": "main"})
        verdict, state = run(make(spec), cwd=git_repo)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_checksum_of_a_file_that_is_not_there(self, tmp_path: Path) -> None:
        spec = VerifierSpec("checksum", {"path": "gone.bin", "expect": "0" * 64})
        verdict, state = run(make(spec), cwd=tmp_path)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_json_path_over_a_file_that_is_not_json(self, tmp_path: Path) -> None:
        (tmp_path / "config.json").write_text("this is not json", encoding="utf-8")
        spec = VerifierSpec("json_path", {"path": "config.json", "json_path": "$.a"})
        verdict, state = run(make(spec), cwd=tmp_path)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_http_against_a_closed_port(self) -> None:
        """A network that is down is not evidence that the endpoint is healthy."""
        spec = VerifierSpec("http_status", {"url": "http://127.0.0.1:1/health", "timeout": 1})
        verdict, state = run(make(spec), allow_network=True)
        assert verdict is Verdict.UNVERIFIABLE
        assert state is State.UNVERIFIABLE

    def test_a_verifier_that_raises_an_unexpected_exception(self) -> None:
        """A crash in a plugin must not be read as a pass, and must not abort the run."""

        @register("exploding_verifier_for_tests", description="raises on purpose")
        def explode(config: object, ctx: VerifierContext) -> VerifierResult:
            raise RuntimeError("kaboom")

        try:
            verdict, state = run(make(VerifierSpec("exploding_verifier_for_tests", {})))
            assert verdict is Verdict.UNVERIFIABLE
            assert state is State.UNVERIFIABLE
        finally:
            REGISTRY.pop("exploding_verifier_for_tests", None)

    def test_one_exploding_verifier_does_not_stop_the_others(self) -> None:
        @register("exploding_verifier_for_tests", description="raises on purpose")
        def explode(config: object, ctx: VerifierContext) -> VerifierResult:
            raise RuntimeError("kaboom")

        try:
            ledger = Ledger(
                assumptions=[
                    make(VerifierSpec("exploding_verifier_for_tests", {})),
                    Assumption(
                        claim="the PATH variable is set",
                        origin=Origin(extractor="rules", rule="t2"),
                        verification=VerifierSpec("env_var", {"name": "PATH"}),
                    ),
                ]
            )
            report = check(ledger)
            assert [a.state for a in ledger.assumptions] == [
                State.UNVERIFIABLE,
                State.VERIFIED,
            ]
            assert len(report.rows) == 2
        finally:
            REGISTRY.pop("exploding_verifier_for_tests", None)


class TestUnverifiableIsNotAFailureEither:
    def test_a_critical_unverifiable_does_not_block_by_default(self) -> None:
        ledger = Ledger(assumptions=[make(None)])
        report = check(ledger)
        assert report.blocked is False
        assert report.exit_code == 0

    def test_strict_mode_blocks_on_a_critical_unverifiable(self) -> None:
        ledger = Ledger(assumptions=[make(None)])
        report = check(ledger, CheckOptions(strict=True))
        assert report.blocked is True
        assert report.exit_code == 1

    def test_a_warn_level_unverifiable_never_blocks(self) -> None:
        ledger = Ledger(assumptions=[make(None, severity=Severity.WARN)])
        assert check(ledger, CheckOptions(strict=True)).blocked is False


class TestNoVerifierEverReturnsVerifiedWithoutRunning:
    """A property test across the whole registry, pointed at an empty directory.

    Nothing in an empty temp dir satisfies any of these claims, so the only correct
    verdicts are ``contradicted`` (checked, false) or ``unverifiable`` (could not check).
    A ``verified`` here would mean a verifier is inventing evidence.
    """

    @pytest.mark.parametrize("name", sorted(REGISTRY))
    def test_no_false_pass_against_an_empty_world(self, name: str, tmp_path: Path) -> None:
        if name == "env_var":
            pytest.skip("env_var reads a real environment; covered in test_verifiers.py")
        configs: dict[str, dict[str, object]] = {
            "command": {"command": "no-such-binary-here-xyzzy"},
            "executable": {"name": "no-such-binary-here-xyzzy"},
            "file_exists": {"path": "missing.txt"},
            "file_absent": {"path": "missing.txt"},
            "checksum": {"path": "missing.bin", "expect": "0" * 64},
            "git_clean": {"repo": "."},
            "git_branch": {"repo": ".", "expect": "main"},
            "http_status": {"url": "http://127.0.0.1:1/", "timeout": 1},
            "json_path": {"path": "missing.json", "json_path": "$.a"},
        }
        assert name in configs, f"add {name} to this table so it is covered"
        assumption = make(VerifierSpec(name, configs[name]))
        verdict, _ = run(
            assumption, cwd=tmp_path, allow_commands=True, allow_network=True, timeout=2.0
        )
        if name == "file_absent":
            # The one claim an empty directory genuinely satisfies.
            assert verdict is Verdict.VERIFIED
        else:
            assert verdict is not Verdict.VERIFIED
