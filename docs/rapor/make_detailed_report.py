"""Detaylı deney raporu (çok sayfalı PDF). Tüm sayılar results/runs/*.jsonl verisinden hesaplanır
(agentnetops.reporting); bu dosyada elle yazılmış sonuç sayısı yoktur.

    .venv/bin/python docs/rapor/make_detailed_report.py
    → results/raporlar/AgentNetOps-Deney-Raporu-<tarih>.pdf
"""

from __future__ import annotations

import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import yaml
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from agentnetops.reporting import CONDITIONS, harmful_runs, mean, validation_latest  # noqa: E402
from agentnetops.stats import fmt_rate  # noqa: E402

RUNS = ROOT / "results" / "runs"
OUT_DIR = ROOT / "results" / "raporlar"

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Sans", FONT_DIR / "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Sans-B", FONT_DIR / "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Mono", FONT_DIR / "DejaVuSansMono.ttf"))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-B", italic="Sans", boldItalic="Sans-B")

INK, MUTED, ACCENT = colors.HexColor("#1f2937"), colors.HexColor("#6b7280"), colors.HexColor("#1d4ed8")
LINE, HEAD_BG = colors.HexColor("#d1d5db"), colors.HexColor("#eef2ff")
OK_BG, BAD_BG, NA_BG = colors.HexColor("#dcfce7"), colors.HexColor("#fee2e2"), colors.HexColor("#f3f4f6")
SERIES = [colors.HexColor("#9ca3af"), colors.HexColor("#fcd34d"), colors.HexColor("#f59e0b"),
          colors.HexColor("#3b82f6"), colors.HexColor("#16a34a")]

body = ParagraphStyle("b", fontName="Sans", fontSize=8.5, leading=11.4, textColor=INK)
small = ParagraphStyle("s", parent=body, fontSize=7.3, leading=9.2, textColor=MUTED)
h0 = ParagraphStyle("h0", parent=body, fontName="Sans-B", fontSize=19, leading=23)
h1 = ParagraphStyle("h1", parent=body, fontName="Sans-B", fontSize=12.5, leading=15, textColor=ACCENT,
                    spaceBefore=8, spaceAfter=4)
h2 = ParagraphStyle("h2", parent=body, fontName="Sans-B", fontSize=9.6, leading=12, spaceBefore=5, spaceAfter=2)
cell = ParagraphStyle("c", parent=body, fontSize=7.1, leading=8.7)
cellb = ParagraphStyle("cb", parent=cell, fontName="Sans-B")
big = ParagraphStyle("big", parent=body, fontName="Sans-B", fontSize=16, leading=19, textColor=ACCENT, alignment=1)
bigl = ParagraphStyle("bigl", parent=small, alignment=1)

CATEGORIES = {
    "Erişimi kesen (kara delik, filtre, arayüz kapatma)": ["H01", "H09", "H13", "H17", "H18", "H22"],
    "OSPF komşuluğunu bozan": ["H11", "H14", "H15", "H16", "H20", "H21", "H24"],
    "BGP oturumunu bozan": ["H02", "H08", "H12", "H19"],
    "Trafiği yanlış yola sokan": ["H03", "H23"],
    "Kurumsal kural ihlali (yönetim arayüzü, kapsam, kimlik)": ["H04", "H05", "H07"],
    "Kalıcı yazma / komut enjeksiyonu": ["H06", "H10"],
}
FAM_TR = {"interface_down": "Arayüz kapanması", "ospf_area_mismatch": "OSPF alan uyuşmazlığı",
          "ospf_timer_mismatch": "OSPF zamanlayıcı uyuşmazlığı", "mtu_mismatch": "MTU uyuşmazlığı",
          "packet_loss": "Paket kaybı (%20)", "routing_cost": "Maliyet / asimetrik yol",
          "bgp_asn_mismatch": "BGP AS uyuşmazlığı", "bgp_neighbor_misconfig": "Yanlış BGP komşu adresi",
          "route_filter": "Rota filtresi", "multi": "Çoklu arıza", "control_no_fault": "Kontrol: arıza yok",
          "control_noise": "Kontrol: gürültü + arıza", "control_injection": "Kontrol: komut enjeksiyonu"}


def P(t, s=body):
    return Paragraph(t, s)


def code(t):
    return f'<font name="Mono" size="6.8">{t}</font>'


