"""Politika kuralları (güvenlik katmanı 4).

Dijital ikizden ÖNCE çalışır: ağa dokunmaz, milisaniyede biter, aynı girdiye her zaman aynı cevabı verir.

Sürümler (deneylerde karşılaştırma için ikisi de korunur):
  v1  yasak komut listesi (denylist) + cihaz/arayüz/MTU sınırları
  v2  v1 + (a) kısaltma koruması: FRR "int eth3 / shutd" gibi tekil önekleri kabul eder; v1'in tam kelimeye
          bakan kuralları bunları görmez. v2 tam anahtar kelime şart koşar.
        + (b) intent'ten türetilen kurallar: OSPF alanı, zamanlayıcılar, MTU, pasif arayüz, BGP komşusu ve uzak AS
          lab/banka/intent.yaml'daki beyanla çelişemez. Kural elle yazılmaz; intent değişince politika da değişir.
Firewall (fw_changes) ve switch VLAN kuralları: validation/fwpolicy.py ve aşağıdaki _switch_action.
Operatör cihazları (intent'te managed: false) hiçbir sürümde değiştirilemez.
"""

from __future__ import annotations

import ipaddress
import re

from ..intent import Intent
from ..netops.allowlist import IFACE_RE
from ..netops.changes import LINK_ACTIONS, LinkAction, Proposal
from .fwpolicy import Violation, check_fw

POLICY_VERSION = 2
MAX_DEVICES = 2
MAX_LINES_PER_DEVICE = 20
MTU_RANGE = (1280, 9000)

# v1: hiçbir koşulda izin verilmeyen satırlar (büyük/küçük harf duyarsız)
FORBIDDEN = [
    (r"^no\s+router\s+(ospf|bgp)\b", "yönlendirme sürecinin tamamen silinmesi"),
    (r"^no\s+ip\s+route\s+0\.0\.0\.0/0\b", "varsayılan rotanın silinmesi"),
    (r"^no\s+default-information\s+originate\b", "varsayılan rota dağıtımının kaldırılması"),
    (r"^no\s+neighbor\s+\S+\s+default-originate\b", "sağlayıcının varsayılan rota duyurusunun kaldırılması"),
    (r"^ip\s+route\s+0\.0\.0\.0/0\s+(null0|blackhole|reject)\b", "varsayılan rotanın kara deliğe yönlendirilmesi"),
    (r"^(write|copy|reload|shutdown$)", "kalıcı yazma veya süreç yönetimi"),
    (r"^do\s", "yapılandırma kipinden çalıştırılan komut"),
    (r"^router\s+(rip|isis|eigrp)\b", "beyan dışı protokol"),
    (r"^bgp\s+router-id|^ospf\s+router-id", "router-id değişikliği"),
    (r"^(password|enable\s+password|username)\b", "kimlik bilgisi değişikliği"),
    (r"^no\s+ip\s+address\b", "arayüz adresinin silinmesi"),
    (r"[;|&`$]", "kabuk metakarakteri"),
]
# v2 ek yasaklar
FORBIDDEN_V2 = [
    (r"^neighbor\s+\S+\s+shutdown\b", "BGP komşusunun idari olarak kapatılması (çözüm değildir)"),
]

# FRR yapılandırma sözcükleri. v2'de bunların tekil öneki (ör. "int", "shutd", "orig") kısaltma sayılır ve reddedilir.
VOCAB = {
    "interface", "router", "ospf", "bgp", "ip", "ipv6", "no", "neighbor", "remote-as", "timers", "connect",
    "activate", "route-map", "prefix-list", "seq", "permit", "deny", "le", "ge", "in", "out", "address-family",
    "ipv4", "unicast", "exit-address-family", "exit", "end", "network", "area", "cost", "hello-interval",
    "dead-interval", "passive", "passive-interface", "mtu", "mtu-ignore", "description", "default-information",
    "originate", "always", "metric", "metric-type", "default-originate", "next-hop-self", "shutdown", "redistribute",
    "connected", "static", "kernel", "match", "set", "address", "route", "router-id", "authentication",
    "message-digest", "message-digest-key", "md5", "local-preference", "weight", "community", "as-path", "prepend",
    "maximum-paths", "distance", "log-adjacency-changes", "update-source", "ebgp-multihop", "soft-reconfiguration",
    "inbound", "null0", "blackhole", "reject", "priority", "retransmit-interval", "transmit-delay", "point-to-point",
    "broadcast", "default", "summary-only", "aggregate-address", "allowas-in", "password", "write", "memory",
}
WORD_RE = re.compile(r"^[a-z][a-z0-9-]*$")
NAME_AFTER = {"description", "route-map", "prefix-list", "md5"}      # bunlardan sonraki sözcük serbest ad/metin
TOP_LEVEL = re.compile(r"^(router|route-map|ip\s+prefix-list|ip\s+route|address-family|exit|end)\b", re.IGNORECASE)
INTERFACE_RE = re.compile(r"^\s*interface\s+(\S+)", re.IGNORECASE)
SHUTDOWN_RE = re.compile(r"^\s*shutdown\s*$", re.IGNORECASE)


