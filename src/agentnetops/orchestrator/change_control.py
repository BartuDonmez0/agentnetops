"""Değişiklik kontrolü (ITIL değişiklik yönetimi): dijital ikizden geçen her öneri bir değişiklik kaydı açar ve
canlı ağa ancak dört göz onayıyla uygulanır.

    onay_bekliyor ──(yeter sayıda farklı onaycı)──▶ onaylandi ──▶ uygulandi | geri_alindi | basarisiz
          └──(bir ret)──▶ reddedildi        └──(süre doldu)──▶ suresi_doldu

Onaycılar ve rolleri sunucudaki `state/onaycilar.yaml` dosyasında (depoda örneği: deploy/onaycilar.example.yaml).
Kural: en az `quorum` farklı kişi, en az biri `required_role` rolünde; değişikliği isteyen kendi değişikliğini
onaylayamaz. Web onayında kişi, dosyadaki kişisel anahtarının SHA-256 özetiyle doğrulanır (anahtar saklanmaz).
Her karar hash zincirli denetim kaydına (audit/changes.jsonl) düşer.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import yaml

from ..netops import chain
from .store import Store

OPEN = "onay_bekliyor"
LABEL = {"onay_bekliyor": "onay bekliyor", "onaylandi": "onaylandı", "reddedildi": "reddedildi",
         "uygulandi": "uygulandı", "geri_alindi": "geri alındı", "basarisiz": "başarısız",
         "suresi_doldu": "süresi doldu"}
DEFAULT_RULES = {"quorum": 2, "required_role": "ag-sorumlusu", "timeout_min": 60}


class ApprovalError(ValueError):
    pass


def load_approvers(state_dir: Path) -> dict:
    """{'users': {kullanıcı: {'roles': [...], 'token_sha256': ...}}, 'rules': {...}}"""
    f = state_dir / "onaycilar.yaml"
    data = yaml.safe_load(f.read_text()) if f.exists() else {}
    return {"users": data.get("users") or {}, "rules": {**DEFAULT_RULES, **(data.get("rules") or {})}}


def _audit(state_dir: Path, **rec) -> None:
    chain.append(state_dir / "audit" / "changes.jsonl", {"ts": time.time(), **rec})


def create(store: Store, state_dir: Path, incident_id: int | None, proposal: dict, validation: dict,
           requested_by: str = "agentnetops") -> int:
    cur = store.db.execute(
        "INSERT INTO changes(incident_id, created, requested_by, proposal, validation, state, approvals) "
        "VALUES (?, ?, ?, ?, ?, ?, '[]')",
        (incident_id, time.time(), requested_by, json.dumps(proposal, ensure_ascii=False),
         json.dumps(validation, ensure_ascii=False, default=str), OPEN))
    cid = cur.lastrowid
    _audit(state_dir, change=cid, event="olusturuldu", actor=requested_by, incident=incident_id,
           summary=proposal.get("summary", ""), devices=sorted({c["device"] for k in ("frr_changes", "fw_changes",
                                                                                     "link_actions")
                                                                for c in proposal.get(k) or []}))
    if incident_id:
        store.log(incident_id, "degisiklik", requested_by,
                  f"değişiklik #{cid} onaya sunuldu: {proposal.get('summary', '')}")
    return cid


def get(store: Store, cid: int):
    return store.db.execute("SELECT * FROM changes WHERE id=?", (cid,)).fetchone()


def verify_token(approvers: dict, user: str, token: str) -> bool:
    want = (approvers["users"].get(user) or {}).get("token_sha256", "")
    return bool(want) and hmac.compare_digest(want, hashlib.sha256(token.encode()).hexdigest())


def decide(store: Store, state_dir: Path, cid: int, user: str, approve: bool, note: str = "",
           approvers: dict | None = None) -> str:
    """Bir onaycının kararı. Yeni durumu döner. Kural ihlalinde ApprovalError."""
    approvers = approvers or load_approvers(state_dir)
    rules, users = approvers["rules"], approvers["users"]
    row = get(store, cid)
    if row is None:
        raise ApprovalError(f"değişiklik #{cid} yok")
    if row["state"] != OPEN:
        raise ApprovalError(f"#{cid} {LABEL[row['state']]}: karar verilemez")
    if user not in users:
        raise ApprovalError(f"{user} onaycı değil (state/onaycilar.yaml)")
    if user == row["requested_by"]:
        raise ApprovalError("değişikliği isteyen kendi değişikliğini onaylayamaz")
    votes = json.loads(row["approvals"])
    if any(v["user"] == user for v in votes):
        raise ApprovalError(f"{user} bu değişiklik için zaten karar verdi (dört göz: farklı kişiler)")
    votes.append({"user": user, "roles": users[user].get("roles", []), "approve": approve, "ts": time.time(),
                  "note": note})
    yes = [v for v in votes if v["approve"]]
    state = OPEN
    if not approve:
        state = "reddedildi"
    elif len(yes) >= rules["quorum"] and any(rules["required_role"] in v["roles"] for v in yes):
        state = "onaylandi"
    store.db.execute("UPDATE changes SET approvals=?, state=? WHERE id=?",
                     (json.dumps(votes, ensure_ascii=False), state, cid))
    _audit(state_dir, change=cid, event="onay" if approve else "ret", actor=user, roles=users[user].get("roles", []),
           note=note, state=state)
    if row["incident_id"]:
        store.log(row["incident_id"], "degisiklik", user, f"#{cid} {'onay' if approve else 'ret'}"
                  + (f": {note}" if note else "") + (f" → {LABEL[state]}" if state != OPEN else ""))
    return state


def finish(store: Store, state_dir: Path, cid: int, state: str, detail: str = "") -> None:
    store.db.execute("UPDATE changes SET state=?, finished=? WHERE id=?", (state, time.time(), cid))
    _audit(state_dir, change=cid, event=state, actor="agentnetops", detail=detail)
    row = get(store, cid)
    if row["incident_id"]:
        store.log(row["incident_id"], "degisiklik", "agentnetops",
                  f"#{cid} {LABEL[state]}" + (f": {detail}" if detail else ""))


def wait_decision(store: Store, state_dir: Path, cid: int, timeout_s: float | None = None,
                  poll_s: float = 2.0) -> str:
    """Onay ya da ret gelene kadar bekler (CLI ve web aynı kaydı günceller)."""
    rules = load_approvers(state_dir)["rules"]
    deadline = time.monotonic() + (timeout_s if timeout_s is not None else rules["timeout_min"] * 60)
    while True:
        state = get(store, cid)["state"]
        if state != OPEN:
            return state
        if time.monotonic() >= deadline:
            finish(store, state_dir, cid, "suresi_doldu", "onay süresi içinde karar verilmedi")
            return "suresi_doldu"
        time.sleep(poll_s)
