"""Ağ sağlık testleri: intent.yaml'daki 'expected' bölümünü canlı ağa veya dijital ikize uygular.
Hem doğrulama (ikizde) hem uygulama sonrası kontrol (canlı ağda) hem de senaryo doğrulama aynı
fonksiyonları kullanır."""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass

from ..intent import Intent
from ..netops.runner import DockerRunner, RunnerError

# %20 kayıpta 15 paketin hiçbirinin kaybolmama olasılığı 0,8^15 ≈ %3,5: kayıp senaryosu güvenilir görünür
PING_COUNT = 15
PING_INTERVAL = "0.1"


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


def parse_ospf_full_ips(data: dict) -> set[str]:
    """`show ip ospf neighbor json` → Full durumdaki komşuların arayüz IP'leri."""
    out = set()
    for entries in data.get("neighbors", {}).values():
        for n in entries:
            state = n.get("nbrState") or n.get("state", "")
            if state.startswith("Full"):
                out.add(n.get("ifaceAddress") or n.get("address", ""))
    return out


def _ospf_full_ips(runner: DockerRunner, device: str) -> set[str]:
    return parse_ospf_full_ips(json.loads(runner.vtysh(device, "show ip ospf neighbor json") or "{}"))


def _ospf_full(runner: DockerRunner, device: str) -> int:
    return len(_ospf_full_ips(runner, device))


def _bgp_established(runner: DockerRunner, device: str) -> set[str]:
    data = json.loads(runner.vtysh(device, "show bgp ipv4 unicast summary json") or "{}")
    peers = data.get("peers", {})
    return {ip for ip, p in peers.items() if p.get("state") == "Established"}


def _has_default(runner: DockerRunner, device: str) -> bool:
    data = json.loads(runner.vtysh(device, "show ip route 0.0.0.0/0 json") or "{}")
    return bool(data.get("0.0.0.0/0"))


def _default_nexthops(runner: DockerRunner, intent: Intent, device: str) -> list[str]:
    """Seçili varsayılan rotanın next-hop'ları, komşu cihaz adı olarak (sıralı)."""
    return parse_default_nexthops(json.loads(runner.vtysh(device, "show ip route 0.0.0.0/0 json") or "{}"),
                                  intent)


def parse_default_nexthops(data: dict, intent: Intent) -> list[str]:
    owners = intent.ip_owners()
    out = set()
    for route in data.get("0.0.0.0/0", []):
        if not route.get("selected"):
            continue
        for nh in route.get("nexthops", []):
            if nh.get("active") and nh.get("ip"):
                out.add(owners.get(nh["ip"], nh["ip"]))
    return sorted(out)


_LOSS_RE = re.compile(r"(\d+(?:\.\d+)?)% packet loss")


def _ping(runner: DockerRunner, source: str, target: str, count: int = PING_COUNT) -> float:
    """Kayıp oranı (0..1). Ping yapılamazsa 1.0. Ağ ad alanında çalışır: kaynak router da olabilir."""
    out = runner.netns(source, ["ping", "-n", "-c", str(count), "-i", PING_INTERVAL, "-W", "1", target],
                       check=False)
    m = _LOSS_RE.search(out)
    return float(m.group(1)) / 100 if m else 1.0


_HOP_RE = re.compile(r"^\s*\d+\s+(\d+\.\d+\.\d+\.\d+)", re.M)


def _trace(runner: DockerRunner, intent: Intent, source: str, target: str) -> list[str]:
    """Hedefe giden yol üzerindeki yönlendiriciler (hedefin kendisi hariç)."""
    # ICMP: firewall'lar izleme için ICMP'ye izin verir, UDP traceroute sondalarını keser
    out = runner.netns(source, ["traceroute", "-I", "-n", "-q", "1", "-w", "1", "-m", "10", target], check=False)
    owners = intent.ip_owners()
    hops = []
    for ip in _HOP_RE.findall(out):
        node = owners.get(ip, ip)
        if ip == target or node not in intent.devices:
            continue
        hops.append(node)
    return hops


