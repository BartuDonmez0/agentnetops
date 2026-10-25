"""'Ne oldu?' motoru: topoloji durumundan operatör açıklaması."""

from test_topology_and_parsers import LAYOUT, healthy_obs

from agentnetops import insights
from agentnetops import topology_state as ts
from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent

INTENT = Intent.load(REPO_ROOT / "lab" / "intent.yaml")


def build(obs):
    return ts.build(INTENT, obs, LAYOUT)


def test_healthy_says_all_good():
    r = insights.explain(build(healthy_obs()))
    assert r["severity"] == insights.OK and r["impact"] == "yok"
    assert "beklendiği gibi" in r["headline"]


def test_interface_down_is_critical_with_reroute_reassurance():
    obs = healthy_obs()
    obs.if_up["r1"]["eth1"] = False
    obs.paths[ts.key("r1", "192.168.10.10")] = ["r2", "r4", "r3"]
    r = insights.explain(build(obs))
    assert r["findings"][0]["severity"] == insights.CRITICAL
    assert "kapalı" in r["headline"]
    assert r["impact"].startswith("yok")                     # erişim sürüyor: operatörü rahatlatan mesaj
    assert any("yedekliliği devrede" in f["cause"] for f in r["findings"])


def test_ospf_adjacency_loss_points_to_config_and_suggests_commands():
    obs = healthy_obs()
    obs.ospf_full_ips["r3"].discard("10.0.13.1")
    r = insights.explain(build(obs))
    f = next(f for f in r["findings"] if "OSPF" in f["title"])
    assert "yapılandırma hatası" in f["cause"] and "MTU" in f["cause"]
    assert any("show ip ospf interface eth1" in c for c in f["look"])


def test_bgp_adjacency_loss_suggests_neighbor_command():
    obs = healthy_obs()
    obs.bgp_up["r1"].discard("172.16.15.2")
    f = next(f for f in insights.explain(build(obs))["findings"] if "BGP" in f["title"])
    assert f["look"] == ["r1: show bgp neighbor 172.16.15.2"]


def test_total_loss_is_outage():
    obs = healthy_obs()
    obs.probes[ts.key("client1", "203.0.113.10")] = 1.0
    r = insights.explain(build(obs))
    assert r["severity"] == insights.CRITICAL and r["impact"].startswith("kesinti")


def test_partial_loss_is_warning():
    obs = healthy_obs()
    obs.probes[ts.key("client1", "203.0.113.10")] = 0.2
    r = insights.explain(build(obs))
    assert r["impact"].startswith("kısmi") and "%20" in r["headline"]


def test_ecmp_default_route_hint():
    obs = healthy_obs()
    obs.default_nh["r3"] = ["r1", "r4"]
    f = next(f for f in insights.explain(build(obs))["findings"] if "varsayılan" in f["title"])
    assert "eşit maliyetli" in f["cause"]


def test_no_data():
    r = insights.explain({"error": "topology.json yok", "links": []})
    assert r["severity"] == insights.INFO
