"""'Ne oldu?' motoru: topoloji durumundan operatör açıklaması."""

from test_topology_and_parsers import INET, INTENT, LAYOUT, healthy_obs

from agentnetops import insights
from agentnetops import topology_state as ts


def build(obs):
    return ts.build(INTENT, obs, LAYOUT)


def test_healthy_says_all_good():
    r = insights.explain(build(healthy_obs()))
    assert r["severity"] == insights.OK and r["impact"] == "yok"
    assert "beklendiği gibi" in r["headline"]


def test_interface_down_is_critical_with_reroute_reassurance():
    obs = healthy_obs()
    obs.if_up["core1"]["eth1"] = False                     # fw-dis ↔ core1; trafik core2 üzerinden
    obs.paths[ts.key("pc-personel", INET)] = ["fw-ic", "core2", "fw-dis", "edge1", "tt-pe", "inet"]
    r = insights.explain(build(obs))
    assert r["findings"][0]["severity"] == insights.CRITICAL
    assert "kapalı" in r["headline"]
    assert r["impact"].startswith("yok")                     # erişim sürüyor: operatörü rahatlatan mesaj
    assert any("yedekliliği devrede" in f["cause"] for f in r["findings"])


def test_ospf_adjacency_loss_points_to_config_and_suggests_commands():
    obs = healthy_obs()
    obs.ospf_full_ips["core1"].discard("10.10.1.1")
    r = insights.explain(build(obs))
    f = next(f for f in r["findings"] if "OSPF" in f["title"])
    assert "yapılandırma hatası" in f["cause"] and "MTU" in f["cause"]
    assert any("show ip ospf interface" in c for c in f["look"])


def test_bgp_adjacency_loss_suggests_neighbor_command():
    obs = healthy_obs()
    obs.bgp_up["edge1"].discard("172.31.1.1")
    f = next(f for f in insights.explain(build(obs))["findings"] if "BGP" in f["title"])
    assert f["look"] and all("show bgp neighbor" in c for c in f["look"]) and "edge1" in f["title"]


def test_total_loss_is_outage():
    obs = healthy_obs()
    obs.probes[ts.key("pc-personel", INET)] = 1.0
    r = insights.explain(build(obs))
    assert r["severity"] == insights.CRITICAL and r["impact"].startswith("kesinti")


def test_partial_loss_is_warning():
    obs = healthy_obs()
    obs.probes[ts.key("pc-personel", INET)] = 0.2
    r = insights.explain(build(obs))
    assert r["impact"].startswith("kısmi") and "%20" in r["headline"]


def test_ecmp_default_route_hint():
    obs = healthy_obs()
    obs.default_nh["core1"] = ["fw-dis", "fw-dis2"]
    f = next(f for f in insights.explain(build(obs))["findings"] if "varsayılan" in f["title"])
    assert "eşit maliyetli" in f["cause"]


def test_no_data():
    r = insights.explain({"error": "topology.json yok", "links": []})
    assert r["severity"] == insights.INFO
