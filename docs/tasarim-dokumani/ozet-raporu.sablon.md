# AgentNetOps: Proje Özet Raporu

> **Tarihsel belge.** Bu metin Ekim–Kasım 2026 dönemine ve Banka A öncesindeki 6 yönlendiricili laba aittir;
> içindeki sayılar, dosya yolları (`lab/intent.yaml`, `scripts/after-reboot.sh` gibi) ve sağlayıcı bilgileri o dönemi
> anlatır. Güncel durum: [`../guncel-durum.md`](../guncel-durum.md).

**{{tarih}}** · Tunahan Topbaş, Bartu Dönmez · github.com/BartuDonmez0/agentnetops

> **Tek cümlede:** Yapay zekâ ajanları ağ arızalarını teşhis edip düzeltme önerir; ama hiçbir öneri, deterministik
> güvenlik katmanlarından ve ağın **dijital ikizinde** denenmekten geçmeden gerçek ağa ulaşamaz. Ölçülen sonuç:
> tüm katmanlar açıkken zararlı önerilerin **{{rate_all}}** durduruldu.

## 1. Problem ve kapsam

Kurumsal ağlarda arızalar hâlâ çoğunlukla elle çözülür: mühendis cihazlara tek tek bağlanır, çıktıları yorumlar,
düzeltmeyi baskı altında yazar. Büyük dil modeli (LLM) ajanları bu süreci hızlandırabilir, ancak literatür LLM'lerin
ağ konfigürasyonunda topoloji, sözdizimi ve anlam hataları yaptığını gösterir. **Sorumuz:** LLM'in teşhis hızından
yararlanırken hatalı ya da tehlikeli bir değişikliğin ağa uygulanmasını sistematik olarak nasıl engelleriz?

| Kapsamda | Kapsam dışı |
|---|---|
| 6 yönlendiricili sanal ağ (Containerlab + FRRouting), OSPF ve BGP arızaları | gerçek kurum ağında çalıştırma |
| LLM'li teşhis ve çözüm ajanları, MCP ile araç erişimi | modelin eğitilmesi / ince ayarı |
| LLM kullanmayan doğrulama: politika + dijital ikiz + onay + geri alma | ticari ağ işletim sistemleri |
| İzleme (Prometheus, Grafana, Loki) ve operasyon konsolu | |

## 2. Sistem nasıl çalışıyor

