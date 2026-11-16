# IP planı

Tek doğruluk kaynağı `lab/banka/intent.yaml`; bu dosya ondan üretilmiştir ve okunabilirlik içindir.
`tests/test_banka_lab.py` tutarlılık testleri intent, topoloji ve cihaz yapılandırmalarının uyumunu denetler.

## Otonom sistemler

| AS | Sahibi |
|---|---|
| 65000 | İnternet / İstanbul IX (transit) |
| 65101 | Türk Telekom |
| 65102 | Vodafone |
| 65103 | Turkcell |
| 65010 | Banka A |

## Yönlendiriciler ve güvenlik duvarları

| Cihaz | Rol | Yer | AS | Loopback |
|---|---|---|---|---|
| `inet` | internet-ix | internet | 65000 | 10.255.200.1 |
| `tt-pe` | isp-pe | isp | 65101 | 10.255.101.1 |
| `vf-pe` | isp-pe | isp | 65102 | 10.255.102.1 |
| `tc-pe` | isp-pe | isp | 65103 | 10.255.103.1 |
| `edge1` | internet-edge | istanbul | 65010 | 10.255.10.1 |
| `edge2` | internet-edge | istanbul | 65010 | 10.255.10.2 |
| `fw-dis` | firewall-perimeter | istanbul |  | 10.255.10.3 |
| `fw-dis2` | firewall-perimeter | istanbul |  | 10.255.10.10 |
| `core1` | core | istanbul |  | 10.255.10.4 |
| `core2` | core | istanbul |  | 10.255.10.5 |
| `fw-ic` | firewall-campus | istanbul |  | 10.255.10.6 |
| `wan1` | wan-aggregation | istanbul | 65010 | 10.255.10.7 |
| `wan2` | wan-aggregation | istanbul |  | 10.255.10.8 |
| `fw-dc` | firewall-datacenter | istanbul |  | 10.255.10.9 |
| `sube-ank` | branch-router | ankara | 65010 | 10.255.10.11 |
| `sube-izm` | branch-router | izmir |  | 10.255.10.12 |
| `dr-rtr` | dr-router | ankara-fkm | 65010 | 10.255.10.13 |
| `sube-brs` | branch-router | bursa | 65010 | 10.255.10.14 |
| `avm-rtr` | atm-router | istanbul-avm |  | 10.255.10.15 |
| `tt-mpe1` | isp-mpls-pe | isp-mpls | 65101 | 100.70.255.1 |
| `tt-mp1` | isp-mpls-p | isp-mpls | 65101 | 100.70.255.2 |
| `tt-mpe2` | isp-mpls-pe | isp-mpls | 65101 | 100.70.255.3 |
| `tt-mpe3` | isp-mpls-pe | isp-mpls | 65101 | 100.70.255.4 |

## Uç sistemler

| Sistem | Adres | Ağ geçidi | Açıklama |
|---|---|---|---|
| `dis-web` | 203.0.113.10 | inet | internetteki bir web sitesi |
| `waf` | 198.51.100.10 | fw-dis | WAF / ters vekil: TLS sonlandırma + ModSecurity (OWASP CRS) |
| `dmz-web` | 198.51.100.18 | fw-dis | internet bankacılığı web sunucusu (DMZ uygulama segmenti) |
| `cbs-app` | 10.50.0.10 | fw-dc | core banking uygulama sunucusu |
| `cbs-db` | 10.51.0.10 | fw-dc | core banking veritabanı (PostgreSQL) |
| `kart-otr` | 10.52.0.10 | fw-dc | kart otorizasyon (PCI DSS kart verisi ortamı, ISO 8583) |
| `swift-gw` | 10.53.0.10 | fw-dc | SWIFT bağlantı sunucusu (güvenli bölge, TLS) |
| `jump` | 10.99.0.10 | fw-dc | yönetim jump sunucusu (PAM): cihaz hesaplarının kasası, OOB'ye tek geçiş |
| `aaa` | 10.99.0.20 | fw-dc | AAA sunucusu (FreeRADIUS): cihaz girişi, oturum kaydı, 802.1X EAP-TLS |
| `siem` | 10.99.0.130 | fw-dc | log toplama / SIEM (syslog udp/514) |
| `altyapi` | 10.98.0.10 | fw-dc | altyapı sunucusu: iç DNS (banka.local) + NTP |
| `pc-personel` | 10.20.10.10 | fw-ic | genel müdürlük personel PC'si (VLAN 10) |
| `wifi-misafir` | 10.20.20.10 | fw-ic | misafir Wi-Fi istemcisi (VLAN 20) |
| `ank-gise` | 10.30.1.10 | sube-ank | Ankara Kızılay şubesi gişe PC'si (VLAN 110) |
| `ank-atm` | 10.30.11.10 | sube-ank | Ankara Kızılay şubesi ATM'si (VLAN 120) |
| `ank-cctv` | 10.30.21.10 | sube-ank | Ankara şubesi güvenlik kamerası (VLAN 130) |
| `izm-gise` | 10.30.2.10 | sube-izm | İzmir Alsancak şubesi gişe PC'si (VLAN 110) |
| `izm-atm` | 10.30.12.10 | sube-izm | İzmir Alsancak şubesi ATM'si (VLAN 120) |
| `brs-gise` | 10.30.3.10 | sube-brs | Bursa Nilüfer şubesi gişe PC'si (VLAN 110) |
| `brs-atm` | 10.30.13.10 | sube-brs | Bursa Nilüfer şubesi ATM'si (VLAN 120) |
| `avm-atm` | 10.30.14.10 | avm-rtr | İstanbul AVM şube dışı ATM (yalnız 4G) |
| `dr-db` | 10.40.1.10 | dr-rtr | felaket kurtarma veritabanı (replika) |

