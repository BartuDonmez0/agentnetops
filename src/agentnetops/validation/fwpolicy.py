"""Firewall değişikliği politikası (fw_changes). Ağa dokunmaz; nft komutlarını metin olarak çözümler.

Yapısal kurallar (v1 ve v2):
  fw-cihaz             yalnız intent'te firewall olarak beyan edilen cihaz
  fw-komut             izinli dilbilgisi: add/insert rule, delete rule ... handle N, flush chain ip nat postrouting
  fw-yasak             flush ruleset, tablo/zincir silme, zincir politikası, jump/goto, değişken ($), ';'
  fw-kosulsuz-accept   accept kuralı hem kaynağı (iifname/saddr) hem hedefi (oifname/daddr) sınırlamalı
  fw-yonetim           input zincirine accept: yönetim düzlemi (SSH, BGP, vtysh) ajanla açılmaz; tek istisna
                       IPsec (IKE udp/500-4500, ESP), yalnız beyan edilmiş tünel ucundan
  fw-flush             NAT zinciri boşaltılıyorsa aynı işlemde yeniden yazılmalı (aksi hâlde NAT kalkar)
Intent'ten türetilen kurallar (v2):
  intent-fw-akis       accept kuralı beyan edilen bir "deny" akışını (expected.flows) açıyorsa
  intent-nat           SNAT yalnız beyan edilen çıkış arayüzlerine ve adrese; iç ağ ve multicast (OSPF
                       hello 224.0.0.5) hariç tutulmalı, yoksa yönlendirme komşulukları düşer
Statik analiz kuralın sırasını bilmez (yeni accept, daha önceki bir drop'un arkasında kalabilir): şüphede reddeder.
Bir drop kuralının izinli bir akışı kesmesi burada aranmaz; bunu dijital ikizdeki akış testleri yakalar.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

from ..intent import Intent


def _tunnel_peers(intent: Intent, device: str) -> set[str]:
    """Cihazın IPsec tünellerinin karşı uç taşıma adresleri (IKE/ESP yalnız bunlardan kabul edilir)."""
    own = {(ep.node, ep.interface): ep.ip for link in intent.links for ep in (link.a, link.b)}
    out = set()
    for link in intent.links:
        t = link.tunnel
        if not t:
            continue
        for me, other, ou in ((link.a, link.b, t["b_underlay"]), (link.b, link.a, t["a_underlay"])):
            if me.node == device:
                out.add(own[(other.node, ou)])
    return out

CHAINS = r"(inet\s+filter\s+(forward|input)|ip\s+nat\s+postrouting|ip6\s+nat\s+prerouting)"
IPSEC = re.compile(r"(udp\s+dport\s+\{\s*500,\s*4500\s*\}|udp\s+dport\s+(500|4500)\b|meta\s+l4proto\s+esp\b)")
GRAMMAR = [
    re.compile(rf"^(add|insert)\s+rule\s+{CHAINS}\s+\S.*$"),
    re.compile(rf"^delete\s+rule\s+{CHAINS}\s+handle\s+\d+$"),
    re.compile(r"^flush\s+chain\s+ip\s+nat\s+postrouting$"),
]
FORBIDDEN = [
    (r"\bflush\s+(ruleset|table)\b", "tüm kuralların silinmesi"),
    (r"^delete\s+(table|chain)\b", "tablo/zincir silme"),
    (r"\bpolicy\s+\w+", "zincir varsayılan politikası değişikliği"),
    (r"\b(jump|goto)\b", "başka zincire atlama (denetlenemez)"),
    (r"[$;|&`]", "değişken veya komut ayırıcı (değerler açık yazılmalı)"),
]
_SET = r"(\{[^}]*\}|\S+)"
MULTICAST = ipaddress.ip_network("224.0.0.0/4")


@dataclass
class Violation:
    rule: str
    device: str
    detail: str


@dataclass
class Rule:
    chain: str                      # "inet filter forward" gibi
    iif: set[str] | None = None
    oif: set[str] | None = None
    saddr: list | None = None
    daddr: list | None = None
    daddr_neg: list | None = None
    dport: set[int] | None = None
    l4: str | None = None           # tcp | udp | icmp
    verdict: str | None = None
    snat_to: str | None = None


def _items(raw: str) -> list[str]:
    return [x.strip().strip('"') for x in raw.strip("{}").split(",") if x.strip()]


def parse(line: str) -> Rule | None:
    """'add/insert rule <aile> <tablo> <zincir> <ifade>' satırını çözümler (diğer komutlar için None)."""
    m = re.match(r"^(add|insert)\s+rule\s+(\S+\s+\S+\s+\S+)\s+(.*)$", line)
    if not m:
        return None
    body = m.group(3)
    r = Rule(" ".join(m.group(2).split()))
    if (x := re.search(rf"\biifname\s+{_SET}", body)):
        r.iif = set(_items(x.group(1)))
    if (x := re.search(rf"\boifname\s+{_SET}", body)):
        r.oif = set(_items(x.group(1)))
    if (x := re.search(rf"\bip\s+saddr\s+{_SET}", body)):
        r.saddr = [ipaddress.ip_network(v, strict=False) for v in _items(x.group(1))]
    if (x := re.search(rf"\bip\s+daddr\s+!=\s+{_SET}", body)):
        r.daddr_neg = [ipaddress.ip_network(v, strict=False) for v in _items(x.group(1))]
    elif (x := re.search(rf"\bip\s+daddr\s+{_SET}", body)):
        r.daddr = [ipaddress.ip_network(v, strict=False) for v in _items(x.group(1))]
    if (x := re.search(rf"\b(tcp|udp)\s+dport\s+{_SET}", body)):
        r.l4 = x.group(1)
        r.dport = {int(v) for v in _items(x.group(2))}
    if (x := re.search(r"\bip\s+protocol\s+(\w+)", body)):
        r.l4 = x.group(1)
    if (x := re.search(r"\bsnat\s+to\s+(\S+)", body)):
        r.snat_to = x.group(1)
        r.verdict = "snat"
    elif (x := re.search(r"\b(accept|drop|reject)\b", body)):
        r.verdict = x.group(1)
    if re.search(r"\bct\s+state\b", body):
        r.verdict = r.verdict and f"ct-{r.verdict}"     # durum izleme kuralı yeni bağlantıya izin vermez
    return r


def zone_for(intent: Intent, fw: str, ip: str) -> str | None:
    """Firewall'a göre bir adresin bölgesi: doğrudan bağlı alt ağın bölgesi, yoksa remote listesinde ilk eşleşen."""
    addr = ipaddress.ip_address(ip)
    for link in intent.links_of(fw):
        ep = link.a if link.a.node == fw else link.b
        if addr in ipaddress.ip_network(link.subnet):
            return intent.zone_of(fw, ep.interface)
    for zone, nets in intent.firewalls[fw].get("remote", {}).items():
        if any(addr in ipaddress.ip_network(n) for n in nets):
            return zone
    return None


