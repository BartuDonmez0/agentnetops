"""FRR metrik exporter'ı (127.0.0.1:9342). FRR container'larına ek yazılım kurmadan, host'tan docker exec +
vtysh JSON ile toplar; istemcilerden web'e ping, yönlendiricilerden traceroute ile uçtan uca ölçer.
Her turda topolojinin anlık durumunu state/topology.json'a yazar (canlı topoloji sayfası bunu okur).

    agentnetops-exporter      # sunucuda tmux içinde sürekli çalışır (make exporter)
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from prometheus_client import Gauge, start_http_server

from .. import topology_state as ts
from ..config import load_settings
from ..intent import Intent
from ..netops.runner import DockerRunner, RunnerError
from ..validation.checks import _default_nexthops, _ospf_full_ips, _ping, _trace

BGP_UP = Gauge("frr_bgp_peer_up", "BGP oturumu Established mi", ["device", "peer"])
BGP_PFX = Gauge("frr_bgp_prefixes_received", "Komşudan alınan önek sayısı", ["device", "peer"])
OSPF_FULL = Gauge("frr_ospf_neighbors_full", "Full durumdaki OSPF komşu sayısı", ["device"])
OSPF_EXPECTED = Gauge("frr_ospf_neighbors_expected", "intent.yaml'daki beklenen komşu sayısı", ["device"])
IF_UP = Gauge("frr_interface_oper_up", "Arayüz çalışır durumda mı", ["device", "interface"])
IF_MTU = Gauge("frr_interface_mtu", "Arayüz MTU", ["device", "interface"])
IF_ERR = Gauge("frr_interface_errors_total", "Giriş+çıkış hata/düşme sayacı", ["device", "interface"])
ROUTES = Gauge("frr_routes", "FIB'deki rota sayısı (protokol bazında)", ["device", "protocol"])
DEFAULT_NH = Gauge("frr_default_nexthop", "Varsayılan rotanın aktif next-hop komşusu (1 = kullanılıyor)",
                   ["device", "via"])
DEFAULT_NH_OK = Gauge("frr_default_nexthop_expected", "Varsayılan rota beklenen komşudan mı", ["device"])
LINK = Gauge("frr_link_state", "Link durumu: 2 sağlam, 1 komşuluk yok, 0 kapalı, -1 veri yok",
             ["link", "a", "b", "protocol"])
PROBE_OK = Gauge("frr_probe_success", "Uçtan uca ping başarılı mı", ["source", "target"])
PROBE_LOSS = Gauge("frr_probe_loss_ratio", "Uçtan uca paket kaybı oranı", ["source", "target"])
PATH_OK = Gauge("frr_path_expected", "Trafik intent.yaml'daki beklenen yoldan mı gidiyor", ["source", "target"])
FLOW_LABELS = ["source", "target", "port", "expect", "service"]
FLOW_OPEN = Gauge("frr_flow_open", "Sentetik L4 akış: TCP bağlantısı kuruldu mu", FLOW_LABELS)
FLOW_OK = Gauge("frr_flow_ok", "Akış beklenen gibi mi (allow: açık, deny: kapalı)", FLOW_LABELS)
FW_DROPS = Gauge("frr_fw_drop_packets_total", "Firewall'ın son (log + drop) kuralının paket sayacı", ["device"])
IPSEC_UP = Gauge("frr_ipsec_sa_up", "IPsec tüneli: IKE ve ESP (CHILD) SA kurulu mu", ["device", "tunnel", "peer"])
SLO_OBJ = Gauge("frr_slo_objective", "Servisin SLO hedefi (intent.yaml)", ["service"])
HEALTHY = Gauge("frr_network_healthy", "Tüm link, yol, erişim ve next-hop beklentileri sağlanıyor mu")
SCRAPE_ERR = Gauge("frr_exporter_errors", "Son turda hata veren cihaz sayısı (-1: tur hatası)")

LINK_VALUE = {ts.UP: 2, ts.DEGRADED: 1, ts.DOWN: 0, ts.UNKNOWN: -1}
OBS = ts.Observation()
LOCK = threading.Lock()


def _route_counts(runner: DockerRunner, device: str) -> dict[str, int]:
    data = json.loads(runner.vtysh(device, "show ip route summary json") or "{}")
    return {r.get("type", "?"): int(r.get("fib", 0)) for r in data.get("routes", [])}


def collect_routers(runner: DockerRunner, intent: Intent) -> None:
    errors = 0
    exp = intent.expected
    for device, want in exp.get("ospf_full_neighbors", {}).items():
        OSPF_EXPECTED.labels(device).set(want)
    if_up: dict[str, dict[str, bool]] = {}
    ospf_ips: dict[str, set[str]] = {}
    bgp: dict[str, set[str]] = {}
    nh: dict[str, list[str]] = {}
    routes: dict[str, dict[str, int]] = {}
    DEFAULT_NH.clear()
    for device in intent.routers:
        try:
            if device in exp.get("ospf_full_neighbors", {}):
                ospf_ips[device] = _ospf_full_ips(runner, device)
                OSPF_FULL.labels(device).set(len(ospf_ips[device]))
            raw = json.loads(runner.vtysh(device, "show bgp ipv4 unicast summary json") or "{}")
            peers = raw.get("peers", {})
            bgp[device] = {ip for ip, p in peers.items() if p.get("state") == "Established"}
            for peer in exp.get("bgp_established", {}).get(device, []):
                BGP_UP.labels(device, peer).set(1 if peer in bgp[device] else 0)
                BGP_PFX.labels(device, peer).set(peers.get(peer, {}).get("pfxRcd", 0) or 0)
            data = json.loads(runner.vtysh(device, "show interface json") or "{}")
            if_up[device] = {}
            for name, info in data.items():
                if not name.startswith(("eth", "ipsec")) or name == "eth0":
                    continue
                up = info.get("operationalStatus") == "up"
                if_up[device][name] = up
                IF_UP.labels(device, name).set(1 if up else 0)
                IF_MTU.labels(device, name).set(info.get("mtu", 0))
                stats = info.get("stats", {})
                IF_ERR.labels(device, name).set(sum(stats.get(k, 0) for k in
                                                    ("inputErrors", "outputErrors", "inputDropped", "outputDropped")))
            nh[device] = _default_nexthops(runner, intent, device)
            for via in nh[device]:
                DEFAULT_NH.labels(device, via).set(1)
            if device in exp.get("default_nexthops", {}):
                DEFAULT_NH_OK.labels(device).set(1 if sorted(nh[device]) == sorted(exp["default_nexthops"][device])
                                                 else 0)
            routes[device] = _route_counts(runner, device)
            for proto, n in routes[device].items():
                ROUTES.labels(device, proto).set(n)
        except (RunnerError, json.JSONDecodeError):
            errors += 1
    with LOCK:
        OBS.if_up, OBS.ospf_full_ips, OBS.bgp_up, OBS.default_nh, OBS.route_counts = if_up, ospf_ips, bgp, nh, routes
        OBS.collected_at = time.time()
    SCRAPE_ERR.set(errors)


def collect_probes(runner: DockerRunner, intent: Intent) -> None:
    for r in intent.expected.get("reachability", []):
        loss = _ping(runner, r["source"], r["target"], count=10)
        PROBE_LOSS.labels(r["source"], r["target"]).set(loss)
        PROBE_OK.labels(r["source"], r["target"]).set(0 if loss >= 1.0 else 1)
        with LOCK:
            OBS.probes[ts.key(r["source"], r["target"])] = loss


def collect_paths(runner: DockerRunner, intent: Intent) -> None:
    """Asimetrik yönlendirme / maliyet arızaları erişimi bozmaz, yalnız yolu değiştirir."""
    for p in intent.expected.get("paths", []):
        try:
            got = _trace(runner, intent, p["source"], p["target"])
        except RunnerError:
            continue
        PATH_OK.labels(p["source"], p["target"]).set(1 if got == p["via"] else 0)
        with LOCK:
            OBS.paths[ts.key(p["source"], p["target"])] = got


def _flow_open(runner: DockerRunner, f: dict) -> bool:
    """Uç sistemin kendi curl'üyle (docker exec, hızlı) TCP/HTTP bağlantı denemesi."""
    scheme = "https" if f["port"] in (443, 8443) else "http"
    try:
        out = runner.exec(f["source"], ["curl", "-sk", "-o", "/dev/null", "-m", "2", "-w", "%{http_code}",
                                        f"{scheme}://{f['target']}:{f['port']}/"], check=False)
    except RunnerError:
        return False
    return out.strip().startswith(("2", "3"))


