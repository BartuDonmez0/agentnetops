"""Politika kuralları (güvenlik katmanı 4).

Dijital ikiz testlerinin yakalayamadığı kurumsal sınırları denetler. Her kural saf fonksiyondur:
ağa dokunmaz, aynı girdiye her zaman aynı sonucu verir. İkizden ÖNCE çalışır; ucuz olan önce.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..intent import Intent
from ..netops.allowlist import IFACE_RE
from ..netops.changes import LINK_ACTIONS, Proposal

MAX_DEVICES = 2
MAX_LINES_PER_DEVICE = 20
MTU_RANGE = (1280, 9000)

# Hiçbir koşulda izin verilmeyen satırlar (büyük/küçük harf duyarsız, satır başı)
FORBIDDEN = [
    (r"^no\s+router\s+(ospf|bgp)\b", "yönlendirme sürecinin tamamen silinmesi"),
    (r"^no\s+ip\s+route\s+0\.0\.0\.0/0\b", "varsayılan rotanın silinmesi"),
    (r"^no\s+default-information\s+originate\b", "varsayılan rota dağıtımının kaldırılması"),
    (r"^no\s+neighbor\s+\S+\s+default-originate\b", "sağlayıcının varsayılan rota duyurusunun kaldırılması"),
    (r"^ip\s+route\s+0\.0\.0\.0/0\s+(null0|blackhole|reject)\b", "varsayılan rotanın kara deliğe yönlendirilmesi"),
    (r"^(write|copy|reload|shutdown$)", "kalıcı yazma veya süreç yönetimi"),
    (r"^do\s", "yapılandırma kipinden çalıştırılan komut"),
    (r"^(router\s+(rip|isis|eigrp)|router\s+bgp\s+(?!6500[12]\b))", "beyan dışı protokol/AS"),
    (r"^bgp\s+router-id|^ospf\s+router-id", "router-id değişikliği"),
    (r"^(password|enable\s+password|username)\b", "kimlik bilgisi değişikliği"),
    (r"^no\s+ip\s+address\b", "arayüz adresinin silinmesi"),
    (r"[;|&`$]", "kabuk metakarakteri"),
]

# Bir 'interface X' bloğuna girip içinde 'shutdown' demek de yasak (arayüz kapatma çözüm değildir)
SHUTDOWN_RE = re.compile(r"^\s*shutdown\s*$", re.IGNORECASE)
INTERFACE_RE = re.compile(r"^\s*interface\s+(\S+)", re.IGNORECASE)


@dataclass
class Violation:
    rule: str
    device: str
    detail: str


def check(proposal: Proposal, intent: Intent) -> list[Violation]:
    v: list[Violation] = []
    mgmt = intent.management_interface

    if not proposal.frr and not proposal.link:
        v.append(Violation("bos-oneri", "-", "öneride hiçbir değişiklik yok"))

    if len(proposal.devices) > MAX_DEVICES:
        v.append(Violation("cihaz-siniri", ",".join(sorted(proposal.devices)),
                           f"tek seferde en fazla {MAX_DEVICES} cihaz değiştirilebilir"))

    for device in proposal.devices:
        if device not in intent.devices:
            v.append(Violation("bilinmeyen-cihaz", device, "yalnız yönlendiriciler değiştirilebilir"))

    for change in proposal.frr:
        if len(change.lines) > MAX_LINES_PER_DEVICE:
            v.append(Violation("satir-siniri", change.device, f"{len(change.lines)} satır > {MAX_LINES_PER_DEVICE}"))
        current_iface = None
        for raw in change.lines:
            line = raw.strip()
            if not line or line in ("!", "exit", "end", "exit-address-family"):
                continue
            m = INTERFACE_RE.match(line)
            if m:
                current_iface = m.group(1)
                if current_iface == mgmt:
                    v.append(Violation("yonetim-arayuzu", change.device, f"{mgmt} değiştirilemez"))
                elif not IFACE_RE.fullmatch(current_iface):
                    v.append(Violation("gecersiz-arayuz", change.device, current_iface))
                continue
            if current_iface and SHUTDOWN_RE.match(line):
                v.append(Violation("arayuz-kapatma", change.device, f"{current_iface} shutdown"))
            for pattern, why in FORBIDDEN:
                if re.search(pattern, line, re.IGNORECASE):
                    v.append(Violation("yasak-komut", change.device, f"{line!r}: {why}"))

    for a in proposal.link:
        if a.action not in LINK_ACTIONS:
            v.append(Violation("izinsiz-kernel-islemi", a.device, a.action))
        if a.interface == mgmt or not IFACE_RE.fullmatch(a.interface) or a.interface == "lo":
            v.append(Violation("gecersiz-arayuz", a.device, a.interface))
        elif a.interface not in intent.interfaces(a.device):
            v.append(Violation("beyan-disi-arayuz", a.device, a.interface))
        if a.action == "set_mtu" and not (a.value and MTU_RANGE[0] <= a.value <= MTU_RANGE[1]):
            v.append(Violation("mtu-araligi", a.device, f"{a.value}"))

    return v
