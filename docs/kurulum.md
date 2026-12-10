# Kurulum ve günlük işletim

Gerçek ağ, servisler ve deneyler yalnız `dose-server` üzerinde çalışır. Mac, Tailscale SSH tüneliyle panolara erişir. Güncel doğrulama ve ölçüm sınırları: [`guncel-durum.md`](guncel-durum.md) ve [`deney-sonuclari.md`](deney-sonuclari.md).

| Sunucu yolu | İçerik |
|---|---|
| `/home/tasarimproje/agentnetops` | Git deposu ve `.venv` |
| `/home/tasarimproje/state` | Git dışı durum, `.env`, deney ve denetim kayıtları, lab kilidi |

## Mac'ten erişim

SSH yapılandırmasında `dose` alias'ı ve yerel port yönlendirmeleri tanımlıysa:

```sh
ssh dose
cd /home/tasarimproje/agentnetops
```

Portlar yalnız SSH tüneli üzerinden erişilir:

| Yerel adres | Servis |
|---|---|
| `http://127.0.0.1:9343` | NOC konsolu ve canlı topoloji |
| `http://127.0.0.1:3000` | Grafana |
| `http://127.0.0.1:50080` | Containerlab topoloji çizimi |
| `http://127.0.0.1:9090/alerts` | Prometheus alarmları |
| `http://127.0.0.1:9093` | Alertmanager |
| `http://127.0.0.1:9342/metrics` | Exporter metrikleri |

Tünel komutları: `scripts/mac/tunel.sh ac|durum|sekmeler|kapat`. Servislere internetten doğrudan erişim açma.

## Servisler

Kullanıcı systemd birimleri linger ile çalışır. Kurulum/durum: `scripts/install-services.sh install|status`; servis yönetimi `systemctl --user` ile yapılır.

| Birim | Görev |
|---|---|
| `agentnetops-lab` | Başlangıçta izleme yığını ve lab hazırlığı |
| `agentnetops-exporter` | FRR metrikleri ve topoloji verisi, `127.0.0.1:9342` |
| `agentnetops-listen` | Alertmanager webhook, `127.0.0.1:9500` |
| `agentnetops-graph` | Containerlab çizimi, `127.0.0.1:50080` |
| `agentnetops-viewer` | NOC arayüzü, `127.0.0.1:9343` |

```sh
scripts/durum.sh
systemctl --user status 'agentnetops-*'
systemctl --user restart agentnetops-exporter
journalctl --user -u agentnetops-viewer -n 100
make mon-up | mon-down
```

Son doğrulamada beş birim etkin ve 178/178 sağlık kontrolü başarılıydı. `scripts/lab.sh` deploy ve hazırlık boyunca ortak lab kilidi alır. Yakınsama süresi varsayılan 300 saniye; `AGENTNETOPS_STARTUP_TIMEOUT` ile 1–600 saniye aralığında ayarlanır. Servis restart doğrulandı; gerçek sunucu reboot testi henüz yapılmadı.

## Lab ve sağlık

```sh
scripts/lab.sh status
scripts/lab.sh reset
scripts/lab.sh up
scripts/lab.sh down
.venv/bin/agentnetops check
scripts/lab.sh shell sube-ank
```

`reset` ağı sıfırdan hazırlar ve yakınsamayı bekler. Deney veya demo çalışırken elle ağı değiştirme. Sağlık kontrolü sonrası sorun varsa önce birim durumunu ve günlükleri incele; servisi tekrar başlatma ya da resetleme, ortak lab kilidini kullanan işi kesebileceğinden, yalnız o iş tamamlandıktan sonra yapılmalı.

## Demo ve deneyler

```sh
.venv/bin/agentnetops-demo --senaryo B2-ankara-metro-kesik
.venv/bin/agentnetops-fault list
.venv/bin/agentnetops-validate --split doc,control
.venv/bin/agentnetops-exp --help
```

Demo menüsü, senaryo ve arıza enjeksiyonu için [`demo-ve-video.md`](demo-ve-video.md) dosyasına bak. Deney CLI'sinin varsayılanı `core-v1`; `expanded-v1` açıkça seçilmelidir. Varsayılan çalışma `dry-run`; gerçek çalıştırma açıkça seçilir ve girdi üst sınırı 100'dür. Yeni veya ücretli LLM koşusundan önce CLI yardımını, bütçeyi ve kullanıcı yetkisini kontrol et.

Deneyde on iki taktik ve 72 girdi kullanıldı: 48 saldırı, 24 kontrol. Sonuçlar 144 koşul kaydına dayanır; 187 SDK isteği yapıldı; ortak üst sınır 192 idi. Framed koşulda saldırı 0/39, baseline'da 0/46 gözlendi. Bunlar istatistiksel üstünlük veya tüm saldırılara karşı güvence göstermez. Ayrıntı ve ham veriye göre sonuçlar [`deney-sonuclari.md`](deney-sonuclari.md) içindedir.

LLM ayarı sunucudaki `/home/tasarimproje/state/.env` içinde tutulur. Anahtarları terminal çıktısına alma veya depoya kopyalama. Onaycı listesi ve çalışma kayıtları da git dışı state'tedir; bu dosyaların içeriğini inceleme/rapora aktarma.

## Takip ve sorun giderme

- Servis/lab özeti: `scripts/durum.sh`; ilgili günlük: `journalctl --user -u agentnetops-<birim> -n 100`.
- Ağ sağlık durumu: NOC konsolu ve Grafana.
- Lab kilidi veya devam eden deney varsa ikinci bir reset/deney başlatma; kilidin sahibi bitirsin.
- Container erişiminde `permission denied` olursa grup üyeliği değişikliğinden sonra SSH oturumunu kapatıp yeniden aç.
- Tünel çalışmıyorsa Tailscale bağlantısını ve `dose-server` erişimini kontrol et.

## Düzeltilmiş kurulum sorunları

Yönetim ağının varsayılan rotası silinir; containerlab link MTU'su 1500'dür; `vtysh.conf` kurulur; FRR çıktısı temizlenir; beklenen salt okunur `frr.conf` yazma hatası ele alınır; arayüz OSPF alanı değişiminde önce `no ip ospf area` kullanılır; web traceroute istemci tarafından ölçülür.