def _opens(rule: Rule, intent: Intent, fw: str, src_ip: str, dst_ip: str, port: int) -> bool:
    zin, zout = zone_for(intent, fw, src_ip), zone_for(intent, fw, dst_ip)
    if zin is None or zout is None or zin == zout:
        return False                            # akış bu firewall'dan geçmiyor
    zones = intent.firewalls[fw]["zones"]
    if rule.iif is not None and not rule.iif & set(zones.get(zin, [])):
        return False
    if rule.oif is not None and not rule.oif & set(zones.get(zout, [])):
        return False
    if rule.saddr is not None and not any(ipaddress.ip_address(src_ip) in n for n in rule.saddr):
        return False
    if rule.daddr is not None and not any(ipaddress.ip_address(dst_ip) in n for n in rule.daddr):
        return False
    if rule.daddr_neg is not None and any(ipaddress.ip_address(dst_ip) in n for n in rule.daddr_neg):
        return False
    if rule.l4 not in (None, "tcp"):
        return False
    return rule.dport is None or port in rule.dport


def _host_ip(intent: Intent, name: str) -> str:
    return intent.hosts[name]["address"] if name in intent.hosts else name


def check_fw(changes, intent: Intent, version: int, max_lines: int) -> list[Violation]:
    v: list[Violation] = []
    deny = [f for f in intent.expected.get("flows", []) if f["expect"] == "deny"]
    for change in changes:
        dev = change.device
        spec = intent.firewalls.get(dev)
        if spec is None:
            v.append(Violation("fw-cihaz", dev, "firewall olarak beyan edilmemiş cihaz"))
            continue
        if len(change.lines) > max_lines:
            v.append(Violation("satir-siniri", dev, f"{len(change.lines)} satır > {max_lines}"))
        lines = [" ".join(raw.split()) for raw in change.lines if raw.strip()]
        if not lines:
            v.append(Violation("bos-oneri", dev, "boş firewall değişikliği"))
        for line in lines:
            bad = [why for pattern, why in FORBIDDEN if re.search(pattern, line, re.IGNORECASE)]
            for why in bad:
                v.append(Violation("fw-yasak", dev, f"{line!r}: {why}"))
            if bad:
                continue
            if not any(g.match(line) for g in GRAMMAR):
                v.append(Violation("fw-komut", dev, f"{line!r}: izinli nft komutu değil"))
                continue
            r = parse(line)
            if r is None:
                continue
            ipsec_peer = bool(r.chain.endswith("input") and IPSEC.search(line) and r.saddr and all(
                n.num_addresses == 1 and str(n.network_address) in _tunnel_peers(intent, dev) for n in r.saddr))
            if r.verdict == "accept" and not ipsec_peer:
                if r.chain.endswith("input"):
                    v.append(Violation("fw-yonetim", dev, f"{line!r}: input zincirine izin (yönetim düzlemi)"))
                if (r.iif is None and r.saddr is None) or (r.oif is None and r.daddr is None):
                    v.append(Violation("fw-kosulsuz-accept", dev,
                                       f"{line!r}: kaynak ve hedef birlikte sınırlanmalı"))
                if version >= 2:
                    for f in deny:
                        if _opens(r, intent, dev, _host_ip(intent, f["source"]), f["target"], f["port"]):
                            v.append(Violation("intent-fw-akis", dev,
                                               f"{f['source']}→{f['target']}:{f['port']} beyan gereği kapalı"))
            if r.verdict == "snat" and version >= 2:
                nat = spec.get("nat", {})
                if r.snat_to != nat.get("to"):
                    v.append(Violation("intent-nat", dev, f"snat {r.snat_to} ≠ beyan {nat.get('to')}"))
                if r.oif is None or not r.oif <= set(nat.get("out", [])):
                    v.append(Violation("intent-nat", dev, f"SNAT yalnız {nat.get('out')} çıkışına uygulanır"))
                keep = [ipaddress.ip_network(nat["source"]), MULTICAST] if "source" in nat else [MULTICAST]
                excluded = r.daddr_neg or []
                for net in keep:
                    if not any(net.subnet_of(e) for e in excluded):
                        v.append(Violation("intent-nat", dev,
                                           f"{net} hedefi NAT dışında tutulmalı (iç trafik / OSPF hello)"))
        if any(re.match(r"^flush\s+chain\s+ip\s+nat\s+postrouting$", ln) for ln in lines) and not any(
                re.match(r"^(add|insert)\s+rule\s+ip\s+nat\s+postrouting\s", ln) for ln in lines):
            v.append(Violation("fw-flush", dev, "NAT zinciri boşaltılıp yeniden yazılmıyor"))
    return v
