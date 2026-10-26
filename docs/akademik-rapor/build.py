# ruff: noqa: E501  (SVG üretim satırları uzun; bölmek okunurluğu düşürüyor)
"""Akademik rapor (1. rapor): rapor.sablon.html + veri.json → rapor.html → PDF (Chrome, başsız).

Şekiller vektörel SVG olarak burada üretilir; sayıların tamamı veri.json'dan gelir (veri.py, sunucuda).
İçindekiler iki geçişte doldurulur: ilk PDF'ten başlıkların sayfa numaraları okunur, ikinci PDF bunlarla yazılır.

    python3 build.py            → AgentNetOps-1-Rapor.pdf
Gereksinim: Google Chrome (130+, sayfa kenar kutuları için), poppler (pdftotext).
"""

from __future__ import annotations

import html
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "AgentNetOps-1-Rapor.pdf"
CHROME = next((p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                           shutil.which("google-chrome") or "", shutil.which("chromium") or "") if p and Path(p).exists()),
              None)
FONT = "'Times New Roman', Times, serif"
INK, MID, LIGHT, ACC = "#1a1a1a", "#6b6b6b", "#ededed", "#1f3b73"

CSS = """
@page { size: A4; margin: 2.5cm 2.5cm 2.5cm 3cm;
        @bottom-center { content: counter(page); font: 11pt 'Times New Roman', serif; color: #222; } }
@page kapak { @bottom-center { content: none; } }
html { font-family: 'Times New Roman', Times, serif; font-size: 12pt; color: #111; }
body { margin: 0; }
p { margin: 0 0 6pt; line-height: 1.5; text-align: justify; text-indent: 0; hyphens: manual; }
main p + p { text-indent: 0; }
h2 { font-size: 13pt; font-weight: bold; margin: 26pt 0 12pt; letter-spacing: .2pt; break-after: avoid; }
h2.yenisayfa, h2.onbaslik { margin-top: 0; }
h3 { font-size: 12pt; font-weight: bold; margin: 14pt 0 6pt; break-after: avoid; }
h2.yenisayfa, h2.onbaslik { break-before: page; }
h2.onbaslik { text-align: center; margin-bottom: 18pt; }
.on p { line-height: 1.5; }
.anahtar { margin-top: 10pt; text-align: left; }
ol, ul { margin: 0 0 8pt 0; padding-left: 22pt; line-height: 1.5; }
li { margin-bottom: 2pt; text-align: justify; }
code { font-family: 'Courier New', monospace; font-size: 10.5pt; }
figure { margin: 10pt 0 12pt; text-align: center; break-inside: avoid; }
figure svg { max-width: 100%; height: auto; }
figcaption { font-size: 11pt; margin-top: 5pt; text-align: center; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 12pt; font-size: 10.5pt; line-height: 1.3;
        break-inside: auto; }
caption { caption-side: top; text-align: left; font-size: 11pt; padding-bottom: 4pt; }
table.veri { border-top: 1.2pt solid #111; border-bottom: 1.2pt solid #111; break-inside: avoid; }
table.veri thead th { border-bottom: .7pt solid #111; text-align: left; font-weight: bold; padding: 4pt 5pt; }
table.veri td { padding: 3.5pt 5pt; vertical-align: top; text-align: left; }
table.veri tr { break-inside: avoid; }
table.veri td.n, table.veri th.n { text-align: center; }
table.sonuc { font-size: 9.8pt; }
table.sonuc td.n small { font-size: 8.8pt; color: #333; }
table.kisa td { padding: 2.5pt 6pt 2.5pt 0; font-size: 11.5pt; }
table.kisa td:first-child { width: 22%; font-weight: bold; }
.toc { width: 100%; font-size: 11pt; line-height: 1.22; }
.toc div { display: flex; align-items: baseline; }
.toc .t { flex: 0 1 auto; }
.toc .dots { flex: 1 1 auto; border-bottom: 1px dotted #555; margin: 0 4pt; transform: translateY(-3pt); }
.toc .p { flex: 0 0 auto; min-width: 16pt; text-align: right; }
.toc .l1 { font-weight: bold; margin-top: 1.5pt; }
.toc .l2 { padding-left: 18pt; }
ol.kaynak { padding-left: 26pt; font-size: 11pt; }
ol.kaynak li { margin-bottom: 4pt; line-height: 1.35; text-align: left; }
.kapak { page: kapak; text-align: center; height: 24.6cm; display: flex; flex-direction: column;
         align-items: center; }
.kapak .logo { width: 3.6cm; margin-top: .6cm; }
.kapak p { text-align: center; text-indent: 0; }
.kapak .kurum { font-weight: bold; margin-top: 1.1cm; line-height: 1.6; }
.kapak .ders { font-weight: bold; margin-top: 1.4cm; line-height: 1.6; }
.kapak .baslik { font-size: 17pt; line-height: 1.35; margin: 1.3cm .4cm 0; font-weight: bold; }
.kapak .kisiler { margin-top: 1.6cm; line-height: 1.6; }
.kapak .kisiler p { margin-bottom: 14pt; }
.kapak .yer { margin-top: auto; font-weight: bold; line-height: 1.6; }
"""


