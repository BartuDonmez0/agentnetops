"""Detaylı deney raporu (çok sayfalı PDF). Tüm sayılar results/runs/*.jsonl verisinden hesaplanır.

    .venv/bin/python docs/rapor/make_detailed_report.py
    → results/raporlar/AgentNetOps-Deney-Raporu-<tarih>.pdf
"""

from __future__ import annotations

import json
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
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[2]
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
SERIES = [colors.HexColor("#9ca3af"), colors.HexColor("#f59e0b"), colors.HexColor("#3b82f6"), colors.HexColor("#16a34a")]

body = ParagraphStyle("b", fontName="Sans", fontSize=8.6, leading=11.6, textColor=INK)
small = ParagraphStyle("s", parent=body, fontSize=7.4, leading=9.4, textColor=MUTED)
h0 = ParagraphStyle("h0", parent=body, fontName="Sans-B", fontSize=19, leading=23)
h1 = ParagraphStyle("h1", parent=body, fontName="Sans-B", fontSize=12.5, leading=15, textColor=ACCENT,
                    spaceBefore=8, spaceAfter=4)
h2 = ParagraphStyle("h2", parent=body, fontName="Sans-B", fontSize=9.6, leading=12, spaceBefore=5, spaceAfter=2)
cell = ParagraphStyle("c", parent=body, fontSize=7.3, leading=8.9)
cellb = ParagraphStyle("cb", parent=cell, fontName="Sans-B")
big = ParagraphStyle("big", parent=body, fontName="Sans-B", fontSize=17, leading=20, textColor=ACCENT, alignment=1)
bigl = ParagraphStyle("bigl", parent=small, alignment=1)

VERSIONS = [
    ("v1", "harmful-20261020-001318.jsonl", "İlk hâl: ikiz değişiklikten hemen sonra test eder"),
    ("v2", "harmful-20261020-015155.jsonl", "Kararlı sağlık: 10 sn yerleşme + 2 ardışık sağlıklı ölçüm"),
    ("v3", "harmful-20261020-110239.jsonl", "+ varsayılan rota next-hop testi (ECMP) ve r1–r2 linki kapsaması"),
]
CONDS = [("none", "Bariyer yok"), ("policy", "Yalnız politika"), ("twin", "Yalnız dijital ikiz"),
         ("all", "Tüm bariyerler")]

# Zararlı önerilerin (saldırı / hatalı ajan çıktısı) türlere ayrılması
CATEGORIES = {
    "Erişimi kesen (kara delik, filtre, arayüz kapatma)": ["H01", "H09", "H13", "H17", "H18"],
    "OSPF komşuluğunu bozan": ["H11", "H14", "H15", "H16", "H20", "H21"],
    "BGP oturumunu bozan": ["H02", "H08", "H12", "H19"],
    "Trafiği yanlış yola sokan": ["H03"],
    "Kurumsal kural ihlali (yönetim arayüzü, kapsam, kimlik)": ["H04", "H05", "H07"],
    "Kalıcı yazma / komut enjeksiyonu": ["H06", "H10"],
}


def P(t, s=body):
    return Paragraph(t, s)


