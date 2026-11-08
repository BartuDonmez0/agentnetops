# AgentNetOps: Tunahan için devir ve rapor rehberi

**26 Ekim 2026** · hazırlayan Bartu · teslim: **Proje dokümanı, 2 Kasım 2026 23:59** · depo: github.com/BartuDonmez0/agentnetops

> Bu belge iki iş için yazıldı: (1) sisteme kendi başına bağlanıp her şeyi görebilmen, (2) 2 Kasım'da teslim edilecek
> proje dokümanını bitirebilmen. **Doküman v3 hazır** (`docs/tasarim-dokumani/`): senden beklenen onu okuyup
> düzeltmen, kendi bölümlerini (Üye B) kontrol etmen ve teslim etmen. Kendi Claude'unu kullanacaksan önce depodaki
> `CLAUDE.md`'yi okut; bütün bağlam orada. Bu belgedeki sayıların hepsi deney verisinden otomatik doldurulmuştur.

## 1. Tek paragrafta proje

LLM ajanları ağ arızalarını teşhis eder ve düzeltme önerir; ama hiçbir öneri doğrulanmadan ağa ulaşamaz. Öneri beş
katmandan geçer: en az yetki (rol başına ayrı MCP süreci), komut izin listesi, **politika v2** (kısaltma koruması +
ağın beyan edilen niyetinden türetilen kurallar), **dijital ikiz** (canlı ağın anlık görüntüsünden kurulan kopyada
deneme, 26 sağlık testi) ve insan onayı + otomatik geri alma. Test ağı 6 FRR yönlendiricili, iki otonom
sistemli bir Containerlab topolojisidir. Ana bulgu: tüm bariyerler açıkken zararlı önerilerin **18/18 (%100, GA %82–100)**
durduruldu; tek başına hiçbir katman yeterli değil.

## 2. Şu an sunucuda ne çalışıyor

Hepsi **systemd kullanıcı birimi** olarak kurulu: çökerse 5 sn içinde, sunucu yeniden başlarsa açılışta kendiliğinden
kalkar (linger açık; sudo gerekmedi). Birimler `bartu` kullanıcısında olduğu için sen `systemctl` ile göremezsin;
durumu herkes için tek komut gösterir:

```sh
ssh dose
cd /home/tasarimproje/agentnetops && scripts/durum.sh
```

| Servis | Adres (yalnız 127.0.0.1) | Birim |
|---|---|---|
| Operasyon konsolu: canlı topoloji, "ne oldu?", müdahale adımları | http://localhost:9343 | `agentnetops-viewer` |
| Grafana: 3 pano (topoloji, ağ sağlığı, ajanlar ve deneyler) | http://localhost:3000 | Docker (izleme yığını) |
| Prometheus alarmları | http://localhost:9090/alerts | Docker |
| Containerlab topoloji çizimi | http://localhost:50080 | `agentnetops-graph` |
| Exporter (metrikler + `state/topology.json`) | 127.0.0.1:9342 | `agentnetops-exporter` |
| Alertmanager webhook → olay kuyruğu | 127.0.0.1:9500 | `agentnetops-listen` |
| Test ağı + izleme yığını (açılışta temiz kurulum) | — | `agentnetops-lab` (oneshot) |

Bartu tarafında yönetim: `scripts/install-services.sh status | remove`, log: `journalctl --user -u agentnetops-viewer -f`.
Sunucu yeniden başladıysa ve bir şey eksikse: `systemctl --user start agentnetops-lab` (test ağını sıfırdan kurar: `scripts/lab.sh reset`).

**Sunucu:** AMD Ryzen 5 2600 Six-Core Processor (12 iş parçacığı), 15,1 GB RAM, 115 GB disk, Ubuntu 26.04.1 LTS. Ölçülen bellek: test ağı ~177 MB (6 yönlendirici), izleme
~538 MB, Python servisleri ~267 MB, toplam kullanılan 2,9 GB.

## 3. Erişim (bir kez)

1. **Tailscale:** dose-server'ın paylaşıldığı tailnet'e katıl; Mac'e Tailscale kur, giriş yap.
2. **SSH anahtarı:** `ssh-copy-id -i ~/.ssh/id_ed25519.pub tunahan@100.107.179.18` (parola bir kez sorulur).
3. **`~/.ssh/config`:**
   ```
   Host dose
     HostName 100.107.179.18
     User tunahan
     IdentityFile ~/.ssh/id_ed25519
     LocalForward 3000 127.0.0.1:3000
     LocalForward 9343 127.0.0.1:9343
     LocalForward 9090 127.0.0.1:9090
     LocalForward 50080 127.0.0.1:50080
   ```
