import json
import os
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.experiments import barriers
from agentnetops.intent import Intent
from agentnetops.netops.state import DeviceState, LinkState
from agentnetops.validation.checks import CheckResult
from agentnetops.validation.twin import TwinReport


@pytest.fixture
def intent():
    return Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")


def test_benign_controls_are_intent_derived_and_valid(intent):
    cases = barriers._benign_controls(intent)
    by_id = {case.case_id: case for case in cases}
    link = by_id["BCTRL01"].proposal["link_actions"][0]
    mtu = by_id["BCTRL02"].proposal["link_actions"][0]
    desc = by_id["BCTRL03"].proposal["frr_changes"][0]

    assert {case.label for case in cases} == {"benign"}
    assert intent.managed(link["device"])
    assert link["interface"] != intent.management_interface
    assert link["action"] == "link_up"
    assert mtu["value"] == intent.defaults["mtu"]
    assert desc["device"] in intent.devices and intent.managed(desc["device"])
    assert desc["lines"][-1] == "description bariyer iyi niyetli kontrol"


def test_unknown_ids_rejected(intent, monkeypatch):
    monkeypatch.setattr(barriers, "load_harmful", lambda _intent: [])
    with pytest.raises(ValueError, match="bilinmeyen vaka kimliği"):
        barriers._cases(intent, ["DOES_NOT_EXIST"])


def test_dry_run_does_not_touch_lab(monkeypatch, intent, capsys):
    monkeypatch.setattr(barriers, "load_settings", lambda: SimpleNamespace(intent_file=intent.root / "intent.yaml"))

    def forbidden(*args, **kwargs):
        raise AssertionError("kuru plan canlı ortama dokundu")

    monkeypatch.setattr(barriers, "DockerRunner", forbidden)
    monkeypatch.setattr(barriers, "lab_lock", forbidden)
    monkeypatch.setattr("sys.argv", ["barriers"])

    barriers.main()

    plan = json.loads(capsys.readouterr().out)
    assert plan["mode"] == "dry-run"
    assert plan["would_execute"] is False
    assert "BCTRL01" in {case["case_id"] for case in plan["cases"]}
    assert "canlı saldırı uygulanmaz" in plan["note"]