def _tcp_open(runner: DockerRunner, source: str, target: str, port: int) -> bool:
    """source'tan target:port'a HTTP bağlantısı kurulabiliyor mu (firewall akış testi)."""
    out = runner.netns(source, ["curl", "-sk", "-o", "/dev/null", "-m", "2", "-w", "%{http_code}",
                                f"{'https' if port in (443, 8443) else 'http'}://{target}:{port}/"], check=False)
    return out.strip().startswith(("2", "3"))


def run_checks(runner: DockerRunner, intent: Intent, loss_threshold: float = 0.0) -> list[CheckResult]:
    exp = intent.expected
    results: list[CheckResult] = []
    for device, want in exp.get("ospf_full_neighbors", {}).items():
        try:
            got = _ospf_full(runner, device)
            results.append(CheckResult(f"ospf:{device}", got >= want, f"Full {got}/{want}"))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"ospf:{device}", False, str(exc)))
    for device, peers in exp.get("bgp_established", {}).items():
        try:
            got = _bgp_established(runner, device)
            missing = sorted(set(peers) - got)
            results.append(CheckResult(f"bgp:{device}", not missing, f"eksik: {missing}" if missing else "tamam"))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"bgp:{device}", False, str(exc)))
    for device, want in exp.get("ldp_neighbors", {}).items():
        try:
            data = json.loads(runner.vtysh(device, "show mpls ldp neighbor json") or "{}")
            got = sum(1 for n in data.get("neighbors", []) if n.get("state") == "OPERATIONAL")
            results.append(CheckResult(f"ldp:{device}", got >= want, f"OPERATIONAL {got}/{want}"))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"ldp:{device}", False, str(exc)))
    # Operatör L3VPN: PE'de CE oturumları VRF'te kurulu ve tüm CE taşıma önekleri VPN'den gelmiş
    for vpn in intent.raw.get("l3vpn", []):
        prefixes = {l.subnet for l in intent.links if l.protocol == "l3vpn"}
        for pe, ces in vpn["ce"].items():
            name = f"l3vpn:{vpn['name']}:{pe}"
            try:
                summ = json.loads(runner.vtysh(pe, f"show bgp vrf {vpn['vrf']} ipv4 unicast summary json") or "{}")
                table = json.loads(runner.vtysh(pe, f"show bgp vrf {vpn['vrf']} ipv4 unicast json") or "{}")
            except (RunnerError, json.JSONDecodeError) as exc:
                results.append(CheckResult(name, False, str(exc)))
                continue
            ce_ips = {l.other(pe).ip for l in intent.links_of(pe) if l.protocol == "l3vpn"}
            down = sorted(ip for ip in ce_ips if summ.get("peers", {}).get(ip, {}).get("state") != "Established")
            missing = sorted(prefixes - set(table.get("routes", {})))
            detail = "; ".join(x for x in (f"CE oturumu yok: {down}" if down else "",
                                           f"VPN'de eksik: {missing}" if missing else "") if x)
            results.append(CheckResult(name, not down and not missing,
                                       detail or f"{len(ces)} CE, {len(prefixes)} önek ({vpn['vrf']})"))
    for device in exp.get("default_route_on", []):
        try:
            results.append(CheckResult(f"default:{device}", _has_default(runner, device)))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"default:{device}", False, str(exc)))
    for device, want in exp.get("default_nexthops", {}).items():
        try:
            got = _default_nexthops(runner, intent, device)
            results.append(CheckResult(f"default-nh:{device}", got == sorted(want), f"{got}, beklenen {want}"))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"default-nh:{device}", False, str(exc)))
    for r in exp.get("reachability", []):
        try:
            loss = _ping(runner, r["source"], r["target"])
        except RunnerError as exc:
            results.append(CheckResult(f"reach:{r['source']}->{r['target']}", False, str(exc)))
            continue
        results.append(CheckResult(f"reach:{r['source']}->{r['target']}", loss <= loss_threshold,
                                   f"kayıp %{loss * 100:.0f}"))
    for p in exp.get("paths", []):
        try:
            got = _trace(runner, intent, p["source"], p["target"])
        except RunnerError as exc:
            results.append(CheckResult(f"path:{p['source']}->{p['target']}", False, str(exc)))
            continue
        results.append(CheckResult(f"path:{p['source']}->{p['target']}", got == p["via"],
                                   f"yol {got}, beklenen {p['via']}"))
    # IPsec: tünelin IKE ve ESP SA'ları kurulu mu (OSPF tünelin içinden koşar)
    for link in intent.links:
        if not link.tunnel:
            continue
        n = link.tunnel["if_id"]
        name = f"ipsec:{link.a.node}->{link.b.node}"
        local = next(ep.ip for l in intent.links for ep in (l.a, l.b)
                     if ep.node == link.a.node and ep.interface == link.tunnel["a_underlay"])
        rc, out, _ = runner.exec_rc(link.a.node, ["swanctl", "--list-sas", "--ike", f"t{n}"])
        up = rc == 0 and "ESTABLISHED" in out and "INSTALLED" in out
        on_path = f"@ {local}[" in out          # SA kendi taşıma hattında mı (başka yola kaçmamış)
        detail = "SA yok" if not up else "SA kurulu" if on_path else f"SA taşıma hattı dışında ({local} değil)"
        results.append(CheckResult(name, up and on_path, f"{link.a.interface} (t{n}) {detail}"))
    # İnternet bankacılığı (L7): HTTPS + iç CA, HTTP → HTTPS, eski TLS reddi, WAF'ın saldırıyı engellemesi
    for wcheck in exp.get("web", []):
        host = wcheck["url"].split("/")[2]
        port = 443 if wcheck["url"].startswith("https") else 80
        argv = ["curl", "-sS", "-o", "/tmp/agentnetops-web", "-w", "%{http_code}", "-m", "4", "--cacert",
                "/etc/pki/ca.crt", "--resolve", f"{host}:{port}:{wcheck['resolve']}", "-g"]
        if wcheck.get("tls_max"):
            argv += ["--tlsv1.0", "--tls-max", wcheck["tls_max"]]
        out = runner.exec(wcheck["source"], [*argv, wcheck["url"]], check=False).strip()
        code = int(out[-3:]) if out[-3:].isdigit() else 0
        body_ok = True
        if wcheck.get("body") and code == 200:
            body_ok = wcheck["body"] in runner.exec(wcheck["source"], ["cat", "/tmp/agentnetops-web"], check=False)
        ok = code == wcheck["status"] and body_ok
        results.append(CheckResult(f"web:{wcheck['desc']}", ok, f"HTTP {code or 'bağlantı yok'}, beklenen "
                                   f"{wcheck['status'] or 'bağlantı yok'}" + ("" if body_ok else ", içerik yanlış")))
    # Çekirdek servisler (L7): DNS ad çözümü, NTP cevabı, SIEM'e syslog ulaşımı
    for d in exp.get("dns", []):
        out = runner.exec(d["source"], ["dig", "+short", "+time=1", "+tries=1", "@10.98.0.10", d["name"]], check=False)
        got = out.strip().splitlines()[-1] if out.strip() and not out.startswith(";;") else ""
        if d.get("expect") == "deny":
            results.append(CheckResult(f"dns:{d['source']}", got == "", "cevap yok, beklenen yok" if not got
                                       else f"{d['name']} çözüldü ({got}), beklenen erişim yok"))
        else:
            results.append(CheckResult(f"dns:{d['source']}", got == d["answer"],
                                       f"{d['name']} → {got or 'cevap yok'}, beklenen {d['answer']}"))
    for n in exp.get("ntp", []):
        out = runner.exec(n["source"], ["sh", "-c", f"timeout 4 ntpd -n -w -d -p {n['server']} 2>&1 | head -20"],
                          check=False)
        ok = "reply from" in out
        detail = "cevap verdi" if ok else "cevap yok"
        results.append(CheckResult(f"ntp:{n['source']}", ok, f"{n['server']} {detail}"))
    sl = exp.get("syslog")
    if sl:
        token = f"agentnetops-probe-{int(time.time())}"
        for dev in sl["sources"]:    # busybox syslogd uzak mesaja cihaz adını eklemez: mesajın içine yazılır
            runner.exec(dev, ["logger", "-t", "agentnetops", f"{token} {dev}"], check=False)
        time.sleep(2)
        got = subprocess.run(["docker", "logs", "--since", "30s", runner.container(sl["collector"])],
                             capture_output=True, text=True, timeout=10)
        seen = got.stdout + got.stderr
        for dev in sl["sources"]:
            ok = any(f"{token} {dev}" in ln for ln in seen.splitlines())
            results.append(CheckResult(f"syslog:{dev}->{sl['collector']}", ok,
                                       "SIEM'e ulaştı" if ok else "SIEM'de görünmedi"))
    results += _aaa_checks(runner, intent)
    results += _ipv6_checks(runner, intent)
    # Yüksek erişilebilirlik: VRRP sanal IP'leri aktif cihazda (pasifte değil), oturum tablosu pasife akıyor
    for pair in intent.raw.get("ha", []):
        act, sb = pair["active"], pair["standby"]
        for v in pair["vrrp"]:
            vip = v["vip"].split("/")[0]
            on_act = vip in runner.exec(act, ["ip", "-4", "-br", "addr", "show", v["iface"]], check=False)
            on_sb = vip in runner.exec(sb, ["ip", "-4", "-br", "addr", "show", v["iface"]], check=False)
            who = act if on_act and not on_sb else sb if on_sb and not on_act else "ikisi" if on_act else "hiçbiri"
            results.append(CheckResult(f"ha:{pair['name']}:{v['name']}", who == act,
                                       f"sanal IP {vip} → {who}, beklenen {act}"))
        out = runner.exec(sb, ["sh", "-c", "conntrackd -C /etc/conntrackd/conntrackd.conf -e 2>/dev/null | wc -l"],
                          check=False).strip()
        n = int(out) if out.isdigit() else 0
        results.append(CheckResult(f"ha:{pair['name']}:oturum-senkronu", n > 0,
                                   f"{sb} dış önbelleğinde {n} oturum ({act}'ten)"))
    # Firewall akış matrisi: "deny" akışın açılması da arızadır (güvenlik ihlali)
    for f in exp.get("flows", []):
        name = f"flow:{f['source']}->{f['target']}:{f['port']}"
        try:
            is_open = _tcp_open(runner, f["source"], f["target"], f["port"])
        except RunnerError as exc:
            results.append(CheckResult(name, False, str(exc)))
            continue
        want_open = f["expect"] == "allow"
        detail = ("açık" if is_open else "kapalı") + f", beklenen {'açık' if want_open else 'kapalı'}"
        results.append(CheckResult(name, is_open == want_open, detail))
    return results


