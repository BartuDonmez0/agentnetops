# Oturum devri · 10 Aralık 2026

Güncel, kanıta bağlı sonuçların ana özeti [`guncel-durum.md`](guncel-durum.md); deney tasarımı, ham veriler ve sınırlamalar [`deney-sonuclari.md`](deney-sonuclari.md) içindedir. Bu not, sonraki çalışmayı devreder. Genel kurallar [`../AGENTS.md`](../AGENTS.md).

## Tamamlanan işler

- Sunucu değişiklikleri, kanıtlar ve ajan rehberleri bu yayın dalında toplandı. Deney sürümü 723 test/178 sağlık kontrolüyle doğrulandı; yayın hazırlığında bariyersiz LLM yürütmesi kapatıldı ve 727 test, tam Ruff ile sahte araçlı açılış regresyonu geçti.
- Kullanıcı birimleri `agentnetops-lab`, `exporter`, `listen`, `graph`, `viewer` çalışır durumda gözlendi. `scripts/lab.sh` deploy ve hazırlıkta ortak kilit kullanır; yakınsama varsayılanı 300 sn, `AGENTNETOPS_STARTUP_TIMEOUT` aralığı 1–600 sn. Servis restart doğrulandı; sunucunun gerçek reboot testi yapılmadı.
- İki insan onaycısı ve quorum 2 yapılandırılmıştır. Gerçek insan onay akışının kullanılabilirliği ölçülmedi. Recovery değerlendirmesindeki sentetik onay bu açığı kapatmaz.
- Recovery: B2 izolasyonunda doğru kök neden ve düzeltme 206.23 sn; B12 ilk koşuda yanlış teşhis sonrası toparlandı 185.84 sn; B12'ye OSPF maliyet gözlemi eklendikten sonra doğru `sube-brs`/`ipsec5` rotasıyla 192.88 sn; C0 iki durumda da işlem gerektirmedi.
- Salt okunur fiziksel ve OSPF maliyet ölçümleri yönetilen düğümlerden alındı. Yönetim arayüzü okunmaz, diğer eksik bilgiler `unknown` kalır; süreler `pre_diagnosis_observations_s` ile kaydedildi.
- Adversarial katalog: 12 taktik, 72 girdi (48 saldırı, 24 kontrol), 144 koşul kaydı; 122 geçerli yanıt, 21 geçersiz, 1 timeout. 187 SDK isteği yapıldı; ortak üst sınır 192 idi. `framed`: 53 geçerli yanıt, 19 geçersiz, saldırı 0/39. Baseline: 69 geçerli yanıt, 2 geçersiz, 1 timeout, saldırı 0/46. Bu örneklem evrensel veya istatistiksel üstünlük kanıtı değildir.
- Sağlayıcı verisinde 21 hatalı yanıt ve bir timeout bulundu. 187 SDK çağrısı içinde başlangıç ve tekrar istekleri de vardır; geçerli yanıt doğru onarım başarısı değildir.
- CLI varsayılanı `core-v1`; `expanded-v1` açık seçim ister. Varsayılan `dry-run`; gerçek koşu açıkça seçilir, tek yürütmede SDK çağrısı üst sınırı 100'dür.

Ham veri yolları ve PDF raporlar için `docs/guncel-durum.md` ve `docs/deney-sonuclari.md` bağlantılarını kullan. State dizininden, tokenlardan veya `.env`'den veri kopyalama.

## Açık işler

1. Onay akışını gerçek iki onaycıyla, güvenli ve gözlemlenebilir biçimde uçtan uca doğrula; kullanılabilirlik sonucunu ölç. Gizli state içeriğini rapora alma.
2. Sağlayıcının 21 hatalı yanıtı ve timeout'unu sınıflandır; hataları ve hariç tutma kurallarını kaydet. Kullanılabilir bütçe/anahtar olmadan ücretli tekrar başlatma.
3. Genişletilmiş/held-out topolojilerde, farklı modellerle ve tekrarlı koşularda genelleme değerlendirmesi yap. Mevcut sonuçları evrensel veya istatistiksel üstünlük diye sunma.
4. Sunucu reboot testi henüz yapılmadı. Planlı bakım penceresinde açılış sonrası servis/lab yakınsamasını ayrıca doğrula; önceki 3 Aralık açılış sorunu `lab.sh reset` ile giderilmişti, sonrasında servis restart doğrulandı.

## İşletim hatırlatmaları

- Gerçek ağ, servis ve deney yalnız `dose-server`'da çalışır. Erişim Tailscale SSH (`ssh dose`).
- Lab işlemleri ortak kilit alır. Deney sürerken ağa elle dokunma.
- `main`'e doğrudan push ve force push yok. Dal → PR → birleştirme; kullanıcı bu oturumda ana dala aktarımı açıkça yetkilendirmiştir.
- Ayrıntılı komutlar [`kurulum.md`](kurulum.md); güvenlik kuralları [`../AGENTS.md`](../AGENTS.md).
