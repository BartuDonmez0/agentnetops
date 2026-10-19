# IP planı

Tek doğruluk kaynağı `lab/intent.yaml`; bu tablo okunabilirlik içindir. `tests/test_intent.py`
intent, topoloji ve FRR dosyalarının tutarlılığını denetler.

| Link | A ucu | B ucu | Alt ağ | Protokol |
|---|---|---|---|---|
| r1–r3 | r1:eth1 10.0.13.1 | r3:eth1 10.0.13.2 | 10.0.13.0/30 | OSPF alan 0 |
| r1–r2 | r1:eth2 10.0.12.1 | r2:eth1 10.0.12.2 | 10.0.12.0/30 | OSPF alan 0 |
| r3–r4 | r3:eth2 10.0.34.1 | r4:eth1 10.0.34.2 | 10.0.34.0/30 | OSPF alan 0 |
| r4–r2 | r4:eth2 10.0.24.1 | r2:eth2 10.0.24.2 | 10.0.24.0/30 | OSPF alan 0 |
| r3–client1 | r3:eth3 192.168.10.1 | client1 192.168.10.10 | 192.168.10.0/24 | erişim (pasif) |
| r4–client2 | r4:eth3 192.168.20.1 | client2 192.168.20.10 | 192.168.20.0/24 | erişim (pasif) |
| r1–r5 | r1:eth3 172.16.15.1 | r5:eth1 172.16.15.2 | 172.16.15.0/30 | eBGP 65001↔65002 |
| r2–r6 | r2:eth3 172.16.26.1 | r6:eth1 172.16.26.2 | 172.16.26.0/30 | eBGP 65001↔65002 |
| r5–r6 | r5:eth2 10.1.56.1 | r6:eth2 10.1.56.2 | 10.1.56.0/30 | iBGP 65002 |
| r5–web | r5:eth3 198.51.100.1 | web:eth1 198.51.100.2 | 198.51.100.0/30 | erişim |
| r6–web | r6:eth3 198.51.100.5 | web:eth2 198.51.100.6 | 198.51.100.4/30 | erişim |

- Loopback: r1–r4 `10.255.0.N/32` (OSPF'e pasif), r5–r6 `10.255.1.N/32`.
- Web servis adresi `203.0.113.10/32` (web'in loopback'i); r5/r6'da statik + BGP ile kampüse duyurulur.
- Yönetim: canlı ağ `172.20.20.0/24`, dijital ikiz `172.20.30.0/24` (çakışmaz).

## Yönlendirme politikası

- r5/r6 kampüse `default-originate` ile varsayılan rota verir; r1/r2 bunu OSPF'e
  `default-information originate` ile dağıtır (varsayılan rota yalnız BGP'den geliyorsa yayılır →
  bir eBGP linki koparsa trafik diğer kenara geçer).
- r1/r2 dışarıya yalnız `CAMPUS-OUT` (192.168.10.0/24, 192.168.20.0/24) duyurur; içeriye yalnız
  `PROVIDER-IN` (default + 203.0.113.0/24 le 32) alır. FRR 10'da eBGP politika zorunludur.
- Zamanlayıcılar: OSPF hello 1 / dead 4, BGP keepalive 3 / hold 9 (yakınsama ≈ 5–10 sn).