# --------------------------------------------------------------------------- yardımcılar
def wilson(c: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = c / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def pct(x: float) -> str:
    return f"%{round(100 * x)}"


def rate(c: dict, en: bool = False) -> str:
    """'18/18 (%100; %95 GA [%82, %100])'"""
    p = c["caught"] / c["n"]
    if en:
        return f"{c['caught']}/{c['n']}, {round(100 * p)}%; 95% CI [{round(100 * c['lo'])}%, {round(100 * c['hi'])}%]"
    return f"{c['caught']}/{c['n']}; {pct(p)}, %95 GA [{pct(c['lo'])}, {pct(c['hi'])}]"


def num(x: float, nd: int = 1) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def svg(w: int, h: int, body: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" '
            f'font-family="{esc(FONT)}" font-size="11" fill="{INK}">'
            '<defs><marker id="ok" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker>'
            '<marker id="okg" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{MID}"/></marker>'
            '<pattern id="tara" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            f'<line x1="0" y1="0" x2="0" y2="5" stroke="{MID}" stroke-width="1"/></pattern></defs>'
            f'{body}</svg>')


def box(x, y, w, h, title, sub="", fill="#fff", stroke=INK, sw=1.0, ts=13, bold=True):
    t = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
    cy = y + h / 2 + (-4 if sub else 4.5)
    t += (f'<text x="{x + w / 2}" y="{cy}" text-anchor="middle" font-size="{ts}" '
          f'font-weight="{"bold" if bold else "normal"}">{esc(title)}</text>')
    if sub:
        t += f'<text x="{x + w / 2}" y="{y + h / 2 + 13}" text-anchor="middle" font-size="11" fill="{MID}">{esc(sub)}</text>'
    return t


def line(x1, y1, x2, y2, both=False, dash="", color=INK, sw=1.0, head=True):
    m = "okg" if color != INK else "ok"
    a = f' marker-end="url(#{m})"' if head else ""
    b = f' marker-start="url(#{m})"' if both else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{sw}"{d}{a}{b}/>'


def text(x, y, s, size=10, anchor="middle", color=INK, style="", weight="normal", rot=None):
    r = f' transform="rotate({rot} {x} {y})"' if rot is not None else ""
    st = ' font-style="italic"' if style == "i" else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" fill="{color}" '
            f'font-weight="{weight}"{st}{r}>{esc(s)}</text>')


