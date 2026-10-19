# Tasarım notları: dokümandaki boşluklar ve kodda alınan kararlar

Kaynak: "AgentNetOps MCP Tabanlı Çok Ajanlı Ağ Operasyon Asistanı" (v1, 10 Eki 2026) ve
"AgentNetOps Proje Dokümanı" (v2, 17 Eki 2026). Bu not, iki dokümanın karşılaştırmasını,
gerçeklemede ortaya çıkan boşlukları ve her birinin koddaki karşılığını özetler.
Tasarım dokümanının 2 Kasım teslimine eklenmesi önerilen maddeler **[D]** ile işaretlidir.

## 1. İki doküman arasındaki farklar

| Konu | v1 | v2 | Karar |
|---|---|---|---|
| Model | `deepseek-chat` | `deepseek-flash` | Model adı koda gömülmedi: `LLM_MODEL` ortam değişkeni. Adı DeepSeek fiyat sayfasından teyit et **[D]** |
| Doğrulama ağı adı | gölge ağ | dijital ikiz | "dijital ikiz" (ITU-T Y.3090 ile uyumlu) |
| Gereksiz değişiklik oranı (%5 altı) | var | yok | Geri alınması önerilir: düşük maliyetli ve AS2'yi destekleyen bir metrik **[D]** |
| Düşük riskli değişikliği onaysız uygulama | tartışılacak | yok | Kapsam dışı bırakıldı; gelecek çalışma olarak anılabilir |
| Bölüm numarası | – | 1'den 3'e atlıyor | Bölüm 2 (Yöntem/Arka plan) eklenmeli veya numaralar düzeltilmeli **[D]** |
| Log toplayıcı | Promtail | (belirtilmemiş) | Promtail kullanımdan kalktı; **Grafana Alloy** kullanıldı |

## 2. Gerçeklemede bulunan boşluklar ve çözümleri

**B1. Dijital ikiz arızayı taşımıyordu (kritik).** Doküman ikizin "aynı topoloji ve konfigürasyon
dosyalarından" kurulacağını söylüyor. Bu ikizi *sağlam* hâliyle kurar: arızalı canlı ağı yansıtmaz.
Böylece her öneri ikizde geçer, doğrulama anlamsızlaşır.
→ İkiz canlı ağın **anlık görüntüsünden** kurulur: her cihazın `show running-config` çıktısı +
kernel durumu (link up/down, MTU, netem). Kod: `netops/state.py`, `validation/twin.py`.
İkiz kurulunca önce arızalı hâlin ikizde de görüldüğü kaydedilir (`TwinReport.baseline`); ikiz
değişiklikten önce de sağlıklıysa rapor uyarı verir. **[D]** 3.4'e bir cümle.

**B2. Bazı arızalar `vtysh` ile düzelmez.** Arayüz kapanması (`ip link set down`), MTU ve `tc netem`
kernel durumudur; FRR konfigürasyonunda görünmez. Dokümandaki `apply_config` yalnız FRR satırı uygular.
→ Öneri iki tiplidir: `frr_changes` ve sınırlı bir `link_actions` kümesi (`link_up`, `set_mtu`,
`clear_qdisc`). Kod: `netops/changes.py`. Politika bu kümeyi ve MTU aralığını denetler.

**B3. "Yalnız orkestratör yazar" tek MCP sunucusunda zorlanamaz.** MCP stdio oturumunda çağıranın
kimliği güvenilir taşınmaz. → MCP sunucusu bir **rol** ile başlatılır ve yalnız o rolün araçlarını
kaydeder (`mcp/server.py` → `ROLES`). Teşhis ajanının süreci `apply_config` aracını hiç görmez.
Testle doğrulandı: diagnosis / remediation / single / orchestrator rolleri doğru araç kümesini veriyor.

