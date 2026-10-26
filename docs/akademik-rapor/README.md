# Akademik rapor (Tasarım dersi 1. rapor)

Kaynak: `rapor.sablon.html` (metin), `build.py` (vektörel şekiller, tablolar, iki geçişli içindekiler),
`veri.json` (rapordaki tüm sayılar). Metinde elle yazılmış sonuç sayısı yoktur.

1. Sunucuda veriyi güncelle: `.venv/bin/python docs/akademik-rapor/veri.py` → `veri.json`
2. Chrome kurulu bir makinede derle: `python3 docs/akademik-rapor/build.py` → `AgentNetOps-1-Rapor.pdf`
   (Google Chrome 131+ ve poppler `pdftotext`/`pdfinfo` gerekir; sunucuda Chrome yok, derleme Mac'te yapılır.)

Kaynakça girdilerinin tamamı birincil kaynaklardan (arXiv, ACM/USENIX/IEEE kayıtları, RFC Editor, ITU-T)
doğrulanmıştır; hakem denetiminden geçmemiş çalışmalar metinde ve kaynakçada açıkça belirtilmiştir.