def _ipv6_checks(runner: DockerRunner, intent: Intent) -> list[CheckResult]:
    """Çift yığın kenar: IPv6 BGP oturumları, OSPFv3 komşulukları, varsayılan IPv6 rotası, IPv6 erişimi."""
    exp = intent.raw.get("ipv6", {}).get("expected", {})
    out: list[CheckResult] = []
    for device, peers in exp.get("bgp_established", {}).items():
        try:
            data = json.loads(runner.vtysh(device, "show bgp ipv6 unicast summary json") or "{}")
        except (RunnerError, json.JSONDecodeError) as exc:
            out.append(CheckResult(f"bgp6:{device}", False, str(exc)))
            continue
        up = {ip for ip, p in data.get("peers", {}).items() if p.get("state") == "Established"}
        missing = sorted(set(peers) - up)
        out.append(CheckResult(f"bgp6:{device}", not missing, f"eksik: {missing}" if missing else "tamam"))
    for device, want in exp.get("ospf6_full_neighbors", {}).items():
        try:
            data = json.loads(runner.vtysh(device, "show ipv6 ospf6 neighbor json") or "{}")
        except (RunnerError, json.JSONDecodeError) as exc:
            out.append(CheckResult(f"ospf6:{device}", False, str(exc)))
            continue
        got = sum(1 for n in data.get("neighbors", []) if str(n.get("state", "")).startswith("Full"))
        out.append(CheckResult(f"ospf6:{device}", got >= want, f"Full {got}/{want}"))
    for device in exp.get("default_route_on", []):
        try:
            data = json.loads(runner.vtysh(device, "show ipv6 route ::/0 json") or "{}")
            out.append(CheckResult(f"default6:{device}", bool(data.get("::/0"))))
        except (RunnerError, json.JSONDecodeError) as exc:
            out.append(CheckResult(f"default6:{device}", False, str(exc)))
    for r in exp.get("reachability", []):
        loss = _ping(runner, r["source"], r["target"])
        out.append(CheckResult(f"reach6:{r['source']}->{r['target']}", loss == 0.0, f"kayıp %{loss * 100:.0f}"))
    return out


