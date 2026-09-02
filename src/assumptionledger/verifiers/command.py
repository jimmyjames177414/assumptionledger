"""The ``command`` verifier - the only one where the ledger file picks the program.

That makes it the security boundary of the whole tool, so it is off by default. See
SECURITY.md. Two properties hold even when it is enabled:

* the command is split with :func:`shlex.split` and run with ``shell=False``, so there is
  no shell metacharacter interpretation, no pipes and no globbing;
* if it cannot run at all the verdict is ``unverifiable``, not ``verified``.

Also here: ``executable``, which answers "is this program on PATH" using
:func:`shutil.which`. It runs nothing, so it is safe by construction and is NOT gated.
"""

from __future__ import annotations

import re
import shlex
import shutil
from collections.abc import Mapping
from typing import Any

from .base import (
    CommandOutput,
    VerifierConfigError,
    VerifierContext,
    VerifierResult,
    VerifierUnavailable,
    register,
    resolve_path,
    run_argv,
)


def _match_expectations(expect: Mapping[str, Any], output: CommandOutput) -> tuple[bool, list[str]]:
    """Return (all expectations held, human-readable list of the ones that did not)."""
    failures: list[str] = []
    stdout = output.stdout.strip()
    stderr = output.stderr.strip()

    if "exit_code" in expect and output.exit_code != int(expect["exit_code"]):
        failures.append(f"exit code {output.exit_code} (expected {int(expect['exit_code'])})")
    if "stdout" in expect and stdout != str(expect["stdout"]).strip():
        failures.append(f"stdout {stdout!r} (expected {str(expect['stdout']).strip()!r})")
    if "stdout_contains" in expect and str(expect["stdout_contains"]) not in output.stdout:
        failures.append(f"stdout does not contain {str(expect['stdout_contains'])!r}")
    if "stdout_matches" in expect:
        pattern = str(expect["stdout_matches"])
        try:
            matched = re.search(pattern, output.stdout) is not None
        except re.error as exc:
            raise VerifierConfigError(f"bad stdout_matches regex {pattern!r}: {exc}") from exc
        if not matched:
            failures.append(f"stdout does not match /{pattern}/")
    if "stderr_contains" in expect and str(expect["stderr_contains"]) not in stderr:
        failures.append(f"stderr does not contain {str(expect['stderr_contains'])!r}")
    return (not failures, failures)


def _describe(output: CommandOutput) -> str:
    parts = [f"exit code {output.exit_code}"]
    stdout = output.stdout.strip()
    if stdout:
        first = stdout.splitlines()[0]
        parts.append(f"stdout {first[:120]!r}" + (" ..." if len(stdout) > len(first) else ""))
    stderr = output.stderr.strip()
    if stderr:
        parts.append(f"stderr {stderr.splitlines()[0][:120]!r}")
    return ", ".join(parts)


@register(
    "command",
    description=(
        "Run a command and compare its exit code and output. DANGEROUS: the ledger file "
        "chooses the program, so this is refused unless --allow-commands is passed."
    ),
    executes_arbitrary=True,
    config_keys=("command", "cwd", "expect"),
)
def command_verifier(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    if not ctx.allow_commands:
        # Belt and braces: the engine refuses these before we get here. If that check is
        # ever bypassed, we still refuse - and we refuse into UNVERIFIABLE, not a pass.
        raise VerifierUnavailable(
            "command verifiers are disabled; re-run with --allow-commands if you trust "
            "this ledger file"
        )
    raw = config.get("command")
    if not raw:
        raise VerifierConfigError("missing required config key 'command'")
    try:
        argv = shlex.split(str(raw))
    except ValueError as exc:
        raise VerifierConfigError(f"could not parse command {raw!r}: {exc}") from exc
    if not argv:
        raise VerifierConfigError("command is empty after parsing")

    cwd = resolve_path(ctx, config["cwd"], "cwd") if config.get("cwd") else None
    output = run_argv(argv, ctx, cwd=cwd)

    expect = config.get("expect") or {"exit_code": 0}
    if not isinstance(expect, Mapping):
        raise VerifierConfigError("'expect' must be a mapping")
    ok, failures = _match_expectations(expect, output)
    actual = _describe(output)
    detail = {
        "command": str(raw),
        "exit_code": output.exit_code,
        "stdout": output.stdout[:2000],
        "stderr": output.stderr[:2000],
        "failed_expectations": failures,
    }
    if ok:
        return VerifierResult.verified(actual, **detail)
    return VerifierResult.contradicted(actual, **detail)


@register(
    "executable",
    description="Check that a program is on PATH. Runs nothing, so it is never gated.",
    config_keys=("name",),
)
def executable_verifier(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    name = config.get("name")
    if not name:
        raise VerifierConfigError("missing required config key 'name'")
    found = shutil.which(str(name))
    if found:
        return VerifierResult.verified(f"{name} found at {found}", name=str(name), path=found)
    return VerifierResult.contradicted(f"{name} is not on PATH", name=str(name), path=None)