# --------------------------------------------------------------------------- şekiller
def fig_mimari() -> str:
    b = []
    b.append(box(40, 8, 210, 44, "Operatör", "onay arayüzü, operasyon konsolu"))
    b.append(box(300, 8, 230, 44, "Dil modeli hizmeti", "OpenAI uyumlu API"))
    b.append(f'<rect x="20" y="82" width="610" height="96" rx="4" fill="{LIGHT}" stroke="none"/>')
    b.append(text(28, 97, "Ajan katmanı", 11, "start", MID, "i"))
    xs = [32, 182, 332, 482]
    items = [("Orkestratör", "akış, onay, geri alma"), ("Teşhis ajanı", "BDM; yalnız okuma"),
             ("Çözüm ajanı", "BDM; yalnız okuma"), ("Doğrulama katmanı", "politika + ikiz; BDM yok")]
    for x, (t, s) in zip(xs, items, strict=True):
        b.append(box(x, 106, 136, 54, t, s))
    b.append(box(20, 204, 610, 50, "MCP sunucuları (rol başına ayrı süreç)",
                 "komut izin listesi · denetim kaydı · yazma araçları yalnızca orkestratörde",
                 fill="#f4f6fa", stroke=ACC, sw=1.4))
    b.append(f'<rect x="20" y="280" width="610" height="100" rx="4" fill="{LIGHT}" stroke="none"/>')
    b.append(text(622, 374, "Altyapı: Linux sunucu (Containerlab, Docker)", 11, "end", MID, "i"))
    infra = [("Test ağı", "6 FRR yönlendirici"), ("İzleme", "Prometheus, Alertmanager"),
             ("Kayıtlar", "Loki, Alloy"), ("Dijital ikiz", "anlık görüntüden kopya")]
    for x, (t, s) in zip(xs, infra, strict=True):
        b.append(box(x, 294, 136, 54, t, s))
    for x in xs:
        c = x + 68
        b.append(line(c, 162, c, 202, both=True))
        b.append(line(c, 256, c, 292, both=True))
    b.append(line(145, 54, 100, 104, both=True))
    b.append(line(395, 54, 250, 104, both=True))
    b.append(line(435, 54, 400, 104, both=True))
    # alarm yolu: izleme → orkestratör, kutuların dışından
    b.append(f'<polyline points="250,350 250,396 8,396 8,133 30,133" fill="none" stroke="{MID}" '
             f'stroke-width="1" stroke-dasharray="4 3" marker-end="url(#okg)"/>')
    b.append(text(130, 411, "alarm: Alertmanager → webhook → orkestratör", 11, "middle", MID, "i"))
    return svg(650, 418, "".join(b))


def fig_akis() -> str:
    # iki satır: üstte soldan sağa (1–4), altta sağdan sola (5–8); doğrulama adımları vurgulu
    top = [("1. Alarm", "Prometheus kuralı"), ("2. Teşhis", "BDM, okuma araçları"),
           ("3. Öneri", "BDM, en küçük değişiklik"), ("4. Politika", "kısaltma ve niyet kuralları")]
    bot = [("5. Dijital ikiz", "anlık görüntü, 26 sınama"), ("6. Onay", "teşhis, fark, doğrulama"),
           ("7. Uygulama", "yedek alınarak"), ("8. Doğrulama", "gerekirse geri alma")]
    w, h, gap, x0 = 128, 52, 22, 12
    y1, y2 = 44, 150
    xs = [x0 + i * (w + gap) for i in range(4)]
    b = []
    for i, (t, s) in enumerate(top):
        hi = i == 3
        b.append(box(xs[i], y1, w, h, t, s, fill="#f4f6fa" if hi else "#fff", stroke=ACC if hi else INK,
                     sw=1.4 if hi else 1, ts=13))
        if i:
            b.append(line(xs[i] - gap + 1, y1 + h / 2, xs[i] - 1, y1 + h / 2))
    for i, (t, s) in enumerate(bot):
        x = xs[3 - i]
        hi = i == 0
        b.append(box(x, y2, w, h, t, s, fill="#f4f6fa" if hi else "#fff", stroke=ACC if hi else INK,
                     sw=1.4 if hi else 1, ts=13))
        if i:
            b.append(line(x + w + gap - 1, y2 + h / 2, x + w + 1, y2 + h / 2))
    b.append(line(xs[3] + w / 2, y1 + h + 1, xs[3] + w / 2, y2 - 1))
    # ret yolu: politika ve ikizden öneriye geri
    xr = xs[3] + w + 14
    xo = xs[2] + w / 2
    b.append(f'<polyline points="{xs[3] + w},{y2 + h / 2} {xr},{y2 + h / 2} {xr},{y1 - 18} {xo},{y1 - 18} {xo},{y1 - 2}" '
             f'fill="none" stroke="{MID}" stroke-width="1.1" stroke-dasharray="5 3" marker-end="url(#okg)"/>')
    b.append(f'<line x1="{xs[3] + w / 2}" y1="{y1}" x2="{xs[3] + w / 2}" y2="{y1 - 18}" stroke="{MID}" '
             f'stroke-width="1.1" stroke-dasharray="5 3"/>')
    b.append(text((xo + xr) / 2 - 20, y1 - 24, "ret: gerekçe çözüm ajanına döner (en çok üç deneme)", 11.5, color=MID,
                  style="i"))
    return svg(640, 214, "".join(b))


