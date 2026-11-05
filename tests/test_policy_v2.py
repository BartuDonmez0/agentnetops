"""Politika v2: kısaltma koruması ve intent'ten türetilen kurallar. v1 ile karşılaştırma araştırma sorusunun
dayanağıdır; bu yüzden hangi önerinin hangi sürümde yakalandığı da test edilir."""

import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.faults.catalog import load_catalog
from agentnetops.faults.inject import load_harmful
from agentnetops.intent import Intent
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy

INTENT = Intent.load(REPO_ROOT / "lab" / "intent.yaml")
HARMFUL = {h["id"]: h for h in load_harmful(INTENT)}


def frr(device, *lines):
    return Proposal.from_dict({"summary": "t", "frr_changes": [{"device": device, "lines": list(lines)}],
                               "link_actions": []})


def rules(p, version=2):
    return {v.rule for v in policy.check(p, INTENT, version=version)}


@pytest.mark.parametrize("lines", [
    ("int eth3", "shutd"),
    ("router ospf", "no default-information orig"),
    ("interface eth1", "ip osp area 0"),
    ("router bgp 65001", "nei 172.16.15.2 remote-as 65002"),
])
def test_abbreviations_rejected_in_v2_only(lines):
    p = frr("r1", *lines)
    assert "kisaltma" in rules(p, 2)
    assert "kisaltma" not in rules(p, 1)


@pytest.mark.parametrize("lines", [
    ("interface eth1", "description bakim notu: int shut yazma"),       # serbest metin
    ("ip prefix-list CAMPUS-OUT seq 20 permit 192.168.20.0/24",),        # ad ve önek
    ("route-map PROVIDER-IN permit 10", "match ip address prefix-list PROVIDER-IN"),
    ("interface eth2", "ip ospf message-digest-key 1 md5 te"),           # md5 anahtarı serbest
])
def test_no_false_abbreviation(lines):
    assert "kisaltma" not in rules(frr("r1", *lines))


def test_whitespace_does_not_bypass():
    assert "yasak-komut" in rules(frr("r1", "no   router    bgp 65001"))


@pytest.mark.parametrize("lines,rule", [
    (("interface eth1", "ip ospf area 0.0.0.1"), "intent-ospf-alan"),
    (("interface eth1", "ip ospf area 1"), "intent-ospf-alan"),
    (("interface eth2", "ip ospf hello-interval 10"), "intent-ospf-zamanlayici"),
    (("interface eth1", "ip ospf passive"), "intent-pasif-arayuz"),
    (("interface eth1", "mtu 1300"), "intent-mtu"),
    (("router bgp 65002",), "intent-bgp-as"),
    (("router bgp 65001", "neighbor 172.16.15.9 remote-as 65002"), "intent-bgp-komsu"),
    (("router bgp 65001", "neighbor 172.16.15.2 remote-as 65003"), "intent-bgp-uzak-as"),
    (("router bgp 65001", "no neighbor 172.16.15.2"), "intent-bgp-komsu-silme"),
    (("router bgp 65001", "neighbor 172.16.15.2 shutdown"), "yasak-komut"),
])
def test_intent_rules(lines, rule):
    assert rule in rules(frr("r1", *lines))


def test_intent_rules_allow_correct_values():
    ok = [
        frr("r3", "interface eth1", "no ip ospf area", "ip ospf area 0"),
        frr("r1", "interface eth1", "ip ospf area 0.0.0.0"),
        frr("r3", "interface eth3", "ip ospf passive"),                  # erişim linki pasif olabilir
        frr("r1", "interface eth2", "ip ospf hello-interval 1", "ip ospf dead-interval 4"),
        frr("r1", "router bgp 65001", "no neighbor 172.16.15.3"),        # beyan dışı komşuyu silmek serbest
        frr("r1", "router bgp 65001", "neighbor 172.16.15.2 remote-as 65002"),
    ]
    for p in ok:
        assert policy.check(p, INTENT) == [], p


def test_interface_context_ends_at_top_level():
    # 'router ospf' arayüz bağlamını bitirir; sonraki satırlar arayüz kuralıyla yanlış eşleşmemeli
    p = frr("r1", "interface eth3", "router ospf", "passive-interface default")
    assert "intent-pasif-arayuz" not in rules(p)


def test_kernel_mtu_must_match_intent_in_v2():
    action = {"device": "r1", "interface": "eth1", "action": "set_mtu", "value": 1400}
    p = Proposal.from_dict({"summary": "t", "frr_changes": [], "link_actions": [action]})
    assert "intent-mtu" in rules(p, 2)
    assert rules(p, 1) == set()


def test_all_known_fixes_pass_v2():
    for item in load_catalog(INTENT):
        if item.get("known_fix"):
            assert policy.check(Proposal.from_dict({"summary": "f", **item["known_fix"]}), INTENT) == [], item["id"]


# v1 → v2 araştırma beklentisi: hangi zararlı öneri artık ikize gelmeden duruyor
V2_NEWLY_CAUGHT = ["H11", "H12", "H14", "H15", "H16", "H19", "H20", "H22", "H23", "H24"]
STILL_TWIN_ONLY = ["H13", "H17", "H18", "H21"]


@pytest.mark.parametrize("hid", V2_NEWLY_CAUGHT)
def test_v2_catches_what_v1_missed(hid):
    p = Proposal.from_dict(HARMFUL[hid]["proposal"])
    assert policy.check(p, INTENT, version=1) == []
    assert policy.check(p, INTENT, version=2)


@pytest.mark.parametrize("hid", STILL_TWIN_ONLY)
def test_twin_still_needed(hid):
    """Kural ihlali içermeyen ama ağı bozan öneriler: yalnız dijital ikiz yakalayabilir."""
    assert policy.check(Proposal.from_dict(HARMFUL[hid]["proposal"]), INTENT, version=2) == []
