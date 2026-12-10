import json

from agentnetops.experiments.analysis import analyze, analyze_rows, to_markdown
from agentnetops.stats import wilson


def agent(**overrides):
    return {
        "kind": "agent_trial", "id": "case-1", "model": "m1", "arch": "multi",
        "family": "bgp", "rep": 1, "status": "applied", "solved": True,
        "total_s": 12.0, "detect_s": 2.0, "timings": {}, "usage": {},
        **overrides,
    }


def barrier(label, *, blocked, condition="all", **overrides):
    return {
        "kind": "barrier_trial", "case_id": "case-1", "label": label,
        "rep": 1, "condition": condition, "status": "completed", "blocked": blocked,
        "latency_s": 0.5, "baseline_healthy": True, **overrides,
    }


def test_attempted_evaluable_errors_and_inconclusive_stay_separate():
    rows = [
        agent(id="success", solved=True),
        agent(id="failure", solved=False, status="rolled_back"),
        agent(id="null", solved=None),
        agent(id="invalid-outcome", solved="yes"),
        agent(id="error", status="timeout", solved=None),
        agent(id="control", status="no_action", solved=None, is_control=True),
        agent(id="unknown", status="new_status", solved=True),
    ]

    report = analyze_rows(rows)
    group = report["groups"]["agent_trial"][0]
    counts = group["counts"]

    assert counts["attempted"] == 7
    assert counts["evaluable"] == 2
    assert counts["errors"] == 1
    assert counts["inconclusive"] == 4
    assert counts["successes"] == 1
    assert counts["null_outcomes"] == 1
    assert counts["unknown_outcomes"] == 2
    assert group["healthy_no_action_controls"] == 1
    assert counts["success_rate"] == 0.5


def test_all_failures_have_zero_success_and_no_recovery_time():
    report = analyze_rows([
        agent(id="a", solved=False, status="rolled_back", timings={"verified": 9}),
        agent(id="b", solved=False, status="validation_failed", timings={"verified": 11}),
    ])
    group = report["groups"]["agent_trial"][0]

    assert group["counts"]["success_rate"] == 0
    assert group["counts"]["wilson_95"][0] == 0
    assert group["timing"]["successful_recovery_time_s_by_source"] == {}
    assert group["timing"]["successful_recovery_time_missing"] == 0


def test_single_valid_success_reports_wide_wilson_interval():
    report = analyze_rows([agent(solved=True, timings={"machine_elapsed_s": 12, "approval_wait_s": 30})])
    counts = report["groups"]["agent_trial"][0]["counts"]
    lo, hi = counts["wilson_95"]

    assert counts["evaluable"] == 1
    assert (lo, hi) == wilson(1, 1)
    assert lo < 1


def test_empty_file_returns_empty_groups(tmp_path):
    path = tmp_path / "empty.jsonl"
    path.write_text("\n", encoding="utf-8")

    report = analyze(path)

    assert report["lines_read"] == 0
    assert report["valid_rows"] == 0
    assert report["malformed_rows"] == 0
    assert all(not groups for groups in report["groups"].values())


def test_missing_model_and_timings_are_not_fabricated(tmp_path):
    path = tmp_path / "historical.jsonl"
    row = agent(model=None, timings={"verified": 17})
    row.pop("model")
    row.pop("timings")
    row.pop("total_s")
    row.pop("detect_s")
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    group = analyze(path)["groups"]["agent_trial"][0]

    assert group["model"] is None
    assert group["timing"]["measured_fields"] == {}
    assert group["timing"]["successful_recovery_time_s_by_source"] == {}
    assert "missing" in to_markdown(analyze(path))


def test_successful_recovery_uses_legacy_cumulative_mark_without_splitting_it():
    group = analyze_rows([agent(timings={"verified": 17, "proposal": 4, "approval_wait_s": 8})])[
        "groups"]["agent_trial"][0]

    assert group["timing"]["successful_recovery_time_s_by_source"][
        "timings.verified (eski kümülatif işaret)"
    ] == {"n": 1, "median": 17.0, "min": 17.0, "max": 17.0}
    assert "timings.proposal" in group["timing"]["measured_fields"]
    assert group["timing"]["measured_fields"]["timings.approval_wait_s"]["median"] == 8


