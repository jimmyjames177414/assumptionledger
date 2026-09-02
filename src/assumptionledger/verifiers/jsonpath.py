"""The ``json_path`` verifier, over a restricted subset of JSONPath.

The subset is deliberate: ``$``, dotted keys, quoted keys (``$['a.b']``) and integer
indices (``$.items[0]``). No filters, no wildcards, no recursive descent, no dependency.
If you need full JSONPath, open an issue - the intent is that a ledger file stays
readable, not that this becomes a query engine.

Boundary: an unreadable or non-JSON document is ``unverifiable``; a document we could read
in which the path is missing or holds a different value is ``contradicted``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from .base import (
    VerifierConfigError,
    VerifierContext,
    VerifierResult,
    VerifierUnavailable,
    register,
    resolve_path,
)

_MISSING = object()
_SEGMENT = re.compile(
    r"""
    \.(?P<key>[^.\[\]]+)                    # .key
  | \[(?P<index>-?\d+)\]                    # [0]
  | \[(?P<quote>['"])(?P<qkey>.*?)(?P=quote)\]  # ['a.b']
    """,
    re.VERBOSE,
)


def parse_path(expression: str) -> list[str | int]:
    """Parse a restricted JSONPath into a list of keys and indices."""
    text = expression.strip()
    if not text:
        raise VerifierConfigError("json path is empty")
    if text in {"$", "."}:
        return []
    if text.startswith("$"):
        text = text[1:]
    elif not text.startswith((".", "[")):
        text = "." + text
    segments: list[str | int] = []
    position = 0
    while position < len(text):
        match = _SEGMENT.match(text, position)
        if match is None:
            raise VerifierConfigError(
                f"could not parse json path {expression!r} at offset {position}; "
                "supported syntax is $.key, $['key'] and $.list[0]"
            )
        if match.group("key") is not None:
            segments.append(match.group("key"))
        elif match.group("index") is not None:
            segments.append(int(match.group("index")))
        else:
            segments.append(match.group("qkey"))
        position = match.end()
    return segments


def resolve(document: Any, segments: list[str | int]) -> Any:
    """Walk ``segments``, returning ``_MISSING`` if the path does not resolve."""
    current = document
    for segment in segments:
        if isinstance(segment, int):
            if not isinstance(current, list) or not -len(current) <= segment < len(current):
                return _MISSING
            current = current[segment]
        else:
            if not isinstance(current, Mapping) or segment not in current:
                return _MISSING
            current = current[segment]
    return current


@register(
    "json_path",
    description=(
        "Read a value out of a JSON document and compare it. Supports a restricted "
        "JSONPath subset: $.key, $['key'], $.list[0]."
    ),
    config_keys=("path", "json_path", "expect", "exists"),
)
def json_path(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    document_path = resolve_path(ctx, config.get("path"))
    expression = config.get("json_path")
    if not expression:
        raise VerifierConfigError("missing required config key 'json_path'")
    segments = parse_path(str(expression))

    try:
        raw = document_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise VerifierUnavailable(f"cannot read {document_path}: {exc}") from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VerifierUnavailable(f"{document_path} is not valid JSON: {exc}") from exc

    value = resolve(document, segments)
    found = value is not _MISSING
    detail: dict[str, Any] = {
        "path": str(document_path),
        "json_path": str(expression),
        "found": found,
        "value": None if not found else value,
    }

    if "expect" in config:
        expected = config["expect"]
        if not found:
            return VerifierResult.contradicted(
                f"{expression} is not present in {document_path.name}", **detail
            )
        if value == expected:
            return VerifierResult.verified(f"{expression} = {value!r}", **detail)
        return VerifierResult.contradicted(
            f"{expression} = {value!r}, expected {expected!r}", **detail
        )

    # No 'expect' means the claim is about presence.
    must_exist = bool(config.get("exists", True))
    if found == must_exist:
        state = "present" if found else "absent"
        return VerifierResult.verified(f"{expression} is {state} in {document_path.name}", **detail)
    state = "present" if found else "absent"
    return VerifierResult.contradicted(f"{expression} is {state} in {document_path.name}", **detail)
