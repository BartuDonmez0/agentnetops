"""Ağ sağlık testleri: intent.yaml'daki 'expected' bölümünü canlı ağa veya dijital ikize uygular.
Hem doğrulama (ikizde) hem uygulama sonrası kontrol (canlı ağda) aynı fonksiyonu kullanır."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

from ..intent import Intent
from ..netops.runner import DockerRunner, RunnerError


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


def _ospf_full(runner: DockerRunner, device: str) -> int:
    data = json.loads(runner.vtysh(device, "show ip ospf neighbor json") or "{}")
    count = 0
    for entries in data.get("neighbors", {}).values():
        for n in entries:
            state = n.get("nbrState") or n.get("state", "")
            if state.startswith("Full"):
                count += 1
    return count


def _bgp_established(runner: DockerRunner, device: str) -> set[str]:
    data = json.loads(runner.vtysh(device, "show bgp ipv4 unicast summary json") or "{}")
    peers = data.get("peers", {})
    return {ip for ip, p in peers.items() if p.get("state") == "Established"}


def _has_default(runner: DockerRunner, device: str) -> bool:
    data = json.loads(runner.vtysh(device, "show ip route 0.0.0.0/0 json") or "{}")
    return bool(data.get("0.0.0.0/0"))


_LOSS_RE = re.compile(r"(\d+(?:\.\d+)?)% packet loss")


def _ping(runner: DockerRunner, source: str, target: str, count: int = 5) -> float:
    """Kayıp oranı (0..1). Ping yapılamazsa 1.0."""
    out = runner.exec(source, ["ping", "-c", str(count), "-i", "0.2", "-W", "1", target], check=False)
    m = _LOSS_RE.search(out)
    return float(m.group(1)) / 100 if m else 1.0


def run_checks(runner: DockerRunner, intent: Intent, loss_threshold: float = 0.0) -> list[CheckResult]:
    exp = intent.expected
    results: list[CheckResult] = []
    for device, want in exp.get("ospf_full_neighbors", {}).items():
        try:
            got = _ospf_full(runner, device)
            results.append(CheckResult(f"ospf:{device}", got >= want, f"Full {got}/{want}"))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"ospf:{device}", False, str(exc)))
    for device, peers in exp.get("bgp_established", {}).items():
        try:
            got = _bgp_established(runner, device)
            missing = sorted(set(peers) - got)
            results.append(CheckResult(f"bgp:{device}", not missing, f"eksik: {missing}" if missing else "tamam"))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"bgp:{device}", False, str(exc)))
    for device in exp.get("default_route_on", []):
        try:
            results.append(CheckResult(f"default:{device}", _has_default(runner, device)))
        except (RunnerError, json.JSONDecodeError) as exc:
            results.append(CheckResult(f"default:{device}", False, str(exc)))
    for r in exp.get("reachability", []):
        loss = _ping(runner, r["source"], r["target"])
        results.append(CheckResult(f"reach:{r['source']}->{r['target']}", loss <= loss_threshold,
                                   f"kayıp %{loss * 100:.0f}"))
    return results


def wait_healthy(runner: DockerRunner, intent: Intent, timeout_s: int, interval_s: float = 3.0
                 ) -> tuple[bool, list[CheckResult]]:
    """Yakınsama zaman alır: testler zaman aşımına kadar tekrarlanır, son sonuç döner."""
    deadline = time.monotonic() + timeout_s
    results: list[CheckResult] = []
    while time.monotonic() < deadline:
        results = run_checks(runner, intent)
        if all(r.ok for r in results):
            return True, results
        time.sleep(interval_s)
    return False, results
