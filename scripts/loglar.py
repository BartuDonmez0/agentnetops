"""Canlı log ekranı: olay akışı + MCP denetim kaydı + servis logları tek akışta, renkli.

    .venv/bin/python scripts/loglar.py            # son 25 satır + canlı izleme
    .venv/bin/python scripts/loglar.py --son 80
"""

from __future__ import annotations

import argparse
import json
import subprocess
import threading
import time
from pathlib import Path

STATE = Path("/home/tasarimproje/state")
R, G, Y, B, C, M, D, W, X = ("\033[31m", "\033[32m", "\033[33m", "\033[34m", "\033[36m", "\033[35m", "\033[2m",
                             "\033[1m", "\033[0m")
LOCK = threading.Lock()
STAGE_COLOR = {"injected": R, "detected": Y, "alert": Y, "diagnosis": C, "proposal": C, "policy": M, "twin": M,
               "approval": B, "applied": B, "healed": G, "not_healed": R, "rolled_back": R, "error": R,
               "harmful_trial": M, "done": G, "reset": D}


def out(ts: float, kaynak: str, renk: str, metin: str) -> None:
    with LOCK:
        print(f"{D}{time.strftime('%H:%M:%S', time.localtime(ts))}{X} {renk}{W}{kaynak:<9}{X} {metin}", flush=True)


def olay(line: str) -> None:
    e = json.loads(line)
    st = e.get("stage", "")
    ok = e.get("ok")
    renk = STAGE_COLOR.get(st, X)
    if ok is False:
        renk = R
    sure = f" {D}({e['seconds']} sn){X}" if e.get("seconds") else ""
    ref = f"{e.get('source')}/{e.get('ref', '')[:38]}"
    out(e["ts"], "OLAY", renk, f"{ref}  {renk}{st}{X}  {(e.get('detail') or '')[:110]}{sure}")


def denetim(line: str) -> None:
    a = json.loads(line)
    reddedildi = a.get("status") != "ok"
    renk = R if reddedildi else G
    p = a.get("params") or {}
    hedef = " ".join(f"{k}={v}" for k, v in p.items() if v not in (None, {}, ""))[:90]
    neden = f"  {R}← {a.get('error', '')[:80]}{X}" if reddedildi else f"  {D}{a.get('duration_ms', '')} ms{X}"
    durum = "REDDEDİLDİ" if reddedildi else "ok"
    out(a["ts"], "MCP", C, f"[{a.get('role')}] {a.get('tool')} {hedef}  {renk}{durum}{X}{neden}")


def izle(path: Path, isle, son: int) -> None:
    satirlar = path.read_text().splitlines() if path.exists() else []
    for s in satirlar[-son:]:
        try:
            isle(s)
        except (ValueError, KeyError):
            pass
    with path.open() as f:
        f.seek(0, 2)
        while True:
            s = f.readline()
            if not s:
                time.sleep(0.5)
                continue
            try:
                isle(s)
            except (ValueError, KeyError):
                pass


def servisler() -> None:
    p = subprocess.Popen(["journalctl", "--user", "-f", "-n", "0", "-o", "short-iso", "-u", "agentnetops-*"],
                         stdout=subprocess.PIPE, text=True)
    for s in p.stdout:
        renk = R if any(k in s.lower() for k in ("error", "hata", "traceback", "failed")) else D
        out(time.time(), "SERVİS", B, f"{renk}{s.strip()[20:200]}{X}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--son", type=int, default=25)
    a = ap.parse_args()
    print(f"{W}AgentNetOps canlı loglar{X}  {D}OLAY: state/runs/events.jsonl · MCP: state/audit/tools.jsonl · "
          f"SERVİS: systemd · çıkış Ctrl+C{X}")
    for hedef, args in ((izle, (STATE / "runs" / "events.jsonl", olay, a.son)),
                        (izle, (STATE / "audit" / "tools.jsonl", denetim, a.son)), (servisler, ())):
        threading.Thread(target=hedef, args=args, daemon=True).start()
        time.sleep(0.3)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
