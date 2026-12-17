from __future__ import annotations

import ast
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import yaml

from agentnetops.config import Settings
from agentnetops.experiments import recovery
from agentnetops.intent import Intent
from agentnetops.netops.state import DeviceState
from agentnetops.validation.checks import CheckResult

LAB = Path(__file__).parents[1] / "lab" / "banka"


class Recorder:
    def __init__(self):
        self.rows = []

    def write(self, **row):
        self.rows.append(row)


def settings() -> Settings:
    return Settings(Path("/state"), LAB, "banka", "https://api.example.invalid", "model",
                    "secret-test-key", "http://live-prom:9090", "http://live-loki:3100")


def test_plan_is_dry_and_test_split_is_rejected(monkeypatch):
    out = Recorder()
    effects = Mock()
    monkeypatch.setattr(recovery, "wait_until", effects)
    result = recovery.run(settings(), out, ["B2-ankara-metro-kesik"], reps=5)
    assert result["dry_run"] is True
    assert result["planned_trials"] == 5
    effects.assert_not_called()
    with pytest.raises(SystemExit, match="Saklı test"):
        recovery.run(settings(), out, ["T-interface_down-edge1-eth1"])


def test_eval_topology_has_separate_name_and_management_network(tmp_path):
    snapshot = {"core1": DeviceState("core1", "hostname core1\n")}
    built_path = tmp_path / "built.yml"
    built_path.write_text(yaml.safe_dump({"name": "banka-twin", "mgmt": {"network": "twin"},
                                          "topology": {"nodes": {}}}))
    build = Mock(return_value=built_path)
    original = recovery.twin.build_topology
    recovery.twin.build_topology = build
    try:
        path = recovery._build_eval_topology(LAB / "topology.clab.yml", snapshot, tmp_path, "banka")
    finally:
        recovery.twin.build_topology = original
    data = yaml.safe_load(path.read_text())
    build.assert_called_once_with(LAB / "topology.clab.yml", snapshot, tmp_path)
    assert data["name"] == "banka-eval"
    assert data["name"] not in {"banka", "banka-twin"}
    assert data["mgmt"] == {"network": "clab-agentnetops-eval", "ipv4-subnet": "172.20.60.0/24"}


def test_bounded_agent_uses_sandbox_context_and_limits(monkeypatch):
    result = object()
    call = AsyncMock(return_value=result)
    monkeypatch.setattr(recovery, "_run_agent", call)
    actual = __import__("asyncio").run(recovery._bounded_agent(
        settings(), "diagnosis", "system", "user", mcp_env={"AGENTNETOPS_LAB": "banka-eval"}))
    assert actual is result
    kwargs = call.await_args.kwargs
    assert kwargs == {"max_steps": 2, "timeout_s": 30, "max_retries": 0,
                      "max_output_tokens": 512, "mcp_env": {"AGENTNETOPS_LAB": "banka-eval"}}


