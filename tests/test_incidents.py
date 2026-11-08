"""Olay yönetimi: öncelik matrisi, yaşam döngüsü, alarm temizlenince çözüm, SLA ve rapor (ağ gerekmez)."""

import time

import pytest

from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent
from agentnetops.orchestrator import incidents
from agentnetops.orchestrator.store import Store

POLICY = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml").raw["incident"]


def _alert(fp="a1", severity="critical", **labels):
    return {"fingerprint": fp, "status": "firing", "labels": {"alertname": "X", "severity": severity, **labels},
            "annotations": {"summary": "deneme"}}


def test_priority_matrix():
    assert incidents.classify(_alert(service="internet-bankaciligi"), POLICY).priority == "P1"
    assert incidents.classify(_alert(severity="warning", service="atm-otorizasyon"), POLICY).priority == "P2"
    assert incidents.classify(_alert(), POLICY).priority == "P2"                       # altyapı, critical
    assert incidents.classify(_alert(severity="warning"), POLICY).priority == "P3"
    assert incidents.classify(_alert(kind="security"), POLICY).priority == "P1"         # segmentasyon ihlali
    assert incidents.classify(_alert(service="internet-bankaciligi"), POLICY).regulatory


def test_lifecycle_and_timeline(tmp_path):
    st = Store(tmp_path / "i.db")
    iid = incidents.open_from_alert(st, _alert(service="swift"), POLICY)
    assert incidents.open_from_alert(st, _alert(service="swift"), POLICY) is None   # aynı alarm: yeni olay yok
    assert st.get(iid)["state"] == "yeni" and st.get(iid)["priority"] == "P1"
    with pytest.raises(incidents.TransitionError):
        incidents.transition(st, iid, "kapat", "noc")                                # çözülmeden kapanmaz
    incidents.transition(st, iid, "ustlen", "noc1")
    incidents.transition(st, iid, "coz", "noc1", "yedek hatta geçildi")
    incidents.transition(st, iid, "kapat", "noc1")
    row = st.get(iid)
    assert row["state"] == "kapandi" and row["owner"] == "noc1" and row["acked"] <= row["resolved"] <= row["closed"]
    kinds = [e["kind"] for e in st.timeline(iid)]
    assert kinds == ["alarm", "uyari", "ustlen", "coz", "kapat"]


def test_resolved_alert_resolves_open_incident(tmp_path):
    st = Store(tmp_path / "i.db")
    iid = incidents.open_from_alert(st, _alert(fp="z"), POLICY)
    assert incidents.resolve_from_alert(st, {"fingerprint": "z", "status": "resolved"}) == iid
    assert st.get(iid)["state"] == "cozuldu" and st.get(iid)["acked"]
    assert incidents.resolve_from_alert(st, {"fingerprint": "z"}) is None              # zaten çözüldü


def test_sla_breach_and_metrics(tmp_path):
    st = Store(tmp_path / "i.db")
    iid = incidents.open_from_alert(st, _alert(service="internet-bankaciligi"), POLICY)
    st.update(iid, created=time.time() - 3600 * 2)                                      # 2 saat önce açılmış
    s = incidents.sla(st.get(iid), POLICY)
    assert s["ack_breach"] and s["resolve_breach"]                                     # P1: 5 dk / 60 dk
    incidents.transition(st, iid, "coz", "noc")
    m = incidents.metrics(st, POLICY)["P1"]
    assert m["toplam"] == 1 and m["acik"] == 0 and m["sla_ihlali"] == 1 and m["mttr_dk"] >= 119


def test_postmortem_has_timeline_and_blameless_sections(tmp_path):
    st = Store(tmp_path / "i.db")
    iid = incidents.open_from_alert(st, _alert(service="atm-otorizasyon"), POLICY)
    incidents.transition(st, iid, "coz", "noc", "çözüldü")
    md = incidents.postmortem(st, iid, POLICY)
    for part in ("Suçlamasız", "## Zaman çizelgesi", "| coz | noc |", "## Kök neden", "## Aksiyonlar", "P1"):
        assert part in md, part


def test_old_database_is_migrated(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL, "
               "created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'new', alert TEXT NOT NULL, diagnosis TEXT, "
               "proposal TEXT, validation TEXT, result TEXT, timings TEXT, usage TEXT)")
    db.execute("INSERT INTO incidents(fingerprint, created, alert) VALUES ('f', 1, '{}')")
    db.commit()
    db.close()
    st = Store(tmp_path / "old.db")
    assert st.get(1)["state"] == "yeni" and st.get(1)["priority"] == "P3"      # otomasyonu bitmemiş: açık
    st.db.execute("UPDATE incidents SET state=NULL")
    db = sqlite3.connect(tmp_path / "old2.db")
    db.execute("CREATE TABLE incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL, "
               "created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'new', alert TEXT NOT NULL, diagnosis TEXT, "
               "proposal TEXT, validation TEXT, result TEXT, timings TEXT, usage TEXT)")
    db.execute("INSERT INTO incidents(fingerprint, created, status, alert) VALUES ('f', 1, 'applied', '{}')")
    db.commit()
    db.close()
    st2 = Store(tmp_path / "old2.db")
    assert st2.get(1)["state"] == "kapandi" and incidents.legacy(st2.get(1))
    assert incidents.metrics(st2, POLICY)["P3"]["toplam"] == 0


def test_stale_alerts_are_not_sent_to_llm(tmp_path):
    st = Store(tmp_path / "i.db")
    old = incidents.open_from_alert(st, _alert(fp="eski"), POLICY)
    st.update(old, created=time.time() - 7200)
    new = incidents.open_from_alert(st, _alert(fp="yeni"), POLICY)
    assert st.next_new()["id"] == new
    assert st.get(old)["status"] == "stale" and "bayat" in st.timeline(old)[-1]["note"]