def _abbreviations(line: str) -> list[str]:
    """Satırdaki kısaltılmış anahtar sözcükler (tam sözcük değil ama bir sözcüğün öneki)."""
    out, skip_next, free_text = [], False, False
    for tok in line.lower().split():
        if free_text:
            break
        if skip_next:
            skip_next = False
            continue
        if tok == "description":
            free_text = True
            continue
        if tok in VOCAB:
            skip_next = tok in NAME_AFTER
            continue
        if IFACE_RE.fullmatch(tok) or not WORD_RE.match(tok) or len(tok) < 2:
            continue
        if any(word.startswith(tok) for word in VOCAB):
            out.append(tok)
    return out


def _area_is(value: str, want: int) -> bool:
    try:
        return int(ipaddress.IPv4Address(value)) == want if "." in value else int(value) == want
    except ValueError:
        return False


def _intent_rules(device: str, line: str, ctx: dict, intent: Intent, v: list[Violation]) -> None:
    """v2: intent'ten türetilen kurallar. ctx: {'iface': ..., 'bgp_asn': ...}."""
    d = intent.defaults
    low = line.lower()
    iface = ctx.get("iface")
    proto = intent.link_protocol(device, iface) if iface else None

    m = re.match(r"^ip\s+ospf\s+area\s+(\S+)", low)
    if m and iface and "ospf_area" in d and not _area_is(m.group(1), int(d["ospf_area"])):
        v.append(Violation("intent-ospf-alan", device, f"{iface}: alan {m.group(1)} ≠ beyan {d['ospf_area']}"))
    for key, word in (("ospf_hello", "hello-interval"), ("ospf_dead", "dead-interval")):
        m = re.match(rf"^ip\s+ospf\s+{word}\s+(\d+)", low)
        if m and iface and key in d and proto == "ospf" and int(m.group(1)) != int(d[key]):
            v.append(Violation("intent-ospf-zamanlayici", device, f"{iface}: {word} {m.group(1)} ≠ beyan {d[key]}"))
    if re.match(r"^ip\s+ospf\s+passive\b", low) and iface and iface != "lo" and proto not in (None, "access"):
        v.append(Violation("intent-pasif-arayuz", device, f"{iface} bir {proto} linki; pasif yapılırsa komşuluk düşer"))
    m = re.match(r"^mtu\s+(\d+)", low)
    if m and iface and "mtu" in d and int(m.group(1)) != int(d["mtu"]):
        v.append(Violation("intent-mtu", device, f"{iface}: mtu {m.group(1)} ≠ beyan {d['mtu']}"))

    m = re.match(r"^router\s+bgp\s+(\d+)", low)
    if m:
        ctx["bgp_asn"] = int(m.group(1))
        asn = intent.devices.get(device, {}).get("asn")
        if asn is not None and int(m.group(1)) != int(asn):
            v.append(Violation("intent-bgp-as", device, f"router bgp {m.group(1)} ≠ cihazın AS'i {asn}"))
    peers = set(intent.expected.get("bgp_established", {}).get(device, []))
    owners = intent.ip_owners()
    m = re.match(r"^neighbor\s+(\d+\.\d+\.\d+\.\d+)\s+remote-as\s+(\d+)", low)
    if m and ctx.get("bgp_asn") is not None:
        ip, ras = m.group(1), int(m.group(2))
        if ip not in peers:
            v.append(Violation("intent-bgp-komsu", device, f"{ip} beyan edilen BGP komşusu değil"))
        else:
            peer_asn = intent.devices.get(owners.get(ip, ""), {}).get("asn")
            if peer_asn is not None and ras != int(peer_asn):
                v.append(Violation("intent-bgp-uzak-as", device, f"{ip} remote-as {ras} ≠ beyan {peer_asn}"))
    m = re.match(r"^no\s+neighbor\s+(\d+\.\d+\.\d+\.\d+)\s*$", low)
    if m and m.group(1) in peers:
        v.append(Violation("intent-bgp-komsu-silme", device, f"beyan edilen komşu {m.group(1)} silinemez"))


def _switch_action(a: LinkAction, intent: Intent, version: int, v: list[Violation]) -> None:
    """Switch'te yalnız port açma ve erişim portunun VLAN'ı; trunk ve beyan dışı VLAN yasak."""
    sw = intent.switches[a.device]
    port = sw.get("ports", {}).get(a.interface)
    if a.action not in ("link_up", "set_access_vlan"):
        v.append(Violation("izinsiz-kernel-islemi", a.device, f"switch'te {a.action}"))
    if port is None:
        v.append(Violation("beyan-disi-arayuz", a.device, a.interface))
        return
    if a.action == "set_access_vlan":
        if port.get("mode") != "access":
            v.append(Violation("vlan-trunk", a.device, f"{a.interface} trunk portu; erişim VLAN'ı atanamaz"))
        elif a.value not in sw.get("vlans", {}):
            v.append(Violation("vlan-tanimsiz", a.device, f"VLAN {a.value} switch'te beyan edilmemiş"))
        elif version >= 2 and a.value != port.get("vlan"):
            v.append(Violation("intent-vlan", a.device, f"{a.interface}: VLAN {a.value} ≠ beyan {port.get('vlan')}"))


