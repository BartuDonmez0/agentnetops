from agentnetops.agents.prompts import FAULT_CLASSES
from agentnetops.config import REPO_ROOT
from agentnetops.faults.inject import load_scenarios, score
from agentnetops.intent import Intent


def test_all_truth_classes_in_schema():
    for lab in (REPO_ROOT / "lab", REPO_ROOT / "lab" / "banka"):
        for s in load_scenarios(Intent.load(lab / "intent.yaml")).values():
            for t in s["truth"]:
                assert t["fault_class"] in FAULT_CLASSES, s["id"]


def test_score_levels():
    truth = [{"fault_class": "interface_down", "device": "r1", "interface": "eth1"}]
    exact = {"root_causes": [{"fault_class": "interface_down", "device": "r1", "interface": "eth1"}]}
    wrong_iface = {"root_causes": [{"fault_class": "interface_down", "device": "r1", "interface": "eth2"}]}
    wrong_dev = {"root_causes": [{"fault_class": "interface_down", "device": "r3", "interface": "eth1"}]}
    assert score(exact, truth) == score(exact, truth).__class__(True, True, True)
    s = score(wrong_iface, truth)
    assert (s.detected, s.localized, s.root_cause) == (True, True, False)
    s = score(wrong_dev, truth)
    assert (s.detected, s.localized, s.root_cause) == (True, False, False)
    s = score(None, truth)
    assert (s.detected, s.localized, s.root_cause) == (False, False, False)


def test_multi_fault_requires_both():
    truth = [{"fault_class": "interface_down", "device": "r2", "interface": "eth2"},
             {"fault_class": "ospf_area_mismatch", "device": "r3", "interface": "eth2"}]
    half = {"root_causes": [truth[0]]}
    assert score(half, truth).root_cause is False
    assert score({"root_causes": truth}, truth).root_cause is True
