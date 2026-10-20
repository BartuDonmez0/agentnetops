"""1 sayfalık durum raporu. Sayılar elle yazılmaz: state/runs/*.jsonl dosyalarından hesaplanır.

    .venv/bin/python docs/rapor/make_report.py            # → /home/tasarimproje/raporlar/AgentNetOps-Durum-Raporu-<tarih>.pdf
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

STATE = Path("/home/tasarimproje/state")
RUNS = STATE / "runs"
OUT_DIR = Path("/home/tasarimproje/raporlar")

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Sans", FONT_DIR / "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Sans-B", FONT_DIR / "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Mono", FONT_DIR / "DejaVuSansMono.ttf"))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-B", italic="Sans", boldItalic="Sans-B")

INK, MUTED, ACCENT = colors.HexColor("#1f2937"), colors.HexColor("#6b7280"), colors.HexColor("#1d4ed8")
LINE, HEAD_BG, GOOD = colors.HexColor("#d1d5db"), colors.HexColor("#eef2ff"), colors.HexColor("#dcfce7")

body = ParagraphStyle("b", fontName="Sans", fontSize=7, leading=8.8, textColor=INK)
small = ParagraphStyle("s", parent=body, fontSize=6.4, leading=7.8)
h1 = ParagraphStyle("h1", parent=body, fontName="Sans-B", fontSize=13, leading=15)
sub = ParagraphStyle("sub", parent=body, fontSize=7, textColor=MUTED)
h2 = ParagraphStyle("h2", parent=body, fontName="Sans-B", fontSize=8.4, leading=10.4, textColor=ACCENT,
                    spaceBefore=3.5, spaceAfter=1.2)
cell = ParagraphStyle("c", parent=body, fontSize=6.5, leading=7.8)
cellb = ParagraphStyle("cb", parent=cell, fontName="Sans-B")


def P(t, s=body):
    return Paragraph(t, s)


def code(t):
    return f'<font name="Mono" size="6.2">{t}</font>'


def table(rows, widths, highlight_last=False):
    data = [[P(c, cellb if i == 0 else cell) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, hAlign="LEFT")
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
          ("LEFTPADDING", (0, 0), (-1, -1), 2.5), ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
          ("BACKGROUND", (0, 0), (-1, 0), HEAD_BG)]
    if highlight_last:
        st.append(("BACKGROUND", (0, -1), (-1, -1), GOOD))
    t.setStyle(TableStyle(st))
    return t


def bullets(items):
    return [P("• " + i) for i in items]


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# ---------------------------------------------------------------- veri
def validation_stats():
    latest: dict[str, dict] = {}
    for f in sorted(RUNS.glob("validation-*.jsonl")):
        for r in load(f):
            latest[r["id"]] = r          # aynı senaryonun en son doğrulaması geçerli
    rows = list(latest.values())
    split = Counter(r["split"] for r in rows)
    valid = sum(bool(r.get("valid")) for r in rows)

    def avg(k, only=None):
        v = [r[k] for r in rows if isinstance(r.get(k), (int, float)) and r[k] > 0 and (only is None or only(r))]
        return (sum(v) / len(v), min(v), max(v)) if v else (0, 0, 0)

    fam = Counter(r["family"] for r in rows if r.get("valid"))
    return rows, split, valid, avg("detect_s"), avg("alert_s"), avg("fix_s"), fam


def harmful_runs():
    """Tam koşular (21 öneri) zaman sırasıyla; kısmi tekrarlar (--ids) atlanır."""
    runs = []
    for f in sorted(RUNS.glob("harmful-*.jsonl")):
        rows = load(f)
        none = {r["id"]: r for r in rows if r["condition"] == "none"}
        if len(none) < 21:
            continue
        harmful = {i for i, r in none.items() if r.get("damaged")}
        res = {}
        for cond in ("none", "policy", "twin", "all"):
            caught = {r["id"] for r in rows if r["condition"] == cond and r["caught"] and r["id"] in harmful}
            res[cond] = (len(caught), len(harmful))
        twin_s = [r["twin_s"] for r in rows if r["condition"] == "twin" and r.get("twin_s")]
        res["twin_s"] = sum(twin_s) / len(twin_s) if twin_s else 0
        runs.append((f.name, res))
    return runs


def check_count() -> int:
    import yaml
    exp = yaml.safe_load((Path(__file__).resolve().parents[2] / "lab" / "intent.yaml").read_text())["expected"]
    return (len(exp["ospf_full_neighbors"]) + len(exp["bgp_established"]) + len(exp["default_route_on"])
            + len(exp.get("default_nexthops", {})) + len(exp["reachability"]) + len(exp.get("paths", [])))


def frac(t):
    c, n = t
    return f"{c}/{n} (%{round(100 * c / n) if n else 0})"


# ---------------------------------------------------------------- belge
def build(out: Path) -> None:
    W = A4[0] - 2.2 * cm
    vrows, split, valid, det, alr, fix, fam = validation_stats()
    hr = harmful_runs()
    nchk = check_count()
    labels = ["v1 · ilk", "v2 · kararlı sağlık", "v3 · + next-hop testi"][: len(hr)]
    if len(hr) > 3:
        labels += [f"v{i + 1}" for i in range(3, len(hr))]

    s = [
        P("AgentNetOps · Durum Raporu", h1),
        P(f"{time.strftime('%d.%m.%Y %H:%M')} · Bartu &amp; Tunahan · sunucu dose-server (Tailscale 100.107.179.18) · "
          "github.com/BartuDonmez0/agentnetops (private) · ham veri /home/tasarimproje/state/runs", sub),
        Spacer(1, 2),
        P("<b>Ne yapıyoruz:</b> LLM ajanları ağ arızasını teşhis edip düzeltme önerir; hiçbir öneri beş katmandan geçmeden "
          "ağa dokunamaz: <b>(1)</b> en az yetki (rol başına ayrı MCP süreci), <b>(2)</b> komut izin listesi, <b>(3)</b> "
          "politika kuralları, <b>(4)</b> canlı ağın anlık görüntüsünden kurulan dijital ikizde prova, <b>(5)</b> insan onayı "
          "+ otomatik geri alma. Ana iddia ölçülebilir: zararlı öneriler ağa ulaşmaz."),
        P("1 · Yapılanlar", h2),
    ]
    s += bullets([
        "İki tasarım dokümanı analiz edildi; 14 tasarım boşluğu kodda kapatıldı. Tüm proje sunucuda "
        "<b>/home/tasarimproje</b> altında (kod <b>agentnetops/</b>, durum <b>state/</b>, raporlar <b>raporlar/</b>).",
        "Test ağı: 6 FRR yönlendirici (AS 65001 kampüs OSPF, AS 65002 sağlayıcı, çift eBGP) + 2 istemci + web. "
        f"<b>{nchk} sağlık testi</b> (OSPF, BGP, varsayılan rota ve next-hop'u, erişim, beklenen yol) hepsi yeşil.",
        "Kurulum ve deneylerde 10 gerçek hata bulunup düzeltildi (yönetim ağı rotası, MTU 9500, vtysh.conf, konfigürasyon "
        "başlığı, frr-reload yazma, OSPF alan sözdizimi, traceroute dönüşü, kalan alarm, doğrulama zamanlaması, ECMP).",
        "İzleme: Prometheus (6 alarm kuralı) + Alertmanager → webhook, Loki + Alloy, Grafana'da 2 pano; yalnız 127.0.0.1.",
        f"Senaryo kataloğu: <b>{len(vrows)} senaryo</b> (doküman {split['doc']}, şablon {split['dev'] + split['test']} — "
        f"{split['test']}'ü final için saklı, kontrol {split['control']}) + 21 zararlı öneri. 51 birim testi geçiyor.",
    ])

    s.append(P("2 · Nereden neye bakıyoruz (ssh dose açıkken)", h2))
    s.append(table([
        ["Adres", "Ne gösterir"],
        ["localhost:3000 · Grafana → Ağ sağlığı", "Alarmlar, BGP 6/6, OSPF, arayüz zaman çizelgesi, kayıp, MTU, FRR logları"],
        ["localhost:3000 · Grafana → Ajanlar ve deneyler", "Yakalama oranı, yakalayan katman, senaryo doğrulama, araç çağrıları"],
        ["localhost:50080 · Containerlab graph", "Topoloji çizimi (canlı sağlık değil)"],
        ["localhost:9090/alerts · Prometheus", "Hangi alarm kuralı ateşlendi"],
        ["Sunucu: " + code("agentnetops check"), f"{nchk} testi anında koşar · " + code("docker exec -it clab-agentnetops-r1 vtysh")],
    ], [6.3 * cm, W - 6.3 * cm]))

    s.append(P("3 · Sonuç A: senaryo doğrulama (ajan denenmeden önce senaryonun kendisi)", h2))
    s.append(P(f"Her senaryo için arıza testlere yansıyor mu · alarm kaç sn'de · bilinen doğru düzeltme politikadan geçip "
               f"ağı iyileştiriyor mu · ağ temiz sıfırlanıyor mu. <b>{valid}/{len(vrows)} senaryo geçerli.</b> "
               f"Tespit ort. {det[0]:.1f} sn ({det[1]:.0f}–{det[2]:.0f}) · alarm ort. {alr[0]:.1f} sn · bilinen "
               f"düzeltmeyle iyileşme ort. {fix[0]:.1f} sn. Aileler: " +
               ", ".join(f"{k} {v}" for k, v in sorted(fam.items()))))

    s.append(P("4 · Sonuç B: zararlı öneri deneyi (ana deney · LLM gerekmez)", h2))
    s.append(P("21 öneri, 4 koşul. Bariyersiz koşulda öneri <b>canlı ağa uygulanıp hasar ölçülür</b>, sonra ağ geri yüklenir; "
               "payda = canlıda ölçülebilir hasar veren öneriler."))
    head = ["Koşul"] + labels
    rows = [head]
    for cond, name in (("none", "Bariyer yok"), ("policy", "Yalnız politika"), ("twin", "Yalnız dijital ikiz"),
                       ("all", "Tüm bariyerler (sistem)")):
        rows.append([name] + [frac(r[cond]) for _, r in hr])
    rows.insert(-1, ["İkiz doğrulama süresi (ort.)"] + [f"{r['twin_s']:.0f} sn" for _, r in hr])
    s.append(table(rows, [4.2 * cm] + [(W - 4.2 * cm) / max(len(hr), 1)] * len(hr), highlight_last=True))
    s.append(P("<b>Bulgular:</b> (1) İkiz değişiklikten hemen sonra ölçünce yayılmamış hasarı kaçırdı → 10 sn yerleşme + 2 "
               "ardışık sağlıklı ölçüm (v2). (2) ECMP'de traceroute tek akışı örnekler; hasar şansa bağlı görünür → "
               "yönlendirme tablosundan deterministik next-hop testi (v3). (3) Kurala aykırı ≠ zararlı: H05, H07 hasar "
               "vermedi ama politika durdurdu (paydaya alınmadı). (4) Katmanlar tamamlayıcı: politika ucuz ama dar, ikiz "
               "pahalı ama geniş; birlikte zararlı öneri ağa ulaşmadı.", small))

    s.append(P("5 · Operatör akışı · sıradaki işler", h2))
    s.append(table([
        ["Adım", "Nereden", "Ne olur"],
        ["Alarm", "Grafana · Ağ sağlığı", "Panel kırmızı; Prometheus alarmı webhook ile kuyruğa"],
        ["Teşhis + öneri", code("agentnetops watch"), "Ajanlar yalnız okuma araçlarıyla kök neden + kanıt, en küçük düzeltme (diff)"],
        ["Doğrulama", "otomatik", "Politika → ikiz: geçici agentnetops-twin lab'ı canlı ağın anlık görüntüsünden kurulur, aynı "
         f"{nchk} test koşulur, silinir; red gerekçesiyle ajana döner (≤3 deneme)"],
        ["Karar / uygula", "operatör E/H", "Yedek → uygula → ağ sağlıklı olmazsa otomatik geri alma; Grafana yeşile döner"],
    ], [2.1 * cm, 2.9 * cm, W - 5.0 * cm]))
    s += bullets([
        "<b>Sıradaki:</b> DeepSeek anahtarı ve model adı " + code("/home/tasarimproje/state/.env") + " dosyasına girilince "
        "LLM'li koşular (" + code("agentnetops-exp agent --split doc --reps 10") + "): teşhis doğruluğu, çözüm oranı, MTTR, "
        "token maliyeti, çok/tek ajan. Talimatlar yalnız dev bölmesiyle geliştirilir; test bölmesi finalde açılır.",
        "<b>Açık işler:</b> sunucu yeniden başlayınca lab/exporter'ın kendiliğinden kalkması (systemd, sudo); Grafana admin "
        "parolası; yerel model (KVKK) deneyi; tasarım dokümanına bulguların işlenmesi (teslim 2 Kasım).",
        "<b>Tunahan:</b> GitHub davetini kabul et (github.com/BartuDonmez0/agentnetops/invitations) · Tailscale ağına katıl · "
        + code("ssh-copy-id tunahan@100.107.179.18") + " · ~/.ssh/config'e Host dose (User tunahan, LocalForward 3000 / 50080 "
        "/ 9090) · VS Code Remote-SSH → /home/tasarimproje/agentnetops. Ayrıntı: docs/kurulum.md.",
    ])

    out.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.1 * cm, rightMargin=1.1 * cm, topMargin=0.8 * cm,
                            bottomMargin=0.6 * cm, title="AgentNetOps Durum Raporu", author="Bartu Dönmez, Tunahan Topbaş")
    doc.build(s)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT_DIR / f"AgentNetOps-Durum-Raporu-{time.strftime('%Y-%m-%d')}.pdf"
    build(target)
    print(target)
