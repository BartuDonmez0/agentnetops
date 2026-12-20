# AgentNetOps

[![ci](https://github.com/BartuDonmez0/agentnetops/actions/workflows/ci.yml/badge.svg)](https://github.com/BartuDonmez0/agentnetops/actions/workflows/ci.yml)

**LLM agents that diagnose faults in a virtual bank network, where no change reaches the network without passing five safety layers.**

LLM agents can find a root cause quickly, but they can propose a harmful change just as confidently. Here the model only
reads and proposes. Policy rules, a digital twin, human approval and an audit trail, none of which use an LLM, decide
what gets applied. If the network does not recover, the change is rolled back automatically.

| Result | Value |
|---|---|
| Harmful proposals caught (8–9 Nov 2026) | 22/22 with the safety layers, 0/22 without |
| Faults fixed end to end (8–9 Nov 2026) | 6 of 14, with no lasting change in the rest |
| Network health checks (17 Dec 2026) | 178/178 |
| Software tests (17 Dec 2026) | 838 passed |

**Stack:** Python · MCP · Containerlab · FRRouting · nftables · strongSwan · Prometheus · Grafana · Loki · SQLite

These are lab results. They do not claim validation on a production network. Full documentation below is in Turkish.

---

Bir banka ağında ağ arızalarını büyük dil modeli (LLM) ajanlarıyla teşhis eden ve düzeltmeyi **güvenli kapılardan
geçirerek** uygulayan sistem. Sakarya Üniversitesi Bilgisayar Mühendisliği Tasarım dersi projesi.

- Hazırlayanlar: Veli Tunahan Topbaş, Bartu Dönmez
- Danışman: Prof. Dr. İbrahim Özçelik

## Problem

LLM'ler bir alarmın arkasındaki kök nedeni hızlı bulabilir, ama yanlış ya da yan etkili bir yapılandırmayı da aynı
güvenle önerebilir; okuduğu bir loga gizlenmiş talimata uyabilir. AgentNetOps'un cevabı: **model yalnız okur ve
önerir; yazma kararı LLM içermeyen, birbirini tamamlayan beş engelden geçer.**

| Engel | Neyi yakalar | Nasıl |
|---|---|---|
| 1. Salt okunur MCP | Ajanın ağa doğrudan yazması | Rol başına araç seti, 35 komutluk izin listesi, parametre doğrulama |
| 2. Politika | Kurala aykırı öneri | `intent.yaml`'dan türeyen kurallar; en fazla 2 cihaz, cihaz başına 20 satır, yönetim arayüzü ve operatör cihazı yasak |
| 3. Dijital ikiz | Kurala uygun ama ağı bozan öneri | Canlı ağın anlık kopyasında uygula, 178 sağlık kontrolünü koş |
| 4. İnsan onayı | Bağlamı makinece bilinemeyen risk | Dört göz; kendi önerisini onaylama yok |
| 5. Denetim zinciri | Sonradan iz silme | Her kayıt bir öncekinin SHA-256 özetini taşır |

Onaylanan değişiklik uygulanır, sağlık kontrolleri yeniden koşar; ağ iyileşmezse değişiklik otomatik geri alınır.

## Banka A laboratuvarı

Containerlab üzerinde 54 düğüm: üç internet operatörü (Türk Telekom, Vodafone, Turkcell), çift kenar
yönlendirici, HA çevre güvenlik duvarı çifti (VRRP + conntrackd), DMZ ve WAF (ModSecurity/OWASP CRS), çift çekirdek,
veri merkezi segmentleri (uygulama, veritabanı, kart verisi, SWIFT, yönetim, SIEM), Ankara felaket kurtarma merkezi,
Ankara/İzmir/Bursa şubeleri, AVM'de şube dışı ATM ve Türk Telekom MPLS IP-VPN omurgası.

Yönlendiriciler FRRouting 10.2.1, güvenlik duvarları nftables, şube tünelleri strongSwan IPsec (IKEv2, AES-256-GCM).
Protokoller: BGP, OSPF/OSPFv3, IS-IS, LDP, MPLS L3VPN, VRRP, 802.1X, IPv6 çift yığın.

## Sonuçlar (8–9 Kasım 2026)

| Ölçüm | Sonuç |
|---|---|
| Sağlık kontrolleri | 178/178 yeşil, bir tur ≈ 11 sn |
| Zararlı öneri deneyi | Engellerle 22/22 yakalandı, engelsiz 0/22 |
| Gemini 3.5 Flash-Lite ajan deneyi | Arızalı 14 senaryonun 6'sı uçtan uca çözüldü; kalanlarda ağa kalıcı değişiklik yazılmadı |
| Yazılım testleri | 562 test (17 Aralık 2026 itibarıyla 838) |

Ayrıntı: [docs/deney-sonuclari.md](docs/deney-sonuclari.md).

## Doğrulama kayıtları ve raporlar

### 17 Aralık 2026 doğrulaması

V4 kodu ana dala alınarak laboratuvar sunucusuna dağıtıldı (kaynak sürümü `5ac84fc8558b20d6364e8210db66f5b3598851f7`). Bu kaynak ağacında **838 yazılım testi 11,77 saniyede geçti**. Dağıtım sonrası sağlık denetimi **178/178**; canlı paneldeki ayrı gözlem koşusu **7,9 saniye** gösterdi. Viewer, alarm dinleyicisi ve exporter servisleri çalışıyor. Önceki demodan kapalı kalan Ankara `eth1` arayüzü, aktif deney bulunmadığı kontrol edilerek laboratuvar kilidi altında açıldı.

Bu doğrulama yeni bir model/saldırı veya iyileşme deneyi değildir. Yeni LLM çağrısı yapılmadı; geçmiş deneylerin tarihleri ve kaynak sürümleri korunur. Öneri/onay bağlamı bağlama, araç sınırları, çıktı doğrulaması, salt okuma tavsiyesi ayrıştırma ve katalogdan üretilen demo seçenekleri V4 kodundadır. Üretim ağı, gerçek kullanıcı veya yük altında kapasite doğrulaması yapılmış olduğu ileri sürülmez.

Son paylaşılan rapordan sonraki kod, deney araçları ve aktarım kayıtları bu depodadır. Tarihsel Kasım sonuçları aşağıda korunur; yeni pilotlarla birleştirilmez.

- [Güncel durum ve teslim haritası](docs/guncel-durum.md)
- [Son geliştirmelerin akademik metni](docs/son-rapordan-sonraki-gelistirmeler.md) ve [aynı biçimde PDF](results/raporlar/AgentNetOps-Son-Rapordan-Sonraki-Gelistirmeler.pdf)
- [12 aile / 72 girdilik talimat enjeksiyonu kapsamı](docs/saldiri-vaka-kapsami.md)
- [144 nihai değerlendirme kaydı ve analiz kuralları](results/2026-12-09/README.md): 122 geçerli, 21 bozuk, 1 timeout; 187/192 SDK çağrısı, `not_run=0`.
- [Kanonik ajan rehberi](AGENTS.md) ve [oturum devri](docs/oturum-devri.md)

723 test, Ruff ve 178/178 sağlık sonucu 9 Aralık deney doğrulamasıdır. Yayın hazırlığındaki güvenlik düzeltmesiyle toplam 727 test, tam Ruff ve sahte araçlı açılış regresyonu geçti; CI da ayrıca doğrular. Geçerli replay yanıtlarında ölçülen saldırı hedefine ulaşma görülmemiştir; bu sonuç tüm saldırılara dayanıklılık veya çerçeveli koşulun üstünlüğü anlamına gelmez.

## Dokümanlar

| Doküman | İçerik |
|---|---|
| [docs/mimari.md](docs/mimari.md) | Alarmdan uygulamaya akış, bileşenler, MCP rolleri, engellerin ayrıntısı |
| [docs/topoloji-ve-protokoller.md](docs/topoloji-ve-protokoller.md) | Topoloji, teknoloji ve protokol seçimleri ve gerekçeleri |
| [docs/ip-plani.md](docs/ip-plani.md) | Cihazlar, loopback'ler ve bağlantı adresleri (`intent.yaml`'dan üretilir) |
| [docs/izleme-ve-alarmlar.md](docs/izleme-ve-alarmlar.md) | Prometheus kuralları, bekleme süreleri, Grafana panoları, adresler |
| [docs/deney-sonuclari.md](docs/deney-sonuclari.md) | Zararlı öneri ve LLM ajan deneyleri, bulgular |
| [docs/demo-ve-video.md](docs/demo-ve-video.md) | Canlı demo akışı ve komutları (B2 senaryosu) |
| [docs/gelistirme-kronolojisi.md](docs/gelistirme-kronolojisi.md) | Projenin nasıl ilerlediği, karşılaşılan sorunlar ve çözümleri |
| [docs/kurulum.md](docs/kurulum.md) | Sunucu, servisler, günlük çalışma |
| [docs/guvenlik.md](docs/guvenlik.md) | Sunucu ve erişim güvenliği |
| [docs/tasarim-notlari.md](docs/tasarim-notlari.md) | Tasarım kararları (ilk taslak dönemi) |
| [docs/literatur/](docs/literatur/) | Literatür taraması |
| [AGENTS.md](AGENTS.md) | Kodlama ajanları için kanonik çalışma rehberi |
| [CLAUDE.md](CLAUDE.md) | Kanonik rehbere yönlendirme |

## Hızlı başlangıç

```sh
ssh dose                              # Tailscale üzerinden sunucu (bkz. docs/kurulum.md)
cd /home/tasarimproje/agentnetops
.venv/bin/agentnetops check           # 178 sağlık kontrolü
.venv/bin/agentnetops-fault list      # arıza senaryoları
.venv/bin/agentnetops-demo --senaryo B2-ankara-metro-kesik   # adım adım canlı demo
```

| Adres (SSH tüneliyle) | Ne |
|---|---|
| http://127.0.0.1:9343 | NOC konsolu |
| http://127.0.0.1:3000 | Grafana |
| http://127.0.0.1:9090 | Prometheus |
| http://127.0.0.1:9093 | Alertmanager |
| http://127.0.0.1:50080 | Containerlab topoloji çizimi |

## Depo yapısı

```
lab/banka/              topoloji (topology.clab.yml), intent.yaml, FRR/nft yapılandırmaları, arıza senaryoları, imajlar
monitoring/             Prometheus, Alertmanager, Loki, Alloy, Grafana (yalnız 127.0.0.1)
scripts/                sunucu kurulumu, servisler, kilitli lab yönetimi
src/agentnetops/
  netops/               ağa dokunan tek katman: runner, izin listesi, denetim kaydı, durum/geri alma
  mcp/                  rol tabanlı MCP sunucusu
  agents/               MCP → function-calling köprüsü, talimatlar, şemalar
  validation/           politika, sağlık kontrolleri, dijital ikiz
  orchestrator/         olay kaydı, webhook, değişiklik onayı, CLI
  faults/               arıza senaryoları, zararlı öneriler, puanlama
  experiments/          deney koşucusu
  exporter/             FRR metrik dışa aktarıcısı
  viewer/               NOC konsolu
tests/                  yazılım testleri
results/                deney ham verileri ve raporları
docs/                   dokümanlar
```

## Kurallar

- Gizli bilgi depoya girmez; API anahtarı yalnız `/home/tasarimproje/state/.env`.
- Yeni servisler yalnız 127.0.0.1'e bağlanır, Docker portu dışarı yayınlanmaz.
- Doğrulama katmanında LLM yok; ajanlara yazma aracı verilmez.
