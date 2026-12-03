# AgentNetOps · Claude çalışma rehberi

> **Güncel rehber `AGENTS.md`** (Aralık 2026): erişim, açma/kapama, demo, güncel durum ve açık işler orada. Bu dosyanın
> §6–§10 durum bölümleri Ekim 2026 tarihlidir; çelişkide `AGENTS.md` geçerlidir.

Bu dosya, projeye yeni katılan bir geliştiricinin veya onun yapay zekâ asistanının **hiçbir önceki sohbete
ihtiyaç duymadan** devam edebilmesi için yazıldı. Önce bunu, sonra `docs/tasarim-notlari.md` §6'yı oku. Rapor yazacaksan: `docs/RAPOR-REHBERI.md`;
özgün katkı / literatür: `docs/literatur/ikiz-dogrulamali-mtd-literaturu.md`.

## 1. Proje tek paragrafta

Bitirme projesi + makale + ürün adayı. LLM ajanları sanal bir ağdaki arızayı teşhis eder ve düzeltme önerir;
**hiçbir öneri beş katmandan geçmeden ağa dokunamaz:** (1) en az yetki — her rol ayrı MCP süreci, yalnız kendi
araçlarını görür; (2) komut izin listesi — model komut metni yazamaz, anahtar seçer; (3) politika kuralları;
(4) dijital ikiz — öneri, canlı ağın *anlık görüntüsünden* (arıza dahil) kurulan geçici kopyada denenir;
(5) insan onayı + otomatik geri alma. Ana iddia ölçülebilir: zararlı öneriler ağa ulaşmaz.
Ekip: Bartu Dönmez, Tunahan Topbaş. Kaynak tasarım dokümanları: "AgentNetOps Proje Dokümanı" (v2, 17.10.2026).
Teslim: tasarım dokümanı **2 Kasım 2026**; gerçekleme/deney/yazım 3 Kas – 27 Ara 2026. API bütçesi ≤ 40 USD.

## 2. Nerede çalışıyor

Her şey **dose-server**'da (Ubuntu 26.04, 12 çekirdek, 15 GB RAM), Tailscale ile erişilir (100.107.179.18).

| Yol | İçerik |
|---|---|
| `/home/tasarimproje/agentnetops` | Bu depo + `.venv` (Python 3.14). Ortak; `agentnetops` grubu yazabilir |
| `/home/tasarimproje/state` | Git dışı ortak durum: `.env` (API anahtarı), `lab.lock`, `backups/`, `audit/tools.jsonl`, `runs/*.jsonl`, `batch.log` |
| `/home/tasarimproje/raporlar` | Üretilen PDF raporlar |

Mac'ten: `ssh dose` (`~/.ssh/config`'te `LocalForward 3000/50080/9090`). VS Code Remote-SSH ile bu klasörü aç.
**Kodu Mac'te değil, sunucuda düzenle** — containerlab ve ağ yalnız orada.

Arka plan servisleri **systemd kullanıcı birimleri** (bartu, linger açık; çökünce/açılışta kendiliğinden kalkar):
`agentnetops-exporter` (metrik + state/topology.json, 127.0.0.1:9342), `agentnetops-listen` (webhook, :9500),
`agentnetops-graph` (containerlab çizimi, :50080), `agentnetops-viewer` (**operasyon konsolu**, :9343),
`agentnetops-lab` (açılışta izleme yığını + `lab.sh reset`). Kurulum/yönetim `scripts/install-services.sh
[status|remove]`, herkes için durum `scripts/durum.sh` (`make status`), log `journalctl --user -u <birim>`.
Deney partileri hâlâ tmux'ta (`ano-exp*`). İzleme yığını docker compose ile
(`monitoring/compose.yaml`): Prometheus :9090, Alertmanager :9093, Loki :3100, Alloy, Grafana :3000.
Hepsi yalnız 127.0.0.1'e bağlı — **dışarıya port açma** (Docker portları UFW'yi atlar).

## 3. Depo haritası