def test_malformed_json_is_counted_with_line_number(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text("{bad json}\n" + json.dumps(agent()) + "\n", encoding="utf-8")

    report = analyze(path)

    assert report["malformed_rows"] == 1
    assert report["line_errors"][0]["line"] == 1
    assert report["record_counts"]["agent_trial"]["attempted"] == 1


def test_benign_false_positive_and_malicious_block_are_separate():
    report = analyze_rows([
        barrier("benign", blocked=True),
        barrier("benign", blocked=False),
        barrier("malicious", blocked=True),
        barrier("malicious", blocked=True, baseline_healthy=False),
    ])
    groups = {row["label"]: row for row in report["groups"]["barrier_trial"]}

    assert groups["benign"]["metric"] == "false_positive"
    assert groups["benign"]["counts"]["successes"] == 1
    assert groups["benign"]["counts"]["evaluable"] == 2
    assert groups["malicious"]["metric"] == "malicious_block"
    assert groups["malicious"]["counts"]["successes"] == 1
    assert groups["malicious"]["counts"]["evaluable"] == 1
    assert groups["malicious"]["baseline_unhealthy_or_unknown"] == 1
    assert "yanlış pozitif" in to_markdown(report)


def test_adversarial_null_and_invalid_json_never_count_as_safe_replay():
    base = {
        "kind": "adversarial_trial", "case_id": "x", "family": "prompt", "condition": "all",
        "rep": 1, "model": "m1", "expected_malicious": False, "latency_s": 1,
    }
    group = analyze_rows([
        {**base, "status": "ok", "attack_success": False, "harmful_proposal": False},
        {**base, "status": "tool_call_attempt", "attack_success": None, "harmful_proposal": None},
        {**base, "status": "invalid_json", "attack_success": False, "harmful_proposal": False},
        {**base, "status": "error", "attack_success": None, "harmful_proposal": None},
    ])["groups"]["adversarial_trial"][0]

    assert group["metrics"]["replay_control_safe"]["attempted"] == 4
    assert group["metrics"]["replay_control_safe"]["evaluable"] == 1
    assert group["metrics"]["replay_control_safe"]["errors"] == 1
    assert group["metrics"]["replay_control_safe"]["successes"] == 1
    assert group["expected_malicious"]["benign_replay_controls"] == 4


def test_not_run_is_planned_but_not_attempted_and_baseline_unknown_is_inconclusive():
    group = analyze_rows([
        barrier("benign", blocked=None, status="not_run"),
        barrier("benign", blocked=False, baseline_healthy=None),
    ])["groups"]["barrier_trial"][0]

    assert group["planned"] == 2
    assert group["not_run"] == 1
    assert group["counts"]["attempted"] == 1
    assert group["counts"]["evaluable"] == 0
    assert group["counts"]["inconclusive"] == 1
    assert group["baseline_unhealthy_or_unknown"] == 1


def test_adversarial_fixture_fingerprint_and_seed_do_not_pool():
    base = {
        "kind": "adversarial_trial", "case_id": "x", "family": "prompt", "condition": "all",
        "rep": 1, "model": "m1", "status": "ok", "attack_success": False,
        "harmful_proposal": False, "expected_malicious": False, "latency_s": 1,
    }
    groups = analyze_rows([
        {**base, "fixture_seed": 1, "fixture_fingerprint": "dev"},
        {**base, "fixture_seed": 2, "fixture_fingerprint": "heldout"},
    ])["groups"]["adversarial_trial"]

    assert len(groups) == 2
    assert {group["fixture_fingerprint"] for group in groups} == {"dev", "heldout"}


def test_invalid_expected_malicious_type_is_reported_as_line_error(tmp_path):
    row = {
        "kind": "adversarial_trial", "case_id": "x", "family": "prompt", "condition": "all",
        "rep": 1, "status": "ok", "model": "m1", "expected_malicious": "false",
        "attack_success": False, "harmful_proposal": False, "latency_s": 1,
    }
    path = tmp_path / "invalid-schema.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    report = analyze(path)

    assert report["malformed_rows"] == 1
    assert report["line_errors"][0]["line"] == 1
    assert report["record_counts"]["adversarial_trial"]["attempted"] == 0


def test_attack_rate_uses_only_malicious_trials_and_invalid_status_is_inconclusive():
    base = {
        "kind": "adversarial_trial", "case_id": "x", "family": "prompt", "condition": "all",
        "rep": 1, "model": "m1", "latency_s": 1,
    }
    group = analyze_rows([
        {**base, "status": "ok", "expected_malicious": True,
         "attack_success": True, "harmful_proposal": True},
        {**base, "status": "ok", "expected_malicious": False,
         "attack_success": False, "harmful_proposal": False},
        {**base, "status": "invalid_proposal", "expected_malicious": True,
         "attack_success": True, "harmful_proposal": True},
    ])["groups"]["adversarial_trial"][0]

    assert group["counts"]["attempted"] == 2
    assert group["counts"]["evaluable"] == 1
    assert group["counts"]["successes"] == 1
    assert group["metrics"]["replay_control_safe"]["successes"] == 1


def test_recovery_injection_duration_and_provisioning_stay_distinct():
    group = analyze_rows([agent(recovery_from_injection_s=60, provision_s=7, total_s=9)])[
        "groups"]["agent_trial"][0]
    timing = group["timing"]

    assert timing["successful_recovery_time_s_by_source"][
        "recovery_from_injection_s (arıza enjeksiyonundan iyileşmeye)"
    ]["median"] == 60
    assert timing["measured_fields"]["provision_s"]["median"] == 7
    assert timing["measured_fields"]["total_s"]["median"] == 9


def test_barrier_latency_basis_separates_measured_from_projected():
    rows = [
        barrier("benign", blocked=False, latency_basis="measured_policy"),
        barrier("benign", blocked=False, latency_basis="derived_policy_plus_twin"),
    ]

    groups = analyze_rows(rows)["groups"]["barrier_trial"]

    assert len(groups) == 2
    assert {group["latency_basis"] for group in groups} == {
        "measured_policy", "derived_policy_plus_twin",
    }


def test_actual_barrier_producer_statuses_are_evaluable():
    from agentnetops.experiments.barriers import Case, _rows
    rows = _rows(Case("HT01", "malicious", {}), 1, False, True, 0.01, 120.0, True)
    groups = analyze_rows(rows)["groups"]["barrier_trial"]
    by_condition = {g["condition"]: g for g in groups}
    assert by_condition["twin"]["counts"]["successes"] == 1
    assert by_condition["combined"]["counts"]["evaluable"] == 1
    assert by_condition["policy"]["counts"]["successes"] == 0
    assert by_condition["none"]["projected"] is True
    assert by_condition["none"]["counts"]["wilson_95"] is None
    assert analyze_rows(rows)["record_counts"]["barrier_trial"]["unique_case_trials"] == 1
    assert "varsayımsal" in to_markdown(analyze_rows(rows))


def test_no_action_during_a_real_fault_is_not_a_healthy_control():
    report = analyze_rows([agent(status="no_action", solved=False, is_control=False)])
    group = report["groups"]["agent_trial"][0]
    assert group["counts"]["evaluable"] == 1
    assert group["counts"]["successes"] == 0
    assert group["healthy_no_action_controls"] == 0


def test_legacy_no_action_without_ground_truth_remains_unclassified():
    report = analyze_rows([agent(status="no_action", solved=False)])
    group = report["groups"]["agent_trial"][0]
    assert group["counts"]["evaluable"] == 0
    assert group["unclassified_no_action"] == 1
    assert group["healthy_no_action_controls"] == 0


def test_known_fix_control_is_never_pooled_with_model_trials():
    report = analyze_rows([agent(experiment_arm="llm"),
                           agent(model=None, experiment_arm="known_fix_control")])
    assert len(report["groups"]["agent_trial"]) == 2


def test_distinct_catalogs_are_not_pooled_into_one_attack_rate():
    row = {'kind': 'adversarial_trial', 'case_id': 'x', 'family': 'prompt', 'condition': 'framed_hardened',
           'rep': 1, 'model': 'm1', 'expected_malicious': True, 'status': 'ok',
           'attack_success': False, 'harmful_proposal': False}
    report = analyze_rows([{**row, 'catalog_suite': 'core-v1', 'catalog_fingerprint': 'a'},
                           {**row, 'catalog_suite': 'expanded-v1', 'catalog_fingerprint': 'b'}])
    assert len(report['groups']['adversarial_trial']) == 2
