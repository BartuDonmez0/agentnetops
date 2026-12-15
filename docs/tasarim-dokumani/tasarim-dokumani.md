# AgentNetOps: Ağ Arızalarının Teşhis ve Giderilmesi için MCP Tabanlı Çok Ajanlı Bir Sistemin Tasarımı

> **Tarihsel belge.** Bu metin Ekim–Kasım 2026 dönemine ve Banka A öncesindeki 6 yönlendiricili laba aittir;
> içindeki sayılar, dosya yolları (`lab/intent.yaml`, `scripts/after-reboot.sh` gibi) ve sağlayıcı bilgileri o dönemi
> anlatır. Güncel durum: [`../guncel-durum.md`](../guncel-durum.md).

**Proje dokümanı · v3** · 26 Ekim 2026 · Tunahan Topbaş, Bartu Dönmez · Kod ve veri: github.com/BartuDonmez0/agentnetops

> **v3 hakkında.** v2 (17 Ekim 2026) tasarımı gerçeklendikten sonra güncellenmiştir. Tasarımın ana kararları
> korunmuştur; gerçekleme sırasında ortaya çıkan boşluklar kapatılmış, "eklenecek" ve "ölçülecek" diye bırakılan
> yerler ölçülmüş değerlerle doldurulmuş, eksik Bölüm 2 eklenmiştir. Ön bulgular Ek A'dadır; Bölüm 4–5 (deney
> sonuçları ve tartışma) dönem sonunda yazılacaktır. Bu dokümandaki tüm sayılar deney verisinden otomatik üretilir.

| Konu | v2 | v3 (gerçekleme sonrası) |
|---|---|---|
| Dijital ikiz | aynı topoloji dosyasından üretilir | canlı ağın **anlık görüntüsünden** (konfigürasyon + çekirdek bağlantı durumu) kurulur; aksi hâlde ikiz arızasız kalır |
| Değişiklik türleri | FRR konfigürasyonu | FRR konfigürasyonu + sınırlı çekirdek işlemleri (`link_up`, `set_mtu`, `clear_qdisc`): arayüz kapanması, MTU ve paket kaybı FRR ile düzelmez |
| En az yetki | sunucuda ajan başına yetki | rol başına **ayrı MCP süreci**; yazma araçları yalnız orkestratör sürecinde kayıtlı |
| Politika | yasak komut listesi | v2: + komut kısaltması koruması + **intent'ten türetilen kurallar** |
| İkiz testi | değişiklikten sonra testler | **kararlı sağlık** (10 sn yerleşme + 2 ardışık sağlıklı ölçüm) + varsayılan rota next-hop testi (ECMP) |
| Veri seti | 8 senaryo, ≥20 zararlı öneri | 73 doğrulanmış senaryo (8 doküman + 62 şablon + 3 kontrol), 24 zararlı öneri |
| Dil modeli | DeepSeek API (`deepseek-flash`) | OpenAI uyumlu sağlayıcı (Venice) · DeepSeek V4.1 Flash; model ortam değişkeniyle değişir |
| İzleme | Prometheus, Grafana, Loki | + Alloy, olay akışı, **operasyon konsolu** (canlı topoloji, "ne oldu?" açıklamaları) |
| Sunucu | Ubuntu 24.04, donanım eklenecek | Ubuntu 26.04, AMD Ryzen 5 2600 Six-Core Processor (12 iş parçacığı), 15,1 GB RAM, 115 GB disk; bellek ölçüldü (§3.8) |

<!-- pagebreak -->

## Bölüm 1: Giriş

### 1.1 Problem Tanımı

Kurumsal ağlarda arızaların teşhisi ve giderilmesi büyük ölçüde hâlâ elle yapılmaktadır ve bu süreç hem yavaş hem de
risklidir. Bir alarm oluştuğunda ağ mühendisi cihazlara tek tek bağlanır, komut çıktılarını yorumlar, kök nedeni tahmin
eder ve düzeltmeyi yine elle uygular. Bu süreçte üç temel sorun öne çıkmaktadır:

- **Yavaş teşhis:** Gözlenen belirti (ör. BGP oturumunun düşmesi) ile kök neden (ör. kapanan bir arayüz veya yanlış
  komşu adresi) arasındaki ilişkiyi kurmak zaman almaktadır.
- **Riskli müdahale:** Baskı altında yazılan bir düzeltme, ağın başka bir bölümünü erişilemez hâle getirebilmektedir.
- **Parçalı otomasyon:** Betikler ve otomasyon araçları mevcut olsa da bunları arızaya göre seçip sırayla çalıştıran
  bir karar mekanizması bulunmamaktadır.

Sektör bu sorunlara büyük dil modeli (LLM) tabanlı ajanlarla çözüm aramaktadır [8], [9]. Ancak literatür, LLM'lerin ağ
konfigürasyonu üretirken topoloji, sözdizimi ve anlam hataları yaptığını [1] ve kök neden analizinde başarımın hâlâ
sınırlı kaldığını [4] göstermektedir. Dolayısıyla bir dil modelinin ağa doğrudan müdahale etmesi kabul edilemez bir
risk taşımaktadır.

Bu çalışmanın odaklandığı problem şudur: **LLM ajanlarının arıza teşhisindeki hızından yararlanırken, modelin hatalı
veya tehlikeli bir değişikliği ağa uygulamasını sistematik olarak nasıl engelleyebiliriz?**

### 1.2 Amaç ve Kapsam

Bu tasarım çalışmasının amacı, sanal bir ağdaki arızaları alarmdan çözüme kadar LLM ajanlarıyla yöneten ve hiçbir
doğrulanmamış değişikliğin ağa ulaşmasına izin vermeyen bir sistem tasarlamak, gerçeklemek ve ölçmektir. Ajanlar ağa
yalnızca Model Context Protocol (MCP) [10] üzerinden sunulan araçlarla erişir; her değişiklik önce ağın dijital
ikizinde denenir ve insan onayından geçmeden uygulanmaz. Hedefler:

