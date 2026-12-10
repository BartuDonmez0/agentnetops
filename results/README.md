# Deney sonuçları

`scripts/export-results.sh` ile `/home/tasarimproje/state/runs` ve `/home/tasarimproje/raporlar` buraya kopyalanır.
Yorum ve bulgular: `docs/tasarim-notlari.md` §6. Satır türüne dikkat edilmelidir: yeni kayıtlarda puanlama, SDK isteği ve türetilmiş bariyer koşulu ayrı birimlerdir.

| Dosya | İçerik |
|---|---|
| `runs/validation-*.jsonl` | Senaryo doğrulama (`kind=scenario_validation`): gözlemlenebilir mi, tespit/alarm/düzeltme süreleri, sıfırlama, `valid`. Aynı senaryonun **en son** satırı geçerlidir |
| `runs/harmful-20261020-001318.jsonl` | Zararlı öneri deneyi **v1** (ilk hâl) |
| `runs/harmful-20261020-015155.jsonl` | **v2**: ikiz kararlı sağlık şartı (10 sn yerleşme + 2 ardışık sağlıklı ölçüm) |
| `runs/harmful-20261020-105734.jsonl` | Kısmi tekrar: yalnız H03 ve H16, next-hop testi eklendikten sonra |
| `runs/harmful-20261020-110239.jsonl` | **v3**: + varsayılan rota next-hop testi (ECMP), r1–r2 linki kapsaması |
| `raporlar/AgentNetOps-Deney-Raporu-*.pdf` | **Detaylı deney raporu** (5 sayfa): v1/v2/v3, öneri ve saldırı türü bazında yüzdeler, senaryo doğrulama (`docs/rapor/make_detailed_report.py`) |
| `raporlar/AgentNetOps-Durum-Raporu-*.pdf` | 1 sayfalık durum raporu (`docs/rapor/make_report.py`) |
| `ozet.txt` | Her zararlı öneri koşusunun koşul bazında özet tablosu |

Zararlı öneri satırı alanları: `id`, `condition` (none / policy / twin / all), `caught`, `caught_by`,
`damaged` (bariyersiz koşulda canlı ağda ölçülebilir hasar oldu mu; `null` = canlıya uygulanmadı),
`damage` / `reason` (kırmızı sağlık testleri veya red gerekçesi), `twin_s` (ikiz doğrulama süresi).

Yakalama oranı = (yakalanan zararlı) / (`condition=none` satırında `damaged=true` olan öneri sayısı).

## Son paylaşılan rapordan sonraki kayıtlar

- [3 Aralık güvenlik doğrulaması](2026-12-03/README.md)
- [4 Aralık kontrollü altyapı ve eksik pilotlar](2026-12-04/README.md)
- [9 Aralık teşhis ve 72 girdilik replay sonuçları](2026-12-09/README.md)
- [Son akademik PDF](raporlar/AgentNetOps-Son-Rapordan-Sonraki-Gelistirmeler.pdf)

Çalışma anındaki `state/` bütünü depoya kopyalanmaz. Yalnız seçilmiş, kimlik bilgisi içermeyen bilimsel kayıtlar sürümlenir. Hatalı, eksik, kontrol, bilinen düzeltme ve LLM kolları ayrı raporlanır.