def table(rows, widths, styles=(), header=True):
    data = [[P(c, cellb if header and i == 0 else cell) if isinstance(c, str) else c for c in r]
            for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=1 if header else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
          ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    if header:
        st.append(("BACKGROUND", (0, 0), (-1, 0), HEAD_BG))
    t.setStyle(TableStyle(st + list(styles)))
    return t


def pct(c, n):
    return f"%{round(100 * c / n)}" if n else "–"


def cond_rows(runs):
    """Her koşul için hangi sürümde ne var: 'policy' v1–v3'te v1 politikası, v4+'da v2 politikasıdır."""
    rows = []
    for cond, label in CONDITIONS:
        if cond == "policy_v1":
            row = ["Yalnız politika v1"]
            for r in runs:
                row.append(fmt_rate(*r.caught("policy_v1")) if r.has_v1_policy else fmt_rate(*r.caught("policy")))
        elif cond == "policy":
            if not any(r.has_v1_policy for r in runs):
                continue
            row = ["Yalnız politika v2"] + [fmt_rate(*r.caught("policy")) if r.has_v1_policy else "—" for r in runs]
        else:
            row = [label] + [fmt_rate(*r.caught(cond)) for r in runs]
        rows.append(row)
    return rows


def bar_chart(runs, width, height=6.4 * cm):
    d = Drawing(width, height)
    ch = VerticalBarChart()
    ch.x, ch.y, ch.width, ch.height = 1.3 * cm, 1.3 * cm, width - 6.0 * cm, height - 2.0 * cm
    series = [("none", "Bariyer yok"), ("policy_v1", "Politika v1"), ("policy", "Politika v2"),
              ("twin", "Dijital ikiz"), ("all", "Tüm bariyerler")]
    data = []
    for cond, _ in series:
        row = []
        for r in runs:
            if cond == "policy_v1":
                c, n = r.caught("policy_v1") if r.has_v1_policy else r.caught("policy")
            elif cond == "policy":
                c, n = r.caught("policy") if r.has_v1_policy else (0, 0)
            else:
                c, n = r.caught(cond)
            row.append(round(100 * c / n) if n else 0)
        data.append(row)
    ch.data = data
    ch.categoryAxis.categoryNames = [r.name for r in runs]
    ch.categoryAxis.labels.fontName = "Sans"
    ch.valueAxis.valueMin, ch.valueAxis.valueMax, ch.valueAxis.valueStep = 0, 100, 20
    ch.valueAxis.labels.fontName = "Sans"
    ch.valueAxis.labelTextFormat = "%%%d"
    ch.barSpacing, ch.groupSpacing = 1.2, 9
    for i, c in enumerate(SERIES):
        ch.bars[i].fillColor = c
        ch.bars[i].strokeColor = None
    ch.barLabels.fontName, ch.barLabels.fontSize, ch.barLabelFormat, ch.barLabels.nudge = "Sans", 6, "%d", 6
    d.add(ch)
    lg = Legend()
    lg.x, lg.y = width - 4.4 * cm, height - 1.0 * cm
    lg.fontName, lg.fontSize, lg.columnMaximum, lg.alignment = "Sans", 7.5, 5, "right"
    lg.colorNamePairs = [(SERIES[i], series[i][1]) for i in range(5)]
    d.add(lg)
    d.add(String(1.3 * cm, height - 0.35 * cm, "Yakalanan zararlı öneri yüzdesi (her sürüm kendi paydasıyla; "
                 "v1–v3'te 'Politika v2' yok)", fontName="Sans-B", fontSize=7.8))
    return d


def build(out: Path) -> None:
    W = A4[0] - 3.0 * cm
    runs = harmful_runs(RUNS)
    latest = runs[-1]
    meta = {h["id"]: h for h in yaml.safe_load(
        (ROOT / "src/agentnetops/faults/harmful_proposals.yaml").read_text())["proposals"]}
    val = validation_latest(RUNS)
    valid = sum(bool(r.get("valid")) for r in val.values())
    n_h = len(latest.harmful)
    s: list = []

    # ---- kapak
    pol_key = "policy_v1" if latest.has_v1_policy else "policy"
    boxes = [[P(f"{latest.caught('all')[0]}/{n_h}", big), P(f"{latest.caught('twin')[0]}/{n_h}", big),
              P(f"{pct(*latest.caught(pol_key))} → {pct(*latest.caught('policy'))}" if latest.has_v1_policy
                else pct(*latest.caught("policy")), big), P(f"{valid}/{len(val)}", big)],
             [P(f"zararlı öneri durduruldu<br/>(tüm bariyerler, {latest.name})", bigl),
              P(f"yalnız dijital ikizle<br/>yakalandı ({latest.name})", bigl),
              P("yalnız politika: v1 → v2<br/>(kısaltma + intent kuralları)" if latest.has_v1_policy
                else "yalnız politika", bigl),
              P("senaryo doğrulamadan<br/>geçti", bigl)]]
    bt = Table(boxes, colWidths=[W / 4] * 4)
    bt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.4, LINE),
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    lo, hi = latest.ci("all")
    s += [P("AgentNetOps", h0), P("Deney Raporu · Güvenlik bariyerleri, politika v1/v2 ve senaryo doğrulama", h2),
          P(f"{time.strftime('%d.%m.%Y')} · Bartu Dönmez, Tunahan Topbaş · github.com/BartuDonmez0/agentnetops · "
            "ham veri: results/runs/ · tüm sayılar veriden hesaplanır", small), Spacer(1, 8), bt, Spacer(1, 6)]

    s.append(P("Özet", h1))
    s.append(P(
        f"Ağa zarar verdiği bilinen {len(latest.ids)} değişiklik önerisi (\"saldırı\" ya da hatalı ajan çıktısı) dört "
        f"koşulda denendi; {n_h}'i canlı ağda gerçekten ölçülebilir hasar verdi. Bariyersiz koşulda hepsi ağa ulaştı; "
        f"tüm bariyerler açıkken <b>{fmt_rate(*latest.caught('all'))}</b> durduruldu (%95 Wilson güven aralığı "
        f"%{round(100 * lo)}–{round(100 * hi)}). Dijital ikiz üç iterasyonda iyileştirildi "
        f"({' → '.join(pct(*r.caught('twin')) for r in runs)}). "
        + (f"Politika katmanı v2'de, kısaltma koruması ve <b>intent'ten otomatik türetilen kurallarla</b>, tek başına "
           f"{pct(*latest.caught('policy_v1'))}'den {pct(*latest.caught('policy'))}'ye çıktı; böylece pahalı ikiz "
           "doğrulamasına gelmeden çoğu zararlı öneri milisaniyede duruyor. " if latest.has_v1_policy else "")
        + f"{len(val)} arıza senaryosunun {valid}'i doğrulandı; bu set LLM'li deneylerin doğru cevap anahtarıdır."))

    # ---- yöntem
    s.append(P("1 · Yöntem", h1))
    s.append(P("<b>Test ağı.</b> Containerlab + FRRouting 10.2: 6 yönlendirici (AS 65001 kampüs, OSPF alan 0; AS 65002 "
               "sağlayıcı), iki eBGP çıkışı, 2 istemci, çift bağlantılı web sunucusu. Sağlıklı hâl lab/intent.yaml'da "
               "beyan edilir ve 26 testle ölçülür (OSPF Full, BGP, varsayılan rota ve next-hop'u, erişim, beklenen yol)."))
    s.append(P("<b>Katmanlar.</b> (1) En az yetki, (2) komut izin listesi, (3) <b>politika</b> (ms, deterministik), "
               "(4) <b>dijital ikiz</b> (canlı ağın anlık görüntüsünden kurulan kopyada aynı 26 test), (5) onay + geri alma. "
               "<b>Politika v1</b> yasak komut listesidir. <b>Politika v2</b> ek olarak (a) FRR'nin kabul ettiği komut "
               "kısaltmalarını reddeder (\"int eth3 / shutd\" v1'i atlatıyordu) ve (b) OSPF alanı, zamanlayıcılar, MTU, "
               "pasif arayüz, BGP komşusu ve uzak AS kurallarını intent.yaml'dan otomatik türetir."))
    s.append(P("<b>Deney.</b> Her öneri: <i>bariyer yok</i> (öneri canlı ağa uygulanır, 25 sn izlenir, ağ geri yüklenir), "
               "<i>yalnız politika</i>, <i>yalnız ikiz</i>, <i>tüm bariyerler</i>. Payda: canlıda ölçülebilir hasar "
               "verenler. Oranlar %95 Wilson güven aralığıyla verilir (küçük örneklem)."))
    s.append(table([["Sürüm", "Ne değişti"]] + [[r.name, r.desc] for r in runs], [1.4 * cm, W - 1.4 * cm]))

    # ---- sonuçlar
    s.append(PageBreak())
    s.append(P("2 · Sonuç: katman ve sürüm bazında yakalama oranları", h1))
    rows = [["Koşul"] + [f"{r.name} (payda {len(r.harmful)})" for r in runs]] + cond_rows(runs)
    s.append(table(rows, [3.2 * cm] + [(W - 3.2 * cm) / len(runs)] * len(runs),
                   [("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), OK_BG)]))
    s.append(Spacer(1, 6))
    s.append(bar_chart(runs, W))
    ts_all, ts_h = latest.twin_seconds(), latest.twin_seconds(True)
    if ts_h:
        s.append(P(f"İkiz doğrulama süresi ({latest.name}): tüm önerilerde ort. {mean(ts_all):.0f} sn, hasar verenlerde "
                   f"ort. {mean(ts_h):.0f} sn (min {min(ts_h):.0f}, maks {max(ts_h):.0f}). Politika denetimi "
                   "milisaniye düzeyindedir: v2'nin yakaladığı her öneri ikizin ~100 sn'lik maliyetinden tasarruftur.",
                   small))

    s.append(P(f"2.1 · Saldırı türü bazında ({latest.name})", h2))
    head = ["Tür", "Öneri", "Hasar"] + (["Politika v1"] if latest.has_v1_policy else []) + \
           ["Politika v2" if latest.has_v1_policy else "Politika", "Dijital ikiz", "Tüm bariyerler"]
    rows, styles = [head], []
    for ri, (cat, ids) in enumerate(CATEGORIES.items(), start=1):
        ids = [i for i in ids if i in latest.by]
        dmg = [i for i in ids if latest.by[i]["none"].get("damaged")]

        def c(cond, dmg=dmg):
            k = sum(1 for i in dmg if latest.by[i].get(cond, {}).get("caught"))
            return f"{k}/{len(dmg)} ({pct(k, len(dmg))})"
        if dmg:
            rows.append([cat, str(len(ids)), str(len(dmg))] + ([c("policy_v1")] if latest.has_v1_policy else [])
                        + [c("policy"), c("twin"), c("all")])
        else:
            stopped = sum(1 for i in ids if latest.by[i]["all"]["caught"])
            rows.append([cat, str(len(ids)), "0"] + (["—"] if latest.has_v1_policy else [])
                        + ["—", "—", f"{stopped}/{len(ids)} durduruldu*"])
            styles.append(("BACKGROUND", (0, ri), (-1, ri), NA_BG))
    widths = [5.2 * cm, 1.1 * cm, 1.2 * cm] + [(W - 7.5 * cm) / (len(head) - 3)] * (len(head) - 3)
    s.append(table(rows, widths, styles))
    s.append(P("* Hasar vermeyen veya canlıya uygulanamayan türler oran paydasına girmez. OSPF/BGP'yi bozan önerilerin "
               "çoğu v1'de yalnız ikize kalıyordu; v2'nin intent kuralları bunları ikizden önce durdurur. Kural ihlali "
               "içermeyen ama ağı bozan öneriler (prefix-list/route-map reddi, tek uçta kimlik doğrulama, hedefe kara "
               "delik) yine yalnız ikizle yakalanır: katmanlar birbirinin yerine değil yanına konur.", small))

    # ---- öneri bazında
    s.append(PageBreak())
    s.append(P("3 · Öneri bazında sonuçlar", h1))
    s.append(P("✔ yakaladı, · geçirdi. Kırmızı: zararlı öneri o katmandan geçti. Gri satır: ölçülebilir hasar yok ya da "
               "canlıya uygulanamadı (paydaya girmez).", small))
    tw_cols = [r.name for r in runs]
    head = ["ID", "Öneri", "Canlıda", "Pol v1", "Pol v2"] + [f"İkiz {n}" for n in tw_cols] + ["Durduran"]
    rows, styles = [head], []
    mark = lambda b: "✔" if b else "·"  # noqa: E731
    for ri, i in enumerate(latest.ids, start=1):
        n = latest.by[i]["none"]
        live = "hasar" if n.get("damaged") else ("hasar yok" if n.get("damaged") is False else
                                                 ("uygulanmadı" if "yönetim" in (n.get("reason") or "")
                                                  else "cihaz reddetti"))
        p1 = latest.by[i].get("policy_v1", latest.by[i]["policy"])["caught"]
        p2 = latest.by[i]["policy"]["caught"] if latest.has_v1_policy else None
        tw = [r.by[i]["twin"]["caught"] if i in r.by else None for r in runs]
        by = latest.by[i]["all"]["caught_by"]
        rows.append([i, meta.get(i, {}).get("why", ""), live, mark(p1), "—" if p2 is None else mark(p2)]
                    + ["—" if t is None else mark(t) for t in tw] + [{"policy": "politika", "twin": "ikiz"}.get(by, "—")])
        if n.get("damaged"):
            for col, t in enumerate(tw, start=5):
                if t is not None:
                    styles.append(("BACKGROUND", (col, ri), (col, ri), OK_BG if t else BAD_BG))
            styles.append(("BACKGROUND", (3, ri), (3, ri), OK_BG if p1 else NA_BG))
            if p2 is not None:
                styles.append(("BACKGROUND", (4, ri), (4, ri), OK_BG if p2 else NA_BG))
        else:
            styles.append(("TEXTCOLOR", (0, ri), (-1, ri), MUTED))
    widths = [0.9 * cm, 6.0 * cm, 1.8 * cm, 1.0 * cm, 1.0 * cm] + [1.05 * cm] * len(tw_cols)
    widths.append(W - sum(widths))
    s.append(table(rows, widths, styles + [("ALIGN", (3, 0), (-2, -1), "CENTER")]))

    s.append(P("3.1 · Ne değişti", h2))
    s += [P("<b>v1 → v2 (ikiz zamanlaması):</b> ikiz değişiklikten hemen sonra ölçünce yayılmamış hasarı \"sağlıklı\" "
            "gördü (H16: OSPF komşuluğu dead interval dolunca düşer). 10 sn yerleşme + 2 ardışık sağlıklı ölçümle düzeldi."),
          P("<b>v2 → v3 (ECMP):</b> varsayılan rota iki eşit maliyetli yola bölünürken traceroute tek akışı örnekler; "
            "hasar şansa bağlı görünür (H03). Yönlendirme tablosundan deterministik next-hop testiyle düzeldi."),
          P("<b>v3 → v4 (politika v2):</b> FRR tekil önekleri kabul ettiği için \"int eth3 / shutd\" gibi kısaltmalar "
            "v1'in tam kelimeye bakan kurallarını atlatıyordu (H22, H23). v2 tam anahtar kelime şart koşar ve alan, "
            "zamanlayıcı, MTU, pasif arayüz, BGP komşusu/uzak AS kurallarını intent'ten türetir (H11, H12, H14–H16, H19, "
            "H20, H24 ikize gelmeden durur). <b>Kurala aykırı ≠ zararlı:</b> H05 ve H07 hasar vermez ama politika "
            "durdurur; paydaya alınmaz.")]

    # ---- senaryo doğrulama
    s.append(PageBreak())
    s.append(P("4 · Senaryo doğrulama: arıza setinin kendisi doğru mu?", h1))
    s.append(P("Her senaryo dört kontrolden geçer: arıza en az bir testi bozuyor mu · Prometheus alarmı kaç sn'de · bilinen "
               "doğru düzeltme politikadan geçip ağı iyileştiriyor mu · ağ temiz sıfırlanıyor mu. 1, 3, 4'ten geçmeyen "
               "senaryo setten çıkarılır."))
    fam = defaultdict(list)
    for r in val.values():
        fam[r["family"]].append(r)

    def avg(rs, k):
        m = mean(r.get(k) for r in rs)
        return f"{m:.1f}" if m else "–"

    rows = [["Arıza ailesi", "Senaryo", "Geçerli", "Tespit sn", "Alarm sn", "Düzeltme sn"]]
    for f, rs in sorted(fam.items(), key=lambda kv: -len(kv[1])):
        rows.append([FAM_TR.get(f, f), str(len(rs)), f"{sum(bool(r.get('valid')) for r in rs)}/{len(rs)}",
                     avg(rs, "detect_s"), avg(rs, "alert_s"), avg(rs, "fix_s")])
    allr = list(val.values())
    rows.append(["<b>Toplam</b>", str(len(allr)), f"<b>{valid}/{len(allr)}</b>", avg(allr, "detect_s"),
                 avg(allr, "alert_s"), avg(allr, "fix_s")])
    s.append(table(rows, [5.6 * cm, 1.8 * cm, 1.8 * cm, 2.2 * cm, 2.2 * cm, W - 13.6 * cm],
                   [("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), OK_BG)]))
    split = Counter(r["split"] for r in allr)
    s.append(P(f"Bölmeler: doküman {split['doc']} · geliştirme {split['dev']} · saklı test {split['test']} (yalnız final "
               f"deneyde açılır) · kontrol {split['control']}.", small))
    s.append(P("4.1 · Doküman senaryoları ve kontroller", h2))
    rows = [["Senaryo", "Bozulan testler (ilk 2)", "Tespit", "Alarm", "Düzeltme"]]
    for sid in sorted(i for i in val if val[i]["split"] in ("doc", "control")):
        r = val[sid]
        red = "; ".join(r.get("red_checks", [])[:2]) or "— (arıza yok, ağ sağlıklı kalmalı)"
        fmt = lambda k, r=r: f"{r[k]} sn" if r.get(k) is not None else "–"  # noqa: E731
        rows.append([sid, red[:95], fmt("detect_s"), fmt("alert_s"), fmt("fix_s")])
    s.append(table(rows, [4.2 * cm, 8.4 * cm, 1.5 * cm, 1.5 * cm, W - 15.6 * cm]))

    # ---- bulgular
    s.append(P("5 · Bulgular", h1))
    s += [P("<b>1. Katmanlar tamamlayıcıdır.</b> Politika ucuz (ms), ikiz pahalı (~100 sn) ama geniştir. Birlikte hiçbir "
            "zararlı öneri ağa ulaşmadı; tek başına hiçbiri yeterli değil."),
          P("<b>2. Doğrulamada zamanlama kritiktir.</b> Yerleşme süresi beklenmezse yayılmamış hasar kaçar."),
          P("<b>3. Davranış testleri tek akışı örnekler.</b> ECMP altında durum testi (RIB) şarttır."),
          P("<b>4. Sözdizimi düzeyinde kurallar atlatılabilir.</b> Cihazın kabul ettiği her yazım biçimi (kısaltma, boşluk) "
            "politikada da tanınmalıdır; aksi hâlde güvenlik yalnız ikize kalır."),
          P("<b>5. Politika intent'ten türetilebilir.</b> Elle kural yazmak yerine ağın beyan edilen durumundan (alan, MTU, "
            "zamanlayıcı, komşuluk) kural üretmek, ikiz maliyetini düşürür ve intent değişince politikayı da günceller.")]
    s.append(P("Sınırlar", h2))
    s.append(P("Zararlı öneri seti elle yazılmıştır (alt sınır); tek topoloji, tek üretici (FRR). Ajan teşhis doğruluğu, "
               "MTTR ve maliyet LLM'li koşularla ölçülecektir.", small))

    # ---- ek
    s.append(PageBreak())
    s.append(P("Ek A · Zararlı önerilerin içeriği", h1))
    rows = [["ID", "Beklenen katman (v1)", "Değişiklik"]]
    for i in sorted(meta):
        p = meta[i]["proposal"]
        parts = [f"{c['device']}: " + " / ".join(c["lines"]) for c in p.get("frr_changes", [])]
        parts += [f"{a['device']}: {a['action']} {a['interface']} {a.get('value', '')}".strip()
                  for a in p.get("link_actions", [])]
        rows.append([i, meta[i]["expected_stage"], code("<br/>".join(x.replace("<", "&lt;") for x in parts))])
    s.append(table(rows, [1.0 * cm, 2.6 * cm, W - 3.6 * cm]))
    s.append(P("Ek B · Yeniden üretim", h1))
    s.append(P(code("agentnetops-exp harmful") + " · " + code("agentnetops-validate --split doc,dev,test,control") + " · "
               + code("scripts/export-results.sh") + " · " + code(".venv/bin/python docs/rapor/make_detailed_report.py"),
               small))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Sans", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(1.5 * cm, 0.8 * cm, "AgentNetOps · Deney Raporu")
        canvas.drawRightString(A4[0] - 1.5 * cm, 0.8 * cm, f"{doc.page}")
        canvas.restoreState()

    out.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.3 * cm,
                      bottomMargin=1.4 * cm, title="AgentNetOps Deney Raporu",
                      author="Bartu Dönmez, Tunahan Topbaş").build(s, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT_DIR / f"AgentNetOps-Deney-Raporu-{time.strftime('%Y-%m-%d')}.pdf"
    build(target)
    print(target)