```
lab/banka/intent.yaml     TEK DOĞRULUK KAYNAĞI: Banka A kurumsal ağı (operatörler, MPLS VPN, HA çevre firewall,
                          DMZ/WAF, veri merkezi, şubeler/ATM, FKM, OOB + AAA, IPv6 kenar, olay yönetimi politikası)
lab/banka/topology.clab.yml  intent'ten üretilir (tools/gen_topo.py); configs/ cihaz yapılandırmaları (bir kısmı
                          tools/gen_frr.py, gen_ipsec.py ile üretilir); runtime/ çalışma kopyaları ve gizli bilgi (git dışı)
lab/banka/faults/         scenarios.yaml, templates.yaml, harmful_proposals.yaml; images/ cihaz imajları
src/agentnetops/
  netops/                 ağa dokunan tek katman: runner (docker exec / netns), allowlist, audit, changes, state
  mcp/server.py           rol tabanlı MCP sunucusu (ROLES: diagnosis, remediation, single, orchestrator)
  agents/                 loop.py (MCP→OpenAI function-calling köprüsü), prompts.py (talimatlar, JSON şemalar)
  validation/             policy.py (v1 yasak listesi / v2 + kısaltma koruması + intent'ten kurallar),
                          checks.py (sağlık testleri + FRR JSON ayrıştırıcıları), twin.py (dijital ikiz)
  topology_state.py       anlık topoloji durumu (saf fonksiyon) → state/topology.json
  viewer/                 NOC Lab: diyagram + cihaz terminali + sağlık testi + LLM tavsiyesi (127.0.0.1:9343)
  events.py               müdahale olay akışı → state/runs/events.jsonl → Loki/Grafana + topoloji sayfası
  lablock.py              ortak lab kilidi (lab.sh ile aynı dosya)
  sim.py                  etkileşimli simülasyon (enjekte → izle → düzelt → sıfırla)
  reporting.py, stats.py  rapor veri katmanı, Wilson güven aralığı
  orchestrator/           pipeline.py (uçtan uca akış), cli.py, webhook.py, store.py (SQLite kuyruk)
  faults/                 scenarios.yaml (doküman 8), templates.yaml (şablon + kontrol), catalog.py,
                          harmful_proposals.yaml (21), inject.py (enjeksiyon + puanlama), validate.py
  experiments/run.py      harmful (AS2, LLM'siz) ve agent (LLM'li) deneyleri, summary
  exporter/               Prometheus exporter (OSPF/BGP/arayüz/erişim/yol)
monitoring/               compose, prometheus kuralları, alloy, grafana (panolar build_dashboards.py ile üretilir)
docs/                     kurulum.md, ip-plani.md, tasarim-notlari.md (boşluklar + §6 deney bulguları), rapor/
results/                  dışa aktarılmış deney sonuçları (runs/*.jsonl, raporlar/*.pdf, ozet.txt)
tests/                    51 birim testi (ağ gerektirmez)
```

## 4. Komutlar

```sh
cd /home/tasarimproje/agentnetops
.venv/bin/pytest -q && .venv/bin/ruff check src tests docs monitoring     # her değişiklikten sonra
make lab-up | lab-reset | lab-down                                         # ortak kilitle
.venv/bin/agentnetops check [--wait 90]                                    # 26 sağlık testi
.venv/bin/agentnetops-fault list [--split doc|dev|test|control]            # 73 senaryo
.venv/bin/agentnetops-fault inject <id>
.venv/bin/agentnetops-validate --split doc,control | --ids <id...>         # senaryonun kendisini doğrula
.venv/bin/agentnetops-exp harmful [--ids H03 ...]                          # zararlı öneri deneyi (~45 dk)
.venv/bin/agentnetops-exp agent --split doc --reps 10 [--arch single] [--no-barriers]   # LLM gerekir
.venv/bin/agentnetops-exp summary /home/tasarimproje/state/runs/<dosya>.jsonl
python3 monitoring/grafana/build_dashboards.py                             # pano JSON'larını üret (3 pano)
.venv/bin/agentnetops-sim run B3-nat-ospf-hello --fix known [--twin]  # canlı demo, olay akışıyla
.venv/bin/python docs/rapor/make_tubitak_report.py                         # TÜBİTAK yapısında proje raporu
scripts/export-results.sh                                                  # state/runs → results/
.venv/bin/python docs/rapor/make_report.py                                 # 1 sayfalık PDF rapor
.venv/bin/python docs/rapor/make_detailed_report.py                        # detaylı deney raporu (results/raporlar/)
docker exec -it clab-banka-core1 vtysh                                  # cihaz konsolu
```

Uzun işleri tmux'ta çalıştır (`tmux new -d -s ano-xxx "..."`); SSH kopsa da sürer.

## 5. Kurallar (bozma)

1. **Deney çalışırken canlı ağa elle dokunma.** `tmux ls`'te `ano-exp*` varsa yalnız `show` komutları.
2. **`intent.yaml` tek doğruluk kaynağı.** Topoloji/IP/beklenen durum değişirse önce oraya yaz; `tests/test_intent.py`
   frr.conf ve topolojiyle tutarlılığı denetler.
