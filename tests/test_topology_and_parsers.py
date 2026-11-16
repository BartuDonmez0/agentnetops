"""Topoloji durumu, FRR JSON ve traceroute ayrıştırıcıları (ağsız, örnek çıktılarla)."""

from agentnetops import topology_state as ts
from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent
from agentnetops.validation import checks

LAB = REPO_ROOT / "lab" / "banka"
INTENT = Intent.load(LAB / "intent.yaml")
LAYOUT = ts.load_layout(LAB / "layout.yaml")
INET = "203.0.113.10"


def healthy_obs() -> ts.Observation:
    obs = ts.Observation()
    for r in INTENT.routers:
        obs.if_up[r] = {i: True for i in INTENT.interfaces(r) if i.startswith(("eth", "ipsec"))}
    for link in INTENT.links:
        if link.protocol == "ospf":
            obs.ospf_full_ips.setdefault(link.a.node, set()).add(link.b.ip)
            obs.ospf_full_ips.setdefault(link.b.node, set()).add(link.a.ip)
        if link.protocol in ("ebgp", "ibgp", "l3vpn"):
            obs.bgp_up.setdefault(link.a.node, set()).add(link.b.ip)
            obs.bgp_up.setdefault(link.b.node, set()).add(link.a.ip)
    obs.default_nh = {k: list(v) for k, v in INTENT.expected["default_nexthops"].items()}
    obs.paths = {ts.key(p["source"], p["target"]): list(p["via"]) for p in INTENT.expected["paths"]}
    obs.probes = {ts.key(r["source"], r["target"]): 0.0 for r in INTENT.expected["reachability"]}
    return obs


def test_layout_covers_all_nodes():
    assert set(LAYOUT["nodes"]) == set(INTENT.nodes)


def test_healthy_network_is_healthy():
    d = ts.build(INTENT, healthy_obs(), LAYOUT)
    assert d["summary"]["healthy"]
    assert d["summary"]["links_up"] == len(INTENT.links)
    assert all(n["state"] == ts.UP for n in d["nodes"] if n["id"] not in INTENT.switches)   # L2: durum yok


def test_interface_down_marks_link_and_nodes():
    obs = healthy_obs()
    obs.if_up["core1"]["eth1"] = False                     # core1 ↔ fw-dis
    d = ts.build(INTENT, obs, LAYOUT)
    link = next(lk for lk in d["links"] if lk["b"] == "core1" and lk["b_if"] == "eth1")
    assert link["state"] == ts.DOWN and "kapalı" in link["reason"]
    assert {n["id"]: n["state"] for n in d["nodes"]}["core1"] == ts.DOWN
    assert not d["summary"]["healthy"]


def test_missing_adjacency_is_degraded():
    obs = healthy_obs()
    obs.ospf_full_ips["core1"].discard("10.10.1.1")        # fw-dis:eth4
    link = next(lk for lk in ts.build(INTENT, obs, LAYOUT)["links"] if lk["a"] == "fw-dis" and lk["b"] == "core1")
    assert link["state"] == ts.DEGRADED


def test_l3vpn_link_follows_ce_bgp_session():
    obs = healthy_obs()
    obs.bgp_up["sube-ank"].discard("10.33.0.5")            # CE'nin PE (tt-mpe2) oturumu
    link = next(lk for lk in ts.build(INTENT, obs, LAYOUT)["links"] if lk["a"] == "sube-ank" and lk["b"] == "tt-mpe2")
    assert link["state"] == ts.DEGRADED and "PE–CE" in link["reason"]


def test_path_deviation_and_nexthop_flagged():
    obs = healthy_obs()
    obs.paths[ts.key("ank-gise", "10.50.0.10")] = ["sube-ank", "wan2", "core2", "fw-dc"]
    obs.default_nh["core1"] = ["fw-dis", "fw-dis2"]
    d = ts.build(INTENT, obs, LAYOUT)
    bad = [p for p in d["paths"] if p["ok"] is False]
    assert len(bad) == 1 and bad[0]["source"] == "ank-gise"
    core1 = next(n for n in d["nodes"] if n["id"] == "core1")
    assert core1["state"] == ts.DEGRADED and core1["notes"]
    assert not d["summary"]["healthy"]


def test_no_data_is_unknown_not_down():
    d = ts.build(INTENT, ts.Observation(), LAYOUT)
    assert all(lk["state"] == ts.UNKNOWN for lk in d["links"])


def test_write_atomic(tmp_path):
    path = tmp_path / "t" / "topology.json"
    ts.write_atomic(path, {"a": 1})
    assert path.read_text() == '{"a": 1}'


# ---------------------------------------------------------------- ayrıştırıcılar
OSPF_JSON = {"neighbors": {
    "10.255.10.3": [{"nbrState": "Full/DR", "ifaceAddress": "10.10.1.1"}],
    "10.255.10.5": [{"nbrState": "ExStart/DROther", "ifaceAddress": "10.10.1.10"}],
}}


def test_parse_ospf_full_ips():
    assert checks.parse_ospf_full_ips(OSPF_JSON) == {"10.10.1.1"}


ROUTE_JSON = {"0.0.0.0/0": [
    {"protocol": "ospf", "selected": True, "nexthops": [{"ip": "10.10.1.1", "active": True},
                                                        {"ip": "10.10.1.13", "active": True}]},
    {"protocol": "kernel", "selected": False, "nexthops": [{"ip": "172.20.40.1", "active": True}]},
]}


def test_parse_default_nexthops_ecmp_and_ignores_unselected():
    assert checks.parse_default_nexthops(ROUTE_JSON, INTENT) == ["fw-dis", "fw-dis2"]


class FakeRunner:
    def __init__(self, out):
        self.out = out

    def netns(self, node, argv, check=True):
        return self.out


TRACE = f"""traceroute to {INET} ({INET}), 10 hops max, 46 byte packets
 1  10.20.10.1  0.050 ms
 2  10.10.2.1  0.061 ms
 3  10.10.1.1  0.070 ms
 4  10.10.0.5  0.080 ms
 5  172.31.1.1  0.090 ms
 6  100.64.1.1  0.100 ms
 7  {INET}  0.110 ms
"""


def test_trace_maps_hops_to_routers_and_drops_target():
    assert checks._trace(FakeRunner(TRACE), INTENT, "pc-personel", INET) == \
        ["fw-ic", "core1", "fw-dis", "edge1", "tt-pe", "inet"]


def test_trace_timeouts_are_skipped():
    out = "traceroute to x\n 1  10.20.10.1  0.05 ms\n 2  *\n 3  *\n"
    assert checks._trace(FakeRunner(out), INTENT, "pc-personel", INET) == ["fw-ic"]


def test_ping_loss_parsing():
    out = "15 packets transmitted, 12 received, 20% packet loss, time 1500ms"
    assert checks._ping(FakeRunner(out), "pc-personel", INET) == 0.2
    assert checks._ping(FakeRunner("ping: unknown host"), "pc-personel", "x") == 1.0
