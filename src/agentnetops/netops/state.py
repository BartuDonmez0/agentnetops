"""Cihaz durumunun anlık görüntüsü, değişiklik uygulama ve geri alma.

Anlık görüntü = FRR running-config + kernel durumu (link up/down, MTU, qdisc).
Dijital ikiz bu görüntüden kurulur; böylece ikiz, arızalı canlı ağı birebir yansıtır.
(Tasarım dokümanındaki 'ikiz topoloji dosyasından üretilir' ifadesi ikizi SAĞLAM hâliyle kurar
ve doğrulamayı anlamsız kılar; bkz. docs/tasarim-notlari.md B1.)
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .changes import LINK_ACTIONS, FwChange, LinkAction, Proposal
from .runner import DockerRunner, RunnerError


@dataclass
class LinkState:
    name: str
    up: bool
    mtu: int
    qdisc: str = ""          # 'netem ...' satırı varsa ham hâli


@dataclass
class DeviceState:
    device: str
    running_config: str
    links: dict[str, LinkState] = field(default_factory=dict)
    firewall: str = ""       # `nft list ruleset` (firewall olmayan cihazda boş)


_HEADER = ("Building configuration...", "Current configuration:")


def clean_config(text: str) -> str:
    """show running-config başlık satırlarını atar: frr-reload ve FRR açılışı bunları komut sanıp reddeder."""
    lines = [ln for ln in text.splitlines() if ln.strip() not in _HEADER]
    while lines and not lines[0].strip():
        lines.pop(0)
    return "\n".join(lines) + "\n"


def capture(runner: DockerRunner, device: str) -> DeviceState:
    config = clean_config(runner.vtysh(device, "show running-config"))
    links: dict[str, LinkState] = {}
    for item in json.loads(runner.netns(device, ["ip", "-j", "link", "show"]) or "[]"):
        name = item.get("ifname", "")
        if not name.startswith("eth") or name == "eth0":
            continue
        links[name] = LinkState(name, "UP" in item.get("flags", []), int(item.get("mtu", 1500)))
    for q in json.loads(runner.netns(device, ["tc", "-j", "qdisc", "show"]) or "[]"):
        dev = q.get("dev")
        if dev in links and q.get("kind") == "netem":
            opts = q.get("options", {})
            loss = opts.get("loss-random", {}).get("loss", 0)
            links[dev].qdisc = f"netem loss {round(float(loss) * 100, 2)}%"
    return DeviceState(device, config, links, capture_firewall(runner, device))


def capture_firewall(runner: DockerRunner, device: str) -> str:
    """Firewall kural kümesi; yalnız bizim tablomuz (inet filter) olan cihazlarda. Firewall olmayan cihazda kural
    kümesinde yalnız Docker'ın gömülü DNS yönlendirmesi (iptables-nft 'xt' ifadeleri) bulunur: bu nft -f ile geri
    yüklenemez ve bizim değildir, anlık görüntüye alınmaz."""
    rc, _, _ = runner.exec_rc(device, ["nft", "list", "table", "inet", "filter"])
    if rc != 0:
        return ""
    rc, out, _ = runner.exec_rc(device, ["nft", "list", "ruleset"])
    return out if rc == 0 else ""


def capture_all(runner: DockerRunner, devices: list[str]) -> dict[str, DeviceState]:
    return {d: capture(runner, d) for d in devices}


def save_snapshot(states: dict[str, DeviceState], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"snapshot-{int(time.time())}.json"
    path.write_text(json.dumps({d: asdict(s) for d, s in states.items()}, indent=2))
    return path


def load_snapshot(path: Path) -> dict[str, DeviceState]:
    raw = json.loads(path.read_text())
    return {d: DeviceState(d, s["running_config"], {n: LinkState(**l) for n, l in s["links"].items()},
                           s.get("firewall", ""))
            for d, s in raw.items()}


# --- uygulama -------------------------------------------------------------------------------

def _apply_link(runner: DockerRunner, a: LinkAction) -> None:
    if a.action not in LINK_ACTIONS:
        raise ValueError(f"izinsiz kernel işlemi: {a.action}")
    if a.action == "link_up":
        runner.netns(a.device, ["ip", "link", "set", a.interface, "up"])
    elif a.action == "set_mtu":
        runner.netns(a.device, ["ip", "link", "set", a.interface, "mtu", str(int(a.value or 1500))])
    elif a.action == "clear_qdisc":
        runner.netns(a.device, ["tc", "qdisc", "del", "dev", a.interface, "root"], check=False)
    elif a.action == "set_access_vlan":
        out = runner.netns(a.device, ["bridge", "-j", "vlan", "show", "dev", a.interface])
        for entry in json.loads(out or "[]"):
            for v in entry.get("vlans", []):
                runner.netns(a.device, ["bridge", "vlan", "del", "dev", a.interface, "vid", str(v["vlan"])])
        runner.netns(a.device, ["bridge", "vlan", "add", "dev", a.interface, "vid", str(int(a.value or 0)),
                                "pvid", "untagged"])


def apply_fw(runner: DockerRunner, change: FwChange) -> None:
    """nft -f ile tek işlem: bir satır hatalıysa hiçbiri uygulanmaz. NAT kuralı değişince eski çeviriler
    conntrack'te kalır ve yeni kural yalnız yeni bağlantılara işler; bu yüzden çeviri tablosu temizlenir."""
    runner.exec_stdin(change.device, ["nft", "-f", "-"], "\n".join(change.lines) + "\n")
    if any(" ip nat " in f" {line} " for line in change.lines):
        runner.netns(change.device, ["conntrack", "-F"], check=False)


