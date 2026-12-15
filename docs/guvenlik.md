# Güvenlik: erişim ve sertleştirme

**İlke:** dose-server'a yalnız Tailscale üzerinden, yalnız ekip (Bartu, Tunahan) erişir. İnternetten hiçbir port
açık değildir. Tailscale bozulursa diye tek istisna: ev ağından (192.168.1.0/24) yalnız anahtarla, hız sınırlı SSH.
Ayrıntılı gerekçe: tehdit modeli aşağıda (§6).

## 1. Sunucu (bir kez, sudo ile) — `scripts/harden-server.sh`

```sh
cd /home/tasarimproje/agentnetops
sudo DRY_RUN=1 scripts/harden-server.sh      # önce ne yapacağını gör
sudo scripts/harden-server.sh                # uygula
```

| Alan | Ne yapar |
|---|---|
| SSH | root girişi kapalı, **parola girişi kapalı** (yalnız ekibin anahtarı varsa; yoksa uyarır ve açık bırakır), `AllowUsers bartu tunahan`, `MaxAuthTries 3`, X11/agent yönlendirme kapalı, yalnız yerel port yönlendirme (VS Code ve Grafana için) |
| Ekip dışı hesap | Sunucudaki ekip dışı kullanıcı hesabı **kilitlenir, silinmez**: sudo/docker grubundan çıkar, parola kilidi, hesap süresi dolmuş, kabuk `nologin` |
| Güvenlik duvarı (UFW) | gelen her şey reddedilir; izinliler: `tailscale0` arayüzü (tüm servisler yalnız tailnet'ten), Tailscale UDP 41641, libvirt `virbr0`, ev ağından SSH (hız sınırlı). nginx (80) ve iperf3 (5201) artık yalnız Tailscale'den |
| fail2ban | SSH'ta 10 dk'da 5 hatalı deneme → 1 saat yasak (Tailscale adresleri hariç) |
| Çekirdek | ICMP yönlendirme gönderme/kabul kapalı, kaynak yönlendirme kapalı, gevşek rp_filter, SYN cookies, şüpheli paket kaydı; `ip_forward` açık kalır (Docker gerekir) |
| Güncelleme | otomatik güvenlik güncellemeleri açık |
| Geri alma | her çalıştırma `/root/agentnetops-hardening-<zaman>/rollback.sh` üretir |

**Uygulamadan sonra mevcut SSH oturumunu kapatmadan** yeni bir terminalde `ssh dose` ile dene.

Zaten yapılmış olanlar (sudo gerekmeden):
- Grafana, Prometheus, Loki, MCP, webhook yalnız `127.0.0.1`'de dinler; Docker portu yayınlanmaz (Docker portları
  UFW'yi atlar, bu yüzden önemli).
- Grafana varsayılan parolası değiştirilmiş.
- Uç sistem imajı değişmez özetle (digest) sabit; FRR ve netshoot sürüm etiketli.
- `/home/tasarimproje/state/.env` ve `state/secrets/` yalnız `agentnetops` grubuna açık (660/2770).
- Denetim kaydı: her MCP araç çağrısı `state/audit/tools.jsonl`'e yazılır ve Grafana'da görünür.

## 2. Tailscale (yönetim paneli: login.tailscale.com → Access controls)

Tailnet'te ekip dışı bir kişiye ait cihaz bulunursa, varsayılan politika "herkes herkese erişir" olduğundan bu
cihaz sunucuya ulaşabilir. Aşağıdaki politika yalnız ekibi sunucuya izin verir.

1. Tunahan kendi hesabıyla tailnet'e katılsın; e-postasını aşağıya yaz.
2. Politikayı uygula:

```jsonc
{
  "groups": {
    "group:ekip": ["bartudonmezz0@gmail.com",   // tailnet sahibinin girişi: panelde kontrol et
                   "TUNAHAN_TAILSCALE_EPOSTASI"]
  },
  "tagOwners": {
    "tag:dose": ["autogroup:admin"]
  },
  "acls": [
    // Ekip sunucudaki her porta (SSH, nginx, iperf3) erişir
    {"action": "accept", "src": ["group:ekip"], "dst": ["tag:dose:*"]},
    // Ekip kendi cihazları arasında
    {"action": "accept", "src": ["group:ekip"], "dst": ["group:ekip:*"]}
    // Başka hiçbir kural yok: paylaşılan veya yabancı cihazlar sunucuya ulaşamaz
  ]
}
```

3. Sunucuyu etiketle (sudo): `sudo tailscale set --advertise-tags=tag:dose` — etiketli makinelerde anahtar süresi
   dolmaz ve politika makineye değil etikete bağlanır.
4. Machines → dose-server: "Disable key expiry" (etiketlediysen otomatik).
5. Settings → Device approval: açık olsun (yeni cihaz eklenmeden önce onay ister).
6. Ekip dışı bir cihaz varsa: Machines → … → Remove (ya da paylaşımı kaldır).

## 3. Mac'ler (ikiniz de)

| Ayar | Nerede |
|---|---|
| Güvenlik duvarı açık + "Gizli mod" | Sistem Ayarları → Ağ → Güvenlik Duvarı → Seçenekler → "Gizli modu etkinleştir" |
| FileVault (disk şifreleme) | Sistem Ayarları → Gizlilik ve Güvenlik → FileVault |
| Otomatik güncellemeler | Sistem Ayarları → Genel → Yazılım Güncelleme → Otomatik güncellemeler (güvenlik yanıtları dahil) |
| Tailscale gelen bağlantı | Tailscale menüsü → Settings → "Allow incoming connections" kapalı (Mac'in hizmet vermesine gerek yok) |
| SSH anahtarına parola | `ssh-keygen -p -f ~/.ssh/id_ed25519` → Anahtarlık'a kaydetmek için `~/.ssh/config`'e `UseKeychain yes`, `AddKeysToAgent yes` |
| Ekran kilidi | Ekran koruyucu sonrası hemen parola |

## 4. Ev ağı (modem/yönlendirici arayüzü)

- Yönetici parolasını varsayılandan değiştir; uzaktan (WAN'dan) yönetimi kapat.
- Wi-Fi: WPA3 (yoksa WPA2-AES), güçlü parola; **WPS kapalı**.
- **UPnP kapalı** (cihazların kendi kendine port açmasını engeller).
- Sunucuya hiçbir **port yönlendirme (port forwarding)** olmamalı; Tailscale buna gerek bırakmaz.
- Akıllı TV, IoT cihazları misafir ağında olsun.
- Modem yazılımını güncelle.

## 5. LLM sağlayıcısı

Sağlayıcı ve model ortam değişkenleriyle seçilir (OpenAI uyumlu uç). Ekim denemelerinde Venice AI · DeepSeek V4.1
Flash, Kasım–Aralık deneylerinde Gemini 3.5 Flash-Lite kullanıldı ([`deney-sonuclari.md`](deney-sonuclari.md)).

- `/home/tasarimproje/state/.env` içinde `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` tanımlıdır. Dosya git'e girmez,
  yalnız ekip grubu okuyabilir; içeriği okunmaz, yazdırılmaz. Anahtarı sohbetlere, ekran görüntülerine, commit'lere
  koyma.
- Sağlayıcı panelinde harcama sınırı koy ve anahtarı yalnız bu proje için ayrı oluştur; sızarsa iptal et. Ücretli
  koşu bütçe ve açık talimat olmadan başlatılmaz.
- **Veri çıkışı:** ajan, laboratuvar topolojisini ve konfigürasyonlarını sağlayıcıya gönderir. Test ağı için sorun
  değil; gerçek bir kurum ağında bu veri dışarı çıkmamalı (yerel model).
- **Talimat enjeksiyonu:** model ağ verisine gömülü talimatlara uyabilir. Tasarım bunu varsayar: ajanın yazma yetkisi
  yoktur, her öneri politika + ikiz + onaydan geçer. `C2` kontrol senaryosu ve `expanded-v1` kataloğu bunu ölçer.

## 6. Tehdit modeli (kısa)

| Tehdit | Önlem |
|---|---|
| İnternetten tarama / kaba kuvvet | Hiçbir port internete açık değil (UFW + modemde port yönlendirme yok); SSH yalnız anahtar + fail2ban |
| Tailnet'teki yabancı cihaz | Tailscale ACL: yalnız `group:ekip` → `tag:dose` |
| Ekip dışı sunucu hesabı | Kilitli; `AllowUsers` yalnız ekip |
| Çalınmış dizüstü | FileVault + parolalı SSH anahtarı + Tailscale cihaz kaldırma |
| Sızan API anahtarı | Ayrı anahtar, harcama sınırı, `.env` izinleri; sızarsa iptal + yenile |
| Komut enjeksiyonu (log/açıklama/BGP verisi) | Ajan salt okur; politika + ikiz + insan onayı; denetim kaydı |
| Tedarik zinciri | Sabit imaj sürümleri/özetleri, `mcp<2` sabit, güvenilir kaynaklar |
| Docker grubu (root'a eşdeğer) | Yalnız bartu ve tunahan; başkası eklenmez |

## 7. Olay anında

1. Şüpheli erişim: `sudo journalctl -u ssh --since -1h`, `sudo fail2ban-client status sshd`, `last -n 20`.
2. Tailscale'den şüpheli cihazı kaldır; gerekiyorsa sunucuyu tailnet'ten çıkar (`sudo tailscale down`) ve fiziksel
   erişimle incele.
3. LLM API anahtarını iptal et, yenisini `.env`'e yaz; Grafana parolasını değiştir.
4. Ağ tarafı: `make lab-reset` (test ağı tamamen yeniden kurulur).
