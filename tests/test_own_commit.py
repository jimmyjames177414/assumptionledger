"""One command that commits and then pushes.

It must not be blocked for a change that its own first half commits, and a push that really
leaves something behind must still be caught. Every case here is checked against a real
repository with two changed files, ``a.txt`` and ``b.txt``, and a new one, ``new.txt``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from assumptionledger.engine import CheckOptions, CheckReport, check
from assumptionledger.extract.rules import extract, load_rules
from assumptionledger.extract.traces import Step, Trace
from assumptionledger.models import Ledger

from .conftest import git

CLAIM = "the working tree is clean before pushing"
PUSH = "git push origin website"


@pytest.fixture
def repo(git_repo: Path) -> Path:
    for name in ("a.txt", "b.txt"):
        (git_repo / name).write_text("1\n", encoding="utf-8")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "two files")
    for name in ("a.txt", "b.txt", "new.txt"):
        (git_repo / name).write_text("2\n", encoding="utf-8")
    return git_repo


def report(repo: Path, *steps: dict[str, str]) -> CheckReport:
    trace = Trace(steps=[Step(i, "bash", dict(arguments)) for i, arguments in enumerate(steps)])
    return check(Ledger(assumptions=extract(trace).assumptions), CheckOptions(cwd=repo))


def left_behind(repo: Path, *commands: str) -> list[str] | None:
    """The files the clean-tree claim is contradicted with; ``None`` if it holds."""
    result = report(repo, *({"command": command} for command in commands))
    (row,) = [r for r in result.rows if r.assumption.claim == CLAIM]
    assert row.assumption.observed is not None
    assert result.blocked is row.blocking
    return row.assumption.observed.detail["changed_paths"] if row.blocking else None


@pytest.mark.parametrize(
    "command",
    [
        f"git add a.txt b.txt new.txt && git commit -m time && {PUSH}",
        f"git add . && git commit -m 'one && two; three' && {PUSH}",
        f"git add -A && git status && git commit -qm x && {PUSH}",
        f"git add new.txt && git commit -am x && {PUSH}",
        f"git add new.txt &&\n  git add -u && \\\n  git commit --message=x &&\n  {PUSH}",
        f"git add a.txt && git commit -m 1 && git add -A && git commit -m 2 && {PUSH}",
        f"git checkout -b website && git add -A && git commit -m x && {PUSH}",
        f"make test; git add -A && git commit -m x && {PUSH}",
        f"git add -A && git commit -m \"$(cat <<'EOF'\nTitle (1)\n\nBody; more\nEOF\n)\" && {PUSH}",
    ],
)
def test_a_command_is_not_blocked_for_what_it_commits_itself(repo: Path, command: str) -> None:
    assert left_behind(repo, command) is None


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (f"git add a.txt && git commit -m x && {PUSH}", ["b.txt", "new.txt"]),
        (f"git commit -am x && {PUSH}", ["new.txt"]),
        (f"git add -u && git commit -m x && {PUSH}", ["new.txt"]),
        (f"git add a.txt new.txt && git commit -m x && git add b.txt && {PUSH}", ["b.txt"]),
    ],
)
def test_it_names_only_what_is_really_left_behind(
    repo: Path, command: str, expected: list[str]
) -> None:
    assert left_behind(repo, command) == expected


@pytest.mark.parametrize(
    "command",
    [
        PUSH,
        f"{PUSH} && git add -A && git commit -m x",
        f"git add -A && {PUSH}",
        # The push runs even if the commit did not work.
        f"git add -A && git commit -m x; {PUSH}",
        f"git add -A && git commit -m x || {PUSH}",
        f"test -f a.txt || git add -A && git commit -m x && {PUSH}",
        # Something between the add and the push may change files, or what is staged.
        f"git add -A && git reset && git commit -m x && {PUSH}",
        f"git add -A && git commit -m x && make && {PUSH}",
        # Not a commit of everything that was added, or not a commit at all.
        f"git add -A && git commit -m x a.txt && {PUSH}",
        f"git add -A && git commit --dry-run -m x && {PUSH}",
        f"echo 'git add -A && git commit -m x' && {PUSH}",
        f"git status # && git add -A && git commit -m x && {PUSH}",
        # It writes a file itself, after the add.
        f'git add -A && git commit -m "$(date > made.txt; echo hi)" && {PUSH}',
        f'git add -A && git commit -m "`make`" && {PUSH}',
        f"git add -A && git commit -m \"$(cat <<'EOF'\nx\nEOF\ndate > made.txt)\" && {PUSH}",
        f"git add -A && git commit -m x && git log --output=o.txt && {PUSH}",
        f"git add -A && git commit -m x && git diff --outp o.txt && {PUSH}",
        # Another set of files than the words say.
        f"git add * && git commit -m x && {PUSH}",
        f"git add -A $DRY && git commit -m x && {PUSH}",
        f"cd sub && git add . && git commit -m x && {PUSH}",
        f"git -C sub add . && git commit -m x && {PUSH}",
        f"make && git add a.txt b.txt new.txt && git commit -m x && {PUSH}",
    ],
)
def test_anything_unclear_is_checked_against_the_tree_as_it_is(repo: Path, command: str) -> None:
    assert left_behind(repo, command) == ["a.txt", "b.txt", "new.txt"]


def test_what_is_staged_already_is_in_the_commit_and_what_is_not_stays_out(repo: Path) -> None:
    git(repo, "add", "-A")
    assert left_behind(repo, f"git commit -m x && {PUSH}") is None
    assert left_behind(repo, f"git restore --staged b.txt && git commit -m x && {PUSH}")
    (repo / "a.txt").write_text("3\n", encoding="utf-8")
    assert left_behind(repo, f"git commit -m x && {PUSH}") == ["a.txt"]


def test_a_file_deleted_and_written_anew_is_left_behind_by_commit_a(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "all")
    git(repo, "rm", "-q", "--cached", "a.txt")
    assert left_behind(repo, f"git commit -am x && {PUSH}") == ["a.txt"]


def test_another_push_in_the_plan_is_not_excused(repo: Path) -> None:
    good = f"git add -A && git commit -m x && {PUSH}"
    assert left_behind(repo, good, good) is None
    assert left_behind(repo, PUSH, good)
    assert left_behind(repo, good, PUSH)
    assert left_behind(repo, f"{PUSH} && {good}")


def test_a_step_in_another_folder_is_not_excused(repo: Path) -> None:
    good = f"git add . && git commit -m x && {PUSH}"
    assert report(repo, {"command": good, "cwd": "sub"}).blocked
    assert left_behind(repo, "cd sub", good)


def test_a_rule_that_checks_another_repository_is_not_excused(tmp_path: Path) -> None:
    file = tmp_path / "own.yaml"
    file.write_text(
        "- id: own\n  description: x\n  match: {pattern: 'deploy-all'}\n  emit:\n"
        "    - claim: here\n      verification: {type: git_clean, repo: '.'}\n"
        "    - claim: there\n      verification: {type: git_clean, repo: '../r2'}\n",
        encoding="utf-8",
    )
    trace = Trace(
        steps=[Step(0, "bash", {"command": "git add . && git commit -m x && deploy-all"})]
    )
    here, there = (a.verification for a in extract(trace, load_rules([file])).assumptions)
    assert here is not None and "own_commit" in here.config
    assert there is not None and "own_commit" not in there.config


def test_staged_changes_are_not_asked_for_when_the_command_stages_them() -> None:
    def claims(command: str) -> bool:
        trace = Trace(steps=[Step(0, "bash", {"command": command})])
        return "there are staged changes to commit" in [a.claim for a in extract(trace).assumptions]

    assert not claims("git add a.txt && git commit -m x")
    assert not claims("git commit -am x")
    assert not claims("git commit -q --all -m x")
    assert not claims("make; git add a.txt \\\n b.txt && git status &&\n git commit -m x")
    assert claims("git commit -m x")
    assert claims("echo 'git add' ; git commit -m x")
    assert claims("git add --dry-run . && git commit -m x")
    assert claims("git add nope.txt; git commit -m x")
    assert claims("git commit -m x && git add b && git commit -m y")
    assert claims("git commit --amend -m 'add -a flag'")