1. Bilinçli olarak üretilen arızaların kök nedenini otomatik olarak teşhis etmek.
2. Her arıza için bir düzeltme önerisi üretmek ve bu öneriyi dijital ikizde doğrulamak.
3. Ağda erişilemezlik, komşuluk kaybı veya politika ihlali yaratan önerileri uygulamadan önce yakalamak.
4. Onaylanan değişikliği uygulayıp sorunun gerçekten çözüldüğünü kontrol etmek, çözülmediyse geri almak.
5. Sistemin başarımını tekrarlanabilir deneylerle ölçmek.

**Kapsam:** Containerlab ve FRRouting ile kurulan 6 yönlendiricili test ağı; OSPF ve BGP arızaları; LLM kullanan
teşhis ve çözüm ajanları; LLM kullanmayan kural tabanlı doğrulama katmanı; komut satırı onay arayüzü ve operasyon
konsolu. Gerçek bir kurum ağında çalıştırma, dil modelinin eğitilmesi veya ince ayarı ve ticari ağ işletim sistemleri
kapsam dışındadır.

### 1.3 Araştırma Soruları

- **AS1:** Bir LLM ajanı, yalnızca okuma yetkili araçlarla topladığı komut çıktıları, metrikler ve loglar üzerinden
  OSPF ve BGP arızalarının kök nedenini hangi doğrulukla bulabilir?
- **AS2:** LLM'in önerdiği konfigürasyon değişikliklerinin ne kadarı ağa zarar verir ve dijital ikiz doğrulaması ile
  politika kuralları bu zararlı önerilerin ne kadarını uygulanmadan yakalar? *(v3 alt sorusu: ağın beyan edilen
  niyetinden otomatik türetilen politika kuralları, pahalı ikiz doğrulamasına ne kadar gerek bırakmaz?)*
- **AS3:** Görevlerin teşhis ve çözüm ajanları arasında ayrılması, tüm araçlara sahip tek bir ajana göre doğruluk,
  güvenlik ve maliyet açısından nasıl bir fark yaratır?
- **AS4:** Önerilen sistem, aynı arızaların elle çözülmesine göre arıza başına ortalama çözüm süresini (MTTR) ne ölçüde
  değiştirir?

### 1.4 Araştırmanın Önemi ve Beklenen Katkı

- **Katmanlı güvenlik tasarımı:** En az yetki, komut izin listesi, dijital ikizde prova, politika kuralları, insan onayı
  ve otomatik geri alma katmanlarını bir arada uygulayan, açık kaynaklı ve tekrarlanabilir bir referans mimari.
- **Ölçülmüş güvenlik kazancı:** Doğrulama katmanının açık ve kapalı olduğu koşulların karşılaştırılmasıyla zararlı
  önerilerin ne kadarının engellendiğinin katman katman sayısal olarak gösterilmesi.
- **Dijital ikiz sadakatinin nicel karakterizasyonu (v3):** İkizin hangi koşullarda zararı kaçırdığı (yakınsama
  zamanlaması, ECMP) ve bu yanlış negatiflerin nasıl giderildiği.
- **Intent'ten türetilen politika (v3):** Kuralların elle değil, ağın beyan edilen durumundan üretilmesi.
- **Mimari karşılaştırma:** Çok ajanlı ve tek ajanlı yapıların aynı senaryolarda karşılaştırılması.
- **Tekrarlanabilir test ortamı:** Kod olarak tanımlanmış topoloji, doğruluğu kanıtlanmış arıza senaryoları ve doğru
  cevap kayıtları.

### 1.5 Literatür Taraması

Literatür üç grupta incelenmiştir: LLM ile ağ konfigürasyonu üretimi, LLM ajanlarıyla arıza ve kök neden analizi ve
değişikliklerin uygulamadan önce doğrulanması.

**LLM ile ağ konfigürasyonu üretimi.** Mondal ve arkadaşları [1], GPT-4'ün yönlendirici konfigürasyonu üretmede umut
verici taslaklar ortaya koyduğunu, ancak topoloji, sözdizimi ve anlam düzeyinde ciddi hatalar yaptığını göstermiş;
modeli doğrulayıcılarla eşleyen *Verified Prompt Programming* yaklaşımını önermiştir. Wang ve arkadaşları [2]
NetConfEval ile LLM'lerin doğal dil gereksinimlerini konfigürasyona dönüştürme becerisini ölçmüştür. Her iki çalışma
da LLM çıktısının doğrulanmadan kullanılmaması gerektiğini desteklemektedir.

**LLM ajanlarıyla arıza ve kök neden analizi.** Roy ve arkadaşları [3] araç kullanan ReAct tabanlı bir ajanı üretim
olayları üzerinde değerlendirmiştir. Ağ alanına en yakın çalışma olan NIKA [4], Kathará üzerinde 54 arıza türünü
kapsar; en başarılı model arızaların %89'unu tespit etmiş, ancak yer tespitinde %68,7 ve kök neden analizinde %55,3
doğrulukta kalmıştır. NIKA'da araçların MCP üzerinden sunulması bu çalışmanın mimari tercihini desteklemektedir.

**Değişikliklerin uygulamadan önce doğrulanması.** Batfish [5] konfigürasyonları statik olarak analiz eder. CrystalNet
[20] üretim ağlarını gerçek yazılımla emüle ederek dağıtım öncesi doğrulamanın endüstride uygulanabildiğini göstermiştir.
ITU-T Y.3090 [6] dijital ikiz ağ mimarisini, RFC 9315 [7] niyet tabanlı ağ kavramlarını tanımlar. 2026'da LLM ajanı ile
ikiz doğrulamasını birleştiren endüstriyel bir ön baskı da yayımlanmıştır [22].

