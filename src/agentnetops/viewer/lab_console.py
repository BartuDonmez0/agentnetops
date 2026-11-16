"""Operatör laboratuvarı (/lab): topoloji diyagramı + cihaz terminali + sağlık testi + sıfırlama + arıza modeli.

Bu sayfa insan operatör içindir; ajanların bariyerleri (politika, ikiz) burada yoktur, gerçek ağdaki bir ağ
mühendisinin CLI erişimi gibidir. Güvenlik sınırı: konsol yalnız 127.0.0.1'de dinler (SSH tüneliyle açılır),
yazan istekler "X-Demo: 1" başlığı ister (başka siteden tarayıcı ön kontrolsüz gönderemez), her komut
state/audit/operator.jsonl'e yazılır. Lab kilidi operatörü engellemez (yalnız deneyleri birbirinden korur).

Terminal kipleri:
  vtysh     FRR CLI. Yapılandırma bağlamı (conf t → interface eth1 → ...) tarayıcıda tutulur, her komut
            'vtysh -c "configure terminal" -c <bağlam...> -c <komut>' olarak çalışır (running-config'e yazar).
  sh        cihaz container'ında kabuk (nft, ip, ping, curl, bridge)
  netshoot  cihazın ağ isim alanında araç kutusu (tcpdump, conntrack, mtr); FRR imajında olmayan araçlar
"""

from __future__ import annotations

import fcntl
import json
import math
import random
import re
import subprocess
import threading
import time
from pathlib import Path

import yaml

from ..faults.catalog import load_catalog, select
from ..faults.inject import run_steps
from ..intent import Intent
from ..netops import state as netstate
from ..netops.runner import NETSHOOT_IMAGE, DockerRunner, RunnerError
from ..validation.checks import run_checks

MAX_CMD = 400
CMD_TIMEOUT_S = 15


def lab_busy(state_dir: Path) -> str:
    """Kilidi şu an BAŞKA bir süreç tutuyorsa tutanın satırı, değilse ''."""
    path = Path(state_dir) / "lab.lock"
    try:
        with path.open("r") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
                fcntl.flock(fh, fcntl.LOCK_UN)
                return ""
            except BlockingIOError:
                lines = [ln for ln in fh.read().splitlines() if ln.strip()]
                return lines[-1] if lines else "bilinmeyen süreç"
    except OSError:
        return ""


def _kind(intent: Intent, name: str) -> str:
    if name in intent.firewalls and str(intent.devices[name].get("role", "")).startswith("firewall"):
        return "firewall"       # şube router'ı da kural uygular ama simgesi router (ISR + bölge tabanlı firewall)
    if name in intent.devices:
        return "router" if intent.managed(name) else "isp"
    if name in intent.switches:
        return "ap" if intent.switches[name].get("role") == "wifi-ap" else "switch"
    return "host"


def model(settings) -> dict:
    """Diyagram için: düğümler, fiziksel kablolar (topology.clab.yml), L3 bilgisi (intent) ve yerleşim."""
    intent = Intent.load(settings.intent_file)
    layout = yaml.safe_load((settings.lab_dir / "layout.yaml").read_text())
    topo = yaml.safe_load(settings.topology_file.read_text())
    l3 = {}
    for link in intent.links:
        info = {"subnet": link.subnet, "protocol": link.protocol, "carrier": link.carrier, "cost": link.cost,
                "vlan": link.vlan, "addrs": f"{link.a.node} {link.a.ip}  ↔  {link.b.node} {link.b.ip}"}
        key = frozenset([link.a.node, link.b.node])
        if link.tunnel:                       # tünel fiziksel kablo değil: taşıma hattının kablosuna işaret düşülür
            if key in l3:
                l3[key]["ipsec"] = link.a.interface
            continue
        l3[key] = info
    cables = []
    for c in topo["topology"]["links"]:
        a, b = c["endpoints"]
        na, nb = a.split(":")[0], b.split(":")[0]
        info = l3.get(frozenset([na, nb]))
        cab = next((x for x in intent.cabling if {x["a"], x["b"]} == {a, b}), {})
        if cab.get("mode") == "oob":     # bant dışı yönetim kabloları çizilmez (OOB anahtarı ayrı gösterilir)
            continue
        if info is None:     # L2 kablo (switch/AP): trunk/access ve VLAN bilgisi
            info = {"protocol": "l2", "mode": cab.get("mode"), "vlan": cab.get("vlan"), "vlans": cab.get("vlans")}
        cables.append({"a": a, "b": b, **info})
    nodes = []
    for name in intent.nodes:
        meta = intent.devices.get(name) or intent.switches.get(name) or intent.hosts.get(name) or {}
        x, y = layout["nodes"].get(name, [None, None])
        nodes.append({"id": name, "kind": _kind(intent, name), "x": x, "y": y, "role": meta.get("role"),
                      "site": meta.get("site"), "asn": meta.get("asn"), "operator": meta.get("operator"),
                      "loopback": meta.get("loopback"), "address": meta.get("address"), "desc": meta.get("desc"),
                      "frr": name in intent.devices, "icon": layout.get("icons", {}).get(name)})
    exp = intent.expected
    return {"lab": intent.lab, "view": layout.get("view", [0, 0, 1240, 760]), "groups": layout.get("groups", []),
            "nodes": nodes, "cables": cables, "zones": intent.firewalls, "ifaces": _ifaces(intent),
            "flows": exp.get("flows", []), "reach": exp.get("reachability", [])}


