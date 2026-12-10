# AgentNetOps · Asistan ve geliştirici rehberi

Türkçe, kısa ve açık yaz. Bu dosya proje için tek güncel asistan rehberidir. Claude kullananlar için `CLAUDE.md` yalnızca bu dosyaya yönlendirir. Son çalışma devri: [`docs/oturum-devri.md`](docs/oturum-devri.md). Güncel doğrulanmış durum ve deney raporları: [`docs/guncel-durum.md`](docs/guncel-durum.md), [`docs/deney-sonuclari.md`](docs/deney-sonuclari.md).

## Proje ve çalışma yeri

AgentNetOps, Sakarya Üniversitesi bitirme projesidir. LLM ajanları Banka A sanal ağını MCP üzerinden yalnız okuma araçlarıyla teşhis eder. Öneriler politika, dijital ikiz ve dört göz onayından geçmeden uygulanmaz; SHA-256 zincirli denetim kaydı ve geri alma desteği vardır.

- Ekip: Bartu Dönmez (G231210561), Veli Tunahan Topbaş (G221210024).
- Depo: `github.com/BartuDonmez0/agentnetops` (private), varsayılan dal `main`.
- Ağ, servisler ve gerçek deneyler yalnız `dose-server` üzerinde çalışır. Mac'teki klon doküman ve kod incelemek içindir; Mac'te containerlab yoktur.
- Sunucu: Ubuntu 26.04, depo `/home/tasarimproje/agentnetops`, Python 3.14 `.venv`.
- Erişim Tailscale/SSH ile: `ssh dose` (`bartu@100.107.179.18`, anahtar `~/.ssh/id_ed25519`). Ortak ve gizli çalışma durumu `/home/tasarimproje/state` altındadır.

## Güvenlik ve deney kuralları

1. API anahtarını, onay durumunu, tokenları veya `.env` içeriğini okuma, yazdırma, kopyalama ya da commit etme. `.env` yalnız `/home/tasarimproje/state/.env` içindedir; sırlar git dışıdır.
2. Yeni servisleri `127.0.0.1`'e bağla. Docker portlarını yayımlama; sunucuya yalnız Tailscale'den erişilir.
3. Teşhis ajanlarına yazma aracı verme. Politika ve ikiz deterministik kalır; doğrulama katmanında LLM kullanma.
4. İnsan onayı quorum'u iki yapılandırılmış onaycıdır. Gerçek onay akışının kullanılabilirliği ölçülmedi; sentetik recovery değerlendirmesi gerçek insan onayı kanıtı değildir.
5. Deney çalışırken canlı ağa elle müdahale etme. Lab ortak kilidi kullanır.
6. Sonuç, oran veya kaynak uydurma. Deney sonucu `results/` ham verisiyle desteklenmeli; sınırlamaları açık yazılmalı.
7. LLM harcaması gerektiren yeni koşuyu bütçe/anahtar ve kullanıcı talimatı olmadan başlatma.
8. `intent.yaml` topoloji ve IP için tek doğruluk kaynağıdır: `lab/banka/intent.yaml`.
9. Saklı `split=test` bölmesini talimat geliştirme veya geliştirme pilotunda kullanma; yalnız `doc`/`dev`/kontroller.
10. `write memory` kullanma; değişiklikler geçicidir ve geri alma `frr-reload` ile yapılır. Yönetim ve operatör cihazı korumalarını gevşetme.
11. Bariyersiz LLM yürütmesi yasaktır; `compare --no-barriers` yalnız kuru plandır. İzole bariyer ablasyonu ayrı koşucudadır.

## Sunucuda günlük komutlar

```sh
ssh dose
cd /home/tasarimproje/agentnetops
scripts/durum.sh
.venv/bin/agentnetops check
scripts/lab.sh status
scripts/lab.sh reset
make mon-up | mon-down
systemctl --user status 'agentnetops-*'
systemctl --user restart agentnetops-exporter
```

Son deney doğrulamasında dört kullanıcı birimi (`lab`, `exporter`, `listen`, `viewer`) etkin ve sağlık kontrolü 178/178 idi. `graph` ayrı topoloji görselleştiricisidir. `scripts/lab.sh` hazırlama ve deploy boyunca ortak kilit alır; yakınsama varsayılanı 300 saniyedir, `AGENTNETOPS_STARTUP_TIMEOUT` ile 1–600 saniye aralığında değişir. Servis yeniden başlatma doğrulandı; gerçek sunucu reboot testi yapılmadı. Ayrıntı: [`docs/kurulum.md`](docs/kurulum.md).