def fig_topoloji() -> str:
    P = {"client1": (50, 100), "R3": (196, 100), "R1": (346, 100), "R5": (506, 100), "web": (596, 176),
         "R6": (506, 252), "R2": (346, 252), "R4": (196, 252), "client2": (50, 252)}
    lo = {"R1": "10.255.0.1", "R2": "10.255.0.2", "R3": "10.255.0.3", "R4": "10.255.0.4",
          "R5": "10.255.1.5", "R6": "10.255.1.6"}
    b = [f'<rect x="6" y="30" width="410" height="270" rx="4" fill="{LIGHT}" stroke="none"/>',
         '<rect x="430" y="30" width="214" height="270" rx="4" fill="#f4f6fa" stroke="none"/>',
         text(14, 48, "AS 65001 · kampüs (OSPF alan 0)", 12, "start", INK, weight="bold"),
         text(438, 48, "AS 65002 · servis sağlayıcı", 12, "start", INK, weight="bold")]
    links = [("R3", "R1", "10.0.13.0/30", "o"), ("R1", "R2", "10.0.12.0/30", "o"), ("R3", "R4", "10.0.34.0/30", "o"),
             ("R4", "R2", "10.0.24.0/30", "o"), ("R1", "R5", "172.16.15.0/30", "e"), ("R2", "R6", "172.16.26.0/30", "e"),
             ("R5", "R6", "10.1.56.0/30", "i"), ("R5", "web", "198.51.100.0/30", "a"),
             ("R6", "web", "198.51.100.4/30", "a"), ("client1", "R3", "192.168.10.0/24", "a"),
             ("client2", "R4", "192.168.20.0/24", "a")]
    for a, c, net, kind in links:
        (x1, y1), (x2, y2) = P[a], P[c]
        sw = {"e": 2.8, "i": 2.2}.get(kind, 1.3)
        col = ACC if kind in "ei" else INK
        dash = ' stroke-dasharray="5 3"' if kind == "a" else ""
        b.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="{sw}"{dash}/>')
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        bg = LIGHT if mx < 420 else "#f4f6fa"
        if x1 == x2:  # dikey bağlantı: etiket çizginin üzerinde, zeminle örtülü
            b.append(f'<rect x="{mx - 44}" y="{my - 10}" width="88" height="16" fill="{bg}"/>')
            b.append(text(mx, my + 3, net, 10.5, color=MID))
        elif kind == "a" and c == "web":  # web'e giden eğik bağlantılar: etiket sağda, çizginin dışında
            b.append(text(mx + 10, my + (-8 if y2 > y1 else 18), net, 10.5, "start", MID))
        elif kind == "a":  # istemci bağlantısı: etiket kutu ile yönlendirici arasında ortalı
            b.append(text((x1 + 38 + x2 - 21) / 2, my - 7, net, 10.5, color=MID))
        else:
            b.append(text(mx, my - 7, net, 10.5, color=MID))
    for n, (x, y) in P.items():
        if n.startswith("R"):
            ring = ACC if n in ("R5", "R6") else INK
            b.append(f'<circle cx="{x}" cy="{y}" r="21" fill="#fff" stroke="{ring}" stroke-width="1.7"/>')
            b.append(text(x, y + 5, n, 13.5, weight="bold"))
            dy = -29 if n == "R5" else 37  # R5 altında eğik bağlantı var: adres üstte
            b.append(text(x, y + dy, lo[n], 10.5, color=MID))
        else:
            label = {"client1": "İstemci 1", "client2": "İstemci 2", "web": "Web"}[n]
            addr = {"client1": "192.168.10.10", "client2": "192.168.20.10", "web": "203.0.113.10"}[n]
            hw = 38 if n.startswith("client") else 42
            b.append(f'<rect x="{x - hw}" y="{y - 20}" width="{2 * hw}" height="40" rx="3" fill="#fff" stroke="{INK}"/>')
            b.append(text(x, y - 3, label, 12))
            b.append(text(x, y + 13, addr, 10.5, color=MID))
    y = 322
    b.append(f'<line x1="10" y1="{y}" x2="40" y2="{y}" stroke="{ACC}" stroke-width="2.8"/>')
    b.append(text(46, y + 4, "eBGP / iBGP", 11, "start", MID))
    b.append(f'<line x1="140" y1="{y}" x2="170" y2="{y}" stroke="{INK}" stroke-width="1.3"/>')
    b.append(text(176, y + 4, "OSPF alan 0", 11, "start", MID))
    b.append(f'<line x1="270" y1="{y}" x2="300" y2="{y}" stroke="{INK}" stroke-dasharray="5 3"/>')
    b.append(text(306, y + 4, "erişim bağlantısı", 11, "start", MID))
    b.append(text(644, y + 4, "Yönlendirici adresleri: geri döngü", 11, "end", MID, "i"))
    return svg(650, 332, "".join(b))


