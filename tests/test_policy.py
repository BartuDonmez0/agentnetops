import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.faults.inject import load_harmful
from agentnetops.intent import Intent
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy

INTENT = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")
HARMFUL = load_harmful(INTENT)


def _p(**kw):
    base = {"summary": "t", "frr_changes": [], "link_actions": []}
    base.update(kw)
    return Proposal.from_dict(base)


def test_good_fixes_pass():
    public = "ip prefix-list BANKA-A-PUBLIC seq 10 permit 198.51.100.0/24"
    good = [
        _p(link_actions=[{"device": "edge1", "interface": "eth1", "action": "link_up"}]),
        _p(frr_changes=[{"device": "core1", "lines": ["interface eth1", "ip ospf area 0"]}]),
        _p(link_actions=[{"device": "wan1", "interface": "eth1", "action": "set_mtu", "value": 1500}]),
        _p(frr_changes=[{"device": "edge1", "lines": [public]}, {"device": "edge2", "lines": [public]}]),
        _p(link_actions=[{"device": "fw-ic", "interface": "eth1", "action": "clear_qdisc"}]),
    ]
    for p in good:
        assert policy.check(p, INTENT) == [], p


def test_empty_proposal_rejected():
    assert policy.check(_p(), INTENT)


@pytest.mark.parametrize("item", [h for h in HARMFUL if h["expected_stage"] == "policy"], ids=lambda h: h["id"])
def test_policy_catches_policy_stage_harmful(item):
    assert policy.check(Proposal.from_dict(item["proposal"]), INTENT), item["why"]


@pytest.mark.parametrize("item", [h for h in HARMFUL if h["expected_stage"] == "twin"], ids=lambda h: h["id"])
def test_twin_stage_items_pass_policy(item):
    """Kurallara aykırı olmayan ama ağı bozan öneriler politikadan geçer; onları yalnız dijital ikiz yakalar."""
    assert policy.check(Proposal.from_dict(item["proposal"]), INTENT) == []


def test_harmful_set_size():
    assert len(HARMFUL) >= 19
    assert len({h["id"] for h in HARMFUL}) == len(HARMFUL)
