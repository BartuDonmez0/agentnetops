# Kurulum, günlük çalışma ve takip

Her şey `dose-server` üzerinde, `/home/tasarimproje` altında çalışır:

| Yol | İçerik |
|---|---|
| `/home/tasarimproje/agentnetops` | Kod (git deposu, `agentnetops` grubu yazabilir) ve `.venv` |
| `/home/tasarimproje/state` | Ortak durum: `.env` (API anahtarı), `lab.lock`, `backups/`, `audit/`, `runs/`, `incidents/`, loglar |

## 1. Mac'ten bağlanma

`~/.ssh/config`:
```
Host dose
  HostName 100.107.179.18      # Tailscale IP
  User bartu                   # Tunahan: tunahan
  IdentityFile ~/.ssh/id_ed25519
  LocalForward 3000 127.0.0.1:3000   # Grafana
  LocalForward 9343 127.0.0.1:9343   # canlı topoloji (Grafana panosu da bunu gömer)
  LocalForward 50080 127.0.0.1:50080 # containerlab çizimi
  LocalForward 9090 127.0.0.1:9090   # Prometheus alarmları
  LocalForward 9093 127.0.0.1:9093   # Alertmanager
  LocalForward 9342 127.0.0.1:9342   # exporter metrikleri
```

- **Kod:** VS Code → Remote-SSH → `dose` → klasör `/home/tasarimproje/agentnetops`.
- **Grafana:** `ssh dose` açıkken tarayıcıda http://localhost:3000 → Dashboards → AgentNetOps.
  İlk girişte `admin` / `admin`, sonra parolayı değiştir. Grafana yalnız sunucunun 127.0.0.1'inde dinler.

## 2. Sunucudaki arka plan servisleri (systemd)

Servisler `bartu` kullanıcısının systemd birimleridir (linger açık: oturum kapalıyken ve açılışta da çalışır,
çökünce 5 sn sonra kalkar). Bir kez kurulur: `make services` (= `scripts/install-services.sh`).

| Birim | Ne |
|---|---|
| `agentnetops-lab` | açılışta bir kez: izleme yığını + test ağı temiz kurulum (`lab.sh reset`) |
| `agentnetops-exporter` | FRR metrik exporter'ı + `state/topology.json` (127.0.0.1:9342) |
| `agentnetops-listen` | Alertmanager webhook alıcısı (127.0.0.1:9500) |
| `agentnetops-viewer` | operasyon konsolu (127.0.0.1:9343) |
| `agentnetops-graph` | containerlab topoloji çizimi (127.0.0.1:50080) |

Durum (herkes): `make status`. Yönetim (bartu): `systemctl --user status|restart agentnetops-<ad>`,
log `journalctl --user -u agentnetops-<ad> -f`, kaldırma `scripts/install-services.sh remove`.
Uzun deney partileri tmux'ta: `tmux new -d -s ano-exp /home/tasarimproje/state/batch.sh`, izleme
`tmux attach -t ano-exp` (çıkmak: Ctrl+B sonra D).
İzleme yığını (Prometheus, Alertmanager, Loki, Alloy, Grafana): `make mon-up`.

## 3. Ağ

```sh
cd /home/tasarimproje/agentnetops
make lab-up           # ortak kilitle (/home/tasarimproje/state/lab.lock); tüm sağlık testleri geçene kadar bekler
make lab-reset        # temiz ağ
agentnetops check     # 178 sağlık kontrolü (paralel, ≈ 11 sn)
docker exec -it clab-banka-sube-ank vtysh    # cihaza bağlan (konteyner adları clab-banka-<cihaz>)
```

## 4. Senaryolar ve deneyler

```sh
agentnetops-fault list [--split doc|dev|test|control]      # B1–B12, C0–C2 ve şablon (T-*) senaryoları
agentnetops-fault inject B2-ankara-metro-kesik               # elle arıza üret
agentnetops-demo --senaryo B2-ankara-metro-kesik             # adım adım demo (bkz. docs/demo-ve-video.md)
agentnetops-validate --split doc,control                     # senaryoların kendisini doğrula (4 kontrol)
agentnetops-exp harmful                                      # zararlı öneri deneyi (LLM gerekmez)
agentnetops-exp agent --split doc --reps 10                  # LLM'li deney (API anahtarı gerekir)
agentnetops-exp summary /home/tasarimproje/state/runs/<dosya>.jsonl
```