def _ifaces(intent: Intent) -> dict[str, list[dict]]:
    """Terminal açılış mesajındaki arayüz tablosu: adres, komşu, protokol/maliyet/hat."""
    proto = {"ospf": "OSPF", "ebgp": "eBGP", "access": "erişim (pasif)", "transport": "IPsec taşıma hattı",
             "ha": "HA oturum senkronu", "l3vpn": "MPLS VPN (CE–PE eBGP)", "mpls": "MPLS çekirdek (IS-IS + LDP)"}
    out: dict[str, list[dict]] = {}
    for link in intent.links:
        prefix = link.subnet.split("/")[1]
        for me, other in ((link.a, link.b), (link.b, link.a)):
            note = proto.get(link.protocol, link.protocol)
            if link.protocol == "ospf":
                note += f" cost {link.cost or intent.defaults.get('ospf_cost', 10)}"
            if link.tunnel:
                under = link.tunnel["a_underlay" if me is link.a else "b_underlay"]
                note += f" · IPsec t{link.tunnel['if_id']} (taşıma {under})"
            note += "".join(x for x in (f" · VLAN {link.vlan}" if link.vlan else "",
                                        f" · {link.carrier}" if link.carrier else "") if x)
            out.setdefault(me.node, []).append({"if": me.interface, "ip": f"{me.ip}/{prefix}", "peer": other.node,
                                                "proto": link.protocol, "note": note})
    for c in intent.cabling:
        for me, other in ((c["a"], c["b"]), (c["b"], c["a"])):
            node, ifc = me.split(":")
            if node in intent.switches:
                vl = c.get("vlans") or c.get("vlan") or ""
                out.setdefault(node, []).append({"if": ifc, "ip": "-", "peer": other.split(":")[0], "proto": "l2",
                                                 "note": f"{c['mode']}" + (f" VLAN {vl}" if vl else "")})
    for v in out.values():
        v.sort(key=lambda f: [int(x) for x in f["if"].removeprefix("eth").split(".") if x.isdigit()] or [0])
    return out


def _audit(settings, row: dict) -> None:
    path = settings.state_dir / "audit" / "operator.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _readonly_vtysh(cmd: str, ctx: list[str]) -> bool:
    c = cmd.strip().lower()
    return not ctx and c.startswith(("show", "sh ", "ping", "traceroute", "do show"))


# Kilitliyken de çalışabilen salt okunur kabuk komutları (durumu değiştirmez); yönlendirme/zincirleme yok
READONLY_SH = re.compile(
    r"^(ip( -\S+)* (addr|a|link|l|route|r|neigh|n|rule)( show| list)?( \S+)*"
    r"|nft( -a)? list( \S+)*|conntrack -[LCS]( \S+)*|bridge( -\S+)* (vlan|link|fdb)( show)?( \S+)*"
    r"|tc( -s)? qdisc show( \S+)*|ping( \S+)*|traceroute( \S+)*|curl( \S+)*|ss( -\S+)*|tcpdump( \S+)*"
    r"|mtr( \S+)*|swanctl --list-\S+( \S+)*"
    r"|(ls|cat|head|tail|grep|wc|ps|df|free|uname|whoami|id|pwd|date|hostname|uptime|env|dig|nslookup)( \S+)*)$")
