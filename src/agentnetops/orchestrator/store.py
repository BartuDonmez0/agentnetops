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
CREATE TABLE IF NOT EXISTS changes (          -- değişiklik kayıtları (dört göz onayı: change_control.py)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER, created REAL NOT NULL, finished REAL, requested_by TEXT NOT NULL,
    proposal TEXT NOT NULL, validation TEXT, state TEXT NOT NULL, approvals TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS incident_log (     -- olay zaman çizelgesi (kim, ne zaman, ne yaptı)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    ts REAL NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL DEFAULT ''
);
"""
# Olay yönetimi alanları (eski veritabanlarına eklenir): öncelik, etki, servis, yaşam döngüsü, sahibi, zamanlar
COLUMNS = {"priority": "TEXT DEFAULT 'P3'", "impact": "TEXT DEFAULT 'orta'", "service": "TEXT DEFAULT ''",
           "state": "TEXT DEFAULT 'yeni'", "owner": "TEXT", "acked": "REAL", "resolved": "REAL", "closed": "REAL",
           "regulatory": "TEXT DEFAULT ''"}


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(incidents)")}
        if not set(COLUMNS) <= have:
            for col, decl in COLUMNS.items():
                if col not in have:
                    self.db.execute(f"ALTER TABLE incidents ADD COLUMN {col} {decl}")
            # olay yönetiminden önceki kayıtlar: otomasyonu bitmiş olanlar kapalı geçmiş kayıt (süre bilgisi yok)
            self.db.execute("UPDATE incidents SET state='kapandi' WHERE status NOT IN "
                            "('new', 'running', 'awaiting_approval')")

    def add_alert(self, fingerprint: str, alert: dict) -> int | None:
        """Aynı alarm açıkken tekrar gelirse yeni olay açılmaz."""
        try:
            cur = self.db.execute("INSERT INTO incidents(fingerprint, created, alert) VALUES (?, ?, ?)",
                                  (fingerprint, time.time(), json.dumps(alert)))
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def next_new(self, max_age_s: float = 1800) -> sqlite3.Row | None:
        """Sıradaki işlenecek olay. `max_age_s`'den eski alarmlar LLM'e gönderilmez: bayat olarak işaretlenir
        (ağ o arada değişmiştir; ayrıca işleyici kapalıyken biriken kuyruk bakiye harcamasın)."""
        cut = time.time() - max_age_s
        for row in self.db.execute("SELECT id FROM incidents WHERE status='new' AND created < ?", (cut,)).fetchall():
            self.db.execute("UPDATE incidents SET status='stale' WHERE id=?", (row["id"],))
            self.log(row["id"], "otomasyon", "agentnetops", "bayat alarm: otomatik teşhise gönderilmedi")
        return self.db.execute("SELECT * FROM incidents WHERE status='new' ORDER BY id LIMIT 1").fetchone()

    def get(self, incident_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()

    def update(self, incident_id: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        values = [v if v is None or isinstance(v, (str, int, float)) else json.dumps(v, ensure_ascii=False,
                                                                                     default=str)
                  for v in fields.values()]   # sayı ve NULL olduğu gibi (zaman alanları), yapılar JSON
        self.db.execute(f"UPDATE incidents SET {cols} WHERE id=?", (*values, incident_id))

    def recent(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM incidents ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def log(self, incident_id: int, kind: str, actor: str, note: str = "") -> None:
        self.db.execute("INSERT INTO incident_log(incident_id, ts, kind, actor, note) VALUES (?, ?, ?, ?, ?)",
                        (incident_id, time.time(), kind, actor, note[:500]))

    def timeline(self, incident_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM incident_log WHERE incident_id=? ORDER BY ts, id",
                               (incident_id,)).fetchall()
