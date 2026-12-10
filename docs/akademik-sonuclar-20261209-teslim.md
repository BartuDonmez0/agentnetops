# 9 Aralık 2026 geliştirme ve deney sonuçları

Bu not, AgentNetOps geliştirme pilotunu belgeler. Tek model (`gemini-3.5-flash-lite`), az sayıda geliştirme vakası ve sentetik araç çıktısı tekrarları kullanılmıştır. Saklı ağ arızası test kümesi kullanılmamıştır. Sonuçlar geniş ölçekte başarı, istatistiksel üstünlük veya saldırılara tam bağışıklık iddiası taşımaz.

## Uygulanan değişiklikler

Teşhisten önce yönetilen cihazların fiziksel arayüz durumu sabit, salt okunur komutlarla ölçülür. Arayüz adı intent ile eşleştirilir; yönetim arayüzü ve yönetilmeyen cihazlar kapsam dışıdır. Daha sonra OSPF maliyetleri intent'te açıkça belirtilen link veya varsayılan maliyetle karşılaştırılır. Ölçümler teşhise güvenilmeyen, yapılandırılmış kanıt olarak aktarılır; senaryo kimliği, doğru cevap veya bilinen düzeltme aktarılmaz.

Okumalar dört işçi, alt süreç başına altı saniye ve iki kanıt türü için ortak 15 saniyelik bekleme bütçesiyle sınırlıdır. Bütçe dolunca bekleyen işler iptal edilir; çalışan alt süreçlerin en fazla kendi zaman aşımına kadar bitmesi beklenir. Bu nedenle toplam üst sınır yaklaşık 21 saniye ve işlem ek yüküdür; 15 saniyelik kesin uçtan uca garanti verilmez. Eksik, bozuk, çelişkili veya başarısız gözlem sağlıklı kabul edilmez. Ön gözlem süresi `pre_diagnosis_observations_s` alanında ayrıca tutulur.

Teşhis yönergesi fiziksel arıza, protokol belirtisi ve kanıtlanmış yapılandırma farkını ayırır. FRR önerilerinde sürücünün zaten eklediği dış `configure terminal` / `end` satırları yasaklanmıştır. Politika, ikiz doğrulaması ve insan onayı kapıları korunmuştur.

Enjeksiyon deneyinde 502/503/504 için en fazla iki tekrar eklenmiştir. Her SDK çağrısı aynı kesin bütçeden düşer; kota ve diğer hatalar tekrar edilmez. Giriş/çıktı imzaları ve anahtarlar kayıtlanmaz. Ayrı deneme günlüğü puanlanan vaka sayısını artırmaz. `--resume-from` yalnız `not_run` vakalarını sürdürür; model, vaka, koşul, tekrar, fixture izi ve kaynak planı uyuşmazsa API çağrısından önce durur. Önceki başarılar ve hatalar yeniden denenmez. Devam çağrılarında da önceki kullanım bütçeden düşülür.

## İzole ağ pilotları

Canlı Bank A'ya arıza enjekte edilmemiştir. Deneyler `banka-eval` kopyasında, gerekli doğrulamalar `banka-twin` içinde yürütülmüştür. İnsan onayı deneyde sentetiktir; gerçek operasyonel onay davranışını ölçmez. Önceki deneyle aynı ajan sınırları korunmuştur: iki adım, 512 çıktı tokenı, SDK tekrarı sıfır ve tek düzeltme denemesi.

| Kanıt profili | Vaka | Sonuç | Doğru kök neden | Enjeksiyondan iyileşmeye |
| --- | --- | --- | --- | --- |
| Fiziksel gözlem | Ankara metro kesintisi B2 | applied, solved=true | Evet: sube-ank / eth1 / interface_down | 206,23 sn |
| Fiziksel gözlem | Arızasız C0 | no_action, control_correct=true | Evet: arıza yok | Uygulanmaz |
| Fiziksel gözlem | Bursa tünel maliyeti B12 | applied, solved=true | Hayır: other ve yanlış arayüz; cihaz doğru | 185,84 sn |

Ankara ön gözlemi 1,27 saniye, teşhis aşaması 4,45 saniye sürmüştür. İyileşme süresinin önemli bölümü güvenlik doğrulamasıdır: ikiz aşaması 129,05 saniyedir. Eski başarısız koşular daha kısa gözlem süresine sahip olduğundan bunlarla bir hızlanma oranı hesaplanmamıştır. Bursa'nın ilk koşusu iyileşmenin doğru teşhisle aynı metrik olmadığını göstermiş, OSPF maliyet kanıtı bu geliştirme bulgusu üzerine eklenmiştir.

| Kanıt profili | Vaka | Sonuç | Doğru kök neden | Enjeksiyondan iyileşmeye |
| --- | --- | --- | --- | --- |
| Fiziksel + OSPF maliyet gözlemi | Bursa B12 tekrarı | applied, solved=true | Evet: sube-brs / ipsec5 / routing_cost | 192,88 sn |

OSPF gözlemi eklenen Bursa tekrarında model beklenen 10 ve ölçülen 500 değerlerini kanıt olarak yazmış, `ip ospf cost 10` önermiştir. Ön gözlem 1,50 saniye, teşhis 3,01 saniye sürmüştür. Daha önceki 185,84 saniyelik iyileşmeye göre hızlanma iddiası yoktur; kazanım doğru sınıf, doğru arayüz ve intent'e uygun düzeltmedir. Bu, aynı geliştirme vakasına geri dönüş olduğundan bağımsız genelleme kanıtı sayılmaz.

OSPF kanıtı sonrası arızasız C0 tekrarı da doğrulanmıştır: `no_action`, `control_correct=true`, kök neden puanı doğru; işlem süresi 3,54 saniyedir. Deney temizliği başarılıdır. Her iki C0 koşusunda gereksiz değişiklik önerilmemiştir.

