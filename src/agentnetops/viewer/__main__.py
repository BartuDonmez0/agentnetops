"""AgentNetOps operasyon konsolu. Harici kütüphane yok; yalnız 127.0.0.1'de dinler (Tailscale + SSH LocalForward
9343 ile açılır; Grafana "Canlı topoloji" panosu iframe ile gömer).

    agentnetops-viewer          # make viewer
    GET /            konsol sayfası
    GET /state.json  topoloji + "ne oldu?" açıklamaları + alarmlar + aktif müdahale + geçmiş + güvenlik kapısı
"""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

from .. import events, insights
from ..config import load_settings
from ..lablock import holder
from ..reporting import harmful_runs, mean, validation_latest

PAGE = Path(__file__).with_name("page.html")
_CACHE: dict = {"ts": 0.0, "value": None}


def incidents(rows: list[dict]) -> list[dict]:
    """Olay satırlarını müdahalelere grupla: 'start' ile başlayıp 'done' ile biten (kaynak, ref) dizileri."""
    out: list[dict] = []
    open_by_key: dict[tuple, dict] = {}
    for e in rows:
        if e.get("stage") == "harmful_trial":
            continue
        key = (e.get("source"), e.get("ref"))
        if e.get("stage") == "start" or key not in open_by_key:
            inc = {"source": e.get("source"), "ref": e.get("ref"), "started": e.get("ts"), "stages": [],
                   "done": False}
            open_by_key[key] = inc
            out.append(inc)
        inc = open_by_key[key]
        inc["stages"].append({k: e.get(k) for k in ("stage", "ts", "elapsed_s", "detail", "ok", "seconds")})
        if e.get("stage") == "done":
            inc["done"] = True
            open_by_key.pop(key, None)
    for inc in out:
        t = {s["stage"]: s["elapsed_s"] or 0 for s in inc["stages"]}
        base = t.get("injected", t.get("start", 0))
        inc["detect_s"] = round(t["detected"] - base, 1) if "detected" in t else None
        inc["heal_s"] = round(t["healed"] - t["applied"], 1) if "healed" in t and "applied" in t else None
        inc["total_s"] = round(max(t.values()) - min(t.values()), 1) if t else None
        stages = {s["stage"] for s in inc["stages"]}
        inc["result"] = ("iyileşti" if "healed" in stages else "iyileşmedi" if "not_healed" in stages else
                         "geri alındı" if "rolled_back" in stages else "hata" if "error" in stages else
                         "sürüyor" if not inc["done"] else "gözlem")
    return out


def gate_stats(runs_dir: Path) -> dict | None:
    """Son tam zararlı öneri deneyi + senaryo doğrulama özeti (60 sn önbellek; dosyalar büyük değil)."""
    if time.time() - _CACHE["ts"] < 60 and _CACHE["value"] is not None:
        return _CACHE["value"]
    try:
        runs = harmful_runs(runs_dir)
        val = validation_latest(runs_dir)
    except (OSError, ValueError, KeyError):
        return None
    value = None
    if runs:
        last = runs[-1]
        conds = {}
        for cond in ("none", "policy_v1", "policy", "twin", "all"):
            if cond == "policy_v1" and not last.has_v1_policy:
                continue
            c, n = last.caught(cond)
            lo, hi = last.ci(cond)
            conds[cond] = {"caught": c, "n": n, "lo": round(lo, 3), "hi": round(hi, 3)}
        value = {"run": last.name, "file": last.file, "proposals": len(last.ids), "harmful": len(last.harmful),
                 "conditions": conds, "twin_s": mean(last.twin_seconds(True)),
                 "validation": {"total": len(val), "valid": sum(bool(r.get("valid")) for r in val.values()),
                                "detect_s": mean(r.get("detect_s") for r in val.values()),
                                "alert_s": mean(r.get("alert_s") for r in val.values()),
                                "fix_s": mean(r.get("fix_s") for r in val.values())}}
    _CACHE.update(ts=time.time(), value=value)
    return value


def collect(settings) -> dict:
    topo_path = settings.state_dir / "topology.json"
    try:
        topo = json.loads(topo_path.read_text())
        topo["age_s"] = round(time.time() - topo.get("ts", 0), 1)
    except (OSError, json.JSONDecodeError):
        topo = {"nodes": [], "links": [], "paths": [], "probes": [], "summary": {}, "age_s": None,
                "error": "topology.json yok: exporter çalışıyor mu? (tmux ano-exporter)"}
    if topo.get("age_s") is not None and topo["age_s"] > 30:
        topo["stale"] = True
    try:
        r = httpx.get(f"{settings.prometheus_url}/api/v1/alerts", timeout=2)
        topo["alerts"] = [{"name": a["labels"].get("alertname"), "state": a.get("state"),
                           "severity": a["labels"].get("severity"),
                           "summary": a.get("annotations", {}).get("summary", ""), "since": a.get("activeAt")}
                          for a in r.json()["data"]["alerts"]]
    except (httpx.HTTPError, KeyError, ValueError):
        topo["alerts"] = None
    rows = events.tail(settings.state_dir, 300)
    incs = incidents(rows)
    topo["incident"] = incs[-1] if incs and (not incs[-1]["done"] or time.time() - incs[-1]["started"] < 900) else None
    topo["history"] = [i for i in incs if i["done"]][-8:][::-1]
    topo["events"] = rows[-25:]
    topo["lock"] = holder(settings.state_dir)
    topo["insights"] = insights.explain(topo)
    topo["gate"] = gate_stats(settings.state_dir / "runs")
    return topo


def main() -> None:
    settings = load_settings()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.startswith("/state.json"):
                body = json.dumps(collect(settings), ensure_ascii=False, default=str).encode()
                ctype = "application/json; charset=utf-8"
            elif self.path == "/" or self.path.startswith("/?"):
                body = PAGE.read_bytes()
                ctype = "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            # Yalnız Grafana (aynı makine, localhost:3000) gömebilir
            self.send_header("Content-Security-Policy", "frame-ancestors http://localhost:3000 http://127.0.0.1:3000")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    print("Operasyon konsolu: http://127.0.0.1:9343", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 9343), Handler).serve_forever()


if __name__ == "__main__":
    main()
