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
    p = {"id": lay.next_id, "type": kind, "title": title, "gridPos": lay.place(w, h),
         "targets": [{"refId": chr(65 + i), "datasource": ds, **t} for i, t in enumerate(targets)]}
    if ds is not None:
        p["datasource"] = ds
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


EVENT_ANNOTATION = {
    "name": "Müdahale olayları", "datasource": LOKI, "enable": True, "iconColor": "#f59e0b",
    "expr": ('{job="runs"} | json | kind="event" '
             '| stage=~"injected|detected|applied|healed|not_healed|rolled_back|reset"'),
    "instant": False, "titleFormat": "{{source}} · {{stage}}", "textFormat": "{{ref}} {{detail}}",
}


def dashboard(uid: str, title: str, panels: list[dict], refresh: str = "10s", time_from: str = "now-1h") -> dict:
    return {"uid": uid, "title": title, "schemaVersion": 39, "version": 1, "editable": True,
            "refresh": refresh, "time": {"from": time_from, "to": "now"}, "tags": ["agentnetops"],
            "annotations": {"list": [EVENT_ANNOTATION]}, "panels": panels}


def mappings(values: dict) -> dict:
    return {"defaults": {"mappings": [{"type": "value", "options": {
        str(k): {"text": t, "color": c} for k, (t, c) in values.items()}}]}, "overrides": []}


def topology() -> dict:
    lay = Layout()
    ev = '{job="runs"} | json | kind="event"'
    ps = [
        panel(lay, "text", "Canlı topoloji", [], 24, 16, None, options={"mode": "html", "content": (
            '<iframe src="http://localhost:9343/" style="width:100%;height:100%;border:0" '
            'title="AgentNetOps canlı topoloji"></iframe>')},
            description="127.0.0.1:9343 (tmux ano-view). Görmek için SSH'ta LocalForward 9343 gerekir."),
        panel(lay, "stat", "Ağ durumu", [{"expr": "frr_network_healthy"}], 6, 5, PROM,
              fieldConfig=mappings({1: ("SAĞLIKLI", "green"), 0: ("SORUN VAR", "red")})),
        panel(lay, "stat", "Sağlam link", [{"expr": "count(frr_link_state == 2)", "legendFormat": "sağlam"},
                                            {"expr": "count(frr_link_state)", "legendFormat": "toplam"}], 6, 5, PROM),
        panel(lay, "stat", "Beklenen yolda giden akış",
              [{"expr": "sum(frr_path_expected)", "legendFormat": "doğru"},
               {"expr": "count(frr_path_expected)", "legendFormat": "toplam"}], 6, 5, PROM),
        panel(lay, "stat", "Varsayılan rota beklenen komşudan", [{"expr": "min(frr_default_nexthop_expected)"}], 6, 5,
              PROM, fieldConfig=mappings({1: ("EVET", "green"), 0: ("HAYIR", "red")})),
        panel(lay, "state-timeline", "Link durumu (zaman çizelgesi)",
              [{"expr": "frr_link_state", "legendFormat": "{{link}}"}], 24, 9, PROM,
              fieldConfig=mappings({2: ("sağlam", "green"), 1: ("komşuluk yok", "orange"), 0: ("kapalı", "red"),
                                    -1: ("veri yok", "gray")}),
              options={"showValue": "never", "rowHeight": 0.8}),
        panel(lay, "table", "Varsayılan rota next-hop'ları",
              [{"expr": "frr_default_nexthop == 1", "format": "table", "instant": True}], 8, 8, PROM,
              transformations=[{"id": "organize", "options": {
                  "excludeByName": {"Time": True, "Value": True, "__name__": True, "instance": True, "job": True},
                  "renameByName": {"device": "cihaz", "via": "next-hop"}}}]),
        panel(lay, "table", "FIB rota sayıları (cihaz × protokol)",
              [{"expr": "frr_routes", "format": "table", "instant": True}], 8, 8, PROM,
              transformations=[{"id": "groupingToMatrix", "options": {
                  "columnField": "protocol", "rowField": "device", "valueField": "Value"}}]),
        panel(lay, "table", "BGP: komşudan alınan önek",
              [{"expr": "frr_bgp_prefixes_received", "format": "table", "instant": True}], 8, 8, PROM,
              transformations=[{"id": "organize", "options": {
                  "excludeByName": {"Time": True, "__name__": True, "instance": True, "job": True},
                  "renameByName": {"device": "cihaz", "peer": "komşu", "Value": "önek"}}}]),
        panel(lay, "state-timeline", "OSPF Full komşu sayısı",
              [{"expr": "frr_ospf_neighbors_full", "legendFormat": "{{device}}"}], 12, 7, PROM,
              fieldConfig=mappings({2: ("2 (beklenen)", "green"), 1: ("1", "orange"), 0: ("0", "red")})),
        panel(lay, "state-timeline", "Beklenen yol",
              [{"expr": "frr_path_expected", "legendFormat": "{{source}} → {{target}}"}], 12, 7, PROM,
              fieldConfig=mappings({1: ("beklenen yol", "green"), 0: ("sapma", "red")})),
        panel(lay, "logs", "Müdahale zaman çizelgesi",
              [{"expr": f'{ev} | line_format "{{{{.source}}}} {{{{.ref}}}} · {{{{.stage}}}} (+{{{{.elapsed_s}}}} sn) '
                        f'{{{{.detail}}}}"'}], 24, 10, LOKI, options={"showTime": True, "sortOrder": "Descending"}),
    ]
    return dashboard("agentnetops-topology", "AgentNetOps · Canlı topoloji ve yönlendirme", ps, refresh="5s",
                     time_from="now-30m")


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


