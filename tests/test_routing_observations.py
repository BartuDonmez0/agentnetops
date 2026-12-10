"""OSPF maliyet kanıtının intent ve gözlenen cihaz durumuyla eşleşmesini sınar."""

import json
from unittest.mock import Mock

import pytest

from agentnetops.agents.observations import collect_diagnosis_observations, collect_ospf_cost_observations
from agentnetops.intent import Endpoint, Intent, Link


def make_intent(*, link_cost=275, default_cost=None, managed=True):
    devices = {"r1": {"managed": managed}, "isp": {"managed": False}}
    link = Link(Endpoint("r1", "ipsec7", "192.0.2.1"),
                Endpoint("isp", "eth2", "192.0.2.2"), "192.0.2.0/30", "ospf", cost=link_cost)
    defaults = {} if default_cost is None else {"ospf_cost": default_cost}
    return Intent("lab", "eth0", devices, {}, [link], defaults=defaults)


def test_observed_ospf_cost_matches_intent():
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 275},
    }})

    got = collect_ospf_cost_observations(make_intent(), runner)

    assert got == [{"kind": "ospf_cost", "device": "r1", "interface": "ipsec7",
                    "status": "observed", "expected_cost": 275,
                    "observed_cost": 275, "cost_matches": True}]
    runner.vtysh.assert_called_once_with("r1", "show ip ospf interface json", timeout_s=6.0)


@pytest.mark.parametrize("observed", [10, 850])
def test_known_cost_drift_is_reported_without_inventing_cause(observed):
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": observed},
    }})

    got = collect_ospf_cost_observations(make_intent(), runner)

    assert got[0]["status"] == "observed"
    assert got[0]["expected_cost"] == 275
    assert got[0]["observed_cost"] == observed
    assert got[0]["cost_matches"] is False
    assert "root_cause" not in got[0]


def test_missing_intent_cost_stays_unknown_even_when_observed():
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 275},
    }})

    got = collect_ospf_cost_observations(make_intent(link_cost=None), runner)

    assert got == [{"kind": "ospf_cost", "device": "r1", "interface": "ipsec7",
                    "status": "unknown", "expected_cost": None,
                    "observed_cost": 275, "cost_matches": None,
                    "error_code": "intent_cost_unknown"}]


def test_default_ospf_cost_is_used_when_link_cost_is_unset():
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 275},
    }})

    got = collect_ospf_cost_observations(make_intent(link_cost=None, default_cost=275), runner)

    assert got[0]["expected_cost"] == 275
    assert got[0]["cost_matches"] is True


@pytest.mark.parametrize("row", [
    None,
    {"ospfEnabled": False, "cost": 275},
    {"ospfEnabled": True, "cost": True},
    {"ospfEnabled": True, "cost": 0},
])
def test_disabled_missing_or_invalid_state_is_unknown(row):
    runner = Mock()
    data = {} if row is None else {"ipsec7": row}
    runner.vtysh.return_value = json.dumps({"interfaces": data})

    got = collect_ospf_cost_observations(make_intent(), runner)

    assert got[0]["status"] == "unknown"
    assert got[0]["cost_matches"] is None
    assert got[0]["observed_cost"] is None


def test_unmanaged_devices_are_never_queried():
    intent = make_intent(managed=False)
    runner = Mock()

    assert collect_ospf_cost_observations(intent, runner) == []
    runner.vtysh.assert_not_called()


def test_read_error_does_not_echo_output():
    runner = Mock()
    runner.vtysh.side_effect = RuntimeError("secret config content")

    got = collect_ospf_cost_observations(make_intent(), runner)

    assert got[0]["status"] == "unknown"
    assert got[0]["error_code"] == "read_failed"
    assert "secret" not in json.dumps(got)


def test_cost_source_conflict_is_unknown():
    intent = make_intent(link_cost=275)
    intent.links.append(Link(Endpoint("r1", "ipsec7", "198.51.100.1"),
                             Endpoint("isp", "eth3", "198.51.100.2"),
                             "198.51.100.0/30", "ospf", cost=700))
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 275},
    }})

    got = collect_ospf_cost_observations(intent, runner)

    assert got[0]["status"] == "unknown"
    assert got[0]["expected_cost"] is None
    assert got[0]["cost_matches"] is None


def test_bool_and_integer_costs_are_not_merged_as_the_same_value():
    intent = make_intent(link_cost=1)
    intent.links.append(Link(Endpoint("r1", "ipsec7", "198.51.100.1"),
                             Endpoint("isp", "eth3", "198.51.100.2"),
                             "198.51.100.0/30", "ospf", cost=True))
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 1},
    }})

    got = collect_ospf_cost_observations(intent, runner)

    assert got[0]["status"] == "unknown"
    assert got[0]["expected_cost"] is None
    assert got[0]["cost_matches"] is None


def test_unhashable_intent_cost_is_unknown_only_for_its_interface():
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 1},
    }})

    got = collect_ospf_cost_observations(make_intent(link_cost=[1, 2]), runner)

    assert got[0]["status"] == "unknown"
    assert got[0]["expected_cost"] is None
    assert got[0]["cost_matches"] is None


def test_management_interface_is_excluded_even_when_allowlisted():
    intent = make_intent()
    intent.management_interface = "ipsec7"
    runner = Mock()

    assert collect_ospf_cost_observations(intent, runner) == []
    runner.vtysh.assert_not_called()


def test_combined_diagnosis_observations_include_ospf_cost():
    runner = Mock()
    runner.vtysh.return_value = json.dumps({"interfaces": {
        "ipsec7": {"ospfEnabled": True, "cost": 275},
    }})

    got = collect_diagnosis_observations(make_intent(), runner)

    assert [row["kind"] for row in got if row.get("kind")] == ["ospf_cost"]