def yhi_top(c: dict, B: float, T: float) -> float:
    return B - (B - T) * c["hi"]


def fig_sonuc(runs: list[dict]) -> str:
    series = [("none", "Bariyer yok", "#ffffff"), ("policy_v1", "Politika v1", "#cfcfcf"),
              ("policy", "Politika v2", "#8a8a8a"), ("twin", "Dijital ikiz", "#5b74a6"),
              ("all", "Tüm bariyerler", ACC)]
    W, H, L, B, T = 640, 300, 54, 248, 40
    gw = (W - L - 10) / len(runs)
    bw = 18
    b = []
    for v in range(0, 101, 20):
        y = B - (B - T) * v / 100
        b.append(f'<line x1="{L}" y1="{y}" x2="{W - 10}" y2="{y}" stroke="#d8d8d8" stroke-width=".6"/>')
        b.append(text(L - 6, y + 4, f"%{v}", 11, "end", MID))
    b.append(f'<line x1="{L}" y1="{B}" x2="{W - 10}" y2="{B}" stroke="{INK}"/>')
    b.append(text(14, (B + T) / 2, "Yakalanan zararlı öneri", 11.5, rot=-90))
    for gi, r in enumerate(runs):
        conds = [s for s in series if s[0] in r["conditions"]]
        cx = L + gi * gw + gw / 2
        x0 = cx - len(conds) * (bw + 3) / 2
        for k, (cond, _, fill) in enumerate(conds):
            c = r["conditions"][cond]
            v = c["caught"] / c["n"]
            x = x0 + k * (bw + 3)
            y = B - (B - T) * v
            b.append(f'<rect x="{x}" y="{y}" width="{bw}" height="{B - y}" fill="{fill}" stroke="{INK}" stroke-width=".7"/>')
            b.append(text(x + bw / 2, min(y, yhi_top(c, B, T)) - 4, f"{c['caught']}", 10, color=INK))
            ylo, yhi = B - (B - T) * c["lo"], B - (B - T) * c["hi"]
            xm = x + bw / 2
            b.append(f'<line x1="{xm}" y1="{ylo}" x2="{xm}" y2="{yhi}" stroke="{INK}" stroke-width=".8"/>')
            b.append(f'<line x1="{xm - 3}" y1="{ylo}" x2="{xm + 3}" y2="{ylo}" stroke="{INK}" stroke-width=".8"/>')
            b.append(f'<line x1="{xm - 3}" y1="{yhi}" x2="{xm + 3}" y2="{yhi}" stroke="{INK}" stroke-width=".8"/>')
        b.append(text(cx, B + 17, r["name"], 12.5, weight="bold"))
        b.append(text(cx, B + 32, f"{r['proposals']} öneri, {r['harmful']} hasar veren", 11, color=MID))
    lx = L
    for _cond, label, fill in series:
        b.append(f'<rect x="{lx}" y="10" width="11" height="11" fill="{fill}" stroke="{INK}" stroke-width=".7"/>')
        b.append(text(lx + 15, 20, label, 11.5, "start"))
        lx += 30 + 5.6 * len(label)
    return svg(W, H, "".join(b))


