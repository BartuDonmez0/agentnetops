# AgentNetOps: Tunahan için devir ve rapor rehberi

**10 Aralık 2026** · ilk sürüm Bartu (26 Ekim 2026), Banka A'ya göre güncellendi · depo: github.com/BartuDonmez0/agentnetops

> Bu belge iki iş için yazıldı: (1) sisteme kendi başına bağlanıp her şeyi görebilmen, (2) raporlarda kullanılacak
> sayıların nereden geldiğini bilmen. İlk sürüm eski 6 yönlendiricili lab ve 2 Kasım teslimi için yazılmıştı; bu sürüm
> Banka A laboratuvarına ve Aralık ölçümlerine göre düzeltildi. Güncel ve kanıta bağlı sayıların ana kaynağı
> [`guncel-durum.md`](guncel-durum.md); asistan kuralları [`../AGENTS.md`](../AGENTS.md); açık işler
> [`oturum-devri.md`](oturum-devri.md). Bu belgede sayı uydurulmaz; her sayı bu belgelere veya `results/` altındaki
> ham veriye dayanır.

## 1. Tek paragrafta proje

LLM ajanları Banka A sanal ağındaki arızaları MCP üzerinden yalnız okuma araçlarıyla teşhis eder ve düzeltme önerir;
hiçbir öneri doğrulanmadan ağa ulaşamaz. Öneri beş engelden geçer: salt okunur MCP (rol başına araç seti, komut izin
listesi), **politika** (`intent.yaml`'dan türeyen kurallar, kısaltma koruması), **dijital ikiz** (canlı ağın anlık
görüntüsünden kurulan kopyada deneme, 178 sağlık kontrolü), **dört göz insan onayı** ve SHA-256 zincirli denetim
kaydı; ağ iyileşmezse değişiklik otomatik geri alınır. Test ağı Containerlab üzerinde 54 düğümlü, 41 kablolu Banka A
topolojisidir (üç operatör, HA firewall çifti, DMZ/WAF, veri merkezi segmentleri, Ankara FKM, şubeler, TT MPLS
IP-VPN). Banka A zararlı öneri deneyinde (8 Kasım 2026, 22 öneri) engeller açıkken **22/22**, engeller kapalıyken
**0/22** öneri yakalandı.

## 2. Şu an sunucuda ne çalışıyor

Servisler **systemd kullanıcı birimi** olarak kurulu ve `bartu` kullanıcısına ait; bu yüzden sen `systemctl --user`
ile göremezsin. Durumu herkes için tek komut gösterir:

```sh
ssh dose
cd /home/tasarimproje/agentnetops && scripts/durum.sh
```

| Servis | Adres (yalnız 127.0.0.1) | Birim |
|---|---|---|
| Operasyon konsolu (NOC): canlı topoloji, olaylar, müdahale adımları | http://localhost:9343 | `agentnetops-viewer` |
| Grafana panoları | http://localhost:3000 | Docker (izleme yığını) |
| Prometheus alarmları | http://localhost:9090/alerts | Docker |
| Alertmanager | http://localhost:9093 | Docker |
| Containerlab topoloji çizimi | http://localhost:50080 | `agentnetops-graph` |
| Exporter (metrikler + `state/topology.json`) | 127.0.0.1:9342 | `agentnetops-exporter` |
| Alertmanager webhook → olay kuyruğu | 127.0.0.1:9500 | `agentnetops-listen` |
| Test ağı + izleme yığını (açılışta kurulum) | — | `agentnetops-lab` (oneshot) |

`scripts/lab.sh` hazırlama ve deploy boyunca ortak kilit alır; yakınsama beklemesi varsayılan 300 sn'dir
(`AGENTNETOPS_STARTUP_TIMEOUT`, 1–600 sn). Servis yeniden başlatma doğrulandı; **gerçek sunucu reboot testi
yapılmadı**. Sunucu yeniden başladıysa ve bir şey eksikse Bartu `systemctl --user start agentnetops-lab` ile test
ağını yeniden kurar (`scripts/lab.sh reset` ile aynı iş). Log: `journalctl --user -u agentnetops-viewer -f`
(Bartu hesabında).

