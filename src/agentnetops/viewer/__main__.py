"""Canlı topoloji görüntüleyici. Harici kütüphane yok; yalnız 127.0.0.1'de dinler (Tailscale + SSH LocalForward
9343 ile açılır; Grafana "Canlı topoloji" panosu iframe ile gömer).

    agentnetops-viewer          # make viewer
    GET /            sayfa
    GET /state.json  topoloji (exporter'ın yazdığı) + Prometheus alarmları + son müdahale olayları + lab kilidi
"""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

from .. import events
from ..config import load_settings
from ..lablock import holder

PAGE = Path(__file__).with_name("page.html")


def collect(settings) -> dict:
    topo_path = settings.state_dir / "topology.json"
    try:
        topo = json.loads(topo_path.read_text())
        topo["age_s"] = round(time.time() - topo.get("ts", 0), 1)
    except (OSError, json.JSONDecodeError):
        topo = {"nodes": [], "links": [], "paths": [], "probes": [], "summary": {}, "age_s": None,
                "error": "topology.json yok: exporter çalışıyor mu? (tmux ano-exporter)"}
    try:
        r = httpx.get(f"{settings.prometheus_url}/api/v1/alerts", timeout=2)
        alerts = [{"name": a["labels"].get("alertname"), "state": a.get("state"),
                   "summary": a.get("annotations", {}).get("summary", ""), "since": a.get("activeAt")}
                  for a in r.json()["data"]["alerts"]]
    except (httpx.HTTPError, KeyError, ValueError):
        alerts = None
    topo["alerts"] = alerts
    topo["events"] = events.tail(settings.state_dir, 30)
    topo["lock"] = holder(settings.state_dir)
    return topo


def main() -> None:
    settings = load_settings()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.startswith("/state.json"):
                body = json.dumps(collect(settings), ensure_ascii=False).encode()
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

    print("Topoloji görüntüleyici: http://127.0.0.1:9343", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 9343), Handler).serve_forever()


if __name__ == "__main__":
    main()