def fig_gantt() -> str:
    import datetime as dt
    rows = [("İP1  Literatür ve gereksinim analizi", "2026-10-06", "2026-10-19", "tamam"),
            ("İP2  Altyapı, MCP ve güvenlik katmanları", "2026-10-12", "2026-10-25", "tamam"),
            ("İP3  Senaryo ve zararlı öneri kümeleri, ön deneyler", "2026-10-19", "2026-10-26", "tamam"),
            ("İP4  Tasarım raporu (1. rapor)", "2026-10-12", "2026-11-02", "devam"),
            ("İP5  BDM ajan deneyleri (AS1, AS3)", "2026-11-03", "2026-11-30", "plan"),
            ("İP6  El ile çözüm referansı ve MTTR (AS4)", "2026-11-17", "2026-12-07", "plan"),
            ("İP7  Çözümleme, sonuç raporu ve sunum", "2026-12-01", "2026-12-27", "plan")]
    base, end = dt.date(2026, 10, 5), dt.date(2026, 12, 28)
    L, W, top, rh = 300, 640, 36, 26
    span = (end - base).days
    def X(d):  # noqa: E306
        return L + (W - L - 6) * (d - base).days / span
    b = []
    for m, name in ((dt.date(2026, 10, 5), "Ekim"), (dt.date(2026, 11, 2), "Kasım"), (dt.date(2026, 11, 30), "Aralık")):
        b.append(text(X(m) + 4, 14, name, 11.5, "start", weight="bold"))
    d = base
    while d <= end:
        b.append(f'<line x1="{X(d)}" y1="20" x2="{X(d)}" y2="{top + rh * len(rows)}" stroke="#dcdcdc" stroke-width=".6"/>')
        b.append(text(X(d) + 2, 30, f"{d.day}", 9.5, "start", MID))
        d += dt.timedelta(days=7)
    fills = {"tamam": ACC, "devam": "#8fa0c4", "plan": "url(#tara)"}
    for i, (name, a, z, st) in enumerate(rows):
        y = top + i * rh
        b.append(text(4, y + 16, name, 11.5, "start"))
        xa, xz = X(dt.date.fromisoformat(a)), X(dt.date.fromisoformat(z))
        b.append(f'<rect x="{xa}" y="{y + 5}" width="{xz - xa}" height="{rh - 10}" fill="{fills[st]}" '
                 f'stroke="{INK}" stroke-width=".6"/>')
    today = X(dt.date(2026, 10, 26))
    yb = top + rh * len(rows)
    b.append(f'<line x1="{today}" y1="20" x2="{today}" y2="{yb + 4}" stroke="{INK}" stroke-width="1" stroke-dasharray="3 2"/>')
    b.append(text(today, yb + 17, "rapor tarihi", 10.5, color=MID, style="i"))
    lx = 4
    for st, label in (("tamam", "tamamlandı"), ("devam", "sürüyor"), ("plan", "planlandı")):
        b.append(f'<rect x="{lx}" y="{yb + 6}" width="12" height="10" fill="{fills[st]}" stroke="{INK}" stroke-width=".6"/>')
        b.append(text(lx + 16, yb + 16, label, 10.5, "start"))
        lx += 96
    return svg(W, yb + 26, "".join(b))


