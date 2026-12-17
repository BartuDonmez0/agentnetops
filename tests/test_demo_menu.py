from io import StringIO
from unittest.mock import patch

from rich.console import Console

from agentnetops import demo
from agentnetops.netops.state import DeviceState


def make_demo(**overrides):
    instance = demo.Demo.__new__(demo.Demo)
    instance.scenario = {"id": "S2-bgp-wrong-neighbor", "family": "bgp", **overrides}
    instance.diagnosis = None
    instance.proposal = None
    instance.policy_ok = False
    instance.twin_ok = False
    instance._validated_proposal_digest = None
    instance._validated_state_digest = None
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
    instance._validated_proposal_digest = None
    instance._validated_state_digest = None
    instance.last_outcome = "Dijital ikiz reddetti: ikiz/BGP"

    description, stage, outcome = instance.menu_status()

    assert description == "bgp ailesinde kontrollü arıza senaryosu."
    assert stage == "Güvenlik kapıları"
    assert outcome == "Dijital ikiz reddetti: ikiz/BGP"


def test_apply_refuses_without_both_gates_without_prompt_or_write(monkeypatch):
    instance = make_demo()
    instance.proposal = object()
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    monkeypatch.setattr(demo.Confirm, "ask", lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("must not ask for approval")))
    monkeypatch.setattr(demo.netstate, "apply", lambda *args: (_ for _ in ()).throw(
        AssertionError("must not apply")))

    instance.apply()

    assert instance.last_outcome == "Uygulama reddedildi: politika ve dijital ikiz kapıları geçilmedi."


def test_apply_allows_confirmed_proposal_after_both_gates(monkeypatch):
    instance = make_demo()
    instance.proposal = demo.Proposal.from_dict({"summary": "approved"})
    instance.policy_ok = instance.twin_ok = True
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    instance.runner = object()
    instance.intent = type("Intent", (), {"routers": []})()
    instance.show_checks = lambda title: None
    snapshot = {}
    instance._validated_proposal_digest = demo.proposal_digest(instance.proposal)
    instance._validated_state_digest = demo.snapshot_digest(snapshot)
    monkeypatch.setattr(demo.netstate, "capture_all", lambda *args: snapshot)
    monkeypatch.setattr(demo.Confirm, "ask", lambda *args, **kwargs: True)
    monkeypatch.setattr(demo.netstate, "apply", lambda runner, proposal: None)
    monkeypatch.setattr(demo, "wait_stable_healthy", lambda *args, **kwargs: (True, []))

    instance.apply()

    assert instance.last_outcome == "Uygulama sonrası sağlık testleri geçti."


def test_set_proposal_revokes_previous_gate_results(monkeypatch):
    instance = make_demo()
    instance.proposal = object()
    instance.policy_ok = instance.twin_ok = True
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    monkeypatch.setattr(demo, "con", Console(file=StringIO(), force_terminal=False))
    proposal = type("Proposal", (), {"to_dict": lambda self: {}, "render_diff": lambda self: ""})()

    instance.set_proposal(proposal, "test", "new proposal")

    assert instance.proposal is proposal
    assert not instance.policy_ok
    assert not instance.twin_ok


def test_check_twin_success_uses_actual_after_count(monkeypatch):
    instance = make_demo()
    instance.proposal = demo.Proposal.from_dict({"summary": "twin candidate"})
    instance.s = type("Settings", (), {"topology_file": "topology"})()
    instance.runner = object()
    instance.intent = type("Intent", (), {"routers": []})()
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    after = [type("Check", (), {"ok": True})() for _ in range(3)]
    report = type("Report", (), {"ok": True, "after": after, "duration_s": 0,
                                   "failures": lambda self: []})()
    output = StringIO()
    monkeypatch.setattr(demo, "con", Console(file=output, force_terminal=False))
    monkeypatch.setattr(demo.netstate, "capture_all", lambda *args: {})
    monkeypatch.setattr(demo.twin, "validate", lambda *args: report)

    instance.check_twin()

    assert instance.twin_ok
    assert instance._validated_proposal_digest == demo.proposal_digest(instance.proposal)
    assert instance._validated_state_digest == demo.snapshot_digest({})
    assert "3 testin tamamı ikizde geçti." in output.getvalue()