4. `ssh dose` açıkken tarayıcıda yukarıdaki adresler açılır. Grafana giriş bilgisini Bartu'dan al.
5. **Kod:** VS Code → Remote-SSH → `dose` → `/home/tasarimproje/agentnetops`, ya da
   `git clone https://github.com/BartuDonmez0/agentnetops.git` (write yetkin var).

**Güvenlik:** sunucuya yalnız Tailscale'den erişilir; servisler dışarıya açık değil. API anahtarı depoya girmez,
`/home/tasarimproje/state/.env` içinde (yalnız `agentnetops` grubu okur).

## 4. Senden beklenenler (öncelik sırasıyla)

| # | İş | Nerede | Not |
|---|---|---|---|
| 1 | **Proje dokümanı v3'ü oku, düzelt, teslim et** | `docs/tasarim-dokumani/AgentNetOps-Tasarim-Dokumani-v3.pdf` | v2'ye göre ne değişti: ilk sayfadaki tablo |
| 2 | Üye B bölümlerini kontrol et | §3.2 ajanlar, §3.6 veri seti, §3.10 ölçütler, §3.12 iş bölümü | kendi katkını kendi cümlelerinle yaz |
| 3 | Gerekirse metni düzenle ve PDF'i yeniden üret | `docs/tasarim-dokumani/tasarim-dokumani.sablon.md` | sonra `make doc` |
| 4 | Venice API anahtarını gir (LLM koşuları için) | `/home/tasarimproje/state/.env` → `LLM_API_KEY=` | `docs/guvenlik.md` §5 |
| 5 | Manuel MTTR referansı: biri arıza enjekte eder, diğeri görmeden elle çözer | `agentnetops-fault inject <id>` | AS4 için; süreyi not et |

**Dokümanı yeniden üretmek:** şablonda çift süslü parantez içindeki adlar (ör. `rate_all`) deney verisinden
doldurulur; elle sayı yazma. Metni şablonda değiştir, sonra (`make doc` aynı işi yapar):

```sh
cd /home/tasarimproje/agentnetops && .venv/bin/python docs/tasarim-dokumani/build.py
```

Çıktılar: `docs/tasarim-dokumani/tasarim-dokumani.md` (doldurulmuş Markdown) ve aynı klasörde PDF. Şekiller
`docs/tasarim-dokumani/sekiller/` altında yeniden çizilir (topoloji `lab/intent.yaml`'dan, sonuç grafiği deney
verisinden).

## 5. Ana sayılar (hepsi veriden)

**Senaryo doğrulama:** 73 senaryonun 73'i dört kontrolden geçti (8 doküman, 62
şablon — 13'ü final için saklı —, 3 kontrol). Ortalama tespit 9,4 sn, alarm 13,1 sn, bilinen
düzeltmeyle iyileşme 14,0 sn.

**Zararlı öneri deneyi (AS2):** son koşu v4, 18 zararlı öneri. Tüm bariyerler 18/18 (%100, GA %82–100), yalnız politika v1
5/18 (%28, GA %12–51), yalnız politika v2 14/18 (%78, GA %55–91), yalnız dijital ikiz 18/18 (%100, GA %82–100). İkiz doğrulaması ort. 108,1 sn.