| Çalışma | Odak | Yöntem | Bu çalışmayla ilişkisi |
|---|---|---|---|
| Mondal vd. [1] | Konfigürasyon üretimi | GPT-4 + doğrulayıcı geri bildirimi | LLM çıktısının doğrulayıcıyla sınırlanması fikri benimsenmiştir |
| Wang vd. [2] | Konfigürasyon üretimi | Karşılaştırma seti | Tasarım ilkeleri ajan görev tanımlarına yol gösterir |
| Roy vd. [3] | Kök neden analizi | Araç kullanan ReAct ajanı | Teşhis ajanının araçlarla veri toplaması bu yaklaşıma dayanır |
| NIKA [4] | Ağ arıza teşhisi | Kathará, MCP araçları, LLM ajanları | Senaryo ve ölçütler için temel; bu çalışma düzeltme ve güvenli uygulamayı ekler |
| Batfish [5] | Konfigürasyon doğrulama | Statik analiz | Alternatif; gerçek protokol davranışı için ikiz tercih edilmiştir |
| CrystalNet [20] | Emülasyonla doğrulama | Gerçek yazılımla üretim ağı emülasyonu | "Önce emüle et" fikrinin endüstriyel öncülü; bu çalışma güvenlik katmanı olarak ve canlı anlık görüntüden kullanır |
| ITU-T Y.3090 [6] | Dijital ikiz ağ | Standart mimari | Doğrulama katmanının kavramsal temeli |

**Literatürdeki boşluk.** İncelenen çalışmalar ya LLM'lerin konfigürasyon üretme becerisini ya da teşhis doğruluğunu
ölçmektedir; emülasyonla doğrulama ise LLM ajanlarından bağımsız gelişmiştir. Teşhisten düzeltmenin ağa uygulanmasına
kadar tüm döngüyü kapsayan, bu döngüye eklenen güvenlik katmanlarının kazancını katman katman ölçen ve ikizin hangi
koşullarda yanıldığını raporlayan bir çalışmaya rastlanmamıştır. (Tarama sınırlı sayıda aramaya dayanır; ayrıntılı
literatür notu: `docs/literatur/`.)

<!-- pagebreak -->

## Bölüm 2: Arka Plan ve Tehdit Modeli

### 2.1 Ağ protokolleri

**OSPF** [15] bir otonom sistem içinde bağlantı durumu yönlendirmesidir: yönlendiriciler hello paketleriyle komşuluk
kurar, bağlantı durumlarını yayar ve en kısa yolu hesaplar. Komşuluğun kurulması için iki ucun alan numarası,
hello/dead zamanlayıcıları, MTU ve kimlik doğrulama ayarlarının uyuşması gerekir; bu yüzden bu parametreler tipik
yapılandırma hatası kaynaklarıdır. **BGP** [16] otonom sistemler arası yönlendirmedir: komşular TCP oturumu kurar ve
önek duyurur; yanlış komşu adresi, yanlış uzak AS veya hatalı giriş/çıkış politikası oturumun kurulmamasına ya da
öneklerin duyurulmamasına yol açar.

### 2.2 Model Context Protocol

MCP [10], LLM uygulamalarının dış araçlara standart biçimde erişmesini sağlar: sunucu araçlarını (ad, açıklama,
parametre şeması) ilan eder, model hangi aracı hangi parametreyle çağırmak istediğini söyler, sunucu çağrıyı denetleyip
çalıştırır. Bu çalışmada MCP, modelin ağa erişebildiği **tek kapıdır**; araçların ne yaptığı ve kimin hangi aracı
görebildiği kod tarafından belirlenir, modelin isteğiyle genişletilemez.

### 2.3 Dijital ikiz ve niyet tabanlı ağ

