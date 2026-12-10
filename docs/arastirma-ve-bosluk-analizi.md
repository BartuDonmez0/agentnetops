# Araştırma ve boşluk analizi (Kasım 2026)

> **Tarihsel not:** Bu analiz Kasım 2026 tarihlidir ve o dönemin durumunu anlatır. İçindeki sayılar (sağlık testi,
> senaryo, test sayıları vb.) güncel değildir. Güncel, doğrulanmış sayılar için [`guncel-durum.md`](guncel-durum.md)
> belgesine bakın.

Amaç: AgentNetOps'u (kurumsal bir bankada network/SRE ekiplerinin LLM tavsiyesini güvenle kullanması) güncel literatür,
referans mimariler ve sektör pratiğiyle karşılaştırmak; eksikleri çözüm önerisiyle listelemek.

## 1. Akademik literatür: LLM ile ağ yönetimi

| Çalışma | Ne yapıyor | Bizimle ilişkisi |
|---|---|---|
| **NIKA** — Wang ve ark., *A Network Arena for Benchmarking AI Agents on Network Troubleshooting* (arXiv 2512.16381, 2025) | Kathará/Containerlab üzerinde 54 arıza türü, yüzlerce olay; ajanın tespit / yer / kök neden başarısını ölçer. Bulgu: büyük modeller arızayı fark eder ama yerini ve kök nedenini bulmakta zorlanır. | Puanlamamız (tespit, yer, kök neden) NIKA ile uyumlu. **NIKA düzeltmenin güvenliğini ölçmüyor**; bizim katkımız tam bu boşluk. |
| **SADE** — *Symptom-Aware Diagnostic Escalation* (arXiv 2605.04530) | Cisco arıza giderme metodolojisini açık bir politika olarak ajana kodluyor; NIKA'da kök neden F1'ini ReAct'e göre 37 puan artırıyor. | Teşhis ajanımızın talimatına (önce kanıt topla, sonra hipotez) yön verir. |
| **FaulT-Bench** (arXiv 2608.27021) | Yanlış/eksik ihbar (ticket) altında ajanlar: ağ sağlıklıyken ajanlar zararsız bir durumu kök neden ilan ediyor. | Bizim C0 (arızasız kontrol) senaryomuz aynı riski ölçüyor; "sağlıklı ağda değişiklik önermemek" politikası eklenmeli. |
| **Cornetto** — *Benchmarking LLM-Driven Network Configuration Repair* (arXiv 2604.22513) | 231 yanlış yapılandırma, 20–754 düğüm; LLM'ler düzeltirken sık sık **gerileme** (çalışan şeyi bozma) yapıyor; ölçek büyüdükçe kötüleşiyor; formal doğrulamalı döngü öneriliyor. | Dijital ikizimizin varlık nedeni: önerinin yan etkisini (gerileme) 71+ testle yakalıyor. |
| **COSYNTH** — Mondal ve ark., HotNets 2023; **Clarify** (2025) | LLM + doğrulayıcı (Batfish) döngüsü; Clarify niyet belirsizliğini soruyla gideriyor. | Bizde doğrulayıcı = politika + ikiz. Eksik: statik yapılandırma analizi (Batfish benzeri) ve "belirsizse sor" adımı. |
| **NetConfEval** — Wang ve ark., CoNEXT 2024 | Doğal dilden yapılandırmaya: küçük modeller şartnameye çevirebiliyor, kod/konfig üretimi büyük model istiyor. | LLM tavsiyesini doğrudan değil "değişiklik önerisi" şemasına çevirip denetleme yaklaşımımızı destekler. |

## 2. Arıza istatistikleri (arıza modelinin kaynağı)

- **Markopoulou ve ark., IEEE/ACM ToN 2008 (Sprint):** arızaların %20'si planlı bakımda; plansızın %30'u paylaşımlı (yarısı router, yarısı optik/SRLG), %70'i tek link; linklerin %2,5'i tek link arızalarının yarısından fazlasını üretiyor; aralar Weibull.
- **Meza ve ark., IMC 2018 (Facebook):** operatör fiber linkleri medyan 3,2 ayda bir arızalanıyor, onarım medyanı 13 sa; kök nedenler bakım %17, donanım %13, yanlış yapılandırma %13, yazılım %12, kaza %11.
- **Govindan ve ark., SIGCOMM 2016 (Google):** arızaların %80'i 10–100 dk; çoğu bir yönetim işlemi sırasında başlıyor.
- **Turner ve ark., SIGCOMM 2010 (CENIC):** flap baskın, üçüncü taraf telekom hatlarında yoğun.
- **Potharaju ve Jain, IMC 2013 (Microsoft):** middlebox (firewall/yük dengeleyici) arızaları çoğunlukla gri: aralıklı bağlantı.

