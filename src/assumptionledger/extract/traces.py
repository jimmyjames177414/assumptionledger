"""Reading an agent trace.

Two input shapes are supported, both documented in ``docs/trace-format.md``:

1. the native ``assumptionledger`` trace - a list of steps with a tool name and arguments;
2. an OpenAI-style ``messages`` array, where ``tool_calls`` carry a function name and a
   JSON string of arguments.

Adding a third (LangGraph, CrewAI, a Claude Code transcript) is a ``good-first-issue``:
write a loader that produces :class:`Step` objects and register it below.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

TRACE_VERSION = "0.1"


class TraceFormatError(ValueError):
    """Raised when a file is not a trace we recognise."""


@dataclass(frozen=True)
class Step:
    """One thing the agent did, or is about to do."""

    index: int
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    kind: str = "tool_call"
    text: str | None = None

    def string_arguments(self) -> dict[str, str]:
        """Arguments flattened to strings, which is what the rule patterns match against."""
        flat: dict[str, str] = {}
        for key, value in self.arguments.items():
            if isinstance(value, str):
                flat[key] = value
            elif isinstance(value, (int, float, bool)):
                flat[key] = str(value)
        return flat


@dataclass(frozen=True)
class Trace:
    """An ordered sequence of steps, plus where it came from."""

    steps: list[Step]
    source: str | None = None
    agent: str | None = None
    format: str = "native"

    def __len__(self) -> int:
        return len(self.steps)


def _coerce_arguments(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, str):
        # OpenAI encodes tool-call arguments as a JSON string.
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {"_raw": raw}
        return dict(parsed) if isinstance(parsed, Mapping) else {"_raw": raw}
    if isinstance(raw, Mapping):
        return dict(raw)
    return {"_raw": str(raw)}


def _load_native(data: Mapping[str, Any], source: str | None) -> Trace:
    steps: list[Step] = []
    for index, raw_step in enumerate(data.get("steps") or []):
        if not isinstance(raw_step, Mapping):
            raise TraceFormatError(f"step {index} is not a mapping")
        tool = raw_step.get("tool") or raw_step.get("name") or ""
        steps.append(
            Step(
                index=int(raw_step.get("index", index)),
                tool=str(tool),
                arguments=_coerce_arguments(
                    raw_step.get("arguments", raw_step.get("args", raw_step.get("input")))
                ),
                kind=str(raw_step.get("type", "tool_call")),
                text=_as_optional_str(raw_step.get("text")),
            )
        )
    return Trace(
        steps=steps,
        source=source,
        agent=_as_optional_str(data.get("agent")),
        format="native",
    )


def _load_openai_messages(messages: Sequence[Any], source: str | None) -> Trace:
    steps: list[Step] = []
    index = 0
    for message in messages:
        if not isinstance(message, Mapping):
            raise TraceFormatError("every entry in 'messages' must be a mapping")
        for call in message.get("tool_calls") or []:
            if not isinstance(call, Mapping):
                continue
            function = call.get("function") or {}
            if not isinstance(function, Mapping):
                continue
            steps.append(
                Step(
                    index=index,
                    tool=str(function.get("name", "")),
                    arguments=_coerce_arguments(function.get("arguments")),
                )
            )
            index += 1
        legacy = message.get("function_call")
        if isinstance(legacy, Mapping):
            steps.append(
                Step(
                    index=index,
                    tool=str(legacy.get("name", "")),
                    arguments=_coerce_arguments(legacy.get("arguments")),
                )
            )
            index += 1
    return Trace(steps=steps, source=source, agent=None, format="openai-messages")


def load_trace_data(data: Any, source: str | None = None) -> Trace:
    """Build a :class:`Trace` from already-parsed JSON/YAML data."""
    if isinstance(data, Sequence) and not isinstance(data, (str, bytes)):
        return _load_openai_messages(data, source)
    if not isinstance(data, Mapping):
        raise TraceFormatError("a trace must be a mapping or a list of messages")
    if "steps" in data:
        return _load_native(data, source)
    if "messages" in data:
        messages = data["messages"]
        if not isinstance(messages, Sequence) or isinstance(messages, (str, bytes)):
            raise TraceFormatError("'messages' must be a list")
        return _load_openai_messages(messages, source)
    raise TraceFormatError(
        "unrecognised trace: expected a top-level 'steps' (native) or 'messages' (OpenAI) key"
    )


def load_trace(path: Path | str) -> Trace:
    """Load a trace from a ``.json``, ``.yaml`` or ``.yml`` file."""
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise TraceFormatError(f"{file_path} is not valid JSON or YAML: {exc}") from exc
    if data is None:
        raise TraceFormatError(f"{file_path} is empty")
    return load_trace_data(data, source=str(file_path))


def _as_optional_str(value: Any) -> str | None:
    return None if value is None else str(value)
