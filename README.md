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

Durum: iskelet. Birim testleri (izin listesi, politika, intent tutarlılığı, puanlama, ikiz topolojisi)
geçiyor; ağ ve LLM içeren uçtan uca akış henüz sunucuda çalıştırılmadı.
