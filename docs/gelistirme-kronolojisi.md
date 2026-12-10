# Geliştirme kronolojisi: nasıl ilerledik

Ayrıntılı commit geçmişi: `git log --oneline`. Burada evreler, alınan kararlar ve karşılaşılan sorunlar özetlenir.

## Evre 1 — İskelet ve güvenlik katmanları (19–20 Ekim 2026)

- 6 yönlendiricili taslak lab (AS 65001 kampüs OSPF, AS 65002 sağlayıcı), MCP sunucusu, güvenlik katmanları ve ilk
  arıza seti.
- Senaryo kataloğu ve senaryo doğrulayıcı, deney koşucusu, ilk Grafana panoları.
- Zararlı öneri deneyi v1–v3. Bulgu: kurala uygun ama zararlı önerileri yalnız dijital ikiz yakalıyor (v3: ikiz tek
  başına 16/16). Karar: ikiz zorunlu engel.
- Yol sapması alarmı, alarm sönme beklemesi, dayanıklı exporter; kararlı sağlık şartı (ağ ancak art arda yeşil
  kalınca "iyileşti" sayılır).

## Evre 2 — Dokümantasyon, literatür, politika v2 (25–26 Ekim 2026)

- Tasarım dokümanı, literatür taraması ve boşluk analizi, akademik 1. rapor.
- systemd servisleri (açılışta lab kurulur), NOC konsolu, canlı topoloji ve yönlendirme panoları.
- **Politika v2:** komut kısaltmasıyla kural atlatma (`int`, `shutd`) ve `intent.yaml`'dan türeyen kurallar. v4
  deneyinde v1'in kaçırdığı 5 öneriyi yakaladı.
- Sunucu sertleştirmesi: Tailscale ACL, servisler yalnız 127.0.0.1, güvenlik rehberi.

## Evre 3 — Demo araçları ve ilk LLM koşusu (4 Kasım 2026)

- Konsolda adım adım demo, terminal demo aracı (`agentnetops-demo`), olay hikâyesi, MCP paneli.
- MCP güvenlik sınırı kanıt betiği (`scripts/mcp_kanit.py`): ajanın yasak araç ve komutlarının reddedildiği kayıt
  altına alındı.
- İlk LLM koşusu yerel Qwen2.5 7B ile.

## Evre 4 — Banka A topolojisi (5–6 Kasım 2026)

Taslak lab gerçek bir kurumdaki arıza çeşitliliğini üretmeye yetmediği için topoloji baştan tasarlandı:

