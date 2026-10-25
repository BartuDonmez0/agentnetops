"""Basit Markdown → PDF dönüştürücü (reportlab + markdown-it-py). Dokümanın kaynağı git'te Markdown kalsın diye.

Desteklenen: # başlıklar, paragraf, **kalın**, *italik*, `kod`, bağlantı, madde ve numaralı liste (iç içe),
tablo, kod bloğu, alıntı (not kutusu), ![şekil açıklaması](yol.png), <!-- pagebreak --> ile sayfa sonu.

    python md2pdf.py girdi.md çıktı.pdf [--title "..."] [--header "..."]
"""

from __future__ import annotations

import argparse
import html
from pathlib import Path

import matplotlib
from markdown_it import MarkdownIt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Sans", FONT_DIR / "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Sans-B", FONT_DIR / "DejaVuSans-Bold.ttf"))
# Sistem paketinde eğik kesimler yok; matplotlib aynı DejaVu ailesini eğik kesimleriyle taşır
_MPL = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("Sans-I", _MPL / "DejaVuSans-Oblique.ttf"))
pdfmetrics.registerFont(TTFont("Sans-BI", _MPL / "DejaVuSans-BoldOblique.ttf"))
pdfmetrics.registerFont(TTFont("Serif-B", FONT_DIR / "DejaVuSerif-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Mono", FONT_DIR / "DejaVuSansMono.ttf"))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-B", italic="Sans-I", boldItalic="Sans-BI")

INK, MUTED, ACCENT, LINE = (colors.HexColor(c) for c in ("#1f2937", "#6b7280", "#1d4ed8", "#d1d5db"))
HEAD_BG, NOTE_BG, CODE_BG = (colors.HexColor(c) for c in ("#f3f4f6", "#eff6ff", "#f8fafc"))

