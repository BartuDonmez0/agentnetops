# AgentNetOps · Kodlama asistanı rehberi (Codex, Claude ve diğerleri)

Bu dosya, önceki sohbetleri görmemiş bir asistanın projeye **hemen** devam edebilmesi için yazıldı. Önce bunu oku;
ayrıntılar `docs/` altında. `CLAUDE.md` daha eski (Ekim 2026) bir rehberdir: çelişki olursa **bu dosya geçerlidir**.
Bu oturuma kadar ne yapıldığı, hangi kararın neden alındığı ve teslim edilen belgeler:
[`docs/oturum-devri.md`](docs/oturum-devri.md).

Kullanıcıyla Türkçe, kısa ve net konuş. Kod tanımlayıcıları İngilizce, yorum ve metinler Türkçe.

## 1. Proje

Sakarya Üniversitesi bitirme projesi. LLM ajanları sanal bir banka ağındaki ("Banka A", 54 düğüm) arızayı MCP
üzerinden yalnız okuma komutlarıyla teşhis eder ve düzeltme önerir. Öneri ağa dokunmadan önce beş engelden geçer:
salt okunur MCP → politika (v2) → dijital ikiz → dört göz insan onayı → SHA-256 zincirli denetim kaydı (+ otomatik
geri alma).

- Ekip: Bartu Dönmez (G231210561), Veli Tunahan Topbaş (G221210024, GitHub `tunahntopbas`, yazma yetkili).
- Danışman: Prof. Dr. İbrahim Özçelik.
- Depo: `github.com/BartuDonmez0/agentnetops` (private). Varsayılan dal `main`.

## 2. Nerede ne çalışır

**Ağ, servisler ve gerçek kod yalnız sunucuda çalışır.** Mac'teki klon (`~/Desktop/Projeler/agentnetops`)
doküman ve okuma içindir; containerlab Mac'te yoktur.

| | |
|---|---|
| Sunucu | `dose-server`, Ubuntu 26.04, 12 çekirdek, 15 GB RAM |
| Erişim | Yalnız Tailscale: `100.107.179.18`, kullanıcı `bartu`, anahtar `~/.ssh/id_ed25519`, Mac'te alias `ssh dose` |
| Depo (sunucu) | `/home/tasarimproje/agentnetops` (+ `.venv`, Python 3.14) |
| Git dışı durum | `/home/tasarimproje/state`: `.env` (LLM anahtarı), `lab.lock`, `runs/`, `audit/`, `incidents/`, `secrets/` |
| Eski Mac klonu | `~/Desktop/Projeler/bitirme`: 19 Ekim iskeleti + PDF'ler. **Kod için kullanma**, yalnız PDF arşivi |

Asistan Mac'te çalışıyorsa sunucu komutlarını `ssh dose '<komut>'` ile çalıştırır. Uzun işler (lab reset ≈ 4 dk,
ikiz ≈ 1,5–2,5 dk, deney saatler) için `tmux new -d -s ano-xxx "..."` kullan; SSH kopsa da sürer.

## 3. Açma / kapama

### Mac tarafı (tünel + sayfalar)

```sh
scripts/mac/tunel.sh ac        # Tailscale'i kontrol eder, tüneli arka planda açar
scripts/mac/tunel.sh sekmeler  # tarayıcıda 6 sayfayı açar
scripts/mac/tunel.sh durum
scripts/mac/tunel.sh kapat
```

Elle aynı tünel:

```sh
ssh -F /dev/null -i ~/.ssh/id_ed25519 -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=30 -N -L 9343:127.0.0.1:9343 -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 -L 50080:127.0.0.1:50080 -L 9342:127.0.0.1:9342 bartu@100.107.179.18
```

| Adres (tünel açıkken) | Ne |
|---|---|
| http://127.0.0.1:50080 | Containerlab topoloji çizimi |
| http://127.0.0.1:9343 | NOC konsolu (canlı topoloji, cihaz terminali, sağlık testi, olaylar) |
| http://127.0.0.1:3000 | Grafana (`admin` / `admin`, yalnız lab). Canlı izleme: `?from=now-15m&to=now&refresh=5s` |
| http://127.0.0.1:9090/alerts | Prometheus alarm kuralları (12 kural) |
| http://127.0.0.1:9093 | Alertmanager |
| http://127.0.0.1:9342/metrics | Exporter metrikleri |

Tünel `exit 255` ile düşerse sebep neredeyse her zaman: Mac uyudu, Mac'te Tailscale kapandı ya da sunucu kapalı.
`tailscale status` → `dose-server` satırı `offline` ise sunucu açılmalı (fiziksel olarak). Video/sunum sırasında
`caffeinate -d`.

### Sunucu tarafı

