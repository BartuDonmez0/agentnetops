"""Olay kuyruğu (SQLite). Alertmanager webhook'u olayı buraya yazar; onay isteyen CLI buradan okur.
Böylece arka planda çalışan alarm alıcısı ile etkileşimli onay ekranı birbirini beklemez."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL,
    created REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',     -- new, running, awaiting_approval, applied, rejected, failed, rolled_back
    alert TEXT NOT NULL,
    diagnosis TEXT, proposal TEXT, validation TEXT, result TEXT,
    timings TEXT, usage TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS open_fp ON incidents(fingerprint)
    WHERE status IN ('new', 'running', 'awaiting_approval');
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def add_alert(self, fingerprint: str, alert: dict) -> int | None:
        """Aynı alarm açıkken tekrar gelirse yeni olay açılmaz."""
        try:
            cur = self.db.execute("INSERT INTO incidents(fingerprint, created, alert) VALUES (?, ?, ?)",
                                  (fingerprint, time.time(), json.dumps(alert)))
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def next_new(self) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM incidents WHERE status='new' ORDER BY id LIMIT 1").fetchone()

    def get(self, incident_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()

    def update(self, incident_id: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        values = [json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
                  for v in fields.values()]
        self.db.execute(f"UPDATE incidents SET {cols} WHERE id=?", (*values, incident_id))

    def recent(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute("SELECT id, created, status, alert FROM incidents ORDER BY id DESC LIMIT ?",
                               (limit,)).fetchall()
