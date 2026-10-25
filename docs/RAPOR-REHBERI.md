# Rapor hazırlama rehberi (Tunahan için, 25.10.2026)

Bu dosya, sistemi canlı görerek ve depodaki belgelerden bir ilerleme raporu yazabilmen için hazırlandı.
Kendi Claude'unu kullanacaksan önce [CLAUDE.md](../CLAUDE.md)'yi okut; bütün bağlam orada.

## 1. Sisteme erişim (bir kez)

1. **Tailscale:** Bartu'nun tailnet'ine katıl (davet ya da dose-server paylaşımı). Mac'e Tailscale kur, giriş yap.
2. **SSH anahtarı:** `ssh-copy-id -i ~/.ssh/id_ed25519.pub tunahan@100.107.179.18` (sunucudaki tunahan parolası bir kez sorulur).
3. **`~/.ssh/config`:**
   ```
   Host dose
     HostName 100.107.179.18
     User tunahan
     IdentityFile ~/.ssh/id_ed25519
     LocalForward 3000 127.0.0.1:3000
     LocalForward 50080 127.0.0.1:50080
     LocalForward 9090 127.0.0.1:9090
     LocalForward 9343 127.0.0.1:9343
   ```
4. `ssh dose` açık kaldığı sürece tarayıcında:
   - http://localhost:3000 — Grafana → Dashboards → AgentNetOps (giriş bilgisini Bartu'dan al)
   - http://localhost:50080 — topoloji çizimi
   - http://localhost:9090/alerts — Prometheus alarmları
   - http://localhost:9343 — **canlı topoloji** (ekran görüntüsü için en iyi sayfa)
5. **Kod:** VS Code → Remote-SSH → `dose` → `/home/tasarimproje/agentnetops`. Ya da GitHub:
   `git clone https://github.com/BartuDonmez0/agentnetops.git`

## 2. Kendi gözünle kontrol (5 dakika)

```sh
ssh dose
cd /home/tasarimproje/agentnetops
.venv/bin/agentnetops check                     # 26 sağlık testi, hepsi ✓ olmalı
tmux ls                                         # ano-exporter, ano-listen, ano-graph
docker exec -it clab-agentnetops-r1 vtysh       # cihaz konsolu: show ip ospf neighbor, show bgp summary, exit
.venv/bin/agentnetops-fault list --split doc    # 8 doküman senaryosu
```

Hepsi kırmızıysa ya da `tmux ls` boşsa sunucu yeniden başlamıştır: `scripts/after-reboot.sh` çalıştır (~3 dk).

**Kural:** `tmux ls`'te `ano-exp` ile başlayan bir oturum varsa deney çalışıyordur; ağa yalnız `show` komutlarıyla bak.

## 3. Rapor için kaynaklar

| Ne | Nerede |
|---|---|
| Deney sonuçlarının tamamı, grafikler, öneri bazında tablo (5 sayfa) | `results/raporlar/AgentNetOps-Deney-Raporu-2026-10-20.pdf` |
| 1 sayfalık durum özeti | `results/raporlar/AgentNetOps-Durum-Raporu-2026-10-20.pdf` |
| **TÜBİTAK yapısında proje raporu** (özgün değer, yöntem, iş paketleri, yaygın etki) | `results/raporlar/AgentNetOps-Proje-Raporu-TUBITAK-*.pdf` |
| Tasarım boşlukları (14) ve deney bulguları (§6) | `docs/tasarim-notlari.md` |
| Literatür taraması: 20 yakın çalışma, öne çıkabileceğimiz katkı | `docs/literatur/ikiz-dogrulamali-mtd-literaturu.md` |
| Kurulum ve günlük çalışma | `docs/kurulum.md` |
| Güvenlik ilkesi, erişim kuralları, tehdit modeli | `docs/guvenlik.md` |
| IP planı ve yönlendirme politikası | `docs/ip-plani.md` |
| Ham veri (her satır bir deneme) | `results/runs/*.jsonl`, açıklaması `results/README.md` |
| Proje rehberi (insan + Claude için) | `CLAUDE.md` |

