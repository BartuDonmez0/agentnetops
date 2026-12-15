from io import StringIO
from unittest.mock import patch

from rich.console import Console

from agentnetops import demo
from agentnetops.config import REPO_ROOT
from agentnetops.faults.catalog import load_catalog, select
from agentnetops.intent import Intent


def make_demo(**overrides):
    instance = demo.Demo.__new__(demo.Demo)
    instance.scenario = {"id": "S2-bgp-wrong-neighbor", "family": "bgp", **overrides}
    instance.diagnosis = None
    instance.proposal = None
    instance.policy_ok = False
    instance.twin_ok = False
    instance.last_outcome = "Henüz işlem yapılmadı."
    return instance


def test_menu_shows_scenario_stage_and_last_outcome_without_external_work(monkeypatch):
    output = StringIO()
    monkeypatch.setattr(demo, "con", Console(file=output, force_terminal=False))
    instance = make_demo(description="Yanlış BGP komşu adresi")

    with patch.object(demo, "run_checks", side_effect=AssertionError("network call")), \
         patch.object(demo, "run_agent", side_effect=AssertionError("LLM call")), \
         patch.object(demo, "DockerRunner", side_effect=AssertionError("runner call")):
        instance.show_menu("test-model")

    rendered = output.getvalue()
    assert "Yanlış BGP komşu adresi" in rendered
    assert "Arıza ve teşhis" in rendered
    assert "Henüz işlem yapılmadı." in rendered
    assert "test-model" in rendered


def test_menu_status_uses_catalog_fallback_and_gate_state():
    instance = make_demo()
    instance.diagnosis = {"root_causes": []}
    instance.proposal = object()
    instance.policy_ok = True
    instance.twin_ok = False
    instance.last_outcome = "Dijital ikiz reddetti: ikiz/BGP"

    description, stage, outcome = instance.menu_status()

    assert description == "bgp ailesinde kontrollü arıza senaryosu."
    assert stage == "Güvenlik kapıları"
    assert outcome == "Dijital ikiz reddetti: ikiz/BGP"


def test_default_scenario_exists_in_bank_catalog():
    intent = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")
    assert select(load_catalog(intent), ids=[demo.DEFAULT_SCENARIO])