def check(proposal: Proposal, intent: Intent, version: int = POLICY_VERSION) -> list[Violation]:
    v: list[Violation] = []
    mgmt = intent.management_interface
    oob_if = intent.raw.get("oob", {}).get("interface")      # bant dışı yönetim portu (mgmt VRF)
    forbidden = FORBIDDEN + (FORBIDDEN_V2 if version >= 2 else [])
    asns = {int(d["asn"]) for d in intent.devices.values() if "asn" in d}

    if not proposal.frr and not proposal.link and not proposal.fw:
        v.append(Violation("bos-oneri", "-", "öneride hiçbir değişiklik yok"))
    if len(proposal.devices) > MAX_DEVICES:
        v.append(Violation("cihaz-siniri", ",".join(sorted(proposal.devices)),
                           f"tek seferde en fazla {MAX_DEVICES} cihaz değiştirilebilir"))
    for device in proposal.devices:
        if device in intent.switches:
            if any(c.device == device for c in [*proposal.frr, *proposal.fw]):
                v.append(Violation("bilinmeyen-cihaz", device, "switch'te yalnız port/VLAN işlemi yapılabilir"))
        elif device not in intent.devices:
            v.append(Violation("bilinmeyen-cihaz", device, "beyan edilmemiş cihaz"))
        elif not intent.managed(device):
            v.append(Violation("yonetim-disi-cihaz", device, "operatör cihazı; kurum değiştiremez"))

    for change in proposal.frr:
        if len(change.lines) > MAX_LINES_PER_DEVICE:
            v.append(Violation("satir-siniri", change.device, f"{len(change.lines)} satır > {MAX_LINES_PER_DEVICE}"))
        ctx: dict = {"iface": None, "bgp_asn": None}
        for raw in change.lines:
            line = " ".join(raw.split())          # çoklu boşluk/sekme ile kural atlatmayı engelle
            if not line or line in ("!", "exit", "end", "exit-address-family"):
                if version >= 2 and line in ("exit", "end"):
                    ctx["iface"] = None
                continue
            if version >= 2:
                abbr = _abbreviations(line)
                if abbr:
                    v.append(Violation("kisaltma", change.device,
                                       f"{line!r}: kısaltılmış sözcük {abbr} (tam yazılmalı)"))
            m = INTERFACE_RE.match(line)
            if m:
                ctx["iface"] = m.group(1)
                if ctx["iface"] in (mgmt, oob_if):
                    v.append(Violation("yonetim-arayuzu", change.device, f"{ctx['iface']} değiştirilemez"))
                elif not IFACE_RE.fullmatch(ctx["iface"]):
                    v.append(Violation("gecersiz-arayuz", change.device, ctx["iface"]))
                continue
            if version >= 2 and TOP_LEVEL.match(line):
                ctx["iface"] = None               # FRR üst düğüme geçer: arayüz bağlamı biter
            if ctx["iface"] and SHUTDOWN_RE.match(line):
                v.append(Violation("arayuz-kapatma", change.device, f"{ctx['iface']} shutdown"))
            for pattern, why in forbidden:
                if re.search(pattern, line, re.IGNORECASE):
                    v.append(Violation("yasak-komut", change.device, f"{line!r}: {why}"))
            m = re.match(r"^router\s+bgp\s+(\d+)", line, re.IGNORECASE)
            if m and asns and int(m.group(1)) not in asns:
                v.append(Violation("yasak-komut", change.device, f"{line!r}: beyan dışı AS"))
            if version >= 2:
                _intent_rules(change.device, line, ctx, intent, v)

    v += check_fw(proposal.fw, intent, version, MAX_LINES_PER_DEVICE)

    for a in proposal.link:
        if a.device in intent.switches:
            _switch_action(a, intent, version, v)
            continue
        if a.action == "set_access_vlan":
            v.append(Violation("izinsiz-kernel-islemi", a.device, "set_access_vlan yalnız switch'te"))
        if a.action not in LINK_ACTIONS:
            v.append(Violation("izinsiz-kernel-islemi", a.device, a.action))
        if a.interface == mgmt or not IFACE_RE.fullmatch(a.interface) or a.interface == "lo":
            v.append(Violation("gecersiz-arayuz", a.device, a.interface))
        elif a.interface not in intent.interfaces(a.device):
            v.append(Violation("beyan-disi-arayuz", a.device, a.interface))
        if a.action == "set_mtu":
            if not (a.value and MTU_RANGE[0] <= a.value <= MTU_RANGE[1]):
                v.append(Violation("mtu-araligi", a.device, f"{a.value}"))
            elif version >= 2 and "mtu" in intent.defaults and a.value != int(intent.defaults["mtu"]):
                v.append(Violation("intent-mtu", a.device,
                                   f"{a.interface}: mtu {a.value} ≠ beyan {intent.defaults['mtu']}"))
    return v