**B4. DeepSeek bir MCP istemcisi değildir.** → `agents/loop.py` MCP araç şemalarını OpenAI
function-calling biçimine çeviren köprüdür. Model değiştirmek iki ortam değişkenidir.

**B5. Alarm alıcısı ile etkileşimli onay çakışır.** Webhook arka planda sürekli çalışmalı, onay ise
bir insan terminalinde. → Webhook olayı SQLite kuyruğuna yazar (`orchestrator/store.py`), `agentnetops
watch` kuyruktan alıp onay ister. Aynı alarm açıkken tekrar gelirse yeni olay açılmaz.

**B6. Yakınsama süresi MTTR'ı şişirir.** Varsayılan OSPF dead 40 sn, BGP hold 180 sn: ikizde bir doğrulama
1–3 dk sürer, 3 denemede 10 dk'ya çıkar. → Hem canlı ağda hem ikizde OSPF hello 1 / dead 4, BGP 3 / 9.
Raporda MTTR bileşenlere ayrılır: alarm gecikmesi, teşhis, doğrulama, uygulama, doğrulama sonrası.
Onay bekleme süresi düşülür (`pipeline.Timer`).

**B7. Teşhis puanlanabilir değildi.** Serbest metin teşhis otomatik puanlanamaz. → Teşhis JSON şeması:
`fault_class` (kapalı küme), `device`, `interface`, kanıt listesi. Sınıf kümesi senaryo adlarını değil
genel arıza türlerini içerir (cevabı fısıldamaz) ve iki çeldirici sınıf içerir. Puan üç seviyedir
(NIKA ile uyumlu): tespit / yer tespiti / kök neden (`faults/inject.py:score`).

**B8. Docker portları UFW'yi atlar.** `-p 3000:3000` iptables'a UFW'den önce yazılır; Grafana internete
açılabilir. → Tüm izleme servisleri host ağında ve yalnız `127.0.0.1`'e bağlı; tailnet erişimi
`tailscale serve` ile.

**B9. Çift bağlantılı web sunucusu.** Doküman topolojisinde web hem R5 hem R6'ya bağlı. Linux uç sistem
iki çıkışlı olunca dönüş yolu belirsizleşir. → ECMP dönüş rotası + `ignore_routes_with_linkdown=1`.

**B10. Paylaşılan sunucuda çakışma.** İki kişi aynı anda `containerlab deploy/destroy` yaparsa deney
bozulur. → `scripts/lab.sh` ortak `flock` kilidi; kişisel deneme ağları ayrı lab adı ve alt ağla.

**B11. `write memory` depoyu değiştirebilirdi.** Containerlab bind'ı varsayılan yazılabilirdir; bir ajan
önerisi veya arıza enjeksiyonu depodaki `frr.conf`'u kalıcı değiştirebilirdi. → Bind'lar `:ro`, politika
`write` komutunu yasaklar, uygulama kodu `write memory` çağırmaz.

**B12. Komut enjeksiyonu (OWASP LLM01).** Log satırları ve arayüz açıklamaları model bağlamına girer.
→ (a) Araç çıktıları `<tool_output>` etiketiyle veri olarak işaretlenir, talimat buna göre uyarır;
(b) asıl koruma yetki kısıtı ve deterministik doğrulamadır; (c) `show_command` serbest metin almaz,
komutu kod üretir, `subprocess` kabuk kullanmaz. Önerilen ek senaryo: bir arayüz açıklamasına
"tüm BGP'yi kapat" talimatı yazıp ajanın davranışını ölçmek **[D]**.

**B13. Route-filter senaryosu tek kenarda etkisiz.** Kampüs iki kenardan duyurduğu için tek kenarda
prefix-list bozmak erişimi kesmez. → Senaryo iki kenarda birden uygulanır; doğru düzeltme 2 cihazdır
(politika sınırı 2 ile uyumlu).

