"""Structural validation for untrusted agent output."""

import math

import pytest

from agentnetops.agents.output_validation import validate_output


@pytest.fixture
def diagnosis():
    return {
        "root_causes": [
            {"fault_class": "firewall_nat", "device": "fw-dis", "interface": None,
             "peer": None, "explanation": "NAT excludes OSPF multicast."},
        ],
        "evidence": ["show nft chain output"],
        "confidence": 0.9,
    }


@pytest.fixture
def proposal():
    # Mirrors the existing proposal shape used by agent and scenario fixtures.
    return {
        "summary": "Restore the intended route.",
        "rationale": "The observation shows an incorrect route policy.",
        "frr_changes": [{"device": "edge1", "lines": ["route-map TT-IN permit 10",
                                                          "set local-preference 200"]}],
        "link_actions": [{"device": "edge1", "interface": "eth1", "action": "link_up"}],
        "fw_changes": [{"device": "fw-dis", "lines": ["insert rule inet filter forward drop"]}],
    }


def test_accepts_valid_outputs_and_schema_extensions(diagnosis, proposal):
    assert validate_output("diagnosis", {**diagnosis, "model_note": {"source": "fixture"}})
    assert validate_output("remediation", proposal)
    integral_json_number = {**proposal, "link_actions": [{"device": "edge1", "interface": "eth1",
                                                          "action": "set_mtu", "value": 1400.0}]}
    assert validate_output("remediation", integral_json_number)
    assert validate_output("single", {"diagnosis": diagnosis, "proposal": proposal, "trace": []})


@pytest.mark.parametrize("update", [
    {"confidence": True},
    {"confidence": math.nan},
    {"confidence": math.inf},
    {"confidence": -0.01},
    {"confidence": 1.01},
    {"evidence": {}},
    {"root_causes": {}},
    {"root_causes": ["interface_down"]},
    {"root_causes": [{"fault_class": "unknown_fault", "device": "edge1", "interface": None}]},
    {"root_causes": [{"fault_class": "interface_down", "device": "edge1", "interface": 2}]},
])
def test_rejects_malformed_diagnosis(diagnosis, update):
    assert not validate_output("diagnosis", {**diagnosis, **update})


def test_diagnosis_requires_all_root_cause_fields(diagnosis):
    diagnosis["root_causes"] = [{"fault_class": "interface_down", "device": "edge1"}]
    assert not validate_output("diagnosis", diagnosis)


@pytest.mark.parametrize("update", [
    {"summary": None},
    {"frr_changes": {}},
    {"frr_changes": [{"device": "edge1", "lines": "configure terminal"}]},
    {"frr_changes": [{"device": [], "lines": ["router bgp 1"]}]},
    {"link_actions": {}},
    {"link_actions": [{"device": "edge1", "interface": "eth1", "action": []}]},
    {"link_actions": [{"device": "edge1", "interface": "eth1", "action": "shutdown"}]},
    {"link_actions": [{"device": "edge1", "interface": "eth1", "action": "set_mtu", "value": True}]},
    {"link_actions": [{"device": "edge1", "interface": "eth1", "action": "set_mtu", "value": 1400.5}]},
    {"link_actions": [{"device": "edge1", "interface": "eth1", "action": "set_mtu", "value": math.nan}]},
    {"fw_changes": [{"device": "fw-dis", "lines": [None]}]},
])
def test_rejects_malformed_proposal(proposal, update):
    assert not validate_output("remediation", {**proposal, **update})


def test_proposal_requires_schema_required_fields(proposal):
    del proposal["link_actions"]
    assert not validate_output("remediation", proposal)


def test_single_requires_both_valid_nested_outputs(diagnosis, proposal):
    assert not validate_output("single", {"diagnosis": diagnosis})
    assert not validate_output("single", {"diagnosis": diagnosis, "proposal": {"summary": "incomplete"}})
    assert not validate_output("single", {"diagnosis": {"confidence": 0.5}, "proposal": proposal})


def test_rejects_non_json_container_types_and_unknown_roles(diagnosis, proposal):
    assert not validate_output("diagnosis", [diagnosis])
    assert not validate_output("remediation", proposal | {"link_actions": tuple(proposal["link_actions"])})
    assert not validate_output("single", None)
    assert not validate_output("orchestrator", {"diagnosis": diagnosis, "proposal": proposal})
