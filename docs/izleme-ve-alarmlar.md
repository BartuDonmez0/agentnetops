# İzleme ve alarmlar

İzleme yığını `monitoring/compose.yaml` ile kalkar (`make mon-up`); hiçbir servis dışarıya port yayınlamaz, hepsi
sunucunun 127.0.0.1'inde dinler ve Mac'ten SSH tüneliyle açılır.

| Servis | Adres | Görev |
|---|---|---|
| Exporter | 127.0.0.1:9342/metrics | Cihaz durumunu (arayüz, OSPF, BGP, IPsec, akış probları, yol) Prometheus metriğine çevirir |
| Prometheus | 127.0.0.1:9090 | 5 sn'de bir toplar, 5 sn'de bir kural değerlendirir |
| Alertmanager | 127.0.0.1:9093 | `alertname` + `device` ile gruplar, 5 sn bekler, webhook'a yollar |
| Webhook (`agentnetops listen`) | 127.0.0.1:9500/alert | Olay kaydı açar |
| Loki + Alloy | – | Cihaz syslog'ları ve güvenlik duvarı düşürme logları (NFLOG → ulogd) |
| Grafana | 127.0.0.1:3000 | Panolar |
| NOC konsolu (`agentnetops-viewer`) | 127.0.0.1:9343 | Canlı topoloji, cihaz terminali, sağlık testleri, olaylar |
| Containerlab çizimi | 127.0.0.1:50080 | Topoloji grafiği |

## Alarm kuralları

Kaynak: [`monitoring/prometheus/rules.yml`](../monitoring/prometheus/rules.yml). Her kurala bir bekleme süresi (`for`)
verildi: anlık dalgalanmada yanlış alarm üretmemek ile gerçek arızayı geç bildirmemek arasındaki denge.

| Alarm | Koşul | Bekleme | Neden bu süre |
|---|---|---|---|
| `InterfaceDown` | `frr_interface_oper_up == 0` (eth0, lo hariç) | 5 sn | Arayüz düşmesi kesin bir olay; hızlı bildirilmeli |
| `BGPSessionDown` | `frr_bgp_peer_up == 0` | 10 sn | Oturum yeniden kurulurken kısa düşüşleri ele |
| `OSPFNeighborMissing` | Full komşu < beklenen | 10 sn | Dead süresi 4 sn; iki dead aralığından fazlası gerçek kayıp |
| `ProbeFailed` | Uçtan uca erişim probu başarısız | 10 sn | Yakınsama süresi kadar tolerans |
| `ProbeLoss` | Paket kaybı > %5 | 20 sn | Kayıp ancak birkaç ölçümde anlamlı |
| `PathDeviation` | Trafik beklenen yoldan gitmiyor (`frr_path_expected == 0`) | 20 sn | Yedeğe geçiş sonrası yolun oturması |
| `IPsecTunnelDown` | `frr_ipsec_sa_up == 0` | 30 sn | IKE yeniden anlaşması 30 sn'ye kadar sürebilir |
| `FirewallPolicyViolation` | Kapalı olması gereken akış açık | 30 sn | Segmentasyon ihlali |
| `CriticalServiceFlowDown` | İş servisi akışı (gişe → core banking, ATM → otorizasyon) kapalı | 1 dk | İş etkisi |
| `FirewallDropSpike` | Düşürülen paket hızı > 5/sn | 1 dk | Saldırı ya da yanlış kural |
| `SLOFastBurn` | Hata bütçesi 14,4 kat hızla yanıyor (1 sa + 5 dk pencere) | – | Google SRE çok pencereli burn-rate |
| `SLOSlowBurn` | 6 kat hızla yanıyor (6 sa + 30 dk pencere) | – | Yavaş ama süren bozulma |

SLO'lar `intent.yaml` → `slo` altında: şube core banking ve ATM otorizasyonu için %99,9.

## Bir arızada ne görünür (örnek: B2, Ankara ana hattı kesik)

`sube-ank:eth1` kapanınca sırasıyla:

1. ≈ 5 sn: `InterfaceDown` `sube-ank eth1` ve karşı uç `tt-mpe2 eth2`.
2. ≈ 10 sn: `OSPFNeighborMissing` `sube-ank` ve `wan1` (ipsec1 komşuluğu gitti), `BGPSessionDown` `sube-ank`
   (TT PE ile eBGP).
3. ≈ 20 sn: `PathDeviation` (şube trafiği beklenen ana yoldan değil, 4G yedekten gidiyor).
4. ≈ 30 sn: `IPsecTunnelDown` `wan1`.

Şube kesintide değildir; OSPF birkaç saniyede `ipsec2` (4G) yoluna geçmiştir. Tek bir fiziksel kopma beş ayrı belirti
üretir; ajanın işi bunların arkasındaki tek kök nedeni bulmaktır.

## Grafana panoları

| Pano | İçerik |
|---|---|
| AgentNetOps · Ağ sağlığı | Ateşlenen alarm, BGP/OSPF kurulu/beklenen, arayüz durumu, uçtan uca erişim ve kayıp, MTU, FRR logları |
| AgentNetOps · Canlı topoloji ve yönlendirme | NOC topolojisi, rota tabloları, BGP önekleri, OSPF komşulukları, olay zaman çizelgesi |
| AgentNetOps · SLO ve hata bütçesi | Servis başına SLI, kalan bütçe, burn-rate |
| AgentNetOps · NOC logları | Loki'den cihaz ve güvenlik duvarı logları |
| AgentNetOps · Ajanlar ve deneyler | Yakalama oranı, yakalayan engel, senaryo doğrulama, araç çağrıları |

Panolar `monitoring/grafana/build_dashboards.py` ile koddan üretilir. Canlı izlemek için zaman aralığı son 15 dk ve
yenileme 5 sn önerilir (`?from=now-15m&to=now&refresh=5s`).

## Sağlık kontrolleri

`agentnetops check` 178 kontrolü 16 iş parçacığıyla paralel koşar (≈ 11 sn): OSPF/BGP/LDP komşulukları, varsayılan
rota ve next-hop'lar, uçtan uca erişim ve yol, IPsec SA'ları, güvenlik duvarı akışları (açık/kapalı beklentisi), DNS,
NTP, syslog, WAF (HTTPS, TLS sürümü, XSS/SQLi engeli), 802.1X, AAA ve bant dışı yönetim yalıtımı. Kontroller
`intent.yaml`'dan üretilir; LLM içermez.