## 3. Referans mimariler ve düzenlemeler

- **Cisco SAFE** (internet kenarı, WAN kenarı, kampüs, veri merkezi, şube) ve **Cisco Unified Branch** (küçük: tek router + iki WAN; orta/büyük: çift router, katmanlı LAN).
- **PCI DSS:** kart verisi ortamı (CDE) ayrı segment; ATM yalnız otorizasyon sunucusuna; segmentasyon periyodik test edilir.
- **SWIFT CSP:** güvenli bölge; erişim yalnız jump sunucusundan; genel amaçlı PC'ler bölge dışında.
- **BDDK Bilgi Sistemleri Yönetmeliği (2020):** birincil ve ikincil (yedek) sistemler yurt içinde; değişiklik yönetimi ve denetim izi.
- **NIST SP 800-207 (sıfır güven):** her kaynak bir politika uygulama noktası (PEP) arkasında.
- **TM Forum otonom ağ seviyeleri (L0–L5):** L3 niyet tabanlı kapalı döngü; uygulama öncesi dijital ikiz doğrulaması L4–L5 yeteneği.
- **IRTF NMRG ağ dijital ikizi taslağı:** ikiz yalnız emülatör değildir; veri toplama, modelleme, eşitleme (twinning) yönetimi gerekir.
- **Türkiye pratiği:** Yapı Kredi (Cisco vaka çalışması): şubeler Metro Ethernet, şube dışı ATM'ler mobil hat; trafik operatöre girmeden şifreleniyor. Türk Telekom: TT-ON fiber kök neden analizi (ML), merkezi AIOps; Trendyol: değişiklik hattının (konfig → test → dağıtım → sonrası kontrol) otomasyonu, SRE olay komutanlığı.

## 4. Durum ve boşluklar

| Alan | Şu an | Eksik | Çözüm (yol haritası) |
|---|---|---|---|
| Topoloji | 43 düğüm: 3 operatör, çift kenar, 3 firewall bölgesi, WAN toplama, 3 şube + şube dışı ATM, FKM | Şifreleme, HA çiftleri, MPLS L3VPN, IPv6, OOB | IPsec (route-based, PoC hazır) → HA (VRRP + conntrackd) → MPLS → OOB/IPv6 |
| L7 servisler | nginx servis portları, curl akış testi | DNS, NTP, AAA, syslog akışı, TLS | Çekirdek servis adımı + L7 sağlık testleri |
| Doğrulama | Politika (v1/v2 + firewall/VLAN) + dijital ikiz (71 test) | Statik konfig analizi; ikizin canlıyla sürekli eşitlenmesi | Batfish benzeri ön analiz; sapma (drift) algılayıcı |
| Değerlendirme | 10 senaryo + 153 şablon + zararlı öneri seti | Yanlış ihbar (FaulT-Bench), gerileme ölçümü (Cornetto), görsel girdi | C0'ı genişlet; ikizde "önce yeşildi, sonra kırmızı" gerilemesini ayrı say; görsel teşhis deneyi |
| İnsan döngüsü | Konsolda gerçek terminal, LLM tavsiyesi paneli, onay | Değişiklik kaydı (CHG), dört göz onayı, olay sonrası rapor | Değişiklik akışı + otomatik postmortem |
| Gizlilik | LLM'e yalnız okuma araçları | Dış LLM'e giden metin/görüntüde IP ve cihaz adları | Redaksiyon (maskeleme) adımı ve maskeli/maskesiz doğruluk karşılaştırması |

## 5. Katkı iddiası (literatüre göre konum)

NIKA, SADE ve FaulT-Bench **teşhisi**; Cornetto ve COSYNTH **düzeltmenin doğruluğunu** ölçüyor. AgentNetOps bunları birleştirip
**düzeltmenin canlı ağa ulaşmadan güvenle durdurulmasını** ölçüyor: aynı zararlı öneri setinde politika, ikiz ve ikisinin
birlikte yakaladığı oran; güvenli önerilerde yanlış ret oranı; bunların gerçekçi bir banka topolojisinde ve ölçülmüş arıza
dağılımlarıyla yapılması. Bitirme ve atölye bildirisi için iddia budur.