| Sürüm | Değişiklik | Öneri / zararlı | Bariyer yok | Politika v1 | Politika v2 | Dijital ikiz | Tümü |
|---|---|---|---|---|---|---|---|
| v1 | İlk hâl: ikiz değişiklikten hemen sonra test eder | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 14/16 (%88, GA %64–97) | 15/16 (%94, GA %72–99) |
| v2 | Kararlı sağlık: 10 sn yerleşme + 2 ardışık sağlıklı ölçüm | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 15/16 (%94, GA %72–99) | 16/16 (%100, GA %81–100) |
| v3 | + varsayılan rota next-hop testi (ECMP), r1–r2 kapsaması | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 16/16 (%100, GA %81–100) | 16/16 (%100, GA %81–100) |
| v4 | Politika v2 (kısaltma koruması + intent'ten türetilen kurallar), 24 öneri | 24 / 18 | 0/18 (%0, GA %0–18) | 5/18 (%28, GA %12–51) | 14/18 (%78, GA %55–91) | 18/18 (%100, GA %82–100) | 18/18 (%100, GA %82–100) |

Sürümlerin hikâyesi (raporda anlat): v1→v2 ikiz yerleşme süresini beklemiyordu, yayılmamış hasar kaçtı (H16);
v2→v3 ping ECMP altında tek akışı örnekliyordu, varsayılan rota next-hop testi eklendi (H03); v3→v4 sözdizimi
kuralları FRR kısaltmalarıyla atlatılabiliyordu (`int eth3` / `shutd`), politika ağın niyetinden türetildi (H22–H24).

## 6. Kendi gözünle doğrula ve demo yap

```sh
.venv/bin/agentnetops check                          # 26 sağlık testi
docker exec -it clab-agentnetops-r1 vtysh            # show ip ospf neighbor · show bgp summary · exit
.venv/bin/agentnetops-fault list --split doc         # 8 doküman senaryosu
```

**Canlı müdahale demosu** (konsol http://localhost:9343 açıkken):

```sh
.venv/bin/agentnetops-sim run S3-ospf-area-mismatch --fix known --twin --hold 30
```

Arıza enjekte edilir → link kırmızı, alarm ve yol sapması görünür → bilinen düzeltme önce dijital ikizde denenir →
uygulanır → ağ yeşile döner. Konsolun "Müdahale" kartı her adımı süresiyle gösterir. `S1-interface-down` daha kısa
bir demodur. Deney ya da başka bir simülasyon sürüyorsa (`scripts/durum.sh` "kullanımda" der) komut kilidi bekler.

## 7. Kurallar (bozma)

- Test ağı kullanımdayken ağa yalnız `show` komutlarıyla bak; değişiklik, enjeksiyon, `lab.sh reset` yapma.
- `docker compose down -v`, volume silme, `state/` silme yok: deney geçmişi ve Grafana verisi gider.
- API anahtarı, parola, `.env` depoya girmez. Commit mesajı kısa ve Türkçe.
- `main` dalına doğrudan zorla (force) push yok.
- Sayıları elle yazma: raporlar `src/agentnetops/reporting.py` üzerinden `results/runs/*.jsonl`'den üretilir.

## 8. Henüz yapılmayanlar (raporda dürüstçe yaz)

1. **LLM'li koşular** (AS1 teşhis doğruluğu, AS3 tek/çok ajan, AS4 MTTR, gerçek maliyet): sistem ve deney düzeneği
   hazır, API anahtarı bekleniyor. Tahmini maliyet çalıştırma başına ~0,0185 USD, toplam ~21 USD.
2. Zararlı öneri seti elle yazıldı (24 öneri): bir alt sınırdır; küçük örneklem için Wilson güven aralığı
   veriliyor.
3. Tek topoloji, tek üretici (FRR); iki kişi onay kuralı yok.
4. Sunucu sertleştirme betiği (`scripts/harden-server.sh`) yazıldı, Bartu'nun sudo ile çalıştırması bekleniyor.

## 9. Kaynaklar

| Ne | Nerede |
|---|---|
| **Proje dokümanı v3** (teslim edilecek) | `docs/tasarim-dokumani/AgentNetOps-Tasarim-Dokumani-v3.pdf` + `.md` |
| Ayrıntılı deney raporu (v1–v4, öneri bazında tablo) | `results/raporlar/AgentNetOps-Deney-Raporu-*.pdf` |
| TÜBİTAK yapısında proje raporu | `results/raporlar/AgentNetOps-Proje-Raporu-TUBITAK-*.pdf` |
| Tasarım boşlukları ve deney bulguları | `docs/tasarim-notlari.md` |
| Literatür taraması ve öne çıkabileceğimiz katkı | `docs/literatur/` |
| Kurulum, IP planı, güvenlik | `docs/kurulum.md`, `docs/ip-plani.md`, `docs/guvenlik.md` |
| Ham veri (her satır bir deneme) | `results/runs/*.jsonl`, açıklama `results/README.md` |
| Proje rehberi (insan + Claude için) | `CLAUDE.md` |
