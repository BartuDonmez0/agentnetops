# Topoloji ve protokoller: neyi neden seçtik

Ağın beyan edilen doğru durumu tek dosyadadır: [`lab/banka/intent.yaml`](../lab/banka/intent.yaml). Sağlık
kontrolleri, politika kuralları ve dijital ikizin kabul ölçütü bu dosyadan üretilir (RFC 9315 niyet tabanlı ağ
yaklaşımı). Adresler: [ip-plani.md](ip-plani.md).

## Neden Containerlab

Arıza deneylerinin tekrarlanabilir olması gerekiyordu. Containerlab ağı tek sunucuda, tek yapılandırma dosyasından
(`lab/banka/topology.clab.yml`) birkaç dakikada kurar; her deneyden sonra ağ aynı başlangıç durumuna döner. Fiziksel
cihaz ya da ticari sanal imaj gerektirmez.

## Neden FRRouting

FRR 10.2.1; BGP, OSPF/OSPFv3, IS-IS, LDP ve MPLS L3VPN'i gerçek protokol kodu olarak çalıştırır, lisans gerektirmez ve
komut satırı endüstrideki yaygın sözdizimine yakındır. Böylece ajanın gördüğü çıktılar gerçek bir yönlendiricininkiyle
aynıdır. Sınırı: ticari cihazların (Cisco IOS, Junos) yapılandırma dili farklıdır; uyarlayıcı gelecek iştir.

## İlk taslaktan Banka A'ya

İlk prototip 6 yönlendiricili bir taslaktı (AS 65001 kampüs OSPF, AS 65002 sağlayıcı). Gerçek bir kurumdaki arıza
çeşitliliğini üretmeye yetmediği için 5 Kasım 2026'da bir Türk bankasının ağına benzetilen Banka A topolojisine
geçildi; eski taslak 8 Kasım'da kaldırıldı.

| Bölge | Cihazlar | Görev |
|---|---|---|
| İnternet | `inet` (AS 65000), `tt-pe` (AS 65101), `vf-pe` (AS 65102), `tc-pe` (AS 65103) | İnternet değişim noktası ve üç operatör |
| İstanbul genel merkez kenarı | `edge1`, `edge2` (AS 65010) | Operatörlerle eBGP, aralarında iBGP |
| Çevre güvenlik duvarı | `fw-dis`, `fw-dis2` | HA çift: VRRP + conntrackd oturum eşlemesi |
| DMZ | `waf`, `dmz-web` | WAF (ModSecurity, OWASP CRS, TLS sonlandırma) ve web sunucusu |
| Çekirdek | `core1`, `core2`, `fw-ic` | Çift çekirdek, kampüs güvenlik duvarı |
| Veri merkezi | `fw-dc`, `cbs-app`, `cbs-db`, `kart-otr`, `swift-gw`, `siem`, `altyapi` (DNS/NTP), `aaa`, `jump` | Segmentli veri merkezi |
| WAN toplama | `wan1`, `wan2` | Şube tünellerinin merkez ucu |
| Şubeler | `sube-ank`, `sube-izm`, `sube-brs`, `avm-rtr` | Şube yönlendiricisi aynı zamanda şube güvenlik duvarı |
| Felaket kurtarma | `dr-rtr`, `dr-db` (Ankara) | FKM |
| TT MPLS omurgası | `tt-mpe1`, `tt-mpe2`, `tt-mpe3`, `tt-mp1` | PE/P, IS-IS + LDP, VPNv4 route reflector |

Toplam 54 düğüm (23 yönlendirici, uç sistemler ve anahtarlar), 41 kablo.

## Protokoller ve gerekçeleri

