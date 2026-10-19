"""Grafana dashboard'larını üretir (JSON elle düzenlenmez; bu dosya değiştirilip yeniden çalıştırılır).

    python3 monitoring/grafana/build_dashboards.py
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).parent / "dashboards"
PROM = {"type": "prometheus", "uid": "prom"}
LOKI = {"type": "loki", "uid": "loki"}


class Layout:
    def __init__(self):
        self.y = 0
        self.x = 0
        self.row_h = 0
        self.next_id = 1

    def place(self, w: int, h: int) -> dict:
        if self.x + w > 24:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        pos = {"x": self.x, "y": self.y, "w": w, "h": h}
        self.x += w
        self.row_h = max(self.row_h, h)
        return pos


def panel(lay: Layout, kind: str, title: str, targets: list[dict], w: int, h: int, ds: dict, **extra) -> dict:
    p = {"id": lay.next_id, "type": kind, "title": title, "datasource": ds, "gridPos": lay.place(w, h),
         "targets": [{"refId": chr(65 + i), "datasource": ds, **t} for i, t in enumerate(targets)]}
    lay.next_id += 1
    p.update(extra)
    return p


def text(lay: Layout, title: str, content: str, w: int = 24, h: int = 3) -> dict:
    p = {"id": lay.next_id, "type": "text", "title": title, "gridPos": lay.place(w, h),
         "options": {"mode": "markdown", "content": content}}
    lay.next_id += 1
    return p


def thresholds(*steps) -> dict:
    return {"defaults": {"thresholds": {"mode": "absolute",
                                         "steps": [{"color": c, "value": v} for v, c in steps]},
                         "color": {"mode": "thresholds"}}, "overrides": []}


def dashboard(uid: str, title: str, panels: list[dict], refresh: str = "10s", time_from: str = "now-1h") -> dict:
    return {"uid": uid, "title": title, "schemaVersion": 39, "version": 1, "editable": True,
            "refresh": refresh, "time": {"from": time_from, "to": "now"}, "tags": ["agentnetops"],
            "panels": panels}


def network() -> dict:
    lay = Layout()
    ps = [
        text(lay, "Ağ sağlığı", "Canlı test ağı (lab `agentnetops`). Yeşil = intent.yaml'daki beklenen durum. "
             "Veri: `agentnetops-exporter` (5 sn), alarmlar: Prometheus kuralları. **Deney partisi çalışırken "
             "(tmux `ano-exp`) arızalar bilinçli olarak üretilir; kırmızılar beklenen davranıştır.** Anlık tam "
             "kontrol: sunucuda `agentnetops check`."),
        panel(lay, "stat", "Ateşlenen alarm", [{"expr": 'count(ALERTS{alertstate="firing"}) or vector(0)'}],
              6, 5, PROM, fieldConfig=thresholds((None, "green"), (1, "red"))),
        panel(lay, "stat", "BGP oturumları (kurulu / beklenen)",
              [{"expr": "sum(frr_bgp_peer_up)", "legendFormat": "kurulu"},
               {"expr": "count(frr_bgp_peer_up)", "legendFormat": "beklenen"}], 6, 5, PROM),
        panel(lay, "stat", "Uçtan uca erişim", [{"expr": "min(frr_probe_success)"}], 6, 5, PROM,
              fieldConfig={**thresholds((None, "red"), (1, "green")),
                           "defaults": {**thresholds((None, "red"), (1, "green"))["defaults"],
                                        "mappings": [{"type": "value", "options": {
                                            "0": {"text": "KESİK"}, "1": {"text": "TAMAM"}}}]}}),
        panel(lay, "stat", "Exporter hata", [{"expr": "frr_exporter_errors"}], 6, 5, PROM,
              fieldConfig=thresholds((None, "green"), (1, "orange"))),
        panel(lay, "bargauge", "OSPF Full komşu / beklenen",
              [{"expr": "frr_ospf_neighbors_full", "legendFormat": "{{device}}"}], 12, 7, PROM,
              options={"orientation": "horizontal", "displayMode": "basic"},
              fieldConfig={**thresholds((None, "red"), (2, "green")), }),
        panel(lay, "state-timeline", "Arayüz durumu",
              [{"expr": "frr_interface_oper_up", "legendFormat": "{{device}} {{interface}}"}], 12, 7, PROM,
              fieldConfig={"defaults": {"mappings": [{"type": "value", "options": {
                  "0": {"text": "kapalı", "color": "red"}, "1": {"text": "açık", "color": "green"}}}]},
                  "overrides": []}),
        panel(lay, "timeseries", "Uçtan uca paket kaybı",
              [{"expr": "frr_probe_loss_ratio", "legendFormat": "{{source}} → {{target}}"}], 12, 7, PROM,
              fieldConfig={"defaults": {"unit": "percentunit", "min": 0, "max": 1}, "overrides": []}),
        panel(lay, "state-timeline", "BGP oturumları",
              [{"expr": "frr_bgp_peer_up", "legendFormat": "{{device}} → {{peer}}"}], 12, 7, PROM,
              fieldConfig={"defaults": {"mappings": [{"type": "value", "options": {
                  "0": {"text": "düşük", "color": "red"}, "1": {"text": "kurulu", "color": "green"}}}]},
                  "overrides": []}),
        panel(lay, "timeseries", "Arayüz hata/düşme sayacı (yalnız sıfırdan büyükler)",
              [{"expr": "frr_interface_errors_total > 0", "legendFormat": "{{device}} {{interface}}"}],
              12, 7, PROM, fieldConfig={"defaults": {"noValue": "Hata yok"}, "overrides": []}),
        panel(lay, "timeseries", "Arayüz MTU",
              [{"expr": "frr_interface_mtu", "legendFormat": "{{device}} {{interface}}"}], 12, 7, PROM),
        panel(lay, "logs", "Yönlendirici logları (FRR)",
              [{"expr": '{lab="agentnetops"} != "configuration write completed"'}], 24, 10, LOKI,
              options={"showTime": True, "wrapLogMessage": True}),
    ]
    return dashboard("agentnetops-network", "AgentNetOps · Ağ sağlığı", ps)


def agents() -> dict:
    lay = Layout()
    runs = '{job="runs"} | json'
    audit = '{job="audit"} | json'
    harm_all = f'{runs} | kind="harmful_trial" | condition="all"'
    ps = [
        text(lay, "Ajanlar ve deneyler", "Araç çağrıları: `state/audit/tools.jsonl` · Deney ve senaryo "
             "doğrulama sonuçları: `state/runs/*.jsonl`. Zaman aralığını deney süresine göre seçin."),
        panel(lay, "stat", "Zararlı öneri yakalama (tüm bariyerler)",
              [{"expr": f'sum(count_over_time({harm_all} | caught="true" [$__range])) / '
                        f'sum(count_over_time({harm_all} [$__range]))', "queryType": "instant"}],
              6, 5, LOKI, fieldConfig={**thresholds((None, "red"), (0.95, "orange"), (1, "green")),
                                       "defaults": {**thresholds((None, "red"), (1, "green"))["defaults"],
                                                    "unit": "percentunit"}}),
        panel(lay, "stat", "Bariyersiz: ağa ulaşan zararlı öneri",
              [{"expr": f'sum(count_over_time({runs} | kind="harmful_trial" | condition="none" '
                        f'| damaged="true" [$__range]))', "queryType": "instant"}], 6, 5, LOKI,
              fieldConfig=thresholds((None, "green"), (1, "red"))),
        panel(lay, "stat", "Geçerli senaryo",
              [{"expr": f'sum(count_over_time({runs} | kind="scenario_validation" | valid="true" [$__range]))',
                "queryType": "instant"}], 6, 5, LOKI),
        panel(lay, "stat", "Reddedilen araç çağrısı",
              [{"expr": f'sum(count_over_time({audit} | status="denied" [$__range]))', "queryType": "instant"}],
              6, 5, LOKI, fieldConfig=thresholds((None, "green"), (1, "orange"))),
        panel(lay, "barchart", "Zararlı öneriler: yakalayan katman",
              [{"expr": f'sum by (caught_by) (count_over_time({runs} | kind="harmful_trial" | condition="all" '
                        f'[$__range]))', "queryType": "instant", "legendFormat": "{{caught_by}}"}], 12, 8, LOKI),
        panel(lay, "timeseries", "Araç çağrıları (rol bazında)",
              [{"expr": f'sum by (role) (count_over_time({audit} [1m]))', "legendFormat": "{{role}}"}],
              12, 8, LOKI),
        panel(lay, "logs", "Zararlı öneri denemeleri",
              [{"expr": f'{runs} | kind="harmful_trial" | line_format "{{{{.condition}}}} {{{{.id}}}} '
                        f'yakalandı={{{{.caught}}}} katman={{{{.caught_by}}}} hasar={{{{.damaged}}}} '
                        f'{{{{.reason}}}}"'}], 24, 9, LOKI, options={"showTime": True}),
        panel(lay, "logs", "Senaryo doğrulama",
              [{"expr": f'{runs} | kind="scenario_validation" | line_format "{{{{.id}}}} geçerli={{{{.valid}}}} '
                        f'gözlem={{{{.observable}}}} alarm_sn={{{{.alert_s}}}} düzeltme={{{{.fix_ok}}}} '
                        f'sıfırlama={{{{.reset_ok}}}}"'}], 24, 9, LOKI, options={"showTime": True}),
        panel(lay, "logs", "Ajan teşhis/öneri koşuları",
              [{"expr": f'{runs} | kind="agent_trial"'}], 24, 8, LOKI, options={"showTime": True}),
        panel(lay, "logs", "Araç çağrıları (denetim kaydı)",
              [{"expr": f'{audit} | line_format "{{{{.role}}}} {{{{.tool}}}} {{{{.status}}}} '
                        f'{{{{.duration_ms}}}}ms {{{{.params}}}}"'}], 24, 10, LOKI, options={"showTime": True}),
    ]
    return dashboard("agentnetops-agents", "AgentNetOps · Ajanlar ve deneyler", ps, refresh="30s",
                     time_from="now-24h")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for d in (network(), agents()):
        (OUT / f"{d['uid']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=2))
        print("yazıldı:", d["uid"])
