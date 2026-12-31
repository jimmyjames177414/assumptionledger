"""The ``rules`` extractor - the honest core of this project.

Given a trace, it produces the assumptions the agent is relying on, using nothing but
regular expressions over tool names and arguments. **No model, no network, no API key.**
The same trace always produces the same ledger, which is what makes the output something
you can diff, review and put in CI.

Rules live in ``rules_data/*.yaml`` as data, so contributing one is a YAML file and a test
rather than a code change. A rule looks like this::

    - id: git-push-requires-clean-tree
      description: A push publishes whatever is committed, so the agent is assuming ...
      match:
        tools: [bash, shell, run_command]
        argument: [command, cmd]
        pattern: '\\bgit\\s+push\\b'
      emit:
        - claim: "the working tree is clean before pushing"
          severity: critical
          tags: [git]
          verification: { type: git_clean, repo: "." }

Placeholders in ``claim`` and in ``verification`` values are filled from the regex's named
groups and from the step's arguments. ``{path|parent}`` applies a filter. Values
substituted into a ``command`` verifier are shell-quoted, because they come from a trace
the agent wrote.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..models import Assumption, Origin, Severity, State, VerifierSpec
from ..verifiers import REGISTRY
from .own_commit import committed_before, moves_elsewhere
from .traces import Step, Trace

_PLACEHOLDER = re.compile(r"\{(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)(?:\|(?P<filter>[a-z_]+))?\}")


class RuleError(ValueError):
    """Raised when a rule file is malformed. Always fatal - a broken rule is not a warning."""


class MissingPlaceholder(KeyError):
    """A template referenced a value the match did not produce."""


@dataclass(frozen=True)
class Emission:
    claim: str
    severity: Severity
    verification: dict[str, Any] | None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rule:
    """One compiled extraction rule."""

    id: str
    description: str
    pattern: re.Pattern[str]
    emit: tuple[Emission, ...]
    tools: tuple[str, ...] = ()
    arguments: tuple[str, ...] = ()
    not_pattern: re.Pattern[str] | None = None
    source_file: str | None = None

    def matches_tool(self, tool: str) -> bool:
        if not self.tools:
            return True
        name = tool.lower()
        # Agents name the same tool half a dozen ways; match on the bare name and on a
        # dotted/namespaced suffix such as "mcp.shell.bash".
        return any(
            name == t or name.endswith("." + t) or name.endswith("_" + t) for t in self.tools
        )

    def haystacks(self, step: Step) -> list[tuple[str, str]]:
        """(argument name, text) pairs this rule should search."""
        flat = step.string_arguments()
        if self.arguments:
            return [(name, flat[name]) for name in self.arguments if name in flat]
        return list(flat.items())


def _apply_filter(value: str, filter_name: str | None) -> str:
    if filter_name is None:
        return value
    if filter_name == "parent":
        # as_posix, so that the same trace gives the same ledger on Windows.
        return Path(value).parent.as_posix()
    if filter_name == "name":
        return Path(value).name
    if filter_name == "stem":
        return Path(value).stem
    raise RuleError(f"unknown template filter {filter_name!r}")


def render(template: str, values: Mapping[str, str], *, quote: bool = False) -> str:
    """Fill ``{placeholders}`` from ``values``.

    ``quote=True`` shell-quotes each substituted value. It is used for the ``command``
    field of a ``command`` verifier so that a hostile branch name in a trace becomes one
    inert argv element rather than something surprising.
    """

    def replace(match: re.Match[str]) -> str:
        name = match.group("name")
        if name not in values or values[name] is None:
            raise MissingPlaceholder(name)
        value = _apply_filter(values[name], match.group("filter"))
        return shlex.quote(value) if quote else value

    return _PLACEHOLDER.sub(replace, template)


def _render_config(
    config: Mapping[str, Any], values: Mapping[str, str], *, verifier_type: str
) -> dict[str, Any]:
    rendered: dict[str, Any] = {}
    for key, value in config.items():
        quote = verifier_type == "command" and key == "command"
        if isinstance(value, str):
            rendered[key] = render(value, values, quote=quote)
        elif isinstance(value, Mapping):
            rendered[key] = _render_config(value, values, verifier_type=verifier_type)
        else:
            rendered[key] = value
    return rendered


def _compile_rule(raw: Mapping[str, Any], source_file: str | None) -> Rule:
    rule_id = raw.get("id")
    if not rule_id:
        raise RuleError(f"rule in {source_file} has no 'id'")
    match = raw.get("match")
    if not isinstance(match, Mapping) or not match.get("pattern"):
        raise RuleError(f"rule {rule_id} needs a 'match' block with a 'pattern'")
    try:
        pattern = re.compile(str(match["pattern"]))
        not_pattern = re.compile(str(match["not_pattern"])) if match.get("not_pattern") else None
    except re.error as exc:
        raise RuleError(f"rule {rule_id} has an invalid regex: {exc}") from exc

    emissions: list[Emission] = []
    for raw_emit in raw.get("emit") or []:
        if not isinstance(raw_emit, Mapping) or not raw_emit.get("claim"):
            raise RuleError(f"rule {rule_id} has an emit entry with no 'claim'")
        verification = raw_emit.get("verification")
        if verification is not None:
            if not isinstance(verification, Mapping) or "type" not in verification:
                raise RuleError(f"rule {rule_id}: 'verification' needs a 'type'")
            if verification["type"] not in REGISTRY:
                raise RuleError(
                    f"rule {rule_id} references unknown verifier {verification['type']!r}; "
                    f"known types are {sorted(REGISTRY)}"
                )
        try:
            severity = Severity(str(raw_emit.get("severity", "warn")))
        except ValueError as exc:
            raise RuleError(f"rule {rule_id}: {exc}") from exc
        emissions.append(
            Emission(
                claim=str(raw_emit["claim"]),
                severity=severity,
                verification=dict(verification) if verification else None,
                tags=tuple(str(t) for t in raw_emit.get("tags") or ()),
            )
        )
    if not emissions:
        raise RuleError(f"rule {rule_id} emits nothing")

    argument = match.get("argument") or ()
    arguments = (argument,) if isinstance(argument, str) else tuple(str(a) for a in argument)
    tools = match.get("tools") or ()
    return Rule(
        id=str(rule_id),
        description=str(raw.get("description", "")).strip(),
        pattern=pattern,
        not_pattern=not_pattern,
        emit=tuple(emissions),
        tools=tuple(str(t).lower() for t in tools),
        arguments=arguments,
        source_file=source_file,
    )


def rules_dir() -> Path:
    return Path(__file__).parent / "rules_data"


def load_rules(paths: Iterable[Path] | None = None) -> list[Rule]:
    """Load and compile every rule. Raises :class:`RuleError` on a malformed file."""
    files = sorted(rules_dir().glob("*.yaml")) if paths is None else [Path(p) for p in paths]
    rules: list[Rule] = []
    seen: dict[str, str] = {}
    for file_path in files:
        try:
            data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise RuleError(f"{file_path} is not valid YAML: {exc}") from exc
        if not isinstance(data, Sequence) or isinstance(data, (str, bytes)):
            raise RuleError(f"{file_path} must contain a list of rules")
        for raw in data:
            if not isinstance(raw, Mapping):
                raise RuleError(f"{file_path} contains a rule that is not a mapping")
            rule = _compile_rule(raw, file_path.name)
            if rule.id in seen:
                raise RuleError(f"duplicate rule id {rule.id!r} in {file_path.name}")
            seen[rule.id] = file_path.name
            rules.append(rule)
    return rules


@dataclass
class ExtractionResult:
    """Assumptions plus anything the extractor could not do, so nothing is silent."""

    assumptions: list[Assumption] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    matched_rules: set[str] = field(default_factory=set)


def apply_rule(rule: Rule, step: Step) -> list[tuple[Emission, dict[str, str], str]]:
    """Return (emission, template values, text before the match) for each way ``rule`` fires."""
    if not rule.matches_tool(step.tool):
        return []
    fired: list[tuple[Emission, dict[str, str], str]] = []
    for _name, text in rule.haystacks(step):
        if rule.not_pattern is not None and rule.not_pattern.search(text):
            continue
        for match in rule.pattern.finditer(text):
            values: dict[str, str] = dict(step.string_arguments())
            values.update({"tool": step.tool, "step": str(step.index)})
            values.update({k: v for k, v in match.groupdict().items() if v is not None})
            for emission in rule.emit:
                fired.append((emission, values, text[: match.start()]))
    return fired


def extract(trace: Trace, rules: Sequence[Rule] | None = None) -> ExtractionResult:
    """Run every rule over every step. Deterministic, offline, no model."""
    active = list(rules) if rules is not None else load_rules()
    result = ExtractionResult()
    index: dict[str, Assumption] = {}

    elsewhere = False

    for step in trace.steps:
        elsewhere = elsewhere or moves_elsewhere(step.string_arguments())
        for rule in active:
            for emission, values, before in apply_rule(rule, step):
                try:
                    claim = render(emission.claim, values)
                    verification = None
                    if emission.verification:
                        verifier_type = str(emission.verification["type"])
                        config = {k: v for k, v in emission.verification.items() if k != "type"}
                        verification = VerifierSpec(
                            type=verifier_type,
                            config=_render_config(config, values, verifier_type=verifier_type),
                        )
                        if verifier_type == "git_clean" and not elsewhere:
                            # The commit is made in the checked folder, not in another repo.
                            here = verification.config.get("repo", ".") == "."
                            own_commit = committed_before(before) if here else None
                            if own_commit is not None:
                                verification.config["own_commit"] = own_commit
                except MissingPlaceholder as exc:
                    result.warnings.append(
                        f"rule {rule.id} matched step {step.index} but the trace had no "
                        f"value for {{{exc.args[0]}}}; skipped"
                    )
                    continue
                assumption = Assumption(
                    claim=claim,
                    origin=Origin(extractor="rules", rule=rule.id, step=step.index),
                    severity=emission.severity,
                    # A rules-extracted assumption starts as 'unverified': it is a
                    # deterministic consequence of what the agent did, not a guess.
                    state=State.UNVERIFIED,
                    verification=verification,
                    tags=list(emission.tags),
                )
                result.matched_rules.add(rule.id)
                if assumption.id not in index:
                    index[assumption.id] = assumption
                    result.assumptions.append(assumption)
                    continue
                known = index[assumption.id].verification
                if known and verification and known.config != verification.config:
                    # Two pushes state this belief once. Only what the commits of both take
                    # is excused, and that is nothing we can work out.
                    known.config.pop("own_commit", None)
    return result
