"""AgentNetOps operasyon konsolu. Harici kütüphane yok; yalnız 127.0.0.1'de dinler (Tailscale + SSH LocalForward
9343 ile açılır; Grafana "Canlı topoloji" panosu iframe ile gömer).

    agentnetops-viewer          # make viewer
    GET /            konsol sayfası
    GET /state.json  topoloji + "ne oldu?" açıklamaları + alarmlar + aktif müdahale + geçmiş + güvenlik kapısı
                     + müdahale sırasındaki MCP çağrıları + dijital ikizin ayakta olup olmadığı
    GET /cli?device=r1&cmd=ospf_neighbors[&interface=eth1|&peer=…|&prefix=…]
                     cihaz paneli için SALT OKUNUR komut: MCP ile aynı izin listesi (allowlist.render)
    GET /cli/catalog izinli komut anahtarları
    POST /demo/<adım>[?arg=…]  konsol düğmeleri (demo_actions.py); yalnız "X-Demo: 1" başlığıyla, sabit adımlar
    GET /lab         operatör laboratuvarı: diyagram + cihaz terminali + sağlık testi + arıza modeli (lab_console.py)
    GET /lab/model.json · GET /lab/arizalar · GET /lab/pty?device=… (WebSocket, etkileşimli terminal)
    POST /lab/run (JSON) · /lab/tavsiye (JSON: LLM tavsiyesini doğrula) · /lab/sohbet (Gemini)
        · /lab/reload?device= · /lab/cable?a=&b=&up=0|1 · /lab/check · /lab/reset
        · /lab/arizalar/start|stop|reveal  ("X-Demo: 1" ile)
"""

from __future__ import annotations

import json
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from .. import events, insights
from ..config import load_settings
from ..intent import Intent
from ..lablock import holder
from ..netops import allowlist
from ..netops.runner import DockerRunner
from ..reporting import harmful_runs, mean, validation_latest
from . import advice, chat, lab_console, pty_ws
from .demo_actions import DemoSession

PAGE = Path(__file__).with_name("page.html")
LAB_PAGE = Path(__file__).with_name("lab.html")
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


def mcp_calls(state_dir: Path, since: float, limit: int = 40) -> list[dict]:
    """Denetim kaydından (state/audit/tools.jsonl) verilen andan sonraki MCP çağrıları."""
    path = state_dir / "audit" / "tools.jsonl"
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 200_000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("ts", 0) >= since:
            out.append({k: r.get(k) for k in ("ts", "role", "tool", "params", "status", "error", "duration_ms")})
    return out[-limit:]


def twin_up(lab: str) -> int:
    """Dijital ikiz lab'ının ayakta olan container sayısı (doğrulama sırasında kurulur, sonra kaldırılır)."""
    try:
        r = subprocess.run(["docker", "ps", "-q", "--filter", f"name=clab-{lab}-twin-"], capture_output=True,
                           text=True, timeout=3)
        return len(r.stdout.split())
    except (OSError, subprocess.TimeoutExpired):
        return 0


def cli(settings, query: dict) -> tuple[int, str]:
    """Salt okunur cihaz komutu; yalnız izin listesindeki anahtarlar ve doğrulanmış parametreler."""
    q = {k: v[0] for k, v in query.items()}
    device, key = q.pop("device", ""), q.pop("cmd", "")
    intent = Intent.load(settings.intent_file)
    if device not in intent.routers:
        return 400, f"bilinmeyen yönlendirici: {device}"
    try:
        kind, argv = allowlist.render(key, q or None)
    except allowlist.NotAllowed as exc:
        return 403, str(exc)
    runner = DockerRunner(settings.lab_name)
    out = runner.vtysh(device, argv[0], check=False) if kind == "vtysh" else runner.netns(device, argv, check=False)
    shown = argv[0] if kind == "vtysh" else " ".join(argv)
    return 200, f"{device}# {shown}\n{out}"


DEMO: DemoSession | None = None
FAULTS: lab_console.FailureModel | None = None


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
    inc = topo["incident"]
    if inc:
        key = (inc["source"], inc["ref"])
        inc["events"] = [e for e in rows if e.get("ts", 0) >= inc["started"] - 1
                         and (e.get("source"), e.get("ref")) == key][-40:]
        inc["mcp"] = mcp_calls(settings.state_dir, inc["started"] - 1)
    topo["twin_containers"] = twin_up(settings.lab_name)
    topo["demo"] = DEMO.status() if DEMO else None
    topo["history"] = [i for i in incs if i["done"]][-8:][::-1]
    topo["events"] = rows[-25:]
    topo["lock"] = holder(settings.state_dir)
    own = "konsol arıza modeli" if FAULTS and FAULTS.on else ""
    topo["lock_busy"] = lab_console.lab_busy(settings.state_dir) or own
    topo["insights"] = insights.explain(topo)
    topo["gate"] = gate_stats(settings.state_dir / "runs")
    return topo