| Protokol | Nerede | Neden |
|---|---|---|
| **BGP** (RFC 4271) | `edge1`/`edge2` ↔ operatörler, şube CE ↔ TT PE | Çok operatörlü internet çıkışı. Yerel tercih Türk Telekom 200, Vodafone 150, Turkcell 100: çıkış sırası politikayla belirlenir. Dışarıya ilan edilen önekler yedek hatlarda AS-path prepend ile uzatılır, gelen trafik de ana hatta toplanır |
| **OSPF** (RFC 2328) | İç ağ ve şube tünelleri | Hello 1 sn, dead 4 sn: varsayılan 40 sn yerine kopma ≈ 4 sn'de fark edilir. Ana tünel maliyeti 10, yedek 100: trafik normalde ana hattan akar, kopmada yedeğe geçer |
| **IS-IS + LDP** | TT MPLS omurgası | Operatör omurgalarında yaygın IGP ve etiket dağıtımı |
| **MPLS L3VPN** | Ankara ve Bursa şubeleri, FKM | Bankaların şube bağlantısında yaygın; VRF `BANKAA`, RD/RT 65101:100 |
| **Metro Ethernet** | İzmir şubesi ana hattı (Turkcell) | Aynı şehirde katman 2 taşıma; MPLS'e göre basit ve düşük gecikmeli. Topolojiye farklı bir erişim teknolojisinin arızalarını katar |
| **4G yedek** | Her şubede farklı operatörden | Ana ve yedek hat farklı operatörde: tek operatör arızası şubeyi kesmez |
| **IPsec IKEv2** | 10 şube/FKM tüneli | Operatör hattında bile trafik şifreli (AES-256-GCM, ECP-384, SHA-384). Arayüz tabanlı (XFRM): OSPF tünel arayüzünde koşar, yedeğe geçişi yönlendirme protokolü yapar |
| **VRRP + conntrackd** | Çevre güvenlik duvarı çifti | Aktif cihaz düşerse sanal IP ve açık oturumlar yedeğe geçer |
| **802.1X (EAP-TLS)** | Kablolu erişim | Sertifikasız cihaz porta bağlanamaz (FreeRADIUS, hostapd) |
| **Bant dışı yönetim** | `oob-sw`, mgmt VRF | Yönetim trafiği veri ağından ayrı; AAA FreeRADIUS üzerinden |
| **IPv6 çift yığın** | İnternet kenarı ve DMZ | MP-BGP IPv6, OSPFv3, VRRP IPv6 |

## Şube hatları

| Şube | Ana hat | Yedek hat | Tüneller (maliyet) |
|---|---|---|---|
| Ankara (büyük) | Türk Telekom MPLS VPN, `sube-ank:eth1` ↔ `tt-mpe2` | Turkcell 4G, `sube-ank:eth2` ↔ `wan2` | `ipsec1` → wan1 (10), `ipsec2` → wan2 (100) |
| İzmir (orta) | Turkcell Metro Ethernet, `sube-izm:eth1` ↔ `wan2` | Vodafone 4G, `sube-izm:eth2` ↔ `wan1` | `ipsec3` (10), `ipsec4` (100) |
| Bursa (küçük) | Türk Telekom MPLS VPN, `sube-brs:eth1` ↔ `tt-mpe3` | Vodafone 4G | `ipsec5` (10), `ipsec6` (100) |
| AVM ATM | Turkcell 4G | Vodafone 4G | `ipsec7` (100), `ipsec8` (150) |
| Ankara FKM | Türk Telekom MPLS VPN | `wan2` | `ipsec9` (10), `ipsec10` (20) |

Şube içinde VLAN 110 gişe, 120 ATM (PCI DSS kart verisi), 130 CCTV.

## Güvenlik duvarları

nftables; kurallar `intent.yaml` → `firewalls` altında beyan edilir ve sağlık kontrolleri her akışın beklendiği gibi
açık ya da kapalı olduğunu denetler (ör. misafir Wi-Fi veri merkezine erişememeli). Bulunan bir tasarım hatası: internet
çıkışındaki SNAT kuralı 10.0.0.0/8'in tamamını çeviriyordu ve OSPF hello'larının kaynağını bozuyordu; 10/8 ve 224/4
hariç tutuldu, hata B3 arıza senaryosu olarak kataloğa eklendi.