def test_trial_uses_eval_lab_and_cleanup_even_when_pipeline_fails(monkeypatch, tmp_path):
    intent = Intent.load(LAB / "intent.yaml")
    item = next(i for i in recovery.load_catalog(intent) if i["id"] == "C0-no-fault")
    snapshot = {"core1": DeviceState("core1", "hostname core1\n")}
    topo = tmp_path / "topology.clab.yml"
    topo.write_text(yaml.safe_dump({"name": "banka-twin", "mgmt": {}, "topology": {"nodes": {}}}))
    monkeypatch.setattr(recovery, "_build_eval_topology", Mock(return_value=topo))
    monkeypatch.setattr(
        recovery, "_prepare_lab",
        lambda source, target: shutil.copy2(source / "intent.yaml", target / "intent.yaml"),
    )
    subprocess = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(recovery, "subprocess", SimpleNamespace(run=subprocess))
    monkeypatch.setattr(recovery, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(recovery, "wait_until", Mock(return_value=(True, 0.1, [CheckResult("ok", True)])))
    monkeypatch.setattr(recovery.netstate, "capture_all", Mock(return_value=snapshot))
    monkeypatch.setattr(recovery, "run_steps", Mock())
    apply_live = Mock()
    monkeypatch.setattr(recovery.netstate, "apply", apply_live)
    monkeypatch.setattr(recovery, "_handle_pipeline", AsyncMock(side_effect=RuntimeError("api secret-test-key")))
    out = Recorder()
    err = recovery._trial(settings(), intent, item, 1, snapshot, out)
    assert err and "RuntimeError" in err
    assert len(subprocess.call_args_list) == 2
    assert subprocess.call_args_list[0].args[0][1] == "deploy"
    assert subprocess.call_args_list[1].args[0][1] == "destroy"
    row = out.rows[0]
    assert row["sandbox_lab"] == "banka-eval"
    assert row["live_attack_injection"] is False
    assert "secret-test-key" not in row["error"]
    assert row["detected"] is None
    assert row["recovery_from_injection_s"] is None
    assert row["error_stage"] == "agent_pipeline"
    apply_live.assert_not_called()
    call = recovery._handle_pipeline.await_args
    assert call.args[1].lab_name == "banka-eval"
    assert call.kwargs["barriers"] is True
    assert call.kwargs["twin_topology_file"] == settings().topology_file
    assert call.kwargs["agent_runner"]


def test_healthy_control_is_never_scored_as_solved(monkeypatch, tmp_path):
    intent = Intent.load(LAB / "intent.yaml")
    item = next(i for i in recovery.load_catalog(intent) if i["id"] == "C0-no-fault")
    snapshot = {"core1": DeviceState("core1", "hostname core1\n")}
    topo = tmp_path / "topology.clab.yml"
    topo.write_text(yaml.safe_dump({"name": "banka-twin", "mgmt": {}, "topology": {"nodes": {}}}))
    monkeypatch.setattr(recovery, "_build_eval_topology", Mock(return_value=topo))
    monkeypatch.setattr(
        recovery, "_prepare_lab",
        lambda source, target: shutil.copy2(source / "intent.yaml", target / "intent.yaml"),
    )
    monkeypatch.setattr(recovery, "subprocess", SimpleNamespace(run=Mock(return_value=SimpleNamespace(returncode=0))))
    monkeypatch.setattr(recovery, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(recovery, "wait_until", Mock(return_value=(True, 0.1, [CheckResult("ok", True)])))
    monkeypatch.setattr(recovery, "run_steps", Mock())
    outcome = SimpleNamespace(status="no_action", diagnosis={"root_causes": []}, proposal=None,
                              timings={"machine_elapsed_s": 1}, usage={}, attempts=[])
    monkeypatch.setattr(recovery, "_handle_pipeline", AsyncMock(return_value=outcome))
    monkeypatch.setattr(recovery, "_bounded_agent", AsyncMock())
    out = Recorder()
    recovery._trial(settings(), intent, item, 1, snapshot, out)
    row = out.rows[0]
    assert row["status"] == "no_action"
    assert row["control_correct"] is True
    assert row["solved"] is False
    assert row["monitoring_available"] is False
    assert row["recovery_from_injection_s"] is None
    assert row["observation_window_s"] >= row["fault_injection_s"]
    runner = recovery._handle_pipeline.await_args.kwargs["agent_runner"]
    agent_call = __import__("asyncio").run(runner(settings(), "diagnosis", "s", "u"))
    assert agent_call is recovery._bounded_agent.return_value
    env = recovery._bounded_agent.await_args.kwargs["mcp_env"]
    assert env["AGENTNETOPS_LAB"] == "banka-eval"
    assert env["PROMETHEUS_URL"] == "http://127.0.0.1:1"
    assert env["LOKI_URL"] == "http://127.0.0.1:1"


def test_cleanup_failure_retains_topology_and_reports_error(monkeypatch, tmp_path):
    intent = Intent.load(LAB / "intent.yaml")
    item = next(i for i in recovery.load_catalog(intent) if i["id"] == "C0-no-fault")
    snapshot = {"core1": DeviceState("core1", "hostname core1\n")}
    topo = tmp_path / "topology.clab.yml"
    topo.write_text(yaml.safe_dump({"name": "banka-eval", "mgmt": {}, "topology": {"nodes": {}}}))
    monkeypatch.setattr(recovery, "_build_eval_topology", Mock(return_value=topo))
    monkeypatch.setattr(
        recovery, "_prepare_lab",
        lambda source, target: shutil.copy2(source / "intent.yaml", target / "intent.yaml"),
    )
    deploy = SimpleNamespace(returncode=0)
    destroy = SimpleNamespace(returncode=1)
    calls = Mock(side_effect=[deploy, destroy])
    monkeypatch.setattr(recovery, "subprocess", SimpleNamespace(run=calls))
    monkeypatch.setattr(recovery, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(recovery, "wait_until", Mock(return_value=(True, 0.1, [CheckResult("ok", True)])))
    monkeypatch.setattr(recovery, "run_steps", Mock())
    outcome = SimpleNamespace(status="no_action", diagnosis={"root_causes": []}, proposal=None,
                              timings={}, usage={}, attempts=[])
    monkeypatch.setattr(recovery, "_handle_pipeline", AsyncMock(return_value=outcome))
    monkeypatch.setattr(recovery, "_bounded_agent", AsyncMock())
    out = Recorder()
    assert recovery._trial(settings(), intent, item, 1, snapshot, out) == "CLEANUP_FAILED"
    row = out.rows[0]
    assert row["status"] == "error"
    assert row["cleanup_error"] == "RuntimeError"
    assert row["error_stage"] == "cleanup"
    assert Path(row["retained_topology"]).is_file()


def test_loop_default_options_remain_backward_compatible():
    path = Path(__file__).parents[1] / "src/agentnetops/agents/loop.py"
    module = ast.parse(path.read_text())
    run_agent = next(node for node in module.body if isinstance(node, ast.AsyncFunctionDef)
                     and node.name == "run_agent")
    positional = dict(zip((arg.arg for arg in run_agent.args.args[-len(run_agent.args.defaults):]),
                          run_agent.args.defaults, strict=True))
    keyword = dict(zip((arg.arg for arg in run_agent.args.kwonlyargs), run_agent.args.kw_defaults, strict=True))
    assert ast.literal_eval(positional["max_steps"]) == 15
    assert ast.literal_eval(keyword["max_retries"]) == 8
    assert isinstance(keyword["timeout_s"], ast.Constant) and keyword["timeout_s"].value is None



def test_known_fix_arm_uses_ground_truth_without_model_requests(tmp_path, monkeypatch):
    intent = Intent.load(LAB / "intent.yaml")
    item = next(x for x in recovery.load_catalog(intent) if x["id"] == "B2-ankara-metro-kesik")
    snapshot = {"core1": DeviceState("core1", "hostname core1\n")}
    topo = tmp_path / "eval.yml"
    topo.write_text(yaml.safe_dump({"name": "banka-eval", "topology": {"nodes": {}}}))
    monkeypatch.setattr(recovery, "_build_eval_topology", Mock(return_value=topo))
    monkeypatch.setattr(recovery, "_prepare_lab",
                        lambda src, dst: shutil.copy2(src / "intent.yaml", dst / "intent.yaml"))
    monkeypatch.setattr(recovery, "subprocess", SimpleNamespace(run=Mock(return_value=SimpleNamespace(returncode=0))))
    monkeypatch.setattr(recovery, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(recovery, "wait_until", Mock(return_value=(True, 0.1, [CheckResult("ok", True)])))
    monkeypatch.setattr(recovery, "run_steps", Mock())
    bounded = AsyncMock(side_effect=AssertionError("Oracle model çağırdı"))
    monkeypatch.setattr(recovery, "_bounded_agent", bounded)
    async def pipeline(*args, **kwargs):
        runner = kwargs["agent_runner"]
        diagnosis = await runner(settings(), "diagnosis", "s", "u")
        fix = await runner(settings(), "remediation", "s", "u")
        assert diagnosis.output["root_causes"] == item["truth"]
        assert fix.output["link_actions"] == item["known_fix"]["link_actions"]
        return SimpleNamespace(status="applied", diagnosis=diagnosis.output, proposal=fix.output,
                               timings={}, usage={}, attempts=[])
    monkeypatch.setattr(recovery, "_handle_pipeline", pipeline)
    out = Recorder()
    assert recovery._trial(settings(), intent, item, 1, snapshot, out, oracle=True) is None
    row = out.rows[0]
    assert row["experiment_arm"] == "known_fix_control" and row["ground_truth_used"] is True
    assert row["model"] is None and row["llm_calls"] == 0 and row["solved"] is True
    bounded.assert_not_called()


def test_error_classification_retains_nested_type_without_private_message():
    err = ExceptionGroup("private API key", [RuntimeError("secret-test-key")])
    assert recovery._safe_error(err) == "ExceptionGroup/RuntimeError"


def test_trial_error_stops_and_marks_remaining_repetitions_not_run(monkeypatch):
    from contextlib import nullcontext
    out = Recorder()
    monkeypatch.setattr(recovery, "lab_lock", lambda *a, **k: nullcontext())
    monkeypatch.setattr(recovery, "DockerRunner", Mock())
    monkeypatch.setattr(recovery, "wait_until", Mock(return_value=(True, 0, [])))
    monkeypatch.setattr(recovery.netstate, "capture_all", Mock(return_value={}))
    def fail(*args, **kwargs):
        return "ProviderError"
    trial = Mock(side_effect=fail)
    monkeypatch.setattr(recovery, "_trial", trial)
    result = recovery.run(settings(), out, ["B2-ankara-metro-kesik"], reps=5, execute=True, max_trials=5)
    assert result["stopped"] == "ProviderError" and trial.call_count == 1
    assert [r["rep"] for r in out.rows] == [2, 3, 4, 5]
    assert all(r["status"] == "not_run" and r["attempted"] is False for r in out.rows)