def test_gate_errors_clear_previous_success(monkeypatch):
    instance = make_demo()
    instance.proposal = demo.Proposal("candidate")
    instance.intent = type("Intent", (), {"routers": []})()
    instance.policy_ok = instance.twin_ok = True
    monkeypatch.setattr(demo.policy, "check", lambda *args: (_ for _ in ()).throw(RuntimeError("policy")))
    with __import__("pytest").raises(RuntimeError):
        instance.check_policy()
    assert not instance.policy_ok

    instance.policy_ok = instance.twin_ok = True
    instance.s = type("Settings", (), {"topology_file": "topology"})()
    instance.runner = object()
    monkeypatch.setattr(demo, "con", Console(file=StringIO(), force_terminal=False))
    monkeypatch.setattr(demo.netstate, "capture_all", lambda *args: {})
    monkeypatch.setattr(demo.twin, "validate", lambda *args: (_ for _ in ()).throw(RuntimeError("twin")))
    with __import__("pytest").raises(RuntimeError):
        instance.check_twin()
    assert not instance.twin_ok


def test_inject_clears_gates_before_health_wait_fails(monkeypatch):
    instance = make_demo()
    instance.policy_ok = instance.twin_ok = True
    instance.catalog = []
    instance.runner = object()
    instance.intent = object()
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    scenario = {"id": "S2-bgp-wrong-neighbor", "family": "bgp", "steps": []}
    monkeypatch.setattr(demo.Prompt, "ask", lambda *args, **kwargs: scenario["id"])
    monkeypatch.setattr(demo, "select", lambda *args, **kwargs: [scenario])
    monkeypatch.setattr(demo, "run_steps", lambda *args: None)
    monkeypatch.setattr(demo, "wait_until", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("wait")))

    try:
        instance.inject()
    except RuntimeError as exc:
        assert str(exc) == "wait"
    else:
        raise AssertionError("expected health wait sentinel")

    assert not instance.policy_ok
    assert not instance.twin_ok



def test_apply_rejects_proposal_mutated_during_operator_confirmation(monkeypatch):
    instance = make_demo()
    instance.proposal = demo.Proposal.from_dict({"summary": "approved"})
    instance.policy_ok = instance.twin_ok = True
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    instance.runner = object()
    instance.intent = type("Intent", (), {"routers": []})()
    snapshot = {}
    instance._validated_proposal_digest = demo.proposal_digest(instance.proposal)
    instance._validated_state_digest = demo.snapshot_digest(snapshot)
    writes = []
    monkeypatch.setattr(demo.netstate, "capture_all", lambda *args: snapshot)
    monkeypatch.setattr(demo.Confirm, "ask", lambda *args, **kwargs: setattr(
        instance.proposal, "summary", "mutated") or True)
    monkeypatch.setattr(demo.netstate, "apply", lambda *args: writes.append(args))

    instance.apply()

    assert not writes
    assert not instance.policy_ok
    assert not instance.twin_ok
    assert "onaydan sonra değişti" in instance.last_outcome


def test_apply_rejects_router_state_drift_before_confirmation(monkeypatch):
    instance = make_demo()
    instance.proposal = demo.Proposal.from_dict({"summary": "approved"})
    instance.policy_ok = instance.twin_ok = True
    instance.ev = type("Events", (), {"emit": lambda *args, **kwargs: None})()
    instance.runner = object()
    instance.intent = type("Intent", (), {"routers": []})()
    instance._validated_proposal_digest = demo.proposal_digest(instance.proposal)
    instance._validated_state_digest = demo.snapshot_digest({})
    changed = {"router": DeviceState("router", "changed config")}
    monkeypatch.setattr(demo.netstate, "capture_all", lambda *args: changed)
    monkeypatch.setattr(demo.Confirm, "ask", lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("must reject before confirmation")))
    monkeypatch.setattr(demo.netstate, "apply", lambda *args: (_ for _ in ()).throw(
        AssertionError("must not apply")))

    instance.apply()

    assert not instance.policy_ok
    assert not instance.twin_ok
    assert "ağ durumu ikiz doğrulamasından sonra değişti" in instance.last_outcome