MUTATING = {"set", "add", "del", "delete", "flush", "change", "replace", "append", "insert", "reset", "-f", "-F",
            "-D", "-U", "-I"}


def _readonly_sh(cmd: str) -> bool:
    c = " ".join(cmd.split())
    if any(ch in c for ch in ";&|`$<>") or not READONLY_SH.match(c):
        return False
    return not MUTATING & set(c.split()[1:])


def run(settings, body: dict, chaos_owned: bool) -> tuple[int, str]:
    intent = Intent.load(settings.intent_file)
    device, mode = str(body.get("device", "")), str(body.get("mode", "vtysh"))
    cmd = str(body.get("cmd", "")).strip()
    ctx = [str(x) for x in body.get("ctx", [])][:6]
    if device not in intent.nodes:
        return 400, f"bilinmeyen cihaz: {device}"
    if not cmd or len(cmd) > MAX_CMD or any(ch in cmd + "".join(ctx) for ch in "\n\r\0"):
        return 400, "komut boş, çok uzun ya da satır sonu içeriyor"
    if mode == "vtysh" and device not in intent.devices:
        return 400, f"{device} FRR çalıştırmıyor; sh kipini kullan"
    if mode not in ("vtysh", "sh", "netshoot"):
        return 400, f"bilinmeyen kip: {mode}"
    container = f"clab-{settings.lab_name}-{device}"
    if mode == "vtysh":
        if cmd.lower().startswith("do "):
            argv = ["vtysh", "-c", cmd[3:]]
        elif ctx or body.get("config"):
            argv = ["vtysh", "-c", "configure terminal", *sum((["-c", c] for c in ctx), []), "-c", cmd]
        else:
            argv = ["vtysh", "-c", cmd]
        full = ["docker", "exec", container, *argv]
    elif mode == "sh":
        full = ["docker", "exec", container, "timeout", str(CMD_TIMEOUT_S), "sh", "-c", cmd]
    else:
        full = ["docker", "run", "--rm", "--network", f"container:{container}", "--cap-add", "NET_ADMIN",
                "--cap-add", "NET_RAW", NETSHOOT_IMAGE, "timeout", str(CMD_TIMEOUT_S), "sh", "-c", cmd]
    t0 = time.monotonic()
    try:
        p = subprocess.run(full, capture_output=True, text=True, timeout=CMD_TIMEOUT_S + 20)
        out, rc = (p.stdout + p.stderr), p.returncode
    except subprocess.TimeoutExpired:
        out, rc = "% zaman aşımı", 124
    _audit(settings, {"ts": time.time(), "device": device, "mode": mode, "ctx": ctx, "cmd": cmd, "rc": rc,
                      "ms": round((time.monotonic() - t0) * 1000)})
    if rc == 124 and mode != "vtysh":
        out += f"\n% {CMD_TIMEOUT_S} sn sınırı (tcpdump için -c N kullan)"
    return 200, out[-60_000:]


def health(settings) -> dict:
    intent = Intent.load(settings.intent_file)
    t0 = time.monotonic()
    results = run_checks(DockerRunner(settings.lab_name), intent)
    return {"seconds": round(time.monotonic() - t0, 1), "ok": sum(r.ok for r in results), "total": len(results),
            "results": [{"name": r.name, "ok": r.ok, "detail": r.detail} for r in results]}


