"""lab/banka/intent.yaml okuyucu: cihazlar, linkler ve 'sağlıklı ağ' tanımı."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Endpoint:
    node: str
    interface: str
    ip: str

    @classmethod
    def parse(cls, ref: str, ip: str) -> Endpoint:
        node, interface = ref.split(":", 1)
        return cls(node, interface, ip)


@dataclass(frozen=True)
class Link:
    a: Endpoint
    b: Endpoint
    subnet: str
    protocol: str
    cost: int | None = None       # OSPF maliyeti (verilmezse defaults.ospf_cost)
    carrier: str | None = None    # hattı sağlayan operatör (yalnız bilgi)
    via: str | None = None        # araya giren L2 cihaz (switch/AP); fiziksel kablo cabling bölümündedir
    vlan: int | None = None
    tunnel: dict | None = None    # IPsec: {a_underlay, b_underlay, if_id}; fiziksel kablo değildir

    def other(self, node: str) -> Endpoint:
        return self.b if self.a.node == node else self.a


@dataclass
class Intent:
    lab: str
    management_interface: str
    devices: dict[str, dict]
    hosts: dict[str, dict]
    links: list[Link]
    expected: dict = field(default_factory=dict)
    defaults: dict = field(default_factory=dict)   # tüm linklerde ortak beyan: ospf_area, mtu, zamanlayıcılar
    switches: dict[str, dict] = field(default_factory=dict)   # yalnız L2 köprüleyen cihazlar (IP yok)
    cabling: list[dict] = field(default_factory=list)         # L2 kablolar (IP'siz fiziksel bağlantılar)
    firewalls: dict[str, dict] = field(default_factory=dict)  # firewall cihazı → bölge (zone) → arayüzler
    root: Path | None = None                                  # intent.yaml'ın klasörü (lab'a özel dosyalar)
    raw: dict = field(default_factory=dict, repr=False)       # dosyanın tamamı (slo gibi ek bölümler için)

    @classmethod
    def load(cls, path: Path) -> Intent:
        raw = yaml.safe_load(path.read_text())
        links = [
            Link(Endpoint.parse(l["a"], l["a_ip"]), Endpoint.parse(l["b"], l["b_ip"]), l["subnet"], l["protocol"],
                 l.get("cost"), l.get("carrier"), l.get("via"), l.get("vlan"), l.get("tunnel"))
            for l in raw["links"]
        ]
        return cls(raw["lab"], raw["management_interface"], raw["devices"], raw["hosts"], links,
                   raw.get("expected", {}), raw.get("defaults", {}), raw.get("switches", {}),
                   raw.get("cabling", []), raw.get("firewalls", {}), path.parent, raw)

    @property
    def routers(self) -> list[str]:
        return sorted(self.devices)

    @property
    def nodes(self) -> list[str]:
        return sorted([*self.devices, *self.switches, *self.hosts])

    def managed(self, device: str) -> bool:
        """Kurumun yapılandırabildiği cihaz mı (operatör ve internet cihazları managed: false)."""
        return device in self.devices and self.devices[device].get("managed", True)

    def zone_of(self, device: str, interface: str) -> str | None:
        """Firewall arayüzünün bölgesi (firewall değilse ya da bölgesiz arayüzse None)."""
        for zone, ifaces in self.firewalls.get(device, {}).get("zones", {}).items():
            if interface in ifaces:
                return zone
        return None

    def link_protocol(self, node: str, interface: str) -> str | None:
        for link in self.links:
            for ep in (link.a, link.b):
                if ep.node == node and ep.interface == interface:
                    return link.protocol
        return None

    def interfaces(self, node: str) -> list[str]:
        out = []
        for link in self.links:
            for ep in (link.a, link.b):
                if ep.node == node:
                    out.append(ep.interface)
        return sorted(out)

    def ip_owners(self) -> dict[str, str]:
        """IP → düğüm (traceroute sıçramalarını cihaza çevirmek için)."""
        owners = {info["loopback"]: d for d, info in self.devices.items()}
        for link in self.links:
            owners[link.a.ip] = link.a.node
            owners[link.b.ip] = link.b.node
        for host, info in self.hosts.items():
            owners.setdefault(info["address"], host)
        return owners

    def links_of(self, node: str) -> list[Link]:
        return [l for l in self.links if node in (l.a.node, l.b.node)]

    def as_tool_payload(self) -> dict:
        """get_topology aracının döndürdüğü özet (modele giden bağlam)."""
        return {
            "devices": self.devices,
            "hosts": self.hosts,
            "links": [
                {"a": f"{l.a.node}:{l.a.interface} {l.a.ip}", "b": f"{l.b.node}:{l.b.interface} {l.b.ip}",
                 "subnet": l.subnet, "protocol": l.protocol}
                for l in self.links
            ],
            "expected": self.expected,
            "firewalls": {d: f.get("zones", {}) for d, f in self.firewalls.items()},
            **{k: self.raw[k] for k in ("ipv6", "l3vpn", "ha", "oob") if k in self.raw},
        }
