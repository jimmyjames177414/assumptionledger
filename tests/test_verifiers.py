"""Each verifier, against a real world.

The git tests drive a real repository built by the ``git_repo`` fixture, and the HTTP
tests drive a real local server. Nothing here is mocked: a mocked ``git status`` would
only prove that our mock agrees with our parser.
"""

from __future__ import annotations

import hashlib
import json
import shlex
import sys
from pathlib import Path

import pytest

from assumptionledger.models import Verdict
from assumptionledger.verifiers import REGISTRY, VerifierContext, VerifierResult
from assumptionledger.verifiers.jsonpath import parse_path

from .conftest import git

# Quoted, because a command is split like a shell line and a Windows path has backslashes.
PYTHON = shlex.quote(sys.executable)


def run(name: str, config: dict[str, object], **ctx: object) -> VerifierResult:
    return REGISTRY[name].fn(config, VerifierContext(**ctx))  # type: ignore[arg-type]


class TestFileVerifiers:
    def test_existing_file_verifies(self, tmp_path: Path) -> None:
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")
        assert run("file_exists", {"path": "a.txt"}, cwd=tmp_path).verdict is Verdict.VERIFIED

    def test_missing_file_is_contradicted_not_unverifiable(self, tmp_path: Path) -> None:
        """ "It is not there" is an answer, so it is a fail rather than a shrug."""
        result = run("file_exists", {"path": "nope.txt"}, cwd=tmp_path)
        assert result.verdict is Verdict.CONTRADICTED
        assert "does not exist" in result.actual

    def test_kind_dir_rejects_a_file(self, tmp_path: Path) -> None:
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")
        result = run("file_exists", {"path": "a.txt", "kind": "dir"}, cwd=tmp_path)
        assert result.verdict is Verdict.CONTRADICTED
        assert "is a file, not a dir" in result.actual

    def test_kind_dir_accepts_a_directory(self, tmp_path: Path) -> None:
        (tmp_path / "sub").mkdir()
        assert (
            run("file_exists", {"path": "sub", "kind": "dir"}, cwd=tmp_path).verdict
            is Verdict.VERIFIED
        )

    def test_absolute_paths_are_honoured(self, tmp_path: Path) -> None:
        target = tmp_path / "abs.txt"
        target.write_text("x", encoding="utf-8")
        assert run("file_exists", {"path": str(target)}).verdict is Verdict.VERIFIED

    def test_file_absent_verifies_when_missing(self, tmp_path: Path) -> None:
        assert run("file_absent", {"path": "nope.txt"}, cwd=tmp_path).verdict is Verdict.VERIFIED

    def test_file_absent_is_contradicted_when_present(self, tmp_path: Path) -> None:
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")
        assert run("file_absent", {"path": "a.txt"}, cwd=tmp_path).verdict is Verdict.CONTRADICTED


class TestChecksum:
    def test_matching_digest_verifies(self, tmp_path: Path) -> None:
        target = tmp_path / "a.bin"
        target.write_bytes(b"hello")
        digest = hashlib.sha256(b"hello").hexdigest()
        assert (
            run("checksum", {"path": "a.bin", "expect": digest}, cwd=tmp_path).verdict
            is Verdict.VERIFIED
        )

    def test_changed_bytes_are_contradicted(self, tmp_path: Path) -> None:
        target = tmp_path / "a.bin"
        target.write_bytes(b"hello")
        digest = hashlib.sha256(b"hello").hexdigest()
        target.write_bytes(b"goodbye")
        result = run("checksum", {"path": "a.bin", "expect": digest}, cwd=tmp_path)
        assert result.verdict is Verdict.CONTRADICTED