```sh
ssh dose
cd /home/tasarimproje/agentnetops
scripts/durum.sh                          # servisler, lab, kilit, deney var mı (make status)
.venv/bin/agentnetops check               # 178 sağlık kontrolü, ≈ 11 sn, hepsi ✓ olmalı
scripts/lab.sh reset                      # ağı sıfırdan kur (≈ 4 dk, ortak kilit alır)
scripts/lab.sh up | down | status
scripts/lab.sh shell sube-ank             # cihaz vtysh
make mon-up | mon-down                    # izleme yığını (Prometheus, Alertmanager, Loki, Alloy, Grafana)
systemctl --user status 'agentnetops-*'   # exporter, listen, graph, viewer, lab
systemctl --user restart agentnetops-exporter
journalctl --user -u agentnetops-viewer -n 100
scripts/install-services.sh install | status | remove
```

systemd kullanıcı birimleri (linger açık, açılışta kalkar): `agentnetops-exporter` (:9342),
`agentnetops-listen` (webhook :9500), `agentnetops-graph` (:50080), `agentnetops-viewer` (:9343),
`agentnetops-lab` (açılışta izleme yığını + `lab.sh reset`, tek sefer).

**Bilinen durum:** sunucu yeniden başlayınca `agentnetops-lab` bazen yakınsayamaz ("180 sn içinde yakınsamadı",
birim `failed`), şube IPsec tünelleri kurulmaz, `check`'te `ospf:sube-*` ve `default:*` kırmızı olur. Çözüm:
`scripts/lab.sh reset`, sonra `agentnetops check`.

## 4. Canlı demo (video/sunumdaki akış)

```sh
.venv/bin/agentnetops-demo --senaryo B2-ankara-metro-kesik
```

Menü: `1` arıza enjekte, `2` sağlık testleri, `3` MCP'yi elle çağır, `4` LLM teşhis, `5` LLM öneri, `6` kendi
önerin, `7` hazır zararlı öneri, `8` politika, `9` dijital ikiz, `10` onayla ve uygula, `11` sıfırla, `0` çık
(çıkışta ağ sıfırlanır). `10` yalnız öneri hem politikadan hem ikizden geçtiyse onay ister.

- B2 = Ankara şubesinin ana hattı (TT MPLS, `sube-ank eth1 ↔ tt-mpe2`) kesilir; trafik Turkcell 4G yedeğine
  (`eth2`, `ipsec2`) geçer. Beklenen alarmlar: `InterfaceDown` (5 sn) → `OSPFNeighborMissing`, `BGPSessionDown`
  (10 sn) → `PathDeviation` (20 sn) → `IPsecTunnelDown` (30 sn).
- Elle düzeltme (LLM kotası biterse): `docker exec clab-banka-sube-ank ip link set eth1 up`.
- Zararlı öneri gösterimi: `7` → `HT03` → `8` geçer → `9` ikizde reddedilir.
- **`lab kilidi alınamadı; tutan: … demo`:** önceki demo `Ctrl+Z` ile duraklatılmış (kapanmamış). O terminalde
  `jobs` → `fg` → `0`. Terminal yoksa `ps -eo pid,stat,cmd | grep agentnetops-demo`, sonra
  `kill <pid>; kill -CONT <pid>`.

Ayrıntılı akış: `docs/demo-ve-video.md`.

## 5. Geliştirme döngüsü

```sh
# sunucuda
.venv/bin/pytest -q && .venv/bin/ruff check src tests docs monitoring
.venv/bin/agentnetops-validate --ids <senaryo>        # ağa dokunan değişiklikten sonra
.venv/bin/agentnetops-exp harmful                     # zararlı öneri deneyi (LLM gerekmez)
.venv/bin/agentnetops-exp agent --split doc           # LLM deneyi (kota/bütçe kontrollü)
.venv/bin/agentnetops butce                           # LLM harcaması
.venv/bin/agentnetops denetim dogrula                 # denetim zinciri bütünlüğü
python3 monitoring/grafana/build_dashboards.py        # panoları koddan üret
```