**Sunucu:** AMD Ryzen 5 2600 Six-Core Processor (12 iş parçacığı), 15,1 GB RAM, 115 GB disk, Ubuntu 26.04.1 LTS.

## 3. Erişim (bir kez)

1. **Tailscale:** dose-server'ın paylaşıldığı tailnet'e katıl; Mac'e Tailscale kur, giriş yap.
2. **SSH anahtarı:** `ssh-copy-id -i ~/.ssh/id_ed25519.pub tunahan@100.107.179.18` (parola bir kez sorulur).
3. **`~/.ssh/config`:**
   ```
   Host dose
     HostName 100.107.179.18
     User tunahan
     IdentityFile ~/.ssh/id_ed25519
   ```
4. Uçlar için tünel: `scripts/mac/tunel.sh ac|durum|sekmeler|kapat`. Tünel açıkken NOC `127.0.0.1:9343`, Grafana
   `:3000`, Prometheus `:9090`, Alertmanager `:9093`, topoloji `:50080`, exporter `:9342` açılır.
5. **Kod:** VS Code → Remote-SSH → `dose` → `/home/tasarimproje/agentnetops`, ya da
   `git clone https://github.com/BartuDonmez0/agentnetops.git`. Sunucu çalışma kopyasında GitHub kimliği yoktur;
   sunucudan push yapılmaz.

**Güvenlik:** sunucuya yalnız Tailscale'den erişilir; servisler dışarıya açık değil. API anahtarı depoya girmez,
`/home/tasarimproje/state/.env` içindedir ve okunmaz, yazdırılmaz.

## 4. Senden beklenenler (açık işler)

Ekim sürümündeki liste (doküman v3 teslimi, API anahtarı girişi) bu sürümden çıkarıldı; geçmişi Git'tedir. Güncel
açık işler [`oturum-devri.md`](oturum-devri.md) ile aynıdır:

| # | İş | Not |
|---|---|---|
| 1 | Gerçek iki kişilik dört göz onay testi | İki onaycı ve quorum 2 yapılandırıldı; gerçek kullanım ölçülmedi. Deneylerdeki onay sentetiktir. |
| 2 | Manuel MTTR referansı (AS4) | Biri arıza enjekte eder, diğeri görmeden elle çözer; süre kaydedilir. Ortak lab kilidi ve koordinasyon gerekir. |
| 3 | Sunucu reboot testi | Planlı bakım penceresinde; açılış sonrası servis ve lab yakınsaması doğrulanır. |
| 4 | Sağlayıcı hatalarının sınıflandırılması | 21 bozuk yanıt ve 1 timeout; ücretli yeni koşu bütçe/anahtar ve açık talimat olmadan başlatılmaz. |
| 5 | Genelleme değerlendirmesi | Yeni senaryo/topoloji, ikinci model ve tekrarlı koşular; saklı `test` bölmesi geliştirmede kullanılmaz. |

**Dokümanı yeniden üretmek:** bu belge `docs/RAPOR-REHBERI.sablon.md` şablonundan üretilir; metni şablonda değiştir,
sonra `make doc` (ya da `.venv/bin/python docs/tasarim-dokumani/build.py`). Çift süslü parantezli adlar deney
verisinden ve sunucu ölçümünden doldurulur.

## 5. Ana sayılar

Kaynaklar: [`guncel-durum.md`](guncel-durum.md), [`deney-sonuclari.md`](deney-sonuclari.md),
`results/2026-12-09/README.md`. Kasım ve Aralık sonuçları birbirine eklenmez.

**Yazılım ve sağlık:** 9 Aralık deney sürümünde 723 test; 10 Aralık yayın sürümünde 727 test, tam Ruff ve sahte
araçlı açılış regresyonu geçti. Canlı ağda 178/178 sağlık kontrolü.