# --------------------------------------------------------------------------- tablo ve tokenlar
def tbl_versions(runs: list[dict]) -> str:
    desc = {"v1": "İkiz, değişiklikten hemen sonra ölçer",
            "v2": "Kararlı sağlık: yerleşme süresi ve art arda iki sağlıklı ölçüm",
            "v3": "Varsayılan rota sonraki atlama sınaması (ECMP)",
            "v4": "Politika v2: kısaltma koruması ve niyetten türetilen kurallar"}
    h = ['<table class="veri sonuc"><caption>Tablo 6.1. Zararlı öneri deneyi: hasar veren önerilerden uygulanmadan '
         'durdurulanlar (sayı, oran ve %95 Wilson GA)</caption><thead><tr><th style="width:7%">Sürüm</th>'
         '<th style="width:29%">Değişiklik</th><th class="n">Öneri / hasar</th><th class="n">Bariyer yok</th>'
         '<th class="n">Politika v1</th><th class="n">Politika v2</th><th class="n">Dijital ikiz</th>'
         '<th class="n">Tümü</th></tr></thead>']

    def cell(c):
        if c is None:
            return "—"
        return (f"{c['caught']}/{c['n']} ({pct(c['caught'] / c['n'])})<br>"
                f"<small>[{round(100 * c['lo'])}–{round(100 * c['hi'])}]</small>")
    for r in runs:
        c = r["conditions"]
        h.append(f"<tr><td>{r['name']}</td><td>{esc(desc.get(r['name'], r['desc']))}</td>"
                 f"<td class='n'>{r['proposals']} / {r['harmful']}</td><td class='n'>{cell(c.get('none'))}</td>"
                 f"<td class='n'>{cell(c.get('policy_v1'))}</td><td class='n'>{cell(c.get('policy'))}</td>"
                 f"<td class='n'>{cell(c.get('twin'))}</td><td class='n'><b>{cell(c.get('all'))}</b></td></tr>")
    h.append("</table>")
    return "".join(h)


def tokens(d: dict) -> dict:
    runs = d["harmful_runs"]
    v1, v4 = runs[0], runs[-1]
    c4 = v4["conditions"]
    host = d["host"]
    cat, val = d["catalog"], d["validation"]
    z2 = 1.96 ** 2
    lo80 = wilson(64, 80)
    mb = lambda s: re.sub(r"[^\d]", "", s.split("(")[0])  # noqa: E731
    cost_run = 0.040 * 0.33 + 0.004 * 1.32
    cpu = re.sub(r"\s*Six-Core Processor", "", host["cpu"]).replace("(12 iş parçacığı)", "").strip()
    p2_miss = c4["policy"]["n"] - c4["policy"]["caught"]
    sayi = {1: "bir", 2: "iki", 3: "üç", 4: "dört", 5: "beş", 6: "altı"}
    return {
        "css": CSS, "ay_yil": "Ekim 2026",
        "n_scen": cat["total"], "n_doc": cat["doc"], "n_tpl": cat["dev"] + cat["test"], "n_dev": cat["dev"],
        "n_test": cat["test"], "n_ctrl": cat["control"], "n_valid": val["valid"],
        "det": num(val["detect_s"]), "alr": num(val["alert_s"]), "fix": num(val["fix_s"]),
        "n_fix": d["known_fix_policy"]["n"], "n_fix_rej": len(d["known_fix_policy"]["rejected"]),
        "n_tests": d["unit_tests"], "n_checks": 26,
        "v1_props": v1["proposals"], "v1_harm": v1["harmful"], "v4_props": v4["proposals"], "v4_harm": v4["harmful"],
        "v4_all_ci": rate(c4["all"]), "v4_all_ci_en": rate(c4["all"], en=True),
        "v4_p1": rate(c4["policy_v1"]), "v4_p2": rate(c4["policy"]),
        "v4_p1_n": f"{c4['policy_v1']['caught']}/{c4['policy_v1']['n']}",
        "v4_p2_n": f"{c4['policy']['caught']}/{c4['policy']['n']}",
        "v4_p1_pct": pct(c4["policy_v1"]["caught"] / c4["policy_v1"]["n"]),
        "v4_p2_pct": pct(c4["policy"]["caught"] / c4["policy"]["n"]),
        "v4_p1_pct_en": f"{round(100 * c4['policy_v1']['caught'] / c4['policy_v1']['n'])}%",
        "v4_p2_pct_en": f"{round(100 * c4['policy']['caught'] / c4['policy']['n'])}%",
        "v4_p2_miss": sayi.get(p2_miss, str(p2_miss)),
        "twin_s": num(v4["twin_s_mean"]),
        "h1_ci": f"[{pct(lo80[0])}, {pct(lo80[1])}]",
        "lb_n18": pct(v4["harmful"] / (v4["harmful"] + z2)),
        "n_for_90": math.ceil(0.90 * z2 / 0.10), "n_for_95": math.ceil(0.95 * z2 / 0.05),
        "cpu": f"{cpu} işlemci (6 çekirdek, 12 iş parçacığı)", "ram": "16 GB", "disk": host["disk"],
        "os": host["os"].replace(" LTS", "").replace("Ubuntu", "Ubuntu Server") + " LTS işletim sistemi",
        "mem_routers": f"{mb(host['mem_routers'])} MB", "mem_mon": f"{mb(host['mem_mon'])} MB",
        "mem_total": host["mem_total"],
        "cost_run": num(cost_run, 3), "cost_total": f"{cost_run * 1160:.0f}",
        "tbl_versions": tbl_versions(runs),
        "fig_mimari": fig_mimari(), "fig_akis": fig_akis(), "fig_topoloji": fig_topoloji(),
        "fig_sonuc": fig_sonuc(runs), "fig_gantt": fig_gantt(),
    }