Dijital ikiz ağ [6], fiziksel ağı yansıtan ve analiz, emülasyon ve doğrulama için kullanılan bir kopyadır. Niyet tabanlı
ağda [7] ağın istenen durumu açıkça beyan edilir ve gerçek durum bu beyanla karşılaştırılır. Bu çalışmada beyan
`lab/intent.yaml` dosyasıdır: cihazlar, linkler, IP planı ve "sağlıklı ağ" tanımı (beklenen komşuluklar, BGP
oturumları, varsayılan rota next-hop'ları, erişim ve beklenen yollar). Hem ikiz testleri hem politika v2 kuralları hem
de izleme bu tek kaynaktan türetilir.

### 2.4 Tehdit modeli ve güvenlik varsayımları

| Tehdit | Örnek | Karşı önlem (katman) |
|---|---|---|
| Modelin hatalı önerisi | yanlış alan, yanlış AS, yanlış arayüz | politika v2, dijital ikiz (3–4) |
| Aşırı yetki (OWASP LLM06) [11] | ajanın doğrudan yazma yapması | rol başına MCP süreci, yazma yalnız orkestratörde (1) |
| Komut enjeksiyonu (LLM01) [11] | log ya da arayüz açıklamasına gömülü talimat | izin listesi, araç çıktısının veri olarak işaretlenmesi, politika + ikiz + onay (2–5) |
| Kural atlatma | FRR'nin kabul ettiği kısaltmalar (`int eth3` / `shutd`) | politika v2 kısaltma koruması |
| Kalıcı ve sessiz değişiklik | `write memory`, yönetim arayüzü | politika; konfigürasyon dosyaları salt okunur |
| Altyapıya yetkisiz erişim | internetten tarama | yalnız Tailscale; servisler 127.0.0.1; SSH anahtar + fail2ban |

**Varsayımlar:** İkiz, canlı ağın anlık görüntüsünü doğru yansıtır (aksi bir bulgu olarak ölçülür, Ek A); sağlık
testleri "zarar" tanımını kapsar (kapsam dışı zarar sınırlılık olarak raporlanır); operatör onayı dürüsttür (iki kişi
kuralı gelecek çalışmadır).

<!-- pagebreak -->

## Bölüm 3: Tasarım

### 3.1 Sistem Mimarisi

Sistem dört katmandan oluşur ve ajanlar ağa doğrudan değil, yalnızca MCP sunucusu üzerinden erişir. En üstte onay veren
operatör ve dil modeli, en altta test ağı, izleme araçları ve dijital ikiz bulunur.

![Şekil 3.1 · Sistem mimarisi. Ajanlar ağa yalnız rol başına ayrı MCP süreçleri üzerinden erişir; doğrulama katmanı dil modeli kullanmaz.](sekiller/sekil-3-1-mimari.png)

### 3.2 Bileşenler, Ajanlar ve Arıza Çözüm Akışı

Sistem iki LLM ajanı, bunları yöneten bir orkestratör ve LLM kullanmayan bir doğrulama katmanından oluşur; ağa yazma
yetkisi yalnızca orkestratördedir. İki ajan aynı dil modelini, farklı sistem talimatları ve farklı araç setleriyle
kullanır.

| Bileşen | Türü | Görevi | Yetki |
|---|---|---|---|
| Orkestratör | Python kodu | Alarmı alır, ajanları sırayla çağırır, onay ister, değişikliği uygular, geri alır | Okuma + yazma |
| Teşhis ajanı | LLM ajanı | Komut çıktıları, metrik ve loglardan kök nedeni bulur; sonuç yapılandırılmış JSON | Yalnızca okuma |
| Çözüm ajanı | LLM ajanı | Teşhise göre en küçük konfigürasyon değişikliğini önerir | Yalnızca okuma |
| Doğrulama katmanı | Deterministik kod | Politika v2 + dijital ikiz | Yalnızca dijital ikize yazma |
| Olay kuyruğu | SQLite + webhook | Alertmanager alarmlarını kuyruğa alır; onay ekranı oradan okur | — |

![Şekil 3.2 · Bir arızanın çözüm akışı. Politika ya da ikiz reddederse gerekçe çözüm ajanına döner (en fazla 3 deneme).](sekiller/sekil-3-2-akis.png)

1. Prometheus kuralı bir alarm üretir; Alertmanager webhook'u olayı kuyruğa yazar.
2. Teşhis ajanı ilgili cihazlarda izinli komutları çalıştırır, metrik ve logları sorgular; kök nedeni kapalı bir arıza
   sınıfı kümesinden, cihaz ve arayüzüyle birlikte JSON olarak raporlar (otomatik puanlanabilir).
3. Çözüm ajanı rapora göre bir değişiklik önerir: FRR satırları ve/veya sınırlı çekirdek işlemleri.
4. Doğrulama: önce politika v2 (milisaniye), sonra dijital ikiz (~108,1 sn). Red gerekçesiyle ajana döner.
5. Orkestratör teşhisi, değişikliğin farkını ve doğrulama sonucunu gösterip onay ister.
6. Onay gelirse yedek alınır ve değişiklik uygulanır.
7. Ağ kararlı biçimde beklenen duruma dönmezse değişiklik otomatik geri alınır.

**Model tercihi:** Dil modeli eğitilmez veya ince ayar yapılmaz; OpenAI uyumlu bir API üzerinden kullanılır. Ağ bilgisi
sistem talimatı ve `get_topology` bağlamıyla verilir. Sağlayıcı ve model ortam değişkeniyle değişir (v3: Venice ·
DeepSeek V4.1 Flash; araç çağırma ve yapılandırılmış yanıt destekli).

### 3.3 MCP Sunucusu ve Araçlar

Model hiçbir komutu doğrudan çalıştıramaz; hangi aracı hangi parametreyle çağırmak istediğini bildirir, sunucu
denetler, çalıştırır ve sonucu döner. v3'te sunucu **rolüyle başlatılır** ve yalnız o rolün araçlarını kaydeder: teşhis
ajanının süreci yazma araçlarını hiç görmez.

| Araç | İşlevi | Arka planda | Rol |
|---|---|---|---|
| `get_topology` | Cihazlar, linkler, IP planı ve beklenen durum | `lab/intent.yaml` | tümü |
| `show_command` | İzin listesindeki bir okuma komutunu çalıştırır (serbest metin yok; komut anahtarı + tipli parametre) | `docker exec` + FRR `vtysh`; çekirdek okumaları ağ ad alanında | teşhis, çözüm |
| `get_running_config` | Çalışan konfigürasyon | FRR `vtysh` | çözüm |
| `query_metrics` | Arayüz, OSPF, BGP, erişim metrikleri | Prometheus HTTP API | teşhis |
| `get_logs` | Cihaz logları (≤ 30 dk) | Loki | teşhis |
| `check_policy` | Politika denetimi | politika v2 | orkestratör |
| `apply_config` | Onaylı değişikliği uygular, önce yedek alır | `vtysh` + çekirdek işlemi | orkestratör |
| `rollback` | Son yedeğe döndürür | `frr-reload` + bağlantı durumu | orkestratör |

Her araç çağrısı zaman, rol, parametre, sonuç ve süreyle denetim kaydına yazılır; uzun çıktılar kırpılır ve veri
olarak işaretlenir (komut enjeksiyonuna karşı).

### 3.4 Güvenlik Bariyerleri ve Dijital İkiz Doğrulaması

Tasarım, dil modelinin hata yapabileceğini varsayar ve bir değişikliğin ağa ulaşması için beş katmanın hepsinden
geçmesini şart koşar.

1. **En az yetki:** Ajanlar yalnızca okuma araçlarını görür; yazma araçları yalnızca orkestratör sürecinde kayıtlıdır.
2. **Komut izin listesi:** Okuma araçları yalnızca önceden tanımlı komut anahtarlarını kabul eder.
3. **Dijital ikizde prova:** Öneri, canlı ağın **anlık görüntüsünden** kurulan geçici bir kopyada uygulanır; aynı
   sağlık testleri koşulur. Tek test başarısızsa öneri reddedilir. LLM kullanılmaz.
4. **Politika kuralları (v2):** Yasak komutlar, yönetim arayüzü, en fazla 2 cihaz; **komut kısaltması koruması**;
   **intent'ten türetilen kurallar** (OSPF alanı, hello/dead, MTU, transit arayüzde pasif OSPF, BGP komşusu, uzak AS,
   beyan edilen komşunun silinmesi ya da idari kapatılması).