- 3 operatör, çift kenar, iki güvenlik duvarı, VLAN'lar, şubeler; intent ve tutarlılık testleri.
- Veri merkezi segmentleri (uygulama, veritabanı, kart verisi, SWIFT, yönetim, SIEM), Ankara FKM.
- HA çevre güvenlik duvarı (VRRP + conntrackd), DMZ ve WAF (OWASP CRS), iç CA ve TLS.
- 10 route-based IPsec tüneli (IKEv2, AES-GCM-256, ECP-384), OSPF tünel üstünden.
- Türk Telekom MPLS IP-VPN (IS-IS + LDP, VPNv4 RR, VRF BANKAA).
- Bant dışı yönetim (mgmt VRF), AAA (FreeRADIUS), kablolu 802.1X (EAP-TLS).
- Çekirdek servisler (iç DNS, NTP, SIEM'e syslog), log altyapısı (NFLOG → ulogd → Loki).
- IPv6 çift yığın (MP-BGP, OSPFv3, VRRP IPv6), ITIL olay yönetimi, SRE (SLO, hata bütçesi, burn-rate).
- Sağlık kontrolü sayısı bu evrede 71 → 89 → 99 → 114 → 123 → 178.

## Evre 5 — Ajan deneyleri ve olgunlaştırma (8–9 Kasım 2026)

- Sıcak dijital ikiz (≈ 140 sn → ≈ 82 sn), paralel sağlık kontrolleri (≈ 100 sn → ≈ 11 sn).
- Dört göz değişiklik onayı ve SHA-256 zincirli denetim, bayat alarm koruması, LLM bütçesi.
- Gemini 3.5 Flash-Lite ile 15 senaryoluk ajan deneyi; ayrıştırma hatası düzeltilince çözülen 1 → 6.
- Eski 6 yönlendiricili lab ve ilk konsol kaldırıldı.

## Evre 6 — Gösterim (Kasım 2026)

- Video ve sunum için demo akışı; uzun süre açık kalan SIEM'in büyüyen log dosyası sağlık kontrolünü 10 sn'nin üstüne
  çıkarıyordu, `docker logs --tail` ile sınırlandı.

## Karşılaşılan sorunlar ve çözümleri

| Sorun | Neden | Çözüm |
|---|---|---|
| FRR yapılandırması yüklenmedi | `mpls ldp` satırı IS-IS bloğunun içinde `mpls ldp-sync` gibi okundu | IS-IS bloğunun sonuna `exit` |
| RADIUS başlamadı | FreeRADIUS varsayılan siteleri 1812'yi tutuyordu | `default` ve `inner-tunnel` siteleri kaldırıldı |
| 802.1X portu kilitlenemedi | Eski iproute2 `locked` bilmiyordu | Alpine 3.20 tabanlı `agentnetops/sw` imajı |
| IPv6 varsayılan rota kayboldu | OSPFv3 stub-router `fw-dis2`'nin rotasını bozdu | stub-router kaldırıldı, maliyetle çözüldü |
| OSPF hello'ları bozuluyordu | SNAT 10/8'in tamamını çeviriyordu | 10/8 ve 224/4 hariç; hata B3 senaryosu oldu |
| Trafik yönetim ağına kaçıyordu | Docker yönetim ağının varsayılan rotası | Açılışta `ip route del default dev eth0` |
| MTU senaryosu anlamsızdı | Containerlab veth varsayılanı 9500 | Tüm linkler 1500, MPLS 1600 |
| B8/B11 düzeltmesi politikaya takıldı | Politika IPsec ve `ip6 nat`'ı tanımıyordu | Tünel komşularına ilkeli istisna, `ip6 nat` dilbilgisi |
| B9 düzeltmesi uygulanmadı | Var olan prefix-list sırası üzerine yazılamaz | Önce `no ip prefix-list … seq 5 …` |
| Ajan "eylem yok" dedi | Gemini cevabı JSON şemasına sarıyordu | Ayrıştırıcı sarılı cevabı açıyor (+ test) |
| Hata kaydı boş geldi | MCP hatası iç içe ExceptionGroup'a sarılıydı | En içteki asıl hata kaydediliyor |
| Ajan eski alarmla çalıştı | 212 eski alarm kuyrukta kalmıştı | 30 dk'dan eski alarm bayat |
| Kontrol turu ≈ 100 sn | 178 kontrol sırayla koşuyordu | 16 iş parçacığıyla paralel, ≈ 11 sn |
| Sağlık kontrolü çöktü | SIEM json logu büyüdü, `docker logs --since` 13 sn sürdü | `--tail 5000 --since 30s`, zaman aşımında boş kabul |

## Son paylaşılan rapordan sonraki geliştirmeler

Fiziksel arayüz ve OSPF maliyet kanıtı teşhis öncesine alındı; süreler aşamalara ayrıldı. İzole iyileşme, bariyer, sentetik talimat enjeksiyonu ve veri analizi araçları eklendi. 72 girdilik katalog iki koşulda değerlendirildi; hatalar başarı sayılmadı. Açılış kilidi/yakınsama düzeltildi; servis yeniden başlatma doğrulandı, fiziksel reboot ölçülmedi. Yayın incelemesinde bariyersiz LLM yürütmesi yan etkiden önce kapatıldı ve regresyon testleri eklendi.

Güncel sayılar ve gerçek açık işler [güncel durum](guncel-durum.md) belgesinde; tarihsel ham veriler [results](../results/README.md) altında bulunur. Önceki sonuçlar yeniden yazılmaz.