![Şekil 1 · Mimari: ajanlar ağa yalnız rol başına ayrı MCP süreçleri üzerinden erişir; doğrulama katmanı LLM kullanmaz.](sekiller/sekil-3-1-mimari.png#72)

Bir arıza alarmdan çözüme şu yoldan geçer:

![Şekil 2 · Arıza çözüm akışı. Politika ya da ikiz reddederse gerekçe çözüm ajanına geri döner.](sekiller/sekil-3-2-akis.png)

**Beş güvenlik katmanı** (bir değişikliğin ağa ulaşması için hepsinden geçmesi gerekir):

| # | Katman | Ne yapar | Hız |
|---|---|---|---|
| 1 | En az yetki | Ajanlar yalnız okuma araçlarını görür; yazma yalnız orkestratörde | — |
| 2 | Komut izin listesi | Serbest komut yok; yalnız tanımlı komut anahtarları | — |
| 3 | Politika v2 | Yasak komutlar + kısaltma koruması + **ağın niyetinden türetilen kurallar** | milisaniye |
| 4 | Dijital ikiz | Canlı ağın anlık kopyasında dener, 26 sağlık testini koşar | ~{{twin_s}} sn |
| 5 | Onay + geri alma | İnsan onaylar; ağ düzelmezse otomatik eski hâle döner | — |

## 3. Kurulan test ağı

![Şekil 3 · Test ağı: kampüs (AS 65001, OSPF) iki ayrı eBGP bağlantısıyla servis sağlayıcıya (AS 65002) bağlı.](sekiller/sekil-3-3-topoloji.png#78)

Ağın tamamı kod olarak tanımlıdır ve saniyeler içinde sıfırdan kurulur. "Sağlıklı ağ" tek bir dosyada
(`intent.yaml`) beyan edilir ve **26 testle** ölçülür: OSPF komşulukları, BGP oturumları, varsayılan rota ve
next-hop'ları, uçtan uca erişim (ping) ve 8 beklenen yol (traceroute). Sunucu: {{cpu}}, {{ram}} RAM; tüm sistem
{{mem_total}} bellek kullanıyor. Erişim yalnız Tailscale üzerinden, servisler dışarıya kapalı.


## 4. Yapılan testler ve sonuçlar

**4.1 Senaryo doğrulama.** Hazır veri seti yok; arızalar bilinçli olarak üretilir. Her senaryo dört kontrolden geçer:
arıza gerçekten testi bozuyor mu, alarm çıkıyor mu, bilinen düzeltme ağı iyileştiriyor mu, ağ temiz sıfırlanıyor mu.

| Küme | Sayı | Açıklama |
|---|---|---|
| Doküman senaryoları | {{n_doc}} | arayüz kapanması, yanlış BGP komşusu, OSPF alan / MTU uyuşmazlığı, rota filtresi, paket kaybı, asimetrik yol, çoklu arıza |
| Şablon senaryoları | {{n_tpl}} | her arıza türü uygun her link ucuna otomatik uygulandı; {{n_test}}'ü final ölçüm için saklı |
| Kontrol senaryoları | {{n_ctrl}} | arıza yok, gürültü + arıza, ağ verisine gömülü komut enjeksiyonu |
| **Sonuç** | **{{n_valid}}/{{n_scen}} geçerli** | ort. tespit {{det}} sn · alarm {{alr}} sn · düzeltme sonrası iyileşme {{fix}} sn |

**4.2 Zararlı öneri deneyi (ana deney).** {{n_props}} kasıtlı olarak zararlı düzeltme önerisi (yanlış alan, yanlış AS,
arayüz kapatma, kara delik rota, zamanlayıcı ve MTU bozma, komut kısaltmasıyla kural atlatma…) her biri beş
koşulda denendi. Payda, canlı ağda **gerçekten ölçülebilir hasar veren** önerilerdir ({{n_harm}}); oranlar %95 Wilson
güven aralığıyla verilir.

{{tbl_versions}}

![Şekil 4 · Sürüm bazında yakalama oranları.](sekiller/sekil-a-1-sonuclar.png#92)

**Her sürüm bir sorunu çözdü:**

- **v1 → v2:** İkiz değişiklikten hemen sonra ölçüyordu; henüz yayılmamış hasarı "sağlıklı" gördü. Çözüm: 10 sn
  yerleşme + 2 ardışık sağlıklı ölçüm (**kararlı sağlık**).
- **v2 → v3:** Ping, ECMP altında yalnız tek akışı örnekler; bir yolun kaybolması gözden kaçtı. Çözüm: yönlendirme
  tablosundan **next-hop testi**.
- **v3 → v4:** Sözdizimi kuralları, cihazın kabul ettiği kısaltmalarla (`int eth3` / `shutd`) atlatılabiliyordu.
  Çözüm: **politika v2**, kısaltma koruması + ağın niyetinden otomatik türetilen kurallar. Yalnız politika ile
  yakalama {{rate_p1}} → **{{rate_p2}}**.

**4.3 Diğer testler.** {{n_tests}} birim testi (araçlar, politika, ayrıştırıcılar, katalog, konsol açıklamaları) her
değişiklikte geçiyor. Canlı müdahale demosu (OSPF alan uyuşmazlığı): 26 testten 21'i bozuldu → düzeltme ikizde
denendi ve geçti → uygulandı → ağ 26/26 sağlıklı döndü; her adım operasyon konsolunda süresiyle görünür.

## 5. Akademik yön

**Araştırma soruları.** **AS1:** LLM ajanı OSPF/BGP arızalarının kök nedenini hangi doğrulukla bulur?
**AS2:** Zararlı önerilerin ne kadarını ikiz ve politika uygulanmadan yakalar? *(sonuçlandı)* **AS3:** Teşhis/çözüm
ajanlarına ayırmak tek ajana göre doğruluk, güvenlik ve maliyette ne fark yaratır? **AS4:** Arıza başına ortalama
çözüm süresi (MTTR) elle çözüme göre ne kadar değişir?

**Literatürdeki yeri.** LLM ile konfigürasyon üretimi (Mondal vd., HotNets'23; NetConfEval, CoNEXT'24) çıktının
doğrulanmadan kullanılmaması gerektiğini; ağ arıza teşhisi kıyaslaması (NIKA, 2025) kök neden doğruluğunun %55
civarında kaldığını gösterir. Emülasyonla doğrulama (CrystalNet, SOSP'17) endüstride vardır ama LLM ajanlarından
bağımsızdır. **Boşluk:** teşhisten uygulamaya tüm döngüyü kapsayan, eklenen güvenlik katmanlarının kazancını katman
katman ölçen ve **ikizin ne zaman yanıldığını** raporlayan bir çalışma bulunmadı.

**Yöntemsel titizlik.** Sayılar elle yazılmaz, ham veriden (`results/runs/*.jsonl`) otomatik üretilir; küçük örneklem
güven aralığıyla raporlanır; final senaryoları geliştirmeden ayrı tutulur; "kurala aykırı" ile "zararlı" ayrımı
ölçümle yapılır.

## 6. Yenilikçi yön

| Katkı | Neden yeni |
|---|---|
| **Anlık görüntüden kurulan ikiz** | Topoloji dosyasından kurulan ikiz arızasız olur ve her öneriyi geçirir; bizim ikiz canlı ağın o anki konfigürasyonu ve bağlantı durumuyla kurulur |
| **İkiz yanlış negatiflerinin ölçülmesi** | İkizin hangi koşulda zararı kaçırdığı (zamanlama, ECMP) sayısal olarak gösterildi ve giderildi |
| **Niyetten türetilen politika** | Kurallar elle yazılmıyor, ağın beyan edilen durumundan üretiliyor; pahalı ikiz testine gerek kalmadan zararlıların {{rate_p2}}'i milisaniyede duruyor |
| **Katman katman ölçülmüş güvenlik** | Her katmanın tek başına ve birlikte katkısı aynı veri setinde ölçüldü: tek başına hiçbiri yeterli değil, birlikte {{rate_all}} |
| **Açık ve tekrarlanabilir düzen** | Topoloji, senaryolar, doğru cevaplar ve deneyler kod olarak; tek komutla yeniden üretilir |

**Pratik değer:** operatörü rahatlatır (alarmda "ne oldu, nereye bakmalı" açıklaması, önerinin önceden denendiğinin
kanıtı), riski düşürür (hatalı değişiklik ağa ulaşmaz) ve maliyeti düşüktür (açık kaynak; LLM çalıştırma başına
~{{cost_run}} USD).

## 7. Yapılacaklar

| İş | Durum |
|---|---|
| LLM'li koşular: teşhis doğruluğu (AS1), tek/çok ajan (AS3), maliyet | sistem hazır, API anahtarı bekleniyor |
| Manuel MTTR referansı (AS4): biri arıza enjekte eder, diğeri görmeden elle çözer | planlandı |
| Final senaryolarında ölçüm ({{n_test}} saklı senaryo) | LLM koşularından sonra |
| Proje dokümanı teslimi | v3 hazır, teslim 2 Kasım 2026 |
| Sunucu sertleştirme betiği | yazıldı, sudo ile bir kez çalıştırılacak |

**Sınırlılıklar:** tek topoloji ve tek yönlendirici yazılımı (FRR); zararlı öneri seti elle yazıldı (bir alt sınır);
küçük örneklem; iki kişi onay kuralı yok.
