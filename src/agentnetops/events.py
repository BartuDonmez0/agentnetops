"""Müdahale olay akışı. Senaryo doğrulama, simülasyon, deney ve orkestratör her adımı buraya yazar:
state/runs/events.jsonl → Alloy → Loki → Grafana zaman çizelgesi ve açıklamaları (annotation) + topoloji sayfası.

    ev = Events(settings.state_dir, source="sim", ref="S3-ospf-area-mismatch")
    ev.emit("injected", "arıza enjekte edildi")
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

# Aşama adları sabit küme: pano filtreleri ve testler bunlara dayanır
STAGES = {
    "start", "injected", "detected", "alert", "observe", "diagnosis", "proposal", "policy", "twin",
    "approval", "applied", "healed", "not_healed", "rolled_back", "reset", "done", "error", "harmful_trial",
}


class Events:
    def __init__(self, state_dir: Path, source: str, ref: str = ""):
        self.path = Path(state_dir) / "runs" / "events.jsonl"
        self.source = source
        self.ref = ref
        self.t0 = time.monotonic()

    def emit(self, stage: str, detail: str = "", **extra) -> dict:
        if stage not in STAGES:
            raise ValueError(f"bilinmeyen aşama: {stage}")
        row = {"kind": "event", "ts": time.time(), "elapsed_s": round(time.monotonic() - self.t0, 1),
               "source": self.source, "ref": self.ref, "stage": stage, "detail": detail[:300], **extra}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.path.exists()
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            if new:
                os.chmod(self.path, 0o664)
        except OSError:
            pass   # olay kaydı yazılamazsa asıl iş durmamalı
        return row


def tail(state_dir: Path, n: int = 40) -> list[dict]:
    path = Path(state_dir) / "runs" / "events.jsonl"
    if not path.is_file():
        return []
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - 64_000))
        lines = fh.read().decode("utf-8", "replace").splitlines()[-n:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out