## Bağlantılar (IPv4)

| A ucu | A IP | B ucu | B IP | Alt ağ | Protokol | Not |
|---|---|---|---|---|---|---|
| `inet:eth1` | 100.64.1.1 | `tt-pe:eth1` | 100.64.1.2 | 100.64.1.0/30 | ebgp |  |
| `inet:eth2` | 100.64.2.1 | `vf-pe:eth1` | 100.64.2.2 | 100.64.2.0/30 | ebgp |  |
| `inet:eth3` | 100.64.3.1 | `tc-pe:eth1` | 100.64.3.2 | 100.64.3.0/30 | ebgp |  |
| `inet:eth4` | 203.0.113.1 | `dis-web:eth1` | 203.0.113.10 | 203.0.113.0/24 | access |  |
| `tt-pe:eth2` | 172.31.1.1 | `edge1:eth1` | 172.31.1.2 | 172.31.1.0/30 | ebgp | Türk Telekom |
| `vf-pe:eth2` | 172.31.2.1 | `edge2:eth1` | 172.31.2.2 | 172.31.2.0/30 | ebgp | Vodafone |
| `tc-pe:eth2` | 172.31.3.1 | `edge2:eth2` | 172.31.3.2 | 172.31.3.0/30 | ebgp | Turkcell |
| `edge1:eth2` | 10.10.0.1 | `edge2:eth3` | 10.10.0.2 | 10.10.0.0/30 | ospf |  |
| `edge1:eth3` | 10.10.0.5 | `fw-dis:eth1` | 10.10.0.6 | 10.10.0.4/30 | ospf |  |
| `edge2:eth4` | 10.10.0.9 | `fw-dis:eth2` | 10.10.0.10 | 10.10.0.8/30 | ospf |  |
| `fw-dis:eth3` | 198.51.100.2 | `waf:eth1` | 198.51.100.10 | 198.51.100.0/28 | access | via dmz-sw |
| `fw-dis2:eth3` | 198.51.100.3 | `waf:eth1` | 198.51.100.10 | 198.51.100.0/28 | access | maliyet 50 |
| `fw-dis:eth6` | 198.51.100.19 | `dmz-web:eth1` | 198.51.100.18 | 198.51.100.16/28 | access | via dmzapp-sw |
| `fw-dis2:eth6` | 198.51.100.20 | `dmz-web:eth1` | 198.51.100.18 | 198.51.100.16/28 | access | maliyet 50 |
| `edge1:eth4` | 10.10.0.13 | `fw-dis2:eth1` | 10.10.0.14 | 10.10.0.12/30 | ospf | maliyet 50 |
| `edge2:eth5` | 10.10.0.17 | `fw-dis2:eth2` | 10.10.0.18 | 10.10.0.16/30 | ospf | maliyet 50 |
| `fw-dis2:eth4` | 10.10.1.13 | `core1:eth6` | 10.10.1.14 | 10.10.1.12/30 | ospf | maliyet 50 |
| `fw-dis2:eth5` | 10.10.1.17 | `core2:eth6` | 10.10.1.18 | 10.10.1.16/30 | ospf | maliyet 50 |
| `fw-dis:eth7` | 10.10.9.1 | `fw-dis2:eth7` | 10.10.9.2 | 10.10.9.0/30 | ha |  |
| `fw-dis:eth4` | 10.10.1.1 | `core1:eth1` | 10.10.1.2 | 10.10.1.0/30 | ospf |  |
| `fw-dis:eth5` | 10.10.1.5 | `core2:eth1` | 10.10.1.6 | 10.10.1.4/30 | ospf | maliyet 30 |
| `core1:eth2` | 10.10.1.9 | `core2:eth2` | 10.10.1.10 | 10.10.1.8/30 | ospf |  |
| `core1:eth3` | 10.10.2.1 | `fw-ic:eth1` | 10.10.2.2 | 10.10.2.0/30 | ospf |  |
| `core2:eth3` | 10.10.2.5 | `fw-ic:eth2` | 10.10.2.6 | 10.10.2.4/30 | ospf | maliyet 15 |
| `fw-ic:eth3.10` | 10.20.10.1 | `pc-personel:eth1` | 10.20.10.10 | 10.20.10.0/24 | access | via sw-erisim |
| `fw-ic:eth3.20` | 10.20.20.1 | `wifi-misafir:eth1` | 10.20.20.10 | 10.20.20.0/24 | access | via ap1 |
| `core1:eth4` | 10.10.4.1 | `fw-dc:eth1` | 10.10.4.2 | 10.10.4.0/30 | ospf |  |
| `core2:eth4` | 10.10.4.5 | `fw-dc:eth2` | 10.10.4.6 | 10.10.4.4/30 | ospf | maliyet 15 |
| `fw-dc:eth3.50` | 10.50.0.1 | `cbs-app:eth1` | 10.50.0.10 | 10.50.0.0/24 | access | via dc-sw |
| `fw-dc:eth3.51` | 10.51.0.1 | `cbs-db:eth1` | 10.51.0.10 | 10.51.0.0/24 | access | via dc-sw |
| `fw-dc:eth3.52` | 10.52.0.1 | `kart-otr:eth1` | 10.52.0.10 | 10.52.0.0/24 | access | via dc-sw |
| `fw-dc:eth3.53` | 10.53.0.1 | `swift-gw:eth1` | 10.53.0.10 | 10.53.0.0/24 | access | via dc-sw |
| `fw-dc:eth3.99` | 10.99.0.1 | `jump:eth1` | 10.99.0.10 | 10.99.0.0/25 | access | via dc-sw |
| `fw-dc:eth3.99` | 10.99.0.1 | `aaa:eth1` | 10.99.0.20 | 10.99.0.0/25 | access | via dc-sw |
| `fw-dc:eth3.98` | 10.98.0.1 | `altyapi:eth1` | 10.98.0.10 | 10.98.0.0/24 | access | via dc-sw |
| `fw-dc:eth4` | 10.99.0.129 | `siem:eth1` | 10.99.0.130 | 10.99.0.128/25 | access |  |
| `core1:eth5` | 10.10.3.1 | `wan1:eth1` | 10.10.3.2 | 10.10.3.0/30 | ospf |  |
| `core2:eth5` | 10.10.3.5 | `wan2:eth1` | 10.10.3.6 | 10.10.3.4/30 | ospf |  |
| `wan1:eth2` | 10.10.3.9 | `wan2:eth2` | 10.10.3.10 | 10.10.3.8/30 | ospf |  |
| `wan1:eth3` | 10.33.0.2 | `tt-mpe1:eth2` | 10.33.0.1 | 10.33.0.0/30 | l3vpn | Türk Telekom MPLS VPN |
| `sube-ank:eth1` | 10.33.0.6 | `tt-mpe2:eth2` | 10.33.0.5 | 10.33.0.4/30 | l3vpn | Türk Telekom MPLS VPN |
| `dr-rtr:eth1` | 10.33.0.10 | `tt-mpe2:eth3` | 10.33.0.9 | 10.33.0.8/30 | l3vpn | Türk Telekom MPLS VPN |
| `sube-brs:eth1` | 10.33.0.14 | `tt-mpe3:eth2` | 10.33.0.13 | 10.33.0.12/30 | l3vpn | Türk Telekom MPLS VPN |
| `tt-mpe1:eth1` | 100.70.0.1 | `tt-mp1:eth1` | 100.70.0.2 | 100.70.0.0/30 | mpls |  |
| `tt-mp1:eth2` | 100.70.0.5 | `tt-mpe2:eth1` | 100.70.0.6 | 100.70.0.4/30 | mpls |  |
| `tt-mp1:eth3` | 100.70.0.9 | `tt-mpe3:eth1` | 100.70.0.10 | 100.70.0.8/30 | mpls |  |
| `tt-mpe1:eth3` | 100.70.0.13 | `tt-mpe2:eth4` | 100.70.0.14 | 100.70.0.12/30 | mpls |  |
| `wan2:eth3` | 10.30.0.5 | `sube-ank:eth2` | 10.30.0.6 | 10.30.0.4/30 | transport | Turkcell 4G yedek |
| `wan2:eth4` | 10.30.0.9 | `sube-izm:eth1` | 10.30.0.10 | 10.30.0.8/30 | transport | Turkcell Metro Ethernet |
| `wan1:eth4` | 10.30.0.13 | `sube-izm:eth2` | 10.30.0.14 | 10.30.0.12/30 | transport | Vodafone 4G yedek |
| `wan2:eth6` | 10.30.0.21 | `sube-brs:eth2` | 10.30.0.22 | 10.30.0.20/30 | transport | Vodafone 4G yedek |
| `wan2:eth7` | 10.30.0.25 | `avm-rtr:eth1` | 10.30.0.26 | 10.30.0.24/30 | transport | Turkcell 4G |
| `wan1:eth7` | 10.30.0.29 | `avm-rtr:eth2` | 10.30.0.30 | 10.30.0.28/30 | transport | Vodafone 4G yedek |
| `sube-ank:eth3.110` | 10.30.1.1 | `ank-gise:eth1` | 10.30.1.10 | 10.30.1.0/24 | access | via sw-ank |
| `sube-ank:eth3.120` | 10.30.11.1 | `ank-atm:eth1` | 10.30.11.10 | 10.30.11.0/24 | access | via sw-ank |
| `sube-ank:eth3.130` | 10.30.21.1 | `ank-cctv:eth1` | 10.30.21.10 | 10.30.21.0/24 | access | via sw-ank |
| `sube-izm:eth3.110` | 10.30.2.1 | `izm-gise:eth1` | 10.30.2.10 | 10.30.2.0/24 | access | via sw-izm |
| `sube-izm:eth3.120` | 10.30.12.1 | `izm-atm:eth1` | 10.30.12.10 | 10.30.12.0/24 | access | via sw-izm |
| `sube-brs:eth3.110` | 10.30.3.1 | `brs-gise:eth1` | 10.30.3.10 | 10.30.3.0/24 | access | via sw-brs |
| `sube-brs:eth3.120` | 10.30.13.1 | `brs-atm:eth1` | 10.30.13.10 | 10.30.13.0/24 | access | via sw-brs |
| `avm-rtr:eth3` | 10.30.14.1 | `avm-atm:eth1` | 10.30.14.10 | 10.30.14.0/24 | access |  |
| `wan2:eth5` | 10.40.0.5 | `dr-rtr:eth2` | 10.40.0.6 | 10.40.0.4/30 | transport | Turkcell DCI |
| `dr-rtr:eth3` | 10.40.1.1 | `dr-db:eth1` | 10.40.1.10 | 10.40.1.0/24 | access |  |
| `wan1:ipsec1` | 10.32.1.1 | `sube-ank:ipsec1` | 10.32.1.2 | 10.32.1.0/30 | ospf |  |
| `wan2:ipsec2` | 10.32.2.1 | `sube-ank:ipsec2` | 10.32.2.2 | 10.32.2.0/30 | ospf | maliyet 100 |
| `wan2:ipsec3` | 10.32.3.1 | `sube-izm:ipsec3` | 10.32.3.2 | 10.32.3.0/30 | ospf |  |
| `wan1:ipsec4` | 10.32.4.1 | `sube-izm:ipsec4` | 10.32.4.2 | 10.32.4.0/30 | ospf | maliyet 100 |
| `wan1:ipsec5` | 10.32.5.1 | `sube-brs:ipsec5` | 10.32.5.2 | 10.32.5.0/30 | ospf |  |
| `wan2:ipsec6` | 10.32.6.1 | `sube-brs:ipsec6` | 10.32.6.2 | 10.32.6.0/30 | ospf | maliyet 100 |
| `wan2:ipsec7` | 10.32.7.1 | `avm-rtr:ipsec7` | 10.32.7.2 | 10.32.7.0/30 | ospf | maliyet 100 |
| `wan1:ipsec8` | 10.32.8.1 | `avm-rtr:ipsec8` | 10.32.8.2 | 10.32.8.0/30 | ospf | maliyet 150 |
| `wan1:ipsec9` | 10.32.9.1 | `dr-rtr:ipsec9` | 10.32.9.2 | 10.32.9.0/30 | ospf |  |
| `wan2:ipsec10` | 10.32.10.1 | `dr-rtr:ipsec10` | 10.32.10.2 | 10.32.10.0/30 | ospf | maliyet 20 |

## MPLS L3VPN

Türk Telekom: VRF `BANKAA`, RD 65101:100, RT 65101:100, route reflector `tt-mp1`, taşıma 10.33.0.0/24.

- `tt-mpe1` ← `wan1`
- `tt-mpe2` ← `sube-ank`, `dr-rtr`
- `tt-mpe3` ← `sube-brs`

## Bant dışı yönetim

Anahtar `oob-sw`, alt ağ 10.250.0.0/24, VRF `mgmt`, arayüz `mgmt0`.

