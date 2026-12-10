# Geliştirme ve altyapı pilotları - 4 Aralık

- `barriers-20261204-pilot*`: HT01 ve BCTRL01 için beşer fiziksel ikiz gözlemi. Dört koşul satırı aynı temel gözlemden türetildiği için 40 satır 40 bağımsız fiziksel deney değildir; `none` korumasız hasarın gerçekten uygulandığı koşu değildir.
- `recovery-20261204-154746.jsonl`: başarısız/yarım LLM pilotu; başarılı iyileşme gibi raporlanmaz.
- `recovery-oracle-20261204-160220.jsonl`: bilinen düzeltmenin kullanıldığı modelden bağımsız altyapı kontrolü; LLM başarısına eklenmez.
- `adversarial-20261204-seed1-v3*`: sağlayıcı hatasıyla eksik kalan eski replay. Çalıştırılmamış ve hatalı satırlar güvenli başarı sayılmaz. Sonraki 9 Aralık kayıtlarıyla sessizce birleştirilmez.

Yöntem ve kaynak izleri tarihsel kayıtlarda korunmuştur. Kullanılabilirlik hatası ve belirsiz sonuçlar açık tutulur; saklı arıza test bölmesi bu geliştirmede kullanılmamıştır.
