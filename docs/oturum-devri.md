# Oturum devri (Kasım–Aralık 2026)

Bu not, Claude Code ile yürütülen son çalışma oturumunun özetidir. Amaç: başka bir asistan (ör. ChatGPT Codex)
ya da ekip arkadaşı sohbet geçmişine ihtiyaç duymadan devam edebilsin. Genel rehber: [`AGENTS.md`](../AGENTS.md).

## 1. Bu oturumda yapılanlar

| Tarih | İş | Sonuç |
|---|---|---|
| 16 Kas | Video çekimi için ortam | Tünel, Prometheus, Grafana ve NOC konsolu canlı açıldı; B2 arızası demo ile gösterildi |
| 16 Kas | Kullanıcının bıraktığı B2 arızası | `sube-ank eth1` elle açıldı, ağ 178/178 |
| 16 Kas | Kısa video akışı PDF'i | "Bu ekranda, bu komut" biçiminde 4 sayfa |
| 16 Kas | Konuşma metni PDF'i | 12 ekran, her ekran için YAP / SÖYLE, 3 sayfa |
| 16 Kas | Takılı eski demo | `Ctrl+Z` ile duraklatılmış demo lab kilidini tutuyordu; `jobs` → `fg` → `0` ile kapatıldı |
| 17 Kas | Akademik özet raporu | 7 sayfa (Sakarya kapağı + 6 sayfa), düzyazı; "neyi neden seçtik, nasıl ilerledik" |
| 17 Kas | Danışmana e-posta metni | Video (Drive bağlantısı) + akademik rapor eki |
| 17 Kas | Dokümanların güncellenmesi | Aşağıdaki 8 dosya, PR #1 ile `main`'e birleşti (`7c8e86f`) |
| 17 Kas | Sağlık kontrolü hatası | SIEM'in büyüyen logu `docker logs --since`'i 13 sn'ye çıkarıyordu → `--tail 5000 --since 30s`, zaman aşımında boş kabul (`8f9c0a5`) |
| 17 Kas | Kaynak doğrulaması | Akademik rapordaki 17 kaynağın hepsi birincil kaynaktan (arXiv, ACM, USENIX, RFC Editor, ITU, NIST, OWASP, ISO, MCP) kontrol edildi; uydurma yok. Roy vd. (FSE 2024 Companion) ve ISO/IEC 27001 tam başlığı düzeltildi |
| 3 Ara | Devir | Bu dosya, `AGENTS.md`, `scripts/mac/tunel.sh`; sunucuda yakınsamayan açılış sonrası `lab.sh reset` |

PR #1 ile eklenen/güncellenen dokümanlar: `README.md`, `docs/mimari.md`, `docs/topoloji-ve-protokoller.md`,
`docs/izleme-ve-alarmlar.md`, `docs/deney-sonuclari.md`, `docs/demo-ve-video.md`,
`docs/gelistirme-kronolojisi.md`, `docs/ip-plani.md` (intent.yaml'dan üretildi), `docs/kurulum.md`.

## 2. Teslim edilen belgeler (Mac, git dışı)

`~/Desktop/Projeler/bitirme/` (kopyaları `~/Desktop/Raporlar ve Belgeler/AgentNetOps/`):

| Dosya | Ne |
|---|---|
| `AgentNetOps-Proje-Ozet-Raporu-Akademik.pdf` | Danışmana giden 7 sayfalık akademik rapor (güncel sürüm, 17 Kas) |
| `AgentNetOps-Konusma-Metni.pdf` | Ekran ekran konuşma metni |
| `AgentNetOps-Kisa-Video-Akisi.pdf` | Kısa video akışı, komutlar sırasıyla |
| `AgentNetOps-Ozet-Raporu.pdf` | Eski (26 Ekim) özet; **danışmana gönderilmemeli**, yerini akademik rapor aldı |

Akademik raporun yapısı: Özet, Giriş, Yaklaşım (Tablo 1: engeller ve hedefledikleri hata sınıfları),
Topoloji ve teknoloji seçimleri (Containerlab + FRR, protokol gerekçeleri), Mimari, Geliştirme süreci, Deneyler
(Tablo 2), Tartışma ve sınırlar, Sonuç, 17 kaynak. HTML kaynağı geçici dizindeydi; yeniden üretmek gerekirse
`docs/akademik-rapor/` düzenini (HTML → Chrome başsız → PDF) kullan:

```sh
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu \
  --no-pdf-header-footer --print-to-pdf=cikti.pdf file://$PWD/rapor.html
```

## 3. Doğrulanmış teknik ayrıntılar (raporlarda bunlar kullanıldı)

- BGP local-pref: Türk Telekom 200, Vodafone 150, Turkcell 100; yedek hatlarda AS-path prepend.
- OSPF: hello 1 sn / dead 4 sn; maliyet ana hat 10, yedek 100.
- TT MPLS IP-VPN: IS-IS + LDP, VRF `BANKAA`, RD/RT `65101:100`, route reflector `tt-mp1`.
- Şube hatları: Ankara ana TT MPLS (`sube-ank eth1 ↔ tt-mpe2`), yedek Turkcell 4G (`eth2 ↔ wan2`), tüneller
  `ipsec1` (wan1) ve `ipsec2` (wan2); İzmir ana Turkcell Metro Ethernet, yedek Vodafone 4G; Bursa ana TT MPLS,
  yedek Vodafone 4G; AVM yalnız 4G.
- IPsec IKEv2, AES-256-GCM, ECP-384; route-based, OSPF tünel üstünden.
- Politika sınırları: `MAX_DEVICES=2`, `MAX_LINES_PER_DEVICE=20`; yönetim arayüzü `eth0`
  (`management_interface`), `mgmt0` politika kodunda geçmez.
- Dijital ikiz: soğuk ≈ 140 sn, sıcak (`AGENTNETOPS_TWIN_MODE=warm`) ≈ 82 sn.
- Senaryo adları: `B2-ankara-metro-kesik`, `B12-bursa-tunel-maliyet` vb. (`lab/banka/faults/scenarios.yaml`).

## 4. Kullanıcı tercihleri

- Türkçe, kısa, "bu ekranda bu komut" netliğinde; uzun rehber istemiyor.
- Akademik metin düzyazı olmalı, madde listesi ve yapay zekâ üslubu ("AI slop") olmamalı.
- Kaynaklar birincil kaynaktan doğrulanmalı; uydurma künye kesinlikle yok.
- Push ve `main`'e aktarma yalnız istenince; istendiğinde dal → PR → birleştir.

## 5. Açık işler

`AGENTS.md` §7'deki liste geçerlidir. Bu oturumdan kalan ek not: sunucudaki `agentnetops-lab` birimi 29 Kasım
açılışında yakınsamadı (şube IPsec'leri kurulmadı); 3 Aralık'ta `scripts/lab.sh reset` ile düzeltildi. Kalıcı
çözüm henüz yapılmadı.