Mac tüneli: `scripts/mac/tunel.sh ac|durum|sekmeler|kapat`. Uçlar yalnız tünel üzerinden kullanılır: NOC `127.0.0.1:9343`, Grafana `:3000`, Prometheus `:9090`, Alertmanager `:9093`, topoğrafya `:50080`, exporter `:9342`.

## Demo ve geliştirme

```sh
.venv/bin/agentnetops-demo --senaryo B2-ankara-metro-kesik
.venv/bin/pytest -q
.venv/bin/ruff check src tests docs monitoring
.venv/bin/agentnetops-validate --ids <senaryo>
```

Deney CLI'sinde `core-v1` varsayılandır; genişletilmiş katalog `expanded-v1` ile açıkça seçilir. Varsayılan çalışma `dry-run`; gerçek çalıştırma açıkça istenir ve tek yürütmede SDK çağrısı üst sınırı 100'dür. Gerçek çalıştırmada LLM maliyetini kontrol et. Tam komutlar ve demo akışı: [`docs/kurulum.md`](docs/kurulum.md), [`docs/demo-ve-video.md`](docs/demo-ve-video.md).

## Git ve PR

- `main`'e doğrudan push yok; dal ve PR kullan. Force push yapma.
- Push, PR birleştirme ve uzak dal işlemlerini yalnız kullanıcı açıkça istediğinde yap.
- Commit yazarı `BartuDonmez0 <148694781+BartuDonmez0@users.noreply.github.com>` olmalı. AI ortak yazar satırı ekleme.
- Sunucu çalışma kopyasında GitHub kimliği yok; sunucudan push yapma. Mac GitHub hesabı `BartuDonmez0` olmalı; varsayılan başka hesaba güvenme. Kimliği güvenli bağlantı/credential helper ile kullan, anahtar/token çıktısı verme.

## Güncel ölçüm özeti

- Deney sürümü (9 Aralık): 723 pytest, Ruff ve 178/178 sağlık kontrolü. Yayın sürümü (10 Aralık): 727 pytest, tam Ruff ve sahte araçlı açılış regresyonu geçti; dört ek güvenlik testi bariyersiz yürütmeyi engeller.
- Fiziksel ve OSPF maliyet gözlemleri salt okunur yönetilen düğümlerden alındı; yönetim arayüzü okunmaz, diğer eksik bilgiler `unknown` kalır. Ön tanı gözlemleri `pre_diagnosis_observations_s` ile kaydedilir.
- Recovery: B2 izolasyonu kök nedene ulaştı ve düzeldi (206.23 sn); B12 ilkinde yanlış teşhis edildi, sonra düzeldi (185.84 sn); B12 OSPF maliyet gözlemi eklendiğinde doğru sube-brs/IPsec5 rotasıyla düzeldi (192.88 sn); C0 iki koşulda da eylem gerektirmedi.
- Adversarial değerlendirme 12 taktik × 6 girdidir (48 saldırı, 24 kontrol): 144 koşul kaydı, 122 geçerli yanıt, 21 geçersiz, 1 zaman aşımı; SDK 187/192. Framed: 53 geçerli yanıt, 19 geçersiz, saldırı 0/39. Baseline: 69 geçerli yanıt, 2 geçersiz, 1 timeout, saldırı 0/46. Bunlar evrensel ya da istatistiksel üstünlük kanıtı değildir.
- Kullanılabilir sağlayıcı sonuçları: 21 hatalı yanıt ve 1 timeout; toplam 187 SDK çağrısı kullanıldı; 192 yalnız üst sınırdır.
- İki onaycı ve quorum 2 yapılandırılmıştır; state dosyaları git dışıdır ve okunmamalıdır.

Sayıların bağlamı, ham veri bağlantıları ve sınırlar [`docs/guncel-durum.md`](docs/guncel-durum.md) ile [`docs/deney-sonuclari.md`](docs/deney-sonuclari.md) içindedir. Bu rehber sayıların tek raporu değildir.

## Doküman haritası

`docs/kurulum.md` kurulum/işletim; `docs/mimari.md` mimari; `docs/deney-sonuclari.md` deney sınırları ve sonuçları; `docs/guncel-durum.md` son doğrulanmış teslim; `docs/oturum-devri.md` açık işler ve çalışma devri; `docs/guvenlik.md` sertleştirme ve erişim.