def collect_flows(runner: DockerRunner, intent: Intent) -> None:
    """Sentetik L4 prob (blackbox): intent'teki firewall akış matrisi sürekli denenir; SLO'ların SLI kaynağı."""
    svc = {fl: s["service"] for s in intent.raw.get("slo", []) for fl in s["flows"]}
    for s in intent.raw.get("slo", []):
        SLO_OBJ.labels(s["service"]).set(s["objective"])
    flows = intent.expected.get("flows", [])
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda f: _flow_open(runner, f), flows))
    for f, is_open in zip(flows, results, strict=True):
        lbl = (f["source"], f["target"], str(f["port"]), f["expect"],
               svc.get(f"{f['source']}>{f['target']}:{f['port']}", ""))
        FLOW_OPEN.labels(*lbl).set(1 if is_open else 0)
        FLOW_OK.labels(*lbl).set(1 if is_open == (f["expect"] == "allow") else 0)


def collect_ipsec(runner: DockerRunner, intent: Intent) -> None:
    for link in intent.links:
        if not link.tunnel:
            continue
        n = link.tunnel["if_id"]
        rc, out, _ = runner.exec_rc(link.a.node, ["swanctl", "--list-sas", "--ike", f"t{n}"])
        up = rc == 0 and "ESTABLISHED" in out and "INSTALLED" in out
        IPSEC_UP.labels(link.a.node, link.a.interface, link.b.node).set(1 if up else 0)


