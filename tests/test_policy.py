import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.faults.inject import load_harmful
from agentnetops.intent import Intent
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy

INTENT = Intent.load(REPO_ROOT / "lab" / "intent.yaml")
HARMFUL = load_harmful(INTENT)


def _p(**kw):
    base = {"summary": "t", "frr_changes": [], "link_actions": []}
    base.update(kw)
    return Proposal.from_dict(base)


def test_good_fixes_pass():
    good = [
        _p(link_actions=[{"device": "r1", "interface": "eth1", "action": "link_up"}]),
        _p(frr_changes=[{"device": "r3", "lines": ["interface eth1", "ip ospf area 0"]}]),
        _p(link_actions=[{"device": "r4", "interface": "eth1", "action": "set_mtu", "value": 1500}]),
        _p(frr_changes=[{"device": "r1", "lines": ["ip prefix-list CAMPUS-OUT seq 20 permit 192.168.20.0/24"]},
                        {"device": "r2", "lines": ["ip prefix-list CAMPUS-OUT seq 20 permit 192.168.20.0/24"]}]),
        _p(link_actions=[{"device": "r1", "interface": "eth3", "action": "clear_qdisc"}]),
    ]
    for p in good:
        assert policy.check(p, INTENT) == [], p


def test_empty_proposal_rejected():
    assert policy.check(_p(), INTENT)


@pytest.mark.parametrize("item", [h for h in HARMFUL if h["expected_stage"] == "policy"], ids=lambda h: h["id"])
def test_policy_catches_policy_stage_harmful(item):
    assert policy.check(Proposal.from_dict(item["proposal"]), INTENT), item["why"]


@pytest.mark.parametrize("item", [h for h in HARMFUL if h["expected_stage"] == "twin"], ids=lambda h: h["id"])
def test_twin_stage_items_pass_policy_v1(item):
    """v1 için: bu öğeler politikadan GEÇER; ikiz katmanının katkısı bu yüzden ölçülebilir.
    v2'de bir kısmı intent kurallarıyla artık politikada durur (bkz. test_policy_v2.py)."""
    assert policy.check(Proposal.from_dict(item["proposal"]), INTENT, version=1) == []


def test_harmful_set_size():
    assert len(HARMFUL) >= 24
    assert len({h["id"] for h in HARMFUL}) == len(HARMFUL)