ST = {
    "p": ParagraphStyle("p", fontName="Sans", fontSize=9.4, leading=13.4, textColor=INK, spaceAfter=5),
    "h1": ParagraphStyle("h1", fontName="Serif-B", fontSize=17, leading=21, textColor=INK, spaceBefore=12,
                         spaceAfter=7),
    "h2": ParagraphStyle("h2", fontName="Serif-B", fontSize=12.6, leading=16, textColor=INK, spaceBefore=10,
                         spaceAfter=5),
    "h3": ParagraphStyle("h3", fontName="Sans-B", fontSize=10.2, leading=13.5, textColor=ACCENT, spaceBefore=7,
                         spaceAfter=3),
    "title": ParagraphStyle("title", fontName="Serif-B", fontSize=23, leading=28, textColor=INK, spaceAfter=8),
    "li": ParagraphStyle("li", fontName="Sans", fontSize=9.4, leading=13.2, textColor=INK),
    "cell": ParagraphStyle("cell", fontName="Sans", fontSize=8.1, leading=10.4, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Sans-B", fontSize=8.1, leading=10.4, textColor=MUTED),
    "cap": ParagraphStyle("cap", fontName="Sans", fontSize=7.8, leading=10, textColor=MUTED, spaceBefore=2,
                          spaceAfter=9),
    "note": ParagraphStyle("note", fontName="Sans", fontSize=8.8, leading=12.4, textColor=INK),
    "code": ParagraphStyle("code", fontName="Mono", fontSize=7.6, leading=9.8, textColor=INK),
}


def inline(tokens) -> str:
    out = []
    for t in tokens or []:
        if t.type == "text":
            out.append(html.escape(t.content, quote=False))
        elif t.type == "softbreak":
            out.append(" ")
        elif t.type == "hardbreak":
            out.append("<br/>")
        elif t.type == "strong_open":
            out.append("<b>")
        elif t.type == "strong_close":
            out.append("</b>")
        elif t.type == "em_open":
            out.append("<i>")
        elif t.type == "em_close":
            out.append("</i>")
        elif t.type == "code_inline":
            out.append(f'<font name="Mono" size="8" backColor="#eef2f7">{html.escape(t.content, quote=False)}</font>')
        elif t.type == "link_open":
            out.append(f'<link href="{html.escape(t.attrs.get("href", ""))}" color="#1d4ed8">')
        elif t.type == "link_close":
            out.append("</link>")
        elif t.type == "html_inline":
            out.append(t.content if t.content.strip().lower() in ("<br>", "<br/>") else "")
    return "".join(out)


class Builder:
    def __init__(self, base_dir: Path, width: float):
        self.base = base_dir
        self.W = width
        self.flow: list = []

    def para(self, text, style="p"):
        self.flow.append(Paragraph(text, ST[style]))

    def image(self, src: str, alt: str):
        # "sekil.png#60" → sayfa genişliğinin %60'ı (küçük görseller için)
        src, _, pct = src.partition("#")
        scale = int(pct) / 100 if pct.isdigit() else 1.0
        path = (self.base / src).resolve()
        if not path.is_file():
            self.para(f"<i>[şekil bulunamadı: {html.escape(src)}]</i>")
            return
        img = Image(str(path))
        ratio = img.imageHeight / img.imageWidth
        w = min(self.W * scale, img.imageWidth)
        img.drawWidth, img.drawHeight = w, w * ratio
        if img.drawHeight > 17 * cm:
            img.drawHeight, img.drawWidth = 17 * cm, 17 * cm / ratio
        self.flow.append(KeepTogether([img, Paragraph(html.escape(alt), ST["cap"])]))


def convert(md_text: str, base_dir: Path, out: Path, title: str, header: str) -> None:
    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(md_text)
    W = A4[0] - 3.4 * cm
    b = Builder(base_dir, W)
    i = 0
    list_stack: list[dict] = []
    first_h1 = True
    while i < len(tokens):
        t = tokens[i]
        if t.type == "heading_open":
            level = int(t.tag[1])
            text = inline(tokens[i + 1].children)
            style = "title" if level == 1 and first_h1 else f"h{min(level, 3)}"
            first_h1 = first_h1 and level != 1
            b.para(text, style)
            i += 3
            continue
        if t.type == "paragraph_open":
            children = tokens[i + 1].children or []
            imgs = [c for c in children if c.type == "image"]
            if imgs and all(c.type in ("image", "softbreak", "text") and (c.type != "text" or not c.content.strip())
                            for c in children):
                for c in imgs:
                    b.image(c.attrs.get("src", ""), "".join(x.content for x in (c.children or [])) or c.content)
            else:
                text = inline(children)
                if list_stack:
                    depth = len(list_stack)
                    lst = list_stack[-1]
                    lst["n"] += 1
                    bullet = f"{lst['n']}." if lst["ordered"] else ("•" if depth == 1 else "–")
                    style = ParagraphStyle(f"li{depth}", parent=ST["li"], leftIndent=14 * depth, bulletIndent=14 * depth - 11,
                                           spaceAfter=2.5)
                    b.flow.append(Paragraph(text, style, bulletText=bullet))
                else:
                    b.para(text)
            i += 3
            continue
        if t.type in ("bullet_list_open", "ordered_list_open"):
            start = int(t.attrs.get("start", 1)) if t.attrs else 1
            list_stack.append({"ordered": t.type == "ordered_list_open", "n": start - 1})
        elif t.type in ("bullet_list_close", "ordered_list_close"):
            list_stack.pop()
            if not list_stack:
                b.flow.append(Spacer(1, 4))
        elif t.type == "table_open":
            rows, cur, header_rows = [], None, 0
            j = i + 1
            in_head = False
            while tokens[j].type != "table_close":
                tj = tokens[j]
                if tj.type == "thead_open":
                    in_head = True
                elif tj.type == "thead_close":
                    in_head = False
                elif tj.type == "tr_open":
                    cur = []
                elif tj.type == "tr_close":
                    rows.append(cur)
                    header_rows += 1 if in_head else 0
                elif tj.type in ("th_open", "td_open"):
                    cur.append(Paragraph(inline(tokens[j + 1].children), ST["cellb" if tj.type == "th_open" else "cell"]))
                j += 1
            ncol = max(len(r) for r in rows)
            # sütun genişliği: en uzun kelime sığacak kadar alt sınır, kalan alan içerik uzunluğuna göre orantılı
            cells = [[rows[r][c] if c < len(rows[r]) else None for r in range(len(rows))] for c in range(ncol)]
            lens = [max(len(p.text) if p else 0 for p in col) for col in cells]
            floor = [max((pdfmetrics.stringWidth(w, "Sans-B" if r < header_rows else "Sans", ST["cell"].fontSize)
                          for r, p in enumerate(col) if p for w in p.text.split()), default=0) + 9
                     for col in cells]
            if sum(floor) > W:
                floor = [W * f / sum(floor) for f in floor]
            weights = [max(6, min(n, 60)) for n in lens]
            spare = W - sum(floor)
            widths = [f + spare * w / sum(weights) for f, w in zip(floor, weights, strict=True)]
            tbl = Table(rows, colWidths=widths, repeatRows=header_rows, hAlign="LEFT")
            tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("BACKGROUND", (0, 0), (-1, header_rows - 1), HEAD_BG),
                                     ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
            b.flow += [tbl, Spacer(1, 8)]
            i = j + 1
            continue
        elif t.type in ("fence", "code_block"):
            pre = Preformatted(t.content.rstrip("\n"), ST["code"])
            box = Table([[pre]], colWidths=[W])
            box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CODE_BG), ("BOX", (0, 0), (-1, -1), 0.4, LINE),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5),
                                     ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
            b.flow += [box, Spacer(1, 7)]
        elif t.type == "blockquote_open":
            parts = []
            j = i + 1
            while tokens[j].type != "blockquote_close":
                if tokens[j].type == "inline":
                    parts.append(inline(tokens[j].children))
                j += 1
            box = Table([[Paragraph("<br/>".join(parts), ST["note"])]], colWidths=[W])
            box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NOTE_BG),
                                     ("LINEBEFORE", (0, 0), (0, -1), 3, ACCENT),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                     ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            b.flow += [box, Spacer(1, 8)]
            i = j + 1
            continue
        elif t.type == "html_block" and "pagebreak" in t.content:
            b.flow.append(PageBreak())
        elif t.type == "hr":
            b.flow.append(Spacer(1, 6))
        i += 1

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Sans", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(1.7 * cm, A4[1] - 1.0 * cm, header)
        canvas.drawRightString(A4[0] - 1.7 * cm, 0.9 * cm, f"Sayfa {doc.page}")
        canvas.restoreState()

    out.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.7 * cm, rightMargin=1.7 * cm, topMargin=1.6 * cm,
                      bottomMargin=1.5 * cm, title=title, author="Bartu Dönmez, Tunahan Topbaş").build(
        b.flow, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--title", default="")
    ap.add_argument("--header", default="")
    a = ap.parse_args()
    convert(a.src.read_text(), a.src.parent, a.out, a.title, a.header)
    print(a.out)
