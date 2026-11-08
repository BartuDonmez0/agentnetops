"""Tasarım dokümanı şekilleri (PNG). Topoloji intent.yaml + layout.yaml'dan, sonuç grafiği deney verisinden üretilir.

    .venv/bin/python docs/tasarim-dokumani/sekiller.py      → docs/tasarim-dokumani/sekiller/*.png
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from agentnetops.intent import Intent  # noqa: E402
from agentnetops.reporting import harmful_runs  # noqa: E402

OUT = Path(__file__).parent / "sekiller"
INK, MUTED, LINE = "#1f2937", "#6b7280", "#cbd5e1"
BLUE, GREEN, AMBER, RED, VIOLET, SKY = "#2563eb", "#16a34a", "#f59e0b", "#dc2626", "#7c3aed", "#0ea5e9"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": LINE})


def box(ax, x, y, w, h, title, sub="", fc="#f8fafc", ec=LINE, bold=True, tc=INK, lw=1.2):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12", fc=fc, ec=ec, lw=lw))
    ax.text(x + w / 2, y + h / 2 + (0.13 if sub else 0), title, ha="center", va="center", fontsize=9.5,
            fontweight="bold" if bold else "normal", color=tc)
    if sub:
        ax.text(x + w / 2, y + h / 2 - 0.2, sub, ha="center", va="center", fontsize=7.5, color=MUTED)


def arrow(ax, a, b, color=MUTED, style="-|>", ls="-", lw=1.2):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle=style, mutation_scale=10, color=color, lw=lw, linestyle=ls))


def mimari():
    fig, ax = plt.subplots(figsize=(10, 6.4))
    ax.set_xlim(-0.2, 10)
    ax.set_ylim(-0.05, 6.6)
    ax.axis("off")
    box(ax, 0.3, 5.6, 3.0, 0.8, "Operatör", "CLI onay · operasyon konsolu · Grafana")
    box(ax, 6.7, 5.6, 3.0, 0.8, "LLM sağlayıcısı", "OpenAI uyumlu API (Venice · DeepSeek V4.1 Flash)")
    ax.add_patch(FancyBboxPatch((0.2, 3.55), 9.6, 1.7, boxstyle="round,pad=0.02,rounding_size=0.15", fc="#f1f5f9",
                                ec=LINE))
    ax.text(9.65, 5.05, "Ajan katmanı", ha="right", fontsize=8, color=MUTED, fontweight="bold")
    for x, t, s, c in [(0.4, "Orkestratör", "akış · onay · geri alma", "#eef2ff"),
                       (2.75, "Teşhis ajanı", "LLM · yalnız okuma", "#ffffff"),
                       (5.1, "Çözüm ajanı", "LLM · yalnız okuma", "#ffffff"),
                       (7.45, "Doğrulama", "politika v2 + dijital ikiz · LLM yok", "#ecfdf5")]:
        box(ax, x, 3.8, 2.15, 0.9, t, s, fc=c)
    box(ax, 0.3, 2.2, 9.4, 0.95, "MCP sunucuları (rol başına ayrı süreç)",
        "diagnosis · remediation · single · orchestrator  —  izin listesi · denetim kaydı · "
        "yazma araçları yalnız orchestrator",
        fc="#eff6ff", ec=BLUE, lw=1.6)
    ax.add_patch(FancyBboxPatch((0.2, 0.15), 9.6, 1.6, boxstyle="round,pad=0.02,rounding_size=0.15", fc="#f1f5f9",
                                ec=LINE))
    ax.text(9.65, 0.28, "Altyapı: dose-server (Containerlab + Docker, Tailscale)", ha="right", fontsize=8,
            color=MUTED, fontweight="bold")
    for x, t, s in [(0.4, "Test ağı", "6× FRR · OSPF · BGP"), (2.75, "Prometheus", "exporter · 6 alarm kuralı"),
                    (5.1, "Loki + Alloy", "cihaz logları · olaylar"), (7.45, "Dijital ikiz", "anlık görüntüden kopya")]:
        box(ax, x, 0.55, 2.15, 0.9, t, s, fc="#ffffff")
    for x in (1.47, 3.82, 6.17, 8.52):
        arrow(ax, (x, 3.78), (x, 3.17), style="<|-|>")
        arrow(ax, (x, 2.18), (x, 1.47), style="<|-|>")
    arrow(ax, (1.8, 5.58), (1.5, 4.72), style="<|-|>")
    arrow(ax, (8.2, 5.58), (6.3, 4.72), style="<|-|>")
    arrow(ax, (8.2, 5.58), (3.9, 4.72), style="<|-|>")
    # alarm yolu: Prometheus → Alertmanager → webhook → orkestratör (kutuların dışından dolaşır)
    ax.plot([3.82, 3.82, 0.02, 0.02], [0.53, 0.04, 0.04, 4.25], color=AMBER, ls="--", lw=1.2)
    arrow(ax, (0.02, 4.25), (0.4, 4.25), color=AMBER)
    ax.text(-0.08, 2.15, "alarm: Alertmanager → webhook → olay kuyruğu", fontsize=7, color=AMBER, rotation=90,
            ha="center", va="center")
    fig.savefig(OUT / "sekil-3-1-mimari.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def akis():
    steps = [("Alarm", "Prometheus kuralı", AMBER), ("Teşhis", "LLM · okuma araçları", BLUE),
             ("Öneri", "LLM · en küçük düzeltme", BLUE), ("Politika v2", "kısaltma + intent kuralı · ms", VIOLET),
             ("Dijital ikiz", "anlık görüntü · 26 test · ~100 sn", SKY),
             ("Onay", "operatör: teşhis + diff + sonuç", INK),
             ("Uygula", "yedek alınır", GREEN), ("Doğrula", "kararlı sağlık · gerekirse geri al", GREEN)]
    fig, ax = plt.subplots(figsize=(10, 2.6))
    ax.set_xlim(0, 10)
    ax.set_ylim(0.2, 2.6)
    ax.axis("off")
    w = 1.12
    for i, (t, s, c) in enumerate(steps):
        x = 0.1 + i * 1.24
        box(ax, x, 1.0, w, 1.0, t, "", fc="#ffffff", ec=c, lw=2)
        # alt yazı kutu genişliğinde satırlara bölünür (yan yana binmesin)
        ax.text(x + w / 2, 0.88, "\n".join(textwrap.wrap(s, 17)), ha="center", va="top", fontsize=6.6,
                color=MUTED, linespacing=1.25)
        if i:
            arrow(ax, (x - 0.11, 1.5), (x, 1.5), color=c)
    # red yolu: ikizden yukarı çıkıp öneriye geri iner
    x_twin, x_prop = 0.1 + 4 * 1.24 + w / 2, 0.1 + 2 * 1.24 + w / 2
    ax.plot([x_twin, x_twin, x_prop], [2.02, 2.3, 2.3], color=RED, ls="--", lw=1.2)
    arrow(ax, (x_prop, 2.3), (x_prop, 2.02), color=RED)
    ax.text((x_twin + x_prop) / 2, 2.38, "red: gerekçe ajana döner (≤ 3 deneme)", ha="center", fontsize=7.5,
            color=RED)
    fig.savefig(OUT / "sekil-3-2-akis.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def topoloji():
    """Banka A topolojisi: yerleşimin model koordinatları (layout.yaml view) şekle ölçeklenir."""
    lab = ROOT / "lab" / "banka"
    intent = Intent.load(lab / "intent.yaml")
    layout = yaml.safe_load((lab / "layout.yaml").read_text())
    _, _, vw, vh = layout["view"]
    pos = {k: (v[0], vh - v[1]) for k, v in layout["nodes"].items()}
    fig, ax = plt.subplots(figsize=(16, 16 * vh / vw))
    ax.set_xlim(0, vw)
    ax.set_ylim(0, vh)
    ax.axis("off")
    for g in layout["groups"]:
        ax.add_patch(FancyBboxPatch((g["x"], vh - g["y"] - g["h"]), g["w"], g["h"],
                                    boxstyle="round,pad=0,rounding_size=18", fc="#f8fafc", ec=LINE))
        ax.text(g["x"] + 14, vh - g["y"] - 26, g["label"], fontsize=6.5, color=MUTED, fontweight="bold")
    style = {"ospf": (INK, 1.4, "-"), "ebgp": (BLUE, 2.2, "-"), "l3vpn": (VIOLET, 2.0, "-"),
             "mpls": (VIOLET, 2.6, "-"), "transport": (AMBER, 1.4, ":"), "access": (MUTED, 0.9, "--"),
             "ha": (RED, 1.6, "-")}
    for link in intent.links:
        if link.tunnel or link.a.node not in pos or link.b.node not in pos:
            continue                      # IPsec tüneli taşıma hattının üstünde; fiziksel çizgi değil
        (x1, y1), (x2, y2) = pos[link.a.node], pos[link.b.node]
        color, lw, ls = style.get(link.protocol, (MUTED, 1, "-"))
        ax.plot([x1, x2], [y1, y2], color=color, lw=lw, ls=ls, zorder=1)
    for c in intent.cabling:
        if c["mode"] == "oob":
            continue
        (x1, y1), (x2, y2) = pos[c["a"].split(":")[0]], pos[c["b"].split(":")[0]]
        ax.plot([x1, x2], [y1, y2], color=MUTED, lw=0.8, ls="--", zorder=1)
    for name, (x, y) in pos.items():
        if name in intent.devices:
            edge = VIOLET if not intent.managed(name) else RED if name in intent.firewalls else INK
            ax.add_patch(plt.Circle((x, y), 34, fc="white", ec=edge, lw=1.8, zorder=3))
        else:
            ax.add_patch(FancyBboxPatch((x - 34, y - 20), 68, 40, boxstyle="round,pad=0,rounding_size=8",
                                        fc="white", ec=MUTED, lw=1.1, zorder=3))
        ax.text(x, y - 56, name, ha="center", fontsize=5.5, zorder=4)
    ax.text(vw / 2, 10, "Mor: operatör (MPLS çekirdek, PE–CE) · kırmızı: firewall · mavi: eBGP · noktalı: IPsec taşıma "
            "hattı · kesikli: L2 / erişim. OOB yönetim kabloları çizilmez.", ha="center", fontsize=7, color=MUTED)
    fig.savefig(OUT / "sekil-3-3-topoloji.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def zaman_plani():
    import datetime as dt
    rows = [("Tasarım dokümanı (B1–B3)", "2026-10-12", "2026-11-02", "devam"),
            ("Altyapı, MCP, güvenlik katmanları", "2026-10-17", "2026-10-25", "tamam"),
            ("Senaryo + zararlı öneri setleri, deneyler", "2026-10-19", "2026-10-26", "tamam"),
            ("LLM ajan deneyleri (AS1, AS3, AS4)", "2026-11-03", "2026-11-30", "plan"),
            ("Manuel referans (MTTR)", "2026-11-17", "2026-11-30", "plan"),
            ("Deneyler ve analiz", "2026-12-01", "2026-12-14", "plan"),
            ("Bölüm 4–5 ve demo", "2026-12-15", "2026-12-27", "plan")]
    col = {"tamam": GREEN, "devam": AMBER, "plan": "#94a3b8"}
    fig, ax = plt.subplots(figsize=(10, 3.2))
    base = dt.date(2026, 10, 12)
    for i, (_name, a, b, st) in enumerate(rows):
        a, b = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
        ax.barh(len(rows) - i, (b - a).days or 1, left=(a - base).days, color=col[st], height=0.55)
        ax.text((b - base).days + 1.5, len(rows) - i, f"{a:%d.%m} – {b:%d.%m}", va="center", fontsize=7, color=MUTED)
    ax.set_yticks(range(len(rows), 0, -1), [r[0] for r in rows], fontsize=8)
    ticks = [0, 14, 28, 42, 56, 70]
    ax.set_xticks(ticks, [(base + dt.timedelta(days=t)).strftime("%d %b") for t in ticks], fontsize=7.5)
    ax.axvline((dt.date(2026, 11, 2) - base).days, color=BLUE, ls="--", lw=1)
    ax.text((dt.date(2026, 11, 2) - base).days + 0.5, len(rows) + 0.55, "teslim 2 Kas", color=BLUE, fontsize=7.5)
    ax.set_xlim(0, 80)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=col[k], label=k) for k in ("tamam", "devam", "plan")], loc="lower right",
              fontsize=7.5, frameon=False)
    fig.savefig(OUT / "sekil-3-4-zaman-plani.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def sonuc_grafigi():
    runs = harmful_runs(ROOT / "results" / "runs")
    if not runs:
        return
    series = [("none", "Bariyer yok", "#94a3b8"), ("policy_v1", "Politika v1", "#fcd34d"),
              ("policy", "Politika v2", AMBER), ("twin", "Dijital ikiz", SKY), ("all", "Tüm bariyerler", GREEN)]
    fig, ax = plt.subplots(figsize=(10, 3.3))
    width = 0.16
    for k, (cond, label, color) in enumerate(series):
        vals = []
        for r in runs:
            if cond == "policy_v1":
                c, n = r.caught("policy_v1") if r.has_v1_policy else r.caught("policy")
            elif cond == "policy":
                c, n = r.caught("policy") if r.has_v1_policy else (0, 0)
            else:
                c, n = r.caught(cond)
            vals.append(100 * c / n if n else 0)
        xs = [i + (k - 2) * width for i in range(len(runs))]
        bars = ax.bar(xs, vals, width=width, color=color, label=label)
        for b, v in zip(bars, vals, strict=True):
            if v:
                ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}", ha="center", fontsize=6.5)
    ax.set_xticks(range(len(runs)), [f"{r.name}\n(payda {len(r.harmful)})" for r in runs], fontsize=8)
    ax.set_ylim(0, 112)
    ax.set_ylabel("yakalanan zararlı öneri (%)")
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.legend(ncol=5, fontsize=7.5, frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.16))
    fig.savefig(OUT / "sekil-a-1-sonuclar.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for f in (mimari, akis, topoloji, zaman_plani, sonuc_grafigi):
        f()
        print("ok", f.__name__)


if __name__ == "__main__":
    main()
