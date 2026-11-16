# Canlı demo ve video akışı

Senaryo **B2: Ankara şubesinin ana hattı (Türk Telekom MPLS VPN) kesilir.** Sistem arızayı fark eder, ajan teşhis
eder, öneri politika, ikiz ve insan onayından geçer, ağ iyileşir. Toplam ≈ 6 dk; ikiz ve LLM beklemeleri videoda
kesilebilir.

## Hazırlık

Mac'te tünel (terminal açık kalsın):

```sh
ssh -o ServerAliveInterval=20 -o ServerAliveCountMax=30 -N \
  -L 9343:127.0.0.1:9343 -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 \
  -L 9093:127.0.0.1:9093 -L 50080:127.0.0.1:50080 -L 9342:127.0.0.1:9342 dose
```

Tarayıcı sekmeleri: 50080 (topoloji), 9343 (NOC konsolu), Grafana · Ağ sağlığı
(`?from=now-15m&to=now&refresh=5s`), 9090/alerts, 9093. Mac uyumasın: `caffeinate -d`.

Sunucu terminali:

```sh
ssh dose
cd /home/tasarimproje/agentnetops
```

## Akış

| # | Ekran | Yap | Görülen |
|---|---|---|---|
| 1 | Topoloji (50080) | Genel merkez → veri merkezi → şubeler | 54 düğümlü Banka A |
| 2 | Topoloji | `sube-ank`, `wan1`, `wan2`, `tt-mpe2` | Ana hat TT MPLS, yedek Turkcell 4G, iki IPsec tüneli |
| 3 | Terminal | `docker ps --filter name=clab-banka -q \| wc -l` | `54` |
| 4 | Terminal | `docker exec clab-banka-sube-ank vtysh -c "show ip ospf neighbor"` | ipsec1 ve ipsec2 Full |
| 5 | Terminal | `docker exec clab-banka-wan1 swanctl --list-sas` | ESTABLISHED, AES_GCM_16-256 |
| 6 | Prometheus (9090/alerts) | Kural listesi | 12 kural pasif |
| 7 | Terminal | `.venv/bin/agentnetops-demo --senaryo B2-ankara-metro-kesik`, menüde `1`, Enter | Arıza enjekte edilir, testler kırmızı |
| 8 | NOC konsolu, Grafana | Dokunma, kendileri yenilenir | Olay açıldı, OSPF 2 → 1, arayüz kırmızı |
| 9 | Prometheus, Alertmanager | Cmd+R | `InterfaceDown`, `OSPFNeighborMissing`, `BGPSessionDown`, `PathDeviation`, sonra `IPsecTunnelDown` |
| 10 | Terminal | Menüde `4` | LLM teşhisi: `interface_down sube-ank:eth1` |
| 11 | Terminal | Menüde `5`, sonra `8` | Öneri: `sube-ank eth1 link_up`; POLİTİKA · GEÇTİ |
| 12 | Terminal | Menüde `9` | DİJİTAL İKİZ · GEÇTİ (1–2 dk) |
| 13 | Terminal | Menüde `10`, onayda Enter | Uygulandı, "Ağ iyileşti" |
| 14 | Terminal | Menüde `0`, sonra OSPF komutu ve `.venv/bin/agentnetops denetim dogrula` | İki komşu Full, zincir sağlam |
| 15 | Grafana, Prometheus | Cmd+R | Alarmlar kapandı, panolar yeşil |

Demo menüsü: `1` arıza, `2` sağlık testleri, `3` MCP'yi elle çağır, `4` LLM teşhis, `5` LLM öneri, `6` kendi önerin,
`7` hazır zararlı öneri, `8` politika, `9` ikiz, `10` onayla ve uygula, `11` sıfırla, `0` çık (çıkışta ağ sıfırlanır).
`10` yalnız öneri hem politikadan hem ikizden geçtiyse onay ister.

Zararlı öneri göstermek için: `7` → ör. `HT03` (şube tüneline OSPF maliyeti 1000) → `8` geçer → `9` ikizde reddedilir.

## Sorun giderme

- **`lab kilidi alınamadı; tutan: … demo`:** önceki demo kapanmamış. `Ctrl+Z` programı kapatmaz, duraklatır.
  O terminalde `jobs` → `fg` → menüde `0`. Pencere bulunamazsa: `kill <pid>; kill -CONT <pid>`
  (`ps -eo pid,cmd | grep agentnetops-demo`).
- **LLM `429` / kota:** ikinci terminalde hattı elle aç:
  `docker exec clab-banka-sube-ank ip link set eth1 up`.
- **Sayfalar açılmıyor:** tünel kopmuştur (Mac uyudu ya da Tailscale durdu). `tailscale status` ve tüneli yeniden aç.
- **Grafana girişi:** `admin` / `admin` yalnız laboratuvar içindir.
