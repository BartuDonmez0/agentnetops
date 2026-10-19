"""intent.yaml, topology.clab.yml ve frr.conf dosyalarının birbiriyle tutarlılığı."""

import ipaddress
import re

import yaml

from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent

LAB = REPO_ROOT / "lab"
INTENT = Intent.load(LAB / "intent.yaml")
TOPO = yaml.safe_load((LAB / "topology.clab.yml").read_text())


def _frr(device):
    return (LAB / "configs" / device / "frr.conf").read_text()


def test_links_match_topology():
    topo_links = {frozenset(l["endpoints"]) for l in TOPO["topology"]["links"]}
    intent_links = {frozenset([f"{l.a.node}:{l.a.interface}", f"{l.b.node}:{l.b.interface}"]) for l in INTENT.links}
    assert topo_links == intent_links


def test_nodes_match_topology():
    assert set(TOPO["topology"]["nodes"]) == set(INTENT.nodes)


def test_link_ips_in_subnet():
    for l in INTENT.links:
        net = ipaddress.ip_network(l.subnet)
        assert ipaddress.ip_address(l.a.ip) in net and ipaddress.ip_address(l.b.ip) in net, l


def test_router_interfaces_configured():
    for l in INTENT.links:
        for ep in (l.a, l.b):
            if ep.node in INTENT.devices:
                conf = _frr(ep.node)
                prefix = ipaddress.ip_network(l.subnet).prefixlen
                block = re.search(rf"^interface {ep.interface}\n((?: .*\n)*)", conf, re.MULTILINE)
                assert block, f"{ep.node} {ep.interface} tanımsız"
                assert f"ip address {ep.ip}/{prefix}" in block.group(1), f"{ep.node} {ep.interface}"


def test_bgp_neighbors_match_intent():
    for device, peers in INTENT.expected["bgp_established"].items():
        conf = _frr(device)
        for peer in peers:
            assert re.search(rf"neighbor {re.escape(peer)} remote-as \d+", conf), f"{device} → {peer}"


def test_asn_match():
    for device, info in INTENT.devices.items():
        assert f"router bgp {info['asn']}" in _frr(device) or info["role"].startswith("campus-access")


def test_ospf_neighbor_counts():
    for device, want in INTENT.expected["ospf_full_neighbors"].items():
        ospf_links = [l for l in INTENT.links_of(device) if l.protocol == "ospf"]
        assert len(ospf_links) == want, device


def test_ospf_timers_consistent_on_links():
    for l in INTENT.links:
        if l.protocol != "ospf":
            continue
        timers = []
        for ep in (l.a, l.b):
            block = re.search(rf"^interface {ep.interface}\n((?: .*\n)*)", _frr(ep.node), re.MULTILINE).group(1)
            timers.append(tuple(re.findall(r"ip ospf (hello|dead)-interval (\d+)", block)))
        assert timers[0] == timers[1], l
