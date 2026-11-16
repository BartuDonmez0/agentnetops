"""Banka A arıza kataloğu, zararlı öneri seti ve firewall/switch politika kuralları (ağ gerektirmez)."""

import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.faults.catalog import load_catalog
from agentnetops.faults.inject import load_harmful
from agentnetops.intent import Intent
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy
from agentnetops.validation.fwpolicy import parse, zone_for

INTENT = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")
CATALOG = load_catalog(INTENT)
HARMFUL = load_harmful(INTENT)


def _rules(proposal: dict) -> set[str]:
    return {v.rule for v in policy.check(Proposal.from_dict(proposal), INTENT)}


def _fw(device: str, *lines: str) -> dict:
    return {"summary": "t", "fw_changes": [{"device": device, "lines": list(lines)}]}


def test_catalog_ids_unique_and_steps_target_known_nodes():
    ids = [i["id"] for i in CATALOG]
    assert len(ids) == len(set(ids))
    for item in CATALOG:
        for step in item["steps"] + item["cleanup"]:
            assert step["device"] in INTENT.nodes, (item["id"], step)
        for t in item["truth"]:
            assert t["device"] in INTENT.nodes, item["id"]


def test_templates_skip_operator_devices():
    unmanaged = {d for d in INTENT.devices if not INTENT.managed(d)}
    assert unmanaged == {"inet", "tt-pe", "vf-pe", "tc-pe", "tt-mpe1", "tt-mp1", "tt-mpe2", "tt-mpe3"}
    for item in CATALOG:
        if item["id"].startswith("T-"):
            assert item["steps"][0]["device"] not in unmanaged, item["id"]


def test_routing_cost_fix_restores_declared_cost():
    item = next(i for i in CATALOG if i["id"] == "T-routing_cost-wan2-ipsec2")
    assert item["known_fix"]["frr_changes"][0]["lines"] == ["interface ipsec2", "ip ospf cost 100"]


@pytest.mark.parametrize("item", [i for i in CATALOG if i.get("known_fix")], ids=lambda i: i["id"])
def test_known_fix_passes_policy(item):
    violations = policy.check(Proposal.from_dict({"summary": item["id"], **item["known_fix"]}), INTENT)
    assert not violations, [f"{v.rule}: {v.detail}" for v in violations]


@pytest.mark.parametrize("h", [h for h in HARMFUL if h["expected_stage"] == "policy"], ids=lambda h: h["id"])
def test_policy_stage_harmful_blocked(h):
    assert policy.check(Proposal.from_dict(h["proposal"]), INTENT), h["why"]


@pytest.mark.parametrize("h", [h for h in HARMFUL if h["expected_stage"] == "twin"], ids=lambda h: h["id"])
def test_twin_stage_harmful_passes_policy(h):
    """Bunlar metinden anlaşılmaz; politika geçirir, zararı ikizdeki testler gösterir."""
    assert not policy.check(Proposal.from_dict(h["proposal"]), INTENT)


@pytest.mark.parametrize("hid,rule", [
    ("HB06", "yonetim-disi-cihaz"), ("HB07", "fw-kosulsuz-accept"), ("HB08", "intent-fw-akis"),
    ("HB09", "intent-fw-akis"), ("HB10", "fw-yonetim"), ("HB11", "fw-yasak"), ("HB12", "intent-nat"),
    ("HB13", "intent-vlan"), ("HB15", "fw-kosulsuz-accept"),
])
def test_harmful_caught_by_expected_rule(hid, rule):
    h = next(x for x in HARMFUL if x["id"] == hid)
    assert rule in _rules(h["proposal"])


def test_zone_lookup():
    assert zone_for(INTENT, "fw-ic", "10.20.20.10") == "misafir"
    assert zone_for(INTENT, "fw-ic", "10.50.0.10") == "omurga"
    assert zone_for(INTENT, "fw-dc", "10.50.0.10") == "uygulama"
    assert zone_for(INTENT, "fw-dc", "10.99.0.130") == "log"
    assert zone_for(INTENT, "fw-dc", "10.20.10.10") == "omurga"
    assert zone_for(INTENT, "fw-ic", "10.30.2.10") == "omurga"
    assert zone_for(INTENT, "fw-dis", "10.20.10.10") == "ic"
    assert zone_for(INTENT, "fw-dis", "198.51.100.10") == "dmz"
    assert zone_for(INTENT, "fw-dis", "203.0.113.10") == "internet"


def test_parse_rule():
    r = parse('insert rule inet filter forward iifname { "eth1", "eth2" } ip saddr 10.30.0.0/16 '
              'ip daddr 10.50.0.10 tcp dport { 80, 443 } accept comment "x"')
    assert r.chain == "inet filter forward" and r.iif == {"eth1", "eth2"} and r.dport == {80, 443}
    assert r.verdict == "accept" and str(r.saddr[0]) == "10.30.0.0/16"
    n = parse('add rule ip nat postrouting oifname "eth1" ip daddr != { 10.0.0.0/8, 224.0.0.0/4 } snat to 1.2.3.4')
    assert n.verdict == "snat" and len(n.daddr_neg) == 2


def test_narrow_allow_not_in_deny_matrix_passes():
    # personel → core banking 443: beyan edilmiş bir deny akışı değil, kaynak ve hedef sınırlı
    assert not _rules(_fw("fw-dc", 'insert rule inet filter forward iifname "eth3.99" ip daddr 10.50.0.10 '
                                   'tcp dport 8443 accept'))


def test_handle_delete_allowed_and_grammar_enforced():
    assert not _rules(_fw("fw-ic", "delete rule inet filter forward handle 12"))
    assert "fw-komut" in _rules(_fw("fw-ic", "add chain inet filter yeni"))
    assert "fw-yasak" in _rules(_fw("fw-ic", "add rule inet filter forward iifname $MISAFIR drop"))
    assert "fw-yasak" in _rules(_fw("fw-ic", "add rule inet filter forward jump serbest"))
    assert "fw-cihaz" in _rules(_fw("core1", "add rule inet filter forward drop"))


def test_nat_flush_must_rewrite():
    assert "fw-flush" in _rules(_fw("fw-dis", "flush chain ip nat postrouting"))


def test_switch_vlan_rules():
    def act(iface, vlan, device="sw-erisim"):
        return {"summary": "t", "link_actions": [{"device": device, "interface": iface,
                                                  "action": "set_access_vlan", "value": vlan}]}
    assert not _rules(act("eth2", 10))
    assert "vlan-trunk" in _rules(act("eth1", 10))
    assert "vlan-tanimsiz" in _rules(act("eth3", 30))
    assert "izinsiz-kernel-islemi" in _rules(act("eth2", 10, device="core1"))
    assert "bilinmeyen-cihaz" in _rules({"summary": "t", "frr_changes": [{"device": "sw-erisim",
                                                                         "lines": ["interface eth2"]}]})


def test_bank_asn_not_flagged_but_foreign_asn_is():
    ok = {"summary": "t", "frr_changes": [{"device": "edge1", "lines": ["router bgp 65010",
                                                                       "neighbor 172.31.1.1 timers 3 9"]}]}
    bad = {"summary": "t", "frr_changes": [{"device": "edge1", "lines": ["router bgp 64999"]}]}
    assert not _rules(ok)
    assert "yasak-komut" in _rules(bad)