def reset_to_intent(settings) -> str:
    """Ağı depodaki (beyan edilen) hâline döndürür: FRR + nft kuralları depodan, linkler açık/MTU 1500/qdisc yok,
    switch erişim portları beyan edilen VLAN'da. Lab'ı yeniden kurmaz (saniyeler sürer)."""
    intent = Intent.load(settings.intent_file)
    runner = DockerRunner(settings.lab_name)
    mtu = int(intent.defaults.get("mtu", 1500))
    for dev in intent.devices:
        conf = (settings.lab_dir / "configs" / dev / "frr.conf").read_text()
        nft = settings.lab_dir / "configs" / dev / "nftables.nft"
        # startup-config de fabrika hâline döner. Dosyayı cihaz içinden yaz: write memory sonrası sahibi
        # container'daki frr kullanıcısıdır, dışarıdan yazılamaz
        runner.exec_stdin(dev, ["sh", "-c", "cat > /etc/frr/frr.conf"], conf)
        if nft.exists():
            runner.exec_stdin(dev, ["sh", "-c", "cat > /etc/nftables.nft"], nft.read_text())
        links = {i: netstate.LinkState(i, True, mtu) for i in intent.interfaces(dev)}
        netstate.restore(runner, netstate.DeviceState(dev, conf, links, nft.read_text() if nft.exists() else ""))
    netstate.restore_switches(runner, intent)
    for host in intent.hosts:
        runner.netns(host, ["ip", "link", "set", "eth1", "up"], check=False)
    return "ağ beyan edilen hâline döndü (lab yeniden kurulmadı)"


def reload_device(settings, device: str, outage_s: float = 6.0) -> tuple[int, str]:
    """Cihazı yeniden başlat (reload) emülasyonu: portlar düşer (açılış süresi boyunca komşuluklar kopar), çalışan
    konfigürasyon startup-config ile değiştirilir (kaydedilmemiş değişiklikler kaybolur), firewall kuralları dosyadan
    yüklenir, portlar geri gelir. Container yeniden başlatılmaz: süreç yeniden başlarsa containerlab'ın taktığı
    sanal kablolar kopar (gerçek cihazda reload fiziksel portları sökmez)."""
    intent = Intent.load(settings.intent_file)
    if device not in intent.devices:
        return 400, "yalnız yönlendirici/firewall yeniden başlatılabilir"
    runner = DockerRunner(settings.lab_name)
    ports = [i for i in intent.interfaces(device) if i != "lo" and "." not in i]
    for i in ports:
        runner.netns(device, ["ip", "link", "set", i, "down"], check=False)
    startup = runner.exec(device, ["cat", "/etc/frr/frr.conf"])
    rc, _, err = runner.exec_rc(device, ["/usr/lib/frr/frr-reload.py", "--reload", "/etc/frr/frr.conf"])
    ok = rc == 0 or 'for command "write"' in err
    msg = [f"{device}: running-config ← startup-config ({len(startup.splitlines())} satır)" if ok
           else f"FRR: {err.strip()[-300:]}"]
    if device in intent.firewalls:
        rc2, _, err2 = runner.exec_rc(device, ["nft", "-f", "/etc/nftables.nft"])
        msg.append("firewall kuralları /etc/nftables.nft'ten yüklendi" if rc2 == 0 else f"nft: {err2.strip()[-300:]}")
    time.sleep(outage_s)
    for i in ports:
        runner.netns(device, ["ip", "link", "set", i, "up"], check=False)
    _audit(settings, {"ts": time.time(), "device": device, "mode": "reload", "cmd": "reload", "rc": rc})
    return (200 if ok else 500), "; ".join(msg) + f"; {outage_s:.0f} sn kesinti sonrası portlar açıldı"


def cable(settings, a: str, b: str, up: bool) -> tuple[int, str]:
    """Fiziksel kabloyu çek/tak: iki uçta da arayüz düşer/kalkar (taşıyıcı kaybı)."""
    topo = yaml.safe_load(settings.topology_file.read_text())
    if sorted([a, b]) not in [sorted(c["endpoints"]) for c in topo["topology"]["links"]]:
        return 400, "böyle bir kablo yok"
    runner = DockerRunner(settings.lab_name)
    for end in (a, b):
        node, iface = end.split(":")
        runner.netns(node, ["ip", "link", "set", iface, "up" if up else "down"], check=False)
    _audit(settings, {"ts": time.time(), "device": f"{a}|{b}", "mode": "kablo", "cmd": "tak" if up else "çek"})
    return 200, f"kablo {'takıldı' if up else 'çekildi'}: {a} ↔ {b}"


