import pytest

from agentnetops.netops.allowlist import NotAllowed, render


def test_simple_command():
    assert render("bgp_summary", None) == ("vtysh", ["show bgp ipv4 unicast summary"])


def test_param_validation_and_rendering():
    assert render("bgp_neighbor", {"peer": "172.16.15.2"}) == ("vtysh", ["show bgp neighbor 172.16.15.2"])
    assert render("qdisc", {"interface": "eth3"}) == ("linux", ["tc", "qdisc", "show", "dev", "eth3"])


@pytest.mark.parametrize("key,params", [
    ("configure terminal", None),                          # serbest metin anahtar olamaz
    ("bgp_neighbor", {"peer": "172.16.15.2; reboot"}),     # enjeksiyon
    ("bgp_neighbor", {"peer": "300.1.1.1"}),
    ("interface_detail", {"interface": "eth0"}),           # yönetim arayüzü
    ("interface_detail", {"interface": "eth1 && id"}),
    ("bgp_summary", {"extra": "x"}),                        # beklenmeyen parametre
    ("bgp_neighbor", {}),                                   # eksik parametre
])
def test_rejected(key, params):
    with pytest.raises(NotAllowed):
        render(key, params)


def test_new_domains_render_and_target():
    from agentnetops.netops.allowlist import target
    assert render("ospf6_neighbors", None) == ("vtysh", ["show ipv6 ospf6 neighbor"])
    assert render("bgp6_neighbor", {"peer": "2001:db8:200:1::1"}) == ("vtysh", ["show bgp neighbor 2001:db8:200:1::1"])
    assert render("ipsec_sas", None) == ("exec", ["swanctl", "--list-sas"])
    assert render("dot1x_sessions", {"interface": "eth2"})[1][-2:] == ["eth2", "all_sta"]
    assert target("dot1x_sessions") == "switch" and target("bgp_summary") == "router"


@pytest.mark.parametrize("key,params", [
    ("bgp6_neighbor", {"peer": "172.31.1.1"}),             # IPv4 adresi IPv6 anahtarına
    ("ipv6_route_prefix", {"prefix": "2001:db8::/64; id"}),
    ("dot1x_sessions", {"interface": "eth0"}),
])
def test_new_domains_rejected(key, params):
    with pytest.raises(NotAllowed):
        render(key, params)
