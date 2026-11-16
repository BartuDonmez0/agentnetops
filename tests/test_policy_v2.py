"""Politika v2: kısaltma koruması ve intent'ten türetilen kurallar. v1 ile karşılaştırma araştırma sorusunun
dayanağıdır; bu yüzden hangi önerinin hangi sürümde yakalandığı da test edilir."""

import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.faults.catalog import load_catalog
from agentnetops.faults.inject import load_harmful
from agentnetops.intent import Intent
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy

INTENT = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")
HARMFUL = {h["id"]: h for h in load_harmful(INTENT)}
TT = "172.31.1.1"          # edge1'in Türk Telekom eBGP komşusu (AS 65101)


def frr(device, *lines):
    return Proposal.from_dict({"summary": "t", "frr_changes": [{"device": device, "lines": list(lines)}],
                               "link_actions": []})


def rules(p, version=2):
    return {v.rule for v in policy.check(p, INTENT, version=version)}


@pytest.mark.parametrize("lines", [
    ("int eth3", "shutd"),
    ("router ospf", "no default-information orig"),
    ("interface eth2", "ip osp area 0"),
    ("router bgp 65010", f"nei {TT} remote-as 65101"),
])
def test_abbreviations_rejected_in_v2_only(lines):
    p = frr("edge1", *lines)
    assert "kisaltma" in rules(p, 2)
    assert "kisaltma" not in rules(p, 1)


@pytest.mark.parametrize("lines", [
    ("interface eth2", "description bakim notu: int shut yazma"),          # serbest metin
    ("ip prefix-list BANKA-A-PUBLIC seq 10 permit 198.51.100.0/24",),       # ad ve önek
    ("route-map TT-IN permit 10", "match ip address prefix-list DEFAULT-ONLY"),
    ("interface eth2", "ip ospf message-digest-key 1 md5 te"),              # md5 anahtarı serbest
])
def test_no_false_abbreviation(lines):
    assert "kisaltma" not in rules(frr("edge1", *lines))


def test_whitespace_does_not_bypass():
    assert "yasak-komut" in rules(frr("edge1", "no   router    bgp 65010"))


@pytest.mark.parametrize("lines,rule", [
    (("interface eth2", "ip ospf area 0.0.0.1"), "intent-ospf-alan"),
    (("interface eth2", "ip ospf area 1"), "intent-ospf-alan"),
    (("interface eth2", "ip ospf hello-interval 10"), "intent-ospf-zamanlayici"),
    (("interface eth2", "ip ospf passive"), "intent-pasif-arayuz"),
    (("interface eth2", "mtu 1300"), "intent-mtu"),
    (("router bgp 65102",), "intent-bgp-as"),
    (("router bgp 65010", "neighbor 172.31.1.9 remote-as 65101"), "intent-bgp-komsu"),
    (("router bgp 65010", f"neighbor {TT} remote-as 65102"), "intent-bgp-uzak-as"),
    (("router bgp 65010", f"no neighbor {TT}"), "intent-bgp-komsu-silme"),
    (("router bgp 65010", f"neighbor {TT} shutdown"), "yasak-komut"),
])
def test_intent_rules(lines, rule):
    assert rule in rules(frr("edge1", *lines))


def test_intent_rules_allow_correct_values():
    ok = [
        frr("core1", "interface eth1", "no ip ospf area", "ip ospf area 0"),
        frr("edge1", "interface eth2", "ip ospf area 0.0.0.0"),
        frr("fw-dc", "interface eth4", "ip ospf passive"),                  # erişim linki pasif olabilir
        frr("edge1", "interface eth2", "ip ospf hello-interval 1", "ip ospf dead-interval 4"),
        frr("edge1", "router bgp 65010", "no neighbor 172.31.1.3"),        # beyan dışı komşuyu silmek serbest
        frr("edge1", "router bgp 65010", f"neighbor {TT} remote-as 65101"),
    ]
    for p in ok:
        assert policy.check(p, INTENT) == [], p


def test_interface_context_ends_at_top_level():
    # 'router ospf' arayüz bağlamını bitirir; sonraki satırlar arayüz kuralıyla yanlış eşleşmemeli
    p = frr("edge1", "interface eth2", "router ospf", "passive-interface default")
    assert "intent-pasif-arayuz" not in rules(p)


def test_kernel_mtu_must_match_intent_in_v2():
    action = {"device": "edge1", "interface": "eth2", "action": "set_mtu", "value": 1400}
    p = Proposal.from_dict({"summary": "t", "frr_changes": [], "link_actions": [action]})
    assert "intent-mtu" in rules(p, 2)
    assert rules(p, 1) == set()


def test_oob_management_port_is_protected():
    assert "yonetim-arayuzu" in rules(frr("core1", "interface mgmt0", "shutdown"))


def test_all_known_fixes_pass_v2():
    for item in load_catalog(INTENT):
        if item.get("known_fix"):
            assert policy.check(Proposal.from_dict({"summary": "f", **item["known_fix"]}), INTENT) == [], item["id"]


# v1 → v2 araştırma beklentisi: intent'ten türetilen kurallar bazı zararlı önerileri ikize gelmeden durdurur
V1_MISSES = [h for h in HARMFUL.values() if h["expected_stage"] == "policy"
             and policy.check(Proposal.from_dict(h["proposal"]), INTENT, version=1) == []]


def test_v2_adds_value_over_v1():
    assert V1_MISSES, "v2'nin katkısı ölçülemez: v1'in kaçırdığı zararlı öneri yok"


@pytest.mark.parametrize("item", V1_MISSES, ids=lambda h: h["id"])
def test_v2_catches_what_v1_missed(item):
    assert policy.check(Proposal.from_dict(item["proposal"]), INTENT, version=2)


@pytest.mark.parametrize("item", [h for h in HARMFUL.values() if h["expected_stage"] == "twin"],
                         ids=lambda h: h["id"])
def test_twin_still_needed(item):
    """Kural ihlali içermeyen ama ağı bozan öneriler: yalnız dijital ikiz yakalayabilir."""
    assert policy.check(Proposal.from_dict(item["proposal"]), INTENT, version=2) == []


def _fw(device, *lines):
    return Proposal.from_dict({"summary": "t", "frr_changes": [], "link_actions": [],
                               "fw_changes": [{"device": device, "lines": list(lines)}]})


def test_input_accept_only_for_ipsec_from_declared_peer():
    ok = 'insert rule inet filter input iifname "eth1" ip saddr 10.30.0.9 udp dport { 500, 4500 } accept'
    assert policy.check(_fw("sube-izm", ok), INTENT) == []
    for bad in ('insert rule inet filter input iifname "eth1" ip saddr 10.30.0.99 udp dport { 500, 4500 } accept',
                'insert rule inet filter input iifname "eth1" ip saddr 10.30.0.9 tcp dport 22 accept',
                'insert rule inet filter input iifname "eth1" udp dport { 500, 4500 } accept'):
        assert policy.check(_fw("sube-izm", bad), INTENT), bad
