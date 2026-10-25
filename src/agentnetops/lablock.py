"""Ortak lab kilidi. scripts/lab.sh ile aynı dosyayı (state/lab.lock) kullanır: aynı anda iki kişinin ya da iki
deneyin canlı ağı değiştirmesini engeller. Simülasyon, senaryo doğrulama ve deneyler bu kilidi alır."""

from __future__ import annotations

import fcntl
import getpass
import time
from contextlib import contextmanager
from pathlib import Path


class LabBusy(RuntimeError):
    pass


def holder(state_dir: Path) -> str:
    path = Path(state_dir) / "lab.lock"
    try:
        lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
        return lines[-1] if lines else ""
    except OSError:
        return ""


@contextmanager
def lab_lock(state_dir: Path, what: str, timeout_s: float = 600):
    path = Path(state_dir) / "lab.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fh = path.open("a+")
    except PermissionError:      # dosya başkasına aitse yazamayız ama kilitleyebiliriz
        fh = path.open("r")
    deadline = time.monotonic() + timeout_s
    try:
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise LabBusy(f"lab kilidi alınamadı; tutan: {holder(state_dir) or 'bilinmiyor'}") from exc
                time.sleep(2)
        if fh.writable():
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {getpass.getuser()} {what}\n")
            fh.flush()
        yield
    finally:
        try:
            fcntl.flock(fh, fcntl.LOCK_UN)
        finally:
            fh.close()