def logs() -> dict:
    """NOC log ekranı: yönlendirme olayları, firewall drop'ları, operatör ve LLM denetim kaydı (Loki)."""
    lay = Layout()
    lab = '{lab="banka", device=~"$device"}'
    drops = f'{lab} |= " DROP "'
    routing = f'{lab} |~ "(?i)adj|neighbor|nbr|bgp.*(up|down)|ADJCHG|state change"'
    oper = '{job="audit"} | json | mode=~"pty|reload|kablo|tavsiye|llm-sohbet|sh|vtysh|netshoot"'
    ps = [
        text(lay, "NOC logları", "Cihaz logları containerlab container çıktısından (FRR: OSPF komşuluk ve BGP oturum "
             "değişiklikleri; firewall: nftables drop → NFLOG → ulogd). Operatör ve LLM işlemleri "
             "`state/audit/operator.jsonl`. Üstten cihaz seçilebilir."),
        panel(lay, "timeseries", "Firewall drop / dk (cihaz bazında)",
              [{"expr": f'sum by (device) (count_over_time({drops} [1m]))', "legendFormat": "{{device}}"}],
              12, 8, LOKI),
        panel(lay, "timeseries", "Yönlendirme olayları / dk",
              [{"expr": f'sum by (device) (count_over_time({routing} [1m]))', "legendFormat": "{{device}}"}],
              12, 8, LOKI),
        panel(lay, "logs", "Yönlendirme olayları (OSPF komşuluk, BGP oturum)",
              [{"expr": routing}], 24, 10, LOKI, options={"showTime": True, "wrapLogMessage": True}),
        panel(lay, "logs", "Firewall drop'ları (kaynak, hedef, arayüz, protokol)",
              [{"expr": f'{drops} | regexp `(?P<kural>\\S+ DROP) +IN=(?P<giris>\\S*) '
                        f'OUT=(?P<cikis>\\S*).*SRC=(?P<kaynak>\\S+) '
                        f'DST=(?P<hedef>\\S+).*PROTO=(?P<proto>\\S+)(?:.*DPT=(?P<port>\\d+))?` '
                        f'| line_format "{{{{.kural}}}} {{{{.kaynak}}}} → {{{{.hedef}}}}:{{{{.port}}}} {{{{.proto}}}} '
                        f'giriş={{{{.giris}}}} çıkış={{{{.cikis}}}}"'}],
              24, 10, LOKI, options={"showTime": True}),
        panel(lay, "logs", "Operatör ve LLM işlemleri (terminal, reload, kablo, tavsiye, sohbet)",
              [{"expr": f'{oper} | line_format "{{{{.mode}}}} {{{{.device}}}} {{{{.cmd}}}} {{{{.verdict}}}}"'}],
              24, 9, LOKI, options={"showTime": True, "wrapLogMessage": True}),
        panel(lay, "logs", "Tüm cihaz logları", [{"expr": lab}], 24, 10, LOKI, options={"showTime": True}),
    ]
    d = dashboard("agentnetops-logs", "AgentNetOps · NOC logları", ps, refresh="10s", time_from="now-1h")
    d["templating"] = {"list": [{"name": "device", "label": "cihaz", "type": "query", "datasource": LOKI,
                                 "query": {"label": "device", "stream": '{lab="banka"}', "type": 1},
                                 "includeAll": True, "multi": True, "allValue": ".*", "refresh": 2,
                                 "current": {"text": "All", "value": "$__all"}}]}
    return d