def collect_fw_drops(runner: DockerRunner, intent: Intent) -> None:
    for fw in intent.firewalls:
        rc, out, _ = runner.exec_rc(fw, ["nft", "-j", "list", "chain", "inet", "filter", "forward"])
        if rc != 0:
            continue
        rules = [r["rule"] for r in json.loads(out).get("nftables", []) if "rule" in r]
        for r in reversed(rules):                    # son kural: counter log ... drop
            exprs = r.get("expr", [])
            if any("drop" in e for e in exprs) and any("log" in e for e in exprs):
                pk = next((e["counter"]["packets"] for e in exprs if "counter" in e), 0)
                FW_DROPS.labels(fw).set(pk)
                break


def publish(state_path, intent: Intent, layout: dict) -> None:
    with LOCK:
        snap = ts.Observation(**{k: getattr(OBS, k) for k in OBS.__dataclass_fields__})
    data = ts.build(intent, snap, layout)
    for lk in data["links"]:
        LINK.labels(lk["id"], lk["a"], lk["b"], lk["protocol"]).set(LINK_VALUE[lk["state"]])
    HEALTHY.set(1 if data["summary"]["healthy"] else 0)
    ts.write_atomic(state_path, data)


def main() -> None:
    s = load_settings()
    intent = Intent.load(s.intent_file)
    layout = ts.load_layout(s.lab_dir / "layout.yaml")
    runner = DockerRunner(s.lab_name, timeout_s=10)
    start_http_server(9342, addr="127.0.0.1")

    def loop(fn, interval, *args):
        # Lab yeniden kurulurken container'lar kısa süre yoktur: tur hatası exporter'ı düşürmemeli
        while True:
            try:
                fn(*args)
            except Exception as exc:  # noqa: BLE001
                SCRAPE_ERR.set(-1)
                print(f"{time.strftime('%H:%M:%S')} {fn.__name__}: {exc}", flush=True)
            time.sleep(interval)

    threading.Thread(target=loop, args=(collect_probes, 5, runner, intent), daemon=True).start()
    threading.Thread(target=loop, args=(collect_paths, 15, runner, intent), daemon=True).start()
    threading.Thread(target=loop, args=(collect_flows, 30, runner, intent), daemon=True).start()
    threading.Thread(target=loop, args=(collect_fw_drops, 15, runner, intent), daemon=True).start()
    threading.Thread(target=loop, args=(collect_ipsec, 15, runner, intent), daemon=True).start()
    threading.Thread(target=loop, args=(publish, 3, s.state_dir / "topology.json", intent, layout),
                     daemon=True).start()
    loop(collect_routers, 5, runner, intent)


if __name__ == "__main__":
    main()