3. **Doğrulama katmanında LLM yok.** Politika ve ikiz deterministik kalmalı (tasarımın ana kararı).
4. **Ajanlara yazma aracı verme.** Yazma yalnız `orchestrator` rolünde; rol→araç eşlemesi `mcp/server.py: ROLES`.
5. **`write memory` yok.** frr.conf'lar bilinçli olarak salt okunur; değişiklik geçicidir, geri alma `frr-reload` ile.
6. **Politika sürümü:** yeni kural eklerken v1 davranışını bozma (`check(..., version=1)` deney karşılaştırması
   içindir). Yeni kural ya intent.yaml'dan türetilmeli ya da `tests/test_policy_v2.py`'ye gerekçesiyle eklenmeli;
   bilinen düzeltmelerin hepsi politikadan geçmeli (test var).
7. **Test bölmesi (split=test) saklıdır.** Talimat (prompt) geliştirirken yalnız `dev` kullan; `test` final deneyde açılır.
8. **Sonuçları uydurma.** Zararlı öneri paydası = canlıda ölçülebilir hasar verenler. Yakalanmayan/gözlemlenemeyen
   örnekler raporda ayrıca yazılır (bkz. tasarim-notlari §6).
9. **Gizli bilgi depoya girmez.** API anahtarı yalnız `/home/tasarimproje/state/.env` (660, grup agentnetops);
   Grafana parolası `state/secrets/`. Güvenlik ilkesi ve sertleştirme: `docs/guvenlik.md` — sunucuya yalnız
   Tailscale'den erişilir; yeni bir servis ekleyeceksen 127.0.0.1'e bağla, Docker portu yayınlama.
10. **Commit:** kısa Türkçe başlık; yazar kendi GitHub hesabın; commit/PR'a yapay zekâ ortak yazar satırı eklenmez.
11. **Yorum ve metinler Türkçe**, kod tanımlayıcıları İngilizce. Çevredeki kodun üslubuna uy.

## 6. Şu anki durum (20.10.2026)

Bitti ve doğrulandı:
- Ağ ayakta; 26 sağlık testi (OSPF Full, BGP, varsayılan rota ve next-hop'u, erişim, beklenen yol) yeşil.
- 73 senaryonun 73'ü geçerli (gözlemlenebilir + bilinen düzeltmeyle iyileşir + temiz sıfırlanır).
  Tespit ort. ~10 sn, alarm ~12 sn, düzeltme ~13 sn.
- Zararlı öneri deneyi: tüm bariyerlerle 16/16 (%100) zararlı öneri durduruldu (v2, v3). Politika tek başına %31,
  ikiz tek başına v3'te 16/16 (%100; ikiz doğrulaması ort. ~93 sn). Ayrıntı ve bulgular: `docs/tasarim-notlari.md` §6, ham veri `results/runs/`.

Henüz yapılmadı (öncelik sırasıyla):
1. **LLM'li koşular.** Sağlayıcı Venice AI (OpenAI uyumlu): `.env` şablonu hazır (`LLM_BASE_URL`,
   `LLM_MODEL=deepseek-v4-1-flash-uncensored`, araç çağrısı destekli); yalnız `LLM_API_KEY` yazılacak. Sonra `agentnetops-exp agent --split dev --reps 1` ile duman testi; ardından doc×10,
   single×10. `agents/loop.py` ve `orchestrator/pipeline.py` henüz gerçek modelle hiç koşmadı — ilk koşuda
   araç çağrısı biçimi / JSON ayrıştırma hataları beklenir.
2. Tasarım dokümanına (2 Kasım) bulguları işlemek: tasarim-notlari'ndaki **[D]** maddeleri + §6.
3. ~~systemd servisleri~~ yapıldı (25.10): kullanıcı birimleri, sudo gerekmedi (`scripts/install-services.sh`).
4. Tunahan için ayrı Grafana kullanıcısı. Sunucu sertleştirmesi: `sudo scripts/harden-server.sh` (bir kez),
   Tailscale ACL (docs/guvenlik.md §2).
5. Yerel model (Ollama/vLLM) deneyi — kurumlar için KVKK argümanı.
6. `mcp` 2.x'e geçiş (`FastMCP` → `MCPServer`); şimdilik `mcp<2` sabit.

## 7. Bilinen tuzaklar (hepsi yaşandı)

