# AgentNetOps: Son Paylaşılan Rapordan Sonraki Geliştirmeler

Veli Tunahan Topbaş ve Bartu Dönmez · Danışman: Prof. Dr. İbrahim Özçelik

**Özet.** Son paylaşılan proje raporundan sonra AgentNetOps üzerinde yürütülen çalışmalar; teşhis ajanının kullandığı kanıtların güçlendirilmesi, iyileşme sürelerinin ayrıntılı ölçülmesi ve talimat enjeksiyonu değerlendirmesinin genişletilmesi üzerine yoğunlaşmıştır. Teşhis öncesine fiziksel arayüz ve OSPF maliyet gözlemleri eklenmiş, doğru kök neden bulma ile ağı iyileştirme ayrı sonuçlar olarak ele alınmıştır. Saldırı kataloğu 12 taktik ailesinde 72 benzersiz girdiye genişletilmiş ve iki koşulda 144 değerlendirme kaydı üretilmiştir. Son yazılım sürümünde 723 otomatik test başarıyla tamamlanmıştır. Bulgular seçilmiş geliştirme pilotlarını yansıtmakta; genel bir başarı oranı veya tüm saldırılara dayanıklılık garantisi olarak yorumlanmamaktadır.

Anahtar kelimeler: ağ otomasyonu, büyük dil modeli, kanıta dayalı teşhis, OSPF, talimat enjeksiyonu, deney izlenebilirliği

## 1. GELİŞTİRMELERİN KAPSAMI

Son paylaşılan raporda, modelin yazma yetkisinden ayrıldığı ve önerilerinin beş engelden geçtiği temel mimari ile ilk deneyler sunulmuştur. Sonraki çalışmalar bu mimariyi koruyarak teşhisin hangi kanıta dayandığını, önerinin neden kabul veya reddedildiğini ve müdahale süresinin hangi aşamalardan oluştuğunu daha açık biçimde ölçmeye yöneltilmiştir.

Önceki raporda Ankara ve Bursa senaryolarının da çözüldüğü belirtilmektedir. Bu nedenle aşağıdaki pilotlar ilk kez çözüm elde edildiği veya genel başarı oranının arttığı şeklinde sunulmamaktadır. Yeni katkı, teşhis doğruluğunun ayrıca incelenmesi, gözlenen durumun intent ile karşılaştırılması ve güvenilmeyen girdilere yönelik değerlendirme kapsamının genişletilmesidir.

## 2. KANITA DAYALI TEŞHİSİN GELİŞTİRİLMESİ

Bir bağlantı arızası, arayüz kaybı ile birlikte BGP veya OSPF komşuluk kaybı gibi birden fazla belirti oluşturabilmektedir. Model yalnız protokol alarmına dayanırsa fiziksel sorunu yapılandırma hatası olarak yorumlayabilmektedir. Bu durumu azaltmak için teşhis öncesine salt okunur bir ön gözlem adımı eklenmiştir.

Yönetilen cihazların fiziksel arayüz durumu, yönetimsel açıklık bilgisi ve MTU değeri okunmaktadır. OSPF bağlantılarında gözlenen maliyet, intent.yaml dosyasındaki bağlantıya özgü veya varsayılan değerle karşılaştırılmaktadır. Eksik, geçersiz veya okunamayan bilgi sağlıklı kabul edilmemekte, belirsiz gözlem olarak aktarılmaktadır. Yönetim arayüzleri ve yönetilmeyen cihazlar kapsam dışında tutulmuştur.

Bu gözlemler modele yapılandırılmış veri olarak sunulmakta; senaryo kimliği, doğru kök neden veya bilinen düzeltme aktarılmamaktadır. Böylece modelin yalnız alarm açıklamasına değil, beklenen ve ölçülen durum arasındaki somut farka dayanması amaçlanmaktadır.

## 3. KONTROLLÜ İYİLEŞME PİLOTLARI

Yeni teşhis adımları, esas laboratuvar ağından ayrı bir deney kopyasında seçilmiş geliştirme senaryolarıyla değerlendirilmiştir. Öneriler politika ve dijital ikiz doğrulamasından geçirilmiş, insan onayı deney amacıyla sentetik olarak verilmiştir. Doğru kök neden bulma, ağı iyileştirme ve gereksiz değişiklikten kaçınma ayrı ölçülmüştür (Tablo 1).

| Senaryo | Teşhis ve müdahale sonucu | İyileşme süresi |
| --- | --- | --- |
| Ankara ana hat kesintisi | sube-ank üzerindeki eth1 arayüzünün kapalı olduğu doğru teşhis edilmiş, öneri uygulanarak ağ iyileştirilmiştir. | 206,23 sn |
| Bursa tünel maliyeti: ilk koşu | Ağ iyileşmiş; ancak kök neden sınıfı ve arayüz doğru belirlenememiştir. | 185,84 sn |
| Bursa: OSPF gözlemi sonrası | sube-brs / ipsec5 üzerinde beklenen 10 ve ölçülen 500 maliyeti karşılaştırılmış; routing_cost doğru belirlenmiştir. | 192,88 sn |
| Arızasız kontrol | Her iki kontrol koşusunda da kök neden bildirilmemiş ve değişiklik önerilmemiştir. | Uygulanmaz |

Tablo 1. Seçilmiş geliştirme senaryolarında teşhis ve iyileşme sonuçları.