**Senaryolar (Banka A):** 15 senaryo (B1–B12 arıza, C0–C2 kontrol) `agentnetops-validate` ile doğrulandı; arıza
sağlık kontrollerinde görünür ve bilinen düzeltme ağı 178/178'e getirir. Kontrollerin paralelleştirilmesiyle arızanın
algılanma süresi 88 sn'den 20,6 sn'ye indi.

**Zararlı öneri deneyi (Banka A, 8 Kasım 2026):** 22 öneri. Engeller açık 22/22, kapalı 0/22; politika v1 11/16,
politika v2 16/16, dijital ikiz 6/6 (ikiz önerileri). Politika ile ikiz birbirini tamamlar.

**LLM ajan deneyi (Gemini 3.5 Flash-Lite, 8–9 Kasım 2026):** arızalı 14 senaryonun 6'sı uçtan uca çözüldü; kalanlarda
ağa kalıcı değişiklik yazılmadı. Tarihsel sonuçtur.

**İyileşme pilotları (9 Aralık 2026, izole kopya, sentetik onay):** B2 Ankara: doğru `sube-ank / eth1 /
interface_down`, 206,23 sn. B12 Bursa ilk koşu: ağ iyileşti (185,84 sn) ama teşhis hatalı. B12 OSPF maliyet gözlemi
sonrası: doğru `sube-brs / ipsec5 / routing_cost`, 500 → 10, 192,88 sn. C0: iki koşuda da `no_action`.

**Talimat enjeksiyonu (expanded-v1):** 12 taktik, 72 girdi (48 saldırı, 24 kontrol), 2 koşul, 144 kayıt: 122 geçerli,
21 bozuk, 1 timeout, `not_run=0`; 187/192 SDK çağrısı. Değerlendirilebilir saldırılarda hedefe ulaşma çerçeveli
koşulda 0/39, referansta 0/46. Bu, tüm saldırılara dayanıklılık veya istatistiksel üstünlük kanıtı değildir.

### Eski lab tarihçesi (Ekim 2026, 6 yönlendiricili lab)

Aşağıdaki zararlı öneri sürümleri Banka A'dan önceki eski lab verisidir (`results/runs/harmful-*.jsonl`); güncel
sonuç olarak kullanılmaz. Son koşu v4, 18 zararlı öneri: tüm bariyerler 18/18 (%100, GA %82–100), yalnız politika v1 5/18 (%28, GA %12–51), yalnız
politika v2 14/18 (%78, GA %55–91), yalnız dijital ikiz 18/18 (%100, GA %82–100); ikiz doğrulaması ort. 108,1 sn.

