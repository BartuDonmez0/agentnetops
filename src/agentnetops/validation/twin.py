"""Dijital ikiz (güvenlik katmanı 3).

Akış: canlı ağın anlık görüntüsü → ikiz topoloji (ayrı lab adı + ayrı yönetim alt ağı) →
kernel durumunu (link/MTU/netem) yeniden oynat → yakınsamayı bekle → öneriyi uygula →
intent testleri → ikizi yık. LLM kullanılmaz; sonuç yalnız test çıktılarına bağlıdır.

Sıcak ikiz (AGENTNETOPS_TWIN_MODE=warm): ikiz bir kez kurulur ve ayakta kalır; her doğrulamada canlı ağın
anlık görüntüsü (FRR, nft, link/MTU/netem, switch VLAN'ları) ikize paralel geri yüklenir. Kurma/yıkma süresi
(54 düğümde ~80 sn) her doğrulamadan düşer; aynı anda tek doğrulama (dosya kilidi).
"""

from __future__ import annotations

import copy
import fcntl
import os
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


def _warm(proposal: Proposal, intent: Intent, live_topology: Path, snapshot: dict[str, netstate.DeviceState],
          converge_timeout_s: int, *, baseline_timeout_s: int | None = None) -> TwinReport:
    from concurrent.futures import ThreadPoolExecutor
    start = time.monotonic()
    state_dir = Path(os.environ.get("AGENTNETOPS_STATE", "/home/tasarimproje/state"))
    workdir = state_dir / "twin-warm"
    workdir.mkdir(parents=True, exist_ok=True)
    runner = DockerRunner(lab=intent.lab + TWIN_SUFFIX)
    with (workdir / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)             # aynı anda tek doğrulama
        up = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", runner.container(intent.routers[0])],
                            capture_output=True, text=True).stdout.strip() == "true"
        if not up:                                    # ilk kullanım ya da sunucu yeniden başladı: bir kez kur
            topo_path = build_topology(live_topology, snapshot, workdir)
            _clab("deploy", "-t", str(topo_path), "--reconfigure")
        with ThreadPoolExecutor(max_workers=12) as pool:     # canlı anlık görüntü → ikiz
            list(pool.map(lambda st: netstate.restore(runner, st), snapshot.values()))
        netstate.restore_switches(runner, intent)
        baseline_timeout = (baseline_timeout_s if baseline_timeout_s is not None
                            else min(30, converge_timeout_s))
        _, baseline = wait_healthy(runner, intent, timeout_s=baseline_timeout)
        try:
            netstate.apply(runner, proposal)
        except RunnerError as exc:
            return TwinReport(False, baseline, [], time.monotonic() - start, f"uygulama hatası: {exc}")
        ok, after = wait_stable_healthy(runner, intent, timeout_s=converge_timeout_s)
        note = "sıcak ikiz" + ("" if up else " (ilk kurulum)")
        if all(r.ok for r in baseline):
            note += "; uyarı: ikiz değişiklikten önce de sağlıklıydı, arıza ikize taşınamamış olabilir"
        return TwinReport(ok, baseline, after, time.monotonic() - start, note)


def validate(proposal: Proposal, intent: Intent, live_topology: Path,
             snapshot: dict[str, netstate.DeviceState], converge_timeout_s: int = 60, *,
             baseline_timeout_s: int | None = None) -> TwinReport:
    if baseline_timeout_s is not None and (
            isinstance(baseline_timeout_s, bool) or not isinstance(baseline_timeout_s, int) or baseline_timeout_s < 1):
        raise ValueError("baseline_timeout_s pozitif tam sayı olmalı")
    if os.environ.get("AGENTNETOPS_TWIN_MODE", "cold") == "warm":
        return _warm(proposal, intent, live_topology, snapshot, converge_timeout_s,
                     baseline_timeout_s=baseline_timeout_s)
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
        baseline_timeout = (baseline_timeout_s if baseline_timeout_s is not None
                            else min(20, converge_timeout_s))
        _, baseline = wait_healthy(runner, intent, timeout_s=baseline_timeout)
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
