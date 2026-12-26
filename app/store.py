"""SQLite storage for processed invoices and the human review queue."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .models import ProcessingResult, Status

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    document_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    dup_key TEXT,
    data TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


class Store:
    def __init__(self, path: str | Path = "invoices.db"):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute(SCHEMA)

    def save(self, result: ProcessingResult, dup_key: str | None) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO results (document_id, status, dup_key, data) VALUES (?, ?, ?, ?)",
            (result.document_id, result.status.value, dup_key, result.model_dump_json()),
        )
        self.db.commit()

    def get(self, document_id: str) -> ProcessingResult | None:
        row = self.db.execute("SELECT data FROM results WHERE document_id = ?", (document_id,)).fetchone()
        return ProcessingResult.model_validate(json.loads(row[0])) if row else None

    def by_status(self, status: Status) -> list[ProcessingResult]:
        rows = self.db.execute("SELECT data FROM results WHERE status = ? ORDER BY created_at", (status.value,))
        return [ProcessingResult.model_validate(json.loads(r[0])) for r in rows]

    def seen_keys(self) -> set[str]:
        rows = self.db.execute("SELECT dup_key FROM results WHERE dup_key IS NOT NULL AND status != ?",
                               (Status.REJECTED.value,))
        return {r[0] for r in rows}
