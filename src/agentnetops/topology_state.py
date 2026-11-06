"""Topolojinin anlık durumu: düğümler, linkler, varsayılan rota next-hop'ları, gözlenen yollar.

Exporter her turda bir `Observation` doldurur; `build()` bunu görüntüleyicinin ve panoların kullandığı
tek bir JSON yapısına çevirir (state/topology.json). `build()` saf fonksiyondur: testlerde ağ olmadan denenir.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .intent import Intent, Link

UP, DEGRADED, DOWN, UNKNOWN = "up", "degraded", "down", "unknown"


@dataclass
class Observation:
    if_up: dict[str, dict[str, bool]] = field(default_factory=dict)         # cihaz → arayüz → çalışıyor mu
    ospf_full_ips: dict[str, set[str]] = field(default_factory=dict)        # cihaz → Full komşuların arayüz IP'leri
    bgp_up: dict[str, set[str]] = field(default_factory=dict)               # cihaz → Established komşu IP'leri
    default_nh: dict[str, list[str]] = field(default_factory=dict)          # cihaz → varsayılan rota next-hop cihazları
    route_counts: dict[str, dict[str, int]] = field(default_factory=dict)   # cihaz → protokol → FIB rota sayısı
    paths: dict[str, list[str]] = field(default_factory=dict)               # "kaynak→hedef" → gözlenen yol
    probes: dict[str, float] = field(default_factory=dict)                  # "kaynak→hedef" → kayıp oranı
    collected_at: float = 0.0


def key(source: str, target: str) -> str:
    return f"{source}→{target}"


def link_id(link: Link) -> str:
    return f"{link.a.node}:{link.a.interface}—{link.b.node}:{link.b.interface}"


def link_state(intent: Intent, link: Link, obs: Observation) -> tuple[str, str]:
    """(durum, gerekçe). Kapalı arayüz > komşuluk yok > sağlam sırasıyla değerlendirilir."""
    routers = [ep for ep in (link.a, link.b) if ep.node in intent.devices]
    known = False
    for ep in routers:
        up = obs.if_up.get(ep.node, {}).get(ep.interface)
        if up is False:
            return DOWN, f"{ep.node}:{ep.interface} kapalı"
        known = known or up is not None
    if not known:
        return UNKNOWN, "veri yok"
    if link.protocol == "transport":            # operatör hattı: üstündeki IPsec tüneli ve OSPF komşuluğu
        for t in intent.links:
            if t.tunnel and {t.a.node, t.b.node} == {link.a.node, link.b.node} and \
                    {t.tunnel["a_underlay"], t.tunnel["b_underlay"]} == {link.a.interface, link.b.interface}:
                st, why = link_state(intent, t, obs)
                return (st, f"IPsec {t.a.interface}: {why}") if st != UP else (UP, f"IPsec {t.a.interface} + OSPF")
        return UP, "taşıma hattı"
    if link.protocol == "l3vpn":                # CE–PE: PE tarafı VRF'te, CE'nin gördüğü oturum esas
        ce = link.a if intent.managed(link.a.node) else link.b
        pe = link.other(ce.node)
        return (UP, "PE–CE BGP kurulu") if pe.ip in obs.bgp_up.get(ce.node, set()) else \
            (DEGRADED, "PE–CE BGP oturumu kurulu değil")
    if link.protocol == "mpls":
        return UP, "operatör MPLS çekirdeği (IS-IS + LDP)"
    if link.protocol == "ospf":
        a_sees = link.b.ip in obs.ospf_full_ips.get(link.a.node, set())
        b_sees = link.a.ip in obs.ospf_full_ips.get(link.b.node, set())
        return (UP, "OSPF Full") if a_sees and b_sees else (DEGRADED, "OSPF komşuluğu kurulu değil")
    if link.protocol in ("ebgp", "ibgp"):
        sides = []
        if link.a.node in intent.devices:
            sides.append(link.b.ip in obs.bgp_up.get(link.a.node, set()))
        if link.b.node in intent.devices:
            sides.append(link.a.ip in obs.bgp_up.get(link.b.node, set()))
        return (UP, "BGP kurulu") if sides and all(sides) else (DEGRADED, "BGP oturumu kurulu değil")
    return UP, "erişim linki"


def load_layout(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) if path.is_file() else {"nodes": {}, "groups": []}


def build(intent: Intent, obs: Observation, layout: dict) -> dict:
    exp = intent.expected
    links = []
    worst: dict[str, int] = {}
    rank = {UP: 0, UNKNOWN: 1, DEGRADED: 2, DOWN: 3}
    for link in intent.links:
        st, why = link_state(intent, link, obs)
        links.append({"id": link_id(link), "a": link.a.node, "b": link.b.node, "a_if": link.a.interface,
                      "b_if": link.b.interface, "a_ip": link.a.ip, "b_ip": link.b.ip, "subnet": link.subnet,
                      "protocol": link.protocol, "state": st, "reason": why})
        for n in (link.a.node, link.b.node):
            worst[n] = max(worst.get(n, 0), rank[st])

    paths = []
    for p in exp.get("paths", []):
        observed = obs.paths.get(key(p["source"], p["target"]))
        paths.append({"source": p["source"], "target": p["target"], "expected": p["via"], "observed": observed,
                      "ok": None if observed is None else observed == p["via"]})
    probes = [{"source": r["source"], "target": r["target"], "loss": obs.probes.get(key(r["source"], r["target"]))}
              for r in exp.get("reachability", [])]
    nh_expected = exp.get("default_nexthops", {})
    nh_ok = {d: sorted(obs.default_nh.get(d, [])) == sorted(v) for d, v in nh_expected.items()
             if d in obs.default_nh}

    nodes = []
    pos = layout.get("nodes", {})
    for name in intent.nodes:
        kind = "router" if name in intent.devices else "host"
        state = {0: UP, 1: UNKNOWN, 2: DEGRADED, 3: DOWN}[worst.get(name, 1)]
        notes = []
        if kind == "router" and nh_ok.get(name) is False:
            state = DEGRADED if state == UP else state
            notes.append(f"varsayılan rota {obs.default_nh.get(name)} (beklenen {nh_expected[name]})")
        if kind == "host":
            losses = [p["loss"] for p in probes if p["source"] == name and p["loss"] is not None]
            if losses and min(losses) >= 1.0:
                state = DOWN
                notes.append("tüm erişim testleri başarısız")
            elif losses and max(losses) > 0:
                state = DEGRADED if state == UP else state
                notes.append(f"paket kaybı %{round(max(losses) * 100)}")
        info = intent.devices.get(name) or intent.hosts.get(name) or {}
        x, y = pos.get(name, [None, None])
        nodes.append({"id": name, "kind": kind, "asn": info.get("asn"), "role": info.get("role"),
                      "loopback": info.get("loopback") or info.get("address"), "x": x, "y": y, "state": state,
                      "notes": notes, "default_nh": obs.default_nh.get(name),
                      "routes": obs.route_counts.get(name, {})})

    summary = {
        "links_up": sum(1 for lk in links if lk["state"] == UP), "links_total": len(links),
        "paths_ok": sum(1 for p in paths if p["ok"]), "paths_total": len(paths),
        "probes_ok": sum(1 for p in probes if p["loss"] == 0), "probes_total": len(probes),
        "healthy": all(lk["state"] == UP for lk in links) and all(p["ok"] for p in paths)
        and all(p["loss"] == 0 for p in probes) and all(nh_ok.values()),
    }
    return {"ts": obs.collected_at or time.time(), "lab": intent.lab, "nodes": nodes, "links": links,
            "paths": paths, "probes": probes, "default_nh_expected": nh_expected, "summary": summary,
            "layout": {k: v for k, v in layout.items() if k != "nodes"}}


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".topology-")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.chmod(tmp, 0o664)
    os.replace(tmp, path)
