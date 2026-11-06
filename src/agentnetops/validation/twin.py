"""Dijital ikiz (güvenlik katmanı 3).

Akış: canlı ağın anlık görüntüsü → ikiz topoloji (ayrı lab adı + ayrı yönetim alt ağı) →
kernel durumunu (link/MTU/netem) yeniden oynat → yakınsamayı bekle → öneriyi uygula →
intent testleri → ikizi yık. LLM kullanılmaz; sonuç yalnız test çıktılarına bağlıdır.
"""

from __future__ import annotations

import copy
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..intent import Intent
from ..netops import state as netstate
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner, RunnerError
from .checks import CheckResult, wait_healthy, wait_stable_healthy

TWIN_SUFFIX = "-twin"
TWIN_MGMT = {"network": "clab-agentnetops-twin", "ipv4-subnet": "172.20.30.0/24"}


@dataclass
class TwinReport:
    ok: bool
    baseline: list[CheckResult] = field(default_factory=list)
    after: list[CheckResult] = field(default_factory=list)
    duration_s: float = 0.0
    note: str = ""

    def failures(self) -> list[str]:
        out = [f"{r.name}: {r.detail}" for r in self.after if not r.ok]
        return out or ([self.note] if not self.ok and self.note else out)


def _absolute_bind(bind: str, base: Path) -> str:
    src, rest = bind.split(":", 1)
    return f"{src if src.startswith('/') else (base / src).resolve()}:{rest}"


def build_topology(live_topology: Path, snapshot: dict[str, netstate.DeviceState], workdir: Path) -> Path:
    topo = yaml.safe_load(live_topology.read_text())
    twin = copy.deepcopy(topo)
    twin["name"] = topo["name"] + TWIN_SUFFIX
    twin["mgmt"] = dict(TWIN_MGMT)
    shutil.copy(live_topology.parent / "configs" / "vtysh.conf", workdir / "vtysh.conf")
    for node, spec in twin["topology"]["nodes"].items():
        if node in snapshot:
            (workdir / node).mkdir(exist_ok=True)
            (workdir / node / "frr.conf").write_text(snapshot[node].running_config)
            keep = [_absolute_bind(b, live_topology.parent) for b in spec.get("binds", [])
                    if not b.split(":")[1].startswith(("/etc/frr/", "/etc/nftables.nft"))]
            # cihazın kendi daemon listesi (ör. operatör MPLS düğümü: isisd + ldpd, ospfd yok)
            daemons = next((b for b in spec.get("binds", []) if b.split(":")[1] == "/etc/frr/daemons"),
                           "configs/daemons:/etc/frr/daemons:ro")
            spec["binds"] = [f"{node}/frr.conf:/etc/frr/frr.conf", _absolute_bind(daemons, live_topology.parent),
                             "vtysh.conf:/etc/frr/vtysh.conf", *keep]
            if snapshot[node].firewall:   # canlıdaki (belki arızalı) kurallar, depodaki değil
                (workdir / node / "nftables.nft").write_text("flush ruleset\n" + snapshot[node].firewall)
                spec["binds"].append(f"{node}/nftables.nft:/etc/nftables.nft")
        elif spec.get("binds"):     # uç sistem servis dosyaları vb.: ikiz geçici klasörde kurulur, yol mutlak olmalı
            spec["binds"] = [_absolute_bind(b, live_topology.parent) for b in spec["binds"]]
    path = workdir / "twin.clab.yml"
    path.write_text(yaml.safe_dump(twin, sort_keys=False, allow_unicode=True))
    return path


def _clab(*args: str) -> None:
    subprocess.run(["containerlab", *args], check=True, capture_output=True, text=True, timeout=300)


def validate(proposal: Proposal, intent: Intent, live_topology: Path,
             snapshot: dict[str, netstate.DeviceState], converge_timeout_s: int = 60) -> TwinReport:
    start = time.monotonic()
    workdir = Path(tempfile.mkdtemp(prefix="agentnetops-twin-"))
    topo_path = build_topology(live_topology, snapshot, workdir)
    runner = DockerRunner(lab=intent.lab + TWIN_SUFFIX)
    try:
        _clab("deploy", "-t", str(topo_path), "--reconfigure")
        # Canlı ağdaki kernel arızalarını ikize taşı (FRR config'i zaten görüntüden geldi)
        for device_state in snapshot.values():
            for link in device_state.links.values():
                runner.netns(device_state.device, ["ip", "link", "set", link.name, "mtu", str(link.mtu)])
                if not link.up:
                    runner.netns(device_state.device, ["ip", "link", "set", link.name, "down"])
                if link.qdisc:
                    runner.netns(device_state.device,
                                 ["tc", "qdisc", "add", "dev", link.name, "root", *link.qdisc.split()])
        # Önce arızalı hâlin ikizde de görüldüğünü kaydet (ikizin canlı ağı yansıttığının kanıtı)
        _, baseline = wait_healthy(runner, intent, timeout_s=min(20, converge_timeout_s))
        try:
            netstate.apply(runner, proposal)
        except RunnerError as exc:   # FRR komutu reddetti: öneri geçersiz
            return TwinReport(False, baseline, [], time.monotonic() - start, f"uygulama hatası: {exc}")
        ok, after = wait_stable_healthy(runner, intent, timeout_s=converge_timeout_s)
        note = ""
        if all(r.ok for r in baseline):
            note = "Uyarı: ikiz değişiklikten önce de sağlıklıydı; arıza ikize taşınamamış olabilir."
        return TwinReport(ok, baseline, after, time.monotonic() - start, note)
    finally:
        subprocess.run(["containerlab", "destroy", "-t", str(topo_path), "--cleanup"],
                       capture_output=True, timeout=300)
        shutil.rmtree(workdir, ignore_errors=True)