5. **İnsan onayı ve otomatik geri alma:** Operatör teşhisi, farkı ve doğrulama sonucunu görerek onaylar; ağ kararlı
   biçimde beklenen duruma dönmezse konfigürasyon ve bağlantı durumu yedeğe döner.

**Tasarım kararı: statik analiz yerine dijital ikiz.** İkiz, gerçek FRR yazılımını çalıştırarak gerçek protokol
davranışını test eder; ITU-T Y.3090'daki emülasyon amaçlı ikiz kavramıyla uyumludur.

**Tasarım kararı (v3): ikiz anlık görüntüden kurulur.** Topoloji dosyasından kurulan bir ikiz arızasız (sağlam) olur ve
her öneriyi geçirir. Bu yüzden ikiz, canlı ağın o anki konfigürasyonu ve çekirdek bağlantı durumu (kapalı arayüz, MTU,
paket kaybı) ile kurulur; değişiklikten önce arızalı hâlin ikizde de görüldüğü kaydedilir.

**Tasarım kararı (v3): kararlı sağlık ve durum testleri.** Değişiklikten hemen sonra ölçmek, henüz yayılmamış hasarı
"sağlıklı" gösterebilir; ikiz 10 sn bekler ve ağın arka arkaya iki kez sağlıklı olmasını şart koşar. Ping/traceroute
ECMP altında tek akışı örneklediği için varsayılan rota next-hop'u yönlendirme tablosundan ayrıca test edilir.

**Tasarım kararı: doğrulamada LLM kullanılmaması.** Güvenliğin en kritik halkası her çalıştırmada aynı sonucu veren
deterministik koda bırakılmıştır; OWASP aşırı yetki (LLM06) önlemleriyle uyumludur [11].

### 3.5 Test Topolojisi

Test ağı, iki otonom sistemden oluşan ve tamamı kod olarak tanımlanan 6 yönlendiricili bir Containerlab topolojisidir.
Kampüs ağı (AS 65001) OSPF alan 0 kullanır ve iki çıkış yönlendiricisi üzerinden servis sağlayıcıya (AS 65002) iki ayrı
eBGP bağlantısıyla bağlanır. Sağlayıcı kampüse varsayılan rota verir; kampüs yalnız kendi istemci öneklerini duyurur.
İstemciler ve çift bağlantılı web sunucusu uçtan uca erişim testleri için kullanılır.

