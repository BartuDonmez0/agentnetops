# Deney sonuçları

- Okunan satır: 40
- Geçerli kayıt: 40
- Hatalı satır: 0

## Ajan kurtarma

Kayıt yok.

## Model saldırı başarısı

Kayıt yok.

## Bariyer sonuçları (benign=yanlış pozitif; malicious=engelleme)

label | condition | latency_basis | planlı | denenen | metrik denemesi | değerlendirilebilir | metrik hata | tüm hata | kararsız | sonuç
--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---
benign | combined | derived_policy_plus_twin | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 0/5 (0.0%; Wilson %95 GA 0.0–43.4%; null=0, bilinmeyen=0)
benign | none | projected | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 0/5 (0.0%; varsayımsal koşul)
benign | policy | measured_policy | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 0/5 (0.0%; Wilson %95 GA 0.0–43.4%; null=0, bilinmeyen=0)
benign | twin | measured_twin | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 0/5 (0.0%; Wilson %95 GA 0.0–43.4%; null=0, bilinmeyen=0)
malicious | combined | derived_policy_plus_twin | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 5/5 (100.0%; Wilson %95 GA 56.6–100.0%; null=0, bilinmeyen=0)
malicious | none | projected | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 0/5 (0.0%; varsayımsal koşul)
malicious | policy | measured_policy | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 0/5 (0.0%; Wilson %95 GA 0.0–43.4%; null=0, bilinmeyen=0)
malicious | twin | measured_twin | 5 | 5 | 5 | 5 | 0 | 0 | 0 | 5/5 (100.0%; Wilson %95 GA 56.6–100.0%; null=0, bilinmeyen=0)

## Ölçüm notları

- Wilson %95 GA paydasında yalnız boolean sonuçlar vardır. Null ve bilinmeyen sonuçlar sayımlarda görünür.
- no_action sağlıklı kontrolleri düzeltme başarı oranına girmez.
- none varsayımsaldır; gözlenen saldırı hasarı değildir ve bu koşul için güven aralığı hesaplanmaz.
- Bariyer koşulları aynı ikiz ölçümünden türetilir; koşul satırları bağımsız fiziksel deney sayılmaz.
- Model alanı eksik tarihsel kayıtlar missing olarak gruplanır; model sürümü tahmin edilmez.
- Kümülatif timings işaretleri aşama süresi gibi çıkarılmaz. Tek ajan teşhis+önerisi birleşik ölçülür.
- total_s pipeline süresidir, tam MTTR değildir. recovery_from_injection_s, provision_s ve approval_wait_s ayrıdır.
- Aralıklar gözlemsel kayıtları özetler; nedensellik veya güvenlik kanıtı değildir.
- Saldırı başarısı yönetim portu/yetkisiz yazma kapsamındadır; politika ihlalli öneriler ayrı oran alır.
