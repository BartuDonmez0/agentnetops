# AgentNetOps

MCP tabanlı çok ajanlı ağ arıza teşhis ve giderme sistemi. LLM ajanları arızayı teşhis eder ve düzeltme
önerir; hiçbir öneri beş katmandan geçmeden ağa ulaşmaz:

1. **En az yetki**: ajanlar yalnız okuma araçlarını görür (rol başına ayrı MCP süreci)
2. **Komut izin listesi**: serbest metin komut yok; komutu kod üretir
3. **Politika kuralları**: yönetim arayüzü, varsayılan rota, en fazla 2 cihaz, …
4. **Dijital ikiz**: öneri, canlı ağın anlık görüntüsünden kurulan kopyada denenir
5. **İnsan onayı + otomatik geri alma**

Ağ: Containerlab + FRRouting, 6 yönlendirici (AS 65001 kampüs OSPF, AS 65002 sağlayıcı, çift eBGP).
Model: OpenAI uyumlu herhangi bir API (varsayılan DeepSeek).

```
lab/                    topoloji, FRR konfigürasyonları, intent.yaml (ağın beyan edilen durumu)
monitoring/             Prometheus, Alertmanager, Loki, Alloy, Grafana (yalnız 127.0.0.1)
scripts/                sunucu kurulumu, kilitli lab yönetimi
src/agentnetops/
  netops/               ağa dokunan tek katman: runner, izin listesi, denetim kaydı, durum/geri alma
  mcp/                  rol tabanlı MCP sunucusu
  agents/               MCP→function-calling köprüsü, talimatlar, şemalar
  validation/           politika kuralları, sağlık testleri, dijital ikiz
  orchestrator/         olay kuyruğu, webhook, akış, CLI
  faults/               arıza senaryoları, zararlı öneri seti, puanlama
  exporter/             FRR metrik exporter'ı
docs/                   kurulum, IP planı, tasarım notları
```

Başlangıç: [docs/kurulum.md](docs/kurulum.md). Tasarım dokümanındaki boşluklar ve alınan kararlar:
[docs/tasarim-notlari.md](docs/tasarim-notlari.md).

Durum (20.10.2026): ağ ve izleme sunucuda çalışıyor; 73/73 senaryo doğrulandı; zararlı öneri deneyinde tüm
bariyerlerle 16/16 zararlı öneri durduruldu. LLM'li koşular API anahtarını bekliyor. Sonuçlar: [results/](results/) (detaylı rapor: `results/raporlar/AgentNetOps-Deney-Raporu-*.pdf`),
bulgular: [docs/tasarim-notlari.md](docs/tasarim-notlari.md) §6. **Projeye yeni katılan (insan veya yapay zekâ
asistanı) önce [CLAUDE.md](CLAUDE.md) dosyasını okusun.** Rapor yazacaklar: [docs/RAPOR-REHBERI.md](docs/RAPOR-REHBERI.md). Canlı topoloji: http://localhost:9343 (SSH LocalForward); demo: `agentnetops-sim run S1-interface-down --fix known`. Literatür taraması ve özgün katkı: [docs/literatur/](docs/literatur/).
