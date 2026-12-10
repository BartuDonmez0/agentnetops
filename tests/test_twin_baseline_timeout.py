from types import SimpleNamespace

import pytest

from agentnetops.validation import twin
from agentnetops.validation.checks import CheckResult


@pytest.fixture
def twin_mocks(monkeypatch, tmp_path):
    calls = {"baseline": [], "apply": 0}
    intent = SimpleNamespace(lab="test", routers=["r1"])
    proposal = object()
    snapshot = {}
    topology = tmp_path / "topology.yml"
    topology.touch()

    class Runner:
        def __init__(self, lab):
            self.lab = lab

        def container(self, node):
            return f"clab-{self.lab}-{node}"

    monkeypatch.setattr(twin, "DockerRunner", Runner)
    monkeypatch.setattr(twin, "build_topology", lambda *args: tmp_path / "twin.yml")
    monkeypatch.setattr(twin, "_clab", lambda *args: None)
    monkeypatch.setattr(twin.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout="true"))
    monkeypatch.setattr(twin.shutil, "rmtree", lambda *args, **kwargs: None)
    monkeypatch.setattr(twin.netstate, "restore", lambda *args: None)
    monkeypatch.setattr(twin.netstate, "restore_switches", lambda *args: None)

    def baseline(runner, intent, *, timeout_s):
        calls["baseline"].append(timeout_s)
        # Arızalı başlangıç kaydedilir; önerinin ikizde sınanması korunur.
        return False, [CheckResult("branch9", False, "down")]

    monkeypatch.setattr(twin, "wait_healthy", baseline)

    def apply(*args):
        calls["apply"] += 1

    monkeypatch.setattr(twin.netstate, "apply", apply)
    monkeypatch.setattr(twin, "wait_stable_healthy", lambda *args, **kwargs: (True, []))
    monkeypatch.setenv("AGENTNETOPS_STATE", str(tmp_path / "state"))
    return calls, proposal, intent, topology, snapshot


@pytest.mark.parametrize("mode", ["cold", "warm"])
def test_explicit_baseline_timeout_used_without_rejecting_faulty_baseline(
        monkeypatch, twin_mocks, mode):
    calls, proposal, intent, topology, snapshot = twin_mocks
    monkeypatch.setenv("AGENTNETOPS_TWIN_MODE", mode)

    report = twin.validate(proposal, intent, topology, snapshot, converge_timeout_s=60,
                           baseline_timeout_s=300)

    assert calls["baseline"] == [300]
    assert calls["apply"] == 1
    assert report.baseline == [CheckResult("branch9", False, "down")]


@pytest.mark.parametrize(("mode", "expected"), [("cold", 20), ("warm", 30)])
def test_default_baseline_timeout_preserves_existing_cap(monkeypatch, twin_mocks, mode, expected):
    calls, proposal, intent, topology, snapshot = twin_mocks
    monkeypatch.setenv("AGENTNETOPS_TWIN_MODE", mode)

    twin.validate(proposal, intent, topology, snapshot, converge_timeout_s=60)

    assert calls["baseline"] == [expected]
    assert calls["apply"] == 1


@pytest.mark.parametrize("value", [0, -1, 1.5, "300", True])
def test_invalid_baseline_timeout_fails_before_work(monkeypatch, twin_mocks, value):
    calls, proposal, intent, topology, snapshot = twin_mocks
    monkeypatch.setenv("AGENTNETOPS_TWIN_MODE", "warm")

    with pytest.raises(ValueError, match="pozitif tam sayı"):
        twin.validate(proposal, intent, topology, snapshot, baseline_timeout_s=value)

    assert calls["baseline"] == []
    assert calls["apply"] == 0
    assert not (topology.parent / "state").exists()