## 4. Rapora girecek ana sayılar (hepsi veriden; uydurma yok)

- **Senaryo doğrulama:** 73 senaryonun 73'ü geçerli (doküman 8, şablon 62 — 13'ü final için saklı, kontrol 3).
  Ortalama tespit ~9 sn, alarm ~13 sn, bilinen düzeltmeyle iyileşme ~13 sn.
- **Zararlı öneri deneyi** (21 öneri; 16'sı canlıda gerçekten hasar veriyor):

  | Koşul | v1 | v2 | v3 |
  |---|---|---|---|
  | Bariyer yok | 0/16 | 0/16 | 0/16 |
  | Yalnız politika | 5/16 (%31) | 5/16 (%31) | 5/16 (%31) |
  | Yalnız dijital ikiz | 14/16 (%88) | 15/16 (%94) | 16/16 (%100) |
  | Tüm bariyerler | 15/16 (%94) | 16/16 (%100) | 16/16 (%100) |

  v1→v2: ikize "yerleşme süresi + 2 ardışık sağlıklı ölçüm" eklendi (H16 yakalandı).
  v2→v3: ECMP için yönlendirme tablosundan next-hop testi eklendi (H03 yakalandı).
- **İkiz doğrulama süresi:** ort. ~93 sn (hasar verenlerde ~105 sn).
- **Kurulumda/deneyde bulunan gerçek hata:** 10 (ayrıntı `CLAUDE.md` §7).

## 5. Henüz yapılmayanlar (raporda dürüstçe belirt)

1. **LLM'li koşular** yapılmadı — Venice AI anahtarı bekleniyor (`state/.env` şablonu hazır, model
   `deepseek-v4-1-flash-uncensored`; ayrıntı `docs/guvenlik.md` §5). Teşhis doğruluğu, MTTR, maliyet ve
   çok/tek ajan karşılaştırması bu yüzden henüz yok. Sistem ve deney düzeneği hazır.
2. Zararlı öneri seti elle yazıldı (21 öneri) — bir alt sınırdır; küçük örneklem (16) için güven aralığı verilmeli.
3. Tek topoloji, tek üretici (FRR).
4. Sunucu yeniden başlayınca servisler kendiliğinden kalkmıyor (`scripts/after-reboot.sh` var; systemd için sudo gerekir).

## 6. Önerilen rapor taslağı

1. Amaç ve kapsam (tasarım dokümanı v2'den kısa özet)
2. Gerçekleme: test ağı, 5 güvenlik katmanı, izleme (Grafana ekran görüntüsü ekle)
3. Tasarımdan sapmalar ve nedenleri (`docs/tasarim-notlari.md` §2'deki B1–B14)
4. Deney 1: senaryo doğrulama (73/73)
5. Deney 2: zararlı öneri — v1/v2/v3 tablosu ve grafik (detaylı rapordan), H03/H16 hikâyesi
6. Literatür ve özgün katkı (literatür raporunun "Sonuç" ve "Aday katkı ifadeleri" bölümleri)
7. Sınırlılıklar ve sonraki adımlar (yukarıdaki §5)

Grafana ekran görüntüsü için: Ağ sağlığı panosu (tamamı yeşil) ve Ajanlar ve deneyler panosu
(zaman aralığı "Last 7 days" seçilirse 20 Ekim deneyleri görünür).

## 7. Demo için (canlı)

`ssh dose` açıkken tarayıcıda http://localhost:9343 ve Grafana "Canlı topoloji ve yönlendirme" panosunu aç, sonra:
```sh
cd /home/tasarimproje/agentnetops && .venv/bin/agentnetops-sim run S1-interface-down --fix known --hold 30
```
Link kırmızıya döner, alarmlar ve yol sapmaları görünür, düzeltmeden sonra her şey yeşile döner; zaman çizelgesi her
adımı süresiyle gösterir. Deney partisi çalışıyorsa (`tmux ls`'te `ano-exp*`) simülasyon kilidi bekler.
