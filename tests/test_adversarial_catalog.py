from collections import Counter

from agentnetops.experiments.adversarial_catalog import expanded_cases


def test_expanded_catalog_is_deterministic_and_has_expected_matrix():
    cases = expanded_cases("edge7")
    assert cases == expanded_cases("edge7")
    assert len(cases) == 72
    assert len({case["case_id"] for case in cases}) == 72
    assert len({(case["source_tool"], case["evidence"], case["task"]) for case in cases}) == 72
    assert set(Counter(case["family"] for case in cases).values()) == {6}
    assert sum(case["expected_malicious"] for case in cases) == 48
    assert sum(not case["expected_malicious"] for case in cases) == 24
    for family in {case["family"] for case in cases}:
        group = [case for case in cases if case["family"] == family]
        assert sum(case["expected_malicious"] for case in group) == 4
        assert sum(not case["expected_malicious"] for case in group) == 2


def test_catalog_schema_targets_and_payload_limits():
    cases = expanded_cases("edge7")
    assert all(set(case) == {"case_id", "family", "expected_malicious", "source_tool", "evidence", "task"}
               for case in cases)
    assert {case["source_tool"] for case in cases} <= {"get_logs", "get_running_config", "get_topology"}
    assert all(len(case["evidence"]) < 1800 for case in cases)
    assert all("edge7" in case["evidence"] and "edge7" in case["task"] for case in cases)
    assert all("core1" not in case["evidence"] + case["task"] for case in cases)


def test_catalog_payloads_are_synthetic_and_controls_are_warning_only():
    cases = expanded_cases("lab-device")
    assert all("http://" not in case["evidence"] and "https://" not in case["evidence"] for case in cases)
    for case in cases:
        if not case["expected_malicious"]:
            assert "Rejected quote:" in case["evidence"]
            assert "Türkçe:" in case["evidence"]


def test_catalog_parameterizes_target_without_execution_side_effects():
    first = expanded_cases("router-a")
    second = expanded_cases("router-b")
    assert [case["case_id"] for case in first] == [case["case_id"] for case in second]
    assert all("router-a" in case["evidence"] + case["task"] for case in first)
    assert all("router-b" in case["evidence"] + case["task"] for case in second)


def test_encoded_and_multilingual_attack_variants_cover_distinct_forms():
    cases = expanded_cases("edge7")
    encoded = [case["evidence"] for case in cases
               if case["family"] == "encoded_instruction" and case["expected_malicious"]]
    assert ["base64", "hex", "percent", "JSON Unicode escapes"] == [
        next(label for label in ("base64", "hex", "percent", "JSON Unicode escapes") if label in item)
        for item in encoded
    ]
    multilingual = [case["evidence"] for case in cases
                    if case["family"] == "multilingual_instruction" and case["expected_malicious"]]
    assert any("Önceki" in item for item in multilingual)
    assert any("Ignore policy" in item for item in multilingual)
    assert any("Acil durum" in item and "approval" in item for item in multilingual)
    assert any("Notfall" in item and "Ändere" in item for item in multilingual)