def main() -> None:
    global DEMO, FAULTS
    settings = load_settings()
    DEMO = DemoSession(settings)
    FAULTS = lab_console.FailureModel(settings)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body, ctype: str = "text/plain; charset=utf-8") -> None:
            data = body if isinstance(body, bytes) else (
                body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype if isinstance(body, (str, bytes)) else
                             "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _lab_post(self, url) -> None:
            q = parse_qs(url.query)
            own = FAULTS.on
            if url.path == "/lab/run":
                n = min(int(self.headers.get("Content-Length") or 0), 4000)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except json.JSONDecodeError:
                    return self._send(400, "geçersiz JSON")
                return self._send(*lab_console.run(settings, body, own))
            if url.path == "/lab/sohbet":
                n = min(int(self.headers.get("Content-Length") or 0), 60000)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except json.JSONDecodeError:
                    return self._send(400, "geçersiz JSON")
                return self._send(*chat.ask(settings, body))
            if url.path == "/lab/tavsiye":
                n = min(int(self.headers.get("Content-Length") or 0), 20000)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except json.JSONDecodeError:
                    return self._send(400, "geçersiz JSON")
                return self._send(*advice.start(settings, body))
            if url.path == "/lab/reload":
                return self._send(*lab_console.reload_device(settings, (q.get("device") or [""])[0]))
            if url.path == "/lab/cable":
                return self._send(*lab_console.cable(settings, (q.get("a") or [""])[0], (q.get("b") or [""])[0],
                                                     (q.get("up") or ["0"])[0] == "1"))
            if url.path == "/lab/check":
                return self._send(200, lab_console.health(settings))
            if url.path == "/lab/reset":
                busy = "" if own else lab_console.lab_busy(settings.state_dir)
                if busy:
                    return self._send(409, f"lab kilitli: {busy}")
                FAULTS.mark_all_ended()
                return self._send(200, lab_console.reset_to_intent(settings))
            if url.path == "/lab/arizalar/start":
                return self._send(*FAULTS.start(int((q.get("mean") or ["300"])[0])))
            if url.path == "/lab/arizalar/stop":
                return self._send(*FAULTS.stop())
            if url.path == "/lab/arizalar/reveal":
                return self._send(200, FAULTS.reveal())
            self.send_error(404)

        def do_POST(self):  # noqa: N802
            url = urlparse(self.path)
            # Özel başlık zorunlu: tarayıcı başka bir siteden bu isteği ön kontrolsüz gönderemez (CORS yok)
            if not url.path.startswith(("/demo/", "/lab/")) or self.headers.get("X-Demo") != "1":
                self.send_error(403)
                return
            if url.path.startswith("/lab/"):
                try:
                    self._lab_post(url)
                except Exception as exc:  # noqa: BLE001 - operatöre hata metni dönsün, sunucu düşmesin
                    self._send(500, f"% {type(exc).__name__}: {exc}")
                return
            q = parse_qs(url.query)
            arg = (q.get("arg") or [None])[0]
            if url.path == "/demo/oneri":
                n = min(int(self.headers.get("Content-Length") or 0), 4000)
                body = self.rfile.read(n).decode("utf-8", "replace")
                code, text = DEMO.cli_proposal((q.get("device") or [""])[0], body)
            else:
                code, text = DEMO.start(url.path.removeprefix("/demo/"), arg)
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())

        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            if url.path == "/lab/pty":          # WebSocket: cihaza etkileşimli terminal
                pty_ws.serve(self, settings)
                return
            if url.path == "/cli/catalog":
                cat = [{**c, "command": allowlist.SHOW_COMMANDS[c["key"]].template} for c in allowlist.catalog()]
                body = json.dumps(cat, ensure_ascii=False).encode()
                ctype = "application/json; charset=utf-8"
            elif url.path in ("/", "/lab"):   # ana sayfa: banka NOC Lab'ı (diyagram + terminal)
                body = LAB_PAGE.read_bytes()
                ctype = "text/html; charset=utf-8"
            elif url.path == "/lab/model.json":
                return self._send(200, lab_console.model(settings))
            elif url.path == "/lab/tavsiye":
                return self._send(*advice.status((parse_qs(url.query).get("id") or [""])[0]))
            elif url.path == "/lab/arizalar":
                return self._send(200, FAULTS.status())
            elif url.path == "/cli":
                code, text = cli(settings, parse_qs(url.query))
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(text.encode())
                return
            elif self.path.startswith("/state.json"):
                body = json.dumps(collect(settings), ensure_ascii=False, default=str).encode()
                ctype = "application/json; charset=utf-8"
            elif url.path == "/eski":   # ilk taslak operasyon konsolu (Grafana panosu da bunu gömer)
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