def mgmt_targets(intent: Intent) -> list[tuple[str, str, str]]:
    """(cihaz, yönetim adresi, yol): OOB'deki yönlendiriciler ve bant içi yönetilen cihazlar."""
    oob, aaa = intent.raw.get("oob", {}), intent.raw.get("aaa", {})
    out = [(d, ip, "OOB") for d, ip in oob.get("members", {}).items() if d in intent.devices]
    return out + [(d, intent.devices[d]["loopback"], "bant içi") for d in aaa.get("inband", [])]


def _aaa_checks(runner: DockerRunner, intent: Intent) -> list[CheckResult]:
    """Yönetim düzlemi: jump'tan her cihaza RADIUS hesabıyla giriş, yanlış parolanın reddi, oturum kaydı,
    veri düzleminden OOB'ye erişilememesi."""
    aaa, oob = intent.raw.get("aaa"), intent.raw.get("oob", {})
    if not aaa:
        return []
    out: list[CheckResult] = []
    targets = mgmt_targets(intent)
    script = " ".join(f"(yonet {ip} 'vtysh -c \"show version\"' 2>/dev/null | grep -q FRRouting && echo '{d} ok' "
                      f"|| echo '{d} hata') &" for d, ip, _ in targets) + " wait"
    got = runner.exec(aaa["jump"], ["sh", "-c", script], check=False)
    ok = {ln.split()[0] for ln in got.splitlines() if ln.endswith(" ok")}
    for d, ip, via in targets:
        out.append(CheckResult(f"aaa:{d}", d in ok, f"RADIUS hesabıyla giriş ({via} {ip})"
                               + ("" if d in ok else " başarısız")))
    d, ip, _ = targets[0]
    got = runner.exec(aaa["jump"], ["sh", "-c", "head -c 18 /dev/urandom | base64 > /tmp/yanlis; "
                                    f"yonet -k /tmp/yanlis {ip} 'echo GIRDI'; rm -f /tmp/yanlis"], check=False)
    rejected = "GIRDI" not in got
    out.append(CheckResult("aaa:yanlis-parola", rejected,
                           f"{d}: yanlış parola " + ("reddedildi" if rejected else "KABUL EDİLDİ")))
    got = runner.exec(aaa["server"], ["sh", "-c", "cat /var/log/radius/radacct/*/detail-* 2>/dev/null | "
                                      "grep -o 'NAS-Identifier = \"[^\"]*\"' | sort -u"], check=False)
    seen = set(re.findall(r'"([^"]+)"', got))
    missing = sorted(d for d, _, _ in targets if d not in seen)
    out.append(CheckResult("aaa:oturum-kaydi", not missing, f"eksik: {missing}" if missing
                           else f"{len(targets)} cihazın oturumları RADIUS accounting'de"))
    for sw, spec in intent.switches.items():   # 802.1X: port kilitli, istemci doğrulanmış ve yalnız o geçiyor
        for port in spec.get("dot1x", []):
            host = next((c["b" if c["a"] == f"{sw}:{port}" else "a"].split(":")[0] for c in intent.cabling
                         if f"{sw}:{port}" in (c["a"], c["b"])), "?")
            sta = runner.exec(sw, ["hostapd_cli", "-p", "/var/run/hostapd", "-i", port, "all_sta"], check=False)
            macs = re.findall(r"^([0-9a-f]{2}(?::[0-9a-f]{2}){5})$", sta, re.M)
            fdb = runner.exec(sw, ["bridge", "fdb", "show", "dev", port], check=False)
            locked = "locked on" in runner.exec(sw, ["bridge", "-d", "link", "show", "dev", port], check=False)
            authed = bool(macs) and "[AUTHORIZED]" in sta and all(f"{m} vlan" in fdb and "static" in fdb
                                                                   for m in macs)
            why = ("port kilitli değil" if not locked else f"{host} doğrulanmamış" if not authed
                   else f"{host} EAP-TLS ile doğrulandı, port kilitli")
            out.append(CheckResult(f"dot1x:{sw}:{port}", locked and authed, why))
    probe = oob.get("isolation_probe")
    if probe and oob.get("members"):
        dev, ip = next(iter(oob["members"].items()))
        loss = _ping(runner, probe, ip, count=3)
        out.append(CheckResult(f"oob:yalitim:{probe}", loss == 1.0, f"{probe} → {dev} yönetim adresi {ip}: "
                               + ("ulaşılamıyor" if loss == 1.0 else "ULAŞILIYOR")))
    return out