class FailureModel:
    """Ölçülmüş arıza istatistiklerine dayanan arıza üreteci. Ne olduğunu ekranda söylemez; operatör alarmdan,
    diyagramdan, değişiklik kayıtlarından ve CLI'dan bulur. Doğru cevap state/arizalar/olaylar.jsonl.

    Karışım ve süreler (zaman sıkıştırılmış; oranlar korunur):
      %20 planlı bakım           Markopoulou ve ark. 2008 (Sprint IP omurgası): arızaların %20'si bakım penceresinde.
                                 Bakımdan sonra %40 olasılıkla kalıcı yapılandırma hatası kalır: Meza ve ark. 2018
                                 (Facebook) insan kaynaklı kök nedeni (bakım %17 + yanlış yapılandırma %13 + kaza %11)
                                 donanımın (%13) iki katından fazla bulur; Govindan ve ark. 2016 (Google) arızaların
                                 çoğunun bir yönetim işlemi sürerken başladığını raporlar.
      %12 paylaşımlı optik (SRLG) aynı operatörün iki devresi aynı fiberde: birlikte düşer (Sprint: plansızın %15'i).
      %12 router kaynaklı        cihazın tüm linkleri birlikte düşer (yeniden başlama, hat kartı) (Sprint: %15).
      %56 tek link               Sprint: plansızın %70'i. Alt türler: fiber kesintisi, flap (Turner ve ark. 2010,
                                 CENIC: flap baskın, üçüncü taraf telekom hatlarında yoğun), kalite bozulması (gri
                                 arıza; Potharaju ve Jain 2013: middlebox arızalarının çoğu aralıklı bağlantı).
                                 Sprint: linklerin %2,5'i tek link arızalarının yarısından fazlasını üretir, bu yüzden
                                 her oturumda bir "sorunlu hat" seçilir ve 8 kat sık arızalanır.
    Arızalar arası süre Weibull (şekil 0,7 < 1: kümelenen arızalar; Sprint arası-süre uyumu Weibull).
    Onarım: fiber log-normal, medyan 13 sa (Meza: operatör onarım medyanı 13 sa, %90'ı 60 sa içinde);
    laboratuvarda 1 gerçek saat = ONARIM_SN_PER_SAAT saniye. Google: arızaların %80'i 10–100 dk.
    """

    REPAIR_S_PER_HOUR = 10          # 13 sa medyan → 130 sn
    MIX = [("bakim", 0.20), ("srlg", 0.12), ("router", 0.12), ("link", 0.56)]
    LINK_MIX = [("fiber-kesintisi", 0.40), ("flap", 0.35), ("kalite", 0.25)]
    WEIBULL_SHAPE = 0.7
    PERSISTENT = ["B3-nat-ospf-hello", "B4-misafir-veri-merkezine-acik", "B5-tt-local-pref",
                  "B6-personel-yanlis-vlan"]
    CHANGE_TEXT = {
        "B3-nat-ospf-hello": ("fw-dis", "NAT kuralı sadeleştirme (çıkış SNAT tek satıra indirildi)"),
        "B4-misafir-veri-merkezine-acik": ("fw-ic", "misafir Wi-Fi erişim testi"),
        "B5-tt-local-pref": ("edge1", "Türk Telekom hattında trafik dengeleme"),
        "B6-personel-yanlis-vlan": ("sw-erisim", "kat 3 port taşıma"),
    }

    def __init__(self, settings):
        self.s = settings
        self.on = False
        self.events: list[dict] = []
        self.notices: list[dict] = []           # değişiklik kayıtları + operatör bakım bildirimleri (görünür)
        self.timeline: list[tuple[float, str, list[str], str]] = []   # (an, cihaz, netns argv, olay kimliği)
        self.busy: dict[tuple[str, str], str] = {}                      # (cihaz, arayüz) → olay kimliği
        self.mean_s = 300
        self.next_at = 0.0
        self.problem_link: tuple[str, str] | None = None
        self._stop = threading.Event()
        self._lock_fh = None
        self._mu = threading.Lock()
        self._seq = 0

    # ---- dış arayüz
    @property
    def log(self) -> Path:
        return self.s.state_dir / "arizalar" / "olaylar.jsonl"

    def status(self) -> dict:
        faults = [e for e in self.events if e["kind"] != "hata"]
        return {"on": self.on, "count": len(faults), "active": sum(1 for e in faults if not e.get("ended")),
                "mean_s": self.mean_s, "next_in": round(self.next_at - time.time()) if self.on else None,
                "notices": self.notices[-12:][::-1]}

    def reveal(self) -> list[dict]:
        return self.events[-15:][::-1]

    def start(self, mean_s: int) -> tuple[int, str]:
        if self.on:
            return 200, "arıza modeli zaten açık"
        busy = lab_busy(self.s.state_dir)
        if busy:
            return 409, f"lab kilitli: {busy}"
        self._lock_fh = (self.s.state_dir / "lab.lock").open("a+")
        try:
            fcntl.flock(self._lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._lock_fh.close()
            return 409, "lab kilidi alınamadı"
        self._lock_fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} konsol arıza modeli\n")
        self._lock_fh.flush()
        intent = Intent.load(self.s.intent_file)
        self.circuits = self._circuits(intent)
        self.routers = [d for d in intent.devices if intent.managed(d) and d not in intent.firewalls]
        self.problem_link = random.choice([c["end"] for c in self.circuits])
        self.mean_s = max(60, mean_s)
        self.on = True
        self._schedule_next()
        self._stop.clear()
        threading.Thread(target=self._loop, daemon=True).start()
        return 200, f"arıza modeli açık: ortalama {self.mean_s} sn'de bir olay (kümelenebilir)"

    def stop(self) -> tuple[int, str]:
        if not self.on:
            return 200, "arıza modeli kapalı"
        self._stop.set()
        self.on = False
        with self._mu:
            runner = DockerRunner(self.s.lab_name)
            for _, dev, argv, _ in sorted(self.timeline):     # yalnız geri alma adımları: link up, qdisc del
                if argv[-1] == "up" or argv[:3] == ["tc", "qdisc", "del"]:
                    runner.netns(dev, argv, check=False)
            self.timeline.clear()
            self.busy.clear()
            for e in self.events:
                if e.get("auto_heal"):
                    e.setdefault("ended", time.time())
        if self._lock_fh:
            fcntl.flock(self._lock_fh, fcntl.LOCK_UN)
            self._lock_fh.close()
            self._lock_fh = None
        return 200, "arıza modeli kapandı; geçici arızalar geri alındı, kalıcı yapılandırma hataları duruyor (Sıfırla)"

    def mark_all_ended(self) -> None:
        with self._mu:
            self.timeline.clear()
            self.busy.clear()
            for e in self.events:
                e.setdefault("ended", time.time())

    # ---- model
    @staticmethod
    def _circuits(intent: Intent) -> list[dict]:
        """Operatör devreleri: bankanın taraftaki ucu + operatör adı (SRLG grubu)."""
        out = []
        for link in intent.links:
            if not link.carrier:
                continue
            ends = [ep for ep in (link.a, link.b) if intent.managed(ep.node)]
            end = next((ep for ep in ends if ep.node.startswith("sube-")), ends[0])
            op = next((o for o in ("Türk Telekom", "Vodafone", "Turkcell") if link.carrier.startswith(o)), link.carrier)
            out.append({"end": (end.node, end.interface), "operator": op, "carrier": link.carrier,
                        "kind": "4g" if "4G" in link.carrier else "fiber"})
        return out

    def _schedule_next(self) -> None:
        # Weibull(k) ortalaması = λ·Γ(1+1/k); ortalama mean_s olacak şekilde ölçek
        scale = self.mean_s / math.gamma(1 + 1 / self.WEIBULL_SHAPE)
        self.next_at = time.time() + max(20.0, random.weibullvariate(scale, self.WEIBULL_SHAPE))

    def _repair_s(self, median_h: float, sigma: float = 1.0, lo: float = 30, hi: float = 900) -> float:
        return min(hi, max(lo, random.lognormvariate(math.log(median_h * self.REPAIR_S_PER_HOUR), sigma)))

    def _loop(self) -> None:
        while not self._stop.wait(1):
            now = time.time()
            with self._mu:
                due = sorted(x for x in self.timeline if x[0] <= now)
                for item in due:
                    self.timeline.remove(item)
                    _, dev, argv, eid = item
                    DockerRunner(self.s.lab_name).netns(dev, argv, check=False)
                self._close_finished(now)
            if now >= self.next_at:
                self._schedule_next()
                try:
                    with self._mu:
                        self._fire()
                except (RunnerError, OSError, IndexError) as exc:
                    self._record({"kind": "hata", "detail": str(exc)[:300], "ended": time.time()})

    def _close_finished(self, now: float) -> None:
        pending = {x[3] for x in self.timeline}
        for e in self.events:
            if e.get("auto_heal") and not e.get("ended") and e["id"] not in pending:
                e["ended"] = now
                for k in [k for k, v in self.busy.items() if v == e["id"]]:
                    del self.busy[k]
                self._write({"kind": "duzeldi", "ref": e["id"], "ts": now})

    def _write(self, row: dict) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _record(self, ev: dict) -> dict:
        self._seq += 1
        ev = {"id": f"A{self._seq:03d}", "ts": time.time(), **ev}
        self.events.append(ev)
        self._write(ev)
        return ev

    def _notice(self, kind: str, text: str) -> None:
        self.notices.append({"ts": time.time(), "kind": kind, "text": text})

    def _at(self, delay: float, dev: str, argv: list[str], eid: str) -> None:
        self.timeline.append((time.time() + delay, dev, argv, eid))

    def _down_for(self, dev: str, iface: str, seconds: float, eid: str) -> None:
        DockerRunner(self.s.lab_name).netns(dev, ["ip", "link", "set", iface, "down"])
        self._at(seconds, dev, ["ip", "link", "set", iface, "up"], eid)
        self.busy[(dev, iface)] = eid

    def _pick(self, weights: list[tuple[str, float]]) -> str:
        return random.choices([w[0] for w in weights], [w[1] for w in weights])[0]

    def _free_circuits(self) -> list[dict]:
        return [c for c in self.circuits if c["end"] not in self.busy]

    def _fire(self) -> None:
        kind = self._pick(self.MIX)
        if kind == "bakim":
            return self._maintenance()
        if kind == "srlg":
            return self._srlg()
        if kind == "router":
            return self._router()
        return self._single_link()

    def _single_link(self) -> None:
        free = self._free_circuits()
        if not free:
            return
        weights = [8.0 if c["end"] == self.problem_link else 1.0 for c in free]   # sorunlu hat etkisi
        c = random.choices(free, weights)[0]
        dev, iface = c["end"]
        sub = self._pick(self.LINK_MIX if c["kind"] == "fiber" else
                         [("fiber-kesintisi", 0.15), ("flap", 0.25), ("kalite", 0.60)])
        ev = {"kind": sub, "device": dev, "interface": iface, "carrier": c["carrier"], "auto_heal": True,
              "source": "Sprint 2008 tek link; " + ("Turner 2010 flap" if sub == "flap" else
                                                    "Potharaju 2013 gri arıza" if sub == "kalite" else
                                                    "Meza 2018 onarım medyanı 13 sa")}
        if sub == "fiber-kesintisi":
            dur = self._repair_s(13)
            e = self._record({**ev, "seconds": round(dur),
                              "truth": {"fault_class": "interface_down", "device": dev, "interface": iface}})
            self._down_for(dev, iface, dur, e["id"])
        elif sub == "flap":
            e = self._record({**ev, "truth": {"fault_class": "interface_down", "device": dev, "interface": iface},
                              "detail": "aralıklı kopma"})
            t = 0.0
            for _ in range(random.randint(4, 12)):
                down, up = random.uniform(2, 15), random.uniform(5, 40)
                self._at(t, dev, ["ip", "link", "set", iface, "down"], e["id"])
                self._at(t + down, dev, ["ip", "link", "set", iface, "up"], e["id"])
                t += down + up
            e["seconds"] = round(t)
            self.busy[(dev, iface)] = e["id"]
        else:
            loss = random.choice([1, 3, 5, 10, 20, 30])
            delay = random.choice([30, 80, 150, 300]) if c["kind"] == "4g" else random.choice([5, 20, 60])
            dur = self._repair_s(2, 0.8, 60, 600)
            e = self._record({**ev, "seconds": round(dur), "detail": f"%{loss} kayıp, {delay}±{delay // 3} ms",
                              "truth": {"fault_class": "packet_loss", "device": dev, "interface": iface}})
            DockerRunner(self.s.lab_name).netns(dev, ["tc", "qdisc", "replace", "dev", iface, "root", "netem",
                                                      "delay", f"{delay}ms", f"{delay // 3}ms", "loss", f"{loss}%"])
            self._at(dur, dev, ["tc", "qdisc", "del", "dev", iface, "root"], e["id"])
            self.busy[(dev, iface)] = e["id"]

    def _srlg(self) -> None:
        groups: dict[str, list[dict]] = {}
        for c in self._free_circuits():
            if c["kind"] == "fiber":
                groups.setdefault(c["operator"], []).append(c)
        groups = {k: v for k, v in groups.items() if len(v) >= 2}
        if not groups:
            return self._single_link()
        op = random.choice(list(groups))
        dur = self._repair_s(13)
        e = self._record({"kind": "ortak-fiber", "operator": op, "auto_heal": True, "seconds": round(dur),
                          "devices": [list(c["end"]) for c in groups[op]],
                          "source": "Sprint 2008 paylaşımlı optik arıza (SRLG)",
                          "truth": [{"fault_class": "interface_down", "device": c["end"][0],
                                     "interface": c["end"][1]} for c in groups[op]]})
        for c in groups[op]:
            self._down_for(*c["end"], dur + random.uniform(0, 3), e["id"])

    def _router(self) -> None:
        intent = Intent.load(self.s.intent_file)
        cands = [d for d in self.routers if not any(k[0] == d for k in self.busy)]
        if not cands:
            return
        dev = random.choice(cands)
        dur = random.uniform(60, 180)
        e = self._record({"kind": "cihaz-yeniden-basladi", "device": dev, "auto_heal": True, "seconds": round(dur),
                          "source": "Sprint 2008 router kaynaklı paylaşımlı arıza",
                          "truth": {"fault_class": "other", "device": dev, "interface": None}})
        for iface in intent.interfaces(dev):
            if iface != "lo" and "." not in iface:
                self._down_for(dev, iface, dur + random.uniform(0, 5), e["id"])

    def _maintenance(self) -> None:
        free = [c for c in self._free_circuits() if c["kind"] == "fiber"]
        if not free:
            return
        c = random.choice(free)
        dev, iface = c["end"]
        dur = random.uniform(120, 300)
        self._notice("operator", f"{c['operator']} planlı bakım bildirimi: {c['carrier']} devresinde "
                                 f"{round(dur / 60)} dk kesinti (lab zamanı)")
        e = self._record({"kind": "planli-bakim", "device": dev, "interface": iface, "auto_heal": True,
                          "seconds": round(dur), "source": "Sprint 2008 bakım %20",
                          "truth": {"fault_class": "interface_down", "device": dev, "interface": iface}})
        self._down_for(dev, iface, dur, e["id"])
        # Bakım sonrası insan hatası: bir değişiklik kaydı açılır ve kalıcı yanlış yapılandırma kalır
        open_ = {x.get("scenario") for x in self.events if x.get("scenario") and not x.get("ended")}
        left = [x for x in self.PERSISTENT if x not in open_]
        if left and random.random() < 0.4:
            sc_id = random.choice(left)
            sc = select(load_catalog(Intent.load(self.s.intent_file)), ids=[sc_id])[0]
            run_steps(DockerRunner(self.s.lab_name), sc["steps"])
            target, text = self.CHANGE_TEXT[sc_id]
            chg = f"CHG-{time.strftime('%y%m%d')}-{self._seq + 100}"
            self._notice("change", f"{chg} · {target} · {text} · durum: tamamlandı")
            self._record({"kind": "yapilandirma-hatasi", "scenario": sc_id, "change": chg, "truth": sc["truth"],
                          "source": "Meza 2018 insan hatası; Govindan 2016 yönetim işlemi sırasında"})