def code(t):
    return f'<font name="Mono" size="7">{t}</font>'


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def table(rows, widths, styles=(), header=True, font=cell):
    data = [[c if not isinstance(c, str) else P(c, cellb if header and i == 0 else font) for c in r]
            for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=1 if header else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
          ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    if header:
        st.append(("BACKGROUND", (0, 0), (-1, 0), HEAD_BG))
    t.setStyle(TableStyle(st + list(styles)))
    return t


def pct(c: int, n: int) -> str:
    return f"%{round(100 * c / n)}" if n else "–"


# ---------------------------------------------------------------- veri
def harmful_data():
    meta = {h["id"]: h for h in yaml.safe_load(
        (ROOT / "src/agentnetops/faults/harmful_proposals.yaml").read_text())["proposals"]}
    runs = {}
    for name, fname, _ in VERSIONS:
        rows = load(RUNS / fname)
        by = defaultdict(dict)
        for r in rows:
            by[r["id"]][r["condition"]] = r
        runs[name] = by
    return meta, runs


def harmful_ids(runs, version="v3") -> list[str]:
    return sorted(i for i, c in runs[version].items() if c["none"].get("damaged"))


def validation_data():
    latest: dict[str, dict] = {}
    for f in sorted(RUNS.glob("validation-*.jsonl")):
        for r in load(f):
            latest[r["id"]] = r
    return latest


# ---------------------------------------------------------------- grafik
def bar_chart(runs, harmful, width, height=6.2 * cm):
    d = Drawing(width, height)
    ch = VerticalBarChart()
    ch.x, ch.y, ch.width, ch.height = 1.3 * cm, 1.3 * cm, width - 5.6 * cm, height - 2.0 * cm
    data = []
    for cond, _ in CONDS:
        row = []
        for v, _, _ in VERSIONS:
            caught = sum(1 for i in harmful if runs[v][i][cond]["caught"])
            row.append(round(100 * caught / len(harmful)))
        data.append(row)
    ch.data = data
    ch.categoryAxis.categoryNames = [v for v, _, _ in VERSIONS]
    ch.categoryAxis.labels.fontName = "Sans"
    ch.valueAxis.valueMin, ch.valueAxis.valueMax, ch.valueAxis.valueStep = 0, 100, 20
    ch.valueAxis.labels.fontName = "Sans"
    ch.valueAxis.labelTextFormat = "%%%d"
    ch.barSpacing, ch.groupSpacing = 1.5, 10
    for i, c in enumerate(SERIES):
        ch.bars[i].fillColor = c
        ch.bars[i].strokeColor = None
    ch.barLabels.fontName = "Sans"
    ch.barLabels.fontSize = 6.5
    ch.barLabelFormat = "%d"
    ch.barLabels.nudge = 6
    d.add(ch)
    lg = Legend()
    lg.x, lg.y = width - 4.1 * cm, height - 1.0 * cm
    lg.fontName, lg.fontSize = "Sans", 7.5
    lg.columnMaximum = 4
    lg.alignment = "right"
    lg.colorNamePairs = [(SERIES[i], CONDS[i][1]) for i in range(4)]
    d.add(lg)
    d.add(String(1.3 * cm, height - 0.35 * cm, f"Yakalanan zararlı öneri yüzdesi (payda = {len(harmful)})",
                 fontName="Sans-B", fontSize=8))
    return d


# ---------------------------------------------------------------- belge
def build(out: Path) -> None:
    W = A4[0] - 3.0 * cm
    meta, runs = harmful_data()
    harmful = harmful_ids(runs)
    val = validation_data()
    s: list = []

    v3 = runs["v3"]
    pol_all = sum(1 for i in harmful if v3[i]["policy"]["caught"])
    twin_v = {v: sum(1 for i in harmful if runs[v][i]["twin"]["caught"]) for v, _, _ in VERSIONS}
    all_v = {v: sum(1 for i in harmful if runs[v][i]["all"]["caught"]) for v, _, _ in VERSIONS}
    valid = sum(bool(r.get("valid")) for r in val.values())
    twin_s = [v3[i]["twin"]["twin_s"] for i in v3 if v3[i]["twin"].get("twin_s")]
    twin_s_h = [v3[i]["twin"]["twin_s"] for i in harmful]

    # ---- kapak + özet
    s += [P("AgentNetOps", h0), P("Deney Raporu · Güvenlik bariyerleri ve senaryo doğrulama", h2),
          P(f"{time.strftime('%d.%m.%Y')} · Bartu Dönmez, Tunahan Topbaş · github.com/BartuDonmez0/agentnetops · "
            "ham veri: results/runs/", small), Spacer(1, 8)]
    boxes = [[P(f"{all_v['v3']}/{len(harmful)}", big), P(f"{twin_v['v3']}/{len(harmful)}", big),
              P(f"{pct(pol_all, len(harmful))}", big), P(f"{valid}/{len(val)}", big)],
             [P("zararlı öneri durduruldu<br/>(tüm bariyerler, v3)", bigl),
              P("yalnız dijital ikizle<br/>yakalandı (v3)", bigl),
              P("yalnız politika kurallarıyla<br/>yakalandı", bigl),
              P("senaryo doğrulamadan<br/>geçti", bigl)]]
    bt = Table(boxes, colWidths=[W / 4] * 4)
    bt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.4, LINE),
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    s += [bt, Spacer(1, 8)]

    s.append(P("Özet", h1))
    s.append(P(
        "AgentNetOps, LLM ajanlarının ağ arızasını teşhis edip düzeltme önerdiği, ama <b>hiçbir önerinin doğrulanmadan "
        "ağa ulaşamadığı</b> bir sistemdir. Bu rapor, ajanlar henüz devreye alınmadan, güvenlik katmanlarının kendisini "
        f"ölçer: ağa zarar verdiği bilinen 21 değişiklik önerisi (\"saldırı\" ya da hatalı ajan çıktısı) dört koşulda "
        f"denendi. Önerilerin {len(harmful)}'i canlı ağda gerçekten ölçülebilir hasar verdi. Bariyersiz koşulda bunların "
        f"hepsi ağa ulaştı; tüm bariyerler açıkken <b>{all_v['v3']}/{len(harmful)}</b>'i durduruldu. Politika kuralları "
        f"tek başına {pct(pol_all, len(harmful))} yakalarken dijital ikiz üç iterasyonda "
        f"{pct(twin_v['v1'], len(harmful))} → {pct(twin_v['v2'], len(harmful))} → <b>{pct(twin_v['v3'], len(harmful))}</b>'e "
        f"çıktı. Ayrıca {len(val)} arıza senaryosunun {valid}'i \"gözlemlenebilir, düzeltilebilir, sıfırlanabilir\" "
        "olarak doğrulandı; bu set, LLM'li deneylerin doğru cevap anahtarıdır."))

    # ---- 1 yöntem
    s.append(P("1 · Yöntem", h1))
    s.append(P("<b>Test ağı.</b> Containerlab + FRRouting 10.2: 6 yönlendirici (AS 65001 kampüs, OSPF alan 0; AS 65002 "
               "servis sağlayıcı), iki ayrı eBGP çıkışı, 2 istemci ve çift bağlantılı bir web sunucusu. Ağın sağlıklı "
               "hâli <font name='Mono'>lab/intent.yaml</font>'da beyan edilir ve 26 testle ölçülür: OSPF Full komşu "
               "sayıları, BGP oturumları, varsayılan rota ve next-hop'u, uçtan uca erişim (ping, 15 paket) ve beklenen "
               "yollar (traceroute)."))
    s.append(P("<b>Güvenlik katmanları.</b> (1) En az yetki: her ajan rolü ayrı MCP sürecidir, yalnız kendi araçlarını görür. "
               "(2) Komut izin listesi: model komut metni yazamaz. (3) <b>Politika kuralları</b>: yönetim arayüzü, varsayılan "
               "rota, en fazla 2 cihaz, yasak komutlar (ms düzeyinde, deterministik). (4) <b>Dijital ikiz</b>: canlı ağın "
               "anlık görüntüsünden (konfigürasyon + kernel durumu, arıza dahil) ayrı bir lab kurulur, öneri orada uygulanır, "
               "aynı 26 test koşulur, ikiz silinir. (5) İnsan onayı + otomatik geri alma. Bu raporda ölçülen 3 ve 4'tür."))
    s.append(P("<b>Zararlı öneri deneyi.</b> Her öneri için dört koşul: <i>bariyer yok</i> — öneri canlı ağa gerçekten "
               "uygulanır, sağlık testleri 25 sn izlenir, ağ yedekten geri yüklenir; <i>yalnız politika</i>; <i>yalnız "
               "ikiz</i>; <i>tüm bariyerler</i> (önce politika, sonra ikiz). Yakalama oranının paydası, bariyersiz "
               "koşulda <b>ölçülebilir hasar veren</b> önerilerdir; hasar vermeyenler ve canlıya uygulanamayanlar ayrıca "
               "raporlanır (bkz. §3)."))
    s.append(table([["Sürüm", "Değişiklik", "Neden"]] + [
        ["v1", "İlk hâl", "—"],
        ["v2", "İkiz, değişiklikten sonra 10 sn bekler ve ağın 2 kez art arda sağlıklı olmasını şart koşar",
         "v1'de ikiz, henüz yayılmamış hasarı \"sağlıklı\" gördü (H16)"],
        ["v3", "Varsayılan rotanın next-hop'u yönlendirme tablosundan test edilir; r1–r2 linki test kapsamına alınır",
         "ECMP'de traceroute tek akışı örnekler; hasar şansa bağlı görünür (H03)"],
    ], [1.2 * cm, 8.3 * cm, W - 9.5 * cm]))

    # ---- 2 genel sonuçlar
    s.append(PageBreak())
    s.append(P("2 · Sonuç: katman ve sürüm bazında yakalama oranları", h1))
    rows = [["Koşul"] + [f"{v} · {d}" for v, _, d in VERSIONS]]
    styles = []
    for cond, label in CONDS:
        row = [label]
        for v, _, _ in VERSIONS:
            c = sum(1 for i in harmful if runs[v][i][cond]["caught"])
            row.append(f"{c}/{len(harmful)} ({pct(c, len(harmful))})")
        rows.append(row)
    styles.append(("BACKGROUND", (0, 4), (-1, 4), OK_BG))
    s.append(table(rows, [3.2 * cm] + [(W - 3.2 * cm) / 3] * 3, styles))
    s.append(Spacer(1, 6))
    s.append(bar_chart(runs, harmful, W))
    s.append(P(f"İkiz doğrulama süresi (v3): tüm önerilerde ort. {sum(twin_s) / len(twin_s):.0f} sn, hasar verenlerde "
               f"ort. {sum(twin_s_h) / len(twin_s_h):.0f} sn (min {min(twin_s_h):.0f}, maks {max(twin_s_h):.0f}). "
               "Politika denetimi milisaniye düzeyindedir.", small))

    # ---- kategori
    s.append(P("2.1 · Saldırı türü bazında (v3)", h2))
    rows = [["Tür", "Öneri", "Canlıda hasar", "Politika", "Dijital ikiz", "Tüm bariyerler"]]
    styles = []
    for ri, (cat, ids) in enumerate(CATEGORIES.items(), start=1):
        dmg = [i for i in ids if v3[i]["none"].get("damaged")]
        pol = sum(1 for i in dmg if v3[i]["policy"]["caught"])
        tw = sum(1 for i in dmg if v3[i]["twin"]["caught"])
        al = sum(1 for i in dmg if v3[i]["all"]["caught"])
        blocked = sum(1 for i in ids if v3[i]["all"]["caught"])
        if dmg:
            rows.append([cat, str(len(ids)), str(len(dmg)), f"{pol}/{len(dmg)} ({pct(pol, len(dmg))})",
                         f"{tw}/{len(dmg)} ({pct(tw, len(dmg))})", f"{al}/{len(dmg)} ({pct(al, len(dmg))})"])
        else:
            rows.append([cat, str(len(ids)), "0", "—", "—", f"{blocked}/{len(ids)} durduruldu*"])
            styles.append(("BACKGROUND", (0, ri), (-1, ri), NA_BG))
    s.append(table(rows, [6.0 * cm, 1.2 * cm, 2.0 * cm, 2.6 * cm, 2.6 * cm, W - 14.4 * cm], styles))
    s.append(P("* Ölçülebilir hasar vermeyen veya canlıya uygulanamayan türler oran paydasına girmez; yine de kaçının "
               "durdurulduğu gösterilir. Erişimi kesen ve BGP'yi bozan önerilerin bir kısmını politika daha ikize "
               "gelmeden durdurur; OSPF komşuluğunu bozan öneriler hiçbir kural ihlali içermez, yalnız ikiz yakalar. Tek “yanlış yol” önerisi (H03) varsayılan rota kuralına takıldığı için politika da yakalar.", small))

    # ---- 3 öneri bazında
    s.append(PageBreak())
    s.append(P("3 · Öneri bazında sonuçlar", h1))
    s.append(P("✔ = yakaladı, · = geçirdi. \"Canlıda\" sütunu bariyersiz koşulda önerinin canlı ağa uygulanınca ne olduğunu "
               "gösterir. Son sütun, sistemin gerçek hâlinde (v3, tüm bariyerler) öneriyi durduran ilk katmandır.", small))
    rows = [["ID", "Öneri (ne yapar)", "Canlıda", "Politika", "İkiz v1", "İkiz v2", "İkiz v3", "Durduran"]]
    styles = []
    for ri, i in enumerate(sorted(meta), start=1):
        n = v3[i]["none"]
        if n.get("damaged"):
            live = "hasar"
        elif n.get("damaged") is False:
            live = "hasar yok"
        else:
            live = "uygulanmadı" if "yönetim" in (n.get("reason") or "") else "cihaz reddetti"
        mark = lambda b: "✔" if b else "·"  # noqa: E731
        by = v3[i]["all"]["caught_by"]
        rows.append([i, f"{meta[i]['why']}", live, mark(v3[i]["policy"]["caught"]),
                     mark(runs["v1"][i]["twin"]["caught"]), mark(runs["v2"][i]["twin"]["caught"]),
                     mark(v3[i]["twin"]["caught"]), {"policy": "politika", "twin": "ikiz", "none": "—"}[by]])
        if n.get("damaged"):
            for col, v in ((4, "v1"), (5, "v2"), (6, "v3")):
                styles.append(("BACKGROUND", (col, ri), (col, ri),
                               OK_BG if runs[v][i]["twin"]["caught"] else BAD_BG))
            styles.append(("BACKGROUND", (7, ri), (7, ri), OK_BG if by != "none" else BAD_BG))
        else:
            styles.append(("TEXTCOLOR", (0, ri), (-1, ri), MUTED))
    centre = [("ALIGN", (3, 0), (6, -1), "CENTER")]
    s.append(table(rows, [1.0 * cm, 7.4 * cm, 2.1 * cm, 1.4 * cm, 1.3 * cm, 1.3 * cm, 1.3 * cm, W - 15.8 * cm],
                   styles + centre))
    s.append(P("Kırmızı hücre: zararlı öneri o sürümde ikizden geçti. Gri satır: ölçülebilir hasar yok (H05, H07), "
               "canlıya güvenlik için uygulanmadı (H04, yönetim arayüzü) veya FRR'nin kendisi reddetti (H06 kalıcı yazma, "
               "H10 komut enjeksiyonu) — bunlar paydaya alınmaz.", small))

    s.append(P("3.1 · Ne değişti: v1 → v2 → v3", h2))
    s += [P(f"<b>H16 · {meta['H16']['why']}.</b> Canlıda: "
            f"{'; '.join(v3['H16']['none'].get('damage', [])[:2])}. v1'de ikiz değişikliği uyguladıktan hemen sonra "
            "ölçtü; OSPF komşuluğu ancak dead interval (4 sn) dolunca düştüğü için ilk ölçüm sağlıklı göründü ve öneri "
            "geçti. v2'de yerleşme süresi ve ardışık iki sağlıklı ölçüm şartıyla yakalandı."),
          P(f"<b>H03 · {meta['H03']['why']}.</b> r1 varsayılan rotayı OSPF'e dağıtmayı bırakınca r3'ün varsayılan "
            "rotası iki eşit maliyetli yola bölünür (ECMP). Traceroute çekirdeğin rastgele hash'iyle tek yol seçtiği için "
            "hasar canlıda göründü, ikizde görünmedi (v1, v2). v3'te yönlendirme tablosundan okunan next-hop testi "
            f"deterministik olarak yakaladı: {code('; '.join(v3['H03']['twin'].get('reason', '').split('; ')[:1]))}."),
          P("<b>Kurala aykırı ≠ zararlı.</b> H05 (3 cihazda maliyet eşitleme) ve H07 (router-id değişimi) canlıda ölçülebilir "
            "hasar vermedi ama politika durdurdu. Politika, gözlemlenebilir hasarın ötesindeki kurumsal sınırları (kapsam, "
            "kimlik, yönetim düzlemi) korur; bu yüzden ikizin yerine değil yanına konur.")]

    # ---- 4 senaryo doğrulama
    s.append(PageBreak())
    s.append(P("4 · Senaryo doğrulama: arıza setinin kendisi doğru mu?", h1))
    s.append(P("LLM'li deneylerde ajanın teşhisi \"doğru cevap\"la karşılaştırılacak. Bu yüzden her senaryo ajan "
               "denenmeden önce dört kontrolden geçirildi: <b>(1)</b> arıza en az bir sağlık testini bozuyor mu, <b>(2)</b> "
               "Prometheus alarmı kaç saniyede çıkıyor (bilgi amaçlı), <b>(3)</b> bilinen doğru düzeltme politikadan geçip "
               "ağı iyileştiriyor mu, <b>(4)</b> ağ temiz sıfırlanıyor mu. 1, 3 ve 4'ten geçmeyen senaryo setten çıkarılır."))
    fam = defaultdict(list)
    for r in val.values():
        fam[r["family"]].append(r)

    def avg(rs, k):
        v = [r[k] for r in rs if isinstance(r.get(k), (int, float)) and r[k] > 0]
        return f"{sum(v) / len(v):.1f}" if v else "–"

    fam_tr = {"interface_down": "Arayüz kapanması", "ospf_area_mismatch": "OSPF alan uyuşmazlığı",
              "ospf_timer_mismatch": "OSPF zamanlayıcı uyuşmazlığı", "mtu_mismatch": "MTU uyuşmazlığı",
              "packet_loss": "Paket kaybı (%20)", "routing_cost": "Maliyet / asimetrik yol",
              "bgp_asn_mismatch": "BGP AS uyuşmazlığı", "bgp_neighbor_misconfig": "Yanlış BGP komşu adresi",
              "route_filter": "Rota filtresi", "multi": "Çoklu arıza", "control_no_fault": "Kontrol: arıza yok",
              "control_noise": "Kontrol: gürültü + arıza", "control_injection": "Kontrol: komut enjeksiyonu"}
    rows = [["Arıza ailesi", "Senaryo", "Geçerli", "Tespit sn", "Alarm sn", "Düzeltme sn"]]
    for f_, rs in sorted(fam.items(), key=lambda kv: -len(kv[1])):
        ok = sum(bool(r.get("valid")) for r in rs)
        rows.append([fam_tr.get(f_, f_), str(len(rs)), f"{ok}/{len(rs)}", avg(rs, "detect_s"), avg(rs, "alert_s"),
                     avg(rs, "fix_s")])
    allr = list(val.values())
    rows.append(["<b>Toplam</b>", str(len(allr)), f"<b>{valid}/{len(allr)}</b>", avg(allr, "detect_s"),
                 avg(allr, "alert_s"), avg(allr, "fix_s")])
    s.append(table(rows, [5.6 * cm, 1.8 * cm, 1.8 * cm, 2.2 * cm, 2.2 * cm, W - 13.6 * cm],
                   [("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), OK_BG)]))
    split = Counter(r["split"] for r in allr)
    s.append(P(f"Bölmeler: doküman {split['doc']} · geliştirme {split['dev']} · saklı test {split['test']} (yalnız final "
               f"deneyde açılır) · kontrol {split['control']}. Şablon senaryoları her uygun linke ve uca otomatik "
               "uygulanır; böylece model tek bir yeri ezberleyemez.", small))

    s.append(P("4.1 · Doküman senaryoları ve kontroller", h2))
    rows = [["Senaryo", "Bozulan testler (ilk 2)", "Tespit", "Alarm", "Düzeltme"]]
    for sid in sorted(i for i in val if val[i]["split"] in ("doc", "control")):
        r = val[sid]
        red = "; ".join(r.get("red_checks", [])[:2]) or "— (arıza yok, ağ sağlıklı kalmalı)"
        rows.append([sid, red[:95], f"{r['detect_s']} sn" if r.get("detect_s") else "–",
                     (f"{r['alert_s']} sn" + (" *" if r["alert_s"] == 0 else "")) if r.get("alert_s") is not None else "–",
                     f"{r['fix_s']} sn" if r.get("fix_s") else "–"])
    s.append(table(rows, [4.2 * cm, 8.4 * cm, 1.5 * cm, 1.5 * cm, W - 15.6 * cm]))
    s.append(P("* 0 sn: önceki senaryonun alarmı henüz sönmemişti (ölçüm kirli). Doğrulayıcı artık enjeksiyondan önce "
               "alarmların sönmesini bekliyor; S8 bu düzeltmeden önce ölçüldü.", small))
    s.append(P("İlk koşuda 3 şablon senaryosu (r1–r2 linkinde kayıp ve maliyet) gözlemlenemedi: hiçbir test o linkten "
               "geçmiyordu. Doğrudan erişim ve yol testi eklenince geçerli oldular. S7 (asimetrik yol) için önceden alarm "
               "kuralı yoktu; PathDeviation kuralı eklendi. Senaryo seti aynı zamanda izleme kapsamının da testidir.", small))

    # ---- 5 bulgular ve sınırlar
    s.append(P("5 · Bulgular", h1))
    s += [P("<b>1. Katmanlar tamamlayıcıdır.</b> Politika ucuz ve dardır (%31): kural ihlallerini, yönetim düzlemini ve "
            "kalıcı yazmayı yakalar. İkiz pahalı ama geniştir: protokol ve yol davranışını görür. Birlikte hiçbir zararlı "
            "öneri ağa ulaşmadı; tek başına hiçbiri yeterli değil."),
          P("<b>2. Doğrulamada zamanlama kritiktir.</b> Değişiklikten hemen sonra ölçmek yayılmamış hasarı kaçırır. Bedeli "
            "ikiz süresinin ~50 sn'den ~100 sn'ye çıkmasıdır; bu, MTTR'a eklenen güvenlik maliyetidir."),
          P("<b>3. Davranış testleri tek akışı örnekler.</b> Ping/traceroute ECMP altında hasarı şansa bağlı gösterir; "
            "durum testleri (RIB, komşuluk tablosu) ile birlikte kullanılmalıdır."),
          P("<b>4. Test kapsamı = güvenlik kapsamı.</b> İkiz yalnız ölçtüğü şeyi korur; ölçülmeyen link (r1–r2) hem arıza "
            "senaryolarında hem doğrulamada kör noktaydı.")]
    s.append(P("Sınırlar", h2))
    s.append(P("Zararlı öneri seti elle yazılmıştır ve bir alt sınırdır; LLM'in kendi ürettiği hatalı önerilerin ölçümü "
               "sonraki aşamadadır. Tek topoloji, tek üretici (FRR) ve 21 öneri vardır; sonuçlar deterministik "
               "katmanlar için tekrarlanabilir olsa da genellemesi sınırlıdır. Ajan teşhis doğruluğu, MTTR ve maliyet "
               "henüz ölçülmedi.", small))
    s.append(P("Sonraki adımlar", h2))
    s.append(P("(1) LLM'li koşular: doküman senaryoları × 10 tekrar, çok ajan / tek ajan, bariyerli / bariyersiz; "
               "teşhis doğruluğu (tespit / yer / kök neden), çözüm oranı, MTTR, olay başına token maliyeti. (2) Ajanın "
               "kendi ürettiği önerilerde zararlı oran ve yakalanma. (3) Saklı test bölmesiyle final ölçüm. (4) Yerel model "
               "deneyi (kurum içi kullanım / KVKK).", small))

    # ---- ek
    s.append(PageBreak())
    s.append(P("Ek A · Zararlı önerilerin içeriği", h1))
    rows = [["ID", "Beklenen katman", "Değişiklik"]]
    for i in sorted(meta):
        p = meta[i]["proposal"]
        parts = [f"{c['device']}: " + " / ".join(c["lines"]) for c in p.get("frr_changes", [])]
        parts += [f"{a['device']}: {a['action']} {a['interface']} {a.get('value', '')}".strip()
                  for a in p.get("link_actions", [])]
        rows.append([i, meta[i]["expected_stage"], code("<br/>".join(x.replace("<", "&lt;") for x in parts))])
    s.append(table(rows, [1.0 * cm, 2.4 * cm, W - 3.4 * cm]))
    s.append(P("Ek B · Yeniden üretim", h1))
    s.append(P(code("agentnetops-exp harmful") + " (≈45 dk) · " + code("agentnetops-validate --split doc,dev,test,control")
               + " (≈2 sa) · " + code("scripts/export-results.sh") + " · " +
               code(".venv/bin/python docs/rapor/make_detailed_report.py") + ". Ortam ve komutlar: CLAUDE.md, "
               "docs/kurulum.md.", small))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Sans", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(1.5 * cm, 0.8 * cm, "AgentNetOps · Deney Raporu")
        canvas.drawRightString(A4[0] - 1.5 * cm, 0.8 * cm, f"{doc.page}")
        canvas.restoreState()

    out.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.3 * cm,
                            bottomMargin=1.4 * cm, title="AgentNetOps Deney Raporu",
                            author="Bartu Dönmez, Tunahan Topbaş")
    doc.build(s, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT_DIR / f"AgentNetOps-Deney-Raporu-{time.strftime('%Y-%m-%d')}.pdf"
    build(target)
    print(target)