class TestEnvVar:
    def test_a_set_variable_verifies(self) -> None:
        result = run("env_var", {"name": "MY_VAR"}, env={"MY_VAR": "1"})
        assert result.verdict is Verdict.VERIFIED

    def test_an_unset_variable_is_contradicted(self) -> None:
        assert run("env_var", {"name": "MY_VAR"}, env={}).verdict is Verdict.CONTRADICTED

    def test_expected_value_matches(self) -> None:
        result = run("env_var", {"name": "STAGE", "expect": "staging"}, env={"STAGE": "staging"})
        assert result.verdict is Verdict.VERIFIED

    def test_expected_value_mismatch_is_contradicted(self) -> None:
        result = run("env_var", {"name": "STAGE", "expect": "staging"}, env={"STAGE": "production"})
        assert result.verdict is Verdict.CONTRADICTED

    def test_the_value_is_never_echoed(self) -> None:
        """Environment variables hold credentials, so a mismatch must not print the value."""
        secret = "super-secret-token-value"
        result = run("env_var", {"name": "TOKEN", "expect": "expected"}, env={"TOKEN": secret})
        assert secret not in result.actual
        assert secret not in json.dumps(result.detail)


class TestExecutable:
    def test_a_real_program_is_found(self) -> None:
        assert run("executable", {"name": "git"}).verdict is Verdict.VERIFIED

    def test_a_missing_program_is_contradicted(self) -> None:
        assert run("executable", {"name": "xyzzy-not-real"}).verdict is Verdict.CONTRADICTED

    def test_it_is_not_gated(self) -> None:
        assert REGISTRY["executable"].gate_flag is None


class TestGitVerifiers:
    def test_a_clean_tree_verifies(self, git_repo: Path) -> None:
        assert run("git_clean", {"repo": "."}, cwd=git_repo).verdict is Verdict.VERIFIED

    def test_a_modified_file_contradicts(self, git_repo: Path) -> None:
        (git_repo / "README.md").write_text("# changed\n", encoding="utf-8")
        result = run("git_clean", {"repo": "."}, cwd=git_repo)
        assert result.verdict is Verdict.CONTRADICTED
        assert "README.md" in result.actual
        assert result.detail["changed_count"] == 1

    def test_an_untracked_file_contradicts_by_default(self, git_repo: Path) -> None:
        (git_repo / "new.txt").write_text("x", encoding="utf-8")
        assert run("git_clean", {"repo": "."}, cwd=git_repo).verdict is Verdict.CONTRADICTED

    def test_untracked_false_ignores_untracked_files(self, git_repo: Path) -> None:
        (git_repo / "new.txt").write_text("x", encoding="utf-8")
        result = run("git_clean", {"repo": ".", "untracked": False}, cwd=git_repo)
        assert result.verdict is Verdict.VERIFIED

    def test_the_current_branch_verifies(self, git_repo: Path) -> None:
        result = run("git_branch", {"repo": ".", "expect": "main"}, cwd=git_repo)
        assert result.verdict is Verdict.VERIFIED

    def test_the_wrong_branch_contradicts_and_names_the_real_one(self, git_repo: Path) -> None:
        git(git_repo, "checkout", "-q", "-b", "feature/x")
        result = run("git_branch", {"repo": ".", "expect": "main"}, cwd=git_repo)
        assert result.verdict is Verdict.CONTRADICTED
        assert result.detail["current"] == "feature/x"

    def test_git_verifiers_are_not_gated(self) -> None:
        """Their argv is fixed by us, so a ledger cannot choose what runs."""
        assert REGISTRY["git_clean"].gate_flag is None
        assert REGISTRY["git_branch"].gate_flag is None