def apply(runner: DockerRunner, proposal: Proposal) -> None:
    """Öneriyi uygular. 'write memory' YAPILMAZ: depodaki frr.conf'lar salt okunur bağlanır,
    kalıcılık deney tekrarlanabilirliğini bozar."""
    for change in proposal.frr:
        runner.vtysh(change.device, "configure terminal", *change.lines, "end")
    for fw in proposal.fw:
        apply_fw(runner, fw)
    for action in proposal.link:
        _apply_link(runner, action)


def restore(runner: DockerRunner, state: DeviceState) -> None:
    """Cihazı anlık görüntüdeki hâline döndürür (geri alma ve ikiz kurulumu bunu kullanır)."""
    runner.exec_stdin(state.device, ["sh", "-c", "cat > /tmp/agentnetops-restore.conf"],
                      clean_config(state.running_config))
    rc, _, err = runner.exec_rc(state.device, ["/usr/lib/frr/frr-reload.py", "--reload",
                                                "/tmp/agentnetops-restore.conf"])
    # frr-reload değişiklikleri uyguladıktan sonra 'write' ile frr.conf'a yazmaya çalışır; frr.conf bilinçli
    # olarak salt okunur bağlı olduğundan bu son adım başarısız olur. Yalnız bu hata beklenen kabul edilir.
    if rc != 0 and 'for command "write"' not in err:
        raise RunnerError(f"{state.device}: frr-reload başarısız: {err.strip()[-500:]}")
    if state.firewall:
        runner.exec_stdin(state.device, ["nft", "-f", "-"], "flush ruleset\n" + state.firewall)
        # Eski NAT çevirileri conntrack'te kalırsa geri yüklenen kural yalnız yeni bağlantılara işler
        runner.netns(state.device, ["conntrack", "-F"], check=False)
    for link in state.links.values():
        runner.netns(state.device, ["ip", "link", "set", link.name, "mtu", str(link.mtu)])
        runner.netns(state.device, ["ip", "link", "set", link.name, "up" if link.up else "down"])
        runner.netns(state.device, ["tc", "qdisc", "del", "dev", link.name, "root"], check=False)
        if link.qdisc:
            runner.netns(state.device, ["tc", "qdisc", "add", "dev", link.name, "root", *link.qdisc.split()])


def restore_switches(runner: DockerRunner, intent) -> None:
    """Switch portlarını beyan edilen hâle döndürür (port açık, erişim portu beyan edilen VLAN'da). Anlık görüntü
    yalnız FRR cihazlarını kapsar; VLAN bozan bir değişiklik (ör. yanlış set_access_vlan) ancak böyle geri alınır."""
    for sw, spec in intent.switches.items():
        for port, p in spec.get("ports", {}).items():
            runner.netns(sw, ["ip", "link", "set", port, "up"], check=False)
            if p.get("mode") == "access":
                _apply_link(runner, LinkAction(sw, port, "set_access_vlan", int(p["vlan"])))