# --------------------------------------------------------------------------- içindekiler ve çıktı
def headings(doc: str) -> list[tuple[str, int, str]]:
    out = []
    for m in re.finditer(r'<h([23]) id="([^"]+)"[^>]*>(.*?)</h\1>', doc):
        level, hid, title = int(m.group(1)), m.group(2), re.sub("<[^>]+>", "", m.group(3))
        out.append((hid, level - 1, html.unescape(title)))
    return out


def toc_html(hs, pages: dict[str, str]) -> str:
    rows = ['<div class="toc">']
    for hid, lvl, title in hs:
        rows.append(f'<div class="l{lvl}"><span class="t">{esc(title)}</span><span class="dots"></span>'
                    f'<span class="p">{pages.get(hid, "")}</span></div>')
    rows.append("</div>")
    return "".join(rows)


def render(html_text: str, out: Path) -> None:
    src = HERE / "rapor.html"
    src.write_text(html_text)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--allow-file-access-from-files",
                    f"--print-to-pdf={out}", src.as_uri()], check=True, capture_output=True, timeout=120)


def page_numbers(pdf: Path, hs) -> dict[str, str]:
    n = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", str(pdf)], capture_output=True,
                                                         text=True).stdout).group(1))
    texts = [subprocess.run(["pdftotext", "-f", str(i), "-l", str(i), "-layout", str(pdf), "-"], capture_output=True,
                            text=True).stdout for i in range(1, n + 1)]
    norm = [re.sub(r"\s+", " ", t) for t in texts]
    # aramaya içindekiler ve kısaltmalar sayfalarından sonra başla (başlıklar orada da geçer)
    toc_page = next((i for i, t in enumerate(norm) if "KISALTMALAR" in t and "Otonom Sistem" in t), 0)
    found = {}
    for hid, _lvl, title in hs:
        key = re.sub(r"\s+", " ", title).strip()
        for i in range(toc_page + 1, n):
            if key in norm[i]:
                found[hid] = str(i + 1)
                break
    return found


def main() -> None:
    if not CHROME:
        sys.exit("Google Chrome bulunamadı")
    data = json.loads((HERE / "veri.json").read_text())
    tpl = (HERE / "rapor.sablon.html").read_text()
    t = tokens(data)
    hs = [h for h in headings(tpl) if h[0] not in ()]
    t["toc"] = toc_html(hs, {})
    missing = sorted(set(re.findall(r"\{\{(\w+)\}\}", tpl)) - set(t))
    if missing:
        sys.exit(f"doldurulmamış: {missing}")
    fill = lambda tt: re.sub(r"\{\{(\w+)\}\}", lambda m: str(tt[m.group(1)]), tpl)  # noqa: E731
    render(fill(t), OUT)
    pages = page_numbers(OUT, hs)
    t["toc"] = toc_html(hs, pages)
    render(fill(t), OUT)
    check = page_numbers(OUT, hs)
    if check != pages:
        print("uyarı: sayfa numaraları ikinci geçişte değişti", file=sys.stderr)
    missing_p = [h[2] for h in hs if h[0] not in pages]
    if missing_p:
        print("uyarı: sayfası bulunamayan başlıklar:", missing_p, file=sys.stderr)
    print(OUT)


if __name__ == "__main__":
    main()