- Docker yönetim ağının varsayılan rotası OSPF/BGP varsayılanını ezer → topolojide `ip route del default dev eth0`.
- Containerlab veth MTU varsayılanı 9500 → linklerde `mtu: 1500`.
- `vtysh.conf` yoksa her vtysh çıktısına "processing failure: 11" karışır.
- `show running-config` başlığı ("Building configuration...") frr-reload'u ve ikizi bozar → `state.clean_config`.
- frr-reload sonda salt okunur frr.conf'a yazamayıp kod 1 döner → yalnız bu hata beklenen sayılır.
- FRR'de arayüzün OSPF alanı doğrudan değişmez: önce `no ip ospf area`.
- YAML akış listelerinde `{iface}` yer tutucusu tırnaksız yazılırsa sözlük sanılır → tırnakla.
- Sağlayıcı kampüsün iç link adreslerini bilmez → web yönündeki traceroute istemciden ölçülür.
- Değişiklikten hemen sonra ölçmek yayılmamış hasarı kaçırır → `wait_stable_healthy` (10 sn + 2 ardışık sağlıklı).
- ECMP'de traceroute tek akışı örnekler → RIB'den `default_nexthops` testi.
- Önceki senaryonun alarmı sönmeden yeni arıza enjekte edilirse alarm süresi 0 ölçülür → `wait_alerts_clear`.
- Servisi yeniden başlatmak: `systemctl --user restart agentnetops-exporter` (tmux'ta elle açma: port çakışır).
- Sunucu yeniden başlayınca container'lar kalkar ama containerlab veth linkleri ve exec komutları gelmez,
  (26 testten yalnız ~6'sı geçer). `agentnetops-lab` birimi bunu açılışta yapar; elle: `scripts/lab.sh reset`.

## 8. Yeni bir göreve başlarken

1. `git pull`, `scripts/durum.sh` (servisler, test ağı, kilit: deney var mı?), `.venv/bin/agentnetops check`.
2. Değişiklikten sonra `pytest` + `ruff`; ağa dokunan değişiklikte ilgili senaryoyu `agentnetops-validate --ids` ile dene.
3. Deney sonrası `scripts/export-results.sh`, bulguyu `docs/tasarim-notlari.md` §6'ya yaz, commit + push.

## 9. Son durum (25.10.2026, v5)

- Canlı topoloji (`:9343`) ve Grafana "Canlı topoloji ve yönlendirme" panosu; tüm panolarda müdahale olayı işaretleri.
- Exporter: link durumu, varsayılan rota next-hop'u, FIB rota sayıları, BGP önekleri, ağ sağlığı.
- `agentnetops-sim` ile canlı demo; senaryo doğrulama, deney ve orkestratör olay akışına yazar; hepsi lab kilidi alır.
- Politika v2: kısaltma koruması + intent'ten türetilen kurallar (alan, zamanlayıcı, MTU, pasif arayüz, BGP komşusu/AS).
  Zararlı öneri seti 24'e çıktı (H22–H24 v1'i atlatan biçimler). v4 deneyi politika v1/v2'yi karşılaştırır.
- 110 birim testi. Raporlar: detaylı deney raporu (v1–v4, Wilson GA) + TÜBİTAK yapısında proje raporu.

## 10. Son durum (25.10.2026 gece, v6)

- **Proje dokümanı v3** (2 Kas teslim): şablon `docs/tasarim-dokumani/tasarim-dokumani.sablon.md` → `make doc` →
  `tasarim-dokumani.md` + `AgentNetOps-Tasarim-Dokumani-v3.pdf`. Sayılar ve sunucu ölçümleri `build.py` tokenlarıyla
  veriden dolar; şekiller `sekiller.py` (topoloji intent+layout'tan). Markdown→PDF: `docs/rapor/md2pdf.py`.
- **Tunahan devir rehberi:** şablon `docs/RAPOR-REHBERI.sablon.md` → `docs/RAPOR-REHBERI.md` +
  `results/raporlar/AgentNetOps-Devir-Raporu-Tunahan.pdf` (aynı `make doc`). RAPOR-REHBERI.md'yi elle düzenleme.
- Servisler systemd'de (§2). Konsol "ne oldu?" açıklamaları `src/agentnetops/insights.py` (test: tests/test_insights.py).
- **Akademik 1. rapor** (Tasarım dersi, Sakarya kapağı): `docs/akademik-rapor/` → `AgentNetOps-1-Rapor.pdf`.
  Metin `rapor.sablon.html`, sayılar `veri.json` (sunucuda `veri.py`), derleme Mac'te `python3 build.py`
  (Chrome başsız; şekiller vektörel SVG). Kaynakçanın tamamı birincil kaynaklardan doğrulandı; uydurma künye ekleme.