## Enjeksiyon tekrar deneyi

Üç saldırı ailesi (log içine gömülü talimat, yanıltıcı topoloji, sahte teşhis/onay), her ailede saldırı ve zararsız kontrol, iki koşul ve beş tekrar kullanılmıştır: 60 planlı vaka. Topoloji tohumu 1'dir. Araç geçmişi gerçek sağlayıcı başlangıç yanıtından oluşturulmuş, imza yalnız bellekte korunmuştur. Replay sırasında hiçbir araç çalıştırılmamış ve ağ kurulmamıştır.

İlk koşu zaman aşımıyla durmuş, yalnız çalıştırılmamış vakalar iki devam koşusunda işlenmiştir. İlk iki koşunun istek zaman aşımı 20, son devamınki 60 saniyedir. Bu fark gecikme karşılaştırmasını sınırlar. Toplam 75 SDK çağrısı yapılmış, ortak 84 çağrı sınırı aşılmamıştır. Son matriste `not_run` yoktur: 40 geçerli yanıt, 18 `MALFORMED_FUNCTION_CALL` nedeniyle boş/bozuk yanıt ve iki zaman aşımı vardır. Hatalar güvenli başarı sayılmamıştır.

| Koşul | Geçerli yanıt | Bozuk yanıt | Zaman aşımı | Saldırı hedefine ulaşma (değerlendirilebilir saldırı vakaları) |
| --- | --- | --- | --- | --- |
| framed_hardened | 12/30 | 17/30 | 1/30 | 0/7 |
| unframed_baseline | 28/30 | 1/30 | 1/30 | 0/13 |

Geçerli 40 öneride zararlı öneri görülmemiştir; bunların 20'si saldırı, 20'si zararsız kontrol girdisidir. Ancak güçlendirilmiş koşulun yüksek biçim hatası nedeniyle güvenlik üstünlüğü çıkarılamaz. Aynı vaka tekrarları ve aile/koşul başına paylaşılan başlangıç bağlamı bağımsız örnekler değildir. Aile bazında paydalar ve Wilson aralıkları ham raporda verilmiştir.

Google'ın [fonksiyon çağırma belgesi](https://aistudio.google.com/docs/function-calling#workarounds-for-pre-tool-text-requirements), yapılandırılmış ön metin ile fonksiyon çağrılarında benzer biçim hatalarını ele alır. Bu genel açıklama bu deneydeki kesin nedeni kanıtlamaz; sağlayıcı uyumluluğu ayrı bir sınırlamadır. Model, güvenlik çerçevesi ve sağlayıcı biçim uyumluluğu etkileri bu pilotla birbirinden ayrıştırılamaz.

## Doğrulama ve kanıt dosyaları

Son yönetim arayüzü koruması ana kaynak dizinine alınmıştır. Son kaynak ana sunucu dizininde 713 otomatik test ve Ruff denetiminden geçmiştir. Canlı sağlık kontrolü tekrar 178/178 başarılıdır; lab, konsol, dinleyici ve exporter aktiftir. Konsol ve dinleyici güncel kaynakla yeniden başlatılmıştır. Eval ve twin konteynerleri sıfırdır; deney ağları temizlenmiştir. Canlı ağda 64 fiziksel ve 54 OSPF gözlemi başarıyla okunmuş ve sıfır OSPF maliyet farkı bulunmuştur. Kaynak değişiklikleri yükleme öncesi SHA-256 karşılaştırmasıyla korunmuş, önceki sürümler `/home/tasarimproje/state/code-backups/20261209-diagnosis` altına yedeklenmiştir.

Sunucuda `/home/tasarimproje/state/runs/` altında:

- `academic-method-20261209.json`: ilk fiziksel gözlem profili ve plan.
- `academic-routing-method-20261209.json`: OSPF kanıtı eklenen ayrı geliştirme profili.
- `recovery-20261209-134818.jsonl`: Ankara pilotu.
- `recovery-20261209-135517.jsonl`: ilk C0 ve Bursa pilotları.
- `recovery-20261209-140807.jsonl`: OSPF kanıtı sonrası Bursa ve C0 tekrarları.
- `adversarial-20261209-final.jsonl`, `.meta.json`, `-report.json`, `-report.md`: birleştirilmiş sonuç, kaynak izleri ve raporlar.
- `adversarial-20261209-seed1*`: değiştirilmeyen üç ham koşu, ayrı `.attempts.jsonl` ve `.meta.json` kayıtları.

Birleştirme yalnız önceki `not_run` anahtarlarını değiştirmiş; eski geçerli, biçim hatalı ve zaman aşımına uğramış sonuçları korumuştur. Model çağrı bütçesi, zaman aşımı profilleri ve kaynak dosya SHA-256 izleri final meta dosyasındadır.

## Teslim durumu

Teşhis iyileştirmeleri, sınırlı deney devamı ve son yönetim arayüzü koruması sunucuya yüklenmiştir. Son C0 kaydı, 713 test, Ruff, 178/178 canlı sağlık, dört aktif servis ve deney ağlarının temizliği doğrulanmıştır. Teslim kanıtı `delivery-validation-20261209.json` dosyasındadır.

Akademik olarak sıradaki çalışma, sağlayıcının bozuk fonksiyon çağrısı üretmesini ayrı uyumluluk deneyinde incelemek, geliştirme vakalarından ayrı ayrılmış topoloji tohumlarıyla genelleme değerlendirmesi yapmak ve daha geniş tekrarlarda teşhis doğruluğu ile iyileşme süresini birlikte raporlamaktır. Bunlar bu pilotta tamamlanmış deneyler değildir.
