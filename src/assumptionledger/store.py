"""Storage: ledger files on disk, and an optional SQLite history.

The ledger file (YAML or JSON) is the interchange format and the thing you review in a
pull request. The SQLite database is optional and additive: it answers "how has this
belief behaved over the last fifty runs", which a single file cannot.

Both are local. There is no service, no account and no telemetry.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import yaml

from .engine import CheckReport
from .models import Ledger, to_iso, utcnow

TOOL_VERSION = "0.1.0"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    at           TEXT    NOT NULL,
    source       TEXT,
    blocked      INTEGER NOT NULL,
    exit_code    INTEGER NOT NULL,
    tool_version TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    run_id        INTEGER NOT NULL REFERENCES runs(id),
    assumption_id TEXT    NOT NULL,
    claim         TEXT    NOT NULL,
    severity      TEXT    NOT NULL,
    state         TEXT    NOT NULL,
    verdict       TEXT,
    actual        TEXT,
    extractor     TEXT,
    rule          TEXT,
    payload       TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS observations_by_assumption
    ON observations (assumption_id, run_id);
"""


class LedgerFormatError(ValueError):
    """The file is not a ledger we recognise."""


def load_ledger(path: Path | str) -> Ledger:
    """Load a ledger from YAML or JSON."""
    file_path = Path(path)
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise LedgerFormatError(f"{file_path} is not valid YAML or JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LedgerFormatError(f"{file_path} does not contain a ledger mapping")
    if "assumptions" not in data:
        raise LedgerFormatError(f"{file_path} has no 'assumptions' key")
    try:
        return Ledger.from_dict(data)
    except (KeyError, ValueError) as exc:
        raise LedgerFormatError(f"{file_path} is not a valid ledger: {exc}") from exc


def dump_ledger(ledger: Ledger, fmt: str = "yaml") -> str:
    """Serialise a ledger. ``fmt`` is ``yaml`` or ``json``."""
    data = ledger.to_dict()
    if fmt == "json":
        return json.dumps(data, indent=2, sort_keys=False) + "\n"
    if fmt == "yaml":
        return str(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False)
        )
    raise ValueError(f"unknown format {fmt!r}; expected 'yaml' or 'json'")


def save_ledger(ledger: Ledger, path: Path | str, fmt: str | None = None) -> Path:
    file_path = Path(path)
    resolved = fmt or ("json" if file_path.suffix.lower() == ".json" else "yaml")
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(dump_ledger(ledger, resolved), encoding="utf-8")
    return file_path


class LedgerStore:
    """Append-only SQLite history of check runs.

    Nothing is ever rewritten: a run is a new row, so the record of what was believed at
    the time survives later edits to the ledger file.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.executescript(_SCHEMA)
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def record(self, report: CheckReport) -> int:
        """Persist one check run. Returns the run id."""
        with closing(self._connect()) as connection:
            cursor = connection.execute(
                "INSERT INTO runs (at, source, blocked, exit_code, tool_version) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    to_iso(utcnow()),
                    report.ledger.source,
                    int(report.blocked),
                    report.exit_code,
                    TOOL_VERSION,
                ),
            )
            run_id = int(cursor.lastrowid or 0)
            connection.executemany(
                "INSERT INTO observations (run_id, assumption_id, claim, severity, state, "
                "verdict, actual, extractor, rule, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        row.assumption.id,
                        row.assumption.claim,
                        row.assumption.severity.value,
                        row.assumption.state.value,
                        row.verdict.value if row.verdict else None,
                        row.assumption.observed.actual if row.assumption.observed else row.reason,
                        row.assumption.origin.extractor,
                        row.assumption.origin.rule,
                        json.dumps(row.assumption.to_dict()),
                    )
                    for row in report.rows
                ],
            )
            connection.commit()
        return run_id

    def history(self, assumption_id: str) -> list[dict[str, Any]]:
        """Every recorded observation of one assumption, oldest first."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT r.at AS at, r.source AS source, o.* FROM observations o "
                "JOIN runs r ON r.id = o.run_id WHERE o.assumption_id = ? ORDER BY o.run_id",
                (assumption_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def iter_observations(self) -> Iterator[dict[str, Any]]:
        with closing(self._connect()) as connection:
            for row in connection.execute(
                "SELECT r.at AS at, r.source AS source, r.blocked AS blocked, o.* "
                "FROM observations o JOIN runs r ON r.id = o.run_id ORDER BY o.run_id"
            ):
                record = dict(row)
                record["payload"] = json.loads(record["payload"])
                yield record

    def export_jsonl(self, path: Path | str) -> int:
        """Write every observation as one JSON object per line. Returns the line count."""
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with out_path.open("w", encoding="utf-8") as handle:
            for record in self.iter_observations():
                handle.write(json.dumps(record, sort_keys=True) + "\n")
                written += 1
        return written
