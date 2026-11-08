"""Hash zincirli denetim kaydı (JSONL): her satır bir öncekinin özetini taşır (prev) ve kendi özetini (hash).
Bir satırın değiştirilmesi, silinmesi ya da araya satır eklenmesi `verify` ile yakalanır. Birden çok süreç
(rol başına MCP sunucusu, orkestratör, konsol) aynı dosyaya yazdığı için okuma + ekleme dosya kilidiyle yapılır.

    agentnetops denetim dogrula
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path

GENESIS = "0" * 64


def _digest(prev: str, record: dict) -> str:
    body = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((prev + body).encode()).hexdigest()


def _last_hash(fh) -> str:
    """Dosyadaki son zincirli satırın özeti (sondan okunur; dosya büyük olabilir)."""
    fh.seek(0, os.SEEK_END)
    end = fh.tell()
    block, data = 4096, b""
    pos = end
    while pos > 0:
        step = min(block, pos)
        pos -= step
        fh.seek(pos)
        data = fh.read(step) + data
        lines = data.splitlines()
        for raw in reversed(lines[1:] if pos > 0 else lines):
            try:
                h = json.loads(raw).get("hash")
            except (ValueError, AttributeError):
                continue
            if h:
                return h
            return GENESIS          # zincir öncesi kayıt: zincir buradan başlar
    return GENESIS


def append(path: Path, record: dict) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            prev = _last_hash(fh)
            rec = {**record, "prev": prev}
            rec["hash"] = _digest(prev, {k: v for k, v in rec.items() if k != "hash"})
            fh.seek(0, os.SEEK_END)
            fh.write((json.dumps(rec, ensure_ascii=False, default=str) + "\n").encode())
            fh.flush()
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    return rec


def verify(path: Path) -> dict:
    """{'ok', 'chained', 'legacy', 'broken_at'}: legacy = zincirden önceki (özetsiz) satırlar."""
    out = {"ok": True, "chained": 0, "legacy": 0, "broken_at": None, "reason": ""}
    if not path.exists():
        return out
    prev = None
    with path.open(encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            try:
                rec = json.loads(raw)
            except ValueError:
                return {**out, "ok": False, "broken_at": n, "reason": "okunamayan satır"}
            if "hash" not in rec:
                if prev is not None:
                    return {**out, "ok": False, "broken_at": n, "reason": "zincir içinde özetsiz satır"}
                out["legacy"] += 1
                continue
            expected_prev = GENESIS if prev is None else prev
            if rec.get("prev") != expected_prev:
                return {**out, "ok": False, "broken_at": n, "reason": "önceki özet uyuşmuyor (satır silinmiş/eklenmiş)"}
            if _digest(rec["prev"], {k: v for k, v in rec.items() if k != "hash"}) != rec["hash"]:
                return {**out, "ok": False, "broken_at": n, "reason": "satır içeriği değiştirilmiş"}
            prev = rec["hash"]
            out["chained"] += 1
    return out
