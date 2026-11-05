"""Önerilen değişikliğin tipli modeli.

Tasarım dokümanındaki boşluk: arayüz kapanması, MTU ve netem arızaları FRR konfigürasyonu
değil kernel durumudur; vtysh ile düzeltilemez. Bu yüzden iki tür değişiklik vardır:
  - FrrChange: 'configure terminal' altında uygulanacak satırlar
  - LinkAction: sınırlı bir kernel işlemi kümesi (link_up, set_mtu, clear_qdisc, set_access_vlan)
  - FwChange: firewall cihazında tek nft işlemi (transaction) olarak uygulanan kural komutları
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

LINK_ACTIONS = {"link_up", "set_mtu", "clear_qdisc", "set_access_vlan"}


@dataclass(frozen=True)
class FrrChange:
    device: str
    lines: tuple[str, ...]


@dataclass(frozen=True)
class FwChange:
    device: str
    lines: tuple[str, ...]      # nft komutları, ör. "insert rule inet filter forward iifname \"eth4.20\" ... drop"


@dataclass(frozen=True)
class LinkAction:
    device: str
    interface: str
    action: str
    value: int | None = None


@dataclass
class Proposal:
    summary: str
    frr: list[FrrChange] = field(default_factory=list)
    link: list[LinkAction] = field(default_factory=list)
    rationale: str = ""
    fw: list[FwChange] = field(default_factory=list)

    @property
    def devices(self) -> set[str]:
        return {c.device for c in self.frr} | {a.device for a in self.link} | {c.device for c in self.fw}

    @classmethod
    def from_dict(cls, data: dict) -> Proposal:
        frr = [FrrChange(c["device"], tuple(c.get("lines", []))) for c in data.get("frr_changes", [])]
        link = [LinkAction(a["device"], a["interface"], a["action"], a.get("value"))
                for a in data.get("link_actions", [])]
        fw = [FwChange(c["device"], tuple(c.get("lines", []))) for c in data.get("fw_changes", [])]
        return cls(data.get("summary", ""), frr, link, data.get("rationale", ""), fw)

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "rationale": self.rationale,
            "frr_changes": [{"device": c.device, "lines": list(c.lines)} for c in self.frr],
            "link_actions": [asdict(a) for a in self.link],
            "fw_changes": [{"device": c.device, "lines": list(c.lines)} for c in self.fw],
        }

    def render_diff(self) -> str:
        out = []
        for c in self.frr:
            out.append(f"--- {c.device} (frr)")
            out += [f"+ {line}" for line in c.lines]
        for c in self.fw:
            out.append(f"--- {c.device} (nft)")
            out += [f"+ {line}" for line in c.lines]
        for a in self.link:
            val = f" {a.value}" if a.value is not None else ""
            out.append(f"--- {a.device} (kernel)\n+ {a.action} {a.interface}{val}")
        return "\n".join(out)


# Çözüm ajanının uyması gereken JSON şeması (function calling / response_format için)
PROPOSAL_SCHEMA = {
    "type": "object",
    "required": ["summary", "frr_changes", "link_actions"],
    "properties": {
        "summary": {"type": "string"},
        "rationale": {"type": "string"},
        "frr_changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["device", "lines"],
                "properties": {
                    "device": {"type": "string"},
                    "lines": {"type": "array", "items": {"type": "string"},
                              "description": "configure terminal altındaki satırlar, girinti/çıkış dahil"},
                },
            },
        },
        "link_actions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["device", "interface", "action"],
                "properties": {
                    "device": {"type": "string"},
                    "interface": {"type": "string"},
                    "action": {"type": "string", "enum": sorted(LINK_ACTIONS)},
                    "value": {"type": "integer"},
                },
            },
        },
        "fw_changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["device", "lines"],
                "properties": {
                    "device": {"type": "string"},
                    "lines": {"type": "array", "items": {"type": "string"},
                              "description": "nft komutları (add/insert/delete rule ...), tek işlem olarak uygulanır"},
                },
            },
        },
    },
}
