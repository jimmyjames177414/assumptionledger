"""``assumptionledger diff`` - what changed between two ledgers.

This exists for a specific failure mode named in NOVELTY.md: if an agent authors its own
preconditions, nothing stops it authoring weaker ones next time. A diff will not prevent
that, but it makes it visible - a dropped critical assumption, or a severity quietly
demoted to ``info``, shows up as a line in a review.

Assumption ids are content-addressed, so the same claim from the same rule and step keeps
the same id across runs, and a changed claim reads as a removal plus an addition.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import Assumption, Ledger


@dataclass
class LedgerDiff:
    added: list[Assumption] = field(default_factory=list)
    removed: list[Assumption] = field(default_factory=list)
    #: (old, new, list of changed field names)
    changed: list[tuple[Assumption, Assumption, list[str]]] = field(default_factory=list)
    unchanged: list[Assumption] = field(default_factory=list)

    @property
    def weakened(self) -> list[tuple[Assumption, Assumption]]:
        """Changes that make the ledger less demanding than it was.

        A dropped critical assumption or a downgraded severity. These are the ones worth
        a second look in review.
        """
        order = {"critical": 0, "warn": 1, "info": 2}
        result = [
            (old, new)
            for old, new, fields in self.changed
            if "severity" in fields and order[new.severity.value] > order[old.severity.value]
        ]
        return result

    @property
    def dropped_critical(self) -> list[Assumption]:
        return [a for a in self.removed if a.is_critical]

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.changed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "added": [a.to_dict() for a in self.added],
            "removed": [a.to_dict() for a in self.removed],
            "changed": [
                {"fields": fields, "old": old.to_dict(), "new": new.to_dict()}
                for old, new, fields in self.changed
            ],
            "dropped_critical": [a.id for a in self.dropped_critical],
            "weakened": [{"old": o.to_dict(), "new": n.to_dict()} for o, n in self.weakened],
            "unchanged_count": len(self.unchanged),
        }


def _compare(old: Assumption, new: Assumption) -> list[str]:
    changed: list[str] = []
    if old.severity is not new.severity:
        changed.append("severity")
    if old.state is not new.state:
        changed.append("state")
    old_verifier = old.verification.to_dict() if old.verification else None
    new_verifier = new.verification.to_dict() if new.verification else None
    if old_verifier != new_verifier:
        changed.append("verification")
    return changed


def diff(old: Ledger, new: Ledger) -> LedgerDiff:
    old_by_id = {a.id: a for a in old.assumptions}
    new_by_id = {a.id: a for a in new.assumptions}
    result = LedgerDiff()
    for assumption_id, new_assumption in new_by_id.items():
        old_assumption = old_by_id.get(assumption_id)
        if old_assumption is None:
            result.added.append(new_assumption)
            continue
        fields = _compare(old_assumption, new_assumption)
        if fields:
            result.changed.append((old_assumption, new_assumption, fields))
        else:
            result.unchanged.append(new_assumption)
    for assumption_id, old_assumption in old_by_id.items():
        if assumption_id not in new_by_id:
            result.removed.append(old_assumption)
    return result


def render(result: LedgerDiff) -> str:
    if result.is_empty:
        return "No change: both ledgers hold the same assumptions.\n"
    lines: list[str] = ["LEDGER DIFF", ""]
    for assumption in result.added:
        lines.append(f"  + [{assumption.severity.value}] {assumption.claim}")
    for assumption in result.removed:
        lines.append(f"  - [{assumption.severity.value}] {assumption.claim}")
    for old, new, fields in result.changed:
        lines.append(f"  ~ {new.claim}")
        for name in fields:
            before = getattr(old, name)
            after = getattr(new, name)
            before_text = getattr(before, "value", before)
            after_text = getattr(after, "value", after)
            lines.append(f"      {name}: {before_text} -> {after_text}")
    lines.append("")
    lines.append(
        f"{len(result.added)} added, {len(result.removed)} removed, "
        f"{len(result.changed)} changed, {len(result.unchanged)} unchanged"
    )
    if result.dropped_critical or result.weakened:
        lines.append("")
        lines.append("WEAKENED - this ledger asks less of reality than the previous one:")
        for assumption in result.dropped_critical:
            lines.append(f"  - dropped critical assumption: {assumption.claim}")
        for old, new in result.weakened:
            lines.append(f"  - {new.claim}: {old.severity.value} -> {new.severity.value}")
    lines.append("")
    return "\n".join(lines)
