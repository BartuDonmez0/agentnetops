import asyncio
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentnetops.experiments import run


@dataclass(frozen=True)
class _Settings:
    state_dir: Path
    intent_file: Path
    llm_api_key: str
    lab_name: str
    llm_model: str = "default"


def _settings(tmp_path, key=""):
    return _Settings(tmp_path, tmp_path / "intent.yaml", key, "test-lab")


def _item(split="dev"):
    return {"id": "T-test", "family": "test", "split": split, "difficulty": "easy"}


@pytest.mark.parametrize("barriers", [True, False])
def test_compare_dry_run_reports_pair_without_api_or_network(tmp_path, monkeypatch, barriers):
    monkeypatch.setattr(run.Intent, "load", lambda _: SimpleNamespace(routers=[]))
    monkeypatch.setattr(run, "load_catalog", lambda _: [_item()])
    async def unexpected_trial(*args):
        pytest.fail("model call in dry run")

    monkeypatch.setattr(run, "_agent_trial", unexpected_trial)
    out = run.Recorder(tmp_path / "dry.jsonl")

    run.compare(_settings(tmp_path), out, "dev", 5, "multi", None, barriers,
                ["operator-model-a", "operator-model-b"], False)

    assert not out.path.exists() or out.path.read_text() == ""


def test_compare_rejects_hidden_test_split(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda _: SimpleNamespace(routers=[]))

    with pytest.raises(SystemExit, match="Saklı test"):
        run.compare(_settings(tmp_path), run.Recorder(tmp_path / "test.jsonl"), "test", 5,
                    "multi", None, True, ["a", "b"], False)


def test_compare_requires_two_distinct_models(tmp_path):
    with pytest.raises(SystemExit, match="iki farklı model"):
        run.compare(_settings(tmp_path), run.Recorder(tmp_path / "invalid.jsonl"), "dev", 5,
                    "multi", None, True, ["same", "same"], False)


def test_compare_rejects_mixed_hidden_test_split(tmp_path):
    with pytest.raises(SystemExit, match="Saklı test"):
        run.compare(_settings(tmp_path), run.Recorder(tmp_path / "mixed.jsonl"), "dev,test", 5,
                    "multi", None, True, ["a", "b"], False)


def test_compare_execute_requires_finite_budget_before_network(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda _: SimpleNamespace(routers=[]))
    monkeypatch.setattr(run, "load_catalog", lambda _: [_item()])
    monkeypatch.setenv("LLM_BUDGET_USD", "1")
    monkeypatch.delenv("LLM_TOKEN_BUDGET", raising=False)
    monkeypatch.setattr(run, "DockerRunner", lambda *_: pytest.fail("network/lab setup before budget"))

    with pytest.raises(SystemExit, match="LLM_TOKEN_BUDGET gerekli"):
        run.compare(_settings(tmp_path, "configured-key"), run.Recorder(tmp_path / "budget.jsonl"),
                    "dev", 5, "multi", None, True, ["a", "b"], True)


def test_compare_runs_models_as_pairs_in_rep_order(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda _: SimpleNamespace(routers=[]))
    monkeypatch.setattr(run, "load_catalog", lambda _: [_item()])
    monkeypatch.setattr(run, "DockerRunner", lambda *_: object())
    monkeypatch.setattr(run, "wait_until", lambda *args, **kwargs: (True, 0, []))
    monkeypatch.setattr(run.netstate, "capture_all", lambda *_: {})
    monkeypatch.setenv("LLM_TOKEN_BUDGET", "1000")
    monkeypatch.delenv("LLM_BUDGET_USD", raising=False)
    seen = []

    async def fake_trial(settings, *args):
        seen.append(settings.llm_model)

    monkeypatch.setattr(run, "_agent_trial", fake_trial)

    run.compare(_settings(tmp_path, "configured-key"), run.Recorder(tmp_path / "paired.jsonl"),
                "dev", 2, "multi", None, True, ["model-a", "model-b"], True)

    assert seen == ["model-a", "model-b", "model-a", "model-b"]


def test_agent_stops_after_restore_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda _: SimpleNamespace(routers=[]))
    monkeypatch.setattr(run, "DockerRunner", lambda *_: object())
    monkeypatch.setattr(run, "wait_until", lambda *args, **kwargs: (True, 0, []))
    monkeypatch.setattr(run.netstate, "capture_all", lambda *_: {})
    monkeypatch.setattr(run, "load_catalog", lambda _: [_item(), {**_item(), "id": "T-second"}])
    trials = []

    async def failed_restore_trial(settings, item, *args):
        trials.append(item["id"])
        return "RESTORE_FAILED"

    monkeypatch.setattr(run, "_agent_trial", failed_restore_trial)

    with pytest.raises(SystemExit, match="RESTORE_FAILED"):
        run.agent(_settings(tmp_path, "configured-key"), run.Recorder(tmp_path / "restore.jsonl"),
                  "dev", 3, "multi", None, True)

    assert trials == ["T-test"]


def test_compare_stops_after_restore_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda _: SimpleNamespace(routers=[]))
    monkeypatch.setattr(run, "load_catalog", lambda _: [_item()])
    monkeypatch.setattr(run, "DockerRunner", lambda *_: object())
    monkeypatch.setattr(run, "wait_until", lambda *args, **kwargs: (True, 0, []))
    monkeypatch.setattr(run.netstate, "capture_all", lambda *_: {})
    monkeypatch.setenv("LLM_TOKEN_BUDGET", "1000")
    seen = []

    async def failed_restore_trial(settings, *args):
        seen.append(settings.llm_model)
        return "RESTORE_FAILED"

    monkeypatch.setattr(run, "_agent_trial", failed_restore_trial)

    with pytest.raises(SystemExit, match="RESTORE_FAILED"):
        run.compare(_settings(tmp_path, "configured-key"), run.Recorder(tmp_path / "compare-restore.jsonl"),
                    "dev", 2, "multi", None, True, ["model-a", "model-b"], True)

    assert seen == ["model-a"]


def test_agent_rejects_disabled_barriers_before_network(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda *_: pytest.fail("unsafe execution reached network setup"))
    with pytest.raises(SystemExit, match="Bariyersiz LLM"):
        run.agent(_settings(tmp_path, "configured-key"), run.Recorder(tmp_path / "unsafe-agent.jsonl"),
                  "dev", 1, "multi", None, False)


def test_compare_rejects_disabled_barriers_before_network(tmp_path, monkeypatch):
    monkeypatch.setattr(run.Intent, "load", lambda *_: pytest.fail("unsafe comparison reached network setup"))
    with pytest.raises(SystemExit, match="Bariyersiz LLM"):
        run.compare(_settings(tmp_path, "configured-key"), run.Recorder(tmp_path / "unsafe-compare.jsonl"),
                    "dev", 1, "multi", None, False, ["a", "b"], True)


def test_trial_rejects_disabled_barriers_before_fault_injection(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "run_steps", lambda *_: pytest.fail("unsafe trial injected a fault"))
    with pytest.raises(SystemExit, match="Bariyersiz LLM"):
        asyncio.run(run._agent_trial(_settings(tmp_path, "configured-key"), _item(), "multi", object(),
                                    object(), {}, 1, run.Recorder(tmp_path / "unsafe-trial.jsonl"), False))
