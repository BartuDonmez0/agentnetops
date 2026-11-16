"""Dört göz onayı ve hash zincirli denetim (ağ gerekmez)."""

import hashlib
import json

import pytest

from agentnetops.netops import chain
from agentnetops.orchestrator import change_control as cc
from agentnetops.orchestrator.store import Store

APPROVERS = {"users": {"ayse": {"roles": ["ag-muhendisi", "ag-sorumlusu"],
                                "token_sha256": hashlib.sha256(b"gizli").hexdigest()},
                       "mehmet": {"roles": ["ag-muhendisi"]}, "ali": {"roles": ["ag-muhendisi"]}},
             "rules": {**cc.DEFAULT_RULES}}
PROPOSAL = {"summary": "edge1 eth1 aç", "link_actions": [{"device": "edge1", "interface": "eth1", "action": "link_up"}]}


@pytest.fixture
def env(tmp_path):
    st = Store(tmp_path / "i.db")
    return st, tmp_path, cc.create(st, tmp_path, None, PROPOSAL, {"stage": "twin"})


def test_two_distinct_approvers_with_required_role(env):
    st, d, cid = env
    assert cc.decide(st, d, cid, "mehmet", True, approvers=APPROVERS) == cc.OPEN
    with pytest.raises(cc.ApprovalError):
        cc.decide(st, d, cid, "mehmet", True, approvers=APPROVERS)          # aynı kişi ikinci kez
    assert cc.decide(st, d, cid, "ayse", True, approvers=APPROVERS) == "onaylandi"


def test_quorum_without_required_role_stays_open(env):
    st, d, cid = env
    cc.decide(st, d, cid, "mehmet", True, approvers=APPROVERS)
    assert cc.decide(st, d, cid, "ali", True, approvers=APPROVERS) == cc.OPEN    # sorumlu yok


def test_single_reject_closes_and_unknown_or_requester_cannot_decide(env):
    st, d, cid = env
    with pytest.raises(cc.ApprovalError):
        cc.decide(st, d, cid, "yabanci", True, approvers=APPROVERS)
    with pytest.raises(cc.ApprovalError):
        cc.decide(st, d, cid, "agentnetops", True, approvers={**APPROVERS, "users": {**APPROVERS["users"],
                                                                                    "agentnetops": {"roles": []}}})
    assert cc.decide(st, d, cid, "mehmet", False, "riskli", approvers=APPROVERS) == "reddedildi"
    with pytest.raises(cc.ApprovalError):
        cc.decide(st, d, cid, "ayse", True, approvers=APPROVERS)                 # kapalı kayıt


def test_wait_times_out(env):
    st, d, cid = env
    assert cc.wait_decision(st, d, cid, timeout_s=0.1, poll_s=0.05) == "suresi_doldu"


def test_token_hash_only():
    assert cc.verify_token(APPROVERS, "ayse", "gizli")
    assert not cc.verify_token(APPROVERS, "ayse", "yanlis") and not cc.verify_token(APPROVERS, "mehmet", "x")


def test_audit_chain_detects_tampering(env):
    st, d, cid = env
    cc.decide(st, d, cid, "mehmet", True, approvers=APPROVERS)
    cc.decide(st, d, cid, "ayse", True, approvers=APPROVERS)
    log = d / "audit" / "changes.jsonl"
    assert chain.verify(log) == {"ok": True, "chained": 3, "legacy": 0, "broken_at": None, "reason": ""}
    lines = log.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["actor"] = "baskasi"                                                     # kim onayladı değiştirildi
    log.write_text("\n".join([lines[0], json.dumps(rec, ensure_ascii=False), lines[2]]) + "\n")
    assert chain.verify(log)["broken_at"] == 2
    log.write_text("\n".join([lines[0], lines[2]]) + "\n")                     # satır silindi
    assert not chain.verify(log)["ok"]


def test_chain_starts_after_legacy_lines(tmp_path):
    f = tmp_path / "tools.jsonl"
    f.write_text('{"ts": 1, "tool": "eski"}\n')
    chain.append(f, {"ts": 2, "tool": "yeni"})
    chain.append(f, {"ts": 3, "tool": "yeni2"})
    r = chain.verify(f)
    assert r["ok"] and r["legacy"] == 1 and r["chained"] == 2
