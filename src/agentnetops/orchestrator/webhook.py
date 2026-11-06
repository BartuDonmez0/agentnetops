"""Alertmanager webhook alıcısı (127.0.0.1:9500/alert). Yalnız kuyruğa yazar; ağa dokunmaz."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import incidents
from .store import Store


def serve(store: Store, policy: dict, host: str = "127.0.0.1", port: int = 9500) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/alert":
                self.send_error(404)
                return
            length = min(int(self.headers.get("Content-Length", 0)), 1_000_000)
            try:
                payload = json.loads(self.rfile.read(length))
            except json.JSONDecodeError:
                self.send_error(400)
                return
            for alert in payload.get("alerts", []):
                if alert.get("status") == "firing":
                    incidents.open_from_alert(store, alert, policy)
                elif alert.get("status") == "resolved":
                    incidents.resolve_from_alert(store, alert)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):  # sessiz
            pass

    ThreadingHTTPServer((host, port), Handler).serve_forever()
