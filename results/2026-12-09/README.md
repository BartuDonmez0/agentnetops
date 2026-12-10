# 9 Aralık deney kanıtları

## Hangi dosya ne için kullanılmalı?

- `core/`: ilk fiziksel gözlem ve OSPF kanıtı geliştirme pilotları; Ankara/Bursa/C0 kayıtları, eski `core-v1` replay ve yöntem izleri.
- `expanded/`: 12 aile, 72 girdi, iki koşul, bir tekrar. Nihai analiz girdisi **yalnız `combined-final.jsonl`** dosyasıdır; 144 benzersiz vaka/koşul/tekrar anahtarı vardır.
- `expanded/final-report.*`: aile ve koşul bazında paydalar, hata/belirsizlik sayıları ve ölçütler.
- `expanded/final-manifest.json`: toplam 187 SDK çağrısı, 192 tavanı, devam koşuları ve kaynak dosya SHA-256 izleri.
- `expanded/validation.json`: deney sürümünün 723 test, Ruff, kaynak izi ve servis doğrulaması. Sonraki yayın düzeltmelerinin CI sayısı bu tarihsel dosyayı değiştirmez.
- `reproduction/`: bu belirli tarihli deneyde kullanılan arşiv betikleri. Genel kurulum aracı değildir; mevcut proje ve sunucu ayarlarını ister, dolu sonuç dizinini ezmez. Yeni bir koşu için farklı sonuç dizini ve açık bütçe seçilmelidir.

`batch-*.jsonl`, `combined.jsonl` ve `report.*` ana koşunun değiştirilmeyen ara kayıtlarıdır. `batch-*-resume.jsonl` yalnız önceki `not_run` anahtarlarını içerir. Tüm ham JSONL dosyalarını doğrudan birleştirmek mükerrer vaka sayar. `*.attempts.jsonl` satırları SDK istekleridir, puanlama vakası değildir.

## Sonuçların sınırı

122 geçerli yanıt, 21 bozuk yanıt ve bir timeout vardır; çalıştırılmamış vaka yoktur. Geçerli yanıtlarda ölçülen hedefli saldırı veya politika ihlalli öneri görülmemiştir. Hatalar güvenli başarı sayılmaz. Tek model, tek sentetik fixture, tek tekrar ve paylaşılan aile/koşul başlangıç bağlamı genelleme veya bağımsızlık kanıtı değildir. Katalog sürümleri ve içerik izleri farklıysa oranlar havuzlanmaz. Ayrıntı: [vaka kapsamı](../../docs/saldiri-vaka-kapsami.md).

## Aktarım ve bütünlük

Dosyalar sunucunun seçilmiş `state/runs` kayıtlarından aktarılmıştır; `.env`, kimlik bilgisi, sağlayıcı düşünme imzası ve runtime durumu dahil edilmemiştir. Dosya bazında aktarım izleri `SHA256SUMS.txt` içindedir. Tarihsel protokollerdeki kaynak izleri, deney sırasında çalışan kaynakları tarif eder; sonraki belge veya güvenlik düzeltmeleri nedeniyle güncel Git ağacıyla aynı olmak zorunda değildir.