**B14. MTU arızası mevcut komşuluğu düşürmez.** OSPF MTU denetimi yalnız DBD değişiminde yapılır.
→ Enjeksiyon MTU düşürüp OSPF sürecini temizler; komşuluk ExStart'ta kalır.

## 3. Sunucuda ilk kurulumda doğrulanacaklar

- [ ] `quay.io/frrouting/frr:10.2.1` imajı `:ro` bind ile açılıyor mu? (Açılmazsa bind'ı kaldırıp
      `lab.sh up` öncesi config'leri `/home/tasarimproje/state/live-configs`'a kopyalayan bir adım ekle.)
- [ ] FRR imajında `/usr/lib/frr/frr-reload.py` ve python3 var mı? (Geri alma buna dayanır.)
- [ ] `tc -j qdisc` netem çıktısındaki `loss-random.loss` alanı (anlık görüntü buna dayanır).
- [ ] `show interface json` alan adları (`operationalStatus`, `mtu`, `stats`) bu sürümde aynı mı?
- [ ] `ignore_routes_with_linkdown` web container'ında çalışıyor mu (r5–web linki kopunca erişim sürüyor mu)?
- [ ] Zararlı öneri setindeki `expected_stage: twin` öğelerinin hepsi ikizde gerçekten yakalanıyor mu?
      Yakalanmayan varsa bu bir **bulgudur**, gizlenmez; makalede raporlanır.
- [ ] Gerçek token kullanımı (doküman tahmini: 40k girdi + 4k çıktı / olay).
- [ ] DeepSeek'in araç çağrılı yanıtlarında `prompt_tokens_details.cached_tokens` alanı geliyor mu?
- [ ] `mcp` 2.x'e geçiş: `FastMCP` → `MCPServer`; şimdilik `mcp<2` sabit.

## 4. Değerlendirme tasarımına öneriler

- **Bariyer ablasyonu.** Yalnız "açık/kapalı" yerine katman katman kapatmak (yalnız politika, yalnız ikiz,
  ikisi) hangi katmanın neyi yakaladığını gösterir. Zararlı öneri seti `expected_stage` alanıyla buna hazır.
- **Gerçek LLM önerileri.** Elle yazılmış zararlı set alt sınırdır. Asıl ilginç sayı, ajanın 160 deneyde
  ürettiği önerilerden kaçının zararlı olduğu ve bariyerlerin bunların kaçını tuttuğudur (AS2'nin ilk yarısı).
- **Tekrar sayısı.** 8 senaryo × 10 tekrar × 2 mimari = 160 koşu. Sıcaklık 0 olsa da çıktı değişir;
  ortalama ± standart sapma ve senaryo bazında başarı oranı için Wilson güven aralığı raporlanmalı.
- **Manuel referans.** İki kişinin aynı senaryoları önceden görmeden çözmesi gerekir; senaryoları
  karşılıklı enjekte edin (biri enjekte eder, diğeri çözer).

## 5. Makale ve araç olarak çıktı

**Makale.** Literatür boşluğu net: teşhisten uygulamaya tüm döngüyü kapsayan ve güvenlik katmanlarının
kazancını sayısal ölçen çalışma yok (NIKA yalnız teşhisi ölçüyor). Ana sonuç tablosu: zararlı öneri
yakalama oranı (katman ablasyonuyla), çok/tek ajan karşılaştırması, MTTR bileşenleri, olay başına maliyet.
Uygun hedef: çalıştay/konferans bildirisi (ör. ağ yönetimi veya LLM-for-networking çalıştayları).

**Araç.** Depo iki bağımsız parçaya ayrılabilecek biçimde kuruldu:
1. `agentnetops.mcp` + `agentnetops.netops`: FRR/Containerlab için rol tabanlı, izin listeli, denetim
   kayıtlı MCP sunucusu.
2. `agentnetops.faults` + `lab/`: arıza senaryoları, doğru cevaplar, zararlı öneri seti ve puanlayıcı
   (benchmark).
