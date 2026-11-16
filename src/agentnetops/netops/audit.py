"""Denetim kaydı: her araç çağrısı zaman, rol, araç, parametre, sonuç ve süreyle JSONL'e yazılır.
Satırlar hash zinciriyle bağlıdır (chain.py): sonradan değiştirilen ya da silinen kayıt doğrulamada yakalanır.
Deney analizinde (token, araç sayısı, reddedilen çağrılar) da bu dosya kullanılır."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from . import chain


class AuditLog:
    def __init__(self, path: Path, role: str, run_id: str | None = None):
        self.path = path
        self.role = role
        self.run_id = run_id or os.environ.get("AGENTNETOPS_RUN_ID", "")
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, **record) -> None:
        chain.append(self.path, json.loads(json.dumps(
            {"ts": time.time(), "role": self.role, "run_id": self.run_id, **record}, ensure_ascii=False, default=str)))

    @contextmanager
    def call(self, tool: str, params: dict):
        start = time.monotonic()
        entry = {"tool": tool, "params": params}
        try:
            yield entry
            entry.setdefault("status", "ok")
        except Exception as exc:  # kayda geçir, yukarı aktar
            entry["status"] = "denied" if exc.__class__.__name__ == "NotAllowed" else "error"
            entry["error"] = str(exc)
            raise
        finally:
            entry["duration_ms"] = round((time.monotonic() - start) * 1000)
            self.write(**entry)


def truncate(text: str, limit: int) -> str:
    """Uzun çıktıyı baş ve sonu koruyarak kırpar (sonuç satırları genelde sondadır)."""
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    tail = limit - head
    return f"{text[:head]}\n... [{len(text) - limit} karakter kırpıldı] ...\n{text[-tail:]}"