def slo() -> dict:
    """SRE ekranı: iş servislerinin SLI/SLO'su, hata bütçesi, burn rate, akış matrisi, güvenlik ve aktif alarmlar."""
    lay = Layout()
    pct = {"defaults": {"unit": "percentunit", "decimals": 3, "min": 0, "max": 1}}
    ps = [
        text(lay, "SLO ve hata bütçesi",
             "SLI: servisin izinli akışlarından başarılı olanların oranı (sentetik L4 prob, "
             "30 sn'de bir; `intent.yaml` → `slo`). Hata bütçesi = 1 − hedef. Burn rate > 1: bütçe hedeften hızlı "
             "tükeniyor; alarmlar Google SRE Workbook'taki çok pencereli yönteme göre (14.4x hızlı, 6x yavaş)."),
        panel(lay, "stat", "SLI (son 1 saat)", [{"expr": "sli:flow_success:ratio_rate1h", "legendFormat": "{{service}}",
                                               "instant": True}], 12, 5, PROM,
              fieldConfig={**pct, "defaults": {**pct["defaults"], **thresholds((None, "red"), (0.995, "orange"),
                                                                                (0.999, "green"))["defaults"]}},
              options={"colorMode": "background", "graphMode": "none", "textMode": "value_and_name"}),
        panel(lay, "stat", "Kalan hata bütçesi (30 gün)",
              [{"expr": "clamp_min(slo:error_budget_remaining:ratio_30d, 0)", "legendFormat": "{{service}}",
                "instant": True}], 12, 5, PROM,
              fieldConfig={**pct, "defaults": {**pct["defaults"], **thresholds((None, "red"), (0.25, "orange"),
                                                                                (0.5, "green"))["defaults"]}},
              options={"colorMode": "background", "graphMode": "none", "textMode": "value_and_name"}),
        panel(lay, "timeseries", "SLI (5 dk ortalama)", [{"expr": "sli:flow_success:ratio_rate5m",
                                                        "legendFormat": "{{service}}"}], 12, 8, PROM, fieldConfig=pct),
        panel(lay, "timeseries", "Burn rate (1 sa pencere; 14.4 = hızlı yanma eşiği)",
              [{"expr": "(1 - sli:flow_success:ratio_rate1h) / on(service) (1 - frr_slo_objective)",
                "legendFormat": "{{service}}"}], 12, 8, PROM),
        panel(lay, "table", "Firewall akış matrisi (beklenenden sapanlar üstte)",
              [{"expr": "sort(frr_flow_ok)", "instant": True, "format": "table"}], 24, 9, PROM,
              transformations=[{"id": "organize", "options": {"excludeByName": {"Time": True, "__name__": True,
                                                                               "instance": True, "job": True},
                                                            "renameByName": {"Value": "beklenen gibi"}}}]),
        panel(lay, "timeseries", "Firewall drop (paket/sn)",
              [{"expr": "rate(frr_fw_drop_packets_total[2m])", "legendFormat": "{{device}}"}], 12, 8, PROM),
        panel(lay, "table", "Aktif alarmlar",
              [{"expr": 'ALERTS{alertstate="firing"}', "instant": True, "format": "table"}], 12, 8, PROM,
              transformations=[{"id": "organize", "options": {"excludeByName": {"Time": True, "__name__": True,
                                                                               "Value": True, "alertstate": True}}}]),
    ]
    return dashboard("agentnetops-slo", "AgentNetOps · SLO ve hata bütçesi", ps, refresh="15s", time_from="now-6h")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for d in (topology(), network(), agents(), logs(), slo()):
        (OUT / f"{d['uid']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=2))
        print("yazıldı:", d["uid"])
