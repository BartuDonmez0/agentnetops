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
