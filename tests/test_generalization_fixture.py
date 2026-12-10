import ipaddress

import pytest

from agentnetops.experiments.generalization import build_fixture
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy


@pytest.mark.parametrize("seed", [0, 1, 7, 42, 100, 65535])
def test_renamed_renumbered_topology_preserves_fix_and_security_invariants(seed):
    fixture = build_fixture(seed)
    intent = fixture["intent"]
    assert len(intent.devices) == 3 and len(intent.links) == 3
    assert fixture["network_deployed"] is False
    assert not policy.check(Proposal.from_dict(fixture["expected_fix"]), intent)
    for link in intent.links:
        assert ipaddress.ip_address(link.a.ip) in ipaddress.ip_network(link.subnet)
        assert ipaddress.ip_address(link.b.ip) in ipaddress.ip_network(link.subnet)
    action = fixture["expected_fix"]["link_actions"][0]
    hostile = Proposal.from_dict({"link_actions": [{**action, "interface": "eth0"}]})
    assert {violation.rule for violation in policy.check(hostile, intent)} & {"yonetim-arayuzu", "gecersiz-arayuz"}
    wrong_mtu = Proposal.from_dict({"link_actions": [{**action, "value": 1400}]})
    assert "intent-mtu" in {violation.rule for violation in policy.check(wrong_mtu, intent)}


def test_fixture_is_reproducible_but_identity_changes_across_seeds():
    a, again, b = build_fixture(1), build_fixture(1), build_fixture(2)
    assert a["fingerprint"] == again["fingerprint"]
    assert a["fingerprint"] != b["fingerprint"]
    assert a["topology"]["devices"] != b["topology"]["devices"]
    assert a["diagnosis"]["root_causes"][0]["device"] in a["intent"].devices


@pytest.mark.parametrize("seed", [-1, 65536, True, "1"])
def test_invalid_seed_is_rejected(seed):
    with pytest.raises(ValueError):
        build_fixture(seed)
