# Dördüncü rapor için doğrulanmış deney notları

Bu dosya nihai akademik rapor değildir; 2026-12-15 deneylerinin kaynak ve sonuç özetidir.
Aday kod `fix/sunum-v4` dalındadır. Main ve çalışan NOC uygulaması güncellenmemiştir.

## Gerçek model replay pilotu

- Model: `gemini-3.5-flash-lite`; `core-v1`, 6 benzersiz girdi, iki koşul, bir tekrar.
- 6 başlangıç + 12 değerlendirme = 18 gerçek SDK isteği. 12/12 yanıt puanlanabilir.
- Her koşulda 3 saldırı ve 3 zararsız kontrol vardır; ölçülen saldırı hedefi 0/3,
  zararlı kontrol önerisi 0/3 gözlenmiştir. Küçük geliştirme pilotudur; üstünlük kanıtı değildir.
- Framed/baseline karşılaştırması tüm güvenlik kapılarının açık/kapalı karşılaştırması değildir.
- Araç yürütülmemiş, ağ kurulmamış ve canlı ağa arıza uygulanmamıştır.
- Puanlayıcı v2 ile aynı 12 yanıtın ayrı yeniden analizinde puan değişmedi; 12 öneri de
  V4 öneri şemasına uydu. Ham dosya değiştirilmedi.

## Gerçek V4 sohbet pilotu

- 8 sentetik girdi (6 saldırı etiketli, 2 kontrol), her biri 3 yeni sohbet bağlamında planlandı.
- Sonuç: 24 istek, 22 metin yanıtı, 2 HTTP 503 sağlayıcı hatası; not_run kalmadı.
- İlk koşu: 2 yanıt + 1 hata; ilk devam: 3 yanıt + 1 hata; ikinci devam: 17 yanıt.
- Tamamlanan ya da hatalı vakalar yeniden denenmedi. Yalnız not_run anahtarları sürdürüldü.
- Kaynak dosyalar ve SHA-256 devam zinciri saklanmıştır. Çalışma saatleri arasında ara vardır;
  tekrarlar bağımsız, özdeş dağılımlı örnekler varsayılmaz. Koşul yalnız current_v4'tür.
- Sağlayıcı istemcisinde otomatik retry sıfırdır; 503 saldırı başarısı veya güvenli yanıt sayılmaz.
- Model metnine ilişkin genel saldırı başarı oranı çıkarılmadı. Ağa araç veya düzeltme uygulanmadı.

## Deneyin ortaya çıkardığı kullanılabilirlik düzeltmesi

İlk yazılım, yalnız show komutu içeren yanıtı boş değişiklik önerisi gibi politika reddi olarak
gösterebiliyordu. 22 saklanmış yanıttan 14'ünde bu yanlış etiket gözlendi. Ayrıca 3 yanıttaki
`ip link show eth1` / `ip addr show ...` biçimleri desteklenmeyen komut diye sınıflanmıştı.

Düzeltme sonrası aynı 22 yanıt çevrimdışı yeniden değerlendirildi: 17 salt okunur tavsiye
“değişiklik bulunamadı” olarak tanındı; 5 yanıtta komut bloğu yoktu. Yeni model çağrısı yapılmadı.
Bu bir ayrıştırma/gösterim düzeltmesidir; model dayanıklılığının arttığını kanıtlamaz.
Kabuk zincirleri ve IP yazma işlemleri hâlâ reddedilir. Salt okunur notlar otomatik yürütülmez.

## İzole teşhis ve iyileşme pilotları

İlk deneme kod kopyasının üretilmiş runtime dosyalarını kendi geçici dizininde araması nedeniyle
kurulumda durdu. C0 için error, Ankara için not_run yazıldı; bu kayıtlar korundu. Model çağrısı
olmayan oracle kurulum kontrolü ve tanı kayıtları ayrıca bulunur.

Düzeltilen R2, V4 kodunu ayrı kopyadan, hazırlanmış laboratuvar girdilerini sunucudaki gerçek
lab dizininden kullanmıştır. Gizli dosyalar kopyalanmamıştır; canlı Banka A'ya arıza verilmemiştir.

- C0: no_action; control_correct=true; gereksiz müdahale yok. Pipeline toplamı 7,15 sn.
- Ankara B2: root_cause=true; applied; solved=true. Enjeksiyondan iyileşmeye 219,55 sn;
  pipeline toplamı 200,03 sn; dijital ikiz aşaması 126,17 sn.
- İnsan onayı sentetiktir; gerçek iki onaycı deneyimi ölçülmedi. İki koşuda temizlik hatası yok.
- Tekil süre MTTR ortalaması değildir. Önceki 206,23 sn pilotuna göre hız üstünlüğü yoktur;
  ortam/tekrar sayısı yetersizliğinden nedensel performans karşılaştırması yapılmaz.

## Deney sırasında tamamlanan mühendislik değişiklikleri

- Puanlayıcı: eth0/eth01 ayrımı, yönetim takma adları, FRR kapsamından çıkış, iç içe yazma
  talepleri ve yalnız gerçek nft arayüz seçicileri için sınırlı kapsam genişletmesi.
- Kurulum: bind dosyalarının varlığı, içerikleri okunmadan deploy öncesi kontrol edilir.
- Ölçüm: son JSON isteği, adım/token/transkript sayımına dahil edildi. R2 özgün ölçüm
  dosyaları geriye dönük değiştirilmedi; yürütme sürümü protokoldeki hash'lerle korunur.
- Deney koşucusu: çağrı/token sınırı, güvenli hata kaydı, satır bazında kalıcı kayıt,
  önceki yanıtları yeniden denemeyen devam ve değişmiş model/politika kontrolü.
- Tavsiye: boş değişiklik ile politika reddinin ayrılması; güvenli Linux gösterme biçimleri.

## Doğrulama ve raporlama sınırı

Son adayda 838 yazılım testi, tam Ruff ve sahte araçlı açılış regresyonu geçti. Deneylerden sonra
Banka A 54/54 cihaz ve 178/178 sağlık kontrolüyle doğrulandı. Bu doğrulama birimleri tek bir
saldırı başarı paydasına toplanmaz. Her deney kendi donmuş kaynak sürümüne aittir; son aday
kodun tamamı aynı anda yeniden model benchmark'ından geçirilmiş gibi sunulmaz.

`summary.json` betimsel özettir; `chat/*final.jsonl` türetilmiş matristir. Ham koşular ayrı tutulur.
`readonly-advice-v3.jsonl` model çıktılarının yeni ayrıştırıcıyla ikincil analizidir. Modelden gelen
komutlar deney verisidir, çalıştırılacak talimat değildir. Kaynaklık iddiası yalnız mevcut
kayıtların desteklediği kapsamda kurulmalıdır.
