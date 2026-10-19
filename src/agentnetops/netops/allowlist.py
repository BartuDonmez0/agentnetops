"""Komut izin listesi (güvenlik katmanı 2).

show_command serbest metin almaz: model bir komut ANAHTARI ve tipli parametreler seçer,
komut metnini bu modül üretir. Listede olmayan anahtar, geçersiz cihaz/arayüz/IP reddedilir.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass

IFACE_RE = re.compile(r"^(eth([1-9]|[1-9][0-9])|lo)$")   # eth0 (yönetim) bilerek dışarıda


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


def _prefix(value: str) -> str:
    try:
        return str(ipaddress.IPv4Network(value, strict=False))
    except ValueError as exc:
        raise NotAllowed(f"geçersiz önek: {value!r}") from exc


@dataclass(frozen=True)
class ShowSpec:
    template: str                     # vtysh komutu, {param} yer tutuculu
    params: dict[str, Callable[[str], str]]
    kind: str = "vtysh"               # "vtysh" | "linux"
    description: str = ""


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
    if spec.kind == "linux":
        return "linux", text.split()
    return "vtysh", [text]


def catalog() -> list[dict]:
    """Araç açıklamasına eklenen izinli komut listesi."""
    return [{"key": k, "params": sorted(s.params), "description": s.description}
            for k, s in SHOW_COMMANDS.items()]
