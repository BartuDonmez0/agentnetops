"""Komut izin listesi (güvenlik katmanı 2).

show_command serbest metin almaz: model bir komut ANAHTARI ve tipli parametreler seçer,
komut metnini bu modül üretir. Listede olmayan anahtar, geçersiz cihaz/arayüz/IP reddedilir.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass

# eth0 (yönetim) bilerek dışarıda; eth4.10 gibi VLAN alt arayüzleri (802.1Q, 1–4094) kabul edilir
# ipsecN: route-based IPsec tünel (XFRM) arayüzü
IFACE_RE = re.compile(r"^(eth([1-9]|[1-9][0-9])(\.([1-9][0-9]{0,2}|[1-3][0-9]{3}|40[0-8][0-9]|409[0-4]))?"
                      r"|ipsec[1-9][0-9]{0,2}|lo)$")


class NotAllowed(ValueError):
    pass


def _iface(value: str) -> str:
    if not isinstance(value, str) or not IFACE_RE.fullmatch(value):
        raise NotAllowed(f"geçersiz arayüz: {value!r}")
    return value


def _ipv4(value: str) -> str:
    try:
        return str(ipaddress.IPv4Address(value))
    except (ipaddress.AddressValueError, ValueError) as exc:
        raise NotAllowed(f"geçersiz IPv4 adresi: {value!r}") from exc


def _ipv6(value: str) -> str:
    try:
        return str(ipaddress.IPv6Address(value))
    except (ipaddress.AddressValueError, ValueError) as exc:
        raise NotAllowed(f"geçersiz IPv6 adresi: {value!r}") from exc


def _prefix6(value: str) -> str:
    try:
        return str(ipaddress.IPv6Network(value, strict=False))
    except ValueError as exc:
        raise NotAllowed(f"geçersiz IPv6 öneki: {value!r}") from exc


def _prefix(value: str) -> str:
    try:
        return str(ipaddress.IPv4Network(value, strict=False))
    except ValueError as exc:
        raise NotAllowed(f"geçersiz önek: {value!r}") from exc


@dataclass(frozen=True)
class ShowSpec:
    template: str                     # vtysh komutu, {param} yer tutuculu
    params: dict[str, Callable[[str], str]]
    kind: str = "vtysh"               # "vtysh" | "linux" (cihazın ağ ad alanında) | "exec" (cihazın içindeki araç)
    description: str = ""
    target: str = "router"            # "router" | "switch" (L2 cihaz: köprü, 802.1X)


# Anahtar → komut. JSON çıktısı olanlar tercih edilir (kırpma ve ayrıştırma kolay).
SHOW_COMMANDS: dict[str, ShowSpec] = {
    "interfaces":           ShowSpec("show interface brief", {}, description="Arayüzlerin durum özeti"),
    "interface_detail":     ShowSpec("show interface {interface}", {"interface": _iface},
                                     description="Tek arayüz: durum, MTU, sayaçlar"),
    "ip_route":             ShowSpec("show ip route", {}, description="Yönlendirme tablosu"),
    "ip_route_prefix":      ShowSpec("show ip route {prefix}", {"prefix": _prefix}),
    "ospf_neighbors":       ShowSpec("show ip ospf neighbor", {}, description="OSPF komşuları ve durumları"),
    "ospf_interface":       ShowSpec("show ip ospf interface {interface}", {"interface": _iface},
                                     description="OSPF alanı, zamanlayıcılar, MTU, ağ tipi"),
    "ospf_database":        ShowSpec("show ip ospf database", {}),
    "bgp_summary":          ShowSpec("show bgp ipv4 unicast summary", {}, description="BGP oturumları"),
    "bgp_neighbor":         ShowSpec("show bgp neighbor {peer}", {"peer": _ipv4},
                                     description="Tek BGP komşusu: durum, son hata"),
    "bgp_advertised":       ShowSpec("show bgp ipv4 unicast neighbors {peer} advertised-routes",
                                     {"peer": _ipv4}, description="Komşuya duyurulan önekler"),
    "bgp_received":         ShowSpec("show bgp ipv4 unicast neighbors {peer} routes", {"peer": _ipv4}),
    "prefix_lists":         ShowSpec("show ip prefix-list", {}),
    "route_maps":           ShowSpec("show route-map", {}),
    # Kernel durumu: FRR'nin görmediği MTU, netem gibi arızalar için gerekli
    "link_stats":           ShowSpec("ip -s link show dev {interface}", {"interface": _iface}, kind="linux",
                                     description="Kernel arayüz durumu, MTU, hata/düşme sayaçları"),
    "qdisc":                ShowSpec("tc qdisc show dev {interface}", {"interface": _iface}, kind="linux",
                                     description="Trafik denetimi (netem kayıp/gecikme)"),
    "firewall_rules":       ShowSpec("nft -a list ruleset", {}, kind="linux",
                                     description="Firewall kuralları ve sayaçları (yalnız firewall cihazlarında)"),
    "firewall_forward":     ShowSpec("nft -a list chain inet filter forward", {}, kind="linux",
                                     description="Geçiş zinciri: izin/ret kuralları, drop sayacı"),
    "firewall_nat":         ShowSpec("nft -a list table ip nat", {}, kind="linux", description="NAT kuralları"),
    "vlan_interfaces":      ShowSpec("ip -d link show type vlan", {}, kind="linux",
                                     description="802.1Q alt arayüzleri ve VLAN numaraları"),
    "addresses":            ShowSpec("ip -br address show", {}, kind="linux",
                                     description="Arayüz adresleri (HA çiftinde VRRP sanal IP'si hangi cihazda)"),
    # IPv6 (internet kenarı ve DMZ çift yığın)
    "ipv6_route":           ShowSpec("show ipv6 route", {}, description="IPv6 yönlendirme tablosu"),
    "ipv6_route_prefix":    ShowSpec("show ipv6 route {prefix}", {"prefix": _prefix6}),
    "ospf6_neighbors":      ShowSpec("show ipv6 ospf6 neighbor", {}, description="OSPFv3 komşuları"),
    "ospf6_interface":      ShowSpec("show ipv6 ospf6 interface {interface}", {"interface": _iface},
                                     description="OSPFv3 arayüzü: alan, maliyet, zamanlayıcılar"),
    "bgp6_summary":         ShowSpec("show bgp ipv6 unicast summary", {}, description="IPv6 BGP oturumları"),
    "bgp6_neighbor":        ShowSpec("show bgp neighbor {peer}", {"peer": _ipv6}),
    "firewall_nat6":        ShowSpec("nft -a list table ip6 nat", {}, kind="linux", description="IPv6 NAT (WAF DNAT)"),
    # IPsec (şube, ATM ve FKM tünelleri)
    "ipsec_sas":            ShowSpec("swanctl --list-sas", {}, kind="exec",
                                     description="IPsec IKE/ESP SA'ları: kurulu mu, hangi taşıma adresinden"),
    "ipsec_conns":          ShowSpec("swanctl --list-conns", {}, kind="exec", description="Tanımlı IPsec bağlantıları"),
    # Yüksek erişilebilirlik (çevre firewall çifti)
    "ha_sync":              ShowSpec("conntrackd -C /etc/conntrackd/conntrackd.conf -s", {}, kind="exec",
                                     description="Oturum senkronu (conntrackd) istatistikleri"),
    "conntrack_count":      ShowSpec("conntrack -C", {}, kind="exec", description="Çekirdekteki oturum sayısı"),
    # Erişim switch'i (L2): 802.1X ve köprü
    "dot1x_sessions":       ShowSpec("hostapd_cli -p /var/run/hostapd -i {interface} all_sta", {"interface": _iface},
                                     kind="exec", target="switch",
                                     description="802.1X oturumları (doğrulanmış istemciler, EAP yöntemi)"),
    "switch_ports":         ShowSpec("bridge -d link show", {}, kind="exec", target="switch",
                                     description="Köprü portları: durum, kilit (802.1X), öğrenme"),
    "switch_vlans":         ShowSpec("bridge vlan show", {}, kind="exec", target="switch",
                                     description="Port VLAN atamaları (PVID, tagged)"),
    "mac_table":            ShowSpec("bridge fdb show", {}, kind="exec", target="switch",
                                     description="MAC tablosu (802.1X'te yetkili MAC'ler static)"),
}


def render(key: str, params: dict[str, str] | None) -> tuple[str, list[str]]:
    """(kind, argv) döner. kind=vtysh ise argv tek elemanlı komut metnidir."""
    params = dict(params or {})
    spec = SHOW_COMMANDS.get(key)
    if spec is None:
        raise NotAllowed(f"izin listesinde olmayan komut: {key!r}")
    extra = set(params) - set(spec.params)
    if extra:
        raise NotAllowed(f"{key}: beklenmeyen parametre {sorted(extra)}")
    missing = set(spec.params) - set(params)
    if missing:
        raise NotAllowed(f"{key}: eksik parametre {sorted(missing)}")
    clean = {name: check(str(params[name])) for name, check in spec.params.items()}
    text = spec.template.format(**clean)
    if spec.kind in ("linux", "exec"):
        return spec.kind, text.split()
    return "vtysh", [text]


def target(key: str) -> str:
    return SHOW_COMMANDS[key].target


def catalog() -> list[dict]:
    """Araç açıklamasına eklenen izinli komut listesi."""
    return [{"key": k, "params": sorted(s.params), "description": s.description,
             **({"device": "switch"} if s.target == "switch" else {})} for k, s in SHOW_COMMANDS.items()]