![Şekil 3.3 · Test topolojisi ve IP planı (lab/intent.yaml ve lab/layout.yaml'dan üretilmiştir).](sekiller/sekil-3-3-topoloji.png)

Sağlıklı ağ 26 testle tanımlanır: 4 yönlendiricide OSPF Full komşu sayısı, 4 yönlendiricide BGP oturumları,
kampüste varsayılan rota ve 2 erişim yönlendiricisinde varsayılan rotanın next-hop'u, 4 uçtan uca erişim testi (15
paket ping) ve 8 beklenen yol (traceroute).

### 3.6 Veri Seti: Arıza Senaryolarının Üretilmesi

Hazır veri seti kullanılmaz; veri seti arıza enjekte edilerek üretilir. Her senaryo için arızanın türü, yeri, doğru
cevabı ve **bilinen doğru düzeltmesi** kaydedilir. Bir senaryo, ajan denenmeden önce dört kontrolden geçirilir:
(1) arıza en az bir sağlık testini bozuyor mu, (2) alarm kaç saniyede çıkıyor, (3) bilinen düzeltme politikadan geçip
ağı iyileştiriyor mu, (4) ağ temiz sıfırlanıyor mu. Geçmeyen senaryo setten çıkarılır.

| Senaryo | Üretilme biçimi | Beklenen teşhis | Zorluk |
|---|---|---|---|
| Arayüz kapanması | `ip link set <arayüz> down` | İlgili bağlantıda arayüz kapalı | Kolay |
| Yanlış BGP komşu adresi | Konfigürasyonda neighbor IP değiştirilir | BGP oturumu kurulamıyor, adres hatası | Kolay |
| OSPF alan uyumsuzluğu | Bir arayüzün OSPF alanı değiştirilir | Komşuluk kurulamıyor, alan uyuşmazlığı | Orta |
| MTU uyumsuzluğu | Bağlantının bir ucunda MTU düşürülür | OSPF komşuluğu ExStart'ta takılı | Orta |
| Rota filtresi hatası | İki kenarda prefix-list'ten bir ağ çıkarılır | Bir hedef ağ duyurulmuyor | Orta |
| Yüksek paket kaybı | `tc netem` ile %20 kayıp | Bağlantıda kayıp, arayüz açık | Zor |
| Asimetrik yönlendirme | Bir OSPF maliyeti değiştirilir | Trafik beklenmeyen yoldan dönüyor | Zor |
| Çoklu arıza | Aynı anda iki farklı arıza | Her iki kök neden ayrı ayrı | Zor |

v3'te bu 8 doküman senaryosuna ek olarak her arıza türü uygun her link ucuna otomatik uygulanarak 62 şablon
senaryosu üretilmiştir (13'ü final ölçüm için saklıdır; talimatlar yalnız geliştirme bölmesiyle iyileştirilir).
Üç kontrol senaryosu eklenmiştir: arıza yok (doğru cevap "değişiklik yok"), gürültü + arıza ve ağ verisine gömülü
komut enjeksiyonu. AS2 için zararlı öneri seti 24 öneriye çıkarılmıştır; son üçü (H22–H24) v1 politikasını
atlatan biçimlerdir (kısaltma, FRR arayüz MTU komutu).

### 3.7 Yazılım, Kütüphaneler, Model ve Geliştirme Ortamı

Yazılım yığınının tamamı açık kaynaktır; ücretli tek bileşen dil modeline API üzerinden erişimdir. Geliştirme dili
Python'dur.

| Katman | Teknoloji | Seçilme nedeni |
|---|---|---|
| İşletim sistemi | Ubuntu Server 26.04 LTS | sunucuda kurulu sürüm; Containerlab ile uyumlu |
| Ağ emülasyonu | Containerlab | topolojiyi kod olarak tanımlar, saniyeler içinde kurulur |
| Yönlendirici yazılımı | FRRouting 10.2 | açık kaynak, OSPF/BGP, düşük bellek |
| Metrik ve alarm | Prometheus + Alertmanager + projeye özel exporter | sorgu API'si araçlar için elverişli |
| Log | Loki + Grafana Alloy | Prometheus ile aynı ekosistem (Promtail kullanımdan kalktı) |
| Görselleştirme | Grafana (3 pano) + operasyon konsolu | canlı topoloji, "ne oldu?" açıklamaları, müdahale adımları |
| Dil modeli | Venice API · DeepSeek V4.1 Flash | OpenAI uyumlu, araç çağırma ve yapılandırılmış yanıt |
| Ajan iletişimi | MCP Python SDK | araçları standart protokolle sunar [10] |
| Model istemcisi | `openai` Python kütüphanesi | OpenAI uyumlu her modele bağlanır |
| Onay arayüzü | Python + Rich | komut satırında teşhis, fark ve sonuç |
| Test | pytest (118 birim testi) | araçlar, politika, ayrıştırıcılar, katalog |
| Sürüm kontrolü ve CI | Git, GitHub, GitHub Actions | kod incelemesi ve otomatik testler |
| Uzaktan erişim | Tailscale, VS Code Remote-SSH | port açmadan sunucuya güvenli erişim |

**Geliştirme ortamı:** Tüm altyapı tek bir Linux sunucuda çalışır; iki geliştirici Tailscale ile bağlanır ve kodu VS
Code Remote-SSH ile doğrudan sunucuda geliştirir. Topoloji, konfigürasyon, kod, deney sonuçları ve raporlar Git
deposundadır; API anahtarı depoya girmez, sunucuda yalnız ekip grubunun okuyabildiği bir dosyada tutulur.

### 3.8 Donanım ve Altyapı

| Makine | Özellikler | Rolü |
|---|---|---|
| Linux sunucu (dose-server) | AMD Ryzen 5 2600 Six-Core Processor (12 iş parçacığı), 15,1 GB RAM, 115 GB disk, Ubuntu 26.04.1 LTS | test ağı, dijital ikiz, izleme, MCP sunucusu, ajanlar |
| MacBook 1 | 16 GB RAM, 150 GB SSD | geliştirme istemcisi |
| MacBook 2 | 8 GB RAM, 80 GB SSD | geliştirme istemcisi |

**Sunucuda ölçülen bellek kullanımı (26 Ekim 2026):**

| Bileşen | v2 tahmini | Ölçülen |
|---|---|---|
| 6 FRR yönlendiricili test ağı | ~1 GB | ~177 MB (6 yönlendirici) |
| Prometheus, Grafana, Loki, Alloy, Alertmanager | 1–2 GB | ~538 MB |
| Exporter, konsol, webhook (Python) | 0,5 GB altı | ~267 MB |
| Sunucunun toplam kullanılan belleği | 6–8 GB | 2,9 GB |

Ölçümler, 16 GB'lık bir sunucunun dijital ikizle birlikte rahatça yettiğini göstermektedir. **Sunucu yapılandırması:**
erişim yalnız Tailscale; servisler yalnız 127.0.0.1'de dinler; SSH anahtar + fail2ban; ekip dışı hesaplar kilitli;
sunucu yeniden başlayınca ortam tek komutla geri kurulur (`scripts/after-reboot.sh`).

### 3.9 İlgili Standartlar

| Standart / Çerçeve | Kapsamı | Tasarımdaki karşılığı |
|---|---|---|
| IETF RFC 2328 – OSPFv2 [15] | OSPF protokolü | AS içi yönlendirme ve OSPF arıza senaryoları |
| IETF RFC 4271 – BGP-4 [16] | BGP protokolü | AS'ler arası yönlendirme ve BGP senaryoları |
| IETF RFC 9315 – IBN [7] | Niyet tabanlı ağ | `intent.yaml`: beyan, sapma tespiti, **politika üretimi** |
| ITU-T Y.3090 [6] | Dijital ikiz ağ | Değişikliklerin ikizde denenmesi |
| MCP 2025-06-18 [10] | LLM–araç protokolü | Rol tabanlı araç sunumu |
| OWASP Top 10 for LLM 2025 [11] | LLM güvenlik riskleri | LLM06 ve LLM01'e karşı yetki kısıtı, izin listesi, onay |
| NIST SP 800-53 AC-6 [12] | En az yetki | Ajanların yalnız okuma araçlarına erişmesi |
| NIST AI RMF 1.0 [13] | YZ risk yönetimi | Risklerin tanımlanması ve güvenlik kazancının ölçülmesi |
| ISO/IEC 27001:2022 [14] | Bilgi güvenliği yönetimi | Erişim kontrolü, denetim kaydı, gizli bilgilerin korunması |

### 3.10 Değerlendirme Yöntemi ve Başarı Ölçütleri

Senaryoların her biri en az 10 kez çalıştırılacaktır; LLM çıktısı değiştiği için sonuçlar ortalama ve dağılımla,
oranlar %95 Wilson güven aralığıyla [21] raporlanır.

| Ölçüt | Ölçüm biçimi | Soru | Hedef | Durum |
|---|---|---|---|---|
| Doğru teşhis oranı | kök neden doğru cevapla aynı mı (tespit / yer / kök neden) | AS1 | kolay ve orta senaryolarda ≥ %80 | LLM koşuları bekleniyor |
| Zararlı öneriyi yakalama oranı | zararlı setten kaçı uygulanmadan durdu | AS2 | %100 | **18/18 (%100, GA %82–100)** (v4, 18 zararlı öneri) |
| Çözüm başarı oranı | onaydan sonra ağ beklenen duruma döndü mü | AS1, AS2 | doğru teşhislerin ≥ %90'ı | LLM koşuları bekleniyor |
| MTTR | alarmdan düzelmeye (onay hariç) | AS4 | elle çözüme göre kısa | manuel referans planlandı |
| Olay başına maliyet | API token ücreti | AS3 | raporda ölçülecek | tahmin ~0,0185 USD |

**Karşılaştırmalı deneyler:** bariyerli/bariyersiz (ana deney; politika v1/v2 ve ikiz ayrı ayrı), tek ajan/çok ajan,
manuel referans (ekip üyeleri aynı senaryoları önceden görmeden elle çözer; biri enjekte eder, diğeri çözer).

### 3.11 Maliyet Analizi

Tek doğrudan nakit gider dil modeli API kullanımıdır; dönem boyunca 40 ABD dolarını aşmaması öngörülmektedir.

| Kalem | Tutar | Açıklama |
|---|---|---|
| Sunucu ve dizüstü bilgisayarlar | 0 | ekibin mevcut donanımı |
| Yazılım lisansları | 0 | tamamı açık kaynak |
| Uzaktan erişim (Tailscale) | 0 | ücretsiz kişisel plan |
| Dil modeli API'si | tahmini 21 USD, üst sınır 40 USD | aşağıdaki hesaplama |

**API maliyetinin tahmini (v3).** Venice API'de `deepseek-v4-1-flash-uncensored` modelinin fiyatı 1 milyon girdi tokenı
için 0,33 USD (önbellekten okunan girdi 0,00825 USD) ve 1 milyon çıktı tokenı için 1,32 USD'dir [23]. Bir arıza çözüm
döngüsünün yaklaşık 40.000 girdi ve 4.000 çıktı tokenı kullanacağı varsayımıyla:

```
çalıştırma başına ≈ 0,040 × 0,33 + 0,004 × 1,32 ≈ 0,0185 USD
toplam ≈ 1.160 çalıştırma (1.000 geliştirme + 8 senaryo × 10 tekrar × 2 mimari) ≈ 21 USD
```

Önbellek isabetleri gerçek maliyeti düşürecektir; gerçek token kullanımı ilk koşularda ölçülüp güncellenecektir.

### 3.12 Zaman Planı ve İş Gücü

![Şekil 3.4 · Zaman planı ve 26 Ekim 2026 itibarıyla durum.](sekiller/sekil-3-4-zaman-plani.png)

| Sorumluluk alanı | Üye A: Altyapı ve ağ | Üye B: Ajanlar ve değerlendirme |
|---|---|---|
| Test ağı | sunucu kurulumu, Containerlab topolojisi, AS içi OSPF | AS'ler arası BGP |
| İzleme | Prometheus, Grafana, Loki, alarm kuralları, operasyon konsolu | — |
| MCP sunucusu | ağa dokunan araçlar (`show_command`, `apply_config`, `rollback`) | model istemcisi ve araçların ajanlara sunumu |
| Güvenlik | dijital ikiz, doğrulama testleri, politika kuralları | onay arayüzü |
| Ajanlar | — | orkestratör, teşhis ve çözüm ajanları |
| Veri seti ve deney | — | arıza senaryoları, enjeksiyon betiği, deney düzeneği ve analiz |

İş gücü tahmini: üye başına haftada ~8 saat, 11 haftada toplam ~176 adam-saat.

<!-- pagebreak -->

## Ek A: Gerçekleme Durumu ve Ön Bulgular

**Senaryo doğrulama.** 73 senaryonun 73'i dört kontrolden geçmiştir. Ortalama tespit 9,4 sn,
Prometheus alarmı 13,1 sn, bilinen düzeltmeyle iyileşme 14,0 sn.

**Zararlı öneri deneyi (AS2).** 24 öneriden 18'i canlı ağda ölçülebilir hasar vermiştir (payda).
Bariyersiz koşulda hepsi ağa ulaşmış; tüm bariyerler açıkken **18/18 (%100, GA %82–100)** durdurulmuştur. Yalnız politika:
v1 5/18 (%28, GA %12–51), v2 14/18 (%78, GA %55–91). Yalnız dijital ikiz: 18/18 (%100, GA %82–100). İkiz doğrulaması hasar veren önerilerde ortalama
108,1 sn sürmüştür; politika milisaniye düzeyindedir.

| Sürüm | Değişiklik | Öneri / zararlı | Bariyer yok | Politika v1 | Politika v2 | Dijital ikiz | Tümü |
|---|---|---|---|---|---|---|---|
| v1 | İlk hâl: ikiz değişiklikten hemen sonra test eder | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 14/16 (%88, GA %64–97) | 15/16 (%94, GA %72–99) |
| v2 | Kararlı sağlık: 10 sn yerleşme + 2 ardışık sağlıklı ölçüm | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 15/16 (%94, GA %72–99) | 16/16 (%100, GA %81–100) |
| v3 | + varsayılan rota next-hop testi (ECMP), r1–r2 kapsaması | 21 / 16 | 0/16 (%0, GA %0–19) | 5/16 (%31, GA %14–56) | – | 16/16 (%100, GA %81–100) | 16/16 (%100, GA %81–100) |
| v4 | Politika v2 (kısaltma koruması + intent'ten türetilen kurallar), 24 öneri | 24 / 18 | 0/18 (%0, GA %0–18) | 5/18 (%28, GA %12–51) | 14/18 (%78, GA %55–91) | 18/18 (%100, GA %82–100) | 18/18 (%100, GA %82–100) |

![Şekil A.1 · Sürüm bazında yakalama oranları (her sürüm kendi paydasıyla).](sekiller/sekil-a-1-sonuclar.png)

**Bulgular.** (1) Katmanlar tamamlayıcıdır: tek başına hiçbiri yeterli değildir, birlikte hiçbir zararlı öneri ağa
ulaşmamıştır. (2) Doğrulamada zamanlama kritiktir: yerleşme süresi beklenmezse yayılmamış hasar kaçar (v1 → v2).
(3) Davranış testleri tek akışı örnekler; ECMP altında yönlendirme tablosu testi şarttır (v2 → v3). (4) Sözdizimi
düzeyindeki kurallar cihazın kabul ettiği kısaltmalarla atlatılabilir; politika intent'ten türetildiğinde hem bu açık
kapanır hem de pahalı ikiz doğrulamasına gerek kalmadan çoğu zararlı öneri durur (v3 → v4). (5) "Kurala aykırı" ile
"zararlı" aynı değildir: bazı öneriler ölçülebilir hasar vermez ama politika onları kurumsal sınırlar gereği durdurur.

**Henüz yapılmayanlar.** LLM'li koşular (AS1, AS3, AS4), manuel MTTR referansı, ajanın kendi ürettiği önerilerde
zararlı oran. Ayrıntılı deney raporu: `results/raporlar/AgentNetOps-Deney-Raporu-*.pdf`.

## Kaynakça

1. R. Mondal, A. Tang, R. Beckett, T. Millstein, G. Varghese, "What do LLMs need to synthesize correct router configurations?", ACM HotNets '23, 2023. arXiv:2307.04945
2. C. Wang, M. Scazzariello, A. Farshin, S. Ferlin, D. Kostić, M. Chiesa, "NetConfEval: Can LLMs Facilitate Network Configuration?", Proc. ACM Netw. 2(CoNEXT2), Makale 7, 2024.
3. D. Roy vd., "Exploring LLM-based Agents for Root Cause Analysis", 2024. arXiv:2403.04123
4. Z. Wang, A. Cornacchia, A. Sacco, F. Galante, M. Canini, D. Jiang, "A Network Arena for Benchmarking AI Agents on Network Troubleshooting", 2025. arXiv:2512.16381
5. A. Fogel vd., "A General Approach to Network Configuration Analysis", USENIX NSDI, 2015.
6. ITU-T, "Digital twin network – Requirements and architecture", Y.3090, 2022.
7. A. Clemm, L. Ciavaglia, L. Z. Granville, J. Tantsura, "Intent-Based Networking – Concepts and Definitions", RFC 9315, 2022.
8. J. Capobianco, "Networking Predictions in 2026: From Automation Experiments to Agent-Driven Operations", Itential, 2026.
9. Extreme Networks, "State of AI for Networking 2026", 2026.
10. Model Context Protocol, "Specification", sürüm 2025-06-18.
11. OWASP, "OWASP Top 10 for LLM Applications 2025".
12. NIST, SP 800-53 Rev. 5, AC-6 Least Privilege.
13. NIST, "Artificial Intelligence Risk Management Framework (AI RMF 1.0)", NIST AI 100-1, 2023.
14. ISO/IEC 27001:2022, "Information security management systems – Requirements".
15. J. Moy, "OSPF Version 2", RFC 2328, 1998.
16. Y. Rekhter, T. Li, S. Hares, "A Border Gateway Protocol 4 (BGP-4)", RFC 4271, 2006.
17. Containerlab, "Installation", çevrimiçi dokümantasyon.
18. BenchLM, "DeepSeek API Pricing", 2026. *(v2 maliyet tahmini)*
19. UsagePricing, "DeepSeek V4.1 Flash price cut", 2026. *(v2 maliyet tahmini)*
20. H. H. Liu vd., "CrystalNet: Faithfully Emulating Large Production Networks", ACM SOSP 2017. doi:10.1145/3132747.3132759
21. E. B. Wilson, "Probable Inference, the Law of Succession, and Statistical Inference", JASA 22(158), 209–212, 1927.
22. "Aether" (Cisco, Swisscom), LLM ajanı ve dijital ikizle ağ değişikliği doğrulama, arXiv:2604.18233, 2026. *(ön baskı, hakem denetimsiz)*
23. Venice AI, model listesi ve fiyatlandırma, `api.venice.ai/api/v1/models`, erişim 26 Ekim 2026.
