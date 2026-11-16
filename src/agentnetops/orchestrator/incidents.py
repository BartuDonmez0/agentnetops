"""Olay yönetimi (ITIL 4 olay pratiği / ISO/IEC 20000-1 8.6): öncelik, yaşam döngüsü, zaman çizelgesi, SLA ve
olay sonrası rapor. Otomasyon hattının durumu (`status`: teşhis, öneri, onay, uygulama) ayrı tutulur; burası
olayın sahibi, önceliği ve kapanışıyla ilgilenir.

    yeni ──üstlen──▶ üstlenildi ──çöz──▶ çözüldü ──kapat──▶ kapandı
      └───────────────────çöz───────────────▲   └──yeniden aç──▶ üstlenildi

Öncelik = etki × aciliyet (intent.yaml `incident`): etki alarmın iş servisinden (SLO alarmlarında `service`
etiketi) ya da türünden (güvenlik ihlali), aciliyet alarmın şiddetinden gelir. Hedefler (üstlenme / çözüm süresi)
önceliğe göre; aşılırsa SLA ihlali sayılır. LLM yok: hepsi kurala bağlı.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from .store import Store

STATES = ("yeni", "ustlenildi", "cozuldu", "kapandi")
TRANSITIONS = {
    "ustlen": ({"yeni"}, "ustlenildi"),
    "coz": ({"yeni", "ustlenildi"}, "cozuldu"),
    "kapat": ({"cozuldu"}, "kapandi"),
    "yeniden-ac": ({"cozuldu"}, "ustlenildi"),
}
LABEL = {"yeni": "yeni", "ustlenildi": "üstlenildi", "cozuldu": "çözüldü", "kapandi": "kapandı"}


class TransitionError(ValueError):
    pass


@dataclass(frozen=True)
class Classification:
    priority: str          # P1..P4
    impact: str            # yuksek | orta | dusuk
    urgency: str           # critical | warning
    service: str | None    # etkilenen iş servisi (biliniyorsa)
    regulatory: str | None  # düzenleyici bildirim notu (ör. önemli BS olayı değerlendirmesi)


def classify(alert: dict, policy: dict) -> Classification:
    labels = alert.get("labels", {})
    service = labels.get("service") or None
    urgency = labels.get("severity", "warning")
    if urgency not in ("critical", "warning"):
        urgency = "warning"
    if service and service in policy["impact"]:
        impact = policy["impact"][service]
    elif labels.get("kind") in policy.get("impact_by_kind", {}):
        impact = policy["impact_by_kind"][labels["kind"]]
    else:
        impact = policy["default_impact"]
    prio = policy["matrix"][impact][urgency]
    return Classification(prio, impact, urgency, service, policy.get("regulatory", {}).get(prio))


def open_from_alert(store: Store, alert: dict, policy: dict) -> int | None:
    """Alarmdan olay kaydı açar (aynı alarm açıkken yenisi açılmaz) ve öncelik atar."""
    iid = store.add_alert(alert.get("fingerprint", ""), alert)
    if iid is None:
        return None
    c = classify(alert, policy)
    store.update(iid, priority=c.priority, impact=c.impact, service=c.service or "", state="yeni",
                 regulatory=c.regulatory or "")
    summary = alert.get("annotations", {}).get("summary") or alert.get("labels", {}).get("alertname", "")
    store.log(iid, "alarm", "alertmanager", f"{c.priority} ({c.impact} etki, {c.urgency}): {summary}")
    if c.regulatory:
        store.log(iid, "uyari", "kural", c.regulatory)
    return iid


def transition(store: Store, iid: int, action: str, actor: str, note: str = "") -> str:
    row = store.get(iid)
    if row is None:
        raise TransitionError(f"olay #{iid} yok")
    allowed, target = TRANSITIONS[action]
    if row["state"] not in allowed:
        raise TransitionError(f"#{iid} {LABEL[row['state']]}: '{action}' yapılamaz")
    now = time.time()
    fields: dict = {"state": target}
    if action == "ustlen":
        fields.update(owner=actor, acked=now)
    elif action == "coz":
        fields["resolved"] = now
        if not row["acked"]:          # doğrudan çözülen (ör. alarm kendiliğinden temizlendi): üstlenme anı aynı
            fields["acked"] = now
    elif action == "kapat":
        fields["closed"] = now
    elif action == "yeniden-ac":
        fields["resolved"] = None
    store.update(iid, **fields)
    store.log(iid, action, actor, note)
    return target


def resolve_from_alert(store: Store, alert: dict) -> int | None:
    """Alertmanager 'resolved' gönderdi: açık olay çözüldü olarak işaretlenir (kapatmak insanın işi)."""
    row = store.db.execute("SELECT id FROM incidents WHERE fingerprint=? AND state IN ('yeni', 'ustlenildi') "
                           "ORDER BY id DESC LIMIT 1", (alert.get("fingerprint", ""),)).fetchone()
    if row is None:
        return None
    transition(store, row["id"], "coz", "alertmanager", "alarm temizlendi")
    return row["id"]


def legacy(row) -> bool:
    """SLA ölçülemeyen kayıt: olay yönetiminden önceki kapalı kayıt ya da işleyici kapalıyken biriken bayat alarm."""
    return row["status"] == "stale" or (row["state"] == "kapandi" and not row["resolved"])


def sla(row, policy: dict, now: float | None = None) -> dict:
    """Üstlenme ve çözüm sürelerinin hedefe göre durumu (dakika)."""
    now = now or time.time()
    t = policy["targets"][row["priority"]]
    ack = ((row["acked"] or now) - row["created"]) / 60
    res = ((row["resolved"] or now) - row["created"]) / 60
    return {"ack_min": round(ack, 1), "resolve_min": round(res, 1), "ack_target": t["ack_min"],
            "resolve_target": t["resolve_min"], "ack_breach": ack > t["ack_min"],
            "resolve_breach": res > t["resolve_min"]}


def metrics(store: Store, policy: dict) -> dict[str, dict]:
    """Öncelik başına MTTA / MTTR (dakika), açık olay ve SLA ihlali sayısı."""
    out: dict[str, dict] = {}
    for p in policy["targets"]:
        rows = [r for r in store.db.execute("SELECT * FROM incidents WHERE priority=?", (p,)) if not legacy(r)]
        acked = [(r["acked"] - r["created"]) / 60 for r in rows if r["acked"]]
        resolved = [(r["resolved"] - r["created"]) / 60 for r in rows if r["resolved"]]
        out[p] = {"toplam": len(rows), "acik": sum(r["state"] in ("yeni", "ustlenildi") for r in rows),
                  "mtta_dk": round(sum(acked) / len(acked), 1) if acked else None,
                  "mttr_dk": round(sum(resolved) / len(resolved), 1) if resolved else None,
                  "sla_ihlali": sum(1 for r in rows if (s := sla(r, policy)) and (s["ack_breach"] or
                                                                                    s["resolve_breach"]))}
    return out


def _ts(t: float | None) -> str:
    return time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(t)) if t else "-"


def postmortem(store: Store, iid: int, policy: dict) -> str:
    """Suçlamasız (blameless) olay sonrası rapor taslağı: zaman çizelgesi ve otomasyonun kayıtları olgulardan
    doldurulur; kök neden ve aksiyon bölümleri inceleme toplantısında tamamlanır."""
    row = store.get(iid)
    alert = json.loads(row["alert"])
    s = sla(row, policy)
    diag = json.loads(row["diagnosis"]) if row["diagnosis"] else None
    prop = json.loads(row["proposal"]) if row["proposal"] else None
    lines = [f"# Olay sonrası rapor: #{iid} {alert.get('annotations', {}).get('summary', '')}", "",
             "Suçlamasız inceleme: amaç kişiyi değil sistemi ve süreci iyileştirmek.", "",
             "## Özet", "",
             f"- Öncelik: {row['priority']} ({row['impact']} etki)  ·  Servis: {row['service'] or 'altyapı'}",
             f"- Durum: {LABEL[row['state']]}  ·  Sahibi: {row['owner'] or '-'}",
             f"- Açılış: {_ts(row['created'])}  ·  Üstlenme: {_ts(row['acked'])}  ·  Çözüm: {_ts(row['resolved'])}"
             f"  ·  Kapanış: {_ts(row['closed'])}",
             f"- Üstlenme süresi {s['ack_min']} dk (hedef {s['ack_target']}), çözüm süresi {s['resolve_min']} dk "
             f"(hedef {s['resolve_target']})" + ("  ·  **SLA ihlali**" if s["ack_breach"] or s["resolve_breach"]
                                                else ""),
             f"- Otomasyon sonucu: {row['status']}"]
    if row["regulatory"]:
        lines.append(f"- Düzenleyici: {row['regulatory']}")
    lines += ["", "## Zaman çizelgesi", "", "| zaman | olay | kim | not |", "|---|---|---|---|"]
    for e in store.timeline(iid):
        lines.append(f"| {_ts(e['ts'])} | {e['kind']} | {e['actor']} | {e['note'].replace('|', '/')} |")
    lines += ["", "## Teşhis (ajan, salt okunur araçlarla)", "",
              f"```json\n{json.dumps(diag, ensure_ascii=False, indent=2)}\n```" if diag else "Kayıt yok.",
              "", "## Değişiklik (politika + dijital ikiz + insan onayı)", "",
              f"```json\n{json.dumps(prop, ensure_ascii=False, indent=2)}\n```" if prop else "Değişiklik yapılmadı.",
              "", "## Kök neden", "", "_İnceleme toplantısında doldurulacak (5 Neden)._", "",
              "## Ne iyi gitti / ne gitmedi", "", "- ", "", "## Aksiyonlar", "", "| aksiyon | sahibi | tarih |",
              "|---|---|---|", "|  |  |  |", ""]
    return "\n".join(lines)