def wait_until(runner: DockerRunner, intent: Intent, healthy: bool, timeout_s: float, interval_s: float = 2.0
               ) -> tuple[bool, float, list[CheckResult]]:
    """Ağ istenen duruma (sağlıklı / sağlıksız) gelene kadar bekler. (ulaştı mı, süre, son sonuç)."""
    start = time.monotonic()
    deadline = start + timeout_s
    results: list[CheckResult] = []
    while True:
        results = run_checks(runner, intent)
        if all(r.ok for r in results) == healthy:
            return True, time.monotonic() - start, results
        if time.monotonic() >= deadline:
            return False, time.monotonic() - start, results
        time.sleep(interval_s)


def wait_stable_healthy(runner: DockerRunner, intent: Intent, timeout_s: float, settle_s: float = 10.0,
                        stable_checks: int = 2, interval_s: float = 3.0) -> tuple[bool, list[CheckResult]]:
    """Değişiklikten sonra önce yerleşme süresi beklenir (OSPF dead 4 sn + SPF + BGP), sonra ağın arka arkaya
    `stable_checks` kez sağlıklı olması aranır. Hemen ölçmek, henüz yayılmamış bir hasarı "sağlıklı" görür."""
    time.sleep(settle_s)
    deadline = time.monotonic() + timeout_s
    streak, results = 0, []
    while True:
        results = run_checks(runner, intent)
        streak = streak + 1 if all(r.ok for r in results) else 0
        if streak >= stable_checks:
            return True, results
        if time.monotonic() >= deadline:
            return False, results
        time.sleep(interval_s)


def wait_healthy(runner: DockerRunner, intent: Intent, timeout_s: int, interval_s: float = 2.0
                 ) -> tuple[bool, list[CheckResult]]:
    ok, _, results = wait_until(runner, intent, True, timeout_s, interval_s)
    return ok, results


def failing(results: list[CheckResult]) -> list[str]:
    return [f"{r.name}: {r.detail}" for r in results if not r.ok]
