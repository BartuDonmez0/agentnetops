"""NOC Lab 'Olaylar' sekmesi: olay kayıtları (öncelik, SLA, zaman çizelgesi) ve dört göz onayı bekleyen
değişiklikler. Karar veren kişi web'de adı + kişisel anahtarıyla doğrulanır (state/onaycilar.yaml'da yalnız
anahtarın SHA-256 özeti durur; anahtar `agentnetops degisiklik anahtar` ile bir kez gösterilir)."""

from __future__ import annotations

import json

from ..intent import Intent
from ..netops.changes import Proposal
from ..orchestrator import change_control as cc
from ..orchestrator import incidents
from ..orchestrator.store import Store


def _store(settings) -> Store:
    return Store(settings.state_dir / "incidents" / "incidents.db")


def overview(settings) -> dict:
    st = _store(settings)
    policy = Intent.load(settings.intent_file).raw["incident"]
    incs = []
    for row in st.recent(25):
        alert = json.loads(row["alert"])
        s = incidents.sla(row, policy)
        incs.append({"id": row["id"], "priority": row["priority"], "state": row["state"],
                     "state_label": incidents.LABEL.get(row["state"], row["state"]), "owner": row["owner"],
                     "created": row["created"], "service": row["service"], "automation": row["status"],
                     "summary": alert.get("annotations", {}).get("summary") or alert.get("labels", {}).get("alertname"),
                     "regulatory": row["regulatory"], "legacy": incidents.legacy(row),
                     "sla_breach": (s["ack_breach"] or s["resolve_breach"]) and not incidents.legacy(row),
                     "timeline": [dict(e) for e in st.timeline(row["id"])][-12:]})
    changes = []
    for row in st.db.execute("SELECT * FROM changes ORDER BY id DESC LIMIT 20"):
        p = json.loads(row["proposal"])
        changes.append({"id": row["id"], "incident_id": row["incident_id"], "state": row["state"],
                        "state_label": cc.LABEL[row["state"]], "created": row["created"],
                        "requested_by": row["requested_by"], "summary": p.get("summary", ""),
                        "diff": Proposal.from_dict(p).render_diff(), "approvals": json.loads(row["approvals"]),
                        "validation": json.loads(row["validation"] or "{}").get("stage")})
    app = cc.load_approvers(settings.state_dir)
    return {"incidents": incs, "changes": changes, "rules": app["rules"],
            "approvers": {u: v.get("roles", []) for u, v in app["users"].items()},
            "metrics": incidents.metrics(st, policy)}


def _who(settings, body: dict) -> tuple[str, dict] | tuple[None, str]:
    app = cc.load_approvers(settings.state_dir)
    user, token = str(body.get("user", "")), str(body.get("token", ""))
    if not cc.verify_token(app, user, token):
        return None, "kimlik doğrulanamadı: ad ya da kişisel anahtar yanlış (agentnetops degisiklik anahtar)"
    return user, app


def decide_change(settings, body: dict) -> tuple[int, str]:
    user, app = _who(settings, body)
    if user is None:
        return 403, app
    try:
        state = cc.decide(_store(settings), settings.state_dir, int(body.get("id", 0)), user,
                          bool(body.get("approve")), str(body.get("note", ""))[:300], approvers=app)
    except (cc.ApprovalError, ValueError) as exc:
        return 409, str(exc)
    return 200, f"#{body.get('id')} → {cc.LABEL[state]}"


def incident_action(settings, body: dict) -> tuple[int, str]:
    user, app = _who(settings, body)
    if user is None:
        return 403, app
    action = str(body.get("action", ""))
    if action not in incidents.TRANSITIONS:
        return 400, f"bilinmeyen işlem: {action}"
    try:
        state = incidents.transition(_store(settings), int(body.get("id", 0)), action, user,
                                     str(body.get("note", ""))[:300])
    except (incidents.TransitionError, ValueError) as exc:
        return 409, str(exc)
    return 200, f"#{body.get('id')} → {incidents.LABEL[state]}"