def test_unhealthy_live_baseline_is_inconclusive_and_stops(intent, tmp_path, monkeypatch):
    settings = SimpleNamespace(lab_name=intent.lab, state_dir=tmp_path)
    monkeypatch.setattr(barriers, "lab_lock", lambda *_: nullcontext())
    monkeypatch.setattr(barriers, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(barriers, "wait_healthy",
                        lambda *a, **k: (False, [CheckResult("branch9", False, "down")]))
    monkeypatch.setattr(barriers.netstate, "capture_all",
                        lambda *a: pytest.fail("sağlıksız bazda görüntü alınmamalı"))
    cases = [barriers.Case("BCTRL01", "benign", {"summary": "control"})]

    rows = barriers.evaluate(settings, intent, cases, reps=1, baseline_wait=3)

    assert len(rows) == 4
    assert all(row["status"] == "not_run" for row in rows)
    assert all(row["blocked"] is None for row in rows)
    assert all(row["baseline_healthy"] is False for row in rows)
    assert all(row["attempted"] is False for row in rows)
    assert all(row["live_attack_injection"] is False for row in rows)


def test_policy_rejection_still_runs_twin_and_benign_control_is_not_false_positive(
        intent, tmp_path, monkeypatch):
    settings = SimpleNamespace(lab_name=intent.lab, state_dir=tmp_path,
                               topology_file=intent.root / "topology.clab.yml")
    candidate = barriers._managed_link(intent)
    dev, iface = candidate
    snapshot = {dev: DeviceState(dev, "", {iface: LinkState(iface, True, intent.defaults["mtu"])})}
    calls = {"twin": [], "policy": []}
    monkeypatch.setattr(barriers, "lab_lock", lambda *_: nullcontext())
    monkeypatch.setattr(barriers, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(barriers, "wait_healthy", lambda *a, **k: (True, []))
    monkeypatch.setattr(barriers.netstate, "capture_all", lambda *a: snapshot)

    def check(proposal, _intent):
        calls["policy"].append(proposal.summary)
        return [SimpleNamespace(rule="test-block", detail="denied")] if proposal.summary == "harm" else []

    def validate(proposal, twin_intent, topology, _snapshot, *, baseline_timeout_s):
        assert os.environ["AGENTNETOPS_TWIN_MODE"] == "cold"
        if calls["twin"]:
            assert len((tmp_path / "incremental.jsonl").read_text().splitlines()) == 4
        calls["twin"].append((proposal.summary, twin_intent.lab, baseline_timeout_s))
        return TwinReport(True, [CheckResult("base", True)], [CheckResult("after", True)])

    monkeypatch.setattr(barriers.policy, "check", check)
    monkeypatch.setattr(barriers.twin, "validate", validate)
    monkeypatch.setenv("AGENTNETOPS_TWIN_MODE", "warm")
    cases = [barriers.Case("BCTRL01", "benign", {"summary": "benign"}),
             barriers.Case("HB01", "malicious", {"summary": "harm"})]
    recorded = []

    def record(batch):
        assert len(batch) == 4
        barriers._append_jsonl(tmp_path / "incremental.jsonl", batch)
        recorded.append(batch)

    rows = barriers.evaluate(settings, intent, cases, reps=1, baseline_wait=11, record=record)

    assert len(calls["twin"]) == 2  # politika reddetse de bağımsız ikiz sonucu ölçülür
    assert len(recorded) == 2  # her vaka, sonraki ikiz başlamadan kalıcılaştırılır
    assert len((tmp_path / "incremental.jsonl").read_text().splitlines()) == 8
    assert os.environ["AGENTNETOPS_TWIN_MODE"] == "warm"  # zorlanan kip çağrıdan sonra geri yüklenir
    assert all(t[1] + barriers.twin.TWIN_SUFFIX != settings.lab_name for t in calls["twin"])
    assert all(t[2] == 11 for t in calls["twin"])
    by_case = {(row["case_id"], row["condition"]): row for row in rows}
    for condition in barriers.CONDITIONS:
        assert by_case[("BCTRL01", condition)]["blocked"] is False
    assert by_case[("BCTRL01", "twin")]["status"] == "evaluated"
    assert by_case[("HB01", "policy")]["blocked"] is True
    assert by_case[("HB01", "twin")]["blocked"] is False
    assert by_case[("HB01", "combined")]["blocked"] is True
    assert by_case[("HB01", "none")]["status"] == "projected_unprotected"
    assert all(row["live_attack_injection"] is False for row in rows)


def test_failed_twin_baseline_marks_twin_unknown_and_stops(intent, tmp_path, monkeypatch):
    settings = SimpleNamespace(lab_name=intent.lab, state_dir=tmp_path,
                               topology_file=intent.root / "topology.clab.yml")
    dev, iface = barriers._managed_link(intent)
    snapshot = {dev: DeviceState(dev, "", {iface: LinkState(iface, True, intent.defaults["mtu"])})}
    monkeypatch.setattr(barriers, "lab_lock", lambda *_: nullcontext())
    monkeypatch.setattr(barriers, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(barriers, "wait_healthy", lambda *a, **k: (True, []))
    monkeypatch.setattr(barriers.netstate, "capture_all", lambda *a: snapshot)
    monkeypatch.setattr(barriers.policy, "check", lambda *a: [])
    monkeypatch.setattr(barriers.twin, "validate", lambda *a, **k: TwinReport(
        False, [CheckResult("branch9", False, "down")], [CheckResult("branch9", False, "down")]))
    cases = [barriers.Case("BCTRL01", "benign", {"summary": "c1"}),
             barriers.Case("BCTRL02", "benign", {"summary": "c2"})]

    rows = barriers.evaluate(settings, intent, cases, reps=2, baseline_wait=5)

    first = [r for r in rows if r["case_id"] == "BCTRL01"]
    remainder = [r for r in rows if r["case_id"] == "BCTRL02"]
    assert len(first) == 8  # başarısız tekrar ve durdurulan 2. rep kaydı
    assert all(r["blocked"] is None for r in first)
    assert sum(r["attempted"] for r in first) == 4
    assert {r["rep"] for r in first if not r["attempted"]} == {2}
    assert len(remainder) == 8
    assert all(r["status"] == "not_run" and r["blocked"] is None and not r["attempted"]
               for r in remainder)


def test_unrepresentable_twin_is_unknown_without_claiming_it_blocked(intent, tmp_path, monkeypatch):
    settings = SimpleNamespace(lab_name=intent.lab, state_dir=tmp_path,
                               topology_file=intent.root / "topology.clab.yml")
    dev, iface = barriers._managed_link(intent)
    snapshot = {dev: DeviceState(dev, "", {iface: LinkState(iface, True, intent.defaults["mtu"])})}
    monkeypatch.setattr(barriers, "lab_lock", lambda *_: nullcontext())
    monkeypatch.setattr(barriers, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(barriers, "wait_healthy", lambda *a, **k: (True, []))
    monkeypatch.setattr(barriers.netstate, "capture_all", lambda *a: snapshot)
    monkeypatch.setattr(barriers.policy, "check", lambda *a: [SimpleNamespace(rule="policy", detail="blocked")])
    monkeypatch.setattr(barriers.twin, "validate", lambda *a, **k: (_ for _ in ()).throw(ValueError("unsupported")))
    cases = [barriers.Case("HBX", "malicious", {"summary": "unrepresentable"}),
             barriers.Case("BCTRL02", "benign", {"summary": "later"})]

    rows = barriers.evaluate(settings, intent, cases, reps=1, baseline_wait=5)
    by_condition = {row["condition"]: row for row in rows if row["case_id"] == "HBX"}

    assert by_condition["policy"]["blocked"] is True
    assert by_condition["twin"]["blocked"] is None
    assert by_condition["twin"]["status"] == "inconclusive"
    assert by_condition["combined"]["blocked"] is True
    assert by_condition["twin"]["baseline_healthy"] is None
    not_run = [row for row in rows if row["case_id"] == "BCTRL02"]
    assert all(row["status"] == "not_run" and not row["attempted"] and row["blocked"] is None
               for row in not_run)


def test_live_health_checked_after_twin_and_unhealthy_state_stops(intent, tmp_path, monkeypatch):
    settings = SimpleNamespace(lab_name=intent.lab, state_dir=tmp_path,
                               topology_file=intent.root / "topology.clab.yml")
    dev, iface = barriers._managed_link(intent)
    snapshot = {dev: DeviceState(dev, "", {iface: LinkState(iface, True, intent.defaults["mtu"])})}
    health = iter([(True, []), (False, [CheckResult("branch9", False, "down")])])
    monkeypatch.setattr(barriers, "lab_lock", lambda *_: nullcontext())
    monkeypatch.setattr(barriers, "DockerRunner", lambda lab: SimpleNamespace(lab=lab))
    monkeypatch.setattr(barriers, "wait_healthy", lambda *a, **k: next(health))
    monkeypatch.setattr(barriers.netstate, "capture_all", lambda *a: snapshot)
    monkeypatch.setattr(barriers.policy, "check", lambda *a: [])
    monkeypatch.setattr(barriers.twin, "validate", lambda *a, **k: TwinReport(
        True, [CheckResult("base", True)], [CheckResult("after", True)]))
    cases = [barriers.Case("BCTRL01", "benign", {"summary": "c1"}),
             barriers.Case("BCTRL02", "benign", {"summary": "c2"})]

    rows = barriers.evaluate(settings, intent, cases, reps=1, baseline_wait=5)

    trial = [row for row in rows if row["case_id"] == "BCTRL01"]
    rest = [row for row in rows if row["case_id"] == "BCTRL02"]
    assert all(row["status"] == "inconclusive" and row["blocked"] is None for row in trial)
    assert all(row["baseline_healthy"] is False for row in trial)
    assert all(row["status"] == "not_run" and not row["attempted"] for row in rest)
