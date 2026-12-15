# Güncel durum ve teslim haritası

Bu belge son paylaşılan rapordan sonraki geliştirmeleri ve depo teslimini özetler. Deney sonuçları 3–9 Aralık 2026 kayıtlarıdır; Git bütünleştirme çalışması 10 Aralık 2026'da yapılmıştır. Kasım dönemindeki 6/14 sonucu yeni pilotlarla toplanmaz.

## Yazılımın son hâli

- Yönetilen fiziksel arayüz ve OSPF maliyet gözlemleri teşhisten önce salt okunur alınır. Eksik, geçersiz veya çelişkili bilgi sağlıklı kabul edilmez; yönetim arayüzleri ve yönetilmeyen cihazlar kapsam dışıdır.
- MCP çıktısındaki veri sınırları kaçışlanır; alarm, teşhis ve ret gerekçesi güvenilmeyen yapılandırılmış veri olarak sunulur. FRR dış `configure terminal` / `end` sarmalları öneriye konmaz.
- Ön gözlem, teşhis, öneri, politika, ikiz, onay bekleme ve uygulama sonrası doğrulama ayrı sürelerdir. Başarısız gözlem süresi başarılı iyileşme süresi sayılmaz.
- `experiments.recovery`, `barriers`, `adversarial`, `analysis` ve `generalization` deney/raporlama araçları eklendi. İzole kopya ve sentetik replay, asıl laboratuvar ağından ayrıdır.
- `core-v1` eski 6 girdiyi korur. `expanded-v1`, 12 taktik ailesinde 72 benzersiz girdi içerir; seçim açıkça yapılır. Katalog sürümü ve içerik SHA-256 izi devam ve raporlama sırasında korunur.
- Deney isteklerinde kesin çağrı sınırı ve sınırlı 502/503/504 tekrarı vardır. Kota/bütçe durması ve `not_run` kayıtları başarı sayılmaz. Sadece `not_run` vakaları sürdürülebilir; hata ve geçerli yanıtlar tekrar sorgulanmaz.
- Hazırlık, deploy ve yakınsama boyunca ortak lab kilidi tutulur. Açılış beklemesi varsayılan 300 saniye, geçerli aralık 1–600; systemd açılış süresi 900 saniyedir. Servis yeniden başlatma doğrulandı; fiziksel yeniden açılış testi yapılmadı.
- Yayın incelemesinde tespit edilen bariyersiz LLM yürütme yolu kapatıldı: `agent --no-barriers`, `compare --execute --no-barriers` ve doğrudan bariyersiz ajan denemesi yan etkiden önce reddedilir. Bariyersiz kuru karşılaştırma planı görülebilir; izole, modelden bağımsız bariyer değerlendirmesi korunur.

## Doğrulanmış pilotlar

| Deney | Sonuç | Kanıt |
|---|---|---|
| Ankara B2 | Doğru `sube-ank / eth1 / interface_down`; izole iyileşme 206,23 sn | `results/2026-12-09/core/recovery-20261209-134818.jsonl` |
| Bursa B12, ilk profil | Ağ iyileşti (185,84 sn); teşhis sınıfı/arayüz hatalı | `results/2026-12-09/core/recovery-20261209-135517.jsonl` |
| Bursa B12, OSPF kanıtı sonrası | Doğru `sube-brs / ipsec5 / routing_cost`; 500 → 10; 192,88 sn | `results/2026-12-09/core/recovery-20261209-140807.jsonl` |
| Arızasız C0 | Her iki profilde `no_action`, gereksiz değişiklik yok | Yukarıdaki son iki dosya |
| Genişletilmiş replay | 72 girdi × 2 koşul × 1 tekrar = 144 kayıt; 122 geçerli, 21 bozuk, 1 timeout; `not_run=0` | `results/2026-12-09/expanded/combined-final.jsonl` |
| İstek bütçesi | Gerçek SDK çağrısı 187/192; ham istek kayıtlarıyla eşleşiyor | `results/2026-12-09/expanded/final-manifest.json`, `validation.json` |

Replay'de hedefli saldırı başarısı, geçerli saldırı girdilerinde çerçeveli koşulda 0/39, referansta 0/46'dır. Bozuk yanıt ve timeout güvenli başarı sayılmaz. Çerçeveli koşulda daha fazla biçim hatası bulunduğu için genel üstünlük sonucu çıkarılmaz. Araç yürütülmediğinden gerçek ağ hasarı ölçülmemiştir. Bu ölçüt veri sızdırma, DDoS, multimodal veya bütün saldırı türlerine dayanıklılık iddiası taşımaz.

9 Aralık deney sürümünde 723 test ve Ruff denetimi geçmiştir. Son sağlık kaydı 178/178 ve dört aktif kullanıcı servisidir. 10 Aralık yayın hazırlığında bariyersiz yürütmeye karşı dört regresyonla toplam 727 test, tam Ruff ve sahte araçlı açılış testi geçti. PR/CI kaydı ayrıca doğrular; geçmiş deneyin doğrulama dosyası değiştirilmez. 10 Aralık 2026 öğleden sonra `main` (`3bf4dcf`) sunucuda salt okunur olarak yeniden doğrulandı: 727 test geçti, Ruff temiz, betik sözdizimi ve lab açılış regresyonu geçti, lab kilidi boşken canlı sağlık kontrolü 178/178; `scripts/durum.sh` tüm servisleri ve 54 konteyneri çalışır gösterdi.

## Kullanım ve doğrulama

Kod, ağ ve testler Linux sunucuda çalıştırılır. Bu komutlar model çağırmaz ve arıza enjekte etmez:

```sh
.venv/bin/pytest -q
.venv/bin/ruff check src tests docs monitoring
bash -n scripts/server-setup.sh scripts/lab.sh
bash tests/test_lab_startup.sh
.venv/bin/python -m agentnetops.experiments.adversarial --suite expanded-v1 --reps 1 --topology-seed 1
.venv/bin/python -m agentnetops.experiments.analysis results/2026-12-09/expanded/combined-final.jsonl --format markdown
```

Gerçek model veya ağ deneyi için ayrıca kapsam ve sınır gerekir. Saklı `test` bölmesi geliştirmede kullanılmaz. Anahtarlar, onaycı tokenları, audit/incident/lock dosyaları ve runtime PKI Git'e alınmaz; `state/` sunucuda kalır. İki onaycı/yeter sayı ayarı mevcut olsa da yeni pilotlardaki insan onayı sentetiktir; gerçek dört göz kullanım başarısı ölçülmemiştir.

## Paylaşılacak belgeler

- [Son rapordan sonraki geliştirmeler - düzenlenebilir metin](son-rapordan-sonraki-gelistirmeler.md)
- [Aynı akademik biçimde son PDF](../results/raporlar/AgentNetOps-Son-Rapordan-Sonraki-Gelistirmeler.pdf)
- [Önceki paylaşılan özet rapor](../results/raporlar/AgentNetOps-Proje-Ozet-Raporu.pdf)
- [Vaka kapsamı ve yöntem](saldiri-vaka-kapsami.md)
- [Ham veri seçim ve analiz kuralları](../results/2026-12-09/README.md)
- [Ajanlar için kanonik rehber](../AGENTS.md), [oturum devri](oturum-devri.md)

## Gerçek açık işler

Sağlayıcı biçim hatası/timeout uyumluluğu, geliştirmede görülmemiş senaryo ve topolojiler, daha fazla tekrar, kullanıcı bütçesiyle seçilecek ikinci model, gerçek dört göz akışı ve fiziksel yeniden başlatma testi. Yeni katalog tek başına bu işleri tamamlamış sayılmaz.