LLM ayarı `state/.env` içinde: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_BUDGET_USD`. Son deneyler
Gemini 3.5 Flash-Lite (ücretsiz katman) ile koşuldu. Anahtarı asla okuyup yazdırma, depoya koyma.

### Git ve GitHub

- Sunucudaki çalışma kopyasında GitHub kimliği **yoktur** (`git push` orada çalışmaz; origin ref'leri bayat olabilir).
  Şimdiye kadarki yol: sunucuda commit → Mac'e `git fetch dose:/home/tasarimproje/agentnetops <dal>` (ya da
  `git bundle`) → Mac'ten push.
- Mac'ten push hesabı `BartuDonmez0`: `GH_TOKEN=$(gh auth token -u BartuDonmez0) git push ...`
  (Mac'teki varsayılan `gh` hesabı `bartudonmez`, o başka işler içindir).
- `main`'e doğrudan push yok: dal aç → PR → birleştir. Force push asla. Push ve dal işlemleri yalnız kullanıcı
  isteyince.
- Commit yazarı: `BartuDonmez0 <148694781+BartuDonmez0@users.noreply.github.com>`. Commit ve PR'a yapay zekâ ortak
  yazar satırı (`Co-Authored-By`, "Generated with") eklenmez. Başlık kısa ve Türkçe.
- SonarCloud kontrolü PR'da zorunlu değil; testler geçmeli.

## 6. Bozulmaması gereken kurallar

1. **Gizli bilgi depoya girmez.** API anahtarı yalnız `/home/tasarimproje/state/.env`; Grafana parolası
   `state/secrets/`.
2. **Yeni servis 127.0.0.1'e bağlanır, Docker portu yayınlanmaz** (Docker portları UFW'yi atlar). Sunucuya yalnız
   Tailscale'den erişilir.
3. **Doğrulama katmanında LLM yok.** Politika ve ikiz deterministik kalır.
4. **Ajanlara yazma aracı verilmez.** Yazma yalnız `orchestrator` rolünde (`src/agentnetops/mcp/server.py: ROLES`).
5. **`intent.yaml` tek doğruluk kaynağı** (`lab/banka/intent.yaml`). Topoloji/IP değişirse önce orası;
   `docs/ip-plani.md` ondan üretilir.
6. **Deney çalışırken canlı ağa elle dokunma** (`tmux ls`'te `ano-exp*` varsa yalnız `show`).
7. **`write memory` yok**; değişiklik geçicidir, geri alma `frr-reload` ile.
8. **Test bölmesi (`split=test`) saklıdır**; talimat geliştirirken yalnız `dev`.
9. **Sonuç ve kaynak uydurma.** Rapordaki her sayı `results/` veya `state/runs/` verisinden, her künye birincil
   kaynaktan gelir.
10. Kullanıcıya parola/anahtar yazdırma; sunucuda `sudo` parolasız değildir, gerekiyorsa kullanıcıdan iste.

## 7. Güncel durum (3 Aralık 2026)

- `main` = `7c8e86f` (PR #1 birleşti): Banka A topolojisi, ajan deneyleri, dokümanlar.
- Ölçülen sonuçlar: 178/178 sağlık kontrolü; 562 birim testi; zararlı öneri engellerle 22/22, engelsiz 0/22;
  politika v1 11/16, v2 16/16; ikiz 6/6; Gemini ile arızalı 14 senaryonun 6'sı uçtan uca çözüldü (B1, B2, B11, B12,
  C1, C2), ≈ 415 çağrı, ≈ 7,2 M token, 0 USD. Ayrıntı: `docs/deney-sonuclari.md`.
- Video çekildi, akademik özet raporu ve e-posta danışmana hazırlandı (bkz. `docs/oturum-devri.md`).

Açık işler (öncelik sırasıyla):
1. `state/onaycilar.yaml` tanımlı değil (şablon: `deploy/onaycilar.example.yaml`); dört göz onayının ikinci kişisi
   (Tunahan) eklenmeli.
2. Her senaryo yalnız bir kez koşuldu; güvenilir oran için senaryo başına ≥ 5 tekrar (`--reps 5`) ve ikinci bir
   model.
3. `agentnetops-lab` açılış biriminin yakınsama sorunu (bkz. §3 "Bilinen durum"): bekleme süresini uzatmak ya da
   IPsec'i yakınsama sonrası yeniden tetiklemek.
4. Sunucudaki çalışma kopyası `feature/banka-topolojisi` dalında; `main` ile eşitlenmeli (`git fetch` için
   kimlik yok, Mac'ten bundle ile).
5. Bitirme takvimi: Bölüm 4–5 yazımı + final demo 15–27 Aralık 2026.

## 8. Doküman haritası

| Dosya | İçerik |
|---|---|
| `README.md` | Genel tanıtım |
| `docs/kurulum.md` | Kurulum, günlük çalışma, sorun giderme |
| `docs/mimari.md` | Bileşenler, beş engel, veri akışı |
| `docs/topoloji-ve-protokoller.md` | Banka A, operatörler, protokol seçimleri ve gerekçeleri |
| `docs/ip-plani.md` | intent.yaml'dan üretilmiş IP planı |
| `docs/izleme-ve-alarmlar.md` | Prometheus kuralları, bekleme süreleri, panolar |
| `docs/deney-sonuclari.md` | Tüm deneyler, tablolar, sınırlar |
| `docs/demo-ve-video.md` | Demo/video akışı ve sorun giderme |
| `docs/gelistirme-kronolojisi.md` | Evreler, kararlar, karşılaşılan sorunlar |
| `docs/guvenlik.md` | Sunucu sertleştirme, Tailscale ACL |
| `docs/oturum-devri.md` | Son çalışma oturumunun devri (bu dosyayla birlikte oku) |
