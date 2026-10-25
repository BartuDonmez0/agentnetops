"""lab/intent.yaml okuyucu: cihazlar, linkler ve 'sağlıklı ağ' tanımı."""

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

    @classmethod
    def load(cls, path: Path) -> Intent:
        raw = yaml.safe_load(path.read_text())
        links = [
            Link(Endpoint.parse(l["a"], l["a_ip"]), Endpoint.parse(l["b"], l["b_ip"]), l["subnet"], l["protocol"])
            for l in raw["links"]
        ]
        return cls(raw["lab"], raw["management_interface"], raw["devices"], raw["hosts"], links,
                   raw.get("expected", {}), raw.get("defaults", {}))

    @property
    def routers(self) -> list[str]:
        return sorted(self.devices)

    @property
    def nodes(self) -> list[str]:
        return sorted([*self.devices, *self.hosts])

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
        }
