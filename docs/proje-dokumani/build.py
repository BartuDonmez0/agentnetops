"""Tasarım dersi 1. rapor (Bölüm 1 ve 3): metin birebir ekipçe düzeltilmiş dokümandan; yalnızca dizgi akademik.

    python3 build.py   → AgentNetOps-Proje-Dokumani.pdf   (Google Chrome 131+ gerekir)
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "akademik-rapor"))
import build as ortak  # noqa: E402  (akademik raporla aynı sayfa düzeni ve yazı tipi)

EK = """
main p { margin-bottom: 4pt; }
main li { margin-bottom: 1pt; }
.ust-baslik { text-align: center; font-weight: bold; font-size: 14pt; line-height: 1.4; margin: 0 1cm 16pt; }
h2.ilk { margin-top: 0; }
.ara-baslik { margin-top: 8pt; }
table.dar { width: 75%; }
a { color: #1f3b73; text-decoration: none; }
figure img { max-width: 100%; }
table.veri.uzun { break-inside: auto; }
.birlikte { break-inside: avoid; }
table.veri.uzun thead { display: table-header-group; }
"""


def main() -> None:
    html = (HERE / "rapor.sablon.html").read_text().replace("{{css}}", ortak.CSS + EK)
    out = HERE / "AgentNetOps-Proje-Dokumani.pdf"
    ortak.HERE = HERE  # rapor.html ve görseller bu klasörden
    ortak.render(html, out)
    print(out)


if __name__ == "__main__":
    main()
