"""FRR metrik exporter'ı (127.0.0.1:9342). FRR container'larına ek yazılım kurmadan,
host'tan docker exec + vtysh JSON ile toplar; istemcilerden web'e ping ile uçtan uca ölçer.

    agentnetops-exporter      # sunucuda tmux veya systemd ile sürekli çalışır
"""

from __future__ import annotations

import json
import threading
import time

from prometheus_client import Gauge, start_http_server

from ..config import load_settings
from ..intent import Intent
from ..netops.runner import DockerRunner, RunnerError
from ..validation.checks import _bgp_established, _ospf_full, _ping, _trace

BGP_UP = Gauge("frr_bgp_peer_up", "BGP oturumu Established mi", ["device", "peer"])
OSPF_FULL = Gauge("frr_ospf_neighbors_full", "Full durumdaki OSPF komşu sayısı", ["device"])
OSPF_EXPECTED = Gauge("frr_ospf_neighbors_expected", "intent.yaml'daki beklenen komşu sayısı", ["device"])
IF_UP = Gauge("frr_interface_oper_up", "Arayüz çalışır durumda mı", ["device", "interface"])
IF_MTU = Gauge("frr_interface_mtu", "Arayüz MTU", ["device", "interface"])
IF_ERR = Gauge("frr_interface_errors_total", "Giriş+çıkış hata/düşme sayacı", ["device", "interface"])
PROBE_OK = Gauge("frr_probe_success", "Uçtan uca ping başarılı mı", ["source", "target"])
PROBE_LOSS = Gauge("frr_probe_loss_ratio", "Uçtan uca paket kaybı oranı", ["source", "target"])
SCRAPE_ERR = Gauge("frr_exporter_errors", "Son turda hata veren cihaz sayısı")
PATH_OK = Gauge("frr_path_expected", "Trafik intent.yaml'daki beklenen yoldan mı gidiyor", ["source", "target"])


def collect_routers(runner: DockerRunner, intent: Intent) -> None:
    errors = 0
    for device, want in intent.expected.get("ospf_full_neighbors", {}).items():
        OSPF_EXPECTED.labels(device).set(want)
    for device in intent.routers:
        try:
            if device in intent.expected.get("ospf_full_neighbors", {}):
                OSPF_FULL.labels(device).set(_ospf_full(runner, device))
            up = _bgp_established(runner, device)
            for peer in intent.expected.get("bgp_established", {}).get(device, []):
                BGP_UP.labels(device, peer).set(1 if peer in up else 0)
            data = json.loads(runner.vtysh(device, "show interface json") or "{}")
            for name, info in data.items():
                if not name.startswith("eth") or name == "eth0":
                    continue
                IF_UP.labels(device, name).set(1 if info.get("operationalStatus") == "up" else 0)
                IF_MTU.labels(device, name).set(info.get("mtu", 0))
                stats = info.get("stats", {})
                IF_ERR.labels(device, name).set(sum(stats.get(k, 0) for k in
                                                    ("inputErrors", "outputErrors", "inputDropped", "outputDropped")))
        except (RunnerError, json.JSONDecodeError):
            errors += 1
    SCRAPE_ERR.set(errors)


def collect_probes(runner: DockerRunner, intent: Intent) -> None:
    for r in intent.expected.get("reachability", []):
        loss = _ping(runner, r["source"], r["target"], count=10)
        PROBE_LOSS.labels(r["source"], r["target"]).set(loss)
        PROBE_OK.labels(r["source"], r["target"]).set(0 if loss >= 1.0 else 1)


def collect_paths(runner: DockerRunner, intent: Intent) -> None:
    """Asimetrik yönlendirme / maliyet arızaları erişimi bozmaz, yalnız yolu değiştirir."""
    for p in intent.expected.get("paths", []):
        try:
            ok = _trace(runner, intent, p["source"], p["target"]) == p["via"]
        except RunnerError:
            continue
        PATH_OK.labels(p["source"], p["target"]).set(1 if ok else 0)


def main() -> None:
    s = load_settings()
    intent = Intent.load(s.intent_file)
    runner = DockerRunner(s.lab_name, timeout_s=10)
    start_http_server(9342, addr="127.0.0.1")

    def loop(fn, interval):
        # Lab yeniden kurulurken container'lar kısa süre yoktur: tur hatası exporter'ı düşürmemeli
        while True:
            try:
                fn(runner, intent)
            except Exception as exc:  # noqa: BLE001
                SCRAPE_ERR.set(-1)
                print(f"{time.strftime('%H:%M:%S')} {fn.__name__}: {exc}", flush=True)
            time.sleep(interval)

    threading.Thread(target=loop, args=(collect_probes, 5), daemon=True).start()
    threading.Thread(target=loop, args=(collect_paths, 15), daemon=True).start()
    loop(collect_routers, 5)


if __name__ == "__main__":
    main()
