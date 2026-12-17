from types import SimpleNamespace
from unittest.mock import Mock

from agentnetops.netops.changes import Proposal
from agentnetops.orchestrator import pipeline


def test_timer_preserves_cumulative_marks_and_excludes_approval_wait(monkeypatch):
    clock = iter([100.0, 112.0, 142.0, 143.0])
    monkeypatch.setattr(pipeline, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    timer = pipeline.Timer()

    timer.mark("diagnosis")
    timer.exclude_wait(30.0)
    timer.mark("approval")
    timings = timer.snapshot()

    assert timings["diagnosis"] == 12.0
    assert timings["approval"] == 12.0
    assert timings["approval_wait_s"] == 30.0
    assert timings["machine_elapsed_s"] == 13.0


def test_validation_reports_policy_and_twin_durations_without_network(monkeypatch):
    clock = iter([5.0, 5.125, 8.0, 9.25])
    monkeypatch.setattr(pipeline, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(pipeline.policy, "check", Mock(return_value=[]))
    monkeypatch.setattr(pipeline.netstate, "capture_all", Mock(return_value={}))
    monkeypatch.setattr(
        pipeline.twin,
        "validate",
        Mock(return_value=SimpleNamespace(
            ok=True, duration_s=1.2, note="", after=[], failures=lambda: [],
        )),
    )
    intent = SimpleNamespace(routers=[])
    settings = SimpleNamespace(topology_file="topology.yml")

    ok, reasons, info = pipeline._validate(Proposal("timing test"), intent, settings, None)

    assert ok is True
    assert reasons == []
    assert info["policy_duration_s"] == 0.125
    assert info["twin_duration_s"] == 1.25


def test_stage_duration_preserves_subcentisecond_measurements(monkeypatch):
    monkeypatch.setattr(pipeline, "time", SimpleNamespace(monotonic=lambda: 100.0))
    timer = pipeline.Timer()
    timer.record("policy_1_s", 0.0012344)
    assert timer.snapshot()["policy_1_s"] == 0.001234