class TestCommandVerifier:
    def test_exit_code_zero_verifies(self, tmp_path: Path) -> None:
        result = run(
            "command",
            {"command": f'{PYTHON} -c "pass"'},
            cwd=tmp_path,
            allow_commands=True,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_a_non_zero_exit_contradicts(self, tmp_path: Path) -> None:
        result = run(
            "command",
            {"command": f'{PYTHON} -c "raise SystemExit(3)"'},
            cwd=tmp_path,
            allow_commands=True,
        )
        assert result.verdict is Verdict.CONTRADICTED
        assert result.detail["exit_code"] == 3

    def test_an_expected_non_zero_exit_verifies(self, tmp_path: Path) -> None:
        result = run(
            "command",
            {
                "command": f'{PYTHON} -c "raise SystemExit(1)"',
                "expect": {"exit_code": 1},
            },
            cwd=tmp_path,
            allow_commands=True,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_stdout_matching(self, tmp_path: Path) -> None:
        result = run(
            "command",
            {
                "command": f"{PYTHON} -c \"print('hello world')\"",
                "expect": {"stdout_contains": "hello"},
            },
            cwd=tmp_path,
            allow_commands=True,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_a_failed_expectation_is_reported(self, tmp_path: Path) -> None:
        result = run(
            "command",
            {
                "command": f"{PYTHON} -c \"print('hello')\"",
                "expect": {"stdout": "goodbye"},
            },
            cwd=tmp_path,
            allow_commands=True,
        )
        assert result.verdict is Verdict.CONTRADICTED
        assert result.detail["failed_expectations"]


class TestHttpStatus:
    def test_a_200_verifies(self, http_server: str) -> None:
        result = run("http_status", {"url": f"{http_server}/ok"}, allow_network=True)
        assert result.verdict is Verdict.VERIFIED

    def test_a_404_contradicts(self, http_server: str) -> None:
        """A real answer from a real server, just not the expected one."""
        result = run("http_status", {"url": f"{http_server}/missing"}, allow_network=True)
        assert result.verdict is Verdict.CONTRADICTED
        assert result.detail["status"] == 404

    def test_an_expected_404_verifies(self, http_server: str) -> None:
        result = run(
            "http_status", {"url": f"{http_server}/missing", "expect": 404}, allow_network=True
        )
        assert result.verdict is Verdict.VERIFIED


class TestJsonPath:
    @pytest.fixture
    def document(self, tmp_path: Path) -> Path:
        payload = {
            "name": "demo",
            "scripts": {"build": "tsc", "build:prod": "tsc -p prod"},
            "targets": ["staging", "production"],
            "flags": {"a.b": True},
        }
        path = tmp_path / "package.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_presence_verifies(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.scripts.build"},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_a_colon_in_a_key_works(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.scripts.build:prod"},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_a_missing_key_is_contradicted(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.scripts.deploy"},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.CONTRADICTED

    def test_value_comparison(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.name", "expect": "demo"},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_value_mismatch_reports_what_is_actually_there(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.name", "expect": "other"},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.CONTRADICTED
        assert result.detail["value"] == "demo"

    def test_array_indexing(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.targets[1]", "expect": "production"},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.VERIFIED

    def test_quoted_keys(self, document: Path) -> None:
        result = run(
            "json_path",
            {"path": "package.json", "json_path": "$.flags['a.b']", "expect": True},
            cwd=document.parent,
        )
        assert result.verdict is Verdict.VERIFIED

    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("$", []),
            ("$.a", ["a"]),
            ("a.b", ["a", "b"]),
            ("$.a[0].b", ["a", 0, "b"]),
            ("$['a.b']", ["a.b"]),
        ],
    )
    def test_path_parsing(self, expression: str, expected: list[object]) -> None:
        assert parse_path(expression) == expected


class TestRegistryIsCoherent:
    def test_every_verifier_has_a_description_and_config_keys(self) -> None:
        for info in REGISTRY.values():
            assert len(info.description) > 20, info.name
            assert info.config_keys, info.name

    def test_exactly_one_verifier_executes_arbitrary_programs(self) -> None:
        gated = [i.name for i in REGISTRY.values() if i.executes_arbitrary]
        assert gated == ["command"]

    def test_exactly_one_verifier_touches_the_network(self) -> None:
        networked = [i.name for i in REGISTRY.values() if i.performs_network]
        assert networked == ["http_status"]