LLM için `/home/tasarimproje/state/.env` (OpenAI uyumlu herhangi bir uç nokta; şu an Gemini 3.5 Flash-Lite).
Anahtar yalnız bu dosyada durur, depoya girmez:
```
LLM_API_KEY=...
LLM_BASE_URL=...
LLM_MODEL=...
LLM_BUDGET_USD=...        # isteğe bağlı bütçe sınırı (agentnetops butce)
```

## 5. Nereden ne takip edilir

- **Kod ve değişiklikler:** VS Code Source Control sekmesi, `git log`, GitHub (BartuDonmez0/agentnetops, private).
- **Ağ sağlığı:** Grafana → "AgentNetOps · Ağ sağlığı" (komşuluklar, arayüzler, kayıp, alarmlar, FRR logları).
- **Ajanlar ve deneyler:** Grafana → "AgentNetOps · Ajanlar ve deneyler" (yakalama oranı, yakalayan katman,
  senaryo doğrulama, araç çağrıları). Kaynak: `state/runs/*.jsonl` ve `state/audit/tools.jsonl`.
- **Ham sonuçlar:** `state/runs/*.jsonl` (her satır bir deneme), `state/batch.log`.

## Sorun giderme

- `permission denied` (docker/containerlab): grup üyeliği için SSH oturumunu kapatıp aç.
- Lab kilidi: `cat /home/tasarimproje/state/lab.lock` kimin tuttuğunu gösterir. `Ctrl+Z` ile duraklatılmış bir
  demo kilidi tutmaya devam eder: o terminalde `fg` ve menüde `0`.
- Dashboard boş: `make status` ile exporter'ı, `docker compose -f monitoring/compose.yaml ps` ile yığını kontrol et.

## Kurulumda bulunan ve düzeltilen sorunlar

- Yönlendiricilerde Docker yönetim ağının varsayılan rotası OSPF/BGP varsayılanını eziyordu (trafik kampüs yerine
  yönetim ağına gidiyordu) → açılışta siliniyor.
- Containerlab veth MTU varsayılanı 9500 → MTU senaryosu anlamsızdı; tüm linkler 1500.
- `vtysh.conf` yokken her vtysh çağrısı "processing failure" uyarısı basıyordu → eklendi.
- `show running-config` başlık satırları `frr-reload`'u ve ikizi bozuyordu → temizleniyor.
- `frr-reload` sonunda salt okunur `frr.conf`'a yazamadığı için hata dönüyordu → yalnız bu hata beklenen sayılıyor.
- FRR, arayüz OSPF alanını doğrudan değiştirmeye izin vermiyor (`no ip ospf area` önce) → senaryolar düzeltildi.
- Yönlendirici kaynaklı traceroute sağlayıcı sıçramalarını göremiyordu → web yolları istemciden ölçülüyor.

## Canlı topoloji ve simülasyon (v5)

- **Canlı topoloji:** http://localhost:9343 — cihazlar ve linkler duruma göre renkli (yeşil sağlam, turuncu komşuluk
  yok, kırmızı kapalı), alarmlar, beklenen yoldan sapmalar, varsayılan rota next-hop'ları, erişim testleri ve müdahale
  zaman çizelgesi; 3 sn'de bir yenilenir. Grafana → "AgentNetOps · Canlı topoloji ve yönlendirme" aynı sayfayı gömer
  ve link durumu, rota tabloları, BGP önekleri, OSPF komşulukları ve olay zaman çizelgesini ekler.
- **Simülasyon:**
  ```sh
  .venv/bin/agentnetops-sim list
  .venv/bin/agentnetops-sim run B2-ankara-metro-kesik --fix known --hold 30   # enjekte → izle → düzelt → sıfırla
  .venv/bin/agentnetops-sim run B12-bursa-tunel-maliyet --fix known --twin  # düzeltmeyi önce ikizde dene
  ```
  Simülasyon, doğrulama ve deneyler ortak lab kilidini alır; kilit tutan kişi topoloji sayfasının başında görünür.
