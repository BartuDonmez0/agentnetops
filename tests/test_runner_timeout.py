"""Ağ ad alanı çağrılarının varsayılanı korunur; yerel sınır ayrı uygulanır."""

from types import SimpleNamespace
from unittest.mock import Mock

from agentnetops.netops import runner as runner_module
from agentnetops.netops.runner import DockerRunner


def test_netns_default_timeout_stays_unchanged(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="ok", stderr=""))
    monkeypatch.setattr(runner_module.subprocess, "run", run)

    assert DockerRunner("lab", timeout_s=20).netns("edge", ["ip", "link"]) == "ok"

    assert run.call_args.kwargs["timeout"] == 40


def test_netns_accepts_keyword_only_timeout_override(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="ok", stderr=""))
    monkeypatch.setattr(runner_module.subprocess, "run", run)

    assert DockerRunner("lab", timeout_s=20).netns("edge", ["ip", "link"], timeout_s=6) == "ok"

    assert run.call_args.kwargs["timeout"] == 6


def test_vtysh_accepts_keyword_only_timeout_override(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="ok", stderr=""))
    monkeypatch.setattr(runner_module.subprocess, "run", run)

    assert DockerRunner("lab", timeout_s=20).vtysh(
        "edge", "show ip ospf interface json", timeout_s=6,
    ) == "ok"

    assert run.call_args.kwargs["timeout"] == 6


def test_vtysh_default_timeout_stays_unchanged(monkeypatch):
    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="ok", stderr=""))
    monkeypatch.setattr(runner_module.subprocess, "run", run)

    assert DockerRunner("lab", timeout_s=20).vtysh("edge", "show ip ospf interface json") == "ok"

    assert run.call_args.kwargs["timeout"] == 20