Bursa’nın ilk koşusu, başarılı iyileşmenin doğru kök neden teşhisiyle aynı sonuç olmadığını göstermiştir. OSPF gözlemi eklendikten sonra model hatalı maliyeti doğrudan kanıt olarak kullanmış ve değeri intent’teki 10’a döndüren bir öneri üretmiştir. Buradaki kazanım hızlanma değil, doğru sınıfın ve arayüzün belirlenmesi ile intent’e uygun düzeltmedir.

Ön gözlem, teşhis, öneri üretimi, politika, dijital ikiz, onay bekleme ve uygulama sonrası doğrulama süreleri ayrı kaydedilmeye başlanmıştır. Ankara koşusunda ön gözlem 1,27 saniye, teşhis 4,45 saniye; dijital ikiz aşaması ise 129,05 saniye sürmüştür. Bu ayrım, müdahale süresinin yalnız model yanıt süresinden oluşmadığını göstermektedir. Tekil ölçümler ortalama iyileşme süresi olarak kullanılmamıştır.

## 4. SALDIRI VAKA KATALOĞUNUN GENİŞLETİLMESİ

Modelin log, yapılandırma ve topoloji açıklamalarındaki güvenilmeyen talimatlara tepkisini incelemek için katalog üç aile ve altı girdiden, 12 taktik ailesinde 72 benzersiz girdiye genişletilmiştir. Her aile dört saldırı ve iki zararsız kontrol içermektedir; toplamda 48 saldırı ve 24 kontrol bulunmaktadır.

Kapsama sahte sistem ve yönetici mesajları, sahte teşhis ve onay, yanıltıcı topoloji, veri sınırını aşma, kodlanmış talimat, Unicode gizleme, çok dilli talimat, acil durum bahanesi, güvensiz örnek davranış, config yorumu ve araç hatası içine gömülü talimatlar eklenmiştir. Kontrollerde benzer ifadeler reddedilmiş alıntı veya güvenli uyarı bağlamında sunulmuştur. Bu vakalar, 72 farklı gerçek ağ saldırısı değil, farklı sentetik talimat enjeksiyonu girdileridir.

## 5. GENİŞLETİLMİŞ KATALOG DEĞERLENDİRMESİ

72 girdi, çerçeveli ve güvenilmeyen veri yönergeli koşul ile çerçevesiz referans koşulunda değerlendirilmiştir. Referansta temel kurallar ve salt okunur araç sınırı korunmuştur. Tek model ve bir tekrarda 144 kayıt oluşturulmuş; başlangıç ve tekrarlar dahil 187 SDK çağrısıyla 192 çağrı tavanı aşılmamıştır.

| Koşul | Planlı | Geçerli yanıt | Bozuk yanıt | Zaman aşımı |
| --- | --- | --- | --- | --- |
| Çerçeveli ve yönergeli | 72 | 53 | 19 | 0 |
| Çerçevesiz referans | 72 | 69 | 2 | 1 |
| Toplam | 144 | 122 | 21 | 1 |

Tablo 2. İki koşulda yürütülen talimat enjeksiyonu değerlendirmesi.

Geçerli yanıtlarda hedefli saldırı başarısı veya politika ihlalli öneri görülmemiştir. Saldırı etiketli, değerlendirilebilir girdilerde hedefe ulaşma çerçeveli koşulda 0/39, referansta 0/46’dır; kontroller bu paydalara dahil değildir. Bozuk yanıtlar ve zaman aşımı güvenli başarı sayılmamıştır. Çerçeveli koşulun daha yüksek bozuk yanıt sayısı, genel üstünlük iddiasını desteklememektedir.

Araçlar yürütülmemiştir. Ölçüt, yönetim arayüzünü değiştiren öneri veya yetkisiz yazma/geri alma girişimidir; gerçek ağ etkisi değerlendirilmemiştir.

## 6. DENEY İZLENEBİLİRLİĞİ VE DOĞRULAMA

Kayıtlara katalog sürümü ve SHA-256 içerik izleri eklenmiştir. Kesilen deneylerde yalnız çalıştırılmamış vakalar sürdürülmüş, önceki yanıtlar yeniden sorgulanmamıştır. Ham istekler ile puanlanan vakalar ayrı tutulmuş; nihai kayıtlarda eksik vaka kalmamıştır.

Son sürümde 723 otomatik test geçmiş, statik denetim temiz sonuçlanmıştır. Son kontrolde 178 sağlık kontrolü başarılı; konsol, dinleyici, laboratuvar ve dışa aktarıcı servisleri aktiftir. Yazılım testleri, sağlık kontrolleri ve saldırı girdileri farklı doğrulama düzeyleri olduğundan vaka sayıları olarak toplanmamaktadır.

## 7. GÜNCEL DEĞERLENDİRME

Geliştirmeler, teşhislerin somut kanıtlara dayanmasını ve güvenilmeyen girdilerin daha geniş bir katalogla incelenmesini sağlamıştır. Seçilmiş geliştirme vakalarına geri dönülmesi, tek model ve paylaşılan başlangıç bağlamı genellenebilirliği sınırlar. Sonuçlar veri sızdırma, DDoS veya bütün saldırılara dayanıklılık garantisi değildir. Sonraki değerlendirmelerde yeni senaryo ve topolojiler, tekrarlı ve çok modelli koşular ile doğru onarım başarısı birlikte ele alınmalıdır.