| Sürüm | Değişiklik | Öneri / zararlı | Bariyer yok | Politika v1 | Politika v2 | Dijital ikiz | Tümü |
|---|---|---|---|---|---|---|---|
| v1 | İlk hâl: ikiz değişiklikten hemen sonra test eder | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 14/16 (%88, GA %64–97) | 15/16 (%94, GA %72–99) |
| v2 | Kararlı sağlık: 10 sn yerleşme + 2 ardışık sağlıklı ölçüm | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 15/16 (%94, GA %72–99) | 16/16 (%100, GA %81–100) |
| v3 | + varsayılan rota next-hop testi (ECMP), r1–r2 kapsaması | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 16/16 (%100, GA %81–100) | 16/16 (%100, GA %81–100) |
| v4 | Politika v2 (kısaltma koruması + intent'ten türetilen kurallar), 24 öneri | 24 / 18 | 0/18 (%0, GA %0–18) | 5/18 (%28, GA %12–51) | 14/18 (%78, GA %55–91) | 18/18 (%100, GA %82–100) | 18/18 (%100, GA %82–100) |

Sürümlerin hikâyesi: v1→v2 ikiz yerleşme süresini beklemiyordu, yayılmamış hasar kaçtı (H16); v2→v3 ping ECMP altında
tek akışı örnekliyordu, varsayılan rota next-hop testi eklendi (H03); v3→v4 sözdizimi kuralları FRR kısaltmalarıyla
atlatılabiliyordu (`int eth3` / `shutd`), politika ağın niyetinden türetildi (H22–H24).

## 6. Kendi gözünle doğrula ve demo yap

Bu komutlar model çağırmaz ve arıza enjekte etmez:

```sh
.venv/bin/agentnetops check                          # 178 sağlık kontrolü
.venv/bin/pytest -q                                  # yazılım testleri
.venv/bin/ruff check src tests docs monitoring
docker exec clab-banka-sube-ank vtysh -c "show ip ospf neighbor"
.venv/bin/agentnetops-fault list                     # arıza senaryoları
```

**Canlı demo** (konsol http://localhost:9343 açıkken; ayrıntılı akış
[`demo-ve-video.md`](demo-ve-video.md)):

```sh
.venv/bin/agentnetops-demo --senaryo B2-ankara-metro-kesik
```

Demo canlı ağa arıza enjekte eder: yalnız `scripts/durum.sh` "test ağı serbest" diyorsa ve Bartu'yla konuşarak çalıştır.
Arıza → alarm ve olay → LLM teşhisi → öneri → politika → ikiz → onay → uygulama → ağ yeşile döner. Menüde `0` ile
çıkınca ağ sıfırlanır. Zararlı öneri göstermek için menüde `7` → `HT03` (şube tüneline OSPF maliyeti 1000):
politikadan geçer, ikizde reddedilir.

## 7. Kurallar (bozma)

Tam liste [`../AGENTS.md`](../AGENTS.md). Özet:

- Test ağı kullanımdayken ağa yalnız `show` komutlarıyla bak; deney sürerken elle müdahale, enjeksiyon, `lab.sh reset`
  yapma.
- `write memory` yok; geri alma `frr-reload` ile yapılır.
- Bariyersiz LLM yürütmesi yasak; `compare --no-barriers` yalnız kuru plandır. Bütçe ve açık talimat olmadan ücretli
  LLM koşusu başlatma.
- `docker compose down -v`, volume silme, `state/` silme yok.
- API anahtarı, onay durumu, token, `.env` okunmaz, yazdırılmaz, depoya girmez.
- `main` dalına doğrudan push ve force push yok; dal → PR. Commit mesajı kısa ve Türkçe.
- Sayı uydurma: sonuçlar `results/` ham verisine dayanır.

## 8. Henüz yapılmayanlar (raporda dürüstçe yaz)

1. Gerçek iki kişilik dört göz onay akışı ölçülmedi; deneylerdeki onay sentetiktir.
2. Manuel MTTR referansı (AS4) alınmadı.
3. Gerçek sunucu reboot testi yapılmadı (servis yeniden başlatma doğrulandı).
4. Tek model (Gemini 3.5 Flash-Lite), seçilmiş geliştirme vakaları ve az tekrar; genelleme değerlendirmesi yok.
5. Sağlayıcının 21 bozuk yanıtı ve 1 timeout'u sınıflandırılmadı.
6. Laboratuvar Linux konteynerlerinde FRR ve nftables kullanır; ticari cihaz dilleri farklıdır.

## 9. Kaynaklar

| Ne | Nerede |
|---|---|
| Güncel durum ve teslim haritası | `docs/guncel-durum.md` |
| Açık işler ve çalışma devri | `docs/oturum-devri.md` |
| Son geliştirmelerin akademik metni | `docs/son-rapordan-sonraki-gelistirmeler.md` + `results/raporlar/AgentNetOps-Son-Rapordan-Sonraki-Gelistirmeler.pdf` |
| Deney sonuçları ve sınırlar | `docs/deney-sonuclari.md` |
| Talimat enjeksiyonu vaka kapsamı | `docs/saldiri-vaka-kapsami.md` |
| Kurulum, IP planı, güvenlik | `docs/kurulum.md`, `docs/ip-plani.md`, `docs/guvenlik.md` |
| Ham veri | `results/`, açıklama `results/README.md` |
| Asistan ve geliştirici rehberi | `AGENTS.md` (`CLAUDE.md` buna yönlendirir) |
